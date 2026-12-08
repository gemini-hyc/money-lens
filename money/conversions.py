"""份额折算检测：份额 × 净值反向等幅（B2/B4，纯计算）。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from config.pools import SPLIT_EVENTS

# 基金跟踪标的 → 本地指数文件（没有精确基准的品种不映射，检测降为 REVIEW）
BENCHMARK = {
    "510300.SH": "000300.SH", "510310.SH": "000300.SH",
    "510330.SH": "000300.SH", "159919.SZ": "000300.SH",
    "510050.SH": "000016.SH",
    "510500.SH": "000905.SH", "512500.SH": "000905.SH", "159922.SZ": "000905.SH",
    "512100.SH": "000852.SH", "159845.SZ": "000852.SH",
    "159915.SZ": "399006.SZ", "159949.SZ": "399006.SZ",
    "588000.SH": "000688.SH", "588080.SH": "000688.SH",
    "563300.SH": "932000.CSI",
    # 510180 / 510880 / 512890 本地无精确基准 → REVIEW
}


@dataclass(frozen=True)
class Candidate:
    code: str
    nav_date: pd.Timestamp
    share_date: pd.Timestamp
    bridge_start: pd.Timestamp
    bridge_end: pd.Timestamp
    excess_nav_log: float
    share_log: float
    residual: float
    benchmark: str | None
    confidence: str
    registered: bool


def load_benchmarks(codes, index_dir: Path) -> dict[str, pd.Series]:
    """按 BENCHMARK 映射读取本地指数收盘；缺文件/无映射的品种跳过。"""
    out: dict[str, pd.Series] = {}
    cache: dict[str, pd.Series] = {}
    for code in codes:
        idx = BENCHMARK.get(code)
        if not idx:
            continue
        if idx not in cache:
            fp = Path(index_dir) / f"{idx}.parquet"
            if not fp.exists():
                continue
            d = pd.read_parquet(fp)
            cache[idx] = pd.Series(
                d["close"].values,
                index=pd.to_datetime(d["trade_date"].astype(str))).sort_index()
        out[code] = cache[idx]
    return out


def _registered(code: str, share_date: pd.Timestamp, share_log: float,
                dates: pd.DatetimeIndex) -> bool:
    for ev in SPLIT_EVENTS:
        factor = ev.get("factor_fd_share")
        if ev["code"] != code or not isinstance(factor, (int, float)) or factor <= 0:
            continue
        e = pd.Timestamp(ev["share_jump_date"])
        if e not in dates or share_date not in dates:
            continue
        if abs(dates.get_loc(share_date) - dates.get_loc(e)) > 3:
            continue
        if abs(np.log(float(factor)) - share_log) < 0.10:
            return True
    return False


def detect_conversions(
    shares: pd.DataFrame,
    navs: pd.DataFrame,
    benchmarks: dict[str, pd.Series] | None = None,
    *,
    nav_threshold: float = 0.15,
    share_threshold: float = 0.15,
    max_lag: int = 3,
    residual_tol: float = 0.06,
    fallback_tol: float = 0.10,
) -> list[Candidate]:
    """检测份额折算候选；只返回通过“份额跳变 + 超额净值跳变 + 反向等幅”的。"""
    benchmarks = benchmarks or {}
    out: list[Candidate] = []
    for code in shares.columns:
        if code not in navs.columns:
            continue
        both = pd.concat([shares[code], navs[code]], axis=1, keys=["s", "n"]).dropna()
        if len(both) < 3:
            continue
        dates = both.index
        nav_log = np.log(both["n"]).diff()
        share_log = np.log(both["s"]).diff()
        bench = benchmarks.get(code)
        b_log = (np.log(bench).diff().reindex(dates) if bench is not None
                 else pd.Series(np.nan, index=dates))
        for t in dates[1:]:
            nl = nav_log.loc[t]
            if pd.isna(nl) or abs(nl) <= nav_threshold:
                continue
            t_pos = dates.get_loc(t)
            lo, hi = max(1, t_pos - 2), min(len(dates) - 1, t_pos + max_lag)
            for s_pos in range(lo, hi + 1):
                s = dates[s_pos]
                sl = share_log.loc[s]
                if pd.isna(sl) or abs(sl) <= share_threshold:
                    continue
                if bench is not None and pd.notna(b_log.loc[t]):
                    excess = float(nl - b_log.loc[t])
                    tol, conf = residual_tol, "HIGH"
                else:
                    excess = float(nl)
                    tol, conf = fallback_tol, "REVIEW"
                if abs(excess) <= nav_threshold:
                    continue
                residual = excess + float(sl)
                if abs(residual) >= tol:
                    continue
                out.append(Candidate(
                    code=code, nav_date=t, share_date=s,
                    bridge_start=min(t, s), bridge_end=max(t, s),
                    excess_nav_log=excess, share_log=float(sl),
                    residual=residual,
                    benchmark=BENCHMARK.get(code) if bench is not None else None,
                    confidence=conf,
                    registered=_registered(code, s, float(sl), dates),
                ))
    return out


def validate_split_events(events, pool_codes) -> list[str]:
    """返回配置问题列表；非空时调用方应拒绝计算。"""
    issues = []
    for i, ev in enumerate(events):
        code = ev.get("code")
        if code not in pool_codes:
            issues.append(f"#{i} {code}: 代码不在池内")
        try:
            share = pd.Timestamp(ev.get("share_jump_date"))
            nav = pd.Timestamp(ev.get("nav_adjust_date") or ev.get("share_jump_date"))
            if pd.isna(share) or pd.isna(nav):
                issues.append(f"#{i} {code}: 日期缺失")
            elif nav > share:
                issues.append(f"#{i} {code}: nav_adjust_date 晚于 share_jump_date")
        except Exception:
            issues.append(f"#{i} {code}: 日期不可解析")
        f = ev.get("factor_fd_share")
        if not isinstance(f, (int, float)) or f <= 0:
            issues.append(f"#{i} {code}: factor 非正")
        if not str(ev.get("source", "")).strip():
            issues.append(f"#{i} {code}: source 为空")
    return issues
