#!/usr/bin/env python3
"""无人值守外壳：锁、幂等、退出码、日志、状态与 Webhook（D1/D3）。

用法：
  python scripts/run.py --mode daily
  python scripts/run.py --mode weekly
  python scripts/run.py --mode daily --force
  python scripts/run.py --mode daily --page
  python scripts/run.py --mode weekly --date 2026-12-04

Webhook 只从环境变量 MONEY_LENS_WEBHOOK 读取，不在仓内保存 token。
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402

from config import Config  # noqa: E402
from money import freshness, weeks  # noqa: E402

_CFG = Config.instance()
STATE_DIR = _CFG.output_dir / "state"
LOG_DIR = _CFG.output_dir / "logs"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _latest_share_date() -> pd.Timestamp | None:
    files = sorted(_CFG.share_dir.glob("*/*/*.parquet"))
    days = []
    for fp in files:
        try:
            days.append(pd.Timestamp(fp.stem))
        except ValueError:
            continue
    return max(days) if days else None


def _ledger_dates() -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    if not _CFG.ledger_csv.exists():
        return None, None
    df = pd.read_csv(_CFG.ledger_csv, parse_dates=["date"])
    if df.empty:
        return None, None
    cov = pd.to_numeric(df["coverage"], errors="coerce").fillna(0)
    share_last = df.loc[cov > 0, "date"].max() if (cov > 0).any() else None
    gate = df[df["gate_ok"].fillna(False).astype(bool)]
    as_of = gate["date"].max() if not gate.empty else None
    return share_last, as_of


@contextmanager
def _flock(path: Path):
    """非阻塞文件锁；已被占用时 yield False。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("a+")
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        fh.close()


