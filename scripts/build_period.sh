#!/usr/bin/env bash
# Build the 5-minute buckets of many dates in parallel, from entry files that already exist.
#
#   scripts/build_period.sh PY ROOT ENTRIES OUT FIRST LAST "SYMBOL:SID:TICK ..." [--jobs N] [--extra "--flag value ..."]
# e.g.
#   scripts/build_period.sh /dev/shm/jf/venv/bin/python /db_pcaps/glbx_pcaps /dev/shm/jf/entries \
#       /dev/shm/jf/buckets/daily 20250203 20250430 "ESH5:5002:0.25 ESM5:4916:0.25" --jobs 6
#
# One `run_all build` per calendar date; each adds the previous evening's files as warm-up itself and
# learns the book from the first update (bootstrap "learn", the default - docs/decisions.md D15).
# Saturdays are skipped (Globex is closed from Friday 16:00 CT to Sunday 17:00 CT). A date whose Parquet
# files all exist is not built again, so the loop is resumable. scripts/sanity_check.py runs over
# everything at the end; its output is kept in OUT/log/sanity_all.txt.
#
# Calendar-date buckets: the Parquet of date D starts with the previous evening (the warm-up), so the
# analysis keeps only the buckets of D itself - scripts/front_month.py does that.
#
# Memory: a job holds its day's entries of one contract, the replay's ordering arrays and one flat event
# buffer - roughly 6 GB at the peak for a busy day of ES (16 M events). The script reads the memory that is
# available before it starts and never runs more jobs than that allows (6 GB each, 10 GB left alone),
# because the lab VM is shared. On 2026-12-06 sixteen parallel builds of the old replay (about 700 bytes an
# event, stored as Python lists) used up the memory of the 125 GB VM: the desktop session blacked out and
# the builds of several dates were killed.
# Time per date on the lab VM (2026-12-06): 4-7 min for a day of ESH5 (9-16 M book messages), 1-7 min for ESM5.
set -euo pipefail
PY=$1; ROOT=$2; ENTRIES=$3; OUT=$4; FIRST=$5; LAST=$6; CONTRACTS=$7; shift 7
JOBS=6; EXTRA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --jobs) JOBS=$2; shift 2 ;;
    --extra) EXTRA=$2; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
mkdir -p "$OUT/log"
log() { echo "$(date -u +%FT%TZ) $*"; }
avail_gb=$(awk '/^MemAvailable/ {print int($2 / 1048576)}' /proc/meminfo)
max_jobs=$(( (avail_gb - 10) / 6 ))
if [ "$max_jobs" -lt 1 ]; then
  log "only ${avail_gb} GB of memory available: not enough for one build (6 GB) plus 10 GB of headroom; not starting"
  exit 3
fi
if [ "$JOBS" -gt "$max_jobs" ]; then
  log "${avail_gb} GB of memory available: running $max_jobs jobs instead of $JOBS"
  JOBS=$max_jobs
fi
log "building $FIRST..$LAST for $CONTRACTS with $JOBS jobs (${avail_gb} GB available)"
date -d "${FIRST:0:4}-${FIRST:4:2}-${FIRST:6:2}" >/dev/null   # fail fast on a malformed date
date -d "${LAST:0:4}-${LAST:4:2}-${LAST:6:2}" >/dev/null

d=$FIRST
while [ "$d" -le "$LAST" ]; do
  iso="${d:0:4}-${d:4:2}-${d:6:2}"
  dow=$(date -u -d "$iso" +%u)                                  # 6 = Saturday, 7 = Sunday
  if [ "$dow" -eq 6 ]; then
    log "date $d: Saturday, Globex closed"
  else
    # Per contract: built (its Parquet exists, or the day's log holds its result line), no data (the log says
    # so for that contract - ESH5 after its expiry), or still to do. Only the contracts still to do are run,
    # so a rerun after a killed build does not repeat the contracts that made it.
    todo=""
    for spec in $CONTRACTS; do
      sym=${spec%%:*}
      lg="$OUT/log/build_$d.txt"
      if [ -f "$OUT/${sym}_${d}_${d}.parquet" ]; then
        :
      elif [ -f "$lg" ] && grep -q "run_all. ${sym}_${d}_${d}.parquet: {" "$lg"; then
        :
      elif [ -f "$lg" ] && grep -q "run_all. FAILED ${spec}: .*no book entries" "$lg"; then
        log "date $d: $sym has no entries (skipped)"
      else
        todo="$todo $spec"
      fi
    done
    if [ -z "$todo" ]; then
      log "date $d: already built"
    else
      while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n || true; done
      log "date $d: start ($todo )"
      ( "$PY" -m src.pipeline.run_all build --root "$ROOT" --entries "$ENTRIES" --dates "$d" \
          --contracts $todo --out "$OUT" $EXTRA >> "$OUT/log/build_$d.txt" 2>&1 \
        && log "date $d: done" || log "date $d: some contract failed, see $OUT/log/build_$d.txt" ) &
    fi
  fi
  d=$(date -u -d "$iso + 1 day" +%Y%m%d)
done
wait || true
log "ALL DONE: $(ls "$OUT"/*.parquet 2>/dev/null | wc -l) Parquet files in $OUT"
"$PY" scripts/sanity_check.py --parquet "$OUT"/*.parquet > "$OUT/log/sanity_all.txt" 2>&1 \
  && log "sanity_check: all hard checks passed, see $OUT/log/sanity_all.txt" \
  || log "sanity_check: HARD FAILURES, see $OUT/log/sanity_all.txt"
