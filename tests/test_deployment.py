import pytest

from conftest import login, register


def test_deleted_account_cookie_stays_invalid_after_reregistration(client, app, admin_client):
    assert admin_client.delete("/api/admin/users/alice").status_code == 200
    assert client.get("/api/auth/me").json["logged_in"] is False

    old_session = app.test_client()
    replacement = app.test_client()
    register(old_session, "spades")
    assert admin_client.delete("/api/admin/users/spades").status_code == 200
    register(replacement, "spades")
    assert old_session.get("/api/stats").status_code == 401
    assert replacement.get("/api/stats").status_code == 200


def test_api_rejects_cross_origin_and_invalid_json(client):
    endpoint = "/api/loan/apply"
    assert client.post(endpoint, json={"amount": 100}, headers={"Origin": "https://other.test"}).status_code == 403
    assert client.post(endpoint, json=[100]).status_code == 400
    assert client.post(endpoint, json={"amount": float("inf")}).status_code == 400
    response = client.post(endpoint, json={"amount": 100, "notes": "a" * 16384})
    assert response.status_code == 413 and response.json["ok"] is False
    response = client.post(endpoint, json={"amount": 100}, headers={"Origin": "http://localhost"})
    assert response.json["status"] == "success"


@pytest.mark.parametrize("suffix", ["", "/save"])
def test_deletion_discards_pending_table_bet(client, frozen_tables, admin_client, suffix):
    from casino.tables import manager

    assert client.post("/api/tables/baccarat/bet", json={"pick": "banker", "bet": 100}).status_code == 200
    assert admin_client.delete(f"/api/admin/users/alice{suffix}").status_code == 200
    assert "alice" not in manager.get("baccarat").bets


def test_fractional_payments_cannot_reduce_debt_without_charging_credits(client, super_admin_client):
    assert client.post("/api/loan/apply", json={"amount": 100}).json["status"] == "success"
    assert super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 100}).status_code == 200
    for endpoint in ("/api/loan/repay", "/api/loan/repay-injection"):
        assert client.post(endpoint, json={"amount": 0.25}).status_code == 400
    assert client.post("/api/loan/default").json["status"] == "default"
    payment = client.post("/api/loan/repay").json
    assert payment["status"] == "success" and payment["credits_paid"] == 101
    assert client.get("/api/stats").json["player"]["credits"] == 10_099
    assert client.get("/api/loan/status").json["injection_outstanding"] == 100


def test_production_requires_secrets_and_secures_existing_admin(app, monkeypatch):
    from app import create_production_app
    from casino.config import ADMIN_PASSWORD, ADMIN_USERNAME

    monkeypatch.delenv("CASINO_SECRET_KEY", raising=False)
    with pytest.raises(ValueError, match="CASINO_SECRET_KEY"):
        create_production_app()

    monkeypatch.setenv("CASINO_SECRET_KEY", "test-key-" * 5)
    monkeypatch.setenv("CASINO_ADMIN_PASSWORD", ADMIN_PASSWORD)
    with pytest.raises(ValueError, match="CASINO_ADMIN_PASSWORD"):
        create_production_app()

    password = "test-admin-password-only"
    monkeypatch.setenv("CASINO_ADMIN_PASSWORD", password)
    monkeypatch.setenv("CASINO_SUPER_ADMIN_PASSWORD", "separate-test-super-password")
    production = create_production_app()
    client = production.test_client()
    kwargs = {"base_url": "https://casino.test", "environ_overrides": {"REMOTE_ADDR": "192.0.2.17"}}
    assert client.post("/api/auth/login", json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD}, **kwargs).status_code == 400
    response = client.post("/api/auth/login",
                           json={"username": ADMIN_USERNAME, "password": password, "remember": True}, **kwargs)
    assert response.status_code == 200
    cookie = response.headers["Set-Cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Expires=" in cookie
    assert client.get("/admin", **kwargs).status_code == 200
    assert client.get("/api/research/simulate?n=50001", **kwargs).status_code == 400
    production.config["AUTH_REQUEST_LIMIT"] = 2
    assert client.post("/api/auth/login", json={"username": ADMIN_USERNAME, "password": password}, **kwargs).status_code == 429
    separate_client = production.test_client()
    assert login(separate_client, ADMIN_USERNAME, password)["role"] == "admin"


def test_research_results_preserve_sampled_path_and_handle_large_inputs(admin_client):
    from casino.research import simulate, streaks
    from casino.research.analytic import videopoker_hand_probabilities

    result = simulate("roulette", {"kind": "color", "value": "red"}, n=500, seed=42)
    assert result["path"][:5] == [0, 20, 0, 0, 0]
    assert len(result["path"]) == 251
    result = streaks("roulette", {"kind": "straight", "value": 0}, n=1000, seed=42)
    assert sum(int(length) * count for length, count in result["histogram"].items()) == result["losses"]
    cards = videopoker_hand_probabilities()
    assert sum(hand["count"] for hand in cards["hands"]) == 2_598_960
    assert [hand["count"] for hand in cards["hands"]][:3] == [4, 36, 624]
    result = admin_client.get("/api/research/gamblers_ruin?wealth=100&goal=1000000&p=0.01")
    assert result.status_code == 200 and result.json["data"]["p_ruin"] == 1
