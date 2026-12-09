#!/usr/bin/env python3
"""日报 / 周报共用的常量、数据读取、格式与资源工具。

这里只放“两边都必须一致”的东西：路径、池级常量、份额面板读取、
窗口统计、金额/百分比格式、ECharts 资源处理。
任何“日报或周报独有的版式、文案、图表”都不要放进来。
"""
from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from config import Config
from config.pools import POOLS
from money.signals import SHARE_DIR, apply_split_restore, read_panel

logger = logging.getLogger("money.page")

ASSETS_SRC = Path(__file__).resolve().parent / "assets"
ASSET_FILES = ("echarts.min.js",)

_CFG = Config.instance()
IDX_DIR = _CFG.index_daily_dir
MAIN_INDEX = str(_CFG.get("report.main_index", "000300.SH"))
IDX = IDX_DIR / f"{MAIN_INDEX}.parquet"
OUT_DIR = _CFG.pages_dir
STATE = _CFG.state_file
LEDGER = _CFG.evidence_ledger

# 披露数据的最早可得日（历史回放截面早于此日时，不得引用其数值）
DISCLOSURE_ASOF = pd.Timestamp("2026-04-30")   # 2025 年报法定披露截止（占比/锚点同源）
FLOOR_DISCLOSED = pd.Timestamp("2026-08-31")   # 2026 半年报法定披露截止（H1 下界的依据）

# 主图与结构层图墙的指数代码 → 本地日线文件名
IDX_CODES = {
    "中证全指": "000985.CSI",
    "沪深300": "000300.SH",
    "上证50": "000016.SH",
    "中证500": "000905.SH",
    "中证1000": "000852.SH",
    "创业板": "399006.SZ",
    "科创50": "000688.SH",
    "中证2000": "932000.CSI",
}

# 主图右侧的对照池：红利（无汇金≥20%披露，近似「其他资金」）
HONGLI = ["510880.SH", "512890.SH"]

# 结构层图墙：与《宽基分组观察图》同构（指数线 + 组内份额合计），
# 但成组改为读 POOLS，避免手抄成员漏项。idx=None 表示本地缺该指数日线。
CHART_GROUPS = [
    ("上证50", "上证50", ["510050.SH"], ""),
    ("上证180", None, ["510180.SH"], "本地缺上证180指数日线，仅画份额线"),
    ("沪深300（CORE4）", "沪深300", POOLS["CORE4"], "承接主战场，四只均为汇金系高披露品种"),
    ("中证500", "中证500", ["510500.SH", "512500.SH", "159922.SZ"], "159922 于 2024-12-02 拆分，已按公告比例 2.5 还原"),
    ("中证1000", "中证1000", ["512100.SH", "159845.SZ"], "多日 ±20% 以上单日跳变为真实大额申赎，非折算"),
    ("创业板", "创业板", ["159915.SZ", "159949.SZ"], ""),
    ("科创50", "科创50", ["588080.SH", "588000.SH"], "组内最大单只往往出自无披露的 588000"),
    ("中证2000", "中证2000", ["563300.SH"],
     "563300 为华泰柏瑞中证2000ETF，标的指数中证2000（932000.CSI）"),
]

# 汇金系披露锚点：2025 年报「单一投资者持有 20% 以上」表，汇金投资＋汇金资管合计（亿份）
# 两个锚点分别对应 2024 年末（期初）与 2025 年末（期末），口径为 CORE4 四只沪深300
# 第三项是该锚点的"最早可得日"：两个点同出自 2025 年报，年报法定披露截止 2026-04-30。
# 历史回放截面早于此日时不得展示（否则是用未来才披露的信息去解释当时）。
ANCHORS = [("2024-12-31", 1716.6, "2026-04-30"), ("2025-12-31", 2071.9, "2026-04-30")]

# 结构层分组：按指数归属划分，避免"净额"把组内流入流出互相抵消
GROUPS = [
    ("沪深300", ["510300.SH", "510310.SH", "510330.SH", "159919.SZ"]),
    ("上证50 / 上证180", ["510050.SH", "510180.SH"]),
    ("中证500 / 中证1000", ["510500.SH", "512500.SH", "159922.SZ", "512100.SH", "159845.SZ"]),
    ("创业板 / 科创50", ["159915.SZ", "159949.SZ", "588000.SH", "588080.SH"]),
    ("其他观察（身份未确认）", ["563300.SH", "510880.SH", "512890.SH"]),
]

