"""Counterfactual portfolio comparisons and additive, lagged regime attribution."""
from dataclasses import replace
import numpy as np
import pandas as pd

from .strategies import Rules, NAMES, compare, t_pairs
from .data import prepare

CONTROLS = {"t":"core", "swing":"swing_fixed", "bounce":"bounce_fixed"}
REGIMES = {"t":"窄箱内", "swing":"宽箱内", "bounce":"超跌区"}
HORIZONS = {"t":1, "swing":10, "bounce":5}


def experiments(data, *, rules=None, **params):
    """Two exit policies are always run, with identical input bars and budgets."""
    rules = rules or Rules()
    runs = compare(data, rules=replace(rules,promote=True), **params)
    fixed = compare(data, rules=replace(rules,promote=False), styles=("swing","bounce"), **params)
    runs.update({style+"_fixed":r for style,r in fixed.items()})
    return runs


def _aligned(a, b):
    keys = ("stocks","benchmark","initial_cash","source","costs")
    if any(a.config[k]!=b.config[k] for k in keys) or not a.daily.index.equals(b.daily.index):
        raise ValueError("对照账户的股票、基准、资金、行情来源、费用或日期不一致")


def policy_comparison(runs):
    rows = []
    for style, control in CONTROLS.items():
        active, base = runs[style], runs[control]
        _aligned(active,base)
        a,b = active.metrics,base.metrics
        trades = active.trades
        buys = trades.filled.gt(0)
        if style == "t":
            buys &= trades.reason.eq("做T·开盘加仓")
        change = (active.daily.equity-base.daily.equity).abs().max()
        status = ("没有策略买入" if not buys.any() else
                  "净值路径未分化" if change<.005 else "净值路径有差异")
        rows.append(dict(策略=NAMES[style], 对照=NAMES[control],策略买入次数=int(buys.sum()),可比情况=status,
                         策略净收益元=a.net_profit,对照净收益元=b.net_profit,
                         增量净收益元=a.net_profit-b.net_profit,
                         收益差百分点=100*(a.total_return-b.total_return),
                         费用差元=a.total_cost-b.total_cost,
                         平均仓位差百分点=100*(a.avg_exposure-b.avg_exposure),
                         回撤改善百分点=100*(a.max_drawdown-b.max_drawdown)))
    return pd.DataFrame(rows).set_index("策略").round(2)


def _pnl_by_symbol(result):
    """Cash from trades + mark changes + fractional cash, no realized-P&L double count."""
    dates, symbols = result.daily.index, result.config["stocks"]

    def panel(frame, col):
        if frame.empty:
            return pd.DataFrame(0.,index=dates,columns=symbols)
        return (frame.groupby(["date","code"])[col].sum().unstack()
                .reindex(index=dates,columns=symbols).fillna(0.).astype(float))

    trades = result.trades.copy()
    if len(trades):
        trades["cashflow"] = -np.sign(trades.filled)*trades.turnover-trades.cost
    marks = panel(result.positions,"value")
    pnl = (marks-marks.shift(1,fill_value=0.)+panel(trades,"cashflow")
           +panel(result.events,"cash_in_lieu"))
    account = result.daily.equity
    change = account-account.shift(1,fill_value=result.config["initial_cash"])
    if not np.allclose(pnl.sum(axis=1), change, rtol=0, atol=.011):
        raise ValueError("逐股票损益与账户净值不一致，停止归因")
    return pnl


def attribution(runs):
    """Exact mark-to-market contributions grouped by the prior close, not entry day."""
    sections = []
    for key, control in CONTROLS.items():
        active, base = runs[key], runs[control]
        _aligned(active, base)
        pnl, control_pnl = _pnl_by_symbol(active), _pnl_by_symbol(base)
        for stock in active.config["stocks"]:
            field = f"close.{stock}.收盘环境"
            labels = active.records[field].shift(1).fillna("首日或缺失")
            if not labels.equals(base.records[field].shift(1).fillna("首日或缺失")):
                raise ValueError("事前环境标签不一致")
            pos = active.positions.loc[active.positions.code==stock].set_index("date").total_amount
            held = pos.reindex(active.daily.index,fill_value=0).shift(1,fill_value=0)>0
            buys = active.trades[(active.trades.code==stock) & (active.trades.filled>0)]
            if key=="t":
                buys = buys.loc[buys.reason=="做T·开盘加仓"]
            delta = pnl[stock]-control_pnl[stock]
            sections.append(pd.DataFrame(dict(
                日期=active.daily.index,策略=NAMES[key],股票=stock,前收环境=labels,股票日=1,
                期初有仓日=held.astype(int),买入次数=active.daily.index.isin(buys.date).astype(int),
                策略损益元=pnl[stock],对照损益元=control_pnl[stock],净增量元=delta,
                贡献百分点=delta*100/active.config["initial_cash"])).reset_index(drop=True))
        if abs((pnl-control_pnl).sum().sum()-(active.metrics.net_profit-base.metrics.net_profit))>.011:
            raise ValueError("分环境增量未与全期账户差对平")
    detail = pd.concat(sections,ignore_index=True)
    table = detail.groupby(["策略","前收环境"],sort=False).sum(numeric_only=True)
    return table.round(4), detail


