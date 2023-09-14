"""A small made-up market for the tests. Nothing here is real data and no finding uses it."""
import numpy as np

from panel import Panel

U = 10 ** 8


def market(days=120, coins=6, seed=1, price=100.0):
    rng = np.random.default_rng(seed)
    hours = days * 24
    spot = price * np.exp(np.cumsum(rng.normal(0, 0.005, (hours + 1, coins)), axis=0))
    basis = np.zeros((hours + 1, coins))
    for h in range(1, hours + 1):
        basis[h] = 0.95 * basis[h - 1] + rng.normal(0, 1e-4, coins)
    perp = spot * (1 + basis)
    spot, perp = np.rint(spot * U), np.rint(perp * U)
    midnight = np.arange(days) * 24
    rate = np.rint(rng.normal(1e-4, 1e-4, (hours, coins)) * U)
    rate[np.arange(hours) % 8 != 0] = 0
    events = [np.stack([np.arange(0, hours, 8), rate[::8, i], perp[:-1:8, i]], axis=1).astype(np.int64) for i in range(coins)]
    funding = np.zeros((days, coins))
    hedged = np.full((days, coins), np.nan)
    for d in range(1, days):
        funding[d] = rate[(d - 1) * 24 + 1:d * 24 + 1].sum(0) / U
        a, b = (d - 1) * 24 + 1, d * 24 + 1
        income = (rate[a + 1:b + 1] / U * perp[a + 1:b + 1]).sum(0)
        hedged[d - 1] = (spot[b] - spot[a] - perp[b] + perp[a] + income) / spot[a]
    flat = np.ones((days, coins))
    return Panel(first=19_400, symbols=[f"C{i}" for i in range(coins)], spot=spot[midnight + 1], perp=perp[midnight + 1],
                 perp_late=perp[midnight + 2], open=flat.astype(bool), seen_spot=spot[midnight], seen_perp=perp[midnight],
                 member=flat.astype(bool), liquidity=flat * 1e8, volume_spot=flat * 1e8, volume_perp=flat * 1e8, funding=funding,
                 basis=(perp / spot - 1)[midnight], basis_mean=(perp / spot - 1)[midnight], spot_vol=flat * 0.03, hedge_vol=flat * 0.001,
                 hedged=hedged, high=np.maximum(perp[:-1], perp[1:]), events=events)
