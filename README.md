# 大资金承接观察

跟踪汇金系/类平准资金在宽基 ETF 上的申赎行为：CORE4（4 只沪深300）为主线，
CORE13 作敏感度对照，POOL18 作结构对照。产出一张可阅读的产品页 + 一份可复算的日频台账。

> 本仓自 `market-lens` 拆分而来（基准提交 `2016078`）。拆分理由：日报线后续要大改，
> 而这条线的口径已经收敛、还要交付给外部读者，需要一个不会被频繁改动的环境。

## 它回答什么、不回答什么

- **回答**：池内份额净申赎多少、处在历史什么档位、连续几天、与当日涨跌什么组合、
  结构上是哪几只贡献的。
- **不回答**：谁在买（身份归因）、为什么买（动机归因）、明天会怎样（前瞻）。
  这三条是写死的纪律，见 [`docs/口径红线.md`](docs/口径红线.md)。

## 数据时点（决定什么时候能看到什么）

| 数据 | 落地时间 | 说明 |
|---|---|---|
| 基金份额 `fund/share` | **T+1 21:30** | 日报里看到的是上一交易日 |
| 基金净值 `fund/nav` | T+1 16:58 | 用于"份额×前一日净值"折算金额 |
| 指数日线 `index_daily` | T 日收盘后 | 市场回应、四象限 |

所以**任何时刻最早只能看到 T-1 的资金**。这是数据源约束，不是实现问题。
`money/freshness.py` 会把"落后 1 天（正常）"和"落后 ≥2 天（疑似中断）"分开处理。

## 快速开始

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

make selftest     # 信号层 7 项自检（拆分还原/门禁/双向档位/同池一致性）
make daily        # 重算台账 → 生成产品页 → 打印摘要
make check        # ruff + mypy + pytest
```

数据默认读 `~/quant-data`，可用 `config/config.yaml` 的 `data.quant_data_dir` 或
环境变量 `QUANT_DATA` 覆盖（路径写死在代码里是被禁止的）。

`Makefile` 会自动选用 `.venv/bin/python`；没有 `.venv` 时退回系统 `python3`
（`make help` 最后一行会打印当前用的是哪个）。

## 日常使用

### 每天一次

```bash
cd ~/quant/money-lens && make daily
```

输出三样东西：台账 `output/big_money_daily.csv`、页面
`output/pages/大资金承接观察-周报节选-YYYYMMDD.html`、屏幕上 5 行摘要。

打开页面（`file://` 直接双击即可，图表已本地化，不需要联网）：

```bash
open output/pages/大资金承接观察-周报节选-$(date +%Y%m%d).html
```

### 常见场景

| 想做什么 | 命令 |
|---|---|
| 每天看一眼 | `make daily` |
| 发给别人 / 投稿 | `make daily ARGS=--inline`（单文件 1.1MB，图表内嵌） |
| 回看某一天 | `make daily ARGS='--date 2026-11-03'`（不写状态文件） |
| 只更新数据不生成页面 | `make daily ARGS=--no-page` |
| 看某一天的文字版报告块 | `python -m money.signals --date 2026-12-04` |
| 份额数据体检 | `python -m money.health --tail 30` / `--bad`（`WARN` 是常态：fund_type 覆盖 50–90%，不影响流量；只有 `BAD`/`MISS` 要处理） |
| 怀疑信号算错 | `make selftest`（7 项，必须全 PASS） |

### 页面怎么读（六段，按顺序）

1. **顶部结论段 + 主图**：结论段给"近 5 日净额 / 档位 / 指数对照"；主图是中证全指 × CORE13 份额 × 红利对照，看钱进钱出的形状
2. **节奏层**：近 5 / 20 日净额、档位分位、连续性 —— "多强、多久"
3. **结构层**：分组卡片 + 两年轨迹 —— "钱落在哪个指数"
4. **市场回应**：沪深300 区间涨跌 vs CORE4 资金方向 —— "市场有没有接住"
5. **下次验证**：上期判断是否兑现 + 本期证伪条件
6. **参照与边界**：年内高低点、披露锚点、减持下界、失效条件

### 出问题怎么判断

| 屏幕上的提示 | 含义 | 怎么办 |
|---|---|---|
| `ERROR：数据未就绪` | 份额落后 ≥2 个交易日，疑似同步中断 | 查 `~/quant-data/fund/share` 最新日期与同步日志，不要拿旧数据出页 |
| `份额落后 1 个交易日` | 正常 T+1 时点差 | 21:30 份额同步后再跑一次 |
| `WARN：最后一天未通过门禁` | 当日池内成员缺失，流量不出数 | 页面仍可按上一有效日出，缺哪只会在台账 `missing` 列标出 |
| `ERROR：没有任何一天通过门禁` | 源数据整体异常 | 先跑 `money.health --bad` 看是哪几天坏 |
| 页面图表空白 | 没带 `assets/echarts.min.js` | 用 `--inline` 出单文件，或连同 `assets/` 一起拷 |

### 一句话红线

页面上的"亿元"是**份额变化 × 前一日净值**，不是真实现金流；"减持下界"是**下界**，
不是实际减持。写结论前先看 [`docs/口径红线.md`](docs/口径红线.md)。

## 目录

```
config/          config.yaml（路径/指数）+ pools.py（池成分唯一来源）
money/
  signals.py     份额面板 → S1~S6 → 日频台账（纯计算）
  page.py        台账 + 指数 → 产品页 HTML
  health.py      份额数据逐日体检
  freshness.py   "数据未就绪"与"非交易日"的判定
  assets/        随仓库分发的 echarts.min.js（离线可用）
scripts/daily.py 每日入口（build → ledger → page → 摘要）
data/evidence/   入仓的证据台账（ledger.csv）
output/          产物：台账、页面、状态（gitignore）
docs/            口径红线、变更记录
tests/           纯单测 4 组 + 1 个真实数据冒烟
```

## 当前边界（交付前必须知道）

1. **不含广度指标**。"市场回应"只用沪深300 区间涨跌 + CORE4 资金方向两类量。
   上涨家数占比、涨停/跌停家数那套口径留在 market-lens，本仓**故意不复制**
   （复制会形成两套并行的宽度口径）。判断因此从"广度是否修复"降级为
   "指数是否响应"，这是能力边界，不是省略。
2. **页面是"HTML + assets/"两份东西，不是单文件**。图表库 ECharts 已随仓库分发到
   `money/assets/`，渲染时拷到 `output/pages/assets/`，**完全离线可用**。
   代价是单独把 HTML 发给别人会丢图 —— 要单文件分发时，再把 JS 内联进 HTML。
3. **`ledger.csv` 是重建件**。原取证目录被整体 gitignore 且本地已丢失，
   当前数值来自配置与文档回溯，逐只明细缺失。详见 `data/evidence/README.md`。
4. **v0.1 手动运行**。调度宿主（launchd / openclaw）尚未统一，暂不接定时任务；
   `scripts/daily.py` 就是将来定时器要调用的同一个入口，接调度时不需要改代码。
