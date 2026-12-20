#!/usr/bin/env python3
"""List number macros used in main.tex (and the generated tables) that results/numbers.tex does not define.
Run from paper/:  python3 build/check_macros.py [--stub FILE]
With --stub, also write FILE with \\providecommand{\\X}{\\textbf{??}} for each missing macro (test builds only).
Exit status 1 if any macro is missing.
"""
import os
import re
import sys

PAPER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
defined = set(re.findall(r"\\newcommand\{\\([A-Za-z]+)\}", open(os.path.join(PAPER, "results", "numbers.tex")).read()))
# macros the document itself defines or LaTeX/packages provide, which start with an upper-case letter
KNOWN = {"S", "L", "P", "Var", "IS", "CS", "ILS", "IL", "Omega", "Gamma", "TeX", "LaTeX", "Delta"}
texts = [open(os.path.join(PAPER, "main.tex")).read()]
for t in os.listdir(os.path.join(PAPER, "tables")):
    texts.append(open(os.path.join(PAPER, "tables", t)).read())
used = set()
for t in texts:
    for m in re.findall(r"\\([A-Z][A-Za-z]*[a-z][A-Za-z]*)", t):
        used.add(m)
missing = sorted(m for m in used if m not in defined and m not in KNOWN)
print("missing:", " ".join(missing) if missing else "none")
if len(sys.argv) > 2 and sys.argv[1] == "--stub":
    with open(sys.argv[2], "w") as f:
        for m in missing:
            f.write(f"\\providecommand{{\\{m}}}{{\\textbf{{??}}}}\n")
sys.exit(1 if missing else 0)
