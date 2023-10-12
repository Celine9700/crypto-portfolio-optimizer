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
