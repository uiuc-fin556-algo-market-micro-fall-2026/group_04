"""Readers for the result files the paper is built from. Every number in the generated tables comes from here.

  results/stage7_full_summary.md  pairrep report of the full stage-7 run (VM: /student_work/yy85/stage7/pairrep/summary.md)
  results/paper_stats.md  paperstats report of the stage-8 run (VM: /student_work/yy85/stage8/paper/paper_stats.md)
  results/series.tsv      daily 1 ms IS of BTC-MBT and NQ-MNQ (stage 8)
  sim/out/*.tsv           Monte Carlo (paper/sim/midquote_bias.py)
"""
import csv
import os
import re
from collections import defaultdict

PAPER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSION = os.path.dirname(PAPER)
STAGE7 = os.path.join(PAPER, "results", "stage7_full_summary.md")
RESULTS = os.path.join(PAPER, "results")
SIM = os.path.join(PAPER, "sim", "out")

ASSET = {"ES": "Equity index", "NQ": "Equity index", "RTY": "Equity index", "YM": "Equity index",
         "GC": "Metals", "SI": "Metals", "HG": "Metals", "CL": "Energy", "NG": "Energy",
         "6E": "Currency", "6J": "Currency", "BTC": "Crypto", "ETH": "Crypto"}
SAME_TICK = ["ES-MES", "NQ-MNQ", "RTY-M2K", "YM-MYM", "GC-MGC", "SI-SIL", "HG-MHG", "CL-MCL", "NG-MNG",
             "BTC-MBT", "ETH-MET"]
COARSE_TICK = ["GC-QO", "GC-1OZ", "SI-QI", "HG-QC", "CL-QM", "NG-QG", "6E-E7", "6E-M6E", "6J-J7", "6J-MJY"]
LADDERS = SAME_TICK + COARSE_TICK
# within-underlying comparisons (finer-tick S, coarser-tick S)
PAIRS = [("GC", "MGC", "QO"), ("GC", "MGC", "1OZ"), ("SI", "SIL", "QI"), ("HG", "MHG", "QC"), ("CL", "MCL", "QM"),
         ("NG", "MNG", "QG")]


def parse_md(path):
    """{section heading: [table, ...]}; a table is a list of {column: cell} (cells as strings)."""
    out = defaultdict(list)
    sec = ""
    head = None
    rows = None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.startswith("#"):
            sec = line.lstrip("#").strip()
            head = None
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if head is None:
                head = cells
                rows = []
                out[sec].append(rows)
            elif set("".join(cells)) <= set("-: "):
                continue
            else:
                rows.append(dict(zip(head, cells)))
        else:
            head = None
    return out


def section(md, prefix):
    for k, v in md.items():
        if k.startswith(prefix):
            return v
    raise KeyError(prefix)


def num(cell):
    """'0.053 (42.7)' -> 0.053; '1,234' -> 1234.0; '–' -> None."""
    if cell is None:
        return None
    c = cell.strip().replace(",", "").replace("−", "-")
    if c in ("", "–", "-"):
        return None
    m = re.match(r"^([+-]?[0-9.]+(?:e[+-]?\d+)?)", c)
    return float(m.group(1)) if m else None


def tstat(cell):
    """'0.053 (42.7)' -> 42.7; None if absent."""
    if cell is None:
        return None
    m = re.search(r"\(([+-]?[0-9.]+)\)", cell.replace("−", "-"))
    return float(m.group(1)) if m else None


def interval(cell):
    m = re.match(r"\[([+-]?[0-9.]+),\s*([+-]?[0-9.]+)\]", cell.replace("−", "-"))
    return (float(m.group(1)), float(m.group(2))) if m else None


def stage7():
    return parse_md(STAGE7)


def paper_stats():
    p = os.path.join(RESULTS, "paper_stats.md")
    return parse_md(p) if os.path.exists(p) else None


def read_tsv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))
