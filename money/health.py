#!/usr/bin/env python3
"""ETF 份额数据逐日体检（方案 v2.1 Phase 0，只读，无侵入）。

逐日输出：rows / SH / SZ / 分池命中（CORE4、CORE13、POOL18）/
fund_type 非空比例 / status，并标记已知拆分日与残缺日。

门禁（方案 §2、GATE）：
  OK   ：POOL18 命中 ≥16 且 CORE4 全命中 且 沪/深双边非空 且 fund_type ≥90%
  WARN ：主条件过但 fund_type 0.5~0.9（轻度瑕疵，可用）
  BAD  ：POOL18 <16 或 CORE4 缺只 或 沪/深单边为空（当日源侧不完整，禁出信号）
  MISS ：交易日历上有此日但份额文件缺失

用法：
  python scripts/etf_share_health.py            # 全历史体检 + 摘要
  python scripts/etf_share_health.py --tail 30  # 只看最近 30 行
  python scripts/etf_share_health.py --bad      # 只列异常日
输出：analysis/share_health/share_health_<asof>.csv
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

from config import Config
from config.pools import POOLS, SPLIT_EVENTS, GATE, VERSION

_CFG = Config.instance()
SHARE_DIR = _CFG.share_dir
IDX_DIR = _CFG.index_daily_dir
CAL_INDEX = str(_CFG.get("report.calendar_index", "000985.CSI"))  # 交易日历来源
OUT_DIR = _CFG.health_dir


def load_calendar():
    f = IDX_DIR / f"{CAL_INDEX}.parquet"
    idx = pd.read_parquet(f)
    td = pd.to_datetime(idx["trade_date"].astype(str))
    return pd.DatetimeIndex(sorted(td.unique()))


def scan_one(fp: Path) -> dict:
    day = pd.Timestamp(fp.stem)  # 文件名 YYYY-MM-DD.parquet
    df = pd.read_parquet(fp)
    codes = df["ts_code"]
    n_sh = int(codes.str.endswith(".SH").sum())
    n_sz = int(codes.str.endswith(".SZ").sum())
    hit = {name: int(codes.isin(members).sum())
           for name, members in POOLS.items()}
    ft_ratio = float(df["fund_type"].notna().mean()) if len(df) else 0.0

    bad = (hit["POOL18"] < GATE["pool18_min_hit"]
           or hit["CORE4"] < GATE["core4_required"]
           or (GATE["require_both_markets"] and (n_sh == 0 or n_sz == 0)))
    warn = (not bad) and ft_ratio < GATE["fund_type_min_ratio"]
    status = "BAD" if bad else ("WARN" if warn else "OK")

    row = {"date": day, "rows": len(df), "SH": n_sh, "SZ": n_sz,
           "hit_CORE4": hit["CORE4"], "hit_CORE13": hit["CORE13"],
           "hit_POOL18": hit["POOL18"], "fund_type_ratio": round(ft_ratio, 3),
           "status": status}
    # 标记拆分日
    for ev in SPLIT_EVENTS:
        if codes.eq(ev["code"]).any() and day == pd.Timestamp(ev["share_jump_date"]):
            row["status"] = "SPLIT"
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tail", type=int, default=0, help="只显示最近 N 行")
    ap.add_argument("--bad", action="store_true", help="只列异常日（BAD/MISS/SPLIT）")
    args = ap.parse_args()

    files = sorted(SHARE_DIR.glob("*/*/*.parquet"))
    if not files:
        sys.exit("未找到份额文件")
    rows = [scan_one(f) for f in files]
    rep = pd.DataFrame(rows).set_index("date").sort_index()

    # 交易日历缺失日（有行情无份额文件）
    cal = load_calendar()
    cal = cal[(cal >= rep.index.min()) & (cal <= rep.index.max())]
    missing = cal.difference(rep.index)
    if len(missing):
        m = pd.DataFrame({"rows": 0, "SH": 0, "SZ": 0, "hit_CORE4": 0,
                          "hit_CORE13": 0, "hit_POOL18": 0,
                          "fund_type_ratio": 0.0, "status": "MISS"},
                         index=missing)
        rep = pd.concat([rep, m]).sort_index()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    asof = rep.index.max().strftime("%Y%m%d")
    out = OUT_DIR / f"share_health_{asof}.csv"
    rep.to_csv(out, float_format="%.3f")

    view = rep
    if args.bad:
        view = rep[rep["status"].isin(["BAD", "MISS", "SPLIT"])]
    elif args.tail:
        view = rep.tail(args.tail)

    print(f"池版本：{VERSION}")
    print(f"体检范围：{rep.index.min().date()} ~ {rep.index.max().date()}，共 {len(rep)} 日")
    print(f"输出：{out}\n")
    if len(view):
        print(view.to_string())
    else:
        print("(无匹配行)")

    print("\n—— 摘要 ——")
    for s in ["OK", "WARN", "BAD", "MISS", "SPLIT"]:
        n = int((rep["status"] == s).sum())
        if n:
            print(f"  {s}: {n} 日")
    bad_days = rep[rep["status"].isin(["BAD", "MISS"])]
    if len(bad_days):
        print("\n异常日明细（最近 10 条）：")
        print(bad_days.tail(10)[["rows", "SH", "SZ", "hit_CORE4",
                                 "hit_POOL18", "status"]].to_string())
    # 门禁结论：最近一个可用日
    last_ok = rep[rep["status"] != "MISS"].iloc[-1]
    print(f"\n最新文件日 {rep.index.max().date()}：status={last_ok['status']} "
          f"POOL18命中={int(last_ok['hit_POOL18'])} CORE4命中={int(last_ok['hit_CORE4'])}")


if __name__ == "__main__":
    main()
