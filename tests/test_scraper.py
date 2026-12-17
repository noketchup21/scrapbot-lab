from unittest.mock import MagicMock, patch

import pytest
import requests

import scraper


# ---------- fetch_articles ----------

def fake_response(status, data=None, headers=None):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = data
    response.headers = headers or {}
    return response


def test_fetch_follows_pages_and_skips_drafts():
    page1 = {"articles": [{"id": 1, "draft": False}, {"id": 2, "draft": True}], "next_page": "page2"}
    page2 = {"articles": [{"id": 3, "draft": False}], "next_page": None}
    responses = [fake_response(200, page1), fake_response(200, page2)]

    with patch("scraper.requests.get", side_effect=responses):
        articles = scraper.fetch_articles()

    assert [a["id"] for a in articles] == [1, 3]


def test_fetch_waits_when_rate_limited():
    page = {"articles": [{"id": 1, "draft": False}], "next_page": None}
    responses = [fake_response(429, headers={"Retry-After": "2"}), fake_response(200, page)]

    with patch("scraper.requests.get", side_effect=responses), patch("scraper.time.sleep") as sleep:
        articles = scraper.fetch_articles()

    sleep.assert_called_once_with(2)
    assert len(articles) == 1


def test_fetch_stops_at_limit():
    page = {"articles": [{"id": i, "draft": False} for i in range(10)], "next_page": "more"}

    with patch("scraper.requests.get", return_value=fake_response(200, page)) as get:
        articles = scraper.fetch_articles(limit=3)

    assert len(articles) == 3
    assert get.call_count == 1


def test_fetch_raises_on_server_error():
    response = fake_response(500)
    response.raise_for_status.side_effect = requests.HTTPError("500 Server Error")

    with patch("scraper.requests.get", return_value=response):
        with pytest.raises(requests.HTTPError):
            scraper.fetch_articles()


# ---------- html_to_markdown (uses clean_html) ----------

def test_markdown_keeps_headings_links_and_code():
    html = """
    <h2>Setup</h2>
    <p>Read the <a href="https://example.com/guide">guide</a> first.</p>
    <pre><code>docker run app</code></pre>
    """
    md = scraper.html_to_markdown(html)
    assert "## Setup" in md
    assert "[guide](https://example.com/guide)" in md
    assert "```" in md
    assert "docker run app" in md


def test_markdown_removes_scripts_and_styles():
    html = "<p>Hello</p><script>track()</script><style>p {color: red}</style>"
    assert scraper.html_to_markdown(html) == "Hello"


def test_markdown_embedded_video_becomes_link():
    md = scraper.html_to_markdown('<iframe src="//www.youtube.com/embed/abc"></iframe>')
    assert "https://www.youtube.com/embed/abc" in md


def test_markdown_table_cell_stays_on_one_row():
    html = "<table><tr><th>A</th></tr><tr><td><p>one</p><p>two</p></td></tr></table>"
    md = scraper.html_to_markdown(html)
    rows = [line for line in md.split("\n") if line.startswith("|")]
    assert any("one" in row and "two" in row for row in rows)


# ---------- article_to_markdown ----------

def test_article_to_markdown_has_url_line():
    article = {
        "title": "How to Use YouTube",
        "html_url": "https://support.optisigns.com/hc/en-us/articles/123",
        "updated_at": "2024-01-01T00:00:00Z",
        "body": "<p>Hi</p>",
    }
    md = scraper.article_to_markdown(article)
    assert md == (
        "# How to Use YouTube\n\n"
        "Article URL: https://support.optisigns.com/hc/en-us/articles/123\n"
        "Last updated: 2024-01-01T00:00:00Z\n\n"
        "Hi\n"
    )


# ---------- make_filename ----------

def test_make_filename():
    article = {"html_url": "https://support.optisigns.com/hc/en-us/articles/123-How-to-Use-YouTube"}
    assert scraper.make_filename(article) == "123-how-to-use-youtube.md"


def test_make_filename_special_characters():
    article = {"html_url": "https://support.optisigns.com/hc/en-us/articles/123-Q&A:-What's-New?"}
    assert scraper.make_filename(article) == "123-q-a-what-s-new.md"
