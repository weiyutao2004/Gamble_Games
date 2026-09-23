"""德州扑克（对庄版 · Ultimate Texas Hold'em）。

规则原型是赌场里的 **Ultimate Texas Hold'em（终极德州）**，本项目中对外显示为「德州扑克」。
想玩"玩家互相对赌"的真·德州扑克（底池 / 行动顺序 / 加注弃牌 / 边池），见 casino/rooms.py
的多人房间（前端 static/js/room.js）。

为什么是"对庄版"而不是真·德州？
真正的德州扑克是玩家互相对战：底池、边池、轮流行动、加注/跟注/弃牌、盲注轮转——
那由本项目的**多人对战房间**实现（casino/rooms.py + 前端 static/js/room.js）。
本文件是赌场里的"对庄版"：玩家只跟庄家比牌；终极德州（Ultimate Texas Hold'em）是
真实赌场里最接近实战感觉的对庄玩法——**分三条街下注，且越早下注倍数越大**，
逼你在信息最少的时候判断底牌强度，这正是真实德州里"位置与下注尺度"的核心。

对局流程：
    1. 开局同时下 **底注(Ante)** 与 **盲注(Blind)**（等额），可选 **三条(Trips)** 边注；
    2. 发 2 张底牌给玩家、2 张暗牌给庄家（此时还没有公共牌）；
       翻牌前：【4 倍下注】/【3 倍下注】，或【过牌】把决定权留到后面；
    3. 开 3 张翻牌。若翻牌前过了牌：【2 倍下注】或【过牌】；
    4. 开转牌与河牌。若两次都过了牌：【1 倍下注】或【弃牌】（输掉底注与盲注）；
    5. 摊牌：双方各用「2 张底牌 + 5 张公共牌」中最强的 5 张比大小。

结算（标准 Ultimate Texas Hold'em 口径）：
- 庄家需 **一对或更大** 才算合格；
- 庄家不合格：**底注退还**（不输不赢），下注(Play)与盲注照常按胜负结算；
- 玩家赢：底注 1:1（庄家合格时）、下注 1:1、盲注按赔付表；
- 平局：底注、下注、盲注全部退还；
- 玩家输：底注、下注、盲注全输；
- **盲注只在赢的时候按表派彩**，牌型不到顺子则原样退还（不输不赢）；
- **三条边注与胜负无关**，只看玩家最终牌型，独立结算。
"""
from __future__ import annotations

from ..cards import Deck, HAND_NAMES, best_hand, hand_name
from .base import BaseGame, GameError, GameStep

# 各阶段允许的下注倍数（倍数 × 底注）。越早下注越贵，这是本玩法的核心张力。
STAGE_MULTIPLIERS = {
    "preflop": (4, 3),      # 翻牌前：只有 2 张底牌，敢下就下大的
    "flop": (2,),           # 翻牌后
    "river": (1,),          # 河牌后：最后机会，不下就只能弃牌
}

# 庄家合格线：一对或更大（比赌场德州的"一对 4"更宽松，所以底注更容易被吃）
DEALER_QUALIFY_RANK = 1

# 盲注赔付表：牌型等级 -> 净赔率。不到顺子（等级 < 4）原样退还。
# 同花是 3:2，积分是整数，按 blind * 3 // 2 向下取整（见 blind_payout）。
_BLIND_PAYTABLE = {
    8: ("同花顺", 50),
    7: ("四条", 10),
    6: ("葫芦", 3),
    5: ("同花", 1.5),
    4: ("顺子", 1),
}
ROYAL_FLUSH_BLIND = 500          # 皇家同花顺单列，500:1

# 三条边注赔付表：牌型等级 -> 净赔率（与胜负无关，只看玩家最终牌型）
_TRIPS_PAYTABLE = {
    8: ("同花顺", 40),
    7: ("四条", 30),
    6: ("葫芦", 8),
    5: ("同花", 7),
    3: ("三条", 3),
}
ROYAL_FLUSH_TRIPS = 50


def _is_royal(score: tuple) -> bool:
    """皇家同花顺 = 同花顺且顶牌为 A。"""
    return score[0] == 8 and score[1] == 14


