"""FCT statistics as in the authors' Matlab post-processing (opera-sim Figure7/9 plot/plotter.m):
flows are grouped by their exact size (the workload CDF's discrete sizes); per size the mean FCT and
the p-th percentile, taken as sorted(fct)[round(p * n)] with Matlab's 1-based indexing."""

from __future__ import annotations

import numpy as np
import pandas as pd


def matlab_percentile(x, p: float) -> float:
    s = np.sort(np.asarray(x, dtype=float))
    if not len(s):
        return np.nan
    return float(s[min(max(int(round(p * len(s))), 1), len(s)) - 1])


def per_size(fct: pd.DataFrame, sizes, p: float = 0.99) -> pd.DataFrame:
    """Columns: size, n, mean_ms, p_ms (fct in ms; `sizes` = the workload's discrete sizes)."""
    rows = []
    g = fct.groupby("bytes").fct_ms
    for s in sizes:
        x = g.get_group(s) if s in g.groups else pd.Series(dtype=float)
        rows.append({"size": int(s), "n": len(x), "mean_ms": x.mean() if len(x) else np.nan,
                     "p_ms": matlab_percentile(x, p)})
    return pd.DataFrame(rows)
