# Help center → Gemini File Search sync

Scrapes the OptiSigns help center, uploads it to a Gemini File Search store, and keeps it
up to date with a daily job. "OptiBot" answers questions from that store.

```
scraper/scraper.py      Zendesk API -> scraper/articles/<id>-<slug>.md
uploader/chunker.py     Markdown -> chunks
uploader/upload.py      uploads only new / changed articles to the store
uploader/ask.py         asks OptiBot a question (system prompt in uploader/system_prompt.md)
main.py                 the daily job: scrape, then upload
```

## Setup

```
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r scraper/requirements.txt -r uploader/requirements.txt
copy .env.sample .env             # then fill in GEMINI_API_KEY
```

Leave `GEMINI_FILE_SEARCH_STORE` empty on the first run: the uploader creates a store and
logs its name, so you can put it in `.env`.

## Run locally

```
python scraper/scraper.py                          # 399 articles -> scraper/articles/
python uploader/upload.py --dry-run                # count chunks, no API calls
python uploader/upload.py                          # upload the delta
python uploader/ask.py "How do I add a YouTube video?"
python main.py                                     # the whole daily job
```

With Docker (runs the job once and exits 0):

```
docker build -t kb-sync .
docker run --rm -e API_KEY=<your Gemini key> -e GEMINI_FILE_SEARCH_STORE=<store name> kb-sync
```

Tests: `pip install pytest` then `python -m pytest` (25 unit tests, no network needed; the
test case report is in `docs/Report_Unit_Test.xlsx`).

## How it works

**Scraping.** Articles come from the Zendesk Help Center API (`/api/v2/help_center/en-us/articles.json`,
paged, waits on `429 Retry-After`), so there is no site navigation or ads to strip. The article
HTML is cleaned (scripts/styles removed, embedded videos turned into links, table cells fixed)
and converted with markdownify. Headings, links, lists, tables and code blocks are kept. Each
file starts with the title, `Article URL:` and `Last updated:`.

**Chunking.** Gemini allows at most 512 tokens per chunk, so `chunker.py` makes its own chunks
of ≤ 450 tokens (counted with tiktoken, leaving room for tokenizer differences):

1. split the article at `##` headings, so a chunk is usually one whole section;
2. a section that is too long is split into paragraphs (code blocks are never split);
3. a single paragraph that is still too long is cut by token count;
4. small pieces are joined back together until the chunk is full.

Every chunk starts with `# <title>` and `Article URL: <url>`, so whichever chunk the search
finds, the bot can cite the article. Each chunk is uploaded as one file and Gemini keeps it as
one chunk. Current numbers: **399 articles → 1995 files = 1995 chunks** (median 393 tokens).

**Delta sync.** Each uploaded chunk stores `article_id` and `content_hash` (sha256 of the
Markdown file) as metadata. On every run the uploader compares the hashes with the store:

- same hash and same number of chunks → **skipped**
- article not in the store → **added**
- hash changed → **updated**: new chunks are uploaded first, old ones are deleted only if
  every upload succeeded (so a failed run never leaves an article missing)

The log ends with e.g. `Articles: added=0 updated=11 skipped=388` and
`Chunks uploaded: 24 (1 chunk per file), errors: 0`. The exit code is 1 if anything failed.

To see a delta in action: `python uploader/forget_article.py <article_id>` removes one
article from the store, and the next `python main.py` reports `added=1`.

## Daily job

`.github/workflows/daily-sync.yml` builds the Docker image and runs it every day at 02:00 UTC
on GitHub Actions (it can also be started by hand from the Actions tab). It needs the secret
`GEMINI_API_KEY` and the variable `GEMINI_FILE_SEARCH_STORE`.

Job logs: https://github.com/noketchup21/scrapbot-lab/actions/runs/50099071166

## Sanity check

"How do I add a YouTube video?" answered with a citation to
[How to use YouTube with OptiSigns](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns):

![OptiBot answer](docs/youtube-answer.png)
