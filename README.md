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
