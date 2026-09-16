"""REST API 蓝图。

接口一览：
    GET  /api/games                  -> 游戏菜单（含赔率说明，供前端动态渲染）
    POST /api/games/<gid>/play       -> 一次性游戏：下注 + 即时结算
                                         多步游戏：发牌（开始本局）
    POST /api/games/<gid>/action     -> 多步游戏动作：hit / stand / double
    POST /api/games/<gid>/reset      -> 放弃多步对局，退还押注
    GET  /api/stats                  -> 玩家积分与统计
    POST /api/reset                  -> 重置玩家与全部对局

资金流约定（所有游戏统一）：
1. 请求到达时先从玩家余额扣除下注额；
2. 一次性游戏 / 多步游戏结算时，把 amount（含本金与派彩）加回余额；
3. 多步游戏（黑杰克）中，额外双倍下注在动作执行时由路由补收；
4. 所有返回体里的 bet/amount/net 均为整数积分。
"""
from flask import Blueprint, jsonify, request

from ..games.base import GameError
from ..store import get_player, reset_player
from ..lending import apply_loan, repay_loan, default_loan, credit_manager
from ..concurrency import with_state_lock

bp = Blueprint("api", __name__)


class _BadArg(Exception):
    """A client-supplied numeric parameter is invalid."""


