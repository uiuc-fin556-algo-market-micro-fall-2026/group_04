#!/bin/bash
# Stage 6: event-clock study (mdp3book --events + evlab) and MBO queue simulation (mdp3q), one job per
# UTC date, resumable (.done markers). Warm-up and tail prefixes as in book_days.sh.
#
# Usage: P=12 MODE=ev|lab|ev2|q|both [BETA=beta.txt] [WARMUP=18] [TAIL=1]
#        scripts/stage6.sh SIDS FRONT EXTRACT2 EXTRACT_MBO OUTROOT REQ|- YYYYMMDD...
#   ev    mdp3book --events -> OUT/ev/D.ev.zst, evlab -> OUT/ev/D.lab.tsv
#   lab   evlab only, on the kept events, with this SIDS/FRONT (relabelled config) -> OUT/ev/D.lab3.tsv
#   ev2   evlab again with --beta BETA on the kept events -> OUT/ev/D.lab2.tsv
#   q     mdp3q -> OUT/q/D.{ph,q,ice}.tsv (REQ = request file for mdp3q --req, or -)
#   both  ev then q
# WARMUP = files of the previous date replayed first (state only), TAIL = files of the next date appended
# (for orders resting past midnight); 0 for a GLBX directory that holds only part of each day.
# Log: OUT/log.tsv (stage, date, seconds, exit code).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
abs() { echo "$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"; }
SIDS="$(abs "$1")"; FRONT="$(abs "$2")"; EX2="$3"; EXM="$4"; OUT="$5"; REQ="$6"; shift 6
[ "$REQ" = - ] || REQ="$(abs "$REQ")"
[ -z "${BETA:-}" ] || BETA="$(abs "$BETA")"
GLBX="${GLBX:-/db_pcaps/glbx_pcaps}"
export TMPDIR="${TMPDIR:-/student_work/$USER/tmp}"
mkdir -p "$OUT/ev" "$OUT/q" "$TMPDIR"
export REPO SIDS FRONT EX2 EXM OUT REQ GLBX MODE="${MODE:-both}" WARMUP="${WARMUP:-18}" TAIL="${TAIL:-1}" BETA="${BETA:-}"
echo "$(date -u +%FT%TZ) stage6 start: $# dates, P=${P:-12}, mode=$MODE" >&2
printf '%s\n' "$@" | xargs -P "${P:-12}" -I{} bash -c '
  d="{}"
  rel() { [ -d "$GLBX/$1" ] || return 0
          for f in "$GLBX/$1"/*.pcap.zst; do [ -e "$f" ] || continue; h=$(basename "$f" .pcap.zst); echo "$1/${h##*T}"; done; }
  prev=$(date -u -d "$d -1 day" +%Y%m%d); next=$(date -u -d "$d +1 day" +%Y%m%d)
  mapfile -t W < <(rel "$prev" | tail -n "$WARMUP")
  mapfile -t D < <(rel "$d")
  mapfile -t T < <(rel "$next" | head -n "$TAIL")
  [ ${#D[@]} -gt 0 ] || exit 0
  log() { printf "%s\t%s\t%s\t%s\n" "$1" "$d" "$(( $(date +%s) - $2 ))" "$3" >> "$OUT/log.tsv"; }
  if { [ "$MODE" = ev ] || [ "$MODE" = both ]; } && [ ! -e "$OUT/ev/$d.lab.done" ]; then
    t0=$(date +%s); full=()
    for p in "${W[@]}" "${D[@]}" "${T[@]}"; do full+=("$EX2/$p"); done
    if nice -n 10 "$REPO/build/mdp3book" --sids "$SIDS" --out "$OUT/ev/$d" --warmup "${#W[@]}" --tail "${#T[@]}" \
          --events "${full[@]}" 2> "$OUT/ev/$d.err" \
       && nice -n 10 "$REPO/build/evlab" --cfg "$SIDS" --front "$FRONT" --date "$d" --ev "$OUT/ev/$d.ev.zst" \
          --out "$OUT/ev/$d.lab.tsv" 2>> "$OUT/ev/$d.err"; then rc=0; touch "$OUT/ev/$d.lab.done"; else rc=$?; fi
    log ev "$t0" "$rc"
  fi
  if [ "$MODE" = lab ] && [ -e "$OUT/ev/$d.ev.zst" ] && [ ! -e "$OUT/ev/$d.lab3.done" ]; then
    t0=$(date +%s)
    if nice -n 10 "$REPO/build/evlab" --cfg "$SIDS" --front "$FRONT" --date "$d" --ev "$OUT/ev/$d.ev.zst" \
          --out "$OUT/ev/$d.lab3.tsv" 2>> "$OUT/ev/$d.err"; then rc=0; touch "$OUT/ev/$d.lab3.done"; else rc=$?; fi
    log lab "$t0" "$rc"
  fi
  if [ "$MODE" = ev2 ] && [ -e "$OUT/ev/$d.ev.zst" ] && [ ! -e "$OUT/ev/$d.lab2.done" ]; then
    t0=$(date +%s)
    if nice -n 10 "$REPO/build/evlab" --cfg "$SIDS" --front "$FRONT" --date "$d" --ev "$OUT/ev/$d.ev.zst" \
          --beta "$BETA" --out "$OUT/ev/$d.lab2.tsv" 2>> "$OUT/ev/$d.err"; then rc=0; touch "$OUT/ev/$d.lab2.done"; else rc=$?; fi
    log ev2 "$t0" "$rc"
  fi
  if { [ "$MODE" = q ] || [ "$MODE" = both ]; } && [ ! -e "$OUT/q/$d.done" ]; then
    t0=$(date +%s); req=()
    [ "$REQ" = - ] || req=(--req "$REQ")
    if nice -n 10 "$REPO/build/mdp3q" --sids "$SIDS" --front "$FRONT" --date "$d" --book-dir "$EX2" --mbo-dir "$EXM" \
          --out "$OUT/q/$d" --warmup "${#W[@]}" "${req[@]}" "${W[@]}" "${D[@]}" "${T[@]}" 2> "$OUT/q/$d.err"; then
      rc=0; touch "$OUT/q/$d.done"; else rc=$?; fi
    log q "$t0" "$rc"
  fi
'
echo "$(date -u +%FT%TZ) stage6 done" >&2
