from itertools import combinations
from math import comb, perm

import pytest

from casino.games.videopoker import payoff_for_hand
from casino.research.baccarat_compare import outcome_counts
from casino.research.hand_decisions import video_poker_holds
from casino.research.holdem_draws import holdem_draw_odds
from casino.research.holdem_equity import _DECK, _cards


def test_baccarat_comparison_uses_real_integer_payouts_and_same_paths(admin_client):
    counts = outcome_counts()
    assert sum(counts.values()) == perm(416, 6)
    assert counts["dragon_seven"] / sum(counts.values()) == pytest.approx(0.022533820860379795)

    def compare(**query):
        result = admin_client.get("/api/research/baccarat_compare", query_string={
            "rounds": 10, "paths": 10, "seed": 42, **query,
        })
        assert result.status_code == 200
        return result.json["data"]["variants"]

    banker = compare(pick="banker", bet=20)
    assert [v["house_edge"] for v in banker] == pytest.approx([0.01057905784, 0.01018300757, 0.01458104464])
    assert compare(pick="banker", bet=10)[0]["house_edge"] > banker[0]["house_edge"]
    assert 10 in [item["net"] for item in banker[2]["distribution"]]
    assert all(v["terminal_p05"] <= v["terminal_median"] <= v["terminal_p95"] for v in banker)
    assert banker[0]["ev"] == pytest.approx(sum(x["net"] * x["probability"] for x in banker[0]["distribution"]))
    player = compare(pick="player")
    risk = ("terminal_median", "terminal_p05", "drawdown_p95", "out_of_stake")
    assert [tuple(row[key] for key in risk) for row in player] == [tuple(player[0][key] for key in risk)] * 3
    assert admin_client.get("/api/research/baccarat_compare?bet=100&bankroll=80").status_code == 400


def test_exact_video_poker_holds_matches_card_enumeration_for_two_draws():
    text = "As Ks Qs Js 2d"
    hand = _cards(text)
    rows = video_poker_holds(text)["rows"]
    assert len(rows) == 32
    target = ["A♠", "K♠", "Q♠"]
    actual = next(row for row in rows if row["cards"] == target)
    net = []
    for draw in combinations([card for card in _DECK if card not in hand], 2):
        payout = payoff_for_hand([*hand[:3], *draw])[0]
        net.append(payout or -1)
    assert actual["ev"] == pytest.approx(sum(net) / len(net))
    assert sum(row["probability"] for row in actual["distribution"]) == pytest.approx(1)
    assert video_poker_holds("As Ks Qs Js 10s")["rows"][0]["ev"] == 800


def test_dealer_holdem_royal_board_ties_and_fold_uses_trips(admin_client):
    res = admin_client.get("/api/research/holdem_dealer", query_string={
        "hand": "2c 3d", "board": "As Ks Qs Js Ts", "bet": "10", "trips": "10",
    })
    data = res.json["data"]
    assert data["exact"] and data["samples"] == 990
    rows = {row["action"]: row for row in data["rows"]}
    assert rows["1x"]["play"] == rows["1x"]["ante"] == rows["1x"]["blind"] == 0
    assert rows["1x"]["ev"] == 500
    assert rows["fold"]["ev"] == 480
    assert rows["fold"]["distribution"] == [{"net": 16.0, "probability": 1.0}]


def test_bj_natural_uses_platform_rounding_and_dealer_natural_probability(admin_client):
    res = admin_client.get("/api/research/blackjack_actions?hand=As+Ks&dealer=Ah&bet=11")
    rows = res.json["data"]["rows"]
    assert len(rows) == 1 and rows[0]["action"] == "natural"
    assert rows[0]["ev"] == pytest.approx((9 / 13) * 16)
    data = admin_client.get("/api/research/blackjack_actions?hand=5s+6s&dealer=Ks").json["data"]
    for row in data["rows"]:
        assert sum(item["probability"] for item in row["distribution"]) == pytest.approx(1)
        assert row["stake"] * sum(item["net"] * item["probability"] for item in row["distribution"]) == pytest.approx(row["ev"])


