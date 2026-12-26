"""Decide which coins were eligible on each day, using only what was known at the start of that day.

  python universe.py     writes data/universe.parquet and data/ever_eligible.json

On day d the volumes of days d-30 to d-1 are complete. A coin qualifies when both its markets have traded
for 90 days without a gap over a week. The 20 with the highest median of min(spot, perpetual) dollar volume are kept.
"""
import json
from pathlib import Path

import numpy as np
import polars as pl

DATA = Path(__file__).parent / "data"
DAY = 86_400_000
START, STOP = 18_901, 20_788     # days since 1970: 2021-10-01 to 2026-12-01 (exclusive)
AGE, WINDOW, SIZE, GAP = 90, 30, 20, 7


def listing_age(volume, old):
    """Days since trading began, restarting after a gap longer than a week. `old` marks an earlier start."""
    age = np.zeros(len(volume), int)
    begin, last = (-10_000 if old else None), (-1 if old else None)
    for d, v in enumerate(volume):
        if v > 0:
            if begin is None or (last is not None and d - last > GAP + 1):
                begin = d
            last = d
        age[d] = d - begin if begin is not None and last is not None and d - last <= GAP + 1 else 0
    return age


def rank(spot, perp, spot_old, perp_old):
    """Boolean membership [day, coin] from daily dollar volumes [day, coin]. Row d uses rows before d only."""
    days, coins = spot.shape
    both = np.minimum(spot, perp)
    ages = np.stack([np.minimum(listing_age(spot[:, i], spot_old[i]), listing_age(perp[:, i], perp_old[i]))
                     for i in range(coins)], axis=1)
    member = np.zeros((days, coins), bool)
    liquidity = np.zeros((days, coins))
    for d in range(WINDOW, days):
        liquidity[d] = np.median(both[d - WINDOW:d], axis=0)
        # The age is the age at the end of yesterday, and yesterday must have traded in both markets.
        fine = (ages[d - 1] >= AGE - 1) & (both[d - 1] > 0) & (liquidity[d] > 0)
        order = [i for i in np.lexsort((np.arange(coins), -liquidity[d])) if fine[i]]
        member[d, order[:SIZE]] = True
    return member, liquidity


def daily(folder, symbol):
    frame = pl.read_parquet(DATA / folder / f"{symbol}.parquet")
    volume = np.zeros(STOP - START)
    index = frame["time"].to_numpy() // DAY - START
    keep = (index >= 0) & (index < len(volume))
    volume[index[keep]] = frame["quote_volume"].to_numpy()[keep]
    first = json.loads((DATA / folder / f"{symbol}.json").read_text(encoding="utf-8"))["first_month"]
    return volume, first is not None and first < "2021-10"


def main():
    pairs = json.loads((DATA / "pairs.json").read_text(encoding="utf-8"))
    symbols = sorted(pairs)
    perp = [daily("perp_1d", s) for s in symbols]
    spot = [daily("spot_1d", pairs[s][0]) for s in symbols]
    volumes = [np.stack([x[0] for x in side], axis=1) for side in (spot, perp)]
    member, liquidity = rank(*volumes, [x[1] for x in spot], [x[1] for x in perp])
    member[:92] = False    # nothing is decided before 2022-01-01
    d, i = np.nonzero(member)
    pl.DataFrame({"day": d + START, "symbol": [symbols[k] for k in i], "liquidity": liquidity[d, i]}).write_parquet(DATA / "universe.parquet")
    ever = sorted({symbols[k] for k in i})
    (DATA / "ever_eligible.json").write_text(json.dumps(ever, ensure_ascii=False), encoding="utf-8")
    print(len(symbols), "pairs,", len(ever), "ever eligible,", member.sum(), "coin days, fewest per day", member[92:].sum(1).min())


if __name__ == "__main__":
    main()
