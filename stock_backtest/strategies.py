"""Three independent daily research strategies. No access to current screening lists."""
from dataclasses import dataclass
import math

import numpy as np
import pandas as pd

from .engine import run_backtest

NAMES = {"t":"窄箱底仓做T", "swing":"箱体波段", "bounce":"反弹转趋势",
         "core":"对照·同规则底仓", "hold":"对照·买入持有",
         "swing_fixed":"对照·波段固定上沿", "bounce_fixed":"对照·反弹不升级"}


@dataclass(frozen=True)
class Rules:
    # Ratios are fractions, e.g. .08 = 8%. These are hypotheses, not fitted values.
    exposure: float = .80
    core: float = .40
    overlay: float = .25
    narrow: tuple = (.03, .12)
    wide: tuple = (.10, .30)
    t_spread: float = .008
    stop: float = .07
    bounce_stop: float = .04
    bounce_target: float = .05
    bounce_days: int = 5
    trail_atr: float = 2.5
    index_filter: bool = True
    promote: bool = True

    def __post_init__(self):
        if not (0 < self.core < 1 and 0 < self.overlay <= 1-self.core and 0 < self.exposure <= 1
                and 0 <= self.t_spread < 1 and 0 < self.stop < 1 and 0 < self.bounce_stop < 1
                and 0 < self.bounce_target < 1 and type(self.bounce_days) is int and self.bounce_days >= 1
                and math.isfinite(self.trail_atr) and self.trail_atr > 0):
            raise ValueError("请核对仓位、持有期和盈亏参数")
        for bounds in (self.narrow, self.wide):
            if len(bounds)!=2 or not 0 < bounds[0] < bounds[1]:
                raise ValueError("请检查箱体宽度")


@dataclass
class _State:
    age: int = 0
    floor: float = 0.
    roof: float = 0.
    peak: float = 0.
    entry: float = 0.
    last: float = 0.
    trend: bool = False
    trim_to: int | None = None
    reduced: bool = False
    exit_reason: str = ""

    def rescale(self, previous):
        # Convert stored levels into today's price units on an ex-date.
        if self.last and not math.isclose(previous, self.last, abs_tol=1e-7):
            k = previous/self.last
            for field in ("floor","roof","peak","entry"):
                setattr(self,field,getattr(self,field)*k)
            if self.trim_to is not None:
                self.trim_to = math.floor(self.trim_to/k+1e-8)


