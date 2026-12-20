import unittest
import numpy as np
import pandas as pd
from test_strategies import market, NARROW, WIDE, DROP, S, B
from stock_backtest import demo_data
from stock_backtest.experiments import (experiments, policy_comparison, signal_study,
    attribution, yearly_increments, t_execution, CONTROLS, NAMES)


class Experiments(unittest.TestCase):
    def test_account_differences_reconcile_for_every_style(self):
        for history,path in [(NARROW,[9.7,9.8,9.72,9.73]),
                             (WIDE,[9.5,9.9,10.5,11.1,11.4,11.6,11.4,10.9,10.2,9.9,9.8]),
                             (DROP,[10.02,10.27,10.65,10.95,11.,11.2,11.35,11.38])]:
            p=market(history,path)
            runs=experiments(**p)
            table=policy_comparison(runs)
            groups,detail=attribution(runs)
            years=yearly_increments(runs)
            for key,other in CONTROLS.items():
                amount=runs[key].metrics.net_profit-runs[other].metrics.net_profit
                self.assertAlmostEqual(table.loc[NAMES[key],"增量净收益元"], amount,2)
                self.assertAlmostEqual(groups.loc[NAMES[key]].净增量元.sum(),amount,2)
                self.assertAlmostEqual(years[NAMES[key]].sum(),amount,2)
                subset=detail[detail.策略.eq(NAMES[key])]
                self.assertEqual(len(subset),len(path))
                self.assertEqual(subset.前收环境.iat[0],"首日或缺失")

    def test_lagged_regime_and_overnight_loss(self):
        p=market(NARROW,[9.7,9.8,9.1,9.2,9.3])
        runs=experiments(**p)
        groups,detail=attribution(runs)
        t=detail[detail.策略.eq(NAMES["t"])]
        self.assertEqual(t.前收环境.iat[2],"窄箱内")
        self.assertEqual(t.前收环境.iat[3],"窄箱外")
        self.assertLess(t.净增量元.iat[2],0)
        self.assertLess(groups.loc[NAMES["t"]].净增量元.sum(),0)
        self.assertEqual(t_execution(runs['t'])['当日完成'],0)

    def test_failed_close_not_discarded_at_end(self):
        runs=experiments(**market(NARROW,[9.7,9.8,9.7]))
        self.assertEqual(t_execution(runs['t'])['实际加仓次数'],1)
        self.assertLess(policy_comparison(runs).loc[NAMES['t'],'增量净收益元'],0)

    def test_same_dates_open_to_close_not_prior_close(self):
        p=market(NARROW,[9.7,9.8,10.,10.05])
        p['data'][B].loc[p['data'][B].index[-2],['open','high','low']]=[99.,101.,98.]
        runs=experiments(**p)
        table,rows=signal_study(runs,p['data'])
        day=p['data'][S].index[-3]
        row=rows[(rows.策略==NAMES['t']) & rows.信号日.eq(day)].iloc[0]
        self.assertTrue(row.形态命中)
        self.assertEqual(row.起日,row.止日)
        self.assertAlmostEqual(row.个股涨幅,100*(10/9.8-1))
        self.assertAlmostEqual(row.指数涨幅,100*(100/99-1))

    def test_immature_window_not_zero_return(self):
        p=market(DROP,[10.02,10.06,10.08])
        t,_=signal_study(experiments(**p),p['data'])
        r=t[t.策略.eq(NAMES['bounce'])].iloc[0]
        self.assertGreaterEqual(r.未成熟,1)
        self.assertEqual(r.有效信号,0)
        self.assertTrue(pd.isna(r.超额差百分点))

    def test_ex_date_cash_and_multiple_stocks(self):
        p=market(NARROW,[9.7,9.8,10.,10.01])
        p['data'][S].loc[p['data'][S].index[-1],'preclose']=9.91
        runs=experiments(**p)
        self.assertFalse(runs['t'].events.empty)
        attribution(runs)
        params=dict(stocks=[S,"600900.SH"],indices=["上证指数"],start="2024-01-01",
                    end="2024-02-01",warmup=65)
        data=demo_data(**params)
        runs=experiments(data,**params)
        self.assertEqual(len(signal_study(runs,data)[0]),6)
        self.assertEqual(len(attribution(runs)[1]),len(runs['t'].daily)*6)
