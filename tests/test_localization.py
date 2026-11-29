def test_language_choice_follows_navigation_and_can_be_reset(app):
    browser = app.test_client()
    assert b'lang="zh-CN"' in browser.get("/login").data

    response = browser.get("/login?lang=en")
    assert response.headers["Content-Language"] == "en"
    assert "Cookie" in response.headers["Vary"]
    assert b'lang="en"' in response.data
    assert b"Create account" in response.data
    assert b"Choose a game" in browser.get("/").data
    assert browser.get("/?lang=invalid").headers["Content-Language"] == "en"

    response = browser.get("/?lang=zh")
    assert b'lang="zh-CN"' in response.data
    assert browser.get("/api/games").headers["Content-Language"] == "zh-CN"


def test_english_api_translates_display_text_and_keeps_identifiers(app, frozen_tables):
    browser = app.test_client()
    browser.get("/login?lang=en")
    auth = browser.post("/api/auth/login", json={"username": "unknown", "password": "wrong-password"})
    assert auth.json["error"] == "Incorrect username or password."

    browser.post("/api/auth/register", json={"username": "玩家", "password": "test-password"})
    game = next(game for game in browser.get("/api/games").json["games"] if game["id"] == "roulette")
    assert game["name"] == "Roulette"
    assert game["rules"][0][0] == "Wheel"
    assert browser.get("/api/auth/me").json["username"] == "玩家"

    table = browser.get("/api/tables/roulette").json["table"]
    assert table["picks"]["color:red"] == "Red 1:1"
    assert table["phase"] == "betting"

    result = browser.post("/api/games/roulette/play",
                          json={"bet": 100, "options": {"kind": "color", "value": "red"}}).json
    assert result["ok"]
    assert result["data"]["message"].startswith("Result:")
    assert result["player"]["username"] == "玩家"


def test_english_room_activity_does_not_translate_player_names(app, frozen_rooms):
    browser = app.test_client()
    browser.get("/login?lang=en")
    browser.post("/api/auth/register", json={"username": "玩家", "password": "test-password"})

    response = browser.post("/api/rooms/holdem/sit", json={"buyin": 500})
    room = response.json["room"]
    assert room["phase_name"] == "Waiting for players"
    assert room["seats"][0]["username"] == "玩家"
    assert room["log"][-1] == "玩家 took a seat for 500 points."
