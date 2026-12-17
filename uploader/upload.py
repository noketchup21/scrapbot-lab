"""Upload scraped Markdown articles to a Gemini File Search store, sending only what changed.

Each article is split into chunks (see chunker.py) and every chunk is uploaded as its own
document, with a chunking config big enough that Gemini keeps it as exactly one chunk. Each
document carries custom metadata (article_id, content_hash...), so the store itself records
what is already uploaded: re-running skips unchanged articles and replaces changed ones.

Usage:
    python uploader/upload.py --dry-run     # chunk locally, no API calls
    python uploader/upload.py               # needs GEMINI_API_KEY in .env
"""
from __future__ import annotations

import argparse
import io
import logging
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from chunker import MAX_CHUNK_TOKENS, Article, chunk_article, count_tokens, parse_article

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DEFAULT_ARTICLES_DIR = ROOT / "scraper" / "articles"
# Larger than any chunk we build, so Gemini never splits our chunks further.
CHUNKING_CONFIG = {"white_space_config": {"max_tokens_per_chunk": 512, "max_overlap_tokens": 0}}
UPLOAD_WORKERS = 8
MAX_ATTEMPTS = 5  # per chunk, with exponential backoff on rate limits / server errors

log = logging.getLogger("upload")

Item = tuple[str, str, dict]  # (document display name, chunk text, metadata)


@dataclass
class SyncStats:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    removed: int = 0               # articles no longer on the help center
    duplicates_removed: int = 0    # extra copies left by retried uploads
    chunks_uploaded: int = 0
    chunks_failed: int = 0


def api_key() -> str | None:
    # API_KEY is accepted too, so `docker run -e API_KEY=...` works as the brief describes.
    return os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY")


# ---------------------------------------------------------------- store helpers
def get_or_create_store(client, store_name: str | None, display_name: str) -> str:
    """Return the store's resource name ('fileSearchStores/...')."""
    if store_name:
        return client.file_search_stores.get(name=store_name).name
    for store in client.file_search_stores.list():
        if store.display_name == display_name:
            return store.name
    store = client.file_search_stores.create(config={"display_name": display_name})
    log.info("Created File Search store %s. Set GEMINI_FILE_SEARCH_STORE=%s in .env", store.name, store.name)
    return store.name


def upload_chunk(client, store: str, item: Item) -> bool:
    """Upload one chunk document and wait until it is indexed. Returns True on success."""
    name, text, meta = item
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            op = client.file_search_stores.upload_to_file_search_store(
                file_search_store_name=store,
                file=io.BytesIO(text.encode("utf-8")),
                config={
                    "display_name": name,
                    "mime_type": "text/plain",
                    "custom_metadata": [{"key": k, "string_value": str(v)} for k, v in meta.items()],
                    "chunking_config": CHUNKING_CONFIG,
                },
            )
            while not op.done:
                time.sleep(2)
                op = client.operations.get(op)
            if op.error:
                log.warning("Indexing failed for %s: %s", name, op.error)
                return False
            return True
        except Exception as exc:  # keep going; the failure is counted and reported
            if getattr(exc, "code", None) in (429, 500, 503) and attempt < MAX_ATTEMPTS:
                time.sleep(2 ** attempt)
                continue
            log.warning("Upload failed for %s: %s", name, exc)
            return False
    return False


def upload_chunks(client, store: str, items: list[Item]) -> tuple[int, int]:
    results: list[bool] = []
    with ThreadPoolExecutor(max_workers=UPLOAD_WORKERS) as pool:
        for ok in pool.map(lambda item: upload_chunk(client, store, item), items):
            results.append(ok)
            if len(results) % 100 == 0:
                log.info("  %d/%d chunks done", len(results), len(items))
    return sum(results), len(results) - sum(results)


def delete_documents(client, doc_names: list[str]) -> None:
    with ThreadPoolExecutor(max_workers=UPLOAD_WORKERS) as pool:
        list(pool.map(lambda n: client.file_search_stores.documents.delete(name=n, config={"force": True}), doc_names))


# ---------------------------------------------------------------- sync
def build_items(article: Article) -> list[Item]:
    return [
        (
            f"{article.slug}__{i:02d}.md",
            text,
            {
                "article_id": article.article_id,
                "title": article.title,
                "url": article.url,
                "content_hash": article.content_hash,
                "chunk_index": i,
            },
        )
        for i, text in enumerate(chunk_article(article))
    ]


