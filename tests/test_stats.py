import numpy as np
import pytest

from stats import block_means, compare, holm


def test_holm_by_hand():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_block_means_match_a_direct_resample():
    x = np.random.default_rng(1).normal(size=23)
    rng = np.random.default_rng(9)
    starts = rng.integers(0, 23, (50, 3))
    index = (starts[:, :, None] + np.arange(10)) % 23
    direct = x[index.reshape(50, -1)[:, :23]].mean(1)
    assert np.allclose(block_means(x, 10, 50, 9), direct)


def test_interval_covers_and_gets_wider_when_days_cluster():
    rng = np.random.default_rng(2)
    noise = rng.normal(size=400)
    smooth = np.convolve(rng.normal(size=409), np.ones(10) / np.sqrt(10), "valid")
    flat = compare(noise, np.zeros(400))
    clustered = compare(smooth, np.zeros(400))
    assert flat["low"] < 0 < flat["high"]
    assert clustered["high"] - clustered["low"] > 1.5 * (flat["high"] - flat["low"])
    assert compare(noise + 1, np.zeros(400))["p"] < 0.001
