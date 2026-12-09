# 大资金承接观察

跟踪汇金系/类平准资金在宽基 ETF 上的申赎行为：CORE4（4 只沪深300）为主线，
CORE13 作敏感度对照，POOL18 作结构对照。产出日更 brief、周报产品页 + 一份可复算的日频台账。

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
make daily        # 重算台账 + 6–8 行 brief（默认不出 HTML）
make weekly       # 生成上一完整周的单文件周报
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

输出：台账 `output/big_money_daily.csv` + 屏幕上 6–8 行 brief。
brief 先写最新单日，再写近 5 日 / 20 日；工作日在手机/终端看这一段即可。

### 每周一次

周报覆盖“上周一至上周五”，因周五份额要等下周一 21:30 才落地，
默认在**下周一 22:30 之后**生成：

```bash
cd ~/quant/money-lens && make weekly
```

输出单文件（ECharts 已内联，约 1.1MB）：
`output/pages/大资金承接观察-周报-YYYYMMDD.html`（`YYYYMMDD` = 上周五），
稳定入口 `output/pages/weekly/latest.html`。

打开：

```bash
open output/pages/weekly/latest.html
```

需要“HTML + assets/”两份东西时：`make weekly ARGS=--external-assets`。
当日临时想看完整页：`make daily-page`。

### 常见场景

| 想做什么 | 命令 |
|---|---|
| 每天看一眼 | `make daily`（6–8 行 brief，不出 HTML） |
| 看本周完整页 | `make weekly`（默认单文件 1.1MB） |
| 临时看当日完整页 | `make daily-page` |
| 发给别人 / 投稿 | `make weekly`（默认已内联；外链模式加 `ARGS=--external-assets`） |
| 回看某一天 | `make daily ARGS='--date 2026-11-03'`（只把视图切到该日，台账仍写全量） |
| 只更新数据不生成页面 | `make daily`（默认就是只出 brief） |
| 看某一天的文字版报告块 | `python -m money.signals --date 2026-12-04` |
| 份额数据体检 | `python -m money.health --tail 30` / `--bad`（`WARN` 是常态；`BAD/MISS` 要处理；未登记折算标 `SPLIT?`） |
| 怀疑信号算错 | `make selftest`（7 项，必须全 PASS） |

### 日报页怎么读（`make daily-page`，四段）

1. **当日快照**：6 张 KPI（CORE4 / CORE13 / 沪深300 / 连续段 / 毛额集中度 / 异动）
2. **当日 18 只**：横向条形图 + 全量明细（金额、份额变化、占存量、250 日分位、异动）
3. **近 10 个交易日节奏**：CORE4 / CORE13 / 沪深300 / 四象限 / 档位 / 非 CORE4 / 红利对照 / Top1
4. **市场回应 + 上周证伪**：当日与近 5 日配对；不写前瞻方向判断

### 周报页怎么读（`make weekly`，六段，按顺序）

1. **顶部结论段 + 主图**：周报先写"本周合计 + 周内最大单日 + 收官日"；标题下有数据质量行（份额日期/门禁覆盖/近 30 日体检）；主图是中证全指 × CORE13 份额 × 红利对照
2. **节奏层**：5 张 KPI（最新单日 / 近 5 日 / 近 20 日 / 档位 / 连续段）+ 近 60 日每日净申赎柱图 —— "最新一天多强、这一段多久"
3. **结构层**：分组表格（含对应图卡）+ CORE4 四只分解 + 两年轨迹 —— "钱落在哪个指数"
4. **市场回应**：沪深300 区间涨跌 vs CORE4 资金方向 —— "市场有没有接住"
5. **下次验证**：上周证伪逐条核对表（按周归档）+ 本期证伪条件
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
  page.py        周报页 + 日报/周报分派（公开 API 门面）
  page_common.py 路径/池常量、份额面板读取、窗口统计、格式与资源
  page_daily.py  日报页：当日快照、18 只明细、毛额集中度、10 日节奏
  weeks.py       周定义 + week_slice()（页面与 verify 共用）
  health.py      份额数据逐日体检
  freshness.py   "数据未就绪"与"非交易日"的判定
  assets/        随仓库分发的 echarts.min.js（离线可用）
