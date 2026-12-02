"""Smoke tests: after `git clone` + `pip install -r requirements.txt` everything must run as is.

Run: pytest tests/ -v
Goal (professor's requirement): 100% deterministic, no manual steps, no data files.
"""
import subprocess


def test_imports():
    """Core dependencies import."""
    import numpy  # noqa: F401
    import pandas  # noqa: F401
    import pyarrow  # noqa: F401


def test_repo_hygiene():
    """Red-line self-check: the data directory is ignored by git."""
    out = subprocess.run(
        ["git", "check-ignore", "-q", "data/test.pcm"],
        capture_output=True,
    )
    # return code 0 = files under data/ are ignored as required
    assert out.returncode == 0, "data/ is not covered by .gitignore!"
