#!/usr/bin/env python3
"""大资金承接观察 · 周报生成器 + 日报分派门面（v2）

周报仍按 2026-11-04 codex 产品审核的阅读顺序：

  一句话阶段 → 主图 → 节奏层 → 结构层 → 市场回应 → 下次验证 → 口径折叠

三条铁律（对应审核发现的错误）：
  1. 同池原则：主图/柱图/档位/连续性全部取 CORE4 字段（level_CORE4 / run_up_CORE4），
     绝不混用 CORE13 的档位去解释 CORE4 的金额。
  2. 文字不替数据下结论：涨跌、方向、档位一律按实际值分支生成，不允许固定写"下跌""在买""极端"。
  3. 撤销结论不许回流：已判定"输入不可用"的 20% 表法数字（2,206 / 2,620 亿份）不得出现；
     也不得写"2026 年定期报告无此表"（该表存在，是汇金系条目转为"无需要披露"）。

日报页由 `money/page_daily.py` 生成，经 `render(kind="日报")` 分派；
本模块保留周报模板与公开 API 兼容。

用法：
  python3 -m money.page                 # 周报最新日
  python3 -m money.page --date 2026-11-03
"""
import argparse

import numpy as np
import pandas as pd

from config.pools import POOLS, disclosure_text
from money import freshness
from money.page_common import (
    ANCHORS, CHART_GROUPS, DISCLOSURE_ASOF, GROUPS, HONGLI, LEDGER, OUT_DIR,
    SHORT, STATE, _amt, _arr, _ensure_assets, _inline_echarts, _market_phrase,
    _md, build_flow_bars, hold_floor as _hold_floor, load_data, pct,
    stage_sentence, window,
)

__all__ = [
    "ANCHORS", "CHART_GROUPS", "DISCLOSURE_ASOF", "GROUPS", "HONGLI", "LEDGER",
    "OUT_DIR", "SHORT", "STATE", "_amt", "_arr", "_ensure_assets",
    "_inline_echarts", "_market_phrase", "_md", "build_charts",
    "build_flow_bars", "build_stats", "hold_floor", "load_data", "main", "pct",
    "render", "stage_sentence", "window", "week_sentence",
]


def hold_floor():
    """兼容测试：使用 page.LEDGER（可被 monkeypatch），而不是 page_common 的模块常量。"""
    return _hold_floor(LEDGER)

# ---------------------------------------------------------------- 统计

