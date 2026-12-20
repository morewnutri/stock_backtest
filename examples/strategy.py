"""可直接复制到 Colab 的策略 Cell。默认下载历史行情。"""
from stock_backtest import Costs, demo_data, load_baostock, load_csv, run_backtest

STOCKS = ["000539.SZ", "600900.SH"]  # 粤电力A、长江电力，示例标的
START, END = "2023-01-01", "2025-12-31"
BENCHMARK = "沪深300"
INDICES = ["上证指数", "深证成指"]
WARMUP = 120
MODE = "online"  # online 真实日线 / csv 本地快照 / demo 合成演示
CSV_DIR = "/content/data"
INITIAL_CASH = 100_000


def initialize(ctx):
    ctx.g.fast = 10
    ctx.g.slow = 30


def handle_data(ctx):
    # 每个交易日收盘后运行一次。将这里换成你自己的策略。
    market = ctx.history("上证指数", 60)
    allow = market.iloc[-1] > market.mean()
    ctx.record(market_ok=bool(allow))
    for stock in ctx.stocks:
        close = ctx.history(stock, ctx.g.slow)
        trend = close.tail(ctx.g.fast).mean() > close.mean()
        held = ctx.position(stock).total_amount
        if allow and trend and not held:
            ctx.order_target_percent(stock, 0.9 / len(ctx.stocks), reason="指数与趋势通过")
        elif held and not (allow and trend):
            ctx.order_target_percent(stock, 0, reason="趋势退出")


params = dict(stocks=STOCKS, start=START, end=END, benchmark=BENCHMARK,
              indices=INDICES, warmup=WARMUP)
result = None  # 本次失败时不沿用上次的结果
if MODE == "online":
    bars = load_baostock(**params)
elif MODE == "csv":
    bars = load_csv(CSV_DIR)
elif MODE == "demo":
    bars = demo_data(**params)
else:
    raise ValueError("MODE 请选择 online / csv / demo")
result = run_backtest(**params, data=bars, initial_cash=INITIAL_CASH, initialize=initialize,
                      handle_data=handle_data, costs=Costs(commission=0.0003, slippage_bps=5))
result.show()
