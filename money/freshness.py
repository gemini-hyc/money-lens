"""数据新鲜度判定（纯函数 + 一个只读 I/O）。

为什么单独成模块：这是"数据未就绪"与"非交易日"的分界线。
两者在旧实现里共用一个 `return 0`，结果一次同步中断静默了 15 个交易日。
本模块把判定抽成可单测的纯函数，业务入口只负责据此退出或告警。
"""
from __future__ import annotations

from typing import List, Tuple

import pandas as pd

from config import Config

#: 份额相对指数最多允许落后几个交易日（T+1 是正常时点差）
MAX_NORMAL_LAG = 1


def index_trade_dates() -> List[pd.Timestamp]:
    """用指数日线当作交易日序列（升序、归一化到日）。读不到返回空列表。"""
    cfg = Config.instance()
    code = str(cfg.get("report.calendar_index", "000985.CSI"))
    f = cfg.index_daily_dir / f"{code}.parquet"
    if not f.exists():
        return []
    df = pd.read_parquet(f, columns=["trade_date"])
    ts = pd.to_datetime(df["trade_date"].astype(str)).dt.normalize()
    return sorted(ts.unique())


def readiness(share_last: pd.Timestamp, idx_dates: List[pd.Timestamp]) -> Tuple[bool, int, str]:
    """判断份额数据是否可用于出报告。

    返回 (是否就绪, 落后交易日数, 说明)。
      - 落后 0：最新；
      - 落后 1：T+1 的正常时点差（份额 21:30 同步，盘前出报告时通常如此）；
      - 落后 ≥2：疑似同步中断 → 不就绪，调用方应退出并告警，而不是拿旧数据出页。
    """
    if not idx_dates:
        return True, 0, "无指数日历，跳过新鲜度判断"
    lag = len([d for d in idx_dates if d > share_last])
    if lag == 0:
        return True, 0, "份额已是最新交易日"
    if lag <= MAX_NORMAL_LAG:
        return True, lag, f"份额落后 {lag} 个交易日（T+1 时点差，21:30 同步后应更新）"
    return False, lag, f"份额落后 {lag} 个交易日，疑似同步中断"
