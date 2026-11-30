"""解析（公式/穷举）概率与期望计算。

约定：
- 收益均以「净收益」计（下注 1 单位的赌注，返还 amount 含本金）：
    EV = Σ P(命中) × (赔率倍数) − P(未中) × 1
  （命中时净赚 multiplier，未中时净亏 1。）
- 庄家优势 house_edge = −EV（正值表示玩家平均每下注 1 单位亏损），
  roulette 庄家优势或有四舍五入，展示用百分比。
"""
from itertools import product
from math import comb, exp, expm1, isclose, log


# ============================================================
# 轮盘（欧洲单 0，37 格）
# ============================================================
RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def roulette_bets():
    """返回轮盘全部下注项的解析信息：[(label, p_win, payout, ev)]，payout 不含本金。"""
    n = 37
    bets = [
        ("单号 straight (0~36)", 1 / n, 35),
        ("红 / 黑", 18 / n, 1),
        ("奇 / 偶", 18 / n, 1),
        ("低 1-18 / 高 19-36", 18 / n, 1),
        ("区域 1-12 / 13-24 / 25-36", 12 / n, 2),
        ("列 1 / 2 / 3", 12 / n, 2),
    ]
    return [(label, round(p, 6), mult, round(p * mult - (1 - p), 6)) for label, p, mult in bets]


def house_edge_roulette():
    """欧式轮盘整体庄家优势（对表中各下注项恒定，包括押 0）。"""
    table = roulette_bets()
    # 用标准 1:1 项展示统一结果
    label, p, mult, ev = table[1]
    edge = -ev
    return {
        "label": label,
        "p_win": p,
        "ev": round(ev, 6),
        "house_edge": round(edge, 6),
        "house_edge_pct": f"{edge * 100:.2f}%",
        "note": "欧式单 0 轮盘，表中各类下注项目的庄家优势相同，包括单押 0。",
    }


# ============================================================
# 骰宝（三颗 6 面骰子，216 种等可能组合）
# ============================================================
def _all_dice():
    return list(product(range(1, 7), repeat=3))


def sicbo_bets():
    """骰宝各下注项的解析胜率/期望（穷举 216 种组合）。"""
    combos = _all_dice()
    total = len(combos)  # 216

    def count(pred):
        return sum(1 for c in combos if pred(c))

    bets = []
    # 大/小：全围（三骰相同）时判负
    big = count(lambda c: len(set(c)) != 1 and sum(c) >= 11)
    small = count(lambda c: len(set(c)) != 1 and sum(c) <= 10)
    bets.append(("大 (11-17)（全围输）", big, 1))
    bets.append(("小 (4-10)（全围输）", small, 1))
    # 单/双：全围判负
    odd = count(lambda c: len(set(c)) != 1 and sum(c) % 2 == 1)
    even = count(lambda c: len(set(c)) != 1 and sum(c) % 2 == 0)
    bets.append(("单（全围输）", odd, 1))
    bets.append(("双（全围输）", even, 1))
    # 任一全围（任意三点相同）：111~666 共 6 种组合
    any_t = count(lambda c: len(set(c)) == 1)
    bets.append(("任一全围", any_t, 24))
    # 指定全围（指定某一点数三骰相同）：每种点数恰 1 组合 = 1/216
    # 注意：不能把“任一全围”的 6/216 当作“指定全围”的概率！
    for pt in range(1, 7):
        cnt = sum(1 for c in combos if len(set(c)) == 1 and c[0] == pt)
        bets.append((f"指定全围 {pt} 点", cnt, 180))

    # 点数总和
    sum_payout = {
        4: 50, 5: 18, 6: 14, 7: 12, 8: 8, 9: 6,
        10: 6, 11: 6, 12: 6, 13: 8, 14: 12, 15: 14, 16: 18, 17: 50,
    }
    return [
        (label, round(cnt / total, 6), mult, round(cnt / total * mult - (1 - cnt / total), 6))
        for label, cnt, mult in bets
    ] + [
        (f"点数和 {s}（{mult}:1）", round(sum(1 for c in combos if sum(c) == s) / total, 6), mult,
         round(sum(1 for c in combos if sum(c) == s) / total * mult - (1 - sum(1 for c in combos if sum(c) == s) / total), 6))
        for s, mult in sum_payout.items()
    ]


