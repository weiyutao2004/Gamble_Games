"""REST API 蓝图（多用户版）。

接口一览：
    POST /api/auth/register          -> 注册新账号（并自动登录）
    POST /api/auth/login             -> 登录（写入 Flask session）
    POST /api/auth/logout            -> 登出（清 session 与进行中对局）
    GET  /api/auth/me                -> 当前登录态（前端启动时探测）
    GET  /api/games                  -> 游戏菜单（含赔率说明，供前端动态渲染）
    POST /api/games/<gid>/play       -> 一次性游戏：下注 + 即时结算
                                         多步游戏：发牌（开始本局）
    POST /api/games/<gid>/action     -> 多步游戏动作：hit / stand / double
    POST /api/games/<gid>/reset      -> 放弃多步对局，退还押注
    GET  /api/stats                  -> 当前玩家积分与统计
    GET  /api/active-games           -> 当前玩家可继续的对局入口
    POST /api/reset                  -> 重置当前玩家与全部对局（仅管理员及以上；普通玩家不可自助重置）
    GET  /api/leaderboard            -> 全服排行榜（按净收益排序；有未归还注资的玩家整体后置）
    POST /api/loan/repay-injection   -> 归还赌场注资（注资=超管出资，须归还）
    GET  /api/tables                 -> 多人牌桌大厅（可同桌的游戏各一张公共桌）
    GET  /api/tables/<tid>           -> 牌桌状态（前端 ~0.8s 轮询：阶段/倒计时/座位/开牌步骤/结算）
    POST /api/tables/<tid>/bet       -> 牌桌下注 / 改注（仅下注窗口内）
    POST /api/tables/<tid>/withdraw  -> 撤回本轮下注（退款）
    POST /api/tables/<tid>/leave     -> 离桌（已下的注仍然有效，开牌时照常结算）
    GET  /api/rooms                  -> 德州扑克多人对战房间大厅
    GET  /api/rooms/<rid>            -> 房间状态（前端 ~0.8s 轮询：阶段/底池/座位/行动倒计时）
    POST /api/rooms/<rid>/sit        -> 买入入座（积分 -> 筹码栈）
    POST /api/rooms/<rid>/leave      -> 离桌（兑现筹码回积分）
    POST /api/rooms/<rid>/act        -> 行动：fold / check / call / bet / raise / allin

身份模型：
- 登录态存 Flask session（app.secret_key 签名）；
- 游戏/统计/借贷路由一律 require_login，玩家由 session 用户名从 PlayerStore 取得；
- 多步对局状态存于玩家专属游戏实例（games.get_game），玩家之间互不干扰。

角色（三级，权限递增）：
- player    普通玩家：玩游戏、借贷、归还注资；**不能**自助重置；
- admin     管理员：管理面板（提权/降级、重置、删存档、删账号），**没有**调分/注资权限；
- superadmin 超级管理员（赌场开设者）：持有赌场账户（初始 0、可为负，记录赌场盈亏），
            唯一有权「注资」的角色——注资是真实资金转移且必须归还（见 casino/house.py）。

赌场账本口径（casino/house.py）：
- 每局结算把玩家净收益反向计入赌场账户；注资 / 归还注资同样过账；
- 注册发放的初始积分、管理员「重置」补足的积分、虚拟借贷的放款与还款都**不记账**
  （属于“系统赠币”与独立的虚拟银行，不是赌场盈亏）。

资金流约定（所有游戏统一）：
1. 请求到达时先从玩家余额扣除下注额；
2. 一次性游戏 / 多步游戏结算时，把 amount（含本金与派彩）加回余额；
3. 多步游戏（黑杰克）中，额外双倍下注在动作执行时由路由补收；
4. 所有返回体里的 bet/amount/net 均为整数积分。
"""
from functools import wraps
from hmac import compare_digest
from math import isfinite
from threading import BoundedSemaphore, Lock
from time import monotonic

from flask import Blueprint, current_app, jsonify, request, session
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from ..games import active_game_ids, get_game, drop_user_games, has_active_games
from ..games.base import GameError
from ..config import POKER_BIG_BLIND
from ..store import initial_credits, players
from .. import users as users_mod
from .. import house as house_mod
from ..users import AuthError
from ..lending import (apply_loan, repay_loan, default_loan,
                       inject_credits, repay_injection, credit_manager)
from ..concurrency import state_lock, with_state_lock
from ..tables import manager as table_manager, TableError
from ..rooms import manager as room_manager, RoomError, now as room_now
from ..poker_practice import PRACTICE_BIG_BLINDS, PracticeTables, PracticeError
from ..poker_wallet import WalletError

bp = Blueprint("api", __name__)
_auth_slot = BoundedSemaphore()
_research_slot = BoundedSemaphore()
_practice_tables = PracticeTables()
_auth_lock = Lock()
_auth_hits = {}
_auth_window_end = 0.0


@bp.errorhandler(RequestEntityTooLarge)
def request_too_large(_error):
    return jsonify({"ok": False, "error": "请求内容过大"}), 413


@bp.before_request
def validate_api_request():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    origin = request.headers.get("Origin")
    if ((origin is not None and origin != request.host_url.rstrip("/"))
            or request.headers.get("Sec-Fetch-Site") in ("same-site", "cross-site")):
        return jsonify({"ok": False, "error": "请从本站提交请求"}), 403
    if request.is_json:
        try:
            data = request.get_json()
        except (BadRequest, RecursionError):
            data = None
        if not isinstance(data, dict):
            return jsonify({"ok": False, "error": "请求必须是有效的 JSON 对象"}), 400
    elif request.content_length:
        return jsonify({"ok": False, "error": "请求内容必须为 JSON"}), 415
    return None


