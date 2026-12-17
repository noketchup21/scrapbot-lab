"""Split a scraped Markdown article into self-contained chunks.

Every chunk starts with the article title and its "Article URL:" line, so whichever chunk
file_search retrieves, the assistant can still cite the source URL.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import tiktoken

ENC = tiktoken.get_encoding("o200k_base")
# Whole chunk, header included. Gemini caps chunks at 512 tokens; its tokenizer differs
# from tiktoken, so keep a margin.
MAX_CHUNK_TOKENS = 450


def count_tokens(text: str) -> int:
    return len(ENC.encode(text))


@dataclass
class Article:
    article_id: str
    slug: str
    title: str
    url: str
    body: str
    content_hash: str


def parse_article(path: Path) -> Article:
    """Read a file written by scraper.py: '# Title', 'Article URL: ...', 'Last updated: ...', body."""
    text = path.read_text(encoding="utf-8")
    title = re.search(r"^# (.+)$", text, re.M).group(1).strip()
    url = re.search(r"^Article URL: (\S+)$", text, re.M).group(1)
    body = re.split(r"^Last updated: .*$", text, maxsplit=1, flags=re.M)[-1].strip()
    return Article(
        article_id=path.stem.split("-", 1)[0],
        slug=path.stem,
        title=title,
        url=url,
        body=body,
        content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def _blocks(text: str) -> list[str]:
    """Split on blank lines, but never inside a ``` code fence."""
    blocks, current, in_fence = [], [], False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not line.strip() and not in_fence:
            if current:
                blocks.append("\n".join(current))
                current = []
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    return blocks


def _sections(body: str) -> list[str]:
    """Split before each '## ' heading (outside code fences)."""
    sections, current, in_fence = [], [], False
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if line.startswith("## ") and not in_fence and current:
            sections.append("\n".join(current).strip())
            current = []
        current.append(line)
    if current:
        sections.append("\n".join(current).strip())
    return [s for s in sections if s]


def _hard_split(text: str, max_tokens: int) -> list[str]:
    tokens = ENC.encode(text)
    return [ENC.decode(tokens[i:i + max_tokens]) for i in range(0, len(tokens), max_tokens)]


def _pack(units: list[str], max_tokens: int, sep: str) -> list[str]:
    """Greedily join consecutive units while the result stays under max_tokens."""
    packed: list[str] = []
    for unit in units:
        if packed and count_tokens(packed[-1] + sep + unit) <= max_tokens:
            packed[-1] += sep + unit
        else:
            packed.append(unit)
    return packed


def chunk_article(article: Article, max_tokens: int = MAX_CHUNK_TOKENS) -> list[str]:
    """Heading-aware chunks: whole '##' sections where possible, paragraphs when a section is too long."""
    header = f"# {article.title}\nArticle URL: {article.url}\n\n"
    max_tokens -= count_tokens(header)  # budget left for the body
    units: list[str] = []
    for section in _sections(article.body):
        if count_tokens(section) <= max_tokens:
            units.append(section)
            continue
        heading = section.split("\n", 1)[0] if section.startswith("## ") else ""
        parts: list[str] = []
        for block in _blocks(section):
            parts += [block] if count_tokens(block) <= max_tokens else _hard_split(block, max_tokens)
        packed = _pack(parts, max_tokens, "\n\n")
        # Continuation pieces keep the section heading so they still make sense alone.
        units += [packed[0]] + [f"{heading} (continued)\n\n{p}" if heading else p for p in packed[1:]]

    return [header + body for body in _pack(units, max_tokens, "\n\n")]
