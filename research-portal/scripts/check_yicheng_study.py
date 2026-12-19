"""Check study numbers against a local directory of rendered page text dumps."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import re

STUDY = Path(__file__).resolve().parents[1] / "portal/data/yicheng_study.json"
NUMBER = re.compile(r"(?<![\w.])[+−-]?\d+(?:\.\d+)?(?!\w|\.\d)")
URL = re.compile(r"https?://\S+")


def numbers(text):
    for match in NUMBER.finditer(URL.sub("", text)):
        yield Decimal(match.group().replace("−", "-"))


def values(obj, path="$"):
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from values(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from values(value, f"{path}[{index}]")
    elif isinstance(obj, Decimal):
        yield path, obj
    elif isinstance(obj, str):
        for value in numbers(obj):
            yield path, value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="?", default=STUDY.parents[4] / "yicheng_artifact", help="Directory containing the original .txt dumps")
    args = parser.parse_args()
    dumps = sorted(args.captures.glob("*.txt"))
    if not dumps:
        parser.error(f"No text dumps found in {args.captures}")
    printed = {n for file in dumps for n in numbers(file.read_text(encoding="utf-8"))}
    # Exact values from Yicheng's embedded D.ladders dataset (trading share, tick ratio,
    # full pair names, and the Midquote + US hours IS), which are not printed in the text dumps.
    extract = Path(__file__).resolve().parent / "claude_artifact_extract.json"
    extracted = json.loads(extract.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal) if extract.exists() else {}
    printed |= {value for _, value in values(extracted)}
    data = json.loads(STUDY.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal)
    attribution = data["attribution"]["text"]
    if "UIUC academic CME Globex captures from /db_pcaps/" not in attribution:
        parser.error("Expected the UIUC academic capture source in the portal attribution")
    entries = list(values(data))
    missing = [(path, value) for path, value in entries if value not in printed]
    for path, value in missing:
        print(f"{path}: {value} missing from captures")
    print(f"Checked {len(entries)} numbers against {len(dumps)} text dumps" + (" and the embedded artifact extract" if extracted else "") + f". Missing: {len(missing)}")
    return int(bool(missing) or not entries)


if __name__ == "__main__":
    raise SystemExit(main())
