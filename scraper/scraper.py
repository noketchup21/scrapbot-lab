from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify

BASE_URL = "https://support.optisigns.com"
API_URL = f"{BASE_URL}/api/v2/help_center/en-us/articles.json"

log = logging.getLogger("scraper")


# ---------------------------------------------------------------- fetch
def fetch_articles(limit: int | None = None) -> list[dict]:
    """Return published articles from the Zendesk Help Center API, following pagination."""
    articles: list[dict] = []
    url: str | None = f"{API_URL}?per_page=100"
    with requests.Session() as session:
        while url and (limit is None or len(articles) < limit):
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            articles += [a for a in data["articles"] if not a.get("draft")]
            url = data.get("next_page")
    return articles[:limit] if limit else articles


# ---------------------------------------------------------------- clean + convert
def clean_html(html: str) -> str:
    """Strip presentation-only markup so the Markdown converter sees plain structure."""
    soup = BeautifulSoup(html or "", "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    # Embedded videos/designs (YouTube, Canva, Wistia) are dropped by markdownify: keep them as links.
    for tag in soup.find_all(["iframe", "video"]):
        src = tag.get("src") or (tag.find("source") or {}).get("src")
        if src:
            if src.startswith("//"):
                src = "https:" + src
            link = soup.new_tag("a", href=src)
            link.string = f"Embedded video: {src}"
            para = soup.new_tag("p")
            para.append(link)
            tag.replace_with(para)
        else:
            tag.decompose()

    # Purely decorative wrappers: keep their text, drop the tag.
    for tag in soup.find_all(["span", "font"]):
        tag.unwrap()

    # Paragraphs inside table cells would break Markdown table rows.
    for cell in soup.find_all(["td", "th"]):
        for p in cell.find_all("p"):
            p.insert_after(soup.new_tag("br"))
            p.unwrap()

    return str(soup)


def html_to_markdown(html: str) -> str:
    md = markdownify(
        clean_html(html),
        heading_style="ATX",       # "## Heading" instead of underlined headings
        bullets="-",
        escape_underscores=False,  # keep file_names / snake_case readable
    )
    md = md.replace("\xa0", " ")
    md = re.sub(r"[ \t]+\n", "\n", md)   # trailing spaces
    md = re.sub(r"\n{3,}", "\n\n", md)   # collapse blank lines
    return md.strip()


def article_to_markdown(article: dict) -> str:
    """Full document: title + source URL (the bot cites 'Article URL:' lines) + body."""
    header = (
        f"# {article['title']}\n\n"
        f"Article URL: {article['html_url']}\n"
        f"Last updated: {article['updated_at']}\n"
    )
    return f"{header}\n{html_to_markdown(article['body'])}\n"


def slugify(article: dict) -> str:
    """'https://.../articles/123-How-to-Foo' -> '123-how-to-foo' (id keeps it unique)."""
    tail = article["html_url"].rstrip("/").rsplit("/", 1)[-1]
    slug = re.sub(r"[^a-z0-9]+", "-", tail.lower()).strip("-")
    return slug or str(article["id"])


# ---------------------------------------------------------------- save
def save_articles(articles: list[dict], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for article in articles:
        path = out_dir / f"{slugify(article)}.md"
        path.write_text(article_to_markdown(article), encoding="utf-8")
        paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=None, help="max number of articles")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "articles", help="output folder")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    articles = fetch_articles(args.limit)
    log.info("Fetched %d articles", len(articles))
    paths = save_articles(articles, args.out)
    log.info("Saved %d Markdown files to %s", len(paths), args.out.resolve())


if __name__ == "__main__":
    main()
