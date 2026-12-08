#!/usr/bin/env python3
"""大资金承接观察 · 信号层：份额面板 → S1~S6 → 日频台账（纯计算）。

输出三套池（CORE4/CORE13/POOL18）的：
  S1 净申赎：亿份 + 折算金额（前一日净值）双列
  S2 双向档位：相对量（S1/前一日池内总份额）落 trailing-250 日分位
     ——阈值只用当日之前数据（无前视），样本 <120 日不出档位
  S3 资金×市场四象限：净申购×跌=逆势申购（描述）；CORE4 与 CORE13 各自配沪深300
     （quad_CORE4 / quad，不跨池）；POOL18 不出四象限字段（2026-11-05 更正：原
     docstring 写"POOL18 配中证全指"，但代码从未实现，中证全指只用于页面主图）
  S4 连续性：连续净申购/净赎回天数
  S5 结构：金额口径前二大占同向合计比例（限 CORE13 内）；观察池内异动提示
  S6 有效异动：同方向 ≥2 只且连续 2 日命中才算有效（alerts_valid）
门禁（GATE 配置）：CORE4 4/4、POOL18 命中 ≥16、沪深双边；缺哪只标哪只，
  含缺失成员的池当日禁出流量（防 NaN 被 sum 当成 0 流量）。
  双向档位（2026-11-04 修）：申购看右尾分位，赎回看左尾（100-pct250）。

拆分还原：两只均已核实公告比例（510310 合并 0.49977589；159922 拆分 2.5，
嘉实公告 2024-11-29）。净值与份额的单位切换日不同（159922 净值 11-29、
份额 12-02），分别按 nav_adjust_date / share_jump_date 处理。

用法：
  python -m money.signals                    # 全历史计算 + 最新日报告块
  python -m money.signals --date 2026-12-03
  python -m money.signals --selftest         # 拆分还原/门禁等 7 项自检
输出：output/big_money_daily.csv（派生台账，可重建）
"""
import argparse
import glob
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from config import Config
from config.pools import POOLS, SPLIT_EVENTS, GATE, VERSION
from money.conversions import detect_conversions, load_benchmarks, validate_split_events

_CFG = Config.instance()
SHARE_DIR = _CFG.share_dir
NAV_DIR = _CFG.nav_dir
IDX_DIR = _CFG.index_daily_dir
LEDGER_CSV = _CFG.ledger_csv
MAIN_INDEX = str(_CFG.get("report.main_index", "000300.SH"))

ROLL = 250          # 滚动分位窗口
MIN_HIST = 120      # 样本 <120 日不出档位
NEUTRAL_BAND = float(_CFG.get("report.neutral_band_yi", 1.0))  # 金额方向中性带（亿元）


def read_panel_with_counts(directory: Path, codes: list) -> tuple[pd.DataFrame, pd.Series]:
    """按日文件构建面板，同时返回每日源侧行数（E1：只读一次）。"""
    per: dict = {}
    counts: dict = {}
    for fp in sorted(glob.glob(str(directory / "*/*/*.parquet"))):
        day = Path(fp).stem
        raw = pd.read_parquet(fp)
        counts[day] = len(raw)
        df = raw[raw["ts_code"].isin(codes)]
        valcol = "fd_share" if "fd_share" in df.columns else "unit_nav"
        for _, r in df.iterrows():
            v = r[valcol]
            if pd.notna(v):
                per.setdefault(r["ts_code"], {})[day] = float(v)
    panel = pd.DataFrame(per)
    panel.index = pd.to_datetime(panel.index)
    return panel.sort_index(), pd.Series(counts)


def read_panel(directory: Path, codes: list) -> pd.DataFrame:
    """按日文件构建 代码×日期 面板（兼容旧调用）。"""
    return read_panel_with_counts(directory, codes)[0]


def apply_split_restore(panel: pd.DataFrame) -> pd.DataFrame:
    """份额还原：事件日前 ×factor_fd_share（已核实项）；未核实项置 NaN 排除。"""
    out = panel.copy()
    for ev in SPLIT_EVENTS:
        code, cut = ev["code"], pd.Timestamp(ev["share_jump_date"])
        if code not in out.columns:
            continue
        if ev.get("factor_fd_share") is not None:
            out.loc[out.index < cut, code] *= ev["factor_fd_share"]
        else:
            out.loc[out.index < cut, code] = np.nan
    return out