def _box(h, n):
    # Exclude the signal day. Check for a migrating floor as well as range width.
    window = h.iloc[-n-1:-1]
    lows = window.low.to_numpy()
    bottom, top = float(lows.min()), float(window.high.max())
    width = top/bottom - 1
    pos = (h.close.iat[-1]-bottom)/(top-bottom) if top>bottom else np.nan
    stable = (lows[n//2:].min() >= .98*lows[:n//2].min()
              and abs(window.close.iat[-1]/window.close.iat[0]-1) <= .55*width)
    return bottom,top,width,pos,stable


def _trail(h, st, rules):
    last = h.iloc[-14:]
    prior = h.close.to_numpy()[-15:-1]
    atr = (np.maximum(last.high.to_numpy(),prior)-np.minimum(last.low.to_numpy(),prior)).mean()
    return max(st.peak-rules.trail_atr*atr, h.close.tail(10).mean())


def callbacks(style, rules=None):
    """Return kwargs for run_backtest. State is reset by initialize on every run."""
    if style not in ("t","swing","bounce","hold","core"):
        raise ValueError(f"策略可选 {list(NAMES)}")
    rules = rules or Rules()
    is_core = style in ("t","core")

    def initialize(ctx):
        ctx.g.state = {s:_State() for s in ctx.stocks}

    def on_open(ctx):
        # The engine already matched last night's orders and unlocked old inventory.
        for s in ctx.stocks:
            p = ctx.position(s)
            st = ctx.g.state[s]
            if not p.total_amount:
                continue
            if not st.age:
                st.entry = p.price
            if style != "t" or not st.age:
                continue
            bought = p.total_amount-p.closeable_amount
            if bought > 0 and p.closeable_amount >= bought:
                st.trim_to = p.closeable_amount
                guard = math.ceil(p.price*(1+rules.t_spread)*100-1e-8)/100
                ctx.order(s,-bought,limit_price=guard,reason="做T·尾盘归还底仓")
                ctx.record(**{s+".收盘卖出限价":guard})

    def handle_data(ctx):
        market_ok = True
        if rules.index_filter and style != "hold":
            index = ctx.history("上证指数",60)
            market_ok = not (index.iat[-1] < index.mean() and
                             index.tail(20).mean() < index.iloc[-25:-5].mean())
        ctx.record(指数允许新增=bool(market_ok))
        if style == "bounce":
            ref = ctx.history(ctx.benchmark,6)
            benchmark5 = ref.iat[-1]/ref.iat[0]-1
        for s in ctx.stocks:
            p = ctx.position(s)
            held = p.total_amount
            if style == "hold":
                if not held:
                    ctx.order_target_percent(s,rules.exposure/len(ctx.stocks),reason="买入持有")
                continue
            st = ctx.g.state[s]
            if not held:
                # Also clears any entry that was rejected at the open.
                st = ctx.g.state[s] = _State()
            h = ctx.history(s,41,["high","low","close","volume","tradestatus","isST"])
            closes = h.close.to_numpy()
            c, prev = closes[-1],closes[-2]
            st.rescale(prev)
            st.last = c
            traded = h.tradestatus.iat[-1] == 1
            ok = (market_ok and traded and h.isST.iat[-1]==0 and
                  h.tradestatus.tail(41 if style=="swing" else 21).eq(1).all())
            bottom,top,width,pos,stable = _box(h,40 if style=="swing" else 20)
            lo,hi = rules.narrow if is_core else rules.wide
            box = stable and lo<=width<=hi
            turn = c>prev and c>=h.low.iat[-1]+.5*(h.high.iat[-1]-h.low.iat[-1])
            ma20 = closes[-20:].mean()
            vbase = h.volume.iloc[-21:-1].mean()
            volume_ratio = h.volume.iat[-1]/vbase if vbase>0 else 0.
            def note(value):
                ctx.record(**{s+".状态":value,s+".箱宽":width,s+".箱中位置":pos,
                              s+".支撑":st.floor or bottom,s+".压力":st.roof or top,
                              s+".持仓日":st.age,s+".趋势":st.trend})
            def exit_all(reason):
                st.exit_reason = reason
                ctx.order_target(s,0,reason=reason)
                note(reason)

            # Observe all eligible setups, regardless of inventory or subsequent execution.
            if is_core:
                regime = "窄箱内" if box and 0<=pos<=1 else "窄箱外"
                signal = box and .03<=pos<=.33 and turn
                enter = box and .1<=pos<=.6 and turn
            elif style=="swing":
                regime = "宽箱内" if box and 0<=pos<=1 else "宽箱外"
                signal = enter = box and .05<=pos<=.30 and turn
            else:
                oversold = c/closes[-11]-1<=-.05 and c<ma20
                regime = "超跌区" if oversold else "非超跌区"
                signal = enter = (oversold and c/prev-1>=.01 and c>=closes[-4]
                                  and h.low.iat[-1]>=h.low.iloc[-6:-1].min())
            if not h.tradestatus.tail(41 if style=="swing" else 21).eq(1).all():
                regime = "数据不足"
            ctx.record(**{s+".收盘环境":regime, s+".允许新增":bool(ok),
                          s+".形态信号":bool(ok and signal)})
            if not held:
                if not (ok and enter):
                    note("未达形态" if ok else "暂停新增")
                    continue
                if style=="bounce":
                    st.floor,st.roof = h.low.tail(5).min(),ma20
                    limit = c*1.02
                else:
                    st.floor,st.roof = bottom,top
                    limit = min(c*1.02,bottom+(.70 if is_core else .40)*(top-bottom))
                weight = rules.core if is_core else rules.exposure
                ctx.order_target_percent(s,weight/len(ctx.stocks),limit_price=limit,
                                         reason="建立底仓" if is_core else NAMES[style]+"·入场")
                note("申请建仓")
                continue

            if st.exit_reason:
                exit_all(st.exit_reason)
                continue
            if not traded:
                note("停牌")
                continue
            st.age += 1
            st.peak = max(st.peak,c)
            stop = rules.bounce_stop if style=="bounce" else rules.stop
            if c < st.floor*(1 if style=="bounce" else .98) or c<=st.entry*(1-stop):
                exit_all("跌破原支撑或止损")
                continue
            if is_core:
                if c < .92*st.peak:
                    exit_all("底仓回撤退出")
                elif st.trim_to is not None and held-st.trim_to>=100:
                    # A missed close sale is a real overnight exposure. Do not stack a new T.
                    ctx.order(s,-((held-st.trim_to)//100*100),reason="做T·隔夜恢复底仓")
                    note("卖单未完成，恢复底仓")
                else:
                    st.trim_to = None
                    size = min(held//100, int(ctx.portfolio.total_value*rules.overlay/
                                               len(ctx.stocks)/c/100))*100
                    if style=="t" and size and ok and signal:
                        ctx.order(s,size,limit_price=min(c*1.01,bottom+.40*(top-bottom)),reason="做T·开盘加仓")
                        note("申请做T")
                    else:
                        note("持有底仓")
                continue

            if style=="swing":
                confirmed = (c>st.roof*1.01 and volume_ratio>=1.2) or min(c,prev)>st.roof
            else:
                confirmed = (c>ma20 and closes[-5:].mean()>closes[-10:].mean()
                             and c/closes[-6]-1>max(0.,benchmark5)
                             and (volume_ratio>=1.2 or prev>closes[-21:-1].mean()))
            if rules.promote and confirmed and not st.trend:
                st.trend = True
                st.trim_to = None
                st.peak = c
                note("突破确认" if style=="swing" else "反弹升级趋势")
            elif st.trend:
                if c<_trail(h,st,rules):
                    exit_all("趋势跟踪退出")
                else:
                    note("趋势持有")
            elif style=="bounce":
                if c>=st.entry*(1+rules.bounce_target) or st.age>=rules.bounce_days:
                    exit_all("反弹止盈或超时")
                else:
                    note("短反弹观察")
            else:
                if st.trim_to is not None and held<=st.trim_to:
                    st.reduced,st.trim_to = True,None
                upper = st.floor+.8*(st.roof-st.floor)
                if c>st.roof and rules.promote:
                    note("待确认突破")
                elif st.reduced and c<(st.floor+st.roof)/2:
                    exit_all("余仓跌回箱体中线")
                elif max(c,prev)>=upper and (c<prev or not rules.promote) and not st.reduced:
                    if not rules.promote:
                        exit_all("固定箱顶退出")
                    else:
                        st.trim_to = held//200*100
                        ctx.order_target(s,st.trim_to,reason="上沿回落减仓")
                        note("申请减仓")
                else:
                    note("波段持有")
    return dict(initialize=initialize,on_open=on_open,handle_data=handle_data)


def compare(data, *, rules=None, styles=("t","core","swing","bounce","hold"), **params):
    """Each portfolio starts with the same cash and independent state."""
    return {name:run_backtest(data=data,**params,**callbacks(name,rules)) for name in styles}


def performance(runs):
    rows = pd.DataFrame({NAMES[k]:r.metrics for k,r in runs.items()}).T
    if "hold" in runs:
        rows["vs_hold"] = rows.total_return-runs["hold"].metrics.total_return
    return rows


def t_pairs(result):
    """Closed overlay lots only. Unpaired buys remain in the portfolio P&L."""
    pending, rows = {}, []
    for t in result.trades.itertuples():
        if t.reason == "做T·开盘加仓":
            pending[t.code] = t
        elif t.code in pending and t.filled<0:
            buy = pending.pop(t.code)
            if t.reason not in {"做T·尾盘归还底仓","做T·隔夜恢复底仓"} or buy.filled!=-t.filled:
                continue
            rows.append(dict(股票=t.code,买入日=buy.date,卖出日=t.date,当日完成=buy.date==t.date,
                             股数=buy.filled,净差额=round(t.turnover-buy.turnover-t.cost-buy.cost,2)))
    return pd.DataFrame(rows,columns=["股票","买入日","卖出日","当日完成","股数","净差额"])
