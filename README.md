# A 股日线策略回测

[在 Google Colab 打开](https://colab.research.google.com/github/morewnutri/stock_backtest/blob/main/Backtest.ipynb) · [策略 Cell 源码](examples/strategy.py) · [买入持有与两组均线对照](examples/compare.py)

针对指定沪深主板股票的组合研究。可以把上证指数作为信号，把沪深 300 单独作为业绩基准。策略使用回调函数，接口借鉴聚宽的使用习惯，聚宽脚本需按下表改写。仅模拟交易，不接券商。

## 新增 · 三套日线策略对照

[在 Colab 打开三策略实验](https://colab.research.google.com/github/morewnutri/stock_backtest/blob/main/ThreeStrategies.ipynb) · [策略源码](stock_backtest/strategies.py) · [运行示例](examples/three_strategies.py)

按顺序执行，默认用粤电力 A 的 2023–2025 年历史日线。也可在已安装本仓库最新代码的环境运行 `python examples/three_strategies.py`。多只股票共用一个账户，预算按股票数均分。数据模式 online 失败即停止，csv 读取本地快照，demo 仅验证程序。先固定时间窗口与参数，再更换标的或留出样本检验。研究阈值没有做收益优化。

### 如何判断策略有效性

三套策略实验只需安装和运行两个代码单元。第二个单元独立导入 Costs、配置股票、获取行情并运行七个独立账户。下列比较用途不同。

| 研究问题 | 做 T | 波段 | 反弹 |
|---|---|---|---|
| 目标环境 | 20 日窄箱内 | 40 日宽箱内 | 10 日跌至少 5% 且低于 MA20 |
| 形态后价格观察期 | 1 日 | 10 日 | 5 日 |
| 账户对照 | 底仓规则相同，关闭做 T | 固定上沿退出 | 固定止盈、止损、持有期，不升级趋势 |

**信号质量**　每只股票分别比较该环境中有信号日与无信号日。收盘识别形态，在指数和交易状态过滤相同的前提下，从下一交易日开盘跟踪到第 N 个交易日收盘。用动态复权后的股票涨幅减完全同段的沪深 300 涨幅，再比较两组均值。做 T 检验加仓形态，波段和反弹检验入场形态。这里观察价格表现，不要求真实持仓、成交或可卖股数，不扣费。次日停牌和到期不足不参与均值。期末碰到停牌按估值处理。没有有效样本显示缺失。窗口可能重叠，不能把次数当成独立试验数。

**交易规则增量**　策略与对照从相同本金出发，使用同一数据和费用，按实际模拟撮合。波段对照同时改变减仓方式与突破跟踪，检验两者的组合效果。退出后可能有不同的再入场路径。平均仓位不同，正增量也可能来自额外市场风险。没有买入或两账户净值相同，不能推断策略有效或无效。

**环境归因**　每个股票日采用前一次收盘的环境标签。将每日持仓市值变化、交易现金流、费用和除权碎股补偿合并。逐股加总先核对账户净值变化，再按环境汇总策略与对照差额。多股同时交易按股票日计数。离开形态之后的盈亏继续保留。年度增量也从同一净值差推算。合成数据仅供检验程序。

**全期比较**　沪深 300 按首个交易日前收至期末计算。同股买入持有按默认 80% 总预算，首个回测日收盘下单、下一交易日开盘尝试成交。分开考察净收益、仓位、费用、回撤和资金空置。回测不能证明未来有效，建议先确定参数，再在未参与选择的股票或时段复验。

### 如何读结果

每组独立开账，同一份行情、费用与日期。上证收盘低于 MA60 且 MA20 低于五日前时暂停新增，退出仍执行。index_filter=False 可关闭。持有对照不做择时。沪深300是业绩基准，也是反转确认的参照。信号只读取当时可见历史，不引用今天的 Cell 1、七张表或事后公告。

1. **窄箱底仓做 T**。以前 20 天最高和最低价定箱，宽度 3%–12%。位置 10%–60% 且回升时申请 40% 底仓。已有底仓且位置 3%–33% 回升时，次日开盘限价加仓至多 25% 的增量，且不超过旧仓股数。仅按实际买到的数量提交收盘卖旧仓单，限价为开盘价上浮 0.8% 向上取分。收盘未成则保留隔夜风险，次日申请恢复底仓。跌破原箱底 2%、较首次开仓跌 7% 或收盘高点回撤 8% 时退出。对照 core 用相同底仓规则，省略 T 操作。优先看两账户净收益差，二者风险敞口会有差异。t_pairs 仅统计股数匹配的往返成交，整体损益以账户曲线为准。
2. **宽箱波段**。以前 40 天定箱，宽度 10%–30%。位置 5%–30% 回升时申请 80% 仓位，建仓后固定支撑压力。上沿 80% 附近回落减约一半，余仓跌回中线退出。放量 1.2 倍且突破 1%，或连续两收盘高于箱顶，转趋势跟踪。跌破原支撑 2% 或较首次开仓跌 7% 退出。箱体均要求后半段最低价不低于前半段的 98%，首尾净变化绝对值不超过箱宽的 55%。回升要求收盘高于昨收且在日内区间上半部。
3. **反弹转趋势**。10 日跌至少 5%，当日涨至少 1%，3 日回报非负，仍在 MA20 下且当日低点不创新低。先按反弹管理，持有最多 5 个有效交易日、5% 止盈、4% 止损或失守入场信号日近 5 日低点退出。若站上 MA20、MA5 高于 MA10、5 日收益为正且跑赢沪深300，同时放量至前 20 日均量的 1.2 倍或连续两日站上 MA20，则优先升级为趋势持有。此处只检验量价假设，没有复刻同花顺吸筹指标或判断政策和业绩。

后两套的趋势退出线取 MA10 与确认以来最高收盘减 2.5 倍 ATR14 的较高值，原风险退出条件保留。promote=False 可对照固定箱顶退出、反弹不升级。所有止损均由收盘触发，次日开盘尝试执行，跳空、停牌、涨跌停会改变实际损益。未平仓按市值估值。个股与板块不同，阈值独立设置。

```python
from stock_backtest.strategies import Rules, callbacks
from stock_backtest import run_backtest

# params 和 bars 使用下文的行情快照或三策略笔记本生成。
result = run_backtest(**params, data=bars, initial_cash=100000,
                      **callbacks("bounce", Rules(promote=False)))
result.show()
```

## 第一次运行

1. 打开上方 Colab。执行安装、离线自检。建议先在云端硬盘保存自己的副本。每个新运行时都需要安装一次。
2. 最后一个 Cell 修改 `STOCKS`、`START`、`END`、`INITIAL_CASH`、`BENCHMARK` 和 `INDICES`。把自己的信号写进 `handle_data(ctx)`。
3. 选择数据模式并执行。默认 `online` 下载 BaoStock 不复权日线和交易日历。`demo` 使用可复现的合成价格及工作日日历，只测试代码。`csv` 读取本地快照。线上失败会报错，不会自动改用模拟价格。
4. 看净收益、超额、回撤和成交。如果没有成交，先看 `result.orders`。空表表示没有产生非零委托，拒单原因在 `detail`。回测末日不强制清仓，未实现盈亏计入期末净值。
5. 多次试验同一批数据，只需重新定义策略并用 `data=bars` 运行回测。也可以把下面的安装和策略代码放到已有 Notebook 尾部，不会运行其他选股 Cell。

### 加入自己的 Colab

安装 Cell 与示例 Notebook 固定到经过测试的引擎提交。更新代码时替换提交号，在全新运行时安装。不要在同一进程混用不同版本。

```python
%pip install -q "stock-backtest-cn[online] @ git+https://github.com/morewnutri/stock_backtest.git@8d698c2942bf070491166751ef1ab621670969e2"
```

策略 Cell。示例用粤电力 A 演示指数过滤和双均线。参数仅用于说明调用方式。

```python
from stock_backtest import run_backtest, Costs

def initialize(ctx):
    ctx.g.slow = 30

def handle_data(ctx):
    market = ctx.history("上证指数", 60)
    ok = market.iloc[-1] > market.mean()
    ctx.record(market_ok=bool(ok))
    for s in ctx.stocks:
        price = ctx.history(s, ctx.g.slow)
        trend = price.tail(10).mean() > price.mean()
        held = ctx.position(s).total_amount
        if ok and trend and not held:
            ctx.order_target_percent(s, 0.9 / len(ctx.stocks), reason="趋势入场")
        elif held and not (ok and trend):
            ctx.order_target(s, 0, reason="条件失效")

result = run_backtest(
    stocks=["000539.SZ"], start="2023-01-01", end="2025-12-31",
    initial_cash=100_000, indices=["上证指数"], benchmark="沪深300",
    warmup=120, costs=Costs(commission=0.0003, minimum=5, slippage_bps=5),
    initialize=initialize, handle_data=handle_data,
)
result.show()
```

`stocks` 也可传单个字符串。股票支持 `000539`、`sz.000539`、`000539.SZ`、`000539.XSHE` 等格式。指数使用带交易所的代码或别名。**000001.SH 是上证指数，裸 000001 会按深市股票处理**。已提供上证指数、上证综指、深证成指、沪深 300、中证 500、中证 1000、上证 50、创业板指、科创 50 等别名，代码中中文别名不带空格。可用范围仍取决于数据源和起止日期。

## 决策时点

| 回调 | 能看到的日线 | ctx.price(s) | 委托何时撮合 |
|---|---|---|---|
| initialize(ctx) | 预热期，截止首日前一交易日 | 预热末收盘价 | 仅初始化变量 |
| on_open(ctx)，可选 | 截止上一交易日 | 今日开盘价 | 当天收盘 |
| handle_data(ctx) | 截止当日收盘 | 今日收盘价 | 下一交易日开盘 |

每天先解锁可卖股数、处理除权参考价变化，撮合昨收指令，再运行开盘后回调。收盘时先撮合开盘后指令，再运行收盘后回调。最后记账。开盘后回调可以用来检验已有底仓的日内调整，例如昨晚计划次日开盘买，开盘后决定当天收盘卖多少旧仓。不能根据尚未出现的收盘价决定按该收盘价成交。

| 接口 | 用法 |
|---|---|
| `ctx.date / ctx.phase / ctx.g` | 当前交易日、回调阶段、仅在本次回测持久的自定义状态 |
| `ctx.stocks / ctx.indices / ctx.benchmark` | 标准化代码，indices 包含业绩基准。指数不可下单 |
| `ctx.history(s, 20)` | 最近 20 根收盘价，返回 Series。数据不足抛错，可增加 warmup |
| `ctx.history(s, 61, ["high","low","close","volume"])` | 返回副本，默认动态复权。算此前 60 日箱体可用 `h.iloc[:-1]` 排除今天 |
| `ctx.history(s, 20, adjusted=False, skip_paused=True)` | 原始价格，只保留交易中的日线。默认保留停牌日并用上次收盘估值 |
| `ctx.position(s)` | total_amount、closeable_amount、avg_cost、price、value。空仓数量为零 |
| `ctx.portfolio` | cash、total_value、positions。按股票代码读取持仓快照 |
| `ctx.order(s, 100)` | 增减股数，正买负卖 |
| `ctx.order_target(s, 0)` | 按目标股数下单，零表示申请清仓 |
| `ctx.order_target_value(s, 20000)` | 目标市值，按信号时点价格折算成整手 |
| `ctx.order_target_percent(s, 0.3)` | 目标占总资产比例 0～1。按信号价算股数，实际成交比例随跳空和费用变化 |
| `ctx.record(fast=ma, state="等待")` | 记录标量，保存在 result.records 的 open.* 或 close.* 列 |

四个委托方法均可传 `reason="原因"` 和 `limit_price=10.5`。限价仅对指定的那一次撮合有效，买入最高价或卖出最低价。不会搜索整日高低价模拟盘中成交。每个回调中每股最多一笔非零委托。资金不足先按可买整手部分成交，未成交部分不延期，需由策略在后续时点重新判断。

**避免未来数据**。策略只通过上述接口读取行情。不要在回调里直接访问外部整段 DataFrame、私有引擎对象、今天的七张表或回测结束后才公布的公告。选股回测需要当日已知的历史股票池，固定几只今天选出的股票只能回答这组标的在历史上的表现。

## 行情快照

```python
from stock_backtest import load_baostock, save_data, load_csv
params = dict(stocks=["000539.SZ"], start="2023-01-01", end="2025-12-31",
              indices=["上证指数"], benchmark="沪深300", warmup=120)
bars = load_baostock(**params)
save_data(bars, "/content/data_01")  # 使用新目录。长期保存可换到已挂载的 Drive
bars = load_csv("/content/data_01")
result = run_backtest(**params, data=bars, initialize=initialize, handle_data=handle_data)
```

- 也可传入 `data={"000539.SZ": df1, "000300.SH": df2, "000001.SH": df3}`。每张表按日一行，日期是 `date` 列或 DatetimeIndex，使用无时区的日期，包含预热期。CSV 文件名例如 `000539.SZ.csv`，UTF-8 编码。行情文件和回测结果分别存放。
- 股票必填 `date,open,high,low,close,volume,preclose,tradestatus,isST`，不复权，成交量按股，preclose 为当日交易所前收参考价，交易状态 1 正常、0 停牌，风险警示 1 是、0 否。可带 `amount,turn,code,adjustflag`，adjustflag 如有必须为 3。可以同时提供 `upper_limit,lower_limit` 覆盖默认涨跌停价格。指数必填 `date,open,high,low,close`。
- 在线模式按上海时间检查截止日，当天 17 点前拒绝载入当天日线，这是框架的保守等待时间。用 BaoStock 交易日历核对每只标的和指数。网络不通可在能访问行情服务的电脑保存快照后上传到 Colab。用固定结束日可减少供应商延迟造成的问题。
- 本地输入默认以基准指数日期为交易日历。请核对实际起止日。要检查基准本身漏日，传 `sessions=独立交易日序列`，覆盖预热和测试区间。共同缺日无法仅靠同一份基准发现。禁止用工作日列表代替真实交易日历做正式测试。缺失日不会擅自当成停牌。新上市、退市或历史不足导致无法对齐时，按可比区间另跑。
- 动态复权只调整价格字段。将前一日收盘与次日前收参考价之比逐日累乘得到 F，历史价换算为 `raw[t] * F[t] / F[当前日]`。成交使用不复权价格。出现参考价跳变时，旧委托失效，持仓按比例换算成整数股，碎股价值转现金，记录在 events。相当于近似立即再投资，依赖前收口径准确，不逐项还原分红到账日、红利税、配股选择权和真实到账股数。对除权敏感的策略需要独立核对。

## 撮合假设和结果

- 支持沪深主板普通 A 股、多股共享现金、只做多、无杠杆。买入按 100 股整手处理，允许一次卖出全部可卖尾股。模拟 T+1，当天新增仓位当天不可卖。相同时点先卖后买，同方向按提交顺序。持仓没有自动止损、自动再平衡或强制平仓。
- 明确停牌不成交，风险警示股票禁止新买。常规主板按前收参考价上下 10% 估计涨跌停，风险警示在 2026-07-06 前按 5% 估计。买入触及涨停或卖出触及跌停时保守拒单。特殊交易日请给准确上下限或剔除，不支持 IPO 无涨跌幅期、特殊复牌、退市整理等特殊制度。不模拟竞价队列、冲击成本、容量、盘中逐笔委托及真实高频做 T。
- 默认佣金万三、单笔最低 5 元。过户费在 2022-04-29 前后按双边万分之 0.2 / 0.1 估计。卖出印花税在 2023-08-28 前后按千分之 1 / 0.5 估计。滑点双边各 5 bp，作为独立成本扣除，成交价仍显示原价。费用按项四舍五入到分。可用 `Costs(commission=..., minimum=..., transfer=..., stamp=..., slippage_bps=...)` 改写，除最低金额和滑点外均用小数比例。早期制度及券商收费应另行校准。
- `result.metrics` 是数值序列，`result.summary()` 是格式化中文摘要。收益按现金加持仓市值计算，基准从首日前收起算，超额是两者累计收益率之差。最大回撤含初始净值 1，年化按 252 日，夏普以零无风险利率和日收益样本标准差估算。胜率按某只股票从开仓到清仓的完整周期统计，未平仓不进分母。分批加仓按移动平均成本，周期回报的分母是周期累计买入支出。
- `result.daily / monthly / positions / trades / orders / cycles / events / records` 可直接在 Colab 查看。订单详情包括 `T+1`、`suspended`、`risk_warning`、`limit_up`、`limit_down`、`ex_date_recheck`、`price_guard`、`cash` 等。末日收盘订单标记 `expired`。
- `result.show()` 打印摘要与最近成交并画图，`result.plot().savefig("curve.png")` 保存图片，`result.export("results/run_01")` 导出 CSV 和配置。为复现结果，另存策略代码、版本和数据快照。示例参数未优化，历史模拟不保证未来收益。

## 本地开发

```bash
python -m pip install -e ".[online]"
python -m unittest discover -s tests -v
python examples/strategy.py
python examples/compare.py
```

Python 3.10+。测试无需联网，使用构造行情和模拟 BaoStock 响应，覆盖时序、T+1、成本、除权参考价、指数对齐、数据缺口及导出等。在线服务连通性另行验证。

参考资料包括 [BaoStock API](https://github.com/zxygithub/baostock/blob/master/docs/pythonAPI.md)、[上交所交易规则](https://www.sse.com.cn/lawandrules/sselawsrules2025/trade/universal/c/c_20260424_10816492.shtml)、[深交所交易规则](https://www.szse.cn/lawrules/rule/trade/current/t20260424_620190.html)与[证券交易印花税公告](https://fgk.chinatax.gov.cn/zcfgk/c102416/c5211343/content.html)。
