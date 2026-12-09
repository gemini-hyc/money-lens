"""日报 F1：当日快照、18 只明细、毛额集中度、折算停出与版块边界。"""
import numpy as np
import pandas as pd
import pytest

from config.pools import POOLS
from money.page_common import stage_sentence
from money.page_daily import (build_daily_charts, build_daily_html,
                              build_daily_stats, build_day_snapshot,
                              build_fund_detail)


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
            "s1_amt_POOL18": 2.0,
            "s1_share_POOL18": 0.2,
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
    df.loc[idx[:-1], "amt_510300.SH"] = 1.0
    df.loc[idx[:-1], "amt_510500.SH"] = 1.0
    df.loc[idx[-1], "amt_510300.SH"] = 60.0
    df.loc[idx[-1], "amt_510500.SH"] = -58.0
    df.loc[idx[-1], "s1_amt_CORE4"] = 60.0
    df.loc[idx[-1], "s1_share_CORE4"] = 60.0
    df.loc[idx[-1], "s1_amt_CORE13"] = 2.0
    df.loc[idx[-1], "s1_share_CORE13"] = 2.0
    df.loc[idx[-1], "s1_amt_POOL18"] = 2.0
    df.loc[idx[-1], "s1_share_POOL18"] = 2.0
    df.loc[idx[-1], "alerts"] = "510300.SH+"

    sh = pd.DataFrame(100.0, index=idx, columns=POOLS["POOL18"])
    sh.loc[idx[-1], "510300.SH"] = 160.0
    sh.loc[idx[-1], "510500.SH"] = 42.0
    hs = pd.Series(np.linspace(3000, 3200, n), index=idx)
    return df, sh, hs


def test_snapshot_separates_latest_day_and_last_valid():
    df, sh, hs = _frame()
    df.loc[df.index[-1], "gate_ok"] = False
    df.loc[df.index[-1], "coverage"] = 17
    df.loc[df.index[-1], "split_suspect"] = "510300.SH"

    snap = build_day_snapshot(df, hs, df.index[-1], lag=1)

    assert snap["latest_day"] == df.index[-1]
    assert snap["last_valid"] == df.index[-2]
    assert snap["data_missing"] is True
    assert snap["split_latest"] == ["510300.SH"]
    assert snap["split_core"] is True
    assert snap["d1"]["amt"] == 1.0  # 取最近有效日，不取失败日


def test_concentration_uses_gross_not_net():
    df, sh, hs = _frame()
    snap = build_day_snapshot(df, hs, df.index[-1])
    conc = snap["concentration"]

    # +60 / -58：毛额 118，净额 +2；若拿净额当分母会变成 3000%
    assert conc["gross"] == 118.0
    assert conc["net"] == 2.0
    assert conc["ratio"] == 1.0
    assert conc["direction"] == "净申购"
    assert {x["code"] for x in conc["top2"]} == {"510300.SH", "510500.SH"}


def test_fund_detail_shares_sum_and_250d_percentile():
    df, sh, hs = _frame()
    detail = build_fund_detail(df, sh, df.index[-1])
    rows = {x["code"]: x for x in detail["rows"]}

    assert detail["n"] == 18
    assert detail["total"] == 2.0
    assert rows["510300.SH"]["dshare"] == 60.0
    assert rows["510300.SH"]["rel"] == 0.6
    assert rows["510300.SH"]["pct250"] == 100.0
    assert rows["510500.SH"]["pct250"] == 100.0
    assert rows["510300.SH"]["ma20"] == 60.0


def test_percentile_windows_skip_nan_and_still_fill():
    df, sh, hs = _frame(300)
    # 250 日窗口内有一个 NaN：先 dropna 再取数，仍应凑满 250 个有效日
    df.loc[df.index[-40], "amt_510300.SH"] = np.nan
    # 20 日窗口内也有一个 NaN：仍应凑满 20 个有效日，而不是直接样本不足
    df.loc[df.index[-5], "amt_510300.SH"] = np.nan

    detail = build_fund_detail(df, sh, df.index[-1])
    row = {x["code"]: x for x in detail["rows"]}["510300.SH"]

    assert row["pct250"] == 100.0
    assert row["ma20"] == 60.0


def test_split_suspect_blanked_in_detail():
    df, sh, hs = _frame()
    df.loc[df.index[-1], "split_suspect"] = "510300.SH"
    sh.loc[df.index[-1], "510300.SH"] = 10000.0  # 未还原的假巨量

    detail = build_fund_detail(df, sh, df.index[-1])
    row = {x["code"]: x for x in detail["rows"]}["510300.SH"]

    assert row["split_pending"] is True
    assert pd.isna(row["dshare"]) and pd.isna(row["rel"])


def test_daily_html_has_only_daily_blocks():
    df, sh, hs = _frame()
    stats = build_daily_stats(df, None, None, hs, sh, df.index[-1])
    stats["lead"] = stage_sentence(stats)
    html = build_daily_html(stats, build_daily_charts(stats), "上周证伪：未启用")

    assert "daily18" in html
    assert "250 日分位" in html
    assert "当日 18 只" in html
    assert "非 CORE4" in html and "红利对照" in html
    assert "gcard" not in html
    assert "两年轨迹" not in html
    assert "CORE4 四只分解" not in html
    assert "近 60 个交易日" not in html
    assert "nan" not in html.lower()


@pytest.mark.requires_data
def test_registered_split_days_use_restored_shares():
    from money import page

    df, _c4, _c13, _hs, sh, _closes = page.load_data()
    for day, code in (("2024-09-20", "510310.SH"), ("2024-12-02", "159922.SZ")):
        detail = build_fund_detail(df, sh, day)
        row = {x["code"]: x for x in detail["rows"]}[code]
        assert pd.notna(row["dshare"]), f"{day} {code} 份额变化被误置空"
        assert abs(row["dshare"]) < 500, f"{day} {code} 仍是未还原的假巨量"
