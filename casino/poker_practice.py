"""Private, in-memory Hold'em practice tables with isolated simulation inputs."""
from contextlib import contextmanager
from secrets import token_hex
from threading import BoundedSemaphore, Lock
from time import monotonic

from . import poker_strategy, poker_wallet
from .rng import RNG
from .rooms import PokerRoom, RoomError, Seat, STREETS, now

_IDLE_SECONDS = 45 * 60
_MAX_TABLES = 96
_PRACTICE_NAME = "德州扑克 · 人机练习桌"
PRACTICE_BIG_BLINDS = 100
RANK_PRIZES = {1: 10000, 2: 5000}


class PracticeError(RoomError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class PracticeRoom(PokerRoom):
    def __init__(self, username, bots, at, seed=None, simulation_seed=None, mode="practice"):
        super().__init__("holdem-practice", at, seed)
        self.name = _PRACTICE_NAME
        self.rake_percent = 0
        self.username = username
        self.mode = mode
        self.account_credits = None
        self.rank_order = {}
        self.prize = None
        self.reward_paid = False
        self.initial_blinds = self.small_blind, self.big_blind
        self.starting_stack = PRACTICE_BIG_BLINDS * self.big_blind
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

    @property
    def finished(self):
        return 0 in self.rank_order

    def _open_hand(self, at):
        self.hand_stacks = [seat.stack for seat in self.seats]
        super()._open_hand(at)

    def _showdown(self, at):
        super()._showdown(at)
        if self.mode != "ranked":
            return
        eliminated = [i for i, seat in enumerate(self.seats) if seat.stack == 0 and i not in self.rank_order]
        # Simultaneous busts: a bigger stack at the start of the hand ranks
        # higher. For equal stacks, use the table's clockwise award order.
        eliminated.sort(key=lambda i: (self.hand_stacks[i], -((i - self.dealer_seat - 1) % len(self.seats))))
        for i in eliminated:
            self.rank_order[i] = len(self.seats) - len(self.rank_order)
        if len(self.rank_order) == len(self.seats) - 1:
            winner = next(i for i in range(len(self.seats)) if i not in self.rank_order)
            self.rank_order[winner] = 1
        if self.finished:
            self.prize = RANK_PRIZES.get(self.rank_order[0], 0)

    def refundable(self):
        human = self.seats[0]
        if self.phase not in STREETS:
            return human.stack
        return human.stack + max(0, human.street_bet - max(seat.street_bet for seat in self.seats[1:]))

    def sync_wallet(self):
        if self.mode == "cash":
            self.account_credits = poker_wallet.sync_cash(self.username, self.id, self.refundable())
        elif self.mode == "ranked" and not self.reward_paid:
            if self.finished:
                self.account_credits = poker_wallet.award_rank(self.username, self.id, self.prize)
                self.reward_paid = True
            else:
                self.account_credits = poker_wallet.check_rank(self.username, self.id)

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
            big_blind=self.big_blind,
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
        if self.phase != "showdown" or self.seats[0].stack == 0 or self.finished:
            raise PracticeError("当前不能开始下一手。", 409)
        self._finish_hand(at)
        if self.mode == "ranked":
            multiplier = 2 ** min(self.hand_no // 5, 5)
            self.small_blind, self.big_blind = (blind * multiplier for blind in self.initial_blinds)
        else:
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
            "can_start_next": self.phase == "showdown" and self.seats[0].stack > 0 and not self.finished,
            "busted": self.phase == "showdown" and self.seats[0].stack == 0,
            "rules": [],
            "mode": self.mode,
            "account_credits": self.account_credits,
            "cashout": self.refundable() if self.mode == "cash" else None,
        })
        if self.mode == "ranked":
            in_play = self.phase in STREETS
            standings = [
                {"username": seat.username, "stack": seat.stack + (seat.invested if in_play else 0),
                 "rank": self.rank_order.get(i)}
                for i, seat in enumerate(self.seats)
            ]
            standings.sort(key=lambda row: (row["rank"] is not None and row["rank"] != 1,
                                            row["rank"] or 0, -row["stack"]))
            view["ranked"] = {
                "finished": self.finished, "rank": self.rank_order.get(0), "prize": self.prize,
                "remaining": len(self.seats) - sum(seat.stack == 0 for seat in self.seats) if self.phase == "showdown"
                else len(self.seats) - len(self.rank_order),
                "standings": standings,
            }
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

    def has_table(self, owner):
        with self.lock:
            self._expire()
            return owner in self.tables

    def start(self, owner, username, bots, mode="practice", *, replace_turn=None):
        if type(bots) is not int or not 3 <= bots <= 5:
            raise PracticeError("请选择 3 至 5 个电脑。")
        if mode not in ("practice", "cash", "ranked"):
            raise PracticeError("请选择有效的练习桌模式。")
        with self.lock:
            self._expire()
            previous = self.tables.get(owner)
            if replace_turn is not None and previous is None:
                raise PracticeError("牌局已更新，请查看最新回合。", 409)
            if previous is not None and (replace_turn is None or previous.mode != "practice"):
                raise PracticeError("请先结束当前练习桌。", 409)
            if previous is None and len(self.tables) >= _MAX_TABLES:
                raise PracticeError("练习桌暂时已满，请稍后再试。", 503)
            if previous is not None and not previous.lock.acquire(blocking=False):
                raise PracticeError("牌桌正在计算，请稍后再试。", 429)
            try:
                if previous is not None:
                    previous.verify_turn(replace_turn)
                at = now()
                table = PracticeRoom(username, bots, at, mode=mode)
                if mode != "practice":
                    buyin = table.starting_stack if mode == "cash" else 0
                    table.account_credits = poker_wallet.open_wallet(username, table.id, mode, buyin)
                else:
                    poker_wallet.close_wallet(username)
                self.tables[owner] = table
                return table.view(at)
            finally:
                if previous is not None:
                    previous.lock.release()

    def hint(self, owner, turn):
        with self.table(owner) as table:
            if table is None:
                raise PracticeError("请先开一张练习桌。", 409)
            table.verify_turn(turn)
            if table.hint_cache is not None:
                return table.hint_cache
            decision, seed = table.decision(0), table.hint_rng.randint(0, 2**64 - 1)

        # Release the table lock during sampling so the player can keep acting.
        with self.calculation():
            hint = poker_strategy.estimate_hint(decision, seed)
            with self.table(owner) as current:
                if current is not table:
                    raise PracticeError("牌局已更新，请查看最新回合。", 409)
                current.verify_turn(turn)
                current.hint_cache = hint
        return hint

    @contextmanager
    def table(self, owner, username=None):
        with self.lock:
            self._expire()
            table = self.tables.get(owner)
            if table is None and username is not None:
                poker_wallet.close_wallet(username)
            if table is not None:
                if not table.lock.acquire(blocking=False):
                    raise PracticeError("牌桌正在计算，请稍后再试。", 429)
                table.last_used = monotonic()
        try:
            if table is not None:
                try:
                    table.sync_wallet()
                except poker_wallet.WalletClosed:
                    with self.lock:
                        del self.tables[owner]
                    table.lock.release()
                    table = None
            yield table
        finally:
            if table is not None:
                table.lock.release()

    def close(self, owner, turn):
        with self.lock:
            self._expire()
            table = self.tables.get(owner)
            if table is None:
                return 0
            if not table.lock.acquire(blocking=False):
                raise PracticeError("牌桌正在计算，请稍后再试。", 429)
            try:
                table.verify_turn(turn)
                refunded = 0
                if table.mode != "practice":
                    if table.mode == "cash":
                        try:
                            table.sync_wallet()
                        except poker_wallet.WalletClosed:
                            pass
                    refunded = poker_wallet.close_wallet(table.username, table.id)
                del self.tables[owner]
                return refunded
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
