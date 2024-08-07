"""Turn hourly files into the daily tables that decisions and the ledger use.

Clock for day d (UTC): everything stamped up to 00:00 is known, the decision is made, and trades fill at the opening
price of the 01:00 hourly bar. The holding then runs to the 01:00 open of day d+1.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
import json
from pathlib import Path

import numpy as np
import polars as pl

from universe import START, daily

DATA = Path(__file__).parent / "data"
HOUR = 3_600_000
UNITS = 10 ** 8


def day(text):
    return (date.fromisoformat(text) - date(1970, 1, 1)).days


def label(number):
    return (date(1970, 1, 1) + timedelta(days=int(number))).isoformat()


@dataclass
class Panel:
    first: int                   # day number of row 0
    symbols: list
    spot: np.ndarray             # fill prices at 01:00, or the last traded price when the bar is empty
    perp: np.ndarray
    perp_late: np.ndarray        # perpetual price an hour after the fill, for the delayed-hedge stress
    open: np.ndarray             # both markets traded in the 01:00 bar
    seen_spot: np.ndarray        # last prices known at the 00:00 decision
    seen_perp: np.ndarray
    member: np.ndarray           # eligible at the decision
    liquidity: np.ndarray        # trailing 30-day median of the thinner market's dollar volume
    volume_spot: np.ndarray      # dollar volume of the day itself, used only to charge impact
    volume_perp: np.ndarray
    funding: np.ndarray          # sum of rates settled in the 24 hours to 00:00
    basis: np.ndarray            # perpetual over spot minus one at the last close
    basis_mean: np.ndarray       # the same, averaged over the last 24 hourly closes
    spot_vol: np.ndarray         # daily volatility of spot from 30 days of hourly returns
    hedge_vol: np.ndarray        # daily volatility of the basis from 7 days of hourly changes
    hedged: np.ndarray           # return of the hedged pair from this 01:00 to the next, per dollar of spot
    high: np.ndarray             # hourly high of the mark price [hour from 00:00 of row 0, coin]
    events: list = field(default_factory=list)   # per coin: (hour index, rate in 1e-8, mark in 1e-8 dollars)
    notes: dict = field(default_factory=dict)

    @property
    def days(self):
        return np.arange(self.first, self.first + len(self.spot))


def carry_forward(values, valid):
    """Replace entries that are not valid with the latest valid one above them."""
    index = np.where(valid, np.arange(len(values)), -1)
    index = np.maximum.accumulate(index)
    return np.where(index >= 0, values[np.maximum(index, 0)], np.nan)


def trailing(values, window, function):
    """function over the `window` rows ending at each row, NaN before that many rows exist."""
    out = np.full(len(values), np.nan)
    if len(values) >= window:
        out[window - 1:] = function(np.lib.stride_tricks.sliding_window_view(values, window), axis=1)
    return out


def coin(symbol, spot_symbol, multiple, first, hours):
    """Hourly arrays for one coin, cut off after `hours` hours."""
    begin = first * 24

    def load(folder, name, columns):
        frame = pl.read_parquet(DATA / folder / f"{name}.parquet")
        at = (frame["time"].to_numpy() + HOUR // 2) // HOUR - begin    # funding stamps can be a few ms late
        keep = (at >= 0) & (at < hours)
        out = []
        for c in columns:
            full = np.full(hours, np.nan)
            full[at[keep]] = frame[c].cast(pl.Float64).to_numpy()[keep]
            out.append(full)
        return out

    so, sc, sv = load("spot_1h", spot_symbol, ("open", "close", "quote_volume"))
    po, pc, pv = load("perp_1h", symbol, ("open", "close", "quote_volume"))
    mo, mh = load("mark_1h", symbol, ("open", "high"))
    rate = load("funding", symbol, ("rate",))[0]
    # A contract unit is `multiple` coins, so spot prices are quoted per contract unit.
    so, sc = (np.rint(x * UNITS) * multiple for x in (so, sc))
    po, pc, mo, mh = (np.rint(x * UNITS) for x in (po, pc, mo, mh))
    return so, sc, np.nan_to_num(sv), po, pc, np.nan_to_num(pv), mo, mh, np.rint(rate * UNITS)
