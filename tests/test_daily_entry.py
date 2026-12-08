"""每日入口的回归：--date 只切视图，不得把截断后的台账写回。"""
import sys

import pandas as pd

from scripts import daily


def _frame(n: int = 6) -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=n, freq="D")
    return pd.DataFrame(
        {
            "gate_ok": True,
            "coverage": 18,
            "s1_amt_CORE4": 1.5,
            "s1_share_CORE4": 0.1,
            "level_CORE4": "常规",
            "run_up_CORE4": 1,
            "run_dn_CORE4": 0,
            "quad_CORE4": "申购×涨",
        },
        index=idx,
    )


def test_replay_writes_full_ledger(tmp_path, monkeypatch, capsys):
    full = _frame()
    captured: dict = {}

    monkeypatch.setattr(daily.signals, "build", lambda: full)
    monkeypatch.setattr(
        daily.signals,
        "write_ledger",
        lambda d: captured.update(rows=len(d), last=d.index[-1]) or (tmp_path / "ledger.csv"),
    )
    monkeypatch.setattr(daily.brief, "render", lambda *a, **k: "BRIEF")
    monkeypatch.setattr(sys, "argv", ["daily.py", "--date", "2026-01-03"])

    rc = daily.main()

    assert rc == 0
    assert captured["rows"] == len(full), "回放把截断后的台账写回了"
    assert captured["last"] == full.index[-1]
    out = capsys.readouterr().out
    assert "BRIEF" in out
    assert "回放：份额截止 2026-01-03" in out


def _patch_ready(monkeypatch, tmp_path, full):
    monkeypatch.setattr(daily.signals, "build", lambda: full)
    monkeypatch.setattr(daily.signals, "write_ledger", lambda d: tmp_path / "ledger.csv")
    monkeypatch.setattr(daily.brief, "render", lambda *a, **k: "BRIEF")
    monkeypatch.setattr(daily.freshness, "readiness", lambda *a: (True, 1, "T+1"))
    monkeypatch.setattr(daily.freshness, "index_trade_dates", lambda: [])


def test_daily_defaults_to_brief_without_page(tmp_path, monkeypatch, capsys):
    _patch_ready(monkeypatch, tmp_path, _frame())
    monkeypatch.setattr(
        daily.page_mod,
        "render",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("默认不应出 HTML")),
    )
    monkeypatch.setattr(sys, "argv", ["daily.py"])

    assert daily.main() == 0
    assert "BRIEF" in capsys.readouterr().out


def test_daily_page_is_daily_kind_and_inline(tmp_path, monkeypatch):
    _patch_ready(monkeypatch, tmp_path, _frame())
    calls: dict = {}

    def fake_render(*a, **k):
        calls.update(k)
        return tmp_path / "page.html", {"df": _frame(), "w5": {"flow": 0}, "w20": {"flow": 0}}

    monkeypatch.setattr(daily.page_mod, "render", fake_render)
    monkeypatch.setattr(sys, "argv", ["daily.py", "--page"])

    assert daily.main() == 0
    assert calls["kind"] == "日报"
    assert calls["inline_assets"] is True
    assert calls["write_state"] is False
