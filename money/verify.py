"""周报状态与证伪条件（C3，纯函数）。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from money.weeks import week_slice

FALSIFIERS: list[dict] = [
    {"id": "flow_flip", "kind": "flow_sign", "window": 5, "threshold": 0},
    {"id": "level_decay", "kind": "level_run", "days": 3,
     "levels": ["常规", "样本不足"]},
    {"id": "reversal", "kind": "single_day_opposite", "threshold": 0.0},
    {"id": "seg_end", "kind": "seg_change"},
]


def _seg(df: pd.DataFrame, day) -> tuple[str, pd.Timestamp | None]:
    r = df.loc[day]
    if pd.notna(r.get("run_up_amt")) and int(r["run_up_amt"]) > 0:
        starts = df.index[(df["run_up_amt"] == 1) & (df["run_len_amt"] == 1)]
        return "申购", (list(starts)[-1] if len(starts) else day)
    if pd.notna(r.get("run_dn_amt")) and int(r["run_dn_amt"]) > 0:
        starts = df.index[(df["run_dn_amt"] == 1) & (df["run_len_amt"] == 1)]
        return "赎回", (list(starts)[-1] if len(starts) else day)
    return "—", None


def build_state(df: pd.DataFrame, week_end, week_days: int | None = None,
                hs_chg_week: float = float("nan"), week_start=None,
                trade_dates=None) -> dict:
    week_end = pd.Timestamp(week_end).normalize()
    view = df.loc[:week_end]
    if week_start is None:
        week_start = week_end - pd.Timedelta(days=week_end.weekday())
    ws = week_slice(df, week_start, week_end, trade_dates)
    days = ws["days"]
    if not days:
        raise ValueError("该周没有有效交易日")
    last = days[-1]
    flow = float(view.loc[days, "s1_amt_CORE4"].sum())
    seg_dir, seg_start = _seg(view, last)
    return {
        "schema": 3,
        "week_end": last.strftime("%Y-%m-%d"),
        "week_days": len(days),
        "n_valid": len(days),
        "n_expected": ws["n_expected"],
        "week_flow": round(flow, 2),
        "level": str(view.at[last, "level_CORE4"]),
        "seg_dir": seg_dir,
        "seg_start": seg_start.strftime("%Y-%m-%d") if seg_start is not None else None,
        "hs_chg_week": (None if pd.isna(hs_chg_week) else round(float(hs_chg_week), 4)),
        "falsifiers": [
            {**f, "window": len(days)} if f["id"] == "flow_flip" else
            ({**f, "threshold": round(abs(flow) * 0.5, 2)} if f["id"] == "reversal" else f)
            for f in FALSIFIERS
        ],
    }


def write_state(week_dir: Path, state: dict) -> Path:
    week_dir.mkdir(parents=True, exist_ok=True)
    fp = week_dir / f"{state['week_end']}.json"
    fp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    # 只保留最近 12 周，避免状态目录无限增长
    cutoff = pd.Timestamp(state["week_end"]) - pd.Timedelta(weeks=12)
    for old in week_dir.glob("*.json"):
        try:
            if pd.Timestamp(old.stem) < cutoff:
                old.unlink(missing_ok=True)
        except ValueError:
            continue
    return fp


def previous_week(week_dir: Path, week_end) -> dict | None:
    """返回 week_end 严格小于给定值的最近一期。"""
    if not week_dir.exists():
        return None
    cutoff = pd.Timestamp(week_end)
    files = []
    for fp in week_dir.glob("*.json"):
        try:
            d = pd.Timestamp(fp.stem)
        except ValueError:
            continue
        if d < cutoff:
            files.append((d, fp))
    if not files:
        return None
    return json.loads(max(files)[1].read_text(encoding="utf-8"))


def latest_week(week_dir: Path) -> dict | None:
    if not week_dir.exists():
        return None
    files = []
    for fp in week_dir.glob("*.json"):
        try:
            files.append((pd.Timestamp(fp.stem), fp))
        except ValueError:
            continue
    if not files:
        return None
    return json.loads(max(files)[1].read_text(encoding="utf-8"))


def _obs(df: pd.DataFrame, state: dict, as_of, limit: int) -> list:
    we = pd.Timestamp(state["week_end"])
    view = df.loc[: pd.Timestamp(as_of)]
    days = list(view.index[(view.index > we) & view["gate_ok"].fillna(False).astype(bool)])
    return days[:limit]


def _legacy_rows() -> list[dict]:
    return [{"id": "legacy", "desc": "上期状态为旧格式", "observed": "无法逐条核对",
             "status": "na", "progress": ""}]


def coverage_text(state: dict) -> str:
    """证伪表的覆盖标注：schema 3 写有效/应有多少日，旧 schema 2 写覆盖未知。"""
    if state.get("schema") != 3:
        return "覆盖未知（旧 schema 2）"
    nv, ne = state.get("n_valid"), state.get("n_expected")
    if nv is None or ne is None:
        return "覆盖未知"
    suffix = "（残缺周）" if int(nv) < int(ne) else ""
    return f"有效 {int(nv)}/{int(ne)} 日{suffix}"


def evaluate_falsifiers(df: pd.DataFrame, state: dict, as_of) -> list[dict]:
    coverage = coverage_text(state)
    if state.get("schema") not in (2, 3) or not state.get("falsifiers"):
        rows = _legacy_rows()
        for r in rows:
            r["coverage"] = coverage
        return rows
    wd = int(state.get("week_days") or 5)
    days = _obs(df, state, as_of, wd)
    rows = []
    for f in state["falsifiers"]:
        fid = f["id"]
        if fid == "flow_flip":
            if wd < 3:
                rows.append({"id": fid, "desc": f"{wd} 日净额转负", "observed": "短周样本不足",
                             "status": "pending", "progress": ""})
                continue
            prev = float(state.get("week_flow") or 0)
            if len(days) < wd:
                rows.append({"id": fid, "desc": f"{wd} 日净额转负（上周 {prev:+.0f} 亿元）",
                             "observed": f"{len(days)}/{wd} 日", "status": "pending",
                             "progress": f"{len(days)}/{wd}"})
                continue
            total = float(df.loc[days, "s1_amt_CORE4"].sum())
            hit = prev != 0 and np.sign(total) != np.sign(prev)
            rows.append({"id": fid, "desc": f"{wd} 日净额转负（上周 {prev:+.0f} 亿元）",
                         "observed": f"本周 {total:+.1f} 亿元",
                         "status": "triggered" if hit else "holding",
                         "progress": f"{len(days)}/{wd}"})
        elif fid == "level_decay":
            if wd < 3:
                rows.append({"id": fid, "desc": "连续 3 日档位 ≤ 常规", "observed": "短周样本不足",
                             "status": "pending", "progress": ""})
                continue
            run = best = unavail = 0
            for d in days:
                lv = str(df.at[d, "level_CORE4"])
                if lv == "数据不可用":
                    unavail += 1
                    continue
                if lv in ("常规", "样本不足"):
                    run += 1
                    best = max(best, run)
                else:
                    run = 0
            if best >= 3:
                status, obs = "triggered", f"已连续 {best} 日"
            elif unavail or len(days) < 3:
                status, obs = "pending", f"{best}/3 日"
            else:
                status, obs = "holding", f"{best}/3 日"
            rows.append({"id": fid, "desc": "连续 3 日档位 ≤ 常规", "observed": obs,
                         "status": status, "progress": f"{best}/3"})
        elif fid == "reversal":
            prev = float(state.get("week_flow") or 0)
            sign = 1 if prev > 0 else (-1 if prev < 0 else 0)
            thr = float(f.get("threshold") or 0)
            hit = None
            for d in days:
                v = float(df.at[d, "s1_amt_CORE4"])
                if sign and np.sign(v) * sign < 0 and abs(v) > thr:
                    hit = (d, v)
                    break
            if hit:
                rows.append({"id": fid, "desc": f"单日反向 > {thr:,.0f} 亿元",
                             "observed": f"{hit[0].strftime('%m-%d')} {hit[1]:+.1f} 亿元",
                             "status": "triggered", "progress": ""})
            else:
                status = "holding" if days else "pending"
                rows.append({"id": fid, "desc": f"单日反向 > {thr:,.0f} 亿元",
                             "observed": "未出现", "status": status, "progress": ""})
        else:  # seg_end
            if not days:
                rows.append({"id": fid, "desc": "连续段方向/起点改变", "observed": "无后续数据",
                             "status": "pending", "progress": ""})
                continue
            last = days[-1]
            cur_dir, cur_start = _seg(df.loc[:last], last)
            same = (cur_dir == state.get("seg_dir")
                    and (cur_start is None and state.get("seg_start") is None
                         or cur_start is not None and state.get("seg_start") == cur_start.strftime("%Y-%m-%d")))
            rows.append({"id": fid, "desc": "连续段方向/起点改变",
                         "observed": f"{cur_dir}，自 {cur_start.date() if cur_start is not None else '—'}",
                         "status": "holding" if same else "triggered", "progress": ""})
    for r in rows:
        r["coverage"] = coverage
    return rows


STATUS_TEXT = {"triggered": "已触发", "holding": "未触发",
               "pending": "观察中", "na": "无法核对"}


def summary(rows: list[dict]) -> str:
    n = {k: sum(r["status"] == k for r in rows) for k in STATUS_TEXT}
    return (f"{n['triggered']} 条已触发 / {n['pending']} 条观察中 / "
            f"{n['holding']} 条未触发")
