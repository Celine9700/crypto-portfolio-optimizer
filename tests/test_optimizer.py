from itertools import product

import numpy as np
import pytest
from scipy.optimize import minimize

from optimize import objective, solve
from simulate import Costs, Optimizer, Switch, run
from toy import market

CAPS = dict(gross_cap=0.75, turnover_cap=0.5)


def small(seed, steps=2, coins=2):
    rng = np.random.default_rng(seed)
    root = rng.normal(0, 12, (30, coins))
    return dict(now=np.array([0.14, 0.02])[:coins], forecast=rng.normal(3, 6, (steps, coins)), lengths=[1, 3][:steps],
                covariance=root.T @ root / 30, risk=0.05, linear=np.full(coins, 6.0), impact=np.full(coins, 20.0))


@pytest.mark.parametrize("seed", range(4))
def test_two_coins_two_steps_match_brute_force(seed):
    problem = small(seed)
    grid = np.linspace(0, 0.15, 16)
    path = solve(**problem, coin_cap=np.full(2, 0.15), **CAPS)
    best = max(objective(np.array(c).reshape(2, 2), **problem) for c in product(grid, repeat=4))
    ours = objective(path, **problem)
    assert ours >= best - 1e-6                      # no grid point beats the solver
    assert ours - best < 0.1                        # and the grid gets close, so the solver is not inventing value


def test_larger_problem_matches_an_independent_solver():
    rng = np.random.default_rng(7)
    n, steps = 3, 2
    root = rng.normal(0, 10, (40, n))
    problem = dict(now=np.array([0.1, 0.0, 0.05]), forecast=rng.normal(4, 4, (steps, n)), lengths=[1, 4], covariance=root.T @ root / 40,
                   risk=0.1, linear=np.zeros(n), impact=np.full(n, 15.0))
    path = solve(**problem, coin_cap=np.full(n, 0.15), gross_cap=0.3, turnover_cap=0.2)
    limits = [{"type": "ineq", "fun": lambda x, t=t: 0.3 - x.reshape(steps, n)[t].sum()} for t in range(steps)]
    before = lambda x: np.vstack([problem["now"], x.reshape(steps, n)[:-1]])
    limits += [{"type": "ineq", "fun": lambda x, t=t: 0.2 - np.abs(x.reshape(steps, n) - before(x))[t].sum()} for t in range(steps)]
    best = min((minimize(lambda x: -objective(x.reshape(steps, n), **problem), rng.uniform(0, 0.1, n * steps), method="SLSQP",
                         bounds=[(0, 0.15)] * (n * steps), constraints=limits, options=dict(ftol=1e-12, maxiter=500)) for _ in range(8)),
               key=lambda r: r.fun if r.success else np.inf)
    assert objective(path, **problem) == pytest.approx(-best.fun, abs=1e-3)


def test_one_coin_closed_form():
    # maximise f h - r/2 s h^2 - c (h - now): the first-order condition gives h = (f - c) / (r s).
    path = solve(np.zeros(1), np.array([[20.0]]), [1], np.array([[400.0]]), 0.5, np.array([5.0]), np.zeros(1), np.ones(1), 0.75, 0.5)
    assert path[0, 0] == pytest.approx(15 / 200, abs=1e-6)


def test_not_trading_is_optimal_when_the_gain_is_below_the_cost():
    now = np.array([0.15, 0.0])
    # Coin B earns 1 bp a day more for 3 days. Moving costs 10 bp out and 10 bp in.
    problem = dict(now=now, forecast=np.array([[2.0, 3.0]]), lengths=[3], covariance=np.zeros((2, 2)), risk=0.0,
                   linear=np.full(2, 10.0), impact=np.zeros(2))
    limits = dict(coin_cap=np.full(2, 0.15), gross_cap=0.15, turnover_cap=0.5)
    assert np.allclose(solve(**problem, **limits)[0], now, atol=1e-6)
    # The same choice without the cost term moves everything.
    assert np.allclose(solve(**problem | dict(linear=np.zeros(2)), **limits)[0], [0, 0.15], atol=1e-5)
    # And a gain above 20 bp is worth taking.
    better = problem | dict(forecast=np.array([[2.0, 9.0]]))
    assert np.allclose(solve(**better, **limits)[0], [0, 0.15], atol=1e-5)


