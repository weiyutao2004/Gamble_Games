"""Exact heads-up showdown equity conditioned on a known board and hole cards."""
import re
from itertools import combinations
from math import isfinite

from ..cards import RANKS, SUITS, Card, best_hand

_DECK = tuple(Card(rank, suit) for rank in RANKS for suit in SUITS)
_SUIT_ALIASES = dict(zip("shdc", SUITS))


def _cards(text):
    cards = []
    for token in re.split(r"[\s,，]+", text.strip()):
        match = re.fullmatch(r"(10|[2-9TJQKA])([SHDC♠♥♦♣])", token.upper())
        if not match:
            raise ValueError("牌面格式无效。请使用 As、10h 或 A♠。")
        rank, suit = match.groups()
        cards.append(Card("10" if rank == "T" else rank, _SUIT_ALIASES.get(suit.lower(), suit)))
    return cards


def call_equity(hero_cards, opponent_hands, board_cards, pot, call):
    if pot + call <= 0:
        raise ValueError("跟注后底池必须大于零。")
    hero, board = _cards(hero_cards), _cards(board_cards)
    if len(hero) != 2 or len(board) not in (3, 4, 5):
        raise ValueError("需要两张自己的底牌和 3、4 或 5 张公共牌。")
    known = set(hero + board)
    if len(known) != len(hero) + len(board):
        raise ValueError("同一张牌不能重复使用。")
    hands = re.split(r"[;；\n]+", opponent_hands.strip())
    if not 1 <= len(hands) <= 12:
        raise ValueError("请输入 1 至 12 组对手底牌。")

    opponents = []
    seen = set()
    for text in hands:
        cards_text, separator, weight_text = text.partition("@")
        try:
            weight = float(weight_text) if separator else 1.0
            if not isfinite(weight) or not 0 < weight <= 1_000_000:
                raise ValueError
        except ValueError:
            raise ValueError("范围权重须大于零且不超过 1000000。") from None
        opponent = _cards(cards_text)
        if len(opponent) != 2:
            raise ValueError("每组对手底牌必须恰好有两张。")
        pair = frozenset(opponent)
        if len(pair) != 2 or pair & known:
            raise ValueError("对手底牌不能与已知牌重复。")
        if pair in seen:
            raise ValueError("对手范围中的底牌组合不能重复。")
        seen.add(pair)
        opponents.append((opponent, weight))

    wins = ties = losses = 0
    by_hand = []
    hero_scores = {}
    total_weight = sum(weight for _, weight in opponents)
    win_rate = tie_rate = loss_rate = 0.0
    for opponent, weight in opponents:
        remaining = [card for card in _DECK if card not in known and card not in opponent]
        w = t = l = 0
        for runout in combinations(remaining, 5 - len(board)):
            community = (*board, *runout)
            if runout not in hero_scores:
                hero_scores[runout] = best_hand((*hero, *community))[0]
            player_score = hero_scores[runout]
            other_score = best_hand((*opponent, *community))[0]
            w += player_score > other_score
            t += player_score == other_score
            l += player_score < other_score
        wins += w
        ties += t
        losses += l
        runouts = w + t + l
        share = weight / total_weight
        win_rate += share * w / runouts
        tie_rate += share * t / runouts
        loss_rate += share * l / runouts
        by_hand.append({
            "cards": [str(card) for card in opponent],
            "equity": (w + 0.5 * t) / runouts,
            "weight": share,
        })
    total = wins + ties + losses
    equity = win_rate + tie_rate / 2
    equal_equity = (wins + 0.5 * ties) / total
    for row in by_hand:
        row["ev"] = row["equity"] * (pot + call) - call
    distribution = []
    if call and pot / call <= 1000:
        distribution = [{"net": net, "probability": probability} for net, probability in
                        [(-1, loss_rate), ((pot - call) / (2 * call), tie_rate), (pot / call, win_rate)]
                        if probability > 0]
    return {
        "distribution": distribution, "wins": wins, "ties": ties, "losses": losses, "total": total,
        "win_rate": win_rate, "tie_rate": tie_rate, "loss_rate": loss_rate,
        "equal_ev": equal_equity * (pot + call) - call,
        "equity": equity, "break_even": call / (pot + call),
        "call_ev": equity * (pot + call) - call, "by_hand": by_hand,
    }
