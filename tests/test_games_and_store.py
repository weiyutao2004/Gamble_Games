"""游戏规则与存档健壮性测试。"""
import json

import pytest

import casino.store as store
from casino.cards import Card, blackjack_value
from casino.games import build_games
from casino.games.base import GameError


@pytest.fixture
def games():
    return build_games(seed=2024)


# ---------------------------------------------------------------------------
# 下注校验
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bet", [0, -100, 5, True, 1.5])
def test_非法下注被拒(games, bet):
    with pytest.raises(GameError):
        games["baccarat"]._check_bet(bet)


# ---------------------------------------------------------------------------
# 资金守恒：返还金额不可能是负数，总投入必须等于下注额
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("gid,options", [
    ("baccarat", {"pick": "player"}),
    ("sicbo", {"kind": "big"}),
    ("roulette", {"kind": "color", "value": "red"}),
    ("poker", {}),
    ("slots", {}),
])
def test_一次性游戏结算自洽(games, gid, options):
    for _ in range(50):
        result = games[gid].play(100, options)
        assert result.amount >= 0
        assert result.total_bet == 100
        assert result.won == (result.amount > result.total_bet)


# ---------------------------------------------------------------------------
# BUG：玩家已爆牌，庄家仍然继续补牌
# ---------------------------------------------------------------------------
def test_玩家爆牌后庄家不再补牌(games):
    bj = games["blackjack"]
    bj.begin(100, {})
    # 手动把玩家做成爆牌，庄家做成必须补牌的低点数
    bj.session["player_hand"] = [Card("K", "♠"), Card("Q", "♥"), Card("5", "♦")]
    bj.session["dealer_hand"] = [Card("3", "♣"), Card("4", "♦")]
    assert blackjack_value(bj.session["player_hand"]) > 21

    result = bj._settle("爆牌！")
    # 庄家手牌张数不变，说明没有多此一举地补牌
    assert len(result["dealer"]["cards"]) == 2
    assert result["amount"] == 0
    assert result["won"] is False


def test_黑杰克一局完整流程(games):
    bj = games["blackjack"]
    state = bj.begin(100, {})
    if not state.get("settled"):                # 非天然 BJ 才需要动作
        state = bj.action("stand", {})
    assert state["settled"] is True
    assert bj.session is None                   # 结算后必须清空对局


def test_对局中不能重复发牌(games):
    bj = games["blackjack"]
    bj.begin(100, {})
    if bj.session is not None:
        with pytest.raises(GameError):
            bj.begin(100, {})


# ---------------------------------------------------------------------------
# 存档健壮性：老版本 / 损坏的存档不能让程序崩溃
# ---------------------------------------------------------------------------
def test_缺字段的存档能正常加载():
    # 老版本存档只有 credits，没有任何统计字段
    store.DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    store.DATA_FILE.write_text(json.dumps({"credits": 8888}), encoding="utf-8")
    store._player = None

    p = store.get_player()
    assert p.credits == 8888
    # 关键：补齐字段后继续记账不能 KeyError
    p.record_result("baccarat", 100, 200)
    assert p.stats["games_played"] == 1


def test_损坏的存档回落到初始状态():
    store.DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    store.DATA_FILE.write_text("{ 这不是合法 JSON", encoding="utf-8")
    store._player = None

    p = store.get_player()
    assert p.credits == 10000


def test_存档写入是原子的(player):
    player.credits = 4321
    player.save()
    data = json.loads(store.DATA_FILE.read_text(encoding="utf-8"))
    assert data["credits"] == 4321
    assert "loans" in data
    # 临时文件不应残留
    leftovers = list(store.DATA_FILE.parent.glob("*.tmp"))
    assert leftovers == []


def test_统计派生字段正确(player):
    player.record_result("roulette", 100, 0)
    player.record_result("roulette", 100, 200)
    d = player.to_dict()
    assert d["games_played"] == 2
    assert d["games_won"] == 1
    assert d["win_rate"] == 0.5
    assert d["net"] == 0
    assert d["by_game"]["roulette"]["games_played"] == 2


def test_并发存档不报错(player):
    """Windows 上 os.replace 遇到被占用的目标文件会抛 PermissionError。

    Flask 开发服务器默认多线程，所以这条不是"生产才需要"的防御。
    """
    import threading

    failures = []

    def hammer():
        for _ in range(40):
            try:
                player.save()
            except Exception as exc:            # noqa: BLE001 - 就是要抓全部
                failures.append(type(exc).__name__)

    threads = [threading.Thread(target=hammer) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert failures == [], f"并发存档失败 {len(failures)} 次：{set(failures)}"
    assert list(store.DATA_FILE.parent.glob("*.tmp")) == []
