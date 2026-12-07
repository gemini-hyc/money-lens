"""大资金承接观察 · 信号层与呈现层

模块划分（依赖方向单向：page/health → signals → config）：
  signals.py  份额面板 → S1~S6 信号 → 日频台账（纯计算，只读上游数据）
  page.py     台账 + 指数 → 一页产品（HTML）
  health.py   份额数据逐日体检（只读，产出 CSV 到 output/health/）
"""
