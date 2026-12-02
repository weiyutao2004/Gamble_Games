"""Exact Hold’em draw probabilities from the player's visible cards."""
from math import comb

from ..cards import RANKS, SUITS
from .holdem_equity import _cards, _DECK


_RANK_BITS = {rank: 1 << index for index, rank in enumerate(RANKS)}
_STRAIGHTS = tuple(0b11111 << start for start in range(9)) + (0b1111 << 9 | 1,)


def holdem_draw_odds(hand_text, board_text):
    hand, board = _cards(hand_text), _cards(board_text)
    known = set(hand + board)
    if len(hand) != 2 or len(board) not in (3, 4) or len(known) != len(hand) + len(board):
        raise ValueError("请输入两张底牌和三或四张公共牌，且牌面不能重复。")

    ranks = 0
    suits = [0] * len(SUITS)
    for card in known:
        ranks |= _RANK_BITS[card.rank]
        suits[SUITS.index(card.suit)] += 1
    remaining = [(_RANK_BITS[card.rank], SUITS.index(card.suit)) for card in _DECK if card not in known]

    def made_types(rank_mask):
        return max(suits) >= 5, any(rank_mask & straight == straight for straight in _STRAIGHTS)

    made = made_types(ranks)
    next_hits = [0, 0]
    river_hits = [0, 0]
    flop = len(board) == 3
    for index, (rank, suit) in enumerate(remaining):
        suits[suit] += 1
        after_one = ranks | rank
        for kind, made_next in enumerate(made_types(after_one)):
            next_hits[kind] += made_next
        if flop:
            for other_rank, other_suit in remaining[index + 1:]:
                suits[other_suit] += 1
                for kind, made_river in enumerate(made_types(after_one | other_rank)):
                    river_hits[kind] += made_river
                suits[other_suit] -= 1
        suits[suit] -= 1

    unseen = len(remaining)
    return {
        "street": "flop" if flop else "turn",
        "unseen": unseen,
        "rows": [
            {"kind": kind, "made": made[index], "outs": next_hits[index],
             "next_card": next_hits[index] / unseen,
             "by_river": river_hits[index] / comb(unseen, 2) if flop else next_hits[index] / unseen}
            for index, kind in enumerate(("flush", "straight"))
        ],
    }