def house_edge_sicbo():
    """返回骰宝几个代表性下注项的庄家优势。"""
    rows = []
    for label, p, mult, ev in sicbo_bets():
        if label in ("大 (11-17)（全围输）", "任一全围", "指定全围 3 点", "点数和 4（50:1）"):
            rows.append({
                "label": label, "p_win": p, "payout": mult, "ev": ev,
                "house_edge_pct": f"{-ev * 100:.2f}%",
            })
    return rows


# ============================================================
# 百家乐（简化：庄/闲/和）
# ============================================================
def baccarat_bets():
    """百家乐庄/闲/和（三态结算：胜 / 负 / 和局退本）。

    采用广泛采用的近似概率（8 副牌）：
        P(闲)≈0.4462, P(庄)≈0.4586, P(和)≈0.0952

    注意：与二态游戏不同，百家乐存在“和局退还押注”，因此不能套用
        EV = p*m - (1-p)
    （那是把平局也按净亏 1 处理）。正确的期望口径为：
        EV = P(胜)*m + P(和)*0 - P(负) = P(胜)*m - P(负)
    """
    bets = [
        # (label, p_win, p_tie, mult, note)
        ("闲 (Player)", 0.4462466093, 0.0951559680, 1.00, "1:1"),
        ("庄 (Banker)", 0.4585974226, 0.0951559680, 0.95, "0.95:1（抽水5%）"),
        ("和 (Tie)", 0.0951559680, 0.0, 8.00, "8:1"),
    ]
    out = []
    for label, p_win, p_tie, mult, note in bets:
        p_lose = 1 - p_win - p_tie
        ev = p_win * mult - p_lose
        out.append({
            "label": label,
            "p_win": round(p_win, 4),
            "push_rate": round(p_tie, 4),      # 平局（退还押注，EV 记 0）
            "payout": mult,
            "ev": round(ev, 4),
            "note": note,
            "house_edge_pct": f"{-ev * 100:.2f}%",
        })
    return out


def house_edge_baccarat():
    return baccarat_bets()


# ============================================================
# 赌徒破产问题 (Gambler's Ruin)
# ============================================================
def gamblers_ruin_probs(wealth, goal, p, payout=1.0, q=None):
    """闭式求解公平赌博的赌徒破产问题（资产随机游走 0..goal）。

    模型：每局以概率 p 净赢 1 单位（payout 默认=1），以概率 q 净输 1 单位；
    资产到达 0（破产）或 goal（达成目标）即停止。

    标准闭式解（设 r = q/p）：
      - p == 0.5 :  P_ruin = 1 - i/N ;            E[T] = i*(N-i)
      - p != 0.5 :  P_ruin = (r^i - r^N)/(1 - r^N)
                    E[T] = [ i - N*(1-r^i)/(1-r^N) ] / (q - p)
    其中 i = wealth(本金), N = goal(目标)。
    """
    if q is None:
        q = 1 - p
    N = int(goal)
    i = int(wealth)
    if i <= 0 or N <= i or not (0 < p < 1):
        return {"error": "需满足 0 < wealth < goal 且 0 < p < 1"}

    if abs(p - 0.5) < 1e-12:
        p_reach = i / N
        exp_rounds = float(i) * (N - i)
    else:
        log_r = log(q / p)
        if log_r > 0:
            # 同除以 r^N，避免对很大的目标计算会溢出的正指数。
            p_reach = exp((i - N) * log_r) * expm1(-i * log_r) / expm1(-N * log_r)
        else:
            p_reach = expm1(i * log_r) / expm1(N * log_r)
        exp_rounds = (float(i) - N * p_reach) / (q - p)

    p_reach = max(0.0, min(1.0, p_reach))
    p_ruin = 1.0 - p_reach

    return {
        "wealth": wealth, "goal": goal, "p": round(p, 6),
        "payout": payout, "p_ruin": round(p_ruin, 6),
        "p_reach": round(p_reach, 6),
        "exp_rounds": round(exp_rounds, 2),
    }


