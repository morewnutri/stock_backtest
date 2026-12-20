import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

from stock_backtest import (Costs, demo_data, load_baostock, load_csv,
                            run_backtest, save_data, symbol)

S, T, B = "000539.SZ", "600900.SH", "000300.SH"
ZERO = Costs(0, 0, 0, 0, 0)
D = pd.bdate_range("2024-03-04", periods=6)


def bars(values, opens=None, dates=D):
    x = np.array(values, dtype=float)
    op = np.array(opens, dtype=float) if opens is not None else x.copy()
    return pd.DataFrame(dict(open=op, high=np.maximum(op,x), low=np.minimum(op,x),
                             close=x, preclose=np.r_[x[0],x[:-1]], volume=100000,
                             tradestatus=1, isST=0), index=dates)


class BacktestTest(unittest.TestCase):
    def setUp(self):
        self.data = {S: bars([10]*6), B: bars([100,100,101,102,102,103])}

    def sim(self, fn=lambda c: None, **kw):
        opts = dict(stocks=S, start=D[1], end=D[-1], data=self.data,
                    initial_cash=10000, warmup=1, costs=ZERO)
        opts.update(kw)
        return run_backtest(**opts, handle_data=fn)

    def test_symbol(self):
        self.assertEqual(symbol("000001"), "000001.SZ")
        self.assertEqual(symbol("上证指数"), "000001.SH")
        self.assertEqual(symbol("000001.XSHG"), "000001.SH")
        self.assertEqual(symbol("sz.000539"), S)
        with self.assertRaises(ValueError):
            self.sim(benchmark="000001")

    def test_next_open_and_pnl(self):
        self.data[S] = bars([10,10,10.4,10.6,11,11], [10,10,10.2,10.5,11,11])
        def strategy(c):
            if c.date == D[1]:
                c.order(S, 100)
            if c.date == D[2]:
                c.order_target(S, 0)
        r = self.sim(strategy)
        self.assertEqual(r.trades.date.tolist(), [D[2],D[3]])
        self.assertEqual(r.trades.price.tolist(), [10.2,10.5])
        self.assertEqual(r.metrics.net_profit, 30)
        self.assertEqual(r.cycles.pnl.iloc[0], 30)
        self.assertAlmostEqual(r.metrics.benchmark_return, .03)
        self.assertEqual(r.metrics.win_rate, 1)

    def test_open_clock_and_t1(self):
        self.data[S] = bars([10,10,10.4,10.6,11,11], [10,10,10.2,10.5,11,11])
        def morning(c):
            self.assertLess(c.history(S, 1).index[-1], c.date)
            if c.date == D[2]:
                self.assertEqual(c.price(S), 10.2)
                self.assertEqual(c.position(S).closeable_amount, 0)
                c.order_target(S, 0)
            if c.date == D[3]:
                c.order_target(S, 0)
        def close(c):
            if c.date == D[1]:
                c.order(S, 100)
        r = self.sim(close, on_open=morning)
        self.assertEqual(r.orders.detail.tolist(), ["","T+1",""])
        self.assertEqual(r.trades.auction.tolist(), ["open","close"])
        self.assertEqual(r.metrics.net_profit, 40)

    def test_t_with_existing_shares(self):
        def morning(c):
            if c.date == D[3]:
                c.order_target(S, 0)
        def close(c):
            if c.date in D[1:3]:
                c.order(S, 100)
        r = self.sim(close, on_open=morning)
        self.assertEqual(r.trades.filled.tolist(), [100,100,-100])
        self.assertEqual(r.orders.iloc[-1].status, "partial")
        self.assertEqual(r.positions.iloc[-1].total_amount, 100)

    def test_open_buy_cash_lot_and_expiry(self):
        def close(c):
            c.order_target_percent(S, 1 if c.date == D[1] else 0 if c.date == D[-1] else .95)
        r = self.sim(close, costs=Costs())
        self.assertEqual(r.trades.filled.iloc[0], 900)
        self.assertEqual(r.trades.cost.iloc[0], 9.59)
        self.assertEqual(r.orders.iloc[-1].status, "expired")
        self.assertTrue(r.daily.cash.ge(0).all())
        self.assertAlmostEqual(r.metrics.max_drawdown, -9.59/10000)

    def test_fees(self):
        costs = Costs()
        self.assertEqual(costs.calculate(10000, False, D[0])["stamp"], 0)
        self.assertEqual(costs.calculate(10000, True, D[0])["stamp"], 5)
        self.assertEqual(costs.calculate(10000, True, pd.Timestamp("2023-08-25"))["stamp"], 10)
        self.assertEqual(costs.calculate(10000, True, pd.Timestamp("2022-04-28"))["transfer"], .2)

    def test_blocked_orders(self):
        self.data[S] = bars([10,10,11,11,11,11])
        self.data[S].loc[D[3],"tradestatus"] = 0
        self.data[S].loc[D[4],"isST"] = 1
        r = self.sim(lambda c: c.order(S, 100, limit_price=10))
        self.assertEqual(r.orders.detail.tolist(),
                         ["limit_up","suspended","risk_warning","price_guard","end_of_test"])
        self.assertEqual(r.metrics.net_profit, 0)

    def test_down_limit(self):
        self.data[S] = bars([10,10,10,9,9,9])
        def close(c):
            c.order_target(S, 100 if c.date == D[1] else 0)
        r = self.sim(close)
        self.assertEqual(r.orders.detail.tolist(), ["","limit_down",""])
        self.assertEqual(r.metrics.net_profit, -100)

    def test_ex_dividend_and_history(self):
        self.data[S] = bars([10,10,10,5,5,5])
        self.data[S].loc[D[3],"preclose"] = 5
        def close(c):
            c.record(first=c.history(S, 2).iloc[0])
            if c.date == D[1]:
                c.order(S,100)
            if c.date >= D[2]:
                c.order_target(S,0)
        r = self.sim(close)
        self.assertEqual(r.records["close.first"].tolist(), [10,10,5,5,5])
        self.assertEqual(r.orders.detail.tolist(), ["","ex_date_recheck",""])
        self.assertEqual(r.metrics.net_profit,0)
        self.assertEqual(r.trades.filled.tolist(), [100,-200])

    def test_sells_first(self):
        self.data[T] = bars([10]*6)
        def close(c):
            if c.date == D[1]:
                c.order(S,1000)
            if c.date == D[2]:
                c.order(T,1000)
                c.order(S,-1000)
        r = self.sim(close, stocks=[S,T])
        self.assertEqual(r.trades.filled.tolist(), [1000,-1000,1000])

    def test_future_prices_cannot_change_past(self):
        def close(c):
            x = c.history(S, 2)
            c.record(x=x.mean())
            x.iloc[-1] = 1000
            if c.date==D[1]:
                c.order(S,100)
        a = self.sim(close)
        self.data[S].loc[D[5], ["open","high","low","close","preclose"]] = 5
        b = self.sim(close)
        pd.testing.assert_frame_equal(a.daily.iloc[:-1], b.daily.iloc[:-1])
        pd.testing.assert_frame_equal(a.records.iloc[:-1], b.records.iloc[:-1])
        self.assertEqual(a.metrics.net_profit, 0)

    def test_missing_bad_and_duplicate(self):
        for code, f in [(S,self.data[S].drop(D[2])),
                        (B,self.data[B].iloc[:-1]),
                        (B,pd.concat([self.data[B], self.data[B].iloc[-1:]])),
                        (S,self.data[S].assign(high=9)),
                        (S,self.data[S].assign(isST=np.nan)),
                        (S,self.data[S].assign(adjustflag=2))]:
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.sim(data={**self.data, code:f}, sessions=D)
        with self.assertRaises(ValueError):
            self.sim(warmup=2)

    def test_context_reset_and_extra_index(self):
        self.data["000001.SH"] = bars([99]*6)
        def init(c):
            c.g.n=0
            self.assertEqual(c.history(S,1).iloc[-1],10)
        def close(c):
            c.g.n+=1
            self.assertEqual(c.history("上证指数",1).iloc[-1],99)
            c.record(n=c.g.n)
        for _ in range(2):
            r = self.sim(close, initialize=init, indices=["上证指数"])
            self.assertEqual(r.records["close.n"].tolist(), list(range(1,6)))
        with self.assertRaises(ValueError):
            self.sim(lambda c: c.order(B,100))

    def test_snapshot_export(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            save_data(self.data,p/"raw")
            r = self.sim(data=load_csv(p/"raw"))
            r.export(p/"results")
            self.assertEqual(len(pd.read_csv(p/"results/daily.csv")), 5)
            self.assertEqual(json.loads((p/"results/config.json").read_text())["benchmark"], B)
            self.assertTrue(np.isnan(r.metrics.win_rate))
            self.assertAlmostEqual(r.monthly.benchmark.iloc[0],.03)

    def test_baostock_adapter(self):
        class Query:
            error_code, error_msg = "0", ""
            def __init__(self, df):
                self.fields = list(df)
                self.rows = iter(df.astype(str).values.tolist())
            def next(self):
                self.row = next(self.rows, None)
                return self.row is not None
            def get_row_data(self):
                return self.row
        def calendar(start_date, end_date):
            days = pd.date_range(start_date, end_date)
            return Query(pd.DataFrame(dict(calendar_date=days.strftime("%Y-%m-%d"),
                                           is_trading_day=(days.weekday < 5).astype(int))))
        def fetch(code, fields, start_date, end_date, frequency, adjustflag):
            dates = pd.bdate_range(start_date,end_date)
            f = bars([10]*len(dates),dates=dates)
            f = f.assign(date=dates.strftime("%Y-%m-%d"),code=code,amount=1e6,turn=1,adjustflag=3)
            return Query(f[fields.split(",")])
        bs = SimpleNamespace(login=lambda: SimpleNamespace(error_code="0"), logout=lambda: None,
                             query_trade_dates=calendar, query_history_k_data_plus=fetch)
        with patch.dict(sys.modules, baostock=bs):
            data = load_baostock(S, D[1], D[-1], warmup=1, retries=0)
        self.assertEqual(self.sim(data=data).metrics.final_equity, 10000)

    def test_demo_provenance_and_csv(self):
        data = demo_data(S, D[1], D[-1], warmup=1)
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)/"d"
            save_data(data,p)
            self.assertEqual(self.sim(data=load_csv(p)).config["source"], "SYNTHETIC")
        with self.assertRaises(ValueError):
            self.sim(data={S:data[S], B:self.data[B]})

    def test_sell_fees_and_partial_exit(self):
        def close(c):
            if c.date==D[1]:
                c.order_target_value(S, 2000)
            elif c.date in (D[2],D[3]):
                c.order(S,-100)
        r=self.sim(close,costs=Costs(commission=0, minimum=5, transfer=0, stamp=.001,
                                      slippage_bps=0))
        self.assertEqual(r.metrics.total_cost, 17)
        self.assertEqual(r.metrics.net_profit, -17)
        self.assertEqual(r.cycles.pnl.tolist(), [-17])
        self.assertEqual(r.trades.realized_pnl.sum(), -17)

    def test_explicit_price_limits_and_timing(self):
        self.data[S] = bars([10,10,10.5,10.5,10.5,10.5]).assign(upper_limit=10.5,lower_limit=9.5)
        r=self.sim(lambda c: c.order(S,100))
        self.assertEqual(r.orders.detail.iloc[0],"limit_up")
        self.assertTrue(r.trades.empty)

    def test_documented_strategy(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "strategy.py"
        src = path.read_text().replace('MODE = "online"', 'MODE = "demo"').replace("result.show()", "")
        scope = {}
        exec(compile(src,str(path),"exec"),scope)
        r = scope["result"]
        self.assertGreater(len(r.trades),0)
        self.assertTrue((r.trades.date > r.trades.signal_date).all())
        self.assertTrue((r.daily.cash>=0).all())


if __name__ == "__main__":
    unittest.main()