def build_stats(df, c4, c13, hs, kind="周报", replay=False, health_summary=None,
                week_days=None, window_days=None):
    last = min(c4.index[-1], df.index[-1])
    df = df.loc[:last]
    s = {"df": df, "c4": c4, "c13": c13, "hs": hs,
         "last": last, "valid_days": list(df.index[df["gate_ok"]])}

    # 门禁失败日不能提供档位与连续性：这些读数回落到最近有效日，并显式标注
    valid = list(df.index[df["gate_ok"]])
    s["last_valid"] = valid[-1] if valid else last
    r = df.loc[s["last_valid"]]
    s["c4_now"] = float(c4[last])
    s["c13_now"] = float(c13[last])
    s["hs_now"] = float(hs[last])
    s["gate_ok"] = bool(r["gate_ok"])
    s["coverage"] = int(r["coverage"])

    # 同池字段（CORE4）
    s["level"] = r["level_CORE4"]
    s["pct250"] = r["pct250_CORE4"]
    # 方向与连续性：优先金额口径（C0.3）；旧台账没有 *_amt 列时退回份额口径
    if "run_up_amt" in df.columns:
        s["run_up"] = int(r["run_up_amt"]) if pd.notna(r["run_up_amt"]) else 0
        s["run_dn"] = int(r["run_dn_amt"]) if pd.notna(r["run_dn_amt"]) else 0
        s["run_len"] = int(r["run_len_amt"]) if pd.notna(r["run_len_amt"]) else 0
        s["neutral_days"] = int(r["neutral_days"]) if pd.notna(r["neutral_days"]) else 0
    else:
        s["run_up"] = int(r["run_up_CORE4"]) if pd.notna(r["run_up_CORE4"]) else 0
        s["run_dn"] = int(r["run_dn_CORE4"]) if pd.notna(r["run_dn_CORE4"]) else 0
        s["run_len"] = s["run_up"] + s["run_dn"]
        s["neutral_days"] = 0

    # 最新单日（C0.1）：顶部结论先写它，避免被 5 日累计淹没
    # 数据质量行（C4）：新鲜度 + 门禁覆盖 + 最近 30 日体检
    _cov = pd.to_numeric(df["coverage"], errors="coerce").fillna(0)
    _share_last = df.index[_cov > 0][-1] if (_cov > 0).any() else s["last"]
    _lag, _ = 0, ""
    if not replay:
        try:
            _, _lag, _ = freshness.readiness(_share_last, freshness.index_trade_dates())
        except Exception:
            _lag = 0
    if replay:
        s["quality_text"] = "数据质量：历史回放，不做新鲜度判定"
    else:
        if kind == "周报":
            _fresh = "周报截止"
        else:
            _fresh = "最新" if _lag == 0 else f"落后 {_lag} 个交易日"
        _h = health_summary or {}
        if _h:
            _bad, _miss = _h.get("bad", 0), _h.get("miss", 0)
            _health = ("近 30 日无 BAD/MISS" if not _bad and not _miss
                       else f"近 30 日 BAD {_bad} / MISS {_miss}")
            if _h.get("asof") is not None:
                _health += f"｜最近体检 {pd.Timestamp(_h['asof']).date()}"
        else:
            _health = "未体检"
        s["quality_text"] = (f"数据质量：份额 {_share_last.date()}（{_fresh}）｜"
                             f"门禁覆盖 {s['coverage']}/18｜{_health}")

    s["d1"] = {
        "date": s["last_valid"],
        "amt": float(r["s1_amt_CORE4"]) if pd.notna(r["s1_amt_CORE4"]) else np.nan,
        "share": float(r["s1_share_CORE4"]) if pd.notna(r["s1_share_CORE4"]) else np.nan,
        "pct": float(r["pct250_CORE4"]) if pd.notna(r["pct250_CORE4"]) else np.nan,
        "level": r["level_CORE4"],
    }

    if window_days:
        _win = len(window_days)
        s["win_days"] = max(1, _win)
        s["win_label"] = "本周" if kind == "周报" else (
            "近 5 日" if s["win_days"] == 5 else f"近 {s['win_days']} 日")
        s["w5"] = window({"df": df, "hs": hs, "valid_days": list(window_days)},
                         s["win_days"])
    else:
        _win = int(week_days or 5) if kind == "周报" else 5
        s["win_days"] = max(1, _win)
        s["win_label"] = "近 5 日" if s["win_days"] == 5 else f"近 {s['win_days']} 日"
        s["w5"] = window(s, s["win_days"])
    s["w20"] = window(s, 20)
    _conf = 0
    for _d in s["w5"]["days"]:
        _a = df.at[_d, "s1_amt_CORE4"]
        _sh = df.at[_d, "s1_share_CORE4"]
        if (pd.notna(_a) and pd.notna(_sh) and abs(_a) >= 1
                and np.sign(_a) != 0 and np.sign(_sh) != 0 and np.sign(_a) != np.sign(_sh)):
            _conf += 1
    s["basis_conflict"] = _conf

    # 折算告警：日报看最新日；周报看整个报告周（周一至周五），避免周中命中、
    # 周五恢复后把警告吞掉。
    _sub = (df.loc[s["w5"]["d0"]:s["last"]] if kind == "周报" else df.loc[[s["last"]]])
    _entries = []
    for _d, _row in _sub.iterrows():
        _v = _row.get("split_suspect")
        if pd.notna(_v) and str(_v).strip():
            _entries += [(_d, c) for c in str(_v).split("|") if c]
    s["split_suspect"] = "|".join(sorted({c for _, c in _entries}))
    s["split_suspect_detail"] = "；".join(
        f"{d.strftime('%m-%d')} {c}" for d, c in _entries)
    s["prev5"] = window({"df": df.loc[:s["w5"]["d0"]].iloc[:-1],
                         "hs": hs,
                         "valid_days": [d for d in s["valid_days"] if d < s["w5"]["d0"]]}, 5)

    # 当前连买/连卖段：金额口径优先，起点用“段首日”（run_len_amt == 1）
    base_day = s["last_valid"]
    if s["run_up"] > 0:
        s["seg_dir"] = "申购"
        if "run_len_amt" in df.columns:
            starts = df.index[(df["run_up_amt"] == 1) & (df["run_len_amt"] == 1)]
        else:
            starts = df.index[df["run_up_CORE4"] == 1]
        s["seg_start"] = list(starts)[-1] if len(starts) else base_day
        pre = [d for d in c4.index if d < s["seg_start"]]
        s["seg_base"] = pre[-1] if pre else s["seg_start"]
        s["seg_c4"] = float(c4[base_day] - c4[s["seg_base"]])
        s["seg_c13"] = float(c13[base_day] - c13[s["seg_base"]])
        s["seg_hs"] = float(hs[base_day] / hs[s["seg_base"]] - 1)
    elif s["run_dn"] > 0:
        s["seg_dir"] = "赎回"
        if "run_len_amt" in df.columns:
            starts = df.index[(df["run_dn_amt"] == 1) & (df["run_len_amt"] == 1)]
        else:
            starts = df.index[df["run_dn_CORE4"] == 1]
        s["seg_start"] = list(starts)[-1] if len(starts) else base_day
        pre = [d for d in c4.index if d < s["seg_start"]]
        s["seg_base"] = pre[-1] if pre else s["seg_start"]
        s["seg_c4"] = float(c4[base_day] - c4[s["seg_base"]])
        s["seg_c13"] = float(c13[base_day] - c13[s["seg_base"]])
        s["seg_hs"] = float(hs[base_day] / hs[s["seg_base"]] - 1)
    else:
        s["seg_dir"], s["seg_start"], s["seg_base"] = "—", last, last
        s["seg_c4"] = s["seg_c13"] = s["seg_hs"] = 0.0

    # 近 20 个交易日里的反向日数（判断"中断"是否只是小额反向，而非整段结束）
    d20 = s["w20"]["days"]
    sign20 = np.sign(s["w20"]["flow"]) if s["w20"]["flow"] else 0
    s["rev20"] = int(sum(1 for d in d20
                         if np.sign(df.at[d, "s1_amt_CORE4"] or 0) * sign20 < 0))

    # 结构层：近 5 / 20 日逐只金额，按组汇总，流入流出分列
    s["struct"] = []
    for gname, codes in GROUPS:
        row = {"name": gname, "n": len(codes), "n_used": 0}
        for key, w in (("w5", s["w5"]), ("w20", s["w20"])):
            pairs = [(c, float(df.loc[w["days"], f"amt_{c}"].sum())) for c in codes
                     if f"amt_{c}" in df.columns and df.loc[w["days"], f"amt_{c}"].notna().all()]
            if pairs:
                vals = [v for _, v in pairs]
                tot = float(sum(vals))
                row[f"{key}_net"] = tot
                row[f"{key}_in"] = float(sum(v for v in vals if v > 0))
                row[f"{key}_out"] = float(sum(v for v in vals if v < 0))
                row[f"{key}_n"] = len(vals)
                if key == "w5":
                    top = max(pairs, key=lambda t: abs(t[1]))
                    row["top"] = (SHORT.get(top[0], top[0]), top[0], float(top[1]))
            else:
                row[f"{key}_net"] = np.nan
                row[f"{key}_in"] = row[f"{key}_out"] = np.nan
                row[f"{key}_n"] = 0
        s["struct"].append(row)

    # CORE4 四只分解（C5）：只描述贡献，不推断"谁在买"
    s["core4_breakdown"] = []
    for _c in POOLS["CORE4"]:
        _row = {"code": _c, "name": SHORT.get(_c, _c), "w5": np.nan, "w20": np.nan, "share": np.nan}
        for _key, _w in (("w5", s["w5"]), ("w20", s["w20"])):
            _col = f"amt_{_c}"
            if _col in df.columns and df.loc[_w["days"], _col].notna().all():
                _row[_key] = float(df.loc[_w["days"], _col].sum())
        s["core4_breakdown"].append(_row)
    _pos = sum(r["w5"] for r in s["core4_breakdown"] if pd.notna(r["w5"]) and r["w5"] > 0)
    _neg = sum(-r["w5"] for r in s["core4_breakdown"] if pd.notna(r["w5"]) and r["w5"] < 0)
    for _row in s["core4_breakdown"]:
        _v = _row["w5"]
        if pd.notna(_v) and _v > 0:
            _row["share"] = _v / _pos if _pos else np.nan
        elif pd.notna(_v) and _v < 0:
            _row["share"] = (-_v / _neg) if _neg else np.nan

    # 年内高低点（历史参照，不作"回补/反转"分界）
    # 2026-11-05 修：窗口按截面年份取，不写死 2026（回放 2025 截面时低/高点落在 2025，
    # 原文案却写"2026 年内"，年份自相矛盾）
    yr = int(last.year)
    ywin = c4.loc[f"{yr}-01-01":last]
    if len(ywin.dropna()) == 0:          # 截面早于当年首个交易日时的边界
        ywin = c4.loc[:last].dropna()
        s["yr_label"] = "有数据以来"      # 回退到全历史时不能写"X 年内"
    else:
        s["yr_label"] = f"{yr} 年内"
    s["yr"] = yr
    s["y26_peak"], s["y26_peak_day"] = float(ywin.max()), ywin.idxmax()
    s["y26_low"], s["y26_low_day"] = float(ywin.min()), ywin.idxmin()
    s["y26_dd"] = s["y26_low"] / s["y26_peak"] - 1

    # 汇金披露锚点：只展示截面日已可得的锚点（锚点日 ≤ 截面日，且披露日 ≤ 截面日），
    # 避免历史回放引用未来数据（2026-11-05 复核指出：原实现只按锚点日过滤，仍会把
    # 2025 年报口径的 2024 年末锚点用在 2025-05-30 这种年报尚未披露的截面上）
    s["anchors"] = []
    for d, v, disclosed in ANCHORS:
        t = pd.Timestamp(d)
        if t > last or pd.Timestamp(disclosed) > last:
            continue
        tot = float(c4[t]) if t in c4.index else np.nan
        s["anchors"].append({"date": d, "held": v, "total": tot,
                             "ratio": v / tot if np.isfinite(tot) and tot else np.nan})

    # 最近一日门禁状态：缺数据 ≠ 零流量，必须显式区分（2026-11-04 复核补）
    s["data_missing"] = (s["last_valid"] != last)
    return s


