"""接口层回归测试：非法参数必须返回 400，而不是 500。

v3 之前，下面这些请求全都会打出一个 Flask 500 错误页。
"""
import pytest


# ---------------------------------------------------------------------------
# 下注参数
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bet", ["abc", None, [], {}])
def test_非法下注金额返回400(client, bet):
    r = client.post("/api/games/baccarat/play", json={"bet": bet, "options": {"pick": "player"}})
    assert r.status_code == 400
    assert r.get_json()["ok"] is False


def test_下注超过余额返回400(client):
    r = client.post("/api/games/baccarat/play",
                    json={"bet": 999999, "options": {"pick": "player"}})
    assert r.status_code == 400
    assert "余额不足" in r.get_json()["error"]


def test_下注失败不扣积分(client):
    before = client.get("/api/stats").get_json()["player"]["credits"]
    client.post("/api/games/baccarat/play", json={"bet": "abc", "options": {"pick": "player"}})
    after = client.get("/api/stats").get_json()["player"]["credits"]
    assert after == before


def test_未知游戏返回404(client):
    r = client.post("/api/games/不存在的游戏/play", json={"bet": 100})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# 研究模块参数
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "/api/research/simulate?game=roulette&n=abc",
    "/api/research/simulate?game=roulette&n=0",
    "/api/research/simulate?game=roulette&n=99999999",
    "/api/research/streaks?game=roulette&n=abc",
    "/api/research/bj_strategy?n=abc",
    "/api/research/bj_strategy?n=99999999",
    "/api/research/gamblers_ruin?wealth=abc",
    "/api/research/gamblers_ruin?p=5",
])
def test_研究模块非法参数返回400(client, url):
    r = client.get(url)
    assert r.status_code == 400, f"{url} 返回了 {r.status_code}"
    assert r.get_json()["ok"] is False


def test_研究模块正常参数可用(client):
    r = client.get("/api/research/simulate?game=roulette&kind=color&value=red&n=200&bet=10")
    assert r.status_code == 200
    assert r.get_json()["ok"] is True


def test_未知研究主题返回404(client):
    assert client.get("/api/research/不存在").status_code == 404


# ---------------------------------------------------------------------------
# 借贷接口参数
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("payload", [
    {"amount": "abc"},
    {"amount": 1000, "days": "abc"},
    {"amount": 1000, "annual_rate": "abc"},
])
def test_借款非法参数返回400(client, payload):
    r = client.post("/api/loan/apply", json=payload)
    assert r.status_code == 400
    assert r.get_json()["status"] == "error"


def test_还款非法参数返回400(client):
    r = client.post("/api/loan/repay", json={"amount": "abc"})
    assert r.status_code == 400


def test_借贷完整流程(client):
    apply_r = client.post("/api/loan/apply", json={"amount": 3000, "days": 7}).get_json()
    assert apply_r["status"] == "success"

    status = client.get("/api/loan/status").get_json()
    assert status["has_loan"] is True
    assert status["credits"] == 13000
    assert status["equity"] == 10000           # 权益 = 积分 − 欠款

    repay_r = client.post("/api/loan/repay", json={}).get_json()
    assert repay_r["status"] == "success"
    assert repay_r["total_outstanding"] == 0


# ---------------------------------------------------------------------------
# 破产保护
# ---------------------------------------------------------------------------
def test_破产后禁止下注(client):
    import casino.store as store

    client.post("/api/loan/apply", json={"amount": 5000, "days": 7})
    store.get_player().credits = 100           # 输到资不抵债
    r = client.post("/api/games/baccarat/play",
                    json={"bet": 10, "options": {"pick": "player"}})
    assert r.status_code == 400
    assert "破产" in r.get_json()["error"]
