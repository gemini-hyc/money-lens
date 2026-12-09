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
import json

import numpy as np
import pandas as pd

from config.pools import POOLS, VERSION, disclosure_text
from money import freshness
from money.page_common import (
    ANCHORS, CARD_MAP, CHART_GROUPS, DISCLOSURE_ASOF, GROUPS, HONGLI, OUT_DIR,
    LEDGER, SHORT, STATE, _amt, _arr, _ensure_assets, _inline_echarts,
    _market_phrase, _md, build_flow_bars, hold_floor as _hold_floor, load_data,
    pct, stage_sentence, window,
)
from money.verify import STATUS_TEXT


def hold_floor():
    """兼容测试：使用 page.LEDGER（可被 monkeypatch），而不是 page_common 的模块常量。"""
    return _hold_floor(LEDGER)

# ---------------------------------------------------------------- 统计

def build_stats(df, c4, c13, hs, kind="周报", replay=False, health_summary=None,
                week_days=None):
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

def build_html(s, state, charts, kind="周报", verify_rows=None):
    # 注：s["df"]/["c4"]/["c13"]/["hs"] 在此函数内不再直接使用（全部经 s[...] 取值），
    # 2026-11-05 删除无用解包，避免"看起来用了原始序列"的误导。
    # 锚点块按实际可用锚点生成（历史截面只展示截面日之前的锚点；占比不可得写"—"）
    anchor_html = "\n".join(
        f'  <div class="a"><span class="k">{pd.Timestamp(a["date"]).year} 年末</span>'
        f'<b>{a["held"]:,.1f}</b> 亿份'
        + (f'<span class="dim">／占 CORE4 当日总量 {a["ratio"]:.1%}</span></div>'
           if pd.notna(a["ratio"]) else '<span class="dim">／当日 CORE4 总量不可得</span></div>')
        for a in s["anchors"])
    if not anchor_html:
        anchor_html = ('  <div class="a"><span class="dim">'
                       '本截面日早于 2025 年报披露（2026-04-30），该锚点当时尚不可得</span></div>')
    if s["anchors"]:
        anchor_line = ('披露锚点：2025 年报「单一投资者持有 20% 以上」表，汇金投资＋汇金资管合计。'
                       '<b>这是 CORE4 口径，画不到上图</b>（上图橙线是 CORE13，并非同一池子）。')
    else:
        anchor_line = ('本截面日早于 2025 年报披露（2026-04-30），当时的披露锚点尚不可得，故不展示——'
                       '避免用事后才公开的信息解释当时。')

    # 减持下界：数值一律从台账读，不在文案里写死（台账更新后页面自动跟随）
    _hf = hold_floor()
    if _hf and len(_hf["codes"]) and s["last"] >= pd.Timestamp(_hf["asof"]):
        floor_txt = (
            f'仅采用份额约束法（持仓不超过当日总份额），是下界不是点估计。汇金系 {len(_hf["codes"])} 只样本'
            f'（{"／".join(_hf["codes"])}）<b>{_hf["period"]}合计净减少 ≥{_hf["h1"]:,.0f} 亿份</b>'
            f'（按 2025 年末基线 {_hf["h0"]:,.0f} 亿份计，减少幅度不低于 {_hf["share"]:.1%}）；'
            f'口径为 {_hf["range"]} 累计、以各基金定期报告披露的基金总份额（含场外）为基数，'
            f'数据来自 {_hf["asof"]} 前披露的定期报告。'
            + ("<b>数值来源：配置与文档回溯重建，原始 PDF 已缺失。</b>"
               if "回溯" in str(_hf.get("source", "")) else "")
            + f'这是<b>「{len(_hf["codes"])} 只样本 × 汇金系身份」的下界</b>，与本节 CORE4（四只沪深300）的全池份额流量'
            f'既不同样本、也不同身份，<b>两者不可相除、不可对读</b>；'
            f'下界也不等于实际减持，不含转托管、换基等不可观测变动。')
    elif _hf:
        floor_txt = (
            f'仅采用份额约束法（持仓不超过当日总份额），是下界不是点估计。'
            f'该下界对应 {_hf["period"]}（依据 {_hf["asof"]} 前披露的定期报告），'
            f'本截面日早于其披露日，展示它会引用尚未公开的数据，故不在本页给出数值。')
    else:
        floor_txt = ('仅采用份额约束法（持仓不超过当日总份额），是下界不是点估计；'
                     '台账文件本次不可读，故不展示具体数值。')

    # 口径段：披露占比与锚点同源 2025 年报，历史截面早于披露日时整段收起（前视）
    if s["last"] >= DISCLOSURE_ASOF:
        disc_note = ('2025 年报「单一投资者持有 20% 以上」条款，汇金投资＋汇金资管合计。'
                     '其中 CORE4／510050／159915／588080 取 '
                     '<code>data/evidence/ledger.csv</code>（原始 PDF 缺失，数值由配置与文档回溯，已入仓）；'
                     '510180／510500／512500／159922／512100／159845 台账未收录，取年报前十名持有人口径（可能含单主体列示），'
                     '<b>两种来源不可直接比较，也不构成该组份额变化的归因依据</b>。')
        anchor_src = ('2025 年报「单一投资者持有 20% 以上」表，汇金投资＋汇金资管合计，两个点为该表期初/期末。'
                      '2026 年各期该表中汇金系条目由"机构"列示转为"无需要披露"，原因不可区分'
                      '（口径调整／披露瑕疵／持仓变化均有可能），因此不用于推算持仓，也不作为减持幅度的依据。')
    else:
        disc_note = (f'本节不展示。占比来源是 2025 年报（法定披露截止 {DISCLOSURE_ASOF.date()}），'
                     f'本截面日早于该披露日，展示即为前视。')
        anchor_src = (f'本节不展示。锚点来源同为 2025 年报（法定披露截止 {DISCLOSURE_ASOF.date()}），'
                      f'本截面日早于该披露日。')
    w5, w20, d1 = s["w5"], s["w20"], s["d1"]
    seg_n = s["run_len"]
    seg_label = f"{seg_n} 日连续{s['seg_dir']}" if s["seg_dir"] != "—" else ""
    seg_label = seg_label + "（至今）" if seg_label else ""

    # 图上的强承接窗口：固定历史窗 + 当前连续段（只在日期确实在横轴上时才画）
    _mdates = set(charts["main"]["d"])
    areas = [["2025-04-07", "2025-04-11"]]
    _s0, _s1 = s["seg_start"].strftime("%Y-%m-%d"), s["last"].strftime("%Y-%m-%d")
    if _s0 in _mdates and _s1 in _mdates:
        areas.append([_s0, _s1])

    # 结构层行
    def yi(x, signed=True):
        if x is None or pd.isna(x):
            return "—"
        if abs(x) < 0.5:
            return "0"
        return f"{x:+,.0f}" if signed else f"{x:,.0f}"

    st_rows = []
    for g in s["struct"]:
        if g["w5_n"] == 0 and g["w20_n"] == 0:
            continue
        top = g.get("top")
        if top:
            flag = "" if top[1] in POOLS["CORE13"] else "·未披露"
            top_txt = f"{top[0]}（{top[1][:6]}）{top[2]:+,.0f}{flag}"
        else:
            top_txt = "—"
        st_rows.append(f"""<tr>
      <td class="g">{g['name']}<span class="dim">（{g['w5_n']}/{g['n']} 只）</span></td>
      <td class="num {'up' if (g['w5_net'] or 0) > 0 else 'down' if (g['w5_net'] or 0) < 0 else ''}">{yi(g['w5_net'])}</td>
      <td class="num dim">{yi(g['w5_in'])}</td>
      <td class="num dim">{yi(g['w5_out'])}</td>
      <td class="num {'up' if (g['w20_net'] or 0) > 0 else 'down' if (g['w20_net'] or 0) < 0 else ''}">{yi(g['w20_net'])}</td>
      <td class="num dim sm">{top_txt}</td>
      <td class="num dim sm hide-sm">{CARD_MAP.get(g['name'], '—')}</td>
    </tr>""")

    # 市场回应对比表
    p5 = s["prev5"]
    def cell(cur, prev, fmt, invert=False):
        d = cur - prev if pd.notna(cur) and pd.notna(prev) else np.nan
        cls = ""
        if pd.notna(d) and abs(d) > 0:
            good = (d > 0) != invert
            cls = "up" if good else "down"
        return f'<td class="num">{fmt(cur)}</td><td class="num dim">{fmt(prev)}</td><td class="num {cls}">{fmt(d, signed=True) if pd.notna(d) else "—"}</td>'

    br_rows = [
        ("沪深300 区间涨跌", cell(w5["hs_chg"], p5["hs_chg"], lambda v, signed=False: pct(v) if pd.notna(v) else "—")),
        ("CORE4 净申赎（亿元）", cell(w5["flow"], p5["flow"], lambda v, signed=False: f"{v:+,.0f}" if pd.notna(v) else "—")),
        ("净申购日数（金额口径，±1 亿中性）", cell(w5["up_days_amt"], p5["up_days_amt"], lambda v, signed=False: f"{v:.0f}" if v is not None else "—")),
        ("中性日数（±1 亿）", cell(w5["neutral_days"], p5["neutral_days"], lambda v, signed=False: f"{v:.0f}" if v is not None else "—")),
    ]
    br_html = "\n".join(
        f'<tr><td class="g">{k}</td>{v}</tr>' for k, v in br_rows)

    fals = "".join(f"<li>{x}</li>" for x in falsifiers(s))
    if verify_rows:
        _rows = "".join(
            f'<tr><td class="g">{r["desc"]}</td><td>{r["observed"]}</td>'
            f'<td>{STATUS_TEXT.get(r["status"], r["status"])}</td></tr>'
            for r in verify_rows)
        verify_block = ('<table><thead><tr><th>上周证伪条件</th>'
                        '<th>本周观测</th><th>状态</th></tr></thead>'
                        f'<tbody>{_rows}</tbody></table>')
    else:
        verify_block = f"<p>{change_sentence(s, state)}</p>"
    gate_note = ("" if s["gate_ok"] else
                 '<p class="warn">当日门禁未通过（观察池覆盖 %d/18），本节流量字段为空，仅作状态记录。</p>' % s["coverage"])
    if s.get("split_suspect"):
        _sp = s["split_suspect"].split("|")
        _core = any(c in POOLS["CORE4"] for c in _sp)
        _cls = "warn" if _core else "cap"
        _style = "" if _core else ' style="color:#b45309"'
        _detail = s.get("split_suspect_detail") or "、".join(_sp)
        _txt = ("检测到未登记折算：%s。相关流量在桥接区间整段停出，补 SPLIT_EVENTS 后重跑。"
                % _detail) if _core else (
                "检测到未登记折算：%s。该只已从观察池剔除，CORE4 不受影响，待核验。"
                % _detail)
        gate_note += f'<p class="{_cls}"{_style}>{_txt}</p>'
    if s.get("basis_conflict"):
        gate_note += (f'<p class="cap" style="color:#b45309">口径分歧：{s["win_label"]}有 '
                      f'{s["basis_conflict"]} 日金额方向与份额方向相反（|金额| ≥ 1 亿），'
                      f'请复核净值/份额口径。</p>')

    # 结构层图墙：卡片与"峰值→最新"回落全部由数据生成，不手写数字
    # 标签按截面年份动态生成（2025 截面写 2025 年初，基数日明示），避免历史回放出现"2026 年初 +0%"
    wall = charts["wall"]

    def _gstat(g):
        if pd.notna(g.get("y0", np.nan)):
            base = f'{g["yr"]} 年初（{g["y0_day"]} 收盘）{g["y0"]:,.0f}'
        else:
            base = f'{g["yr"]} 年初基数不可得'
        chg = (f'<b class="down">{g["chg0"]:+.0%}</b>' if g["chg0"] < 0
               else f'<b class="up">{g["chg0"]:+.0%}</b>') if pd.notna(g["chg0"]) else '<b>—</b>'
        pk = (f'　年内高点 {g["peak"]:,.0f}（{g["peak_day"]}）'
              if pd.notna(g.get("peak", np.nan)) else "")
        return f'{base} → 最新 {g["now"]:,.0f} 亿份 {chg}{pk}'

    wall_cards = "\n".join(
        f'<div class="gcard"><h3>{g["name"]}</h3><p class="gnote">{g["note"]}</p>'
        f'<div id="g{i}" class="chart g"></div>'
        f'<p class="gstat">{_gstat(g)}</p></div>'
        for i, g in enumerate(wall)
    )
    _d = [g for g in wall if pd.notna(g["chg0"])]
    _neg = sorted([g for g in _d if g["chg0"] < 0], key=lambda g: g["chg0"])[:3]
    _pos = sorted([g for g in _d if g["chg0"] > 0], key=lambda g: -g["chg0"])[:2]
    _yr = wall[0]["yr"] if wall else s["last"].year
    wall_summary = f"{_yr} 年初到最新（{s['last'].month} 月 {s['last'].day} 日）："
    if _neg:
        wall_summary += ("份额回落最多的三组是 "
                         + "、".join(f"{g['name']} {g['chg0']:+.0%}" for g in _neg) + "；")
    if _pos:
        wall_summary += ("同期增加最多的是 "
                         + "、".join(f"{g['name']} {g['chg0']:+.0%}" for g in _pos) + "；")
    wall_summary += "更细的逐日形状看各卡片。"

    # 关于下方 <!-- lint:ignore BOUND_MATH -->：该行会命中 check_report 的界运算规则，
    # 但命中点是"两者不可相除"这句**禁令声明**里的动词，属于元讨论误伤，不是真的做了界运算。
    # 说明只留在源码里，不写进产物（避免注释随 HTML 分发）。
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>大资金承接观察 · {s['last'].date()}</title>
<script src="assets/echarts.min.js"></script>
<style>
:root{{--bg:#f4f6f9;--card:#fff;--card-2:#f8fafc;--text:#141a21;--text-2:#5a6572;
--text-3:#8b95a3;--line:#e4e8ee;--up:#d81e06;--down:#0a9b52;--accent:#1f6feb;
--accent-soft:#e8f0fe;--radius:14px}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0f1216;--card:#171b21;--card-2:#1d222a;
--text:#eef1f5;--text-2:#a8b3c0;--text-3:#7b8695;--line:#262c35;--up:#ff5a4d;
--down:#31c07a;--accent-soft:#152741}}}}
*,*::before,*::after{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);
font:15px/1.75 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}}
.wrap{{max-width:760px;margin:0 auto;padding:16px 14px 48px}}
h2.sec{{font-size:19px;margin:30px 0 2px}}
h2.sec .tag{{font-size:11px;font-weight:normal;vertical-align:3px;margin-left:8px;padding:2px 9px;
border-radius:99px;background:var(--accent-soft);color:var(--accent)}}
.sub{{font-size:12px;color:var(--text-3);margin:0 0 12px}}
.lead{{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);
border-radius:12px;padding:14px 16px;margin:0 0 6px;font-size:15.5px}}
.lead .chg{{display:block;margin-top:8px;font-size:13px;color:var(--text-2)}}
.lead .chg b{{color:var(--accent);font-weight:600}}
.up{{color:var(--up)}} .down{{color:var(--down)}}
.num{{font-variant-numeric:tabular-nums;white-space:nowrap}}
.dim{{color:var(--text-3)}}
.sm{{font-size:11.5px}}
.chart{{width:100%;height:300px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius)}}
.chart.m1{{height:290px}}
.chart.m2{{height:200px;margin-top:8px}}
.chart.g{{height:190px;background:transparent;border:none}}
.chart.bars{{height:260px;margin-top:10px}}
.anchor{{display:flex;flex-wrap:wrap;gap:10px 22px;background:var(--card);border:1px solid var(--line);
border-radius:var(--radius);padding:12px 14px;margin-top:10px}}
.anchor .a{{font-size:13px;color:var(--text-2)}}
.anchor .a .k{{display:block;font-size:11.5px;color:var(--text-3)}}
.anchor .a b{{font-size:16px;color:var(--up);font-variant-numeric:tabular-nums}}
.anchor .src{{flex-basis:100%;font-size:11.5px;color:var(--text-3);line-height:1.7;
border-top:1px dashed var(--line);padding-top:8px}}
.sub3{{font-size:15px;margin:20px 0 4px}}
.gcard{{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
padding:12px 12px 8px;margin-top:10px}}
.gcard h3{{font-size:13.5px;margin:0 0 4px}}
.gnote{{font-size:11.5px;color:var(--text-3);margin:0 0 4px;line-height:1.6}}
.gstat{{font-size:11.5px;color:var(--text-3);margin:4px 2px 2px}}
.cap{{font-size:12px;color:var(--text-3);margin:8px 0 0;line-height:1.7}}
table{{width:100%;border-collapse:collapse;margin-top:10px;font-size:13px}}
.table-wrap{{overflow-x:auto}}
th,td{{padding:8px 6px;border-bottom:1px solid var(--line);text-align:right}}
th{{font-weight:600;color:var(--text-3);font-size:11.5px;font-weight:normal}}
th:first-child,td.g{{text-align:left}}
td.g{{color:var(--text)}}
tbody tr:last-child td{{border-bottom:none}}
.kpi{{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-top:12px}}
@media (max-width:560px){{.kpi{{grid-template-columns:repeat(2,1fr)}}
.kpi .k:last-child:nth-child(odd){{grid-column:1/-1}}
.hide-sm{{display:none}}}}
.k{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 12px}}
.k .t{{font-size:11.5px;color:var(--text-3)}}
.k .v{{font-size:17px;font-weight:650;margin-top:2px}}
.k .n{{font-size:11px;color:var(--text-3);margin-top:2px;line-height:1.5}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
padding:14px 16px;margin-top:14px}}
.card p{{margin:0 0 10px}} .card p:last-child{{margin-bottom:0}}
.card h3{{font-size:14px;margin:0 0 8px}}
.verify li{{font-size:13.5px;color:var(--text-2);margin-bottom:6px}}
.warn{{color:var(--up);font-size:13px}}
details{{margin-top:16px;font-size:12px;color:var(--text-3)}}
details summary{{cursor:pointer;color:var(--text-2)}}
details p{{margin:8px 0 0;line-height:1.8}}
</style>
</head>
<body>
<div class="wrap">

