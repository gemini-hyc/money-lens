#!/usr/bin/env python3
"""生成/安装 money-lens 的 launchd 定时任务（D2，只用标准库）。

用法：
  python scheduler/register.py --show
  python scheduler/register.py --install
  python scheduler/register.py --install --apply

时间：
  日报：交易日 22:30（份额 21:30 落地后 60 分钟）
  周报：周一 22:45；周二 22:30 补跑（幂等，成功则跳过）

Webhook 只从环境变量 MONEY_LENS_WEBHOOK 读取，不写进 plist。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "output" / "launchd"
LABELS = {"daily": "com.moneylens.daily", "weekly": "com.moneylens.weekly"}


def resolve_python(root: Path = ROOT) -> str:
    env = os.environ.get("MONEY_LENS_PYTHON", "").strip()
    if env:
        return env
    for name in ("python3", "python"):
        p = root / ".venv" / "bin" / name
        if p.exists():
            return str(p)
    return sys.executable


def _interval(weekday: int, hour: int, minute: int) -> str:
    return (f"<dict><key>Weekday</key><integer>{weekday}</integer>"
            f"<key>Hour</key><integer>{hour}</integer>"
            f"<key>Minute</key><integer>{minute}</integer></dict>")


def build_plist(mode: str, root: Path = ROOT, python: str | None = None) -> str:
    py = python or resolve_python(root)
    label = LABELS[mode]
    args = [py, str(root / "scripts" / "run.py"), "--mode", mode]
    if mode == "daily":
        intervals = "".join(_interval(d, 22, 30) for d in range(1, 6))
    else:
        intervals = _interval(1, 22, 45) + _interval(2, 22, 30)
    log = root / "output" / "logs" / f"launchd-{mode}.log"
    arg_xml = "".join(f"<string>{escape(a)}</string>" for a in args)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{label}</string>
  <key>ProgramArguments</key>
  <array>{arg_xml}</array>
  <key>WorkingDirectory</key><string>{escape(str(root))}</string>
  <key>StartCalendarInterval</key>
  <array>{intervals}</array>
  <key>StandardOutPath</key><string>{escape(str(log))}</string>
  <key>StandardErrorPath</key><string>{escape(str(log))}</string>
  <key>RunAtLoad</key><false/>
  <key>EnvironmentVariables</key>
  <dict><key>PYTHONUNBUFFERED</key><string>1</string></dict>
</dict>
</plist>
"""


def show() -> None:
    py = resolve_python()
    print(f"解释器：{py}")
    print(f"仓库：{ROOT}")
    print("cron 形式：")
    print(f"  30 22 * * 1-5 cd {ROOT} && {py} scripts/run.py --mode daily")
    print(f"  45 22 * * 1   cd {ROOT} && {py} scripts/run.py --mode weekly")
    print(f"  30 22 * * 2   cd {ROOT} && {py} scripts/run.py --mode weekly")
    print("Webhook：只读环境变量 MONEY_LENS_WEBHOOK，不写入 plist。")


def _load(dest: Path) -> bool:
    """优先用 launchctl bootstrap（新 macOS）；失败再退回 load -w。"""
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", domain, str(dest)],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    r = subprocess.run(["launchctl", "bootstrap", domain, str(dest)],
                       check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if r.returncode == 0:
        return True
    r = subprocess.run(["launchctl", "load", "-w", str(dest)], check=False)
    return r.returncode == 0


def install(out_dir: Path = OUT_DIR, apply: bool = False,
            root: Path = ROOT) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for mode in ("daily", "weekly"):
        fp = out_dir / f"{LABELS[mode]}.plist"
        fp.write_text(build_plist(mode, root=root), encoding="utf-8")
        written.append(fp)
    if apply:
        dest_dir = Path.home() / "Library" / "LaunchAgents"
        dest_dir.mkdir(parents=True, exist_ok=True)
        for fp in written:
            dest = dest_dir / fp.name
            shutil.copyfile(fp, dest)
            ok = _load(dest)
            print(f"{'已安装' if ok else '安装失败'}：{dest}")
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="money-lens launchd 注册")
    ap.add_argument("--show", action="store_true", help="打印 cron 形式与解释器")
    ap.add_argument("--install", action="store_true", help="生成 plist 到 output/launchd/")
    ap.add_argument("--apply", action="store_true", help="同时安装到 ~/Library/LaunchAgents/")
    args = ap.parse_args(argv)
    if args.show or not (args.install or args.apply):
        show()
    if args.install or args.apply:
        written = install(apply=args.apply)
        for fp in written:
            print(f"生成：{fp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