def apply_gate(dsh: pd.Series) -> tuple:
    """v2.1 门禁（GATE 配置驱动）：CORE4 4/4、POOL18 命中 ≥16、沪深双边。

    返回 (gate_ok, missing)。missing 为当日缺失的 POOL18 代码——
    「缺哪只标哪只」，且缺失成员所在池当日禁出流量（见 build 主循环）。
    纯函数，selftest 可直接合成用例。
    """
    hits = {c for c in POOLS["POOL18"] if c in dsh.index and pd.notna(dsh[c])}
    missing = [c for c in POOLS["POOL18"] if c not in hits]
    core4_hit = sum(c in hits for c in POOLS["CORE4"])
    has_sh = any(c.endswith(".SH") for c in hits)
    has_sz = any(c.endswith(".SZ") for c in hits)
    ok = (core4_hit >= GATE["core4_required"]
          and len(hits) >= GATE["pool18_min_hit"])
    if GATE.get("require_both_markets"):
        ok = ok and has_sh and has_sz
    return ok, missing


def pool_complete(missing: list, members: list) -> bool:
    """该池成员当日是否全部在场（缺一只即禁出该池流量，防 NaN 被当 0）。"""
    return not any(c in set(missing) for c in members)


def amount_run_series(amounts: pd.Series, band: float) -> pd.DataFrame:
    """按金额方向计算连续段（C0.3）。

    规则：
      - |amount| < band → 中性；
      - 中性日不开启连续段，也不打断已有的 1 个中性日；
      - 连续第 2 个中性日 → 视为中断，计数清零；
      - 反向日 → 开始新段；
      - 缺失（NaN）→ 清零，连续性不跨缺失日。

    返回列：dir_amt_CORE4（当日 +1/0/-1）、run_dir_amt（当前段方向）、
    run_up_amt / run_dn_amt（有效方向天数）、run_len_amt（跨的交易日数，含 1 个中性日）、
    neutral_days（段内中性日数）。
    """
    days, dirs, ups, dns, lens, neuts = [], [], [], [], [], []
    cur = 0
    up = dn = ln = nt = streak = 0
    for v in amounts:
        if pd.isna(v):
            cur = up = dn = ln = nt = streak = 0
            d = 0
        else:
            d = 1 if v >= band else (-1 if v <= -band else 0)
            if d == 0:
                if cur == 0:
                    up = dn = ln = nt = streak = 0
                else:
                    streak += 1
                    if streak >= 2:
                        cur = up = dn = ln = nt = streak = 0
                    else:
                        nt += 1
                        ln += 1
            elif d == cur:
                streak = 0
                if d > 0:
                    up += 1
                else:
                    dn += 1
                ln += 1
            else:
                cur, streak = d, 0
                up = 1 if d > 0 else 0
                dn = 1 if d < 0 else 0
                ln, nt = 1, 0
        days.append(d)
        dirs.append(cur)
        ups.append(up)
        dns.append(dn)
        lens.append(ln)
        neuts.append(nt)
    return pd.DataFrame(
        {"dir_amt_CORE4": days, "run_dir_amt": dirs,
         "run_up_amt": ups, "run_dn_amt": dns,
         "run_len_amt": lens, "neutral_days": neuts},
        index=amounts.index,
    )


