#!/usr/bin/env python3
"""每日一条命令：重算台账 → 生成产品页 → 打印摘要。

为什么必须先重算台账：产品页读的是 `output/big_money_daily.csv`，不是份额面板。
2026-12-06 实测过一次：份额已到 12-04，但台账停在 11-03，页面就理直气壮地
显示 "最新日 2026-11-03" —— 数据没坏，只是没人重算，而且页面不会报错。
所以本脚本的顺序固定为 build → write_ledger → render，并把"台账截止日"
和"数据截止日"一起打出来。

数据就绪判定见 `money/freshness.py`：落后 ≥2 个交易日即视为未就绪，
退出码 1 且不出页面，绝不拿旧数据冒充新数据。

用法：
  python scripts/daily.py                     # 重算 + 出页 + 摘要
  python scripts/daily.py --no-page           # 只重算台账
  python scripts/daily.py --date 2026-12-03   # 历史回放（不写状态文件）
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402

from money import freshness, page as page_mod, signals  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="大资金观察 · 每日重算与出页")
    ap.add_argument("--date", default=None, help="历史回放截面 YYYY-MM-DD")
    ap.add_argument("--no-page", action="store_true", help="只重算台账，不出页面")
    ap.add_argument("--inline", action="store_true",
                    help="页面把 ECharts 内联成单文件（约 1.1MB，便于发给别人）")
    args = ap.parse_args()

    full = signals.build()
    # 台账始终写全量：回放只切“视图”，不能把截断后的表写回台账。
    ledger = signals.write_ledger(full)
    view = full.loc[: pd.Timestamp(args.date)] if args.date else full
    print(f"台账：{ledger}（{len(full)} 行，{full.index.min().date()} ~ {full.index.max().date()}）")

    # 份额截止日：最后一天算得出份额变化的日子（净值日可能比份额日多一天）
    cov = pd.to_numeric(view["coverage"], errors="coerce").fillna(0)
    share_last = view.index[cov > 0][-1]

    usable = view[view["gate_ok"].fillna(False).astype(bool)]
    if usable.empty:
        print("ERROR：没有任何一天通过门禁，拒不生成页面", file=sys.stderr)
        return 1
    as_of = usable.index[-1]

    # 历史回放不做新鲜度判定（本来就不是"今天"）
    if args.date:
        print(f"回放：份额截止 {share_last.date()}｜门禁可用截止 {as_of.date()}")
    else:
        ready, lag, note = freshness.readiness(share_last, freshness.index_trade_dates())
        if not ready:
            print(f"ERROR：数据未就绪 —— {note}（份额截止 {share_last.date()}）", file=sys.stderr)
            return 1
        print(f"数据：份额截止 {share_last.date()}｜门禁可用截止 {as_of.date()}｜{note}")

    if as_of != share_last:
        print(f"WARN：最后一天 {share_last.date()} 未通过门禁，页面按 {as_of.date()} 出")

    if not args.no_page:
        out, s = page_mod.render(
            as_of.strftime("%Y-%m-%d"),
            write_state=(not args.date),
            inline_assets=args.inline,
        )
        r = s["df"].loc[as_of]
        print(f"页面：{out}")
        print(
            f"CORE4 {r['s1_amt_CORE4']:+,.1f} 亿元（{r['s1_share_CORE4']:+,.2f} 亿份）"
            f"｜档位 {r['level_CORE4']}"
            f"｜连续申购 {int(r.get('run_up_CORE4') or 0)} 日 / 连续赎回 {int(r.get('run_dn_CORE4') or 0)} 日"
        )
        print(f"四象限：{r.get('quad_CORE4', '—')}")
        print(f"近5日 {s['w5']['flow']:+,.0f} 亿元｜近20日 {s['w20']['flow']:+,.0f} 亿元")
    return 0


if __name__ == "__main__":
    sys.exit(main())
