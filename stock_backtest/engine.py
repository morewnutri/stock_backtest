"""Long-only A-share daily auction simulator. No orders are sent to a broker."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace

import pandas as pd

from .data import OHLC, load_baostock, prepare, symbol, universe
from .report import Result


def _cent(value):
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Costs:
    commission: float = 0.0003
    minimum: float = 5.0
    transfer: float | None = None
    stamp: float | None = None
    slippage_bps: float = 5.0

    def __post_init__(self):
        for k, v in asdict(self).items():
            if v is None and k in ("transfer", "stamp"):
                continue
            if not math.isfinite(v) or v < 0 or (k in ("commission", "stamp", "transfer")
                                                and v >= 1):
                raise ValueError(f"费用参数无效 {k}")

    def calculate(self, amount, sell, day):
        transfer = self.transfer
        if transfer is None:
            transfer = 0.00001 if day >= pd.Timestamp("2022-04-29") else 0.00002
        stamp = self.stamp
        if stamp is None:
            stamp = 0.0005 if day >= pd.Timestamp("2023-08-28") else 0.001
        return dict(commission=_cent(max(self.minimum, amount * self.commission)),
                    transfer=_cent(transfer * amount), stamp=_cent(stamp * amount) if sell else 0.,
                    slippage=_cent(amount * self.slippage_bps / 10000))


@dataclass(frozen=True)
class Position:
    total_amount: int
    closeable_amount: int
    avg_cost: float
    price: float

    @property
    def value(self):
        return self.total_amount * self.price


@dataclass(frozen=True)
class Portfolio:
    cash: float
    positions: dict

    @property
    def total_value(self):
        return self.cash + sum(p.value for p in self.positions.values())


@dataclass
class _Holding:
    qty: int = 0
    available: int = 0
    basis: float = 0.0
    entry: object = None
    pnl: float = 0.0
    invested: float = 0.0


@dataclass(frozen=True)
class _Intent:
    signal_date: pd.Timestamp
    phase: str
    code: str
    shares: int
    limit_price: float | None
    reason: str


class Context:
    """Strategy surface. ctx.g is fresh for every run."""
    def __init__(self, engine):
        self._engine = engine
        self.stocks = engine.stocks
        self.indices = engine.refs
        self.benchmark = self.indices[0]
        self.g = SimpleNamespace()

    @property
    def phase(self):
        return self._engine.phase

    @property
    def date(self):
        return self._engine.day

    @property
    def portfolio(self):
        e = self._engine
        return Portfolio(e.cash, {s: self.position(s) for s in self.stocks if e.book[s].qty})

    def position(self, code):
        e, s = self._engine, symbol(code)
        h = e.book[s]
        return Position(h.qty, h.available, h.basis / h.qty if h.qty else 0., self.price(s))

    def price(self, code):
        e, s = self._engine, symbol(code)
        return float(e.mark[s])

    def history(self, code, count, fields="close", *, adjusted=True, skip_paused=False):
        """Series for one field, DataFrame for a list. Open phase excludes today's bar."""
        if not isinstance(count, int) or count < 1:
            raise ValueError("count 应为正整数")
        e, s = self._engine, symbol(code)
        stop = e.i + int(e.phase != "open")
        f = e.bars[s].iloc[:stop]
        if skip_paused:
            f = f.loc[f.tradestatus.eq(1)]
        if len(f) < count:
            raise ValueError(f"{s} 在 {self.date.date()} 之前可用历史不足 {count} 日，请增加 warmup")
        f = f.iloc[-count:][fields].copy()
        if adjusted and s in self.stocks:
            scale = e.factors[s].iloc[:stop].reindex(f.index) / e.factors[s].iat[e.i]
            prices = set(OHLC + ["preclose", "upper_limit", "lower_limit"])
            if isinstance(fields, str):
                if fields in prices:
                    f = f * scale
            else:
                for col in prices.intersection(fields):
                    f[col] = f[col] * scale
        return f

    def record(self, **values):
        self._engine.notes.update({f"{self.phase}.{k}": v for k, v in values.items()})

    def order(self, code, shares, *, limit_price=None, reason=""):
        """Signed share change, positive buys and negative sells."""
        e, s = self._engine, symbol(code)
        if s not in e.book or self.phase == "initialize":
            raise ValueError("仅允许在开盘后或收盘后对股票池内股票下单")
        if not math.isfinite(shares) or int(shares) != shares:
            raise ValueError("股数必须为整数")
        if limit_price is not None and (not math.isfinite(limit_price) or limit_price <= 0):
            raise ValueError("限价应为正数")
        if s in e.pending:
            raise ValueError(f"{s} 同一时点只能提交一笔订单")
        if shares:
            e.pending[s] = _Intent(self.date, self.phase, s, int(shares), limit_price, str(reason))

    def order_target(self, code, shares, **kwargs):
        if shares < 0 or int(shares) != shares:
            raise ValueError("目标股数必须是非负整数")
        self.order(code, shares - self.position(code).total_amount, **kwargs)

    def order_target_value(self, code, value, **kwargs):
        if not math.isfinite(value) or value < 0:
            raise ValueError("目标市值必须为非负数")
        pos = self.position(code)
        target = int(value / pos.price / 100) * 100
        self.order_target(code, target, **kwargs)

    def order_target_percent(self, code, weight, **kwargs):
        if not 0 <= weight <= 1:
            raise ValueError("目标权重应在 0 到 1 之间")
        self.order_target_value(code, self.portfolio.total_value * weight, **kwargs)


