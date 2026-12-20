"""Raw daily bars, explicit exchange codes and strict trading-session alignment."""
from __future__ import annotations

import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

ALIASES = {"上证指数": "000001.SH", "上证综指": "000001.SH", "深证成指": "399001.SZ",
           "沪深300": "000300.SH", "中证500": "000905.SH", "中证1000": "000852.SH",
           "创业板指": "399006.SZ", "上证50": "000016.SH", "科创50": "000688.SH"}
OHLC = ["open", "high", "low", "close"]


def symbol(value):
    """Use explicit exchange for indices. Bare six digits denote a stock."""
    if not isinstance(value, str):
        raise ValueError("证券代码请用字符串，保留前导零")
    s = value.strip().upper().replace(".XSHG", ".SH").replace(".XSHE", ".SZ")
    s = ALIASES.get(s, s)
    if re.fullmatch(r"(SH|SZ)\.\d{6}", s):
        s = s[3:] + "." + s[:2]
    if re.fullmatch(r"\d{6}", s):
        s += ".SH" if s.startswith("6") else ".SZ"
    if not re.fullmatch(r"\d{6}\.(SH|SZ)", s):
        raise ValueError(f"无法识别代码 {value!r}，例如 000539.SZ 或 上证指数")
    return s


def symbols(values):
    if isinstance(values, str):
        values = [values]
    return tuple(dict.fromkeys(map(symbol, values)))


def universe(stocks, indices, benchmark):
    stocks = symbols(stocks)
    if not stocks:
        raise ValueError("至少选择一只股票")
    for s in stocks:
        if not re.fullmatch(r"(60[0135]\d{3}\.SH|00[0123]\d{3}\.SZ)", s):
            raise ValueError(f"{s} 不属于支持的沪深主板股票代码范围")
    values = [indices] if isinstance(indices, str) else list(indices)
    if any(re.fullmatch(r"\d{6}", str(v)) for v in [benchmark, *values]):
        raise ValueError("指数必须注明交易所或使用中文别名，例如 000001.SH")
    refs = symbols([benchmark, *values])
    if set(stocks) & set(refs):
        raise ValueError("股票与指数代码冲突")
    return stocks, refs


def _dates(values):
    d = pd.DatetimeIndex(pd.to_datetime(pd.Index(values).astype(str), errors="raise"))
    if d.tz is not None or d.hasnans or not d.equals(d.normalize()) or d.has_duplicates:
        raise ValueError("日线日期应唯一、无时区、无空值和时分秒")
    return d


def _normalize(raw, s, stock):
    f = raw.copy(deep=True)
    f.index = _dates(f.pop("date") if "date" in f else f.index)
    f = f.sort_index()
    f.index.name = "date"
    if f.empty or f.columns.has_duplicates:
        raise ValueError(f"{s} 空数据或重复列")
    required = OHLC + (["volume", "preclose", "tradestatus", "isST"] if stock else [])
    if not set(required) <= set(f):
        raise ValueError(f"{s} 缺列 {sorted(set(required)-set(f))}")
    if "code" in f and not f.code.map(symbol).eq(s).all():
        raise ValueError(f"{s} 代码不匹配")
    if "adjustflag" in f and not pd.to_numeric(f.adjustflag).eq(3).all():
        raise ValueError(f"{s} 必须使用不复权行情")
    for col in set(OHLC + ["preclose", "volume", "amount", "turn", "tradestatus",
                           "isST", "upper_limit", "lower_limit"]) & set(f):
        f[col] = pd.to_numeric(f[col], errors="coerce")
    if stock:
        if not f.tradestatus.isin([0, 1]).all():
            raise ValueError(f"{s} 交易状态缺失")
        active = f.tradestatus.eq(1)
        if not f.loc[active, "isST"].isin([0, 1]).all():
            raise ValueError(f"{s} 缺少风险警示状态")
        if not np.isfinite(f.loc[active, ["volume", "preclose"]]).all().all() or (
                f.loc[active, ["volume", "preclose"]] <= 0).any().any():
            raise ValueError(f"{s} 交易日成交量或前收异常")
        # Only an explicit suspension permits a carried valuation. No gap filling.
        mark = f.close.where(active).ffill()
        if not active.iloc[0] and f.preclose.iloc[0] > 0:
            mark = mark.fillna(f.preclose.iloc[0])
        for col in OHLC:
            f.loc[~active, col] = mark[~active]
        f.loc[~active, "volume"] = 0
        f.loc[~active, "preclose"] = mark[~active]
        f.loc[~active, "isST"] = f.isST.ffill()[~active]
        for col in ("amount", "turn"):
            if col in f:
                f.loc[~active, col] = 0
        if ("upper_limit" in f) != ("lower_limit" in f):
            raise ValueError("应同时提供 upper_limit 和 lower_limit")
        if "upper_limit" in f:
            lim = f.loc[active, ["lower_limit", "upper_limit"]]
            if (not np.isfinite(lim).all().all() or (lim.lower_limit < 0).any()
                    or (lim.upper_limit <= lim.lower_limit).any()):
                raise ValueError(f"{s} 涨跌停价异常")
    else:
        f["tradestatus"] = 1
        f["isST"] = 0
        f["preclose"] = f.close.shift().fillna(f.open)
    x = f[OHLC]
    bad = (~np.isfinite(x).all(axis=1) | x.le(0).any(axis=1) |
           (x.high < x.max(axis=1)) | (x.low > x.min(axis=1)))
    if bad.any():
        raise ValueError(f"{s} OHLC异常或首日停牌无法估值 {f.index[bad][0].date()}")
    return f


