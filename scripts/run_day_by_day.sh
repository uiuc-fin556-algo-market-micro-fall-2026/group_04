#!/usr/bin/env bash
# Full-period run in bounded space: one calendar date at a time.
#
#   extract (previous evening from 21:00 UTC = the session reset) -> extract (the whole date)
#   -> build the date's 5-minute buckets -> delete the entries of older dates
#
# Why: after the VM reboot of 2026-12-05 /student_work was not mounted any more and the only large
# scratch space was the RAM disk (/dev/shm, 63 GB). A full ES extract over Feb-Apr is tens of GB of
# .npz, too much for a RAM disk; with this loop the entries on disk never exceed about two dates.
# It is resumable: run_all extract skips files whose .npz already exists, and a date whose Parquet
# and coverage JSON exist is not built again.
#
# Usage (from the repo root):
#   scripts/run_day_by_day.sh PY ROOT WORK FIRST LAST "SYMBOL:SID:TICK ..." [--ports "14310 ..."] [--workers N]
# e.g.
#   scripts/run_day_by_day.sh /dev/shm/jf/venv/bin/python /db_pcaps/glbx_pcaps /dev/shm/jf 20250203 20250430 \
#       "ESH5:5002:0.25 ESM5:4916:0.25" --ports 14310 --workers 24
#
# Calendar-date buckets: the Parquet of date D covers 00:00-23:50 UTC of D (buckets carry session
# labels; split a Globex trading day in the analysis, not here). Saturday is not built (Globex is
# closed from Friday 16:00 CT to Sunday 17:00 CT); Sunday is, because its last two UTC hours are the
# opening of the Monday trading day.
# When the entries of the whole period already exist, scripts/build_period.sh builds the dates in
# parallel without re-extracting.
set -euo pipefail
PY=$1; ROOT=$2; W=$3; FIRST=$4; LAST=$5; CONTRACTS=$6; shift 6
PORTS=14310; WORKERS=$(( $(nproc) / 8 ))
while [ $# -gt 0 ]; do
  case "$1" in
    --ports) PORTS=$2; shift 2 ;;
    --workers) WORKERS=$2; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
SIDS=""
for spec in $CONTRACTS; do rest=${spec#*:}; SIDS="$SIDS ${rest%%:*}"; done   # SYMBOL:SID:TICK -> the SecurityIDs
mkdir -p "$W/entries" "$W/buckets/daily" "$W/log"
log() { echo "$(date -u +%FT%TZ) $*"; }

date -d "${FIRST:0:4}-${FIRST:4:2}-${FIRST:6:2}" >/dev/null   # fail fast on a malformed date
date -d "${LAST:0:4}-${LAST:4:2}-${LAST:6:2}" >/dev/null

d=$FIRST
while [ "$d" -le "$LAST" ]; do
  iso="${d:0:4}-${d:4:2}-${d:6:2}"
  prev=$(date -u -d "$iso - 1 day" +%Y%m%d)
  dow=$(date -u -d "$iso" +%u)                                  # 6 = Saturday, 7 = Sunday
  t0=$SECONDS
  built=1
  for spec in $CONTRACTS; do
    [ -f "$W/buckets/daily/${spec%%:*}_${d}_${d}.parquet" ] || built=0
  done
  if [ "$built" = 1 ]; then
    log "date $d: buckets already built, skipping (the next date re-extracts only its warm-up)"
    d=$(date -u -d "$iso + 1 day" +%Y%m%d)
    continue
  fi
  log "date $d (prev $prev, weekday $dow): extract"
  "$PY" -m src.pipeline.run_all extract --root "$ROOT" --dates "$prev" --hour-from 2100 --out "$W/entries" \
      --sids $SIDS --ports $PORTS --workers "$WORKERS"
  "$PY" -m src.pipeline.run_all extract --root "$ROOT" --dates "$d" --out "$W/entries" \
      --sids $SIDS --ports $PORTS --workers "$WORKERS"
  if [ "$dow" -ne 6 ]; then
    log "date $d: build $CONTRACTS"
    "$PY" -m src.pipeline.run_all build --root "$ROOT" --entries "$W/entries" --dates "$d" \
        --contracts $CONTRACTS --out "$W/buckets/daily"
  else
    log "date $d: Saturday, no build"
  fi
  # keep only this date's entries (they are the next date's warm-up); JSON sidecars go with them
  find "$W/entries" -maxdepth 1 -type f -name 'dc3-glbx-a-*.*' ! -name "dc3-glbx-a-${d}T*" -delete
  log "date $d: done in $(( SECONDS - t0 )) s; entries on disk: $(ls "$W/entries" | wc -l) files, $(du -sh "$W/entries" | cut -f1)"
  d=$(date -u -d "$iso + 1 day" +%Y%m%d)
done
log "ALL DONE: $(ls "$W/buckets/daily" | wc -l) files in $W/buckets/daily"
