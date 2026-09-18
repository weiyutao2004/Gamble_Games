"""赌场模拟器单元测试（第一部分：纯游戏逻辑）。

运行方式：在项目根目录执行  python -m pytest tests/ -v
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from casino.cards import Card, Deck, blackjack_value, evaluate_hand, hand_name, is_blackjack
from casino.games.base import GameError
from casino.games.baccarat import banker_wants_third, player_wants_third
from casino.games.roulette import Roulette
from casino.games.sicbo import SUM_PAYOUT, settle_bet
from casino.games.slots import PAYOUT, settle_lines
from casino.games.videopoker import VideoPoker, payoff_for_hand


def C(rank, suit="♠"):
    return Card(rank, suit)


# ---------------------------------------------------------------------------
# 扑克牌型评估
# ---------------------------------------------------------------------------
def test_poker_hand_ranks():
    royal = [C("A"), C("K"), C("Q"), C("J"), C("10")]
    assert evaluate_hand(royal) == (8, 14)                          # 皇家同花顺

    quads = [C("K", s) for s in ("♠", "♥", "♦")] + [C("K", "♣"), C("7", "♦")]
    assert evaluate_hand(quads) == (7, (13, 13, 13, 13, 7))         # 四条

    full_house = [C("K", s) for s in ("♠", "♥", "♦")] + [C("7", "♣"), C("7", "♦")]
    assert evaluate_hand(full_house) == (6, (13, 13, 13, 7, 7))     # 葫芦

    wheel = [C("A"), C("2", "♥"), C("3", "♦"), C("4", "♣"), C("5", "♥")]
    assert evaluate_hand(wheel) == (4, 5)                           # 轮顺 A2345 -> 5 高

    pair = [C("9"), C("9", "♥"), C("3", "♦"), C("5", "♣"), C("Q")]
    assert evaluate_hand(pair)[0] == 1
    assert hand_name(pair) == "一对"


# ---------------------------------------------------------------------------
# 二十一点基础
# ---------------------------------------------------------------------------
def test_blackjack_value_and_natural():
    assert blackjack_value([C("A"), C("K")]) == 21
    assert is_blackjack([C("A"), C("K")]) is True
    assert blackjack_value([C("A"), C("A"), C("9")]) == 21          # 双 A 降值
    assert blackjack_value([C("A"), C("5"), C("10")]) == 16
    assert blackjack_value([C("A"), C("K"), C("5")]) == 16


# ---------------------------------------------------------------------------
# 百家乐补牌规则
# ---------------------------------------------------------------------------
def test_baccarat_draw_rules():
    assert player_wants_third(0) is True
    assert player_wants_third(6) is False

    assert banker_wants_third(2, C("8", "♥")) is True
    assert banker_wants_third(3, C("8", "♥")) is False
    assert banker_wants_third(4, C("2", "♥")) is True
    assert banker_wants_third(4, C("9", "♥")) is False
    assert banker_wants_third(6, C("7", "♥")) is True
    assert banker_wants_third(6, C("5", "♥")) is False
    assert banker_wants_third(5, None) is True
    assert banker_wants_third(7, None) is False
    assert banker_wants_third(8, None) is False


def test_baccarat_play_shape():
    from casino.games.baccarat import Baccarat
    game = Baccarat(seed=3)
    for pick in ("banker", "player", "tie"):
        res = game.play(100, {"pick": pick})
        assert res.total_bet == 100
        assert res.amount in (0, 100, 195, 200, 900)                # 输/平/庄赢/闲赢/和赢
        assert isinstance(res.details["player_total"], int)
        assert len(res.details["player_cards"]) in (2, 3)
# ---------------------------------------------------------------------------
# 骰宝
# ---------------------------------------------------------------------------
def test_sicbo_big_and_small():
    assert settle_bet("big", None, [6, 5, 4]) == (True, 1)      # 15 点 -> 大
    assert settle_bet("small", None, [1, 2, 3]) == (True, 1)     # 6 点 -> 小
    assert settle_bet("big", None, [6, 6, 6]) == (False, 1)      # 全围 大 输
    assert settle_bet("small", None, [2, 2, 2]) == (False, 1)    # 全围 小 输
    assert settle_bet("big", None, [5, 3, 3]) == (True, 1)       # 11 点边界为 大


def test_sicbo_triple_and_sum():
    assert settle_bet("triple_any", None, [5, 5, 5]) == (True, 24)
    assert settle_bet("triple_any", None, [5, 5, 4]) == (False, 24)
    assert settle_bet("triple_specific", "3", [3, 3, 3]) == (True, 180)
    assert settle_bet("triple_specific", "3", [4, 4, 4]) == (False, 180)
    assert settle_bet("sum", "10", [3, 3, 4]) == (True, SUM_PAYOUT[10])
    assert settle_bet("sum", "10", [1, 1, 1]) == (False, SUM_PAYOUT[10])
    with pytest.raises(GameError):
        settle_bet("sum", "20", [1, 1, 1])


# ---------------------------------------------------------------------------
# 轮盘：内部规则解析（不与随机数绑定，可直接注入结果验证）
# ---------------------------------------------------------------------------
def test_roulette_resolve():
    game = Roulette(seed=42)
    assert game._resolve("straight", "17", 17) == (True, 35)
    assert game._resolve("straight", "17", 1) == (False, 35)
    assert game._resolve("color", "red", 3) == (True, 1)
    assert game._resolve("color", "red", 2) == (False, 1)
    assert game._resolve("color", "green", 0) == (True, 1)
    assert game._resolve("odd_even", "odd", 7) == (True, 1)
    assert game._resolve("odd_even", "odd", 8) == (False, 1)
    assert game._resolve("odd_even", "odd", 0) == (False, 1)
    assert game._resolve("low_high", "low", 18) == (True, 1)
    assert game._resolve("low_high", "high", 19) == (True, 1)
    assert game._resolve("low_high", "low", 0) == (False, 1)
    assert game._resolve("dozen", "1", 12) == (True, 2)
    assert game._resolve("dozen", "3", 36) == (True, 2)
    assert game._resolve("column", "1", 1) == (True, 2)
    assert game._resolve("column", "3", 36) == (True, 2)


# ---------------------------------------------------------------------------
# 老虎机赔付线
# ---------------------------------------------------------------------------
def test_slots_lines():
    # 中行三个 7（grid 为 3 列 × 3 行，grid[列][行]） -> 单线中奖
    grid = [["🍋", "7", "🍒"], ["🍒", "7", "🍋"], ["🔔", "7", "🍉"]]
    wins, mult = settle_lines(grid)
    assert mult == PAYOUT["7"]
    assert wins[0]["line"] == 1        # 线 1 = 中行

    # 顶行与主对角线同时命中 💎 -> 双线中奖
    grid2 = [["💎", "🍋", "🍒"], ["💎", "💎", "🍋"], ["💎", "🍒", "💎"]]
    wins2, mult2 = settle_lines(grid2)
    assert mult2 == PAYOUT["💎"] * 2   # 顶行(0) + 主对角(3)


# ---------------------------------------------------------------------------
# 下注金额校验
# ---------------------------------------------------------------------------
def test_bet_validation():
    from casino.games.sicbo import SicBo
    game = SicBo()
    with pytest.raises(GameError):
        game.play(5, {"kind": "big"})            # 低于最低下注
    with pytest.raises(GameError):
        game.play(100, {"kind": "bogus"})        # 非法投注项
    assert game.play(100, {"kind": "big"}).total_bet == 100

# ---------------------------------------------------------------------------
# 电子梭哈：赔付表
# ---------------------------------------------------------------------------
def test_videopoker_payoffs():
    def C(r, s="♠"):
        return Card(r, s)

    # 皇家同花顺（等级8 + 顶A）
    royal = [C("A"), C("K"), C("Q"), C("J"), C("10")]
    assert payoff_for_hand(royal) == (800, "皇家同花顺")

    # 同花顺（等级8 + 顶非A）
    straight_flush = [C("9"), C("8"), C("7"), C("6"), C("5")]
    assert payoff_for_hand(straight_flush) == (50, "同花顺")

    # 四条 / 葫芦 / 同花 / 顺子 / 三条 / 两对
    quads = [C("K", s) for s in ("♠", "♥", "♦")] + [C("K", "♣"), C("7", "♦")]
    assert payoff_for_hand(quads)[0] == 25

    full_house = [C("K", s) for s in ("♠", "♥", "♦")] + [C("7", "♣"), C("7", "♦")]
    assert payoff_for_hand(full_house)[0] == 9

    flush = [C("A"), C("K"), C("9"), C("7"), C("4")]
    assert payoff_for_hand(flush)[0] == 6

    straight = [C("7"), C("8", "♥"), C("9", "♦"), C("10", "♣"), C("J")]
    assert payoff_for_hand(straight)[0] == 4

    trips = [C("7"), C("7", "♥"), C("7", "♦"), C("9", "♣"), C("K")]
    assert payoff_for_hand(trips)[0] == 3

    two_pair = [C("7"), C("7", "♥"), C("K", "♦"), C("K", "♣"), C("9")]
    assert payoff_for_hand(two_pair)[0] == 2

    # 一对 J（>=J 派彩 1:1）
    pair_j = [C("J"), C("J", "♥"), C("3", "♦"), C("5", "♣"), C("Q")]
    assert payoff_for_hand(pair_j) == (1, "一对 J")

    # 一对 A
    pair_a = [C("A"), C("A", "♥"), C("3", "♦"), C("5", "♣"), C("Q")]
    assert payoff_for_hand(pair_a) == (1, "一对 A")

    # 一对 10（<J，不派彩）
    pair_10 = [C("10"), C("10", "♥"), C("3", "♦"), C("5", "♣"), C("Q")]
    assert payoff_for_hand(pair_10)[0] == 0

    # 高牌
    high = [C("A"), C("K", "♥"), C("9", "♦"), C("6", "♣"), C("3")]
    assert payoff_for_hand(high) == (0, "高牌")


def test_videopoker_full_round():
    """完整对局：发牌 -> 持牌 -> 换牌 -> 结算。"""
    g = VideoPoker(seed=1)
    st = g.begin(100, {})
    assert st["settled"] is False
    assert st["can_draw"] is True
    assert len(st["steps"]) == 5
    assert st["steps"][-1]["type"] == "deal"

    # 保留第 0、1 张，换掉其余
    res = g.action("draw", {"holds": [0, 1]})
    assert res["settled"] is True
    assert res["steps"][-1]["type"] == "result"
    assert res["total_bet"] == 100
    # 结算后 session 清空
    assert g.session is None


def test_videopoker_invalid_draw():
    """非法持牌 / 重复换牌 / 中途 reset 均被拒绝。"""
    g = VideoPoker(seed=2)
    g.begin(100, {})

    # 持牌下标越界
    with pytest.raises(GameError):
        g.action("draw", {"holds": [0, 99]})

    # 非法动作名
    with pytest.raises(GameError):
        g.action("hit", {"holds": [0]})

    # 正常换牌一次
    g.action("draw", {"holds": [0, 1, 2, 3, 4]})

    # 已结算不能再换
    with pytest.raises(GameError):
        g.action("draw", {"holds": [0]})

    # 已结算后 reset 返回 0（不退款）
    assert g.reset_session() == 0