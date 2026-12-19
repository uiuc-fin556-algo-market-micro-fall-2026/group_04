#!/bin/bash
# Stage 7, part 2 (run on the course VM from code5 after part 1): contract-size ladders.
#   waits for extract3/ALL_DONE, builds, runs the pairlab/pairrep tests, then
#   ev    mdp3book --events on extract3 (micro / E-mini / standard contracts of sids_micro.txt), one job per
#         UTC date, warm-up 18 files of the previous date and 1 file of the next -> stage7/ev3/D.ev.zst
#   pair  pairlab on stage6/ev/D.ev.zst (standard legs of sids_v3) + stage7/ev3/D.ev.zst -> stage7/pair/D.tsv
#   mbo   mbostat on the MBO records of extract_mbo (sids_v3) and extract3 (sids_micro) -> stage7/mbo/D.tsv
#   rep   pairrep -> stage7/pairrep/summary.md
# Resumable (.done markers). Log: stage7/b.log; per-job log: stage7/blog.tsv (stage, date, seconds, exit code).
# Usage: setsid nohup scripts/stage7b.sh > /student_work/$USER/stage7/b.log 2>&1 < /dev/null &
set -uo pipefail
cd "$(dirname "$0")/.."
export TMPDIR=/student_work/$USER/tmp
W=/student_work/$USER; S6=$W/stage6; S7=$W/stage7; EX3=$W/extract3
GLBX=/db_pcaps/glbx_pcaps
log() { echo "$(date -u +%FT%TZ) $*"; }
while [ ! -e "$EX3/ALL_DONE" ]; do sleep 120; done
log "extract3 done: $(find "$EX3" -name '*.done' | wc -l) files, $(du -sh "$EX3" | cut -f1)"
bash scripts/build.sh || { log "ABORT build"; exit 1; }
python3 tests/test_pairlab.py > "$S7/test_pairlab.out" 2>&1 || { log "ABORT test_pairlab"; exit 1; }
python3 tests/test_pairrep.py > "$S7/test_pairrep.out" 2>&1 || { log "ABORT test_pairrep"; exit 1; }
python3 tests/test_mbostat.py > "$S7/test_mbostat.out" 2>&1 || { log "ABORT test_mbostat"; exit 1; }
tail -n 1 "$S7/test_pairlab.out"; tail -n 1 "$S7/test_pairrep.out"; tail -n 1 "$S7/test_mbostat.out"
md5sum src/pairlab.c src/mbostat.c analysis/pairrep.py analysis/pairs_build.py tests/test_pairlab.py tests/test_pairrep.py \
    tests/test_mbostat.py scripts/stage7b.sh
mkdir -p "$S7/ev3" "$S7/pair" "$S7/mbo"
DATES=$(ls "$GLBX" | grep -E '^20250[234][0-9]{2}$')
export REPO="$PWD" W S6 S7 EX3 GLBX
printf '%s\n' $DATES | xargs -P "${P_EV:-24}" -I{} bash -c '
  d="{}"
  [ -e "$S7/ev3/$d.done" ] && exit 0
  rel() { [ -d "$GLBX/$1" ] || return 0
          for f in "$GLBX/$1"/*.pcap.zst; do [ -e "$f" ] || continue; h=$(basename "$f" .pcap.zst); echo "$1/${h##*T}"; done; }
  prev=$(date -u -d "$d -1 day" +%Y%m%d); next=$(date -u -d "$d +1 day" +%Y%m%d)
  mapfile -t Wp < <(rel "$prev" | tail -n 18); mapfile -t Dp < <(rel "$d"); mapfile -t Tp < <(rel "$next" | head -n 1)
  [ ${#Dp[@]} -gt 0 ] || exit 0
  full=(); for p in "${Wp[@]}" "${Dp[@]}" "${Tp[@]}"; do full+=("$EX3/$p"); done
  t0=$(date +%s)
  if nice -n 10 "$REPO/build/mdp3book" --sids "$S7/sids_micro.txt" --out "$S7/ev3/$d" --warmup "${#Wp[@]}" \
        --tail "${#Tp[@]}" --events "${full[@]}" 2> "$S7/ev3/$d.err"; then rc=0; touch "$S7/ev3/$d.done"; else rc=$?; fi
  printf "ev\t%s\t%s\t%s\n" "$d" "$(( $(date +%s) - t0 ))" "$rc" >> "$S7/blog.tsv"
'
log "ev3: $(ls "$S7"/ev3/*.done 2>/dev/null | wc -l) dates, $(awk '$1 == "ev" && $4 != 0' "$S7/blog.tsv" | wc -l) failed, $(du -sh "$S7/ev3" | cut -f1)"
python3 analysis/pairs_build.py "$S7/pairs.tsv" "$S6/sids_v3.txt" "$S7/sids_micro.txt" || { log "ABORT pairs_build"; exit 1; }
cat "$S7/pairs.tsv"
printf '%s\n' $DATES | xargs -P "${P_PAIR:-12}" -I{} bash -c '
  d="{}"
  [ -e "$S7/pair/$d.done" ] && exit 0
  [ -e "$S7/ev3/$d.ev.zst" ] || exit 0
  ev=(); [ -e "$S6/ev/$d.ev.zst" ] && ev+=("$S6/ev/$d.ev.zst"); ev+=("$S7/ev3/$d.ev.zst")
  t0=$(date +%s)
  if nice -n 10 "$REPO/build/pairlab" --pairs "$S7/pairs.tsv" --date "$d" --out "$S7/pair/$d.tsv" "${ev[@]}" \
        2> "$S7/pair/$d.err"; then rc=0; touch "$S7/pair/$d.done"; else rc=$?; fi
  printf "pair\t%s\t%s\t%s\n" "$d" "$(( $(date +%s) - t0 ))" "$rc" >> "$S7/blog.tsv"
'
log "pair: $(ls "$S7"/pair/*.done 2>/dev/null | wc -l) dates, $(awk '$1 == "pair" && $4 != 0' "$S7/blog.tsv" | wc -l) failed"
printf '%s\n' $DATES | xargs -P "${P_MBO:-24}" -I{} bash -c '
  d="{}"
  [ -e "$S7/mbo/$d.done" ] && exit 0
  files=(); for x in "$W/extract_mbo/$d"/*.mbo.pk.zst "$EX3/$d"/*.mbo.pk.zst; do [ -e "$x" ] && files+=("$x"); done
  [ ${#files[@]} -gt 0 ] || exit 0
  t0=$(date +%s)
  if nice -n 10 "$REPO/build/mbostat" --sids "$S6/sids_v3.txt" --sids "$S7/sids_micro.txt" --date "$d" \
        --out "$S7/mbo/$d.tsv" "${files[@]}" 2> "$S7/mbo/$d.err"; then rc=0; touch "$S7/mbo/$d.done"; else rc=$?; fi
  printf "mbo\t%s\t%s\t%s\n" "$d" "$(( $(date +%s) - t0 ))" "$rc" >> "$S7/blog.tsv"
'
log "mbo: $(ls "$S7"/mbo/*.done 2>/dev/null | wc -l) dates, $(awk '$1 == "mbo" && $4 != 0' "$S7/blog.tsv" | wc -l) failed"
python3 analysis/pairrep.py --pairs "$S7/pairs.tsv" --out "$S7/pairrep" --mbo-dir "$S7/mbo" "$S7"/pair/*.tsv \
    && log "PAIRREP_OK"
log "stage7 part 2 done"
