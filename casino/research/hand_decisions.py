"""Conditional EV for card decisions under explicitly stated models."""
from collections import Counter
from functools import lru_cache
from itertools import combinations, combinations_with_replacement
from math import comb, prod
from random import Random

from ..cards import best_hand, evaluate_hand, _straight_high
from ..games.holdem import blind_payout, dealer_qualifies, trips_payout
from ..games.videopoker import payoff_for_score
from ..rng import RNG
from .holdem_equity import _cards, _DECK


def _hand(text, size):
    hand = _cards(text)
    if len(hand) != size or len(set(hand)) != size:
        raise ValueError("请输入指定数量且互不重复的牌。")
    return hand


def video_poker_holds(text, full_house=None, flush=None):
    hand = _hand(text, 5)
    values = {card: 14 if card.rank == "A" else card.value for card in _DECK}
    available = {rank: {card.suit for card, value in values.items() if value == rank and card not in hand}
                 for rank in range(2, 15)}
    payouts = {6: full_house, 5: flush}
    # Group equivalent draws by rank multiset. Split off suited draws only
    # when all ranks are distinct, leaving exact counts for each payout.
    rows = []
    for n in range(6):
        additions = [(Counter(ranks), ranks) for ranks in combinations_with_replacement(available, 5 - n)]
        for held in combinations(hand, n):
            kept = Counter(values[card] for card in held)
            held_suits = {card.suit for card in held}
            histogram = Counter()
            for added, ranks in additions:
                if any(count > len(available[rank]) for rank, count in added.items()):
                    continue
                weight = prod(comb(len(available[rank]), count) for rank, count in added.items())
                counts = kept + added
                groups = sorted(counts.values(), reverse=True)
                if len(counts) == 5:
                    straight = _straight_high(list(counts))
                    eligible = _DECK_SUIT_NAMES if not held else held_suits if len(held_suits) == 1 else ()
                    suited = sum(all(suit in available[rank] for rank in ranks) for suit in eligible)
                    if suited:
                        histogram[(8 if straight else 5, straight or 0)] += suited
                    histogram[(4 if straight else 0, straight or 0)] += weight - suited
                elif groups == [2, 1, 1, 1]:
                    pair = next(rank for rank, count in counts.items() if count == 2)
                    histogram[(1, (pair,))] += weight
                else:
                    histogram[(_GROUP_RANKS[tuple(groups)], 0)] += weight
            gross = hits = 0
            payouts_by_net = Counter()
            for (rank, tie), count in histogram.items():
                payout, _ = payoff_for_score((rank, tie))
                if payouts.get(rank) is not None:
                    payout = payouts[rank]
                payouts_by_net[payout if payout else -1] += count
                if payout:
                    gross += count * (payout + 1)
                    hits += count
            total = comb(47, 5 - n)
            rows.append({"cards": [str(card) for card in held], "outcomes": total,
                         "hit_rate": hits / total, "ev": gross / total - 1,
                         "distribution": [{"net": net, "probability": count / total}
                                          for net, count in sorted(payouts_by_net.items()) if count]})
    return {"rows": sorted(rows, key=lambda row: -row["ev"])}


_DECK_SUIT_NAMES = frozenset(card.suit for card in _DECK)
_GROUP_RANKS = {(4, 1): 7, (3, 2): 6, (3, 1, 1): 3, (2, 2, 1): 2}
_BJ_WEIGHTS = [(value, 4 if value == 10 else 1) for value in range(2, 12)]


