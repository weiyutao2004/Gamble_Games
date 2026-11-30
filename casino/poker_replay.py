"""Compact snapshots of completed Hold'em hands, with per-viewer card access."""
from dataclasses import dataclass
from secrets import token_hex

from . import users

_REPLAY_SECRET = token_hex()
_MAX_FRAMES = 160
_BOARD_PHASE = {0: "preflop", 3: "flop", 4: "turn", 5: "river"}


def _cards(cards):
    return tuple((card.rank, card.suit) for card in cards)


def _labels(cards):
    return [rank + suit for rank, suit in cards]


@dataclass(frozen=True, slots=True)
class ReplaySeat:
    stack: int
    street_bet: int
    invested: int
    folded: bool
    all_in: bool
    action: str
    aggression: int


@dataclass(frozen=True, slots=True)
class ReplayFrame:
    phase: str
    board: tuple
    pot: int
    actor: int | None
    seats: tuple
    move: dict | None
    to_call: int
    runout: bool


class HandReplay:
    def __init__(self, room, ready):
        hand = room.hand
        self.key = token_hex(8)
        self.number = room.hand_no
        self.dealer = room.dealer_seat
        self.small_blind_seat = hand["sb_seat"]
        self.big_blind_seat = hand["bb_seat"]
        self.blinds = room.small_blind, room.big_blind
        self.capacity = len(room.seats)
        self.participants = {i: room.seats[i].username for i in ready}
        self.private = {
            username: (identity, i, _cards(room.seats[i].hole))
            for i, username in self.participants.items()
            if (identity := users.session_marker(username, _REPLAY_SECRET))
        }
        self.frames = []
        self.result = None
        self.truncated = False
        self._last_move = None

    def capture(self, room, between_turns=False):
        hand = room.hand
        last = self.frames[-1] if self.frames else None
        phase = room.phase
        if hand["runout"] and phase != "showdown":
            phase = _BOARD_PHASE[len(hand["board"])]
        actor = hand["actor"] if not (between_turns or hand["runout"] or phase == "showdown") else None
        move = hand.get("last_move")
        new_move = move if move is not self._last_move else None
        self._last_move = move
        rows = []
        previous_top = max((seat.street_bet for seat in last.seats if seat and not seat.folded), default=0) if last else 0
        for i in range(len(room.seats)):
            seat = room.seats[i]
            if seat is None or seat.username != self.participants.get(i):
                rows.append(None)
                continue
            previous = last.seats[i] if last else None
            aggression = previous.aggression if previous else 0
            if new_move and new_move["username"] == seat.username and (
                    new_move["action"] in ("bet", "raise")
                    or (new_move["action"] == "allin" and seat.street_bet > previous_top)):
                aggression = min(2, aggression + 1)
            row = ReplaySeat(seat.stack, seat.street_bet, seat.invested, seat.folded,
                             seat.all_in, seat.last_action, aggression)
            rows.append(previous if previous == row else row)
        to_call = room._me(actor)["to_call"] if actor is not None else 0
        board = last.board if last and len(last.board) == len(hand["board"]) else _cards(hand["board"])
        frame = ReplayFrame(phase, board, room.pot_size(), actor, tuple(rows), new_move, to_call, hand["runout"])
        if frame == last:
            return
        self.frames.append(frame)
        if len(self.frames) > _MAX_FRAMES:
            # Keep the first and last frame of every street and all later actions.
            duplicate_phase = next(i for i in range(1, len(self.frames) - 1)
                                   if self.frames[i-1].phase == self.frames[i].phase == self.frames[i+1].phase)
            del self.frames[duplicate_phase]
            self.truncated = True

    def _own_cards(self, username):
        private = self.private.get(username)
        if private and users.session_marker(username, _REPLAY_SECRET) == private[0]:
            return private[1], private[2]
        return None, ()

    def view(self, username):
        from .rooms import PHASE_NAMES

        own_seat, cards = self._own_cards(username)
        frames = []
        for frame in self.frames:
            own_turn = own_seat is not None and own_seat == frame.actor
            frames.append({
                "phase": frame.phase, "phase_name": PHASE_NAMES[frame.phase],
                "actor": frame.actor, "board": _labels(frame.board), "pot": frame.pot, "last_move": frame.move,
                "can_estimate": own_turn and frame.to_call > 0, "to_call": frame.to_call, "runout": frame.runout,
                "seats": [
                    {"seat": i, "username": self.participants[i], "stack": seat.stack,
                     "street_bet": seat.street_bet, "invested": seat.invested,
                     "folded": seat.folded, "all_in": seat.all_in, "last_action": seat.action,
                     "in_hand": not seat.folded, "online": True, "is_actor": frame.actor == i,
                     "is_dealer": self.dealer == i, "is_sb": self.small_blind_seat == i,
                     "is_bb": self.big_blind_seat == i}
                    for i, seat in enumerate(frame.seats) if seat is not None
                ],
            })
        return {"hand_no": self.number, "key": self.key, "max_seats": self.capacity, "blinds": self.blinds,
                "me": {"seat": own_seat, "seated": own_seat is not None, "cards": _labels(cards)},
                "frames": frames, "result": self.result, "truncated": self.truncated}

    def decision(self, username, step):
        from .poker_strategy import Decision, PublicSeat

        own_seat, cards = self._own_cards(username)
        if own_seat is None or not 0 <= step < len(self.frames):
            return None
        frame = self.frames[step]
        if frame.actor != own_seat or not frame.to_call:
            return None
        return Decision(
            actor=own_seat, dealer=self.dealer, seats_total=self.capacity, hole=cards, board=frame.board,
            seats=tuple(PublicSeat(i, seat.stack, seat.invested, seat.street_bet, not seat.folded, seat.aggression)
                        for i, seat in enumerate(frame.seats) if seat is not None),
            big_blind=self.blinds[1], to_call=frame.to_call, last_raise=0,
            min_raise_to=0, max_raise_to=0, can_raise=False,
        )
