#!/usr/bin/env python3
"""日报页：当日显微镜。

职责边界（F1）：
  - 只回答“今天资金落在哪几只、有没有异动”；
  - 不画全历史存量、不画 8 卡墙、不保留 60 日日度柱；
  - 所有当日读数由 `build_day_snapshot()` 统一产出，brief 与页面共用。

顶层只 import 标准库 / numpy / pandas / config.pools，**不触发 Config.instance()**，
避免 brief 导入本模块时产生额外读盘。
"""
from __future__ import annotations

import json
from typing import Optional

import numpy as np
import pandas as pd

from config.pools import CORE4, CORE13, POOLS, VERSION

_ALERT_SUFFIX = ("+", "-")


def _split_codes(row) -> list[str]:
    v = row.get("split_suspect")
    if v is None or pd.isna(v) or not str(v).strip():
        return []
    return [x for x in str(v).split("|") if x]


def _pool_tag(code: str) -> str:
    if code in CORE4:
        return "CORE4"
    if code in CORE13:
        return "CORE13"
    return "POOL18"


def _row_amt(row, code: str) -> float:
    col = f"amt_{code}"
    if col not in row.index:
        return np.nan
    v = row.get(col)
    return float(v) if pd.notna(v) else np.nan


def _row_top1(row):
    vals = [(c, _row_amt(row, c)) for c in POOLS["POOL18"]]
    vals = [(c, v) for c, v in vals if pd.notna(v)]
    if not vals:
        return None
    c, v = max(vals, key=lambda t: abs(t[1]))
    return {"code": c, "amt": v, "pool": _pool_tag(c)}


def _daily_index_change(hs: pd.Series, day) -> float:
    if hs is None or day not in hs.index:
        return np.nan
    pos = hs.index.get_loc(day)
    if pos <= 0:
        return np.nan
    prev = hs.iloc[pos - 1]
    cur = hs.iloc[pos]
    return float(cur / prev - 1) if pd.notna(prev) and prev else np.nan


def _window_or_nan(df, hs, valid_days, n):
    from money.page_common import window

    if len(valid_days) < n:
        days = list(valid_days)
        if not days:
            return {"days": [], "n": 0, "d0": None, "d1": None,
                    "flow": np.nan, "share": np.nan, "hs_chg": np.nan,
                    "up_days": 0, "dn_days": 0, "up_days_amt": 0,
                    "dn_days_amt": 0, "neutral_days": 0,
                    "amt_max": np.nan, "amt_max_day": None,
                    "amt_min": np.nan, "amt_min_day": None}
    return window({"df": df, "hs": hs, "valid_days": list(valid_days)}, n)


def _single_pct250(df: pd.DataFrame, code: str, day) -> float:
    """单只当日 abs(amt) 在前 250 个有效日 abs(amt) 中的百分位。

    只用当日之前的日子；门禁失败/停出的 NaN 跳过，不当作 0。
    """
    col = f"amt_{code}"
    if col not in df.columns or day not in df.index:
        return np.nan
    today = df.at[day, col]
    if pd.isna(today):
        return np.nan
    ser = df[col].loc[:day]
    pos = ser.index.get_loc(day)
    # 先剔除门禁失败/停出的 NaN，再取最近 250 个有效日；
    # 若先切片再 dropna，窗口内只要有一天 NaN，就会永远凑不满 250。
    hist = ser.iloc[:pos].dropna().tail(250)
    if len(hist) < 250:
        return np.nan
    return float((hist.abs() < abs(today)).mean() * 100)


def _single_ma20_mult(df: pd.DataFrame, code: str, day) -> float:
    """当日 abs(amt) / 前 20 个有效日 abs(amt) 均值；NaN 跳过，不当作 0。"""
    col = f"amt_{code}"
    if col not in df.columns or day not in df.index:
        return np.nan
    today = df.at[day, col]
    if pd.isna(today):
        return np.nan
    ser = df[col].loc[:day]
    pos = ser.index.get_loc(day)
    hist = ser.iloc[:pos].dropna().tail(20)
    if len(hist) < 20:
        return np.nan
    mean = float(hist.abs().mean())
    return float(abs(today) / mean) if mean > 0 else np.nan