<h2 class="sec">大资金承接观察<span class="tag">{'周报' if kind == '周报' else '日报'} · 描述级</span></h2>
<p class="sub">数据截止 {s['last'].date()}（T-1）｜池版本 {VERSION}｜门禁覆盖 {s['coverage']}/18｜
信号口径：核心四只沪深300ETF（CORE4），档位与连续性取同池字段；主图为全市场视角（CORE13）</p>
<p class="sub dim">{s.get('quality_text', '')}</p>

<div class="lead">
{week_sentence(s).rstrip() if kind == "周报" else stage_sentence(s).rstrip()}
<span class="chg">{change_sentence(s, state)}</span>
</div>
{gate_note}

<h2 class="sec">一、主图：全市场 × 汇金重仓池 × 红利对照</h2>
<p class="sub">上图＝中证全指（全市场）与汇金重仓池 13 只份额合计；下图＝红利对照组（510880＋512890）。
两图时间对齐、滚轮联动缩放。左侧指数、右侧份额，单位亿份。</p>
<div id="main" class="chart m1"></div>
<div id="ctl" class="chart m2"></div>
<p class="cap"><b>怎么读</b>：橙线（CORE13）与红线（红利组）<b>同向＝全市场共同行为</b>；<b>背离＝变动集中在重仓品种</b>（推断级）。
橙线 CORE13 与节奏层 CORE4 <b>不同池，不可相除、不可对读</b>。浅红底＝两个强承接窗口。</p>
<div class="anchor">
{anchor_html}
  <div class="src">{anchor_line}</div>
