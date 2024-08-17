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


def test_multiplier_makes_the_two_legs_match(data):
    path, perp = write(data)
    p = panel.build(stop="2022-03-02")
    s, f = p.spot[:, 0] / panel.UNITS, p.perp[:, 0] / panel.UNITS
    assert s == pytest.approx(np.round(path[np.arange(60) * 24 + 1], 8) * 1000)
    assert p.basis[5, 0] == pytest.approx(5e-4, abs=1e-6)
    # Day 10 by hand: three settlements at 08:00, 16:00 and 00:00 on the mark, and the 01:00 to 01:00 price changes.
    marks = [np.round(perp[10 * 24 + h], 8) for h in (8, 16, 24)]
    expected = (s[11] - s[10] - f[11] + f[10] + 0.0002 * sum(marks)) / s[10]
    assert p.hedged[10, 0] == pytest.approx(expected, rel=1e-9)
    assert p.funding[10, 0] == pytest.approx(0.0006)


def test_later_files_do_not_change_what_was_known(data):
    write(data)
    before = panel.build(stop="2022-03-02")
    write(data, change_after=40 * 24 + 1)            # the 00:00 settlement and price of day 40 stay
    after = panel.build(stop="2022-03-02")
    for name in ("seen_spot", "seen_perp", "funding", "basis", "basis_mean", "spot_vol", "hedge_vol", "liquidity", "member"):
        assert np.array_equal(getattr(before, name)[:41], getattr(after, name)[:41], equal_nan=name != "member"), name
    assert np.array_equal(before.hedged[:39], after.hedged[:39])       # day 39 ends at 01:00 of day 40
    assert not np.allclose(before.seen_spot[41:], after.seen_spot[41:])