def build() -> pd.DataFrame:
    """构建全历史日度信号表。门禁走 GATE（见 apply_gate），n_rows 仅留诊断。"""
    codes = POOLS["POOL18"]
    issues = validate_split_events(SPLIT_EVENTS, set(codes))
    if issues:
        raise ValueError("SPLIT_EVENTS 配置错误：" + "；".join(issues))
    raw_sh, n_rows = read_panel_with_counts(SHARE_DIR, codes)
    raw_sh = raw_sh / 1e4  # 亿份，未还原
    sh = apply_split_restore(raw_sh)
    n_rows.index = pd.to_datetime(n_rows.index)
    sh = sh.reindex(sh.index.union(n_rows.index)).sort_index()  # 含池内命中为0的残缺日

    raw_nv = read_panel(NAV_DIR, codes)
    nv = raw_nv.copy()
    # 净值口径还原：事件净值切换日前 ÷factor（保持 份额×净值 恒等）。
    # 注意用 nav_adjust_date（净值单位切换日），不是 share_jump_date——
    # 159922 两者差 3 个自然日（11-29 vs 12-02，隔周末）。
    for ev in SPLIT_EVENTS:
        code = ev["code"]
        f = ev.get("factor_fd_share")
        if code in nv.columns and f is not None:
            cut = pd.Timestamp(ev.get("nav_adjust_date") or ev["share_jump_date"])
            nv.loc[nv.index < cut, code] /= f

    # 对齐到份额日历；前一日净值 = 昨日最近可得净值
    nv_al = nv.reindex(sh.index).ffill()
    nav_prev = nv_al.shift(1)

    idx300 = pd.read_parquet(IDX_DIR / f"{MAIN_INDEX}.parquet")
    c300 = pd.Series(idx300["close"].values,
                     index=pd.to_datetime(idx300["trade_date"].astype(str)))

    # 未登记折算：只停 [bridge_start, bridge_end] 整段；已登记事件交给 apply_split_restore。
    _bench = load_benchmarks(codes, IDX_DIR)
    _split = [x for x in detect_conversions(raw_sh, raw_nv, _bench) if not x.registered]
    split_by_day: dict = {}
    for cand in _split:
        for d in sh.index[(sh.index >= cand.bridge_start) & (sh.index <= cand.bridge_end)]:
            split_by_day.setdefault(d, set()).add(cand.code)

    recs = []
    runs = {"CORE4": [0, 0], "CORE13": [0, 0]}   # 逐池连续计数 [净申购日, 净赎回日]
    for i, day in enumerate(sh.index):
        dsh = sh.loc[day] - (sh.iloc[i - 1] if i > 0 else np.nan)
        suspects = sorted(split_by_day.get(day, set()))
        for sc in suspects:
            if sc in dsh.index:
                dsh[sc] = np.nan
        gate_ok, missing = apply_gate(dsh) if i > 0 else (False, list(POOLS["POOL18"]))
        damt = dsh * nav_prev.loc[day]
        cov = int(dsh.notna().sum())
        rec = {"date": day, "gate_ok": gate_ok, "coverage": cov,
               "n_rows": int(n_rows.get(day, 0)), "missing": missing,
               "split_suspect": "|".join(suspects)}
        if not gate_ok or i == 0:
            rec.update({k: np.nan for k in
                        ["s1_share", "s1_amt", "rel", "pct250", "pct_full",
                         "s1_share_CORE4", "s1_amt_CORE4", "rel_CORE4",
                         "s1_share_CORE13", "s1_amt_CORE13", "rel_CORE13",
                         "s1_share_POOL18", "s1_amt_POOL18", "rel_POOL18",
                         "pct250_CORE4", "pct_full_CORE4",
                         "pct250_CORE13", "pct_full_CORE13"]})
            rec["level"] = "数据不可用"
            for pname in ("CORE4", "CORE13"):
                rec[f"level_{pname}"] = "数据不可用"
                rec[f"run_up_{pname}"] = rec[f"run_dn_{pname}"] = np.nan
                runs[pname] = [0, 0]
            for c in POOLS["POOL18"]:
                rec[f"amt_{c}"] = np.nan
            rec["_damt"] = {}
            recs.append(rec)
            continue

        # 池流量：仅当该池成员当日全部在场才出数（sum 默认跳 NaN 会把缺数据读成 0 流量）
        for pname, members in POOLS.items():
            if not pool_complete(missing, members):
                rec[f"s1_share_{pname}"] = np.nan
                rec[f"s1_amt_{pname}"] = np.nan
                rec[f"rel_{pname}"] = np.nan
                continue
            mem = [c for c in members if c in dsh.index]
            s1 = dsh[mem].sum()
            a1 = damt[mem].sum()
            tot_prev = sh.iloc[i - 1][mem].sum()
            rel = s1 / tot_prev if tot_prev > 0 else np.nan
            rec[f"s1_share_{pname}"] = s1
            rec[f"s1_amt_{pname}"] = a1
            rec[f"rel_{pname}"] = rel

        # 逐只金额（结构层用：分组流入/流出要分别合计，不能只看净额，否则正负抵消掩盖分化）
        for c in POOLS["POOL18"]:
            rec[f"amt_{c}"] = damt.get(c, np.nan)

        # 档位与连续性：**每个池各自算一套**（2026-11-04 codex 审核修）
        # ⚠️ 混池事故：此前档位/连续性只按 CORE13 算，而页面主图与柱图用 CORE4 金额。
        #    历史上 19 个有效日里两者方向相反（例：2026-07-02 CORE4 −35.4 亿元、
        #    档位却是"强净申购"），主图看着在流出、文字说在买，直接破坏可读性。
        #    修复：任何池引用档位/连续性时必须用**同池**字段；legacy 列保留 CORE13 口径。
        # ⚠️ 双向档位（2026-11-04 早间修）：此前用 abs(pct250)，对流出日 pct250 是
        #    左尾（≈0），abs 后恒为小值 → 大流出永远显示"常规"（2026-01-28 单日
        #    -275 亿份被标"常规"即此 bug）。修复：按符号分支——申购看右尾
        #    （pct250），赎回看左尾（100-pct250）。
        for pname in ("CORE4", "CORE13"):
            rel_p = rec.get(f"rel_{pname}")
            hist_p = pd.Series([r.get(f"rel_{pname}") for r in recs]).dropna()
            if len(hist_p) >= MIN_HIST and pd.notna(rel_p):
                # rec.get() 的静态类型是 Any|None；上面已用 pd.notna 保证有值，
                # 显式转 float 既过类型检查，也避免后续 `> 0` 比较拿到 None（2026-11-05 修）
                rel_v = float(rel_p)  # type: ignore[arg-type]
                p250 = float((hist_p.tail(ROLL) < rel_v).mean()) * 100
                pfull = float((hist_p < rel_v).mean()) * 100
                a = p250 if rel_v > 0 else 100.0 - p250
                lv = ("极端" if a >= 98 else "强" if a >= 90
                      else "关注" if a >= 75 else "常规")
                dirn = "净申购" if rel_v > 0 else "净赎回"
                rec[f"level_{pname}"] = f"{lv}{dirn}" if lv != "常规" else "常规"
                rec[f"pct250_{pname}"] = round(p250, 1)
                rec[f"pct_full_{pname}"] = round(pfull, 1)
            else:
                rec[f"level_{pname}"] = "样本不足"
                rec[f"pct250_{pname}"] = rec[f"pct_full_{pname}"] = np.nan
            # 连续性（同池方向）：逐池独立计数
            if pd.notna(rel_p):
                rel_run = float(rel_p)  # type: ignore[arg-type]  # pd.notna 已保证有值
                runs[pname][0] = runs[pname][0] + 1 if rel_run > 0 else 0
                runs[pname][1] = runs[pname][1] + 1 if rel_run < 0 else 0
            else:
                runs[pname] = [0, 0]       # 该池缺只/停出，连续性中断
            rec[f"run_up_{pname}"], rec[f"run_dn_{pname}"] = runs[pname]
        rec["level"] = rec["level_CORE13"]
        rec["pct250"], rec["pct_full"] = rec["pct250_CORE13"], rec["pct_full_CORE13"]
        # legacy S1 三列：同步为 CORE13 口径（2026-12-08 修）。
        # 此前只在门禁失败分支初始化，门禁通过时从未赋值，导致台账三列 100% 为空。
        rec["s1_share"], rec["s1_amt"], rec["rel"] = (
            rec["s1_share_CORE13"], rec["s1_amt_CORE13"], rec["rel_CORE13"])

        # legacy 连续性列：沿用 CORE13（下游 report_block 口径）
        rec["run_up"], rec["run_dn"] = runs["CORE13"]

        # S3 四象限（逐池 × 沪深300；同样不能跨池混用）
        r3 = (c300 / c300.shift(1)).reindex([day]).iloc[0]  # 今收/昨收
        if pd.notna(r3):
            mkt = "涨" if r3 > 1 else "跌"
            for pname, key in (("CORE4", "quad_CORE4"), ("CORE13", "quad")):
                rel_p = rec.get(f"rel_{pname}")
                if pd.notna(rel_p):
                    flow = "申购" if float(rel_p) > 0 else "赎回"  # type: ignore[arg-type]
                    rec[key] = f"{flow}×{mkt}" + (
                        "（逆势）" if (flow == "申购" and mkt == "跌") or (flow == "赎回" and mkt == "涨") else "")

        # S5 结构（金额口径，CORE13 内排序）+ 观察池内异动提示
        # ⚠️ top2 限定 CORE13（2026-11-04 修）：此前在 POOL18 全域取前二大，
        #    588000（无汇金披露，对照用）会混进"核心结构"（11-03 实测占同向 31%）。
        #    观察池异动另见下方 alerts 字段。
        same_sign = pd.Series(dtype=float)
        if pd.notna(rec["s1_amt_CORE13"]) and rec["s1_amt_CORE13"] != 0:
            c13_amt = damt[[c for c in POOLS["CORE13"] if c in damt.index]]
            same_sign = c13_amt[np.sign(c13_amt) == np.sign(rec["s1_amt_CORE13"])]
        if len(same_sign) >= 2 and abs(rec["s1_amt_CORE13"]) > 0:
            top2 = same_sign.abs().nlargest(2).sum()
            rec["top2_ratio"] = round(float(top2 / same_sign.abs().sum()), 3)
            rec["top2"] = "|".join(same_sign.abs().nlargest(2).index.tolist())
        else:
            rec["top2_ratio"], rec["top2"] = np.nan, ""

        rec["_damt"] = damt.round(4).to_dict()
        recs.append(rec)

    df = pd.DataFrame(recs).set_index("date")
    # 金额口径连续段（C0.3）：legacy run_up/run_dn 仍为份额口径，页面展示改用 *_amt。
    df = df.join(amount_run_series(df["s1_amt_CORE4"], NEUTRAL_BAND))

    # 异动：逐只 trailing-250 日金额流量的 95 分位（无前视）
    # ⚠️ 缺失保持 NaN（2026-11-04 修）：此前 fillna(0.0) 把门禁失败日（_damt 为空）
    #    和净值缺失的 damt 都当 0 混进分位母体，压低 95 分位阈值、放大假阳性。
    #    quantile 默认 skipna，NaN 不进母体；当日 NaN/0 不告警（缺数据≠零流量）。
    damt_panel = pd.DataFrame([r["_damt"] for r in recs], index=df.index)
    alerts = []
    for j, day in enumerate(damt_panel.index):
        if j < ROLL:
            alerts.append("")
            continue
        hist = damt_panel.iloc[j - ROLL:j]
        day_alerts = []
        for c in POOLS["POOL18"]:
            v = damt_panel.at[day, c]
            if pd.isna(v) or v == 0:
                continue
            thr = hist[c].abs().quantile(0.95)
            if pd.notna(thr) and thr > 0 and abs(v) >= thr:
                day_alerts.append(f"{c}{'+' if v > 0 else '-'}")
        alerts.append(",".join(day_alerts))
    # 有效异动（v2.1 P1）：当日同方向命中 ≥2 只 且 昨日同方向也 ≥2 只才算有效，
    # 过滤单只单日的噪音（如某 ETF 一次性大额申赎）。
    def _signs(s: str) -> list:
        return [("+" if t.endswith("+") else "-") for t in s.split(",") if t]

    df["alerts"] = alerts
    valid = []
    prev: list = []
    for s in alerts:
        cur = _signs(s)
        ok = any(cur.count(g) >= 2 and prev.count(g) >= 2 for g in ("+", "-"))
        valid.append(ok)
        prev = cur
    df["alerts_valid"] = valid
    return df


