from types import SimpleNamespace
from unittest.mock import MagicMock

import upload


def fake_doc(display_name, article_id, content_hash="abc", state="STATE_ACTIVE"):
    metadata = [
        SimpleNamespace(key="article_id", string_value=article_id),
        SimpleNamespace(key="content_hash", string_value=content_hash),
    ]
    return SimpleNamespace(
        name="documents/" + display_name,
        display_name=display_name,
        state=SimpleNamespace(name=state),
        custom_metadata=metadata,
    )


# ---------- list_documents ----------

def client_with_documents(documents):
    client = MagicMock()
    client.file_search_stores.documents.list.return_value = documents
    return client


def test_list_documents_groups_by_article():
    docs = [fake_doc("a__00.md", "1"), fake_doc("a__01.md", "1"), fake_doc("b__00.md", "2")]
    documents, to_delete = upload.list_documents(client_with_documents(docs), "store")
    assert len(documents["1"]) == 2
    assert len(documents["2"]) == 1
    assert to_delete == []


def test_list_documents_finds_duplicates_and_failed():
    first = fake_doc("a__00.md", "1")
    copy = fake_doc("a__00.md", "1")
    failed = fake_doc("b__00.md", "2", state="STATE_FAILED")
    documents, to_delete = upload.list_documents(client_with_documents([first, copy, failed]), "store")
    assert documents == {"1": [first]}
    assert to_delete == [copy, failed]


# ---------- article_status ----------

ARTICLE = {"id": "1", "hash": "abc"}


def test_status_new_article():
    assert upload.article_status([], ARTICLE, ["chunk"]) == "added"


def test_status_same_article():
    existing = [fake_doc("a__00.md", "1"), fake_doc("a__01.md", "1")]
    assert upload.article_status(existing, ARTICLE, ["c0", "c1"]) == "skipped"


def test_status_changed_article():
    existing = [fake_doc("a__00.md", "1", content_hash="old")]
    assert upload.article_status(existing, ARTICLE, ["c0"]) == "updated"


def test_status_chunk_missing_from_store():
    existing = [fake_doc("a__00.md", "1")]
    assert upload.article_status(existing, ARTICLE, ["c0", "c1"]) == "updated"