def build_day_snapshot(df: pd.DataFrame, hs: pd.Series, as_of,
                       lag: Optional[int] = None, replay: bool = False) -> dict:
    """brief 与日报页共用的当日快照：纯台账 + 指数，不读份额面板。

    - `latest_day`：台账最新一行（即使门禁失败）；
    - `last_valid`：最近一个门禁通过的交易日；指标一律取它；
    - 告警看 `latest_day`，指标看 `last_valid`。
    """
    t = pd.Timestamp(as_of).normalize() if as_of is not None else df.index[-1]
    view = df.loc[:t]
    if view.empty:
        return {"empty": True, "as_of": t}

    latest_day = view.index[-1]
    valid = list(view.index[view["gate_ok"].fillna(False).astype(bool)])
    last_valid = valid[-1] if valid else latest_day
    r = view.loc[last_valid]

    split_latest = _split_codes(view.loc[latest_day])
    split_valid = _split_codes(r)
    coverage = int(r.get("coverage", 0)) if pd.notna(r.get("coverage", np.nan)) else 0

    w5 = _window_or_nan(view, hs, valid, 5)
    w20 = _window_or_nan(view, hs, valid, 20)
    before = [d for d in valid if d < w5["d0"]] if w5["d0"] is not None else []
    prev5 = _window_or_nan(view.loc[:w5["d0"]].iloc[:-1] if w5["d0"] is not None else view.iloc[:0],
                           hs, before, 5)

    def _int0(v):
        return int(v) if pd.notna(v) else 0

    run_up = _int0(r.get("run_up_amt", r.get("run_up_CORE4", 0)))
    run_dn = _int0(r.get("run_dn_amt", r.get("run_dn_CORE4", 0)))
    run_len = _int0(r.get("run_len_amt", run_up + run_dn))
    neutral = _int0(r.get("neutral_days", 0))
    if run_up > 0:
        seg_dir = "申购"
        starts = view.index[(view.get("run_up_amt", pd.Series(index=view.index, dtype=float)) == 1)
                            & (view.get("run_len_amt", pd.Series(index=view.index, dtype=float)) == 1)]
        seg_start = list(starts)[-1] if len(starts) else last_valid
    elif run_dn > 0:
        seg_dir = "赎回"
        starts = view.index[(view.get("run_dn_amt", pd.Series(index=view.index, dtype=float)) == 1)
                            & (view.get("run_len_amt", pd.Series(index=view.index, dtype=float)) == 1)]
        seg_start = list(starts)[-1] if len(starts) else last_valid
    else:
        seg_dir, seg_start = "—", last_valid

    ranked: list[tuple[str, float]] = []
    for code in POOLS["POOL18"]:
        v = _row_amt(r, code)
        if pd.notna(v):
            ranked.append((code, float(v)))
    ranked.sort(key=lambda t: abs(t[1]), reverse=True)
    top3 = [{"code": c, "amt": v, "pool": _pool_tag(c)} for c, v in ranked[:3]]

    vals = [(c, _row_amt(r, c)) for c in POOLS["POOL18"]]
    vals = [(c, v) for c, v in vals if pd.notna(v)]
    gross = float(sum(abs(v) for _, v in vals))
    net = float(sum(v for _, v in vals)) if vals else np.nan
    top2 = sorted(vals, key=lambda x: abs(x[1]), reverse=True)[:2]
    conc = {
        "ratio": (sum(abs(v) for _, v in top2) / gross
                  if len(vals) == len(POOLS["POOL18"]) and gross > 0 else np.nan),
        "gross": gross if vals else np.nan,
        "net": net,
        "n": len(vals),
        "top2": [{"code": c, "amt": v, "pool": _pool_tag(c)} for c, v in top2],
        "direction": ("净申购" if pd.notna(net) and net > 0 else
                      "净赎回" if pd.notna(net) and net < 0 else "净额为零"),
        "hedge": (gross - abs(net)) if vals and pd.notna(net) else np.nan,
    }

    alerts = str(r.get("alerts") or "")
    alert_codes = {x[:-1] for x in alerts.split(",") if x and x[-1] in _ALERT_SUFFIX}

    quad_counts = {}
    if w5["days"]:
        qs = view.loc[w5["days"], "quad_CORE4"] if "quad_CORE4" in view.columns else pd.Series(dtype=object)
        quad_counts = {str(k): int(v) for k, v in qs.fillna("—").value_counts().items()}

    basis_conflict = 0
    for d in w5["days"]:
        a = view.at[d, "s1_amt_CORE4"] if "s1_amt_CORE4" in view.columns else np.nan
        s = view.at[d, "s1_share_CORE4"] if "s1_share_CORE4" in view.columns else np.nan
        if pd.notna(a) and pd.notna(s) and abs(a) >= 1 and np.sign(a) and np.sign(s) \
                and np.sign(a) != np.sign(s):
            basis_conflict += 1

    share_last = last_valid
    cov = pd.to_numeric(view["coverage"], errors="coerce").fillna(0) if "coverage" in view.columns else pd.Series(dtype=float)
    if len(cov) and (cov > 0).any():
        share_last = view.index[cov > 0][-1]
    if replay:
        quality = "数据质量：历史回放，不做新鲜度判定"
    else:
        if lag is None:
            try:
                from money import freshness
                _, lag, _ = freshness.readiness(share_last, freshness.index_trade_dates())
            except Exception:
                lag = 0
        fresh = "最新" if lag == 0 else f"落后 {lag} 个交易日"
        quality = f"数据质量：份额 {share_last.date()}（{fresh}）｜门禁覆盖 {coverage}/18"

    d1 = {
        "date": last_valid,
        "amt": float(r["s1_amt_CORE4"]) if pd.notna(r.get("s1_amt_CORE4", np.nan)) else np.nan,
        "share": float(r["s1_share_CORE4"]) if pd.notna(r.get("s1_share_CORE4", np.nan)) else np.nan,
        "pct": float(r["pct250_CORE4"]) if pd.notna(r.get("pct250_CORE4", np.nan)) else np.nan,
        "level": r.get("level_CORE4", "—"),
    }
    d13 = {
        "date": last_valid,
        "amt": float(r["s1_amt_CORE13"]) if pd.notna(r.get("s1_amt_CORE13", np.nan)) else np.nan,
        "share": float(r["s1_share_CORE13"]) if pd.notna(r.get("s1_share_CORE13", np.nan)) else np.nan,
        "pct": float(r["pct250_CORE13"]) if pd.notna(r.get("pct250_CORE13", np.nan)) else np.nan,
        "level": r.get("level_CORE13", "—"),
    }

    ten = []
    for d, row in view.tail(10).iloc[::-1].iterrows():
        c4v = row.get("s1_amt_CORE4", np.nan)
        c13v = row.get("s1_amt_CORE13", np.nan)
        non4 = float(c13v - c4v) if pd.notna(c13v) and pd.notna(c4v) else np.nan
        divs = [row.get(f"amt_{c}", np.nan) for c in ("510880.SH", "512890.SH")]
        div = float(sum(divs)) if all(pd.notna(x) for x in divs) else np.nan
        a = row.get("s1_amt_CORE4", np.nan)
        s = row.get("s1_share_CORE4", np.nan)
        ten.append({
            "date": d,
            "gate_ok": bool(row.get("gate_ok", False)),
            "amt_c4": float(c4v) if pd.notna(c4v) else np.nan,
            "amt_c13": float(c13v) if pd.notna(c13v) else np.nan,
            "non_core4": non4,
            "dividend": div,
            "hs_chg": _daily_index_change(hs, d),
            "quad": row.get("quad_CORE4", "—"),
            "level": row.get("level_CORE4", "—"),
            "top1": _row_top1(row),
            "conflict": bool(pd.notna(a) and pd.notna(s) and abs(a) >= 1
                             and np.sign(a) and np.sign(s) and np.sign(a) != np.sign(s)),
        })

    hs_d1 = _daily_index_change(hs, last_valid)
    return {
        "empty": False,
        "n_valid": len(valid),
        "as_of": t,
        "latest_day": latest_day,
        "last_valid": last_valid,
        "data_missing": last_valid != latest_day,
        "coverage": coverage,
        "gate_ok": bool(r.get("gate_ok", False)),
        "split_latest": split_latest,
        "split_valid": split_valid,
        "split_core": any(c in CORE4 for c in split_latest),
        "quality_text": quality,
        "d1": d1,
        "d13": d13,
        "w5": w5,
        "w20": w20,
        "prev5": prev5,
        "pct250": d1["pct"],
        "level": d1["level"],
        "run_up": run_up,
        "run_dn": run_dn,
        "run_len": run_len,
        "neutral_days": neutral,
        "seg_dir": seg_dir,
        "seg_start": seg_start,
        "top3": top3,
        "top1": top3[0] if top3 else None,
        "concentration": conc,
        "alerts": alerts,
        "alert_codes": alert_codes,
        "alerts_valid": bool(r.get("alerts_valid", False)),
        "quad": r.get("quad_CORE4", "—"),
        "quad_counts": quad_counts,
        "basis_conflict": basis_conflict,
        "hs_d1": hs_d1,
        "ten_days": ten,
        "split_suspect": "|".join(split_valid),
    }


