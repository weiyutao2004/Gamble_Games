"""管理员功能测试：启动引导 / 权限校验 / 提权降级 / 注资权限 / 重置 / 删存档 / 删账号。

要点：
- 管理员账号由 app.create_app() 启动时自动引导（users.ensure_admin_user），无需手动跑脚本；
- 管理接口的判权是**实时查库**（users.is_admin），而不是用 session 里的 role，
  因此"刚被提权/降级"的账号无需重新登录即可立即生效——本文件锁定该行为；
- 兜底不变量：不能删除/降级自己，也不能让系统失去最后一名管理员。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conftest import INITIAL, login, register


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _rows(client):
    """管理面板的账号行列表。"""
    body = client.get("/api/admin/users").get_json()
    assert body["ok"] is True, body
    return body["users"]


def _row(client, username):
    for row in _rows(client):
        if row["username"] == username:
            return row
    raise AssertionError(f"{username} 未出现在管理列表中")


def _start_pending_blackjack(client, bet=100, tries=8):
    """开一局"未结算"的黑杰克（天然黑杰克则重开），返回 state dict。"""
    for _ in range(tries):
        state = client.post("/api/games/blackjack/play",
                            json={"bet": bet, "options": {}}).get_json()["data"]
        if not state.get("settled"):
            return state
    raise AssertionError("连续多次都是天然黑杰克，无法构造未结算对局")


# ---------------------------------------------------------------------------
# 启动引导（无需手动执行 scripts/create_admin.py）
# ---------------------------------------------------------------------------
def test_admin_bootstrapped_on_start(app, admin_credentials):
    username, password = admin_credentials
    c = app.test_client()
    info = login(c, username, password)
    assert info["role"] == "admin"
    me = c.get("/api/auth/me").get_json()
    assert me["logged_in"] is True and me["is_admin"] is True


def test_admin_bootstrap_is_idempotent(app, admin_credentials):
    """重复引导不会重复创建，也不会动已有管理员的密码（默认不重置）。"""
    from casino import config
    from app import ensure_admin

    username, password = admin_credentials
    info = ensure_admin()
    assert info["username"] == username and info["role"] == "admin"
    assert info["created"] is False and info["promoted"] is False
    if not config.ADMIN_RESET_PASSWORD_ON_START:
        assert info["password_reset"] is False
    login(app.test_client(), username, password)      # 原密码依然可用


def test_admin_bootstrap_promotes_squatter(fresh_env):
    """防"抢注 admin 用户名"：若非管理员已占用该名，启动时提权并换回配置密码。

    本用例刻意不用 app / admin_credentials fixture —— 它们会先引导出管理员，
    导致"抢注"无法复现；这里改为 create_app(bootstrap_admin=False) 起一个
    "尚未引导"的实例，手动注册同名普通玩家来模拟抢注。
    """
    from casino import users
    from app import admin_credentials, create_app, ensure_admin

    username, password = admin_credentials()
    squat = create_app(rng_seed=None, bootstrap_admin=False)
    squat.testing = True
    register(squat.test_client(), username, "squatter-pw")      # 抢注成普通玩家
    assert users.is_admin(username) is False

    info = ensure_admin()
    assert info["promoted"] is True and info["password_reset"] is True

    # 抢注者的密码失效，配置密码可用（否则抢注者白拿管理权限）
    bad = squat.test_client()
    resp = bad.post("/api/auth/login", json={"username": username, "password": "squatter-pw"})
    assert resp.status_code == 400
    login(squat.test_client(), username, password)


# ---------------------------------------------------------------------------
# 权限：401（未登录）/ 403（非管理员）
# ---------------------------------------------------------------------------
def test_admin_endpoints_require_login(app, admin_credentials):
    admin_name = admin_credentials[0]
    c = app.test_client()
    assert c.get("/api/admin/overview").status_code == 401
    assert c.get("/api/admin/users").status_code == 401
    assert c.post(f"/api/admin/users/{admin_name}/role", json={"role": "player"}).status_code == 401
    assert c.post(f"/api/admin/users/{admin_name}/inject", json={"amount": 1}).status_code == 401
    assert c.post(f"/api/admin/users/{admin_name}/reset").status_code == 401
    assert c.delete(f"/api/admin/users/{admin_name}/save").status_code == 401
    assert c.delete(f"/api/admin/users/{admin_name}").status_code == 401


def test_admin_endpoints_reject_plain_player(client):
    """普通玩家访问管理接口：403 + 明确提示（不是 401，因为已登录）。"""
    assert client.get("/api/admin/overview").status_code == 403
    assert client.get("/api/admin/users").status_code == 403
    body = client.get("/api/admin/users").get_json()
    assert body["ok"] is False and "管理员" in body["error"]


def test_admin_page_access_control(app, admin_client, client, super_admin_credentials):
    resp = admin_client.get("/admin")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "admin.js" in html and "管理面板" in html      # 页面外壳已加载

    assert client.get("/admin").status_code == 403        # 玩家不可见

    anon = app.test_client().get("/admin")
    assert anon.status_code == 302 and "/login" in anon.headers["Location"]

    # 超级管理员（role=="superadmin"）也能打开页面：页面守卫必须用 is_admin_or_above，
    # 不能用 is_admin（只认 "admin"，会让超管登录后打开 /admin 撞 403）
    boss = app.test_client()
    login(boss, *super_admin_credentials)
    assert boss.get("/admin").status_code == 200


# ---------------------------------------------------------------------------
# 提权 / 降级
# ---------------------------------------------------------------------------
def test_promote_takes_effect_immediately(client, admin_client):
    """判权实时查库：提权后同一个会话立刻拥有管理权限，无需重新登录。"""
    assert client.get("/api/admin/users").status_code == 403

    body = admin_client.post("/api/admin/users/alice/role", json={"role": "admin"}).get_json()
    assert body["ok"] is True and body["role"] == "admin"
    assert client.get("/api/admin/users").status_code == 200      # 同一个 client

    back = admin_client.post("/api/admin/users/alice/role", json={"role": "player"}).get_json()
    assert back["ok"] is True
    assert client.get("/api/admin/users").status_code == 403      # 降级同样立即生效


def test_set_role_guards(client, admin_client, admin_credentials):
    """client fixture 保证 alice 已存在（404/400 分支才有意义）。"""
    admin_name = admin_credentials[0]
    # 已经是该角色
    resp = admin_client.post(f"/api/admin/users/{admin_name}/role", json={"role": "admin"})
    assert resp.status_code == 400 and "已经是管理员" in resp.get_json()["error"]

    # 非法 role
    resp = admin_client.post("/api/admin/users/alice/role", json={"role": "root"})
    assert resp.status_code == 400

    # 不能给自己降级
    resp = admin_client.post(f"/api/admin/users/{admin_name}/role", json={"role": "player"})
    assert resp.status_code == 400 and "不能给自己降级" in resp.get_json()["error"]

    # 账号不存在
    assert admin_client.post("/api/admin/users/ghost/role", json={"role": "admin"}).status_code == 404


def test_last_admin_cannot_be_demoted_or_deleted(client, admin_client, admin_credentials, monkeypatch):
    """兜底不变量：系统至少保留一名管理员。

    正常运行时"目标为管理员且操作者也是管理员"意味着数量 >= 2，
    因此这里把 _admin_count 打桩成 1 来覆盖该防御分支。
    """
    from casino.routes import api as api_mod

    admin_name = admin_credentials[0]
    admin_client.post("/api/admin/users/alice/role", json={"role": "admin"})   # alice 成为第二名管理员
    monkeypatch.setattr(api_mod, "_admin_count", lambda: 1)

    resp = client.post(f"/api/admin/users/{admin_name}/role", json={"role": "player"})
    assert resp.status_code == 400 and "至少需要保留一名管理员" in resp.get_json()["error"]

    resp = client.delete(f"/api/admin/users/{admin_name}")
    assert resp.status_code == 400 and "至少需要保留一名管理员" in resp.get_json()["error"]


# ---------------------------------------------------------------------------
# 注资（超级管理员专属；资金流与归还细节见 test_injection.py）
# ---------------------------------------------------------------------------
def test_credit_adjust_endpoint_removed(admin_client):
    """旧「凭空调分」端点已废除：它是唯一不动赌场账户的加分路径，必须保持不存在。"""
    assert admin_client.post("/api/admin/users/alice/credits",
                             json={"mode": "set", "amount": 777}).status_code == 404
    assert admin_client.post("/api/admin/users/alice/credits",
                             json={"mode": "add", "amount": -500}).status_code == 404


def test_injection_permissions(client, admin_client, super_admin_client):
    """注资仅超级管理员可用：普通管理员 / 普通玩家一律 403。"""
    assert admin_client.post("/api/admin/users/alice/inject", json={"amount": 100}).status_code == 403
    assert client.post("/api/admin/users/alice/inject", json={"amount": 100}).status_code == 403
    assert super_admin_client.post("/api/admin/users/ghost/inject",
                                   json={"amount": 1}).status_code == 404


def test_injection_param_validation(client, super_admin_client, super_admin_credentials):
    """amount 必须为正整数；赌场账户不能给自己注资；注资后玩家/赌场余额对称变动。"""
    super_name = super_admin_credentials[0]
    assert super_admin_client.post(f"/api/admin/users/{super_name}/inject",
                                   json={"amount": 100}).status_code == 400
    assert super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 0}).status_code == 400
    assert super_admin_client.post("/api/admin/users/alice/inject", json={"amount": -5}).status_code == 400
    assert super_admin_client.post("/api/admin/users/alice/inject", json={}).status_code == 400

    before = client.get("/api/stats").get_json()["player"]["credits"]
    body = super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 1000}).get_json()
    assert body["ok"] is True and body["credits"] == before + 1000
    assert client.get("/api/stats").get_json()["player"]["credits"] == before + 1000
    assert body["casino_credits"] == -1000            # 赌场账户等额减少（允许透支）


def test_admin_target_username_case_insensitive(client, super_admin_client):
    """URL 中的用户名大小写不敏感（注册表按小写查重）。"""
    body = super_admin_client.post("/api/admin/users/ALICE/inject",
                                   json={"amount": 123}).get_json()
    assert body["ok"] is True and body["username"] == "alice"     # 规范化回注册表原始大小写


# ---------------------------------------------------------------------------
# 超级管理员（赌场账户）保护
# ---------------------------------------------------------------------------
def test_super_admin_bootstrapped(app, super_admin_credentials):
    """启动即引导赌场开设者：角色 superadmin、初始 0 积分、判权与普通管理员区分。"""
    username, password = super_admin_credentials
    c = app.test_client()
    info = login(c, username, password)
    assert info["role"] == "superadmin"
    me = c.get("/api/auth/me").get_json()
    assert me["is_admin"] is True and me["is_super_admin"] is True
    stats = c.get("/api/stats").get_json()["player"]
    assert stats["credits"] == 0
    assert stats["bankrupt"] is False


def test_super_admin_protected(admin_client, super_admin_client, super_admin_credentials):
    """赌场账户不可被降级 / 重置 / 删档 / 删号（防止赌场账本被抹）。"""
    super_name = super_admin_credentials[0]
    resp = admin_client.post(f"/api/admin/users/{super_name}/role", json={"role": "player"})
    assert resp.status_code == 400 and "不可降级" in resp.get_json()["error"]
    assert admin_client.post(f"/api/admin/users/{super_name}/reset").status_code == 400
    assert admin_client.delete(f"/api/admin/users/{super_name}/save").status_code == 400
    assert admin_client.delete(f"/api/admin/users/{super_name}").status_code == 400


def test_super_admin_password_synced_on_start(app, super_admin_credentials):
    """超管密码每次启动同步为 config 配置值（历史残留旧密码也能登录）。

    回归背景：真实环境里 boss 是早期运行创建的，存储的密码与当前配置不一致；
    旧代码把 reset_password 误传成 ADMIN_RESET_PASSWORD_ON_START（False），
    而「账号已是 superadmin」默认保留现有密码 → 配置密码永远登录不了。
    """
    from werkzeug.security import generate_password_hash

    from app import ensure_super_admin
    from casino import users as users_mod

    username, password = super_admin_credentials
    # 模拟历史数据：把超管密码改成某个"遗留密码"（与 config 配置不一致）
    with users_mod._lock:
        store = users_mod._load()
        store[username.lower()]["password_hash"] = generate_password_hash("legacy-pw")
        users_mod._save()

    info = ensure_super_admin()
    assert info["created"] is False and info["password_reset"] is True

    login(app.test_client(), username, password)      # 配置密码可登录
    bad = app.test_client().post("/api/auth/login",
                                 json={"username": username, "password": "legacy-pw"})
    assert bad.status_code == 400                     # 遗留密码已失效


def test_super_admin_cannot_play_or_borrow(super_admin_client):
    """庄闲分离：赌场账户不能参与游戏或借贷。"""
    resp = super_admin_client.post("/api/games/poker/play", json={"bet": 10, "options": {}})
    assert resp.status_code == 400 and "赌场开设者" in resp.get_json()["error"]
    resp = super_admin_client.post("/api/loan/apply", json={"amount": 10, "days": 3})
    assert resp.status_code == 400 and "赌场开设者" in resp.get_json()["error"]


def test_negative_casino_balance_not_bankrupt(client, admin_client,
                                              super_admin_client, super_admin_credentials):
    """赌场亏损（余额为负）不算破产：/api/stats、汇总卡片、管理面板、排行榜四处口径一致。"""
    from casino import house as house_mod

    house_mod.post_player_result(500)                 # 玩家净赢 500 -> 赌场账户 -500

    super_name = super_admin_credentials[0]
    # 1) 超管自己的统计：不破产
    assert super_admin_client.get("/api/stats").get_json()["player"]["bankrupt"] is False
    # 2) 汇总卡片：赌场余额为负、破产人数仍为 0
    ov = admin_client.get("/api/admin/overview").get_json()["overview"]
    assert ov["casino_credits"] == -500
    assert ov["bankrupt"] == 0
    # 3) 管理面板超管行不标破产
    rows = admin_client.get("/api/admin/users").get_json()["users"]
    row = [r for r in rows if r["username"] == super_name][0]
    assert row["bankrupt"] is False and row["credits"] == -500
    # 4) 排行榜（庄家不参与排名）无超管行
    board = client.get("/api/leaderboard").get_json()["leaderboard"]
    assert all(r["username"] != super_name for r in board)


# ---------------------------------------------------------------------------
# 重置积分 / 统计（必须连借款与进行中的对局一起清掉）
# ---------------------------------------------------------------------------
def test_reset_user_clears_save_loans_and_pending_games(client, admin_client):
    client.post("/api/loan/apply", json={"amount": 500, "days": 7})
    assert client.get("/api/loan/status").get_json()["has_loan"] is True
    _start_pending_blackjack(client)
    assert client.get("/api/games/blackjack/state").get_json()["active"] is True

    body = admin_client.post("/api/admin/users/alice/reset").get_json()
    assert body["ok"] is True and body["credits"] == INITIAL

    stats = client.get("/api/stats").get_json()["player"]
    assert stats["credits"] == INITIAL and stats["games_played"] == 0
    assert client.get("/api/loan/status").get_json()["has_loan"] is False
    # 进行中的对局被丢弃：否则旧押注结算会把派彩加进"已重置"的余额（凭空得分）
    assert client.get("/api/games/blackjack/state").get_json()["active"] is False

    assert admin_client.post("/api/admin/users/ghost/reset").status_code == 404


def test_admin_reset_clears_loans_of_target_only(app, client, admin_client, admin_credentials):
    """重置 alice 不影响 bob 的借款与积分。"""
    b = app.test_client()
    register(b, "bob")
    login(b, "bob")
    b.post("/api/loan/apply", json={"amount": 300, "days": 5})
    client.post("/api/loan/apply", json={"amount": 500, "days": 7})

    admin_client.post("/api/admin/users/alice/reset")
    assert b.get("/api/loan/status").get_json()["has_loan"] is True
    assert b.get("/api/stats").get_json()["player"]["credits"] == INITIAL + 300


# ---------------------------------------------------------------------------
# 删除存档 / 删除账号
# ---------------------------------------------------------------------------
def test_delete_save_keeps_account(app, client, admin_client):
    client.post("/api/games/poker/play", json={"bet": 100, "options": {}})
    assert _row(admin_client, "alice")["has_save"] is True

    body = admin_client.delete("/api/admin/users/alice/save").get_json()
    assert body["ok"] is True and body["removed"] is True
    assert _row(admin_client, "alice")["has_save"] is False

    # 账号仍可登录；再次取存档时按初始积分重新发放
    c2 = app.test_client()
    login(c2, "alice")
    stats = c2.get("/api/stats").get_json()["player"]
    assert stats["credits"] == INITIAL and stats["games_played"] == 0

    assert admin_client.delete("/api/admin/users/ghost/save").status_code == 404


def test_delete_user(app, admin_client, admin_credentials):
    register(app.test_client(), "doomed")

    body = admin_client.delete("/api/admin/users/doomed").get_json()
    assert body["ok"] is True
    assert all(row["username"] != "doomed" for row in body["users"])

    # 账号已消失：无法登录
    resp = app.test_client().post("/api/auth/login",
                                  json={"username": "doomed", "password": "pass1234"})
    assert resp.status_code == 400
    assert admin_client.delete("/api/admin/users/doomed").status_code == 404


def test_cannot_delete_self(admin_client, admin_credentials):
    resp = admin_client.delete(f"/api/admin/users/{admin_credentials[0]}")
    assert resp.status_code == 400
    assert "不能删除当前登录" in resp.get_json()["error"]


# ---------------------------------------------------------------------------
# 汇总卡片
# ---------------------------------------------------------------------------
def test_overview_shape_and_totals(client, admin_client, admin_credentials):
    client.post("/api/games/poker/play", json={"bet": 100, "options": {}})
    _start_pending_blackjack(client)

    body = admin_client.get("/api/admin/overview").get_json()
    assert body["ok"] is True and body["admin"] == admin_credentials[0]
    ov = body["overview"]
    assert ov["accounts"] == 3                 # 引导管理员 + 超管（赌场账户）+ alice
    assert ov["admins"] == 1
    assert ov["super_admins"] == 1
    # 镜像账本：赌场余额 = −玩家净收益（alice 只玩了一局已结算的 poker）
    alice_net = client.get("/api/stats").get_json()["player"]["net"]
    assert ov["casino_credits"] == -alice_net
    assert ov["players_with_save"] == 1        # 仅 alice 有存档（管理员/超管未注册存档）
    # 未结算的 21 点不计入对局数：汇总值应等于玩家统计里已结算的局数
    played = client.get("/api/stats").get_json()["player"]["games_played"]
    assert ov["total_games"] == played >= 1    # 至少含 poker（若发牌即天然黑杰克则 +1）
    assert ov["in_progress"] == 1              # alice 有未结算的 21 点
    assert ov["total_credits"] >= INITIAL
    assert ov["total_outstanding"] == 0
    assert ov["bankrupt"] == 0