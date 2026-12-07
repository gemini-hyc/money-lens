"""拆分/合并还原 —— 两只已核实的事件必须按公告比例还原。

历史事故：不还原会让 2024-09-20 当天出现"份额腰斩"的假巨额赎回。
"""
import pandas as pd
import pytest

from money.signals import apply_split_restore

CUT_510310 = pd.Timestamp("2024-09-20")
CUT_159922 = pd.Timestamp("2024-12-02")


def test_510310_merge_factor_applied_before_jump_day():
    idx = pd.to_datetime(["2024-09-19", "2024-09-20"])
    panel = pd.DataFrame({"510310.SH": [100.0, 100.0]}, index=idx)

    out = apply_split_restore(panel)

    assert out.loc["2024-09-19", "510310.SH"] == pytest.approx(100.0 * 0.49977589)
    assert out.loc["2024-09-20", "510310.SH"] == pytest.approx(100.0)


def test_159922_split_factor_applied_before_jump_day():
    idx = pd.to_datetime(["2024-11-29", "2024-12-02"])
    panel = pd.DataFrame({"159922.SZ": [100.0, 250.0]}, index=idx)

    out = apply_split_restore(panel)

    assert out.loc["2024-11-29", "159922.SZ"] == pytest.approx(250.0)
    # 还原后事件日前后应当连续（250 = 100 × 2.5）
    assert out.loc["2024-12-02", "159922.SZ"] == pytest.approx(250.0)


def test_untouched_code_is_unchanged():
    idx = pd.to_datetime(["2024-09-19", "2024-09-20"])
    panel = pd.DataFrame({"510300.SH": [10.0, 20.0]}, index=idx)

    out = apply_split_restore(panel)

    assert out.equals(panel)
