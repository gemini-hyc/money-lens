"""周窗口：周一/周二跑都取上周五，周末取刚结束的一周。"""
import pandas as pd

from money.weeks import previous_week


def test_monday_and_tuesday_both_take_last_friday():
    dates = pd.bdate_range("2026-11-23", "2026-12-11")
    for run in ("2026-12-07", "2026-12-08"):
        end, n, start = previous_week(pd.Timestamp(run), dates)
        assert end == pd.Timestamp("2026-12-04")
        assert n == 5
        assert start == pd.Timestamp("2026-11-30")


def test_weekend_takes_just_finished_week():
    dates = pd.bdate_range("2026-11-23", "2026-12-11")
    assert previous_week(pd.Timestamp("2026-12-05"), dates)[0] == pd.Timestamp("2026-12-04")
    assert previous_week(pd.Timestamp("2026-12-06"), dates)[0] == pd.Timestamp("2026-12-04")


def test_friday_run_takes_previous_week():
    dates = pd.bdate_range("2026-11-23", "2026-12-11")
    assert previous_week(pd.Timestamp("2026-12-04"), dates)[0] == pd.Timestamp("2026-11-27")


def test_short_holiday_week_returns_actual_last_day():
    dates = [pd.Timestamp(d) for d in ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-07")]
    end, n, _ = previous_week(pd.Timestamp("2026-12-07"), dates)
    assert end == pd.Timestamp("2026-12-03")
    assert n == 4