# ---------------------------------------------------------------- 图表数据

def build_charts(s, sh, closes):
    """主图（《全市场观察图》形态）与结构层图墙（《宽基分组观察图》形态）的数据。

    与旧两张图的差异（旧图数据不可直接复用）：
      1. 日历延到最新交易日——旧图都止于 2026-10-30，缺 11-02/11-03；
      2. 重仓池按 POOLS["CORE13"] 重算——旧图用「CORE13 去掉 510180、换成 510880」，
         既漏了 510180（91.9% 披露），又把红利 ETF 同时放进重仓池与对照组，同一只
         基金被两条线重复计算（复算：旧图 10-30 值 2014.53 亿份 = 该错误组合，
         正确定义同日为 1996.63 亿份）；
      3. 组内成员从 POOLS 取，不手抄；新增「中证2000」组（563300，池内第 16 只），
         否则图墙覆盖率与「池内 18 只」口径不符。563300 是华泰柏瑞中证2000ETF，
         标的指数为中证2000（932000.CSI）——v3 曾误标为「中证A500」并配 000510
         指数线（基金/指数/标签三者不一致），2026-11-05 按上交所基金资料概要更正。
    """
    last = s["last"]
    csi = closes["中证全指"]
    cal = [d for d in csi.index if pd.Timestamp("2024-10-08") <= d <= last and d in sh.index]

    c13cols = [c for c in POOLS["CORE13"] if c in sh.columns]
    c13 = sh[c13cols].sum(axis=1, min_count=len(c13cols)).reindex(cal)
    hl = sh[HONGLI].sum(axis=1, min_count=len(HONGLI)).reindex(cal)

    main = {
        "d": [d.strftime("%Y-%m-%d") for d in cal],
        "csi": _arr(csi.reindex(cal)),
        "c13": _arr(c13),
        "hl": _arr(hl),
    }

    wall = []
    yr = int(last.year)
    for name, idx_name, codes, note in CHART_GROUPS:
        codes = [c for c in codes if c in sh.columns]
        ser = sh[codes].sum(axis=1, min_count=len(codes)).reindex(cal)
        # 披露占比同源 2025 年报：截面早于其披露日时不得引用（历史回放的前视）
        desc = (disclosure_text(codes) if s["last"] >= DISCLOSURE_ASOF
                else "披露占比来自 2025 年报，本截面日尚未披露")
        # 年内高点按截面年份取，不写死 2026（--date 历史回放时 2025 截面才成立）
        y_yr = ser.loc[f"{yr}-01-01":last].dropna()
        if len(y_yr) == 0:
            y_yr = ser.dropna()
        pk, pk_day = (float(y_yr.max()), y_yr.idxmax()) if len(y_yr) else (np.nan, None)
        now = float(ser.dropna().iloc[-1]) if ser.notna().any() else np.nan
        # 年初基数：截面年份上一年最后一个交易日（跨年可比；历史回放按截面年份取，不写死年份）
        base_end = pd.Timestamp(year=yr - 1, month=12, day=31)
        _b = ser.loc[:base_end].dropna()
        y0 = float(_b.iloc[-1]) if len(_b) else np.nan
        y0_day = _b.index[-1] if len(_b) else None
        wall.append({
            "name": name,
            "note": "；".join(x for x in [
                "/".join(c[:6] for c in codes), desc, note] if x),
            "idx_name": idx_name,
            "idx": (_arr(closes[idx_name].reindex(cal))
                    if idx_name and idx_name in closes and closes[idx_name].notna().any() else []),
            "sh": _arr(ser),
            "codes": codes,
            "peak": pk, "peak_day": pk_day.strftime("%m-%d") if pk_day is not None else None,
            "now": now, "y0": y0,
            "yr": yr,
            "y0_day": y0_day.strftime("%Y-%m-%d") if y0_day is not None else None,
            "chg0": (now / y0 - 1) if y0 and np.isfinite(y0) and y0 > 0 else np.nan,
            "drop": (now / pk - 1) if pk and np.isfinite(pk) and pk > 0 else np.nan,
        })
    return {"main": main, "wall": wall, "bars": build_flow_bars(s["df"], s["hs"], last)}


