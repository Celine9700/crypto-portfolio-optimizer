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
