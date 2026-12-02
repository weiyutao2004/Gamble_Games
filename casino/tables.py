"""多人同桌（牌桌）：多名在线玩家对同一局下注。

设计要点
--------
1. 一张牌桌 = 一个 table id + 一个「公共」游戏实例（公共随机源）。
   一局只调用一次 game.run_round()，全桌共享同一副牌/同一把骰子/同一个号码，
   因此是真正的"同桌"，而不是各玩各的。
2. 服务端状态机（唯一真相来源），按固定节奏循环：
       betting(下注中·倒计时) -> dealing(封盘·各端播动画) -> payout(结算展示) -> betting
   推进由 tick() 完成；tick 只依赖可注入的 now()（测试可冻结/手动推进时间），
   生产环境由后台守护线程按 config.TABLE_TICK_SECONDS 定时调用 tick()。
3. 前端用轮询同步（GET /api/tables/<tid>，约 0.8s 一次）：
   牌桌状态"少变多读"，轮询比 WebSocket/SSE 简单、不引入依赖、不占 WSGI 线程池。
   dealing 阶段下发 steps，各客户端本地同步播放；payout 阶段下发静态牌面 + 各家结算。
   注意：steps 里已包含牌面结果（与单人模式的做法一致），因此浏览器端理论上能提前
   看到结果——本模拟器仅用于学习娱乐，不做反作弊。
4. 资金流与单人模式完全一致：下注即扣款、撤注即退款、结算时把 amount 加回；
   下注窗口内可改注（先退旧注再扣新注）。所有涉及积分的操作都在
   concurrency.state_lock 内完成（与单人路由同一把锁，避免与单人下注交错）。
5. 与单人模式并行不冲突：牌桌只用 BaseGame 的「公共局」钩子
   （table_picks / run_round / round_board / round_steps / settle_on），
   单人模式的代码路径完全不变；给新游戏开牌桌 = 实现这 5 个钩子 + table_ready=True。
"""
import threading
import time
import traceback

from . import config
from . import house as house_mod
from . import users as users_mod
from .concurrency import state_lock
from .games import get_registry
from .lending import credit_manager
from .store import players

# 阶段 -> 中文名（前端也可自行映射，这里一并下发免得两边不同步）
PHASE_NAMES = {"betting": "下注中", "dealing": "开牌中", "payout": "结算中"}


class TableError(Exception):
    """牌桌规则性错误（已封盘、注额非法、余额不足等），路由层转成 400。"""


def now() -> float:
    """当前时间戳。

    单独抽成模块级函数是为了让测试可以 monkeypatch 它（冻结/手动推进时间），
    从而确定性地驱动状态机，而不必真的 sleep 等 15 秒。
    """
    return time.time()


def _phase_seconds(phase: str) -> float:
    """当前阶段的时长（前端画倒计时进度条用）。"""
    return {
        "betting": config.TABLE_BETTING_SECONDS,
        "dealing": config.TABLE_DEALING_SECONDS,
        "payout": config.TABLE_PAYOUT_SECONDS,
    }.get(phase, config.TABLE_BETTING_SECONDS)