def signal_study(runs, data, *, sessions=None, horizons=None):
    """Post-run price diagnostic. Forward data never flow back into callbacks."""
    horizons = {**HORIZONS, **(horizons or {})}
    if set(horizons)!=set(HORIZONS) or any(type(v)!=int or v<1 for v in horizons.values()):
        raise ValueError("观察期须为正整数，键为 t、swing、bounce")
    cfg = runs["t"].config
    bars, factors, days = prepare(data, list(cfg["stocks"]),list(cfg["indices"]),
                                  pd.Timestamp(cfg["start"]),pd.Timestamp(cfg["end"]),
                                  cfg["warmup"], sessions)
    benchmark = bars[cfg["benchmark"]].loc[days]
    results, samples = [], []
    for key,regime in REGIMES.items():
        r = runs[key]
        _aligned(runs["t"],r)
        if not days.equals(r.daily.index):
            raise ValueError("信号研究和账户交易日不一致")
        n = horizons[key]
        market = 100*(benchmark.close.shift(-n)/benchmark.open.shift(-1)-1)
        for s in cfg["stocks"]:
            d = bars[s].loc[days]
            adj = factors[s].loc[days]
            # Open on t+1 to close on t+n. Includes ex-date adjustments only within that window.
            future = 100*((d.close*adj).shift(-n)/(d.open*adj).shift(-1)-1)
            col = f"close.{s}."
            eligible = r.records[col+"收盘环境"].eq(regime) & r.records[col+"允许新增"]
            signal = r.records[col+"形态信号"]
            if (signal & ~eligible).any():
                raise ValueError("信号超出预先定义的研究范围")
            mature = market.notna() & future.notna()
            tradable = d.tradestatus.shift(-1).eq(1)
            valid = eligible & mature & tradable
            a, b = valid & signal, valid & ~signal
            excess = future-market
            results.append(dict(策略=NAMES[key],股票=s,环境=regime,天数=n,
                形态次数=int(signal.sum()),未成熟=int((signal & ~mature).sum()),
                次日停牌=int((signal & mature & ~tradable).sum()),
                有效信号=int(a.sum()),同环境无信号=int(b.sum()),
                信号后均涨幅=future[a].mean(),同期指数=market[a].mean(),
                信号超额=excess[a].mean(),无信号超额=excess[b].mean(),
                超额差百分点=excess[a].mean()-excess[b].mean(),
                信号后上涨率=100*(future[a]>0).mean() if a.any() else np.nan))
            samples.append(pd.DataFrame(dict(
                信号日=days,股票=s,策略=NAMES[key],形态命中=signal,
                起日=days.to_series().shift(-1),止日=days.to_series().shift(-n),
                个股涨幅=future,指数涨幅=market,超额百分点=excess)).loc[valid])
    return pd.DataFrame(results).round(3),pd.concat(samples,ignore_index=True)


def t_execution(result):
    """Distinguish paired cash differences from account-level incremental P&L."""
    buys = result.orders[result.orders.reason=="做T·开盘加仓"]
    fills = int((buys.filled>0).sum())
    pairs = t_pairs(result)
    completed = int(pairs.当日完成.sum())
    matched = len(pairs)
    return pd.Series({
        "加仓委托数（含到期）":len(buys), "实际加仓次数":fills,
        "当日完成":completed,"隔夜后配对":matched-completed,
        "未单独配对（含合并退出或期末未平）":fills-matched,
        "当日完成率%":100*completed/fills if fills else np.nan,
        "配对净差额合计元":pairs.净差额.sum() if matched else np.nan,
        "每次已配对平均净差额元":pairs.净差额.mean() if matched else np.nan,
    },name="做T执行").round(2)


def yearly_increments(runs):
    """Calendar contributions in yuan, including overnight risk and unsettled positions."""
    by_year = {}
    for style,control in CONTROLS.items():
        active,base = runs[style],runs[control]
        _aligned(active,base)
        diff = active.daily.equity-base.daily.equity
        by_year[NAMES[style]] = (diff-diff.shift(fill_value=0.)).groupby(diff.index.year).sum()
    return pd.DataFrame(by_year).rename_axis("年份").round(2)
