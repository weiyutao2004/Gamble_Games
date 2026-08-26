"""研究核心：解析概率/期望计算 + 蒙特卡洛模拟。

本模块只做「科学计算」，不落盘、不计入玩家统计，纯为学习与研究。
随机一律走 casino.rng.RNG (seed 可复现)，结算复用游戏的 **play()**（不经路由层、
不读写 Player 单例），保证模拟结果与真实游戏完全一致。
"""
from ..rng import RNG
from ..games import get_registry
from .analytic import (
    roulette_bets,
    sicbo_bets,
    baccarat_bets,
    house_edge_roulette,
    house_edge_sicbo,
    house_edge_baccarat,
    gamblers_ruin_probs,
)

__all__ = [
    "house_table", "gamblers_ruin", "simulate", "strategy_compare", "streaks",
    "roulette_bets", "sicbo_bets", "baccarat_bets",
]

GAME_NAMES = {
    "roulette": "轮盘", "sicbo": "骰宝", "baccarat": "百家乐",
    "blackjack": "二十一点", "poker": "扑克（梭哈）", "slots": "老虎机",
}


def house_table():
    """汇总各游戏的庄家优势 / 期望表（解析值）。"""
    return {
        "roulette": {"name": "轮盘", "items": roulette_bets(),
                     "house_edge": house_edge_roulette()},
        "sicbo": {"name": "骰宝", "items": sicbo_bets(),
                  "house_edge": house_edge_sicbo()},
        "baccarat": {"name": "百家乐", "items": baccarat_bets(),
                     "house_edge": house_edge_baccarat()},
    }


def gamblers_ruin(wealth, goal, p, payout=1.0):
    """赌徒破产：返回破产/达成目标概率与期望对局数。"""
    if wealth <= 0 or goal <= wealth or not (0 < p < 1):
        return {"error": "参数需满足：wealth>0, goal>wealth, 0<p<1"}
    return gamblers_ruin_probs(wealth, goal, p, payout)


def simulate(game_id, options, n=1000, bet=10, seed=None):
    """蒙特卡洛：对某游戏的某一下注项模拟 n 局，返回胜率/均值/庄家优势等。"""
    registry = get_registry()
    game = registry.get(game_id)
    if game is None:
        return {"error": f"未知游戏 {game_id}"}
    if n <= 0 or bet <= 0:
        return {"error": "n 与 bet 必须为正"}

    # 用固定 seed 重建实例，保证可复现且不影响真实对局
    sim = type(game)(seed=seed if seed is not None else RNG(seed=None).randint(0, 2 ** 31))
    wins = 0
    total_return = 0.0
    for _ in range(n):
        result = sim.play(bet, dict(options))
        if result.won:
            wins += 1
        total_return += result.amount
    avg_return = total_return / n          # 平均返还（含本金）
    ev = avg_return - bet                  # 平均净收益
    win_rate = wins / n
    return {
        "game": game_id, "game_name": GAME_NAMES.get(game_id, game_id),
        "options": options, "n": n, "bet": bet, "seed": None,
        "win_rate": round(win_rate, 6),
        "avg_return": round(avg_return, 3),
        "avg_ev": round(ev, 3),
        "sim_house_edge_pct": f"{-ev / bet * 100:.2f}%",
        "wins": wins,
    }


def strategy_compare(n=20000, bet=10, seed=None):
    """二十一点策略对比：四种玩家策略在同一随机流下各跑 n 局。"""
    if n <= 0 or n > 200000:
        return {"error": "n 需在 1 ~ 200000 之间"}
    from .blackjack_sim import compare_strategies
    return compare_strategies(n=n, bet=bet, seed=seed)


def streaks(game_id, options=None, n=10000, bet=10, seed=None):
    """连败分布：模拟 n 局，统计连续未中（连败）长度的分布。

    返回：
        histogram : {长度k: 次数}（恰为 k 连败的段数）
        max_streak: 最长连败
        avg_streak: 连败段的平均长度
        q         : 实测单局失败率（供理论曲线对照）
    理论参考：长度恰为 k 的连败期望次数 ≈ n * q^k * (1-q)
    """
    registry = get_registry()
    game = registry.get(game_id)
    if game is None:
        return {"error": f"未知游戏 {game_id}"}
    if getattr(game, "multi_step", False):
        return {"error": "多步游戏不支持连败统计"}
    n = int(n)
    if n <= 0 or n > 500_000:
        return {"error": "n 需在 1 ~ 500000 之间"}

    sim = type(game)(seed=RNG(seed=None).randint(0, 2 ** 31) if seed is None else seed)
    options = dict(options or {})
    hist = {}
    cur = max_streak = 0
    losses = 0
    for _ in range(n):
        result = sim.play(bet, dict(options))
        if result.won:
            cur = 0
        else:
            losses += 1
            cur += 1
            hist[cur] = hist.get(cur, 0) + 1
            if cur > max_streak:
                max_streak = cur

    q = losses / n                                  # 实测单局失败率
    seg_count = sum(hist.values())                  # 连败段总数
    avg_streak = (sum(k * v for k, v in hist.items()) / seg_count) if seg_count else 0.0
    return {
        "game": game_id, "game_name": GAME_NAMES.get(game_id, game_id),
        "n": n, "losses": losses, "q": round(q, 4),
        "histogram": {str(k): v for k, v in sorted(hist.items())},
        "max_streak": max_streak,
        "avg_streak": round(avg_streak, 2),
    }