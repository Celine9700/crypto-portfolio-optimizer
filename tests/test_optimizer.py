from itertools import product

import numpy as np
import pytest
from scipy.optimize import minimize

from optimize import objective, solve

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