</div>

<h2 class="sec">二、节奏层：方向、力度、持续性</h2>
<div class="kpi">
  <div class="k"><div class="t">最新单日（{d1['date'].strftime('%m-%d')}）</div>
    <div class="v {'up' if d1['amt'] > 0 else 'down' if d1['amt'] < 0 else ''}">{_amt(d1['amt'])} 亿元</div>
    <div class="n">份额 {d1['share']:+,.1f} 亿份｜分位 {'%.0f' % d1['pct'] if pd.notna(d1['pct']) else '—'}｜{d1['level']}</div></div>
  <div class="k"><div class="t">{s['win_label']}净额</div>
    <div class="v {'up' if w5['flow'] > 0 else 'down' if w5['flow'] < 0 else ''}">{_amt(w5['flow'])} 亿元</div>
    <div class="n">{w5['share']:+,.1f} 亿份｜区间 {_amt(w5['amt_min'])} ~ {_amt(w5['amt_max'])}</div></div>
  <div class="k"><div class="t">近 20 日净额</div>
    <div class="v {'up' if w20['flow'] > 0 else 'down' if w20['flow'] < 0 else ''}">{_amt(w20['flow'])} 亿元</div>
    <div class="n">{w20['share']:+,.1f} 亿份｜反向日 {s['rev20']} 日</div></div>
  <div class="k"><div class="t">当前日度档位</div>
    <div class="v">{s['level']}</div>
    <div class="n">份额分位 {'%.0f' % s['pct250'] if pd.notna(s['pct250']) else '—'}（CORE4 同池口径）</div></div>
  <div class="k"><div class="t">连续段（{s['seg_dir']}）</div>
    <div class="v">{s['run_len']} 日</div>
    <div class="n">{(str(s['run_up']) + ' 申购') if s['seg_dir'] == '申购' else (str(s['run_dn']) + ' 赎回') if s['seg_dir'] == '赎回' else '—'} + {s['neutral_days']} 中性｜自 {s['seg_start'].month} 月 {s['seg_start'].day} 日起</div></div>
