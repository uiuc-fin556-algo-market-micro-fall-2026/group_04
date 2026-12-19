import gzip,datetime as dt,re,json
from pathlib import Path
from collections import defaultdict
cache=Path('cache')
epoch=dt.date(1970,1,1)
roots='GC SI HG CL ZS ZM'.split()
names=dict(zip(roots,'gold silver copper crude soybeans soymeal'.split()))
opts=dict(zip('OG SO HXE LO OZS OZM'.split(),roots))
def day(n):return epoch+dt.timedelta(days=int(n))
def prepare():
 fut,opt={},{}
 weekly={}
 for f in sorted(cache.glob('*.gz')):
  if f.stat().st_size<2000000 and f.name[9:11] not in ('13','12','11'):continue
  if f.name[9:11] not in ('11','12','13') or f.stat().st_size<300000:continue
  fut,opt=weekly.setdefault(f.name[:8],({},{}))
  for row in gzip.open(f,'rt'):
   if not row.startswith('D '):continue
   a=row.split()
   if a[2]=='54' and a[6] in roots and re.fullmatch(a[6]+'[FGHJKMNQUVXZ][0-9]',a[4]):
    fut[a[3]]=(a[6],a[4],int(a[7]))
   if a[2]=='55' and len(a)>=13 and (a[6]=='OG' or a[7] in opts) and a[-1].startswith('L') and a[5][0] in 'CP':
    maturity=next((int(x[3:])//86400000000000 for x in a if x.startswith('E7=')),None)
    if maturity:opt[a[3]]=(a[-1][1:],a[4],a[5][0],int(a[8]),int(a[9]),maturity,a[7],a[6])
 for stamp,(fut,opt) in weekly.items():
  if not fut:continue
  opt={i:v for i,v in opt.items() if v[0] in fut and (v[7]=='OG' and fut[v[0]][0]=='GC' or opts.get(v[6])==fut[v[0]][0])}
  print(stamp,len(fut),len(opt),flush=True)
  json.dump([fut,opt],open(cache/(stamp+'.def'),'w'))
if __name__=='__main__':prepare()
