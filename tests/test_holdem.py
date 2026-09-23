"""德州扑克（对庄版 · Ultimate Texas Hold'em）测试。

资金流约定（a=底注, b=盲注=a, p=下注(Play), t=三条边注）：
    开局扣 a + b + t；下注时再扣 p；总投入 = a + b + p + t。

六种结算局面：
    弃牌            -> 只剩三条边注的返还
    赢·庄家合格     -> 底注1:1 + 下注1:1 + 盲注按表
    赢·庄家不合格   -> 底注退还 + 下注1:1 + 盲注按表
    输·庄家合格     -> 底注/下注/盲注全输
    输·庄家不合格   -> 底注退还，下注与盲注仍输
    平局            -> 底注/下注/盲注全退
"""
import pytest

from casino.cards import Card, evaluate_hand, hand_name
from casino.games.base import GameError
from casino.games.holdem import (
    STAGE_MULTIPLIERS,
    UltimateHoldem,
    blind_payout,
    dealer_qualifies,
    trips_payout,
)

from conftest import INITIAL


def C(spec):
    return Card(spec[:-1], spec[-1])


def hand(*specs):
    return [C(s) for s in specs]


def score(*specs):
    return evaluate_hand(hand(*specs))


# ---------------------------------------------------------------------------
# 1. 赔付表与合格线
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cards,expected", [
    (("9♠", "9♥", "2♦", "7♣", "4♠"), True),     # 一对 —— 刚好合格
    (("2♠", "2♥", "9♦", "7♣", "4♠"), True),     # 一对 2 也合格（比赌场德州宽松）
    (("A♠", "K♥", "9♦", "7♣", "4♠"), False),    # 高牌不合格
    (("9♠", "9♥", "7♦", "7♣", "4♠"), True),     # 两对
])
def test_庄家合格线是一对(cards, expected):
    assert dealer_qualifies(score(*cards)) is expected


@pytest.mark.parametrize("cards,ret,hint", [
    (("A♠", "K♠", "Q♠", "J♠", "10♠"), 100 * 501, "皇家"),      # 500:1
    (("9♠", "8♠", "7♠", "6♠", "5♠"), 100 * 51, "同花顺"),      # 50:1
    (("9♠", "9♥", "9♦", "9♣", "5♠"), 100 * 11, "四条"),        # 10:1
    (("9♠", "9♥", "9♦", "5♣", "5♠"), 100 * 4, "葫芦"),         # 3:1
    (("A♠", "9♠", "7♠", "5♠", "3♠"), 100 + 150, "同花"),       # 3:2
    (("9♠", "8♥", "7♦", "6♣", "5♠"), 100 * 2, "顺子"),         # 1:1
    (("9♠", "9♥", "7♦", "6♣", "5♠"), 100, "退还"),             # 不到顺子：原样退还
])
def test_盲注赔付表(cards, ret, hint):
    back, label = blind_payout(100, score(*cards))
    assert back == ret
    assert hint in label


def test_同花三比二除不尽时向下取整():
    """积分是整数，3:2 遇上奇数盲注必然除不尽，口径统一为向下取整。"""
    back, _ = blind_payout(101, score("A♠", "9♠", "7♠", "5♠", "3♠"))
    assert back == 101 + 151                  # 101*3//2 = 151（不是 151.5）


@pytest.mark.parametrize("cards,ret", [
    (("A♠", "K♠", "Q♠", "J♠", "10♠"), 50 * 51),   # 皇家 50:1
    (("9♠", "8♠", "7♠", "6♠", "5♠"), 50 * 41),    # 同花顺 40:1
    (("9♠", "9♥", "9♦", "9♣", "5♠"), 50 * 31),    # 四条 30:1
    (("9♠", "9♥", "9♦", "5♣", "5♠"), 50 * 9),     # 葫芦 8:1
    (("A♠", "9♠", "7♠", "5♠", "3♠"), 50 * 8),     # 同花 7:1
    (("9♠", "9♥", "9♦", "5♣", "3♠"), 50 * 4),     # 三条 3:1
    (("9♠", "8♥", "7♦", "6♣", "5♠"), 0),          # 顺子不在三条赔付表里 -> 不中
    (("A♠", "K♥", "9♦", "7♣", "4♠"), 0),          # 高牌不中
])
def test_三条边注赔付表(cards, ret):
    back, _ = trips_payout(50, score(*cards))
    assert back == ret


def test_没下三条边注就不参与结算():
    assert trips_payout(0, score("A♠", "K♠", "Q♠", "J♠", "10♠")) == (0, "")


