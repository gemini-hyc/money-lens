"""配置读取（单一实现）。

约定（沿用 market-lens 的经验，改动前先读）：
  - 路径只从本模块取，业务代码里**不许出现 Path.home() / 绝对路径**；
  - 配置缺失时的默认值只允许出现在这里，不散落到调用处；
  - 产物目录（output/）与证据目录（data/evidence/）是两类东西：
    前者可删可重建，后者必须入仓。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "config.yaml"


class Config:
    _instance: Optional["Config"] = None

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or os.environ.get("MONEY_LENS_CONFIG") or DEFAULT_CONFIG)
        with open(self.path, encoding="utf-8") as f:
            self.raw: Dict[str, Any] = yaml.safe_load(f) or {}

    @classmethod
    def instance(cls) -> "Config":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """测试用：清掉单例，便于切换到临时配置。"""
        cls._instance = None

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def _p(self, dotted: str, default: str) -> Path:
        raw = str(self.get(dotted, default))
        p = Path(raw).expanduser()
        return p if p.is_absolute() else (ROOT / p)

    # ── 输入（上游数据）────────────────────────────────
    @property
    def data_dir(self) -> Path:
        return self._p("data.quant_data_dir", "~/quant-data")

    @property
    def share_dir(self) -> Path:
        return self.data_dir / str(self.get("data.share_subdir", "fund/share"))

    @property
    def nav_dir(self) -> Path:
        return self.data_dir / str(self.get("data.nav_subdir", "fund/nav"))

    @property
    def index_daily_dir(self) -> Path:
        return self.data_dir / str(self.get("data.index_daily_subdir", "index_daily"))

    # ── 输出（可重建）──────────────────────────────────
    @property
    def output_dir(self) -> Path:
        return self._p("output.dir", "output")

    @property
    def pages_dir(self) -> Path:
        return self._p("output.pages_dir", "output/pages")

    @property
    def ledger_csv(self) -> Path:
        return self._p("output.ledger_csv", "output/big_money_daily.csv")

    @property
    def state_file(self) -> Path:
        return self._p("output.state_file", "output/state/obs_state.json")

    @property
    def weekly_state_dir(self) -> Path:
        return self._p("output.weekly_state_dir", "output/state/weekly")

    @property
    def health_dir(self) -> Path:
        return self._p("output.health_dir", "output/health")

    # ── 证据（必须入仓）────────────────────────────────
    @property
    def evidence_ledger(self) -> Path:
        return self._p("evidence.ledger_csv", "data/evidence/ledger.csv")