</div>
<div class="card">
  <p>{persistence_sentence(s)}</p>
</div>
<div id="flowbars" class="chart bars"></div>
<p class="cap">近 60 个交易日 CORE4 <b>每个交易日</b>的净申赎（红正绿负，亿元）与沪深300（右轴）。
与节奏层同池；门禁失败日留空，不画成 0。</p>

<h2 class="sec">三、结构层：资金落在哪里</h2>
<p class="sub">按指数分组，品种净流入/净流出分列（净额会把组内正负抵消、掩盖分化）。单位：亿元，按份额变化×前一日净值估算。</p>
<div class="table-wrap">
<table>
  <thead><tr><th>分组</th><th>{s['win_label']}净额</th><th>品种净流入合计</th><th>品种净流出合计</th><th>近 20 日净额</th><th>组内最大单只</th><th class="hide-sm">对应图卡</th></tr></thead>
  <tbody>
{chr(10).join(st_rows)}
  </tbody>
</table>
</div>
<p class="cap">只统计池内 18 只宽基；"其他观察"含身份未经披露确认的品种，仅作对照，不并入核心口径。
“品种净流入/流出”= 组内各只近 5 日净额按正负分列求和，<b>不是逐日现金流</b>；
组与下方图卡的对应见“对应图卡”列。</p>
<h3 class="sub3">CORE4 四只分解</h3>
<div class="table-wrap"><table>
  <thead><tr><th>代码</th><th>简称</th><th>{s["win_label"]}（亿元）</th><th>近 20 日（亿元）</th><th>占 CORE4 同向合计</th></tr></thead>
  <tbody>
{chr(10).join(f'<tr><td class="g">{r["code"][:6]}</td><td class="g">{r["name"]}</td><td class="num {"up" if pd.notna(r["w5"]) and r["w5"] > 0 else "down" if pd.notna(r["w5"]) and r["w5"] < 0 else ""}">{yi(r["w5"])}</td><td class="num dim">{yi(r["w20"])}</td><td class="num dim">{("%.0f%%" % (r["share"]*100)) if pd.notna(r["share"]) else "—"}</td></tr>' for r in s["core4_breakdown"])}
  </tbody>
