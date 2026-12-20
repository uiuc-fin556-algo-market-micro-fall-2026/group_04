import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from . import analytics as a
from .config import COMMODITIES, ROOT, WINDOW_START, WINDOW_END

EXAMPLES = {
    'cme_ladder': dict(symbol='GCJ5', timestamp='2025-02-03T15:00:00Z',
                       bids=[[2800.0, 4]], asks=[[2800.1, 6]]),
    'cme_futures': dict(trade_date='2025-02-03', contract='GCJ5', settle_usd=2800., vol=50000, oi=90000),
    'cme_options': dict(trade_date='2025-02-03', atm_iv=.2, rv_20d=.18, total_vol=8000, total_oi=12000,
                        skew_buckets={'0.90':.24, '0.95':.22, '1.00':.2, '1.05':.19, '1.10':.21},
                        term_structure=[dict(expiry='GCJ5', maturity_date='2025-03-26', dte=51,
                                             atm_iv=.2, vol=8000, oi=12000)])
}


def ladder_preview():
    rows = []
    for tier, symbol, alpha, t, info, cs, ils, asia, europe, us, bias in [
        ('Full', 'GCJ5', -.03, -2.4, .64, .58, .72, 8200, 19400, 62100, .01),
        ('Mini', 'QOJ5', .14, 5.7, .09, .16, .05, 310, 820, 2140, -.06),
        ('Micro', 'MGCJ5', .08, 4.2, .27, .26, .23, 5600, 12800, 37600, .03),
    ]:
        rows.append(dict(EXAMPLES['cme_ladder'], symbol=symbol, tier=tier, alpha=alpha,
                         t_stat=t, IS=info, CS=cs, ILS=ils, midquote_bias=bias,
                         session_volume={'Asia':asia, 'Europe':europe, 'US':us}))
    return rows


def clean(value):
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, np.generic):
        return clean(value.item())
    if value is pd.NA or isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def load_vm(path, example):
    if not path.exists():
        return {}
    payload = json.loads(path.read_text())
    if payload.get('is_example_preview'):
        raise ValueError(f'{path.name} contains preview data')
    groups = payload['commodities']
    for key, rows in groups.items():
        if key not in COMMODITIES or not isinstance(rows, list):
            raise ValueError(f'Invalid commodity group in {path.name}')
        dates = set()
        for row in rows:
            if not example.keys() <= row.keys():
                raise ValueError(f'Missing fields in {path.name} for {key}')
            if 'trade_date' in example:
                d = row['trade_date']
                if d in dates or date.fromisoformat(d).isoformat() != d:
                    raise ValueError(f'Invalid or duplicate date in {path.name}')
                dates.add(d)
            if 'settle_usd' in row and not row['settle_usd'] > 0:
                raise ValueError('CME settlement must be positive')
    return groups


def summary(rows, fields):
    frame = pd.DataFrame(rows)
    result = {'sessions': len(rows)}
    if rows:
        result['means'] = frame[fields].mean().to_dict()
        result['liquidity_days'] = frame.liquidity_flag.value_counts().to_dict()
    return result


def option_report(rows):
    stats = summary(rows, ['atm_iv', 'skew_95_105', 'iv_rv_spread', 'total_vol', 'total_oi',
                           'active_strike_pct'])
    latest = rows[-1] if rows else {}
    spread = stats.get('means', {}).get('iv_rv_spread', np.nan)
    takeaway = 'Insufficient overlapping IV and realized volatility observations.'
    if math.isfinite(spread):
        takeaway = (f'ATM IV averaged {spread*100:+.2f} volatility points versus trailing realized '
                    'volatility. Check execution costs and expiry alignment before trading.')
    return dict(series=rows, summary=stats, trading_takeaway=takeaway,
                average_smile=pd.DataFrame([r['skew_buckets'] for r in rows]).mean().to_dict(),
                latest_date=latest.get('trade_date'), latest_smile=latest.get('skew_buckets'),
                latest_term_structure=latest.get('term_structure', []))


def main(root=ROOT):
    root = Path(root)
    raw, drop, out = root/'data/raw', root/'data/vm_dropin', root/'portal/data'
    out.mkdir(parents=True, exist_ok=True)

    def write(name, data, *, ensure_ascii=True):
        temp = out/(name+'.tmp')
        temp.write_text(json.dumps(clean(data), allow_nan=False, indent=2, ensure_ascii=ensure_ascii)+'\n')
        temp.replace(out/(name+'.json'))

    vm = {}
    for name, example in EXAMPLES.items():
        write(name+'.schema_example', dict(is_example_preview=True, commodities={'gold': ladder_preview() if name == 'cme_ladder' else [example]}))
        vm[name] = load_vm(drop/(name+'.json'), example)
    ladder = out/'cme_ladder.json'
    if not (drop/'cme_ladder.json').exists():
        ladder.unlink(missing_ok=True)
    else:
        write('cme_ladder', dict(commodities=vm['cme_ladder']), ensure_ascii=False)

    def read(name):
        df = pd.read_parquet(raw/(name+'.parquet'))
        return a.dated(df) if 'trade_date' in df else df

    daily, mapping, fx = map(read, ['china_futures', 'china_fut_mapping', 'fx_usdcny'])
    chain = a.option_chain(read('china_options_daily'), read('china_options_basic'), daily)
    futures, options = {}, {}
    for key, cfg in COMMODITIES.items():
        fut = a.futures(key, daily, mapping, fx)
        rows = a.window(fut).to_dict('records')
        futures[key] = dict(series=rows, summary=summary(rows, ['settle', 'settle_usd', 'rv_20d', 'vol', 'oi']))
        opts = a.options(key, chain, fut)
        options[key] = option_report([r for r in opts if WINDOW_START <= r['trade_date'] <= WINDOW_END])
        for name, china, report, merge in [
            ('cme_futures', fut.to_dict('records'), futures[key], a.merge_cme_futures),
            ('cme_options', opts, options[key], a.merge_cme_options)
        ]:
            if china and (other := vm[name].get(key)):
                report['cross_market'] = merge(china, other, cfg)
    write('futures', futures)
    write('options', options)
    write('manifest', dict(window_start=WINDOW_START, window_end=WINDOW_END,
                           fx_sources=fx.source.unique().tolist(),
                           vm_coverage={k: [c for c, rows in v.items() if rows] for k,v in vm.items()},
                           commodities={k:{f:v for f,v in cfg.items() if not callable(v)}
                                        for k,cfg in COMMODITIES.items()}))


if __name__ == '__main__':
    main()
