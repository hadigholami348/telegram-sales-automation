"""Config-driven shop catalog.

The whole shop (info, categories, products, FAQs) lives in a JSON file
(see ``data/catalog.json``). Changing products or prices never requires a
code change -- only editing that file and restarting the bot.

This module has no Telegram or network dependency, so it can be unit
tested in isolation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Persian text helpers (shared by the engine for matching user input)
# ---------------------------------------------------------------------------

_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_TABLE = {}
for _i in range(10):
    _DIGIT_TABLE[ord(_PERSIAN_DIGITS[_i])] = str(_i)
    _DIGIT_TABLE[ord(_ARABIC_DIGITS[_i])] = str(_i)


def normalize_digits(text: str) -> str:
    """Convert Persian/Arabic digits in *text* to ASCII digits."""
    return text.translate(_DIGIT_TABLE)


def to_persian_digits(text: str) -> str:
    """Convert ASCII digits in *text* to Persian digits."""
    return "".join(_PERSIAN_DIGITS[int(ch)] if ch.isdigit() else ch for ch in text)


def format_price(price_toman: int) -> str:
    """Format a price in تومان, e.g. ``1450000`` -> ``۱٬۴۵۰٬۰۰۰ تومان``."""
    grouped = f"{price_toman:,}".replace(",", "٬")
    return f"{to_persian_digits(grouped)} تومان"


def normalize_text(text: str) -> str:
    """Normalize Persian text for loose matching.

    Handles the differences users actually type: Arabic ي/ك instead of
    ی/ک, zero-width non-joiners, extra spaces and Persian digits.
    """
    text = normalize_digits(text.strip().lower())
    text = text.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    text = text.replace("\u200c", " ")  # ZWNJ -> space
    text = re.sub(r"[؟?!.،,:؛;«»\"'()\-_/]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# Catalog model
# ---------------------------------------------------------------------------


class CatalogError(ValueError):
    """Raised when the catalog file is missing data or inconsistent."""


@dataclass(frozen=True)
class ShopInfo:
    name: str
    description: str = ""
    phone: str = ""
    working_hours: str = ""
    address: str = ""


@dataclass(frozen=True)
class Category:
    id: str
    name: str


@dataclass(frozen=True)
class Product:
    id: str
    category_id: str
    name: str
    price_toman: int
    description: str = ""
    in_stock: bool = True


@dataclass(frozen=True)
class FaqEntry:
    id: str
    question: str
    answer: str
    keywords: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Catalog:
    shop: ShopInfo
    categories: tuple[Category, ...]
    products: tuple[Product, ...]
    faqs: tuple[FaqEntry, ...]

    # -- lookups ---------------------------------------------------------
    def category_by_id(self, category_id: str) -> Category | None:
        return next((c for c in self.categories if c.id == category_id), None)

    def product_by_id(self, product_id: str) -> Product | None:
        return next((p for p in self.products if p.id == product_id), None)

    def products_in_category(self, category_id: str) -> list[Product]:
        return [p for p in self.products if p.category_id == category_id]

    def match_faq(self, text: str) -> FaqEntry | None:
        """Return the FAQ whose keywords best match free-typed *text*.

        Scoring is deliberately simple and explainable: a keyword that
        appears (after normalization) in the text scores by its length,
        so longer/more specific phrases win over single generic words.
        Returns ``None`` when nothing matches.
        """
        normalized = normalize_text(text)
        if not normalized:
            return None
        best: FaqEntry | None = None
        best_score = 0
        for faq in self.faqs:
            score = 0
            for keyword in faq.keywords:
                kw = normalize_text(keyword)
                if kw and kw in normalized:
                    score += len(kw)
            if score > best_score:
                best, best_score = faq, score
        return best


# ---------------------------------------------------------------------------
# Loading + validation
# ---------------------------------------------------------------------------


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CatalogError(message)


def catalog_from_dict(data: dict) -> Catalog:
    """Build (and validate) a :class:`Catalog` from parsed JSON data."""
    _require(isinstance(data, dict), "catalog root must be a JSON object")

    shop_raw = data.get("shop") or {}
    _require(bool(shop_raw.get("name")), "shop.name is required")
    shop = ShopInfo(
        name=str(shop_raw["name"]),
        description=str(shop_raw.get("description", "")),
        phone=str(shop_raw.get("phone", "")),
        working_hours=str(shop_raw.get("working_hours", "")),
        address=str(shop_raw.get("address", "")),
    )

    categories: list[Category] = []
    seen_category_ids: set[str] = set()
    for raw in data.get("categories") or []:
        _require(bool(raw.get("id")) and bool(raw.get("name")),
                 "every category needs an id and a name")
        _require(raw["id"] not in seen_category_ids,
                 f"duplicate category id: {raw['id']}")
        seen_category_ids.add(raw["id"])
        categories.append(Category(id=str(raw["id"]), name=str(raw["name"])))
    _require(bool(categories), "catalog needs at least one category")

    products: list[Product] = []
    seen_product_ids: set[str] = set()
    for raw in data.get("products") or []:
        _require(bool(raw.get("id")) and bool(raw.get("name")),
                 "every product needs an id and a name")
        _require(raw["id"] not in seen_product_ids,
                 f"duplicate product id: {raw['id']}")
        seen_product_ids.add(raw["id"])
        _require(raw.get("category_id") in seen_category_ids,
                 f"product {raw['id']} references unknown category "
                 f"{raw.get('category_id')!r}")
        price = raw.get("price_toman")
        _require(isinstance(price, int) and not isinstance(price, bool)
                 and price > 0,
                 f"product {raw['id']} needs a positive integer price_toman")
        products.append(Product(
            id=str(raw["id"]),
            category_id=str(raw["category_id"]),
            name=str(raw["name"]),
            price_toman=price,
            description=str(raw.get("description", "")),
            in_stock=bool(raw.get("in_stock", True)),
        ))
    _require(bool(products), "catalog needs at least one product")

    faqs: list[FaqEntry] = []
    for raw in data.get("faqs") or []:
        _require(bool(raw.get("id")) and bool(raw.get("question"))
                 and bool(raw.get("answer")),
                 "every FAQ needs an id, a question and an answer")
        faqs.append(FaqEntry(
            id=str(raw["id"]),
            question=str(raw["question"]),
            answer=str(raw["answer"]),
            keywords=tuple(str(k) for k in raw.get("keywords") or []),
        ))

    return Catalog(shop=shop, categories=tuple(categories),
                   products=tuple(products), faqs=tuple(faqs))


def load_catalog(path: str | Path) -> Catalog:
    """Load and validate a catalog JSON file."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CatalogError(f"catalog file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise CatalogError(f"catalog file is not valid JSON: {path} ({exc})") from exc
    return catalog_from_dict(data)


def default_catalog_path() -> Path:
    """Path of the bundled sample catalog (``data/catalog.json``)."""
    return Path(__file__).resolve().parent.parent / "data" / "catalog.json"
