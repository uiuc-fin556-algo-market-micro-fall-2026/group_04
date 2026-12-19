#!/bin/bash
# Stage 8 (run on the course VM from code5): robustness runs and statistics for the paper.
#   build + tests (pairlab, paperstats)
#   check  the new pairlab without --window must reproduce stage7/pair/$CHECK_DATE.tsv byte for byte
#   rth    pairlab --window 0830-1500 --vecm-only (L = 20)  -> stage8/rth/D.gK.tsv
#   l40    pairlab --lags 40 --vecm-only                    -> stage8/l40/D.gK.tsv
#          one job per UTC date and group of underlyings (groups keep memory per job small; a SID belongs to one
#          group only, so rows of different groups never add up)
#   stats  analysis/paperstats.py -> stage8/paper/ (paper_stats.md, days.tsv, series.tsv)
# Resumable (.done markers). Log: stage8/run.log; per-job log: stage8/jobs.tsv (variant, date, group, s, rc).
# Usage: setsid nohup scripts/stage8.sh > /student_work/$USER/stage8/run.log 2>&1 < /dev/null &
set -uo pipefail
cd "$(dirname "$0")/.."
export TMPDIR=/student_work/$USER/tmp
W=/student_work/$USER; S6=$W/stage6; S7=$W/stage7; S8=$W/stage8
CHECK_DATE=${CHECK_DATE:-20250304}
log() { echo "$(date -u +%FT%TZ) $*"; }
mkdir -p "$S8/rth" "$S8/l40" "$S8/paper" "$S8/groups" "$S8/check"
bash scripts/build.sh || { log "ABORT build"; exit 1; }
python3 tests/test_pairlab.py > "$S8/test_pairlab.out" 2>&1 || { log "ABORT test_pairlab"; exit 1; }
python3 tests/test_paperstats.py > "$S8/test_paperstats.out" 2>&1 || { log "ABORT test_paperstats"; exit 1; }
tail -n 1 "$S8/test_pairlab.out"; tail -n 1 "$S8/test_paperstats.out"
md5sum src/pairlab.c analysis/paperstats.py analysis/pairrep.py tests/test_pairlab.py tests/test_paperstats.py \
    scripts/stage8.sh

# groups of underlyings
grp() { case "$1" in NQ) echo 1;; ES) echo 2;; RTY|YM|BTC|ETH) echo 3;; GC|SI|HG) echo 4;; *) echo 5;; esac; }
rm -f "$S8"/groups/g*.tsv
while read -r name rest; do
    case "$name" in ''|\#*) continue;; esac
    u=${name%%-*}
    echo "$name $rest" >> "$S8/groups/g$(grp "$u").tsv"
done < "$S7/pairs.tsv"
for g in "$S8"/groups/g*.tsv; do echo "$(basename "$g"): $(awk '{print $1}' "$g" | tr '\n' ' ')"; done
dup=$(for g in "$S8"/groups/g*.tsv; do awk '{print $2; print $3}' "$g" | sort -u; done | sort | uniq -d | wc -l)
[ "$dup" -eq 0 ] || { log "ABORT a SecurityID is in two groups"; exit 1; }
[ "$(cat "$S8"/groups/g*.tsv | wc -l)" -eq "$(grep -cvE '^(#|$)' "$S7/pairs.tsv")" ] || { log "ABORT groups lose pairs"; exit 1; }

evs() { local d=$1; [ -e "$S6/ev/$d.ev.zst" ] && echo "$S6/ev/$d.ev.zst"; echo "$S7/ev3/$d.ev.zst"; }

# regression check on real data: no window, all pairs, L = 20 -> identical to stage 7
if [ ! -e "$S8/check/ok" ]; then
    mapfile -t E < <(evs "$CHECK_DATE")
    nice -n 10 build/pairlab --pairs "$S7/pairs.tsv" --date "$CHECK_DATE" --out "$S8/check/$CHECK_DATE.tsv" "${E[@]}" \
        2> "$S8/check/$CHECK_DATE.err" || { log "ABORT check run failed"; exit 1; }
    if cmp -s "$S8/check/$CHECK_DATE.tsv" "$S7/pair/$CHECK_DATE.tsv"; then
        log "CHECK_IDENTICAL $CHECK_DATE"; touch "$S8/check/ok"; rm -f "$S8/check/$CHECK_DATE.tsv"
    else
        log "ABORT CHECK_DIFF $CHECK_DATE"; exit 1
    fi
fi

DATES=$(ls "$S7/pair" | sed -n 's/^\([0-9]\{8\}\)\.done$/\1/p')
export REPO="$PWD" S6 S7 S8
job() {
    local v=$1 d=$2 g=$3 opt=()
    [ -e "$S8/$v/$d.g$g.done" ] && return 0
    [ -s "$S8/groups/g$g.tsv" ] || return 0
    case $v in rth) opt=(--window 0830-1500 --vecm-only);; l40) opt=(--lags 40 --vecm-only);; esac
    local ev=(); [ -e "$S6/ev/$d.ev.zst" ] && ev+=("$S6/ev/$d.ev.zst"); ev+=("$S7/ev3/$d.ev.zst")
    local t0=$(date +%s) rc
    if nice -n 10 "$REPO/build/pairlab" --pairs "$S8/groups/g$g.tsv" --date "$d" --out "$S8/$v/$d.g$g.tsv" "${opt[@]}" \
          "${ev[@]}" 2> "$S8/$v/$d.g$g.err"; then rc=0; touch "$S8/$v/$d.g$g.done"; else rc=$?; fi
    printf "%s\t%s\t%s\t%s\t%s\n" "$v" "$d" "$g" "$(( $(date +%s) - t0 ))" "$rc" >> "$S8/jobs.tsv"
}
export -f job
# longest jobs first: l40 of the index groups, then the rest
{ for g in 1 2; do for d in $DATES; do echo "l40 $d $g"; done; done
  for g in 3 4 5; do for d in $DATES; do echo "l40 $d $g"; done; done
  for g in 1 2 3 4 5; do for d in $DATES; do echo "rth $d $g"; done; done; } \
    | xargs -P "${P8:-24}" -L 1 bash -c 'job "$0" "$1" "$2"'
nr=$(ls "$S8"/rth/*.done 2>/dev/null | wc -l); nl=$(ls "$S8"/l40/*.done 2>/dev/null | wc -l)
nf=$(awk '$5 != 0' "$S8/jobs.tsv" | wc -l)
log "rth $nr jobs, l40 $nl jobs, $nf failed"
python3 analysis/paperstats.py --pairs "$S7/pairs.tsv" --base "$S7/pair" --rth "$S8/rth" --l40 "$S8/l40" \
    --check-days "$S7/pairrep" --out "$S8/paper" --workers 24 && log "PAPERSTATS_OK"
log "stage8 done"
