"""CORE4 四只分解：金额之和必须等于同池合计。"""
import pytest

from money import page

pytestmark = pytest.mark.requires_data


def test_core4_breakdown_sums():
    df, c4, c13, hs, _, _ = page.load_data()
    s = page.build_stats(df, c4, c13, hs, kind="周报")
    rows = s["core4_breakdown"]
    assert len(rows) == 4
    total = sum(r["w5"] for r in rows)
    assert abs(total - s["w5"]["flow"]) < 1e-3
    assert abs(sum(r["w20"] for r in rows) - s["w20"]["flow"]) < 1e-3


def test_short_week_uses_actual_trading_days():
    df, c4, c13, hs, _, _ = page.load_data()
    s = page.build_stats(df, c4, c13, hs, kind="周报", week_days=4)
    assert s["w5"]["n"] == 4
    assert "4 个交易日" in page.week_sentence(s)
