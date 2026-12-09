#!/usr/bin/env python3
"""周报页：周频望远镜。

与日报的边界：
  - 第一屏是本周结论、26 周周度柱、6×9 轮动矩阵、上周证伪；
  - 长周期（c1/c2/8 卡墙）保留在 <details>，默认收起；
  - 不再重复日报的 60 日日度柱；周度分位按“周内日均净额”计算。
"""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd

from config import Config
from config.pools import POOLS, VERSION
from money import freshness, page as base, verify
from money.page_common import (CARD_MAP, OUT_DIR, _amt, _ensure_assets,
                               _inline_echarts, hold_floor, load_data, pct, window)
from money.weeks import week_slice

WEEK_GROUPS = [
    ("沪深300（CORE4）", POOLS["CORE4"]),
    ("上证50 / 上证180", ["510050.SH", "510180.SH"]),
    ("中证500 / 中证1000", ["510500.SH", "512500.SH", "159922.SZ", "512100.SH", "159845.SZ"]),
    ("创业板 / 科创50", ["159915.SZ", "159949.SZ", "588000.SH", "588080.SH"]),
    ("中证2000", ["563300.SH"]),
    ("红利对照", ["510880.SH", "512890.SH"]),
]


def _band() -> float:
    return float(Config.instance().get("report.neutral_band_yi", 1.0))


def _weekly_record(df, hs, week_start, week_end, trade_dates) -> dict:
    ws = week_slice(df, week_start, week_end, trade_dates)
    days = ws["days"]
    end = days[-1] if days else pd.Timestamp(week_end)
    if not days:
        return {"start": pd.Timestamp(week_start), "end": end, "days": [],
                "n": 0, "n_expected": ws["n_expected"], "flow": np.nan,
                "share": np.nan, "daily_avg": np.nan, "hs": np.nan}
    flow = float(df.loc[days, "s1_amt_CORE4"].sum())
    share = float(df.loc[days, "s1_share_CORE4"].sum())
    hs_last = float(hs[end]) if end in hs.index else np.nan
    return {"start": pd.Timestamp(week_start), "end": end, "days": days,
            "n": len(days), "n_expected": ws["n_expected"],
            "flow": flow, "share": share,
            "daily_avg": flow / len(days), "hs": hs_last}


def _weekly_history(df, hs, trade_dates, week_end, n_weeks: int = 53) -> list[dict]:
    sub = df.loc[:week_end].copy()
    if sub.empty:
        return []
    sub["_wk"] = sub.index.to_period("W-SUN")
    recs = []
    for per, g in sub.groupby("_wk", sort=True):
        start = per.start_time.normalize()
        # 用周周期的自然结束日，而不是“组内最后一行”：
        # 若周五整行缺席，组内最后一行会变成周四，n_expected 会少算 1 天。
        end = min(per.end_time.normalize(), week_end)
        recs.append(_weekly_record(df, hs, start, end, trade_dates))
    return recs[-n_weeks:]


def _weekly_percentile(hist: list[dict]) -> tuple[float, int]:
    current = hist[-1]
    prior = [r for r in hist[:-1] if r["n"] >= 3 and pd.notna(r["daily_avg"])][-52:]
    if current["n"] < 3 or pd.isna(current["daily_avg"]) or len(prior) < 26:
        return np.nan, len(prior)
    return float(np.mean([r["daily_avg"] < current["daily_avg"] for r in prior]) * 100), len(prior)


def _weekly_streak(hist: list[dict]) -> tuple[int, str]:
    current = hist[-1]
    if current["n"] < 3 or pd.isna(current["flow"]):
        return 0, "—"
    direction = 0
    count = 0
    for r in reversed(hist):
        if r["n"] < 3:
            continue
        if pd.isna(r["flow"]) or abs(r["flow"]) < _band() * r["n"]:
            break
        d = 1 if r["flow"] > 0 else -1
        if direction == 0:
            direction = d
        if d != direction:
            break
        count += 1
    return count, "申购" if direction > 0 else "赎回" if direction < 0 else "—"


def _weekly_rhythm(df, days) -> dict:
    n = len(days)
    if n == 0:
        return {"counts": "—", "half": "—", "label": "—"}
    d = df.loc[days, "dir_amt_CORE4"] if "dir_amt_CORE4" in df.columns else pd.Series(dtype=float)
    plus, zero, minus = int((d > 0).sum()), int((d == 0).sum()), int((d < 0).sum())
    split = math.ceil(n / 2)
    first = float(df.loc[days[:split], "s1_amt_CORE4"].sum())
    second = float(df.loc[days[split:], "s1_amt_CORE4"].sum())
    total = float(df.loc[days, "s1_amt_CORE4"].sum())
    if abs(total) >= 1 and abs(first) >= 0.6 * abs(total) and abs(first) >= abs(second):
        label = "主要集中在前半周"
    elif abs(total) >= 1 and abs(second) >= 0.6 * abs(total):
        label = "主要集中在后半周"
    else:
        label = "前后半周接近"
    return {"counts": f"{plus} 申购 / {zero} 中性 / {minus} 赎回",
            "half": f"前半周 {first:+,.0f} / 后半周 {second:+,.0f} 亿元",
            "label": label}