def _limits(row, day):
    if hasattr(row, "upper_limit"):
        return row.lower_limit, row.upper_limit
    pct = 5 if row.isST and day < pd.Timestamp("2026-07-06") else 10
    p = Decimal(str(row.preclose))
    return _cent(p * (100 - pct) / 100), _cent(p * (100 + pct) / 100)


class _Engine:
    def __init__(self, stocks, refs, bars, factors, days, cash, costs, source):
        self.stocks, self.refs = stocks, refs
        self.bars, self.factors, self.days = bars, factors, days
        self.rows = {s: list(f.itertuples()) for s, f in bars.items()}
        self.cash = self.initial = float(cash)
        self.costs, self.source = costs, source
        self.book = {s: _Holding() for s in stocks}
        self.pending, self.mark, self.notes = {}, {}, {}
        self.orders, self.cycles, self.equity, self.positions = [], [], [], []
        self.events, self.records = [], []
        self.ctx = Context(self)

    def _mark(self, phase):
        self.phase = phase
        attr = "open" if phase == "open" else "close"
        self.mark = {s: float(getattr(v[self.i], attr)) for s, v in self.rows.items()}

    def _settle(self):
        for s, h in self.book.items():
            h.available = h.qty
            row = self.rows[s][self.i]
            prior = self.rows[s][self.i-1].close
            if abs(prior - row.preclose) < 1e-7:
                continue
            # No future adjustment factors. Convert old exposure at ex-reference;
            # approximate immediate reinvestment and settle fractional shares in cash.
            ratio = prior / row.preclose
            old = h.qty
            if old:
                new = math.floor(old * ratio + 1e-9)
                if new < 1:
                    raise ValueError(f"{s} 除权换算后不足一股，请核实公司行动")
                residual = _cent(old * prior - new * row.preclose)
                self.cash = _cent(self.cash + residual)
                h.qty = h.available = new
                h.basis -= residual
            self.events.append(dict(date=self.day, code=s, ratio=ratio, prior=prior,
                                    preclose=row.preclose, old_shares=old, new_shares=h.qty,
                                    cash_in_lieu=residual if old else 0.))
            if s in self.pending:
                self._log(self.pending.pop(s), "rejected", "ex_date_recheck")

    def _log(self, order, status, detail="", qty=0, amount=0., fees=None, pnl=0.):
        charges = fees or dict(commission=0., transfer=0., stamp=0., slippage=0.)
        self.orders.append(dict(**asdict(order), date=self.day, auction=self.phase,
                                status=status, detail=detail, filled=qty,
                                price=self.mark[order.code] if qty else None,
                                turnover=amount, **charges, cost=_cent(sum(charges.values())),
                                realized_pnl=pnl, cash_after=self.cash))

    def _buy_size(self, wanted, price):
        lo, hi = 0, min(wanted // 100, int(self.cash / price / 100))
        while lo < hi:
            k = (lo + hi + 1) // 2
            amount = _cent(price * k * 100)
            fees = self.costs.calculate(amount, False, self.day)
            if _cent(amount + sum(fees.values())) <= self.cash:
                lo = k
            else:
                hi = k - 1
        return lo * 100

    def _match(self, order):
        s, wanted = order.code, abs(order.shares)
        sell = order.shares < 0
        row, h, price = self.rows[s][self.i], self.book[s], self.mark[s]

        def reject(detail):
            self._log(order, "rejected", detail)

        if not row.tradestatus:
            return reject("suspended")
        if row.isST and not sell:
            return reject("risk_warning")
        lower, upper = _limits(row, self.day)
        if not sell and price >= upper - 1e-8:
            return reject("limit_up")
        if sell and price <= lower + 1e-8:
            return reject("limit_down")
        if order.limit_price is not None:
            if (sell and price < order.limit_price) or (not sell and price > order.limit_price):
                return reject("price_guard")
        if sell:
            if not h.qty:
                return reject("no_position")
            qty = min(wanted, h.available)
            if not qty:
                return reject("T+1")
            if qty != h.available:
                qty = qty // 100 * 100
            if not qty:
                return reject("lot_size")
            detail = "T+1" if wanted > h.available and h.qty > h.available else "position_or_lot"
        else:
            qty = self._buy_size(wanted, price)
            if not qty:
                return reject("lot_size" if wanted < 100 else "cash")
            detail = "cash_or_lot"
        amount = _cent(price * qty)
        fees = self.costs.calculate(amount, sell, self.day)
        cost = _cent(sum(fees.values()))
        pnl = 0.
        if sell:
            if _cent(self.cash + amount - cost) < 0:
                return reject("cash")
            basis = h.basis * qty / h.qty
            pnl = amount - cost - basis
            h.pnl += pnl
            h.basis -= basis
            h.qty -= qty
            h.available -= qty
            self.cash = _cent(self.cash + amount - cost)
            if not h.qty:
                self.cycles.append(dict(code=s, entry=h.entry, exit=self.day,
                                        pnl=_cent(h.pnl), purchases=h.invested,
                                        return_on_purchases=h.pnl/h.invested))
                self.book[s] = _Holding()
        else:
            if not h.qty:
                h.entry = self.day
            h.basis += amount + cost
            h.invested += amount + cost
            h.qty += qty
            self.cash = _cent(self.cash - amount - cost)
        partial = qty != wanted
        self._log(order, "partial" if partial else "filled", detail if partial else "",
                  -qty if sell else qty, amount, fees, _cent(pnl))

    def _auction(self):
        # Sell first; preserve strategy order within each side.
        for o in sorted(self.pending.values(), key=lambda x: x.shares > 0):
            self._match(o)
        self.pending.clear()

    def _snapshot(self, base):
        portfolio = self.ctx.portfolio
        value = portfolio.total_value
        self.equity.append(dict(date=self.day, cash=self.cash, market_value=value-self.cash,
                                equity=value, benchmark_nav=self.mark[self.refs[0]] / base))
        self.records.append(dict(date=self.day, **self.notes))
        for s, p in portfolio.positions.items():
            self.positions.append(dict(date=self.day, code=s, **asdict(p), value=p.value,
                                       unrealized_pnl=p.value-self.book[s].basis))

    def run(self, initialize, on_open, handle_data):
        first = len(self.bars[self.refs[0]]) - len(self.days)
        self.i = first-1
        self.day = self.bars[self.refs[0]].index[self.i]
        self._mark("initialize")
        base = self.mark[self.refs[0]]
        if initialize:
            initialize(self.ctx)
        for self.i, self.day in enumerate(self.days, start=first):
            self.notes = {}
            self._mark("open")
            self._settle()
            self._auction()
            if on_open:
                on_open(self.ctx)
            self._mark("close")
            self._auction()
            handle_data(self.ctx)
            self._snapshot(base)
        for order in self.pending.values():
            self._log(order, "expired", "end_of_test")
        return Result(self, base)


def run_backtest(stocks, start, end, handle_data, *, initialize=None, on_open=None,
                 benchmark="沪深300", indices=(), initial_cash=100000., warmup=120,
                 costs=None, data=None, sessions=None):
    """Run a fresh simulation. Without data, download only complete historical daily bars."""
    names, refs = universe(stocks, indices, benchmark)
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    if start > end or not math.isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("请检查回测区间与初始资金")
    if not isinstance(warmup, int) or warmup < 1:
        raise ValueError("warmup 至少为 1，供基准起始价格使用")
    source = "user" if data is not None else "BaoStock"
    if data is None:
        data = load_baostock(names, start, end, benchmark=refs[0], indices=refs[1:], warmup=warmup)
    bars, factors, days = prepare(data, names, refs, start, end, warmup, sessions)
    sources = {str(v) for f in bars.values() if "data_source" in f
               for v in f.data_source.unique()}
    if "SYNTHETIC" in sources:
        if sources != {"SYNTHETIC"} or any("data_source" not in f for f in bars.values()):
            raise ValueError("演示和其他数据禁止混用")
        source = "SYNTHETIC"
    elif sources == {"BaoStock"} and all("data_source" in f for f in bars.values()):
        source = "BaoStock"
    return _Engine(names, refs, bars, factors, days, initial_cash, costs or Costs(),
                   source).run(initialize, on_open, handle_data)
