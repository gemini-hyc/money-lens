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


def test_page_renders_verify_table_and_replay_quality(tmp_path, monkeypatch):
    monkeypatch.setattr(page, "OUT_DIR", tmp_path)
    monkeypatch.setattr(page, "STATE", tmp_path / "state.json")
    rows = [{"id": "flow_flip", "desc": "5 日净额转负", "observed": "本周 -12 亿元",
             "status": "triggered", "progress": ""}]
    out, _ = page.render("2026-12-04", write_state=False, kind="周报",
                         verify_rows=rows, replay=True)
    html = out.read_text(encoding="utf-8")
    assert "5 日净额转负" in html
    assert "已触发" in html
    assert "数据质量：历史回放" in html
