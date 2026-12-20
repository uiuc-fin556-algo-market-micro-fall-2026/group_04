#!/bin/bash
# Extract target SecurityIDs from every 10-minute file of the given calendar dates, in parallel.
# Resumable: a file whose .done marker exists is skipped.
#
# Usage: P=32 [XARGS=--mbo-only] [KINDS=mbo] scripts/extract_days.sh SIDS_FILE PORTS OUTROOT YYYYMMDD...
#   PORTS   comma-separated UDP ports to decode, e.g. 14310,14344,14382
#   OUTROOT e.g. /student_work/$USER/extract
#   XARGS   extra mdp3x extract flags (--mbo adds order records, --mbo-only writes only those)
#   KINDS   record files to pack and compress (default "book trade snap"; add/use "mbo" with --mbo)
# Output: OUTROOT/YYYYMMDD/HHMMSS.{<kind>.pk.zst...,evt.tsv,secdef.tsv,done}
#         OUTROOT/log.tsv  (file, seconds, compressed bytes, exit code)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SIDS="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"; PORTS="$2"; OUTROOT="$3"; shift 3
GLBX="${GLBX:-/db_pcaps/glbx_pcaps}"
export TMPDIR="${TMPDIR:-/student_work/$USER/tmp}"
mkdir -p "$OUTROOT" "$TMPDIR"
XARGS="${XARGS:-}"; KINDS="${KINDS:-book trade snap}"
export REPO SIDS PORTS OUTROOT XARGS KINDS

files=()
for d in "$@"; do
  mkdir -p "$OUTROOT/$d"
  for f in "$GLBX/$d"/*.pcap.zst; do files+=("$f"); done
done
echo "$(date -u +%FT%TZ) start: ${#files[@]} files, P=${P:-32}, flags '$XARGS', kinds '$KINDS'" >&2

printf '%s\n' "${files[@]}" | xargs -P "${P:-32}" -I{} bash -c '
  set -o pipefail; f="{}"
  d=$(basename "$(dirname "$f")"); hms=$(basename "$f" .pcap.zst); hms=${hms##*T}
  pre="$OUTROOT/$d/$hms"
  [ -e "$pre.done" ] && exit 0
  t0=$(date +%s.%N)
  rc=0
  zstd -dc < "$f" | nice -n 10 "$REPO/build/mdp3x" extract --sids "$SIDS" --ports "$PORTS" $XARGS --out "$pre" 2> "$pre.err" || rc=$?
  # Pack (delta + byte transpose, lossless) and compress right away to stay inside the 100 GB quota.
  # Read back with: zstd -dc X.book.pk.zst | build/mdp3x unpack
  if [ "$rc" = 0 ]; then
    for k in $KINDS; do
      rec=56; [ "$k" = mbo ] && rec=64
      nice -n 10 "$REPO/build/mdp3x" pack --rec $rec < "$pre.$k.bin" | nice -n 10 zstd -q -3 -f -o "$pre.$k.pk.zst" \
        && rm -f "$pre.$k.bin" || { rc=$?; break; }
    done
  fi
  t1=$(date +%s.%N)
  [ "$rc" = 0 ] && touch "$pre.done"
  printf "%s\t%.1f\t%s\t%s\n" "$d/$hms" "$(echo "$t1 - $t0" | bc)" "$(stat -L -c %s "$f")" "$rc" >> "$OUTROOT/log.tsv"
'
echo "$(date -u +%FT%TZ) done: $(find "$OUTROOT" -name "*.done" | wc -l) files complete" >&2
