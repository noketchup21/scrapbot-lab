from unittest.mock import patch

import main


def test_main_success():
    with patch("main.run", side_effect=[0, 0]) as run:
        assert main.main() == 0
    assert [c.args[0] for c in run.call_args_list] == ["scraper/scraper.py", "uploader/upload.py"]


def test_main_scraper_fails():
    with patch("main.run", side_effect=[1]) as run:
        assert main.main() == 1
    run.assert_called_once_with("scraper/scraper.py")
