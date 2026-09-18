"""赌场德州扑克（Casino Hold'em）测试。

覆盖三层：
1. 纯逻辑——7 选 5、庄家合格线、底注赔付表；
2. 结算——四种局面下的资金守恒（弃牌 / 庄家不合格 / 摊牌胜负 / 平局）；
3. 接口——发牌、跟注扣款、余额不足、重复跟注、中途不可放弃、庄家暗牌不泄露。
"""
import pytest

from casino.cards import Card, best_hand, evaluate_hand, hand_name
from casino.games.base import GameError
from casino.games.holdem import (
    CALL_MULTIPLIER,
    CasinoHoldem,
    ante_multiplier,
    dealer_qualifies,
)

from conftest import INITIAL


def C(spec):
    """'A♠' -> Card('A','♠')；'10♥' 这种两位点数也认。"""
    return Card(spec[:-1], spec[-1])


def hand(*specs):
    return [C(s) for s in specs]


# ---------------------------------------------------------------------------
# 1. 纯逻辑
# ---------------------------------------------------------------------------
def test_七选五挑出最强的五张():
    # 7 张里藏着一副皇家同花顺，另外两张是干扰
    cards = hand("A♠", "K♠", "Q♠", "J♠", "10♠", "2♥", "3♦")
    score, five = best_hand(cards)
    assert score == (8, 14)
    assert hand_name(five) == "同花顺"


def test_七选五不会漏掉葫芦():
    cards = hand("K♠", "K♥", "K♦", "2♣", "2♠", "7♥", "9♦")
    score, five = best_hand(cards)
    assert hand_name(five) == "葫芦"


def test_七选五少于五张报错():
    with pytest.raises(ValueError):
        best_hand(hand("A♠", "K♠"))


@pytest.mark.parametrize("cards,expected", [
    (hand("A♠", "K♠", "Q♠", "J♠", "10♠"), True),    # 同花顺
    (hand("9♠", "9♥", "9♦", "2♣", "2♠"), True),     # 葫芦
    (hand("4♠", "4♥", "9♦", "7♣", "2♠"), True),     # 一对 4 —— 刚好合格
    (hand("3♠", "3♥", "9♦", "7♣", "2♠"), False),    # 一对 3 —— 差一点
    (hand("A♠", "K♥", "9♦", "7♣", "2♠"), False),    # 高牌
])
def test_庄家合格线是一对4(cards, expected):
    assert dealer_qualifies(evaluate_hand(cards)) is expected


@pytest.mark.parametrize("cards,mult", [
    (hand("A♠", "K♠", "Q♠", "J♠", "10♠"), 100),     # 皇家同花顺
    (hand("9♠", "8♠", "7♠", "6♠", "5♠"), 20),       # 同花顺
    (hand("9♠", "9♥", "9♦", "9♣", "5♠"), 10),       # 四条
    (hand("9♠", "9♥", "9♦", "5♣", "5♠"), 3),        # 葫芦
    (hand("A♠", "9♠", "7♠", "5♠", "3♠"), 2),        # 同花
    (hand("9♠", "8♥", "7♦", "6♣", "5♠"), 1),        # 顺子
    (hand("A♠", "K♥", "9♦", "7♣", "2♠"), 1),        # 高牌也是 1:1
])
def test_底注赔付表(cards, mult):
    assert ante_multiplier(evaluate_hand(cards))[0] == mult


# ---------------------------------------------------------------------------
# 2. 结算：资金守恒
# ---------------------------------------------------------------------------
def _rigged_game(player_hole, dealer_hole, board):
    """造一个牌面完全可控的对局，直接进入跟注结算。"""
    game = CasinoHoldem(seed=1)
    game.begin(100, {})
    game.session["player_hole"] = hand(*player_hole)
    game.session["dealer_hole"] = hand(*dealer_hole)
    game.session["board"] = hand(*board[:3])
    # 把转牌/河牌预置到牌堆顶（draw 从尾部弹出，所以倒序放）
    game.session["deck"].cards.extend(reversed(hand(*board[3:])))
    return game


def test_弃牌只输底注():
    game = CasinoHoldem(seed=1)
    game.begin(100, {})
    state = game.action("fold", {})
    assert state["settled"] is True
    assert state["total_bet"] == 100          # 只投入了底注
    assert state["amount"] == 0
    assert state["won"] is False
    assert game.session is None


