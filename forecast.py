"""Forecasts of the hedged return and its covariance. Every function of day d reads rows that were complete at 00:00 of d.

The hedged return of day k runs to 01:00 of day k+1, so at 00:00 of day d the newest complete one is day d-2.
"""
import numpy as np
from sklearn.covariance import ledoit_wolf

BP = 1e4
FEATURES = ("funding 1d", "funding 3d", "funding 7d", "funding 30d", "basis", "basis 24h mean", "basis 7d mean",
            "log spot volatility", "log basis volatility", "log liquidity")


def lagged_funding(panel, days):
    """Average daily funding over the last `days` days, in basis points."""
    f = np.nan_to_num(panel.funding) * BP
    total = np.cumsum(np.vstack([np.zeros((1, f.shape[1])), f]), axis=0)
    row = np.arange(1, len(f) + 1)
    first = np.maximum(row - days, 0)
    return (total[row] - total[first]) / (row - first)[:, None]


def features(panel):
    seven = np.full(panel.basis.shape, np.nan)
    for d in range(7, len(seven)):
        seven[d] = panel.basis_mean[d - 6:d + 1].mean(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.stack([lagged_funding(panel, n) for n in (1, 3, 7, 30)] + [
            panel.basis * BP, panel.basis_mean * BP, seven * BP, np.log(panel.spot_vol), np.log(panel.hedge_vol),
            np.log(panel.liquidity)], axis=2)
