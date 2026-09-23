"""账号系统测试：注册 / 登录 / 登出 / 登录态保护。"""
import os
import sys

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
    register(c, "byebye")
    assert c.get("/api/auth/me").get_json()["logged_in"] is True
    assert c.post("/api/auth/logout").get_json()["ok"] is True
    assert c.get("/api/auth/me").get_json()["logged_in"] is False
    # 登出后受保护接口返回 401
    assert c.get("/api/stats").status_code == 401


# ---------------------------------------------------------------------------
# 未登录保护：游戏/统计/借贷/重置均需登录（研究接口保持公开）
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
    ]
    for method, url, body in protected:
        resp = getattr(c, method)(url, json=body) if body is not None else getattr(c, method)(url)
        assert resp.status_code == 401, url
        assert resp.get_json()["auth"] is False

    # 公开接口
    assert c.get("/api/games").status_code == 200
    assert c.get("/api/leaderboard").status_code == 200
    assert c.get("/api/research/kelly?p=0.5&payout=1").status_code == 200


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
