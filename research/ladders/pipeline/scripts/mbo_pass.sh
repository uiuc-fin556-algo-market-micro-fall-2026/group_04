#!/bin/bash
# MBO pass: order-level records for all target SIDs over every date, then a consistency check of the
# MBO book against the MBP book (from the earlier book/trade extraction) on two days.
# Usage: scripts/mbo_pass.sh SIDS_FILE PORTS BOOK_EXTRACT_DIR MBO_OUT_DIR
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SIDS="$1"; PORTS="$2"; BOOKX="$3"; OUT="$4"
export TMPDIR="${TMPDIR:-/student_work/$USER/tmp}"
GLBX="${GLBX:-/db_pcaps/glbx_pcaps}"
dates=$(cd "$GLBX" && for d in 2025*; do ls "$d"/*.pcap.zst > /dev/null 2>&1 && echo "$d"; done)
echo "$(date -u +%FT%TZ) MBO pass over $(echo $dates | wc -w) dates" >&2
P="${P:-64}" XARGS=--mbo-only KINDS=mbo "$REPO/scripts/extract_days.sh" "$SIDS" "$PORTS" "$OUT" $dates
# Check: 3/4 (calm) and 4/7 (tariff shock); warm-up = the previous evening from 22:00 UTC plus 3 hours.
check() {   # prev_date date
  local pre
  pre=$(cd "$BOOKX" && { ls "$1"/2[23]*.done "$2"/*.done 2>/dev/null || true; } | sed 's/\.done$//')
  python3 "$REPO/tools/mbo_check.py" --warm 30 --book-dir "$BOOKX" --mbo-dir "$OUT" \
    --sids 5002,4916,42288528,42005804,625061,423318,42002219,42004113 $pre \
    > "$OUT/check_$2.tsv" 2> "$OUT/check_$2.err"
}
check 20250303 20250304 &
check 20250406 20250407 &
wait
touch "$OUT/ALL_DONE"
echo "$(date -u +%FT%TZ) MBO pass and checks done" >&2
