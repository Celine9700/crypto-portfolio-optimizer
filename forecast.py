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


def ridge(panel, buckets, strength, warmup=150, clip=200.0):
    """Walk-forward ridge forecasts [day, coin, bucket] of the mean daily hedged return in bp, refitted monthly.

    `buckets` lists (start, end) day offsets. A training row is used only once its whole bucket is complete.
    """
    x, y = features(panel), np.clip(panel.hedged * BP, -clip, clip)
    days, coins = y.shape
    out = np.full((days, coins, len(buckets)), np.nan)
    usable = panel.member & np.isfinite(x).all(2)
    for b, (start, end) in enumerate(buckets):
        target = np.full(y.shape, np.nan)
        for d in range(days - end + 1):
            target[d] = y[d + start:d + end].mean(0)
        for refit in range(warmup, days, 30):
            newest = refit - 1 - end            # its last hedged day is refit - 2
            train = usable[:newest + 1] & np.isfinite(target[:newest + 1])
            a, t = x[:newest + 1][train], target[:newest + 1][train]
            mean, scale = a.mean(0), a.std(0) + 1e-12
            z = np.clip((a - mean) / scale, -5, 5)
            centre = z.mean(0)
            z = z - centre
            beta = np.linalg.solve(z.T @ z / len(z) + strength * np.eye(z.shape[1]), z.T @ (t - t.mean()) / len(z))
            block = slice(refit, min(refit + 30, days))
            out[block, :, b] = (np.clip((x[block] - mean) / scale, -5, 5) - centre) @ beta + t.mean()
    return out


def covariance(panel, d, coins, method, window=60, halflife=20):
    """Covariance of daily hedged returns in bp squared for `coins`, from days before d-1."""
    r = np.nan_to_num(np.clip(panel.hedged[max(d - 1 - window, 0):d - 1, coins] * BP, -500, 500))
    floor = 1.0                                       # one bp a day, so that a quiet coin never looks free of risk
    if method == "shrinkage":
        scale = r.std(0) + floor
        return ledoit_wolf(r / scale)[0] * np.outer(scale, scale)
    weight = 0.5 ** (np.arange(len(r))[::-1] / halflife)
    weight /= weight.sum()
    r = r - weight @ r
    return (r * weight[:, None]).T @ r + floor * np.eye(r.shape[1])