</table></div>
<p class="cap">四只金额之和与 CORE4 同池合计一致；“同向合计”只把正贡献（或负贡献）作分母，不把反向品种算进去。</p>

<h3 class="sub3">两年轨迹：每组的指数与份额</h3>
<p class="sub">上图看"钱进钱出到哪个指数"，下图看存量。橙线＝该组 ETF 场内份额合计（右轴，亿份，已按公告比例还原折算），
蓝线＝对应指数（左轴）。各图时间对齐、滚轮联动缩放。</p>
{wall_cards}
<p class="cap">{wall_summary}
<b>注意：这是各组全部投资者的份额合计，不等于汇金买卖</b>——同一组里还有大量非汇金持有人；
"未识别"也不等于"确认为零"。组内份额变化只能说明"这条渠道的存量在增还是减"，不能单独证明是谁在动。</p>

<h2 class="sec">四、市场回应</h2>
<p class="sub">同一窗口内，资金动作与市场表现配对看，先作现象判断，不落到因果。</p>
<table>
  <thead><tr><th>指标</th><th>近 5 日</th><th>前 5 日</th><th>变化</th></tr></thead>
  <tbody>
{br_html}
  </tbody>
</table>
<p class="cap">「变化」为两窗口之差；涨跌幅单位为百分点，资金为亿元。
本表只用两类可自证的量：指数（沪深300）与 CORE4 资金。不含涨跌家数等广度指标 ——
那套口径留在 market-lens，本仓不复制，避免两边漂移。</p>
<p class="cap">{sync_sentence(s)}</p>

