"""Eight-deck outcome counts and paired fixed-stake bankroll paths."""
from collections import Counter
from functools import lru_cache
from math import ceil, perm
from random import Random
from statistics import median

from ..cards import Card
from ..games.baccarat import Baccarat, VARIANTS, banker_wants_third, player_wants_third
from ..rng import RNG


@lru_cache(maxsize=1)
def outcome_counts():
    # Eight decks contain 128 zero-value cards and 32 of each other point value.
    counts = [128] + [32] * 9
    point_cards = [Card(rank, "♠") for rank in ("10", "A", *map(str, range(2, 10)))]
    result = Counter()
    padding = {n: perm(416 - n, 6 - n) for n in (4, 5, 6)}

    def draws():
        for point, available in enumerate(counts):
            if available:
                counts[point] -= 1
                yield point, available
                counts[point] += 1

    def record(player, banker, banker_drew, used, weight):
        if player > banker:
            category = "player"
        elif player == banker:
            category = "tie"
        elif banker == 6:
            category = "banker_six"
        elif banker == 7 and banker_drew:
            category = "dragon_seven"
        else:
            category = "banker"
        result[category] += weight * padding[used]

    for p1, w1 in draws():
        for b1, w2 in draws():
            for p2, w3 in draws():
                for b2, w4 in draws():
                    player, banker = (p1 + p2) % 10, (b1 + b2) % 10
                    weight = w1 * w2 * w3 * w4
                    if max(player, banker) >= 8:
                        record(player, banker, False, 4, weight)
                    elif player_wants_third(player):
                        for extra, w5 in draws():
                            final_player = (player + extra) % 10
                            if banker_wants_third(banker, point_cards[extra]):
                                for last, w6 in draws():
                                    record(final_player, (banker + last) % 10, True, 6, weight * w5 * w6)
                            else:
                                record(final_player, banker, False, 5, weight * w5)
                    elif banker_wants_third(banker, None):
                        for last, w5 in draws():
                            record(player, (banker + last) % 10, True, 5, weight * w5)
                    else:
                        record(player, banker, False, 4, weight)
    return result


def baccarat_compare(pick, bet, bankroll, rounds, paths, seed=None):
    game = Baccarat()
    game._check_bet(bet)
    if pick not in game.picks:
        raise ValueError("请选择庄、闲或和。")
    if bankroll < bet:
        raise ValueError("起始资金须至少覆盖一注。")

    weights = outcome_counts()
    total = sum(weights.values())
    # These representatives provide precisely the fields relevant to payout.
    cases = {"player": (6, 5, 2), "tie": (6, 6, 2), "banker": (6, 8, 2),
             "banker_six": (4, 6, 2), "dragon_seven": (6, 7, 3)}
    order = list(cases)
    settlements = {}
    for variant in VARIANTS:
        returns = []
        for category, (player, banker, size) in cases.items():
            winner = category if category in ("player", "tie") else "banker"
            hand = {"player_total": player, "banker_total": banker, "winner": winner,
                    "player_cards": (), "banker_cards": ("A",) * size, "natural": False}
            returns.append(game._settle_result(bet, pick, hand, variant).amount - bet)
        settlements[variant] = returns

    seed = RNG().randint(0, 2**32 - 1) if seed is None else seed
    rng = Random(seed)
    event_weights = [weights[key] for key in order]
    paths_by_variant = {variant: [] for variant in VARIANTS}
    for _ in range(paths):
        events = rng.choices(range(len(order)), event_weights, k=rounds)
        for variant, returns in settlements.items():
            balance = peak = bankroll
            max_drawdown = 0.0
            for event in events:
                if balance < bet:
                    break
                balance += returns[event]
                peak = max(peak, balance)
                max_drawdown = max(max_drawdown, 1 - balance / peak)
            paths_by_variant[variant].append((balance - bankroll, max_drawdown, balance < bet))

    variants = []
    for variant, rule in VARIANTS.items():
        distribution = Counter()
        for category, net in zip(order, settlements[variant]):
            distribution[net] += weights[category]
        mean = sum(net * count for net, count in distribution.items()) / total
        pnl, drawdowns, halted = zip(*paths_by_variant[variant])
        sorted_pnl = sorted(pnl)
        variants.append({
            "id": variant, "name": rule.name, "note": rule.payout_rule, "ev": mean,
            "house_edge": -mean / bet, "std": (
                sum((net - mean)**2 * count for net, count in distribution.items()) / total
            )**.5,
            "distribution": [{"net": net, "probability": count / total} for net, count in sorted(distribution.items())],
            "terminal_median": median(pnl), "terminal_p05": sorted_pnl[ceil(.05 * paths) - 1],
            "terminal_p95": sorted_pnl[ceil(.95 * paths) - 1],
            "loss_probability": sum(value < 0 for value in pnl) / paths,
            "drawdown_p95": sorted(drawdowns)[ceil(.95 * paths) - 1],
            "out_of_stake": sum(halted) / paths,
        })
    return {"bet": bet, "bankroll": bankroll, "rounds": rounds, "paths": paths, "seed": seed,
            "event_probabilities": {key: count / total for key, count in weights.items()}, "variants": variants}
