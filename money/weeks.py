"""周的定义：上一个完整交易周（用于周报生成时点，C0.6）。"""
from __future__ import annotations

from typing import Iterable, Tuple

import pandas as pd


def previous_week(run_date, trade_dates: Iterable[pd.Timestamp]) -> Tuple[pd.Timestamp, int, pd.Timestamp]:
    """返回 (week_end, week_days, week_start)。

    - 周一至周五运行：取“上一周”（不含本周）；
    - 周六/周日运行：取刚结束的那一周；
    - 周二补跑：仍取上周五，不会把周一算进上周。

    交易日历为空时抛 ValueError。
    """
    days = sorted(pd.Timestamp(d).normalize() for d in trade_dates)
    if not days:
        raise ValueError("交易日历为空，无法确定周报窗口")
    d = pd.Timestamp(run_date).normalize()
    if d.weekday() >= 5:                      # 周六/周日：本周一是下周一
        monday = d + pd.Timedelta(days=7 - d.weekday())
    else:                                     # 周一至周五
        monday = d - pd.Timedelta(days=d.weekday())
    prev_monday = monday - pd.Timedelta(days=7)
    week = [x for x in days if prev_monday <= x < monday]
    if not week:
        raise ValueError(f"{prev_monday.date()} 起的上一周没有交易日")
    return week[-1], len(week), week[0]


def week_slice(df, week_start, week_end, trade_dates=None) -> dict:
    """按日期边界切出“本周”，页面与 verify 共用，禁止再按“最后 N 个有效日”切。

    - `n_expected`：交易日历中本周应有的交易日数；日历为空时退回台账索引；
    - `n_valid`：其中 gate_ok=True 的天数；
    - `days`：有效交易日列表（升序），供周度聚合使用。

    门禁失败日不会把上周的交易日补进来；它只会让 `n_valid < n_expected`。
    """
    start = pd.Timestamp(week_start).normalize()
    end = pd.Timestamp(week_end).normalize()
    if trade_dates is not None and len(trade_dates):
        expected = sorted(pd.Timestamp(d).normalize() for d in trade_dates
                          if start <= pd.Timestamp(d).normalize() <= end)
    else:
        expected = sorted(pd.Timestamp(d).normalize() for d in df.index
                          if start <= pd.Timestamp(d).normalize() <= end)
    valid = [d for d in expected
             if d in df.index
             and pd.notna(df.at[d, "gate_ok"])
             and bool(df.at[d, "gate_ok"])]
    return {"days": valid, "n_valid": len(valid), "n_expected": len(expected),
            "week_start": start, "week_end": end}
