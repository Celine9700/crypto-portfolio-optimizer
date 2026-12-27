import numpy as np
import pytest

from fetch import milliseconds, spot_name
from forecast import covariance, lagged_funding, ridge
from panel import carry_forward
from reference import as_text, replay
from simulate import MAINTENANCE, UNITS, Costs, Optimizer, Switch, Top, account, ledger_lines, run
from toy import market
from universe import listing_age, rank

LIMIT = int(MAINTENANCE * UNITS)


def strategies(p):
    signal = lagged_funding(p, 3)
    plan = np.repeat(signal[:, :, None], 3, axis=2)
    return {"top": Top(p, 2, 0.75), "all": Top(p, None, 0.75), "switch": Switch(p, signal * 7, 2, Costs().linear),
            "optimizer": Optimizer(p, plan, [1, 2, 4], 0.01, Costs())}


def test_a_ledger_worked_by_hand(tmp_path):
    # Buy 2 units at 100, short at 101, fees of 10 bp on both legs. Funding of 1% on a mark of 110.
    # Next day spot is 110 and the perpetual 112.
    events = [f"C {1000 * UNITS}", f"T 1 0 2000000 {100 * UNITS} {101 * UNITS} 100000 100000 0 0 0 0 0", "R 1",
              f"M 1 0 {500 * UNITS}", "H 1", f"F 8 0 1000000 {110 * UNITS}", f"V 25 0 {110 * UNITS} {112 * UNITS}", "E 25"]
    row = [int(x) / 1e22 for x in ledger_lines(events, tmp_path)[0].split()[2:9]]
    fee = 0.001 * 2 * 201
    assert row == pytest.approx([1000 + 20 - 22 + 2.2 - fee, 20, -22, 2.2, -fee, 0, 0])
    fields = ledger_lines(events, tmp_path)[0].split()
    # The wallet starts with 1000 - 200 - 0.402 and loses 2 x (500 - 101). It then holds 1.598 against a floor of 50.
    assert fields[-2] == "1" and int(fields[-1]) / 1e22 == pytest.approx(50 - (1000 - 200 - fee - 798))


@pytest.mark.parametrize("name", ["top", "all", "switch", "optimizer"])
def test_both_ledgers_agree_to_the_last_unit(name, tmp_path):
    p = market(days=100)
    result = run(p, strategies(p)[name], 65, 99)
    assert ledger_lines(result.events, tmp_path) == as_text(replay(result.events, LIMIT))
    table = account(result, tmp_path)
    parts = sum(table[k] for k in ("spot", "perp", "funding", "fee", "spread", "impact", "penalty"))
    assert 1_000_000 + parts.sum() == pytest.approx(table["equity"][-1], abs=1e-6)
    assert table["fee"].sum() < 0


def test_huge_and_tiny_prices_stay_exact(tmp_path):
    for price in (90_000.0, 0.0001):
        p = market(days=80, price=price)
        result = run(p, Top(p, None, 0.75), 65, 79, capital=100_000_000)
        assert ledger_lines(result.events, tmp_path) == as_text(replay(result.events, LIMIT))


def test_a_broken_file_is_refused(tmp_path):
    with pytest.raises(RuntimeError, match="out of order"):
        ledger_lines([f"C {UNITS}", "E 5", "E 4"], tmp_path)
    with pytest.raises(RuntimeError, match="negative"):
        ledger_lines([f"C {UNITS}", "T 1 0 -5 1 1 0 0 0 0 0 0 0"], tmp_path)


def test_a_delisted_coin_is_closed_at_its_last_price_with_a_penalty(tmp_path):
    p = market(days=100)
    p.open[80:, 0] = False
    p.member[80:, 0] = False
    p.volume_perp[80:, 0] = 0                                           # nothing trades any more
    p.spot[80:, 0], p.perp[80:, 0] = p.spot[79, 0], p.perp[79, 0]
    p.seen_spot[80:, 0], p.seen_perp[80:, 0] = p.spot[79, 0], p.perp[79, 0]
    result = run(p, Top(p, None, 0.75), 65, 99)
    assert result.forced == [(p.first + 81, "C0")]                      # one missed day could be a halt, two is an exit
    exits = [e.split() for e in result.events if e.startswith("T") and int(e.split()[1]) >= (p.first + 80) * 24 and e.split()[2] == "0"]
    assert len(exits) == 1 and exits[0][-1] == "500000" and int(exits[0][4]) == int(p.spot[79, 0])
    assert max(int(x) for x in exits[0][10:12]) < 200_000               # impact under 20 bp, from the last open day's volume
    assert result.lots[80 - 65, 0] > 0 and result.lots[81 - 65, 0] == 0
    assert account(result, tmp_path)["penalty"].sum() < 0


