from chunker import MAX_TOKENS, chunk_article, count_tokens, read_article


def write_article(folder, body):
    path = folder / "123-how-to-test.md"
    path.write_text(
        "# How to Test\n\n"
        "Article URL: https://support.optisigns.com/hc/en-us/articles/123\n"
        "Last updated: 2024-01-01T00:00:00Z\n\n"
        f"{body}\n",
        encoding="utf-8",
    )
    return path


# ---------- read_article ----------

def test_read_article(tmp_path):
    article = read_article(write_article(tmp_path, "Hello world"))
    assert article["id"] == "123"
    assert article["title"] == "How to Test"
    assert article["url"] == "https://support.optisigns.com/hc/en-us/articles/123"
    assert article["body"] == "Hello world"


def test_hash_changes_when_article_changes(tmp_path):
    first = read_article(write_article(tmp_path, "Version 1"))
    second = read_article(write_article(tmp_path, "Version 2"))
    assert first["hash"] != second["hash"]


# ---------- chunk_article ----------

def test_short_article_is_one_chunk(tmp_path):
    chunks = chunk_article(read_article(write_article(tmp_path, "## Intro\nShort text.")))
    assert chunks == [
        "# How to Test\nArticle URL: https://support.optisigns.com/hc/en-us/articles/123\n\n"
        "## Intro\nShort text."
    ]


def test_long_article_chunks_fit_and_can_be_cited(tmp_path):
    sections = [f"## Section {i}\n" + ("Some words about this step. " * 60) for i in range(10)]
    chunks = chunk_article(read_article(write_article(tmp_path, "\n\n".join(sections))))

    assert len(chunks) > 1
    for chunk in chunks:
        assert count_tokens(chunk) <= MAX_TOKENS
        assert chunk.startswith("# How to Test\nArticle URL: https://support.optisigns.com/")
    # No section is lost
    for i in range(10):
        assert any(f"## Section {i}" in chunk for chunk in chunks)


def test_one_huge_paragraph_is_cut(tmp_path):
    chunks = chunk_article(read_article(write_article(tmp_path, "word " * 3000)))
    assert len(chunks) > 1
    assert all(count_tokens(chunk) <= MAX_TOKENS for chunk in chunks)


def test_code_block_is_not_split(tmp_path):
    # Blank lines and a "## " line inside the code must not split it
    code = "```\n" + "\n\n".join(f"step {i}" for i in range(20)) + "\n## not a heading\n```"
    body = ("Long intro text. " * 150) + "\n\n" + code
    chunks = chunk_article(read_article(write_article(tmp_path, body)))
    assert any(code in chunk for chunk in chunks)
