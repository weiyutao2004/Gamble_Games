"""多人牌桌真 HTTP 冒烟（waitress + 真实时钟）。

用法：python tests/http_smoke_tables.py [port]     （默认 5099）

与 pytest 的分工：pytest（tests/test_tables.py）冻结 tables.now() 手动 tick，
不等待真实时间；本脚本让后台推进线程按真实时间走，验证
「下注窗口 -> 开牌 -> 结算 -> 下一轮」在真实 HTTP + 多线程环境下闭环。

步骤：
 1. waitress 起在 127.0.0.1:<port>（8 线程）
 2. 注册 alice / bob（各自 CookieJar，互不串会话）
 3. /api/tables 大厅应只列出可同桌的游戏
 4. 两人分别押 庄 100 / 闲 200
 5. 等开牌（≤25s）：两人拿到同一份 steps、round_no 一致、封盘后下注被拒
 6. 等结算（≤12s）：共享同一牌面、各自结算入账、统计口径与单人一致
 7. 回到下一轮下注窗口：改注 / 撤注 / 离桌接口可用
"""
import http.cookiejar
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Windows 控制台默认 cp1252/cp936：强制 UTF-8 输出，避免 ✔/中文打印报 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from app import create_app           # noqa: E402
from waitress import serve           # noqa: E402

PASS, FAIL = [], []


def check(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print(("  ✔ " if cond else "  ✘ ") + label + (f"  [{detail}]" if detail and not cond else ""))
    return cond


class Client:
    """带独立 CookieJar 的极简 HTTP 客户端（标准库，无第三方依赖）。"""

    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data,
                                     method="POST" if data is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")

    def get(self, path):
        return self.request(path)

    def post(self, path, payload=None):
        return self.request(path, payload or {})

    def delete(self, path):
        return self.request_method(path, "DELETE")

    def request_method(self, path, method):
        req = urllib.request.Request(self.base + path, method=method)
        try:
            with self.opener.open(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")


def wait_phase(cli, tid, phase, timeout):
    """轮询直到牌桌进入指定阶段（超时抛错，输出最后一次状态便于排查）。"""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        _status, st = cli.get(f"/api/tables/{tid}")
        last = st
        if st.get("table", {}).get("phase") == phase:
            return st
        time.sleep(0.4)
    raise AssertionError(f"等待阶段 {phase} 超时，最后状态：{json.dumps(last, ensure_ascii=False)[:400]}")


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5099
    base = f"http://127.0.0.1:{port}"
    app = create_app()
    threading.Thread(target=serve, args=(app,),
                     kwargs={"host": "127.0.0.1", "port": port, "threads": 8}, daemon=True).start()

    alice, bob = Client(base), Client(base)
    deadline = time.time() + 15
    while True:
        try:
            if alice.get("/api/games")[0] == 200:      # 公共接口就绪（/api/tables 需登录）
                break
        except Exception:
            pass
        if time.time() > deadline:
            raise SystemExit("服务未就绪")
        time.sleep(0.2)

    print(f"== 多人牌桌真 HTTP 冒烟 @ {base} ==")

    # 1) 注册
    for name, cli in (("alice", alice), ("bob", bob)):
        status, body = cli.post("/api/auth/register", {"username": name, "password": "pass1234"})
        check(f"注册 {name}", status == 200 and body.get("ok") is True, str(body))

    # 2) 大厅
    status, lobby = alice.get("/api/tables")
    tids = [t["tid"] for t in lobby.get("tables", [])]
    expected = ["baccarat", "baccarat-ez", "baccarat-no-commission", "roulette", "sicbo"]
    check("大厅列出三种规则的百家乐及轮盘、骰宝", status == 200 and tids == expected, str(tids))

    # 3) 下注（不同方向，结算时共享同一牌面）
    status, r1 = alice.post("/api/tables/baccarat/bet", {"pick": "banker", "bet": 100})
    check("alice 押庄 100", status == 200 and r1["table"]["my_bet"]["bet"] == 100, str(r1)[:220])
    check("下注即扣款", r1["player"]["credits"] == 9900, str(r1.get("player", {}).get("credits")))
    status, r2 = bob.post("/api/tables/baccarat/bet", {"pick": "player", "bet": 200})
    check("bob 押闲 200", status == 200 and r2["table"]["my_bet"]["bet"] == 200, str(r2)[:220])
    check("两人同桌互见", r2["table"]["total_bet"] == 300 and len(r2["table"]["seats"]) == 2,
          str(r2["table"]["seats"]))

    # 4) 开牌
    st_a = wait_phase(alice, "baccarat", "dealing", 25)
    _status, st_b = bob.get("/api/tables/baccarat")
    check("下注窗口结束自动开牌", st_a["table"]["phase"] == "dealing")
    check("两人拿到同一份开牌步骤", st_a["steps"] == st_b["steps"] and st_a["table"]["round_no"] == 1)
    status, err = alice.post("/api/tables/baccarat/bet", {"pick": "tie", "bet": 50})
    check("封盘后下注被拒", status == 400 and "封盘" in err.get("error", ""), str(err))

    # 5) 结算
    st = wait_phase(alice, "baccarat", "payout", 12)
    board = st["table"]["board"]
    results = {r["username"]: r for r in st["results"]}
    check("结算阶段共享同一牌面", board["winner"] in ("banker", "player", "tie"), str(board))
    check("两人结果都在结算名单里", set(results) == {"alice", "bob"}, str(list(results)))
    check("押庄者胜负与牌面一致", results["alice"]["won"] == (board["winner"] == "banker"))
    check("押闲者胜负与牌面一致", results["bob"]["won"] == (board["winner"] == "player"))
    if board["winner"] == "banker":
        check("庄赢按 0.95:1 抽水派彩", results["alice"]["amount"] == 195, str(results["alice"]["amount"]))
    _status, stats = alice.get("/api/stats")
    check("alice 积分 = 扣注 + 返还", stats["player"]["credits"] == 9900 + results["alice"]["amount"],
          str(stats["player"]["credits"]))
    check("alice 记一笔对局（投入 100）",
          stats["player"]["by_game"]["baccarat"]["total_wagered"] == 100
          and stats["player"]["games_played"] == 1)
    check("历史记录第 1 局", st["table"]["history"][0]["round_no"] == 1)

    # 6) 下一轮：改注 / 撤注 / 离桌
    wait_phase(alice, "baccarat", "betting", 10)
    status, body = alice.post("/api/tables/baccarat/bet", {"pick": "player", "bet": 300})
    check("新一轮可改注（换方向并加注）", status == 200 and body["table"]["my_bet"]["bet"] == 300, str(body)[:220])
    status, body = alice.post("/api/tables/baccarat/withdraw")
    check("撤注退款", status == 200 and body["refund"] == 300, str(body)[:220])
    status, body = alice.post("/api/tables/baccarat/leave")
    check("离桌", status == 200 and body.get("ok") is True, str(body))

    # 7) 清理：用引导管理员删除冒烟账号，保持 data/ 目录干净
    from app import admin_credentials
    admin = Client(base)
    username, password = admin_credentials()
    status, body = admin.post("/api/auth/login", {"username": username, "password": password})
    if status == 200 and body.get("ok"):
        for name in ("alice", "bob"):
            status, body = admin.delete(f"/api/admin/users/{name}")
            check(f"清理冒烟账号 {name}", status in (200, 404), str(body))
    else:
        print(f"  (跳过清理：管理员登录失败 {status})")

    print(f"\n== 结果：{len(PASS)} 通过 / {len(FAIL)} 失败 ==")
    if FAIL:
        for label in FAIL:
            print("  ✘ " + label)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