def limit_authentication(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        global _auth_window_end
        limit = current_app.config.get("AUTH_REQUEST_LIMIT")
        if limit is None:
            return fn(*args, **kwargs)
        address = request.remote_addr
        with _auth_lock:
            now = monotonic()
            if now >= _auth_window_end:
                _auth_hits.clear()
                _auth_window_end = now + 60
            hits = _auth_hits.get(address, 0)
            if hits >= limit or (address not in _auth_hits and len(_auth_hits) >= 1024):
                return jsonify({"ok": False, "error": "登录或注册请求过多，请稍后再试"}), 429
            if not _auth_slot.acquire(blocking=False):
                return jsonify({"ok": False, "error": "服务正处理其他登录请求，请稍后再试"}), 429
            _auth_hits[address] = hits + 1
        try:
            return fn(*args, **kwargs)
        finally:
            _auth_slot.release()
    return wrapper


# ---------------------------------------------------------------------------
# 登录态工具
# ---------------------------------------------------------------------------
def session_username():
    username = session.get("username")
    marker = session.get("account")
    if isinstance(username, str) and isinstance(marker, str):
        expected = users_mod.session_marker(username, current_app.secret_key)
        if expected is not None and compare_digest(marker, expected):
            return username
    if session:
        session.clear()
    return None


def _sign_in(username, *, remember):
    session.clear()
    session.permanent = remember
    session["username"] = username
    session["account"] = users_mod.session_marker(username, current_app.secret_key)


def require_login(fn):
    """未登录的 JSON 请求统一返回 401（前端据此跳登录页）。"""
    @wraps(fn)
    @with_state_lock
    def wrapper(*args, **kwargs):
        if not session_username():
            return jsonify({"ok": False, "error": "请先登录", "auth": False}), 401
        return fn(*args, **kwargs)
    return wrapper


def require_admin(fn):
    """管理接口：401=未登录，403=已登录但不是管理员及以上。

    管理员身份实时查库，判权和操作持有同一把状态锁。
    """
    @wraps(fn)
    @with_state_lock
    def wrapper(*args, **kwargs):
        username = session_username()
        if not username:
            return jsonify({"ok": False, "error": "请先登录", "auth": False}), 401
        if not users_mod.is_admin_or_above(username):
            return jsonify({"ok": False, "error": "需要管理员权限"}), 403
        return fn(*args, **kwargs)
    return wrapper


def require_super_admin(fn):
    """超级管理员（赌场开设者）专属接口：401=未登录，403=不是超级管理员。

    目前只有「注资」使用该权限：注资会动用赌场账户余额，普通管理员无权操作。
    """
    @wraps(fn)
    @with_state_lock
    def wrapper(*args, **kwargs):
        username = session_username()
        if not username:
            return jsonify({"ok": False, "error": "请先登录", "auth": False}), 401
        if not users_mod.is_super_admin(username):
            return jsonify({"ok": False, "error": "需要超级管理员（赌场开设者）权限"}), 403
        return fn(*args, **kwargs)
    return wrapper


def _house_blocked(username: str):
    """赌场账户（超级管理员）不参与游戏与借贷：返回错误响应体，None 表示可以继续。"""
    if users_mod.is_super_admin(username):
        return jsonify({"ok": False, "error": "赌场开设者账号仅用于记录赌场盈亏，不能参与游戏或借贷"}), 400
    return None


def current_player():
    """从登录态取得当前玩家（require_login 已保证 username 存在）。"""
    return players.get(session["username"])


# ---------------------------------------------------------------------------
# 账号：注册 / 登录 / 登出 / 登录态
# ---------------------------------------------------------------------------
@bp.post("/api/auth/register")
@limit_authentication
@with_state_lock
def api_auth_register():
    data = request.get_json(silent=True) or {}
    try:
        user = users_mod.register(data.get("username"), data.get("password"))
    except AuthError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    players.get(user["username"]).save()   # 生成初始积分存档
    _sign_in(user["username"], remember=data.get("remember") is True)
    return jsonify({"ok": True, "username": user["username"], "role": user.get("role", "player")})


@bp.post("/api/auth/login")
@limit_authentication
@with_state_lock
def api_auth_login():
    data = request.get_json(silent=True) or {}
    try:
        user_info = users_mod.verify_login(data.get("username"), data.get("password"))
    except AuthError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    _sign_in(user_info["username"], remember=data.get("remember") is True)
    return jsonify({
        "ok": True,
        "username": user_info["username"],
        "role": user_info.get("role", "player"),
    })


@bp.post("/api/auth/logout")
@with_state_lock
def api_auth_logout():
    username = session_username()
    session.clear()
    if username:
        drop_user_games(username)          # 丢弃该玩家进行中的对局实例
        table_manager.leave_all(username)  # 从所有牌桌离席（已下的注仍会照常结算）
        room_manager.leave(username)       # 德州扑克房间：兑现筹码回积分（本手结束后到账）
    return jsonify({"ok": True})


@bp.get("/api/auth/me")
def api_auth_me():
    username = session_username()
    user = users_mod.get_user(username)
    if user is None:
        return jsonify({"ok": True, "logged_in": False})
    role = user.get("role", "player")
    return jsonify({
        "ok": True,
        "logged_in": True,
        "username": username,
        "role": role,
        "is_admin": role in ("admin", "superadmin"),
        "is_super_admin": role == "superadmin",
        "research_access": user["research_access"],
    })


class _BadArg(Exception):
    """A client-supplied numeric parameter is invalid."""


def _num_arg(name, default, lo=None, hi=None, cast=int, source=None):
    raw = request.args.get(name) if source is None else source.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = cast(raw)
    except (TypeError, ValueError, OverflowError):
        raise _BadArg(f"参数 {name} 必须是数字")
    if isinstance(value, float) and not isfinite(value):
        raise _BadArg(f"参数 {name} 必须是有限数字")
    if lo is not None and value < lo:
        raise _BadArg(f"参数 {name} 不能小于 {lo}")
    if hi is not None and value > hi:
        raise _BadArg(f"参数 {name} 不能大于 {hi}")
    return value


def _repayment_amount(data):
    raw = data.get("amount")
    if isinstance(raw, bool):
        raise _BadArg("还款金额必须是正整数")
    if raw in (None, "", 0, "0"):
        return None
    amount = _num_arg("amount", None, 1, 10_000_000, cast=float, source=data)
    if not amount.is_integer():
        raise _BadArg("还款金额必须是正整数")
    return int(amount)


# ---------------------------------------------------------------------------
# 游戏菜单
# ---------------------------------------------------------------------------
@bp.get("/api/games")
def games_list():
    from ..games import get_registry
    return jsonify({"ok": True, "games": [game.get_rules() for game in get_registry().values()]})


@bp.get("/api/games/<gid>/rules")
def game_rules(gid):
    from ..games import get_registry
    game = get_registry().get(gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    return jsonify({"ok": True, "game": game.get_rules()})


# ---------------------------------------------------------------------------
# 下注对局（一次性游戏结算；多步游戏发牌）—— 均需登录，状态按玩家隔离
# ---------------------------------------------------------------------------
@bp.post("/api/games/<gid>/play")
@require_login
def api_play(gid):
    username = session["username"]
    game = get_game(username, gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    blocked = _house_blocked(username)          # 赌场账户不参与游戏
    if blocked is not None:
        return blocked

    data = request.get_json(silent=True) or {}
    bet = data.get("bet", 0)
    options = data.get("options")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        return jsonify({"ok": False, "error": "下注选项必须是 JSON 对象"}), 400
    player = current_player()
    # 破产保护：资不抵债（权益 < 0）时禁止下注
    if credit_manager.is_bankrupt(player):
        return jsonify({"ok": False, "error": "您已资不抵债（破产），请先在【借贷】中偿还部分欠款后再下注"}), 400

    deducted = 0                      # 本次实际扣下的总额（含开局附加注区）
    try:
        try:
            bet = int(bet)
        except (TypeError, ValueError):
            raise GameError("下注金额必须是数字")
        if bet <= 0:
            raise GameError("下注金额必须是正整数")
        if bet > player.credits:
            raise GameError("余额不足")
        if not player.deduct(bet):
            raise GameError("余额不足")
        deducted = bet

        if game.multi_step:
            # 有些玩法开局就有多个注区（如德州扑克的盲注 + 三条边注），
            # 具体补扣多少由游戏自己通过 extra_on_begin 决定。
            extra = int(game.extra_on_begin(bet, options) or 0)
            if extra > 0:
                if not player.deduct(extra):
                    raise GameError(f"余额不足：本局开局共需 {bet + extra} 积分")
                deducted += extra
            state = game.begin(bet, options)
            # 黑杰克开局直接拿到天然 Blackjack 时 begin 即结算
            if state.get("settled"):
                _finalize(player, game.id, state)
        else:
            # 一次性游戏：产出"分步动画序列 steps" + 最终结果 final
            steps, final = game.build_steps(bet, options)
            state = dict(final)
            state["_steps"] = [s.to_dict() for s in steps]
            state["phase"] = "settled"
            _finalize(player, game.id, state)

        state = dict(state)
        if gid in ("blackjack", "holdem"):
            _with_game_hints(gid, state, player)
        state["phase"] = "settled" if state.get("settled", False) else "playing"
        player.save()
        # steps：一次性游戏取自 _steps；多步游戏（state["steps"]）在手牌/结算时生成
        steps_out = state.get("_steps", state.get("steps", []))
        return jsonify({"ok": True, "steps": steps_out, "data": state, "player": player_brief(player)})
    except (GameError, ValueError, TypeError) as exc:
        if deducted:                  # 把本次真正扣下的全部退回（含附加注区）
            player.credit(deducted)
        player.save()
        return jsonify({"ok": False, "error": str(exc)}), 400
# ---------------------------------------------------------------------------
# 多步游戏动作（黑杰克 hit / stand / double）
# ---------------------------------------------------------------------------
@bp.post("/api/games/<gid>/action")
@require_login
def api_action(gid):
    username = session["username"]
    game = get_game(username, gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    blocked = _house_blocked(username)          # 赌场账户不参与游戏
    if blocked is not None:
        return blocked
    if not getattr(game, "multi_step", False):
        return jsonify({"ok": False, "error": "该游戏不支持多步动作"}), 400

    data = request.get_json(silent=True) or {}
    action = data.get("action", "")
    options = data.get("options")
    if options is None:
        options = {}
    if not isinstance(action, str) or not isinstance(options, dict):
        return jsonify({"ok": False, "error": "动作必须为字符串，选项必须为 JSON 对象"}), 400
    player = current_player()

    try:
        # 有些动作要追加投入（黑杰克 double 加 1 倍原注、德州扑克按街加注）。
        # 具体加多少由游戏自己通过 extra_stake 决定，路由层不认识动作名。
        extra_deducted = 0
        extra = int(game.extra_stake(action, options) or 0)
        if extra > 0:
            if not player.deduct(extra):
                raise GameError(f"积分不足，本次追加需要 {extra} 积分")
            extra_deducted = extra    # 仅当真正扣款成功后记录，避免误退回送分

        state = game.action(action, options, credits=player.credits)
        if state.get("settled"):
            # 结算入账：返还本金 + 派彩
            player.credit(state["amount"])
            _record(player, game.id, state["total_bet"], state["amount"])
            house_mod.post_player_result(state["amount"] - state["total_bet"])   # 赌场账本镜像
            state["phase"] = "settled"
        else:
            state["phase"] = "playing"
        if gid in ("blackjack", "holdem"):
            _with_game_hints(gid, state, player)
        player.save()
        return jsonify({"ok": True, "steps": state.get("steps", []), "data": state, "player": player_brief(player)})
    except GameError as exc:
        # 退回本次真正扣下的双倍金额
        if extra_deducted:
            player.credit(extra_deducted)
        player.save()
        return jsonify({"ok": False, "error": str(exc)}), 400


# ---------------------------------------------------------------------------
# 多步游戏：放弃对局，退还押注
# ---------------------------------------------------------------------------
@bp.post("/api/games/<gid>/reset")
@require_login
def api_reset(gid):
    username = session["username"]
    game = get_game(username, gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    # 发牌后不允许取消/放弃对局（防套现；黑杰克/电子梭哈等设置 no_mid_reset=True）
    if getattr(game, "no_mid_reset", False) and getattr(game, "session", None) is not None:
        return jsonify({"ok": False, "error": "本局已在进行中，不能取消（电子梭哈/黑杰克需先换牌或打完结算）"}), 400
    player = current_player()
    refund = game.reset_session()
    if refund:
        player.credit(refund)
        player.save()
    return jsonify({"ok": True, "refund": refund, "player": player_brief(player)})

@bp.get("/api/games/<gid>/state")
@require_login
def api_game_state(gid):
    """查询进行中对局状态（多步游戏如黑杰克，用于切换游戏后恢复局面）"""
    username = session["username"]
    game = get_game(username, gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    if not getattr(game, "multi_step", False):
        return jsonify({"ok": True, "active": False})
    getter = getattr(game, "current_state", None)
    if getter is None:
        return jsonify({"ok": True, "active": False})
    view = getter()
    if gid in ("blackjack", "holdem") and view["active"]:
        _with_game_hints(gid, view["data"], current_player())
    return jsonify({"ok": True, **view})


def _with_game_hints(gid, state, player):
    state["hint_access"] = users_mod.get_user(player.pid)["research_access"]
    if gid == "blackjack":
        state["can_double"] = state["can_double"] and player.credits >= state["total_bet"]


@bp.get("/api/games/blackjack/hint")
def api_blackjack_hint():
    from ..research.hand_decisions import blackjack_actions

    with state_lock:
        denied = _research_access_error()
        if denied:
            return denied
        game = get_game(session["username"], "blackjack")
        view = game.current_state()
        if not view["active"]:
            return jsonify({"ok": False, "error": "本局已结束，请先下注并重新发牌"}), 409
        state = view["data"]
        hand = state["player"]["cards"]
        dealer = state["dealer"]["cards"][0]
        bet = state["total_bet"]
        can_double = state["can_double"] and current_player().credits >= bet

    analysis = blackjack_actions(" ".join(hand), dealer, bet, can_double=can_double)
    rows = []
    for row in analysis["rows"]:
        outcomes = row["distribution"]
        rows.append({
            "action": row["action"],
            "win_rate": sum(item["probability"] for item in outcomes if item["net"] > 0),
            "tie_rate": sum(item["probability"] for item in outcomes if item["net"] == 0),
            "ev": row["ev"],
        })
    return _research_access_error() or jsonify({
        "ok": True, "hand": hand, "dealer": dealer, "bet": bet, "rows": rows,
    })


@bp.get("/api/active-games")
def api_active_games():
    """Return resumable views without joining or polling a table."""
    user, owner = _practice_user()
    has_practice = _practice_tables.has_table(owner)
    username = user["username"]
    with state_lock:
        views = active_game_ids(username)
        views.extend(f"table:{tid}" for tid in table_manager.pending_table_ids(username))
        if room_manager.has_seat("holdem", username):
            views.append("poker-room")
    if has_practice:
        views.append("poker-practice")
    return jsonify({"ok": True, "views": views})


@bp.post("/api/reset")
@require_admin
def api_reset_all():
    """重置当前账号（仅管理员及以上）。

    普通玩家不能自助重置：重置会凭空补足到初始积分（旧的“洗白搬分”路径），
    因此只留给管理员在管理面板里对指定账号执行。
    """
    player = current_player()
    players.reset(player)                 # 重置该玩家积分并清空其借款/注资
    drop_user_games(player.pid)           # 取消其所有进行中对局（积分已重置）
    table_manager.drop_player_bets(player.pid)   # 放弃牌桌上未结算的注（防止重置后派彩套现）
    room_manager.drop_player(player.pid)         # 丢弃德州扑克房间的座位与筹码（不退款）
    return jsonify({"ok": True, "player": player.to_dict()})


# ---------------------------------------------------------------------------
# 玩家统计
# ---------------------------------------------------------------------------
@bp.get("/api/stats")
@require_login
def api_stats():
    player = current_player()
    d = player.to_dict()
    d["bankrupt"] = credit_manager.is_bankrupt(player)
    d["username"] = player.pid
    return jsonify({"ok": True, "player": d})


# ---------------------------------------------------------------------------
# 全服排行榜（按净收益降序；有未归还注资的玩家整体后置；庄家不参与排名）
# ---------------------------------------------------------------------------
@bp.get("/api/leaderboard")
@with_state_lock
def api_leaderboard():
    rows = players.all_summaries()
    for row in rows:
        username = row["username"]
        outstanding = credit_manager.outstanding_total(username)
        injection = credit_manager.outstanding_injection(username)
        row["injection_outstanding"] = round(injection, 2)
        row["has_injection"] = injection > 0
        row["equity"] = round(row["credits"] - outstanding - injection, 2)
        row["is_super_admin"] = users_mod.is_super_admin(username)
        row["bankrupt"] = not row["is_super_admin"] and row["credits"] < outstanding
    # 排名规则：
    # 1) 赌场账户（超级管理员）是庄家，不参与玩家排名；
    # 2) 有未归还注资的玩家**一律**排在没有注资的玩家之后（组内仍按净收益、净资产降序）。
    rows = [row for row in rows if not row["is_super_admin"]]
    rows.sort(key=lambda r: (1 if r["has_injection"] else 0, -r["net"], -r["equity"], r["username"]))
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    return jsonify({"ok": True, "leaderboard": rows})


@bp.post("/api/loan/apply")
@require_login
def api_loan_apply():
    blocked = _house_blocked(session["username"])     # 赌场账户不参与借贷
    if blocked is not None:
        return blocked
    player = current_player()
    data = request.get_json(silent=True) or {}
    try:
        amount = _num_arg("amount", 0, 1, 10_000_000, source=data)
        days = _num_arg("days", 7, 1, 3650, source=data)
        annual_rate = _num_arg("annual_rate", 0.18, 0.0, 10.0, cast=float, source=data)
    except _BadArg as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify(apply_loan(player, amount, days, annual_rate))


@bp.post("/api/loan/repay")
@require_login
def api_loan_repay():
    player = current_player()
    data = request.get_json(silent=True) or {}
    try:
        amount = _repayment_amount(data)
    except _BadArg as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify(repay_loan(player, amount=amount))


@bp.get("/api/loan/status")
@require_login
def api_loan_status():
    player = current_player()
    player_name = player.pid
    loans = credit_manager.get_loans(player_name)
    non_paid = [l for l in loans if l.status != "paid"]
    outstanding = credit_manager.outstanding_total(player_name)
    injections = credit_manager.get_injections(player_name)
    injection_outstanding = credit_manager.outstanding_injection(player_name)
    credits = player.credits
    return jsonify({
        "ok": True,
        "username": player_name,
        "has_loan": bool(non_paid),
        "loans": [
            {
                "loan_id": l.loan_id,
                "amount": l.amount,
                "days": l.days,
                "status": l.status,
                "owed": l.current_owed,
                "start_date": l.start_date.strftime("%Y-%m-%d"),
                "end_date": l.end_date.strftime("%Y-%m-%d"),
            }
            for l in loans
        ],
        "total_outstanding": outstanding,
        # 注资（赌场出资，须归还）：列表 + 未归还合计
        "injections": [
            {
                "injection_id": i.injection_id,
                "amount": i.amount,
                "repaid": i.repaid,
                "status": i.status,
                "start_date": i.start_date.strftime("%Y-%m-%d"),
            }
            for i in injections
        ],
        "has_injection": bool(injection_outstanding > 0),
        "injection_outstanding": round(injection_outstanding, 2),
        "casino_credits": house_mod.casino_credits(),
        "quota": credit_manager.quota(player),
        "available_quota": credit_manager.available_quota(player),
        "credits": credits,
        "equity": credits - outstanding - injection_outstanding,
        "bankrupt": credit_manager.is_bankrupt(player),
    })


@bp.post("/api/loan/repay-injection")
@require_login
def api_loan_repay_injection():
    """归还赌场注资（全额或部分）：玩家 -paid、赌场账户 +paid。

    注资由超级管理员发放且必须归还；未归还期间该玩家在排行榜上被排到无注资玩家之后。
    """
    player = current_player()
    data = request.get_json(silent=True) or {}
    try:
        amount = _repayment_amount(data)
    except _BadArg as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify(repay_injection(player, amount=amount))


@bp.post("/api/loan/default")
@require_login
def api_loan_default():
    player = current_player()
    result = default_loan(player)
    return jsonify(result)

# ---------------------------------------------------------------------------
# 多人牌桌（同桌下注）：一局只开一次牌，全桌共享结果
# 前端按 ~0.8s 轮询 /api/tables/<tid> 同步（阶段/倒计时/座位/开牌步骤/各家结算）
# ---------------------------------------------------------------------------
@bp.get("/api/tables")
@require_login
def api_tables():
    """列出固定规则的公共桌。"""
    return jsonify({"ok": True, "tables": table_manager.lobby()})


@bp.get("/api/tables/<tid>")
@require_login
def api_table_state(tid):
    """牌桌状态（轮询入口）：同时把当前玩家标记为在线。"""
    try:
        return jsonify(table_manager.state(tid, session["username"]))
    except TableError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@bp.post("/api/tables/<tid>/bet")
@require_login
def api_table_bet(tid):
    """牌桌下注 / 改注（仅下注窗口内；改注只需补差额）。"""
    data = request.get_json(silent=True) or {}
    username = session["username"]
    blocked = _house_blocked(username)          # 赌场账户不参与游戏
    if blocked is not None:
        return blocked
    try:
        table_manager.place_bet(tid, username, data.get("pick"), data.get("bet"))
    except (TableError, GameError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"player": player_brief(current_player()), **table_manager.state(tid, username)})


@bp.post("/api/tables/<tid>/withdraw")
@require_login
def api_table_withdraw(tid):
    """撤回本轮下注（押金原额退回）。"""
    username = session["username"]
    try:
        refund = table_manager.withdraw_bet(tid, username)
    except (TableError, GameError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"refund": refund, "player": player_brief(current_player()),
                    **table_manager.state(tid, username)})


@bp.post("/api/tables/<tid>/leave")
@require_login
def api_table_leave(tid):
    """离桌：从在线名单移除；已下的注仍然有效，开牌时照常结算。"""
    table_manager.leave(tid, session["username"])
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# 德州扑克 · 多人对战房间（玩家互相对赌：底池 / 行动顺序 / 边池 / 摊牌）
# 前端按 ~0.8s 轮询 /api/rooms/<rid> 同步（阶段/底池/座位/我的手牌/行动倒计时）
# ---------------------------------------------------------------------------
@bp.get("/api/rooms")
@require_login
def api_rooms():
    """房间大厅：目前只有一张默认房间（接口按列表返回，便于以后开多桌）。"""
    return jsonify({"ok": True, "rooms": room_manager.lobby()})


@bp.get("/api/rooms/<rid>")
@require_login
def api_room_state(rid):
    """房间状态（轮询入口）：顺带把当前玩家标为在线。"""
    username = session["username"]
    try:
        view = room_manager.state(rid, username)
        return jsonify({**view, "hint_access": users_mod.get_user(username)["research_access"]})
    except RoomError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404


@bp.post("/api/rooms/<rid>/sit")
@require_login
def api_room_sit(rid):
    """买入入座：积分 -> 筹码栈。手牌进行中也能坐下（下一手才发牌）。"""
    username = session["username"]
    blocked = _house_blocked(username)          # 赌场账户不参与游戏
    if blocked is not None:
        return blocked
    data = request.get_json(silent=True) or {}
    try:
        view = room_manager.sit(rid, username, data.get("buyin"))
    except RoomError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"player": player_brief(current_player()), **view})


@bp.post("/api/rooms/<rid>/leave")
@require_login
def api_room_leave(rid):
    """离桌：正参与一手时先弃牌，筹码在本手结束后兑现回积分。"""
    username = session["username"]
    try:
        returned = room_manager.stand_up(rid, username)
    except RoomError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"returned": returned, "player": player_brief(current_player()),
                    **room_manager.state(rid, username)})


