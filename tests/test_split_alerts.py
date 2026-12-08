"""周报折算告警要覆盖整个报告周，而不是只看最后一天。"""
import pandas as pd
import pytest

from money import page

pytestmark = pytest.mark.requires_data


def test_weekly_split_warning_covers_midweek_day():
    df, c4, c13, hs, _, _ = page.load_data()
    df = df.copy()
    df["split_suspect"] = ""
    df.loc[pd.Timestamp("2026-12-01"), "split_suspect"] = "510050.SH"
    df.loc[pd.Timestamp("2026-12-04"), "split_suspect"] = ""

    weekly = page.build_stats(df, c4, c13, hs, kind="周报")
    assert weekly["split_suspect"] == "510050.SH"
    assert "12-01 510050.SH" in weekly["split_suspect_detail"]

    daily = page.build_stats(df, c4, c13, hs, kind="日报")
    assert daily["split_suspect"] == ""