def _weekly_matrix(df, hist: list[dict]) -> list[dict]:
    last8 = hist[-8:]
    rows = []
    for name, codes in WEEK_GROUPS:
        cols = [f"amt_{c}" for c in codes if f"amt_{c}" in df.columns]
        vals = []
        for r in last8:
            if not r["days"] or not cols:
                vals.append(np.nan)
                continue
            sub = df.loc[r["days"], cols]
            vals.append(float(sub.stack().sum()) if sub.notna().any().any() else np.nan)
        if len(vals) < 8:
            vals = [np.nan] * (8 - len(vals)) + vals
        prior = [v for v in vals[-5:-1] if pd.notna(v)]
        delta = (vals[-1] - float(np.mean(prior))) if len(prior) == 4 and pd.notna(vals[-1]) else np.nan
        peak = max((abs(v) for v in vals if pd.notna(v)), default=np.nan)
        rows.append({"name": name, "vals": vals, "delta": delta, "peak": peak})
    return rows


def build_weekly_stats(df, c4, c13, hs, sh, week_end, trade_dates=None,
                       replay: bool = False, health_summary=None) -> dict:
    week_end = pd.Timestamp(week_end).normalize()
    week_start = week_end - pd.Timedelta(days=week_end.weekday())
    ws = week_slice(df, week_start, week_end, trade_dates)
    if not ws["days"]:
        raise ValueError("本周没有有效交易日")

    s = base.build_stats(df, c4, c13, hs, kind="周报", replay=replay,
                         health_summary=health_summary,
                         week_days=len(ws["days"]), window_days=ws["days"])
    s["win_label"] = "本周"
    s["week_start"], s["week_end"] = week_start, week_end
    s["n_valid"], s["n_expected"] = ws["n_valid"], ws["n_expected"]
    s["quality_text"] = (s.get("quality_text", "")
                         + f"｜本周有效 {ws['n_valid']}/{ws['n_expected']} 日")

    # 上一自然周：用日期边界，不用“前 N 个有效日”
    all_dates = list(trade_dates) if trade_dates else list(df.index)
    prev_candidates = [pd.Timestamp(d).normalize() for d in all_dates
                       if pd.Timestamp(d).normalize() < week_start]
    if prev_candidates:
        prev_end = max(prev_candidates)
        prev_start = prev_end - pd.Timedelta(days=prev_end.weekday())
        pws = week_slice(df, prev_start, prev_end, trade_dates)
        if pws["days"]:
            s["prev5"] = window({"df": df, "hs": hs, "valid_days": pws["days"]},
                                len(pws["days"]))

    hist = _weekly_history(df, hs, trade_dates, week_end, 53)
    pct_v, sample_n = _weekly_percentile(hist)
    streak, streak_dir = _weekly_streak(hist)
    rhythm = _weekly_rhythm(df, hist[-1]["days"])
    matrix = _weekly_matrix(df, hist)

    s["weekly"] = {
        "pct": pct_v,
        "sample_n": sample_n,
        "streak": streak,
        "streak_dir": streak_dir,
        "rhythm": rhythm,
        "matrix": matrix,
        "bars": hist[-26:],
        "n_valid": ws["n_valid"],
        "n_expected": ws["n_expected"],
    }
    return s


def build_weekly_charts(s, sh, closes) -> dict:
    charts = base.build_charts(s, sh, closes)
    bars = s["weekly"]["bars"]
    charts["weekly"] = {
        "d": [r["end"].strftime("%Y-%m-%d") for r in bars],
        "label": [r["end"].strftime("%m-%d") for r in bars],
        "flow": [None if pd.isna(r["flow"]) else round(r["flow"], 1) for r in bars],
        "share": [None if pd.isna(r["share"]) else round(r["share"], 2) for r in bars],
        "hs": [None if pd.isna(r["hs"]) else round(r["hs"], 1) for r in bars],
        "n": [r["n"] for r in bars],
        "n_expected": [r["n_expected"] for r in bars],
        "daily_avg": [None if pd.isna(r["daily_avg"]) else round(r["daily_avg"], 1) for r in bars],
        "incomplete": [r["n"] < r["n_expected"] for r in bars],
    }
    return charts


