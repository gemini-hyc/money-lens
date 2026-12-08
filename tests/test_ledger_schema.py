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


EXPECTED_COLUMNS = {
    "gate_ok", "coverage", "n_rows", "missing", "split_suspect",
    "s1_share", "s1_amt", "rel", "pct250", "pct_full",
    "s1_share_CORE4", "s1_amt_CORE4", "rel_CORE4",
    "s1_share_CORE13", "s1_amt_CORE13", "rel_CORE13",
    "s1_share_POOL18", "s1_amt_POOL18", "rel_POOL18",
    "pct250_CORE4", "pct_full_CORE4", "pct250_CORE13", "pct_full_CORE13",
    "level", "level_CORE4", "run_up_CORE4", "run_dn_CORE4",
    "level_CORE13", "run_up_CORE13", "run_dn_CORE13",
    "amt_510300.SH", "amt_510310.SH", "amt_510330.SH", "amt_159919.SZ",
    "amt_510050.SH", "amt_510500.SH", "amt_512500.SH", "amt_159922.SZ",
    "amt_512100.SH", "amt_159845.SZ", "amt_159915.SZ", "amt_159949.SZ",
    "amt_588000.SH", "amt_588080.SH", "amt_510180.SH", "amt_563300.SH",
    "amt_510880.SH", "amt_512890.SH", "_damt",
    "run_up", "run_dn", "quad_CORE4", "quad", "top2_ratio", "top2",
    "dir_amt_CORE4", "run_dir_amt", "run_up_amt", "run_dn_amt",
    "run_len_amt", "neutral_days", "alerts", "alerts_valid",
}


def test_ledger_columns_are_whitelisted(ledger):
    assert set(ledger.columns) == EXPECTED_COLUMNS


def test_gate_ok_core4_amount_not_null(ledger):
    valid = ledger[ledger["gate_ok"].fillna(False).astype(bool)]
    assert valid["s1_amt_CORE4"].notna().all()


def test_core4_amounts_sum_to_pool(ledger):
    valid = ledger[ledger["gate_ok"].fillna(False).astype(bool)]
    cols = ["amt_510300.SH", "amt_510310.SH", "amt_510330.SH", "amt_159919.SZ"]
    total = valid[cols].sum(axis=1)
    assert (total - valid["s1_amt_CORE4"]).abs().max() < 1e-6