@bp.post("/api/rooms/<rid>/act")
@require_login
def api_room_act(rid):
    """行动：fold / check / call / bet / raise / allin。

    bet/raise 的 amount 语义是"本街要加到的总投入"（不是增量），与 rooms.py 一致。
    """
    username = session["username"]
    blocked = _house_blocked(username)          # 赌场账户不参与游戏
    if blocked is not None:
        return blocked
    data = request.get_json(silent=True) or {}
    try:
        view = room_manager.act(rid, username, data.get("action"), data.get("amount"))
    except RoomError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"player": player_brief(current_player()), **view})


def _practice_user():
    with state_lock:
        username = session_username()
        user = users_mod.get_user(username)
        if user is None:
            raise PracticeError("请先登录", 401)
        return user, (username.lower(), session["account"])


@bp.errorhandler(PracticeError)
def practice_error(error):
    return jsonify({"ok": False, "error": str(error)}), error.status


@bp.errorhandler(WalletError)
def practice_wallet_error(error):
    return jsonify({"ok": False, "error": str(error)}), 409


@bp.get("/api/practice/holdem")
def api_practice_room():
    user, owner = _practice_user()
    with _practice_tables.table(owner, user["username"]) as table:
        room = table.view(room_now()) if table else None
    return jsonify({"ok": True, "room": room, "hint_access": user["research_access"],
                    "cash_buyin": PRACTICE_BIG_BLINDS * POKER_BIG_BLIND})


