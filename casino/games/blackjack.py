"""二十一点（Blackjack）。

玩法说明：
- 先下注，再"发牌"开始本局（两张 vs 庄家两张，庄家一张明牌）；
- 玩家可多次【要牌】，也可【停牌】；手牌点数超过 21 即爆牌判负；
- 手牌只有两张时可【双倍下注】——押注翻倍并只能再要一张，之后立即结算；
- 庄家在牌面值达到 17 或以上时停牌（软 17 也停）；
- 赔率：天然黑杰克(Blackjack) 3:2，普通胜 1:1，平局退还。
- 本局为多步对局：回合状态保存在 self.session，直到结算后才清空。
"""
from __future__ import annotations

from ..cards import Deck, blackjack_value, is_blackjack
from .base import BaseGame, GameError, GameStep


class Blackjack(BaseGame):
    id = "blackjack"
    name = "二十一点"
    description = "要牌使总点数尽量接近 21 但不能超过；庄家 17 点停牌。"
    multi_step = True
    no_mid_reset = True                   # 发牌后不允许中途放弃退款

    def __init__(self, seed=None):
        super().__init__(seed)
        self.session = None          # 当前进行中的对局，None 表示无进行中的局

    def payouts(self):
        return [
            ("Blackjack（A + 10 点）", "3:2"),
            ("普通获胜", "1:1"),
            ("平局", "退还押注"),
            ("双倍下注", "赢得 2:1"),
        ]

    def rules(self):
        return [
            ("目标", ["与庄家比点数：总点数尽量接近 21 但不能超过，超过 21 即爆牌判负。"]),
            ("计点方式", [
                "A 计 1 或 11 点（自动取更有利者），2~10 按面值，J、Q、K 计 10 点。",
            ]),
            ("对局流程", [
                "先下注并【发牌】：玩家两张全亮、庄家两张（第 1 张明牌，其余暗牌）。",
                "玩家可反复【要牌 Hit】或【停牌 Stand】；手牌只有两张时可【双倍 Double】——押注翻倍、只能再要一张，随后立即结算。",
                "玩家爆牌即输；庄家在牌面值达到 17 或以上才停牌（含软 17，即 A 按 11 计为 17 也停）。",
            ]),
            ("赔付", [
                "天然黑杰克（A + 10 点组成 21）赔 3:2；普通获胜 1:1。",
                "双方同为黑杰克或点数相同则平局，退还全部押注。",
                "双倍下注获胜按翻倍后的押注结算。",
            ]),
        ]

    # ---------------- 发牌（begin） ----------------
    def begin(self, bet: int, options: dict) -> dict:
        self._check_bet(bet)
        if self.session is not None:
            raise GameError("还有未结算的对局，请先【停牌】或【重置】")

        deck = Deck(decks=6, rng=self.rng)
        player_hand = deck.draw(2)
        dealer_hand = deck.draw(2)
        sess = {
            "bet": bet,
            "deck": deck,
            "player_hand": player_hand,
            "dealer_hand": dealer_hand,
            "doubled": False,
            "events": ["发牌完成"],
        }

        # 玩家天然黑杰克：直接结算（3:2），除非庄家也是黑杰克 -> 平局
        if is_blackjack(player_hand):
            self.session = sess
            return self._settle(player_hand, opening=True)

        # 其余情况进入正常对局
        self.session = sess
        state = self._state("发牌完成，请选择动作")
        # 发牌动画：玩家两张 -> 庄家明牌（暗牌由前端用 "?" 占位）
        state["steps"] = [
            GameStep(i, "deal", {"zone": "player", "card": str(c)}).to_dict()
            for i, c in enumerate(player_hand)
        ] + [
            GameStep(2, "deal", {"zone": "dealer", "card": str(dealer_hand[0])}).to_dict()
        ]
        return state

    # ---------------- 后续动作（action） ----------------
    def extra_stake(self, action: str, options: dict) -> int:
        """双倍下注需要路由层再扣 1 倍原注。见 base.BaseGame.extra_stake。"""
        if str(action).lower() == "double":
            if self.session is None:
                raise GameError("本局已结束，请重新发牌")
            return self.session["bet"]
        return 0

    def action(self, action: str, options: dict, credits: int = 0) -> dict:
        if self.session is None:
            raise GameError("本局已结束，请先下注并重新发牌")
        if self.session.get("status") == "settled":
            raise GameError("本局已结算，请重新发牌")

        act = str(action).lower()

        if act == "hit":
            card = self.session["deck"].draw(1)[0]
            self.session["player_hand"].append(card)
            self.session["events"].append(f"要牌：{card}")
            if blackjack_value(self.session["player_hand"]) > 21:
                return self._settle((card,))
            state = self._state("继续：要牌 / 停牌 ？")
            state["steps"] = [GameStep(0, "deal", {"zone": "player", "card": str(card)}).to_dict()]
            return state

        if act == "stand":
            return self._settle()

        if act == "double":
            if len(self.session["player_hand"]) != 2:
                raise GameError("只有在手牌为两张时才能双倍下注")
            # 补缴的押注已由路由层校验并扣除，这里直接执行翻倍
            self.session["bet"] *= 2
            self.session["doubled"] = True
            self.session["events"].append("双倍下注，再要一张牌")
            card = self.session["deck"].draw(1)[0]
            self.session["player_hand"].append(card)
            self.session["events"].append(f"要牌：{card}")
            return self._settle((card,))

        raise GameError("无效动作：仅支持 hit / stand / double")

    # ---------------- 查询当前对局状态（用于切换游戏后恢复） ----------------
    def current_state(self) -> dict:
        """返回当前进行中对局的展示状态；无对局或已结算则 active=False。"""
        if self.session is None or self.session.get("status") == "settled":
            return {"active": False}
        return {
            "active": True,
            "data": self._state("对局进行中，请继续操作"),
        }

    # ---------------- 重置（放弃本局并退还押注） ----------------
    def reset_session(self) -> int:
        if self.session is None:
            return 0
        refund = self.session["bet"]
        self.session = None
        return refund

    # ---------------- 内部结算逻辑 ----------------
    def _dealer_play(self, sess):
        """庄家补牌至 17 点以上，并记录事件"""
        while blackjack_value(sess["dealer_hand"]) < 17:
            card = sess["deck"].draw(1)[0]
            sess["dealer_hand"].append(card)
            sess["events"].append(f"庄家要牌：{card}")

    def _settle(self, player_deals=(), *, opening: bool = False) -> dict:
        """结算当前 session，清空对局并返回完整结果 dict。"""
        sess = self.session
        if sess is None:
            raise GameError("没有可结算的对局")
        # 庄家必须把牌打完再比
        self._dealer_play(sess)

        p_total = blackjack_value(sess["player_hand"])
        d_total = blackjack_value(sess["dealer_hand"])
        player_down = is_blackjack(sess["player_hand"])
        dealer_down = is_blackjack(sess["dealer_hand"])

        bet = sess["bet"]
        # --- 判定 ---
        if p_total > 21:
            won, amount, desc = False, 0, "玩家爆牌，庄家胜"
        elif dealer_down and not player_down:
            won, amount, desc = False, 0, "庄家天然 Blackjack"
        elif player_down and not dealer_down:
            won, amount, desc = True, bet + int(bet * 1.5), "玩家 Blackjack！赔率 3:2"
        elif d_total > 21:
            won, amount, desc = True, bet * 2, "庄家爆牌，玩家胜"
        elif p_total > d_total:
            won, amount, desc = True, bet * 2, f"玩家 {p_total} 点胜 庄家 {d_total} 点"
        elif p_total < d_total:
            won, amount, desc = False, 0, f"庄家 {d_total} 点胜 玩家 {p_total} 点"
        else:
            won, amount, desc = False, bet, f"双方 {p_total} 点，平局退注"

        sess["status"] = "settled"
        result = self._state(desc, settled=True, won=won, amount=amount)
        self.session = None
        # 先发玩家的新牌。已有明牌留在桌上，暗牌原地翻开，庄家补牌再逐张发出。
        steps = [
            GameStep(index, "deal", {"zone": "player", "card": str(card)}).to_dict()
            for index, card in enumerate(player_deals)
        ]
        for index, card in enumerate(result["dealer"]["cards"]):
            if index == 0 and not opening:
                continue
            step_type = "reveal" if index == 1 and not opening else "deal"
            steps.append(GameStep(len(steps), step_type, {"zone": "dealer", "card": card}).to_dict())
        steps.append(GameStep(len(steps), "result", result.copy()).to_dict())
        result["steps"] = steps
        return result

    def _state(self, message, won=False, amount=0, settled=False) -> dict:
        sess = self.session
        p_total = blackjack_value(sess["player_hand"])
        dealer_hand = sess["dealer_hand"]
        return {
            "settled": settled,
            "won": won,
            "amount": amount,
            "total_bet": sess["bet"],
            "message": message,
            "events": sess["events"],
            "doubled": sess["doubled"],
            "player": {
                "cards": [str(c) for c in sess["player_hand"]],
                "total": p_total,
                "blackjack": is_blackjack(sess["player_hand"]),
            },
            "dealer": {
                "cards": [str(c) for c in dealer_hand] if settled else [str(dealer_hand[0]), "?"],
                "total": blackjack_value(dealer_hand) if settled else None,
            },
            "can_double": (not settled) and len(sess["player_hand"]) == 2 and not sess["doubled"],
        }
