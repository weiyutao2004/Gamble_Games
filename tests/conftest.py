"""pytest 公共夹具。

关键点：每个测试都用**临时存档文件**和**干净的全局单例**，
绝不碰仓库里真实的 data/player_state.json。
"""
import itertools

import pytest

import casino.lending as lending
import casino.store as store


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """把存档重定向到临时目录，并重置玩家 / 借贷 / 编号三个全局状态。

    store.py 用的是 `from .config import DATA_FILE`（模块级绑定），
    所以必须打 casino.store.DATA_FILE，改 config 是没用的。
    """
    monkeypatch.setattr(store, "DATA_FILE", tmp_path / "player_state.json")
    monkeypatch.setattr(store, "_player", None)
    monkeypatch.setattr(lending, "_loan_seq", itertools.count(1))
    lending.credit_manager.loans = {}
    yield
    lending.credit_manager.loans = {}


@pytest.fixture
def player():
    return store.get_player()


@pytest.fixture
def client():
    """Flask 测试客户端（固定随机种子，保证结果可复现）。"""
    from app import create_app

    app = create_app(rng_seed=12345)
    app.config["TESTING"] = True
    return app.test_client()


def simulate_restart():
    """模拟重启服务器：丢掉内存状态，强制从磁盘重新加载。"""
    store._player = None
    lending.credit_manager.loans = {}
    return store.get_player()
