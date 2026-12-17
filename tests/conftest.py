# The scripts live in scraper/ and uploader/ and are not a package,
# so we add those folders to the import path for the tests.
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(PROJECT_DIR / "scraper"))
sys.path.insert(0, str(PROJECT_DIR / "uploader"))