SHORT = {  # 结构层明细用的极简名（只写指数，不编造管理人）
    "510300.SH": "沪深300", "510310.SH": "沪深300", "510330.SH": "沪深300",
    "159919.SZ": "沪深300", "510050.SH": "上证50", "510180.SH": "上证180",
    "510500.SH": "中证500", "512500.SH": "中证500", "159922.SZ": "中证500",
    "512100.SH": "中证1000", "159845.SZ": "中证1000", "159915.SZ": "创业板",
    "159949.SZ": "创业板50", "588000.SH": "科创50", "588080.SH": "科创50",
    "563300.SH": "中证2000", "510880.SH": "红利", "512890.SH": "红利低波",
}

# 结构表行 → 下方图卡的对应关系（替代"表 5 行、图 8 卡、行序不同"的长段解释）
CARD_MAP = {
    "沪深300": "沪深300（CORE4）",
    "上证50 / 上证180": "上证50、上证180",
    "中证500 / 中证1000": "中证500、中证1000",
    "创业板 / 科创50": "创业板、科创50",
    "其他观察（身份未确认）": "中证2000（红利仅表内）",
}


def hold_floor(ledger=None):
    """汇金系 7 只样本 2026 上半年减持下界：从台账读取，不在文案里硬编码数字。

    口径：份额约束法（持仓 ≤ 当日总份额）、组合净减少、2026-01-01～06-30 累计、
    以各基金定期报告披露的基金总份额（含场外）为基数；下界 ≠ 实际减持。
    台账「最低减持H1」列是「份额约束法/20%表法」（如 2134/2620），
    后者（2,620 亿份）已于 v6 判定输入不可用，只取斜杠前的份额约束法值。
    """
    ledger = Path(ledger) if ledger is not None else LEDGER
    if not ledger.exists():
        return None
    try:
        # 代码列必须按字符串读：台账里是纯数字代码 + 一行「合计(7只)」，
        # 交给 pandas 推断会把整列判成 float，合计行变成 NaN，于是本函数静默返回 None
        # （2026-12-07 实测踩到：页面因此少了一整段，而没有任何报错）。
        d = pd.read_csv(ledger, encoding="utf-8-sig", dtype={"代码": str})
        tot = d[d["代码"].astype(str).str.startswith("合计")]
        if tot.empty:
            return None
        r = tot.iloc[0]
        h0 = float(r["H0亿份(2025-12-31)"])
        h1 = float(str(r["最低减持H1(无表法/20%表法)"]).split("/")[0])
        if not (np.isfinite(h0) and np.isfinite(h1) and h0 > 0 and h1 >= 0):
            return None
        codes = [str(c).strip().replace(".0", "") for c in d["代码"].dropna().unique()
                 if str(c).strip().replace(".0", "").isdigit()
                 and not str(c).startswith("588000")]
        # 「合计(7只)」里的 N 必须与实际列出的样本数一致
        tag = str(r["代码"])
        n_tag = int(re.search(r"(\d+)\s*只", tag).group(1)) if re.search(r"(\d+)\s*只", tag) else len(codes)
        if len(codes) != n_tag:
            return None
        return {"h0": h0, "h1": h1, "codes": codes,
                "share": h1 / h0,
                "period": "2026 上半年",
                "range": "2026-01-01～06-30",
                "asof": FLOOR_DISCLOSED.strftime("%Y-%m-%d"),
                "source": str(r.get("来源", "") or "")}
    except Exception as e:  # noqa: BLE001 —— 降级，但必须留痕
        logger.warning("证据台账不可读，减持下界不展示: %s", e)
        return None


# ---------------------------------------------------------------- 数据

def load_close(code):
    """读本地指数日线收盘价（单一来源：~/quant-data/index_daily）。

    文件缺失时返回空序列而不是抛错——图墙对 idx=None 的降级（只画份额线）
    才真正成立（2026-11-05 复核指出：原实现会对缺文件直接 FileNotFoundError）。
    """
    fp = IDX_DIR / f"{code}.parquet"
    if not fp.exists():
        return pd.Series(dtype=float)
    d = pd.read_parquet(fp)
    return pd.Series(d["close"].values,
                     index=pd.to_datetime(d["trade_date"].astype(str))).sort_index()


