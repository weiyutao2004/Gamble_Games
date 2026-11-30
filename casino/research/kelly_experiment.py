"""Compare proportional staking policies on paired simulated paths."""
from math import ceil, log, log1p
from random import Random
from statistics import median

from ..rng import RNG
from .analytic import full_fraction


def experiment(estimated_win, actual_win, payout, bankroll, fixed, rounds, paths,
               seed=None, estimated_push=0.0, actual_push=0.0):
    if estimated_win + estimated_push > 1 or actual_win + actual_push > 1:
        raise ValueError("每组胜率与退本率之和不能超过 1。")
    kelly = full_fraction(estimated_win, estimated_push, payout)
    policies = {"fixed": fixed, "full": kelly, "half": kelly / 2, "quarter": kelly / 4}
    actual_loss = 1 - (actual_win + actual_push)
    distribution = [(net, probability) for net, probability in
                    [(payout, actual_win), (0, actual_push), (-1, actual_loss)] if probability > 0]
    seed = RNG().randint(0, 2**32 - 1) if seed is None else seed
    rng = Random(seed)

    def outcomes():
        for _ in range(rounds):
            draw = rng.random()
            yield payout if draw < actual_win else 0 if draw < actual_win + actual_push else -1

    return _compare_paths(distribution, policies, bankroll, rounds, paths, seed, outcomes)


def _compare_paths(distribution, policies, bankroll, rounds, paths, seed, generate):
    largest = max(net for net, _ in distribution)
    if log(bankroll) + rounds * log1p(max(0, largest) * max(policies.values())) > 700:
        raise ValueError("参数组合超出数值范围，请减少局数、赔率或下注比例。")
    checkpoints = sorted({i * rounds // 40 for i in range(41)})
    sampled = {key: [[bankroll] * paths, *([] for _ in checkpoints[1:])] for key in policies}
    drawdowns = {key: [] for key in policies}
    below_half = dict.fromkeys(policies, 0)

    for _ in range(paths):
        outcomes = list(generate())
        for key, fraction in policies.items():
            wealth = peak = bankroll
            stake = bankroll * fraction
            max_drawdown = 0.0
            hit_half = False
            step = 1
            for i, net in enumerate(outcomes, 1):
                if key == "flat":
                    if wealth >= stake:
                        wealth += stake * net
                else:
                    wealth *= 1 + fraction * net
                peak = max(peak, wealth)
                max_drawdown = max(max_drawdown, 1 - wealth / peak)
                hit_half |= wealth < bankroll / 2
                if i == checkpoints[step]:
                    sampled[key][step].append(wealth)
                    step += 1
            drawdowns[key].append(max_drawdown)
            below_half[key] += hit_half

    def log_growth(fraction):
        if fraction == 1 and any(net == -1 for net, _ in distribution):
            return None
        return sum(probability * log1p(fraction * net) for net, probability in distribution)

    return {"rounds": rounds, "paths": paths, "seed": seed, "checkpoints": checkpoints,
            "actual_ev": sum(net * prob for net, prob in distribution),
            "strategies": [{
                "id": key,
                "fraction": fraction,
                "actual_log_growth": log_growth(fraction) if key != "flat" else None,
                "terminal_median": median(sampled[key][-1]),
                "terminal_p05": sorted(sampled[key][-1])[ceil(.05 * paths) - 1],
                "drawdown_median": median(drawdowns[key]),
                "drawdown_p95": sorted(drawdowns[key])[ceil(.95 * paths) - 1],
                "below_half_probability": below_half[key] / paths,
                "median_path": [median(point) for point in sampled[key]],
            } for key, fraction in policies.items()]}
