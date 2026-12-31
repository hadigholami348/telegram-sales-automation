"""Catalog loading, validation, price formatting and FAQ matching."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from app.catalog import (
    CatalogError,
    catalog_from_dict,
    default_catalog_path,
    format_price,
    load_catalog,
    normalize_digits,
    normalize_text,
)


def sample_data() -> dict:
    return json.loads(default_catalog_path().read_text(encoding="utf-8"))


class SampleCatalogTests(unittest.TestCase):
    def test_bundled_catalog_loads(self):
        catalog = load_catalog(default_catalog_path())
        self.assertTrue(catalog.shop.name)
        self.assertGreaterEqual(len(catalog.categories), 2)
        self.assertGreaterEqual(len(catalog.products), 5)
        self.assertGreaterEqual(len(catalog.faqs), 3)
        for product in catalog.products:
            self.assertIsNotNone(catalog.category_by_id(product.category_id))
            self.assertGreater(product.price_toman, 0)

    def test_products_in_category(self):
        catalog = load_catalog(default_catalog_path())
        audio = catalog.products_in_category("audio")
        self.assertTrue(audio)
        self.assertTrue(all(p.category_id == "audio" for p in audio))
        self.assertEqual(catalog.products_in_category("nope"), [])


class CatalogValidationTests(unittest.TestCase):
    def test_missing_file_raises(self):
        with self.assertRaises(CatalogError):
            load_catalog("/nonexistent/catalog.json")

    def test_invalid_json_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(CatalogError):
                load_catalog(bad)

    def test_duplicate_product_id_rejected(self):
        data = sample_data()
        data["products"].append(copy.deepcopy(data["products"][0]))
        with self.assertRaises(CatalogError):
            catalog_from_dict(data)

    def test_unknown_category_rejected(self):
        data = sample_data()
        data["products"][0]["category_id"] = "does-not-exist"
        with self.assertRaises(CatalogError):
            catalog_from_dict(data)

    def test_non_positive_price_rejected(self):
        for bad_price in (0, -100, "285000", 12.5, True):
            data = sample_data()
            data["products"][0]["price_toman"] = bad_price
            with self.assertRaises(CatalogError, msg=f"price={bad_price!r}"):
                catalog_from_dict(data)

    def test_missing_shop_name_rejected(self):
        data = sample_data()
        data["shop"]["name"] = ""
        with self.assertRaises(CatalogError):
            catalog_from_dict(data)


class TextHelperTests(unittest.TestCase):
    def test_format_price_persian(self):
        self.assertEqual(format_price(1450000), "۱٬۴۵۰٬۰۰۰ تومان")
        self.assertEqual(format_price(285000), "۲۸۵٬۰۰۰ تومان")
        self.assertEqual(format_price(1000), "۱٬۰۰۰ تومان")

    def test_normalize_digits(self):
        self.assertEqual(normalize_digits("۰۹۱۲"), "0912")
        self.assertEqual(normalize_digits("٠٩١٢"), "0912")
        self.assertEqual(normalize_digits("0912"), "0912")

    def test_normalize_text_arabic_letters_and_zwnj(self):
        self.assertEqual(normalize_text("كيفيت‌خوب؟"), "کیفیت خوب")


class FaqMatchingTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog(default_catalog_path())

    def test_shipping_cost_question_matches(self):
        faq = self.catalog.match_faq("هزینه ارسال چقدره؟")
        self.assertIsNotNone(faq)
        self.assertEqual(faq.id, "shipping-cost")

    def test_returns_question_matches(self):
        faq = self.catalog.match_faq("اگه کالا خراب بود میتونم مرجوع کنم؟")
        self.assertIsNotNone(faq)
        self.assertEqual(faq.id, "returns")

    def test_unrelated_text_matches_nothing(self):
        self.assertIsNone(self.catalog.match_faq("امروز هوا چطوره"))
        self.assertIsNone(self.catalog.match_faq(""))


if __name__ == "__main__":
    unittest.main()
