"""全局状态锁。

## 背景

本项目的玩家积分（store._player）、借贷记录（lending.credit_manager）、
二十一点对局（Blackjack.session）全都是**模块级单例**。
单线程下没问题，但服务器是多线程的：waitress 默认 4 个工作线程，
而且 **Flask 自带的开发服务器默认也是多线程**（app.run 的 threaded=True）。

## 诚实说明：这不是在修一个已观测到的 BUG

实测过，没能复现出账目错乱：
- 8 线程 × 40 局并发下注，收支守恒式始终成立；
- 16 线程抢扣同一笔余额、把 sys.setswitchinterval 调到 1e-6、跑 300 轮，
  也没有出现透支。

原因是 CPython 的 GIL 让这些很短的「读-改-写」实际上很难被切开。
所以下面这把锁属于**防御性加固**，不是 bug 修复。

留着它的理由是：
1. GIL 是 CPython 的实现细节，不是 Python 的语言保证；
   自由线程版本（3.13+ 的 --disable-gil）就没有这层保护。
2. 真正跨多步、GIL 挡不住的序列确实存在。最典型的是黑杰克双倍下注：
   路由层先读 `game.session["bet"]` 扣款，再调 `game.action()`，
   由后者检查「手牌是否仍为两张」。这中间隔着好几次 Python 级调用。
3. `player.save()` 会把当前状态整体序列化。没有锁时，它可能正好落在
   「积分已改、统计还没记」的中间态上，把一份自相矛盾的快照写进存档。

代价也很清楚：每个请求毫秒级，粗粒度锁的吞吐损失可以忽略，
而它比到处加细粒度锁容易验证得多。

## 故意不加锁的地方

`/api/research/*` 是纯计算，不碰任何共享状态，但可能要跑几百万局模拟。
给它加锁会让一次大模拟卡死整个服务。
（见 tests/test_serve_and_concurrency.py::test_研究接口不被状态锁阻塞）
"""
import threading
from functools import wraps

# 可重入：允许加锁的函数内部再调用另一个加锁的函数
state_lock = threading.RLock()


def with_state_lock(fn):
    """给视图函数加上全局状态锁。

    用法（必须放在路由装饰器**下面**，这样注册进 Flask 的才是包装后的函数）：

        @bp.post("/api/games/<gid>/play")
        @with_state_lock
        def api_play(gid):
            ...
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        with state_lock:
            return fn(*args, **kwargs)

    return wrapper
