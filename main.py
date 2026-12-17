"""Daily job: scrape the help center, then upload the new and changed articles.

    python main.py
    docker run --rm -e API_KEY=... <image>
"""
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).parent


def run(script):
    result = subprocess.run([sys.executable, str(PROJECT_DIR / script)])
    return result.returncode


def main():
    if run("scraper/scraper.py") != 0:
        print("Scraping failed, nothing was uploaded")
        return 1
    return run("uploader/upload.py")


if __name__ == "__main__":
    sys.exit(main())
