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
    "videopoker_analysis",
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
    """蒙特卡洛：对某游戏的某一下注项模拟 n 局，返回胜率/方差/回撤/路径等。

    风险指标：
        std          每局净收益的样本标准差
        ev_ci95      平均EV的95%置信区间半径（±1.96σ/√n）
        max_drawdown 累计净收益路径上的最大回撤（峰值−谷值，积分）
        path         降采样后的累计净收益路径（供前端画曲线）
    """
    registry = get_registry()
    game = registry.get(game_id)
    if game is None:
        return {"error": f"未知游戏 {game_id}"}
    if getattr(game, "multi_step", False):
        return {"error": "多步游戏（二十一点）不支持该模拟"}
    if n <= 0 or bet <= 0:
        return {"error": "n 与 bet 必须为正"}
    if n > 5_000_000:
        return {"error": "n 过大（上限 5,000,000）"}

    sim_seed = seed if seed is not None else RNG(None).randint(0, 2 ** 31)
    sim = type(game)(seed=sim_seed)
    wins = pushes = 0
    total_return = 0.0
    mean = variance_sum = 0.0
    cum = 0.0
    path = [0.0]
    sample_step = max(1, (n + 1) // 200)
    cur_peak = 0.0
    max_dd = 0.0
    for count in range(1, n + 1):
        result = sim.play(bet, dict(options))
        net = result.amount - bet
        if result.won:
            wins += 1
        elif result.amount == bet:
            pushes += 1                     # 平局（退还本金，净收益 0）
        total_return += result.amount
        delta = net - mean
        mean += delta / count
        variance_sum += delta * (net - mean)
        cum += net
        if count % sample_step == 0 or count == n:
            path.append(round(cum, 3))
        if cum > cur_peak:
            cur_peak = cum
        dd = cur_peak - cum
        if dd > max_dd:
            max_dd = dd

    avg_return = total_return / n
    ev = avg_return - bet
    win_rate = wins / n
    var = variance_sum / (n - 1) if n > 1 else 0.0
    std = var ** 0.5
    ci95 = 1.96 * std / (n ** 0.5)

    return {
        "game": game_id, "game_name": GAME_NAMES.get(game_id, game_id),
        "options": options, "n": n, "bet": bet, "seed": sim_seed,
        "win_rate": round(win_rate, 6),
        "push_rate": round(pushes / n, 6),
        "avg_return": round(avg_return, 3),
        "avg_ev": round(ev, 3),
        "ev_std": round(std, 3),
        "ev_ci95": round(ci95, 3),
        "max_drawdown": round(max_dd, 2),
        "sim_house_edge_pct": f"{-ev / bet * 100:.2f}%",
        "wins": wins,
        "path": path,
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
    理论参考假设各局独立，并计入样本两端的连败段。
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
        if result.amount >= bet:
            if cur:
                hist[cur] = hist.get(cur, 0) + 1
            cur = 0
        else:
            losses += 1
            cur += 1
            if cur > max_streak:
                max_streak = cur
    if cur:
        hist[cur] = hist.get(cur, 0) + 1

    q = losses / n                                  # 实测单局失败率
    seg_count = sum(hist.values())                  # 连败段总数
    avg_streak = (sum(k * v for k, v in hist.items()) / seg_count) if seg_count else 0.0
    return {
        "game": game_id, "game_name": GAME_NAMES.get(game_id, game_id),
        "n": n, "losses": losses, "q": round(q, 4),
        "histogram": {str(k): v for k, v in sorted(hist.items())},
        "expected_counts": {
            str(k): q**k * ((n - k - 1) * (1 - q)**2 + 2 * (1 - q)) if k < n else q**n
            for k in hist
        },
        "max_streak": max_streak,
        "avg_streak": round(avg_streak, 2),
    }

# ---------------------------------------------------------------------------
# 电子梭哈：蒙特卡洛策略对比
# ---------------------------------------------------------------------------
def videopoker_analysis(strategy="all_discard", n=50000, bet=10, seed=None):
    """蒙特卡洛模拟电子梭哈完整对局（发牌→持牌→换牌→结算）。

    strategy:
        "all_discard" : 全部重发（不用策略）
        "basic"       : 简单持牌策略（保留成对牌，否则全换）

    返回：RTP、庄家优势、各牌型频率、命中率。
    """
    from ..games.videopoker import VideoPoker, payoff_for_hand, basic_hold

    if n <= 0 or n > 1_000_000:
        return {"error": "n 需在 1 ~ 1,000,000 之间"}
    if strategy not in ("all_discard", "basic"):
        return {"error": "strategy 需为 all_discard 或 basic"}

    sim_seed = seed if seed is not None else RNG(None).randint(0, 2 ** 31)
    sim = VideoPoker(seed=sim_seed)

    total_return = 0.0
    wins = 0
    hand_freq = {}
    for _ in range(n):
        deck = __import__("casino.cards", fromlist=["Deck"]).Deck(rng=sim.rng)
        hand = deck.draw(5)

        if strategy == "basic":
            holds = basic_hold(hand)
        else:
            holds = []

        hold_set = set(holds)
        new_hand = [(hand[i] if i in hold_set else deck.draw(1)[0]) for i in range(5)]

        mult, name = payoff_for_hand(new_hand)
        if mult > 0:
            total_return += bet * (1 + mult)
            wins += 1
        hand_freq[name] = hand_freq.get(name, 0) + 1

    rtp = total_return / (n * bet)
    hit_rate = wins / n

    # 牌型频率
    freq_list = []
    for name, cnt in sorted(hand_freq.items(), key=lambda x: -x[1]):
        freq_list.append({"name": name, "count": cnt, "freq_pct": f"{cnt / n * 100:.2f}%"})

    return {
        "strategy": strategy,
        "strategy_name": "全部重发" if strategy == "all_discard" else "基础持牌",
        "n": n, "bet": bet, "seed": sim_seed,
        "rtp": round(rtp, 6),
        "rtp_pct": f"{rtp * 100:.2f}%",
        "house_edge_pct": f"{(1 - rtp) * 100:.2f}%",
        "hit_rate": round(hit_rate, 6),
        "hit_rate_pct": f"{hit_rate * 100:.2f}%",
        "hand_freq": freq_list,
    }