def perturb(p, day):
    """Change everything that happens after 00:00 of `day`."""
    rng = np.random.default_rng(0)
    for name in ("spot", "perp", "perp_late", "volume_spot", "volume_perp"):
        getattr(p, name)[day:] *= rng.uniform(0.5, 2, getattr(p, name)[day:].shape)
    for name in ("seen_spot", "seen_perp", "funding", "basis", "basis_mean", "spot_vol", "hedge_vol", "liquidity"):
        getattr(p, name)[day + 1:] *= rng.uniform(0.5, 2, getattr(p, name)[day + 1:].shape)
    p.hedged[day - 1:] = rng.normal(0, 0.05, p.hedged[day - 1:].shape)     # yesterday's return ends at 01:00 today


def test_changing_the_future_does_not_change_a_past_decision():
    day, buckets = 110, [(0, 1), (1, 3)]
    wants = []
    for change in (False, True):
        p = market(days=160)
        if change:
            perturb(p, day)
        plan = ridge(p, buckets, 0.1, warmup=80)
        now = np.array([0.1, 0.1, 0, 0, 0.05, 0])
        made = [Optimizer(p, plan, [1, 2], 0.01, Costs()), Optimizer(p, plan, [1, 2], 0.01, Costs(), aware=False, method="ewma"),
                Switch(p, lagged_funding(p, 3) * 7, 2, 10), Top(p, 2, 0.75)]
        wants.append([s.target(day, now, 1e6) for s in made] + [plan[80:day + 1], covariance(p, day, np.arange(6), "shrinkage")])
    for before, after in zip(*wants):
        assert np.array_equal(before, after)
    # The same change must reach later days, otherwise this test would prove nothing.
    p, q = market(days=160), market(days=160)
    perturb(q, day)
    assert not np.allclose(ridge(p, buckets, 0.1, warmup=80)[day + 31:], ridge(q, buckets, 0.1, warmup=80)[day + 31:])


def test_universe_ignores_today_and_waits_90_days():
    volume = np.full((200, 3), 1e6)
    volume[:50, 1] = 0                                 # listed on day 50
    volume[150:, 2] = 0                                # stops trading on day 150
    member, _ = rank(volume, volume, [True, False, True], [True, False, True])
    assert not member[:140, 1].any() and member[140:, 1].all()
    assert member[150, 2] and not member[151:, 2].any()   # on day 150 nobody can know yet
    later = volume.copy()
    later[120:] *= np.random.default_rng(0).uniform(0, 9, later[120:].shape)
    assert np.array_equal(rank(later, later, [True] * 3, [True] * 3)[0][:121], rank(volume, volume, [True] * 3, [True] * 3)[0][:121])


def test_a_long_gap_restarts_the_listing_clock():
    v = np.ones(60)
    v[20:23] = 0
    assert listing_age(v, False)[-1] == 59
    v[20:40] = 0                                       # as when LUNA was replaced by a new coin with the same ticker
    assert listing_age(v, False)[-1] == 19


def test_contract_multiplier_and_timestamps():
    assert spot_name("1000SHIBUSDT") == ("SHIBUSDT", 1000)
    assert spot_name("1000000MOGUSDT") == ("MOGUSDT", 1_000_000)
    assert spot_name("1INCHUSDT") == ("1INCHUSDT", 1)
    assert milliseconds("1735689600000000") == milliseconds("1735689600000") == 1_735_689_600_000


def test_last_price_is_carried_over_empty_bars():
    assert carry_forward(np.array([1.0, 9, 9, 2]), np.array([True, False, False, True])).tolist() == [1, 1, 1, 2]
