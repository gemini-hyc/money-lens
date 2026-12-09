"""证伪评估：4 个条件触发/未触发 + 短周 + 前序周选择。"""
import json

import pandas as pd

from money import verify


def _df():
    idx = pd.bdate_range("2026-01-01", periods=10)
    df = pd.DataFrame({
        "gate_ok": True,
        "s1_amt_CORE4": 10.0,
        "level_CORE4": "强净申购",
        "run_up_amt": range(1, 11),
        "run_dn_amt": 0,
        "run_len_amt": range(1, 11),
    }, index=idx)
    return df, idx


def _state(idx, *, flow=50.0, days=5, start=0, level_jump=None):
    return {
        "schema": 2, "week_end": idx[4].strftime("%Y-%m-%d"), "week_days": days,
        "week_flow": flow, "level": "强净申购", "seg_dir": "申购",
        "seg_start": idx[start].strftime("%Y-%m-%d"),
        "falsifiers": [
            {"id": "flow_flip", "kind": "flow_sign", "window": days, "threshold": 0},
            {"id": "level_decay", "kind": "level_run", "days": 3,
             "levels": ["常规", "样本不足"]},
            {"id": "reversal", "kind": "single_day_opposite", "threshold": 20.0},
            {"id": "seg_end", "kind": "seg_change"},
        ],
    }


def test_flow_flip_triggered_and_holding():
    df, idx = _df()
    state = _state(idx)
    df.loc[idx[5]:, "s1_amt_CORE4"] = -2.0
    assert verify.evaluate_falsifiers(df, state, idx[-1])[0]["status"] == "triggered"

    df.loc[idx[5]:, "s1_amt_CORE4"] = 2.0
    assert verify.evaluate_falsifiers(df, state, idx[-1])[0]["status"] == "holding"


def test_level_decay_triggered_and_holding():
    df, idx = _df()
    state = _state(idx)
    df.loc[idx[5:8], "level_CORE4"] = "常规"
    assert verify.evaluate_falsifiers(df, state, idx[-1])[1]["status"] == "triggered"

    df.loc[idx[5:8], "level_CORE4"] = "强净申购"
    assert verify.evaluate_falsifiers(df, state, idx[-1])[1]["status"] == "holding"


def test_reversal_triggered_and_holding():
    df, idx = _df()
    state = _state(idx)
    df.loc[idx[5], "s1_amt_CORE4"] = -30.0
    assert verify.evaluate_falsifiers(df, state, idx[-1])[2]["status"] == "triggered"

    df.loc[idx[5], "s1_amt_CORE4"] = -10.0
    assert verify.evaluate_falsifiers(df, state, idx[-1])[2]["status"] == "holding"


def test_seg_end_triggered_when_start_changes():
    df, idx = _df()
    state = _state(idx, start=0)
    # 观测周从 idx[5] 重新起段
    df.loc[idx[5]:, "run_up_amt"] = range(1, 6)
    df.loc[idx[5]:, "run_len_amt"] = range(1, 6)
    assert verify.evaluate_falsifiers(df, state, idx[-1])[3]["status"] == "triggered"


def test_short_week_flow_and_level_are_pending():
    df, idx = _df()
    state = _state(idx, days=2)
    rows = verify.evaluate_falsifiers(df, state, idx[-1])
    assert rows[0]["status"] == "pending"
    assert rows[1]["status"] == "pending"


def test_previous_week_strictly_before_current(tmp_path):
    for d, flow in (("2026-11-27", 10), ("2026-12-04", 20)):
        (tmp_path / f"{d}.json").write_text(json.dumps({"schema": 2, "week_end": d,
                                                        "week_flow": flow}), encoding="utf-8")
    prev = verify.previous_week(tmp_path, pd.Timestamp("2026-12-04"))
    assert prev["week_end"] == "2026-11-27"


def test_legacy_state_is_na():
    df, idx = _df()
    rows = verify.evaluate_falsifiers(df, {"week_end": "2026-01-01", "week_flow": 1}, idx[-1])
    assert rows[0]["status"] == "na"


def test_level_decay_unavailable_stays_pending():
    df, idx = _df()
    state = _state(idx)
    df.loc[idx[5:8], "level_CORE4"] = "数据不可用"
    rows = verify.evaluate_falsifiers(df, state, idx[-1])
    assert rows[1]["status"] == "pending"


def test_seg_end_ignores_future_segment_in_replay():
    df, idx = _df()
    state = _state(idx, start=0)
    # as_of 之后（idx[8]）才起新段；回放到 idx[6] 不应看到
    df.loc[idx[8]:, "run_up_amt"] = 1
    df.loc[idx[8]:, "run_len_amt"] = 1
    rows = verify.evaluate_falsifiers(df, state, idx[6])
    assert rows[3]["status"] == "holding"


def test_build_state_uses_date_boundary_and_records_coverage():
    idx = pd.bdate_range("2026-11-30", periods=10)  # 两周，含 12-04 周五
    df = pd.DataFrame({
        "gate_ok": True,
        "s1_amt_CORE4": 10.0,
        "level_CORE4": "强净申购",
        "run_up_amt": range(1, 11),
        "run_dn_amt": 0,
        "run_len_amt": range(1, 11),
    }, index=idx)
    df.loc[pd.Timestamp("2026-12-02"), "gate_ok"] = False

    state = verify.build_state(df, pd.Timestamp("2026-12-04"),
                               trade_dates=list(idx))

    assert state["schema"] == 3
    assert state["week_days"] == 4
    assert state["n_valid"] == 4
    assert state["n_expected"] == 5
    assert state["week_flow"] == 40.0
    assert state["week_end"] == "2026-12-04"


def test_schema3_evaluates_and_marks_coverage():
    df, idx = _df()
    state = _state(idx)
    state["schema"] = 3
    state["n_valid"] = 4
    state["n_expected"] = 5

    rows = verify.evaluate_falsifiers(df, state, idx[-1])

    assert rows[0]["status"] != "na"
    assert rows[0]["coverage"] == "有效 4/5 日（残缺周）"


def test_schema2_coverage_is_unknown():
    df, idx = _df()
    rows = verify.evaluate_falsifiers(df, _state(idx), idx[-1])
    assert rows[0]["coverage"] == "覆盖未知（旧 schema 2）"
