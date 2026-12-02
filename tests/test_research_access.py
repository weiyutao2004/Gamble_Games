import pytest

from casino import users
from casino.cards import Card
from casino.games import get_game
from casino.research import hand_decisions
from casino.rng import RNG


RESEARCH = "/api/research/house_edge"
GRANT = "/api/admin/users/alice/research-access"


def test_research_routes_default_to_denied_for_players(client):
    topics = ("house_edge", "gamblers_ruin", "simulate", "bj_strategy", "streaks",
              "kelly", "videopoker_prob", "videopoker_sim", "holdem_equity", "kelly_experiment",
              "baccarat_compare", "videopoker_holds", "blackjack_actions", "holdem_dealer",
              "five_card_odds", "slot_probabilities", "distribution_risk", "holdem_draws")
    assert client.get("/api/auth/me").json["research_access"] is False
    for topic in topics:
        response = client.get(f"/api/research/{topic}")
        assert response.status_code == 403
        assert "data" not in response.json
    assert client.post(GRANT, json={"enabled": True}).status_code == 403


def test_admin_and_boss_manage_access_for_existing_player_session(client, admin_client, super_admin_client):
    assert admin_client.get(RESEARCH).status_code == 200
    assert super_admin_client.get(RESEARCH).status_code == 200
    assert admin_client.post(GRANT, json={"enabled": "true"}).status_code == 400
    assert client.get(RESEARCH).status_code == 403

    response = admin_client.post(GRANT.replace("alice", "ALICE"), json={"enabled": True})
    assert response.json == {"ok": True, "username": "alice", "research_access": True}
    users.reset_for_testing()
    assert client.get("/api/auth/me").json["research_access"] is True
    assert client.get(RESEARCH).status_code == 200
    rows = admin_client.get("/api/admin/users").json["users"]
    assert next(user for user in rows if user["username"] == "alice")["research_access"] is True

    assert super_admin_client.post(GRANT, json={"enabled": False}).json["research_access"] is False
    users.reset_for_testing()
    assert client.get("/api/auth/me").json["research_access"] is False
    assert client.get(RESEARCH).status_code == 403


def test_privileged_access_follows_current_role(client, admin_client):
    role_url = "/api/admin/users/alice/role"
    assert admin_client.post(role_url, json={"role": "admin"}).status_code == 200
    assert client.get(RESEARCH).status_code == 200
    assert admin_client.post(GRANT, json={"enabled": False}).status_code == 400
    assert admin_client.post(role_url, json={"role": "player"}).status_code == 200
    assert client.get(RESEARCH).status_code == 403


def test_request_drops_result_if_access_is_revoked_during_calculation(client, admin_client, monkeypatch):
    import casino.research

    assert admin_client.post(GRANT, json={"enabled": True}).status_code == 200

    def revoke_while_calculating():
        assert admin_client.post(GRANT, json={"enabled": False}).status_code == 200
        return {"test_result": True}

    monkeypatch.setattr(casino.research, "house_table", revoke_while_calculating)
    response = client.get(RESEARCH)
    assert response.status_code == 403 and "data" not in response.json


def test_blackjack_hint_uses_only_the_current_visible_cards(client, admin_client):
    game = get_game("alice", "blackjack")
    game.rng = RNG(seed=0)
    url = "/api/games/blackjack/hint"
    assert client.get(url).status_code == 403
    assert admin_client.post(GRANT, json={"enabled": True}).status_code == 200
    assert client.get(url).status_code == 409

    dealt = client.post("/api/games/blackjack/play", json={"bet": 100}).json["data"]
    hand, upcard = dealt["player"]["cards"], dealt["dealer"]["cards"][0]
    assert dealt["hint_access"] and dealt["can_double"]
    assert dealt["dealer"] == {"cards": [upcard, "?"], "total": None}
    assert client.get("/api/games/blackjack/state").json["data"]["dealer"] == dealt["dealer"]

    response = client.get(url, query_string={"hand": "As Ks", "dealer": "Ah", "bet": 1})
    assert response.status_code == 200
    hints = response.json
    assert (hints["hand"], hints["dealer"], hints["bet"]) == (hand, upcard, 100)
    rows = {row["action"]: row for row in hints["rows"]}
    assert rows.keys() == {"stand", "hit", "double"}
    analysis = hand_decisions.blackjack_actions(" ".join(hand), upcard, 100)
    for row in analysis["rows"]:
        actual = rows[row["action"]]
        assert actual["win_rate"] == pytest.approx(sum(
            item["probability"] for item in row["distribution"] if item["net"] > 0
        ))
        assert actual["tie_rate"] == pytest.approx(sum(
            item["probability"] for item in row["distribution"] if item["net"] == 0
        ))
        assert actual["ev"] == pytest.approx(row["ev"])

    game.session["dealer_hand"][1] = Card("A", "♦")
    assert client.get(url).json == hints

    hit = client.post("/api/games/blackjack/action", json={"action": "hit"}).json["data"]
    updated = client.get(url).json
    assert updated["hand"] == hit["player"]["cards"]
    assert len(updated["hand"]) == 3
    assert {row["action"] for row in updated["rows"]} == {"stand", "hit"}

    client.post("/api/games/blackjack/action", json={"action": "stand"})
    assert client.get(url).status_code == 409


def test_blackjack_hint_excludes_unaffordable_double_and_checks_revocation(client, admin_client, monkeypatch):
    get_game("alice", "blackjack").rng = RNG(seed=0)
    assert admin_client.post(GRANT, json={"enabled": True}).status_code == 200
    dealt = client.post("/api/games/blackjack/play", json={"bet": 6000}).json["data"]
    assert dealt["hint_access"] and not dealt["can_double"]
    url = "/api/games/blackjack/hint"
    assert {row["action"] for row in client.get(url).json["rows"]} == {"stand", "hit"}

    calculate = hand_decisions.blackjack_actions

    def revoke_while_calculating(*args, **kwargs):
        assert admin_client.post(GRANT, json={"enabled": False}).status_code == 200
        return calculate(*args, **kwargs)

    monkeypatch.setattr(hand_decisions, "blackjack_actions", revoke_while_calculating)
    response = client.get(url)
    assert response.status_code == 403 and "rows" not in response.json
    assert client.get("/api/games/blackjack/state").json["data"]["hint_access"] is False
