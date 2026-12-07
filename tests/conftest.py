"""测试入口：路径注入 + 数据可用性守卫。

约定（沿用 market-lens 的经验）：
  - 纯单元测试**不得依赖 ~/quant-data**，这样 CI / 新机器也能跑；
  - 需要真实数据的用例打 @pytest.mark.requires_data，无数据时整体跳过，
    而不是成片假失败。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def has_quant_data() -> bool:
    root = Path(os.environ.get("QUANT_DATA", "~/quant-data")).expanduser()
    return (root / "fund" / "share").is_dir() and (root / "index_daily").is_dir()


def pytest_collection_modifyitems(config, items):
    if has_quant_data():
        return
    skip = pytest.mark.skip(reason="缺少 ~/quant-data（基金份额/指数日线），跳过依赖真实数据的用例")
    for item in items:
        if "requires_data" in item.keywords:
            item.add_marker(skip)