def _write_status(mode: str, payload: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / f"{mode}_last_run.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _log(mode: str, line: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fp = LOG_DIR / f"{mode}-{datetime.now().strftime('%Y%m')}.log"
    with fp.open("a", encoding="utf-8") as f:
        f.write(f"{_now()} {line}\n")


def _post_webhook(text: str, meta: dict) -> None:
    url = os.environ.get("MONEY_LENS_WEBHOOK", "").strip()
    if not url:
        return
    payload = {"msg_type": "text", "content": {"text": text}, "meta": meta}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
        _log(str(meta.get("mode", "?")), "webhook sent")
    except Exception as exc:                       # 告警失败不能反噬主流程
        _log(str(meta.get("mode", "?")), f"webhook failed: {type(exc).__name__}")


def _brief_text(stdout: str) -> str:
    lines = stdout.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("大资金承接观察 "):
            return "\n".join(lines[i:])
    return "\n".join(lines[-6:]) if lines else ""


def _marker(mode: str, key: str | None) -> Path | None:
    return STATE_DIR / f"{mode}_{key}.done" if key else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="大资金观察 · 无人值守运行")
    ap.add_argument("--mode", choices=["daily", "weekly"], required=True)
    ap.add_argument("--force", action="store_true", help="忽略已完成标记")
    ap.add_argument("--date", default=None, help="回放/指定 week_end")
    ap.add_argument("--page", action="store_true", help="仅 daily：额外生成当日页")
    ap.add_argument("--external-assets", action="store_true", help="仅 weekly：外链 assets")
    args = ap.parse_args(argv)

    mode = args.mode
    replay = bool(args.date)
    status_mode = f"{mode}_replay" if replay else mode
    lock_path = STATE_DIR / f"{mode}.lock"
    with _flock(lock_path) as got:
        if not got:
            payload = {"ts": _now(), "mode": status_mode, "exit": 0, "skipped": "locked",
                       "message": "已有实例在跑"}
            _write_status(status_mode, payload)
            _log(status_mode, "skip locked")
            return 0

        # 日报只在交易日跑；只有“指数日线已经更新到今天、但今天不在日历里”
        # 才认定为节假日。上游整体断更时指数 max < today，不能误判为非交易日。
        expected = None
        if mode == "daily" and not replay:
            trade_days = {pd.Timestamp(d).normalize() for d in freshness.index_trade_dates()}
            today = pd.Timestamp.today().normalize()
            if trade_days and max(trade_days) >= today and today not in trade_days:
                payload = {"ts": _now(), "mode": status_mode, "exit": 0,
                           "skipped": "non-trading", "message": "非交易日"}
                _write_status(status_mode, payload)
                _log(status_mode, "skip non-trading")
                return 0
            prev_days = [d for d in trade_days if d < today]
            expected = max(prev_days) if prev_days else None

        # 幂等键：日报用最新份额日；周报用 week_end；回放用 --date，不碰生产标记
        if mode == "weekly":
            if replay:
                key = pd.Timestamp(args.date)
            else:
                try:
                    key, _, _ = weeks.previous_week(pd.Timestamp.today(),
                                                    freshness.index_trade_dates())
                except ValueError as exc:
                    payload = {"ts": _now(), "mode": status_mode, "exit": 0,
                               "skipped": "no-week", "message": f"上周无交易日：{exc}"}
                    _write_status(status_mode, payload)
                    _log(status_mode, f"skip no-week {exc}")
                    return 0
            key_str = key.strftime("%Y-%m-%d")
        elif replay:
            key = pd.Timestamp(args.date)
            key_str = key.strftime("%Y-%m-%d")
        else:
            key = _latest_share_date()
            key_str = key.strftime("%Y-%m-%d") if key is not None else None

        marker = None if replay else _marker(mode, key_str)
        # 份额还没到“上一交易日”：不能因为旧日的 done 标记而静默跳过，必须报 1
        if mode == "daily" and not replay and expected is not None and (key is None or key < expected):
            payload = {"ts": _now(), "mode": status_mode, "exit": 1,
                       "share_last": key_str, "message": f"数据未就绪：期望 {expected.date()}，最新 {key_str}"}
            _write_status(status_mode, payload)
            _log(status_mode, f"exit=1 not ready expected={expected.date()} latest={key_str}")
            _post_webhook(f"money-lens daily 失败 exit=1：{payload['message']}", payload)
            return 1
        if marker and marker.exists() and not args.force:
            share_last, as_of = _ledger_dates()
            payload = {"ts": _now(), "mode": status_mode, "exit": 0, "skipped": "done",
                       "share_last": share_last.strftime("%Y-%m-%d") if share_last is not None else None,
                       "as_of": (key_str if mode == "weekly" else
                                 as_of.strftime("%Y-%m-%d") if as_of is not None else None),
                       "week_end": key_str if mode == "weekly" else None,
                       "message": "同一数据日/周已完成"}
            _write_status(status_mode, payload)
            _log(status_mode, f"skip done {key_str}")
            return 0

        cmd = [sys.executable, str(PROJECT_ROOT / "scripts" / f"{mode}.py")]
        if args.date:
            cmd += ["--date", args.date]
        if mode == "daily" and args.page:
            cmd.append("--page")
        if mode == "weekly" and args.external_assets:
            cmd.append("--external-assets")

        try:
            proc = subprocess.run(cmd, cwd=PROJECT_ROOT, text=True,
                                  capture_output=True, timeout=900)
        except Exception as exc:
            payload = {"ts": _now(), "mode": status_mode, "exit": 3,
                       "message": f"{type(exc).__name__}: {exc}"}
            _write_status(status_mode, payload)
            _log(status_mode, f"exception {payload['message']}")
            if not replay:
                _post_webhook(f"money-lens {mode} 失败：{payload['message']}", payload)
            return 3

        sys.stdout.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        exit_code = proc.returncode
        if exit_code not in (0, 1, 2):
            exit_code = 3

        share_last, as_of = _ledger_dates()
        if replay:
            share_last = key
        lag = None
        if mode == "daily" and not replay and share_last is not None:
            try:
                _, lag, _ = freshness.readiness(share_last, freshness.index_trade_dates())
            except Exception:
                lag = None
        page = ""
        for line in proc.stdout.splitlines():
            if line.startswith("页面："):
                page = line.split("：", 1)[1].strip()
        message = (proc.stderr.strip().splitlines()[-1] if proc.stderr.strip()
                   else (proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""))
        payload = {
            "ts": _now(), "mode": status_mode, "exit": exit_code,
            "share_last": share_last.strftime("%Y-%m-%d") if share_last is not None else None,
            "as_of": (key_str if replay or mode == "weekly"
                      else as_of.strftime("%Y-%m-%d") if as_of is not None else None),
            "week_end": key_str if mode == "weekly" else None,
            "page": page, "message": message, "lag": lag,
        }
        _write_status(status_mode, payload)
        _log(status_mode, f"exit={exit_code} share_last={payload['share_last']} "
                          f"week_end={payload['week_end']} page={page or '-'}")

        if replay:
            return exit_code
        if exit_code == 0:
            if marker:
                marker.touch()
            text = (_brief_text(proc.stdout) if mode == "daily"
                    else f"周报已生成 {key_str}\n{page}")
            _post_webhook(text, payload)
        else:
            _post_webhook(f"money-lens {mode} 失败 exit={exit_code}：{message}", payload)
        return exit_code


if __name__ == "__main__":
    sys.exit(main())