# ---------------------------------------------------------------------------
# 2. 阶段推进与下注倍数
# ---------------------------------------------------------------------------
def test_三条街的倍数依次递减():
    """本玩法的核心：越早下注越贵，所以过牌是有代价的。"""
    assert STAGE_MULTIPLIERS["preflop"] == (4, 3)
    assert STAGE_MULTIPLIERS["flop"] == (2,)
    assert STAGE_MULTIPLIERS["river"] == (1,)


def test_过牌逐街推进():
    game = UltimateHoldem(seed=7)
    state = game.begin(100, {})
    assert state["stage"] == "preflop"
    assert len(state["board"]["cards"]) == 0        # 翻牌前没有公共牌
    assert state["allowed_mults"] == [4, 3]

    state = game.action("check", {})
    assert state["stage"] == "flop"
    assert len(state["board"]["cards"]) == 3
    assert state["allowed_mults"] == [2]

    state = game.action("check", {})
    assert state["stage"] == "river"
    assert len(state["board"]["cards"]) == 5
    assert state["allowed_mults"] == [1]
    assert state["can_fold"] is True
    assert state["can_check"] is False


def test_河牌后不能再过牌():
    game = UltimateHoldem(seed=7)
    game.begin(100, {})
    game.action("check", {})
    game.action("check", {})
    with pytest.raises(GameError):
        game.action("check", {})


@pytest.mark.parametrize("stage_checks,bad_mult", [
    (0, 2),     # 翻牌前不能下 2 倍
    (0, 1),     # 翻牌前不能下 1 倍
    (1, 4),     # 翻牌后不能下 4 倍
    (2, 2),     # 河牌后不能下 2 倍
])
def test_错误倍数被拒(stage_checks, bad_mult):
    game = UltimateHoldem(seed=7)
    game.begin(100, {})
    for _ in range(stage_checks):
        game.action("check", {})
    with pytest.raises(GameError):
        game.action("play", {"mult": bad_mult})


def test_翻牌前不能弃牌():
    game = UltimateHoldem(seed=7)
    game.begin(100, {})
    with pytest.raises(GameError):
        game.action("fold", {})


def test_下注倍数缺失或非法():
    game = UltimateHoldem(seed=7)
    game.begin(100, {})
    for bad in ({}, {"mult": "abc"}, {"mult": None}):
        with pytest.raises(GameError):
            game.action("play", bad)


# ---------------------------------------------------------------------------
# 3. 结算：六种局面的资金口径
# ---------------------------------------------------------------------------
def _rigged(player_hole, dealer_hole, board, ante=100, trips=0):
    """造一个牌面完全可控、已推进到河牌的对局。"""
    game = UltimateHoldem(seed=1)
    game.begin(ante, {"trips": trips})
    sess = game.session
    sess["player_hole"] = hand(*player_hole)
    sess["dealer_hole"] = hand(*dealer_hole)
    sess["board"] = hand(*board)
    sess["stage"] = "river"
    return game


def test_弃牌输掉底注与盲注():
    game = _rigged(["7♠", "2♥"], ["A♦", "A♣"], ["K♦", "9♠", "5♦", "3♣", "8♥"])
    state = game.action("fold", {})
    assert state["settled"] is True
    assert state["folded"] is True
    assert state["total_bet"] == 200          # 底注 100 + 盲注 100
    assert state["amount"] == 0
    assert game.session is None


def test_弃牌时三条边注仍照常结算():
    # 玩家底牌成三条（弃牌也认），三条边注 3:1
    game = _rigged(["9♠", "9♥"], ["A♦", "A♣"], ["9♦", "K♠", "5♦", "3♣", "8♥"], trips=50)
    state = game.action("fold", {})
    assert state["total_bet"] == 250          # 100 + 100 + 50
    assert state["amount"] == 50 * 4          # 三条 3:1 -> 本金+3倍
    assert "三条" in state["trips_label"]


def test_赢且庄家合格():
    # 玩家三条 K；庄家一对 9（合格）
    game = _rigged(["K♠", "K♥"], ["9♦", "4♣"], ["K♦", "9♠", "5♦", "3♣", "8♥"])
    state = game.action("play", {"mult": 1})
    a = b = p = 100
    assert state["qualified"] is True
    # 底注1:1 + 下注1:1 + 盲注（三条不到顺子 -> 退还）
    assert state["amount"] == a * 2 + p * 2 + b
    assert state["total_bet"] == a + b + p
    assert state["won"] is True


