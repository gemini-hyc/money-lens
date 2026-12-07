"""池定义的不变量 —— 这些关系一旦破了，页面上的每个数字都不可信。"""
from config.pools import CORE4, CORE13, DISCLOSURE, GATE, POOL18, SPLIT_EVENTS


def test_pools_are_nested():
    assert set(CORE4) <= set(CORE13) <= set(POOL18)


def test_no_duplicate_members():
    for name, pool in (("CORE4", CORE4), ("CORE13", CORE13), ("POOL18", POOL18)):
        assert len(pool) == len(set(pool)), f"{name} 有重复成分"


def test_disclosure_only_on_core13():
    assert set(DISCLOSURE) <= set(CORE13), "披露占比只能挂在重仓池上"


def test_gate_thresholds_are_reachable():
    assert GATE["core4_required"] == len(CORE4)
    assert 0 < GATE["pool18_min_hit"] <= len(POOL18)
    assert GATE["require_both_markets"] is True


def test_split_events_have_factor_or_marker():
    for ev in SPLIT_EVENTS:
        assert ev["code"] in POOL18
        assert "share_jump_date" in ev
        # factor 为 None 表示未核实 → apply_split_restore 会把事件日前置 NaN
        assert "factor_fd_share" in ev