def build_fund_detail(df: pd.DataFrame, sh: Optional[pd.DataFrame], as_of) -> dict:
    """18 只当日明细：金额、份额变化、占存量、250 日分位、异动。

    份额变化必须取已还原面板；`split_suspect` 命中的代码整段置空，
    避免未登记折算产生假巨量。
    """
    t = pd.Timestamp(as_of).normalize() if as_of is not None else df.index[-1]
    view = df.loc[:t]
    valid = list(view.index[view["gate_ok"].fillna(False).astype(bool)])
    last = valid[-1] if valid else view.index[-1]
    r = view.loc[last]
    split = set(_split_codes(r))
    alerts = str(r.get("alerts") or "")
    alert_codes = {x[:-1] for x in alerts.split(",") if x and x[-1] in _ALERT_SUFFIX}

    rows = []
    for code in POOLS["POOL18"]:
        amt = _row_amt(r, code)
        dshare = rel = np.nan
        split_pending = code in split
        if not split_pending and sh is not None and code in sh.columns and last in sh.index:
            pos = sh.index.get_loc(last)
            cur = sh.at[last, code]
            prev = sh[code].iloc[pos - 1] if pos > 0 else np.nan
            if pd.notna(cur) and pd.notna(prev):
                dshare = float(cur - prev)
                rel = float(dshare / prev) if prev > 0 else np.nan
        pct250 = _single_pct250(view, code, last)
        ma20 = _single_ma20_mult(view, code, last)
        direction = None
        if code in alert_codes:
            direction = "95%↑" if amt > 0 else "95%↓"
        rows.append({
            "code": code,
            "name": code[:6],
            "pool": _pool_tag(code),
            "amt": amt,
            "dshare": dshare,
            "rel": rel,
            "pct250": pct250,
            "ma20": ma20,
            "alert": direction,
            "split_pending": split_pending,
            "missing": pd.isna(amt),
        })
    rows.sort(key=lambda x: (pd.isna(x["amt"]), -abs(x["amt"]) if pd.notna(x["amt"]) else 0))
    total = float(sum(x["amt"] for x in rows)) if all(pd.notna(x["amt"]) for x in rows) else np.nan
    return {"rows": rows, "total": total, "n": sum(pd.notna(x["amt"]) for x in rows),
            "alerts_valid": bool(r.get("alerts_valid", False))}


