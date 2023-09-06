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
