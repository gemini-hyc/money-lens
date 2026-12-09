"""周切片：页面与 verify 共用的唯一边界。"""
import pandas as pd

from money.weeks import week_slice


def _df(days, ok=None):
    idx = pd.to_datetime(days)
    return pd.DataFrame({"gate_ok": ok if ok is not None else [True] * len(idx)}, index=idx)


def test_five_day_week_drops_gate_fail_without_borrowing_prior_week():
    days = ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    df = _df(days, [True, True, False, True, True, True])
    out = week_slice(df, "2026-11-30", "2026-12-04", pd.to_datetime(days))

    assert out["n_expected"] == 5
    assert out["n_valid"] == 4
    assert pd.Timestamp("2026-12-01") not in out["days"]
    assert pd.Timestamp("2026-11-27") not in out["days"], "不得把上周五补进本周"
    assert out["days"][0] == pd.Timestamp("2026-11-30")


def test_nan_gate_is_not_treated_as_valid():
    days = ["2026-12-01", "2026-12-02", "2026-12-03"]
    df = _df(days, [True, float("nan"), True])
    out = week_slice(df, "2026-12-01", "2026-12-03", pd.to_datetime(days))

    assert out["n_valid"] == 2
    assert pd.Timestamp("2026-12-02") not in out["days"]


def test_short_week_and_empty_calendar_fallback():
    days = ["2026-10-05", "2026-10-06"]
    df = _df(days)
    out = week_slice(df, "2026-10-05", "2026-10-09")
    assert out["n_expected"] == 2
    assert out["n_valid"] == 2

    out2 = week_slice(df, "2026-10-05", "2026-10-09", pd.DatetimeIndex([]))
    assert out2["days"] == out["days"]