def build_daily_stats(df: pd.DataFrame, c4, c13, hs, sh, as_of,
                      replay: bool = False, lag: Optional[int] = None,
                      health_summary=None) -> dict:
    """日报统计入口：快照 + 18 只明细。"""
    snap = build_day_snapshot(df, hs, as_of, lag=lag, replay=replay)
    if snap.get("empty"):
        return snap
    detail = build_fund_detail(df.loc[:pd.Timestamp(as_of)], sh, as_of)
    snap["detail"] = detail["rows"]
    snap["detail_total"] = detail["total"]
    snap["detail_n"] = detail["n"]
    snap["alerts_valid"] = detail["alerts_valid"]
    return snap


def build_daily_charts(stats: dict) -> dict:
    """当日 18 只横向条形图的数据；按金额升序，缺失留 None。"""
    from money.page_common import SHORT

    rows = list(reversed(stats.get("detail", [])))
    return {
        "bars18": {
            "codes": [x["code"] for x in rows],
            "names": [f"{SHORT.get(x['code'], '')} {x['code'][:6]}" for x in rows],
            "amt": [None if pd.isna(x["amt"]) else round(float(x["amt"]), 1) for x in rows],
            "share": [None if pd.isna(x["dshare"]) else round(float(x["dshare"]), 2) for x in rows],
            "rel": [None if pd.isna(x["rel"]) else round(float(x["rel"]) * 100, 1) for x in rows],
            "pct": [None if pd.isna(x["pct250"]) else round(float(x["pct250"]), 0) for x in rows],
            "ma20": [None if pd.isna(x["ma20"]) else round(float(x["ma20"]), 2) for x in rows],
            "alert": [bool(x["alert"]) for x in rows],
            "split": [bool(x["split_pending"]) for x in rows],
            "pool": [x["pool"] for x in rows],
        }
    }


def _falsifier_line(df: pd.DataFrame, as_of) -> str:
    try:
        from config import Config
        from money import verify
        state = verify.previous_week(Config.instance().weekly_state_dir, as_of)
        if not state:
            return "上周证伪：未启用"
        rows = verify.evaluate_falsifiers(df, state, as_of)
        return f"上周证伪（截至 {state.get('week_end')}）：{verify.summary(rows)}"
    except Exception:
        return "上周证伪：未启用"


def _fmt_pct(v) -> str:
    return "—" if pd.isna(v) else f"{v:.0f}"


def _fmt_num(v, nd=1, sign=True) -> str:
    if pd.isna(v):
        return "—"
    return f"{v:+,.{nd}f}" if sign else f"{v:.{nd}f}"


def _fmt_rel(v) -> str:
    return "—" if pd.isna(v) else f"{v*100:+.1f}%"