# ============================================================
# 凯利公式 (Kelly Criterion)
# ============================================================
def full_fraction(win, push, payout):
    """Kelly fraction conditional on the rounds that change bankroll."""
    loss = 1 - (win + push)
    decisive = win + loss
    return max(0.0, (win - loss / payout) / decisive) if decisive else 0.0


def kelly_fraction(p, payout):
    """最大化期望对数增长率的下注比例，限定在 [0, 1]。"""
    p, b = float(p), float(payout)
    if b <= 0 or not (0 <= p <= 1):
        return {"error": "p 需在 0~1，payout 需 > 0"}
    q = 1 - p
    f_full = full_fraction(p, 0, b)
    f_half = f_full / 2
    return {
        "p": round(p, 4),
        "payout": b,
        "q": round(q, 4),
        "kelly_full": round(f_full, 4),
        "kelly_half": round(f_half, 4),
        "has_edge": f_full > 0,
        "note": ("按输入参数，凯利下注比例为零。" if f_full == 0 else
                 "满凯利最大化期望对数增长率，超过该比例会降低期望增长率。"),
    }

# ============================================================
# 电子梭哈（Video Poker）：C(52,5) 组合概率与 EV
# ============================================================

def videopoker_hand_probabilities():
    """计算 C(52,5)=2,598,960 种组合，返回电子梭哈各牌型概率与理论返还。

    返回：
        {
            "total": 2598960,
            "hands": [
                {"name", "count", "probability", "payout", "rtp_contribution"},
                ...
            ],
            "all_discard_rtp": float,     # 全换策略理论 RTP
            "all_discard_house_edge_pct": str,
        }
    """
    # 赔率表（与 videopoker.py payoff_for_hand 一致）
    PAYOUT_MAP = {
        "皇家同花顺": 800, "同花顺": 50, "四条": 25, "葫芦": 9,
        "同花": 6, "顺子": 4, "三条": 3, "两对": 2, "一对 J+": 1,
    }
    ORDER = ["皇家同花顺", "同花顺", "四条", "葫芦", "同花", "顺子",
             "三条", "两对", "一对 J+", "一对（小）", "高牌"]

    # 五张牌的组合计数。顺子包含 A2345，同花和顺子均排除同花顺。
    total = comb(52, 5)
    one_pair_per_rank = comb(4, 2) * comb(12, 3) * 4 ** 3
    counts = {
        "皇家同花顺": 4,
        "同花顺": 9 * 4,
        "四条": 13 * 48,
        "葫芦": 13 * comb(4, 3) * 12 * comb(4, 2),
        "同花": 4 * (comb(13, 5) - 10),
        "顺子": 10 * (4 ** 5 - 4),
        "三条": 13 * comb(4, 3) * comb(12, 2) * 4 ** 2,
        "两对": comb(13, 2) * comb(4, 2) ** 2 * 11 * 4,
        "一对 J+": 4 * one_pair_per_rank,
        "一对（小）": 9 * one_pair_per_rank,
    }
    counts["高牌"] = total - sum(counts.values())

    hands = []
    ev_sum = 0.0
    hit_rate = 0.0
    for name in ORDER:
        cnt = counts[name]
        prob = cnt / total
        payout = PAYOUT_MAP.get(name, 0)
        ev = prob * payout
        ev_sum += ev
        if payout > 0:
            hit_rate += prob
        hands.append({
            "name": name,
            "count": cnt,
            "probability": round(prob, 8),
            "probability_pct": f"{prob * 100:.4f}%",
            "payout": payout,
            "ev_contribution": round(ev, 6),
            "rtp_contribution": round(prob * (1 + payout), 8) if payout else 0,
        })

    # RTP = 命中时的加权净赔付 + 命中率（返还含本金：RTP = Σ P×(1+mult) = Σ P×mult + Σ P(win)）
    rtp = ev_sum + hit_rate
    return {
        "total": total,
        "hands": hands,
        "all_discard_rtp": round(rtp, 6),
        "all_discard_rtp_pct": f"{rtp * 100:.2f}%",
        "all_discard_house_edge_pct": f"{(1 - rtp) * 100:.2f}%",
    }
