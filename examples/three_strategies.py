#@title 运行三策略与对照 · 修改本单元即可
STOCKS = ["000539.SZ"]       # 粤电力 A。多股共用一个账户
START, END = "2023-01-01", "2025-12-31"
CASH = 100_000
MODE = "online"              # online 真实日线 / csv 快照 / demo 合成测试
CSV_DIR = "/content/data_01"
HORIZONS = {"t":1, "swing":10, "bounce":5}  # 只影响信号研究，不改变策略

# 每次执行从本单元加载依赖和数据，避免沿用旧结果。
bars = runs = result = pairs = summary = signals = samples = None
comparison = periods = ledger = annual = None
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
try:
    from IPython.display import display
except ImportError:
    display = print
from stock_backtest import Costs, demo_data, load_baostock, load_csv
from stock_backtest.strategies import Rules, NAMES, performance, t_pairs
from stock_backtest.experiments import (
    experiments, policy_comparison, signal_study, attribution, yearly_increments, t_execution
)

rules = Rules(
    core=.40, overlay=.25, t_spread=.008, narrow=(.03,.12),
    exposure=.80, wide=(.10,.30), stop=.07, trail_atr=2.5,
    bounce_days=5, bounce_stop=.04, bounce_target=.05, index_filter=True,
)
fees = Costs(commission=.0003, minimum=5, slippage_bps=5)
params = dict(stocks=STOCKS, start=START, end=END, indices=["上证指数"],
              benchmark="沪深300", warmup=120)
if MODE=="online":
    bars = load_baostock(**params)
elif MODE=="csv":
    bars = load_csv(CSV_DIR)
elif MODE=="demo":
    bars = demo_data(**params)
else:
    raise ValueError("MODE 只能选 online、csv、demo")

runs = experiments(bars, **params, rules=rules, initial_cash=CASH, costs=fees)
result = runs["t"]  # 可另看 runs["swing"]、runs["bounce"]
summary = performance(runs)
comparison = policy_comparison(runs)
signals, samples = signal_study(runs, bars, horizons=HORIZONS)
periods, ledger = attribution(runs)
annual = yearly_increments(runs)
pairs = t_pairs(result)

if result.config["source"] == "SYNTHETIC":
    print("【合成数据】只能检查流程，不代表历史业绩。")
print(result.config["source"],result.config["stocks"],result.config["start"],"至",result.config["end"])
print("1  同规则对照 · 正增量表示本次扣费后优于对照。买入次数只统计做 T 加仓或另两套入场。")
display(comparison)
print("2  同股、同环境的价格观察 · 次日开盘至第 N 日收盘（%，未扣费）")
print("超额差 = 信号日后个股相对指数的平均涨幅 − 同环境无信号日后的平均超额")
print("只检验形态，未要求持有底仓或实际成交。缺少任一组时无法比较。窗口可能重叠。")
display(signals.fillna("—"))
print("3  环境内外账户归因 · 按前一收盘分组，加总与全期净增量核对")
print("一只股票的一个交易日计一个股票日。做 T 买入次数只计加仓，其他策略计入场。")
display(periods)
print("4  每年相对各自对照多赚或少赚多少元")
display(annual)
print("5  全期净值 · 含空仓、费用、失败订单的后续持仓及期末浮盈亏")
display(pd.concat({NAMES[k]:r.summary()["结果"] for k,r in runs.items()},axis=1))
print("6  做 T 执行质量 · 单独配对只用于查成交，净增量请看表 1")
display(t_execution(result).to_frame().fillna("—"))
for key in ["t","swing","bounce"]:
    r = runs[key]
    print(NAMES[key],"最近成交")
    if len(r.trades):
        display(r.trades[["date","auction","code","filled","price","cost","reason"]].tail(5))
    elif len(r.orders):
        print("未成交",r.orders.detail.value_counts().to_dict())
    else:
        print("无非零委托，检查形态、指数过滤、可交易状态和整手金额。")
fig, axes = plt.subplots(2,1,figsize=(12,7),sharex=True,layout="constrained")
for k,ctrl,color in [("t","core","#017e70"),("swing","swing_fixed","#2756a7"),
                     ("bounce","bounce_fixed","#bd5817")]:
    d = runs[k].daily
    axes[0].plot(d.index,d.nav-1,label=k,color=color)
    axes[1].plot(d.index,d.nav-runs[ctrl].daily.nav,label=f"{k} vs {ctrl}",color=color)
axes[0].plot(d.index,runs["hold"].daily.nav-1,label="Hold",color="#784998")
axes[0].plot(d.index,d.benchmark_nav-1,label="CSI 300",ls="--",color="#566475")
for ax,title in zip(axes,["Net return","Net return minus control"]):
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.axhline(0,color="#a2aeba",lw=.7)
    ax.grid(axis="y",alpha=.2)
    ax.set_ylabel(title)
    ax.legend(ncol=3,frameon=False)
if result.config["source"]=="SYNTHETIC":
    axes[0].set_title("SYNTHETIC DEMO",loc="left")
plt.show()
