"""德州扑克 · 多人对战房间（玩家之间对赌）。

为什么单独一个模块？
------------------
casino/tables.py 是"各自对庄下注"的模型（一局只开一次牌、全桌共享结果），装不下
真·德州扑克需要的**逐人行动顺序**与**底池 / 边池**。本模块提供独立的房间状态机：

    等待玩家(waiting) -> 翻牌前(preflop) -> 翻牌(flop) -> 转牌(turn) -> 河牌(river)
                      -> 摊牌(showdown) -> 下一手

与 tables.py 一致的做法：
- 服务端是唯一真相来源；tick() 推进状态机，只依赖可注入的 now()（测试可冻结时间）；
- 生产环境由后台守护线程按 config.TABLE_TICK_SECONDS 定时 tick()；
- 前端按 ~0.8s 轮询 GET /api/rooms/<rid> 同步（少变多读，不引 WebSocket）；
- 所有改状态的操作都在 concurrency.state_lock 内完成。

与 tables.py 的关键差异：
1. **玩家之间零和**：赢家的筹码来自输家的投入，庄家（赌场）不参与这一桌；
2. **隐私**：未摊牌时下发的状态里绝不含别人的底牌（只给自己的底牌）；
3. **资金模型**：参与要先"买入"（积分 -> 筹码栈）、离桌"兑现"（筹码栈 -> 积分）。
   每手结束按 (本手投入, 本手收回) 记一笔对局统计，并把净收益镜像进赌场账本
   （全桌净收益之和为 0，所以账本不产生净额，除非将来开启抽水）；
4. **防挂机**：每人行动有时限，超时自动过牌/弃牌；连续 config.POKER_IDLE_HANDS 手
   都被自动弃牌则自动站起并退回筹码，避免筹码被锁死在无人操作的座位上。
"""
from __future__ import annotations

import threading
import time
import traceback

from . import config
from . import house as house_mod
from . import users as users_mod
from .cards import Deck, best_hand, hand_name
from .concurrency import state_lock
from .lending import credit_manager
from .poker_replay import HandReplay
from .rng import RNG
from .store import players

# 阶段 -> 中文名（前端直接用，免得两边文案不同步）
PHASE_NAMES = {
    "waiting": "等待玩家",
    "preflop": "翻牌前",
    "flop": "翻牌",
    "turn": "转牌",
    "river": "河牌",
    "showdown": "摊牌",
}
STREETS = ("preflop", "flop", "turn", "river")
ACTION_NAMES = {"fold": "弃牌", "check": "过牌", "call": "跟注",
                "bet": "下注", "raise": "加注", "allin": "全下"}

# 房间规则说明（随状态下发给前端规则弹窗，避免前后端各写一份文案）
ROOM_RULES = [
    ("目标", [
        "多人同桌互赌：用 2 张底牌 + 5 张公共牌里最强的 5 张比大小，赢家按边池分配拿走底池。",
        "赢家的钱来自输家的投入，庄家（赌场）不参与这一桌——玩家之间严格零和。",
    ]),
    ("开始一手", [
        f"至少 {config.POKER_MIN_SEATS} 人入座且还有筹码才会发牌；按钮位每手往后轮一位，"
        f"按钮左手第一位下小盲 {config.POKER_SMALL_BLIND}、再下一位下大盲 {config.POKER_BIG_BLIND}。",
        "单挑（2 人）时按钮位本人就是小盲，翻牌前由小盲先行动。",
    ]),
    ("行动顺序", [
        "翻牌前从大盲左手开始；翻牌 / 转牌 / 河牌从按钮左手开始。",
        "可选动作：弃牌 / 过牌（无需跟注时）/ 跟注 / 下注（本街还没人下注）/ 加注 / 全下。",
        "加注额是「本街要加到的总投入」；最小加注幅度等于上一次的加注幅度（初始为大盲），"
        "筹码不够时允许短码全下，但这种全下不会抬高最小加注幅度。",
    ]),
    ("边池", [
        "有人全下且筹码不等时，底池会按投入分层切成主池与边池，短码玩家只能争夺他投入得起的部分。",
        "最高的那部分投入如果没人跟注，会立即退还给下注者（标准规则）。",
    ]),
    ("摊牌", [
        "下注结束后依次发出公共牌并摊牌；牌型完全相同时平分底池，"
        "除不尽的筹码给按钮左手起顺位靠前的赢家。",
        "只剩最后一人未弃牌时直接收下底池，不亮牌。",
    ]),
    ("时间与筹码", [
        f"每人每次行动限时 {config.POKER_ACTION_SECONDS} 秒，超时自动过牌（无需跟注时）或弃牌。",
        f"连续 {config.POKER_IDLE_HANDS} 手都因超时被自动弃牌，会自动离桌并退回筹码，"
        "避免筹码被锁死在无人操作的座位上。",
        f"买入范围 {config.POKER_MIN_BUYIN}~{config.POKER_MAX_BUYIN}；离桌时把桌上的筹码兑现回积分；"
        "筹码用光请离桌后重新买入。",
    ]),
]


class RoomError(Exception):
    """房间规则性错误（未入座 / 不是你的回合 / 加注额非法等），路由层转成 400。"""


def now() -> float:
    """当前时间戳。

    抽成模块级函数是为了让测试 monkeypatch 它（冻结/手动推进时间），
    与 tables.now 的做法一致——测试里不必真的 sleep 25 秒。
    """
    return time.time()