# ---------------------------------------------------------------- 文字（全部分支生成）

def week_sentence(s):
    """周报口径：本周合计 + 周内最大单日（日期）+ 收官日读数，避免只写周五（C0.1）。"""
    w, d1 = s["w5"], s["d1"]
    period = f"{_md(w['d0'])}—{_md(w['d1'])}"
    label = "本周"
    if pd.isna(w["flow"]):
        return f"{label}（{period}）CORE4 金额不可用；" + "市场回应暂不判断。"
    if w["n"] != 5:
        period += f"，{w['n']} 个交易日"
    total = f"{label}（{period}）CORE4 合计 {_amt(w['flow'])} 亿元"
    wtxt = "周内" if label == "本周" else "区间内"
    if pd.notna(w["amt_max"]) and w["amt_max_day"] is not None:
        if w["amt_max_day"] == d1["date"]:
            max_txt = f"{wtxt}最大单日与收官日同为 {_amt(w['amt_max'])} 亿元（{_md(w['amt_max_day'])}）"
        else:
            max_txt = (f"{wtxt}最大单日 {_amt(w['amt_max'])} 亿元（{_md(w['amt_max_day'])}）")
            if pd.notna(d1["amt"]):
                max_txt += f"，收官日 {_amt(d1['amt'])} 亿元（{_md(d1['date'])}）"
        if pd.notna(w["amt_min"]) and w["amt_min_day"] is not None and w["amt_min"] < 0:
            max_txt += f"，最小单日 {_amt(w['amt_min'])} 亿元（{_md(w['amt_min_day'])}）"
    else:
        max_txt = f"{wtxt} {w['n']} 个交易日"
    lv_txt = (f"日度强度「{s['level']}」（份额分位 {s['pct250']:.0f}）"
              if pd.notna(s["pct250"]) else f"日度强度「{s['level']}」")
    hs_txt, sync = _market_phrase(w["flow"], w["hs_chg"])
    return f"{total}；{max_txt}；{lv_txt}；{hs_txt}，{sync}。"


