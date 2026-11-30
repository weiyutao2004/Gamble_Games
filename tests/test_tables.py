"""多人牌桌（同桌下注）测试。

时间冻结
--------
牌桌状态机按真实时间自动推进（下注窗口 15s -> 开牌 4s -> 结算展示 6s）。测试用
frozen_tables fixture 冻结 tables.now() 并停掉后台线程，改为手动 tables.manager.tick()
推进，因此本文件里没有任何 sleep，跑得飞快且完全确定。

重点覆盖
--------
- 牌桌大厅只列出"可同桌"的游戏（百家乐/骰宝/轮盘）；
- 下注即扣款、改注只补差额、撤注退款、封盘后拒绝下注；
- 一局只开一次牌：多人同桌共享同一牌面，各按自己的注额独立结算；
- 结算入账/统计与单人模式口径一致；无人下注不发牌；
- 与单人模式互不干扰：同一玩家可以同时玩单人和牌桌。
"""
from casino import config
from casino.store import players
from casino.tables import manager

INITIAL = 10_000


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _state(client, tid="baccarat"):
    resp = client.get(f"/api/tables/{tid}")
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def _bet(client, pick="banker", bet=100, tid="baccarat"):
    return client.post(f"/api/tables/{tid}/bet", json={"pick": pick, "bet": bet})


def _withdraw(client, tid="baccarat"):
    return client.post(f"/api/tables/{tid}/withdraw")


def _credits(client) -> int:
    return client.get("/api/stats").get_json()["player"]["credits"]


def _deal(clock):
    """推进到下注窗口结束（开牌）。"""
    clock["t"] += config.TABLE_BETTING_SECONDS
    manager.tick()


def _finish_dealing(clock):
    """推进到开牌动画结束（结算）。"""
    clock["t"] += config.TABLE_DEALING_SECONDS
    manager.tick()


# ---------------------------------------------------------------------------
# 大厅与元信息
# ---------------------------------------------------------------------------
def test_lobby_lists_only_table_games(client, frozen_tables):
    data = client.get("/api/tables").get_json()
    assert data["ok"] is True
    tids = [t["tid"] for t in data["tables"]]
    assert tids == ["baccarat", "baccarat-ez", "baccarat-no-commission", "roulette", "sicbo"]
    for t in data["tables"]:
        assert t["phase"] == "betting"
        assert t["picks"] and all(isinstance(k, str) for k in t["picks"])
        assert t["round_no"] == 0
        assert 0 < t["seconds_left"] <= config.TABLE_BETTING_SECONDS
        assert t["online"] == 0


def test_games_menu_marks_table_ready(client):
    games = {g["id"]: g for g in client.get("/api/games").get_json()["games"]}
    assert games["baccarat"]["table_ready"] is True
    assert games["sicbo"]["table_ready"] is True
    assert games["roulette"]["table_ready"] is True
    # 单人玩法不可同桌
    for gid in ("blackjack", "slots", "videopoker", "poker"):
        assert games[gid]["table_ready"] is False


def test_unknown_table_404(client, frozen_tables):
    assert client.get("/api/tables/blackjack").status_code == 404
    assert client.post("/api/tables/blackjack/bet", json={"pick": "banker", "bet": 100}).status_code == 400


def test_tables_require_login(app):
    anon = app.test_client()
    assert anon.get("/api/tables").status_code == 401
    assert anon.get("/api/tables/baccarat").status_code == 401
    assert anon.post("/api/tables/baccarat/bet", json={"bet": 100}).status_code == 401


# ---------------------------------------------------------------------------
# 下注 / 改注 / 撤注（资金流）
# ---------------------------------------------------------------------------
def test_bet_deducts_and_shows_in_state(client, frozen_tables):
    resp = _bet(client, "banker", 200)
    assert resp.status_code == 200, resp.get_json()
    body = resp.get_json()
    assert body["player"]["credits"] == INITIAL - 200
    assert body["table"]["my_bet"] == {"pick": "banker", "bet": 200}
    assert body["table"]["total_bet"] == 200

    st = _state(client)
    assert st["table"]["phase"] == "betting"
    mine = [s for s in st["table"]["seats"] if s["username"] == "alice"]
    assert mine and mine[0]["mine"] is True and mine[0]["bet"] == 200
    assert mine[0]["pick_name"] == "庄 0.95:1"
    assert _credits(client) == INITIAL - 200


