"""Deterministic artificial bars for offline testing only."""
import numpy as np
import pandas as pd

from .data import universe


def demo_data(stocks, start, end, *, indices=(), benchmark="沪深300", warmup=120):
    names, refs = universe(stocks, indices, benchmark)
    days = pd.bdate_range(start, end)
    if not len(days):
        raise ValueError("模拟区间没有工作日")
    before = pd.bdate_range(end=days[0], periods=warmup+1)[:-1]
    dates = before.append(days)
    t = np.arange(len(dates))
    data = {}
    for i, s in enumerate(names+refs):
        base = 10+i if s in names else 3000
        rng = np.random.default_rng(int(s[:6]) + (1 if s.endswith("SH") else 2))
        returns = rng.normal(0.00015, .014 if s in names else .009, len(t))
        close = np.round(base*np.exp(np.cumsum(returns)), 2)
        prev = np.r_[close[0], close[:-1]]
        op = np.round(prev*(1+.003*np.sin(t+i)), 2)
        vol = np.round(1e6*(1+.2*np.cos(t)))
        data[s] = pd.DataFrame(dict(data_source="SYNTHETIC", open=op, close=close, preclose=prev, volume=vol,
                                     high=np.maximum(op,close)*1.01, low=np.minimum(op,close)*.99,
                                     amount=vol*close, tradestatus=1, isST=0), index=dates)
    return data