def persistence_sentence(s):
    w20 = s["w20"]
    head = ""
    if s.get("data_missing"):
        miss = s.get("missing") or []
        why = f"缺失 {','.join(miss)}" if miss else "沪深单边或覆盖不足"
        head = (f"⚠️ 最新日（{s['last'].date()}）门禁未通过（{why}），"
                f"当日流量不可用、不计为零；以下读数取最近有效日 {s['last_valid'].date()}。")
    if s["seg_dir"] == "申购":
        if s["neutral_days"]:
            seg_txt = (f"当前连续段 {s['run_len']} 个交易日（{s['run_up']} 个净申购日 + "
                       f"{s['neutral_days']} 个中性日，自 {s['seg_start'].month} 月 {s['seg_start'].day} 日起）")
        else:
            seg_txt = f"资金已连续 {s['run_up']} 个交易日净申购（自 {s['seg_start'].month} 月 {s['seg_start'].day} 日起）"
    elif s["seg_dir"] == "赎回":
        if s["neutral_days"]:
            seg_txt = (f"当前连续段 {s['run_len']} 个交易日（{s['run_dn']} 个净赎回日 + "
                       f"{s['neutral_days']} 个中性日，自 {s['seg_start'].month} 月 {s['seg_start'].day} 日起）")
        else:
            seg_txt = f"资金已连续 {s['run_dn']} 个交易日净赎回（自 {s['seg_start'].month} 月 {s['seg_start'].day} 日起）"
    else:
        seg_txt = "最近有效日金额落入中性带，连续性中断"
    if s["rev20"]:
        # 反向日的实际规模要写出来，否则"中断还是结束"的判断没有依据
        sign20 = np.sign(w20["flow"])
        rev = [abs(s["df"].at[d, "s1_amt_CORE4"]) for d in w20["days"]
               if np.sign(s["df"].at[d, "s1_amt_CORE4"] or 0) * sign20 < 0]
        body = (f"；近 20 个交易日累计 {w20['flow']:+,.0f} 亿元，其中反向 {s['rev20']} 日，"
                f"最大单日反向 {max(rev):,.0f} 亿元（占 20 日累计 {max(rev)/abs(w20['flow']):.1%}）——"
                f"单日反向记为中断，不以一日判定阶段结束。")
    else:
        body = f"；近 20 个交易日累计 {w20['flow']:+,.0f} 亿元，期间无反向日。"
    return (head + " " if head else "") + seg_txt + body


