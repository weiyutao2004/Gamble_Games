"""解析（公式/穷举）概率与期望计算。

约定：
- 收益均以「净收益」计（下注 1 单位的赌注，返还 amount 含本金）：
    EV = Σ P(命中) × (赔率倍数) − P(未中) × 1
  （命中时净赚 multiplier，未中时净亏 1。）
- 庄家优势 house_edge = −EV（正值表示玩家平均每下注 1 单位亏损），
  roulette 庄家优势或有四舍五入，展示用百分比。
"""
from itertools import product
from math import isclose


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
    """欧式轮盘整体庄家优势（对任意下注项恒定，除押 0 之外）。"""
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
        "note": "欧式单 0 轮盘，除押 0 外各类下注项目的庄家优势相同。",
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
    # 任一全围
    any_t = count(lambda c: len(set(c)) == 1)
    bets.append(("任一全围", any_t, 24))
    # 指定全围（某一点数三骰相同）
    spec = count(lambda c: len(set(c)) == 1)
    bets.append(("指定全围（单点数）", spec, 180))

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
        if label in ("大 (11-17)（全围输）", "任一全围", "点数和 4（50:1）"):
            rows.append({
                "label": label, "p_win": p, "payout": mult, "ev": ev,
                "house_edge_pct": f"{-ev * 100:.2f}%",
            })
    return rows


# ============================================================
# 百家乐（简化：庄/闲/和）
# ============================================================
def baccarat_bets():
    """百家乐常见近似概率（庄/闲/和）。用广泛采用的近似值。"""
    rows = [
        ("闲 (Player)", 0.4462, 1, "1:1"),
        ("庄 (Banker)", 0.4586, 0.95, "0.95:1（抽水5%）"),
        ("和 (Tie)", 0.0952, 8, "8:1"),
    ]
    out = []
    for label, p, mult, note in rows:
        ev = p * mult - (1 - p)
        out.append({"label": label, "p_win": round(p, 4), "payout": mult,
                    "ev": round(ev, 4), "note": note, "house_edge_pct": f"{-ev * 100:.2f}%"})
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

    r = q / p if p != 0.5 else 1.0

    if abs(p - 0.5) < 1e-12:
        p_ruin = 1.0 - i / N
        exp_rounds = float(i) * (N - i)
    else:
        ri = r ** i
        rN = r ** N
        # 上溢保护：r>1 且 r^N 巨大时 P_ruin≈1（劣势玩家几乎必破产）
        if r > 1 and rN > 1e300:
            p_ruin = 1.0 if (ri > 1e-15) else (ri - rN) / (1 - rN)
        else:
            p_ruin = (ri - rN) / (1 - rN)
        exp_rounds = (float(i) - N * (1 - ri) / (1 - rN)) / (q - p)

    p_ruin = max(0.0, min(1.0, p_ruin))
    p_reach = 1 - p_ruin

    return {
        "wealth": wealth, "goal": goal, "p": round(p, 6),
        "payout": payout, "p_ruin": round(p_ruin, 6),
        "p_reach": round(p_reach, 6),
        "exp_rounds": round(exp_rounds, 2),
    }

    return {
        "wealth": wealth, "goal": goal, "p": round(p, 6),
        "payout": payout, "p_ruin": round(p_ruin, 6),
        "p_reach": round(p_reach, 6),
        "exp_rounds": round(exp_rounds, 2),
    }