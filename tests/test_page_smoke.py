"""产品页冒烟 —— 用真实数据渲染一次，确认关键段落存在。

只在有 ~/quant-data 的机器上跑（CI 自动跳过）。
"""
import pytest

from money import page, signals

pytestmark = pytest.mark.requires_data


def test_page_renders_with_core_sections(tmp_path, monkeypatch):
    df = signals.build()
    signals.write_ledger(df)
    monkeypatch.setattr(page, "OUT_DIR", tmp_path)
    monkeypatch.setattr(page, "STATE", tmp_path / "state.json")

    usable = df[df["gate_ok"].fillna(False).astype(bool)]
    assert not usable.empty, "没有任何一天通过门禁，无法冒烟"
    as_of = usable.index[-1].strftime("%Y-%m-%d")

    out, s = page.render(as_of, write_state=False)
    html = out.read_text(encoding="utf-8")

    assert "大资金承接观察" in html
    assert "echarts" in html
    assert "wkbars" in html
    assert "近 26 周" in html or "26 周周度净申赎" in html
    assert "近 8 周池别轮动" in html
    assert "周度强度" in html
    assert "近 60 个交易日" not in html
    assert "对应图卡" in html
    assert "行序不同" not in html
    assert "影子期" not in html
    assert "render_obs_section" not in html
    assert "检测到未登记折算：nan" not in html
    assert "数据质量：" in html
    assert s["last"].strftime("%Y-%m-%d") <= as_of
    assert out.name.startswith("大资金承接观察-周报-")
    assert (page.OUT_DIR / "weekly" / "latest.html").exists()
    assert "cW.resize()" in html
    assert "det-long" in html and "det-wall" in html
    assert "bindDetailsResize('det-long'" in html

    daily_out, _ = page.render(as_of, write_state=False, kind="日报")
    daily_html = daily_out.read_text(encoding="utf-8")
    assert "最新交易日" in daily_html
    assert "daily18" in daily_html
    assert "250 日分位" in daily_html
    assert "当日 18 只" in daily_html
    assert "gcard" not in daily_html
    assert "两年轨迹" not in daily_html
    assert "近 60 个交易日" not in daily_html
    assert 'id="main"' not in daily_html and 'id="ctl"' not in daily_html
    assert daily_out.name.startswith("大资金承接观察-日报-")
    assert out.stat().st_size > 20_000, "页面过小，可能渲染失败"
