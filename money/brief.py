"""日报 brief：6–8 行，只读台账与指数收盘，不读全量份额面板（C0.6/C0.7）。"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from config import Config
from config.pools import CORE4, CORE13, POOLS

_CFG = Config.instance()
IDX = _CFG.index_daily_dir / f"{_CFG.get('report.main_index', '000300.SH')}.parquet"


def _close() -> pd.Series:
    if not IDX.exists():
        return pd.Series(dtype=float)
    d = pd.read_parquet(IDX)
    return pd.Series(d["close"].values,
                     index=pd.to_datetime(d["trade_date"].astype(str))).sort_index()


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
    if "dir_amt_CORE4" in view.columns:
        d5 = view.loc[w5, "dir_amt_CORE4"]
        neutral = int((d5 == 0).sum())
    else:
        neutral = 0
    hs = _close()
    prev = [d for d in hs.index if d < w5[0]]
    hs_chg = float(hs[last] / hs[prev[-1]] - 1) if prev and last in hs.index else float("nan")

    pct = r.get("pct250_CORE4")
    level = r.get("level_CORE4", "—")
    run_len = int(r.get("run_len_amt") or 0)
    run_up = int(r.get("run_up_amt") or 0)
    run_dn = int(r.get("run_dn_amt") or 0)
    seg = (f"{run_up} 申购" if run_up else f"{run_dn} 赎回") if run_len else "—"

    head = (f"大资金承接观察 {last.date()}（T-1，落后 {lag} 日，覆盖 {int(r.get('coverage', 0))}/18"
            + (f"；{note}" if note else "") + "）")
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

    if pd.isna(hs_chg):
        mkt = "指数数据不可用 → 市场回应暂不判断"
    else:
        mkt = f"沪深300 {hs_chg*100:+.2f}% → {r.get('quad_CORE4', '—')}"

    if weekly_state is None:
        fals = "上周证伪：未启用（C3 后接入）"
    else:
        fals = f"上周证伪：{weekly_state.get('summary', '已接入')}"

    lines = [head, latest, rhythm, f"当日金额前三：{top_txt}", mkt, fals]
    if pd.notna(pct) and (pct >= 90 or pct <= 10):
        lines.append("强信号：`make daily ARGS=--page` 生成完整页")
    elif bool(r.get("alerts_valid")):
        lines.append("强信号：观察池连续两日异动，`make daily ARGS=--page` 生成完整页")
    return "\n".join(lines)
