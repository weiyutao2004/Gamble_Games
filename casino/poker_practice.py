"""Private, in-memory Hold'em practice tables with isolated simulation inputs."""
from contextlib import contextmanager
from secrets import token_hex
from threading import BoundedSemaphore, Lock
from time import monotonic

from . import poker_strategy
from .rng import RNG
from .rooms import PokerRoom, RoomError, Seat, STREETS, now

_IDLE_SECONDS = 45 * 60
_MAX_TABLES = 96
_PRACTICE_NAME = "德州扑克 · 人机练习桌"


class PracticeError(RoomError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class PracticeRoom(PokerRoom):
    def __init__(self, username, bots, at, seed=None, simulation_seed=None):
        super().__init__("holdem-practice", at, seed)
        self.name = _PRACTICE_NAME
        self.rake_percent = 0
        self.username = username
        self.starting_stack = 100 * self.big_blind
        self.seats = [Seat(username, self.starting_stack)]
        self.seats.extend(Seat(f"CPU {i}", self.starting_stack) for i in range(1, bots + 1))
        self.id = token_hex(8)
        self.revision = 0
        self.lock = Lock()
        self.last_used = monotonic()
        # Analysis randomness has no relationship to the deck or other simulated turns.
        self.bot_rng = RNG(simulation_seed)
        self.hint_rng = RNG(simulation_seed)
        self.hint_cache = None
        self.aggression = {}
        self._open_hand(at)

    @property
    def turn(self):
        return f"{self.id}-{self.revision}"

    @property
    def bot_turn(self):
        return (self.phase in STREETS and not self.hand["runout"] and self.hand["actor"] not in (0, None))

    def _record_result(self, seat, returned):
        """Practice chips and results stay at this table."""

    def _changed(self):
        self.revision += 1
        self.hint_cache = None

    def act(self, username, action, amount, at):
        idx = self.player_seat(username)
        phase = self.phase
        action = str(action or "").strip().lower()
        if action in ("bet", "raise") and type(amount) is not int:
            raise RoomError("请指定加注金额")
        raised = action in ("bet", "raise") or (
            action == "allin" and idx is not None and self.seats[idx].stack + self.seats[idx].street_bet > self._top_bet()
        )
        super().act(username, action, amount, at)
        if raised:
            key = (idx, phase)
            self.aggression[key] = min(2, self.aggression.get(key, 0) + 1)
        self._changed()

    def decision(self, idx):
        moves = self._me(idx)
        if not moves["can_act"]:
            raise PracticeError("请在自己的回合查看概率。", 409)

        def visible(cards):
            return tuple((card.rank, card.suit) for card in cards)

        seats = tuple(poker_strategy.PublicSeat(
            number=i, stack=seat.stack, invested=seat.invested, street_bet=seat.street_bet,
            live=seat.in_hand(), aggression=min(2, sum(self.aggression.get((i, stage), 0) for stage in STREETS)),
        ) for i, seat in enumerate(self.seats))
        # Only the acting seat's cards and the dealt public board cross this boundary.
        return poker_strategy.Decision(
            actor=idx, dealer=self.dealer_seat, seats_total=len(self.seats),
            hole=visible(self.seats[idx].hole), board=visible(self.hand["board"]),
            seats=seats, to_call=moves["to_call"],
            last_raise=self.hand["last_raise"],
            min_raise_to=moves["min_raise_to"], max_raise_to=moves["max_raise_to"], can_raise=moves["can_raise"],
        )

    def advance(self, at):
        if not self.hand or self.phase not in STREETS:
            return
        if self.hand["runout"]:
            if at >= self.deadline:
                self._deal_runout_street(at)
                self._changed()
            return
        idx = self.hand["actor"]
        if idx is not None and idx > 0:
            action, amount = poker_strategy.choose_action(self.decision(idx), self.bot_rng.randint(0, 2**64 - 1))
            self.act(self.seats[idx].username, action, amount, at)

    def next_hand(self, at):
        if self.phase != "showdown" or self.seats[0].stack == 0:
            raise PracticeError("当前不能开始下一手。", 409)
        self._finish_hand(at)
        for seat in self.seats[1:]:
            if seat.stack == 0:
                seat.stack = self.starting_stack
        self.aggression.clear()
        self._open_hand(at)
        self._changed()

    def view(self, at):
        view = self.state(self.username, at)["room"]
        view.update({
            "max_seats": len(self.seats),
            "turn": self.turn,
            "needs_advance": self.bot_turn or (self.phase in STREETS and self.hand["runout"]),
            "can_start_next": self.phase == "showdown" and self.seats[0].stack > 0,
            "busted": self.phase == "showdown" and self.seats[0].stack == 0,
            "rules": [],
        })
        for seat in view["seats"]:
            seat["online"] = True
            if self.phase == "showdown":
                seat["is_actor"] = False
        if self.phase == "showdown":
            view.update(actor=None, actor_seat=None)
            view["me"]["is_actor"] = False
        return view

    def verify_turn(self, expected):
        if expected != self.turn:
            raise PracticeError("牌局已更新，请查看最新回合。", 409)

    def hint(self):
        if self.hint_cache is None:
            self.hint_cache = poker_strategy.estimate_hint(self.decision(0), self.hint_rng.randint(0, 2**64 - 1))
        return self.hint_cache


class PracticeTables:
    def __init__(self):
        self.tables = {}
        self.lock = Lock()
        self.compute = BoundedSemaphore(1)

    def _expire(self):
        cutoff = monotonic() - _IDLE_SECONDS
        for owner, table in list(self.tables.items()):
            if table.last_used < cutoff and not table.lock.locked():
                del self.tables[owner]

    def start(self, owner, username, bots):
        if type(bots) is not int or not 3 <= bots <= 5:
            raise PracticeError("请选择 3 至 5 个电脑。")
        with self.lock:
            self._expire()
            if owner in self.tables:
                raise PracticeError("请先结束当前练习桌。", 409)
            if len(self.tables) >= _MAX_TABLES:
                raise PracticeError("练习桌暂时已满，请稍后再试。", 503)
            at = now()
            table = PracticeRoom(username, bots, at)
            self.tables[owner] = table
            return table.view(at)

    @contextmanager
    def table(self, owner):
        with self.lock:
            self._expire()
            table = self.tables.get(owner)
            if table is not None:
                if not table.lock.acquire(blocking=False):
                    raise PracticeError("牌桌正在计算，请稍后再试。", 429)
                table.last_used = monotonic()
        try:
            yield table
        finally:
            if table is not None:
                table.lock.release()

    def close(self, owner, turn):
        with self.lock:
            self._expire()
            table = self.tables.get(owner)
            if table is None:
                return
            if not table.lock.acquire(blocking=False):
                raise PracticeError("牌桌正在计算，请稍后再试。", 429)
            try:
                table.verify_turn(turn)
                del self.tables[owner]
            finally:
                table.lock.release()

    @contextmanager
    def calculation(self):
        if not self.compute.acquire(blocking=False):
            raise PracticeError("牌桌正在计算，请稍后再试。", 429)
        try:
            yield
        finally:
            self.compute.release()
