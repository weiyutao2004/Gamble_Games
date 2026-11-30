from types import SimpleNamespace

import pytest

from casino.cards import Card
from casino.research import blackjack_sim, core
from casino.research.analytic import baccarat_bets, kelly_fraction, videopoker_hand_probabilities
from casino.research.kelly_experiment import experiment


def test_holdem_flop_equity_and_call_threshold(admin_client):
    result = admin_client.get("/api/research/holdem_equity", query_string={
        "hero": "As Kd", "opponent": "Qc Qh; Js Jh", "board": "2c 7d 9h",
        "pot": 150, "call": 50,
    })
    assert result.status_code == 200
    data = result.json["data"]
    assert data["total"] == 2 * 990
    assert data["wins"] + data["ties"] + data["losses"] == data["total"]
    assert data["equity"] == pytest.approx(sum(row["equity"] for row in data["by_hand"]) / 2)
    assert data["break_even"] == 0.25
    assert data["call_ev"] == pytest.approx(data["equity"] * 200 - 50)


def test_holdem_board_royal_splits_pot_and_invalid_input_is_rejected(admin_client):
    query = {"hero": "2c 3h", "opponent": "Kd Qd", "board": "As Ks Qs Js 10s", "pot": 150, "call": 50}
    result = admin_client.get("/api/research/holdem_equity", query_string=query)
    data = result.json["data"]
    assert (data["wins"], data["ties"], data["losses"]) == (0, 1, 0)
    assert data["equity"] == .5 and data["call_ev"] == 50
    for overrides in ({"opponent": "As 4d"}, {"opponent": "Kd Qd; Qd Kd"}, {"pot": 0, "call": 0}):
        invalid = admin_client.get("/api/research/holdem_equity", query_string={**query, **overrides})
        assert invalid.status_code == 400


def test_holdem_turn_with_one_winning_river(admin_client):
    data = admin_client.get("/api/research/holdem_equity", query_string={
        "hero": "A♠ K♠", "board": "Q♠ J♠ 2♦ 2♣", "opponent": "2♥ 2♠",
    }).json["data"]
    assert (data["wins"], data["ties"], data["losses"]) == (1, 0, 43)


def test_kelly_reproducibility_and_estimation_risk(admin_client):
    url = "/api/research/kelly_experiment?estimated_win=.52&actual_win=.50&rounds=8&paths=12&seed=123"
    data = admin_client.get(url).json["data"]
    assert data == admin_client.get(url).json["data"]
    assert data["actual_ev"] == 0
    strategies = {row["id"]: row for row in data["strategies"]}
    assert strategies["full"]["fraction"] == pytest.approx(.04)
    assert strategies["full"]["actual_log_growth"] < strategies["quarter"]["actual_log_growth"] < 0
    assert strategies["half"]["median_path"] == pytest.approx(strategies["fixed"]["median_path"])
    assert data["checkpoints"] == list(range(9))
    assert admin_client.get("/api/research/kelly_experiment?actual_win=.7&actual_push=.4").status_code == 400


def test_kelly_pushes_losses_and_bets_above_full_kelly():
    all_pushes = experiment(.6, 0, 1, 1000, .02, 10, 3, seed=4, actual_push=1)
    assert all(row["terminal_p05"] == 1000 and row["drawdown_p95"] == 0 for row in all_pushes["strategies"])
    all_losses = experiment(1, 0, 1, 1000, 1, 10, 3, seed=4)
    full = next(row for row in all_losses["strategies"] if row["id"] == "full")
    assert full["terminal_median"] == 0
    assert full["below_half_probability"] == 1
    assert full["actual_log_growth"] is None
    assert kelly_fraction(.4, 1)["kelly_full"] == 0
    result = experiment(.75, .75, 1, 1000, .6, 10, 3, seed=4)
    fixed, full = result["strategies"][:2]
    assert fixed["fraction"] > full["fraction"]
    assert 0 < fixed["actual_log_growth"] < full["actual_log_growth"]


def test_losing_streaks_stop_on_push_and_include_boundaries(monkeypatch):
    class MockGame:
        def __init__(self, seed=None):
            self.outcomes = iter([0, 10, 0])

        def play(self, bet, options):
            return SimpleNamespace(amount=next(self.outcomes), won=False)

    monkeypatch.setattr(core, "get_registry", lambda: {"example": MockGame()})
    data = core.streaks("example", n=3, seed=2)
    assert data["losses"] == 2
    assert data["histogram"] == {"1": 2}
    assert data["expected_counts"]["1"] == pytest.approx(14 / 27)


def test_blackjack_paired_orders_and_dealer_natural(monkeypatch):
    orders = []

    def capture_order(strategy, deck, bet):
        orders.append(tuple(deck.cards))
        deck.draw(5)
        return False, False, False, 0, bet

    with monkeypatch.context() as patch:
        patch.setattr(blackjack_sim, "_play_round", capture_order)
        blackjack_sim.compare_strategies(n=2, seed="123")
    assert len(set(orders[:4])) == len(set(orders[4:])) == 1
    assert orders[0] != orders[4]

    # Player doubles 11 against a ten, then loses both stakes to the dealer's natural.
    cards = [Card(rank, "♠") for rank in ("5", "6", "K", "A", "10")]
    deck = blackjack_sim.Deck()
    deck.cards = list(reversed(cards))
    assert blackjack_sim._play_round("basic", deck) == (False, False, False, 0, 20)


def test_analytic_baccarat_and_video_poker_returns():
    banker = baccarat_bets()[1]
    assert banker["house_edge_pct"] == "1.06%"
    video_poker = videopoker_hand_probabilities()
    assert sum(hand["rtp_contribution"] for hand in video_poker["hands"]) == pytest.approx(
        video_poker["all_discard_rtp"], abs=1e-6,
    )


def test_monte_carlo_path_ends_on_the_requested_round():
    data = core.simulate("roulette", {"kind": "color", "value": "red"}, n=501, seed=42)
    assert data["path"][-1] == (2 * data["wins"] - 501) * 10