@bp.post("/api/practice/holdem/<command>")
def api_practice_command(command):
    user, owner = _practice_user()
    data = request.get_json(silent=True) or {}
    if command == "start":
        room = _practice_tables.start(owner, user["username"], data.get("bots", 3), data.get("mode", "practice"))
    elif command == "switch":
        turn = data.get("turn")
        if not isinstance(turn, str):
            raise PracticeError("牌局已更新，请查看最新回合。", 409)
        room = _practice_tables.start(owner, user["username"], data.get("bots", 3), data.get("mode"),
                                      replace_turn=turn)
    elif command == "close":
        refunded = _practice_tables.close(owner, data.get("turn"))
        return jsonify({"ok": True, "room": None, "refunded": refunded, "hint_access": user["research_access"]})
    elif command in ("act", "advance", "next"):
        with _practice_tables.table(owner) as table:
            if table is None:
                raise PracticeError("请先开一张练习桌。", 409)
            table.verify_turn(data.get("turn"))
            at = room_now()
            if command == "act":
                try:
                    table.act(user["username"], data.get("action"), data.get("amount"), at)
                except RoomError as exc:
                    raise PracticeError(str(exc)) from exc
            elif command == "advance":
                if table.bot_turn:
                    with _practice_tables.calculation():
                        table.advance(at)
                else:
                    table.advance(at)
            else:
                table.next_hand(at)
            table.sync_wallet()
            room = table.view(at)
    else:
        raise PracticeError("未知练习桌操作。", 404)
    return jsonify({"ok": True, "room": room, "hint_access": user["research_access"]})


