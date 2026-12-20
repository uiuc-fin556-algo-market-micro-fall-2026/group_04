from math import exp, isfinite, log, sqrt
from typing import Optional

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.special import ndtr
from scipy.stats import linregress

from .config import COMMODITIES, WINDOW_START, WINDOW_END
from .fetch_china import OPTION

BUCKETS = (.90, .95, 1., 1.05, 1.10)


def black76_price(F, K, T, sigma, call_put, r=0.02):
    sign = {'C': 1, 'P': -1}[call_put.upper()]
    width = sigma * sqrt(T)
    if not width:
        return exp(-r*T) * max(sign*(F-K), 0)
    d1 = log(F/K)/width + width/2
    return sign * exp(-r*T) * (F*ndtr(sign*d1) - K*ndtr(sign*(d1-width)))


def solve_black76_iv(price, F, K, T, call_put, r=0.02) -> Optional[float]:
    try:
        if not all(map(isfinite, (price, F, K, T, r))) or min(F, K) <= 0 or T <= 2/365:
            return None
        if price <= black76_price(F, K, T, 0, call_put, r):
            return None
        return brentq(lambda s: black76_price(F, K, T, s, call_put, r)-price, 1e-4, 5.)
    except (ArithmeticError, ValueError, RuntimeError, TypeError, AttributeError, KeyError):
        return None


def dated(frame):
    return frame.assign(trade_date=pd.to_datetime(frame.trade_date.astype(str)).dt.strftime('%Y-%m-%d'))


def window(frame):
    return frame[frame.trade_date.between(WINDOW_START, WINDOW_END)]


def futures(key, daily, mapping, fx):
    cfg = COMMODITIES[key]
    pattern = cfg['prefix'] + r'\d{4}\.' + cfg['suffix']
    contracts = daily[daily.ts_code.str.fullmatch(pattern) & daily.settle.gt(0)]
    mapped = mapping[mapping.ts_code == cfg['dominant']][['trade_date', 'mapping_ts_code']]
    df = contracts.merge(mapped, how='left', on='trade_date')
    df['preferred'] = df.ts_code.eq(df.mapping_ts_code)
    df = df.sort_values(['trade_date', 'preferred', 'oi'], ascending=[True, False, False])
    df = df.drop_duplicates('trade_date').rename(columns={'ts_code': 'dominant_contract'})
    df = df[['trade_date', 'dominant_contract', 'open', 'high', 'low', 'close', 'settle', 'vol', 'oi']]
    rates = fx.set_index('trade_date').usdcny.sort_index()
    df['usdcny'] = rates.reindex(df.trade_date, method='ffill').to_numpy()
    for col in ('settle', 'close', 'open'):
        df[col+'_usd'] = cfg['to_cme_usd'](df[col], df.usdcny)
    if key == 'copper':
        df['settle_usd_ex_vat'] = df.settle_usd / cfg['vat_factor']
    df['log_ret'] = np.log(df.settle).diff()
    df['rv_20d'] = df.log_ret.rolling(20).std()*sqrt(252)
    for col in ('vol', 'oi'):
        df[col+'_20d_avg'] = df[col].rolling(20).mean()
    df['liquidity_flag'] = np.select([(df.vol >= 5000) & (df.oi >= 10000), df.vol >= 1000],
                                     ['liquid', 'thin'], 'illiquid')
    return df


