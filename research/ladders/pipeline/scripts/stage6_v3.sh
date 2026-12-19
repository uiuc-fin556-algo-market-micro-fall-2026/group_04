#!/bin/bash
# Stage 6 driver with the v3 contract labels. The CME instrument definitions (template 54, weekend files
# 2025-03-02 and 2025-03-09) show that sids_v2g's "RTYH5/RTYM5" are the Micro Russell (M2K) and that its
# four "GC or MGC" IDs are two GC and two MGC contracts.
#
#   setup     sids_v3.txt (true contract names, checked against the definitions), sids_rty.txt (E-mini
#             RTY, from the definitions), front_v3.tsv (+ RTY rows mapped from M2K), pairs.req (GOLD -> GC)
#   branch 1  evlab rerun on the kept events (MODE=lab) -> evreport lab3 + ridge betas -> forecast pass
#             (MODE=ev2) -> evreport lab2
#   branch 2  after extract_mbo/ALL_DONE: queue pass over all dates; E-mini RTY extract on the pairs
#             windows (2 h before the day's first RTY request to 1 h after its last) -> RTY queue pass
#             -> qreport over both
#
# Usage (on the course VM): setsid nohup scripts/stage6_v3.sh > /student_work/$USER/stage6/driver_v3.log 2>&1 &
set -uo pipefail
cd "$(dirname "$0")/.."
export TMPDIR=/student_work/$USER/tmp
W=/student_work/$USER
S=$W/stage6
SIDS=$S/sids_v3.txt
RTYS=$S/sids_rty.txt
FRONT=$S/front_v3.tsv
FRONTEV=$S/front_v3_ev.tsv
EX2=$W/extract2
EXM=$W/extract_mbo
EXR=$W/extract_rty
SR=$W/stage6_rty
GR=$W/tmp/glbx_rty
GRID=$W/analysis_v1/grid
DEF=$W/tmp/secdef54.tsv
DATES=$(ls /db_pcaps/glbx_pcaps | grep -E '^20250[234][0-9]{2}$')
log() { echo "$(date -u +%FT%TZ) $*"; }
die() { log "ABORT: $*"; exit 1; }

log "setup"
awk 'BEGIN { m["42005649"] = "M2KH5"; m["42000774"] = "M2KM5"; m["19604"] = "GCJ5"; m["287"] = "GCM5"
             m["16654"] = "MGCJ5"; m["4119885"] = "MGCM5" }
     /^#/ || NF == 0 { print; next }
     ($1 in m) { $3 = m[$1]; $6 = "v3:template-54" }
     { print }' OFS='  ' "$W/sids_v2g.txt" > "$SIDS"
awk -F'\t' 'NR == FNR { sym[$4] = $5; grp[$4] = $6; next }
            /^#/ || NF == 0 { next }
            { split($0, a, /[ \t]+/)
              if (!(a[1] in sym)) print "no definition", a[1], a[3]
              else print (sym[a[1]] == a[3] ? "ok" : "MISMATCH"), a[1], a[3], "def", sym[a[1]], grp[a[1]] }' \
    "$DEF" "$SIDS" > "$S/sids_v3_check.txt"
log "sids_v3 vs definitions: $(cut -d' ' -f1 "$S/sids_v3_check.txt" | sort | uniq -c | tr '\n' ' ')"
grep MISMATCH "$S/sids_v3_check.txt"
awk -F'\t' '$4 == 42001620 || $4 == 42009162 { print $4 "  " $6 "  " $5 "  10  0.01  E-mini-RTY:template-54" }' "$DEF" \
    | sort -u > "$RTYS"