<h2 class="sec">五、下次验证</h2>
<div class="card verify">
  <h3>上期判断是否兑现</h3>
  {verify_block}
  <h3 style="margin-top:12px">本期判断的证伪条件</h3>
  <ul>
    {fals}
  </ul>
</div>

<h2 class="sec">六、参照与边界</h2>
<div class="card">
  <p>{s['yr_label']}份额低点出现在 {s['y26_low_day'].date()}，为 {s['y26_low']:,.0f} 亿份；高点出现在
  {s['y26_peak_day'].date()}，为 {s['y26_peak']:,.0f} 亿份（峰谷落差 {abs(s['y26_dd'])*100:.1f}%）。
  当前 {s['c4_now']:,.0f} 亿份，距年内高点仍有 {s['y26_peak'] - s['c4_now']:,.0f} 亿份。
  <b>这只是历史参照，不构成"回补完成 / 反转开始"的分界</b>——年初份额不代表当时持仓者的意图，
  也不能据此认定当前买盘是此前卖出资金的回流。</p>
  <p>当前连续段（{s['seg_base'].date()} 收盘为基数）：核心四只 {s['seg_c4']:+,.0f} 亿份，
  扩展池 CORE13 {s['seg_c13']:+,.0f} 亿份，同期沪深300 累计 {pct(s['seg_hs'])}。</p>
</div>

<details>
<summary>口径与失效条件（点开）</summary>
<p><b>份额</b>：交易所日度披露（Tushare），已按公告比例还原两起份额折算（510310 合并 0.49977589；159922 拆分 1:2.5）。<br>
<b>折算金额</b>＝当日份额变化 × 前一日净值，是估算，不是实际成交额。<br>
<b>档位</b>：当日净流量在各自池子过去 250 个交易日分布中的位置；申购看右尾、赎回看左尾。
档位、连续性、节奏层数字取 CORE4；主图橙线取 CORE13（含 CORE4 四只）。
<b>两条口径并列展示，不做互相换算</b>——CORE13 是更宽的观察面，CORE4 是披露最实的四只。<br>
<b>结构层披露占比</b>：{disc_note}<br>
<b>锚点</b>：{anchor_src}<br>
<b>减持下界</b>：{floor_txt}<!-- lint:ignore BOUND_MATH --><br>
<b>失效条件</b>：份额净申赎 ≠ 汇金实际买卖（其他投资者同时申赎）；池外宽基、行业与跨境品种未覆盖，"未识别"≠"确认为零"；
汇金系是否切换至其他工具，现有数据无法识别。<br>
<b>生成</b>：本页由 <code>money/page.py</code> 从台账与本地日线生成；不写前瞻方向判断。</p>
</details>

</div>
<script>
var M = {json.dumps(charts["main"], ensure_ascii=False)};
var W = {json.dumps(charts["wall"], ensure_ascii=False)};
var B = {json.dumps(charts["bars"], ensure_ascii=False)};
var AREAS = {json.dumps(areas, ensure_ascii=False)};
var SEGLABEL = '{seg_label}';

var dark = window.matchMedia('(prefers-color-scheme: dark)').matches;
var txt = dark ? '#a8b3c0' : '#5a6572';
var txt3 = dark ? '#7b8695' : '#8b95a3';
var ln = dark ? '#262c35' : '#e4e8ee';
var bg = dark ? '#1d222a' : '#fff';
var fg = dark ? '#eef1f5' : '#141a21';
var csiC = dark ? '#7ea6f0' : '#1a56db';
var c13C = dark ? '#f0b45a' : '#d97706';
var hlC = dark ? '#ff6b6b' : '#dc2626';
var areaC = dark ? 'rgba(239,68,68,0.14)' : 'rgba(239,68,68,0.08)';

function areas(showLabel) {{
  return AREAS.map(function (a, k) {{
    var o = {{xAxis: a[0], itemStyle: {{color: areaC}}}};
    if (k === 1 && showLabel) {{
      o.label = {{show: true, position: 'insideTop', color: '#b91c1c', fontSize: 10,
                 formatter: SEGLABEL}};
    }}
    return [o, {{xAxis: a[1]}}];
  }});
}}

function xAxisCommon(fs) {{
  return {{type: 'category', data: M.d, boundaryGap: false,
    axisLabel: {{color: txt3, fontSize: fs, showMinLabel: true, showMaxLabel: true,
      formatter: function (v) {{ return v.slice(0, 7); }}}},
    axisLine: {{lineStyle: {{color: ln}}}}, axisTick: {{show: false}}}};
}}

