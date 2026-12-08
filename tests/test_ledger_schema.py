"""台账 schema 回归：legacy S1 列不得整列为空，且必须与 CORE13 同口径。"""
import pytest

from money import signals

pytestmark = pytest.mark.requires_data


@pytest.fixture(scope="module")
def ledger():
    return signals.build()


def test_legacy_s1_columns_are_filled(ledger):
    valid = ledger[ledger["gate_ok"].fillna(False).astype(bool)]
    assert len(valid) > 0
    for col in ("s1_share", "s1_amt", "rel"):
        assert valid[col].notna().all(), f"{col} 在有效日仍为空"
        assert valid[col].equals(valid[f"{col}_CORE13"]), f"{col} 与 CORE13 口径不一致"


def test_no_all_null_s1_column(ledger):
    for col in ledger.columns:
        if col.startswith("s1_"):
            assert ledger[col].notna().any(), f"{col} 整列为空"