def load_data():
    df = pd.read_csv(_CFG.ledger_csv, parse_dates=["date"])
    df = df.set_index("date")

    sh = apply_split_restore(read_panel(SHARE_DIR, POOLS["POOL18"]) / 1e4)
    c4 = sh[POOLS["CORE4"]].sum(axis=1, min_count=len(POOLS["CORE4"]))
    _c13 = [c for c in POOLS["CORE13"] if c in sh.columns]
    c13 = sh[_c13].sum(axis=1, min_count=len(_c13))

    hs = load_close(MAIN_INDEX)

    cal = c4.index.intersection(c13.index).intersection(hs.index)
    cal = cal[cal >= pd.Timestamp("2024-10-08")]
    return df, c4.reindex(cal), c13.reindex(cal), hs.reindex(cal), sh, {
        k: load_close(v) for k, v in IDX_CODES.items()
    }


# ---------------------------------------------------------------- 统计

def window(s, n):
    """取最后 n 个有效交易日；指数收益以窗口前一日收盘为基数（否则漏掉窗口首日涨跌）。

    2026-12-07：宽度字段（上涨占比/涨停家数等）已移除。它们依赖旧仓的
    analysis/breadth.py，本仓不持有该口径；这里只用指数与资金两类本仓可自证的量。
    """
    days = list(s["valid_days"][-n:])
    amt = s["df"].loc[days, "s1_amt_CORE4"]
    flow = amt.sum()
    share = s["df"].loc[days, "s1_share_CORE4"].sum()
    d0, d1 = days[0], days[-1]
    prev = [d for d in s["hs"].index if d < d0]
    base = prev[-1] if prev else None
    hs_chg = float(s["hs"][d1] / s["hs"][base] - 1) if base is not None else np.nan
    if len(amt.dropna()):
        amt_max, amt_min = float(amt.max()), float(amt.min())
        amt_max_day, amt_min_day = amt.idxmax(), amt.idxmin()
    else:
        amt_max = amt_min = np.nan
        amt_max_day = amt_min_day = None
    if "dir_amt_CORE4" in s["df"].columns:
        d = s["df"].loc[days, "dir_amt_CORE4"]
        up_amt, dn_amt = int((d > 0).sum()), int((d < 0).sum())
        neut = int((d == 0).sum())
    else:
        up_amt, dn_amt = int((amt > 0).sum()), int((amt < 0).sum())
        neut = 0
    return {
        "days": days, "n": len(days), "d0": d0, "d1": d1,
        "flow": float(flow), "share": float(share), "hs_chg": hs_chg,
        "up_days": int((amt > 0).sum()),
        "dn_days": int((amt < 0).sum()),
        "up_days_amt": up_amt, "dn_days_amt": dn_amt, "neutral_days": neut,
        "amt_max": amt_max, "amt_max_day": amt_max_day,
        "amt_min": amt_min, "amt_min_day": amt_min_day,
    }


# ---------------------------------------------------------------- 图表数据

def _arr(ser, nd=1):
    """系列转 JSON 安全数组：NaN → None（ECharts 断线，不画成 0）。"""
    out = []
    for v in ser:
        out.append(None if v is None or pd.isna(v) else round(float(v), nd))
    return out


def build_flow_bars(df: pd.DataFrame, hs: pd.Series, last, n: int = 60) -> dict:
    """近 n 个交易日的 CORE4 每日净申赎 + 沪深300（C0.2）。"""
    d = df.loc[:last].tail(n)
    return {
        "d": [x.strftime("%Y-%m-%d") for x in d.index],
        "amt": _arr(d["s1_amt_CORE4"], 1),
        "share": _arr(d["s1_share_CORE4"], 2),
        "pct": _arr(d["pct250_CORE4"], 1),
        "hs": _arr(hs.reindex(d.index), 1),
    }


# ---------------------------------------------------------------- 文字

def pct(x, d=1, sign=True):
    if pd.isna(x):
        return "—"
    return f"{x*100:+.{d}f}%" if sign else f"{x*100:.{d}f}%"


def _amt(x) -> str:
    """金额显示：保留 1 位小数，避免 -0 / +0。"""
    if pd.isna(x):
        return "—"
    return f"{x:+,.1f}"


def _abs_amt(x) -> str:
    if pd.isna(x):
        return "—"
    return f"{abs(x):,.1f}"


def _md(ts) -> str:
    return f"{ts.month} 月 {ts.day} 日" if ts is not None else "—"


