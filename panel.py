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

from universe import START, STOP, daily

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


def build(start="2022-01-01", stop="2026-04-01"):
    """Tables for days start to stop. Files are cut at 00:00 of `stop`, so later prices never enter memory."""
    first, last = day(start), day(stop)
    rows, hours = last - first, (last - first) * 24
    pairs = json.loads((DATA / "pairs.json").read_text(encoding="utf-8"))
    picked = pl.read_parquet(DATA / "universe.parquet").filter((pl.col("day") >= first) & (pl.col("day") < last))
    symbols = sorted(set(picked["symbol"]))
    shape = (rows, len(symbols))
    names = ("spot perp perp_late seen_spot seen_perp liquidity volume_spot volume_perp funding basis basis_mean spot_vol hedge_vol hedged").split()
    table = {n: np.full(shape, np.nan) for n in names}
    opened, member = np.zeros(shape, bool), np.zeros(shape, bool)
    high, events = np.full((hours, len(symbols)), np.nan), []
    where = {s: i for i, s in enumerate(symbols)}
    at = picked["day"].to_numpy() - first, np.array([where[s] for s in picked["symbol"]])
    member[at] = True
    table["liquidity"][at] = picked["liquidity"].to_numpy()
    notes = dict(mark_hours_missing=0, funding_events=0, funding_marks_missing=0, dropped_for_price_mismatch={})
    midnight = np.arange(rows) * 24
    for i, symbol in enumerate(symbols):
        so, sc, sv, po, pc, pv, mo, mh, rate = coin(symbol, *pairs[symbol], first, hours)
        table["volume_spot"][:, i] = daily("spot_1d", pairs[symbol][0])[0][first - START:last - START]
        table["volume_perp"][:, i] = daily("perp_1d", symbol)[0][first - START:last - START]
        spot_close, perp_close = carry_forward(sc, sv > 0), carry_forward(pc, pv > 0)
        fill = midnight + 1
        opened[:, i] = (sv[fill] > 0) & (pv[fill] > 0)
        before = midnight                    # the bar that opened at 00:00 closed at 01:00
        table["spot"][:, i] = np.where(sv[fill] > 0, so[fill], spot_close[before])
        table["perp"][:, i] = np.where(pv[fill] > 0, po[fill], perp_close[before])
        table["perp_late"][:, i] = np.where(pv[fill + 1] > 0, po[fill + 1], table["perp"][:, i])
        known = midnight[1:] - 1             # the last bar complete at 00:00
        table["seen_spot"][1:, i], table["seen_perp"][1:, i] = spot_close[known], perp_close[known]
        basis = perp_close / spot_close - 1
        table["basis"][1:, i] = basis[known]
        table["basis_mean"][1:, i] = trailing(basis, 24, np.mean)[known]
        table["spot_vol"][1:, i] = np.sqrt(24) * trailing(np.diff(np.log(spot_close), prepend=np.nan), 720, np.std)[known]
        table["hedge_vol"][1:, i] = np.sqrt(24) * trailing(np.diff(basis, prepend=np.nan), 168, np.std)[known]
        paid = np.nan_to_num(rate)
        to_date = np.concatenate([[0], np.cumsum(paid)])       # to_date[k] = settlements stamped before hour k
        table["funding"][1:, i] = (to_date[midnight[1:] + 1] - to_date[midnight[:-1] + 1]) / UNITS
        settled = np.flatnonzero(np.isfinite(rate))
        traded = np.maximum(po, pc)
        price = np.where(np.isfinite(mo[settled]), mo[settled], po[settled])
        notes["funding_marks_missing"] += int((~np.isfinite(mo[settled])).sum())
        notes["funding_events"] += len(settled)
        fine = np.isfinite(price)
        events.append(np.stack([settled[fine], rate[settled[fine]], price[fine]], axis=1).astype(np.int64))
        cash = np.zeros(hours + 1)
        np.add.at(cash, events[-1][:, 0] + 1, events[-1][:, 1] / UNITS * events[-1][:, 2])
        cash = np.cumsum(cash)
        s, p = table["spot"][:, i], table["perp"][:, i]
        # Settlements after this 01:00 and up to and including the next one belong to this day's holder.
        income = cash[midnight[1:] + 2] - cash[midnight[:-1] + 2]
        table["hedged"][:-1, i] = (np.diff(s) - np.diff(p) + income) / s[:-1]
        absent = ~np.isfinite(mh) & np.isfinite(traded)
        notes["mark_hours_missing"] += int((absent & (pv > 0)).sum())
        high[:, i] = np.where(np.isfinite(mh), mh, traded)
        odd = member[:, i] & ~(np.abs(table["basis"][:, i]) < 0.2)
        if odd.any():      # two legs a fifth apart are not the same thing, or are not both trading
            notes["dropped_for_price_mismatch"][symbol] = int(odd.sum())
            member[odd, i] = False
    return Panel(first, symbols, open=opened, member=member, high=high, events=events, notes=notes, **table)