def _anchor_block(s):
    if s["anchors"]:
        cards = "".join(
            f'<div class="a"><span class="k">{pd.Timestamp(a["date"]).year} 年末</span>'
            f'<b>{a["held"]:,.1f}</b> 亿份'
            + (f'<span class="dim">／占 CORE4 当日总量 {a["ratio"]:.1%}</span></div>'
               if pd.notna(a["ratio"]) else
               '<span class="dim">／当日 CORE4 总量不可得</span></div>')
            for a in s["anchors"])
        line = ('披露锚点：2025 年报「单一投资者持有 20% 以上」表，汇金投资＋汇金资管合计。'
                '<b>这是 CORE4 口径，画不到上图</b>（上图橙线是 CORE13，并非同一池子）。')
    else:
        cards = ('<div class="a"><span class="dim">本截面日早于 2025 年报披露'
                 '（2026-04-30），该锚点当时尚不可得</span></div>')
        line = ('本截面日早于 2025 年报披露（2026-04-30），当时的披露锚点尚不可得，故不展示——'
                '避免用事后才公开的信息解释当时。')
    return cards, line


def _floor_line(s):
    hf = hold_floor()
    if hf and s["last"] >= pd.Timestamp(hf["asof"]):
        return (f'仅采用份额约束法，是下界不是点估计。汇金系 {len(hf["codes"])} 只样本'
                f'（{"／".join(hf["codes"])}）{hf["period"]}合计净减少 '
                f'<b>≥{hf["h1"]:,.0f} 亿份</b>（基线 {hf["h0"]:,.0f} 亿份，降幅不低于 '
                f'{hf["share"]:.1%}）。<b>这是「{len(hf["codes"])} 只样本 × 汇金系身份」的下界，'
                f'与 CORE4（四只沪深300）的全池份额流量不可相除、不可对读</b>；下界也不等于实际减持。')
    if hf:
        return ('该下界对应 2026 上半年（依据 2026-08-31 前披露的定期报告），'
                '本截面日早于其披露日，展示它会引用尚未公开的数据，故不给出数值。')
    return "仅采用份额约束法，是下界不是点估计；台账文件本次不可读，故不展示具体数值。"


def _week_change_sentence(s) -> str:
    prev = s.get("prev5") or {}
    cur = s["w5"]
    if not prev.get("days") or pd.isna(prev.get("flow")):
        return "上周无可比数据，本周作为首期基线。"
    date = prev.get("d1")
    date_txt = date.strftime("%Y-%m-%d") if date is not None else "上一周"
    return (f"上周（{date_txt}）CORE4 {_amt(prev['flow'])} 亿元、沪深300 {pct(prev.get('hs_chg'))}；"
            f"本周 CORE4 {_amt(cur['flow'])} 亿元、沪深300 {pct(cur.get('hs_chg'))}。")


