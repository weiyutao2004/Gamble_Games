"""赌场注资/归还 + 赌场账本镜像测试。

核心口径（README「赌场账本」一节）：
- 赌场账户 = 超级管理员账号，初始 0 分、**允许为负**（负数=赌场亏钱）；
- 只记「赌博与注资」的真实资金流：每局结算赌场 -玩家净收益；注资赌场 -amount、归还 +amount；
- 注册初始积分 / 管理员重置补足 / 虚拟借贷的放款还款**不记账**（系统赠币与虚拟银行）。

测试技巧：
- 单人游戏结果依赖随机数，故对镜像账本做**守恒断言**（赌场余额变化 = -玩家净收益），
  而不是断言具体输赢——无论玩家输赢，两侧必然互补；
- 牌桌用 frozen_tables（conftest）冻结时间，手动 tick 推进，跑得快且确定。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from conftest import INITIAL

from casino import house as house_mod
from casino.lending import credit_manager


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _casino_credits() -> int:
    return house_mod.casino_credits()


def _stats(client) -> dict:
    return client.get("/api/stats").get_json()["player"]


# ---------------------------------------------------------------------------
# 赌场账户基本形态
# ---------------------------------------------------------------------------
def test_house_account_bootstrapped(app, super_admin_credentials):
    """启动即有赌场账户：初始 0 分、允许透支。"""
    assert house_mod.super_admin_username() == super_admin_credentials[0]
    assert _casino_credits() == 0
    hp = house_mod.house_player()
    assert hp is not None and hp.pid == super_admin_credentials[0]
    hp.credit(-123)                       # 允许透支（credit 不校验余额）
    hp.save()
    assert _casino_credits() == -123


# ---------------------------------------------------------------------------
# 注资（superadmin → 玩家，须归还）
# ---------------------------------------------------------------------------
def test_injection_funds_flow(app, client, admin_client, super_admin_client):
    """注资 = 真实资金转移：玩家 +N、赌场 -N、落一笔未归还记录；净资产被扣减。"""
    client.post("/api/loan/apply", json={"amount": 300, "days": 7})     # 顺带验证与借款互不影响

    before = _stats(client)["credits"]
    body = super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 2000}).get_json()
    assert body["ok"] is True
    assert _stats(client)["credits"] == before + 2000
    assert _casino_credits() == -2000                                   # 赌场出资

    status = client.get("/api/loan/status").get_json()
    assert status["injection_outstanding"] == 2000
    assert status["has_loan"] is True                                   # 借款仍在，未受影响

    # 排行榜：有未归还注资 → 后置；净资产 = 积分 − 欠款 − 注资
    board = client.get("/api/leaderboard").get_json()["leaderboard"]
    me = [r for r in board if r["username"] == "alice"][0]
    assert me["injection_outstanding"] == 2000 and me["has_injection"] is True
    # 净资产 = 积分 − 借款欠款 − 未归还注资（300 借款已含在 before 里）
    assert me["equity"] == before + 2000 - 300 - 2000

    # 管理面板：注资列可见
    row = [r for r in admin_client.get("/api/admin/users").get_json()["users"]
           if r["username"] == "alice"][0]
    assert row["injection_outstanding"] == 2000


def test_injection_multiple_partial_then_full(app, client, super_admin_client):
    """多次注资 + 部分归还 + 全额归还：FIFO 冲销、还清即清档、赌场余额对称回升。"""
    super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 1000})
    super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 500})
    assert _stats(client)["credits"] == INITIAL + 1500
    assert _casino_credits() == -1500

    # 部分归还 700：先冲最早一笔（1000 → 300），第二笔原封不动
    # （玩家自助接口直接返回 lending 结果：status/message，业务错也是 200）
    body = client.post("/api/loan/repay-injection", json={"amount": 700}).get_json()
    assert body["status"] == "success" and body["paid_total"] == 700
    assert body["paid_detail"] == [{"injection_id": 1, "paid": 700.0}]
    assert credit_manager.outstanding_injection("alice") == 800
    assert _stats(client)["credits"] == INITIAL + 800
    assert _casino_credits() == -800

    # 全额归还（amount 缺省 = 剩余全部）：两笔一起清，还清即从档里删掉
    body = client.post("/api/loan/repay-injection", json={}).get_json()
    assert body["status"] == "success" and body["paid_total"] == 800
    assert [d["injection_id"] for d in body["paid_detail"]] == [1, 2]
    assert body["injection_outstanding"] == 0
    assert credit_manager.outstanding_injection("alice") == 0
    assert _stats(client)["credits"] == INITIAL
    assert _casino_credits() == 0                                       # 赌场账户回正
    assert body["remaining_injections"] == 0


def test_repay_injection_errors(app, client, super_admin_client):
    """超还 / 余额不足 / 无注资可还 的报错路径（资金不动）。"""
    from conftest import register

    super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 500})
    body = client.post("/api/loan/repay-injection", json={"amount": 600}).get_json()
    assert body["status"] == "error" and "超过未归还注资" in body["message"]

    # carol：把积分扣到低于未归还注资(12000)，再全额归还 -> 余额不足，分文未动
    # （不走随机对局：直注轮盘 35:1 方差太大，200 甩无法保证跌破，会 flaky。
    #   这里与 test_house_account_bootstrapped 一样直接操作 store，确定性可控。）
    from casino.store import players as players_store

    c = app.test_client()
    register(c, "carol")
    super_admin_client.post("/api/admin/users/carol/inject", json={"amount": 12000})
    assert _stats(c)["credits"] == INITIAL + 12000
    carol = players_store.get("carol")
    carol.deduct(11_000)
    carol.save()
    assert _stats(c)["credits"] == INITIAL + 1_000

    body = c.post("/api/loan/repay-injection", json={}).get_json()
    assert body["status"] == "error" and "积分不足" in body["message"]
    assert credit_manager.outstanding_injection("carol") == 12000

    # 还清 alice 后再还：没有待归还的注资
    assert client.post("/api/loan/repay-injection", json={}).get_json()["status"] == "success"
    body = client.post("/api/loan/repay-injection", json={}).get_json()
    assert body["status"] == "error" and "没有待归还的注资" in body["message"]
    assert _stats(client)["credits"] == INITIAL

    # carol 仍未归还（未玩对局，net=0）：账本 = −注资 −玩家净收益（守恒口径）
    d = _stats(c)
    assert _casino_credits() == -12_000 - d["net"]


# ---------------------------------------------------------------------------
# 赌场账本镜像（守恒断言：赌场余额变化 = -玩家净收益）
# ---------------------------------------------------------------------------
def _start_pending_blackjack(client, bet=100, tries=8):
    """开一局"未结算"的黑杰克（天然黑杰克则重开），返回 state dict。"""
    for _ in range(tries):
        state = client.post("/api/games/blackjack/play",
                            json={"bet": bet, "options": {}}).get_json()["data"]
        if not state.get("settled"):
            return state
    raise AssertionError("连续多次都是天然黑杰克，无法构造未结算对局")


def test_house_mirrors_solo_games(client):
    """一次性游戏（poker/slots…）结算即镜像入账，与玩家净收益互补。"""
    before_player = _stats(client)["credits"]
    before_house = _casino_credits()

    r1 = client.post("/api/games/poker/play", json={"bet": 100, "options": {}}).get_json()["data"]
    net1 = r1["amount"] - 100
    assert _casino_credits() == before_house - net1

    r2 = client.post("/api/games/slots/play", json={"bet": 50, "options": {}}).get_json()["data"]
    net2 = r2["amount"] - 50
    assert _casino_credits() == before_house - (net1 + net2)

    assert _stats(client)["credits"] == before_player + net1 + net2


def test_house_mirrors_blackjack_multistep(client):
    """多步黑杰克：begin 扣注、action 结算时按总注镜像一次（不重复记账）。"""
    before_player = _stats(client)["credits"]
    before_house = _casino_credits()

    state = _start_pending_blackjack(client)          # bet=100，未天然结算
    total = state["total_bet"]
    resp = client.post("/api/games/blackjack/action", json={"action": "stand"})
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    net = data["amount"] - total
    assert _casino_credits() == before_house - net
    assert _stats(client)["credits"] == before_player - total + data["amount"]


def test_house_mirrors_table_settlement(client, frozen_tables):
    """多人牌桌派彩同样镜像；未下注的空轮不产生任何记账。"""
    from casino import config
    from casino.tables import manager

    before_player = _stats(client)["credits"]
    before_house = _casino_credits()

    resp = client.post("/api/tables/baccarat/bet", json={"pick": "banker", "bet": 200})
    assert resp.status_code == 200
    assert _casino_credits() == before_house                  # 下注本身不记赌场账（注只是转移）

    frozen_tables["t"] += config.TABLE_BETTING_SECONDS        # 开牌
    manager.tick()
    frozen_tables["t"] += config.TABLE_DEALING_SECONDS        # 结算
    manager.tick()

    result = [r for r in manager.state("baccarat")["results"] if r["username"] == "alice"][0]
    net = result["amount"] - 200
    assert _casino_credits() == before_house - net
    assert _stats(client)["credits"] == before_player - 200 + result["amount"]

    # 空轮：无人下注不开牌，赌场账本纹丝不动
    anchor = _casino_credits()
    frozen_tables["t"] += config.TABLE_BETTING_SECONDS
    manager.tick()
    frozen_tables["t"] += config.TABLE_DEALING_SECONDS
    manager.tick()
    assert _casino_credits() == anchor


def test_house_ignores_registration_and_reset(app, client, admin_client):
    """注册赠币与管理员重置补足不进赌场账本（口径 B）；重置同时清掉未归还注资记录。"""
    from conftest import register

    b = app.test_client()
    register(b, "carol")
    assert _stats(b)["credits"] == INITIAL
    assert _casino_credits() == 0                             # carol 的初始 10000 不动账本

    # alice 打一局（产生真实盈亏）再重置：补足的部分不记账
    client.post("/api/games/poker/play", json={"bet": 100, "options": {}})
    house_after_game = _casino_credits()
    assert _casino_credits() == house_after_game              # 锚点（盈亏可能恰为 0）

    assert admin_client.post("/api/admin/users/alice/reset").status_code == 200
    assert _stats(client)["credits"] == INITIAL
    assert _casino_credits() == house_after_game              # 重置补足不记账
    assert credit_manager.outstanding_injection("alice") == 0


# ---------------------------------------------------------------------------
# 赌场账户的边界
# ---------------------------------------------------------------------------
def test_house_cannot_play_or_bet(app, super_admin_client, frozen_tables):
    """庄闲分离：赌场账户不能玩单人游戏，也不能上牌桌下注。"""
    assert super_admin_client.post("/api/games/poker/play", json={"bet": 10, "options": {}}).status_code == 400
    resp = super_admin_client.post("/api/tables/baccarat/bet", json={"pick": "banker", "bet": 100})
    assert resp.status_code == 400 and "赌场开设者" in resp.get_json()["error"]
    assert _casino_credits() == 0


def test_leaderboard_excludes_house_and_ranks_injected_last(
        app, client, super_admin_client, super_admin_credentials):
    """排行榜：庄家不参与；有未归还注资的玩家排在没有注资的玩家之后。"""
    from conftest import register

    super_name = super_admin_credentials[0]
    bob = app.test_client()
    register(bob, "bob")

    super_admin_client.post("/api/admin/users/alice/inject", json={"amount": 100})
    client.post("/api/games/poker/play", json={"bet": 100, "options": {}})
    bob.post("/api/games/poker/play", json={"bet": 100, "options": {}})

    board = client.get("/api/leaderboard").get_json()["leaderboard"]
    names = [r["username"] for r in board]
    assert super_name not in names                            # 庄家不参与排名
    flags = [r["has_injection"] for r in board]
    assert flags == sorted(flags)                             # 注资组连续且整体在后（False…True）
    ai, bi = names.index("alice"), names.index("bob")
    assert ai > bi                                            # alice 有注资 → 排在 bob 之后