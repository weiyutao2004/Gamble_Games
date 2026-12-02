from random import Random
from time import monotonic

import pytest

from casino import users
from casino.cards import best_hand
from casino.poker_practice import PracticeRoom, PracticeTables
from casino.poker_strategy import Decision, PublicSeat, _DECK, _showdown_score, choose_action, estimate_hint
from casino.rooms import RoomError
from casino.routes import api


ROOM = "/api/practice/holdem"


@pytest.fixture(autouse=True)
def fresh_practice(monkeypatch):
    monkeypatch.setattr(api, "_practice_tables", PracticeTables())


def _view(client, command=None, **data):
    response = client.post(f"{ROOM}/{command}", json=data) if command else client.get(ROOM)
    assert response.status_code == 200, response.json
    return response.json


def _human_turn(client, view):
    for _ in range(8):
        if view["room"]["me"]["can_act"]:
            return view
        view = _view(client, "advance", turn=view["room"]["turn"])
    pytest.fail("practice did not reach a human turn")


def test_practice_is_private_validates_turns_and_avoids_hiding_bot_progress(two_clients):
    alice, bob = two_clients
    assert alice.post(ROOM + "/start", json={"bots": True}).status_code == 400
    assert alice.post(ROOM + "/start", json={"bots": 2}).status_code == 400
    view = _view(alice, "start", bots=5)
    room = view["room"]
    assert len(room["seats"]) == room["max_seats"] == 6
    assert room["me"]["username"] == "alice" and len(room["me"]["cards"]) == 2
    assert all(seat["cards"] == [] for seat in room["seats"][1:])
    assert "hint" not in room and not view["hint_access"]
    assert _view(bob)["room"] is None
    assert bob.post(ROOM + "/advance", json={"turn": room["turn"]}).status_code == 409
    assert alice.post(ROOM + "/act", json={"turn": room["turn"], "action": "fold"}).status_code == 400
    assert _view(alice)["room"]["turn"] == room["turn"]
    progressed = _view(alice, "advance", turn=room["turn"])
    assert progressed["room"]["turn"] != room["turn"]
    assert alice.post(ROOM + "/advance", json={"turn": room["turn"]}).status_code == 409
    assert alice.post(ROOM + "/close", json={"turn": room["turn"]}).status_code == 409
    assert _view(alice, "close", turn=progressed["room"]["turn"])["room"] is None


def test_free_practice_switch_keeps_the_old_table_if_buyin_fails(client):
    from casino.store import players

    free = _view(client, "start", bots=3)["room"]
    player = players.get("alice")
    player.credits = 1000
    target = {"mode": "cash", "bots": 4, "turn": free["turn"]}
    assert client.post(ROOM + "/switch", json=target).status_code == 409
    assert _view(client)["room"]["turn"] == free["turn"]
    assert player.credits == 1000
    assert client.post(ROOM + "/switch", json={**target, "turn": "stale"}).status_code == 409

    player.credits = 10000
    cash = _view(client, "switch", **target)["room"]
    assert cash["mode"] == "cash" and cash["max_seats"] == 5
    assert cash["turn"] != free["turn"] and player.credits == 6000
    assert client.post(ROOM + "/switch", json={"mode": "ranked", "turn": cash["turn"]}).status_code == 409
    assert _view(client)["room"]["mode"] == "cash"
    _view(client, "close", turn=cash["turn"])
    assert player.credits == 10000
    assert _view(client, "start", mode="ranked")["room"]["mode"] == "ranked"


def test_lobby_resume_lists_only_the_players_own_active_games(app, two_clients, frozen_rooms, frozen_tables):
    alice, bob = two_clients
    url = "/api/active-games"
    assert app.test_client().get(url).status_code == 401
    assert alice.get(url).json["views"] == []
    assert alice.post("/api/games/holdem/play", json={"bet": 100}).json["ok"]
    assert alice.post("/api/rooms/holdem/sit", json={"buyin": 500}).json["ok"]
    assert alice.post("/api/tables/baccarat-ez/bet", json={"pick": "player", "bet": 100}).json["ok"]
    practice = _view(alice, "start", bots=3)["room"]

    expected = {"holdem", "poker-room", "poker-practice", "table:baccarat-ez"}
    assert set(alice.get(url).json["views"]) == expected
    assert bob.get(url).json["views"] == []
    assert _view(alice)["room"]["turn"] == practice["turn"]
    assert all(seat["username"] != "bob" for seat in alice.get("/api/tables/baccarat-ez").json["table"]["seats"])

    assert alice.post("/api/tables/baccarat-ez/withdraw").json["ok"]
    assert _view(alice, "close", turn=practice["turn"])["room"] is None
    assert set(alice.get(url).json["views"]) == {"holdem", "poker-room"}