[ "$(grep -cE '  RTY[HM]5  ' "$RTYS")" = 2 ] || die "sids_rty: $(cat "$RTYS")"
cat "$RTYS"
python3 analysis/front_fix.py "$SIDS" "$W/analysis_v1/front.tsv" "$FRONT" \
    --alias M2K=RTY:42005649=42001620,42000774=42009162 "$S"/ev/*.bkt.tsv || die front_fix
grep -v $'^RTY\t' "$FRONT" > "$FRONTEV"
python3 analysis/pairs_req.py --alias GOLD=GC "$GRID/trades_selected.tsv" "$S/pairs" || die pairs_req
log "pairs requests by product: $(cut -d' ' -f2 "$S/pairs.req" | sort | uniq -c | tr '\n' ' ')"

(
  MODE=lab P=8 scripts/stage6.sh "$SIDS" "$FRONTEV" "$EX2" "$EXM" "$S" - $DATES
  log "lab pass: $(ls "$S"/ev/*.lab3.done | wc -l) dates, $(awk '$1 == "lab" && $4 != 0' "$S/log.tsv" | wc -l) failed"
  python3 analysis/evreport.py --sids "$SIDS" --suffix lab3 --beta-out "$S/beta3.txt" "$S/ev" "$S/evrep1" \
    || die "evreport 1"
  log "evreport 1 done"
  MODE=ev2 BETA="$S/beta3.txt" P=8 scripts/stage6.sh "$SIDS" "$FRONTEV" "$EX2" "$EXM" "$S" - $DATES
  log "ev2 pass: $(ls "$S"/ev/*.lab2.done | wc -l) dates, $(awk '$1 == "ev2" && $4 != 0' "$S/log.tsv" | wc -l) failed"
  python3 analysis/evreport.py --sids "$SIDS" --suffix lab2 "$S/ev" "$S/evrep2" || die "evreport 2"
  log "evreport 2 done"
) > "$S/driver_ev.log" 2>&1 &

(
  until [ -e "$EXM/ALL_DONE" ]; do sleep 60; done
  log "MBO extract done: $(find "$EXM" -name '*.done' | wc -l) files"
  rm -f "$S/q/20250304.done"          # smoke run with the v2g labels
  python3 - "$S/pairs.req" "$GR" <<'PY' || exit 1
import datetime as dt, glob, os, sys
req, root = sys.argv[1], sys.argv[2]
span = {}
for line in open(req):
    rid, prod, t, side = line.split()
    if prod != "RTY":
        continue
    t = int(t) / 1e9
    key = dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y%m%d")
    lo, hi = span.get(key, (t, t))
    span[key] = (min(lo, t), max(hi, t))
nf = 0
for key, (lo, hi) in sorted(span.items()):
    day0 = dt.datetime.strptime(key, "%Y%m%d").replace(tzinfo=dt.timezone.utc).timestamp()
    a, b = lo - 7200, hi + 3600
    os.makedirs(os.path.join(root, key), exist_ok=True)
    k = 0
    for f in sorted(glob.glob(f"/db_pcaps/glbx_pcaps/{key}/*.pcap.zst")):
        hms = os.path.basename(f)[: -len(".pcap.zst")].rsplit("T", 1)[1]
        t0 = day0 + int(hms[:2]) * 3600 + int(hms[2:4]) * 60 + int(hms[4:6])
        if t0 + 600 > a and t0 <= b:
            dst = os.path.join(root, key, os.path.basename(f))
            if not os.path.lexists(dst):
                os.symlink(f, dst)
            k += 1
    nf += k
    print(f"rty window {key} {(a - day0) / 3600:.2f}h-{(b - day0) / 3600:.2f}h UTC {k} files")
print(f"rty windows: {len(span)} dates, {nf} files")
PY
  DR=$(ls "$GR")
  ( GLBX="$GR" P=16 XARGS=--mbo KINDS="book trade snap mbo" scripts/extract_days.sh "$RTYS" 14318 "$EXR" $DR \
      && log "RTY extract done: $(find "$EXR" -name '*.done' | wc -l) files" ) &
  MODE=q P=12 scripts/stage6.sh "$SIDS" "$FRONT" "$EX2" "$EXM" "$S" "$S/pairs.req" $DATES
  log "q pass: $(ls "$S"/q/*.done | wc -l) dates, $(awk '$1 == "q" && $4 != 0' "$S/log.tsv" | wc -l) failed"
  wait
  GLBX="$GR" MODE=q WARMUP=0 TAIL=0 P=12 scripts/stage6.sh "$RTYS" "$FRONT" "$EXR" "$EXR" "$SR" "$S/pairs.req" $DR
  log "RTY q pass: $(ls "$SR"/q/*.done | wc -l) dates, $(awk '$1 == "q" && $4 != 0' "$SR/log.tsv" | wc -l) failed"
  python3 analysis/qreport.py --sids "$SIDS" --sids "$RTYS" --front "$FRONT" --pairs-map "$S/pairs.map.tsv" \
      --grid "$GRID/grid.tsv" --grid-skip RTY --out "$S/qrep" "$S/q" "$SR/q" || die qreport
  log "qreport done"
) > "$S/driver_q.log" 2>&1 &
wait
log "driver done"
