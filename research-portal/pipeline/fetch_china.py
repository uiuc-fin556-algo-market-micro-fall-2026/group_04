import argparse
import contextlib
import io
import json
import os
import time
import urllib.request

import pandas as pd

from .config import COMMODITIES, FETCH_START, FETCH_END, ROOT

URL = 'https://api.frankfurter.dev/v1/2025-01-01..2025-05-05?base=USD&symbols=CNY'
OPTION = r'^([A-Z]+[0-9]{4})-?[CP]-?[0-9.]+\.([A-Z]+)$'


def call(method, **kwargs):
    for attempt in range(3):
        time.sleep(0.04)
        try:
            # The SDK may print transport errors containing connection details.
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result = method(**kwargs)
            if result is not None:
                return result
        except Exception:
            pass
        time.sleep(2**attempt)
    raise RuntimeError('Market data request failed after three attempts')


def fx(pro):
    try:
        with urllib.request.urlopen(URL, timeout=20) as response:
            rates = json.load(response)['rates']
        frame = pd.DataFrame([(d, float(v['CNY']), 'ECB') for d, v in rates.items()],
                             columns=['trade_date', 'usdcny', 'source'])
        if not frame.empty and frame.usdcny.gt(0).all():
            return frame.sort_values('trade_date')
    except Exception:
        pass
    df = call(pro.fx_daily, ts_code='USDCNH.FXCM', start_date=FETCH_START, end_date='20250505')
    return pd.DataFrame(dict(trade_date=pd.to_datetime(df.trade_date.astype(str)).dt.strftime('%Y-%m-%d'),
                             usdcny=(df.bid_close + df.ask_close)/2, source='Tushare offshore CNH'))


def filtered(df, options=False):
    if df.empty:
        return df
    middle = r'[0-9]{4}-?[CP]-?[0-9.]+' if options else r'(?:[0-9]{4})?'
    pattern = '|'.join(c['prefix'] + middle + r'\.' + c['suffix'] for c in COMMODITIES.values())
    return df[df.ts_code.str.fullmatch(pattern, na=False)]


def fetch(raw, refresh=False):
    raw.mkdir(parents=True, exist_ok=True)
    pro = None

    def cached(name, producer):
        nonlocal pro
        path = raw / (name + '.parquet')
        if path.exists() and not refresh:
            return pd.read_parquet(path)
        if pro is None:
            import tushare
            token = os.environ['TUSHARE_TOKEN']
            pro = tushare.pro_api(token)
            if proxy := os.environ.get('TUSHARE_PROXY_URL'):
                pro._DataApi__token = token
                pro._DataApi__http_url = proxy
        frame = producer()
        if frame.empty:
            raise ValueError(f'Empty result for {name}')
        temp = path.with_suffix('.tmp')
        frame.to_parquet(temp, index=False)
        temp.replace(path)
        return frame

    cached('fx_usdcny', lambda: fx(pro))
    mapping = cached('china_fut_mapping', lambda: pd.concat([
        call(pro.fut_mapping, ts_code=c['dominant'], start_date=FETCH_START, end_date=FETCH_END)
        for c in COMMODITIES.values()], ignore_index=True))
    dates = sorted(pd.to_datetime(mapping.trade_date.astype(str)).dt.strftime('%Y%m%d').unique())
    cached('china_futures', lambda: pd.concat([
        filtered(call(pro.fut_daily, trade_date=d)) for d in dates], ignore_index=True))
    options = cached('china_options_daily', lambda: pd.concat([
        filtered(call(pro.opt_daily, trade_date=d, exchange=ex), True)
        for d in dates for ex in ('SHFE', 'INE', 'DCE')], ignore_index=True))
    parts = options.ts_code.str.extract(OPTION)
    codes = ('OP' + parts[0] + '.' + parts[1]).dropna().unique()
    cached('china_options_basic', lambda: pd.concat([
        call(pro.opt_basic, opt_code=code) for code in codes], ignore_index=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--refresh', action='store_true')
    try:
        fetch(ROOT / 'data/raw', parser.parse_args().refresh)
    except Exception:
        raise SystemExit('Fetch failed. Check credentials, connectivity and parquet caches.') from None


if __name__ == '__main__':
    main()
