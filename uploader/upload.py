"""Upload the scraped articles to a Gemini File Search store.

Only new or changed articles are uploaded. Every chunk is saved with the article id and a
hash of the article as metadata, so the next run can tell what has changed.

    python uploader/upload.py            upload
    python uploader/upload.py --dry-run  only count the chunks, no API calls
"""
import argparse
import io
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from chunker import MAX_TOKENS, chunk_article, count_tokens, read_article

PROJECT_DIR = Path(__file__).parent.parent
ARTICLES_DIR = PROJECT_DIR / "scraper" / "articles"
load_dotenv(PROJECT_DIR / ".env")

STORE_NAME = os.getenv("GEMINI_FILE_SEARCH_STORE")
STORE_DISPLAY_NAME = os.getenv("GEMINI_FILE_SEARCH_STORE_DISPLAY_NAME", "optibot-kb")
# Our chunks are already under 512 tokens, so Gemini keeps each file as one chunk
CHUNKING_CONFIG = {"white_space_config": {"max_tokens_per_chunk": 512, "max_overlap_tokens": 0}}

logger = logging.getLogger("upload")


def get_store(client):
    if STORE_NAME:
        return STORE_NAME
    for store in client.file_search_stores.list():
        if store.display_name == STORE_DISPLAY_NAME:
            return store.name
    store = client.file_search_stores.create(config={"display_name": STORE_DISPLAY_NAME})
    logger.info("Created store %s, add it to .env as GEMINI_FILE_SEARCH_STORE", store.name)
    return store.name


def get_metadata(doc, key):
    for item in doc.custom_metadata or []:
        if item.key == key:
            return item.string_value
    return None


def list_documents(client, store):
    """Return {article_id: [documents]} and a list of documents to throw away."""
    documents = {}
    to_delete = []
    seen_names = set()
    for doc in client.file_search_stores.documents.list(parent=store, config={"page_size": 20}):
        # A retried upload can leave the same chunk twice
        if doc.display_name in seen_names or doc.state.name == "STATE_FAILED":
            to_delete.append(doc)
            continue
        seen_names.add(doc.display_name)
        article_id = get_metadata(doc, "article_id")
        documents.setdefault(article_id, []).append(doc)
    return documents, to_delete


def article_status(existing, article, chunks):
    """Return "added", "updated" or "skipped" for one article."""
    if not existing:
        return "added"
    same_hash = all(get_metadata(doc, "content_hash") == article["hash"] for doc in existing)
    if same_hash and len(existing) == len(chunks):
        return "skipped"
    return "updated"


def upload_chunk(client, store, file_name, text, metadata):
    client.file_search_stores.upload_to_file_search_store(
        file_search_store_name=store,
        file=io.BytesIO(text.encode("utf-8")),
        config={
            "display_name": file_name,
            "mime_type": "text/plain",
            "custom_metadata": [{"key": k, "string_value": str(v)} for k, v in metadata.items()],
            "chunking_config": CHUNKING_CONFIG,
        },
    )


def wait_until_indexed(client, store):
    while True:
        info = client.file_search_stores.get(name=store)
        pending = info.pending_documents_count or 0
        if pending == 0:
            return info
        logger.info("Waiting for %d documents to be indexed...", pending)
        time.sleep(10)


def delete_documents(client, documents):
    def delete(doc):
        client.file_search_stores.documents.delete(name=doc.name, config={"force": True})

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(delete, documents))


def dry_run(articles):
    sizes = []
    for article in articles:
        for chunk in chunk_article(article):
            sizes.append(count_tokens(chunk))
    sizes.sort()
    logger.info("%d articles -> %d chunks (max %d tokens each)", len(articles), len(sizes), MAX_TOKENS)
    logger.info("Chunk tokens: min %d, median %d, max %d", sizes[0], sizes[len(sizes) // 2], sizes[-1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="only count the chunks")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)

    articles = [read_article(path) for path in sorted(ARTICLES_DIR.glob("*.md"))]
    if args.dry_run:
        dry_run(articles)
        return 0

    # The brief runs the job with `docker run -e API_KEY=...`, so accept both names
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY")
    if not api_key:
        logger.error("GEMINI_API_KEY is not set (copy .env.sample to .env and fill it in)")
        return 1

    client = genai.Client(api_key=api_key)
    store = get_store(client)
    documents, to_delete = list_documents(client, store)
    if to_delete:
        logger.info("Removing %d duplicate or failed documents", len(to_delete))
        delete_documents(client, to_delete)
    failed_before = client.file_search_stores.get(name=store).failed_documents_count or 0

    added = updated = skipped = 0
    old_documents = []
    jobs = []
    for article in articles:
        chunks = chunk_article(article)
        existing = documents.get(article["id"], [])

        status = article_status(existing, article, chunks)
        if status == "skipped":
            skipped += 1
            continue

        if status == "updated":
            updated += 1
            old_documents.extend(existing)
        else:
            added += 1

        for i, chunk in enumerate(chunks):
            metadata = {
                "article_id": article["id"],
                "title": article["title"],
                "url": article["url"],
                "content_hash": article["hash"],
                "chunk_index": i,
            }
            jobs.append((f"{article['name']}__{i:02d}.md", chunk, metadata))

    def upload_job(job):
        file_name, text, metadata = job
        # Uploads sometimes fail for no clear reason (e.g. 404), a second try usually works
        for attempt in range(3):
            try:
                upload_chunk(client, store, file_name, text, metadata)
                return True
            except Exception as error:
                logger.warning("Could not upload %s (try %d): %s", file_name, attempt + 1, error)
                time.sleep(5)
        return False

    # One upload takes ~5 seconds, so we send 8 at a time
    logger.info("Uploading %d chunks...", len(jobs))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(upload_job, jobs))
    chunks_uploaded = results.count(True)
    errors = results.count(False)

    info = wait_until_indexed(client, store)
    errors += (info.failed_documents_count or 0) - failed_before

    # Only remove the old versions once the new ones are all in
    if errors == 0:
        delete_documents(client, old_documents)

    logger.info("Store: %s", store)
    logger.info("Articles: added=%d updated=%d skipped=%d", added, updated, skipped)
    logger.info("Chunks uploaded: %d (1 chunk per file), errors: %d", chunks_uploaded, errors)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
