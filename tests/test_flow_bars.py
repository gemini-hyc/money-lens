"""近 60 日净申赎柱图的数据层：长度、末日、NaN 保留。"""
import numpy as np
import pandas as pd

from money import page


def test_flow_bars_take_last_60_and_keep_nan():
    idx = pd.date_range("2026-01-01", periods=70, freq="D")
    df = pd.DataFrame(
        {
            "s1_amt_CORE4": np.arange(70, dtype=float),
            "s1_share_CORE4": np.arange(70, dtype=float) / 10,
            "pct250_CORE4": np.arange(70, dtype=float),
        },
        index=idx,
    )
    df.iloc[-2, df.columns.get_loc("s1_amt_CORE4")] = np.nan
    hs = pd.Series(np.arange(70, dtype=float), index=idx)

    out = page.build_flow_bars(df, hs, idx[-1], n=60)

    assert len(out["d"]) == 60
    assert out["d"][-1] == idx[-1].strftime("%Y-%m-%d")
    assert out["amt"][-2] is None
    assert out["amt"][-1] == 69.0
    assert out["hs"][-1] == 69.0