def build_weekly_html(s, charts, verify_rows=None) -> str:
    w = s["w5"]
    weekly = s["weekly"]
    p5 = s["prev5"]

    def yi(x, signed=True):
        if x is None or pd.isna(x):
            return "—"
        if abs(x) < 0.5:
            return "0"
        return f"{x:+,.0f}" if signed else f"{x:,.0f}"

    def amt_cls(v):
        return "up" if pd.notna(v) and v > 0 else "down" if pd.notna(v) and v < 0 else ""

    # 结构表
    st_rows = []
    for g in s["struct"]:
        if g["w5_n"] == 0 and g["w20_n"] == 0:
            continue
        top = g.get("top")
        top_txt = (f"{top[0]}（{top[1][:6]}）{top[2]:+,.0f}"
                   + ("" if top[1] in POOLS["CORE13"] else "·未披露")) if top else "—"
        st_rows.append(
            f'<tr><td class="g">{g["name"]}<span class="dim">（{g["w5_n"]}/{g["n"]} 只）</span></td>'
            f'<td class="num {amt_cls(g["w5_net"])}">{yi(g["w5_net"])}</td>'
            f'<td class="num dim">{yi(g["w5_in"])}</td>'
            f'<td class="num dim">{yi(g["w5_out"])}</td>'
            f'<td class="num {amt_cls(g["w20_net"])}">{yi(g["w20_net"])}</td>'
            f'<td class="num dim sm">{top_txt}</td>'
            f'<td class="num dim sm hide-sm">{CARD_MAP.get(g["name"], "—")}</td></tr>')

    # 四只分解
    core_rows = "".join(
        f'<tr><td class="g">{r["code"][:6]}</td><td class="g">{r["name"]}</td>'
        f'<td class="num {amt_cls(r["w5"])}">{yi(r["w5"])}</td>'
        f'<td class="num dim">{yi(r["w20"])}</td>'
        f'<td class="num dim">{("%.0f%%" % (r["share"] * 100)) if pd.notna(r["share"]) else "—"}</td></tr>'
        for r in s["core4_breakdown"])

    # 市场回应
    def cell(cur, prev, fmt):
        d = cur - prev if pd.notna(cur) and pd.notna(prev) else np.nan
        cls = "up" if pd.notna(d) and d > 0 else "down" if pd.notna(d) and d < 0 else ""
        return (f'<td class="num">{fmt(cur)}</td><td class="num dim">{fmt(prev)}</td>'
                f'<td class="num {cls}">{fmt(d) if pd.notna(d) else "—"}</td>')

    br_rows = [
        ("沪深300 区间涨跌", cell(w["hs_chg"], p5.get("hs_chg", np.nan), lambda v: pct(v))),
        ("CORE4 净申赎（亿元）", cell(w["flow"], p5.get("flow", np.nan), lambda v: f"{v:+,.0f}")),
        ("净申购日数", cell(w["up_days_amt"], p5.get("up_days_amt", np.nan), lambda v: f"{v:.0f}")),
        ("中性日数", cell(w["neutral_days"], p5.get("neutral_days", np.nan), lambda v: f"{v:.0f}")),
    ]

    # 证伪
    if verify_rows:
        rows = "".join(
            f'<tr><td class="g">{r["desc"]}</td><td>{r["observed"]}</td>'
            f'<td>{verify.STATUS_TEXT.get(r["status"], r["status"])}</td>'
            f'<td class="dim sm">{r.get("coverage", "—")}</td></tr>'
            for r in verify_rows)
        verify_block = ('<table><thead><tr><th>上周证伪条件</th><th>本周观测</th>'
                        '<th>状态</th><th>本周覆盖</th></tr></thead>'
                        f'<tbody>{rows}</tbody></table>')
    else:
        verify_block = "<p>暂无上期状态文件，本期作为首期基线。</p>"
    fals = "".join(f"<li>{x.replace('近 5 日', '本周')}</li>" for x in base.falsifiers(s))

    # 轮动矩阵
    bars8 = weekly["bars"][-8:]
    labels = [r["end"].strftime("%m-%d") for r in bars8]
    covers = [f'{r["n"]}/{r["n_expected"]}' for r in bars8]
    while len(labels) < 8:
        labels.insert(0, "—")
        covers.insert(0, "—")
    head = "".join(f'<th title="有效 {c} 日">{lab}</th>' for lab, c in zip(labels, covers))
    mrows = []
    for row in weekly["matrix"]:
        peak = row["peak"]
        cells = []
        for v in row["vals"]:
            if pd.isna(v):
                cells.append('<td class="num dim" title="缺失">—</td>')
                continue
            a = 0.06 + 0.38 * (abs(v) / peak if pd.notna(peak) and peak else 0)
            color = f"rgba(216,30,6,{a:.2f})" if v >= 0 else f"rgba(10,155,82,{a:.2f})"
            cells.append(f'<td class="num" style="background:{color}">{v:+,.0f}</td>')
        dcls = amt_cls(row["delta"])
        mrows.append(f'<tr><td class="g">{row["name"]}'
                     f'<span class="dim sm">（峰值 {yi(peak, signed=False)}）</span></td>'
                     f'{"".join(cells)}<td class="num {dcls}">{yi(row["delta"])}</td></tr>')

    # 长周期图墙
    wall = charts["wall"]
    def gstat(g):
        base_txt = (f'{g["yr"]} 年初（{g["y0_day"]} 收盘）{g["y0"]:,.0f}'
                    if pd.notna(g.get("y0", np.nan)) else f'{g["yr"]} 年初基数不可得')
        chg = (f'<b class="down">{g["chg0"]:+.0%}</b>' if g["chg0"] < 0
               else f'<b class="up">{g["chg0"]:+.0%}</b>') if pd.notna(g["chg0"]) else "<b>—</b>"
        pk = (f'　年内高点 {g["peak"]:,.0f}（{g["peak_day"]}）'
              if pd.notna(g.get("peak", np.nan)) else "")
        return f'{base_txt} → 最新 {g["now"]:,.0f} 亿份 {chg}{pk}'

    wall_cards = "".join(
        f'<div class="gcard"><h3>{g["name"]}</h3><p class="gnote">{g["note"]}</p>'
        f'<div id="g{i}" class="chart g"></div><p class="gstat">{gstat(g)}</p></div>'
        for i, g in enumerate(wall))
    dvals = [g for g in wall if pd.notna(g["chg0"])]
    neg = sorted([g for g in dvals if g["chg0"] < 0], key=lambda g: g["chg0"])[:3]
    pos = sorted([g for g in dvals if g["chg0"] > 0], key=lambda g: -g["chg0"])[:2]
    wall_sum = (f'{wall[0]["yr"]} 年初到最新：'
                + ("份额回落最多 " + "、".join(f'{g["name"]} {g["chg0"]:+.0%}' for g in neg) + "；"
                   if neg else "")
                + ("同期增加最多 " + "、".join(f'{g["name"]} {g["chg0"]:+.0%}' for g in pos) + "。"
                   if pos else ""))

    anchor_cards, anchor_line = _anchor_block(s)
    pct_txt = "样本不足" if pd.isna(weekly["pct"]) else f'{weekly["pct"]:.0f}'
    pct_sub = (f'近 52 周周内日均分位（样本 {weekly["sample_n"]} 周）；历史位置，不是概率'
               if pd.notna(weekly["pct"]) else "样本不足（需至少 26 周）")
    streak_txt = "短周不计" if weekly["n_valid"] < 3 else f'{weekly["streak"]} 周'
    gate_note = ""
    if s.get("split_suspect"):
        gate_note += (f'<p class="cap" style="color:#b45309">本周检测到未登记折算：'
                      f'{s.get("split_suspect_detail") or s["split_suspect"]}。'
                      f'相关流量在桥接区间整段停出，补 SPLIT_EVENTS 后重跑。</p>')
    if s.get("data_missing"):
        gate_note += (f'<p class="warn">本周最后交易日门禁未通过（覆盖 {s["coverage"]}/18），'
                      f'周度指标按本周有效日计算，标“有效 {s["n_valid"]}/{s["n_expected"]} 日”。</p>')
    if s.get("basis_conflict"):
        gate_note += (f'<p class="cap" style="color:#b45309">口径分歧：本周有 '
                      f'{s["basis_conflict"]} 日金额方向与份额方向相反（|金额| ≥ 1 亿）。</p>')

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>大资金承接观察 · 周报 · {s['week_end'].date()}</title>
<script src="assets/echarts.min.js"></script>
<style>
:root{{--bg:#f4f6f9;--card:#fff;--text:#141a21;--text-2:#5a6572;--text-3:#8b95a3;
--line:#e4e8ee;--up:#d81e06;--down:#0a9b52;--accent:#1f6feb;--accent-soft:#e8f0fe;--radius:14px}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0f1216;--card:#171b21;--text:#eef1f5;
--text-2:#a8b3c0;--text-3:#7b8695;--line:#262c35;--up:#ff5a4d;--down:#31c07a;--accent-soft:#152741}}}}
*,*::before,*::after{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);
font:15px/1.75 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}}
.wrap{{max-width:800px;margin:0 auto;padding:16px 14px 48px}}
h2.sec{{font-size:19px;margin:28px 0 2px}}
h2.sec .tag{{font-size:11px;font-weight:normal;vertical-align:3px;margin-left:8px;padding:2px 9px;
border-radius:99px;background:var(--accent-soft);color:var(--accent)}}
.sub{{font-size:12px;color:var(--text-3);margin:0 0 10px}}
.lead{{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);
border-radius:12px;padding:14px 16px;margin:8px 0 4px;font-size:15.5px}}
.lead .chg{{display:block;margin-top:8px;font-size:13px;color:var(--text-2)}}
.up{{color:var(--up)}} .down{{color:var(--down)}}
.num{{font-variant-numeric:tabular-nums;white-space:nowrap}}
.dim{{color:var(--text-3)}} .sm{{font-size:11.5px}}
.chart{{width:100%;height:320px;background:var(--card);border:1px solid var(--line);
border-radius:var(--radius);margin-top:10px}}
.chart.g{{height:190px;background:transparent;border:none}}
.kpi{{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-top:12px}}
@media (max-width:640px){{.kpi{{grid-template-columns:repeat(2,1fr)}}}}
.k{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 12px}}
.k .t{{font-size:11.5px;color:var(--text-3)}}
.k .v{{font-size:18px;font-weight:650;margin-top:2px}}
.k .n{{font-size:11px;color:var(--text-3);margin-top:2px;line-height:1.5}}
table{{width:100%;border-collapse:collapse;margin-top:10px;font-size:12.5px}}
th,td{{padding:7px 5px;border-bottom:1px solid var(--line);text-align:right}}
th{{font-weight:600;color:var(--text-3);font-size:11px;font-weight:normal}}
th:first-child,td.g{{text-align:left}}
tbody tr:last-child td{{border-bottom:none}}
.table-wrap{{overflow-x:auto}}
.cap{{font-size:12px;color:var(--text-3);margin:8px 0 0;line-height:1.7}}
.warn{{color:var(--up);font-size:13px;margin:8px 0 0}}
.anchor{{display:flex;flex-wrap:wrap;gap:10px 22px;background:var(--card);border:1px solid var(--line);
border-radius:var(--radius);padding:12px 14px;margin-top:10px}}
.anchor .a{{font-size:13px;color:var(--text-2)}}
.anchor .a .k{{display:block;font-size:11.5px;color:var(--text-3)}}
.anchor .a b{{font-size:16px;color:var(--up);font-variant-numeric:tabular-nums}}
.anchor .src{{flex-basis:100%;font-size:11.5px;color:var(--text-3);line-height:1.7;
border-top:1px dashed var(--line);padding-top:8px}}
.gcard{{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
padding:12px 12px 8px;margin-top:10px}}
.gcard h3{{font-size:13.5px;margin:0 0 4px}}
.gnote{{font-size:11.5px;color:var(--text-3);margin:0 0 4px;line-height:1.6}}
.gstat{{font-size:11.5px;color:var(--text-3);margin:4px 2px 2px}}
.chart.m1{{height:290px}}
.chart.m2{{height:200px;margin-top:8px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
padding:14px 16px;margin-top:14px}}
.card p{{margin:0 0 10px}} .card p:last-child{{margin-bottom:0}}
.card h3{{font-size:14px;margin:0 0 8px}}
.sub3{{font-size:15px;margin:20px 0 4px}}
@media (max-width:640px){{.hide-sm{{display:none}}}}
details{{margin-top:18px;font-size:12px;color:var(--text-3)}}
details summary{{cursor:pointer;color:var(--text-2)}}
details p{{margin:8px 0 0;line-height:1.8}}
</style>
</head>
<body>
<div class="wrap">

