"""Red lines as mechanisms: data extensions are ignored, and check_no_data passes on the real tree.

Run: pytest tests/test_repo_hygiene.py -v
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def test_data_extensions_ignored():
    for name in ("x.pcap", "x.pcapng", "x.zst", "x.npz", "x.npy", "x.parquet", "x.csv", "x.dbn"):
        assert _git("check-ignore", "-q", f"data/{name}").returncode == 0, f"data/{name} not ignored"
        assert _git("check-ignore", "-q", f"src/{name}").returncode == 0, f"src/{name} not ignored (data outside data/)"


def test_no_data_tracked():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_no_data.py")], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_hook_and_ci_reference_real_files():
    hook = (ROOT / ".githooks" / "pre-commit").read_text(encoding="utf-8")
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/check_no_data.py" in hook and "scripts/check_no_data.py" in ci
    assert (ROOT / "scripts" / "check_no_data.py").exists()
    assert (ROOT / "scripts" / "sanity_check.py").exists()