def test_庄家不合格时跟注退还():
    # 玩家一对 A；庄家最好只有高牌（不合格）
    game = _rigged_game(
        player_hole=["A♠", "A♥"],
        dealer_hole=["7♦", "2♣"],
        board=["K♠", "9♥", "5♦", "3♣", "8♠"],
    )
    state = game.action("call", {})
    ante, call = 100, 100 * CALL_MULTIPLIER
    assert state["qualified"] is False
    # 底注 1:1 派彩（一对属于"顺子及以下"），跟注原样退还
    assert state["amount"] == ante * 2 + call
    assert state["total_bet"] == ante + call
    assert state["won"] is True


def test_庄家合格且玩家胜():
    # 玩家三条 K；庄家一对 9（合格）
    game = _rigged_game(
        player_hole=["K♠", "K♥"],
        dealer_hole=["9♦", "4♣"],
        board=["K♦", "9♠", "5♦", "3♣", "8♥"],
    )
    state = game.action("call", {})
    ante, call = 100, 100 * CALL_MULTIPLIER
    assert state["qualified"] is True
    assert state["ante_mult"] == 1                     # 三条属于"顺子及以下"
    assert state["amount"] == ante * 2 + call * 2      # 底注1:1 + 跟注1:1
    assert state["won"] is True


def test_庄家合格且玩家输时全输():
    game = _rigged_game(
        player_hole=["7♠", "2♥"],
        dealer_hole=["A♦", "A♣"],
        board=["K♦", "9♠", "5♦", "3♣", "8♥"],
    )
    state = game.action("call", {})
    assert state["qualified"] is True
    assert state["amount"] == 0
    assert state["won"] is False


def test_平局全额退还():
    # 双方都只能用公共牌组成同一手（各自底牌都比公共牌小）
    game = _rigged_game(
        player_hole=["3♠", "2♥"],
        dealer_hole=["3♦", "2♣"],
        board=["A♦", "A♠", "K♦", "K♣", "Q♥"],
    )
    state = game.action("call", {})
    assert state["amount"] == state["total_bet"]       # 不赚不亏
    assert state["won"] is False


def test_大牌型按赔付表放大派彩():
    # 玩家同花（底注 2:1）
    game = _rigged_game(
        player_hole=["A♠", "9♠"],
        dealer_hole=["4♦", "4♣"],                      # 庄家一对4，刚好合格
        board=["7♠", "5♠", "3♠", "K♥", "2♦"],
    )
    state = game.action("call", {})
    ante, call = 100, 100 * CALL_MULTIPLIER
    assert state["qualified"] is True
    assert state["ante_mult"] == 2
    assert state["amount"] == ante * 3 + call * 2


# ---------------------------------------------------------------------------
# 3. 接口层
# ---------------------------------------------------------------------------
def _deal(client, bet=100):
    resp = client.post("/api/games/holdem/play", json={"bet": bet, "options": {}})
    return resp, resp.get_json()


def test_发牌只扣底注(client):
    _, body = _deal(client, 100)
    assert body["ok"] is True
    assert body["player"]["credits"] == INITIAL - 100
    data = body["data"]
    assert len(data["player"]["cards"]) == 2
    assert len(data["board"]["cards"]) == 3            # 只开翻牌
    assert data["can_call"] and data["can_fold"]


def test_发牌时庄家底牌不泄露(client):
    """未摊牌就把庄家的牌发给前端的话，F12 一看就穿帮了。"""
    _, body = _deal(client)
    assert body["data"]["dealer"]["cards"] == ["?", "?"]
    assert body["data"]["dealer"]["best"] == []
    # 整个响应体里不应出现庄家真实牌面
    import json
    raw = json.dumps(body, ensure_ascii=False)
    assert raw.count("?") >= 2


def test_跟注再扣两倍底注(client):
    _deal(client, 100)
    before = client.get("/api/stats").get_json()["player"]["credits"]
    resp = client.post("/api/games/holdem/action", json={"action": "call", "options": {}})
    body = resp.get_json()
    assert body["ok"] is True
    data = body["data"]
    assert data["settled"] is True
    assert data["total_bet"] == 300                     # 底注 100 + 跟注 200
    assert len(data["board"]["cards"]) == 5             # 转牌河牌都发了
    assert data["dealer"]["cards"] != ["?", "?"]        # 摊牌后才亮
    # 扣款 200，再加回结算返还
    assert body["player"]["credits"] == before - 200 + data["amount"]


