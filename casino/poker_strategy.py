"""Practice-table decisions from a seat's visible information only."""
from collections import Counter
from dataclasses import dataclass
from random import Random

from .cards import Card, RANKS, SUITS
from .rooms import split_pots


@dataclass(frozen=True)
class PublicSeat:
    number: int
    stack: int
    invested: int
    street_bet: int
    live: bool
    aggression: int


@dataclass(frozen=True)
class Decision:
    """Immutable actor view. Cards are copied as (rank, suit) values."""

    actor: int
    dealer: int
    seats_total: int
    hole: tuple
    board: tuple
    seats: tuple[PublicSeat, ...]
    to_call: int
    last_raise: int
    min_raise_to: int
    max_raise_to: int
    can_raise: bool
    big_blind: int = 40


_DECK = tuple(Card(rank, suit) for rank in RANKS for suit in SUITS)
_CARDS = {(card.rank, card.suit): card for card in _DECK}
BOT_SAMPLES = 280
HINT_SAMPLES = 900


def _high(card):
    return 14 if card.value == 1 else card.value


def _straight(values):
    values = set(values)
    if 14 in values:
        values.add(1)
    run = length = 0
    for rank in sorted(values, reverse=True):
        if rank != run - length:
            run, length = rank, 0
        length += 1
        if length == 5:
            return run
    return 0


def _showdown_score(cards):
    """Best five-card score from five to seven cards, in the table's format."""
    ranks = Counter(map(_high, cards))
    ordered = sorted(ranks, reverse=True)
    suits = Counter(card.suit for card in cards)
    flush_suit, count = suits.most_common(1)[0]
    flush = sorted((_high(card) for card in cards if card.suit == flush_suit), reverse=True) if count >= 5 else []
    if flush and (straight_flush := _straight(flush)):
        return 8, straight_flush
    if quads := next((rank for rank in ordered if ranks[rank] == 4), None):
        return 7, (quads,) * 4 + (next(rank for rank in ordered if rank != quads),)
    trips = next((rank for rank in ordered if ranks[rank] >= 3), None)
    pairs = [rank for rank in ordered if ranks[rank] >= 2]
    if trips is not None and (pair := next((rank for rank in pairs if rank != trips), None)):
        return 6, (trips,) * 3 + (pair,) * 2
    if flush:
        return 5, tuple(flush[:5])
    if straight := _straight(ordered):
        return 4, straight
    if trips is not None:
        return 3, (trips,) * 3 + tuple([rank for rank in ordered if rank != trips][:2])
    if len(pairs) >= 2:
        first, second = pairs[:2]
        return 2, (first, first, second, second, next(rank for rank in ordered if rank not in (first, second)))
    if pairs:
        pair = pairs[0]
        return 1, (pair, pair) + tuple([rank for rank in ordered if rank != pair][:3])
    return 0, tuple(ordered[:5])


def _starting_strength(hole):
    high, low = sorted(map(_high, hole), reverse=True)
    if low == high:
        return .44 + high / 28
    suited = hole[0].suit == hole[1].suit
    return (high - 2) / 31 + (low - 2) / 49 + .09 * suited + .08 * (high - low <= 2)


def _visible_strength(hole, board):
    start = _starting_strength(hole)
    if not board:
        return start
    score = _showdown_score((*hole, *board))
    # A made hand carries more information after the flop, but kickers and
    # starting cards still affect the response on paired boards.
    category = (.14, .37, .56, .66, .77, .84, .91, .96, .99)[score[0]]
    return min(.995, category + .19 * start)


