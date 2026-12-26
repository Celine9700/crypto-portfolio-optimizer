"""The portfolio optimizer. One convex problem covers several future trading dates. Only its first trade is used.

  maximise  sum over steps t of  length_t * (forecast_t . h_t - risk/2 * h_t' S h_t) - cost(h_t - h_{t-1})

h is the hedged weight of each coin (dollars of spot over equity). Forecasts and costs are in basis points of equity.
cost(x) = c|x| + k|x|^1.5, which is fees plus half-spread plus square-root impact.
"""
import clarabel
import numpy as np
from scipy import sparse

SETTINGS = clarabel.DefaultSettings()
SETTINGS.verbose = False
SETTINGS.max_threads = 1


def solve(now, forecast, lengths, covariance, risk, linear, impact, coin_cap, gross_cap, turnover_cap,
          scenarios=None, tail_limit=None):
    """Weights for every step [step, coin]. `now` is the holding before trading.

    coin_cap may differ by coin. A coin that is no longer eligible gets a cap equal to its present weight.
    scenarios [day, coin] and tail_limit add a cap on the mean loss of the worst 5% of days for the first step.
    """
    steps, n = forecast.shape
    size = steps * n
    curved = np.any(impact > 0)
    parts = 3 if curved else 2                         # h, |trade|, |trade|^1.5
    extra = 0 if scenarios is None else 1 + len(scenarios)
    total = parts * size + extra
    eye, zero = sparse.identity(size, format="csc"), sparse.csc_matrix((size, size))
    difference = sparse.kron(sparse.diags([1.0, -1.0], [0, -1], shape=(steps, steps)), sparse.identity(n), format="csc")
    start = np.concatenate([now, np.zeros(size - n)])
    lengths = np.asarray(lengths, float)

    p = sparse.block_diag([sparse.kron(sparse.diags(lengths * risk), covariance),
                           sparse.csc_matrix((total - size, total - size))], format="csc")
    q = np.concatenate([-(forecast * lengths[:, None]).ravel(), np.tile(linear, steps),
                        np.tile(impact, steps) if curved else [], np.zeros(extra)])
    pad = [zero] * (parts - 2)
    add = sparse.identity(steps)
    rows = [sparse.hstack([difference, -eye] + pad), sparse.hstack([-difference, -eye] + pad),
            sparse.hstack([-eye, zero] + pad), sparse.hstack([eye, zero] + pad),
            sparse.hstack([sparse.kron(add, np.ones((1, n))), sparse.csc_matrix((steps, (parts - 1) * size))]),
            sparse.hstack([sparse.csc_matrix((steps, size)), sparse.kron(add, np.ones((1, n))),
                           sparse.csc_matrix((steps, (parts - 2) * size))])]
    bound = [start, -start, np.zeros(size), np.tile(coin_cap, steps), np.full(steps, gross_cap), np.full(steps, turnover_cap)]
    a = sparse.vstack(rows)
    if extra:
        days = len(scenarios)
        a = sparse.hstack([a, sparse.csc_matrix((a.shape[0], extra))])
        head = sparse.hstack([sparse.csc_matrix(-scenarios), sparse.csc_matrix((days, parts * size - n)),
                              -np.ones((days, 1)), -sparse.identity(days)])
        keep = sparse.hstack([sparse.csc_matrix((days, parts * size + 1)), -sparse.identity(days)])
        mean = sparse.hstack([sparse.csc_matrix((1, parts * size)), np.ones((1, 1)), np.full((1, days), 1 / (0.05 * days))])
        a = sparse.vstack([a, head, keep, mean])
        bound += [np.zeros(2 * days), [tail_limit]]
    cones = [clarabel.NonnegativeConeT(a.shape[0])]
    if curved:
        # (w, 1, x) in the power cone with exponent 2/3 means w^(2/3) >= |x|, so w >= |x|^1.5.
        k = np.arange(size)
        d = difference.tocoo()
        w = sparse.csc_matrix((-np.ones(size), (3 * k, 2 * size + k)), shape=(3 * size, total))
        x = sparse.csc_matrix((-d.data, (3 * d.row + 2, d.col)), shape=(3 * size, total))
        a = sparse.vstack([a, w + x])
        tail = np.zeros(3 * size)
        tail[1::3], tail[2::3] = 1.0, -start
        bound.append(tail)
        cones += [clarabel.PowerConeT(2 / 3)] * size
    answer = clarabel.DefaultSolver(sparse.triu(p, format="csc"), q, a.tocsc(), np.concatenate(bound), cones, SETTINGS).solve()
    if str(answer.status) not in ("Solved", "AlmostSolved"):
        raise ArithmeticError(str(answer.status))
    return np.maximum(np.array(answer.x[:size]).reshape(steps, n), 0.0)


def objective(path, now, forecast, lengths, covariance, risk, linear, impact):
    """The value being maximised, written out directly. Used to check the solver."""
    value, before = 0.0, now
    for h, f, length in zip(path, forecast, lengths):
        trade = np.abs(h - before)
        value += length * (f @ h - risk / 2 * h @ covariance @ h) - linear @ trade - impact @ trade ** 1.5
        before = h
    return value
