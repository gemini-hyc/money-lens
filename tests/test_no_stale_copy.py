"""拆分后的旧身份/旧路径不得回流到源码。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = ("render_obs_section", "etf_share_health", "影子期", "Phase 3")
FILES = ("money/page.py", "money/page_common.py", "money/page_daily.py",
         "money/page_weekly.py", "money/signals.py", "money/health.py")


def test_sources_have_no_stale_copy():
    for name in FILES:
        text = (ROOT / name).read_text(encoding="utf-8")
        for bad in FORBIDDEN:
            assert bad not in text, f"{name} 仍含旧文案：{bad}"