def test_hint_checks_permission_on_every_request_even_with_cached_results(client, admin_client, monkeypatch):
    view = _human_turn(client, _view(client, "start", bots=3))
    turn = view["room"]["turn"]
    url = ROOM + "/hint"
    query = {"turn": turn}
    grant = "/api/admin/users/alice/research-access"
    assert client.get(url, query_string=query).status_code == 403
    assert admin_client.post(grant, json={"enabled": True}).status_code == 200
    assert _view(client)["hint_access"]
    assert client.get(url, query_string={"turn": "wrong"}).status_code == 409

    calls = []

    def estimate(*args):
        calls.append(1)
        return {"win": .25, "tie": .05, "samples": 900}

    monkeypatch.setattr("casino.poker_strategy.estimate_hint", estimate)
    hint = client.get(url, query_string=query)
    assert hint.status_code == 200
    assert client.get(url, query_string=query).json == hint.json
    assert calls == [1]
    assert "hint" not in _view(client)["room"]
    assert admin_client.post(grant, json={"enabled": False}).status_code == 200
    denied = client.get(url, query_string=query)
    assert denied.status_code == 403 and "hint" not in denied.json
    assert not _view(client)["hint_access"]


def test_hint_drops_result_when_access_revoked_during_calculation(client, admin_client, monkeypatch):
    assert admin_client.post("/api/admin/users/alice/research-access", json={"enabled": True}).status_code == 200
    view = _human_turn(client, _view(client, "start", bots=3))

    def estimate(*args):
        users.set_research_access("alice", False)
        return {"win": .5}

    monkeypatch.setattr("casino.poker_strategy.estimate_hint", estimate)
    response = client.get(ROOM + "/hint", query_string={"turn": view["room"]["turn"]})
    assert response.status_code == 403 and "hint" not in response.json


def test_practice_can_act_while_hint_is_computing(client, admin_client, monkeypatch):
    monkeypatch.setattr("casino.poker_strategy.choose_action",
                        lambda view, _: ("call" if view.to_call else "check", None))
    assert admin_client.post("/api/admin/users/alice/research-access", json={"enabled": True}).status_code == 200
    room = _human_turn(client, _view(client, "start", bots=3))["room"]

    def estimate(*args):
        action = "call" if room["me"]["can_call"] else "check"
        assert _view(client, "act", action=action, turn=room["turn"])["room"]["turn"] != room["turn"]
        return {"win": .5}

    monkeypatch.setattr("casino.poker_strategy.estimate_hint", estimate)
    response = client.get(ROOM + "/hint", query_string={"turn": room["turn"]})
    assert response.status_code == 409 and "hint" not in response.json


def test_bot_choice_and_hint_do_not_depend_on_hidden_cards():
    table = PracticeRoom("alice", 5, 0, seed=42, simulation_seed=8)
    actor = table.hand["actor"]
    before = table.decision(actor)
    expected = (choose_action(before, 7, 90), estimate_hint(before, 9, 90))
    invisible = [seat for i, seat in enumerate(table.seats) if i != actor]
    table.hand["deck"].cards.reverse()
    invisible[0].hole, invisible[1].hole = invisible[1].hole, invisible[0].hole
    after = table.decision(actor)
    assert after == before
    assert (choose_action(after, 7, 90), estimate_hint(after, 9, 90)) == expected


