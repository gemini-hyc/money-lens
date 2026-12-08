"""结论句的缺失数据分支与 C0.1 叙事重心。"""
import numpy as np
import pandas as pd

from money import page


def _stats(flow: float = 74.0, hs_chg: float = -0.0141, *, latest: float = 153.6,
           amt_max: float = 153.6, amt_max_day: str = "2026-12-04") -> dict:
    return {
        "w5": {
            "flow": flow,
            "share": 18.7,
            "d0": pd.Timestamp("2026-11-30"),
            "d1": pd.Timestamp("2026-12-04"),
            "hs_chg": hs_chg,
            "n": 5,
            "amt_max": amt_max,
            "amt_max_day": pd.Timestamp(amt_max_day),
            "amt_min": -99.9,
            "amt_min_day": pd.Timestamp("2026-11-30"),
        },
        "prev5": {"flow": 120.0},
        "d1": {
            "date": pd.Timestamp("2026-12-04"),
            "amt": latest,
            "share": 37.6,
            "pct": 94.0,
            "level": "强净申购",
        },
        "pct250": 94.0,
        "level": "强净申购",
        "last_valid": pd.Timestamp("2026-12-04"),
        "data_missing": False,
    }


def test_missing_index_does_not_print_nan():
    out = page.stage_sentence(_stats(hs_chg=np.nan))
    assert "指数数据不可用" in out
    assert "市场回应暂不判断" in out
    assert "nan" not in out.lower()


def test_missing_flow_does_not_claim_zero():
    out = page.stage_sentence(_stats(flow=np.nan))
    assert "金额不可用" in out
    assert "净额为零" not in out
    assert "nan" not in out.lower()


def test_index_direction_still_branches():
    assert "指数同期上涨" in page.stage_sentence(_stats(hs_chg=0.01))
    assert "指数同期下跌" in page.stage_sentence(_stats(hs_chg=-0.01))


def test_daily_lead_is_latest_day_first():
    out = page.stage_sentence(_stats(latest=100.0, flow=-50.0))
    assert out.index("最新交易日") < out.index("近 5 个交易日")
    assert "100" in out and "50" in out
    assert "单日脉冲" in out


def test_weekly_lead_mentions_max_day_not_only_friday():
    out = page.week_sentence(_stats(latest=5.0, amt_max=150.0, amt_max_day="2026-12-02"))
    assert "+150" in out and "12 月 2 日" in out
    assert "收官日 +5" in out


def test_weekly_lead_merges_max_and_close_when_same_day():
    out = page.week_sentence(_stats(latest=153.6, amt_max=153.6, amt_max_day="2026-12-04"))
    assert "最大单日与收官日同为" in out
