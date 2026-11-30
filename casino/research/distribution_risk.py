"""Risk and position sizing for a discrete distribution of net returns per unit."""
from bisect import bisect
from itertools import accumulate
from math import isclose, isfinite
from random import Random

from ..rng import RNG
from .kelly_experiment import _compare_paths


def parse_distribution(text):
    try:
        rows = [tuple(map(float, entry.split(":"))) for entry in text.split(";")]
        if not 1 <= len(rows) <= 100 or any(
            not (isfinite(net) and -1 <= net <= 1_000 and 0 < prob <= 1) for net, prob in rows
        ):
            raise ValueError
        total = sum(prob for _, prob in rows)
        if not isclose(total, 1, rel_tol=1e-8):
            raise ValueError
    except ValueError:
        raise ValueError("请输入 1 至 100 个净回报:概率组合，概率之和须为 1。") from None
    return [(net, probability / total) for net, probability in rows]


def full_fraction(distribution):
    def slope(fraction):
        return sum(
            float("-inf") if net == -1 and fraction == 1 else probability * net / (1 + fraction * net)
            for net, probability in distribution
        )
    if slope(0) <= 0:
        return 0.0
    if slope(1) >= 0:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(52):
        middle = (low + high) / 2
        if slope(middle) > 0:
            low = middle
        else:
            high = middle
    return low


def distribution_experiment(distribution, bankroll, fixed, rounds, paths, seed):
    fraction = full_fraction(distribution)
    policies = {"flat": fixed, "fixed": fixed, "full": fraction, "half": fraction / 2, "quarter": fraction / 4}
    seed = RNG().randint(0, 2**32 - 1) if seed is None else seed
    rng = Random(seed)
    returns, weights = zip(*distribution)
    limits = list(accumulate(weights))[:-1]

    def outcomes():
        return (returns[bisect(limits, rng.random())] for _ in range(rounds))

    return _compare_paths(distribution, policies, bankroll, rounds, paths, seed, outcomes)