def test_rebet_only_pays_the_difference(client, frozen_tables):
    assert _bet(client, "player", 100).status_code == 200
    assert _bet(client, "tie", 500).status_code == 200       # 改注：只补 400
    assert _credits(client) == INITIAL - 500
    assert _state(client)["table"]["my_bet"] == {"pick": "tie", "bet": 500}


def test_bet_rejects_bad_amount_and_pick(client, frozen_tables):
    assert _bet(client, "banker", 5).status_code == 400          # 低于最低下注
    assert _bet(client, "banker", 0).status_code == 400
    assert _bet(client, "banker", "abc").status_code == 400      # 非数字
    resp = _bet(client, "nope", 100)                            # 无效押注项
    assert resp.status_code == 400
    assert "押注项" in resp.get_json()["error"]
    assert _credits(client) == INITIAL                          # 失败一分不扣


def test_bet_rejected_when_not_enough_credits(client, frozen_tables):
    players.get("alice").credits = 10
    resp = _bet(client, "banker", 100)
    assert resp.status_code == 400
    assert "积分不足" in resp.get_json()["error"]
    assert players.get("alice").credits == 10                    # 失败不扣款


def test_withdraw_refunds(client, frozen_tables):
    assert _bet(client, "banker", 300).status_code == 200
    resp = _withdraw(client)
    assert resp.status_code == 200
    assert resp.get_json()["refund"] == 300
    assert _credits(client) == INITIAL
    assert _state(client)["table"]["my_bet"] is None
    assert _withdraw(client).status_code == 400                  # 没下注不能撤


def test_bet_rejected_after_deadline(client, frozen_tables):
    frozen_tables["t"] += config.TABLE_BETTING_SECONDS           # 已过封盘时间，tick 还没跑到
    resp = _bet(client)
    assert resp.status_code == 400
    assert "封盘" in resp.get_json()["error"]


# ---------------------------------------------------------------------------
# 一局生命周期：下注 -> 开牌 -> 结算 -> 下一轮
# ---------------------------------------------------------------------------
def test_round_flow_settlement_and_money(client, frozen_tables):
    assert _bet(client, "banker", 100).status_code == 200
    after_bet = _credits(client)
    assert after_bet == INITIAL - 100

    # 1) 下注窗口结束 -> 开牌：全桌下发同一份动画步骤
    _deal(frozen_tables)
    st = _state(client)
    assert st["table"]["phase"] == "dealing"
    assert st["table"]["round_no"] == 1
    assert st["table"]["sealed"] is True
    steps = st["steps"]
    assert steps[-1]["type"] == "result"
    assert all(s["type"] in ("deal", "result") for s in steps)
    assert st["table"]["total_bet"] == 100
    # 开牌中不能再下注 / 撤注
    assert _bet(client, "player", 100).status_code == 400
    assert _withdraw(client).status_code == 400

    # 2) 开牌动画结束 -> 结算
    _finish_dealing(frozen_tables)
    st = _state(client)
    assert st["table"]["phase"] == "payout"
    board = st["table"]["board"]
    assert board["winner_name"] in ("庄", "闲", "和")
    mine = [r for r in st["results"] if r["username"] == "alice"][0]
    assert mine["pick"] == "banker" and mine["bet"] == 100
    assert mine["net"] == mine["amount"] - 100
    assert mine["won"] == (board["winner"] == "banker")
    if board["winner"] == "banker":                 # 押庄赢：1:0.95（抽 5% 佣金）
        assert mine["amount"] == 100 + int(100 * 0.95)
    if board["winner"] == "tie":                    # 和局退回本金
        assert mine["amount"] == 100 and mine["won"] is False

    # 3) 积分与统计口径与单人模式一致
    d = client.get("/api/stats").get_json()["player"]
    assert d["credits"] == after_bet + mine["amount"]
    assert d["games_played"] == 1
    assert d["by_game"]["baccarat"]["total_wagered"] == 100
    assert d["by_game"]["baccarat"]["total_returned"] == mine["amount"]

    # 4) 历史记录 + 自动开下一轮（注额清零）
    assert st["table"]["history"][0] == {"round_no": 1, "summary": st["table"]["summary"],
                                         "total_bet": 100, "players": 1}
    frozen_tables["t"] += config.TABLE_PAYOUT_SECONDS
    manager.tick()
    st = _state(client)
    assert st["table"]["phase"] == "betting"
    assert st["table"]["my_bet"] is None and st["table"]["total_bet"] == 0
    assert st["table"]["round_no"] == 1


