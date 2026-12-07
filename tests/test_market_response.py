"""市场回应分支 —— 只写方向组合，不写因果。

2026-12-07 起不再使用涨跌家数等广度指标（那套口径在 market-lens），
这里锁定"指数 + 资金"两种量的分支行为，防止改文案时悄悄变成结论。
"""
from money.page import sync_sentence


def _stats(flow, hs_chg, prev_chg=None):
    prev = {"hs_chg": prev_chg} if prev_chg is not None else {}
    return {"w5": {"flow": flow, "hs_chg": hs_chg}, "prev5": prev}


def test_counter_trend_subscription_is_described_not_explained():
    txt = sync_sentence(_stats(100.0, -0.02, 0.01))
    assert "逆势" in txt
    assert "不推断原因" in txt


def test_same_direction_up():
    txt = sync_sentence(_stats(50.0, 0.03))
    assert "同向" in txt


def test_chasing_outflow_on_rise():
    txt = sync_sentence(_stats(-80.0, 0.02))
    assert "涨中流出" in txt
    assert "不推断原因" in txt


def test_falling_with_outflow():
    txt = sync_sentence(_stats(-80.0, -0.02))
    assert "同向" in txt
    assert "不构成逆势承接" in txt


def test_missing_index_is_explicit():
    txt = sync_sentence(_stats(100.0, float("nan")))
    assert "指数数据不可用" in txt
