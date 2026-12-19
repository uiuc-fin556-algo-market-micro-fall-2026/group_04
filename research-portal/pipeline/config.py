from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FETCH_START = '20250101'
FETCH_END = '20250430'
WINDOW_START = '2025-02-01'
WINDOW_END = '2025-04-30'


def pair(prefix, suffix, exchange, cme, china_unit, cme_unit, multiplier, vat=1.0, note=''):
    return dict(prefix=prefix, suffix=suffix, exchange=exchange, cme=cme,
                dominant=f'{prefix}.{suffix}', china_unit=china_unit, cme_unit=cme_unit,
                to_cme_usd=lambda rmb, fx: rmb * multiplier / fx, vat_factor=vat, note=note)


COMMODITIES = {
    'gold': pair('AU', 'SHF', 'SHFE', 'GC', 'RMB/g', 'USD/troy oz', 31.1034768),
    'silver': pair('AG', 'SHF', 'SHFE', 'SI', 'RMB/kg', 'USD/troy oz', 0.0311034768),
    'copper': pair('CU', 'SHF', 'SHFE', 'HG', 'RMB/mt', 'USD/lb', 1/2204.62262185,
                   1.13, 'China includes 13% VAT. Divide by 1.13 for ex-VAT comparisons.'),
    'crude': pair('SC', 'INE', 'INE', 'CL', 'RMB/bbl', 'USD/bbl', 1,
                  note='Bonded warehouse, VAT-exempt.'),
    'soybeans': pair('A', 'DCE', 'DCE', 'ZS', 'RMB/mt', 'USD/bu', 1/36.74371036,
                     note='DCE a is domestic non-GMO versus CBOT GMO ZS.'),
    'soymeal': pair('M', 'DCE', 'DCE', 'ZM', 'RMB/mt', 'USD/short ton', 0.90718474),
}


def convert_china_to_cme_usd(commodity_key: str, price_rmb: float, usdcny: float,
                             ex_vat: bool = False) -> float:
    cfg = COMMODITIES[commodity_key]
    return cfg['to_cme_usd'](price_rmb, usdcny) / (cfg['vat_factor'] if ex_vat else 1)
