"""页面必须离线可用 —— 不允许任何外部资源引用。

历史问题：旧版从 CDN 加载 ECharts，断网时"页面有字、图表全空"且无报错。
资源是否随仓库分发这一条不需要行情数据，因此放在无标记用例里，CI 也会跑。
"""
import re

import pytest

from money import page, signals


def test_assets_are_vendored(tmp_path):
    d = page._ensure_assets(tmp_path)
    f = d / "echarts.min.js"
    assert f.exists(), "echarts 未随仓库分发"
    assert f.stat().st_size > 500_000


def _render(tmp_path, monkeypatch, **kwargs):
    df = signals.build()
    signals.write_ledger(df)
    usable = df[df["gate_ok"].fillna(False).astype(bool)]
    as_of = usable.index[-1].strftime("%Y-%m-%d")

    monkeypatch.setattr(page, "OUT_DIR", tmp_path)
    monkeypatch.setattr(page, "STATE", tmp_path / "state.json")
    return page.render(as_of, write_state=False, **kwargs)


@pytest.mark.requires_data
def test_external_assets_mode(tmp_path, monkeypatch):
    out, _ = _render(tmp_path, monkeypatch)

    html = out.read_text(encoding="utf-8")
    assert 'src="assets/echarts.min.js"' in html
    assert re.search(r'(src|href)="https?://', html) is None, "仍存在外部资源引用"
    assert (tmp_path / "assets" / "echarts.min.js").exists()


@pytest.mark.requires_data
def test_inline_mode_is_single_file(tmp_path, monkeypatch):
    out, _ = _render(tmp_path, monkeypatch, inline_assets=True)

    html = out.read_text(encoding="utf-8")
    assert 'src="assets/echarts.min.js"' not in html
    assert re.search(r'(src|href)="https?://', html) is None
    assert out.stat().st_size > 900_000, "内联后应为约 1MB 的单文件"