def option_chain(daily, basic, underlying):
    parts = daily.ts_code.str.extract(OPTION)
    df = daily.assign(underlying=parts[0]+'.'+parts[1])
    fields = ['ts_code', 'maturity_date', 'exercise_price', 'call_put']
    df = df.merge(basic[fields].drop_duplicates('ts_code'), how='left', on='ts_code')
    prices = underlying[['trade_date', 'ts_code', 'settle', 'close']].rename(columns={'ts_code':'underlying', 'settle':'F', 'close':'fut_close'})
    df = df.merge(prices, on=['trade_date', 'underlying'], how='left', validate='many_to_one')
    expiry = pd.to_datetime(df.maturity_date.astype(str).str.replace(r'\.0$', '', regex=True), errors='coerce')
    df['maturity_date'] = expiry.dt.strftime('%Y-%m-%d')
    df['dte'] = (expiry - pd.to_datetime(df.trade_date)).dt.days
    df['T'] = df.dte/365
    # Keep the option and its own futures contract on the same marking basis.
    traded = df.vol.gt(0) & df.close.gt(0) & df.fut_close.gt(0)
    df['F'] = df.fut_close.where(traded, df.F)
    df['moneyness'] = df.exercise_price/df.F
    df['price'] = df.close.where(traded, df.settle)
    df['iv'] = [solve_black76_iv(x.price, x.F, x.exercise_price, x.T, x.call_put)
                for x in df.itertuples()]
    df['otm'] = df.call_put.eq(np.where(df.moneyness < 1, 'P', 'C'))
    return df


def smile(group):
    valid = group[group.otm & group.iv.notna()]
    active = valid[valid.vol.gt(0)]
    selected = active if active.exercise_price.nunique() >= 4 else valid
    curve = selected.groupby('moneyness').iv.mean()
    values = np.interp(BUCKETS, curve.index, curve.values, left=np.nan, right=np.nan) if len(curve) else [np.nan]*5
    return len(curve), dict(zip((f'{x:.2f}' for x in BUCKETS), values))


def options(key, chain, fut):
    rv = fut.set_index('trade_date').rv_20d
    cfg = COMMODITIES[key]
    subset = chain[chain.underlying.str.fullmatch(cfg['prefix']+r'\d{4}\.'+cfg['suffix'], na=False)]
    rows = []
    for date, day in subset.groupby('trade_date'):
        vol, active = day.vol.sum(), day.vol.gt(0).sum()
        flag = 'liquid' if vol >= 2000 and active >= 10 else 'thin' if vol >= 300 else 'illiquid'
        terms, candidates = [], []
        for (expiry, contract), group in day[day.dte >= 7].groupby(['maturity_date', 'underlying']):
            count, buckets = smile(group)
            term = dict(expiry=contract, maturity_date=expiry, dte=int(group.dte.iloc[0]),
                        atm_iv=buckets['1.00'], vol=group.vol.sum(), oi=group.oi.sum())
            terms.append(term)
            if count >= 4:
                candidates.append((term, buckets))
        front, buckets = max(candidates, key=lambda x: (x[0]['vol'], x[0]['oi']),
                             default=({}, {f'{x:.2f}': np.nan for x in BUCKETS}))
        atm = buckets['1.00']
        rows.append(dict(trade_date=date, front_expiry=front.get('expiry'), atm_iv=atm,
                         skew_buckets=buckets, skew_95_105=buckets['0.95']-buckets['1.05'],
                         term_structure=terms, iv_rv_spread=atm-rv.get(date, np.nan),
                         total_vol=vol, total_oi=day.oi.sum(), active_strikes=active,
                         total_strikes=len(day), active_strike_pct=100*active/len(day),
                         bid_ask_available=False, liquidity_flag=flag))
    return rows


def zscore(series):
    roll = series.rolling(20)
    return (series-roll.mean())/roll.std().replace(0, np.nan)