def test_two_players_share_one_round(two_clients, frozen_tables):
    alice, bob = two_clients
    # 相反方向同桌下注：一局牌面两人共享，各自独立结算
    assert _bet(alice, "banker", 100).status_code == 200
    assert _bet(bob, "player", 50).status_code == 200

    st = _state(alice)
    assert st["table"]["total_bet"] == 150
    assert {s["username"] for s in st["table"]["seats"]} == {"alice", "bob"}

    _deal(frozen_tables)
    # 两人看到的是同一局的同一份牌面与步骤
    st_a, st_b = _state(alice), _state(bob)
    assert st_a["table"]["round_no"] == st_b["table"]["round_no"] == 1
    assert st_a["steps"] == st_b["steps"]

    _finish_dealing(frozen_tables)
    st = _state(alice)
    board = st["table"]["board"]
    res = {r["username"]: r for r in st["results"]}
    assert set(res) == {"alice", "bob"}
    assert all(r["bet"] for r in res.values())
    assert res["alice"]["won"] == (board["winner"] == "banker")
    assert res["bob"]["won"] == (board["winner"] == "player")
    if board["winner"] == "banker":
        assert res["bob"]["amount"] == 0
    if board["winner"] == "player":
        assert res["alice"]["amount"] == 0 and res["bob"]["amount"] == 100
    assert _credits(alice) == INITIAL - 100 + res["alice"]["amount"]
    assert _credits(bob) == INITIAL - 50 + res["bob"]["amount"]
    # 各自都记一笔对局
    assert alice.get("/api/stats").get_json()["player"]["games_played"] == 1
    assert bob.get("/api/stats").get_json()["player"]["games_played"] == 1


def test_no_bets_means_no_deal(client, frozen_tables):
    """无人下注：不发牌（不消耗随机数、不进历史），直接开下一轮下注窗口。"""
    _deal(frozen_tables)
    st = _state(client)
    assert st["table"]["phase"] == "betting"
    assert st["table"]["round_no"] == 0
    assert st["table"]["history"] == []
    assert "steps" not in st
    assert _bet(client, "banker", 100).status_code == 200        # 新一轮仍然可以下注


def test_roulette_and_sicbo_table_picks(client, frozen_tables):
    """骰宝/轮盘押注键（轮盘为 "kind:value"）同样支持同桌。"""
    assert _bet(client, "big", 100, tid="sicbo").status_code == 200
    _deal(frozen_tables)
    _finish_dealing(frozen_tables)
    st = _state(client, "sicbo")
    board = st["table"]["board"]
    assert len(board["dice"]) == 3 and board["total"] == sum(board["dice"])
    assert st["results"][0]["pick_name"] == "大 1:1"

    frozen_tables["t"] += config.TABLE_PAYOUT_SECONDS
    manager.tick()
    assert _bet(client, "color:red", 100, tid="roulette").status_code == 200
    _deal(frozen_tables)
    _finish_dealing(frozen_tables)
    st = _state(client, "roulette")
    assert st["table"]["board"]["number"] in range(0, 37)
    res = st["results"][0]
    assert res["pick_name"] == "红 1:1"
    assert res["won"] == (st["table"]["board"]["color"] == "red")