def load_local(articles_dir: Path) -> dict[str, tuple[Article, list[Item]]]:
    articles = [parse_article(p) for p in sorted(articles_dir.glob("*.md"))]
    return {a.article_id: (a, build_items(a)) for a in articles}


def sync(articles_dir: Path, prune: bool = False) -> SyncStats:
    """Make the store match the Markdown files in articles_dir, uploading only the delta.

    prune=True also deletes articles that are not in articles_dir; only pass it when
    articles_dir holds a complete scrape.
    """
    from google import genai

    stats = SyncStats()
    local = load_local(articles_dir)
    log.info("Local: %d articles -> %d chunks", len(local), sum(len(items) for _, items in local.values()))

    client = genai.Client(api_key=api_key())
    store = get_or_create_store(
        client, os.getenv("GEMINI_FILE_SEARCH_STORE"), os.getenv("GEMINI_FILE_SEARCH_STORE_DISPLAY_NAME", "optibot-kb")
    )

    # Remote state, one document per display name (extra copies are duplicates).
    by_name: dict[str, list] = defaultdict(list)
    for doc in client.file_search_stores.documents.list(parent=store, config={"page_size": 20}):
        by_name[doc.display_name].append(doc)
    to_delete: list[str] = []
    remote: dict[str, list] = defaultdict(list)  # article_id -> documents
    for docs in by_name.values():
        docs.sort(key=lambda d: d.create_time)
        to_delete += [d.name for d in docs[1:]]
        stats.duplicates_removed += len(docs) - 1
        meta = {m.key: m.string_value for m in (docs[0].custom_metadata or [])}
        remote[meta.get("article_id", "")].append(docs[0])

    to_upload: list[Item] = []
    stale: list[str] = []
    for article_id, (article, items) in local.items():
        docs = remote.get(article_id, [])
        hashes = {m.string_value for d in docs for m in (d.custom_metadata or []) if m.key == "content_hash"}
        if not docs:
            stats.added += 1
        elif hashes == {article.content_hash} and {d.display_name for d in docs} == {i[0] for i in items}:
            stats.skipped += 1
            continue
        else:  # content changed, or an earlier run left it incomplete
            stats.updated += 1
            stale += [d.name for d in docs]
        to_upload += items

    if prune:
        for article_id, docs in remote.items():
            if article_id not in local:
                stats.removed += 1
                to_delete += [d.name for d in docs]

    log.info("Uploading %d chunks...", len(to_upload))
    if to_upload:
        stats.chunks_uploaded, stats.chunks_failed = upload_chunks(client, store, to_upload)
    if not stats.chunks_failed:  # keep old versions if the new upload was incomplete
        to_delete += stale
    if to_delete:
        log.info("Deleting %d old/duplicate documents...", len(to_delete))
        delete_documents(client, to_delete)

    log.info("File Search store: %s", store)
    return stats


def log_stats(stats: SyncStats) -> None:
    log.info(
        "Articles: added=%d updated=%d skipped=%d removed=%d",
        stats.added, stats.updated, stats.skipped, stats.removed,
    )
    log.info(
        "Embedded: %d files = %d chunks (1 chunk per file), failed=%d, duplicates removed=%d",
        stats.chunks_uploaded, stats.chunks_uploaded, stats.chunks_failed, stats.duplicates_removed,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--articles-dir", type=Path, default=DEFAULT_ARTICLES_DIR)
    parser.add_argument("--dry-run", action="store_true", help="chunk locally and report, no API calls")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.dry_run:
        local = load_local(args.articles_dir)
        sizes = sorted(count_tokens(text) for _, items in local.values() for _, text, _ in items)
        log.info("Local: %d articles -> %d chunks (max %d tokens each)", len(local), len(sizes), MAX_CHUNK_TOKENS)
        log.info("Chunk tokens incl. header: min %d, median %d, max %d", sizes[0], sizes[len(sizes) // 2], sizes[-1])
        return 0

    if not api_key():
        log.error("GEMINI_API_KEY is not set. Copy .env.sample to .env and fill it in.")
        return 1
    stats = sync(args.articles_dir)
    log_stats(stats)
    return 1 if stats.chunks_failed else 0


if __name__ == "__main__":
    sys.exit(main())