def test_waiting_uses_later_forecasts():
    # Good now but bad from tomorrow: a plan over both dates refuses to pay to get in.
    common = dict(now=np.zeros(1), covariance=np.zeros((1, 1)), risk=0.0, linear=np.array([4.0]), impact=np.zeros(1),
                  coin_cap=np.full(1, 0.15), **CAPS)
    assert solve(forecast=np.array([[5.0]]), lengths=[1], **common)[0, 0] == pytest.approx(0.15, abs=1e-6)
    assert solve(forecast=np.array([[5.0], [-3.0]]), lengths=[1, 5], **common)[0, 0] == pytest.approx(0.0, abs=1e-6)


def test_limits_hold():
    rng = np.random.default_rng(3)
    now = np.array([0.12, 0.05, 0, 0, 0, 0, 0, 0])
    path = solve(now, rng.normal(30, 5, (4, 8)), [1, 1, 2, 3], np.eye(8), 0.01, np.full(8, 1.0), np.full(8, 5.0),
                 np.array([0.12, 0.15, 0.15, 0.15, 0.15, 0.15, 0.15, 0.15]), **CAPS)
    moves = np.abs(np.diff(np.vstack([now, path]), axis=0)).sum(1)
    assert path.min() >= 0 and path.max() <= 0.15 + 1e-6 and path[:, 0].max() <= 0.12 + 1e-6
    assert path.sum(1).max() <= 0.75 + 1e-6 and moves.max() <= 0.5 + 1e-6


def test_tail_limit_caps_the_mean_of_the_worst_days():
    rng = np.random.default_rng(5)
    r = rng.standard_t(3, (100, 4)) * 10
    args = (np.zeros(4), np.full((1, 4), 10.0), [5], np.eye(4), 0.0, np.zeros(4), np.zeros(4), np.full(4, 0.15), 0.6, 0.75)
    free, held = solve(*args)[0], solve(*args, scenarios=r, tail_limit=3.0)[0]
    worst = lambda h: -np.sort(r @ h)[:5].mean()
    assert worst(free) > 3.5 and worst(held) == pytest.approx(3.0, abs=1e-3)


def test_switch_rule_keeps_a_coin_until_the_gain_covers_both_moves():
    p = market(coins=6)
    signal = np.tile([3.0, 3.0, 3.0, 3.0, 2.0, 0.0], (len(p.spot), 1))
    now = np.array([0.15] * 5 + [0.0])
    rule = Switch(p, signal * 10, buffer=5, linear=10)
    rule.expected[50, 5] = 44                     # gains 24 bp over ten days, needs 25
    assert np.allclose(rule.target(50, now, 1e6), now) and rule.log[-1][-1] is False
    rule.expected[50, 5] = 46                     # gains 26 bp
    assert np.allclose(rule.target(50, now, 1e6), [0.15] * 4 + [0, 0.15])


def test_switch_rule_restores_the_collateral_reserve_after_a_rally():
    p = market(coins=6)
    rule = Switch(p, np.zeros((len(p.spot), 6)), buffer=5, linear=10)
    assert np.allclose(rule.target(50, np.array([0.17] * 5 + [0.0]), 1e6), [0.15] * 5 + [0])
    assert np.allclose(rule.target(50, np.array([0.155] * 5 + [0.0]), 1e6), [0.155] * 5 + [0])


def test_cost_blind_control_pays_the_same_realised_costs():
    p = market()
    forecast = np.repeat(np.nan_to_num(p.funding)[:, :, None] * 1e4, 2, axis=2)
    make = lambda aware: Optimizer(p, forecast, [1, 3], 0.01, Costs(), aware=aware, turnover_cap=0.5)
    blind, aware = (run(p, make(a), 65, 100) for a in (False, True))
    trades = lambda r: [e.split() for e in r.events if e[0] == "T"]
    assert len(trades(blind)) > len(trades(aware))
    assert {tuple(t[6:10]) for t in trades(blind) + trades(aware)} == {("50000", "30000", "10000", "10000")}
