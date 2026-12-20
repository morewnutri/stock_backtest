"""Portfolio accounting reports and CSV export."""
from dataclasses import asdict
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

ORDER_COLS = ("signal_date phase code shares limit_price reason date auction status detail "
              "filled price turnover commission transfer stamp slippage cost realized_pnl "
              "cash_after").split()
LABELS = {"initial_cash": "初始资金", "final_equity": "期末资产", "net_profit": "净收益（元）",
          "total_return": "策略收益", "benchmark_return": "基准收益", "excess_return": "超额（差值）",
          "annual_return": "年化收益", "max_drawdown": "最大回撤", "volatility": "年化波动",
          "sharpe": "夏普比率", "closed_cycles": "完整持仓周期", "win_rate": "平仓胜率",
          "fills": "成交笔数", "rejected": "拒单数", "partial": "部分成交", "expired": "到期未执行",
          "total_cost": "总费用含滑点（元）", "avg_exposure": "平均仓位"}
PERCENT = {"total_return", "benchmark_return", "excess_return", "annual_return",
           "max_drawdown", "volatility", "win_rate", "avg_exposure"}


class Result:
    def __init__(self, e, base):
        self.config = dict(source=e.source, stocks=e.stocks, indices=e.refs, benchmark=e.refs[0],
                           benchmark_start=base, costs=asdict(e.costs), initial_cash=e.initial,
                           start=str(e.days[0].date()), end=str(e.days[-1].date()),
                           warmup=len(e.bars[e.refs[0]])-len(e.days))
        self.orders = pd.DataFrame(e.orders, columns=ORDER_COLS)
        self.trades = self.orders.loc[self.orders.filled.ne(0)].reset_index(drop=True)
        self.cycles = pd.DataFrame(e.cycles, columns="code entry exit pnl purchases return_on_purchases".split())
        self.positions = pd.DataFrame(e.positions, columns=(
            "date code total_amount closeable_amount avg_cost price value unrealized_pnl").split())
        self.events = pd.DataFrame(e.events, columns=(
            "date code ratio prior preclose old_shares new_shares cash_in_lieu").split())
        self.records = pd.DataFrame(e.records).set_index("date")
        d = self.daily = pd.DataFrame(e.equity).set_index("date")
        d["nav"] = d.equity / e.initial
        d["drawdown"] = d.nav / d.nav.cummax().clip(lower=1) - 1
        d["return"] = d.nav / d.nav.shift(fill_value=1.) - 1
        d["exposure"] = d.market_value / d.equity
        sigma = d["return"].std()
        last = d.iloc[-1]
        year_log = math.log(last.nav) * 252 / len(d) if last.nav > 0 else -math.inf
        stats = dict(initial_cash=e.initial, final_equity=last.equity,
                     net_profit=last.equity-e.initial, total_return=last.nav-1,
                     benchmark_return=last.benchmark_nav-1, excess_return=last.nav-last.benchmark_nav,
                     annual_return=math.expm1(year_log) if year_log < 709 else np.nan,
                     max_drawdown=d.drawdown.min(), volatility=sigma*math.sqrt(252),
                     sharpe=d["return"].mean()/sigma*math.sqrt(252) if sigma > 1e-12 else np.nan,
                     closed_cycles=len(self.cycles),
                     win_rate=self.cycles.pnl.gt(0).mean() if len(self.cycles) else np.nan,
                     fills=len(self.trades), rejected=self.orders.status.eq("rejected").sum(),
                     partial=self.orders.status.eq("partial").sum(),
                     expired=self.orders.status.eq("expired").sum(),
                     total_cost=self.trades.cost.sum(), avg_exposure=d.exposure.mean())
        self.metrics = pd.Series(stats, name="value")
        monthly = d[["nav", "benchmark_nav"]].groupby(d.index.to_period("M")).last()
        self.monthly = monthly / monthly.shift(fill_value=1.) - 1
        self.monthly.columns = ["strategy", "benchmark"]
        self.monthly["excess"] = self.monthly.strategy - self.monthly.benchmark

    def summary(self):
        rows = {}
        for k, v in self.metrics.items():
            rows[LABELS[k]] = ("—" if pd.isna(v) else f"{v:.2%}" if k in PERCENT
                               else f"{v:,.0f}" if k in {"closed_cycles","fills","rejected","partial","expired"}
                               else f"{v:,.2f}")
        return pd.DataFrame.from_dict(rows, orient="index", columns=["结果"])

    def plot(self):
        import matplotlib.pyplot as plt
        from matplotlib.ticker import PercentFormatter
        d = self.daily
        fig, (a, b) = plt.subplots(2, 1, figsize=(11, 5.8), sharex=True,
                                   gridspec_kw={"height_ratios": [3, 1]}, layout="constrained")
        a.plot(d.index, d.nav-1, label="Strategy (net)", color="#086b66", lw=2)
        a.plot(d.index, d.benchmark_nav-1, label=self.config["benchmark"], color="#637791")
        if self.config["source"] == "SYNTHETIC":
            a.set_title("SYNTHETIC DEMO  /  Not historical performance", loc="left", color="#aa4528")
        a.legend(loc="best", frameon=False)
        b.fill_between(d.index, d.drawdown.to_numpy(), 0, color="#d57252", alpha=.55)
        b.set_ylabel("Drawdown")
        a.set_ylabel("Return")
        for ax in (a, b):
            ax.yaxis.set_major_formatter(PercentFormatter(1))
            ax.axhline(0, color="#8895a3", lw=.7)
            ax.grid(axis="y", alpha=.18)
            ax.spines[["top", "right"]].set_visible(False)
        return fig

    def show(self, plot=True, last=10):
        c = self.config
        if c["source"] == "SYNTHETIC":
            print("【模拟数据】仅供测试流程，不代表历史收益。")
        else:
            print("数据来源", c["source"])
        print(f"{c['start']} 至 {c['end']}  |  {len(self.daily)} 个交易日  |  基准 {c['benchmark']}")
        print(self.summary().to_string())
        if len(self.daily) < 252:
            print("区间不足 252 个交易日，年化指标仅供参考。")
        if not self.events.empty:
            print("有除权参考价变动，持仓按近似再投资处理。详见 result.events。")
        if self.trades.empty:
            print("无成交，请检查触发条件及 result.orders。")
        elif last > 0:
            print("\n最近成交（filled 为带方向股数）")
            print(self.trades[["date","auction","code","filled","price","cost","reason"]]
                  .tail(last).to_string(index=False))
        if plot:
            import matplotlib.pyplot as plt
            self.plot()
            plt.show()

    def export(self, folder):
        root = Path(folder)
        root.mkdir(parents=True, exist_ok=False)
        for key in ("metrics", "daily", "orders", "trades", "cycles", "positions",
                    "events", "monthly", "records"):
            obj = getattr(self, key)
            obj.to_csv(root / f"{key}.csv", index=not isinstance(obj.index, pd.RangeIndex),
                       encoding="utf-8-sig")
        (root/"config.json").write_text(json.dumps(self.config, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
        return root