def test_hint_divides_ties_and_excludes_pots_hero_cannot_win():
    view = Decision(
        actor=0, dealer=0, seats_total=4, hole=(("2", "♣"), ("3", "♥")),
        board=tuple((rank, "♠") for rank in ("A", "K", "Q", "J", "10")),
        seats=(PublicSeat(0, 10, 30, 0, True, 0), PublicSeat(1, 100, 100, 20, True, 1),
               PublicSeat(2, 100, 100, 20, True, 2), PublicSeat(3, 100, 10, 0, False, 0)),
        to_call=20, last_raise=20, min_raise_to=0, max_raise_to=10, can_raise=False,
    )
    hint = estimate_hint(view, 5, 50)
    assert hint["win"] == 0 and hint["tie"] == 1
    assert hint["showdown_equity"] == pytest.approx(1/3)
    assert hint["contestable_pot"] == 130 and hint["eligible_pots"] == 1
    assert hint["expected_return"] == pytest.approx(43)
    assert hint["call_cost"] == 10 and hint["break_even"] == pytest.approx(10/130)


def test_practice_runs_out_conserves_chips_and_never_records_real_accounts(client, monkeypatch):
    monkeypatch.setattr("casino.poker_strategy.choose_action",
                        lambda view, _: ("call", None) if view.to_call else ("check", None))
    before = client.get("/api/stats").json
    view = _human_turn(client, _view(client, "start", bots=3))
    table = next(iter(api._practice_tables.tables.values()))
    initial_chips = table.total_stack() + table.pot_size()
    turn = view["room"]["turn"]
    assert client.post(ROOM + "/act", json={"turn": turn, "action": "raise", "amount": 150.5}).status_code == 400
    view = _view(client, "act", turn=turn, action="allin")
    for _ in range(15):
        if view["room"]["phase"] == "showdown":
            break
        table.deadline = 0
        view = _view(client, "advance", turn=view["room"]["turn"])
    result = view["room"]["last_result"]
    assert result["showdown"] and len(result["board"]) == 5
    assert all(len(record["cards"]) == 2 for record in result["players"])
    assert sum(p["net"] for p in result["players"]) == 0
    assert table.total_stack() == initial_chips
    assert client.get("/api/stats").json == before
    if view["room"]["can_start_next"]:
        next_view = _view(client, "next", turn=view["room"]["turn"])["room"]
        assert next_view["hand_no"] == 2
        assert all(s["cards"] == [] for s in next_view["seats"][1:])


def test_short_all_in_does_not_reopen_raising_for_prior_actors():
    table = PracticeRoom("alice", 3, 0, seed=4)
    table.seats[1].stack = 140
    table.act("CPU 3", "raise", 120, 0)
    table.act("alice", "call", None, 0)
    table.act("CPU 1", "allin", None, 0)
    assert table._me(2)["can_raise"]
    table.act("CPU 2", "call", None, 0)
    assert table._me(3)["can_call"] and not table._me(3)["can_raise"]
    with pytest.raises(RoomError, match="当前不能再加注"):
        table.act("CPU 3", "raise", 240, 0)


def test_practice_prunes_expired_tables_without_advancing_them(two_clients):
    tables = PracticeTables()
    old = tables.start("old", "alice", 3)
    tables.tables["old"].last_used = monotonic() - 50 * 60
    tables.start("new", "bob", 3)
    with tables.table("old") as table:
        assert table is None
    assert old["hand_no"] == 1


def test_optimized_score_matches_settlement_evaluator():
    rng = Random(42)
    for size in (5, 6, 7):
        for _ in range(100):
            cards = rng.sample(_DECK, size)
            assert _showdown_score(cards) == best_hand(cards)[0]


def test_deep_preflop_uses_normal_sizes_even_with_premium_cards():
    from casino.poker_strategy import _raise_targets

    table = PracticeRoom("alice", 5, 0, seed=12)
    actor = table.hand["actor"]
    cards = [card for card in _DECK if card.rank == "A"][:2]
    table.seats[actor].hole = cards
    view = table.decision(actor)
    seat = view.seats[actor]
    others = [other for other in view.seats if other.number != actor and other.stack]
    assert _raise_targets(view, seat, others, table.pot_size()) == [100, 120]
    for seed in range(12):
        move, amount = choose_action(view, seed, 100)
        assert move in ("call", "raise")
        assert amount in (None, 100, 120)

    table.seats[actor].stack = 400
    view = table.decision(actor)
    assert view.max_raise_to in _raise_targets(view, view.seats[actor], others, table.pot_size())


