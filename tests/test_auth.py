"""账号系统测试：注册 / 登录 / 登出 / 登录态保护。"""
import os
import sys
from time import time

from itsdangerous import TimestampSigner

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conftest import DEFAULT_PASSWORD, login, register

INITIAL = 10_000


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
def test_register_creates_account_and_initial_credits(client):
    me = client.get("/api/auth/me").get_json()
    assert me["ok"] is True and me["logged_in"] is True and me["username"] == "alice"
    stats = client.get("/api/stats").get_json()["player"]
    assert stats["credits"] == INITIAL and stats["games_played"] == 0


def test_register_duplicate_username_rejected(app):
    a = app.test_client()
    register(a, "spades")
    b = app.test_client()
    resp = b.post("/api/auth/register", json={"username": "spades", "password": "xxxx"})
    assert resp.status_code == 400
    assert "已被注册" in resp.get_json()["error"]


def test_register_duplicate_case_insensitive(app):
    """Windows 文件系统大小写不敏感：Spades 与 spades 视为同一账号。"""
    a = app.test_client()
    register(a, "Spades")
    b = app.test_client()
    resp = b.post("/api/auth/register", json={"username": "SPADES", "password": "xxxx"})
    assert resp.status_code == 400
    assert "已被注册" in resp.get_json()["error"]


def test_register_invalid_username(app):
    c = app.test_client()
    for bad in ("a", "", "含空格 名", "CON", "x" * 17, None):
        resp = c.post("/api/auth/register", json={"username": bad, "password": "xxxx"})
        assert resp.status_code == 400, bad
        assert resp.get_json()["ok"] is False


def test_register_short_password_rejected(app):
    c = app.test_client()
    resp = c.post("/api/auth/register", json={"username": "shortpw", "password": "123"})
    assert resp.status_code == 400
    assert "密码" in resp.get_json()["error"]


# ---------------------------------------------------------------------------
# 登录 / 登出
# ---------------------------------------------------------------------------
def test_login_success_and_wrong_password(app):
    register(app.test_client(), "loginer")
    c = app.test_client()
    login(c, "loginer")
    assert c.get("/api/auth/me").get_json()["username"] == "loginer"

    bad = app.test_client()
    resp = bad.post("/api/auth/login", json={"username": "loginer", "password": "wrong!"})
    assert resp.status_code == 400
    assert "账号或密码错误" in resp.get_json()["error"]
    assert bad.get("/api/auth/me").get_json()["logged_in"] is False


def test_login_unknown_user(app):
    c = app.test_client()
    resp = c.post("/api/auth/login", json={"username": "ghost", "password": "xxxx"})
    assert resp.status_code == 400


def test_logout_clears_session(app):
    c = app.test_client()
    response = c.post("/api/auth/register",
                      json={"username": "byebye", "password": DEFAULT_PASSWORD, "remember": True})
    assert response.status_code == 200
    cookie_name = app.config["SESSION_COOKIE_NAME"]
    assert c.get_cookie(cookie_name).expires is not None
    assert c.get("/api/auth/me").get_json()["logged_in"] is True
    assert c.post("/api/auth/logout").get_json()["ok"] is True
    assert c.get_cookie(cookie_name) is None
    assert c.get("/api/auth/me").get_json()["logged_in"] is False
    # 登出后受保护接口返回 401
    assert c.get("/api/stats").status_code == 401


def test_remembered_login_survives_server_restart_until_expiration(app, monkeypatch):
    from app import create_app

    register(app.test_client(), "remembered")
    monkeypatch.setenv("CASINO_SECRET_KEY", "test-session-key-" * 3)
    clock = int(time())
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: clock)
    first = create_app(bootstrap_admin=False)
    client = first.test_client()
    response = client.post("/api/auth/login",
                           json={"username": "remembered", "password": DEFAULT_PASSWORD, "remember": True})
    assert response.status_code == 200
    cookie_name = first.config["SESSION_COOKIE_NAME"]
    cookie = client.get_cookie(cookie_name)
    assert cookie.expires is not None and cookie.http_only
    assert 29 * 86400 < cookie.expires.timestamp() - time() <= 30 * 86400

    restarted = create_app(bootstrap_admin=False).test_client()
    restarted.set_cookie(cookie_name, cookie.value)
    clock += 29 * 86400
    assert restarted.get("/login").status_code == 302
    status = restarted.get("/api/auth/me")
    assert status.json["username"] == "remembered"
    assert "Set-Cookie" not in status.headers
    clock += 2 * 86400
    assert restarted.get("/api/auth/me").json["logged_in"] is False


def test_session_only_logins_and_existing_cookies_keep_the_short_lifetime(app, monkeypatch):
    from casino.users import session_marker

    client = app.test_client()
    register(client, "shortsession")
    cookie_name = app.config["SESSION_COOKIE_NAME"]
    now = int(time())
    clock = now - 8 * 60 * 60 - 1
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda self: clock)
    response = client.post("/api/auth/login", json={
        "username": "shortsession", "password": DEFAULT_PASSWORD, "remember": False,
    })
    assert response.status_code == 200
    assert client.get_cookie(cookie_name).expires is None

    serializer = app.session_interface.get_signing_serializer(app)
    old_cookie = serializer.dumps({
        "username": "shortsession", "account": session_marker("shortsession", app.secret_key),
    })
    original = app.test_client()
    original.set_cookie(cookie_name, old_cookie)
    clock = now
    assert client.get("/api/stats").status_code == 401
    assert original.get("/api/stats").status_code == 401


# ---------------------------------------------------------------------------
# 未登录保护：游戏/统计/借贷/重置/研究均需登录
# ---------------------------------------------------------------------------
def test_protected_routes_require_login(app):
    c = app.test_client()
    protected = [
        ("post", "/api/games/roulette/play", {"bet": 100}),
        ("post", "/api/games/blackjack/action", {"action": "hit"}),
        ("post", "/api/games/blackjack/reset", {}),
        ("get", "/api/games/blackjack/state", None),
        ("get", "/api/stats", None),
        ("post", "/api/reset", {}),
        ("post", "/api/loan/apply", {"amount": 100}),
        ("get", "/api/loan/status", None),
        ("get", "/api/research/kelly?p=0.5&payout=1", None),
    ]
    for method, url, body in protected:
        resp = getattr(c, method)(url, json=body) if body is not None else getattr(c, method)(url)
        assert resp.status_code == 401, url
        assert resp.get_json()["auth"] is False

    # 公开接口
    assert c.get("/api/games").status_code == 200
    assert c.get("/api/leaderboard").status_code == 200


def test_login_persists_player_state(app):
    """同一账号重新登录后，积分与统计从存档恢复。"""
    c = app.test_client()
    register(c, "keeper")
    c.post("/api/games/poker/play", json={"bet": 100, "options": {}})
    stats = c.get("/api/stats").get_json()["player"]
    assert stats["games_played"] == 1

    c2 = app.test_client()
    login(c2, "keeper")
    stats2 = c2.get("/api/stats").get_json()["player"]
    assert stats2["games_played"] == 1
    assert stats2["credits"] == stats["credits"]