def sync_sentence(s):
    """市场回应：资金做什么、指数怎么答。分支按实际数据走，不预设结论。

    2026-12-07（拆分后改口径 A）：原先联合"上涨占比/涨停家数/中位涨幅"三项广度指标，
    但那是旧仓 analysis/breadth.py 的口径，本仓不持有。若在新仓重写一份，会形成
    两个仓库各养一套宽度口径——正是本项目最怕的漂移。因此这里只用**本仓可自证**的
    两类量：CORE4 资金方向 + 沪深300 区间涨跌。判断从"广度是否修复"降级为
    "指数是否响应"，这是明确的能力边界，不是省略。

    历史约束仍在：单指标不足以支撑结论，所以只写方向组合，不写因果。
    """
    w, p = s["w5"], s["prev5"]
    flow, hs = w["flow"], w["hs_chg"]
    if pd.isna(hs):
        return "市场回应：指数数据不可用，本节不做判断。"

    prev_txt = f"，前 5 日 {pct(p['hs_chg'])}" if pd.notna(p.get("hs_chg")) else ""
    head = f"市场回应：近 5 日 CORE4 净额 {flow:+,.0f} 亿元、沪深300 {pct(hs)}{prev_txt}。"

    if flow > 0 and hs < 0:
        msg = "资金与指数反向（逆势申购）——只记录方向组合，不推断原因。"
    elif flow > 0 and hs > 0:
        msg = "资金与指数同向向上；承接与指数回升同时出现，无法区分先后。"
    elif flow < 0 and hs > 0:
        msg = "指数上涨而资金净流出（涨中流出）——只记录方向组合，不推断原因。"
    elif flow < 0 and hs < 0:
        msg = "资金流出与指数下跌同向（跌中流出），不构成逆势承接。"
    else:
        msg = "资金方向接近零，本期不作配对判断。"
    return head + msg