<h2 class="sec">大资金承接观察<span class="tag">周报 · 描述级</span></h2>
<p class="sub">数据截止 {s['week_end'].date()}（本周）｜池版本 {VERSION}｜
门禁覆盖 {s['coverage']}/18｜本周有效 {s['n_valid']}/{s['n_expected']} 日</p>
<p class="sub dim">{s['quality_text']}</p>

<div class="lead">{base.week_sentence(s).rstrip()}
<span class="chg">{_week_change_sentence(s)}</span></div>
{gate_note}

<h2 class="sec">一、26 周周度净申赎</h2>
<div id="wkbars" class="chart"></div>
<p class="cap">周度＝该周有效交易日之和，不是周五单日；分位按周内日均净额计算。
横轴日期旁的 `*` 表示本周有效日少于应有交易日，不代表资金缩量。</p>

<h2 class="sec">二、周度节奏</h2>
<div class="kpi">
  <div class="k"><div class="t">本周净额</div>
    <div class="v {amt_cls(w['flow'])}">{_amt(w['flow'])} 亿元</div>
    <div class="n">份额 {_amt(w['share'])} 亿份｜有效 {s['n_valid']}/{s['n_expected']} 日</div></div>
  <div class="k"><div class="t">周度强度</div>
    <div class="v">{pct_txt}</div><div class="n">{pct_sub}</div></div>
  <div class="k"><div class="t">周内节奏</div>
    <div class="v sm" style="font-size:14px">{weekly['rhythm']['counts']}</div>
    <div class="n">{weekly['rhythm']['half']}<br>{weekly['rhythm']['label']}</div></div>
  <div class="k"><div class="t">连续同向周</div>
    <div class="v">{streak_txt}</div>
    <div class="n">{weekly['streak_dir']}｜n&lt;3 短周不计数、不中断</div></div>
  <div class="k"><div class="t">收官日档位</div>
    <div class="v">{s['level']}</div>
    <div class="n">份额分位 {'%.0f' % s['pct250'] if pd.notna(s['pct250']) else '—'}｜
      仅代表本周最后有效日，不代表整周</div></div>
