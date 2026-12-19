"""Contract multipliers and per-side fees for stage 6 (USD per contract per side, all-in retail estimate).

E-minis and other full-size contracts: 2.50 USD, as in stages 4-5. Micro contracts (M2K, MGC, MES, MNQ):
0.75 USD, an assumption (exchange + clearing + broker for micros is roughly a quarter to a third of the
full-size fee). Multipliers as strategies.MULT plus M2K 5, GC 100, MGC 10 (sids_v3 relabelling).
"""
from strategies import MULT as _MULT

MULT = dict(_MULT, M2K=5, MES=5, MNQ=2, GC=100, MGC=10)
MICROS = {"M2K", "MGC", "MES", "MNQ"}


def fee_usd(prod):
    return 0.75 if prod in MICROS else 2.50
