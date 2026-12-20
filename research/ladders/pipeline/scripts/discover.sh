#!/bin/bash
# Run `mdp3x discover` over pcap files in parallel.
# Usage: P=8 scripts/discover.sh OUTDIR FILE.pcap.zst...
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$1"; shift
mkdir -p "$OUT"
export TMPDIR="${TMPDIR:-/student_work/$USER/tmp}"
export REPO OUT
printf '%s\n' "$@" | xargs -P "${P:-8}" -I{} bash -c '
  set -o pipefail; f="{}"; b=$(basename "$f" .pcap.zst)
  zstd -dc < "$f" | nice -n 10 "$REPO/build/mdp3x" discover > "$OUT/$b.tsv" 2> "$OUT/$b.err"
'
echo "discover done: $(ls "$OUT"/*.tsv | wc -l) files in $OUT"