</div>

<h2 class="sec">三、近 8 周池别轮动</h2>
<div class="table-wrap"><table>
  <thead><tr><th>池别 / 8 周峰值</th>{head}<th>本周−前 4 周均值</th></tr></thead>
  <tbody>{''.join(mrows)}</tbody>
</table></div>
<p class="cap">底色按行归一化，只用于看本行内部变化；跨行比较看格内数值，不看颜色深浅。
单位亿元；第 9 列＝本周值−前 4 周均值。分组是指数归属，不是“风格”结论；红利组仅作对照。</p>

<h2 class="sec">四、上周证伪核对</h2>
<div class="card">
  <h3>上期判断是否兑现</h3>
  {verify_block}
  <h3 style="margin-top:12px">本期判断的证伪条件</h3>
  <ul>{fals}</ul>
</div>

<h2 class="sec">五、结构层：本周资金落在哪里</h2>
<div class="table-wrap"><table>
  <thead><tr><th>分组</th><th>本周净额</th><th>品种净流入合计</th><th>品种净流出合计</th>
  <th>近 20 日净额</th><th>组内最大单只</th><th class="hide-sm">对应图卡</th></tr></thead>
  <tbody>{''.join(st_rows)}</tbody>
</table></div>
<p class="cap">“品种净流入/流出”＝组内各只本周净额按正负分列求和，不是逐日现金流。</p>

