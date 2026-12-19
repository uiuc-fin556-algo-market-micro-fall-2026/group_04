import unittest,json,datetime as dt,struct,subprocess,math,ctypes
from pathlib import Path
from build import usd,dominant
from model import price,iv,smile

class TestPortal(unittest.TestCase):
    def test_wire(self):
        record=bytearray(32)
        struct.pack_into('<qiIIHBBB',record,0,28758000000000,0,19604,0,20123,2,0,54)
        msg=struct.pack('<5H',56,11,49,1,13)+bytes(11)+struct.pack('<HB',32,1)+record
        packet=bytearray(54)+msg
        packet[14]=69
        packet[23]=17
        struct.pack_into('>HH',packet,36,14360,len(packet)-34)
        raw=bytes.fromhex('4d3cb2a1')+bytes(28)+struct.pack('<II',len(packet),len(packet))+packet
        buf=ctypes.create_string_buffer(1000)
        n=ctypes.CDLL('libzstd.so.1').ZSTD_compress(buf,1000,raw,len(raw),1)
        line=subprocess.check_output(['./fast'],input=buf.raw[:n]).splitlines()[0]
        self.assertEqual(line,b'6 14360 19604 20123 28758000000000 0 2 0')
    def test_scaling(self):
        for root,raw,fac,v in zip('GC SI HG CL ZS ZM'.split(),[28758,33022,43535,7270,1075,3140],[8,6,5,7,9,8],[2875.8,33.022,4.3535,72.7,10.75,314]):
            self.assertEqual(usd(raw*10**9,10**fac,root),v)
    def test_dominant(self):
        self.assertEqual(dominant(['a','b'],{'a':1,'b':5,'a-b':10},{'a':4}),'b')
    def test_invert(self):
        for k in (95,100,105):
            side='P' if k<100 else 'C'
            p=price(100,k,7/365,.32,1 if side=='C' else -1)
            self.assertAlmostEqual(iv(100,k,7,p,side),.32)
            self.assertIsNone(iv(100,k,6,p,side))
            self.assertIsNone(iv(100,k,7,p,'P' if side=='C' else 'C'))
    def test_smile(self):
        self.assertEqual(list(smile({.9:.2,1.1:.4}).values()),[.2,.25,.3,.35,.4])
        self.assertIsNone(smile({1:.3})['0.90'])
    def test_schema(self):
        for typ in ('futures','options'):
            path=Path('out/cme_'+typ+'.json')
            self.assertLess(path.stat().st_size,5000000)
            data=json.loads(path.read_text(),parse_constant=self.fail)
            self.assertEqual(set(data),{'commodities'})
            self.assertEqual(len(data['commodities']),6)
            for name,rows in data['commodities'].items():
                dates=[dt.date.fromisoformat(r['trade_date']) for r in rows]
                self.assertTrue(rows)
                self.assertEqual(dates,sorted(set(dates)))
                for j,r in enumerate(rows):
                    if typ=='futures':
                        self.assertTrue({'trade_date','contract','settle_usd','vol','oi'}<=r.keys())
                        self.assertFalse(r.keys()-{'trade_date','contract','settle_usd','vol','oi','close_usd','open_usd'})
                        self.assertNotIn('-',r['contract'])
                        lo,hi={'gold':(2400,3700),'silver':(25,40),'copper':(3.5,6),'crude':(50,85),'soybeans':(9,12),'soymeal':(250,360)}[name]
                        for key in r:
                            if key.endswith('_usd'):self.assertTrue(lo<r[key]<hi,(r,key))
                        self.check_counts(r)
                    else:
                        self.assertEqual(set(r),set('trade_date atm_iv rv_20d total_vol total_oi skew_buckets term_structure'.split()))
                        self.check_counts(r,'total_')
                        self.assertEqual(set(r['skew_buckets']),set(smile({})))
                        self.assertEqual(r['atm_iv'],r['skew_buckets']['1.00'])
                        self.assertTrue(0<r['atm_iv']<1.5,r['trade_date'])
                        if j<20:self.assertIsNone(r['rv_20d'])
                        else:self.assertTrue(0<=r['rv_20d']<2)
                        prev=7
                        for t in r['term_structure']:
                            self.assertEqual(set(t),set('expiry maturity_date dte atm_iv vol oi'.split()))
                            self.assertGreaterEqual(t['dte'],prev)
                            prev=t['dte']
                            self.assertEqual((dt.date.fromisoformat(t['maturity_date'])-dates[j]).days,prev)
                            self.check_counts(t)
    def check_counts(self,r,prefix=''):
        for key in ('vol','oi'):
            x=r[prefix+key]
            self.assertTrue(type(x)==int and x>=0)
if __name__=='__main__':unittest.main()
