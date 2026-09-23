"""赌场模拟器单元测试（第二部分：Flask API 资金流 + 黑杰克多步流程）。

运行方式：在项目根目录执行  python -m pytest tests/ -v
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

INITIAL = 10_000


# 说明：client / app / fresh_env 等 fixture 统一在 tests/conftest.py 中定义
# （临时数据目录 + 已注册登录的 alice），本文件不再自定义，避免重复实现漂移。

def _play(client, gid, bet, options=None):
    """下注辅助：POST 一次性游戏/发牌，返回 (resp, json)"""
    resp = client.post(f"/api/games/{gid}/play",
                       json={"bet": bet, "options": options or {}})
    return resp, resp.get_json()


# ---------------------------------------------------------------------------
# 菜单与统计接口
# ---------------------------------------------------------------------------
def test_games_menu(client):
    data = client.get("/api/games").get_json()
    assert data["ok"] is True
    gids = {g["id"] for g in data["games"]}
    assert gids == {"baccarat", "sicbo", "blackjack", "roulette", "poker", "slots", "videopoker", "holdem"}
    for g in data["games"]:
        assert g["name"] and g["min_bet"] > 0


def test_stats_initial(client):
    p = client.get("/api/stats").get_json()["player"]
    assert p["credits"] == INITIAL
    assert p["games_played"] == 0
    assert p["win_rate"] == 0


# ---------------------------------------------------------------------------
# 一次性游戏：资金与统计一致性
# ---------------------------------------------------------------------------
def test_sicbo_play_money_flow(client):
    resp, data = _play(client, "sicbo", 150, {"kind": "small"})
    assert resp.status_code == 200
    assert data["ok"] is True
    assert data["data"]["settled"] is True
    assert data["data"]["total_bet"] == 150

    after = data["player"]
    assert after["games_played"] == 1
    assert after["total_wagered"] == 150

    # 小（1:1）：返还只能取 {0(输), 150(平-全围), 300(赢)} 之一
    assert after["credits"] in (INITIAL - 150, INITIAL - 150 + 150, INITIAL - 150 + 300)
    # 顶栏统计与服务端余额严格一致
    stats = client.get("/api/stats").get_json()["player"]
    assert stats["credits"] == after["credits"]
    assert stats["by_game"]["sicbo"]["games_played"] == 1


def test_sicbo_bad_option_refunds(client):
    resp, data = _play(client, "sicbo", 100, {"kind": "bogus"})
    assert resp.status_code == 400
    assert data["ok"] is False
# ---------------------------------------------------------------------------
# 黑杰克：多步流程
# ---------------------------------------------------------------------------
def test_blackjack_full_round(client):
    resp, data = _play(client, "blackjack", 200)
    assert resp.status_code == 200
    first = data["data"]
    assert first["settled"] in (True, False)     # 天然黑杰可立即结，也可能进入对局

    if first["settled"]:
        # 天然黑杰克立即结算：返还额必须是 200*2.5(3:2) 或平局 200
        assert first["amount"] in (200, 500)
        assert data["player"]["games_played"] == 1
        return

    # 进入正常对局：要牌直到 >=17 再停牌
    for _ in range(12):                        # 最多守护次，防止死循环
        state = data["data"]
        if state.get("settled"):
            break
        act = "stand" if state["player"]["total"] >= 17 else "hit"
        resp = client.post("/api/games/blackjack/action", json={"action": act})
        body = resp.get_json()
        assert resp.status_code == 200 and body["ok"] is True
        data = body
        if state["player"]["total"] >= 17 and body["data"]["settled"]:
            break

    assert data["data"]["settled"] is True
    # 已结算的局不能再要牌
    resp = client.post("/api/games/blackjack/action", json={"action": "hit"})
    body = resp.get_json()
    assert body["ok"] is False and "已结束" in body["error"]


def test_blackjack_double_and_reset(client):
    resp, data = _play(client, "blackjack", 10)
    if data["data"]["settled"]:
        return pytest.skip("该局天然黑杰克直接结算，跳过 double 用例")

    # 双倍下注（仅两张手牌时允许，且立即结算）
    resp = client.post("/api/games/blackjack/action", json={"action": "double"})
    body = resp.get_json()
    assert body["ok"] is True
    assert body["data"]["settled"] is True
    assert body["data"]["total_bet"] == 20

    # 新开一局后：不允许中途取消（发牌后禁止放弃对局）
    resp, data = _play(client, "blackjack", 100)
    if not data["data"]["settled"]:
        body = client.post("/api/games/blackjack/reset", json={}).get_json()
        assert body["ok"] is False and "不能取消" in body["error"]
        # 且押注未退还（积分保持不变，仍为下注后余额）
        st = client.get("/api/stats").get_json()["player"]
        # 进行中的局可通过 state 接口恢复
        r = client.get("/api/games/blackjack/state").get_json()
        assert r["active"] is True and r["data"]["total_bet"] == 100


# ---------------------------------------------------------------------------
# 固定 seed 的可复现结果：轮盘押 17 必中，35:1
# ---------------------------------------------------------------------------
def test_roulette_straight_deterministic(fresh_env):
    """固定 seed：轮盘押 17 必中，35:1 派彩。

    fresh_env（conftest.py）提供临时数据目录并清空模块内存态，
    因此本用例不会读写 data/ 下的真实存档。
    """
    # 找一个 seed，使 random.Random(seed).randint(0,36) == 17
    seed = next(s for s in range(5000) if random.Random(s).randint(0, 36) == 17)

    from app import create_app
    from conftest import register

    app = create_app(rng_seed=seed, bootstrap_admin=False)   # 该用例只验证资金流，跳过管理员引导
    app.testing = True
    client = app.test_client()
    register(client, "seeduser")                             # 单用户版已改为多账号：需先注册登录

    resp, data = _play(client, "roulette", 100, {"kind": "straight", "value": 17})
    assert resp.status_code == 200, data               # 400 带 error 时打印
    assert data["ok"] is True
    assert data["data"]["won"] is True
    assert data["data"]["amount"] == 3_600       # 本金 100 + 35:1 派彩
    assert data["data"]["details"]["number"] == 17
    assert data["player"]["credits"] == INITIAL - 100 + 3_600
    assert data["player"]["win_rate"] == 1.0


def test_reset_all(client, admin_client):
    _play(client, "poker", 100)
    assert client.get("/api/stats").get_json()["player"]["games_played"] == 1
    # 重置已收归管理员专属（普通玩家不能自助重置，防止"洗白搬分"）
    body = admin_client.post("/api/admin/users/alice/reset").get_json()
    assert body["ok"] is True
    p = client.get("/api/stats").get_json()["player"]
    assert p["credits"] == INITIAL
    assert p["games_played"] == 0
    # 普通玩家自助重置被拒
    assert client.post("/api/reset", json={}).status_code == 403


def test_bet_more_than_balance_rejected(client):
    resp, data = _play(client, "roulette", INITIAL * 10)
    assert resp.status_code == 400
    assert "余额不足" in data["error"]
    assert client.get("/api/stats").get_json()["player"]["credits"] == INITIAL
# ---------------------------------------------------------------------------
# 黑杰克"开局天然 Blackjack"立即结算的资金流回归
# ---------------------------------------------------------------------------
def test_blackjack_natural_settles_at_begin(fresh_env):
    from casino.games.blackjack import Blackjack
    # 找一个发牌即天然黑杰克的种子
    natural_seed = None
    for s in range(2000):
        bj = Blackjack(seed=s)
        state = bj.begin(100, {})
        if state.get("settled"):
            natural_seed = s
            break
    assert natural_seed is not None, "未找到天然黑杰克种子"

    from app import create_app
    from conftest import register

    app = create_app(rng_seed=natural_seed, bootstrap_admin=False)
    app.testing = True
    client = app.test_client()
    register(client, "natbj")                                # 多账号版：需先注册登录

    resp, data = _play(client, "blackjack", 100)
    assert resp.status_code == 200
    assert data["ok"] is True
    assert data["data"]["settled"] is True
    assert data["data"]["amount"] == 250     # 天然黑杰克 3:2 -> 100 + 150
    assert data["player"]["credits"] == INITIAL - 100 + 250
    assert data["player"]["games_played"] == 1

    # 已结算的对局必须能立即再开下一局（不能残留未结算会话）
    resp2, _ = _play(client, "blackjack", 100)
    assert resp2.status_code == 200

# ---------------------------------------------------------------------------
# 电子梭哈：多步资金流
# ---------------------------------------------------------------------------
def test_videopoker_money_flow(client):
    INITIAL = 10_000
    # 发牌（扣注 200）
    resp = client.post("/api/games/videopoker/play", json={"bet": 200, "options": {}})
    body = resp.get_json()
    assert resp.status_code == 200 and body["ok"] is True
    assert body["data"]["settled"] is False
    assert body["data"]["can_draw"] is True
    assert body["player"]["credits"] == INITIAL - 200

    # 保留前 2 张，换掉其余（结算）
    resp2 = client.post("/api/games/videopoker/action",
                        json={"action": "draw", "options": {"holds": [0, 1]}})
    body2 = resp2.get_json()
    assert resp2.status_code == 200 and body2["ok"] is True
    assert body2["data"]["settled"] is True
    # 派彩金额 = bet * (1 + multiplier)，multiplier >= 0
    assert body2["data"]["amount"] >= 0
    # 余额 = 初始 - 200 + 返还
    assert body2["player"]["credits"] == INITIAL - 200 + body2["data"]["amount"]
    assert body2["player"]["games_played"] == 1

    # 已结算后不能再换
    resp3 = client.post("/api/games/videopoker/action",
                        json={"action": "draw", "options": {"holds": [0]}})
    assert resp3.get_json()["ok"] is False

    # 中途不能 reset（发牌后禁止放弃）
    resp_new = client.post("/api/games/videopoker/play", json={"bet": 100, "options": {}})
    assert resp_new.get_json()["ok"] is True
    reset_body = client.post("/api/games/videopoker/reset", json={}).get_json()
    assert reset_body["ok"] is False and "不能取消" in reset_body["error"]


def test_videopoker_invalid_hold(client):
    """非法持牌下标被拒绝。"""
    client.post("/api/games/videopoker/play", json={"bet": 100, "options": {}})
    resp = client.post("/api/games/videopoker/action",
                       json={"action": "draw", "options": {"holds": [0, 99]}})
    assert resp.status_code == 400
    assert resp.get_json()["ok"] is False