def change_sentence(s, state):
    """与上一期读数对照。

    2026-11-05 修：同一天重生成（修订）时，state 的日期与本期相同，此前会掉进
    "首期生成"分支（读者会以为没有历史）。现显式区分"同日修订"，不与自身对照。
    注意 --no-state 只跳过**写**状态，读状态与本参数无关。
    """
    if not state:
        return "本期为首期生成，下一期起可与本期读数逐项对照。"
    old = state.get("date")
    pf, cf = state.get("flow5"), s["w5"]["flow"]
    if not old or pf is None:
        return "本期为首期生成，下一期起可与本期读数逐项对照。"
    if old == s["last"].strftime("%Y-%m-%d"):
        return (f"同一交易日（{old}）此前已生成过一期（近 5 日 {pf:+,.0f} 亿元、档位「{state.get('level', '—')}」），"
                f"本次为同日修订版，不与自身对照；下一交易日发布后再逐项比对。")
    same = np.sign(pf) == np.sign(cf)
    arrow = "延续" if same else "反转"
    return (f"相较上一期（{old}，近 5 日 {pf:+,.0f} 亿元、档位「{state.get('level', '—')}」），"
            f"本期近 5 日 {cf:+,.0f} 亿元，方向{arrow}。")


def falsifiers(s):
    """本期判断的证伪条件：具体、可观测、写清推翻它需要什么。

    2026-11-04 复核修正：原版固定写"转为净赎回 / 本轮承接段结束"，
    在赎回段会自相矛盾（当日已是连续赎回 14 日），现按 seg_dir 分支。
    2026-11-05 复核修正：seg_dir 是"最后一日"方向、w5.flow 是"5 日累计"，两者符号可相反
    （2025-05-30 截面：最后一日净赎回、5 日累计 +18 亿元），原句会写成
    "转为净申购（当前 +18 亿元）"这种自相矛盾的说法。现显式说明两个口径。
    """
    w = s["w5"]
    a = abs(w["flow"])
    if s["seg_dir"] == "赎回":
        if w["flow"] > 0:
            first = (f"最后一日为净赎回，但近 5 日累计仍为 {w['flow']:+,.0f} 亿元；"
                     f"若未来 5 个交易日累计 5 日净额转为负值，判定赎回段重新确立。")
        else:
            first = (f"若未来 5 个交易日核心四只累计 5 日净额转为正值（当前 {w['flow']:+,.0f} 亿元），"
                     f"判定本轮赎回段结束。")
        last = "若指数下跌而份额净申购，记录为「逆势承接」（方向组合，不推断动机），与本段性质不同，需分节跟踪。"
    elif s["seg_dir"] == "申购":
        if w["flow"] < 0:
            first = (f"最后一日为净申购，但近 5 日累计为 {w['flow']:+,.0f} 亿元；"
                     f"若未来 5 个交易日累计 5 日净额转为正值，判定承接段重新确立。")
        else:
            first = (f"若未来 5 个交易日核心四只累计 5 日净额转为负值（当前 {w['flow']:+,.0f} 亿元），"
                     f"判定本轮承接段结束。")
        last = "若指数上涨而份额净流出，记录为「涨中流出」（方向组合，不推断动机），与本段逆势承接的性质不同，需分节跟踪。"
    else:
        first = "若下一交易日出现方向明确的净申购或净赎回，重新判定阶段起点。"
        last = "若连续 3 个交易日维持净额接近零，判定为观望状态。"
    return [
        first,
        f"若日度强度连续 3 个交易日落在「常规」或以下（当前「{s['level']}」），判定力度衰减。",
        f"若出现单日反向金额超过 {a * 0.5:,.0f} 亿元（经验阈值＝近 5 日累计的一半，只用于复盘标记，不是统计检验门槛），视为中断而非结束，需再观察 3 日。",
        last,
    ]