# ---------------------------------------------------------------------------
# 离桌 / 登出 / 重置
# ---------------------------------------------------------------------------
def test_leave_marks_offline_but_bet_stands(client, frozen_tables):
    """离席 -> 座位标为离线，但桌上的注照常结算（与真实赌场一致）。"""
    assert _bet(client, "player", 100).status_code == 200
    assert client.post("/api/tables/baccarat/leave").status_code == 200
    table = manager.get("baccarat")
    assert "alice" not in table.seen                       # 立即离席
    view = manager.state("baccarat")                       # 不传用户名：只观察，不把自己标回在线
    seat = [s for s in view["table"]["seats"] if s["username"] == "alice"][0]
    assert seat["online"] is False and seat["bet"] == 100
    assert view["table"]["online"] == 0
    _deal(frozen_tables)
    _finish_dealing(frozen_tables)
    assert any(r["username"] == "alice" for r in manager.state("baccarat")["results"])


def test_idle_player_is_marked_offline(two_clients, frozen_tables):
    """超过 TABLE_IDLE_SECONDS 没轮询 -> 视为离线（注仍然有效）。"""
    alice, bob = two_clients
    assert _bet(bob, "banker", 100).status_code == 200
    frozen_tables["t"] += config.TABLE_IDLE_SECONDS + 1
    seats = {s["username"]: s for s in _state(alice)["table"]["seats"]}
    assert seats["alice"]["online"] is True
    assert seats["bob"]["online"] is False and seats["bob"]["bet"] == 100


def test_logout_marks_offline_but_bet_stands(two_clients, frozen_tables):
    alice, bob = two_clients
    assert _bet(bob, "banker", 100).status_code == 200
    assert bob.post("/api/auth/logout").status_code == 200
    st = _state(alice)
    seat = [s for s in st["table"]["seats"] if s["username"] == "bob"][0]
    assert seat["online"] is False and seat["bet"] == 100
    _deal(frozen_tables)
    _finish_dealing(frozen_tables)
    # 登出/离席不影响已下的注：本局照常结算
    assert "bob" in manager.get("baccarat").results


def test_reset_drops_pending_table_bets(client, frozen_tables, admin_client):
    assert _bet(client, "banker", 500).status_code == 200
    # 重置已收归管理员专属（普通玩家不能自助重置）
    assert admin_client.post("/api/admin/users/alice/reset").status_code == 200
    assert _credits(client) == INITIAL
    st = _state(client)
    assert st["table"]["my_bet"] is None and st["table"]["total_bet"] == 0
    _deal(frozen_tables)
    # 注已放弃 -> 无人下注 -> 不开牌，也不会再有派彩（防止重置后套现）
    assert _state(client)["table"]["round_no"] == 0
    assert _credits(client) == INITIAL


# ---------------------------------------------------------------------------
# 与单人模式互不干扰
# ---------------------------------------------------------------------------
def test_table_does_not_disturb_solo_play(client, frozen_tables):
    """同一玩家可以一边在牌桌下注、一边单人开局，两边资金与统计各自独立累计。"""
    assert _bet(client, "banker", 100).status_code == 200
    solo = client.post("/api/games/baccarat/play", json={"bet": 100, "options": {"pick": "player"}})
    assert solo.status_code == 200, solo.get_json()
    solo_data = solo.get_json()["data"]

    _deal(frozen_tables)
    _finish_dealing(frozen_tables)
    mine = [r for r in _state(client)["results"] if r["username"] == "alice"][0]
    d = client.get("/api/stats").get_json()["player"]
    assert d["by_game"]["baccarat"]["total_wagered"] == 200
    assert d["by_game"]["baccarat"]["total_returned"] == mine["amount"] + solo_data["amount"]
    assert d["credits"] == INITIAL - 200 + mine["amount"] + solo_data["amount"]


def test_table_uses_its_own_game_instance(client, frozen_tables):
    """牌桌用的是自己那份游戏实例（公共随机源），不能动到玩家的单人实例。"""
    from casino.games import get_game
    assert _bet(client, "banker", 100).status_code == 200
    _deal(frozen_tables)
    _finish_dealing(frozen_tables)
    table_game = manager.get("baccarat").game
    assert table_game is not get_game("alice", "baccarat")
    # 牌桌跑完后，玩家单人实例仍可正常开局（互不串局）
    solo = client.post("/api/games/baccarat/play", json={"bet": 100, "options": {"pick": "tie"}})
    assert solo.status_code == 200
