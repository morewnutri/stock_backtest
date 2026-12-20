# 修改标的、日期和模式后执行。默认真实历史日线，下载失败时停止。
from stock_backtest import Costs, demo_data, load_baostock, load_csv
from stock_backtest.strategies import Rules, NAMES, compare, performance, t_pairs

STOCKS = ["000539.SZ"]   # 粤电力 A。多股为一个等预算组合
START, END = "2023-01-01", "2025-12-31"
CASH = 100_000
MODE = "online"           # online、csv、demo
CSV_DIR = "/content/data_01"

params = dict(stocks=STOCKS, start=START, end=END, indices=["上证指数"],
              benchmark="沪深300", warmup=120)
bars = runs = result = pairs = summary = None
if MODE == "online":
    bars = load_baostock(**params)
elif MODE == "csv":
    bars = load_csv(CSV_DIR)
elif MODE == "demo":
    bars = demo_data(**params)
else:
    raise ValueError("MODE 只能选 online、csv、demo")

# 试验参数。只改以下部分时可复用上面的 bars。
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

rules = Rules(
    core=.40, overlay=.25, t_spread=.008, narrow=(.03,.12),
    exposure=.80, wide=(.10,.30), stop=.07, trail_atr=2.5,
    bounce_days=5, bounce_stop=.04, bounce_target=.05,
    index_filter=True, promote=True,
)
fees = Costs(commission=.0003, minimum=5, slippage_bps=5)
runs = result = pairs = summary = None
runs = compare(bars, **params, initial_cash=CASH, rules=rules, costs=fees)
result = runs["t"]       # 改成 runs["swing"] 或 runs["bounce"] 可查看对应明细
summary = performance(runs)
pairs = t_pairs(runs["t"])
if result.config["source"] == "SYNTHETIC":
    print("【合成行情】仅供验证流程，不能解读为真实历史收益。")
print(result.config["source"], result.config["stocks"], result.config["start"], "至", result.config["end"])
print(pd.concat({NAMES[k]:r.summary()["结果"] for k,r in runs.items()},axis=1).to_string())
print("做T相对同规则底仓的净收益差（元）",round(summary.loc[NAMES["t"],"net_profit"]-summary.loc[NAMES["core"],"net_profit"],2))
print("配对完成",len(pairs),"其中当日完成",int(pairs.当日完成.sum()),"次。未配对的敞口已计入账户净值。")
print("以下为三种策略的最近成交。完整记录见 runs[策略名].orders、.trades、.records。")
for key in ["t","swing","bounce"]:
    r = runs[key]
    print(NAMES[key])
    if not r.trades.empty:
        print(r.trades[["date","auction","code","filled","price","cost","reason"]].tail(6).to_string(index=False))
    elif not r.orders.empty:
        print("无成交，委托结果",r.orders.detail.value_counts().to_dict())
    else:
        print("没有非零委托，请检查形态、指数过滤、可交易状态和整手金额。")
fig, axes = plt.subplots(2,1,figsize=(12,7),sharex=True,layout="constrained")
for key,label,color in [("t","Core + T","#007c70"),("core","Core only","#93ae39"),
                        ("swing","Swing","#2454a6"),("bounce","Rebound","#c66116"),
                        ("hold","Hold","#79528f")]:
    d = runs[key].daily
    axes[0].plot(d.index,d.nav-1,label=label,color=color,lw=1.55)
    axes[1].plot(d.index,d.drawdown,color=color,lw=1.25)
axes[0].plot(d.index,d.benchmark_nav-1,label="CSI 300",lw=1.2,ls="--",color="#566475")
axes[0].legend(ncol=3,frameon=False)
for ax,title in zip(axes,["Net return","Drawdown"]):
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.grid(axis="y",alpha=.2)
    ax.set_ylabel(title)
if result.config["source"]=="SYNTHETIC":
    axes[0].set_title("SYNTHETIC DEMO",loc="left")
plt.show()
