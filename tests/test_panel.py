"""Build the daily tables from small made-up files, including a contract quoted per 1,000 coins."""
import json

import numpy as np
import polars as pl
import pytest

import panel
import universe

HOURS = 60 * 24
FIRST = panel.day("2022-01-01")


def write(folder, seed=1, change_after=None):
    rng = np.random.default_rng(seed)
    path = 0.02 * np.exp(np.cumsum(rng.normal(0, 0.004, HOURS + 1)))
    if change_after is not None:
        path[change_after:] *= np.random.default_rng(99).uniform(0.5, 2, HOURS + 1 - change_after)
    time = (FIRST * 24 + np.arange(HOURS, dtype=np.int64)) * panel.HOUR
    text = lambda x, n: [f"{v:.{n}f}" for v in x]
    candles = lambda x, n: pl.DataFrame(dict(time=time, open=text(x[:-1], n), close=text(x[1:], n), quote_volume=np.full(HOURS, 1e6)))
    perp = path * 1000 * 1.0005                                     # 5 bp above spot, per 1,000 coins
    rate = np.full(HOURS // 8, 0.0002)
    if change_after is not None:
        rate[-(-change_after // 8):] = -0.01
    files = {"spot_1h/AUSDT": candles(path, 8), "perp_1h/1000AUSDT": candles(perp, 6),
             "mark_1h/1000AUSDT": pl.DataFrame(dict(time=time, open=text(perp[:-1], 8), high=text(perp[:-1] * 1.01, 8), close=text(perp[1:], 8))),
             "funding/1000AUSDT": pl.DataFrame(dict(time=time[::8] + 7, rate=text(rate, 8), hours=np.full(HOURS // 8, 8)))}
    day = pl.DataFrame(dict(time=time[::24], quote_volume=np.full(60, 2.4e7)))
    files |= {"spot_1d/AUSDT": day, "perp_1d/1000AUSDT": day}
    for name, frame in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(folder / f"{name}.parquet")
        (folder / f"{name}.json").write_text(json.dumps(dict(first_month="2020-01")))
    (folder / "pairs.json").write_text(json.dumps({"1000AUSDT": ["AUSDT", 1000]}))
    pl.DataFrame(dict(day=FIRST + np.arange(60), symbol=["1000AUSDT"] * 60, liquidity=np.full(60, 1e7))).write_parquet(folder / "universe.parquet")
    return path, perp


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(panel, "DATA", tmp_path)
    monkeypatch.setattr(universe, "DATA", tmp_path)
    return tmp_path
