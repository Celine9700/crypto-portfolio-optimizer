"""The portfolio optimizer. One convex problem covers several future trading dates. Only its first trade is used.

  maximise  sum over steps t of  length_t * (forecast_t . h_t - risk/2 * h_t' S h_t) - cost(h_t - h_{t-1})

h is the hedged weight of each coin (dollars of spot over equity). Forecasts and costs are in basis points of equity.
cost(x) = c|x| + k|x|^1.5, which is fees plus half-spread plus square-root impact.
"""

import numpy as np


def objective(path, now, forecast, lengths, covariance, risk, linear, impact):
    """The value being maximised, written out directly. Used to check the solver."""
    value, before = 0.0, now
    for h, f, length in zip(path, forecast, lengths):
        trade = np.abs(h - before)
        value += length * (f @ h - risk / 2 * h @ covariance @ h) - linear @ trade - impact @ trade ** 1.5
        before = h
    return value
