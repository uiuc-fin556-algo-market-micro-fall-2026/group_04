"""Repeat the calibrated Feb-Apr 2025 scan. Run from cme_futopt."""
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import subprocess
from data import prepare
from build import main

ROOT = Path('/db_pcaps/glbx_pcaps')
CACHE = Path('cache')
# Limit cache to statistics, selected definitions and first/last trade per ID.
STATS = r'''($1=="D" && ($3==54||$3==55))||($1~/^[6BC]$/ && $2~/^143(40|41|60|61|82|83)$/)'''
TRADES = r'''
/^[OTV] / {
    if ($1=="T" && !($2 in first)) first[$2]=$3
    a[$1" "$2]=$3
}
/^[BC] / {print}
END {
    for(i in first) print "F",i,first[i]
    for(i in a) print i,a[i]
}'''

def scan(item):
    key,seconds=item.split()
    is_stats=seconds=='stats'
    out=CACHE/(key+('.gz' if is_stats else '.px'))
    if out.exists():return
    path=ROOT/key[:8]/('dc3-glbx-a-'+key+'00.pcap.zst')
    filt=STATS if is_stats else TRADES
    cmd='./fast '+('605' if is_stats else str(int(seconds)))+" | awk '"+filt+"'"
    if is_stats:cmd+=' | gzip -1'
    tmp=out.with_suffix('.tmp')
    with path.open('rb') as src,tmp.open('wb') as dst:
        subprocess.run(['bash','-o','pipefail','-c',cmd],stdin=src,stdout=dst,check=True)
    tmp.replace(out)

if __name__=='__main__':
    if os.nice(0)<10:os.nice(10-os.nice(0))
    os.environ['TMPDIR']=str(Path.cwd())
    CACHE.mkdir(exist_ok=True)
    Path('out').mkdir(exist_ok=True)
    subprocess.run('gcc -O3 src/read.c -lzstd -o fast'.split(),check=True)
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(scan,Path('src/slices.txt').read_text().splitlines()))
    prepare()
    main()
