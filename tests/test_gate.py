"""门禁的合成用例 —— 缺一只/单边市场时必须当天禁出流量。

这些分支是"声明=执行"的落点：报告里说样本不全就不出数，代码必须真的不出数。
"""
import numpy as np
import pandas as pd

from config.pools import POOLS
from money.signals import apply_gate, pool_complete


def _dsh(**overrides) -> pd.Series:
    base = {c: 1.0 for c in POOLS["POOL18"]}
    base.update(overrides)
    return pd.Series(base)


def test_all_present_passes():
    ok, missing = apply_gate(_dsh())
    assert ok is True
    assert missing == []


def test_missing_core_member_fails_and_names_it():
    ok, missing = apply_gate(_dsh(**{"510300.SH": np.nan}))
    assert ok is False
    assert missing == ["510300.SH"]


def test_missing_three_fails():
    ok, missing = apply_gate(_dsh(**{"510300.SH": np.nan, "510050.SH": np.nan, "588000.SH": np.nan}))
    assert ok is False
    assert len(missing) == 3


def test_single_market_fails():
    sh_only = {c: 1.0 for c in POOLS["POOL18"] if c.endswith(".SH")}
    ok, _ = apply_gate(pd.Series(sh_only))
    assert ok is False


def test_pool_complete_requires_every_member():
    assert pool_complete([], POOLS["CORE4"]) is True
    assert pool_complete(["510310.SH"], POOLS["CORE4"]) is False
