"""历史回放 —— 指定 --date 时不得写状态文件，且必须真的切到该日。

历史事故（旧仓 2026-11-05）：回放时页面仍引用"未来"的披露数据；
另一类事故是回放顺手覆盖了当期状态，导致下一期"同日修订"判断错乱。
"""
import pandas as pd
import pytest

from config import Config
from money import page, signals

pytestmark = pytest.mark.requires_data


def _ensure_ledger() -> None:
    if not Config.instance().ledger_csv.exists():
        signals.write_ledger(signals.build())


def test_replay_slices_and_does_not_write_state(tmp_path, monkeypatch):
    _ensure_ledger()
    monkeypatch.setattr(page, "STATE", tmp_path / "obs_state.json")
    monkeypatch.setattr(page, "OUT_DIR", tmp_path)

    out, s = page.render("2026-11-03", write_state=False)

    assert out.exists()
    assert s["last"] <= pd.Timestamp("2026-11-03"), "回放未切到指定日期"
    assert not (tmp_path / "obs_state.json").exists(), "回放不应写状态文件"