scripts/daily.py 每日入口（build → ledger → page → 摘要）
data/evidence/   入仓的证据台账（ledger.csv）
output/          产物：台账、页面、状态（gitignore）
docs/            口径红线、变更记录
tests/           纯单测 4 组 + 1 个真实数据冒烟
```

## 无人值守

### 手动跑壳

`scripts/daily.py` / `weekly.py` 是业务入口；定时器调用的是 `scripts/run.py`：

```bash
make run-daily                  # 锁 + 幂等 + 状态 + 可选 Webhook
make run-weekly
python scripts/run.py --mode daily --force
```

- 锁：`output/state/daily.lock` / `weekly.lock`，已有实例在跑时退出 0；
- 幂等：成功标记 `daily_<share_last>.done` / `weekly_<week_end>.done`，同一数据日/周重复运行跳过；
- 状态：`output/state/daily_last_run.json` / `weekly_last_run.json`；
- 日志：`output/logs/daily-YYYYMM.log` / `weekly-YYYYMM.log`。

退出码：

| 退出码 | 含义 |
|---|---|
| 0 | 成功或按幂等跳过 |
| 1 | 数据未就绪（日报份额落后 ≥2；周报 `share_last < week_end`） |
| 2 | 没有任何一天通过门禁 |
| 3 | 未捕获异常或运行壳自身失败 |

### launchd

```bash
python scheduler/register.py --show          # 只打印 cron 形式与解释器
python scheduler/register.py --install       # 生成 output/launchd/*.plist
plutil -lint output/launchd/*.plist
python scheduler/register.py --install --apply   # 安装并 bootstrap 到 ~/Library/LaunchAgents/
```

时点：

- 日报：交易日 22:30（份额 21:30 落地后 60 分钟）；
- 周报：周一 22:45；周二 22:30 再试一次（周一成功则幂等跳过）。

解释器优先级：`MONEY_LENS_PYTHON` > `.venv/bin/python3` > 当前解释器。
`--apply` 会先 `bootout` 再 `bootstrap gui/$UID`，失败才退回 `launchctl load -w`。

### 告警

Webhook 默认关闭。只有环境变量 `MONEY_LENS_WEBHOOK` 存在时才推送：

- 日报成功：6–8 行 brief 正文；
- 周报成功：摘要 + 页面路径；
- 失败：`mode / exit / message / share_last / week_end`。

**token 只放环境变量，不写进仓、配置或 plist**。launchd 不继承终端环境，
需要推送时用 `launchctl setenv MONEY_LENS_WEBHOOK '<url>'` 临时注入，
或在你自己的私密启动脚本里导出；不要把 token 写进本仓。

### 运行手册

| 现象 | 含义 | 处理 |
|---|---|---|
| 退出 1，`份额落后 ≥2` | 同步中断 | 查 `~/quant-data/fund/share` 最新文件与同步日志；不要手工改台账 |
| 退出 1，`周报数据未就绪` | 周五份额尚未落地 | 通常是周一 21:30 前跑早了；22:30 后重跑 `make weekly` |
| 退出 2，`无门禁可用日` | 源数据整体异常 | 先跑 `python -m money.health --bad` |
| 退出 3 + 日志 traceback | 代码/依赖问题 | 保留对应的 `*_last_run.json` 与日志，回滚到上一提交 |
| 页面提示“未登记折算” | 检测到新拆分/合并 | 核对基金公告 → 补 `SPLIT_EVENTS` → 重跑 `make selftest` → `--force` 出页 |

## 当前边界（交付前必须知道）

1. **不含广度指标**。"市场回应"只用沪深300 区间涨跌 + CORE4 资金方向两类量。
   上涨家数占比、涨停/跌停家数那套口径留在 market-lens，本仓**故意不复制**
   （复制会形成两套并行的宽度口径）。判断因此从"广度是否修复"降级为
   "指数是否响应"，这是能力边界，不是省略。
2. **周报默认是单文件，不是“HTML + assets/”两份东西**。`make weekly` 会把 ECharts
   内联进 HTML（约 1.1MB），转发、预览器、公众号编辑器里都能直接出图。
   需要外链模式时用 `--external-assets`，此时才依赖 `output/pages/assets/`。
3. **`ledger.csv` 是重建件**。原取证目录被整体 gitignore 且本地已丢失，
   当前数值来自配置与文档回溯，逐只明细缺失。详见 `data/evidence/README.md`。
4. **v0.1 手动运行**。调度宿主（launchd / openclaw）尚未统一，暂不接定时任务；
   `scripts/daily.py` / `scripts/weekly.py` 就是将来定时器要调用的同一个入口，接调度时不需要改代码。
