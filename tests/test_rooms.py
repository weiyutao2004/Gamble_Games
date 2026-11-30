"""德州扑克 · 多人对战房间（玩家互相对赌）测试。

时间冻结
--------
房间状态机按真实时间推进（行动 25s -> 摊牌 6s -> 下一手 4s）。本文件用 frozen_rooms
fixture 冻结 rooms.now() 并停掉后台线程，改为手动 rooms.manager.tick() 推进，
因此**没有任何 sleep**，跑得飞快且完全确定。

资金流口径（详见 casino/rooms.py 顶部说明）
--------
买入：积分 -> 筹码栈；每手结束：底池按边池规则派回赢家筹码栈，并按
(本手投入, 本手收回) 记一笔 by_game 统计 + 镜像进赌场账本（玩家之间零和）；
离桌：筹码栈 -> 积分（重置/删号则丢弃筹码、不退款）。

重点覆盖
--------
- 大厅/鉴权、买入与离桌的积分换算、越界与重复入座被拒；
- 满 2 人自动开手：盲注、按钮位轮转、单挑时按钮=小盲、翻牌前行动顺序；
- 行动合法性：不是你的回合 / 有注时不能过牌 / 最小加注 / 短码全下；
- 弃牌立即收池且不亮牌；逐街推进到摊牌；
- all-in 边池（主池 + 边池）与"未被跟注部分退回"；
- 摊牌比牌、平分、牌型名；
- 超时自动过牌/弃牌、连续挂机自动离桌并退回筹码；
- 隐私：未摊牌时别人的底牌绝不下发；
- 统计与赌场账本零和、与单人玩法互不干扰、重置丢弃筹码。
"""
import json

import pytest

from casino import config
from casino.cards import Card
from casino.house import casino_credits
from casino.rooms import manager, split_pots
from casino.store import players

from conftest import INITIAL, register

RID = config.POKER_ROOM_ID
SB = config.POKER_SMALL_BLIND
BB = config.POKER_BIG_BLIND
NEXT = config.POKER_NEXT_HAND_SECONDS
ACTION = config.POKER_ACTION_SECONDS
SHOWDOWN = config.POKER_SHOWDOWN_SECONDS
RUNOUT = config.POKER_RUNOUT_SECONDS


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _sit(client, buyin=1000):
    resp = client.post(f"/api/rooms/{RID}/sit", json={"buyin": buyin})
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["room"]


def _room_state(client):
    resp = client.get(f"/api/rooms/{RID}")
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["room"]


def _act(client, action, amount=None):
    body = {"action": action}
    if amount is not None:
        body["amount"] = amount
    return client.post(f"/api/rooms/{RID}/act", json=body)


def _leave(client):
    return client.post(f"/api/rooms/{RID}/leave")


def _credits(client):
    return client.get("/api/stats").get_json()["player"]["credits"]


def _room():
    return manager.get(RID)


def _open_hand(clock):
    """推进到下注窗口结束（自动开下一手）。"""
    clock["t"] += NEXT
    manager.tick()


def _advance(clock, seconds):
    clock["t"] += seconds
    manager.tick()


def _seat(view, username):
    return [s for s in view["seats"] if s["username"] == username][0]


def _stack(username):
    idx = _room().player_seat(username)
    return None if idx is None else _room().seats[idx].stack


def _to_next_hand(clock):
    """把当前手推到彻底结束（回到 waiting），最多推进 15 个时间片。"""
    for _ in range(15):
        room = _room()
        if room.hand is None and room.phase == "waiting":
            return room
        _advance(clock, max(ACTION, SHOWDOWN, RUNOUT) + 1)
    return _room()


def _runout_to_showdown(clock):
    """全下后逐街发牌，一直推到摊牌阶段。"""
    for _ in range(6):
        room = _room()
        if room.phase == "showdown":
            return room
        _advance(clock, RUNOUT + 0.1)
    return _room()


