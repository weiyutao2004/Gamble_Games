import pytest

from casino.cards import Card, baccarat_total
from casino.games.baccarat import Baccarat
from casino.tables import manager

from test_tables import _credits, _deal, _finish_dealing, _state


def round_data(banker, player):
    banker_cards = [Card(rank, "♠") for rank in banker]
    player_cards = [Card(rank, "♥") for rank in player]
    order = [(side, cards[i]) for i in range(3)
             for side, cards in (("player", player_cards), ("banker", banker_cards)) if i < len(cards)]
    b, p = baccarat_total(banker_cards), baccarat_total(player_cards)
    return {
        "banker_cards": banker_cards, "player_cards": player_cards,
        "banker_total": b, "player_total": p, "order": order,
        "winner": "banker" if b > p else "player" if p > b else "tie",
        "natural": max(b, p) >= 8 and len(order) == 4,
    }


@pytest.mark.parametrize(("variant", "banker", "player", "pick", "amount", "won"), [
    ("standard", ("2", "3", "2"), ("A", "9", "4"), "banker", 196, True),
    ("ez", ("2", "3", "2"), ("A", "9", "4"), "banker", 101, False),
    ("ez", ("3", "4"), ("2", "4"), "banker", 202, True),
    ("ez", ("2", "3", "2"), ("A", "3", "4"), "banker", 0, False),
    ("no_commission", ("2", "4"), ("2", "3", "10"), "banker", 151, True),
    ("no_commission", ("3", "4"), ("2", "4"), "banker", 202, True),
    ("no_commission", ("3", "4"), ("2", "4"), "player", 0, False),
    ("no_commission", ("2", "3", "2"), ("A", "3", "4"), "player", 202, True),
    ("ez", ("2", "4"), ("3", "3"), "banker", 101, False),
    ("no_commission", ("2", "4"), ("3", "3"), "tie", 909, True),
])
def test_solo_baccarat_variant(client, monkeypatch, variant, banker, player, pick, amount, won):
    r = round_data(banker, player)
    monkeypatch.setattr(Baccarat, "_run_round", lambda _game: r)
    before = _credits(client)
    response = client.post("/api/games/baccarat/play",
                           json={"bet": 101, "options": {"pick": pick, "variant": variant}})
    assert response.status_code == 200
    result = response.json["data"]
    assert result["details"]["variant"] == variant
    assert result["amount"] == amount and result["won"] is won
    assert response.json["steps"][-1]["data"]["amount"] == amount
    assert _credits(client) == before - 101 + amount


def test_invalid_variant_preserves_balance(client, monkeypatch):
    def unexpected_round(_game):
        pytest.fail("Invalid rules must be rejected before dealing.")

    monkeypatch.setattr(Baccarat, "_run_round", unexpected_round)
    before = _credits(client)
    response = client.post("/api/games/baccarat/play",
                           json={"bet": 100, "options": {"pick": "banker", "variant": []}})
    assert response.status_code == 400
    assert _credits(client) == before


def test_baccarat_variants_settle_independently(client, frozen_tables, monkeypatch):
    r = round_data(("2", "3", "2"), ("A", "9", "4"))
    monkeypatch.setattr(Baccarat, "_run_round", lambda _game: r)
    variants = client.get("/api/games/baccarat/rules").json["game"]["variants"]
    expected = {"standard": 195, "ez": 100, "no_commission": 200}
    for variant in variants:
        tid = variant["table_id"]
        response = client.post(f"/api/tables/{tid}/bet",
                               json={"pick": "banker", "bet": 100, "variant": "standard"})
        assert response.status_code == 200
        assert response.json["table"]["variant"] == variant["id"]
        assert response.json["table"]["picks"] == variant["picks"]
        assert response.json["table"]["total_bet"] == 100

    _deal(frozen_tables)
    _finish_dealing(frozen_tables)
    for variant in variants:
        table = _state(client, variant["table_id"])
        assert table["table"]["gid"] == "baccarat"
        assert table["results"][0]["amount"] == expected[variant["id"]]
        assert len(manager.get(variant["table_id"]).history) == 1
    stats = client.get("/api/stats").json["player"]["by_game"]["baccarat"]
    assert stats["total_wagered"] == 300 and stats["total_returned"] == 495
    assert stats["games_pushed"] == 1
