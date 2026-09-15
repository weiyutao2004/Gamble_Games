"""生产模式入口与并发安全测试。"""
import threading

import pytest

import casino.store as store
import serve
from casino.concurrency import state_lock


# ---------------------------------------------------------------------------
# 并发安全：多线程同时下注，账目必须守恒且不报错
# ---------------------------------------------------------------------------
def test_并发下注账目守恒():
    """并发冒烟：多线程同时下注，不报错且账目守恒。

    守恒式：结束余额 == 起始余额 − 总投入 + 总返还。

    注意定位：这条**不是** @with_state_lock 的回归测试——去掉锁它照样过
    （GIL 让这些短临界区难以被切开，见 casino/concurrency.py 的说明）。
    它守的是「并发访问不会打出 500、不会把账算错」这个底线，
    历史上 os.replace 的 PermissionError 就是被这类测试逮到的。
    """
    from app import create_app

    app = create_app()
    app.config["TESTING"] = True

    start = 10_000_000                  # 本金给足，避免"余额不足"干扰结果
    store.get_player().credits = start

    n_threads, n_each, bet = 8, 40, 100
    errors = []

    def worker():
        client = app.test_client()
        for _ in range(n_each):
            r = client.post("/api/games/baccarat/play",
                            json={"bet": bet, "options": {"pick": "player"}})
            if r.status_code != 200:
                errors.append(r.get_data(as_text=True)[:120])

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == [], f"{len(errors)} 次请求失败，示例：{errors[:1]}"

    player = store.get_player()
    snapshot = player.to_dict()
    assert snapshot["games_played"] == n_threads * n_each
    expected = start - snapshot["total_wagered"] + snapshot["total_returned"]
    assert player.credits == expected, f"账目偏差 {player.credits - expected}"


def test_并发借还款账目守恒():
    from app import create_app
    from casino.lending import credit_manager

    app = create_app()
    app.config["TESTING"] = True
    store.get_player().credits = 1_000_000

    errors = []

    def worker():
        client = app.test_client()
        for _ in range(15):
            client.post("/api/loan/apply", json={"amount": 100, "days": 7})
            r = client.post("/api/loan/repay", json={"amount": 100})
            if r.status_code not in (200, 400):
                errors.append(r.status_code)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    # 借了又还，欠款不该变成负数，也不该凭空多出来
    assert credit_manager.outstanding_total("player") >= 0


def test_改状态的路由都挂了锁():
    """把「哪些接口该加锁」固化下来，防止以后新增接口时漏掉。

    这条才是 @with_state_lock 的真正回归测试。
    """
    from casino.routes import api

    for name in ("api_play", "api_action", "api_reset", "api_reset_all",
                 "api_stats", "api_loan_apply", "api_loan_repay",
                 "api_loan_status", "api_loan_default", "api_game_state"):
        fn = getattr(api, name)
        assert hasattr(fn, "__wrapped__"), f"{name} 没有加 @with_state_lock"


def test_研究接口不被状态锁阻塞(client):
    """研究接口是纯计算，可能跑几百万局。

    如果给它也加上状态锁，一次大模拟会把整个服务卡住。
    """
    holding = threading.Event()
    release = threading.Event()

    def holder():
        with state_lock:
            holding.set()
            release.wait(timeout=10)

    t = threading.Thread(target=holder)
    t.start()
    try:
        assert holding.wait(timeout=5), "持锁线程没起来"
        # 锁正被别的线程占着，研究接口仍应立刻返回
        r = client.get("/api/research/house_edge")
        assert r.status_code == 200
    finally:
        release.set()
        t.join(timeout=5)


# ---------------------------------------------------------------------------
# serve.py：参数解析与启动横幅
# ---------------------------------------------------------------------------
def test_默认只监听本机():
    args = serve.parse_args([])
    assert args.host == "127.0.0.1"
    assert args.port == 5000
    assert args.threads == 4


def test_命令行参数可覆盖():
    args = serve.parse_args(["--host", "0.0.0.0", "--port", "8080", "--threads", "8"])
    assert (args.host, args.port, args.threads) == ("0.0.0.0", 8080, 8)


def test_环境变量可配置(monkeypatch):
    monkeypatch.setenv("CASINO_HOST", "0.0.0.0")
    monkeypatch.setenv("CASINO_PORT", "9000")
    monkeypatch.setenv("CASINO_THREADS", "16")
    args = serve.parse_args([])
    assert (args.host, args.port, args.threads) == ("0.0.0.0", 9000, 16)


def test_命令行优先于环境变量(monkeypatch):
    monkeypatch.setenv("CASINO_PORT", "9000")
    assert serve.parse_args(["--port", "7777"]).port == 7777


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10"])
def test_对外监听时横幅带共用状态警告(host):
    banner = serve.build_banner(host, 5000, 4)
    assert "共用同一份积分" in banner


def test_仅本机监听时不刷无关警告():
    banner = serve.build_banner("127.0.0.1", 5000, 4)
    assert "共用同一份积分" not in banner
    assert "http://127.0.0.1:5000" in banner


def test_生产入口不会开启debug(monkeypatch):
    """Werkzeug 的 debug 页面能执行任意代码，绝不能跟 0.0.0.0 一起出现。"""
    captured = {}

    def fake_serve(app, **kwargs):
        captured["debug"] = app.debug
        captured["kwargs"] = kwargs

    monkeypatch.setattr("waitress.serve", fake_serve)
    rc = serve.main(["--host", "0.0.0.0", "--port", "5001"])

    assert rc == 0
    assert captured["debug"] is False
    assert captured["kwargs"]["host"] == "0.0.0.0"
    assert captured["kwargs"]["port"] == 5001


def test_密钥可用环境变量覆盖(monkeypatch):
    from app import create_app

    monkeypatch.setenv("CASINO_SECRET_KEY", "a-real-secret")
    assert create_app().secret_key == "a-real-secret"


def test_横幅在GBK控制台下不会崩(monkeypatch, capsys):
    """中文 Windows 控制台默认 GBK，横幅里的 emoji 会触发 UnicodeEncodeError。

    实测过：没有 configure_stdout 时，serve.py 在启动打印那一步就直接退出，
    服务器根本起不来。
    """
    import io
    import sys

    # 模拟一个只认 GBK 的控制台
    gbk_stdout = io.TextIOWrapper(io.BytesIO(), encoding="gbk", errors="strict")
    monkeypatch.setattr(sys, "stdout", gbk_stdout)

    banner = serve.build_banner("0.0.0.0", 5000, 4)
    with pytest.raises(UnicodeEncodeError):        # 先确认这个坑真实存在
        gbk_stdout.write(banner)
        gbk_stdout.flush()

    serve.configure_stdout()                       # 修复后不应再抛
    sys.stdout.write(banner)
    sys.stdout.flush()
