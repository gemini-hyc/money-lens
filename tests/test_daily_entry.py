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

    def fake_render(as_of, **kwargs):
        view = full.loc[: pd.Timestamp(as_of)]
        return tmp_path / "page.html", {
            "df": view,
            "w5": {"flow": 7.5},
            "w20": {"flow": 30.0},
        }

    monkeypatch.setattr(daily.page_mod, "render", fake_render)
    monkeypatch.setattr(sys, "argv", ["daily.py", "--date", "2026-01-03"])

    rc = daily.main()

    assert rc == 0
    assert captured["rows"] == len(full), "回放把截断后的台账写回了"
    assert captured["last"] == full.index[-1]
    out = capsys.readouterr().out
    assert "回放：份额截止 2026-01-03" in out
