from casino import users


RESEARCH = "/api/research/house_edge"
GRANT = "/api/admin/users/alice/research-access"


def test_research_routes_default_to_denied_for_players(client):
    topics = ("house_edge", "gamblers_ruin", "simulate", "bj_strategy", "streaks",
              "kelly", "videopoker_prob", "videopoker_sim", "holdem_equity", "kelly_experiment",
              "baccarat_compare", "videopoker_holds", "blackjack_actions", "holdem_dealer",
              "five_card_odds", "slot_probabilities", "distribution_risk")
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
