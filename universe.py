import numpy as np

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