def split_pots(contribs: dict, contenders) -> list:
    """按投入额把底池切成「主池 + 若干边池」，返回 [(金额, [有资格争夺者]), ...]。

    参数：
        contribs  : username -> 本手累计投入（**含已弃牌玩家的投入**，那是死钱）
        contenders: 仍有资格争夺底池的用户名（未弃牌）

    算法：把所有不同的投入额当作层高，逐层累加 min(投入, 层高) 的增量；
    某一层只有"投入 >= 层高"的人才有资格争夺，因此短码全下者拿不到超出他投入的部分。
    相邻两层的争夺者相同时合并成一个池（展示更清爽）。
    """
    amount = {name: int(v) for name, v in contribs.items() if int(v) > 0}
    if not amount:
        return []
    contenders = set(contenders)
    pots, prev = [], 0
    for level in sorted(set(amount.values())):
        layer = sum(min(v, level) - min(v, prev) for v in amount.values())
        prev = level
        if layer <= 0:
            continue
        eligible = sorted(n for n in contenders if amount.get(n, 0) >= level)
        if not eligible:
            # 安全网：正常流程下不可达（"未被跟注的部分"已在 _collect_bets 里退还给本人）。
            # 只有"离桌强制弃牌"这类本模拟器的简化才可能触发：把这一层退还给投入达到该层的
            # 玩家（钱留在桌上，不凭空消失/不凭空产生）。
            eligible = sorted(n for n, v in amount.items() if v >= level) or sorted(contenders)
        if pots and pots[-1][1] == eligible:
            pots[-1] = (pots[-1][0] + layer, eligible)
        else:
            pots.append((layer, eligible))
    return pots

class Seat:
    """一个座位（一位已完成买入的玩家）。"""

    __slots__ = ("username", "stack", "street_bet", "invested", "folded", "all_in",
                 "hole", "last_action", "revealed", "leaving", "timeouts")

    def __init__(self, username: str, stack: int):
        self.username = username
        self.stack = int(stack)
        self.street_bet = 0          # 本街已投入（每街结算后并入底池并清零）
        self.invested = 0            # 本手累计投入（算边池用）
        self.folded = False
        self.all_in = False
        self.hole = []               # 底牌；空表示"本手未参与"
        self.last_action = ""        # 展示用中文动作
        self.revealed = []           # 摊牌亮出的 5 张（未到摊牌为空）
        self.leaving = False         # 已请求离桌：本手结束后兑现筹码
        self.timeouts = 0            # 连续因超时被自动弃牌的手数

    # ---------------- 对局内工具 ----------------
    def in_hand(self) -> bool:
        """本手是否还在牌局中（已发牌且未弃牌）。"""
        return bool(self.hole) and not self.folded

    def can_act(self) -> bool:
        """本手是否还能行动（在牌局中、未全下、还有筹码）。"""
        return self.in_hand() and not self.all_in and self.stack > 0

    def put(self, amount: int) -> int:
        """从筹码栈投入 amount（自动受栈限制），返回实际投入额；投满即视为全下。"""
        amount = max(0, min(int(amount), self.stack))
        self.stack -= amount
        self.street_bet += amount
        self.invested += amount
        if self.stack == 0:
            self.all_in = True
        return amount

    def reset_for_hand(self) -> None:
        """新手牌开始前复位本手状态（筹码栈不动）。"""
        self.street_bet = 0
        self.invested = 0
        self.folded = False
        self.all_in = False
        self.hole = []
        self.last_action = ""
        self.revealed = []

