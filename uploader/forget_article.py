"""Demo helper: remove one article from the store, so the next sync adds it back.

    python uploader/forget_article.py 360051014713
    python main.py        -> Articles: added=1 updated=0 skipped=398
"""
import os
import sys

from google import genai

# Importing upload also loads the .env file
from upload import get_metadata, get_store


def main():
    if len(sys.argv) != 2:
        print("Usage: python uploader/forget_article.py <article_id>")
        return 1
    article_id = sys.argv[1]

    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY"))
    store = get_store(client)

    deleted = 0
    for doc in client.file_search_stores.documents.list(parent=store, config={"page_size": 20}):
        if get_metadata(doc, "article_id") == article_id:
            client.file_search_stores.documents.delete(name=doc.name, config={"force": True})
            print("Deleted", doc.display_name)
            deleted += 1

    print(f"Removed {deleted} chunks of article {article_id} from {store}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
