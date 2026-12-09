"""周报 F2：周度对账、周内日均分位、短周与 6×9 矩阵。"""
import numpy as np
import pandas as pd

from config.pools import POOLS
from money.page_weekly import (_weekly_percentile, _weekly_streak,
                               build_weekly_stats)


def _frame(n: int = 300):
    idx = pd.bdate_range("2024-01-01", periods=n)
    df = pd.DataFrame(
        {
            "gate_ok": True,
            "coverage": 18,
            "s1_amt_CORE4": 10.0,
            "s1_share_CORE4": 1.0,
            "s1_amt_CORE13": 20.0,
            "s1_share_CORE13": 2.0,
            "pct250_CORE4": 50.0,
            "level_CORE4": "常规",
            "quad_CORE4": "申购×涨",
            "dir_amt_CORE4": 1,
            "run_up_amt": 1,
            "run_dn_amt": 0,
            "run_len_amt": 1,
            "neutral_days": 0,
            "alerts": "",
            "alerts_valid": False,
            "split_suspect": "",
        },
        index=idx,
    )
    for c in POOLS["POOL18"]:
        df[f"amt_{c}"] = 0.0
    df["amt_510300.SH"] = 1.0
    c4 = pd.Series(np.arange(n, dtype=float) + 1000, index=idx)
    c13 = pd.Series(np.arange(n, dtype=float) + 2000, index=idx)
    hs = pd.Series(np.linspace(3000, 3400, n), index=idx)
    return df, c4, c13, hs


def test_week_flow_uses_exact_date_boundary():
    df, c4, c13, hs = _frame()
    last = df.index[-1]
    start = last - pd.Timedelta(days=last.weekday())
    days = [d for d in df.index if start <= d <= last]

    s = build_weekly_stats(df, c4, c13, hs, None, last, list(df.index))

    assert s["w5"]["days"] == days
    assert s["w5"]["flow"] == float(df.loc[days, "s1_amt_CORE4"].sum())
    assert s["n_valid"] == len(days)
    assert s["n_expected"] == len(days)
    assert s["quality_text"].find("本周有效") >= 0


def test_percentile_uses_daily_average_not_week_total():
    prior = ([{"n": 5, "flow": 100.0, "daily_avg": 20.0}] * 13
             + [{"n": 3, "flow": 100.0, "daily_avg": 100.0 / 3}] * 13)
    current = {"n": 4, "flow": 100.0, "daily_avg": 25.0}
    pct, sample = _weekly_percentile(prior + [current])

    # 按日均：13 个 20 < 25，13 个 33.3 > 25 → 50%；按总额全部 100 → 0%
    assert sample == 26
    assert pct == 50.0


def test_short_week_skips_streak_but_does_not_break():
    hist = [
        {"n": 5, "flow": 10.0, "daily_avg": 2.0},
        {"n": 2, "flow": 0.4, "daily_avg": 0.2},   # 短周：不计数、不中断
        {"n": 5, "flow": 10.0, "daily_avg": 2.0},
    ]
    streak, direction = _weekly_streak(hist)
    assert streak == 2
    assert direction == "申购"


def test_matrix_is_six_by_eight_with_delta():
    df, c4, c13, hs = _frame()
    # 最后一周放大 510300，验证本周值与“本周−前4周均值”
    last = df.index[-1]
    start = last - pd.Timedelta(days=last.weekday())
    df.loc[start:last, "amt_510300.SH"] = 10.0

    s = build_weekly_stats(df, c4, c13, hs, None, last, list(df.index))
    matrix = s["weekly"]["matrix"]

    assert len(matrix) == 6
    assert all(len(r["vals"]) == 8 for r in matrix)
    core = matrix[0]
    assert core["vals"][-1] == 50.0
    assert core["delta"] == 45.0
    assert core["peak"] == 50.0
