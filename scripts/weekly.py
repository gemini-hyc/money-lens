#!/usr/bin/env python3
"""周报入口：生成上一个完整交易周的单文件 HTML（C0.6）。

周报不在周五晚生成：周五份额要到下周一 21:30 才落地（见方案 §1.5）。
默认取“上一个完整交易周”，周一 22:45 生成，覆盖上周一至周五。

用法：
  python scripts/weekly.py                    # 上一完整周
  python scripts/weekly.py --date 2026-12-04  # 指定 week_end（回放，不写状态）
  python scripts/weekly.py --external-assets  # 保留 HTML + assets/ 模式
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402

from config import Config  # noqa: E402
from money import freshness, page as page_mod, signals, verify, weeks  # noqa: E402
from money.health import scan_one  # noqa: E402

_CFG = Config.instance()


def main() -> int:
    ap = argparse.ArgumentParser(description="大资金观察 · 周报")
    ap.add_argument("--date", default=None, help="指定 week_end（YYYY-MM-DD，回放）")
    ap.add_argument("--external-assets", action="store_true",
                    help="使用外链 assets（默认内联成单文件）")
    args = ap.parse_args()

    full = signals.build()
    ledger = signals.write_ledger(full)
    cov = pd.to_numeric(full["coverage"], errors="coerce").fillna(0)
    share_last = full.index[cov > 0][-1]
    print(f"台账：{ledger}（{len(full)} 行，{full.index.min().date()} ~ {full.index.max().date()}）")

    trade_dates = freshness.index_trade_dates()
    if args.date:
        week_end = pd.Timestamp(args.date)
        monday = week_end - pd.Timedelta(days=week_end.weekday())
        week_days = int(sum(monday <= pd.Timestamp(t) <= week_end for t in trade_dates))
        note = "回放"
    else:
        week_end, week_days, _ = weeks.previous_week(pd.Timestamp.today(), trade_dates)
        note = f"上一完整周（{week_days} 个交易日）"

    if share_last < week_end:
        print(f"ERROR：周报数据未就绪 —— 份额截止 {share_last.date()}，"
              f"周结束日 {week_end.date()}（周五份额通常在下周一 21:30 落地）", file=sys.stderr)
        return 1
    if not full["gate_ok"].fillna(False).astype(bool).any():
        print("ERROR：没有任何一天通过门禁，拒不生成周报", file=sys.stderr)
        return 2

    prev = verify.previous_week(_CFG.weekly_state_dir, week_end)
    verify_rows = verify.evaluate_falsifiers(full, prev, week_end) if prev else []

    health_summary = None
    try:
        files = sorted(_CFG.share_dir.glob("*/*/*.parquet"))[-30:]
        rows = [scan_one(f) for f in files]
        health_summary = {
            "days": len(rows),
            "bad": sum(r["status"] == "BAD" for r in rows),
            "miss": sum(r["status"] == "MISS" for r in rows),
            "warn": sum(r["status"] == "WARN" for r in rows),
            "asof": max((r["date"] for r in rows), default=None),
        }
    except Exception:
        health_summary = None

    out, s = page_mod.render(
        week_end.strftime("%Y-%m-%d"),
        write_state=False,                          # 周状态由 verify 负责
        inline_assets=not args.external_assets,
        kind="周报",
        verify_rows=verify_rows,
        replay=bool(args.date),
        health_summary=health_summary,
        week_days=week_days,
    )
    if not args.date:
        state = verify.build_state(full, week_end, week_days,
                                   hs_chg_week=s["w5"]["hs_chg"],
                                   trade_dates=trade_dates)
        verify.write_state(_CFG.weekly_state_dir, state)
    print(f"页面：{out}")
    if verify_rows:
        print(f"证伪：{verify.summary(verify_rows)}")
    print(f"{note}：{week_end.date()}｜CORE4 {s['win_label']} {s['w5']['flow']:+,.1f} 亿元"
          f"｜档位 {s['level']}｜连续段 {s['run_len']} 日")
    return 0


if __name__ == "__main__":
    sys.exit(main())