<h3 class="sub3">CORE4 四只分解</h3>
<div class="table-wrap"><table>
  <thead><tr><th>代码</th><th>简称</th><th>本周（亿元）</th><th>近 20 日（亿元）</th>
  <th>占 CORE4 同向合计</th></tr></thead>
  <tbody>{core_rows}</tbody>
</table></div>

<h2 class="sec">六、市场回应</h2>
<table>
  <thead><tr><th>指标</th><th>本周</th><th>上周</th><th>变化</th></tr></thead>
  <tbody>{''.join(f'<tr><td class="g">{k}</td>{v}</tr>' for k, v in br_rows)}</tbody>
</table>
<p class="cap">{base.sync_sentence(s).replace("近 5 日", "本周").replace("前 5 日", "上周")}</p>

<details id="det-long">
<summary>长周期主图与披露锚点（点开）</summary>
<div class="anchor">{anchor_cards}<div class="src">{anchor_line}</div></div>
<div id="main" class="chart m1"></div>
<div id="ctl" class="chart m2"></div>
</details>

<details id="det-wall">
<summary>8 卡图墙：各组指数与份额（点开）</summary>
{wall_cards}
<p class="cap">{wall_sum}</p>
</details>

<h2 class="sec">七、参照与边界</h2>
<div class="card">
  <p>{s['yr_label']}份额低点 {s['y26_low_day'].date()}（{s['y26_low']:,.0f} 亿份），
  高点 {s['y26_peak_day'].date()}（{s['y26_peak']:,.0f} 亿份），峰谷落差
  {abs(s['y26_dd'])*100:.1f}%；当前 {s['c4_now']:,.0f} 亿份。
  <b>这是历史参照，不构成“回补完成 / 反转开始”的分界。</b></p>
  <p>当前连续段（{s['seg_base'].date()} 为基数）：CORE4 {s['seg_c4']:+,.0f} 亿份，
  CORE13 {s['seg_c13']:+,.0f} 亿份，同期沪深300 累计 {pct(s['seg_hs'])}。</p>
</div>

<details>
<summary>口径与失效条件（点开）</summary>
<p><b>金额</b>：份额变化 × 前一日净值，是估算，不是实际成交额。<br>
<b>周度净额</b>：本周有效交易日之和；分位按周内日均净额，短周不占体量便宜。<br>
<b>周度中性带</b>：每日 1 亿元 × 有效日数；n&lt;3 的短周不参与分位与连续周计数。<br>
<b>集中度矩阵</b>：按行归一化，只用于看行内变化；不代表跨池强弱。<br>
<b>锚点</b>：{anchor_line}<br>
<b>减持下界</b>：{_floor_line(s)}<br>
<b>失效条件</b>：份额净申赎 ≠ 汇金实际买卖；池外宽基、行业与跨境品种未覆盖；
“未识别”≠“确认为零”；周度分位只是历史位置，不是概率或前瞻信号。</p>
</details>

</div>
<script>
var M = {json.dumps(charts["main"], ensure_ascii=False)};
var W = {json.dumps(charts["wall"], ensure_ascii=False)};
var RB = {json.dumps(charts["weekly"], ensure_ascii=False)};
var AREAS = [["2025-04-07","2025-04-11"]];
var dark = window.matchMedia('(prefers-color-scheme: dark)').matches;
var txt = dark ? '#a8b3c0' : '#5a6572';
var txt3 = dark ? '#7b8695' : '#8b95a3';
var ln = dark ? '#262c35' : '#e4e8ee';
var bg = dark ? '#1d222a' : '#fff';
var fg = dark ? '#eef1f5' : '#141a21';
var csiC = dark ? '#7ea6f0' : '#1a56db';
var c13C = dark ? '#f0b45a' : '#d97706';
var hlC = dark ? '#ff6b6b' : '#dc2626';
var up = dark ? '#ff5a4d' : '#d81e06';
var down = dark ? '#31c07a' : '#0a9b52';
var areaC = dark ? 'rgba(239,68,68,0.14)' : 'rgba(239,68,68,0.08)';

function areas(showLabel) {{
  return AREAS.map(function (a) {{
    var o = {{xAxis: a[0], itemStyle: {{color: areaC}}}};
    return [o, {{xAxis: a[1]}}];
  }});
}}
function xAxisCommon(fs) {{
  return {{type: 'category', data: M.d, boundaryGap: false,
    axisLabel: {{color: txt3, fontSize: fs, showMinLabel: true, showMaxLabel: true,
      formatter: function (v) {{ return v.slice(0, 7); }}}},
    axisLine: {{lineStyle: {{color: ln}}}}, axisTick: {{show: false}}}};
}}

