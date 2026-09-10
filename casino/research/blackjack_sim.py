"""二十一点策略对比模拟器（研究用，v2：完整基本策略 + Double）。

轻量回合模拟（不走 Blackjack 类的 session 多步机制）：
- 6 副牌，牌堆 <20 张时重洗（与线上游戏一致的牌堆规模）；
- 庄家规则与线上一致：点数 <17 一律补牌（软 17 也停）；
- 结算与线上一致：天然 BJ 3:2、普通胜 1:1、平局退注；
- 支持玩家 Double（首两张时追加等额押注、只摸一张后强制停牌）。

策略：
    basic      完整基本策略（硬牌/软牌 + Double 决策，按庄家明牌分档）
    stand_17   点数 >=17 才停（无 double）
    stand_16   点数 >=16 才停（无 double）
    never_bust 一到 12 点就停（绝不主动爆牌，无 double）
"""
from ..cards import Deck, blackjack_value, is_blackjack
from ..rng import RNG

STRATEGIES = ["basic", "stand_17", "stand_16", "never_bust"]

STRATEGY_NAMES = {
    "basic": "基本策略(含Double)",
    "stand_17": "≥17 停牌",
    "stand_16": "≥16 停牌",
    "never_bust": "绝不爆牌(≥12停)",
}

DEALER_HIT_UNTIL = 17


def _is_soft(hand) -> bool:
    """软牌：手中有 A 且把一张 A 按 11 计仍不爆（按 1 计的总点 <= 11）。"""
    hard = 0
    has_ace = False
    for c in hand:
        if c.rank == "A":
            has_ace = True
            hard += 1
        else:
            hard += c.bj_value
    return has_ace and hard <= 11


def player_action(hand, dealer_up, strategy: str, can_double: bool = False) -> str:
    """返回 'hit' / 'stand' / 'double'。

    total 为 blackjack_value 的最优值；soft 表示有 A 按 11 计仍不爆。
    """
    total = blackjack_value(hand)
    if total >= 21:
        return "stand"

    if strategy == "never_bust":
        return "hit" if total < 12 else "stand"

    if strategy == "stand_17":
        return "stand" if total >= 17 else "hit"
    if strategy == "stand_16":
        return "stand" if total >= 16 else "hit"

    if strategy == "basic":
        up = min(dealer_up.bj_value, 11)      # 庄家明牌档位：A 按 11
        soft = _is_soft(hand)
        if soft:
            # 软牌基本策略（标准表简化）
            if total >= 19:
                return "stand"
            if total == 18:
                if can_double and up in (3, 4, 5, 6):
                    return "double"
                return "stand" if up in (2, 7, 8) else "hit"
            if can_double and up in (4, 5, 6):
                return "double"
            return "hit"
        # 硬牌基本策略
        if total >= 17:
            return "stand"
        if can_double and total == 11:
            return "double"
        if can_double and total == 10 and 2 <= up <= 9:
            return "double"
        if can_double and total == 9 and 3 <= up <= 6:
            return "double"
        if total >= 13:
            return "stand" if up <= 6 else "hit"
        if total == 12:
            return "stand" if 4 <= up <= 6 else "hit"
        return "hit"

    raise ValueError(f"未知策略 {strategy}")


def _play_round(strategy: str, deck: Deck, bet: int = 10):
    """打一局。

    返回 (won, push, busted, amount, wagered)：
        amount  含本金的返还额，输为 0
        wagered 本局实际总押注（double 后 = 2×bet）
    """
    player = deck.draw(2)
    dealer = deck.draw(2)
    wagered = bet

    # 天然黑杰克
    if is_blackjack(player) or is_blackjack(dealer):
        if is_blackjack(player) and is_blackjack(dealer):
            return False, True, False, bet, wagered
        if is_blackjack(player):
            return True, False, False, bet + (bet * 3) // 2, wagered   # 3:2
        return False, False, False, 0, wagered

    can_double = len(player) == 2
    busted = False
    while True:
        act = player_action(player, dealer[0], strategy, can_double)
        if act == "double":
            wagered *= 2
            player += deck.draw(1)
            busted = blackjack_value(player) > 21
            break                                     # double 后强制一张停牌
        if act == "stand":
            break
        player += deck.draw(1)
        if blackjack_value(player) > 21:
            busted = True
            break

    if busted:
        return False, False, True, 0, wagered

    # 庄家补牌（与线上规则一致：<17 补，软 17 也停）
    while blackjack_value(dealer) < DEALER_HIT_UNTIL:
        dealer += deck.draw(1)

    p, d = blackjack_value(player), blackjack_value(dealer)
    if d > 21 or p > d:
        return True, False, False, wagered * 2, wagered
    if p < d:
        return False, False, False, 0, wagered
    return False, True, False, wagered, wagered


def compare_strategies(n=20000, bet=10, seed=None):
    """四种策略在同一随机流下各跑 n 局，返回对比数据（含方差与95%CI）。"""
    n = int(n)
    results = []
    for strat in STRATEGIES:
        rng = RNG(seed)
        deck = Deck(decks=6, rng=rng)
        wins = pushes = busts = 0
        total_amount = 0
        total_wagered = 0
        nets = []
        for _ in range(n):
            if len(deck.cards) < 20:
                deck = Deck(decks=6, rng=rng)
            won, push, busted, amount, wagered = _play_round(strat, deck, bet)
            wins += won
            pushes += push
            busts += busted
            total_amount += amount
            total_wagered += wagered
            nets.append(amount - wagered)
        avg_return = total_amount / n
        avg_wagered = total_wagered / n
        mean = sum(nets) / n
        var = sum((x - mean) ** 2 for x in nets) / (n - 1) if n > 1 else 0.0
        std = var ** 0.5
        ci95 = 1.96 * std / (n ** 0.5)
        ev = avg_return - avg_wagered                  # 每局平均净收益
        results.append({
            "strategy": strat,
            "name": STRATEGY_NAMES[strat],
            "win_rate": round(wins / n, 4),
            "push_rate": round(pushes / n, 4),
            "bust_rate": round(busts / n, 4),
            "avg_wagered": round(avg_wagered, 2),
            "avg_ev": round(ev, 4),
            "ev_std": round(std, 2),
            "ev_ci95": round(ci95, 4),
            "house_edge_pct": f"{-ev / bet * 100:.2f}%",
        })
    return {
        "n": n,
        "bet": bet,
        "seed": seed,
        "note": "6副牌、庄家<17补牌(软17停)、天然BJ 3:2；basic 含 Double，不含 split。",
        "results": results,
    }
