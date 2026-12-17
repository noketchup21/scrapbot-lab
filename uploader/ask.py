"""Ask the assistant a question, answered from the File Search store (sanity check).

Usage:
    python uploader/ask.py "How do I add a YouTube video?"
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

HERE = Path(__file__).resolve().parent
load_dotenv(HERE.parent / ".env")


def find_store(client) -> str:
    if os.getenv("GEMINI_FILE_SEARCH_STORE"):
        return os.environ["GEMINI_FILE_SEARCH_STORE"]
    display_name = os.getenv("GEMINI_FILE_SEARCH_STORE_DISPLAY_NAME", "optibot-kb")
    for store in client.file_search_stores.list():
        if store.display_name == display_name:
            return store.name
    sys.exit(f"No File Search store named {display_name!r}. Run uploader/upload.py first.")


def main() -> None:
    question = " ".join(sys.argv[1:]) or "How do I add a YouTube video?"
    client = genai.Client()  # reads GEMINI_API_KEY
    store = find_store(client)

    response = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=(HERE / "system_prompt.md").read_text(encoding="utf-8"),
            tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store]))],
        ),
    )

    print(f"Q: {question}\n")
    print(response.text)
    grounding = response.candidates[0].grounding_metadata
    chunks = (grounding.grounding_chunks if grounding else None) or []
    titles = sorted({c.retrieved_context.title for c in chunks if c.retrieved_context})
    if titles:
        print("\nRetrieved chunks:", ", ".join(titles))


if __name__ == "__main__":
    main()