@bp.get("/api/practice/holdem/hint")
def api_practice_hint():
    denied = _research_access_error()
    if denied:
        return denied
    _, owner = _practice_user()
    turn = request.args.get("turn")
    hint = _practice_tables.hint(owner, turn)
    return _research_access_error() or jsonify({"ok": True, "turn": turn, "hint": hint})


@bp.get("/api/rooms/<rid>/replay/<int:hand_no>", defaults={"step": None})
@bp.get("/api/rooms/<rid>/replay/<int:hand_no>/hint/<int:step>")
def api_room_replay(rid, hand_no, step):
    username = session_username()
    if not username:
        return jsonify({"ok": False, "error": "请先登录", "auth": False}), 401
    if step is not None and (denied := _research_access_error()):
        return denied
    room = room_manager.get(rid)
    with state_lock:
        replay = room.replays.get(hand_no) if room else None
    return _replay_response(replay, username, step)


@bp.get("/api/practice/holdem/replay/<int:hand_no>", defaults={"step": None})
@bp.get("/api/practice/holdem/replay/<int:hand_no>/hint/<int:step>")
def api_practice_replay(hand_no, step):
    user, owner = _practice_user()
    if step is not None and (denied := _research_access_error()):
        return denied
    with _practice_tables.table(owner) as table:
        replay = table.replays.get(hand_no) if table else None
    return _replay_response(replay, user["username"], step)


def _replay_response(replay, username, step):
    if replay is None:
        return jsonify({"ok": False, "error": "这手牌的回放已不可用。"}), 404
    if step is None:
        user = users_mod.get_user(username)
        return jsonify({"ok": True, "replay": replay.view(username),
                        "hint_access": bool(user and user["research_access"])})
    if request.args.get("key") != replay.key:
        return jsonify({"ok": False, "error": "这手牌的回放已不可用。"}), 404
    view = replay.decision(username, step)
    if view is None:
        return jsonify({"ok": False, "error": "请在自己的跟注决策步骤查看估算。"}), 400
    from ..poker_strategy import estimate_hint
    if not _research_slot.acquire(blocking=False):
        return jsonify({"ok": False, "error": "正在运行另一项模拟，请稍后再试"}), 429
    try:
        hint = estimate_hint(view, int(replay.key, 16) + step)
    finally:
        _research_slot.release()
    return _research_access_error() or jsonify({"ok": True, "hint": hint})


