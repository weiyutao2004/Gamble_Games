"""过程化步骤（steps）测试。

后端为每个游戏产出"分步动画序列 steps"，前端据此逐步播放。
本套用例验证：
1. steps 结构合法（type/index 规范、最后一个为 result）
2. steps 中的展示数据与最终结果 final 一致（同一局不相互矛盾）
3. 通过 Flask 接口返回的 steps 字段完整
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from casino.games.baccarat import Baccarat
from casino.games.sicbo import SicBo
from casino.games.roulette import Roulette
from casino.games.slots import Slots
from casino.games.blackjack import Blackjack
from casino.games.videopoker import VideoPoker


def _valid_steps(steps, game_id):
    """归一化为 dict 并校验结构；返回归一化后的 steps（dict 列表）"""
    steps = [s.to_dict() if hasattr(s, "to_dict") else s for s in steps]
    assert steps, f"{game_id} 产生空 steps"
    for i, s in enumerate(steps):
        assert s["index"] == i, f"{game_id} index 应连续递增"
        assert s.get("type"), f"{game_id} 缺少 type"
        assert isinstance(s.get("data"), dict), f"{game_id} data 应为 dict"
    assert steps[-1]["type"] == "result", f"{game_id} 最后一步应为 result"
    return steps


# ---------------------------------------------------------------------------
# 百家乐：发牌顺序 闲1->庄1->闲2->庄2 ->(补牌)-> 结果
# ---------------------------------------------------------------------------
def test_baccarat_steps_order():
    g = Baccarat(seed=1)
    steps_obj, final = g.build_steps(100, {"pick": "player"})
    steps = _valid_steps(steps_obj, "baccarat")

    deals = [s for s in steps if s["type"] == "deal"]
    zones = [d["data"]["zone"] for d in deals]
    # 发牌顺序：闲1 -> 庄1 -> 闲2 -> 庄2
    assert zones[0] == "player" and zones[1] == "banker"
    assert zones[2] == "player" and zones[3] == "banker"
    assert 4 <= len(deals) <= 6               # 可能因补牌变成 3 张
    assert final["total_bet"] == 100
    # steps 展示的卡应与 final 各家手牌一致（同一局）
    player_dealt = {d["data"]["card"] for d in deals if d["data"]["zone"] == "player"}
    assert player_dealt == set(final["details"]["player_cards"])


# ---------------------------------------------------------------------------
# 骰宝：摇盅 -> 三颗骰子逐个 -> 结果
# ---------------------------------------------------------------------------
def test_sicbo_steps():
    g = SicBo(seed=2)
    steps_obj, final = g.build_steps(100, {"kind": "big"})
    steps = _valid_steps(steps_obj, "sicbo")
    assert [s["type"] for s in steps] == ["shake", "dice", "dice", "dice", "result"]
    shown = [s["data"]["dice"] for s in steps if s["type"] == "dice"]
    assert shown == final["details"]["dice"]


# ---------------------------------------------------------------------------
# 轮盘：转动 -> 结果；目标号 = final 号码
# ---------------------------------------------------------------------------
def test_roulette_steps():
    g = Roulette(seed=3)
    steps_obj, final = g.build_steps(100, {"kind": "color", "value": "red"})
    steps = _valid_steps(steps_obj, "roulette")
    assert [s["type"] for s in steps] == ["spin", "result"]
    assert steps[0]["data"]["target"] == final["details"]["number"]
    assert steps[0]["data"]["color"] == final["details"]["color"]
    assert final["total_bet"] == 100
# ---------------------------------------------------------------------------
# 老虎机：三列转轴逐个 -> 结果
# ---------------------------------------------------------------------------
def test_slots_steps():
    g = Slots(seed=4)
    steps_obj, final = g.build_steps(100, {})
    steps = _valid_steps(steps_obj, "slots")
    reels = [s for s in steps if s["type"] == "reel"]
    assert len(reels) == 3
    for s in reels:
        assert len(s["data"]["symbols"]) == 3     # 每列 3 个符号
    # 三列复原的盘面 = final.details.grid（grid 为 3 列，每列 3 个）
    grid_from_steps = [s["data"]["symbols"] for s in reels]
    assert grid_from_steps == final["details"]["grid"]


# ---------------------------------------------------------------------------
# 黑杰克：begin 产生发牌步骤；结算时翻庄家 + 结果
# ---------------------------------------------------------------------------
def _first_non_natural_seed():
    for s in range(2000):
        g = Blackjack(seed=s)
        st = g.begin(100, {})
        if not st["settled"]:
            return s
    raise AssertionError("未找到非天然黑杰克种子")


def test_blackjack_begin_steps():
    seed = _first_non_natural_seed()
    g = Blackjack(seed=seed)
    state = g.begin(100, {})
    assert state["settled"] is False
    steps = state.get("steps", [])
    assert steps and all(s["type"] == "deal" for s in steps)
    # 发牌动画：玩家 2 张 + 庄家明牌 1 张
    assert len(steps) == 3
    assert [s["data"]["zone"] for s in steps] == ["player", "player", "dealer"]
    assert steps[2]["data"] == {"zone": "dealer", "card": state["dealer"]["cards"][0]}
    assert state["dealer"] == {"cards": [steps[2]["data"]["card"], "?"], "total": None}


def test_blackjack_settle_steps():
    g = Blackjack(seed=0)  # 庄家需要补牌。
    assert not g.begin(100, {})["settled"]
    state = g.action("stand", {})
    assert state["settled"] is True
    steps = _valid_steps(state["steps"], "blackjack")
    assert steps[0]["type"] == "reveal"
    assert steps[0]["data"] == {"zone": "dealer", "card": state["dealer"]["cards"][1]}
    assert [s["data"]["card"] for s in steps[1:-1]] == state["dealer"]["cards"][2:]
    assert all(s["type"] == "deal" and s["data"]["zone"] == "dealer" for s in steps[1:-1])
    assert steps[-1]["data"]["won"] == state["won"]


@pytest.mark.parametrize("action, total_bet", [("hit", 100), ("double", 200)])
def test_blackjack_bust_deals_players_new_card_before_dealer(action, total_bet):
    g = Blackjack(seed=19)  # 玩家 17 点要牌爆牌，庄家也有一张补牌。
    g.begin(100, {})
    state = g.action(action, {})
    steps = _valid_steps(state["steps"], "blackjack")

    assert state["player"]["total"] > 21
    assert state["total_bet"] == total_bet and state["amount"] == 0
    assert [s["type"] for s in steps] == ["deal", "reveal", "deal", "result"]
    assert steps[0]["data"] == {"zone": "player", "card": state["player"]["cards"][-1]}
    assert steps[1]["data"] == {"zone": "dealer", "card": state["dealer"]["cards"][1]}
    assert steps[2]["data"] == {"zone": "dealer", "card": state["dealer"]["cards"][2]}


def test_blackjack_natural_animates_both_initial_hands():
    state = Blackjack(seed=11).begin(100, {})
    assert state["settled"] and state["player"]["blackjack"]
    steps = _valid_steps(state["steps"], "blackjack")
    for zone in ("player", "dealer"):
        deals = [s["data"]["card"] for s in steps if s["type"] == "deal" and s["data"]["zone"] == zone]
        assert deals == state[zone]["cards"]


# ---------------------------------------------------------------------------
# 端到端：/api/games/<gid>/play 返回 steps 字段
# ---------------------------------------------------------------------------
# client fixture 由 tests/conftest.py 提供（临时数据目录 + 已登录 alice）


@pytest.mark.parametrize("game,options", [
    ("baccarat", {"pick": "player"}),
    ("sicbo", {"kind": "big"}),
    ("roulette", {"kind": "color", "value": "red"}),
    ("slots", {}),
])
def test_api_returns_steps(client, game, options):
    resp = client.post(f"/api/games/{game}/play", json={"bet": 100, "options": options})
    data = resp.get_json()
    assert resp.status_code == 200, data
    assert data["ok"] is True
    _valid_steps(data.get("steps", []), game)
    assert data["data"]["settled"] is True
    assert data["data"]["total_bet"] == 100

# ---------------------------------------------------------------------------
# 电子梭哈：begin 发 5 张 deal；draw 翻开指定牌位的替换牌
# ---------------------------------------------------------------------------
def test_videopoker_begin_steps():
    g = VideoPoker(seed=1)
    state = g.begin(100, {})
    assert state["settled"] is False
    steps = state.get("steps", [])
    assert len(steps) == 5
    assert all(s["type"] == "deal" for s in steps)
    assert [s["data"]["zone"] for s in steps] == ["player"] * 5
    # 5 张牌与手牌一致
    dealt = [s["data"]["card"] for s in steps]
    assert dealt == state["hand"]["cards"]


@pytest.mark.parametrize("holds", [[], [0, 3], [0, 1, 2, 3, 4]])
def test_videopoker_draw_steps(holds):
    g = VideoPoker(seed=2)
    original = g.begin(100, {})["hand"]["cards"]
    res = g.action("draw", {"holds": holds})
    assert res["settled"] is True
    steps = _valid_steps(res["steps"], "videopoker")
    final = res["hand"]["cards"]
    changed = [i for i in range(5) if i not in holds]
    assert [step["type"] for step in steps[:-1]] == ["reveal"] * len(changed)
    assert [step["data"] for step in steps[:-1]] == [
        {"zone": "player", "card": final[i], "index_in_hand": i}
        for i in changed
    ]
    assert all(original[i] == final[i] for i in holds)
    assert all(original[i] != final[i] for i in changed)
    assert steps[-1]["data"]["hand"]["cards"] == final