def _samples(view, seed, count, responses):
    rng = Random(seed)
    own = tuple(_CARDS[card] for card in view.hole)
    board = tuple(_CARDS[card] for card in view.board)
    unavailable = set(own + board)
    unknown = [card for card in _DECK if card not in unavailable]
    opponents = [seat for seat in view.seats if seat.live and seat.number != view.actor]
    first = view.dealer + (1 if board else 3)
    pressures = [seat.aggression * (.26 + .06 * (1 - (seat.number - first) % view.seats_total
                                                 / (view.seats_total - 1))) for seat in opponents]
    missing = 5 - len(board)
    for _ in range(count):
        drawn = rng.sample(unknown, 2 * len(opponents) + missing)
        runout = (*board, *drawn[2 * len(opponents):])
        scores = {view.actor: _showdown_score((*own, *runout))}
        strengths, response_draws = {}, {}
        weight = 1.0
        for i, seat in enumerate(opponents):
            hole = drawn[2 * i:2 * i + 2]
            strength = _visible_strength(hole, board) if responses or seat.aggression else 0
            # Importance weighting preserves a jointly compatible deal, including blockers.
            weight *= 1 + pressures[i] * (2 * strength - 1)
            scores[seat.number] = _showdown_score((*hole, *runout))
            if responses:
                strengths[seat.number] = strength
                response_draws[seat.number] = rng.random()
        yield scores, weight, strengths, response_draws


def _projection(seats, payments, live):
    """Close the hypothetical street with the real table's refund and side-pot rules."""
    bets = {seat.number: seat.street_bet + payments.get(seat.number, 0) for seat in seats}
    contributions = {seat.number: seat.invested + payments.get(seat.number, 0) for seat in seats}
    highest = sorted(bets, key=bets.get, reverse=True)
    lead, second = highest[:2]
    refund = bets[lead] - bets[second]
    contributions[lead] -= refund
    return split_pots(contributions, live), (lead, refund)


def _returns(view, pots, scores):
    total = 0
    for amount, eligible in pots:
        if view.actor not in eligible:
            continue
        if len(eligible) == 1:
            total += amount
            continue
        top = max(scores[number] for number in eligible)
        if scores[view.actor] != top:
            continue
        winners = sorted((number for number in eligible if scores[number] == top),
                         key=lambda number: (number - view.dealer - 1) % view.seats_total)
        share, extra = divmod(amount, len(winners))
        total += share + (winners.index(view.actor) < extra)
    return total


def _call_model(view):
    actor = next(seat for seat in view.seats if seat.number == view.actor)
    payment = min(view.to_call, actor.stack)
    # Other seats retain their observed contributions. The projection is a
    # checkdown at these commitments; it does not price later betting.
    pots, (refunded, refund) = _projection(view.seats, {view.actor: payment},
                                           [seat.number for seat in view.seats if seat.live])
    actor_refund = refund if refunded == view.actor else 0
    eligible = [(amount, seats) for amount, seats in pots if view.actor in seats]
    return actor, payment - actor_refund, eligible


def _estimate(view, samples):
    _, cost, pots = _call_model(view)
    weights = win = tie = expected = share = 0.0
    for scores, weight, _, _ in samples:
        best = max(scores.values())
        if scores[view.actor] == best:
            winners = sum(score == best for score in scores.values())
            if winners == 1:
                win += weight
                share += weight
            else:
                tie += weight
                share += weight / winners
        weights += weight
        expected += weight * _returns(view, pots, scores)
    contestable = sum(amount for amount, _ in pots)
    expected /= weights
    return {
        "win": win / weights, "tie": tie / weights, "loss": max(0, 1 - (win + tie) / weights),
        "showdown_equity": share / weights,
        "pot_equity": expected / contestable if contestable else None,
        "expected_return": expected, "call_ev": expected - cost, "call_cost": cost,
        "contestable_pot": contestable, "eligible_pots": len(pots),
        "break_even": cost / contestable if cost and contestable else None,
    }


def estimate_hint(view, seed, count=HINT_SAMPLES):
    return {**_estimate(view, _samples(view, seed, count, False)), "samples": count}


def _respond(seat, wager_to, pot, strength, draw):
    cost = min(seat.stack, max(0, wager_to - seat.street_bet))
    odds = cost / (pot + cost)
    # These parameters define a simplified population model, not a fitted player model.
    cutoff = .28 + .82 * odds + .12 * (cost / seat.stack) - .06 * seat.aggression
    return strength + (draw - .5) * .32 >= cutoff


