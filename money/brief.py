"""日报 brief：6–8 行，只读台账与指数收盘，不读全量份额面板（C0.6/C0.7）。"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from config import Config
from config.pools import CORE4, CORE13, POOLS
from money import verify

_CFG = Config.instance()
IDX = _CFG.index_daily_dir / f"{_CFG.get('report.main_index', '000300.SH')}.parquet"
WEEKLY_STATE_DIR = _CFG.weekly_state_dir


def _close() -> pd.Series:
    if not IDX.exists():
        return pd.Series(dtype=float)
    d = pd.read_parquet(IDX)
    return pd.Series(d["close"].values,
                     index=pd.to_datetime(d["trade_date"].astype(str))).sort_index()


def _split_codes(row) -> list[str]:
    v = row.get("split_suspect")
    if pd.isna(v) or not str(v).strip():
        return []
    return [x for x in str(v).split("|") if x]


def _pool_tag(code: str) -> str:
    if code in CORE4:
        return "CORE4"
    if code in CORE13:
        return "CORE13"
    return "POOL18"


def _amt(v, sign=True) -> str:
    if pd.isna(v):
        return "—"
    return f"{v:+,.1f}" if sign else f"{abs(v):,.1f}"


def render(df: pd.DataFrame, as_of, lag: int = 0, note: str = "",
           weekly_state: Optional[dict] = None) -> str:
    view = df.loc[: pd.Timestamp(as_of)]
    valid = list(view.index[view["gate_ok"].fillna(False).astype(bool)])
    if not valid:
        return "大资金承接观察：没有通过门禁的交易日，无法生成日报。"
    last = valid[-1]
    r = view.loc[last]
    w5 = valid[-5:]
    w20 = valid[-20:]
    amt5 = view.loc[w5, "s1_amt_CORE4"]
    amt20 = view.loc[w20, "s1_amt_CORE4"]
    neutral = int(r.get("neutral_days") or 0)
    hs = _close()
    prev = [d for d in hs.index if d < last]
    hs_d1 = float(hs[last] / hs[prev[-1]] - 1) if prev and last in hs.index else float("nan")

    pct = r.get("pct250_CORE4")
    level = r.get("level_CORE4", "—")
    run_len = int(r.get("run_len_amt") or 0)
    run_up = int(r.get("run_up_amt") or 0)
    run_dn = int(r.get("run_dn_amt") or 0)
    seg = (f"{run_up} 申购" if run_up else f"{run_dn} 赎回") if run_len else "—"

    head = (f"大资金承接观察 {last.date()}（T-1，落后 {lag} 日，覆盖 {int(r.get('coverage', 0))}/18"
            + (f"；{note}" if note else "") + "）")
    latest_day = view.index[-1]
    split = _split_codes(view.loc[latest_day])
    warning = ""
    if split:
        core = [c for c in split if c in CORE4]
        if core:
            warning = (f"⚠️ 未登记折算：{'、'.join(core)}（CORE4）。"
                       f"该段流量已停出；本 brief 指标按最近有效日 {last.date()} 出。")
        else:
            warning = (f"⚠️ 未登记折算：{'、'.join(split)}（观察池）。"
                       f"该只已从对应池剔除，CORE4 指标不受影响，待核验。")
    latest = (f"最新单日 CORE4 {_amt(r.get('s1_amt_CORE4'))} 亿元"
              f"（分位 {'%.0f' % pct if pd.notna(pct) else '—'}，{level}）"
              f"｜份额 {_amt(r.get('s1_share_CORE4'))} 亿份")
    rhythm = (f"近 5 日 {_amt(amt5.sum())} 亿元"
              f"（区间 {_amt(amt5.min())} ~ {_amt(amt5.max())}）"
              f"｜近 20 日 {_amt(amt20.sum())} 亿元"
              f"｜连续段 {run_len} 日（{seg} + {neutral} 中性）")

    top = []
    for code in POOLS["POOL18"]:
        col = f"amt_{code}"
        if col in r.index and pd.notna(r[col]):
            top.append((code, float(r[col])))
    top = sorted(top, key=lambda x: abs(x[1]), reverse=True)[:3]
    top_txt = "、".join(f"{c[:6]} {_amt(v)}（{_pool_tag(c)}）" for c, v in top) or "—"

    if pd.isna(hs_d1):
        mkt = "当日指数数据不可用 → 市场回应暂不判断"
    else:
        mkt = f"当日沪深300 {hs_d1*100:+.2f}% → {r.get('quad_CORE4', '—')}"

    state = (weekly_state if weekly_state is not None
             else verify.previous_week(WEEKLY_STATE_DIR, as_of))
    if state:
        rows = verify.evaluate_falsifiers(df, state, as_of)
        fals = f"上周证伪（截至 {state.get('week_end')}）：{verify.summary(rows)}"
    else:
        fals = "上周证伪：未启用（C3 后接入）"

    lines = [head] + ([warning] if warning else []) + [
        latest, rhythm, f"当日金额前三：{top_txt}", mkt, fals]
    if pd.notna(pct) and (pct >= 90 or pct <= 10):
        lines.append("强信号：`make daily ARGS=--page` 生成完整页")
    elif bool(r.get("alerts_valid")):
        lines.append("强信号：观察池连续两日异动，`make daily ARGS=--page` 生成完整页")
    return "\n".join(lines)