class PokerRoom:
    """一张德州扑克对战桌：座位表 + 当前手 + 阶段推进。

    线程约定：调用方必须持有 concurrency.state_lock（RoomManager 的公开方法负责加锁）。
    """

    def __init__(self, rid: str, at: float, seed=None):
        self.rid = rid
        self.name = config.POKER_ROOM_NAME
        self.small_blind = config.POKER_SMALL_BLIND
        self.big_blind = config.POKER_BIG_BLIND
        self.rake_percent = config.POKER_RAKE_PERCENT
        self.seats = [None] * config.POKER_MAX_SEATS
        self.dealer_seat = -1
        self.hand_no = 0
        self.hand = None                 # 当前手的状态 dict（见 _open_hand）
        self.phase = "waiting"
        self.deadline = at + config.POKER_NEXT_HAND_SECONDS
        self.log = []                    # 当前手的行动日志
        self.last_result = None          # 最近一手的结算明细（展示用）
        self.history = []                # 最近若干手摘要（新的在前）
        self.replays = {}
        self.rng = RNG(seed)
        self.seen = {}                   # username -> 最后轮询时间（在线判定）

    # ---------------- 只读工具 ----------------
    def seats_taken(self) -> int:
        return sum(1 for seat in self.seats if seat is not None)

    def player_seat(self, username: str):
        """该玩家在这张桌上的座位号；不在桌上返回 None。"""
        for idx, seat in enumerate(self.seats):
            if seat is not None and seat.username == username:
                return idx
        return None

    def online(self, at: float) -> set:
        idle = config.TABLE_IDLE_SECONDS
        return {name for name, seen_at in self.seen.items() if at - seen_at <= idle}

    def total_stack(self) -> int:
        return sum(seat.stack for seat in self.seats if seat is not None)

    def pot_size(self) -> int:
        """当前底池总额（= 已收进底池的部分 + 本街各位投入）。

        前端展示的"底池"就是这个数：只统计已收进 pot 的部分会让翻牌前显示 0。
        """
        if self.hand is None:
            return 0
        return int(self.hand["pot"]) + sum(s.street_bet for s in self.seats if s is not None)

    def seconds_left(self, at: float) -> float:
        return max(0.0, round(self.deadline - at, 1))

    def _log(self, text: str) -> None:
        """写一行行动日志（最多保留 40 行，避免前端越看越长）。"""
        self.log.append(text)
        del self.log[:-40]

    # ---------------- 入座 / 离桌（资金流） ----------------
    def sit(self, username: str, buyin, at: float) -> dict:
        """买入坐下：积分 -> 筹码栈。手牌进行中也能坐下（下一手才发牌）。"""
        if self.player_seat(username) is not None:
            raise RoomError("你已经在这张桌入座了")
        if self.seats_taken() >= config.POKER_MAX_SEATS:
            raise RoomError("座位已满，请等有人离桌")
        try:
            buyin = int(buyin)
        except (TypeError, ValueError):
            raise RoomError("买入金额必须是数字")
        if not (config.POKER_MIN_BUYIN <= buyin <= config.POKER_MAX_BUYIN):
            raise RoomError(f"买入金额需在 {config.POKER_MIN_BUYIN}~{config.POKER_MAX_BUYIN} 之间")
        if users_mod.is_super_admin(username):
            # 赌场账户（庄家）不下场：它的积分是赌场盈亏账本，不能进玩家对局
            raise RoomError("赌场开设者账号仅用于记录赌场盈亏，不能参与玩家对战")
        player = players.get(username)
        if credit_manager.is_bankrupt(player):
            raise RoomError("您已资不抵债（破产），请先偿还部分欠款后再入座")
        if not player.deduct(buyin):
            raise RoomError("积分不足，无法买入")
        idx = self.seats.index(None)
        self.seats[idx] = Seat(username, buyin)
        player.save()
        self.seen[username] = at
        self._log(f"{username} 买入 {buyin} 入座")
        return self.seat_view(idx, username, self.online(at), at)

    def stand_up(self, username: str, at: float) -> int:
        """离桌并兑现筹码；返回本次退回的积分。

        若正参与一手：先标记离桌并弃牌，筹码在本手结束后才兑现——否则"弃牌即退筹码"
        会让玩家把已经投进底池的钱拿回去。
        """
        idx = self.player_seat(username)
        if idx is None:
            raise RoomError("你还没有在这张桌入座")
        seat = self.seats[idx]
        self.seen[username] = at
        if seat.in_hand():
            seat.leaving = True
            self._log(f"{username} 请求离桌（本手结束后兑现）")
            if self.phase in STREETS:
                self._fold_out(idx, at)
            return 0
        return self._cash_out(idx)

    def _cash_out(self, idx: int) -> int:
        """把座位上的筹码兑现回积分并腾出座位（调用方须持有锁）。返回退回的积分。"""
        seat = self.seats[idx]
        if seat is None:
            return 0
        self.seats[idx] = None
        player = players.get(seat.username)
        chips = seat.stack
        if chips:
            player.credit(chips)
        player.save()
        self._log(f"{seat.username} 离桌，兑现 {chips}")
        return chips

    def discard(self, username: str) -> int:
        """丢弃该玩家的座位与筹码（**不退款**）。

        用于 /api/reset 与管理员「重置/删除账号」：积分已被重置为初始值，
        若还保留筹码，本手结算就会把筹码兑现成积分，等于"重置套现"。
        与 tables.drop_player_bets 的口径一致。返回被丢弃的筹码。
        """
        idx = self.player_seat(username)
        if idx is None:
            return 0
        seat = self.seats[idx]
        self.seats[idx] = None
        self.seen.pop(username, None)
        self._log(f"{username} 的座位与筹码 {seat.stack} 已被重置丢弃")
        return seat.stack

    # ---------------- 行动 ----------------
    def act(self, username: str, action: str, amount, at: float) -> None:
        """玩家行动：fold / check / call / bet / raise / allin。非法即抛 RoomError。"""
        idx = self.player_seat(username)
        if idx is None:
            raise RoomError("你还没有在这张桌入座")
        if self.hand is None or self.phase not in STREETS:
            raise RoomError("当前没有进行中的手牌")
        if self.hand.get("runout"):
            raise RoomError("本手已进入全下摊牌，无需再行动")
        seat = self.seats[idx]
        if not seat.in_hand():
            raise RoomError("你本手没有参与（或已经弃牌）")
        if self.hand["actor"] != idx:
            raise RoomError("还没轮到你行动")
        action = str(action or "").strip().lower()
        if action not in ACTION_NAMES:
            raise RoomError(f"无效动作：{action}")
        self.seen[username] = at
        seat.timeouts = 0                    # 手动行动即视为"人在场"，清掉挂机计数
        self._apply(idx, action, amount)
        self._after_action(at)

    def _apply(self, idx: int, action: str, amount) -> None:
        """执行一次已校验过轮次的行动（不推进轮次，由 _after_action 负责）。"""
        seat = self.seats[idx]
        hand = self.hand
        top = self._top_bet()
        to_call = max(0, top - seat.street_bet)

        if action == "fold":
            seat.folded = True
            seat.last_action = "弃牌"
            self._log(f"{seat.username} 弃牌")
        elif action == "check":
            if to_call:
                raise RoomError(f"当前要跟注 {to_call} 才能继续，不能过牌")
            seat.last_action = "过牌"
            self._log(f"{seat.username} 过牌")
        elif action == "call":
            if to_call == 0:
                raise RoomError("当前无需跟注（可以过牌）")
            paid = seat.put(to_call)
            seat.last_action = f"跟注 {paid}" + ("（全下）" if seat.all_in else "")
            self._log(f"{seat.username} 跟注 {paid}" + ("（全下）" if seat.all_in else ""))
        elif action in ("bet", "raise"):
            target = self._parse_target(seat, amount)
            if not self._can_raise(idx, top):
                raise RoomError("当前不能再加注")
            raise_size = target - top
            is_shove = target == seat.street_bet + seat.stack
            if raise_size < hand["last_raise"] and not is_shove:
                raise RoomError(f"最小加注要加到 {top + hand['last_raise']}（或直接全下）")
            seat.put(target - seat.street_bet)
            seat.last_action = (f"{'下注' if top == 0 else '加注到'} {seat.street_bet}"
                                + ("（全下）" if seat.all_in else ""))
            self._log(f"{seat.username} {seat.last_action}")
            if raise_size >= hand["last_raise"]:
                hand["last_raise"] = raise_size      # 只有"足额加注"才抬高最小加注幅度
        else:                                        # allin：短码全下可以不足最小加注
            target = seat.street_bet + seat.stack
            if target > top and not self._can_raise(idx, top):
                raise RoomError("当前不能再加注")
            raise_size = target - top
            paid = seat.put(seat.stack)
            seat.last_action = f"全下 {paid}"
            self._log(f"{seat.username} 全下 {paid}")
            if raise_size >= hand["last_raise"]:
                hand["last_raise"] = raise_size
        hand["acted"].add(idx)
        hand["acted_at"][idx] = seat.street_bet
        hand["last_move"] = {"username": seat.username, "action": action, "last_action": seat.last_action}

    def _can_raise(self, idx, top):
        """Short all-ins reopen betting only when their combined increase is a full raise."""
        prior = self.hand["acted_at"].get(idx, 0)
        return ((prior == 0 or top - prior >= self.hand["last_raise"])
                and any(i != idx and seat is not None and seat.can_act()
                        for i, seat in enumerate(self.seats)))

    def _parse_target(self, seat, amount) -> int:
        """把"要加到的总投入"解析成整数并做范围校验。"""
        try:
            target = int(amount)
        except (TypeError, ValueError):
            raise RoomError("请指定加注金额")
        top = self._top_bet()
        max_to = seat.street_bet + seat.stack
        if target > max_to:
            raise RoomError(f"筹码不足，最多只能加到 {max_to}")
        if target <= top:
            raise RoomError(f"加注额必须高于当前最高投入 {top}")
        return target

    def _top_bet(self) -> int:
        """本街最高投入（只看仍在牌局中的座位）。"""
        bets = [seat.street_bet for seat in self.seats if seat is not None and seat.in_hand()]
        return max(bets) if bets else 0

    def _fold_out(self, idx: int, at: float) -> None:
        """让某个座位弃牌（离桌 / 自动离桌时使用）。

        可能是"越位弃牌"（不是他的行动回合），这是本模拟器为简化离桌流程做的取舍：
        真实赌场会让他在轮到自己时被迫弃牌。这里直接弃牌并重算轮次。
        """
        seat = self.seats[idx]
        if seat is None or not seat.in_hand():
            return
        seat.folded = True
        seat.last_action = "弃牌（离桌）"
        if self.hand is not None:
            self.hand["acted"].add(idx)
            self.hand["last_move"] = {"username": seat.username, "action": "fold", "last_action": seat.last_action}
        self._log(f"{seat.username} 弃牌（离桌）")
        self._after_action(at)

    # ---------------- 轮次推进 ----------------
    def _after_action(self, at: float) -> None:
        """一次行动之后的收尾：只剩一人 -> 摊牌；下注轮结束 -> 下一街；否则交给下一位。"""
        hand = self.hand
        if hand is None:
            return
        alive = [i for i, s in enumerate(self.seats) if s is not None and s.in_hand()]
        if len(alive) <= 1:
            self._replay_step(between_turns=True)
            self._showdown(at)
            return
        if self._betting_closed():
            self._replay_step(between_turns=True)
            if hand["phase"] == "river":
                self._showdown(at)
            else:
                self._next_street(at)
            return
        nxt = self._next_actor(hand["actor"])
        if nxt is None:                      # 只剩全下玩家：逐街发完公共牌再摊牌
            self._runout(at)
            self._replay_step()
            return
        hand["actor"] = nxt
        self.deadline = at + config.POKER_ACTION_SECONDS
        self._replay_step()

    def _betting_closed(self) -> bool:
        """本街下注轮是否结束：能行动的人全都行动过且投入已追平（或已无人能行动）。"""
        hand = self.hand
        alive = [i for i, s in enumerate(self.seats) if s is not None and s.in_hand()]
        if len(alive) <= 1:
            return True
        actors = [i for i in alive if self.seats[i].can_act()]
        if not actors:
            return True
        top = max(self.seats[i].street_bet for i in alive)
        if len(actors) == 1:
            return self.seats[actors[0]].street_bet == top
        for idx in actors:
            if idx not in hand["acted"]:
                return False
            if self.seats[idx].street_bet != top:
                return False
        return True

    def _next_actor(self, from_idx):
        """from_idx 之后第一个能行动的座位（循环一圈）；没有则 None。"""
        if from_idx is None:
            return None
        n = len(self.seats)
        top = self._top_bet()
        for step in range(1, n + 1):
            idx = (from_idx + step) % n
            seat = self.seats[idx]
            if (seat is not None and seat.can_act()
                    and (idx not in self.hand["acted"] or seat.street_bet < top)):
                return idx
        return None

    def _live_actors(self) -> list:
        """本手还能行动的座位（未弃牌、未全下、还有筹码）。"""
        return [i for i, s in enumerate(self.seats) if s is not None and s.can_act()]

    def _collect_bets(self) -> None:
        """把本街投入收进底池；"最高的未被跟注部分"按标准规则退还给本人。"""
        hand = self.hand
        bets = [(i, s) for i, s in enumerate(self.seats)
                if s is not None and s.hole and s.street_bet > 0]
        if not bets:
            return
        ordered = sorted((s.street_bet for _, s in bets), reverse=True)
        top = ordered[0]
        second = ordered[1] if len(ordered) > 1 else 0
        for _, seat in bets:
            if seat.street_bet == top and top > second:
                refund = top - second
                seat.stack += refund
                seat.invested -= refund
                seat.all_in = seat.stack == 0
                hand["pot"] += seat.street_bet - refund
                self._log(f"{seat.username} 未被跟注的 {refund} 退回")
            else:
                hand["pot"] += seat.street_bet
            seat.street_bet = 0

    def _next_street(self, at: float) -> None:
        """收注 -> 发放下一条街的公共牌 -> 决定下一个行动者（或进入全下摊牌）。"""
        hand = self.hand
        self._collect_bets()
        phase = {"preflop": "flop", "flop": "turn", "turn": "river"}[hand["phase"]]
        hand["phase"] = phase
        self.phase = phase
        cards = hand["deck"].draw(3 if phase == "flop" else 1)
        hand["board"].extend(cards)
        hand["acted"] = set()
        hand["acted_at"] = {}
        hand["last_raise"] = self.big_blind
        for seat in self.seats:
            if seat is not None:
                seat.last_action = ""
        self._log(f"—— {PHASE_NAMES[phase]}：{' '.join(str(c) for c in cards)} ——")
        if len(self._live_actors()) <= 1:
            self._runout(at)                    # 只剩全下玩家：不必再下注，直接把牌发完
            self._replay_step()
            return
        nxt = self._next_actor(self.dealer_seat)      # 翻牌后从庄家左手开始
        if nxt is None:
            self._runout(at)
            self._replay_step()
            return
        hand["actor"] = nxt
        self.deadline = at + config.POKER_ACTION_SECONDS
        self._replay_step()

    def _runout(self, at: float) -> None:
        """场上只剩全下者：逐街发完公共牌（每街间隔 POKER_RUNOUT_SECONDS）再摊牌。"""
        if self.hand is None:
            return
        self.hand["actor"] = None
        self.hand["runout"] = True
        self.deadline = at + config.POKER_RUNOUT_SECONDS

    def _deal_runout_street(self, at: float) -> None:
        hand = self.hand
        board = hand["board"]
        if len(board) >= 5:
            self._showdown(at)
            return
        cards = hand["deck"].draw(3 if not board else 1)
        board.extend(cards)
        self._log(f"发牌：{' '.join(str(c) for c in cards)}")
        self.deadline = at + config.POKER_RUNOUT_SECONDS
        self._replay_step()

    # ---------------- 开新一手 ----------------
    def _move_dealer(self) -> None:
        """按钮位移到下一个"还有筹码"的座位。"""
        n = len(self.seats)
        start = (self.dealer_seat + 1) % n
        for step in range(n):
            idx = (start + step) % n
            seat = self.seats[idx]
            if seat is not None and seat.stack > 0:
                self.dealer_seat = idx
                return

    def _blind_seats(self, ready) -> tuple:
        """决定盲注座位：≥3 人时 SB=庄家左手、BB=再下一位；单挑时庄家本人就是小盲。"""
        n = len(self.seats)
        start = (self.dealer_seat + 1) % n
        order = [(start + k) % n for k in range(n)]
        seated = [i for i in order if i in ready]
        if len(seated) == 2:
            sb = self.dealer_seat if self.dealer_seat in ready else seated[0]
            bb = seated[1] if seated[0] == sb else seated[0]
            return sb, bb
        return seated[0], seated[1]

    def _open_hand(self, at: float) -> None:
        """开一手新牌：移动按钮 -> 发底牌 -> 下盲注 -> 交给大盲左手行动。"""
        ready = [i for i, s in enumerate(self.seats) if s is not None and s.stack > 0]
        if len(ready) < config.POKER_MIN_SEATS:
            self.deadline = at + config.POKER_NEXT_HAND_SECONDS
            return
        self._move_dealer()
        self.hand_no += 1
        hand = {
            "no": self.hand_no,
            "phase": "preflop",
            "deck": Deck(rng=self.rng),
            "board": [],
            "pot": 0,
            "actor": None,
            "acted": set(),
            "acted_at": {},
            "last_raise": self.big_blind,
            "runout": False,
        }
        self.hand = hand
        self.phase = "preflop"
        self.log = [f"第 {self.hand_no} 手开始（盲注 {self.small_blind}/{self.big_blind}）"]
        for idx in ready:
            seat = self.seats[idx]
            seat.reset_for_hand()
            seat.hole = hand["deck"].draw(2)
        sb_idx, bb_idx = self._blind_seats(ready)
        for idx, blind, label in ((sb_idx, self.small_blind, "小盲"),
                                  (bb_idx, self.big_blind, "大盲")):
            seat = self.seats[idx]
            seat.put(blind)
            seat.last_action = f"{label} {seat.street_bet}" + ("（全下）" if seat.all_in else "")
        hand["sb_seat"], hand["bb_seat"] = sb_idx, bb_idx
        hand["replay"] = HandReplay(self, ready)
        self._log("按钮位：" + self.seats[self.dealer_seat].username
                  + " · 小盲：" + self.seats[sb_idx].username
                  + " · 大盲：" + self.seats[bb_idx].username)
        nxt = self._next_actor(bb_idx)
        if nxt is None:
            self._runout(at)
            self._replay_step()
            return
        hand["actor"] = nxt
        self.deadline = at + config.POKER_ACTION_SECONDS
        self._replay_step()

    def _replay_step(self, between_turns=False):
        self.hand["replay"].capture(self, between_turns)

    # ---------------- 摊牌与结算 ----------------
    def _winners_in_seat_order(self, winners) -> list:
        """把赢家按"庄家左手起"的座位顺序排列（平分余数时按此顺序发筹码）。"""
        n = len(self.seats)
        start = (self.dealer_seat + 1) % n
        order = [(start + k) % n for k in range(n)]
        return [self.seats[i].username for i in order
                if self.seats[i] is not None and self.seats[i].username in winners]

    def _showdown(self, at: float) -> None:
        """结算本手：收注 -> 按边池分配 -> 记统计与赌场账本 -> 进入摊牌展示。"""
        hand = self.hand
        self._collect_bets()
        board = hand["board"]
        contenders = [i for i, s in enumerate(self.seats)
                      if s is not None and s.in_hand()]
        showdown = len(contenders) > 1 and len(board) == 5
        scored = {}
        if showdown:
            for idx in contenders:
                seat = self.seats[idx]
                score, five = best_hand(seat.hole + board)
                scored[seat.username] = (score, five)
                seat.revealed = [str(c) for c in five]

        contribs = {s.username: s.invested for s in self.seats if s is not None}
        names = [self.seats[i].username for i in contenders]
        pots = split_pots(contribs, names)
        payouts = {}                    # username -> 本手收回（含本金）
        pot_details = []
        for amount, eligible in pots:
            if len(contenders) == 1:
                winners = list(eligible)
            else:
                best = max(scored[name][0] for name in eligible)
                winners = [name for name in eligible if scored[name][0] == best]
            # 抽水默认为 0：玩家之间严格零和。开启后这块钱通过下面的账本镜像归赌场。
            rake = amount * self.rake_percent // 100
            share, extra = divmod(amount - rake, len(winners))
            remainder_winners = set(self._winners_in_seat_order(winners)[:extra])
            awards = [{"username": name, "amount": share + (name in remainder_winners)} for name in winners]
            for award in awards:
                payouts[award["username"]] = payouts.get(award["username"], 0) + award["amount"]
            pot_details.append({"amount": amount, "rake": rake, "eligible": list(eligible),
                                "winners": list(winners), "share": share, "awards": awards})
        for name, chips in payouts.items():
            idx = self.player_seat(name)
            if idx is not None:
                self.seats[idx].stack += chips

        records = []
        for idx, seat in enumerate(self.seats):
            if seat is None or not seat.hole:
                continue                    # 本手没参与的座位不记统计
            returned = payouts.get(seat.username, 0)
            self._record_result(seat, returned)
            five = scored.get(seat.username, (None, None))[1]
            records.append({
                "seat": idx,
                "username": seat.username,
                "invested": seat.invested,
                "returned": returned,
                "net": returned - seat.invested,
                "won": returned > seat.invested,
                "folded": seat.folded,
                "hand": hand_name(five) if five else "",
                "best_cards": [str(card) for card in five] if five else [],
                "cards": [str(c) for c in seat.hole] if (showdown and not seat.folded) else [],
            })

        if len(contenders) == 1:
            summary = (f"第 {hand['no']} 手 · 底池 {hand['pot']} · "
                       f"{self.seats[contenders[0]].username} 收下（其他人弃牌）")
        else:
            parts = [f"{r['username']}{'【' + r['hand'] + '】' if r['hand'] else ''} +{r['net']}"
                     for r in sorted(records, key=lambda r: -r["returned"]) if r["returned"] > 0]
            summary = f"第 {hand['no']} 手 · 底池 {hand['pot']} · " + " / ".join(parts)
        self.last_result = {
            "hand_no": hand["no"],
            "board": [str(c) for c in board],
            "pot": hand["pot"],
            "pots": pot_details,
            "players": records,
            "showdown": showdown,
            "summary": summary,
        }
        self.history.insert(0, {"hand_no": hand["no"], "pot": hand["pot"],
                                "players": len(records), "summary": summary})
        del self.history[config.POKER_HISTORY_LIMIT:]
        hand["results"] = self.last_result
        self._log(summary)
        self.phase = "showdown"
        self.deadline = at + config.POKER_SHOWDOWN_SECONDS
        self._replay_step()
        replay = hand["replay"]
        replay.result = self.last_result
        self.replays[hand["no"]] = replay
        while len(self.replays) > config.POKER_HISTORY_LIMIT:
            del self.replays[next(iter(self.replays))]

    def _record_result(self, seat, returned):
        player = players.get(seat.username)
        player.record_result(self.rid, seat.invested, returned)
        house_mod.post_player_result(returned - seat.invested)
        player.save()

    def _finish_hand(self, at: float) -> None:
        """一手结束：兑现离桌者筹码 -> 复位座位 -> 准备下一手。"""
        for idx in [i for i, s in enumerate(self.seats) if s is not None and s.leaving]:
            self._cash_out(idx)
        for seat in self.seats:
            if seat is not None:
                seat.reset_for_hand()
        self.hand = None
        self.phase = "waiting"
        self.deadline = at + config.POKER_NEXT_HAND_SECONDS

    # ---------------- 状态机推进 ----------------
    def tick(self, at: float) -> None:
        """按时间推进本桌状态机（调用方须持有 state_lock）。"""
        if self.phase == "waiting":
            if at >= self.deadline:
                self._open_hand(at)
            return
        if self.phase == "showdown":
            if at >= self.deadline:
                self._finish_hand(at)
            return
        hand = self.hand
        if hand is None:                     # 兜底：不该出现的空手状态
            self.phase = "waiting"
            self.deadline = at + config.POKER_NEXT_HAND_SECONDS
            return
        if at < self.deadline:
            return
        if hand.get("runout"):
            self._deal_runout_street(at)
            return
        actor = hand.get("actor")
        if actor is None:
            return
        seat = self.seats[actor]
        if seat is None or not seat.can_act():
            self._after_action(at)
            return
        self._timeout_action(actor, at)

    def _timeout_action(self, idx: int, at: float) -> None:
        """行动超时：无需跟注则过牌，需要跟注则弃牌（不替玩家烧筹码）。"""
        seat = self.seats[idx]
        if self._top_bet() - seat.street_bet <= 0:
            action = "check"
            seat.last_action = "过牌（超时自动）"
            self._log(f"{seat.username} 超时，自动过牌")
        else:
            action = "fold"
            seat.folded = True
            seat.last_action = "弃牌（超时自动）"
            seat.timeouts += 1
            self._log(f"{seat.username} 超时，自动弃牌（连续 {seat.timeouts} 手）")
            if seat.timeouts >= config.POKER_IDLE_HANDS:
                seat.leaving = True
                self._log(f"{seat.username} 连续 {seat.timeouts} 手未操作，本手结束后自动离桌")
        self.hand["acted"].add(idx)
        self.hand["last_move"] = {"username": seat.username, "action": action, "last_action": seat.last_action}
        self._after_action(at)

    # ---------------- 状态快照（下发给前端） ----------------
    def seat_view(self, idx: int, me=None, online=None, at=None) -> dict:
        """单个座位的展示数据。

        隐私要点：**只有自己**能看到自己的底牌；别人的底牌只给张数，
        摊牌阶段的座位 revealed 是最强的 5 张，结算记录另提供实际亮出的两张底牌。
        """
        seat = self.seats[idx]
        if seat is None:
            return {"seat": idx, "empty": True}
        hand = self.hand
        online = online or set()
        return {
            "seat": idx,
            "empty": False,
            "username": seat.username,
            "stack": seat.stack,
            "street_bet": seat.street_bet,
            "invested": seat.invested,
            "folded": seat.folded,
            "all_in": seat.all_in,
            "in_hand": seat.in_hand(),
            "dealt": bool(seat.hole),
            "cards_count": len(seat.hole),
            "cards": [str(c) for c in seat.hole] if (me is not None and seat.username == me) else [],
            "revealed": list(seat.revealed),
            "last_action": seat.last_action,
            "leaving": seat.leaving,
            "online": seat.username in online,
            "is_dealer": idx == self.dealer_seat,
            "is_sb": bool(hand) and hand.get("sb_seat") == idx,
            "is_bb": bool(hand) and hand.get("bb_seat") == idx,
            "is_actor": bool(hand) and hand.get("actor") == idx,
        }

    def _me(self, idx) -> dict:
        """当前玩家的行动选项（前端据此画按钮与加注滑块）。"""
        if idx is None:
            return {"seated": False, "seat": None}
        seat = self.seats[idx]
        hand = self.hand
        can_act = (bool(hand) and hand["actor"] == idx and self.phase in STREETS
                   and seat.can_act() and not hand.get("runout"))
        top = self._top_bet() if can_act else 0
        to_call = max(0, top - seat.street_bet) if can_act else 0
        max_to = seat.street_bet + seat.stack
        last_raise = hand["last_raise"] if hand else self.big_blind
        can_raise = can_act and max_to > top and self._can_raise(idx, top)
        min_to = min(top + last_raise, max_to) if can_raise else 0
        return {
            "seated": True,
            "seat": idx,
            "username": seat.username,
            "stack": seat.stack,
            "street_bet": seat.street_bet,
            "invested": seat.invested,
            "cards": [str(c) for c in seat.hole],
            "folded": seat.folded,
            "all_in": seat.all_in,
            "in_hand": seat.in_hand(),
            "leaving": seat.leaving,
            "is_actor": bool(hand) and hand.get("actor") == idx,
            "can_act": can_act,
            "to_call": to_call,
            "can_check": can_act and to_call == 0,
            "can_call": can_act and to_call > 0,
            "can_raise": can_raise,
            "can_all_in": can_act and (can_raise or max_to <= top),
            "min_raise_to": min_to,
            "max_raise_to": max_to,
            "short_all_in": can_raise and max_to < top + last_raise,
        }

    def state(self, username=None, at=None) -> dict:
        """轮询下发的完整房间状态（username 非空时顺带把自己标为在线）。"""
        at = now() if at is None else at
        if username:
            self.seen[username] = at
        online = self.online(at)
        idx = self.player_seat(username) if username else None
        hand = self.hand
        view = {
            "rid": self.rid,
            "name": self.name,
            "small_blind": self.small_blind,
            "big_blind": self.big_blind,
            "min_buyin": config.POKER_MIN_BUYIN,
            "max_buyin": config.POKER_MAX_BUYIN,
            "buyin_step": config.POKER_BUYIN_STEP,
            "max_seats": config.POKER_MAX_SEATS,
            "seats_taken": self.seats_taken(),
            "phase": self.phase,
            "phase_name": PHASE_NAMES.get(self.phase, self.phase),
            "hand_no": self.hand_no,
            "pot": self.pot_size(),
            "board": [str(c) for c in hand["board"]] if hand else [],
            "dealer_seat": self.dealer_seat if self.dealer_seat >= 0 else None,
            "sb_seat": hand.get("sb_seat") if hand else None,
            "bb_seat": hand.get("bb_seat") if hand else None,
            "actor_seat": hand.get("actor") if hand else None,
            "actor": (self.seats[hand["actor"]].username
                      if hand and hand.get("actor") is not None else None),
            "runout": bool(hand and hand.get("runout")),
            "seconds_left": self.seconds_left(at),
            "action_seconds": config.POKER_ACTION_SECONDS,
            "online": len(online),
            "seats": [self.seat_view(i, username, online, at)
                      for i, s in enumerate(self.seats) if s is not None],
            "me": self._me(idx),
            "log": list(self.log[-20:]),
            "last_move": hand.get("last_move") if hand else None,
            "last_result": self.last_result,
            "history": list(self.history[:config.POKER_HISTORY_LIMIT]),
            "rules": ROOM_RULES,
        }
        return {"ok": True, "room": view}