def build_daily_html(stats: dict, charts: dict, fals_line: str = "") -> str:
    from money.page_common import SHORT

    d1, d13, w5 = stats["d1"], stats["d13"], stats["w5"]
    conc = stats["concentration"]
    top2_txt = "、".join(f"{x['code'][:6]} {_fmt_num(x['amt'])}" for x in conc["top2"]) or "—"
    conc_v = "—" if pd.isna(conc["ratio"]) else f"{conc['ratio']*100:.0f}%"
    conc_sub = (f"全池净额 {_fmt_num(conc['net'])} 亿元（{conc['direction']}）｜覆盖 {conc['n']}/18"
                if pd.notna(conc["net"]) else f"覆盖 {conc['n']}/18")

    seg_sub = (f"{stats['run_up']} 申购 / {stats['run_dn']} 赎回 / {stats['neutral_days']} 中性"
               f"｜自 {stats['seg_start'].month} 月 {stats['seg_start'].day} 日起")

    def kpi(title, value, sub, cls=""):
        return (f'<div class="k"><div class="t">{title}</div>'
                f'<div class="v {cls}">{value}</div><div class="n">{sub}</div></div>')

    kpis = "\n".join([
        kpi(f"当日 CORE4（{d1['date'].strftime('%m-%d')}）",
            f"{_fmt_num(d1['amt'])} 亿元",
            f"份额 {_fmt_num(d1['share'], 1)} 亿份｜分位 {_fmt_pct(d1['pct'])}｜{d1['level']}",
            "up" if pd.notna(d1["amt"]) and d1["amt"] > 0 else "down" if pd.notna(d1["amt"]) and d1["amt"] < 0 else ""),
        kpi("当日 CORE13",
            f"{_fmt_num(d13['amt'])} 亿元",
            f"份额 {_fmt_num(d13['share'], 1)} 亿份｜分位 {_fmt_pct(d13['pct'])}｜{d13['level']}",
            "up" if pd.notna(d13["amt"]) and d13["amt"] > 0 else "down" if pd.notna(d13["amt"]) and d13["amt"] < 0 else ""),
        kpi("当日沪深300", f"{_fmt_num(stats['hs_d1']*100, 2)}%",
            f"四象限（份额口径）：{stats['quad']}",
            "up" if pd.notna(stats["hs_d1"]) and stats["hs_d1"] > 0 else "down" if pd.notna(stats["hs_d1"]) and stats["hs_d1"] < 0 else ""),
        kpi(f"连续段（{stats['seg_dir']}）", f"{stats['run_len']} 日", seg_sub),
        kpi("当日集中度（毛额）", conc_v, f"前二大 {top2_txt}｜{conc_sub}"),
        kpi("当日异动", "有效" if stats["alerts_valid"] else "未形成",
            f"命中 {len(stats['alert_codes'])} 只｜250 日 95 分位"),
    ])

    def amt_cls(v):
        return "up" if pd.notna(v) and v > 0 else "down" if pd.notna(v) and v < 0 else ""

    detail_rows = []
    for x in stats["detail"]:
        alert_txt = ("折算待核" if x["split_pending"] else
                     x["alert"] if x["alert"] else
                     "缺失" if x["missing"] else "—")
        detail_rows.append(
            f'<tr class="{"muted" if x["missing"] else ""}">'
            f'<td class="g">{x["code"][:6]}</td><td class="g">{SHORT.get(x["code"], x["name"])}</td>'
            f'<td class="dim sm">{x["pool"]}</td>'
            f'<td class="num {amt_cls(x["amt"])}">{_fmt_num(x["amt"])}</td>'
            f'<td class="num dim">{_fmt_num(x["dshare"], 2)}</td>'
            f'<td class="num dim">{_fmt_rel(x["rel"])}</td>'
            f'<td class="num dim">{_fmt_pct(x["pct250"])}</td>'
            f'<td class="num {"warn" if x["alert"] or x["split_pending"] else "dim"}">{alert_txt}</td></tr>')

    day_rows = []
    for x in stats["ten_days"]:
        if not x["gate_ok"]:
            day_rows.append(
                f'<tr class="muted"><td class="g">{x["date"].strftime("%m-%d")}</td>'
                f'<td class="num" colspan="8">门禁未过，当日流量停出（不记为 0）</td></tr>')
            continue
        top = (f'{SHORT.get(x["top1"]["code"], x["top1"]["code"][:6])} '
               f'{x["top1"]["code"][:6]} {_fmt_num(x["top1"]["amt"])}'
               if x["top1"] else "—")
        star = " *" if x["conflict"] else ""
        day_rows.append(
            f'<tr><td class="g">{x["date"].strftime("%m-%d")}</td>'
            f'<td class="num {amt_cls(x["amt_c4"])}">{_fmt_num(x["amt_c4"])}</td>'
            f'<td class="num dim">{_fmt_num(x["amt_c13"])}</td>'
            f'<td class="num {amt_cls(x["hs_chg"])}">{_fmt_num(x["hs_chg"]*100, 2)}%</td>'
            f'<td class="dim sm">{x["quad"]}</td><td class="dim sm">{x["level"]}</td>'
            f'<td class="num dim">{_fmt_num(x["non_core4"])}</td>'
            f'<td class="num dim">{_fmt_num(x["dividend"])}</td>'
            f'<td class="dim sm">{top}{star}</td></tr>')

    quad5 = "、".join(f"{k} {v} 日" for k, v in stats["quad_counts"].items()) or "—"
    total_txt = ("全池 18 只覆盖 {}/18；合计 {} 亿元".format(stats["detail_n"], _fmt_num(stats["detail_total"]))
                 if pd.notna(stats["detail_total"]) else "覆盖不足，不出合计")

    warn = ""
    if stats["split_latest"]:
        if stats["split_core"]:
            warn = (f'<p class="warn">检测到未登记折算：{"、".join(stats["split_latest"])}（CORE4）。'
                    f'该段流量已停出；本页指标按最近有效日 {stats["last_valid"].date()} 出。</p>')
        else:
            warn = (f'<p class="cap" style="color:#b45309">检测到未登记折算：'
                    f'{"、".join(stats["split_latest"])}（观察池）。该只已从对应池剔除，'
                    f'CORE4 不受影响，待核验。</p>')
    if stats["data_missing"]:
        warn += (f'<p class="warn">最新日 {stats["latest_day"].date()} 门禁未通过'
                 f'（覆盖 {stats["coverage"]}/18），当日流量不可用，不记为零；'
                 f'以下读数取最近有效日 {stats["last_valid"].date()}。</p>')
    if stats["basis_conflict"]:
        warn += (f'<p class="cap" style="color:#b45309">口径分歧：近 5 日有 '
                 f'{stats["basis_conflict"]} 日金额方向与份额方向相反（|金额| ≥ 1 亿），'
                 f'请复核净值/份额口径。</p>')

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>大资金承接观察 · 日报 · {stats['last_valid'].date()}</title>
<script src="assets/echarts.min.js"></script>
<style>
:root{{--bg:#f4f6f9;--card:#fff;--text:#141a21;--text-2:#5a6572;--text-3:#8b95a3;
--line:#e4e8ee;--up:#d81e06;--down:#0a9b52;--accent:#1f6feb;--accent-soft:#e8f0fe;--radius:14px}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0f1216;--card:#171b21;--text:#eef1f5;
--text-2:#a8b3c0;--text-3:#7b8695;--line:#262c35;--up:#ff5a4d;--down:#31c07a;--accent-soft:#152741}}}}
*,*::before,*::after{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);
font:15px/1.75 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}}
.wrap{{max-width:780px;margin:0 auto;padding:16px 14px 48px}}
h2.sec{{font-size:19px;margin:28px 0 2px}}
h2.sec .tag{{font-size:11px;font-weight:normal;vertical-align:3px;margin-left:8px;padding:2px 9px;
border-radius:99px;background:var(--accent-soft);color:var(--accent)}}
.sub{{font-size:12px;color:var(--text-3);margin:0 0 10px}}
.lead{{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);
border-radius:12px;padding:14px 16px;margin:8px 0 4px;font-size:15.5px}}
.up{{color:var(--up)}} .down{{color:var(--down)}}
.num{{font-variant-numeric:tabular-nums;white-space:nowrap}}
.dim{{color:var(--text-3)}} .sm{{font-size:11.5px}}
.chart{{width:100%;height:470px;background:var(--card);border:1px solid var(--line);
border-radius:var(--radius);margin-top:10px}}
.kpi{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:12px}}
@media (max-width:620px){{.kpi{{grid-template-columns:repeat(2,1fr)}}}}
.k{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 12px}}
.k .t{{font-size:11.5px;color:var(--text-3)}}
.k .v{{font-size:18px;font-weight:650;margin-top:2px}}
.k .n{{font-size:11px;color:var(--text-3);margin-top:2px;line-height:1.5}}
table{{width:100%;border-collapse:collapse;margin-top:10px;font-size:12.5px}}
th,td{{padding:7px 5px;border-bottom:1px solid var(--line);text-align:right}}
th{{font-weight:600;color:var(--text-3);font-size:11px;font-weight:normal}}
th:first-child,td.g{{text-align:left}}
tbody tr:last-child td{{border-bottom:none}}
tr.muted td{{color:var(--text-3)}}
.table-wrap{{overflow-x:auto}}
.cap{{font-size:12px;color:var(--text-3);margin:8px 0 0;line-height:1.7}}
.warn{{color:var(--up);font-size:13px;margin:8px 0 0}}
details{{margin-top:18px;font-size:12px;color:var(--text-3)}}
details summary{{cursor:pointer;color:var(--text-2)}}
details p{{margin:8px 0 0;line-height:1.8}}
</style>
</head>
<body>
<div class="wrap">

