"""多玩家隔离测试：并行对局互不串局、积分独立、排行榜正确。

最关键的回归保障：旧版所有玩家共用游戏实例（self.session 全局唯一），
两人同时玩黑杰克会互相接管对方的对局。本文件锁定该行为已被修复。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conftest import INITIAL


def _play_raw(client, gid, bet, options=None):
    resp = client.post(f"/api/games/{gid}/play", json={"bet": bet, "options": options or {}})
    return resp.get_json()


def _bj_round(client, bet=100, guard=15):
    """完整打一手黑杰克（要牌到 >=17 停牌），返回最终 data dict。"""
    data = _play_raw(client, "blackjack", bet)["data"]
    for _ in range(guard):
        if data.get("settled"):
            break
        act = "stand" if data["player"]["total"] >= 17 else "hit"
        data = client.post("/api/games/blackjack/action", json={"action": act}).get_json()["data"]
    assert data["settled"] is True
    return data


# ---------------------------------------------------------------------------
# 黑杰克：两玩家同时进行，对局状态互不干扰
# ---------------------------------------------------------------------------
def test_blackjack_sessions_isolated(two_clients):
    alice, bob = two_clients

    state_a = _play_raw(alice, "blackjack", 100)["data"]
    state_b = _play_raw(bob, "blackjack", 200)["data"]

    # 若某方天然黑杰克直接结算，则该方重开一局，确保双方都有未结算对局
    if state_a.get("settled"):
        state_a = alice.post("/api/games/blackjack/play", json={"bet": 100, "options": {}}).get_json()["data"]
    if state_b.get("settled"):
        state_b = bob.post("/api/games/blackjack/play", json={"bet": 200, "options": {}}).get_json()["data"]

    assert state_a.get("settled") is False
    assert state_b.get("settled") is False

    # 双方下注额不同：state 接口必须各自返回自己的对局
    ra = alice.get("/api/games/blackjack/state").get_json()
    rb = bob.get("/api/games/blackjack/state").get_json()
    assert ra["active"] is True and ra["data"]["total_bet"] == 100
    assert rb["active"] is True and rb["data"]["total_bet"] == 200

    # alice 要牌：只影响 alice 的手牌，bob 的对局保持原状
    before_b_hand = rb["data"]["player"]["cards"]
    hit_a = alice.post("/api/games/blackjack/action", json={"action": "hit"}).get_json()
    assert hit_a["ok"] is True
    rb2 = bob.get("/api/games/blackjack/state").get_json()
    assert rb2["data"]["player"]["cards"] == before_b_hand     # bob 手牌未被触碰
    assert rb2["data"]["total_bet"] == 200

    # alice 打完结算后，bob 仍处于进行中
    data_a = hit_a["data"]
    for _ in range(15):
        if data_a.get("settled"):
            break
        act = "stand" if data_a["player"]["total"] >= 17 else "hit"
        data_a = alice.post("/api/games/blackjack/action", json={"action": act}).get_json()["data"]
    assert data_a["settled"] is True
    assert bob.get("/api/games/blackjack/state").get_json()["active"] is True

    # alice 结算后能立即再开新局（会话已清空，不影响 bob 的会话）
    ok_new = alice.post("/api/games/blackjack/play", json={"bet": 50, "options": {}}).get_json()
    assert ok_new["ok"] is True
    assert bob.get("/api/games/blackjack/state").get_json()["active"] is True


def test_videopoker_sessions_isolated(two_clients):
    alice, bob = two_clients
    ra = _play_raw(alice, "videopoker", 100)
    rb = _play_raw(bob, "videopoker", 300)
    assert ra["ok"] is True and rb["ok"] is True
    assert ra["data"]["can_draw"] is True and rb["data"]["can_draw"] is True

    # alice 换牌（保留 0,1）后立即结算；bob 的对局不受影响
    res_a = alice.post("/api/games/videopoker/action", json={"action": "draw", "options": {"holds": [0, 1]}}).get_json()
    assert res_a["data"]["settled"] is True
    state_b = bob.get("/api/games/videopoker/state").get_json()
    assert state_b["active"] is True
    assert state_b["data"]["total_bet"] == 300

    # bob 换牌走自己的会话
    res_b = bob.post("/api/games/videopoker/action", json={"action": "draw", "options": {"holds": [2]}}).get_json()
    assert res_b["ok"] is True and res_b["data"]["settled"] is True


# ---------------------------------------------------------------------------
# 积分/借贷/重置：按账号隔离
# ---------------------------------------------------------------------------
def test_credits_independent(two_clients, admin_client):
    alice, bob = two_clients
    data = _play_raw(alice, "poker", 100)
    # poker 是一次性游戏，可能立刻结算（赢/平局会返还本金甚至派彩），
    # 因此这里用"守恒式"断言而非固定数值，避免随机结果造成 flaky：
    #     结算后余额 = 初始积分 - 本局下注 + 本局返还
    assert data["data"]["total_bet"] == 100
    credits_a = data["player"]["credits"]
    assert credits_a == INITIAL - 100 + data["data"]["amount"]

    # bob 完全没玩
    stats_b = bob.get("/api/stats").get_json()["player"]
    assert stats_b["credits"] == INITIAL and stats_b["games_played"] == 0

    # alice 被管理员重置：只影响 alice，不影响 bob
    # （重置已收归管理员专属；普通玩家不能自助重置，防止"洗白搬分"）
    assert admin_client.post("/api/admin/users/alice/reset").status_code == 200
    assert alice.get("/api/stats").get_json()["player"]["credits"] == INITIAL
    assert bob.get("/api/stats").get_json()["player"]["credits"] == INITIAL


def test_loans_independent(two_clients):
    alice, bob = two_clients
    r = alice.post("/api/loan/apply", json={"amount": 500, "days": 7}).get_json()
    assert r["status"] == "success"
    assert alice.get("/api/stats").get_json()["player"]["credits"] == INITIAL + 500

    # bob 没有借款，额度不受 alice 影响
    ls_b = bob.get("/api/loan/status").get_json()
    assert ls_b["has_loan"] is False and ls_b["total_outstanding"] == 0
    assert abs(ls_b["available_quota"] - INITIAL * 0.5) < 1e-9

    # alice 全额还款，各自余额正确
    r2 = alice.post("/api/loan/repay", json={}).get_json()
    assert r2["status"] == "success"
    assert bob.get("/api/loan/status").get_json()["has_loan"] is False


def test_leaderboard_sorted_and_complete(two_clients):
    alice, bob = two_clients
    # alice 玩一局，bob 未玩
    _play_raw(alice, "poker", 100)

    rows = alice.get("/api/leaderboard").get_json()["leaderboard"]
    names = [r["username"] for r in rows]
    assert set(names) == {"alice", "bob"}
    assert rows == sorted(rows, key=lambda r: r["net"], reverse=True)
    assert all(r["rank"] == i + 1 for i, r in enumerate(rows))
    by_name = {r["username"]: r for r in rows}
    assert by_name["bob"]["games_played"] == 0
    assert by_name["alice"]["games_played"] == 1