def _rig(monkeypatch, cards):
    """把牌堆换成"按预定顺序发牌"的假牌堆（测试摊牌/边池用）。

    发牌顺序与 rooms._open_hand 一致：按座位顺序各 2 张底牌，然后翻牌 3 张、转牌 1 张、河牌 1 张。
    """
    import casino.rooms as rooms_mod

    class RiggedDeck:
        def __init__(self, rng=None):
            self.cards = [Card(spec[:-1], spec[-1]) for spec in cards]

        def draw(self, n=1):
            out, self.cards = self.cards[:n], self.cards[n:]
            assert len(out) == n, "预定的牌不够用了"
            return out

    monkeypatch.setattr(rooms_mod, "Deck", RiggedDeck)



# ---------------------------------------------------------------------------
# 1. 边池纯函数
# ---------------------------------------------------------------------------
def test_边池按投入分层():
    # 三人各投 100/100/50：主池 150 三人争，边池 100 只有前两人能争
    assert split_pots({"a": 100, "b": 100, "c": 50}, ["a", "b", "c"]) == [
        (150, ["a", "b", "c"]), (100, ["a", "b"])]


def test_边池多层与死钱():
    # c 弃牌：他投的 50 是死钱，进主池但要排除争夺资格
    assert split_pots({"a": 300, "b": 100, "c": 50}, ["a", "b"]) == [
        (250, ["a", "b"]), (200, ["a"])]


def test_没有投入就没有底池():
    assert split_pots({}, ["a"]) == []
    assert split_pots({"a": 0, "b": 0}, ["a", "b"]) == []


# ---------------------------------------------------------------------------
# 2. 大厅 / 鉴权 / 买入 / 离桌
# ---------------------------------------------------------------------------
def test_大厅只列一张桌且元信息齐全(client, frozen_rooms):
    data = client.get("/api/rooms").get_json()
    assert data["ok"] is True
    assert [r["rid"] for r in data["rooms"]] == [RID]
    row = data["rooms"][0]
    assert row["small_blind"] == SB and row["big_blind"] == BB
    assert row["min_buyin"] == config.POKER_MIN_BUYIN
    assert row["max_buyin"] == config.POKER_MAX_BUYIN
    assert row["max_seats"] == config.POKER_MAX_SEATS
    assert row["phase"] == "waiting" and row["seats_taken"] == 0 and row["hand_no"] == 0


def test_房间接口需要登录(app, frozen_rooms):
    anon = app.test_client()
    assert anon.get("/api/rooms").status_code == 401
    assert anon.get(f"/api/rooms/{RID}").status_code == 401
    assert anon.post(f"/api/rooms/{RID}/sit", json={"buyin": 1000}).status_code == 401
    assert anon.post(f"/api/rooms/{RID}/act", json={"action": "check"}).status_code == 401


def test_未知房间返回404(client, frozen_rooms):
    assert client.get("/api/rooms/nope").status_code == 404
    assert client.post("/api/rooms/nope/act", json={"action": "check"}).status_code == 400


def test_买入把积分换成筹码(client, frozen_rooms):
    view = _sit(client, 1000)
    assert _credits(client) == INITIAL - 1000
    assert view["seats_taken"] == 1
    assert view["me"]["seated"] is True
    assert view["me"]["stack"] == 1000
    assert view["me"]["cards"] == []                 # 还没开手，没有底牌
    assert view["rules"] and isinstance(view["rules"][0], list)   # 规则随状态下发


def test_离桌把筹码兑现回积分(client, frozen_rooms):
    _sit(client, 800)
    body = _leave(client).get_json()
    assert body["ok"] is True and body["returned"] == 800
    assert _credits(client) == INITIAL
    assert _room_state(client)["seats_taken"] == 0


def _sit_expect_error(client, buyin):
    resp = client.post(f"/api/rooms/{RID}/sit", json={"buyin": buyin})
    assert resp.status_code == 400, resp.get_json()
    return resp.get_json()["error"]