/* 26 周周度柱 */
var cW = echarts.init(document.getElementById('wkbars'));
cW.setOption({{
  animation: false, backgroundColor: 'transparent',
  legend: {{top: 0, left: 'center', textStyle: {{color: txt, fontSize: 11}}, itemWidth: 16,
    data: ['周度净申赎', '沪深300（右轴）']}},
  grid: {{left: 54, right: 56, top: 34, bottom: 34}},
  tooltip: {{trigger: 'axis', axisPointer: {{type: 'cross'}},
    backgroundColor: bg, borderColor: ln, textStyle: {{color: fg, fontSize: 12}},
    formatter: function (ps) {{
      var i = ps[0].dataIndex;
      var f = RB.flow[i] == null ? '—' : (RB.flow[i] > 0 ? '+' : '') + RB.flow[i] + ' 亿元';
      var s = RB.share[i] == null ? '—' : (RB.share[i] > 0 ? '+' : '') + RB.share[i] + ' 亿份';
      var h = RB.hs[i] == null ? '—' : RB.hs[i];
      return RB.d[i] + ' 周<br/>周度净额：' + f + '<br/>份额：' + s +
        '<br/>日均：' + (RB.daily_avg[i] == null ? '—' : RB.daily_avg[i] + ' 亿元') +
        '<br/>有效：' + RB.n[i] + '/' + RB.n_expected[i] + ' 日' +
        '<br/>沪深300：' + h;
    }}}},
  xAxis: {{type: 'category', data: RB.label, boundaryGap: true,
    axisLabel: {{color: txt3, fontSize: 9,
      formatter: function (v, i) {{ return v + (RB.incomplete[i] ? '*' : ''); }}}},
    axisLine: {{lineStyle: {{color: ln}}}}, axisTick: {{show: false}}}},
  yAxis: [
    {{type: 'value', scale: true, axisLabel: {{color: txt3, fontSize: 10}},
      splitLine: {{lineStyle: {{color: ln}}}}}},
    {{type: 'value', scale: true, axisLabel: {{color: csiC, fontSize: 10}},
      splitLine: {{show: false}}}}
  ],
  series: [
    {{name: '周度净申赎', type: 'bar', data: RB.flow, barMaxWidth: 18,
      itemStyle: {{color: function (p) {{ return p.value >= 0 ? up : down; }}}},
      markLine: {{silent: true, symbol: 'none', lineStyle: {{color: ln}},
        data: [{{yAxis: 0}}]}}}},
    {{name: '沪深300（右轴）', type: 'line', yAxisIndex: 1, data: RB.hs, showSymbol: false,
      lineStyle: {{width: 1.4, color: csiC}}, itemStyle: {{color: csiC}}}}
  ]
}});

/* c1/c2 长周期 */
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

/* 8 卡墙 */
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
    areaStyle: {{color: dark ? 'rgba(217,119,6,0.12)' : 'rgba(217,119,6,0.07)'}}}});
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
  cW.resize(); c1.resize(); c2.resize();
  gcharts.forEach(function (c) {{ c.resize(); }});
}});

function bindDetailsResize(id, fns) {{
  var el = document.getElementById(id);
  if (!el) return;
  el.addEventListener('toggle', function () {{
    if (!el.open) return;
    setTimeout(function () {{ fns.forEach(function (f) {{ f(); }}); }}, 30);
  }});
}}
bindDetailsResize('det-long', [function () {{ c1.resize(); c2.resize(); }}]);
bindDetailsResize('det-wall', [function () {{
  gcharts.forEach(function (c) {{ c.resize(); }});
}}]);
</script>
</body>
</html>
"""
    return html


def render(as_of=None, write_state=True, inline_assets=False, kind="周报",
           verify_rows=None, replay=False, health_summary=None, week_days=None,
           out_dir=None) -> tuple:
    df, c4, c13, hs, sh, closes = load_data()
    week_end = pd.Timestamp(as_of).normalize() if as_of is not None else df.index[-1]
    df, c4, c13, hs = df.loc[:week_end], c4.loc[:week_end], c13.loc[:week_end], hs.loc[:week_end]

    trade_dates = freshness.index_trade_dates()
    s = build_weekly_stats(df, c4, c13, hs, sh, week_end, trade_dates,
                           replay=replay, health_summary=health_summary)
    charts = build_weekly_charts(s, sh, closes)
    html = build_weekly_html(s, charts, verify_rows=verify_rows)

    target = out_dir or OUT_DIR
    target.mkdir(parents=True, exist_ok=True)
    if inline_assets:
        html = _inline_echarts(html)
    else:
        _ensure_assets(target)
    out = target / f"大资金承接观察-周报-{s['week_end'].strftime('%Y%m%d')}.html"
    out.write_text(html, encoding="utf-8")
    latest = target / "weekly"
    latest.mkdir(parents=True, exist_ok=True)
    (latest / "latest.html").write_text(html, encoding="utf-8")
    return out, s