class Table:
    """一张公共牌桌：状态机 + 本窗口下注记录 + 最近一局结果。"""

    def __init__(self, tid: str, game, at: float):
        self.game = game                       # 该桌专用实例（公共随机源）
        self.gid = game.id
        self.identity = {"tid": tid, "gid": self.gid, "name": f"{game.name} · 公共桌", **game.table_identity()}
        self.min_bet = game.min_bet
        self.max_bet = game.max_bet
        self.round_no = 0                      # 已开出的局数（只有真正开牌才 +1）
        self.phase = "betting"
        self.deadline = at + config.TABLE_BETTING_SECONDS
        self.bets = {}                         # username -> {"pick": str, "bet": int}
        self.seen = {}                         # username -> 最后轮询时间（在线判定）
        self.round = None                      # 最近一局的公共数据（含 board/steps）
        self.results = {}                      # username -> 该局结算结果
        self.history = []                      # 最近若干轮摘要（新的在前）

    # ---------------- 只读工具 ----------------
    def seconds_left(self, at: float) -> float:
        return max(0.0, round(self.deadline - at, 1))

    def total_bet(self) -> int:
        return sum(stake["bet"] for stake in self.bets.values())

    def online(self, at: float) -> set:
        idle = config.TABLE_IDLE_SECONDS
        return {name for name, seen_at in self.seen.items() if at - seen_at <= idle}

    def pick_name(self, pick) -> str:
        return self.game.table_picks().get(pick, "") if pick else ""

    # ---------------- 状态机（调用方必须持有 state_lock） ----------------
    def deal(self, at: float) -> None:
        """封盘开牌：跑一局公共牌局，生成全桌共享的牌面与动画步骤。"""
        data = self.game.run_round()           # 本局唯一一次随机数消费
        self.round_no += 1
        self.round = {
            "round_no": self.round_no,
            "data": data,
            "board": self.game.round_board(data),
            "summary": self.game.round_summary(data),
            "steps": [s.to_dict() for s in self.game.round_steps(data)],
            "total_bet": self.total_bet(),     # 本局总注（结算后 bets 会被清空）
            "players": len(self.bets),
        }
        self.results = {}
        self.phase = "dealing"
        self.deadline = at + config.TABLE_DEALING_SECONDS

    def settle(self, at: float) -> None:
        """给本局所有下注者派彩、记入对局统计并落盘。"""
        info = self.round
        results = {}
        for username, stake in self.bets.items():
            player = players.get(username)
            result = self.game.settle_on(info["data"], stake["pick"], stake["bet"])
            player.credit(result.amount)                       # 入账：本金 + 派彩
            player.record_result(self.gid, stake["bet"], result.amount)
            player.save()
            # 赌场账本镜像：本局玩家净收益 net -> 赌场账户 -net（赌场账户不存在时自动跳过）
            house_mod.post_player_result(result.amount - result.total_bet)
            results[username] = {
                "pick": stake["pick"],
                "pick_name": self.pick_name(stake["pick"]),
                "bet": result.total_bet,
                "amount": result.amount,
                "net": result.amount - result.total_bet,
                "won": result.won,
                "message": result.message,
            }
        self.results = results
        self.history.insert(0, {
            "round_no": self.round_no,
            "summary": info["summary"],
            "total_bet": info["total_bet"],
            "players": info["players"],
        })
        del self.history[config.TABLE_HISTORY_LIMIT:]
        self.bets = {}                          # 已结算，等待下一轮下注
        self.phase = "payout"
        self.deadline = at + config.TABLE_PAYOUT_SECONDS