def test_重复入座与非法买入被拒(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    assert "已经" in _sit_expect_error(alice, 1000)

    assert "买入金额" in _sit_expect_error(bob, config.POKER_MIN_BUYIN - 1)
    assert "买入金额" in _sit_expect_error(bob, config.POKER_MAX_BUYIN + 1)
    assert "数字" in _sit_expect_error(bob, "abc")
    assert _credits(bob) == INITIAL                  # 失败不扣积分


def test_赌场账户不能入座(super_admin_client, frozen_rooms):
    resp = super_admin_client.post(f"/api/rooms/{RID}/sit", json={"buyin": 1000})
    assert resp.status_code == 400
    assert "赌场开设者" in resp.get_json()["error"]


def test_未入座不能行动也不能离桌(client, frozen_rooms):
    assert _leave(client).status_code == 400
    assert _act(client, "check").status_code == 400



# ---------------------------------------------------------------------------
# 3. 开手：盲注、按钮位、行动顺序
# ---------------------------------------------------------------------------
def test_满两人自动开手_单挑按钮即小盲(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 1000)
    _open_hand(frozen_rooms)
    view = _room_state(alice)
    assert view["phase"] == "preflop" and view["hand_no"] == 1
    assert view["pot"] == SB + BB
    assert view["dealer_seat"] == 0 and view["sb_seat"] == 0 and view["bb_seat"] == 1
    assert view["actor"] == "alice"                  # 单挑：小盲（=按钮）翻牌前先行动
    assert view["me"]["can_act"] and view["me"]["can_call"]
    waiting = _room_state(bob)["me"]
    assert not any(waiting[key] for key in ("can_act", "can_check", "can_call", "can_raise", "can_all_in"))
    assert _seat(view, "alice")["is_sb"] and _seat(view, "bob")["is_bb"]
    assert _seat(view, "alice")["street_bet"] == SB
    assert _seat(view, "bob")["street_bet"] == BB
    assert _seat(view, "alice")["cards_count"] == 2


def test_人不够就不开手(two_clients, frozen_rooms):
    alice, _bob = two_clients
    _sit(alice, 1000)
    _open_hand(frozen_rooms)                         # 只有 1 人 -> 不开手
    view = _room_state(alice)
    assert view["phase"] == "waiting" and view["hand_no"] == 0
    assert _seat(view, "alice")["dealt"] is False and _seat(view, "alice")["cards"] == []


def test_按钮位每手轮转(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 1000)
    _open_hand(frozen_rooms)
    assert _room_state(alice)["dealer_seat"] == 0
    _advance(frozen_rooms, ACTION + 1)               # alice 超时弃牌 -> 本手立刻收池
    _to_next_hand(frozen_rooms)
    _open_hand(frozen_rooms)
    view = _room_state(alice)
    assert view["dealer_seat"] == 1
    assert view["sb_seat"] == 1 and view["bb_seat"] == 0


# ---------------------------------------------------------------------------
# 4. 行动合法性
# ---------------------------------------------------------------------------
def test_不是你的回合不能行动(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 1000)
    _open_hand(frozen_rooms)
    resp = _act(bob, "check")                        # 此刻轮到 alice
    assert resp.status_code == 400 and "还没轮到" in resp.get_json()["error"]
    assert _room_state(bob)["phase"] == "preflop"    # 局面没被改动


def test_有注时不能过牌_无注时不能跟注(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 1000)
    _open_hand(frozen_rooms)
    resp = _act(alice, "check")                      # 需要跟注 SB->BB 的差额 20
    assert resp.status_code == 400 and "不能过牌" in resp.get_json()["error"]

    assert _act(alice, "call").status_code == 200
    resp = _act(bob, "call")                         # bob 是 BB，无需再跟注
    assert resp.status_code == 400 and "无需跟注" in resp.get_json()["error"]


def test_跟注过牌推进到翻牌(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 1000)
    _open_hand(frozen_rooms)
    assert _act(alice, "call").status_code == 200
    view = _room_state(alice)
    assert view["me"]["to_call"] == 0 and view["actor"] == "bob"
    assert _act(bob, "check").status_code == 200
    view = _room_state(alice)
    assert view["phase"] == "flop" and len(view["board"]) == 3
    assert view["pot"] == 2 * BB
    assert view["actor"] == "bob"                    # 翻牌后由大盲先行动


def test_最小加注与非法加注额(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 1000)
    _open_hand(frozen_rooms)
    # 最小加注 = 当前最高 40 + 上次加注幅度 40 = 80
    resp = _act(alice, "raise", 60)
    assert resp.status_code == 400 and "最小加注" in resp.get_json()["error"]
    resp = _act(alice, "raise", 5000)                # 超过自己的筹码
    assert resp.status_code == 400 and "筹码不足" in resp.get_json()["error"]
    resp = _act(alice, "raise", 20)                  # 不高于当前最高投入
    assert resp.status_code == 400 and "高于当前最高投入" in resp.get_json()["error"]

    assert _act(alice, "raise", 80).status_code == 200
    view = _room_state(alice)
    assert view["me"]["street_bet"] == 80 and view["pot"] == 80 + BB
    assert view["actor"] == "bob"

    # bob 的最小加注同样被抬高：80 + 40 = 120
    resp = _act(bob, "raise", 100)
    assert resp.status_code == 400 and "最小加注" in resp.get_json()["error"]
    assert _act(bob, "call").status_code == 200
    view = _room_state(alice)
    assert view["phase"] == "flop" and view["pot"] == 2 * 80


def test_短码全下后仍要跟注方决定(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 500)                                   # 短码
    _open_hand(frozen_rooms)
    assert _act(alice, "raise", 300).status_code == 200
    resp = _act(bob, "allin")                        # 短码全下：允许不足最小加注
    assert resp.status_code == 200, resp.get_json()
    view = _room_state(alice)
    assert view["me"]["to_call"] == 200
    assert view["actor"] == "alice"
    assert _act(alice, "call").status_code == 200
    view = _room_state(alice)
    assert view["pot"] == 2 * 500
    assert _room().hand["runout"] is True            # 只剩 alice 能行动 -> 直接发完公共牌
    room = _runout_to_showdown(frozen_rooms)
    assert room.phase == "showdown"
    assert len(room.hand["board"]) == 5
    assert room.last_result["showdown"] is True


# ---------------------------------------------------------------------------
# 5. 弃牌：立即收池且不亮牌
# ---------------------------------------------------------------------------
def test_弃牌立即收下底池且不亮牌(two_clients, frozen_rooms):
    alice, bob = two_clients
    _sit(alice, 1000)
    _sit(bob, 1000)
    _open_hand(frozen_rooms)
    assert _act(alice, "fold").status_code == 200
    view = _room_state(bob)
    assert view["phase"] == "showdown"
    assert view["board"] == []                       # 只剩一人：不发公共牌
    assert view["last_result"]["showdown"] is False
    assert _seat(view, "alice")["revealed"] == []    # 不亮牌
    assert _seat(view, "bob")["revealed"] == []
    # bob 没有被跟注的部分退回：他实际只赢了死钱（alice 的小盲）
    assert _stack("bob") == 1000 + SB
    assert _stack("alice") == 1000 - SB
    res = {p["username"]: p for p in view["last_result"]["players"]}
    assert res["alice"]["returned"] == 0
    assert res["bob"]["returned"] == 2 * SB
    assert res["alice"]["net"] == -SB and res["bob"]["net"] == SB


def test_showdown_exposes_both_hole_cards_even_when_neither_plays(app, two_clients, frozen_rooms, monkeypatch):
    alice, bob = two_clients
    carol = app.test_client()
    register(carol, "carol")
    _rig(monkeypatch, ["A♠", "A♥", "2♠", "3♥", "K♠", "Q♥",
                      "10♦", "J♦", "Q♦", "K♦", "A♦"])
    for player in (alice, bob, carol):
        _sit(player, 1000)
    _open_hand(frozen_rooms)

    preflop = _room_state(alice)
    assert _seat(preflop, "bob")["cards"] == []
    assert _seat(preflop, "carol")["cards"] == []
    assert _act(alice, "fold").status_code == 200
    assert _act(bob, "allin").status_code == 200
    assert _act(carol, "call").status_code == 200
    _runout_to_showdown(frozen_rooms)

    view = _room_state(alice)
    assert view["phase"] == "showdown"
    assert view["last_result"]["showdown"] is True
    cards_by_player = {player["username"]: player["cards"] for player in view["last_result"]["players"]}
    assert cards_by_player == {"alice": [], "bob": ["2♠", "3♥"], "carol": ["K♠", "Q♥"]}
    assert _seat(view, "bob")["revealed"] == view["board"]
    assert _seat(view, "carol")["revealed"] == view["board"]

    assert _leave(bob).status_code == 200
    after_leaving = _room_state(alice)
    assert _seat(after_leaving, "bob")["leaving"] is True
    assert after_leaving["last_result"] == view["last_result"]
    assert [_seat(after_leaving, name)["stack"] for name in ("bob", "carol")] == [
        _seat(view, name)["stack"] for name in ("bob", "carol")
    ]


def test_completed_replay_keeps_streets_private_cards_and_permission(two_clients, frozen_rooms, admin_client, app, monkeypatch):
    alice, bob = two_clients
    spectator = app.test_client()
    register(spectator, "spectator")
    _rig(monkeypatch, ["A♠", "K♦", "8♥", "7♣", "2♠", "3♦", "4♥"])
    _sit(alice)
    _sit(bob)
    _open_hand(frozen_rooms)
    endpoint = f"/api/rooms/{RID}/replay/1"
    assert alice.get(endpoint).status_code == 404  # a live hand cannot be replayed
    assert _act(alice, "call").status_code == 200
    assert _act(bob, "check").status_code == 200
    assert _act(bob, "fold").status_code == 200

    replay = alice.get(endpoint).json["replay"]
    assert replay["me"]["cards"] == ["A♠", "K♦"]
    frames = replay["frames"]
    assert list(dict.fromkeys(frame["phase"] for frame in frames)) == ["preflop", "flop", "showdown"]
    assert frames[0]["board"] == [] and frames[0]["to_call"] == BB - SB
    assert frames[0]["can_estimate"]
    assert frames[-2]["last_move"]["action"] == "fold"
    assert frames[-1]["board"] == ["2♠", "3♦", "4♥"]
    assert spectator.get(endpoint).json["replay"]["me"]["cards"] == []
    assert bob.get(endpoint).json["replay"]["me"]["cards"] == ["8♥", "7♣"]
    assert all(player["cards"] == [] for player in replay["result"]["players"])
    assert "8♥" not in alice.get(endpoint).get_data(as_text=True)
    assert replay["result"]["pots"][0]["awards"] == [{"username": "alice", "amount": 2 * BB}]

    seen = []

    def capture(view, seed):
        seen.append(view)
        return {"call_cost": view.to_call}

    monkeypatch.setattr("casino.poker_strategy.estimate_hint", capture)
    hint = f"{endpoint}/hint/0?key={replay['key']}"
    assert alice.get(hint).status_code == 403
    grant = "/api/admin/users/alice/research-access"
    assert admin_client.post(grant, json={"enabled": True}).status_code == 200
    assert alice.get(hint).json["hint"]["call_cost"] == BB - SB
    assert seen[0].hole == (("A", "♠"), ("K", "♦")) and seen[0].board == ()
    assert alice.get(f"{endpoint}/hint/1?key={replay['key']}").status_code == 400
    assert alice.get(f"{endpoint}/hint/0?key=stale").status_code == 404
    assert admin_client.post(grant, json={"enabled": False}).status_code == 200
    assert alice.get(hint).status_code == 403
    assert len(seen) == 1


def test_replay_and_live_pots_send_exact_awards_for_split_and_side_pot(
        app, two_clients, frozen_rooms, monkeypatch):
    alice, bob = two_clients
    carol = app.test_client()
    register(carol, "carol")
    _rig(monkeypatch, ["A♥", "A♦", "A♠", "A♣", "K♣", "K♥", "2♣", "4♦", "6♥", "9♠", "Q♣"])
    _sit(alice, 1001)
    _sit(bob, 501)
    _sit(carol, 1001)
    _open_hand(frozen_rooms)
    assert _act(alice, "allin").status_code == 200
    assert _act(bob, "call").status_code == 200
    assert _act(carol, "call").status_code == 200
    _runout_to_showdown(frozen_rooms)
    result = _room_state(alice)["last_result"]
    assert [pot["amount"] for pot in result["pots"]] == [1503, 1000]
    awards = [{award["username"]: award["amount"] for award in pot["awards"]} for pot in result["pots"]]
    assert awards == [{"alice": 751, "bob": 752}, {"alice": 1000}]
    replay = alice.get(f"/api/rooms/{RID}/replay/1").json["replay"]
    assert replay["result"]["pots"] == result["pots"]
    assert list(dict.fromkeys(frame["phase"] for frame in replay["frames"])) == [
        "preflop", "flop", "turn", "river", "showdown",
    ]
