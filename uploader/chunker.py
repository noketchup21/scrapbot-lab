import hashlib
import re

import tiktoken

# Gemini allows at most 512 tokens per chunk. We count tokens with tiktoken, which is
# not Gemini's tokenizer, so we stay a bit under the limit.
MAX_TOKENS = 450

encoding = tiktoken.get_encoding("o200k_base")


def count_tokens(text):
    return len(encoding.encode(text))


def read_article(path):
    """Read a Markdown file written by scraper.py."""
    text = path.read_text(encoding="utf-8")
    title = re.search(r"^# (.+)$", text, re.MULTILINE).group(1).strip()
    url = re.search(r"^Article URL: (\S+)$", text, re.MULTILINE).group(1)
    body = text.split("Last updated:", 1)[1].split("\n", 1)[1].strip()
    return {
        "id": path.stem.split("-")[0],
        "name": path.stem,
        "title": title,
        "url": url,
        "body": body,
        "hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def split_sections(body):
    """Split the body before every '## ' heading."""
    sections = []
    current = []
    in_code = False
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code
        if line.startswith("## ") and not in_code and current:
            sections.append("\n".join(current))
            current = []
        current.append(line)
    sections.append("\n".join(current))
    return [s.strip() for s in sections if s.strip()]


def split_paragraphs(text):
    """Split on blank lines, but keep code blocks in one piece."""
    paragraphs = []
    current = []
    in_code = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code
        if line.strip() == "" and not in_code:
            if current:
                paragraphs.append("\n".join(current))
                current = []
        else:
            current.append(line)
    if current:
        paragraphs.append("\n".join(current))
    return paragraphs


def cut_by_tokens(text, max_tokens):
    tokens = encoding.encode(text)
    pieces = []
    for i in range(0, len(tokens), max_tokens):
        pieces.append(encoding.decode(tokens[i:i + max_tokens]))
    return pieces


def chunk_article(article):
    """Split an article into chunks of at most MAX_TOKENS.

    Every chunk starts with the title and the "Article URL:" line, so the bot can
    cite the article no matter which chunk it finds.
    """
    header = f"# {article['title']}\nArticle URL: {article['url']}\n\n"
    limit = MAX_TOKENS - count_tokens(header)

    # Whole sections when they fit, otherwise paragraphs
    pieces = []
    for section in split_sections(article["body"]):
        if count_tokens(section) <= limit:
            pieces.append(section)
            continue
        for paragraph in split_paragraphs(section):
            if count_tokens(paragraph) <= limit:
                pieces.append(paragraph)
            else:
                pieces.extend(cut_by_tokens(paragraph, limit))

    # Put pieces together until a chunk is full
    chunks = []
    current = ""
    for piece in pieces:
        if current == "":
            current = piece
        elif count_tokens(current + "\n\n" + piece) <= limit:
            current = current + "\n\n" + piece
        else:
            chunks.append(current)
            current = piece
    if current:
        chunks.append(current)

    return [header + chunk for chunk in chunks]