/* ---------- 主图上：中证全指 × 汇金重仓池 13 只 ---------- */
var c1 = echarts.init(document.getElementById('main'));
c1.group = 'mm';
c1.setOption({{
  animation: false, backgroundColor: 'transparent',
  legend: {{top: 0, left: 'center', textStyle: {{color: txt, fontSize: 11}}, itemWidth: 16,
    data: ['中证全指（左轴）', '汇金重仓池 13 只（右轴）']}},
  grid: {{left: 52, right: 56, top: 34, bottom: 32}},
  tooltip: {{trigger: 'axis', axisPointer: {{type: 'cross'}},
    backgroundColor: bg, borderColor: ln, textStyle: {{color: fg, fontSize: 12}},
    formatter: function (ps) {{
      var i = ps[0].dataIndex;
      return M.d[i] + '<br/>中证全指：' + (M.csi[i] == null ? '—' : M.csi[i]) +
        ' 点<br/>重仓池 13 只：' + (M.c13[i] == null ? '—' : M.c13[i]) + ' 亿份';
    }}}},
  xAxis: xAxisCommon(10),
  yAxis: [
    {{type: 'value', scale: true, axisLabel: {{color: csiC, fontSize: 10}},
      splitLine: {{lineStyle: {{color: ln}}}}}},
    {{type: 'value', scale: true, axisLabel: {{color: c13C, fontSize: 10}}, splitLine: {{show: false}}}}
  ],
  dataZoom: [{{type: 'inside'}}],
  series: [
    {{name: '中证全指（左轴）', type: 'line', yAxisIndex: 0, data: M.csi, showSymbol: false,
      lineStyle: {{width: 1.6, color: csiC}}, itemStyle: {{color: csiC}},
      markArea: {{silent: true, data: areas(true)}}}},
    {{name: '汇金重仓池 13 只（右轴）', type: 'line', yAxisIndex: 1, data: M.c13, showSymbol: false,
      lineStyle: {{width: 2.2, color: c13C}}, itemStyle: {{color: c13C}},
      areaStyle: {{color: dark ? 'rgba(217,119,6,0.12)' : 'rgba(217,119,6,0.06)'}}}}
  ]
}});

/* ---------- 主图下：红利对照组（近似"其他资金"） ---------- */
var c2 = echarts.init(document.getElementById('ctl'));
c2.group = 'mm';
c2.setOption({{
  animation: false, backgroundColor: 'transparent',
  legend: {{top: 0, left: 'center', textStyle: {{color: txt, fontSize: 11}}, itemWidth: 16,
    data: ['红利对照组（右轴）', '中证全指（参考，左轴）']}},
  grid: {{left: 52, right: 56, top: 34, bottom: 32}},
  tooltip: {{trigger: 'axis', axisPointer: {{type: 'cross'}},
    backgroundColor: bg, borderColor: ln, textStyle: {{color: fg, fontSize: 12}},
    formatter: function (ps) {{
      var i = ps[0].dataIndex;
      return M.d[i] + '<br/>红利对照组：' + (M.hl[i] == null ? '—' : M.hl[i]) +
        ' 亿份<br/>中证全指：' + (M.csi[i] == null ? '—' : M.csi[i]) + ' 点';
    }}}},
  xAxis: xAxisCommon(10),
  yAxis: [
    {{type: 'value', scale: true, axisLabel: {{color: txt3, fontSize: 10}},
      splitLine: {{lineStyle: {{color: ln}}}}}},
    {{type: 'value', scale: true, axisLabel: {{color: hlC, fontSize: 10}}, splitLine: {{show: false}}}}
  ],
  dataZoom: [{{type: 'inside'}}],
  series: [
    {{name: '红利对照组（右轴）', type: 'line', yAxisIndex: 1, data: M.hl, showSymbol: false,
      lineStyle: {{width: 2.2, color: hlC}}, itemStyle: {{color: hlC}},
      areaStyle: {{color: dark ? 'rgba(220,38,38,0.14)' : 'rgba(220,38,38,0.06)'}},
      markArea: {{silent: true, data: areas(false)}}}},
    {{name: '中证全指（参考，左轴）', type: 'line', yAxisIndex: 0, data: M.csi, showSymbol: false,
      lineStyle: {{width: 1.2, color: txt3, opacity: 0.45, type: 'dashed'}},
      itemStyle: {{color: txt3}}}}
  ]
}});
echarts.connect('mm');

/* ---------- 节奏层：近 60 日每日净申赎 + 沪深300 ---------- */
var cB = echarts.init(document.getElementById('flowbars'));
cB.setOption({{
  animation: false, backgroundColor: 'transparent',
  grid: {{left: 52, right: 56, top: 24, bottom: 32}},
  tooltip: {{trigger: 'axis', axisPointer: {{type: 'shadow'}},
    backgroundColor: bg, borderColor: ln, textStyle: {{color: fg, fontSize: 12}},
    formatter: function (ps) {{
      var i = ps[0].dataIndex;
      var a = B.amt[i] == null ? '—' : (B.amt[i] > 0 ? '+' : '') + B.amt[i] + ' 亿元';
      var s = B.share[i] == null ? '—' : (B.share[i] > 0 ? '+' : '') + B.share[i] + ' 亿份';
      var q = B.pct[i] == null ? '—' : B.pct[i];
      var h = B.hs[i] == null ? '—' : B.hs[i];
      return B.d[i] + '<br/>CORE4 净申赎：' + a + '<br/>份额：' + s +
        '<br/>250 日分位：' + q + '<br/>沪深300：' + h;
    }}}},
  xAxis: {{type: 'category', data: B.d, boundaryGap: true,
    axisLabel: {{color: txt3, fontSize: 9, formatter: function (v) {{ return v.slice(5); }}}},
    axisLine: {{lineStyle: {{color: ln}}}}, axisTick: {{show: false}}}},
  yAxis: [
    {{type: 'value', scale: true, axisLabel: {{color: txt3, fontSize: 10}},
      splitLine: {{lineStyle: {{color: ln}}}}}},
    {{type: 'value', scale: true, axisLabel: {{color: csiC, fontSize: 10}}, splitLine: {{show: false}}}}
  ],
  series: [
    {{name: 'CORE4 净申赎', type: 'bar', data: B.amt, barMaxWidth: 12,
      itemStyle: {{color: function (p) {{
        return p.value >= 0 ? (dark ? '#ff5a4d' : '#d81e06') : (dark ? '#31c07a' : '#0a9b52');
      }}}}}},
    {{name: '沪深300（右轴）', type: 'line', yAxisIndex: 1, data: B.hs, showSymbol: false,
      lineStyle: {{width: 1.4, color: csiC}}, itemStyle: {{color: csiC}}}}
  ]
}});

