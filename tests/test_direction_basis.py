"""金额口径连续段（C0.3）：中性日不开启、连续 2 个中性日中断。"""
import numpy as np
import pandas as pd
import pytest

from money import signals


def _run(vals, band=1.0):
    idx = pd.date_range("2026-01-01", periods=len(vals), freq="D")
    return signals.amount_run_series(pd.Series(vals, index=idx, dtype=float), band)


def test_neutral_inside_run_keeps_run_and_counts_one_neutral():
    r = _run([10, 0.5, 10, 10])
    assert r["dir_amt_CORE4"].tolist() == [1, 0, 1, 1]
    assert r["run_up_amt"].tolist() == [1, 1, 2, 3]
    assert r["run_len_amt"].tolist() == [1, 2, 3, 4]
    assert r["neutral_days"].tolist() == [0, 1, 1, 1]


def test_two_consecutive_neutrals_break_the_run():
    r = _run([10, 0.5, 0.5, 10])
    assert r["dir_amt_CORE4"].tolist() == [1, 0, 0, 1]
    assert r["run_up_amt"].tolist() == [1, 1, 0, 1]
    assert r["run_len_amt"].tolist() == [1, 2, 0, 1]


def test_neutral_cannot_start_a_run():
    r = _run([0.5, 10])
    assert r["dir_amt_CORE4"].tolist() == [0, 1]
    assert r["run_up_amt"].tolist() == [0, 1]
    assert r["run_len_amt"].tolist() == [0, 1]


def test_opposite_direction_starts_new_run():
    r = _run([10, 0.5, -10])
    assert r["dir_amt_CORE4"].tolist() == [1, 0, -1]
    assert r["run_dn_amt"].tolist() == [0, 0, 1]
    assert r["run_len_amt"].tolist() == [1, 2, 1]


def test_nan_breaks_continuity():
    r = _run([10, np.nan, 10])
    assert r["run_up_amt"].tolist() == [1, 0, 1]
    assert r["neutral_days"].tolist() == [0, 0, 0]


@pytest.mark.requires_data
def test_real_1204_is_three_up_one_neutral():
    df = signals.build()
    r = df.loc[pd.Timestamp("2026-12-04")]
    assert int(r["run_up_amt"]) == 3
    assert int(r["run_len_amt"]) == 4
    assert int(r["neutral_days"]) == 1
