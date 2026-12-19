#!/bin/bash
# Stage 2 (liquidity clocks, sessions, DST test) and stage 3 (lead-lag) on book_days.sh output.
# Usage: scripts/stage2.sh SIDS_FILE BOOK_DIR OUT_DIR [PROCS]
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SIDS="$1"; BOOK="$2"; OUT="$3"; PROCS="${4:-16}"
export TMPDIR="${TMPDIR:-/student_work/$USER/tmp}"
mkdir -p "$OUT"
echo "$(date -u +%FT%TZ) clock.py on $(($(wc -l < "$BOOK/all.bkt.tsv") - 1)) bucket rows" >&2
nice -n 10 python3 "$REPO/analysis/clock.py" "$SIDS" "$BOOK/all.bkt.tsv" "$OUT"
echo "$(date -u +%FT%TZ) leadlag.py with $PROCS processes" >&2
nice -n 10 python3 "$REPO/analysis/leadlag.py" "$SIDS" "$OUT/front.tsv" "$BOOK" "$OUT" "$PROCS" mid
echo "$(date -u +%FT%TZ) leadlag.py on the microprice" >&2
nice -n 10 python3 "$REPO/analysis/leadlag.py" "$SIDS" "$OUT/front.tsv" "$BOOK" "$OUT/micro" "$PROCS" micro
touch "$OUT/done"
echo "$(date -u +%FT%TZ) stage 2 done" >&2