class RoomManager:
    """房间注册表 + 状态机推进器。

    线程模型与 TableManager 相同：所有改状态的操作都在 concurrency.state_lock 内完成
    （与单人玩法、多人牌桌共用同一把锁，避免积分交错）。
    """

    def __init__(self):
        self._rooms = {}
        self._lock = threading.RLock()      # 只保护 _rooms 字典本身
        self._thread = None
        self._stop = threading.Event()

    # ---------------- 建房间与查询 ----------------
    def ensure_rooms(self) -> dict:
        """按 config 创建房间（已存在则保留现场，重启不会丢掉桌上一手）。"""
        at = now()
        with self._lock:
            if config.POKER_ROOM_ID not in self._rooms:
                self._rooms[config.POKER_ROOM_ID] = PokerRoom(config.POKER_ROOM_ID, at)
            return dict(self._rooms)

    def get(self, rid: str):
        """取房间；不存在返回 None。"""
        return self.ensure_rooms().get(rid)

    def require(self, rid: str) -> PokerRoom:
        room = self.get(rid)
        if room is None:
            raise RoomError(f"没有这个房间：{rid}")
        return room

    def lobby(self) -> list:
        """房间大厅：每桌的轻量摘要（供 /api/rooms 与前端菜单展示）。"""
        at = now()
        rows = []
        for rid, room in self._all_rooms().items():
            rows.append({
                "rid": rid,
                "name": room.name,
                "small_blind": room.small_blind,
                "big_blind": room.big_blind,
                "min_buyin": config.POKER_MIN_BUYIN,
                "max_buyin": config.POKER_MAX_BUYIN,
                "buyin_step": config.POKER_BUYIN_STEP,
                "max_seats": config.POKER_MAX_SEATS,
                "seats_taken": room.seats_taken(),
                "phase": room.phase,
                "phase_name": PHASE_NAMES.get(room.phase, room.phase),
                "hand_no": room.hand_no,
                "pot": room.pot_size(),
                "online": len(room.online(at)),
            })
        return rows

    # ---------------- 玩家动作（对外接口，内部加锁） ----------------
    def has_seat(self, rid: str, username: str) -> bool:
        room = self.get(rid)
        with state_lock:
            return room is not None and room.player_seat(username) is not None

    def state(self, rid: str, username=None) -> dict:
        room = self.require(rid)
        with state_lock:
            return room.state(username)

    def sit(self, rid: str, username: str, buyin) -> dict:
        room = self.require(rid)
        with state_lock:
            at = now()
            room.sit(username, buyin, at)
            return room.state(username, at)

    def stand_up(self, rid: str, username: str) -> int:
        room = self.require(rid)
        with state_lock:
            return room.stand_up(username, now())

    def act(self, rid: str, username: str, action: str, amount=None) -> dict:
        room = self.require(rid)
        with state_lock:
            at = now()
            room.act(username, action, amount, at)
            return room.state(username, at)

    def leave(self, username: str) -> int:
        """登出：把该玩家在所有房间的筹码兑现回积分（**退款**）。返回退回总额。

        若他正参与一手，则先弃牌、本手结束后再兑现（房间 tick 会自动完成）。
        """
        total = 0
        for room in self._all_rooms().values():
            with state_lock:
                if room.player_seat(username) is None:
                    continue
                try:
                    total += room.stand_up(username, now())
                except RoomError:
                    continue
        return total

    def drop_player(self, username: str) -> int:
        """重置 / 删号：丢弃座位与筹码（**不退款**），防止"重置后兑现"套现。

        与 tables.drop_player_bets 的口径一致。返回被丢弃的筹码总额。
        """
        total = 0
        for room in self._all_rooms().values():
            with state_lock:
                total += room.discard(username)
        return total

    # ---------------- 状态推进 ----------------
    def tick(self, at: float = None) -> None:
        """推进所有房间的状态机（线程安全；测试可传入受控时间）。"""
        at = now() if at is None else at
        for room in self._all_rooms().values():
            try:
                with state_lock:
                    room.tick(at)
            except Exception:               # 单桌异常不能拖垮其他房间与后台线程
                traceback.print_exc()

    # ---------------- 后台推进线程 ----------------
    def start(self) -> None:
        """启动后台推进线程（幂等；守护线程，随进程退出）。"""
        self.ensure_rooms()
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="casino-poker-room", daemon=True)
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
    def _all_rooms(self) -> dict:
        return self.ensure_rooms()

    def reset_for_testing(self) -> None:
        """清空所有房间（fixture 用；后台线程仍在，但会按需重建房间）。"""
        with self._lock:
            self._rooms = {}


manager = RoomManager()