def test_cash_table_settles_only_covered_chips_and_closes_once(client, monkeypatch):
    monkeypatch.setattr("casino.poker_strategy.choose_action", lambda view, _: ("call", None))
    view = _human_turn(client, _view(client, "start", bots=3, mode="cash"))
    assert view["room"]["mode"] == "cash"
    assert client.get("/api/stats").json["player"]["credits"] == 6000
    room = _view(client, "act", turn=view["room"]["turn"], action="raise", amount=120)["room"]
    assert room["me"]["stack"] == 3880
    assert room["last_move"]["action"] == "raise"
    assert room["cashout"] == 3960
    turn = room["turn"]
    assert _view(client, "close", turn=turn)["room"] is None
    assert _view(client, "close", turn=turn)["room"] is None
    stats = client.get("/api/stats").json["player"]
    assert stats["credits"] == 9960 and stats["by_game"]["holdem-practice-cash"]["net"] == -40


def test_cash_table_balance_recovers_from_persisted_checkpoint(client, monkeypatch):
    from casino.store import players

    monkeypatch.setattr("casino.poker_strategy.choose_action", lambda view, _: ("call", None))
    view = _human_turn(client, _view(client, "start", mode="cash"))
    room = _view(client, "act", turn=view["room"]["turn"], action="call")["room"]
    assert room["cashout"] == 3960
    players.reset_for_testing()
    monkeypatch.setattr(api, "_practice_tables", PracticeTables())
    assert _view(client)["room"] is None
    assert _view(client)["room"] is None
    assert client.get("/api/stats").json["player"]["credits"] == 9960


@pytest.mark.parametrize(("player_wins", "rank", "prize"), [(True, 1, 10000), (False, 2, 5000)])
def test_ranked_elimination_pays_once(client, player_wins, rank, prize):
    from casino.cards import Card

    room = _view(client, "start", mode="ranked")["room"]
    assert client.get("/api/stats").json["player"]["credits"] == 10000
    table = next(iter(api._practice_tables.tables.values()))
    table.rank_order = {2: 4, 3: 3}
    for i, seat in enumerate(table.seats):
        seat.stack = 0
        seat.street_bet = 0
        seat.invested = table.starting_stack * 2 if i < 2 else 0
        if i >= 2:
            seat.hole = []
        else:
            rank_name = "A" if (i == 0) == player_wins else "K"
            seat.hole = [Card(rank_name, "♠"), Card(rank_name, "♥")]
    table.hand["pot"] = table.starting_stack * 4
    table.hand["board"] = [Card(rank_name, suit) for rank_name, suit in
                          (("2", "♣"), ("4", "♦"), ("6", "♥"), ("8", "♠"), ("J", "♣"))]
    table.hand["runout"] = True
    table.hand["actor"] = None
    table.deadline = 0

    result = _view(client, "advance", turn=room["turn"])["room"]
    assert result["ranked"]["finished"]
    assert result["ranked"]["rank"] == rank
    assert result["ranked"]["prize"] == prize
    assert not result["can_start_next"]
    assert client.get("/api/stats").json["player"]["credits"] == 10000 + prize
    _view(client)
    _view(client, "close", turn=result["turn"])
    assert client.get("/api/stats").json["player"]["credits"] == 10000 + prize


def test_ranked_early_exit_and_admin_balance_reset(client, admin_client):
    room = _view(client, "start", mode="ranked")["room"]
    _view(client, "close", turn=room["turn"])
    assert client.get("/api/stats").json["player"]["credits"] == 10000

    room = _view(client, "start", mode="cash")["room"]
    assert admin_client.post("/api/admin/users/alice/reset").status_code == 200
    assert _view(client)["room"] is None
    _view(client, "close", turn=room["turn"])
    assert client.get("/api/stats").json["player"]["credits"] == 10000


def test_practice_replay_belongs_to_its_owner(two_clients, monkeypatch):
    alice, bob = two_clients
    monkeypatch.setattr("casino.poker_strategy.choose_action", lambda view, _: ("fold", None))
    view = _human_turn(alice, _view(alice, "start"))
    cards = view["room"]["me"]["cards"]
    view = _view(alice, "act", turn=view["room"]["turn"], action="fold")
    view = _view(alice, "advance", turn=view["room"]["turn"])
    assert view["room"]["phase"] == "showdown"
    replay = alice.get(ROOM + "/replay/1").json["replay"]
    assert replay["me"]["cards"] == cards
    assert replay["frames"][-1]["phase"] == "showdown"
    assert bob.get(ROOM + "/replay/1").status_code == 404
