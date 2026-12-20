import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

from pipeline import analytics as a, fetch_china as fetch
from pipeline.build_portal_data import main, EXAMPLES, clean
from pipeline.merge_vm_data import refresh_cross_market
from pipeline.config import ROOT, COMMODITIES, convert_china_to_cme_usd as convert


class MathTests(unittest.TestCase):
    def test_units(self):
        factors = dict(gold=31.1034768, silver=31.1034768/1000, copper=1/2204.62262185,
                       crude=1, soybeans=1/36.74371036, soymeal=.90718474)
        for key, factor in factors.items():
            self.assertAlmostEqual(convert(key, 700, 7), 100*factor)
            self.assertAlmostEqual(convert(key, 700, 7, True), 100*factor/(1.13 if key=='copper' else 1))

    def test_aligned_closes(self):
        code = 'AU2506C105.SHF'
        day = '2025-04-01'
        basic = pd.DataFrame([dict(ts_code=code, maturity_date='20250501',
                                   exercise_price=105, call_put='C')])
        fut = pd.DataFrame([dict(ts_code='AU2506.SHF', trade_date=day, settle=100, close=103)])
        opts = pd.DataFrame([dict(ts_code=code, trade_date=day, vol=v,
                                  close=a.black76_price(103,105,30/365,.31,'C'),
                                  settle=a.black76_price(100,105,30/365,.2,'C')) for v in (1,0)])
        np.testing.assert_allclose(a.option_chain(opts,basic,fut).iv, [.31,.2])
        fut['close'] = 0
        np.testing.assert_allclose(a.option_chain(opts,basic,fut).iv, [.2,.2])

    def test_active_smile(self):
        g = pd.DataFrame(dict(otm=True, exercise_price=[90,95,100,105,110],
                              moneyness=a.BUCKETS, iv=[.3,.2,.4,.2,.3], vol=[1,1,0,1,1]))
        self.assertAlmostEqual(a.smile(g)[1]['1.00'], .2)
        g.loc[0,'vol'] = 0
        self.assertAlmostEqual(a.smile(g)[1]['1.00'], .4)

    def test_pricing(self):
        self.assertAlmostEqual(a.black76_price(100, 100, 1, .2, 'C', 0), 7.9655674554)
        for strike in [85, 100, 120]:
            for side in 'CP':
                price = a.black76_price(100, strike, .4, .32, side)
                self.assertLess(abs(a.solve_black76_iv(price, 100, strike, .4, side)-.32), 1e-5)
        for args in [(0,100,100,1), (1,0,100,1), (1,100,-1,1), (1,100,100,2/365),
                     (10,120,100,1), (200,100,100,1), (np.nan,100,100,1), (None,1,1,1)]:
            self.assertIsNone(a.solve_black76_iv(*args, 'C'))
        self.assertIsNone(a.solve_black76_iv(1, 100, 100, 1, 'X'))

    def test_zscore_ols(self):
        x = pd.Series(range(21))
        z = a.zscore(x)
        self.assertTrue(z.iloc[:19].isna().all())
        self.assertAlmostEqual(z.iloc[20], 9.5/np.std(range(20), ddof=1))
        self.assertTrue(a.zscore(x*0).isna().all())
        fit = a.regression(pd.Series([1,2,3,4]), pd.Series([2,4,5,9]))
        self.assertAlmostEqual(fit['beta'], 2.2)
        self.assertAlmostEqual(fit['r2'], 24.2/26)
        self.assertAlmostEqual(fit['t_stat'], 2.2/math.sqrt(.9/5))
        self.assertEqual(fit['hit_rate'], 1)
        self.assertIsNone(a.regression(x*0, x)['beta'])

    def test_lag_and_vat(self):
        dates = pd.date_range('2025-02-01', periods=25).strftime('%Y-%m-%d')
        us = np.sin(np.arange(25))*.01
        cn = np.roll(us, 1)*2
        china = [dict(trade_date=d, settle=p, settle_usd=113., vol=2, oi=3, liquidity_flag='thin')
                 for d,p in zip(dates, np.exp(cn.cumsum()))]
        cme = [dict(trade_date=d, settle_usd=p, vol=1, oi=0)
               for d,p in zip(dates, 100*np.exp(us.cumsum()))]
        result = a.merge_cme_futures(china, cme, COMMODITIES['copper'])
        self.assertAlmostEqual(result['lead_lag']['us_to_china']['beta'], 2)
        self.assertAlmostEqual(result['lead_lag']['china_to_us']['corr'], np.corrcoef(cn[1:], us[1:])[0,1])
        first = result['series'][0]
        self.assertAlmostEqual(first['basis_usd_ex_vat'], 0)
        self.assertEqual(first['basis_pct'], 13)
        self.assertEqual(first['vol_ratio'], 2)
        self.assertIsNone(clean(first['oi_ratio']))
        self.assertEqual(clean([np.nan, np.inf, -np.inf]), [None]*3)

    def test_opening_gaps(self):
        dates = pd.date_range('2025-02-05', periods=5).strftime('%Y-%m-%d')
        china = [dict(trade_date=d, settle=p, settle_usd=p, open=p-1, close=p,
                      vol=10, oi=20, liquidity_flag='liquid') for d,p in zip(dates,[10,11,14,13,16])]
        us = [dict(trade_date=d, settle_usd=p, open_usd=p+1, close_usd=p,
                   vol=10, oi=20) for d,p in zip(dates,[20,21,23,22,25])]
        lag = a.merge_cme_futures(china, us, COMMODITIES['gold'])['lead_lag']
        self.assertTrue(lag['opening_gaps'])
        np.testing.assert_allclose(lag['us_to_china']['scatter'][0], np.log([21/20,13/11]))
        np.testing.assert_allclose(lag['china_to_us']['scatter'][0], np.log([11/10,24/21]))
        self.assertEqual(lag['china_to_us']['n'], 3)

        # The next US open can occur on a China holiday.
        merged = a.merge_cme_futures(china[:2]+china[3:], us, COMMODITIES['gold'])
        np.testing.assert_allclose(merged['lead_lag']['china_to_us']['scatter'][0],
                                   np.log([11/10,24/21]))

        # Preserve China-only dates as gaps in all US and derived series.
        merged = clean(a.merge_cme_futures(china, us[:2]+us[3:], COMMODITIES['gold']))
        self.assertEqual([r['trade_date'] for r in merged['series']], list(dates))
        self.assertEqual(merged['lead_lag']['china_to_us']['n'], 1)
        for field in ('cme_settle_usd', 'vol_ratio', 'basis_pct', 'spread_zscore_20d'):
            self.assertIsNone(merged['series'][2][field])
        us[2].pop('open_usd')
        lag = a.merge_cme_futures(china, us, COMMODITIES['gold'])['lead_lag']
        self.assertEqual(lag['china_to_us']['n'], 2)

    def test_filters(self):
        for opts, codes in [(False, ['AU.SHF', 'A2505.DCE', 'SC2504.INE']),
                            (True, ['AU2504C576.SHF', 'A2505-C-3400.DCE', 'SC2504C670.INE', 'M2505-P-3350.DCE'])]:
            df = pd.DataFrame(dict(ts_code=codes+['AA2504.DCE','AU2504C576.DCE','A2504.SHF']))
            self.assertEqual(fetch.filtered(df, opts).ts_code.tolist(), codes)

    def test_source_policy(self):
        forbidden = 'data' + 'bento'
        for folder in ('pipeline', 'tests'):
            for path in (ROOT/folder).rglob('*'):
                if path.is_file() and '__pycache__' not in path.parts:
                    self.assertNotIn(forbidden, path.read_text().lower(), path.name)