def _bet_value(view, actor, opponents, target, pot, samples, equity):
    top = max(seat.street_bet for seat in view.seats if seat.live)
    raise_by = max(view.last_raise, target - top)
    aggressive_pot = pot + target - actor.street_bet
    paid = target - actor.street_bet
    total = weights = 0.0
    for scores, weight, strengths, draws in samples:
        counter = next((seat for seat in opponents if target < view.max_raise_to
                        and target - top >= view.last_raise
                        and seat.stack > 0
                        and seat.street_bet + seat.stack >= target + raise_by
                        and strengths[seat.number] >= .78
                        and draws[seat.number] < .18), None)
        counter_to = target + raise_by if counter else target
        payments = {}
        live = [actor.number]
        actor_payment = min(actor.stack, counter_to - actor.street_bet)
        actor_calls = counter is None or actor_payment == paid or equity >= (
            (actor_payment - paid) / (aggressive_pot + 2 * (actor_payment - paid)) + .05
        )
        if not actor_calls:
            total -= weight * paid
            weights += weight
            continue
        payments[actor.number] = actor_payment
        for seat in opponents:
            if (seat.stack == 0 or seat is counter
                    or _respond(seat, counter_to, aggressive_pot, strengths[seat.number], draws[seat.number])):
                live.append(seat.number)
                payments[seat.number] = min(seat.stack, max(0, counter_to - seat.street_bet))
        pots, (refunded, refund) = _projection(view.seats, payments, live)
        total += weight * (_returns(view, pots, scores) + (refund if refunded == actor.number else 0) - actor_payment)
        weights += weight
    return total / weights


def _raise_targets(view, actor, opponents, pot):
    top = actor.street_bet + view.to_call
    effective = min(view.max_raise_to, max(seat.street_bet + seat.stack for seat in opponents))
    candidates = []
    if not view.board:
        if _starting_strength(tuple(_CARDS[card] for card in view.hole)) >= (.55 if top <= view.big_blind else .68):
            # Open around 2.5–3 BB; size reraises from the previous wager.
            candidates = [top * 5 // 2, top * 3]
        shove_depth = 12 * view.big_blind
    else:
        candidates = [top + (pot + view.to_call) // 2, top + (pot + view.to_call) * 3 // 4]
        shove_depth = max(10 * view.big_blind, pot + view.to_call)
    # Effective stack considers live opponents who can call. Leave oversized
    # bets out of the model instead of relying on its uncertain fold estimate.
    targets = set()
    for candidate in candidates:
        target = min(effective, max(view.min_raise_to, candidate))
        if view.min_raise_to <= target < effective:
            targets.add(target)
    if effective - actor.street_bet <= shove_depth and effective >= view.min_raise_to and (
            view.board or candidates):
        targets.add(effective)
    return sorted(targets)


def choose_action(view, seed, count=BOT_SAMPLES):
    samples = list(_samples(view, seed, count, view.can_raise))
    actor = next(seat for seat in view.seats if seat.number == view.actor)
    passive = _estimate(view, samples)
    choices = [(("call" if view.to_call else "check", None), passive["call_ev"]),
               (("fold", None), 0.0)]
    if view.can_raise:
        pot = sum(seat.invested for seat in view.seats)
        opponents = [seat for offset in range(1, view.seats_total)
                     for seat in view.seats if seat.live and seat.number == (actor.number + offset) % view.seats_total]
        targets = _raise_targets(view, actor, [seat for seat in opponents if seat.stack], pot)
        for target in targets:
            value = _bet_value(view, actor, opponents, target, pot, samples, passive["showdown_equity"])
            commitment = target - actor.street_bet - view.to_call
            model_margin = max(view.big_blind / 8, commitment * (.05 if not view.board else .035))
            choices.append((("raise", target), value - model_margin))
    return max(choices, key=lambda choice: choice[1])[0]
