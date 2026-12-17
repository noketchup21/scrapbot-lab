"""Daily job: re-scrape the help center, then upload only new/changed articles.

Runs once and exits (0 on success), so a scheduler can call it:
    python main.py
    docker run --rm -e API_KEY=... <image>
"""
from __future__ import annotations

import logging
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "scraper"), str(ROOT / "uploader")]

from scraper import fetch_articles, save_articles  # noqa: E402
from upload import api_key, log_stats, sync  # noqa: E402

log = logging.getLogger("job")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not api_key():
        log.error("Set GEMINI_API_KEY (or API_KEY).")
        return 1

    start = time.monotonic()
    articles = fetch_articles()
    if not articles:
        log.error("Scrape returned no articles; leaving the store untouched.")
        return 1
    log.info("Scraped %d articles", len(articles))

    # Fresh folder each run, so the job never re-uploads leftovers from an older scrape.
    with tempfile.TemporaryDirectory() as tmp:
        save_articles(articles, Path(tmp))
        stats = sync(Path(tmp), prune=True)  # complete scrape: safe to remove deleted articles

    log_stats(stats)
    log.info("Done in %.0fs", time.monotonic() - start)
    return 1 if stats.chunks_failed else 0


if __name__ == "__main__":
    sys.exit(main())
