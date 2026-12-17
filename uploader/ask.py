"""Ask the bot a question, answered from the File Search store.

    python uploader/ask.py "How do I add a YouTube video?"
"""
import os
import sys
from pathlib import Path

from google import genai
from google.genai import types

from upload import get_store

UPLOADER_DIR = Path(__file__).parent


def main():
    question = " ".join(sys.argv[1:]) or "How do I add a YouTube video?"
    client = genai.Client()
    store = get_store(client)
    system_prompt = (UPLOADER_DIR / "system_prompt.md").read_text(encoding="utf-8")

    response = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store]))],
        ),
    )

    print("Q:", question)
    print()
    print(response.text)

    grounding = response.candidates[0].grounding_metadata
    if grounding and grounding.grounding_chunks:
        names = set()
        for chunk in grounding.grounding_chunks:
            if chunk.retrieved_context:
                names.add(chunk.retrieved_context.title)
        print()
        print("Chunks used:", ", ".join(sorted(names)))


if __name__ == "__main__":
    main()
