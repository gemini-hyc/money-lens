"""折算检测矩阵（B2/B4）：同日、跨日、撞大盘、缺基准、真实申赎、分红。"""
import pandas as pd

from money.conversions import detect_conversions, validate_split_events


def _panel(days: int = 12):
    idx = pd.bdate_range("2026-01-01", periods=days)
    sh = pd.DataFrame({"510300.SH": 100.0}, index=idx)
    nv = pd.DataFrame({"510300.SH": 1.0}, index=idx)
    return idx, sh, nv


def test_same_day_split_is_detected():
    idx, sh, nv = _panel()
    sh.iloc[4:, 0] *= 2
    nv.iloc[4:, 0] /= 2
    c = detect_conversions(sh, nv)
    assert len(c) == 1
    assert c[0].bridge_start == c[0].bridge_end == idx[4]
    assert c[0].registered is False
    assert abs(c[0].residual) < 1e-9


def test_cross_day_split_covers_bridge():
    idx, sh, nv = _panel()
    nv.iloc[4:, 0] /= 2.5
    sh.iloc[7:, 0] *= 2.5
    c = detect_conversions(sh, nv)
    assert len(c) == 1
    assert c[0].nav_date == idx[4]
    assert c[0].share_date == idx[7]
    assert c[0].bridge_start == idx[4] and c[0].bridge_end == idx[7]


def test_split_hitting_market_drop_still_detected():
    idx, sh, nv = _panel()
    bench = pd.Series(100.0, index=idx)
    bench.iloc[4:] *= 0.90
    nv.iloc[4:, 0] *= 0.45          # 拆分 ÷2 再叠加 -10%
    sh.iloc[4:, 0] *= 2
    c = detect_conversions(sh, nv, {"510300.SH": bench})
    assert len(c) == 1
    assert c[0].confidence == "HIGH"
    assert abs(c[0].residual) < 0.06


def test_missing_benchmark_falls_back_to_review():
    idx, sh, nv = _panel()
    sh.iloc[4:, 0] *= 2
    nv.iloc[4:, 0] /= 2
    c = detect_conversions(sh, nv, benchmarks={})
    assert len(c) == 1
    assert c[0].confidence == "REVIEW"
    assert c[0].benchmark is None


def test_real_large_subscription_is_not_split():
    idx, sh, nv = _panel()
    sh.iloc[4:, 0] *= 1.8
    nv.iloc[4:, 0] *= 1.01
    assert detect_conversions(sh, nv) == []


def test_dividend_is_not_split():
    idx, sh, nv = _panel()
    nv.iloc[4:, 0] *= 0.98
    assert detect_conversions(sh, nv) == []


def test_registered_510310_is_marked():
    idx = pd.bdate_range("2024-09-18", periods=5)
    sh = pd.DataFrame({"510310.SH": 100.0}, index=idx)
    nv = pd.DataFrame({"510310.SH": 1.0}, index=idx)
    # 2024-09-20 是周五；构造同日份额合并、净值翻倍
    pos = list(idx).index(pd.Timestamp("2024-09-20"))
    sh.iloc[pos:, 0] *= 0.49977589
    nv.iloc[pos:, 0] /= 0.49977589
    c = detect_conversions(sh, nv)
    assert any(x.registered for x in c)


def test_validate_split_events_catches_bad_config():
    good = [{"code": "510300.SH", "share_jump_date": "2024-09-20",
             "factor_fd_share": 0.5, "source": "公告"}]
    assert validate_split_events(good, {"510300.SH"}) == []
    bad = [{"code": "999999.SH", "share_jump_date": "2024-09-20",
            "factor_fd_share": 0, "source": ""}]
    issues = validate_split_events(bad, {"510300.SH"})
    assert len(issues) >= 3


def _stub_gate_build(monkeypatch, tmp_path, fake):
    from money import signals
    from config.pools import POOLS

    idx = pd.bdate_range("2026-11-25", periods=8)  # 末个交易日 2026-12-04
    codes = POOLS["POOL18"]
    shares = pd.DataFrame(1.0, index=idx, columns=codes)
    navs = pd.DataFrame(1.0, index=idx, columns=codes)
    counts = pd.Series(len(codes), index=idx)
    monkeypatch.setattr(signals, "read_panel_with_counts",
                        lambda *a, **k: (shares, counts))
    monkeypatch.setattr(signals, "read_panel", lambda *a, **k: navs)
    monkeypatch.setattr(signals, "load_benchmarks", lambda *a, **k: {})
    monkeypatch.setattr(signals, "detect_conversions", lambda *a, **k: [fake])
    idir = tmp_path / "index"
    idir.mkdir()
    pd.DataFrame({"trade_date": idx.strftime("%Y%m%d"), "close": 100.0}).to_parquet(
        idir / "000300.SH.parquet")
    monkeypatch.setattr(signals, "IDX_DIR", idir)
    return signals.build()


def _fake(code):
    from money.conversions import Candidate
    return Candidate(
        code=code, nav_date=pd.Timestamp("2026-12-04"),
        share_date=pd.Timestamp("2026-12-04"),
        bridge_start=pd.Timestamp("2026-12-04"), bridge_end=pd.Timestamp("2026-12-04"),
        excess_nav_log=-0.69, share_log=0.69, residual=0.0,
        benchmark="000300.SH", confidence="HIGH", registered=False,
    )


def test_unregistered_core4_split_stops_gate(monkeypatch, tmp_path):
    df = _stub_gate_build(monkeypatch, tmp_path, _fake("510300.SH"))
    row = df.loc[pd.Timestamp("2026-12-04")]
    assert not bool(row["gate_ok"])
    assert "510300.SH" in str(row["split_suspect"])
    assert pd.isna(row["s1_amt_CORE4"])


def test_unregistered_core13_only_stops_core13(monkeypatch, tmp_path):
    df = _stub_gate_build(monkeypatch, tmp_path, _fake("510050.SH"))
    row = df.loc[pd.Timestamp("2026-12-04")]
    assert bool(row["gate_ok"])
    assert pd.notna(row["s1_amt_CORE4"])
    assert pd.isna(row["s1_amt_CORE13"])
    assert "510050.SH" in str(row["split_suspect"])


def test_validate_split_events_rejects_missing_date():
    ev = [{"code": "510300.SH", "share_jump_date": None,
           "factor_fd_share": 0.5, "source": "公告"}]
    issues = validate_split_events(ev, {"510300.SH"})
    assert any("日期缺失" in x for x in issues)