class Integration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = self.root/'data/raw'
        self.drop = self.root/'data/vm_dropin'
        self.out = self.root/'portal/data'
        self.raw.mkdir(parents=True)
        self.drop.mkdir()
        self.dates = pd.bdate_range('2025-01-01', '2025-02-07').strftime('%Y-%m-%d')
        self.prices = 100*np.exp(.01*np.sin(np.arange(len(self.dates))))
        daily, opts, basic = [], [], []
        for d,p in zip(self.dates, self.prices):
            for contract, price, oi in [('AU2504.SHF',p,11000), ('AU2506.SHF',100.,20000), ('AU.SHF',1,50000)]:
                daily.append(dict(trade_date=d, ts_code=contract, settle=price, close=price,
                                  open=price, high=price, low=price, vol=6000, oi=oi))
            for month, expiry, volume in [('2506','20250520',400), ('2504','20250320',100)]:
                t = (pd.Timestamp(expiry)-pd.Timestamp(d)).days/365
                f = 100 if month=='2506' else p
                for k in (90,95,99,101,105,110):
                    side = 'P' if k < f else 'C'
                    code = f'AU{month}{side}{k}.SHF'
                    price = a.black76_price(f,k,t,.2+(100-k)*.001,side)
                    opts.append(dict(ts_code=code, trade_date=d, settle=np.nan if k==95 else price,
                                     close=price, vol=volume, oi=500))
                    basic.append(dict(ts_code=code, maturity_date=expiry, exercise_price=k, call_put=side))
        self.save('china_futures', daily)
        self.save('china_options_daily', opts)
        self.save('china_options_basic', basic)
        self.save('china_fut_mapping', dict(ts_code='AU.SHF', trade_date=self.dates[:-1], mapping_ts_code='AU2504.SHF'))
        self.save('fx_usdcny', dict(trade_date=[self.dates[0]], usdcny=[7.], source=['mock']))

    def save(self, name, rows):
        pd.DataFrame(rows).to_parquet(self.raw/(name+'.parquet'), index=False)

    def read(self, name):
        return json.loads((self.out/(name+'.json')).read_text(), parse_constant=self.fail)

    def test_build(self):
        for name, row in EXAMPLES.items():
            rows = [row] if name=='cme_ladder' else [dict(row, trade_date=d) for d in self.dates]
            (self.drop/(name+'.json')).write_text(json.dumps({'commodities':{'gold':rows}}))
        main(self.root)
        self.assertEqual(self.read('cme_ladder')['commodities']['gold'][0], EXAMPLES['cme_ladder'])
        self.assertEqual(self.read('manifest')['vm_coverage']['cme_options'], ['gold'])
        fut = self.read('futures')['gold']
        self.assertEqual(fut['summary']['sessions'], 5)
        first = fut['series'][0]
        self.assertEqual(first['trade_date'], '2025-02-03')
        self.assertEqual(first['dominant_contract'], 'AU2504.SHF')
        self.assertEqual(fut['series'][-1]['dominant_contract'], 'AU2506.SHF')
        self.assertAlmostEqual(first['rv_20d'], np.diff(np.log(self.prices[:24]))[-20:].std(ddof=1)*np.sqrt(252))
        self.assertIsNotNone(fut['cross_market']['series'][0]['spread_zscore_20d'])
        opt = self.read('options')['gold']
        self.assertAlmostEqual(opt['average_smile']['0.95'], .205)
        self.assertEqual(len(opt['latest_term_structure']), 2)
        row = opt['cross_market']['series'][0]
        self.assertEqual(row['front_expiry'], 'AU2506.SHF')
        self.assertAlmostEqual(row['skew_95_105'], .01)
        self.assertAlmostEqual(row['iv_diff'], 0)
        self.assertAlmostEqual(row['cme_iv_rv_spread'], .02)
        self.assertEqual(row['liquidity_flag'], 'liquid')
        self.assertEqual(row['active_strikes'], 12)
        for name in EXAMPLES:
            self.assertTrue(self.read(name+'.schema_example')['is_example_preview'])
            (self.drop/(name+'.json')).unlink()
        main(self.root)
        self.assertFalse((self.out/'cme_ladder.json').exists())
        self.assertNotIn('cross_market', self.read('options')['gold'])
        (self.drop/'cme_options.json').write_text(json.dumps(self.read('cme_options.schema_example')))
        with self.assertRaises(ValueError):
            main(self.root)

    def test_cross_only_refresh(self):
        # Reuse published sample inputs. No raw cache or network required.
        self.out.mkdir(parents=True)
        for kind in ('futures', 'options'):
            drop = 'cme_'+kind+'.json'
            (self.drop/drop).write_bytes((ROOT/'data/vm_dropin'/drop).read_bytes())
            report = kind+'.json'
            (self.out/report).write_bytes((ROOT/'portal/data'/report).read_bytes())
        refresh_cross_market(self.root)
        for kind in ('futures', 'options'):
            original = json.loads((ROOT/'portal/data'/(kind+'.json')).read_text())
            for key, report in self.read(kind).items():
                self.assertEqual(report['series'], original[key]['series'])
                cross = report['cross_market']['series']
                self.assertEqual(cross, original[key]['cross_market']['series'])
                self.assertEqual(len(cross), 60)
                self.assertEqual(sum(r.get('cme_vol', r.get('cme_total_vol')) is not None
                                     for r in cross), 54)
        (self.drop/'cme_options.json').unlink()
        with self.assertRaises(ValueError):
            refresh_cross_market(self.root)

    def test_requests_and_fallback(self):
        pro = Mock()
        pro.fx_daily.return_value = pd.DataFrame([dict(trade_date='20250102', bid_close=7., ask_close=7.2)])
        pro.fut_mapping.side_effect = lambda **kw: pd.DataFrame([
            dict(ts_code=kw['ts_code'], trade_date='20250102')])
        pro.fut_daily.side_effect = [TimeoutError(), pd.DataFrame(dict(ts_code=['AU2504.SHF', 'IF2504.CFX']))]
        pro.opt_daily.side_effect = [pd.DataFrame(dict(ts_code=[code])) for code in
                                     ('AU2504C576.SHF', 'SC2504C670.INE', 'A2505-C-3400.DCE')]
        pro.opt_basic.side_effect = lambda **kw: pd.DataFrame([kw])
        with patch('tushare.pro_api', return_value=pro), patch.object(fetch, 'os'), \
             patch.object(fetch.time, 'sleep'), patch.object(fetch.urllib.request, 'urlopen', side_effect=OSError):
            fetch.fetch(self.raw, refresh=True)
        pro.fx_daily.assert_called_once_with(ts_code='USDCNH.FXCM', start_date='20250101', end_date='20250505')
        self.assertAlmostEqual(pd.read_parquet(self.raw/'fx_usdcny.parquet').usdcny.iloc[0], 7.1)
        self.assertEqual(pro.fut_mapping.call_count, 6)
        self.assertEqual(pro.fut_daily.call_count, 2)
        pro.fut_daily.assert_called_with(trade_date='20250102')
        self.assertEqual([c.kwargs['exchange'] for c in pro.opt_daily.call_args_list], ['SHFE', 'INE', 'DCE'])
        self.assertEqual([c.kwargs['opt_code'] for c in pro.opt_basic.call_args_list],
                         ['OPAU2504.SHF', 'OPSC2504.INE', 'OPA2505.DCE'])

    def test_cached_fetch(self):
        with patch.object(fetch, 'call', side_effect=AssertionError):
            fetch.fetch(self.raw)


if __name__ == '__main__':
    unittest.main()
