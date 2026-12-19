#!/bin/bash
# Stage 7 smoke run: the stage7b steps (ev -> pair -> mbo -> pairrep) on a few dates whose extract3 files
# (18 warm-up files of the previous date, the date, 1 tail file of the next date) are already complete,
# into stage7/smoke. Used to check pairs.tsv scaling (basis mean ~ 0) before the full run. Does not touch
# stage7/ev3, stage7/pair or stage7/mbo.
# Usage: scripts/stage7s.sh YYYYMMDD... > /student_work/$USER/stage7/smoke.log 2>&1
set -uo pipefail
cd "$(dirname "$0")/.."
export TMPDIR=/student_work/$USER/tmp
W=/student_work/$USER; S6=$W/stage6; S7=$W/stage7; EX3=$W/extract3; O=$S7/smoke
GLBX=/db_pcaps/glbx_pcaps
log() { echo "$(date -u +%FT%TZ) $*"; }
rel() { [ -d "$GLBX/$1" ] || return 0
        for f in "$GLBX/$1"/*.pcap.zst; do [ -e "$f" ] || continue; h=$(basename "$f" .pcap.zst); echo "$1/${h##*T}"; done; }
mkdir -p "$O/ev3" "$O/pair" "$O/mbo"
python3 analysis/pairs_build.py "$O/pairs.tsv" "$S6/sids_v3.txt" "$S7/sids_micro.txt" || { log "ABORT pairs_build"; exit 1; }
ok=()
for d in "$@"; do
  prev=$(date -u -d "$d -1 day" +%Y%m%d); next=$(date -u -d "$d +1 day" +%Y%m%d)
  mapfile -t Wp < <(rel "$prev" | tail -n 18); mapfile -t Dp < <(rel "$d"); mapfile -t Tp < <(rel "$next" | head -n 1)
  miss=0; for p in "${Wp[@]}" "${Dp[@]}" "${Tp[@]}"; do [ -e "$EX3/$p.done" ] || miss=$((miss + 1)); done
  if [ ${#Dp[@]} -eq 0 ] || [ $miss -gt 0 ]; then log "skip $d (${#Dp[@]} files, $miss not extracted)"; continue; fi
  ok+=("$d")
  full=(); for p in "${Wp[@]}" "${Dp[@]}" "${Tp[@]}"; do full+=("$EX3/$p"); done
  ( t0=$(date +%s)
    nice -n 10 build/mdp3book --sids "$S7/sids_micro.txt" --out "$O/ev3/$d" --warmup "${#Wp[@]}" --tail "${#Tp[@]}" \
        --events "${full[@]}" 2> "$O/ev3/$d.err"; rc=$?
    log "ev $d rc=$rc $(( $(date +%s) - t0 ))s"
    [ $rc = 0 ] || exit 1
    ev=(); [ -e "$S6/ev/$d.ev.zst" ] && ev+=("$S6/ev/$d.ev.zst"); ev+=("$O/ev3/$d.ev.zst")
    nice -n 10 build/pairlab --pairs "$O/pairs.tsv" --date "$d" --out "$O/pair/$d.tsv" "${ev[@]}" 2> "$O/pair/$d.err"
    log "pair $d rc=$?"
    files=(); for x in "$W/extract_mbo/$d"/*.mbo.pk.zst "$EX3/$d"/*.mbo.pk.zst; do [ -e "$x" ] && files+=("$x"); done
    nice -n 10 build/mbostat --sids "$S6/sids_v3.txt" --sids "$S7/sids_micro.txt" --date "$d" --out "$O/mbo/$d.tsv" \
        "${files[@]}" 2> "$O/mbo/$d.err"
    log "mbo $d rc=$?" ) &
done
wait
log "dates: ${ok[*]}"
python3 analysis/pairrep.py --pairs "$O/pairs.tsv" --out "$O/pairrep" --mbo-dir "$O/mbo" "$O"/pair/*.tsv \
    && log "SMOKE_OK"