def report_block(df: pd.DataFrame, day) -> str:
    r = df.loc[day]
    L = []
    # 数据截止取 min(查询日, 面板最新日)：查历史日时不应显示未来的截止日
    cut = min(pd.Timestamp(day), df.index[-1])
    L.append(f"大资金承接观察（描述级，非信号）—— {day.date()}"
             f"（数据截止 {cut.date()}）")
    if not r["gate_ok"]:
        miss = r.get("missing") or []
        L.append(f"数据不可用：GATE 未过"
                 f"（观察池覆盖 {r['coverage']}/18，缺失：{','.join(miss) or '—'}），跳过")
        return "\n".join(L)
    # 档位分池并列（2026-11-04 codex 审核后改）：只给 CORE13 一个档位、下面却先列
    # 核心四只的数字，读者会把 CORE13 的档位挂到 CORE4 上（两者方向相反的交易日有 19 天）
    L.append(f"池版本 {VERSION}｜观察池覆盖 {r['coverage']}/18")
    L.append(f"档位（CORE4 口径）{r['level_CORE4']}（250日分位 {r['pct250_CORE4']}）｜"
             f"（CORE13 口径）{r['level_CORE13']}（250日分位 {r['pct250_CORE13']}）")
    if r.get("missing"):
        L.append(f"⚠️ 当日缺失 {len(r['missing'])} 只：{','.join(r['missing'])}"
                 f"（含缺失成员的池不出流量）")
    L.append(f"核心四只沪深300：{r['s1_share_CORE4']:+.1f} 亿份｜"
             f"折算金额 {r['s1_amt_CORE4']:+,.0f} 亿元（前一日净值）")
    L.append(f"扩展池 CORE13：{r['s1_share_CORE13']:+.1f} 亿份｜"
             f"折算金额 {r['s1_amt_CORE13']:+,.0f} 亿元")
    L.append(f"观察池 POOL18：{r['s1_share_POOL18']:+.1f} 亿份")
    L.append(f"连续性（CORE4）：连续净申购 {int(r['run_up_CORE4'])} 日 / 连续净赎回 {int(r['run_dn_CORE4'])} 日｜"
             f"（CORE13）：{int(r['run_up_CORE13'])} / {int(r['run_dn_CORE13'])} 日")
    L.append(f"资金×市场（CORE4）：{r.get('quad_CORE4', '—')}｜（CORE13）：{r.get('quad', '—')}")
    if pd.notna(r.get("top2_ratio")):
        L.append(f"结构（CORE13 内）：前二大 {r['top2']} 占同向 {r['top2_ratio']*100:.0f}%")
    va = "，连续两日有效" if r.get("alerts_valid") else ""
    L.append(f"观察池内异动提示：{r['alerts'] or '无'}{va}")
    L.append("失效：份额净申赎≠汇金实际买入；观察池外未覆盖；份额≠金额；"
             "拆分还原用公告比例（159922 为 1:2.5，嘉实公告 2024-11-29）")
    return "\n".join(L)