<h2 class="sec">大资金承接观察<span class="tag">日报 · 描述级</span></h2>
<p class="sub">数据截止 {stats['last_valid'].date()}（T-1）｜池版本 {VERSION}｜门禁覆盖 {stats['coverage']}/18｜
信号口径：核心四只沪深300ETF（CORE4），档位与连续性取同池字段</p>
<p class="sub dim">{stats['quality_text']}</p>

<div class="lead">{stats.get('lead', '')}</div>
{warn}

<h2 class="sec">一、当日快照</h2>
<div class="kpi">
{kpis}
</div>

<h2 class="sec">二、当日 18 只：钱落在谁身上</h2>
<div id="daily18" class="chart"></div>
<p class="cap">按当日金额绝对值排序；红正绿负，`▲` 为台账 `alerts` 命中的品种（250 日 95 分位）。
金额＝还原后份额变化 × 前一日净值，不是真实现金流。</p>

<div class="table-wrap">
<table>
  <thead><tr><th>代码</th><th>简称</th><th>池</th><th>金额（亿元）</th><th>份额变化（亿份）</th>
  <th>占存量</th><th>250 日分位</th><th>异动</th></tr></thead>
  <tbody>
{chr(10).join(detail_rows)}
  </tbody>
</table>
</div>
<p class="cap">{total_txt}。份额变化取已还原面板；“折算待核”表示当日 `split_suspect` 命中，
该只份额变化整段停出，不写假巨量。</p>