def blind_payout(blind: int, score: tuple) -> tuple:
    """盲注派彩（仅在玩家获胜时调用）。

    返回 (返还给玩家的积分, 档位说明)。含本金：
    - 牌型 >= 顺子：本金 + 净赢；
    - 不到顺子：原样退还（不输不赢）。

    同花 3:2 在积分为奇数时会除不尽，这里统一向下取整（对玩家略不利，
    但避免出现小数积分；tests/test_holdem.py 里有用例锁定这个口径）。
    """
    if _is_royal(score):
        return blind * (1 + ROYAL_FLUSH_BLIND), "皇家同花顺 500:1"
    entry = _BLIND_PAYTABLE.get(score[0])
    if entry is None:
        return blind, "不到顺子，盲注退还"
    name, mult = entry
    win = blind * 3 // 2 if mult == 1.5 else blind * int(mult)
    label = f"{name} {'3:2' if mult == 1.5 else f'{int(mult)}:1'}"
    return blind + win, label


def trips_payout(trips: int, score: tuple) -> tuple:
    """三条边注派彩（与胜负无关）。返回 (返还积分, 档位说明)。"""
    if trips <= 0:
        return 0, ""
    if _is_royal(score):
        return trips * (1 + ROYAL_FLUSH_TRIPS), "皇家同花顺 50:1"
    entry = _TRIPS_PAYTABLE.get(score[0])
    if entry is None:
        return 0, f"{HAND_NAMES[score[0]]}，三条边注不中"
    name, mult = entry
    return trips * (1 + mult), f"{name} {mult}:1"


def dealer_qualifies(score: tuple) -> bool:
    """庄家是否合格：一对或更大。"""
    return score[0] >= DEALER_QUALIFY_RANK


