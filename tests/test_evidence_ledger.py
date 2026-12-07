"""证据台账解析 —— 这几个坑都刚刚踩过，用测试钉住。

2026-12-07 实际发生过两次"页面少一段但没有任何报错"：
  1. 台账行字段数比表头多一个 → pandas 把首列当索引，`代码` 全是 NaN，
     `合计` 行找不到 → hold_floor 返回 None；
  2. 代码列按数字推断 → 整列变 float，`合计(7只)` 被读成 NaN。
两者都只表现为"页面上那段话不见了"，不会抛异常。
"""
import pytest

from money import page

HEADER = "代码,H0亿份(2025-12-31),最低减持H1(无表法/20%表法),来源\n"


def _write(tmp_path, body: str):
    p = tmp_path / "ledger.csv"
    p.write_text(HEADER + body, encoding="utf-8")
    return p


def test_parses_reconstructed_ledger(tmp_path, monkeypatch):
    p = _write(
        tmp_path,
        "510300,,,配置与文档回溯\n"
        "510310,,,配置与文档回溯\n"
        "510330,,,配置与文档回溯\n"
        "159919,,,配置与文档回溯\n"
        "510050,,,配置与文档回溯\n"
        "159915,,,配置与文档回溯\n"
        "588080,,,配置与文档回溯\n"
        '合计(7只),2943,2134/2620,"配置与文档回溯（原始 PDF 缺失）"\n',
    )
    monkeypatch.setattr(page, "LEDGER", p)

    hf = page.hold_floor()

    assert hf is not None
    assert hf["h1"] == pytest.approx(2134.0)
    assert hf["share"] == pytest.approx(2134 / 2943, rel=1e-6)
    assert len(hf["codes"]) == 7
    assert "588000" not in hf["codes"]
    assert "回溯" in hf["source"]


def test_malformed_rows_do_not_silently_pass(tmp_path, monkeypatch):
    # 每行多一个空字段：历史事故的原始形态
    p = _write(tmp_path, "510300,,,,配置与文档回溯\n合计(7只),2943,2134/2620,回溯\n")
    monkeypatch.setattr(page, "LEDGER", p)

    assert page.hold_floor() is None


def test_sample_count_mismatch_is_rejected(tmp_path, monkeypatch):
    # 标称 7 只、实际只列 2 只 → 必须拒绝，避免"7 只合计"配"2 只明细"
    p = _write(tmp_path, "510300,,,回溯\n510310,,,回溯\n合计(7只),2943,2134/2620,回溯\n")
    monkeypatch.setattr(page, "LEDGER", p)

    assert page.hold_floor() is None


def test_missing_ledger_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(page, "LEDGER", tmp_path / "nope.csv")
    assert page.hold_floor() is None
