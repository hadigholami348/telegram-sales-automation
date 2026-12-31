# Stdlib-only project: no pip install step is needed.
FROM python:3.12-slim

WORKDIR /app
COPY . .

# Run as a non-root user; /app must stay writable for the SQLite order DB.
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

# Default: if TELEGRAM_BOT_TOKEN is set, run the real bot;
# otherwise run the offline demo (no network, no secrets needed).
#   docker run --rm telegram-sales-automation
#   docker run --rm -e TELEGRAM_BOT_TOKEN=... telegram-sales-automation
CMD ["python", "main.py"]
