"""Download the OptiSigns help center articles and save each one as a Markdown file.

    python scraper/scraper.py             all articles
    python scraper/scraper.py --limit 40  only the first 40
"""
import argparse
import logging
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify

API_URL = "https://support.optisigns.com/api/v2/help_center/en-us/articles.json"
OUTPUT_DIR = Path(__file__).parent / "articles"

logger = logging.getLogger("scraper")


def fetch_articles(limit=None):
    articles = []
    url = API_URL + "?per_page=100"
    while url:
        response = requests.get(url, timeout=30)
        # Zendesk answers 429 when we call it too often, and says how long to wait
        while response.status_code == 429:
            wait = int(response.headers.get("Retry-After", 60))
            logger.info("Rate limited, waiting %d seconds", wait)
            time.sleep(wait)
            response = requests.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()

        for article in data["articles"]:
            if not article["draft"]:
                articles.append(article)

        if limit and len(articles) >= limit:
            return articles[:limit]
        url = data["next_page"]
    return articles


def clean_html(html):
    soup = BeautifulSoup(html or "", "html.parser")

    for tag in soup.find_all(["script", "style", "noscript"]):
        tag.decompose()

    # markdownify drops embedded videos, so we turn them into links
    for tag in soup.find_all(["iframe", "video"]):
        src = tag.get("src")
        if not src and tag.find("source"):
            src = tag.find("source").get("src")
        if not src:
            tag.decompose()
            continue
        if src.startswith("//"):
            src = "https:" + src

        link = soup.new_tag("a", href=src)
        link.string = "Embedded video: " + src
        paragraph = soup.new_tag("p")
        paragraph.append(link)
        tag.replace_with(paragraph)

    for tag in soup.find_all(["span", "font"]):
        tag.unwrap()

    # A <p> inside a table cell breaks the Markdown table row
    for cell in soup.find_all(["td", "th"]):
        for p in cell.find_all("p"):
            p.insert_after(soup.new_tag("br"))
            p.unwrap()

    return str(soup)


def html_to_markdown(html):
    md = markdownify(clean_html(html), heading_style="ATX", bullets="-", escape_underscores=False)
    md = md.replace("\xa0", " ")
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def article_to_markdown(article):
    # The bot cites the "Article URL:" line in its answers
    return (
        f"# {article['title']}\n\n"
        f"Article URL: {article['html_url']}\n"
        f"Last updated: {article['updated_at']}\n\n"
        f"{html_to_markdown(article['body'])}\n"
    )


def make_filename(article):
    # ".../articles/123-How-to-Foo" -> "123-how-to-foo.md"
    last_part = article["html_url"].rstrip("/").split("/")[-1]
    slug = re.sub(r"[^a-z0-9]+", "-", last_part.lower()).strip("-")
    return slug + ".md"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, help="only download this many articles")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    articles = fetch_articles(args.limit)
    logger.info("Fetched %d articles", len(articles))

    OUTPUT_DIR.mkdir(exist_ok=True)
    for article in articles:
        path = OUTPUT_DIR / make_filename(article)
        path.write_text(article_to_markdown(article), encoding="utf-8")
    logger.info("Saved %d Markdown files to %s", len(articles), OUTPUT_DIR)


if __name__ == "__main__":
    main()
