"""共用相同行情与首笔成交时点，比较均线参数和买入持有。"""
from stock_backtest import load_baostock, run_backtest
import pandas as pd

params = dict(stocks=["000539.SZ"], start="2023-01-01", end="2025-12-31",
              indices=["上证指数"], benchmark="沪深300", warmup=120)


def compare(data):
    def build_strategy(fast, slow):
        def handle_data(ctx):
            s = ctx.stocks[0]
            if not slow:
                if not ctx.position(s).total_amount:
                    ctx.order_target_percent(s, .95, reason="买入并持有")
                return
            history = ctx.history(s, slow)
            market = ctx.history("上证指数", 60)
            allow = market.iloc[-1] > market.mean()
            if history.tail(fast).mean() > history.mean() and allow:
                if not ctx.position(s).total_amount:
                    ctx.order_target_percent(s, .95, reason="趋势入场")
            elif ctx.position(s).total_amount:
                ctx.order_target(s, 0, reason="退出")
        return handle_data

    cases = {"买入持有": (0, 0), "双均线 5/20": (5, 20), "双均线 10/30": (10, 30)}
    runs = {k: run_backtest(**params, data=data, handle_data=build_strategy(*v))
            for k, v in cases.items()}
    return pd.concat({k: r.summary()["结果"] for k, r in runs.items()}, axis=1)


if __name__ == "__main__":
    print(compare(load_baostock(**params)))
