"""Locale selection and translation of presentation fields."""
import json
import re
from functools import lru_cache
from pathlib import Path

from flask import current_app, g, request

LOCALE_COOKIE = "casino_language"
LOCALE_TAGS = {"zh": "zh-CN", "en": "en"}
PAGE_ENDPOINTS = {"index", "login_page", "admin_page"}
DISPLAY_FIELDS = {
    "blind_label", "dealer_hand_name", "description", "error", "events", "game_name",
    "hand_name", "items", "label", "last_action", "line", "log", "message", "name",
    "note", "payouts", "phase_name", "pick_name", "picks", "player_hand_name",
    "revealed_name", "rules", "strategy_name", "summary", "trips_label", "variant_name", "winner_name",
    "table_note", "winner_name",
}
PLACEHOLDER = re.compile(r"\{(~?)(\d+)\}")
HAN_TEXT = re.compile(r"[\u3400-\u9fff]")


@lru_cache(maxsize=1)
def english_messages():
    path = Path(__file__).resolve().parents[1] / "static" / "locale" / "en.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def english_api_patterns():
    path = Path(__file__).resolve().parents[1] / "static" / "locale" / "api-en.json"
    pairs = json.loads(path.read_text(encoding="utf-8"))
    return [(re.compile(pattern), template) for pattern, template in pairs]


def ui_text(message):
    if g.language == "en":
        return english_messages().get(message, message)
    return message


def api_text(message):
    if not HAN_TEXT.search(message):
        return message
    exact = english_messages().get(message)
    if exact is not None:
        return exact
    for pattern, template in english_api_patterns():
        match = pattern.fullmatch(message)
        if match:
            def replacement(part):
                value = match[int(part[2]) + 1]
                return api_text(value) if part[1] else value
            return PLACEHOLDER.sub(replacement, template)
    return message


def localize_payload(value, display=False):
    if isinstance(value, dict):
        return {key: localize_payload(item, key in DISPLAY_FIELDS
                                      or (key == "hand" and isinstance(item, str))
                                      or (display and key not in ("id", "username")))
                for key, item in value.items()}
    if isinstance(value, list):
        return [localize_payload(item, display) for item in value]
    if isinstance(value, str) and display:
        return api_text(value)
    return value


def configure_localization(app):
    @app.before_request
    def choose_language():
        selected = request.args.get("lang") if request.endpoint in PAGE_ENDPOINTS else None
        g.selected_language = selected if selected in LOCALE_TAGS else None
        stored = request.cookies.get(LOCALE_COOKIE)
        g.language = g.selected_language or (stored if stored in LOCALE_TAGS else "zh")

    @app.context_processor
    def locale_context():
        return {
            "_": ui_text,
            "ui_lang": LOCALE_TAGS[g.language],
            "language_target": "zh" if g.language == "en" else "en",
            "language_label": "中文" if g.language == "en" else "English",
        }

    @app.get("/locale/en.js")
    def english_script():
        source = "globalThis.englishMessages = " + json.dumps(english_messages(), ensure_ascii=False) + ";"
        response = current_app.response_class(source, mimetype="text/javascript")
        response.cache_control.public = True
        response.cache_control.max_age = 3600
        response.add_etag()
        return response.make_conditional(request)

    @app.after_request
    def apply_language(response):
        if g.get("selected_language"):
            response.set_cookie(LOCALE_COOKIE, g.selected_language, max_age=31536000,
                                samesite="Lax", secure=request.is_secure, httponly=True)
        if request.endpoint in PAGE_ENDPOINTS or request.blueprint == "api":
            response.vary.add("Cookie")
            response.headers["Content-Language"] = LOCALE_TAGS[g.get("language", "zh")]
        if g.get("language") == "en" and request.blueprint == "api" and response.is_json:
            response.set_data(current_app.json.dumps(localize_payload(response.get_json())))
        return response
