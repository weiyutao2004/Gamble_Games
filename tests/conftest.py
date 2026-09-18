"""pytest 共享 fixture：数据目录隔离 + 登录辅助。

多用户版约定：
- fresh_env 把全部数据文件（账号表/玩家存档/借贷/旧单人档）指向 tmp_path；
- client 已注册并登录默认用户 alice；
- 多玩家测试用 two_clients（两个独立 cookie jar）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

INITIAL = 10_000
DEFAULT_PASSWORD = "pass1234"


@pytest.fixture
def fresh_env(tmp_path, monkeypatch):
    """每个测试独立的临时数据目录 + 干净的模块内存态。"""
    from casino import config, store, users, lending, games

    monkeypatch.setattr(config, "DATA_FILE", tmp_path / "legacy_player_state.json")
    monkeypatch.setattr(config, "PLAYERS_DIR", tmp_path / "players")
    monkeypatch.setattr(config, "USERS_FILE", tmp_path / "users.json")
    monkeypatch.setattr(config, "LOAN_DATA_FILE", tmp_path / "loans.json")

    store.players.reset_for_testing()
    users.reset_for_testing()
    lending.credit_manager.loans = {}          # 清空内存借贷（临时目录下无存档可加载）
    games.reset_pool_for_testing()
    yield tmp_path


@pytest.fixture
def app(fresh_env):
    from app import create_app
    application = create_app(rng_seed=None)    # 随机=生产模式；资金流断言不依赖具体点数
    application.testing = True
    return application


def register(client, username, password=DEFAULT_PASSWORD):
    """注册并（自动）登录；返回响应 JSON。"""
    resp = client.post("/api/auth/register", json={"username": username, "password": password})
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    return body


def login(client, username, password=DEFAULT_PASSWORD):
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    body = resp.get_json()
    assert resp.status_code == 200, body
    assert body["ok"] is True
    return body


@pytest.fixture
def client(app):
    """已注册并登录 alice 的测试客户端。"""
    c = app.test_client()
    register(c, "alice")
    return c


@pytest.fixture
def two_clients(app):
    """两个独立会话：alice 与 bob（用于隔离测试）。"""
    a = app.test_client()
    register(a, "alice")
    b = app.test_client()
    register(b, "bob")
    return a, b


@pytest.fixture
def admin_credentials(app):
    """启动引导的管理员账号（app.admin_credentials：环境变量优先，其次 config 默认值）。

    返回 (username, password)，测试里不要硬编码 "admin"/"Admin@2024"，
    否则一旦用 CASINO_ADMIN_USER/PASS 覆盖环境就会失败。
    """
    from app import admin_credentials as read_admin_credentials
    return read_admin_credentials()


@pytest.fixture
def admin_client(app, admin_credentials):
    """已登录的引导管理员客户端（用于管理接口测试）。"""
    username, password = admin_credentials
    c = app.test_client()
    login(c, username, password)
    return c


@pytest.fixture
def frozen_tables(app, monkeypatch):
    """牌桌时间冻结：停掉后台推进线程，改为测试显式调用 tables.manager.tick() 推进。

    为什么要冻结：牌桌状态机是按真实时间自动推进的（15s 下注窗口 -> 开牌 -> 结算），
    测试里等 15 秒显然不可接受。这里把 tables.now() 换成受控时钟，并用该时钟重建牌桌
    （保证 deadline 基于冻结时间），之后测试只要 clock["t"] += X; tables.manager.tick()
    就能确定性地走完 下注 -> 开牌 -> 结算 -> 下一轮 的全过程。

    用法：
        def test_x(client, frozen_tables):
            ...下注...
            frozen_tables["t"] += 15      # 下注窗口结束
            tables.manager.tick()
    """
    from casino import tables
    clock = {"t": 1_000.0}
    monkeypatch.setattr(tables, "now", lambda: clock["t"])
    tables.manager.stop()                  # 关掉真实时钟的后台推进线程
    tables.manager.reset_for_testing()     # 用冻结时钟重建牌桌
    tables.manager.ensure_tables()
    return clock


def _play(client, gid, bet, options=None):
    """下注辅助：POST 一次性游戏/发牌，返回 (resp, json)"""
    resp = client.post(f"/api/games/{gid}/play",
                       json={"bet": bet, "options": options or {}})
    return resp, resp.get_json()