# ---------------------------------------------------------------------------
# 管理员：玩家管理（列表 / 提权降级 / 重置 / 删存档 / 删账号）
# 超级管理员：额外拥有「注资」（赌场出资、必须归还）以及赌场账户汇总信息
# ---------------------------------------------------------------------------
ADMIN_MAX_CREDITS = 100_000_000        # 单次注资上限（防手滑打错数字）


def _actor() -> str:
    """当前操作者（require_admin 已保证是管理员及以上）。"""
    return session["username"]


def _admin_count() -> int:
    """管理层人数（管理员 + 超级管理员）：用于“系统至少保留一名管理员”的校验。"""
    return sum(1 for name in users_mod.all_usernames() if users_mod.is_admin_or_above(name))


def _super_admin_count() -> int:
    """超级管理员（赌场开设者）人数：用于“至少保留一名赌场开设者”的校验。"""
    return sum(1 for name in users_mod.all_usernames() if users_mod.is_super_admin(name))


def _is_house_account(target: str) -> bool:
    """该账号是否是赌场账户（超级管理员）：禁止被降级 / 重置 / 删档 / 删号。"""
    return users_mod.is_super_admin(target)


def _target_username(raw) -> str:
    """把 URL 里的用户名规范成注册表中的原始大小写；不存在返回空串。"""
    user = users_mod.get_user(raw)
    return user["username"] if user else ""


def _admin_rows() -> list:
    """账号表 + 玩家存档合并为管理面板的一行。

    排序：庄家（赌场账户）置顶 -> 无未归还注资的账号 -> 有未归还注资的账号，
    组内按净收益降序（与 /api/leaderboard 的后置规则保持一致）。
    """
    rows = []
    for username in users_mod.all_usernames():
        user = users_mod.get_user(username) or {}
        summary = players.summary_of(username) or {}
        outstanding = credit_manager.outstanding_total(username)
        injection = credit_manager.outstanding_injection(username)
        credits = summary["credits"] if summary else initial_credits(username)
        role = user.get("role", "player")
        rows.append({
            "username": username,
            "role": role,
            "created_at": user.get("created_at"),
            "research_access": user["research_access"],
            # 以磁盘存档为准：players.get() 会为登录用户创建内存占位对象，
            # 若用 summary 判断会把"从未玩过"的账号误报成"有存档"。
            "has_save": players.save_exists(username),
            "credits": credits,
            "net": summary.get("net", 0),
            "games_played": summary.get("games_played", 0),
            "games_won": summary.get("games_won", 0),
            "games_pushed": summary.get("games_pushed", 0),
            "win_rate": summary.get("win_rate", 0),
            "outstanding": round(outstanding, 2),
            "injection_outstanding": round(injection, 2),
            "has_injection": injection > 0,
            # 净资产 = 积分 − 借款欠款 − 未归还注资（展示口径；破产判定仍只看借款）
            "equity": round(credits - outstanding - injection, 2),
            # 赌场账户余额为负是“赌场亏钱”，不是玩家破产，面板不标注破产
            "bankrupt": role != "superadmin" and credits < outstanding,
            "in_progress": has_active_games(username),
        })

    def _order(row):
        if row["role"] == "superadmin":
            group = 0            # 赌场账户置顶
        elif not row["has_injection"]:
            group = 1
        else:
            group = 2
        return (group, -row["net"], row["username"])

    rows.sort(key=_order)
    return rows


@bp.get("/api/admin/overview")
@require_admin
def api_admin_overview():
    """管理面板顶部汇总卡片（含赌场账户余额与未归还注资合计）。"""
    rows = _admin_rows()
    house = next((r for r in rows if r["role"] == "superadmin"), None)
    return jsonify({
        "ok": True,
        "admin": _actor(),
        "is_super_admin": users_mod.is_super_admin(_actor()),
        "overview": {
            "accounts": len(rows),
            "admins": sum(1 for r in rows if r["role"] == "admin"),
            "super_admins": sum(1 for r in rows if r["role"] == "superadmin"),
            "players_with_save": sum(1 for r in rows if r["has_save"] and r["role"] != "superadmin"),
            # 赌场账户余额：负数表示赌场（对玩家）总体是亏的
            "casino_credits": None if house is None else house["credits"],
            "injection_outstanding": round(sum(r["injection_outstanding"] for r in rows), 2),
            "total_credits": sum(r["credits"] for r in rows),
            "total_outstanding": round(sum(r["outstanding"] for r in rows), 2),
            "total_games": sum(r["games_played"] for r in rows),
            "bankrupt": sum(1 for r in rows if r["bankrupt"]),
            "in_progress": sum(1 for r in rows if r["in_progress"]),
        },
    })


@bp.get("/api/admin/users")
@require_admin
def api_admin_users():
    """全部账号 + 存档明细。"""
    return jsonify({"ok": True, "admin": _actor(), "users": _admin_rows()})


@bp.post("/api/admin/users/<username>/research-access")
@require_admin
def api_admin_set_research_access(username):
    user = users_mod.get_user(username)
    if user is None:
        return jsonify({"ok": False, "error": "账号不存在"}), 404
    if user["role"] != "player":
        return jsonify({"ok": False, "error": "管理员账号默认可以访问概率研究"}), 400

    data = request.get_json(silent=True) or {}
    enabled = data.get("enabled")
    if not isinstance(enabled, bool):
        return jsonify({"ok": False, "error": "enabled 必须是布尔值"}), 400
    try:
        users_mod.set_research_access(user["username"], enabled)
    except OSError:
        current_app.logger.exception("Could not save probability research access")
        return jsonify({"ok": False, "error": "无法保存概率研究权限"}), 500
    return jsonify({"ok": True, "username": user["username"], "research_access": enabled})


@bp.post("/api/admin/users/<username>/role")
@require_admin
def api_admin_set_role(username):
    """提升 / 降级：body = {"role": "admin" | "player"}。"""
    actor = _actor()
    target = _target_username(username)
    if not target:
        return jsonify({"ok": False, "error": "账号不存在"}), 404

    data = request.get_json(silent=True) or {}
    role = data.get("role")
    if role not in ("admin", "player"):
        return jsonify({"ok": False, "error": "role 必须是 admin 或 player"}), 400
    if _is_house_account(target):
        return jsonify({"ok": False, "error": "超级管理员（赌场开设者）账号不可降级"}), 400
    if role == (("admin" if users_mod.is_admin(target) else "player")):
        return jsonify({"ok": False, "error": f"{target} 已经是{'管理员' if role == 'admin' else '普通玩家'}"}), 400

    if role == "player":
        if target == actor:
            return jsonify({"ok": False, "error": "不能给自己降级（请用另一个管理员账号操作）"}), 400
        if _admin_count() <= 1:
            return jsonify({"ok": False, "error": "系统至少需要保留一名管理员"}), 400

    ok = users_mod.promote_to_admin(target) if role == "admin" else users_mod.demote_from_admin(target)
    if not ok:
        return jsonify({"ok": False, "error": "操作失败：账号不存在"}), 404
    return jsonify({"ok": True, "username": target, "role": role, "users": _admin_rows()})