def _num_arg(name, default, lo=None, hi=None, cast=int, source=None):
    raw = request.args.get(name) if source is None else source.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = cast(raw)
    except (TypeError, ValueError):
        raise _BadArg(f"参数 {name} 必须是数字")
    if lo is not None and value < lo:
        raise _BadArg(f"参数 {name} 不能小于 {lo}")
    if hi is not None and value > hi:
        raise _BadArg(f"参数 {name} 不能大于 {hi}")
    return value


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
# 下注对局（一次性游戏结算；多步游戏发牌）
# ---------------------------------------------------------------------------
@bp.post("/api/games/<gid>/play")
@with_state_lock
def api_play(gid):
    from ..games import get_registry
    game = get_registry().get(gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404

    data = request.get_json(silent=True) or {}
    bet = data.get("bet", 0)
    options = data.get("options", {}) or {}
    player = get_player()
    # 破产保护：资不抵债（权益 < 0）时禁止下注
    if credit_manager.is_bankrupt("player"):
        return jsonify({"ok": False, "error": "您已资不抵债（破产），请先在【借贷】中偿还部分欠款后再下注"}), 400

    deducted = False
    try:
        try:
            bet = int(bet)
        except (TypeError, ValueError):
            raise GameError("下注金额必须是数字")
        if bet > player.credits:
            raise GameError("余额不足")
        if not player.deduct(bet):
            raise GameError("余额不足")
        deducted = True

        if game.multi_step:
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
        state["phase"] = "settled" if state.get("settled", False) else "playing"
        player.save()
        # steps：一次性游戏取自 _steps；多步游戏（state["steps"]）在手牌/结算时生成
        steps_out = state.get("_steps", state.get("steps", []))
        return jsonify({"ok": True, "steps": steps_out, "data": state, "player": player_brief(player)})
    except (GameError, ValueError, TypeError) as exc:
        if deducted:                  # 仅当确实扣过款时才归还
            player.credit(bet)
        player.save()
        return jsonify({"ok": False, "error": str(exc)}), 400
# ---------------------------------------------------------------------------
# 多步游戏动作（黑杰克 hit / stand / double）
# ---------------------------------------------------------------------------
@bp.post("/api/games/<gid>/action")
@with_state_lock
def api_action(gid):
    from ..games import get_registry
    game = get_registry().get(gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    if not getattr(game, "multi_step", False):
        return jsonify({"ok": False, "error": "该游戏不支持多步动作"}), 400

    data = request.get_json(silent=True) or {}
    action = data.get("action", "")
    options = data.get("options", {}) or {}
    player = get_player()

    try:
        # double 会再投入一倍，先校验余额并暂扣
        extra_deducted = 0
        if str(action).lower() == "double":
            if getattr(game, "session", None) is None:
                raise GameError("本局已结束，请重新发牌")
            extra = game.session["bet"]
            if not player.deduct(extra):
                raise GameError("积分不足，无法双倍下注")
            extra_deducted = extra    # 仅当真正扣款成功后记录，避免误退回送分

        state = game.action(action, options, credits=player.credits)
        if state.get("settled"):
            # 结算入账：返还本金 + 派彩
            player.credit(state["amount"])
            _record(player, game.id, state["total_bet"], state["amount"])
            state["phase"] = "settled"
        else:
            state["phase"] = "playing"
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
@with_state_lock
def api_reset(gid):
    from ..games import get_registry
    game = get_registry().get(gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    # 发牌后不允许取消/放弃对局（防套现；黑杰克/电子梭哈等设置 no_mid_reset=True）
    if getattr(game, "no_mid_reset", False) and getattr(game, "session", None) is not None:
        return jsonify({"ok": False, "error": "本局已在进行中，不能取消（电子梭哈/黑杰克需先换牌或打完结算）"}), 400
    player = get_player()
    refund = game.reset_session()
    if refund:
        player.credit(refund)
        player.save()
    return jsonify({"ok": True, "refund": refund, "player": player_brief(player)})

@bp.get("/api/games/<gid>/state")
@with_state_lock
def api_game_state(gid):
    """查询进行中对局状态（多步游戏如黑杰克，用于切换游戏后恢复局面）"""
    from ..games import get_registry
    game = get_registry().get(gid)
    if game is None:
        return jsonify({"ok": False, "error": "未知游戏"}), 404
    if not getattr(game, "multi_step", False):
        return jsonify({"ok": True, "active": False})
    getter = getattr(game, "current_state", None)
    if getter is None:
        return jsonify({"ok": True, "active": False})
    return jsonify({"ok": True, **getter()})


@bp.post("/api/reset")
@with_state_lock
def api_reset_all():
    player = reset_player()
    # reset_player already clears loans before writing the fresh player state.
    # Cancel all in-progress games; credits have already been reset.
    from ..games import get_registry
    for game in get_registry().values():
        game.reset_session()
    return jsonify({"ok": True, "player": player.to_dict()})


# ---------------------------------------------------------------------------
# 玩家统计
# ---------------------------------------------------------------------------
@bp.get("/api/stats")
@with_state_lock
def api_stats():
    player = get_player()
    d = player.to_dict()
    d["bankrupt"] = credit_manager.is_bankrupt("player")
    return jsonify({"ok": True, "player": d})


@bp.post("/api/loan/apply")
@with_state_lock
def api_loan_apply():
    data = request.get_json(silent=True) or {}
    player_name = data.get("player_name", "player")
    try:
        amount = _num_arg("amount", 0, 1, 10_000_000, source=data)
        days = _num_arg("days", 7, 1, 3650, source=data)
        annual_rate = _num_arg("annual_rate", 0.18, 0.0, 10.0, cast=float, source=data)
    except _BadArg as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify(apply_loan(player_name, amount, days, annual_rate))


@bp.post("/api/loan/repay")
@with_state_lock
def api_loan_repay():
    data = request.get_json(silent=True) or {}
    player_name = data.get("player_name", "player")
    raw = data.get("amount")
    if raw in (None, "", 0, "0"):
        amount = None
    else:
        try:
            amount = _num_arg("amount", None, 0.01, 10_000_000, cast=float, source=data)
        except _BadArg as exc:
            return jsonify({"status": "error", "message": str(exc)}), 400
    return jsonify(repay_loan(player_name, amount=amount))


@bp.get("/api/loan/status")
@with_state_lock
def api_loan_status():
    player_name = request.args.get("player_name", "player")
    loans = credit_manager.get_loans(player_name)
    non_paid = [l for l in loans if l.status != "paid"]
    outstanding = credit_manager.outstanding_total(player_name)
    credits = get_player().credits
    return jsonify({
        "ok": True,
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
        "quota": credit_manager.quota(),
        "available_quota": credit_manager.available_quota(player_name),
        "credits": credits,
        "equity": credits - outstanding,
        "bankrupt": credit_manager.is_bankrupt(player_name),
    })


@bp.post("/api/loan/default")
@with_state_lock
def api_loan_default():
    data = request.get_json(silent=True) or {}
    player_name = data.get("player_name", "player")
    result = default_loan(player_name)
    return jsonify(result)

# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
def _finalize(player, game_id, state: dict):
    """结算入账与统计（一次性游戏或黑杰克 begin/action 结算时调用）。

    state 为对局结果 dict（含 amount / total_bet）。
    """
    player.credit(state["amount"])
    _record(player, game_id, state["total_bet"], state["amount"])


# ---------------------------------------------------------------------------
# 研究模块：概率论与胜率（解析期望 / 赌徒破产 / 蒙特卡洛）
# ---------------------------------------------------------------------------
@bp.get("/api/research/<topic>")
def api_research(topic):
    from ..research import house_table, gamblers_ruin, simulate, strategy_compare, streaks, videopoker_analysis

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
            n = _num_arg("n", 1000, 1, 5_000_000)
            bet = _num_arg("bet", 10, 1, 1_000_000)
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        seed = request.args.get("seed")
        # 从 query 读下注选项（不同游戏键不同，前端传对应键即可）
        options = {}
        for key in ("kind", "value", "pick"):
            if request.args.get(key) is not None:
                options[key] = request.args.get(key)
        return jsonify({"ok": True, "data": simulate(game_id, options, n=n, bet=bet, seed=seed)})
    if topic == "bj_strategy":
        try:
            n = _num_arg("n", 20000, 1, 200_000)
            seed = request.args.get("seed")
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "data": strategy_compare(n=n, seed=seed)})
    if topic == "streaks":
        game_id = request.args.get("game", "roulette")
        try:
            n = _num_arg("n", 10000, 1, 1_000_000)
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        seed = request.args.get("seed")
        options = {}
        for key in ("kind", "value"):
            if request.args.get(key) is not None:
                options[key] = request.args.get(key)
        return jsonify({"ok": True, "data": streaks(game_id, options, n=n, seed=seed)})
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
            n = _num_arg("n", 50000, 1, 1_000_000)
        except _BadArg as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        seed = request.args.get("seed")
        result = videopoker_analysis(strategy=strategy, n=n, seed=seed)
        if "error" in result:
            return jsonify({"ok": False, "error": result["error"]}), 400
        return jsonify({"ok": True, "data": result})
    return jsonify({"ok": False, "error": "未知研究主题"}), 404


def _record(player, game_id, wagered, returned):
    player.record_result(game_id, wagered, returned)


def player_brief(player) -> dict:
    """顶栏要的轻量玩家信息"""
    d = player.to_dict()
    return {
        "credits": d["credits"],
        "games_played": d["games_played"],
        "games_won": d["games_won"],
        "win_rate": d["win_rate"],
        "net": d["net"],
        "total_wagered": d["total_wagered"],
        "total_returned": d["total_returned"],
        "bankrupt": credit_manager.is_bankrupt("player"),
    }
