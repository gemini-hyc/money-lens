"""日报 brief：6–8 行、先单日、带金额前三与强信号提示。"""
import numpy as np
import pandas as pd
import pytest

from money import brief


@pytest.fixture(autouse=True)
def _isolate_weekly_state(tmp_path, monkeypatch):
    monkeypatch.setattr(brief, "WEEKLY_STATE_DIR", tmp_path / "weekly")


def _future_state(tmp_path):
    import json
    (tmp_path / "2026-12-04.json").write_text(json.dumps({
        "schema": 2, "week_end": "2026-12-04", "week_days": 5,
        "week_flow": 50, "seg_dir": "申购", "seg_start": "2026-12-01",
        "falsifiers": [{"id": "flow_flip", "kind": "flow_sign", "window": 5, "threshold": 0},
                       {"id": "level_decay", "kind": "level_run", "days": 3,
                        "levels": ["常规"]},
                       {"id": "reversal", "kind": "single_day_opposite", "threshold": 20},
                       {"id": "seg_end", "kind": "seg_change"}],
    }), encoding="utf-8")


def _frame() -> pd.DataFrame:
    idx = pd.bdate_range("2026-10-01", periods=30)
    n = len(idx)
    df = pd.DataFrame(
        {
            "gate_ok": True,
            "coverage": 18,
            "s1_amt_CORE4": [10.0] * (n - 1) + [153.6],
            "s1_share_CORE4": [1.0] * n,
            "pct250_CORE4": 94.0,
            "level_CORE4": "强净申购",
            "quad_CORE4": "申购×跌（逆势）",
            "dir_amt_CORE4": [1] * n,
            "run_up_amt": 3,
            "run_dn_amt": 0,
            "run_len_amt": 4,
            "neutral_days": 1,
            "alerts_valid": False,
        },
        index=idx,
    )
    for code in ("510300.SH", "510310.SH", "510330.SH", "159919.SZ", "588080.SH"):
        df[f"amt_{code}"] = 0.0
    df.loc[idx[-1], "amt_510300.SH"] = 91.0
    df.loc[idx[-1], "amt_510310.SH"] = 67.0
    df.loc[idx[-1], "amt_588080.SH"] = 66.0
    df.loc[idx[-1], "amt_510330.SH"] = -1.0
    return df


def test_brief_is_six_to_eight_lines_and_starts_with_latest(monkeypatch):
    df = _frame()
    hs = pd.Series(np.linspace(3000, 3200, len(df)), index=df.index)
    monkeypatch.setattr(brief, "_close", lambda: hs)

    out = brief.render(df, df.index[-1], lag=1)
    lines = out.splitlines()

    assert 6 <= len(lines) <= 8
    assert lines[0].startswith("大资金承接观察")
    assert "最新单日" in lines[1]
    assert "153" in lines[1]
    assert "当日金额前三" in out
    assert "510300" in out and "CORE4" in out
    assert "588080" in out and "CORE13" in out
    assert "上周证伪：未启用" in out
    assert "nan" not in out.lower()


def test_brief_strong_signal_adds_page_hint(monkeypatch):
    df = _frame()
    hs = pd.Series(np.linspace(3000, 3200, len(df)), index=df.index)
    monkeypatch.setattr(brief, "_close", lambda: hs)

    out = brief.render(df, df.index[-1], lag=1)
    assert "强信号" in out
    assert "--page" in out


def test_brief_neutral_uses_current_run_not_w5(monkeypatch):
    df = _frame()
    # 当前段只有 2 日（1 申购 + 1 中性），但近 5 日没有中性日；
    # 旧实现会按 w5 算出 0 中性，和“连续段 2 日”打架。
    df["dir_amt_CORE4"] = 1
    df["run_up_amt"] = 1
    df["run_dn_amt"] = 0
    df["run_len_amt"] = 2
    df["neutral_days"] = 1
    hs = pd.Series(np.linspace(3000, 3200, len(df)), index=df.index)
    monkeypatch.setattr(brief, "_close", lambda: hs)

    out = brief.render(df, df.index[-1], lag=1)
    assert "连续段 2 日（1 申购 + 1 中性）" in out


def test_brief_market_line_uses_daily_index_move(monkeypatch):
    df = _frame()
    hs = pd.Series(900.0, index=df.index)
    hs.iloc[-2] = 950.0
    hs.iloc[-1] = 1000.0
    monkeypatch.setattr(brief, "_close", lambda: hs)

    out = brief.render(df, df.index[-1], lag=1)
    assert "当日沪深300 +5.26%" in out
    assert "+11.11%" not in out


def test_brief_warns_unregistered_core4_split_even_if_gate_falls_back(monkeypatch):
    df = _frame()
    df["split_suspect"] = ""
    df.loc[df.index[-1], "split_suspect"] = "510300.SH"
    df.loc[df.index[-1], "gate_ok"] = False
    hs = pd.Series(np.linspace(3000, 3200, len(df)), index=df.index)
    monkeypatch.setattr(brief, "_close", lambda: hs)

    out = brief.render(df, df.index[-1], lag=1)
    assert "未登记折算：510300.SH（CORE4）" in out
    assert "最近有效日" in out
    assert "nan" not in out.lower()


def test_brief_warns_observation_pool_split(monkeypatch):
    df = _frame()
    df["split_suspect"] = ""
    df.loc[df.index[-1], "split_suspect"] = "510050.SH"
    hs = pd.Series(np.linspace(3000, 3200, len(df)), index=df.index)
    monkeypatch.setattr(brief, "_close", lambda: hs)

    out = brief.render(df, df.index[-1], lag=1)
    assert "未登记折算：510050.SH（观察池）" in out
    assert "CORE4 指标不受影响" in out


def test_brief_does_not_read_future_weekly_state(monkeypatch, tmp_path):
    df = _frame()
    _future_state(tmp_path)
    monkeypatch.setattr(brief, "WEEKLY_STATE_DIR", tmp_path)
    hs = pd.Series(np.linspace(3000, 3200, len(df)), index=df.index)
    monkeypatch.setattr(brief, "_close", lambda: hs)

    out = brief.render(df, df.index[-1], lag=1)
    assert "上周证伪：未启用" in out
    assert "2026-12-04" not in out