@bp.post("/api/admin/users/<username>/inject")
@require_super_admin
def api_admin_inject_credits(username):
    """注资（仅超级管理员）：body = {"amount": <正整数>}。

    取代旧版「调分（set/add）」：注资是赌场账户的**真实资金转移**（赌场账户等额减少，
    允许被扣成负数），且**必须归还**——玩家在借贷弹窗用 /api/loan/repay-injection 归还。
    """
    target = _target_username(username)
    if not target:
        return jsonify({"ok": False, "error": "账号不存在"}), 404
    if _is_house_account(target):
        return jsonify({"ok": False, "error": "不能给赌场账户自身注资"}), 400

    data = request.get_json(silent=True) or {}
    try:
        amount = _num_arg("amount", None, 1, ADMIN_MAX_CREDITS, source=data)
    except _BadArg as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if amount is None:
        return jsonify({"ok": False, "error": "请提供 amount"}), 400

    result = inject_credits(players.get(target), amount, actor=_actor())
    if result.get("status") != "success":
        return jsonify({"ok": False, "error": result.get("message", "注资失败")}), 400
    return jsonify({
        "ok": True,
        "username": target,
        "credits": result["player_credits"],
        "casino_credits": result["casino_credits"],
        "injection_outstanding": result["injection_outstanding"],
        "message": result["message"],
        "users": _admin_rows(),
    })


@bp.post("/api/admin/users/<username>/reset")
@require_admin
def api_admin_reset_user(username):
    """重置该玩家积分/统计，并清空其借款、注资与进行中的对局。"""
    target = _target_username(username)
    if not target:
        return jsonify({"ok": False, "error": "账号不存在"}), 404
    if _is_house_account(target):
        return jsonify({"ok": False, "error": "赌场账户（超级管理员）不可重置"}), 400

    player = players.get(target)
    players.reset(player)        # 内部同时清空该玩家的借款/注资记录
    # 必须丢弃未结算对局：否则旧押注结算时会把派彩加进"已重置"的余额（凭空得分）
    drop_user_games(target)
    table_manager.drop_player_bets(target)   # 放弃牌桌上未结算的注（与 /api/reset 同口径）
    room_manager.drop_player(target)         # 同时丢弃德州扑克房间的座位与筹码（不退款）
    return jsonify({"ok": True, "username": target, "credits": player.credits, "users": _admin_rows()})


@bp.delete("/api/admin/users/<username>/save")
@require_admin
def api_admin_delete_save(username):
    """删除玩家存档（账号保留，下次登录重新发放初始积分）。"""
    target = _target_username(username)
    if not target:
        return jsonify({"ok": False, "error": "账号不存在"}), 404
    if _is_house_account(target):
        return jsonify({"ok": False, "error": "赌场账户（超级管理员）不可删除存档"}), 400

    removed = players.delete(target)
    drop_user_games(target)
    credit_manager.clear_all(target)
    table_manager.drop_player_bets(target)
    room_manager.drop_player(target)
    return jsonify({"ok": True, "username": target, "removed": removed, "users": _admin_rows()})


@bp.delete("/api/admin/users/<username>")
@require_admin
def api_admin_delete_user(username):
    """删除账号（连带存档、借款与注资）；禁止删除自己、赌场账户或最后一名管理员。"""
    actor = _actor()
    target = _target_username(username)
    if not target:
        return jsonify({"ok": False, "error": "账号不存在"}), 404
    if target == actor:
        return jsonify({"ok": False, "error": "不能删除当前登录的管理员账号"}), 400
    if _is_house_account(target):
        return jsonify({"ok": False, "error": "赌场账户（超级管理员）不可删除"}), 400
    if users_mod.is_admin_or_above(target) and _admin_count() <= 1:
        return jsonify({"ok": False, "error": "系统至少需要保留一名管理员"}), 400

    players.delete(target)
    drop_user_games(target)
    credit_manager.clear_all(target)
    table_manager.drop_player_bets(target)
    room_manager.drop_player(target)         # 同时丢弃德州扑克房间的座位与筹码
    if not users_mod.delete_user(target):
        return jsonify({"ok": False, "error": "账号不存在"}), 404
    return jsonify({"ok": True, "username": target, "users": _admin_rows()})


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
def _finalize(player, game_id, state: dict):
    """结算入账与统计（一次性游戏或黑杰克 begin/action 结算时调用）。

    state 为对局结果 dict（含 amount / total_bet）。

    同时镜像进赌场账本：玩家本局净收益 net = amount - total_bet，赌场账户 -net
    （玩家赢则赌场亏）。赌场账户不存在（未引导超管）时该镜像自动跳过。
    """
    player.credit(state["amount"])
    _record(player, game_id, state["total_bet"], state["amount"])
    house_mod.post_player_result(state["amount"] - state["total_bet"])


# ---------------------------------------------------------------------------
# 研究模块：概率论与胜率（解析期望 / 赌徒破产 / 蒙特卡洛）
# ---------------------------------------------------------------------------
_RESEARCH_TOOLS = {
    "baccarat_compare", "videopoker_holds", "blackjack_actions", "holdem_dealer",
    "five_card_odds", "slot_probabilities", "distribution_risk",
}
_RESEARCH_WORK = _RESEARCH_TOOLS | {
    "simulate", "bj_strategy", "streaks", "videopoker_sim", "holdem_equity", "kelly_experiment",
}


@bp.get("/api/research/<topic>")
def api_research(topic):
    denied = _research_access_error()
    if denied:
        return denied
    if (topic not in _RESEARCH_WORK
            or current_app.config.get("RESEARCH_ROUND_LIMIT") is None):
        response = _research_response(topic)
    else:
        if not _research_slot.acquire(blocking=False):
            return jsonify({"ok": False, "error": "正在运行另一项模拟，请稍后再试"}), 429
        try:
            response = _research_response(topic)
        finally:
            _research_slot.release()
    return _research_access_error() or response


def _research_access_error():
    # Hold the shared lock only for authorization, never for the simulation.
    with state_lock:
        user = users_mod.get_user(session_username())
        if user is None:
            return jsonify({"ok": False, "error": "请先登录", "auth": False}), 401
        if not user["research_access"]:
            return jsonify({"ok": False, "error": "没有概率研究访问权限", "code": 403}), 403
    return None


@bp.errorhandler(GameError)
def invalid_game_input(error):
    return jsonify({"ok": False, "error": str(error)}), 400


