"""二十一点策略对比模拟器（研究用）。

不走 Blackjack 类的 session 多步机制，而是轻量回合模拟：
- 6 副牌，每局重新洗牌（与线上游戏一致的牌堆规模）；
- 庄家规则与线上一致：点数 <17 一律补牌（软 17 也停）；
- 结算与线上一致：天然 BJ 3:2、普通胜 1:1、平局退注；
- 不含 double / split / surrender（保持模型简单，便于教学对比）。

内置四种玩家策略：
    basic      简化基本策略（硬牌按庄家明牌分档；软牌 <=17 要）
    stand_17   点数 >=17 才停
    stand_16   点数 >=16 才停
    never_bust 一到 12 点就停（绝不主动爆牌）
"""
from ..cards import Deck, blackjack_value, is_blackjack
from ..rng import RNG

STRATEGIES = ["basic", "stand_17", "stand_16", "never_bust"]

STRATEGY_NAMES = {
    "basic": "基本策略",
    "stand_17": "≥17 停牌",
    "stand_16": "≥16 停牌",
    "never_bust": "绝不爆牌(≥12停)",
}

DEALER_HIT_UNTIL = 17


def _is_soft(hand) -> bool:
    """软牌：手中有 A 且把一张 A 按 11 计仍不爆（hard 总点 <=11）。"""
    if not any(c.rank == "A" for c in hand):
        return False
    hard = sum(1 if c.rank == "A" else c.bj_value for c in hand)
    return hard <= 11


def player_action(hand, dealer_up, strategy: str) -> str:
    """根据策略返回 'hit' 或 'stand'。

    hand       : 玩家手牌（Card 列表）
    dealer_up  : 庄家明牌（Card）
    strategy   : basic | stand_17 | stand_16 | never_bust
    """
    total = blackjack_value(hand)

    # 天然 BJ / 已到 21：必然停牌
    if total >= 21:
        return "stand"

    if strategy == "never_bust":
        return "hit" if total < 12 else "stand"

    if strategy == "basic":
        up = min(dealer_up.bj_value, 11)          # A 视作 11 档
        soft = _is_soft(hand)
        if soft:
            # 简化软牌策略：软 18 及以下要牌，软 19+ 停牌
            return "hit" if total <= 18 else "stand"
        # 硬牌
        if total >= 17:
            return "stand"
        if total >= 13:
            return "stand" if up <= 6 else "hit"  # 庄家明牌 2-6 弱，停
        if total == 12:
            return "stand" if 4 <= up <= 6 else "hit"
        return "hit"

    # stand_N 系列：达到阈值即停
    threshold = 17 if strategy == "stand_17" else 16
    soft = _is_soft(hand)
    eff = total if not soft else max(total, total)   # 软牌按最优值计（total 已是最优）
    return "stand" if eff >= threshold else "hit"


def _play_round(strategy: str, deck: Deck):
    """打一局，返回 (won, push, busted, amount)。amount 含本金；输为 0。"""
    player = deck.draw(2)
    dealer = deck.draw(2)

    # 天然黑杰克
    if is_blackjack(player) or is_blackjack(dealer):
        if is_blackjack(player) and is_blackjack(dealer):
            return False, True, False, 10           # 平局退注（bet=10 口径）
        if is_blackjack(player):
            return True, False, False, 25           # 3:2 -> 10+15
        return False, False, False, 0

    # 玩家行动
    while True:
        if player_action(player, dealer[0], strategy) == "stand":
            break
        player += deck.draw(1)
        if blackjack_value(player) > 21:
            return False, False, True, 0            # 爆牌

    # 庄家补牌（与线上规则一致：<17 补）
    while blackjack_value(dealer) < DEALER_HIT_UNTIL:
        dealer += deck.draw(1)

    p, d = blackjack_value(player), blackjack_value(dealer)
    if d > 21 or p > d:
        return True, False, False, 20               # 胜 1:1
    if p < d:
        return False, False, False, 0
    return False, True, False, 10                   # 平局退注


def compare_strategies(n=20000, bet=10, seed=None):
    """四种策略在同一随机流下各跑 n 局，返回对比数据。

    返回 [{strategy, name, win_rate, push_rate, bust_rate,
           avg_ev, house_edge_pct}, ...]
    """
    n = int(n)
    results = []
    for strat in STRATEGIES:
        rng = RNG(seed)
        deck = Deck(decks=6, rng=rng)
        wins = pushes = busts = 0
        total_amount = 0.0
        for _ in range(n):
            # 牌堆不足时重洗（6 副 312 张，平均每局 ~5.7 张，可打约 50 局）
            if len(deck.cards) < 20:
                deck = Deck(decks=6, rng=rng)
            won, push, busted, amount = _play_round(strat, deck)
            wins += won
            pushes += push
            busts += busted
            total_amount += amount
        avg_return = total_amount / n
        ev = avg_return - bet
        results.append({
            "strategy": strat,
            "name": STRATEGY_NAMES[strat],
            "win_rate": round(wins / n, 4),
            "push_rate": round(pushes / n, 4),
            "bust_rate": round(busts / n, 4),
            "avg_ev": round(ev, 4),
            "house_edge_pct": f"{-ev / bet * 100:.2f}%",
        })
    return {
        "n": n,
        "bet": bet,
        "seed": seed,
        "note": "6副牌、庄家<17补牌(软17停)、天然BJ 3:2；不含 double/split。",
        "results": results,
    }