def selftest(df: pd.DataFrame):
    ok = []
    # 1) 510310 2024-09-20 还原后应为真实净申购 ≈ +14.4 亿份（未还原则是 -59.5 假赎回）
    d = pd.Timestamp("2024-09-20")
    raw = read_panel(SHARE_DIR, ["510310.SH"]) / 1e4
    raw_flow = (raw.loc[d].iloc[0] - raw.loc[pd.Timestamp('2024-09-19')].iloc[0])
    # 还原检查：读回面板
    codes = POOLS["POOL18"]
    sh = apply_split_restore(read_panel(SHARE_DIR, codes) / 1e4)
    adj_flow = sh.at[d, "510310.SH"] - sh.at[pd.Timestamp('2024-09-19'), "510310.SH"]
    ok.append(("510310还原", abs(adj_flow - 14.41) < 0.5,
               f"还原后 {adj_flow:+.2f} 亿份（未还原 {raw_flow:+.2f}）"))
    # 2) 159922 拆分桥接：apply_split_restore 已按公告比例 2.5 还原，
    #    直接做差，12-02 流量应仅为登记残差 ≈ +0.16 亿份
    codes = POOLS["POOL18"]
    sh = apply_split_restore(read_panel(SHARE_DIR, codes) / 1e4)
    d122 = sh.at[pd.Timestamp("2024-12-02"), "159922.SZ"] - \
        sh.at[pd.Timestamp("2024-11-29"), "159922.SZ"]
    ok.append(("159922桥接残差",
               abs(d122 - 0.1602) < 0.02,
               f"12-02 还原后流量 {d122:+.4f} 亿份（预期 +0.16，登记口径差）"))
    # 3) 门禁纯函数合成用例（不依赖真实数据的临时事故）
    full = pd.Series({c: 1.0 for c in POOLS["POOL18"]})
    no_core4 = full.copy()
    no_core4["510300.SH"] = np.nan                                  # 缺 1 只核心
    only_15 = full.copy()
    for c in POOLS["POOL18"][:3]:
        only_15[c] = np.nan                                         # 只剩 15 只
    sh_only = pd.Series({c: 1.0 for c in POOLS["POOL18"] if c.endswith(".SH")})
    g1, _ = apply_gate(full)
    g2, m2 = apply_gate(no_core4)
    g3, _ = apply_gate(only_15)
    g4, _ = apply_gate(sh_only)
    ok.append(("门禁合成用例", g1 and (not g2) and (not g3) and (not g4)
               and m2 == ["510300.SH"],
               f"全18:{g1} 缺核心1只:{g2}(标{m2}) 缺3只:{g3} 仅沪市:{g4}"))
    # 4) 双向档位回归（断方向与"非常规"，不硬绑具体档位——档位随 250 日
    #    窗口滚动会漂移，硬绑会假阴性）：
    #    2026-01-28 大流出 -275 亿份曾因 abs(pct250) bug 被"常规"
    for d, cond, desc in [
        (pd.Timestamp("2026-01-28"),
         lambda lv: lv != "常规" and "净赎回" in lv, "大流出须标净赎回且非常规"),
        (pd.Timestamp("2026-06-25"),
         lambda lv: lv in ("强净赎回", "极端净赎回"), "中强流出回归"),
        (pd.Timestamp("2026-11-03"),
         lambda lv: "净申购" in lv, "流入日须标净申购"),
    ]:
        lv = df.loc[d, "level"]
        ok.append((f"{d.date()}双向回归", cond(lv),
                   f"level={lv}（预期：{desc}）"))
    # 5) 同池一致性回归（2026-11-04 codex 审核后新增）：
    #    页面主图/柱图是 CORE4 金额，档位必须取 level_CORE4；若两者方向冲突，
    #    就会出现"主图在流出、文字说强申购"（2026-07-02 实例：CORE4 −35.4 亿、
    #    level_CORE13 却是强净申购）。
    def _dir(s):
        if not isinstance(s, str):
            return 0
        return 1 if "申购" in s else (-1 if "赎回" in s else 0)
    sub = df[~df["level_CORE4"].isin(["数据不可用", "样本不足"])].dropna(subset=["s1_amt_CORE4"])
    clash = int(sum(1 for _, r in sub.iterrows()
                    if _dir(r["level_CORE4"]) * np.sign(r["s1_amt_CORE4"] or 0) < 0))
    ok.append(("CORE4同池档位一致性", clash == 0,
               f"{len(sub)} 个有效日中方向冲突 {clash} 日（须为 0）"))
    for name, passed, detail in ok:
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}: {detail}")
    return all(p for _, p, _ in ok)


def write_ledger(df: pd.DataFrame) -> Path:
    """把信号表落盘为日频台账（派生数据，可重建）。"""
    out = LEDGER_CSV
    out.parent.mkdir(parents=True, exist_ok=True)
    df.drop(columns=["_damt"], errors="ignore").to_csv(out, float_format="%.4f")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="打印指定日报告块")
    ap.add_argument("--tail", type=int, default=0)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    df = build()
    out = write_ledger(df)
    print(f"池版本：{VERSION}")
    print(f"计算范围：{df.index.min().date()} ~ {df.index.max().date()}，共 {len(df)} 日")
    print(f"输出：{out}\n")

    if args.selftest:
        print("—— 自检 ——")
        passed = selftest(df)
        sys.exit(0 if passed else 1)

    if args.date:
        print(report_block(df, pd.Timestamp(args.date)))
    else:
        view = df.tail(args.tail or 8)
        cols = ["level", "s1_share_CORE4", "s1_amt_CORE4", "s1_share_CORE13",
                "run_up", "run_dn", "quad", "alerts"]
        print(view[cols].to_string())
        print("\n—— 最新日报告块 ——")
        print(report_block(df, df.index[-1]))


if __name__ == "__main__":
    main()