def _research_response(topic):
    from ..research import house_table, gamblers_ruin, simulate, strategy_compare, streaks, videopoker_analysis

    limit = current_app.config.get("RESEARCH_ROUND_LIMIT")
    cap = 5_000_000 if limit is None else limit
    if topic in _RESEARCH_TOOLS:
        try:
            data = _play_research_topic(topic, cap)
        except (_BadArg, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "data": data})
    if topic == "holdem_draws":
        from ..research.holdem_draws import holdem_draw_odds

        try:
            hand, board = (request.args.get(key, "") for key in ("hand", "board"))
            if len(hand) > 24 or len(board) > 48:
                raise _BadArg("牌面输入过长。")
            return jsonify({"ok": True, "data": holdem_draw_odds(hand, board)})
        except (_BadArg, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
    if topic in ("holdem_equity", "kelly_experiment"):
        from ..research.holdem_equity import call_equity
        from ..research.kelly_experiment import experiment

        try:
            if topic == "holdem_equity":
                cards = [request.args.get(key, "") for key in ("hero", "opponent", "board")]
                if any(len(value) > 360 for value in cards):
                    raise _BadArg("牌面输入过长。")
                data = call_equity(
                    *cards, _num_arg("pot", 150, 0, 1_000_000_000, cast=float),
                    _num_arg("call", 50, 0, 1_000_000_000, cast=float),
                )
            else:
                data = experiment(
                    estimated_win=_num_arg("estimated_win", .52, 0, 1, cast=float),
                    actual_win=_num_arg("actual_win", .50, 0, 1, cast=float),
                    estimated_push=_num_arg("estimated_push", 0, 0, 1, cast=float),
                    actual_push=_num_arg("actual_push", 0, 0, 1, cast=float),
                    payout=_num_arg("payout", 1, .000001, 100, cast=float),
                    bankroll=_num_arg("bankroll", 1000, .01, 1_000_000_000, cast=float),
                    fixed=_num_arg("fixed", .02, 0, 1, cast=float),
                    rounds=_num_arg("rounds", 200, 1, 500),
                    paths=_num_arg("paths", 200, 1, 500),
                    seed=_num_arg("seed", None, 0, 2**32 - 1),
                )
        except (_BadArg, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "data": data})
    if topic == "house_edge":
        return jsonify({"ok": True, "data": house_table()})
    if topic == "gamblers_ruin":
        try:
            wealth = _num_arg("wealth", 100, 1, 1_000_000)
            goal = _num_arg("goal", 200, 2, 1_000_000)
            p = _num_arg("p", 0.5, 0.01, 0.99, cast=float)
            if goal <= wealth:
                raise _BadArg("目标金额必须大于本金")
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "data": gamblers_ruin(wealth, goal, p)})
    if topic == "simulate":
        game_id = request.args.get("game", "roulette")
        try:
            n = _num_arg("n", 1000, 1, min(cap, 5_000_000))
            bet = _num_arg("bet", 10, 1, 1_000_000)
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        seed = request.args.get("seed")
        # 从 query 读下注选项（不同游戏键不同，前端传对应键即可）
        options = {}
        for key in ("kind", "value", "pick", "variant"):
            if request.args.get(key) is not None:
                options[key] = request.args.get(key)
        result = simulate(game_id, options, n=n, bet=bet, seed=seed)
        if "error" in result:
            return jsonify({"ok": False, "error": result["error"]}), 400
        return jsonify({"ok": True, "data": result})
    if topic == "bj_strategy":
        try:
            n = _num_arg("n", 20000, 1, min(cap, 200_000))
            seed = request.args.get("seed")
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "data": strategy_compare(n=n, seed=seed)})
    if topic == "streaks":
        game_id = request.args.get("game", "roulette")
        try:
            n = _num_arg("n", 10000, 1, min(cap, 500_000))
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        seed = request.args.get("seed")
        options = {}
        for key in ("kind", "value", "pick", "variant"):
            if request.args.get(key) is not None:
                options[key] = request.args.get(key)
        result = streaks(game_id, options, n=n, seed=seed)
        if "error" in result:
            return jsonify({"ok": False, "error": result["error"]}), 400
        return jsonify({"ok": True, "data": result})
    if topic == "kelly":
        from ..research.analytic import kelly_fraction
        try:
            p = _num_arg("p", 0.5, 0.0, 1.0, cast=float)
            payout = _num_arg("payout", 1, 0.000001, 1_000_000, cast=float)
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        r = kelly_fraction(p, payout)
        if "error" in r:
            return jsonify({"ok": False, "error": r["error"]}), 400
        return jsonify({"ok": True, "data": r})
    if topic == "videopoker_prob":
        from ..research.analytic import videopoker_hand_probabilities
        return jsonify({"ok": True, "data": videopoker_hand_probabilities()})
    if topic == "videopoker_sim":
        strategy = request.args.get("strategy", "all_discard")
        try:
            n = _num_arg("n", 50000, 1, min(cap, 1_000_000))
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        seed = request.args.get("seed")
        result = videopoker_analysis(strategy=strategy, n=n, seed=seed)
        if "error" in result:
            return jsonify({"ok": False, "error": result["error"]}), 400
        return jsonify({"ok": True, "data": result})
    return jsonify({"ok": False, "error": "未知研究主题"}), 404


def _play_research_topic(topic, cap):
    from ..research.baccarat_compare import baccarat_compare
    from ..research.distribution_risk import distribution_experiment, parse_distribution
    from ..research.hand_decisions import (
        blackjack_actions, five_card_odds, slot_probabilities, ultimate_holdem, video_poker_holds,
    )

    def text_arg(name, maximum=120):
        value = request.args.get(name, "")
        if len(value) > maximum:
            raise _BadArg("输入过长。")
        return value

    if topic == "videopoker_holds":
        return video_poker_holds(text_arg("hand"), _num_arg("full_house", None, 0, 100),
                                _num_arg("flush", None, 0, 100))
    if topic == "blackjack_actions":
        return blackjack_actions(text_arg("hand"), text_arg("dealer"), _num_arg("bet", 10, 10, 1_000_000))

    seed = _num_arg("seed", None, 0, 2**32 - 1)
    if topic == "holdem_dealer":
        ante = _num_arg("bet", 10, 10, 1_000_000)
        return ultimate_holdem(text_arg("hand"), text_arg("board"), ante, _num_arg("trips", 0, 0, ante),
                               _num_arg("samples", min(cap, 2000), 1, min(cap, 5000)), seed)
    if topic == "five_card_odds":
        return five_card_odds(text_arg("hand"), _num_arg("samples", min(cap, 10000), 1, min(cap, 25000)), seed)
    if topic == "slot_probabilities":
        return slot_probabilities(_num_arg("samples", min(cap, 5000), 1, min(cap, 10000)), seed)

    rounds = _num_arg("rounds", 200, 1, 500)
    paths = _num_arg("paths", 200, 1, 500)
    if topic == "baccarat_compare":
        return baccarat_compare(text_arg("pick") or "banker", _num_arg("bet", 20, 10, 1_000_000),
                                _num_arg("bankroll", 1000, 10, 1_000_000_000), rounds, paths, seed)
    return distribution_experiment(
        parse_distribution(text_arg("distribution", 4800)),
        _num_arg("bankroll", 1000, .01, 1_000_000_000, cast=float),
        _num_arg("fixed", .02, 0, 1, cast=float), rounds, paths, seed,
    )


def _record(player, game_id, wagered, returned):
    player.record_result(game_id, wagered, returned)


def player_brief(player) -> dict:
    """顶栏要的轻量玩家信息"""
    d = player.to_dict()
    return {
        "username": player.pid,
        "credits": d["credits"],
        "games_played": d["games_played"],
        "games_won": d["games_won"],
        "win_rate": d["win_rate"],
        "net": d["net"],
        "total_wagered": d["total_wagered"],
        "total_returned": d["total_returned"],
        "bankrupt": credit_manager.is_bankrupt(player),
    }