def prepare(data, stocks, refs, start, end, warmup, sessions=None):
    normalized = {symbol(k): v for k, v in data.items()}
    if len(normalized) != len(data):
        raise ValueError("数据包含重复证券别名")
    missing = set(stocks + refs) - normalized.keys()
    if missing:
        raise ValueError(f"缺少行情 {sorted(missing)}")
    bars = {s: _normalize(normalized[s], s, s in stocks) for s in stocks + refs}
    cal = bars[refs[0]].index if sessions is None else _dates(sessions).sort_values()
    days = cal[(cal >= start) & (cal <= end)]
    if days.empty:
        raise ValueError("区间没有可用交易日")
    if sessions is None and (end - days[-1]).days > 10:
        raise ValueError("基准末日距请求截止日超过 10 天，请核对数据或提供独立 sessions")
    before = cal[cal < days[0]]
    if len(before) < warmup:
        raise ValueError(f"预热不足，需要 {warmup} 个交易日，实际 {len(before)}")
    grid = before[-warmup:].append(days)
    factors = {}
    for s, f in bars.items():
        f = f.loc[grid[0]:grid[-1]].copy()
        if not f.index.equals(grid):
            diff = grid.symmetric_difference(f.index)
            raise ValueError(f"{s} 交易日不一致 {diff[0].date()} 等共 {len(diff)} 日，"
                             "请核实上市日期、停牌记录及行情完整性")
        # F(t)/F(t-1) uses information only available by t's ex-date.
        factors[s] = (f.close.shift() / f.preclose).fillna(1.0).cumprod()
        bars[s] = f
    return bars, factors, days


def _query(rs):
    rows = []
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    if rs.error_code != "0" or not rows:
        raise RuntimeError(f"BaoStock 无数据或查询失败 {rs.error_code} {rs.error_msg}")
    return pd.DataFrame(rows, columns=rs.fields)


def load_baostock(stocks, start, end, *, indices=(), benchmark="沪深300", warmup=120,
                   retries=2):
    """Download a complete snapshot, validate against BaoStock's own calendar."""
    import baostock as bs
    names, refs = universe(stocks, indices, benchmark)
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    if start > end or not isinstance(warmup, int) or warmup < 1 or retries < 0:
        raise ValueError("检查日期、预热天数或重试次数")
    now = pd.Timestamp.now(tz="Asia/Shanghai")
    today = now.tz_localize(None).normalize()
    if end > today or (end == today and now.hour < 17):
        raise ValueError("仅使用已完成日线，上海时间17点前请将截止日设为昨天或更早")
    begin = (start - pd.Timedelta(days=warmup * 2 + 40)).date().isoformat()
    finish = str(end.date())
    for attempt in range(retries + 1):
        try:
            login = bs.login()
            if login.error_code != "0":
                raise RuntimeError(login.error_msg)
            calendar = _query(bs.query_trade_dates(start_date=begin, end_date=finish))
            all_dates = _dates(calendar.calendar_date)
            if (not all_dates.equals(pd.date_range(begin, finish)) or
                    not calendar.is_trading_day.isin(["0", "1"]).all()):
                raise ValueError("交易日历不完整，请检查起止日期")
            cal = all_dates[calendar.is_trading_day.eq("1")]
            pre = cal[cal < start]
            if len(pre) < warmup:
                raise ValueError("交易日历无法覆盖预热窗口")
            # Include a few extra observations to value suspensions at warmup start.
            beg = str(pre[max(0, len(pre)-warmup-15)].date())
            data = {}
            for s in names + refs:
                fields = "date,code,open,high,low,close,volume,amount"
                if s in names:
                    fields += ",preclose,turn,tradestatus,isST,adjustflag"
                query_code = s[-2:].lower() + "." + s[:6]
                try:
                    frame = _query(bs.query_history_k_data_plus(
                        query_code, fields, start_date=beg, end_date=finish,
                        frequency="d", adjustflag="3"))
                except Exception as exc:
                    raise RuntimeError(f"{s} 获取失败 {exc}") from exc
                if s in names:
                    active = frame.tradestatus.eq("1")
                    frame = frame.loc[active.cummax()]
                data[s] = frame
            snapshot = prepare(data, names, refs, start, end, warmup, cal)[0]
            for f in snapshot.values():
                f["data_source"] = "BaoStock"
            return snapshot
        except Exception as exc:
            if attempt == retries:
                raise RuntimeError(f"在线数据未通过验证，请检查网络、日期或改用本地数据。{exc}") from exc
            time.sleep(1 + attempt)
        finally:
            try:
                bs.logout()
            except Exception:
                pass


def save_data(data, folder):
    """Write a new snapshot; refuse to overwrite an earlier one."""
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=False)
    for key, frame in data.items():
        f = frame if "date" in frame else frame.rename_axis("date").reset_index()
        f.to_csv(root / (symbol(key) + ".csv"), index=False, float_format="%.17g")


def load_csv(folder):
    files = sorted(Path(folder).glob("*.csv"))
    if not files:
        raise ValueError("未发现行情 CSV 文件")
    out = {}
    for p in files:
        s = symbol(p.stem)
        if s in out:
            raise ValueError(f"重复行情文件 {s}")
        out[s] = pd.read_csv(p, dtype={"code": str}, float_precision="round_trip")
    return out