def regression(x, y):
    sample = pd.concat([x, y], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    a, b = sample.to_numpy().T
    result = dict(n=len(a), scatter=sample.values.tolist(), corr=None, beta=None, t_stat=None,
                  r2=None, hit_rate=float(np.mean(np.sign(a)==np.sign(b))) if len(a) else None)
    if len(a) >= 3 and np.ptp(a) and np.ptp(b):
        fit = linregress(a, b)
        result.update(corr=fit.rvalue, beta=fit.slope, r2=fit.rvalue**2,
                      t_stat=fit.slope/fit.stderr if fit.stderr else None)
    return result


def aligned(china, cme):
    left, right = pd.DataFrame(china), pd.DataFrame(cme)
    # Preserve integer contract counts when the left join introduces nulls.
    counts = {'vol', 'oi', 'total_vol', 'total_oi'}
    for col in counts.intersection(right.select_dtypes(include='integer')):
        right[col] = right[col].astype('Int64')
    return left.merge(right.add_prefix('cme_'), how='left', left_on='trade_date', right_on='cme_trade_date',
                      validate='one_to_one').sort_values('trade_date').drop(columns='cme_trade_date')


def liquidity(df, prefix=''):
    warnings = ['Contract counts differ in size and trading hours across venues.']
    for col in ('vol', 'oi'):
        other = df['cme_'+prefix+col]
        df[col+'_ratio'] = df[prefix+col]/other.where(other > 0)
        if other.fillna(0).le(0).any():
            warnings.append(f'Missing or zero CME {col} prevents some ratios.')
    if df.liquidity_flag.ne('liquid').any():
        warnings.append('Some China sessions have limited liquidity.')
    return warnings


def merge_cme_futures(china_series, cme_rows, commodity_cfg):
    df = aligned(china_series, cme_rows)
    df['basis_usd'] = df.settle_usd-df.cme_settle_usd
    if commodity_cfg['vat_factor'] != 1:
        df['basis_usd_ex_vat'] = df.settle_usd/commodity_cfg['vat_factor']-df.cme_settle_usd
    df['basis_pct'] = 100*df.basis_usd/df.cme_settle_usd
    # Keep the rolling window in matched observations. Missing dates stay blank.
    df['spread_zscore_20d'] = zscore(df.basis_usd.dropna())
    shown = window(df)
    z = shown.spread_zscore_20d
    # Regress opening gaps on the preceding market's close-to-close return.
    if {'cme_open_usd', 'cme_close_usd', 'open', 'close'} <= set(df):
        # Include US-only dates so China holidays don't skip an open. Retain
        # China-only dates as gaps rather than skipping a missing US capture.
        # Require both legs inside the sample, even with January warm-up rows.
        cme = window(pd.DataFrame(cme_rows)).set_index('trade_date')
        cme = cme.reindex(cme.index.union(shown.trade_date).sort_values())
        next_open = shown.trade_date.map(cme.open_usd.shift(-1))
        us_gap = np.log(next_open / shown.cme_close_usd)
        china_gap = np.log(shown.open / shown.close.shift())
        us_signal = shown.trade_date.map(np.log(cme.close_usd).diff().shift())
        china_signal = np.log(shown.close).diff()
        lag = dict(us_to_china=regression(us_signal, china_gap),
                   china_to_us=regression(china_signal, us_gap), opening_gaps=True)
    else:
        cn, us = np.log(shown.settle).diff(), np.log(shown.cme_settle_usd).diff()
        lag = dict(us_to_china=regression(us.shift(), cn), china_to_us=regression(cn, us))
    warnings = liquidity(df)
    return dict(series=window(df).to_dict('records'), lead_lag=lag, warnings=warnings,
                regimes=dict(above_2sigma=(z >= 2).sum(), below_minus_2sigma=(z <= -2).sum()))


def merge_cme_options(china_opt, cme_opt_rows, commodity_cfg):
    df = aligned(china_opt, cme_opt_rows)
    df['iv_diff'] = df.cme_atm_iv-df.atm_iv
    df['iv_diff_zscore_20d'] = zscore(df.iv_diff.dropna())
    df['cme_iv_rv_spread'] = df.cme_atm_iv-df.cme_rv_20d
    warnings = liquidity(df, 'total_')
    warnings.append('China lacks bid/ask quotes. Expiries and strike coverage may differ.')
    return dict(series=window(df).to_dict('records'), warnings=warnings)