def test_赢且庄家不合格时底注退还():
    # 玩家一对 A；庄家高牌（不合格）
    game = _rigged(["A♠", "A♥"], ["7♦", "2♣"], ["K♠", "9♥", "5♦", "3♣", "8♠"])
    state = game.action("play", {"mult": 1})
    a = b = p = 100
    assert state["qualified"] is False
    assert state["amount"] == a + p * 2 + b   # 底注退还、下注1:1、盲注退还
    assert state["won"] is True


def test_输且庄家合格时全输():
    game = _rigged(["7♠", "2♥"], ["A♦", "A♣"], ["K♦", "9♠", "5♦", "3♣", "8♥"])
    state = game.action("play", {"mult": 1})
    assert state["qualified"] is True
    assert state["amount"] == 0
    assert state["won"] is False


def test_输但庄家不合格时底注退还():
    """庄家不合格 = 只有高牌，但高牌仍可能压过玩家的高牌。"""
    game = _rigged(["3♠", "2♥"], ["A♦", "J♣"], ["K♦", "9♠", "7♦", "5♣", "4♥"])
    state = game.action("play", {"mult": 1})
    assert state["qualified"] is False
    assert state["amount"] == 100             # 只退底注，下注与盲注仍输
    assert state["total_bet"] == 300


def test_平局三注全退():
    game = _rigged(["3♠", "2♥"], ["3♦", "2♣"], ["A♦", "A♠", "K♦", "K♣", "Q♥"])
    state = game.action("play", {"mult": 1})
    assert state["amount"] == state["total_bet"]
    assert state["won"] is False