class TableManager:
    """所有牌桌的注册表 + 状态机推进器。

    线程模型：只有一把锁（concurrency.state_lock，RLock）。
    - 请求线程：下注/撤注/轮询时短暂持有；
    - 后台推进线程：tick() 中短暂持有。
    单锁的好处是不会出现"牌桌锁 <-> 状态锁"的交叉加锁顺序导致的死锁，
    代价是同一时刻只有一个线程在动积分——对局域网小规模同桌足够。
    """

    def __init__(self):
        self._tables = {}
        self._lock = threading.RLock()      # 只保护 _tables 字典本身
        self._thread = None
        self._stop = threading.Event()

    # ---------------- 建桌与查询 ----------------
    def ensure_tables(self) -> dict:
        """按游戏注册表创建"支持同桌"的公共牌桌（已存在则保留现场）。

        每桌一个专属游戏实例：随机源既独立于原型，也独立于任何玩家的单人实例。
        """
        at = now()
        with self._lock:
            for proto in get_registry().values():
                if not getattr(proto, "table_ready", False):
                    continue
                for tid, options in proto.table_configurations().items():
                    if tid not in self._tables:
                        self._tables[tid] = Table(tid, type(proto)(seed=proto._seed, **options), at)
            return dict(self._tables)

    def get(self, tid: str):
        """取牌桌；不存在时按注册表补建。返回 None 表示没有这张桌。"""
        with self._lock:
            table = self._tables.get(tid)
        if table is None:
            self.ensure_tables()
            with self._lock:
                table = self._tables.get(tid)
        return table

    def require(self, tid: str) -> Table:
        table = self.get(tid)
        if table is None:
            raise TableError(f"没有这张牌桌：{tid}")
        return table

    def lobby(self) -> list:
        """牌桌大厅：每桌的轻量摘要（供 /api/tables 列表用）。"""
        self.ensure_tables()
        at = now()
        with self._lock:
            tables = list(self._tables.values())
        rows = []
        for table in tables:
            with state_lock:
                rows.append({
                    **table.identity,
                    "min_bet": table.min_bet,
                    "max_bet": table.max_bet,
                    "picks": table.game.table_picks(),
                    "phase": table.phase,
                    "phase_name": PHASE_NAMES.get(table.phase, table.phase),
                    "round_no": table.round_no,
                    "seconds_left": table.seconds_left(at),
                    "online": len(table.online(at)),
                    "bettors": len(table.bets),
                    "total_bet": table.total_bet(),
                })
        rows.sort(key=lambda r: r["tid"])
        return rows

    def pending_table_ids(self, username: str) -> list[str]:
        with state_lock:
            return [table.identity["tid"] for table in self._all_tables() if username in table.bets]

    # ---------------- 轮询：完整状态 ----------------
    def state(self, tid: str, username: str = None, at: float = None) -> dict:
        """牌桌完整状态（前端轮询用；顺带把该玩家标记为在线）。"""
        table = self.require(tid)
        at = now() if at is None else at
        with state_lock:
            if username:
                table.seen[username] = at
            online = table.online(at)
            picks = table.game.table_picks()

            # 座位表 = 本窗口已下注的人 ∪ 在线的人（观战者也出现在名单里）
            seats = []
            for name in sorted(set(table.bets) | online):
                stake = table.bets.get(name)
                seats.append({
                    "username": name,
                    "online": name in online,
                    "mine": name == username,
                    "bet": stake["bet"] if stake else 0,
                    "pick": stake["pick"] if stake else None,
                    "pick_name": picks.get(stake["pick"], "") if stake else "",
                })

            table_view = {
                **table.identity,
                "min_bet": table.min_bet,
                "max_bet": table.max_bet,
                "picks": picks,
                "phase": table.phase,
                "phase_name": PHASE_NAMES.get(table.phase, table.phase),
                "phase_seconds": _phase_seconds(table.phase),
                "round_no": table.round_no,
                "seconds_left": table.seconds_left(at),
                "sealed": table.phase != "betting" or at >= table.deadline,
                "online": len(online),
                "total_bet": table.total_bet(),
                "seats": seats,
                "me": username,
                "my_bet": table.bets.get(username) if username else None,
                "history": list(table.history[:config.TABLE_HISTORY_LIMIT]),
            }
            payload = {"ok": True, "table": table_view}
            if table.round:
                if table.phase == "dealing":
                    # 开牌中：下发公共动画步骤，各客户端本地播放（同一份 steps）
                    payload["round_no"] = table.round_no
                    payload["steps"] = table.round["steps"]
                else:
                    # 结算/下注窗口：只给静态牌面与各家结算（避免重复播动画）
                    table_view["board"] = table.round["board"]
                    table_view["summary"] = table.round["summary"]
                    payload["results"] = [
                        {"username": name, **res} for name, res in sorted(table.results.items())
                    ]
            return payload

    # ---------------- 玩家动作 ----------------
    def place_bet(self, tid: str, username: str, pick, bet, at: float = None) -> dict:
        """下注 / 改注：扣款成功才生效。

        窗口内可反复改注：先按旧注退款、再扣新注，因此只要"补差额"够就允许加注。
        """
        table = self.require(tid)
        at = now() if at is None else at
        with state_lock:
            self._check_open(table, at)
            player = players.get(username)
            if users_mod.is_super_admin(username):
                # 赌场账户（庄家）不下注：它的积分是赌场盈亏账本，不能进牌桌
                raise TableError("赌场开设者账号仅用于记录赌场盈亏，不能参与牌桌下注")
            if credit_manager.is_bankrupt(player):
                raise TableError("您已资不抵债（破产），请先偿还部分欠款后再下注")
            try:
                bet = int(bet)
            except (TypeError, ValueError):
                raise TableError("下注金额必须是数字")
            pick = "" if pick is None else str(pick)
            if pick not in table.game.table_picks():
                raise TableError("请选择有效的押注项")
            table.game._check_bet(bet)                  # 复用游戏的限额校验（越界抛 GameError）
            old = table.bets.get(username, {}).get("bet", 0)
            if bet - old > player.credits:              # 改注只需补差额
                raise TableError("积分不足，无法下注")
            if old:
                player.credit(old)                      # 先退旧注
            player.deduct(bet)                          # 再扣新注
            table.bets[username] = {"pick": pick, "bet": bet}
            table.seen[username] = at
            player.save()
            return dict(table.bets[username])

    def withdraw_bet(self, tid: str, username: str, at: float = None) -> int:
        """撤注并退回押金；只能在封盘前操作。返回退款额。"""
        table = self.require(tid)
        at = now() if at is None else at
        with state_lock:
            self._check_open(table, at)
            stake = table.bets.pop(username, None)
            if stake is None:
                raise TableError("本轮你没有下注")
            player = players.get(username)
            player.credit(stake["bet"])
            player.save()
            table.seen[username] = at
            return stake["bet"]

    def leave(self, tid: str, username: str) -> bool:
        """离桌：从在线名单移除。

        已下的注仍然有效（钱在桌上），开牌时照常结算——和真实赌场一致。
        """
        table = self.get(tid)
        if table is None:
            return False
        with state_lock:
            return table.seen.pop(username, None) is not None

    def leave_all(self, username: str) -> None:
        """从所有牌桌离席（登出时调用）。"""
        for table in self._all_tables():
            with state_lock:
                table.seen.pop(username, None)

    def drop_player_bets(self, username: str) -> None:
        """清空该玩家在所有牌桌上未结算的注（不退款）。

        用于 /api/reset：积分已被重置为初始值，若还保留未结算的注，开牌后会再次派彩，
        等于"重置套现"。因此重置时一并放弃牌桌上下过的注。
        """
        for table in self._all_tables():
            with state_lock:
                table.bets.pop(username, None)
                table.seen.pop(username, None)

    # ---------------- 状态推进 ----------------
    def tick(self, at: float = None) -> None:
        """推进所有牌桌的状态机（线程安全；测试可传入受控时间）。"""
        at = now() if at is None else at
        for table in self._all_tables():
            try:
                self._advance(table, at)
            except Exception:               # 单桌异常不能拖垮其他牌桌与后台线程
                traceback.print_exc()

    def _advance(self, table: Table, at: float) -> None:
        if at < table.deadline:
            return
        with state_lock:
            if at < table.deadline:          # 双检：并发 tick 时只推进一次
                return
            if table.phase == "betting":
                if not table.bets:
                    # 无人下注：不发牌（不消耗随机数、不计入历史），直接开下一轮下注窗口
                    table.deadline = at + config.TABLE_BETTING_SECONDS
                    return
                table.deal(at)
            elif table.phase == "dealing":
                table.settle(at)
            else:                            # payout -> 开新一轮下注
                table.phase = "betting"
                table.deadline = at + config.TABLE_BETTING_SECONDS

    # ---------------- 后台推进线程 ----------------
    def start(self) -> None:
        """启动后台推进线程（幂等；守护线程，随进程退出）。"""
        self.ensure_tables()
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="casino-table-ticker", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """停止后台推进线程（测试 / 进程退出时调用）。"""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.wait(config.TABLE_TICK_SECONDS):
            self.tick()

    # ---------------- 内部与测试辅助 ----------------
    def _all_tables(self) -> list:
        self.ensure_tables()
        with self._lock:
            return list(self._tables.values())

    @staticmethod
    def _check_open(table: Table, at: float) -> None:
        """下注窗口是否仍然开放（tick 可能在下一个时间片才推进，所以这里按时间兜底判断）。"""
        if table.phase != "betting":
            raise TableError("本轮已封盘，正在开牌/结算，请等下一轮")
        if at >= table.deadline:
            raise TableError("本轮已到封盘时间，请等下一轮")

    def reset_for_testing(self) -> None:
        """清空所有牌桌（fixture 用；后台线程仍在，但会按需重建牌桌）。"""
        with self._lock:
            self._tables = {}


manager = TableManager()