# ---------------------------------------------------------------- HTML

def render(as_of=None, write_state=True, inline_assets=False, kind="周报",
           verify_rows=None, replay=False, health_summary=None, week_days=None):
    """生成产品页，返回 (页面路径, stats)。

    只读上游数据与台账，只写 output/。供 scripts/daily.py 与 scripts/weekly.py 共用。
    kind="周报" 时额外写 output/pages/weekly/latest.html 稳定入口。
    """
    if kind == "日报":
        from money import page_daily

        return page_daily.render(
            as_of=as_of,
            write_state=write_state,
            inline_assets=inline_assets,
            replay=replay,
            out_dir=OUT_DIR,
        )
    if kind == "周报":
        from money import page_weekly

        return page_weekly.render(
            as_of=as_of,
            write_state=write_state,
            inline_assets=inline_assets,
            verify_rows=verify_rows,
            replay=replay,
            health_summary=health_summary,
            week_days=week_days,
            out_dir=OUT_DIR,
        )

    raise ValueError(f"未知页面类型：{kind}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="指定最新日（默认取信号表最后一行）")
    ap.add_argument("--no-state", action="store_true", help="不写状态文件（调试用）")
    ap.add_argument("--inline-assets", action="store_true",
                    help="把 ECharts 内联进 HTML，产出单文件（约 1.1MB，便于发给别人）")
    args = ap.parse_args()

    out, s = render(args.date,
                    write_state=(not args.no_state and not args.date),
                    inline_assets=args.inline_assets,
                    replay=bool(args.date))
    print(f"输出：{out}")
    print(f"最新日 {s['last'].date()}｜档位(CORE4) {s['level']}｜近5日 {s['w5']['flow']:+,.0f} 亿元"
          f"｜近20日 {s['w20']['flow']:+,.0f} 亿元｜连续{s['seg_dir']} "
          f"{s['run_len']} 日")


if __name__ == "__main__":
    main()
