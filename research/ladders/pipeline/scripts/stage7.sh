#!/bin/bash
# Stage 7, part 1 (run on the course VM from code5):
#   q   rebuild, run the known-answer tests, rerun the queue pass with the passive-fill fix (mdp3q counts an
#       order-level fill only when the order was the passive side and its book price was traded) into
#       stage7/qm (front months) and stage7/qr (E-mini RTY windows), then qreport -> stage7/qrep
#   x   micro / mini / standard contract list from the CME instrument definitions (template 54) of four weekend
#       files, and a full extraction (book, trade, snap, MBO) of those contracts for every date -> extract3
# Usage: setsid nohup scripts/stage7.sh > /student_work/$USER/stage7/driver.log 2>&1 &
set -uo pipefail
cd "$(dirname "$0")/.."
export TMPDIR=/student_work/$USER/tmp
W=/student_work/$USER; S6=$W/stage6; S7=$W/stage7; T=$W/tmp
mkdir -p "$S7"
log() { echo "$(date -u +%FT%TZ) $*"; }
DATES=$(ls /db_pcaps/glbx_pcaps | grep -E '^20250[234][0-9]{2}$')

log "build and tests"
bash scripts/build.sh || { log "ABORT build"; exit 1; }
python3 tests/test_mdp3q.py > "$S7/test_mdp3q.out" 2>&1 || { log "ABORT test_mdp3q"; exit 1; }
python3 tests/test_qreport.py > "$S7/test_qreport.out" 2>&1 || { log "ABORT test_qreport"; exit 1; }
tail -1 "$S7/test_mdp3q.out" "$S7/test_qreport.out"
md5sum src/mdp3q.c src/mdp3x.c analysis/qreport.py tests/test_mdp3q.py scripts/stage7.sh

(
  MODE=q P=12 scripts/stage6.sh "$S6/sids_v3.txt" "$S6/front_v3.tsv" "$W/extract2" "$W/extract_mbo" "$S7/qm" \
      "$S6/pairs.req" $DATES
  log "q main: $(ls "$S7"/qm/q/*.done | wc -l) dates, $(awk '$1 == "q" && $4 != 0' "$S7/qm/log.tsv" | wc -l) failed"
  GLBX=$T/glbx_rty MODE=q WARMUP=0 TAIL=0 P=12 scripts/stage6.sh "$S6/sids_rty.txt" "$S6/front_v3.tsv" \
      "$W/extract_rty" "$W/extract_rty" "$S7/qr" "$S6/pairs.req" $(ls "$T/glbx_rty")
  log "q rty: $(ls "$S7"/qr/q/*.done | wc -l) dates, $(awk '$1 == "q" && $4 != 0' "$S7/qr/log.tsv" | wc -l) failed"
  python3 analysis/qreport.py --sids "$S6/sids_v3.txt" --sids "$S6/sids_rty.txt" --front "$S6/front_v3.tsv" \
      --pairs-map "$S6/pairs.map.tsv" --grid "$W/analysis_v1/grid/grid.tsv" --grid-skip RTY --out "$S7/qrep" \
      "$S7/qm/q" "$S7/qr/q" && log "QREP_OK"
) > "$S7/q.log" 2>&1 &

(
  : > "$S7/secdef_more.tsv"
  for spec in 20250202:T120000 20250406:T114000 20250406:T120000; do
    d=${spec%%:*}; h=${spec##*:}
    f=$(ls /db_pcaps/glbx_pcaps/$d/*$h.pcap.zst 2>/dev/null | head -1)
    [ -n "$f" ] || { log "no file $d $h"; continue; }
    n0=$(wc -l < "$S7/secdef_more.tsv")
    zstd -dc < "$f" | "$T/mdp3x_ma" discover 2>/dev/null | awk -F'\t' '$1 == "D" && $3 == 54' >> "$S7/secdef_more.tsv"
    log "definitions from $f: $(( $(wc -l < "$S7/secdef_more.tsv") - n0 ))"
  done
  cat "$T/secdef54.tsv" "$S7/secdef_more.tsv" > "$S7/secdef_all.tsv"
  python3 - "$S7/secdef_all.tsv" "$S7/sids_micro.txt" "$S7/ports_micro.txt" <<'PY' || exit 1
import sys
# standard / E-mini / micro ladders; the standard legs already extracted (ES NQ M2K NIY GC MGC SI HG CL NG 6E 6J)
# stay in extract2 / extract_mbo
ASSETS = set("MES MNQ RTY YM MYM NKD MHG SIL QO 1OZ QI QC MCL QM MNG QG M6E E7 MJY J7 BTC MBT ETH MET".split())
src, out, ports_out = sys.argv[1:]
best = {}
for line in open(src):
    f = line.rstrip("\n").split("\t")
    if len(f) < 15 or f[0] != "D" or f[2] != "54" or f[7] != "FUT" or f[6] not in ASSETS:
        continue
    if not "202502" <= f[8] <= "202506":
        continue
    sid, upd = int(f[3]), int(f[14])
    if sid not in best or upd >= best[sid][0]:
        best[sid] = (upd, f)
ports = set()
with open(out, "w") as fo:
    fo.write("# sid  group  contract  tick_raw  display  note (asset:match_algorithm:port), from template 54\n")
    for sid, (upd, f) in sorted(best.items(), key=lambda kv: (kv[1][1][6], kv[1][1][8])):
        ma = f[15] if len(f) > 15 else "?"
        fo.write(f"{sid}  {f[5]}  {f[4]}  {float(f[9]):.9g}  {float(f[10]):.9g}  {f[6]}:{ma}:{f[1]}\n")
        ports.add(int(f[1]))
open(ports_out, "w").write(",".join(str(p) for p in sorted(ports)) + "\n")
print(f"{len(best)} contracts, ports {sorted(ports)}")
PY
  cat "$S7/sids_micro.txt"
  PORTS=$(cat "$S7/ports_micro.txt")
  DX=$(for d in $DATES; do ls /db_pcaps/glbx_pcaps/$d/*.pcap.zst > /dev/null 2>&1 && echo "$d"; done)
  GLBX=/db_pcaps/glbx_pcaps P=64 XARGS=--mbo KINDS="book trade snap mbo" \
      scripts/extract_days.sh "$S7/sids_micro.txt" "$PORTS" "$W/extract3" $DX
  log "extract3: $(find "$W/extract3" -name '*.done' | wc -l) files done, $(awk -F'\t' '$4 != 0' "$W/extract3/log.tsv" | wc -l) failed, $(du -sh "$W/extract3" | cut -f1)"
  touch "$W/extract3/ALL_DONE"
) > "$S7/x.log" 2>&1 &

wait
log "stage7 part 1 done"