def test_大牌型放大盲注派彩():
    # 玩家同花（盲注 3:2）；庄家一对 4（合格）
    game = _rigged(["A♠", "9♠"], ["4♦", "4♣"], ["7♠", "5♠", "3♠", "K♥", "2♦"])
    state = game.action("play", {"mult": 1})
    a = b = p = 100
    assert state["amount"] == a * 2 + p * 2 + (b + b * 3 // 2)
    assert "3:2" in state["blind_label"]


def test_翻牌前四倍下注投入六倍底注():
    game = UltimateHoldem(seed=11)
    game.begin(100, {})
    state = game.action("play", {"mult": 4})
    assert state["play_mult"] == 4
    assert state["play_bet"] == 400
    assert state["total_bet"] == 100 + 100 + 400      # 底注+盲注+下注
    assert len(state["board"]["cards"]) == 5          # 一次性补齐公共牌


# ---------------------------------------------------------------------------
# 4. 接口层
# ---------------------------------------------------------------------------
def _deal(client, bet=100, trips=0):
    resp = client.post("/api/games/holdem/play",
                       json={"bet": bet, "options": {"trips": trips}})
    return resp, resp.get_json()


def test_开局扣底注加盲注(client):
    _, body = _deal(client, 100)
    assert body["ok"] is True
    assert body["player"]["credits"] == INITIAL - 200     # 底注+盲注
    data = body["data"]
    assert data["stage"] == "preflop"
    assert data["board"]["cards"] == []
    assert data["bet_options"] == [{"mult": 4, "amount": 400}, {"mult": 3, "amount": 300}]


def test_开局带三条边注一起扣(client):
    _, body = _deal(client, 100, trips=50)
    assert body["player"]["credits"] == INITIAL - 250     # 100+100+50
    assert body["data"]["trips"] == 50


def test_三条边注不能超过底注(client):
    resp = client.post("/api/games/holdem/play",
                       json={"bet": 100, "options": {"trips": 500}})
    assert resp.status_code == 400
    # 关键：被拒之后不能留下扣款
    assert client.get("/api/stats").get_json()["player"]["credits"] == INITIAL


def test_发牌时庄家底牌不泄露(client):
    _, body = _deal(client)
    assert body["data"]["dealer"]["cards"] == ["?", "?"]
    assert body["data"]["dealer"]["best"] == []


def test_下注按倍数扣款(client):
    _deal(client, 100)
    before = client.get("/api/stats").get_json()["player"]["credits"]
    body = client.post("/api/games/holdem/action",
                       json={"action": "play", "options": {"mult": 4}}).get_json()
    assert body["ok"] is True
    data = body["data"]
    assert data["settled"] is True
    assert data["play_bet"] == 400
    assert body["player"]["credits"] == before - 400 + data["amount"]


def test_过牌不扣款(client):
    _deal(client, 100)
    before = client.get("/api/stats").get_json()["player"]["credits"]
    body = client.post("/api/games/holdem/action",
                       json={"action": "check", "options": {}}).get_json()
    assert body["ok"] is True
    assert body["data"]["stage"] == "flop"
    assert body["player"]["credits"] == before


def test_余额不足以四倍下注时不扣款且对局继续(client):
    from casino import store

    player = store.players.get("alice")
    player.credits = 250
    player.save()

    _deal(client, 100)                       # 扣 200，剩 50
    resp = client.post("/api/games/holdem/action",
                       json={"action": "play", "options": {"mult": 4}})
    assert resp.status_code == 400
    assert "积分不足" in resp.get_json()["error"]
    assert client.get("/api/stats").get_json()["player"]["credits"] == 50
    # 本局还活着，玩家仍可以过牌
    state = client.get("/api/games/holdem/state").get_json()
    assert state["active"] is True
    assert state["data"]["stage"] == "preflop"


def test_不能重复下注(client):
    _deal(client)
    client.post("/api/games/holdem/action", json={"action": "play", "options": {"mult": 4}})
    resp = client.post("/api/games/holdem/action", json={"action": "play", "options": {"mult": 1}})
    assert resp.status_code == 400


def test_无效动作被拒(client):
    _deal(client)
    resp = client.post("/api/games/holdem/action", json={"action": "raise", "options": {}})
    assert resp.status_code == 400
    assert "无效动作" in resp.get_json()["error"]


def test_发牌后不能中途放弃套现(client):
    _deal(client, 100)
    resp = client.post("/api/games/holdem/reset", json={})
    assert resp.status_code == 400
    assert client.get("/api/stats").get_json()["player"]["credits"] == INITIAL - 200


def test_统计口径含全部注区(client):
    _deal(client, 100, trips=50)
    client.post("/api/games/holdem/action", json={"action": "play", "options": {"mult": 3}})
    stats = client.get("/api/stats").get_json()["player"]
    assert stats["games_played"] == 1
    # 底注100 + 盲注100 + 三条50 + 下注300
    assert stats["total_wagered"] == 550


def test_两个玩家互不串局(two_clients):
    alice, bob = two_clients
    a = alice.post("/api/games/holdem/play", json={"bet": 100, "options": {}}).get_json()
    b = bob.post("/api/games/holdem/play", json={"bet": 200, "options": {}}).get_json()
    assert a["data"]["ante"] == 100
    assert b["data"]["ante"] == 200

    alice.post("/api/games/holdem/action", json={"action": "check", "options": {}})
    # bob 仍停在翻牌前
    assert bob.get("/api/games/holdem/state").get_json()["data"]["stage"] == "preflop"


# ---------------------------------------------------------------------------
# 5. 长跑：资金守恒
# ---------------------------------------------------------------------------
def test_长跑资金守恒(client):
    """轮流走完四条路径（4倍/2倍/1倍/弃牌），余额必须与统计口径对得上。"""
    from casino import store

    store.players.get("alice").credits = 2_000_000
    start = client.get("/api/stats").get_json()["player"]["credits"]

    paths = [
        [("play", 4)],                                  # 翻牌前重注
        [("check", 0), ("play", 2)],                    # 过一次，翻牌后下注
        [("check", 0), ("check", 0), ("play", 1)],      # 过两次，河牌下注
        [("check", 0), ("check", 0), ("fold", 0)],      # 过两次后弃牌
    ]
    for i in range(48):
        r = client.post("/api/games/holdem/play",
                        json={"bet": 10, "options": {"trips": 5 if i % 2 else 0}}).get_json()
        assert r["ok"] is True, r
        for act, mult in paths[i % len(paths)]:
            body = {"action": act, "options": {"mult": mult} if act == "play" else {}}
            r = client.post("/api/games/holdem/action", json=body).get_json()
            assert r["ok"] is True, r

    stats = client.get("/api/stats").get_json()["player"]
    assert stats["games_played"] == 48
    assert stats["credits"] == start - stats["total_wagered"] + stats["total_returned"]


def test_纯逻辑长跑口径一致():
    game = UltimateHoldem(seed=2024)
    for i in range(200):
        game.begin(50, {"trips": 10})
        mult = (4, 3)[i % 2]
        state = game.action("play", {"mult": mult})
        assert state["total_bet"] == 50 + 50 + 10 + 50 * mult
        assert state["amount"] >= 0
        assert len(state["board"]["cards"]) == 5
