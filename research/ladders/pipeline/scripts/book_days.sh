#!/bin/bash
# Rebuild books and compute liquidity metrics, one job per UTC date, in parallel.
# Each job warms the book up on the last WARMUP files of the previous date and uses the first file
# of the next date only to resolve post-trade horizons. Resumable: dates with a .done are skipped.
#
# Usage: P=24 WARMUP=18 GRID_MS=1000 scripts/book_days.sh SIDS_FILE EXTRACT_ROOT OUTROOT YYYYMMDD...
# Output: OUTROOT/YYYYMMDD.{bkt.tsv,qc.tsv,grid.zst,err,done}, OUTROOT/log.tsv (date, seconds, exit code),
#         OUTROOT/all.bkt.tsv and OUTROOT/all.qc.tsv (every finished date, rebuilt at the end)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SIDS="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"; IN="$2"; OUT="$3"; shift 3
GLBX="${GLBX:-/db_pcaps/glbx_pcaps}"
export TMPDIR="${TMPDIR:-/student_work/$USER/tmp}"
mkdir -p "$OUT" "$TMPDIR"
export REPO SIDS IN OUT GLBX WARMUP="${WARMUP:-18}" GRID_MS="${GRID_MS:-1000}"
echo "$(date -u +%FT%TZ) start: $# dates, P=${P:-24}, warmup=$WARMUP files, grid=${GRID_MS}ms" >&2

printf '%s\n' "$@" | xargs -P "${P:-24}" -I{} bash -c '
  d="{}"
  [ -e "$OUT/$d.done" ] && exit 0
  # Extract prefixes of a date, one per 10-minute pcap (missing extracts become holes in mdp3book).
  pfx() { [ -d "$GLBX/$1" ] || return 0
          for f in "$GLBX/$1"/*.pcap.zst; do [ -e "$f" ] || continue; h=$(basename "$f" .pcap.zst); echo "$IN/$1/${h##*T}"; done; }
  prev=$(date -u -d "$d -1 day" +%Y%m%d); next=$(date -u -d "$d +1 day" +%Y%m%d)
  mapfile -t W < <(pfx "$prev" | tail -n "$WARMUP")
  mapfile -t D < <(pfx "$d")
  mapfile -t T < <(pfx "$next" | head -n 1)
  t0=$(date +%s)
  if nice -n 10 "$REPO/build/mdp3book" --sids "$SIDS" --out "$OUT/$d" --warmup "${#W[@]}" --tail "${#T[@]}" \
       --grid-ms "$GRID_MS" "${W[@]}" "${D[@]}" "${T[@]}" 2> "$OUT/$d.err"; then
    rc=0; touch "$OUT/$d.done"
  else
    rc=$?
  fi
  printf "%s\t%s\t%s\n" "$d" "$(( $(date +%s) - t0 ))" "$rc" >> "$OUT/log.tsv"
'

shopt -s nullglob
b=("$OUT"/20??????.bkt.tsv); q=("$OUT"/20??????.qc.tsv)
if [ ${#b[@]} -gt 0 ]; then
  awk 'FNR > 1 || NR == 1' "${b[@]}" > "$OUT/all.bkt.tsv"
  awk -v OFS='\t' 'FNR == 1 { d = FILENAME; sub(/.*\//, "", d); sub(/\..*/, "", d) }
                   NR == 1 { print "date", $0; next } FNR > 1 { print d, $0 }' "${q[@]}" > "$OUT/all.qc.tsv"
fi
echo "$(date -u +%FT%TZ) done: $(ls "$OUT"/*.done 2>/dev/null | wc -l) dates complete" >&2