/* ---------- 结构层图墙：每组的指数与份额 ---------- */
var gcharts = [];
W.forEach(function (g, i) {{
  var el = document.getElementById('g' + i);
  if (!el) return;
  var ch = echarts.init(el);
  ch.group = 'wall';
  var hasIdx = g.idx && g.idx.length > 0;
  var ser = [];
  if (hasIdx) {{
    ser.push({{name: '指数', type: 'line', yAxisIndex: 0, data: g.idx, showSymbol: false,
      lineStyle: {{width: 1.4, color: csiC}}, itemStyle: {{color: csiC}}}});
  }}
  ser.push({{name: '份额合计', type: 'line', yAxisIndex: hasIdx ? 1 : 0, data: g.sh,
    showSymbol: false, lineStyle: {{width: 2, color: c13C}}, itemStyle: {{color: c13C}},
    areaStyle: {{color: dark ? 'rgba(217,119,6,0.12)' : 'rgba(217,119,6,0.07)'}},
    markArea: {{silent: true, data: areas(false)}}}});
  var yAxes = hasIdx
    ? [{{type: 'value', scale: true, axisLabel: {{color: csiC, fontSize: 9}},
        splitLine: {{lineStyle: {{color: ln}}}}}},
       {{type: 'value', scale: true, axisLabel: {{color: c13C, fontSize: 9}}, splitLine: {{show: false}}}}]
    : [{{type: 'value', scale: true, axisLabel: {{color: c13C, fontSize: 9}},
        splitLine: {{lineStyle: {{color: ln}}}}}}];
  ch.setOption({{
    animation: false, backgroundColor: 'transparent',
    grid: {{left: 46, right: 46, top: 10, bottom: 20}},
    tooltip: {{trigger: 'axis', backgroundColor: bg, borderColor: ln,
      textStyle: {{color: fg, fontSize: 11}},
      formatter: function (ps) {{
        var i = ps[0].dataIndex;
        var t = M.d[i] + '<br/>份额合计：' + (g.sh[i] == null ? '—' : g.sh[i]) + ' 亿份';
        if (hasIdx) t += '<br/>指数：' + (g.idx[i] == null ? '—' : g.idx[i]);
        return t;
      }}}},
    xAxis: xAxisCommon(9),
    yAxis: yAxes,
    dataZoom: [{{type: 'inside'}}],
    series: ser
  }});
  gcharts.push(ch);
}});
echarts.connect('wall');

window.addEventListener('resize', function () {{
  c1.resize(); c2.resize(); cB.resize();
  gcharts.forEach(function (c) {{ c.resize(); }});
}});
</script>
</body>
</html>
"""
    return html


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

    df, c4, c13, hs, sh, closes = load_data()
    if as_of:
        t = pd.Timestamp(as_of)
        df, c4, c13, hs = df.loc[:t], c4.loc[:t], c13.loc[:t], hs.loc[:t]

    s = build_stats(df, c4, c13, hs, kind=kind, replay=replay,
                    health_summary=health_summary, week_days=week_days)
    charts = build_charts(s, sh, closes)
    state = None
    if STATE.exists():
        try:
            old = json.loads(STATE.read_text())
            if old.get("date"):
                _d0 = pd.Timestamp(old["date"])
                # 同日也读入（供"同日修订"分支使用），不当作"上一期"
                state = old if _d0 <= s["last"] else None
        except Exception:
            state = None

    html = build_html(s, state, charts, kind=kind, verify_rows=verify_rows)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if inline_assets:
        html = _inline_echarts(html)
    else:
        _ensure_assets(OUT_DIR)
    out = OUT_DIR / f"大资金承接观察-{kind}-{s['last'].strftime('%Y%m%d')}.html"
    out.write_text(html, encoding="utf-8")
    if kind == "周报":
        latest_dir = OUT_DIR / "weekly"
        latest_dir.mkdir(parents=True, exist_ok=True)
        (latest_dir / "latest.html").write_text(html, encoding="utf-8")

    if write_state:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({
            "date": s["last"].strftime("%Y-%m-%d"),
            "flow5": round(s["w5"]["flow"], 2),
            "level": s["level"],
            "run_up": s["run_up"],
            "hs_chg5": round(s["w5"]["hs_chg"], 4) if pd.notna(s["w5"]["hs_chg"]) else None,
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    return out, s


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
