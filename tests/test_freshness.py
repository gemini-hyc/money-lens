"""数据新鲜度判定 —— "非交易日"与"数据未就绪"必须是两个结果。

这是本项目踩过最贵的一个坑：两者共用一个 return 0，导致同步中断后
连续 15 个交易日没有任何人知道报告没出。
"""
import pandas as pd

from money.freshness import readiness

D1 = pd.Timestamp("2026-12-02")
D2 = pd.Timestamp("2026-12-03")
D3 = pd.Timestamp("2026-12-04")


def test_latest_day_is_ready():
    ready, lag, note = readiness(D3, [D1, D2, D3])
    assert ready is True
    assert lag == 0
    assert "最新" in note


def test_one_day_lag_is_normal_t_plus_1():
    ready, lag, note = readiness(D2, [D1, D2, D3])
    assert ready is True
    assert lag == 1
    assert "T+1" in note


def test_two_day_lag_means_not_ready():
    ready, lag, note = readiness(D1, [D1, D2, D3])
    assert ready is False
    assert lag == 2
    assert "中断" in note


def test_empty_calendar_does_not_block():
    ready, lag, _ = readiness(D1, [])
    assert ready is True
    assert lag == 0
