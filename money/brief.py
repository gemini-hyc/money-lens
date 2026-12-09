"""日报 brief：6–8 行，只读台账与指数收盘，不读全量份额面板（C0.6/C0.7）。

指标一律来自 `page_daily.build_day_snapshot()`，与日报页共用同一份当日快照，
避免 brief 与页面各算一套。
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from config import Config
from money import verify
from money.page_daily import build_day_snapshot

_CFG = Config.instance()
IDX = _CFG.index_daily_dir / f"{_CFG.get('report.main_index', '000300.SH')}.parquet"
WEEKLY_STATE_DIR = _CFG.weekly_state_dir


def _close() -> pd.Series:
    if not IDX.exists():
        return pd.Series(dtype=float)
    d = pd.read_parquet(IDX)
    return pd.Series(d["close"].values,
                     index=pd.to_datetime(d["trade_date"].astype(str))).sort_index()


def _amt(v, sign=True) -> str:
    if pd.isna(v):
        return "—"
    return f"{v:+,.1f}" if sign else f"{abs(v):,.1f}"


def render(df: pd.DataFrame, as_of, lag: int = 0, note: str = "",
           weekly_state: Optional[dict] = None) -> str:
    snap = build_day_snapshot(df, _close(), as_of, lag=lag)
    if snap.get("empty") or not snap.get("n_valid"):
        return "大资金承接观察：没有通过门禁的交易日，无法生成日报。"
    last = snap["last_valid"]
    r = snap["d1"]

    head = (f"大资金承接观察 {last.date()}（T-1，落后 {lag} 日，覆盖 {snap['coverage']}/18"
            + (f"；{note}" if note else "") + "）")

    warning = ""
    split = snap["split_latest"]
    if split:
        if snap["split_core"]:
            core = [c for c in split if c in ("510300.SH", "510310.SH", "510330.SH", "159919.SZ")]
            warning = (f"⚠️ 未登记折算：{'、'.join(core or split)}（CORE4）。"
                       f"该段流量已停出；本 brief 指标按最近有效日 {last.date()} 出。")
        else:
            warning = (f"⚠️ 未登记折算：{'、'.join(split)}（观察池）。"
                       f"该只已从对应池剔除，CORE4 指标不受影响，待核验。")

    latest = (f"最新单日 CORE4 {_amt(r['amt'])} 亿元"
              f"（分位 {'%.0f' % r['pct'] if pd.notna(r['pct']) else '—'}，{r['level']}）"
              f"｜份额 {_amt(r['share'])} 亿份")
    run_up, run_dn = snap["run_up"], snap["run_dn"]
    seg = (f"{run_up} 申购" if run_up else f"{run_dn} 赎回") if snap["run_len"] else "—"
    rhythm = (f"近 5 日 {_amt(snap['w5']['flow'])} 亿元"
              f"（区间 {_amt(snap['w5']['amt_min'])} ~ {_amt(snap['w5']['amt_max'])}）"
              f"｜近 20 日 {_amt(snap['w20']['flow'])} 亿元"
              f"｜连续段 {snap['run_len']} 日（{seg} + {snap['neutral_days']} 中性）")

    top_txt = "、".join(f"{x['code'][:6]} {_amt(x['amt'])}（{x['pool']}）"
                        for x in snap["top3"]) or "—"

    if pd.isna(snap["hs_d1"]):
        mkt = "当日指数数据不可用 → 市场回应暂不判断"
    else:
        mkt = f"当日沪深300 {snap['hs_d1']*100:+.2f}% → {snap['quad']}"

    state = (weekly_state if weekly_state is not None
             else verify.previous_week(WEEKLY_STATE_DIR, as_of))
    if state:
        rows = verify.evaluate_falsifiers(df, state, as_of)
        fals = f"上周证伪（截至 {state.get('week_end')}）：{verify.summary(rows)}"
    else:
        fals = "上周证伪：未启用（C3 后接入）"

    lines = [head] + ([warning] if warning else []) + [
        latest, rhythm, f"当日金额前三：{top_txt}", mkt, fals]
    pct = r["pct"]
    if pd.notna(pct) and (pct >= 90 or pct <= 10):
        lines.append("强信号：`make daily ARGS=--page` 生成完整页")
    elif snap["alerts_valid"]:
        lines.append("强信号：观察池连续两日异动，`make daily ARGS=--page` 生成完整页")
    return "\n".join(lines)