<h2 class="sec">三、近 10 个交易日节奏</h2>
<div class="table-wrap">
<table>
  <thead><tr><th>日期</th><th>CORE4</th><th>CORE13</th><th>沪深300</th><th>四象限</th>
  <th>档位</th><th>非 CORE4</th><th>红利对照</th><th>当日 Top1</th></tr></thead>
  <tbody>
{chr(10).join(day_rows)}
  </tbody>
</table>
</div>
<p class="cap">单位亿元。四象限按份额口径；`*` 表示当日金额方向与份额方向相反。
非 CORE4＝CORE13−CORE4（同池子集差），红利对照＝510880＋512890，仅作对照。
门禁失败日整行标“门禁未过”，不跳过、不记 0。</p>

<h2 class="sec">四、市场回应</h2>
<table>
  <thead><tr><th>指标</th><th>当日</th><th>近 5 日</th></tr></thead>
  <tbody>
<tr><td class="g">沪深300 涨跌</td><td class="num">{_fmt_num(stats['hs_d1']*100, 2)}%</td>
<td class="num">{_fmt_num(w5['hs_chg']*100, 2)}%</td></tr>
<tr><td class="g">CORE4 净申赎（亿元）</td><td class="num">{_fmt_num(d1['amt'])}</td>
<td class="num">{_fmt_num(w5['flow'])}</td></tr>
<tr><td class="g">四象限</td><td class="dim sm">{stats['quad']}</td><td class="dim sm">{quad5}</td></tr>
<tr><td class="g">净申购日数</td><td class="dim">—</td>
<td class="dim">{w5['up_days_amt']} 申购 / {w5['neutral_days']} 中性 / {w5['n']} 日</td></tr>
  </tbody>
</table>
<p class="cap">本表只用两类可自证的量：沪深300 与 CORE4 资金；不含涨跌家数等广度指标。</p>

<p class="cap">{fals_line}</p>

<details>
<summary>口径与失效条件（点开）</summary>
<p><b>金额</b>：还原后份额变化 × 前一日净值，是估算，不是实际成交额。<br>
<b>档位/连续段</b>：CORE4 同池口径；档位是当日净流量在 trailing-250 日分布中的位置。<br>
<b>250 日分位</b>：单只当日 `abs(金额)` 在当日之前 250 个有效日中的百分位；样本不足写“—”。<br>
<b>集中度</b>：全池前二大 `abs(金额)` / 全池 `abs(金额)` 合计；不是净额口径，也不是台账 `top2_ratio`（CORE13）。<br>
<b>折算</b>：已登记事件（510310 合并、159922 拆分）用还原后面板；未登记事件在桥接区间整段停出。<br>
<b>失效条件</b>：份额净申赎 ≠ 汇金实际买卖；池外宽基、行业与跨境品种未覆盖；“未识别”≠“确认为零”。<br>
<b>生成</b>：本页由 <code>money/page_daily.py</code> 从台账、份额面板与本地日线生成；不写前瞻方向判断。</p>
</details>

