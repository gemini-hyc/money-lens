"""结论句的缺失数据分支：不允许出现 nan / None 文案。"""
import numpy as np
import pandas as pd

from money import page


def _stats(flow: float = 74.0, hs_chg: float = -0.0141) -> dict:
    return {
        "w5": {
            "flow": flow,
            "share": 18.7,
            "d0": pd.Timestamp("2026-11-30"),
            "d1": pd.Timestamp("2026-12-04"),
            "hs_chg": hs_chg,
        },
        "prev5": {"flow": 120.0},
        "pct250": 94.0,
        "level": "强净申购",
        "last_valid": pd.Timestamp("2026-12-04"),
        "data_missing": False,
    }


def test_missing_index_does_not_print_nan():
    out = page.stage_sentence(_stats(hs_chg=np.nan))
    assert "指数数据不可用" in out
    assert "市场回应暂不判断" in out
    assert "nan" not in out.lower()


def test_missing_flow_does_not_claim_zero():
    out = page.stage_sentence(_stats(flow=np.nan))
    assert "金额不可用" in out
    assert "净额为零" not in out
    assert "nan" not in out.lower()


def test_index_direction_still_branches():
    assert "指数同期上涨" in page.stage_sentence(_stats(hs_chg=0.01))
    assert "指数同期下跌" in page.stage_sentence(_stats(hs_chg=-0.01))