class UltimateHoldem(BaseGame):
    id = "holdem"
    name = "德州扑克"
    description = "底注+盲注开局，分三条街决定何时下注——越早下注倍数越大；与庄家比最强五张。"
    multi_step = True
    no_mid_reset = True                   # 发牌后不允许中途放弃退款（防套现）

    def __init__(self, seed=None):
        super().__init__(seed)
        self.session = None

    # ---------------- 元信息 ----------------
    def payouts(self):
        return [
            ("盲注 · 皇家同花顺", "500:1"),
            ("盲注 · 同花顺", "50:1"),
            ("盲注 · 四条", "10:1"),
            ("盲注 · 葫芦", "3:1"),
            ("盲注 · 同花", "3:2"),
            ("盲注 · 顺子", "1:1"),
            ("下注(Play)", "1:1"),
            ("底注（庄家不合格）", "退还"),
            ("三条边注 · 三条起", "3:1 ~ 50:1"),
        ]

    def rules(self):
        return [
            ("与赌场普通德州（Casino Hold'em）的区别", [
                "赌场普通德州只有一次「跟注或弃牌」的决定；本玩法分**三条街**下注，"
                "而且**越早下注倍数越大**（翻牌前 4×/3×、翻牌后 2×、河牌后 1×）。",
                "所以真正的博弈是「什么时候下、下多大」——手牌够强就在信息最少时下重注，"
                "这就是真实德州里位置与下注尺度的核心。",
            ]),
            ("开局", [
                "同时下**底注(Ante)**与**盲注(Blind)**，两者等额，所以开局扣 2 倍底注。",
                "可选**三条(Trips)边注**：只看你最终牌型，与输赢无关，三条起赔。",
                "发 2 张底牌给你、2 张暗牌给庄家，此时还没有公共牌。",
            ]),
            ("三次下注机会", [
                "**翻牌前**：【4 倍下注】或【3 倍下注】，或【过牌】把决定留到后面；",
                "**翻牌后**（3 张公共牌）：【2 倍下注】或【过牌】；",
                "**河牌后**（5 张公共牌）：【1 倍下注】或【弃牌】——弃牌输掉底注与盲注。",
                "一局只能下注一次；下注后直接摊牌。",
            ]),
            ("结算", [
                "庄家需**一对或更大**才合格。庄家不合格时**底注退还**，下注与盲注照常结算。",
                "你赢：底注 1:1（庄家合格时）+ 下注 1:1 + 盲注按赔付表。",
                "平局：底注、下注、盲注全部退还。你输：三者全输。",
                "**盲注只在赢的时候按表派彩**，牌型不到顺子则原样退还（不输不赢）。",
                "同花按 3:2 赔，积分除不尽时向下取整。",
            ]),
            ("下注前先看余额", [
                "翻牌前下 4 倍的话，一局总投入 = 底注 + 盲注 + 4×底注 = **6 倍底注**（外加三条边注）。",
                "余额不够时下注会被拒绝，本局仍可【过牌】继续。",
            ]),
        ]

    # ---------------- 追加押注（Play 注） ----------------
    def extra_stake(self, action, options) -> int:
        """下注(play)需要路由层按倍数追加扣款。见 base.BaseGame.extra_stake。"""
        if str(action).lower() != "play":
            return 0
        if self.session is None:
            raise GameError("本局已结束，请重新发牌")
        return self.session["ante"] * self._validate_mult(options)

    def _validate_mult(self, options) -> int:
        """校验本阶段允许的下注倍数，返回合法倍数。"""
        sess = self.session
        if sess["play_bet"]:
            raise GameError("本局已经下过注了")
        allowed = STAGE_MULTIPLIERS[sess["stage"]]
        raw = (options or {}).get("mult")
        try:
            mult = int(raw)
        except (TypeError, ValueError):
            raise GameError("请指定下注倍数")
        if mult not in allowed:
            names = " / ".join(f"{m} 倍" for m in allowed)
            raise GameError(f"当前阶段只能下 {names}")
        return mult

    # ---------------- 发牌 ----------------
    def begin(self, bet: int, options: dict) -> dict:
        """bet 即底注；盲注自动等额。options 可带 trips（三条边注额）。

        注意：路由层只扣了 bet（底注）这一份，盲注与三条边注由本方法通过
        extra_on_begin 告知路由层补扣（见 base.BaseGame.extra_on_begin）。
        """
        self._check_bet(bet)
        if self.session is not None:
            raise GameError("还有未结算的对局，请先下注或弃牌")

        trips = self._parse_trips(options, bet)
        deck = Deck(rng=self.rng)
        self.session = {
            "ante": bet,
            "blind": bet,
            "trips": trips,
            "play_bet": 0,
            "play_mult": 0,
            "stage": "preflop",
            "deck": deck,
            "player_hole": deck.draw(2),
            "dealer_hole": deck.draw(2),
            "board": [],
            "events": [f"下底注 {bet} + 盲注 {bet}" + (f" + 三条边注 {trips}" if trips else "")],
        }

        state = self._state("翻牌前：现在下注是 4 倍或 3 倍，也可以过牌等翻牌")
        state["steps"] = [
            GameStep(i, "deal", {"zone": "player", "card": str(c)}).to_dict()
            for i, c in enumerate(self.session["player_hole"])
        ] + [
            GameStep(2 + i, "deal", {"zone": "dealer", "card": "?", "hidden": True}).to_dict()
            for i in range(2)
        ]
        return state

    def extra_on_begin(self, bet: int, options: dict) -> int:
        """开局除底注外还要补扣：盲注（等额）+ 可选三条边注。"""
        return bet + self._parse_trips(options, bet)

    @staticmethod
    def _parse_trips(options, ante) -> int:
        raw = (options or {}).get("trips", 0)
        try:
            trips = int(raw or 0)
        except (TypeError, ValueError):
            raise GameError("三条边注金额不合法")
        if trips < 0:
            raise GameError("三条边注不能为负")
        if trips > ante:
            raise GameError("三条边注不能超过底注")
        return trips

    # ---------------- 动作 ----------------
    def action(self, action: str, options: dict, credits: int = 0) -> dict:
        if self.session is None:
            raise GameError("本局已结束，请先下注并重新发牌")
        act = str(action).lower()

        if act == "check":
            return self._check()
        if act == "play":
            return self._play(options)
        if act == "fold":
            return self._fold()
        raise GameError("无效动作：仅支持 下注(play) / 过牌(check) / 弃牌(fold)")

    def _check(self) -> dict:
        """过牌：翻开下一条街，把下注机会留到后面（但倍数会变小）。"""
        sess = self.session
        if sess["stage"] == "preflop":
            new_cards = sess["deck"].draw(3)
            sess["board"].extend(new_cards)
            sess["stage"] = "flop"
            sess["events"].append("翻牌前过牌，开出翻牌")
            message = "翻牌后：现在下注是 2 倍，也可以再过牌等河牌"
        elif sess["stage"] == "flop":
            new_cards = sess["deck"].draw(2)
            sess["board"].extend(new_cards)
            sess["stage"] = "river"
            sess["events"].append("翻牌后过牌，开出转牌与河牌")
            message = "河牌后：最后机会——下 1 倍，或者弃牌"
        else:
            raise GameError("河牌后不能过牌，请【1 倍下注】或【弃牌】")

        state = self._state(message)
        state["steps"] = [
            GameStep(i, "deal", {"zone": "board", "card": str(c)}).to_dict()
            for i, c in enumerate(new_cards)
        ]
        return state

    def _play(self, options) -> dict:
        """下注：锁定 Play 注，补齐剩余公共牌后摊牌。"""
        sess = self.session
        mult = self._validate_mult(options)          # 路由层已按同一结果扣过款
        sess["play_mult"] = mult
        sess["play_bet"] = sess["ante"] * mult
        sess["events"].append(f"{mult} 倍下注（{sess['play_bet']} 积分）")

        # 补齐到 5 张公共牌
        missing = 5 - len(sess["board"])
        new_cards = sess["deck"].draw(missing) if missing else []
        sess["board"].extend(new_cards)
        return self._showdown(new_cards)

    def _fold(self) -> dict:
        """弃牌（只允许在河牌后）：输掉底注与盲注，三条边注仍照常结算。"""
        sess = self.session
        if sess["stage"] != "river":
            raise GameError("只有在河牌后才能弃牌，之前可以【过牌】")

        ante, blind, trips = sess["ante"], sess["blind"], sess["trips"]
        player_score, player_five = best_hand(sess["player_hole"] + sess["board"])
        trips_back, trips_label = trips_payout(trips, player_score)

        total_bet = ante + blind + trips
        amount = trips_back
        desc = f"弃牌，输掉底注与盲注 {ante + blind} 积分"
        if trips:
            desc += f"；三条边注：{trips_label}"
        sess["events"].append(desc)

        result = self._state(desc, settled=True, won=amount > total_bet, amount=amount,
                             total_bet=total_bet, player_five=player_five,
                             folded=True, trips_label=trips_label)
        self.session = None
        payload = {k: v for k, v in result.items() if k != "steps"}
        result["steps"] = [GameStep(0, "result", payload).to_dict()]
        return result

    # ---------------- 摊牌 ----------------
    def _showdown(self, new_board_cards) -> dict:
        sess = self.session
        ante, blind, play, trips = sess["ante"], sess["blind"], sess["play_bet"], sess["trips"]

        player_score, player_five = best_hand(sess["player_hole"] + sess["board"])
        dealer_score, dealer_five = best_hand(sess["dealer_hole"] + sess["board"])
        qualified = dealer_qualifies(dealer_score)

        total_bet = ante + blind + play + trips
        trips_back, trips_label = trips_payout(trips, player_score)

        if player_score > dealer_score:
            # 底注：庄家合格才 1:1，不合格则退还
            ante_back = ante * 2 if qualified else ante
            play_back = play * 2
            blind_back, blind_label = blind_payout(blind, player_score)
            amount = ante_back + play_back + blind_back + trips_back
            desc = (f"你的【{hand_name(player_five)}】胜庄家【{hand_name(dealer_five)}】"
                    f"（{'庄家合格' if qualified else '庄家不合格，底注退还'}）")
        elif player_score < dealer_score:
            if qualified:
                amount = trips_back                    # 底注/下注/盲注全输
                desc = f"庄家【{hand_name(dealer_five)}】胜你的【{hand_name(player_five)}】"
            else:
                # 庄家不合格：底注退还，下注与盲注仍按输处理
                amount = ante + trips_back
                desc = f"庄家不合格（{hand_name(dealer_five)}）但牌更大，底注退还"
            blind_label = "输"
        else:
            amount = ante + play + blind + trips_back  # 三者全退
            blind_label = "平局退还"
            desc = f"双方同为【{hand_name(player_five)}】，平局，底注/下注/盲注全部退还"

        if trips:
            desc += f"；三条边注：{trips_label}"
        sess["events"].append(desc)

        result = self._state(desc, settled=True, won=amount > total_bet, amount=amount,
                             total_bet=total_bet, player_five=player_five,
                             dealer_five=dealer_five, qualified=qualified,
                             blind_label=blind_label, trips_label=trips_label)
        self.session = None

        steps = [GameStep(i, "deal", {"zone": "board", "card": str(c)}).to_dict()
                 for i, c in enumerate(new_board_cards)]
        steps += [GameStep(len(steps) + i, "deal", {"zone": "dealer", "card": c, "hidden": False}).to_dict()
                  for i, c in enumerate(result["dealer"]["cards"])]
        payload = {k: v for k, v in result.items() if k != "steps"}
        steps.append(GameStep(len(steps), "result", payload).to_dict())
        result["steps"] = steps
        return result

    # ---------------- 查询 / 放弃 ----------------
    def current_state(self) -> dict:
        if self.session is None:
            return {"active": False}
        stage_hint = {
            "preflop": "翻牌前：可下 4 倍 / 3 倍，或过牌",
            "flop": "翻牌后：可下 2 倍，或过牌",
            "river": "河牌后：可下 1 倍，或弃牌",
        }[self.session["stage"]]
        return {"active": True, "data": self._state(f"对局进行中 · {stage_hint}")}

    def reset_session(self) -> int:
        if self.session is None:
            return 0
        sess = self.session
        # Play 注只会在"下注即摊牌"那一步出现，不存在下了注还没结算的中间态
        refund = sess["ante"] + sess["blind"] + sess["trips"]
        self.session = None
        return refund

    # ---------------- 状态快照 ----------------
    def _state(self, message, settled=False, won=False, amount=0, total_bet=None,
               player_five=None, dealer_five=None, qualified=None, folded=False,
               blind_label="", trips_label="") -> dict:
        sess = self.session
        ante = sess["ante"]
        stage = sess["stage"]
        # 未摊牌时绝不把庄家底牌发给前端，否则 F12 一看就穿帮
        reveal_dealer = settled and dealer_five is not None
        allowed = STAGE_MULTIPLIERS[stage] if not settled else ()
        return {
            "settled": settled,
            "won": won,
            "amount": amount,
            "total_bet": total_bet if total_bet is not None else ante + sess["blind"] + sess["trips"],
            "message": message,
            "events": sess["events"],
            "stage": stage,
            "ante": ante,
            "blind": sess["blind"],
            "trips": sess["trips"],
            "play_bet": sess["play_bet"],
            "play_mult": sess["play_mult"],
            "allowed_mults": list(allowed),
            "bet_options": [{"mult": m, "amount": ante * m} for m in allowed],
            "can_check": (not settled) and stage in ("preflop", "flop"),
            "can_fold": (not settled) and stage == "river",
            "folded": folded,
            "qualified": qualified,
            "blind_label": blind_label,
            "trips_label": trips_label,
            "player": {
                "cards": [str(c) for c in sess["player_hole"]],
                "best": [str(c) for c in player_five] if player_five else [],
                "name": hand_name(player_five) if player_five else "",
            },
            "dealer": {
                "cards": [str(c) for c in sess["dealer_hole"]] if reveal_dealer else ["?", "?"],
                "best": [str(c) for c in dealer_five] if dealer_five else [],
                "name": hand_name(dealer_five) if dealer_five else "",
            },
            "board": {"cards": [str(c) for c in sess["board"]]},
        }
