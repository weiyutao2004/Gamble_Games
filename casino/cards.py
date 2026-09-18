"""扑克牌数据模型与牌型工具。

被以下游戏共用：
- 百家乐  ：需要点数（A=1，取和个位）
- 二十一点：需要 21 点估值（A 可作 1 或 11）
- 梭哈    ：需要五张牌牌型估值与中文牌型名
"""
from collections import Counter
from itertools import combinations

from .rng import RNG

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]

# 点数映射：A 在百家乐/二十一点中记 1（21点另按 11 处理）
RANK_VALUES = {rank: idx + 1 for idx, rank in enumerate(RANKS)}


class Card:
    __slots__ = ("rank", "suit", "value")

    def __init__(self, rank: str, suit: str):
        self.rank = rank        # A, 2 .. K
        self.suit = suit        # ♠
        self.value = RANK_VALUES[rank]   # A=1, J=11, Q=12, K=13

    @property
    def bj_value(self) -> int:
        """二十一点中的牌值：A 先按 11 计，J/Q/K 记 10，其余按点数。"""
        if self.rank == "A":
            return 11
        return 10 if self.value > 10 else self.value

    def __repr__(self):
        return f"{self.rank}{self.suit}"

    def __eq__(self, other):
        return isinstance(other, Card) and self.rank == other.rank and self.suit == other.suit

    def __hash__(self):
        return hash((self.rank, self.suit))


# ---------------------------------------------------------------------------
# 通用牌堆
# ---------------------------------------------------------------------------

class Deck:
    """一副（或多副）洗好的牌；抽牌从顶部弹出。"""

    def __init__(self, decks: int = 1, rng: RNG = None):
        self.rng = rng or RNG()
        self.cards = [
            Card(rank, suit)
            for _ in range(decks)
            for suit in SUITS
            for rank in RANKS
        ]
        self.rng.shuffle(self.cards)

    def draw(self, n: int = 1):
        if len(self.cards) < n:
            raise ValueError("牌堆不足，需要重新洗牌")
        return [self.cards.pop() for _ in range(n)]


# ---------------------------------------------------------------------------
# 百家乐点数
# ---------------------------------------------------------------------------

def baccarat_total(cards) -> int:
    """百家乐点数。

    规则：A=1，2~9 按面值，10/J/Q/K 一律计 0 点（value>=10 的牌取个位即 0）。
    返回 0~9 的点数。
    """
    return sum(0 if c.value >= 10 else c.value for c in cards) % 10


# ---------------------------------------------------------------------------
# 二十一点点数
# ---------------------------------------------------------------------------

def blackjack_value(hand) -> int:
    """计算一手牌的最优 21 点值。

    规则：A 先按 11 计，若总点数超过 21，则逐张把 A 从 11 降为 1，
    直到不超过 21 或没有 A 可用为止。
    """
    total = sum(c.bj_value for c in hand)
    aces = sum(1 for c in hand if c.rank == "A")
    while total > 21 and aces > 0:
        total -= 10
        aces -= 1
    return total


def is_blackjack(hand) -> bool:
    """是否为天然黑杰克：两张牌且点数直接等于 21（即 A + 10/J/Q/K）"""
    return len(hand) == 2 and blackjack_value(hand) == 21


# ---------------------------------------------------------------------------
# 扑克牌型估值（梭哈比大小用）
# ---------------------------------------------------------------------------

# 牌型名称索引，与 evaluate_hand 返回的第一个元素对应
HAND_NAMES = ["高牌", "一对", "两对", "三条", "顺子", "同花", "葫芦", "四条", "同花顺"]


def _poker_values(hand) -> list:
    """扑克比较用点数：A 视为 14（顺子中的 A2345 特殊处理）"""
    return sorted(14 if c.rank == "A" else c.value for c in hand)


def _straight_high(vals: list) -> int | None:
    """判断是否为顺子，返回顺子的最大点数；不是则返回 None。

    特殊：A2345（轮顺）视为以 5 为顶。
    """
    uniq = sorted(set(vals))
    if len(uniq) == 5 and uniq[-1] - uniq[0] == 4:
        return uniq[-1]
    if set(vals) == {14, 2, 3, 4, 5}:
        return 5
    return None


def _groups_tiebreak(vals: list) -> tuple:
    """同牌型时的逐级比点：按 (出现次数, 点数) 从大到小展平。"""
    groups = sorted(Counter(vals).items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    result = []
    for value, count in groups:
        result.extend([value] * count)
    return tuple(result)


def evaluate_hand(hand) -> tuple:
    """评估一手五张牌，返回 (牌型等级 0~8, 比较用的可序列化元组)。

    等级越大牌越大；比较时会先比等级，再用比值元组逐位比较。
    例如：
        evaluate_hand([A♠K♠Q♠J♠T♠]) -> (8, 14)
    """
    vals = _poker_values(hand)
    is_flush = len({c.suit for c in hand}) == 1
    straight_high = _straight_high(vals)
    groups = sorted(Counter(vals).values(), reverse=True)

    if is_flush and straight_high:
        return (8, straight_high)                    # 同花顺
    if groups == [4, 1]:
        return (7, _groups_tiebreak(vals))           # 四条
    if groups == [3, 2]:
        return (6, _groups_tiebreak(vals))           # 葫芦
    if is_flush:
        return (5, tuple(sorted(vals, reverse=True)))# 同花
    if straight_high:
        return (4, straight_high)                    # 顺子
    if groups == [3, 1, 1]:
        return (3, _groups_tiebreak(vals))           # 三条
    if groups == [2, 2, 1]:
        return (2, _groups_tiebreak(vals))           # 两对
    if groups == [2, 1, 1, 1]:
        return (1, _groups_tiebreak(vals))           # 一对
    return (0, tuple(sorted(vals, reverse=True)))    # 高牌


def hand_name(hand) -> str:
    return HAND_NAMES[evaluate_hand(hand)[0]]

def best_hand(cards) -> tuple:
    """从 5 张以上的牌里挑出最强的 5 张。

    德州扑克用：2 张底牌 + 5 张公共牌 = 7 张，枚举 C(7,5)=21 种组合取最大。
    返回 (评分元组, 最强的那 5 张牌)；评分元组即 evaluate_hand 的返回值，
    可直接用 > < 比较大小（先比牌型等级，再比同型内的点数）。
    """
    cards = list(cards)
    if len(cards) < 5:
        raise ValueError("至少需要 5 张牌")
    best_score, best_five = None, None
    for combo in combinations(cards, 5):
        score = evaluate_hand(combo)
        if best_score is None or score > best_score:
            best_score, best_five = score, list(combo)
    return best_score, best_five