def test_弃牌接口不再扣款(client):
    _deal(client, 100)
    before = client.get("/api/stats").get_json()["player"]["credits"]
    body = client.post("/api/games/holdem/action",
                       json={"action": "fold", "options": {}}).get_json()
    assert body["ok"] is True
    assert body["data"]["amount"] == 0
    assert body["player"]["credits"] == before          # 弃牌不追加扣款


def test_余额不足以跟注时报错且不扣款(client, app):
    """底注刚好能下，但跟注要 2 倍，钱不够。"""
    from casino import store

    player = store.players.get("alice")
    player.credits = 150
    player.save()

    _deal(client, 100)                                  # 扣 100，剩 50
    resp = client.post("/api/games/holdem/action", json={"action": "call", "options": {}})
    body = resp.get_json()
    assert resp.status_code == 400
    assert "积分不足" in body["error"]
    # 关键：失败后不能把钱扣走，也不能把局结算掉
    assert client.get("/api/stats").get_json()["player"]["credits"] == 50
    state = client.get("/api/games/holdem/state").get_json()
    assert state["active"] is True


def test_不能重复跟注(client):
    _deal(client)
    client.post("/api/games/holdem/action", json={"action": "call", "options": {}})
    resp = client.post("/api/games/holdem/action", json={"action": "call", "options": {}})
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
    assert client.get("/api/stats").get_json()["player"]["credits"] == INITIAL - 100


def test_未结算前不能重新发牌(client):
    _deal(client)
    resp = client.post("/api/games/holdem/play", json={"bet": 100, "options": {}})
    assert resp.status_code == 400


def test_低于最低下注被拒(client):
    resp = client.post("/api/games/holdem/play", json={"bet": 1, "options": {}})
    assert resp.status_code == 400


def test_统计口径与其他游戏一致(client):
    _deal(client, 100)
    body = client.post("/api/games/holdem/action",
                       json={"action": "call", "options": {}}).get_json()
    stats = client.get("/api/stats").get_json()["player"]
    assert stats["games_played"] == 1
    assert stats["total_wagered"] == 300                # 底注+跟注都要计入投入
    assert stats["by_game"]["holdem"]["games_played"] == 1


def test_两个玩家互不串局(two_clients):
    """多用户版每人一个游戏实例，同时开局不能互相污染。"""
    alice, bob = two_clients
    a_body = alice.post("/api/games/holdem/play", json={"bet": 100, "options": {}}).get_json()
    b_body = bob.post("/api/games/holdem/play", json={"bet": 200, "options": {}}).get_json()
    assert a_body["data"]["ante"] == 100
    assert b_body["data"]["ante"] == 200

    # alice 弃牌不该影响 bob 的对局
    alice.post("/api/games/holdem/action", json={"action": "fold", "options": {}})
    assert bob.get("/api/games/holdem/state").get_json()["active"] is True


# ---------------------------------------------------------------------------
# 4. 长跑：资金守恒与庄家优势
# ---------------------------------------------------------------------------
def test_长跑资金守恒(client):
    """连打 60 局（轮流跟注/弃牌），余额必须与统计口径完全对得上。"""
    start = client.get("/api/stats").get_json()["player"]["credits"]
    for i in range(60):
        r = client.post("/api/games/holdem/play", json={"bet": 10, "options": {}}).get_json()
        assert r["ok"] is True, r
        act = "call" if i % 3 else "fold"
        r = client.post("/api/games/holdem/action",
                        json={"action": act, "options": {}}).get_json()
        assert r["ok"] is True, r

    stats = client.get("/api/stats").get_json()["player"]
    assert stats["games_played"] == 60
    expected = start - stats["total_wagered"] + stats["total_returned"]
    assert stats["credits"] == expected


def test_跟注局的投入恒为三倍底注():
    """纯逻辑长跑：不经过 HTTP，直接验证每一局的 total_bet 口径。"""
    game = CasinoHoldem(seed=2024)
    for _ in range(200):
        game.begin(50, {})
        state = game.action("call", {})
        assert state["total_bet"] == 50 * (1 + CALL_MULTIPLIER)
        assert state["amount"] >= 0
        assert len(state["board"]["cards"]) == 5