</div>
<script>
var D = {json.dumps(charts["bars18"], ensure_ascii=False)};
var dark = window.matchMedia('(prefers-color-scheme: dark)').matches;
var txt3 = dark ? '#7b8695' : '#8b95a3';
var ln = dark ? '#262c35' : '#e4e8ee';
var bg = dark ? '#1d222a' : '#fff';
var fg = dark ? '#eef1f5' : '#141a21';
var up = dark ? '#ff5a4d' : '#d81e06';
var down = dark ? '#31c07a' : '#0a9b52';

var c = echarts.init(document.getElementById('daily18'));
c.setOption({{
  animation: false, backgroundColor: 'transparent',
  grid: {{left: 106, right: 54, top: 16, bottom: 28}},
  tooltip: {{trigger: 'axis', axisPointer: {{type: 'shadow'}},
    backgroundColor: bg, borderColor: ln, textStyle: {{color: fg, fontSize: 12}},
    formatter: function (ps) {{
      var i = ps[0].dataIndex;
      var a = D.amt[i] == null ? '—' : (D.amt[i] > 0 ? '+' : '') + D.amt[i] + ' 亿元';
      var s = D.share[i] == null ? '—' : (D.share[i] > 0 ? '+' : '') + D.share[i] + ' 亿份';
      var r = D.rel[i] == null ? '—' : (D.rel[i] > 0 ? '+' : '') + D.rel[i] + '%';
      var p = D.pct[i] == null ? '样本不足' : D.pct[i];
      var m = D.ma20[i] == null ? '—' : D.ma20[i].toFixed(2) + 'x';
      var tag = D.split[i] ? '折算待核' : (D.alert[i] ? '250 日 95% 异动' : '—');
      return D.codes[i] + ' ' + D.pool[i] + '<br/>金额：' + a + '<br/>份额：' + s +
        '<br/>占存量：' + r + '<br/>250 日分位：' + p + '<br/>20 日均值倍数：' + m +
        '<br/>异动：' + tag;
    }}}},
  xAxis: {{type: 'value', axisLabel: {{color: txt3, fontSize: 10}},
    splitLine: {{lineStyle: {{color: ln}}}}}},
  yAxis: {{type: 'category', data: D.names,
    axisLabel: {{color: txt3, fontSize: 10}},
    axisLine: {{lineStyle: {{color: ln}}}}, axisTick: {{show: false}}}},
  series: [{{
    type: 'bar', data: D.amt, barMaxWidth: 15,
    itemStyle: {{color: function (p) {{ return p.value >= 0 ? up : down; }}}},
    label: {{show: true, position: 'right', color: txt3, fontSize: 10,
      formatter: function (p) {{
        var v = p.value; var s = v == null ? '—' : (v > 0 ? '+' : '') + v;
        return (D.alert[p.dataIndex] ? '▲ ' : '') + s;
      }}}},
    markLine: {{silent: true, symbol: 'none', lineStyle: {{color: ln}},
      data: [{{xAxis: 0}}]}}
  }}]
}});
window.addEventListener('resize', function () {{ c.resize(); }});
</script>
</body>
</html>
"""


def render(as_of=None, write_state=True, inline_assets=False, kind="日报",
           replay=False, health_summary=None, week_days=None, verify_rows=None,
           out_dir=None) -> tuple:
    """生成日报页，返回 (页面路径, stats)。"""
    from money.page_common import OUT_DIR, _ensure_assets, _inline_echarts, load_data, stage_sentence

    df, c4, c13, hs, sh, _closes = load_data()
    t = pd.Timestamp(as_of) if as_of is not None else df.index[-1]
    df, c4, c13, hs = df.loc[:t], c4.loc[:t], c13.loc[:t], hs.loc[:t]

    stats = build_daily_stats(df, c4, c13, hs, sh, t, replay=replay)
    stats["lead"] = stage_sentence(stats)
    charts = build_daily_charts(stats)
    html = build_daily_html(stats, charts, fals_line=_falsifier_line(df, t))

    target = out_dir or OUT_DIR
    target.mkdir(parents=True, exist_ok=True)
    if inline_assets:
        html = _inline_echarts(html)
    else:
        _ensure_assets(target)
    out = target / f"大资金承接观察-日报-{stats['last_valid'].strftime('%Y%m%d')}.html"
    out.write_text(html, encoding="utf-8")
    return out, stats