def _market_phrase(flow, hs_chg) -> tuple:
    if pd.isna(flow):
        return "资金数据不可用", "市场回应暂不判断"
    if pd.isna(hs_chg):
        return "指数数据不可用", "市场回应暂不判断"
    hs_txt = ("指数同期上涨 " if hs_chg > 0 else "指数同期下跌 ") + f"{abs(hs_chg)*100:.2f}%"
    same = np.sign(flow) * np.sign(hs_chg) > 0
    return hs_txt, ("资金与市场同向" if same else "资金与市场方向相反")


def stage_sentence(s):
    """日报口径：先写最新单日脉冲，再写近 5 日累计（C0.1）。"""
    w, p, d1 = s["w5"], s["prev5"], s["d1"]
    flow = w["flow"]
    if pd.isna(d1["amt"]):
        latest = f"最新交易日（{_md(d1['date'])}）CORE4 金额不可用"
    else:
        d = "净申购" if d1["amt"] > 0 else ("净赎回" if d1["amt"] < 0 else "净额为零")
        latest = f"最新交易日（{_md(d1['date'])}）CORE4 {d} {_abs_amt(d1['amt'])} 亿元"
        if pd.notna(d1["pct"]):
            latest += f"（250 日分位 {d1['pct']:.0f}，「{d1['level']}」）"
        if pd.notna(d1["pct"]) and (d1["pct"] >= 90 or d1["pct"] <= 10):
            latest = "单日脉冲：" + latest
    if pd.isna(flow):
        dirn = "净额不可用"
    elif flow > 0:
        dirn = "净申购"
    elif flow < 0:
        dirn = "净赎回"
    else:
        dirn = "净额为零"
    if pd.isna(flow) or pd.isna(p["flow"]):
        chg = "缺少可比的前 5 日数据"
    elif p["flow"] and np.sign(flow) != np.sign(p["flow"]):
        chg = "方向较前 5 个交易日反转"
    elif abs(flow) > abs(p["flow"]):
        chg = "力度较前 5 个交易日增强"
    elif abs(flow) < abs(p["flow"]):
        chg = "力度较前 5 个交易日减弱"
    else:
        chg = "力度与前 5 个交易日基本持平"
    hs_txt, sync = _market_phrase(flow, w["hs_chg"])
    if pd.notna(s["pct250"]):
        lv_txt = f"日度强度落在「{s['level']}」档（份额分位 {s['pct250']:.0f}）"
    else:
        lv_txt = f"日度强度「{s['level']}」"
    prefix = (f"（当日数据不可用，以下档位与连续段为最近有效日 {s['last_valid'].date()} 的读数）"
              if s.get("data_missing") else "")
    flow_part = "累计金额不可用" if pd.isna(flow) else f"累计{dirn} {_abs_amt(flow)} 亿元"
    share_part = f"{w['share']:+,.1f} 亿份" if pd.notna(w["share"]) else "份额不可用"
    return prefix + latest + "；" + (
        f"近 5 个交易日（{_md(w['d0'])}—{_md(w['d1'])}）{flow_part}"
        f"（{share_part}，单日区间 {_amt(w['amt_min'])} ~ {_amt(w['amt_max'])}），{chg}；"
        f"{lv_txt}；{hs_txt}，{sync}。")


# ---------------------------------------------------------------- 资源

def _ensure_assets(out_dir: Path) -> Path:
    """把页面依赖的静态资源拷到产物目录（assets/），返回该目录。

    缺资源直接报错：页面缺 JS 会"打开有内容、图表全空"，比报错难查得多。
    """
    dst = out_dir / "assets"
    dst.mkdir(parents=True, exist_ok=True)
    for name in ASSET_FILES:
        src = ASSETS_SRC / name
        if not src.exists():
            raise FileNotFoundError(f"缺少页面资源 {src}（应随仓库分发，不要退回 CDN）")
        target = dst / name
        if not target.exists() or target.stat().st_size != src.stat().st_size:
            shutil.copyfile(src, target)
    return dst


def _inline_echarts(html: str) -> str:
    """把 ECharts 内联进 HTML，产出真正单文件（约 1.1MB）。"""
    src = ASSETS_SRC / ASSET_FILES[0]
    if not src.exists():
        raise FileNotFoundError(f"缺少页面资源 {src}（应随仓库分发，不要退回 CDN）")
    tag = f'<script src="assets/{ASSET_FILES[0]}"></script>'
    if tag not in html:
        raise RuntimeError("页面模板里找不到本地资源引用，内联失败")
    return html.replace(tag, "<script>" + src.read_text(encoding="utf-8") + "</script>")
