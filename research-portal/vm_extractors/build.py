from data import *
from model import iv,smile
import math,statistics,sys

def usd(px,factor,r):
    return round(px*factor/1e18/(100 if r=='ZS' else 1),9)
def dominant(ids,oi,vol):
    return max(ids,key=lambda i:(oi.get(i,0),vol.get(i,0)))
def stats(sample=False):
    s=defaultdict(lambda:defaultdict(dict))
    for path in sorted(cache.glob('*')):
        if path.suffix not in ('.gz','.px'):continue
        date=dt.datetime.strptime(path.name[:8],'%Y%m%d').date()
        if sample and path.name[:8] not in ('20250203','20250204','20250205'):continue
        h=path.name[9:13]
        if path.suffix=='.gz' and (path.stat().st_size>2000000 or h<'1300'):continue
        with (gzip.open(path,'rt') if path.suffix=='.gz' else path.open()) as fh:
            for line in fh:
                a=line.split()
                if a[0] in ('C','B','6'):
                    t,port,i,d,p,q,*_=a
                    if port not in ('14340','14341','14360','14361','14382','14383'):continue
                    if t=='6' and (int(p)<=0 or int(p)>=2**63-1):continue
                    if t!='6' and not 0<=int(q)<2**31-1:continue
                    s[day(d)][t][i]=int(p if t=='6' else q)
                elif a[0] in ('O','F') and h in ('2300','2200','2210','0100','0000'):
                    dst=date>=dt.date(2025,3,9)
                    night=h in (('2200','2210') if dst else ('2300',))
                    if not night and h!=('0000' if dst else '0100'):continue
                    target=date+dt.timedelta(days=int(night))
                    if night and date==dt.date(2025,2,16):target=dt.date(2025,2,18)
                    tag=a[0]+('night' if night else 'ag')
                    s[target][tag].setdefault(a[1],int(a[2]))
                elif a[0] in ('T','V') and h in ('2150','2050','1910','1810'):
                    s[date][a[0]+h[-2:]][a[1]]=int(a[2])
    return s

def options(date,r,a,fwd,contracts,rv):
    groups=defaultdict(list)
    total=[0,0]
    for i,(sid,name,side,factor,strike,maturity,*_) in contracts:
        d=(day(maturity)-date).days
        if d<0:continue
        vol,oi=a['B'].get(i,0),a['C'].get(i,0)
        total[0]+=vol
        total[1]+=oi
        if d<7 or not (i in a['6'] or vol or oi):continue
        g=groups[d,name]
        if not g:g.extend([0,0,{}])
        g[0]+=vol
        g[1]+=oi
        if sid not in fwd or i not in a['6']:continue
        f=fwd[sid]
        k=strike/(1e9 if r in ('GC','ZM') else 1e11)
        p=usd(a['6'][i],factor,r)
        v=iv(f,k,d,p,side)
        if v:g[2][k/f]=v
    terms=[]
    choices=[]
    for (d,name),(vol,oi,pts) in sorted(groups.items()):
        sk=smile(pts)
        terms.append(dict(expiry=name,maturity_date=str(date+dt.timedelta(days=d)),dte=d,atm_iv=sk['1.00'],vol=vol,oi=oi))
        if len(pts)>=4 and sk['1.00']:choices.append((vol,oi,-d,name,sk))
    sk=max(choices)[-1] if choices else smile({})
    return dict(trade_date=str(date),atm_iv=sk['1.00'],rv_20d=rv,total_vol=total[0],total_oi=total[1],skew_buckets=sk,term_structure=terms)

def main():
    last=None
    fs,os=defaultdict(list),defaultdict(list)
    s=stats('sample' in sys.argv)
    for date,a in sorted(s.items()):
        if date.month not in (2,3,4) or date.year!=2025 or not a['6']:continue
        print(date,len(a['6']),len(a['C']),flush=True)
        if 'audit' in sys.argv:continue
        if 'sample' in sys.argv and str(date)!='2025-02-04':continue
        if not a["C"]:continue
        stamp=(date-dt.timedelta(days=date.weekday()+1)).strftime('%Y%m%d')
        if stamp!=last:
            fut,opt=json.load(open(cache/(stamp+'.def')))
            chains=defaultdict(list)
            for i,v in opt.items():chains[fut[v[0]][0]].append((i,v))
            last=stamp
        for r,name in names.items():
            fwd={i:usd(a['6'][i],factor,r) for i,(root,sym,factor) in fut.items() if root==r and i in a['6']}
            if not fwd:continue
            i=dominant(fwd,a['C'],a['B'])
            if not a['C'].get(i):continue
            _,contract,factor=fut[i]
            rec=dict(trade_date=str(date),contract=contract,settle_usd=fwd[i],vol=a['B'].get(i,0),oi=a['C'][i])
            session='ag' if r in ('ZS','ZM') else 'night'
            for field,val in [('open_usd',a['O'+session].get(i,a['F'+session].get(i))),('close_usd',a['T10' if r in ('ZS','ZM') else 'T50'].get(i))]:
                if val and 0<val<2**63-1:rec[field]=usd(val,factor,r)
            fs[name].append(rec)
            prices=[x['settle_usd'] for x in fs[name][-21:]]
            rv=round(statistics.stdev(math.log(y/x) for x,y in zip(prices,prices[1:]))*math.sqrt(252),6) if len(prices)==21 else None
            o=options(date,r,a,fwd,chains[r],rv)
            if o['term_structure']:os[name].append(o)
            if 'sample' in sys.argv:print(rec,o['total_vol'],o['total_oi'],o['skew_buckets'],len(o['term_structure']))
    if len(sys.argv)==1:
        for n,obj in [('futures',fs),('options',os)]:
            Path('out/cme_'+n+'.json').write_text(json.dumps(dict(commodities=obj),allow_nan=False,separators=(',',':')))
if __name__=='__main__':main()