def blackjack_actions(player_text, dealer_text, bet, *, can_double=True):
    player = _cards(player_text)
    dealer, = _hand(dealer_text, 1)
    if not 2 <= len(player) <= 21:
        raise ValueError("请输入 2 至 21 张玩家手牌。")

    def add(total, soft, value):
        total += value
        soft += value == 11
        while soft and total > 21:
            total -= 10
            soft -= 1
        return total, soft

    @lru_cache(maxsize=None)
    def dealer_tail(total, soft):
        if total >= 17:
            return {total if total <= 21 else 22: 1.0}
        final = Counter()
        for value, weight in _BJ_WEIGHTS:
            for score, probability in dealer_tail(*add(total, soft, value)).items():
                final[score] += weight * probability / 13
        return final

    up = dealer.bj_value
    dealer_odds = Counter()
    for value, weight in _BJ_WEIGHTS:
        state = add(up, int(up == 11), value)
        results = {23: 1.0} if state[0] == 21 else dealer_tail(*state)
        for score, probability in results.items():
            dealer_odds[score] += probability * weight / 13

    @lru_cache(maxsize=None)
    def stand(total):
        if total > 21:
            return {-1: 1.0}
        probabilities = Counter()
        for score, probability in dealer_odds.items():
            net = 1 if score == 22 or score < total else -1 if score != total else 0
            probabilities[net] += probability
        return probabilities

    def mean(probabilities):
        return sum(net * probability for net, probability in probabilities.items())

    @lru_cache(maxsize=None)
    def hit(total, soft):
        probabilities = Counter()
        for value, weight in _BJ_WEIGHTS:
            for net, probability in optimal(*add(total, soft, value)).items():
                probabilities[net] += weight * probability / 13
        return probabilities

    def optimal(total, soft):
        if total > 21:
            return stand(total)
        return max((stand(total), hit(total, soft)), key=mean)

    total = soft = 0
    for card in player:
        total, soft = add(total, soft, card.bj_value)
    if total > 21:
        raise ValueError("玩家手牌已经爆牌。")
    if total == 21 and len(player) == 2:
        values = {"natural": (bet, {0: dealer_odds[23], (bet * 3 // 2) / bet: 1 - dealer_odds[23]})}
    else:
        values = {"stand": (bet, stand(total)), "hit": (bet, hit(total, soft))}
        if can_double and len(player) == 2:
            doubled = Counter()
            for value, weight in _BJ_WEIGHTS:
                for net, probability in stand(add(total, soft, value)[0]).items():
                    doubled[net] += weight * probability / 13
            values["double"] = (2 * bet, doubled)
    rows = [{"action": key, "ev": mean(probabilities) * stake, "stake": stake,
             "distribution": [{"net": net, "probability": p} for net, p in sorted(probabilities.items()) if p > 0]}
            for key, (stake, probabilities) in values.items()]
    return {"total": total, "soft": bool(soft), "rows": sorted(rows, key=lambda row: -row["ev"])}


def _rng(seed):
    seed = RNG().randint(0, 2**32 - 1) if seed is None else seed
    return seed, Random(seed)


def five_card_odds(text, samples, seed):
    hand = _hand(text, 5)
    remaining = [card for card in _DECK if card not in hand]
    hero = evaluate_hand(hand)
    seed, rng = _rng(seed)
    wins = ties = 0
    for _ in range(samples):
        score = evaluate_hand(rng.sample(remaining, 5))
        wins += hero > score
        ties += hero == score
    return {"seed": seed, "samples": samples, "win_rate": wins / samples,
            "tie_rate": ties / samples, "loss_rate": (samples - wins - ties) / samples}


def ultimate_holdem(hero_text, board_text, ante, trips, samples, seed):
    hero = _hand(hero_text, 2)
    board = _cards(board_text) if board_text.strip() else []
    if len(board) not in (0, 3, 5) or len(set(hero + board)) != len(hero) + len(board):
        raise ValueError("公共牌须为 0、3 或 5 张，且不能重复。")
    remaining = [card for card in _DECK if card not in hero and card not in board]
    missing = 5 - len(board)
    seed, rng = _rng(seed)
    if missing:
        runs = (rng.sample(remaining, 2 + missing) for _ in range(samples))
        # These policies describe when to commit, without using hidden cards.
        actions = {"4x": 4, "3x": 3, "wait_2x": 2, "wait_1x": 1} if not board else {"2x": 2, "wait_1x": 1}
    else:
        runs = combinations(remaining, 2)
        samples = comb(len(remaining), 2)
        actions = {"1x": 1, "fold": 0}
    totals = {action: [0, 0, 0, 0] for action in actions}
    outcomes = {action: Counter() for action in actions}
    for run in runs:
        community = board + list(run[2:])
        player, _ = best_hand(hero + community)
        dealer, _ = best_hand(list(run[:2]) + community)
        trips_net = trips_payout(trips, player)[0] - trips
        sign = (player > dealer) - (player < dealer)
        ante_net = sign * ante if dealer_qualifies(dealer) else 0
        blind_net = blind_payout(ante, player)[0] - ante if sign > 0 else sign * ante
        for action, mult in actions.items():
            amounts = (ante_net, blind_net, sign * mult * ante, trips_net) if mult else (-ante, -ante, 0, trips_net)
            outcomes[action][sum(amounts)] += 1
            for i, net in enumerate(amounts):
                totals[action][i] += net
    rows = []
    for action, net in totals.items():
        stake = (2 + actions[action]) * ante + trips
        rows.append({"action": action, "ante": net[0] / samples, "blind": net[1] / samples,
                     "play": net[2] / samples, "trips": net[3] / samples, "ev": sum(net) / samples,
                     "stake": stake,
                     "distribution": [{"net": value / stake, "probability": count / samples}
                                      for value, count in sorted(outcomes[action].items())]})
    return {"samples": samples, "seed": seed if missing else None, "exact": not missing, "rows": rows}


def slot_probabilities(samples, seed):
    from ..games.slots import LINES, PAYOUT, SYMBOLS, SYMBOL_WEIGHTS, Slots

    weights = [weight / sum(SYMBOL_WEIGHTS) for weight in SYMBOL_WEIGHTS]
    matches = [prob**3 for prob in weights]
    contributions = [5 * prob * PAYOUT[symbol] for prob, symbol in zip(matches, SYMBOLS)]
    hit = 0.0
    for n in range(1, len(LINES) + 1):
        for selected in combinations(LINES, n):
            groups = []
            for line in selected:
                points = set(line)
                overlapping = [group for group in groups if group & points]
                groups = [group for group in groups if group not in overlapping]
                groups.append(points.union(*overlapping))
            hit += (-1)**(n + 1) * prod(sum(prob**len(group) for prob in weights) for group in groups)

    seed, _ = _rng(seed)
    game = Slots(seed=seed)
    line_counts = Counter()
    pnl_counts = Counter()
    for _ in range(samples):
        result = game.play(10, {})
        line_counts[len(result.details.get("wins", []))] += 1
        pnl_counts[result.amount // 10 - 1] += 1
    return {"rtp": hit + sum(contributions), "hit": hit, "samples": samples, "seed": seed,
            "symbols": [{"symbol": symbol, "line_hit": match, "payout_contribution": contribution}
                        for symbol, match, contribution in zip(SYMBOLS, matches, contributions)],
            "counts": {n: line_counts[n] for n in range(len(LINES) + 1)},
            "distribution": [{"net": net, "probability": count / samples} for net, count in sorted(pnl_counts.items())]}