def test_weighted_holdem_reports_equal_weight_sensitivity(admin_client):
    data = admin_client.get("/api/research/holdem_equity", query_string={
        "hero": "As Ad", "opponent": "Ks Kd @ 3; 2s 2h @ 1", "board": "2c 7d 9h Js Qs",
        "pot": 150, "call": 50,
    }).json["data"]
    assert data["win_rate"] == .75 and data["loss_rate"] == .25
    assert data["equal_ev"] == 50
    assert data["call_ev"] == 100
    assert sum(item["net"] * item["probability"] for item in data["distribution"]) * 50 == 100


def test_holdem_draw_odds_flop_turn_and_backdoor(admin_client):
    url = "/api/research/holdem_draws"
    query = {"hand": "As Ks", "board": "7s 2s Qd"}
    response = admin_client.get(url, query_string=query)
    assert response.status_code == 200
    flop = response.json["data"]
    assert flop["street"] == "flop" and flop["unseen"] == 47
    flush = flop["rows"][0]
    assert flush["kind"] == "flush" and flush["outs"] == 9
    assert flush["next_card"] == pytest.approx(9 / 47)
    assert flush["by_river"] == pytest.approx(1 - comb(38, 2) / comb(47, 2))

    turn = holdem_draw_odds("As Ks", "7s 2s Qd 9h")
    assert turn["street"] == "turn" and turn["unseen"] == 46
    assert turn["rows"][0]["next_card"] == turn["rows"][0]["by_river"] == pytest.approx(9 / 46)
    backdoor = holdem_draw_odds("As Ks", "7s 2h Qd")["rows"][0]
    assert backdoor["outs"] == 0 and backdoor["next_card"] == 0
    assert backdoor["by_river"] == pytest.approx(comb(10, 2) / comb(47, 2))
    assert admin_client.get(url, query_string={**query, "board": "As 2s Qd"}).status_code == 400


def test_holdem_draw_odds_straights_and_made_hands():
    straight = holdem_draw_odds("7c 8d", "6s 9h Ac")["rows"][1]
    assert straight["outs"] == 8
    assert straight["next_card"] == pytest.approx(8 / 47)
    assert straight["by_river"] == pytest.approx(1 - comb(39, 2) / comb(47, 2))
    wheel = holdem_draw_odds("As 2h", "3d 4c Qh Ks")["rows"][1]
    assert wheel["outs"] == 4 and wheel["by_river"] == pytest.approx(4 / 46)
    made = holdem_draw_odds("As Ks", "Qs Js Ts")
    assert all(row["made"] and row["next_card"] == row["by_river"] == 1 for row in made["rows"])


def test_full_distribution_distinguishes_partial_payouts_and_flat_stakes(admin_client):
    query = {"distribution": "-1:0.3;0:0.2;0.5:0.1;1:0.4", "rounds": 20, "paths": 10, "seed": 42}
    url = "/api/research/distribution_risk"
    data = admin_client.get(url, query_string=query).json["data"]
    assert data == admin_client.get(url, query_string=query).json["data"]
    assert data["actual_ev"] == pytest.approx(.15)
    rows = {row["id"]: row for row in data["strategies"]}
    optimal = rows["full"]["fraction"]
    assert 0 < optimal < 1
    assert sum(p * net / (1 + optimal * net) for net, p in
               [(-1, .3), (0, .2), (.5, .1), (1, .4)]) == pytest.approx(0, abs=1e-14)
    assert rows["flat"]["actual_log_growth"] is None
    assert admin_client.get(url, query_string={"distribution": "-1:0.2;1:0.9"}).status_code == 400


def test_slot_line_counts_and_theoretical_rtp(admin_client):
    data = admin_client.get("/api/research/slot_probabilities?samples=100&seed=7").json["data"]
    assert sum(data["counts"].values()) == 100
    assert data["rtp"] == pytest.approx(1.1754958633496764)
    assert sum(row["probability"] for row in data["distribution"]) == pytest.approx(1)
