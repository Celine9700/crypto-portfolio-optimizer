import numpy as np
import pytest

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
    p.spot[80:, 0], p.perp[80:, 0] = p.spot[79, 0], p.perp[79, 0]
    p.seen_spot[80:, 0], p.seen_perp[80:, 0] = p.spot[79, 0], p.perp[79, 0]
    result = run(p, Top(p, None, 0.75), 65, 99)
    assert result.forced == [(p.first + 81, "C0")]                      # one missed day could be a halt, two is an exit
    exits = [e.split() for e in result.events if e.startswith("T") and int(e.split()[1]) >= (p.first + 80) * 24 and e.split()[2] == "0"]
    assert len(exits) == 1 and exits[0][-1] == "500000" and int(exits[0][4]) == int(p.spot[79, 0])
    assert result.lots[80 - 65, 0] > 0 and result.lots[81 - 65, 0] == 0
    assert account(result, tmp_path)["penalty"].sum() < 0
