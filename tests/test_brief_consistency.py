"""brief 与日报页必须共用同一份当日快照，不能各算一套。"""
import numpy as np
import pandas as pd

from config.pools import POOLS
from money import brief
from money.page_daily import build_daily_stats, build_day_snapshot


def _frame(n: int = 260):
    idx = pd.bdate_range("2025-01-01", periods=n)
    df = pd.DataFrame(
        {
            "gate_ok": True,
            "coverage": 18,
            "s1_amt_CORE4": 1.0,
            "s1_share_CORE4": 0.1,
            "s1_amt_CORE13": 2.0,
            "s1_share_CORE13": 0.2,
            "pct250_CORE4": 94.0,
            "level_CORE4": "强净申购",
            "pct250_CORE13": 90.0,
            "level_CORE13": "强净申购",
            "quad_CORE4": "申购×跌（逆势）",
            "dir_amt_CORE4": 1,
            "run_up_amt": 3,
            "run_dn_amt": 0,
            "run_len_amt": 4,
            "neutral_days": 1,
            "alerts": "",
            "alerts_valid": False,
            "split_suspect": "",
        },
        index=idx,
    )
    for code in POOLS["POOL18"]:
        df[f"amt_{code}"] = 0.0
    df.loc[idx[-1], "amt_510300.SH"] = 60.0
    df.loc[idx[-1], "s1_amt_CORE4"] = 60.0
    df.loc[idx[-1], "s1_share_CORE4"] = 60.0
    sh = pd.DataFrame(100.0, index=idx, columns=POOLS["POOL18"])
    sh.loc[idx[-1], "510300.SH"] = 160.0
    hs = pd.Series(np.linspace(3000, 3200, n), index=idx)
    return df, sh, hs


def test_brief_matches_daily_page_snapshot(monkeypatch):
    df, sh, hs = _frame()
    monkeypatch.setattr(brief, "_close", lambda: hs)
    last = df.index[-1]

    out = brief.render(df, last, lag=1, weekly_state={})
    snap = build_day_snapshot(df, hs, last, lag=1)
    stats = build_daily_stats(df, None, None, hs, sh, last)

    assert snap["d1"] == stats["d1"]
    assert f"最新单日 CORE4 {snap['d1']['amt']:+,.1f} 亿元" in out
    assert f"分位 {snap['d1']['pct']:.0f}" in out
    assert f"连续段 {snap['run_len']} 日" in out
    assert f"{snap['top3'][0]['code'][:6]} {snap['top3'][0]['amt']:+,.1f}" in out
