import unittest
import numpy as np
import pandas as pd

from stock_backtest import Costs, run_backtest
from stock_backtest.strategies import callbacks, compare, Rules, t_pairs

S, I, B = "000539.SZ", "000001.SH", "000300.SH"


def market(history, path):
    closes = np.array([10.]*(60-len(history))+list(history)+list(path))
    dates = pd.bdate_range("2023-05-01",periods=len(closes))
    p = np.r_[closes[0], closes[:-1]]
    f = pd.DataFrame(dict(open=p,preclose=p,close=closes,high=np.maximum(p,closes)+.01,
                         low=np.minimum(p,closes)-.01,volume=100000.,tradestatus=1,isST=0),index=dates)
    ix = pd.DataFrame(dict(open=100.,high=100.,low=100.,close=100.),index=dates)
    return dict(data={S:f,I:ix,B:ix.copy()},stocks=[S],indices=[I],benchmark=B,
                start=dates[60],end=dates[-1],warmup=60,initial_cash=100000,costs=Costs())


def simulate(style, params, **kwargs):
    return run_backtest(**params, **callbacks(style,Rules(**kwargs)))


# These paths are synthetic unit tests, not performance samples.
NARROW = [9.6,10.,10.4,10.,9.6]*4
WIDE = [9.2,10.,10.8,10.,9.2]*8
DROP = [11.]*10 + [10.9,10.7,10.5,10.3,10.1,10.,9.94,9.92,9.8,9.84]


class StrategyTests(unittest.TestCase):
    def test_matched_t_and_base(self):
        p=market(NARROW,[9.7,9.8,10.,10.05])
        runs=compare(**p,styles=("t","core"))
        trades=runs["t"].trades
        self.assertEqual(len(trades),3)
        self.assertEqual(trades.auction.tolist(),["open","open","close"])
        self.assertEqual(trades.iloc[1].date,trades.iloc[2].date)
        self.assertEqual(trades.iloc[1].filled,-trades.iloc[2].filled)
        self.assertLessEqual(trades.iloc[1].filled,trades.iloc[0].filled)
        pairs=t_pairs(runs["t"])
        self.assertTrue(pairs.当日完成.iat[0])
        self.assertEqual(len(runs["core"].trades),1)
        self.assertAlmostEqual(runs["t"].metrics.final_equity-runs["core"].metrics.final_equity,
                               pairs.净差额.iat[0],places=2)

    def test_failed_close_carries_exposure_even_if_daily_high_touched(self):
        p=market(NARROW,[9.7,9.8,9.75,9.77])
        p["data"][S].loc[p["data"][S].index[-2],"high"]=10.20
        r=simulate("t",p)
        self.assertIn("price_guard",r.orders.detail.tolist())
        self.assertFalse(t_pairs(r).当日完成.iat[0])
        self.assertEqual(r.trades.reason.iat[-1],"做T·隔夜恢复底仓")

    def test_rejected_overlay_never_sells_core(self):
        p=market(NARROW,[9.7,9.8,10.,10.])
        p["data"][S].loc[p["data"][S].index[-2],"open"]=9.99
        r=simulate("t",p)
        self.assertEqual(len(r.trades),1)
        self.assertEqual(len(t_pairs(r)),0)

    def test_breakout_holds_then_exits(self):
        p=market(WIDE,[9.5,9.9,10.5,11.1,11.4,11.6,11.4,10.9,10.2,9.9,9.8])
        r=simulate("swing",p)
        self.assertIn("突破确认",r.records["close."+S+".状态"].tolist())
        self.assertIn("趋势跟踪退出",r.trades.reason.tolist())
        self.assertIn("固定箱顶退出",simulate("swing",p,promote=False).trades.reason.tolist())

    def test_breakdown_and_rejected_exit(self):
        p=market(WIDE,[9.5,9.6,8.95,8.85,8.82])
        r=simulate("swing",p)
        self.assertEqual(r.trades.reason.iat[-1],"跌破原支撑或止损")
        self.assertEqual(r.trades.date.iat[-1],p["data"][S].index[-2])

    def test_bounce_timeout(self):
        r=simulate("bounce",market(DROP,[10.02,10.06,10.05,10.01,10.03,10.01,10.03]))
        self.assertIn("反弹止盈或超时",r.trades.reason.tolist())
        self.assertEqual(len(r.cycles),1)

    def test_bounce_can_promote(self):
        p=market(DROP,[10.02,10.27,10.65,10.95,11.,11.2,11.35,11.38])
        p["data"][S].loc[p["data"][S].index[-6],"volume"]=140000.
        r=simulate("bounce",p)
        self.assertIn("反弹升级趋势",r.records["close."+S+".状态"].tolist())
        self.assertEqual(len(r.cycles),0)
        self.assertEqual(len(simulate("bounce",p,promote=False).cycles),1)

    def test_same_prefix_has_same_signals(self):
        a=simulate("swing",market(WIDE,[9.5,9.9,10.5,11.1,11.4]))
        b=simulate("swing",market(WIDE,[9.5,9.9,10.5,9.9,9.8]))
        pd.testing.assert_frame_equal(a.records.iloc[:3],b.records.iloc[:3])
        pd.testing.assert_frame_equal(a.daily.iloc[:3],b.daily.iloc[:3])

    def test_declining_index_blocks_entry(self):
        p=market(NARROW,[9.7,9.8,10.,10.05])
        idx=p["data"][I]
        for col in idx:
            idx[col]=np.linspace(120,90,len(idx))
        self.assertTrue(simulate("t",p).trades.empty)
        self.assertFalse(simulate("t",p,index_filter=False).trades.empty)
