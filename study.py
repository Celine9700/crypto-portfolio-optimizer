"""Everything both periods share: how strategies are built from the protocol, and every table that is reported."""
from multiprocessing import Pool
import pickle
from pathlib import Path

import numpy as np

import panel as panels
from forecast import BP, covariance, lagged_funding, ridge
from simulate import LOTS, MAINTENANCE, UNITS, Cash, Costs, Optimizer, Switch, Top, account, run
from stats import compare, daily_return, holm, summary

DATA = Path(__file__).parent / "data"
CAPITAL = 1_000_000
COSTS = {
    "base": Costs(),
    "earlier 1 bp": Costs(spot_fee=1, perp_fee=1, spot_spread=0, perp_spread=0, impact=0),
    "ordinary retail fees": Costs(spot_fee=10, perp_fee=5),
    "no impact": Costs(impact=0),
    "double impact": Costs(impact=1.0),
}
SHARED = {}


def lengths(buckets):
    return [b - a for a, b in buckets]


class Forecasts:
    """Forecast tables made once per process and reused."""

    def __init__(self, panel):
        self.panel, self.made = panel, {}

    def get(self, kind, buckets):
        key = kind, tuple(map(tuple, buckets))
        if key not in self.made:
            name, value = kind
            if name == "blend":              # half ridge, half the 30-day average of funding
                self.made[key] = (self.get(("ridge", value), buckets) + self.get(("lagged", 30), buckets)) / 2
            elif name == "ridge":
                self.made[key] = ridge(self.panel, buckets, value)
            else:
                self.made[key] = np.repeat(lagged_funding(self.panel, int(value))[:, :, None], len(buckets), axis=2)
        return self.made[key]
