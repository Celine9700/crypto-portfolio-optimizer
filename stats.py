"""Summaries of a daily account table, and block-bootstrap intervals for differences between two of them."""
import numpy as np

BP = 1e4


def daily_return(table, capital):
    """Net change over opening equity, in basis points."""
    opening = np.concatenate([[capital], table["equity"][:-1]])
    return (table["equity"] - opening) / opening * BP


def summary(table, capital, maximum_names=None):
    opening = np.concatenate([[capital], table["equity"][:-1]])
    net = daily_return(table, capital)
    exposure = table["held"] / opening
    peak = np.maximum.accumulate(np.concatenate([[capital], table["equity"]]))[1:]
    worst = np.sort(net)[:max(1, int(np.ceil(0.05 * len(net))))]
    share = lambda name: float((table[name] / opening).mean() * BP)
    out = dict(days=len(net), net_bp_per_day=float(net.mean()), daily_sd_bp=float(net.std(ddof=1)),
               annual_return_simple=float(net.mean() * 365 / BP), final_equity=float(table["equity"][-1]),
               turnover_per_day=float((table["traded"] / opening).mean()), exposure=float(exposure.mean()),
               net_bp_per_unit_exposure=float(net.sum() / exposure.sum()) if exposure.sum() else None,
               worst_5pct_mean_bp=float(worst.mean()), worst_day_bp=float(net.min()), max_drawdown=float((1 - table["equity"] / peak).max()),
               days_in_cash=float((exposure < 0.01).mean()), shortfall_hours=int(table["shortfalls"].sum()),
               shortfall_days=int((table["shortfalls"] > 0).sum()), top_up=float(table["top_up"].sum()),
               bp_per_day={k: share(k) for k in ("spot", "perp", "funding", "fee", "spread", "impact", "penalty")})
    out["bp_per_day"]["basis"] = out["bp_per_day"]["spot"] + out["bp_per_day"]["perp"]
    return out


def block_means(x, block, draws, seed):
    """Means of circular block-bootstrap samples."""
    rng = np.random.default_rng(seed)
    n = len(x)
    count = int(np.ceil(n / block))
    starts = rng.integers(0, n, (draws, count))
    total = np.concatenate([[0], np.cumsum(np.concatenate([x, x[:block]]))])
    full = total[starts + block] - total[starts]
    last = n - (count - 1) * block
    full[:, -1] = total[starts[:, -1] + last] - total[starts[:, -1]]
    return full.sum(1) / n


def compare(a, b, block=10, draws=20_000, seed=20261225, level=0.95):
    """Mean of a - b with a percentile interval and a two-sided p-value from the centred bootstrap."""
    d = np.asarray(a) - np.asarray(b)
    means = block_means(d, block, draws, seed)
    tail = (1 - level) / 2
    low, high = np.quantile(means, [tail, 1 - tail])
    p = (1 + np.count_nonzero(np.abs(means - d.mean()) >= abs(d.mean()))) / (draws + 1)
    return dict(mean_bp=float(d.mean()), low=float(low), high=float(high), p=float(p), se=float(means.std()), days=len(d))


def holm(p_values):
    """Holm-adjusted p-values, in the same order."""
    order = np.argsort(p_values)
    out, running = np.empty(len(order)), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(order) - rank) * p_values[i]))
        out[i] = running
    return out.tolist()
