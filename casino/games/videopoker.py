"""电子梭哈（Video Poker）。下注后发5张牌，选择保留的牌，其余重发一次；按最终牌型查固定赔率派彩。
赔付表（9/6 Jacks or Better）：皇家同花顺800:1、同花顺50:1、四条25:1、葫芦9:1、同花6:1、顺子4:1、三条3:1、两对2:1、一对J+ 1:1、其余0。"""
from __future__ import annotations

from ..cards import Deck, evaluate_hand, hand_name
from .base import BaseGame, GameError, GameStep


# 一对牌点映射（>=J 才派彩）
_PAIR_RANK = {11: "J", 12: "Q", 13: "K", 14: "A"}


def payoff_for_hand(cards) -> tuple:
    """返回 (净赔率, 牌型名)。"""
    return payoff_for_score(evaluate_hand(cards))


def payoff_for_score(score) -> tuple:
    rank, tb = score
    if rank == 8:
        return (800, "皇家同花顺") if tb == 14 else (50, "同花顺")
    t = {7: (25, "四条"), 6: (9, "葫芦"), 5: (6, "同花"), 4: (4, "顺子"), 3: (3, "三条"), 2: (2, "两对")}
    if rank in t:
        return t[rank]
    if rank == 1:
        return (1, f"一对 {_PAIR_RANK[tb[0]]}") if tb[0] >= 11 else (0, "一对（小于J）")
    return (0, "高牌")


def basic_hold(hand):
    """简单持牌策略：有成对牌保留成对牌，否则全换。

    返回要保留的位置索引列表。
    """
    from collections import Counter
    vals = {}
    for i, c in enumerate(hand):
        v = 14 if c.rank == "A" else c.value
        vals.setdefault(v, []).append(i)
    hold_idx = []
    for v, idxs in vals.items():
        if len(idxs) >= 2:           # 成对或三条/四条，保留
            hold_idx.extend(idxs)
    return sorted(hold_idx)


class VideoPoker(BaseGame):
    id = "videopoker"
    name = "电子梭哈"
    description = "发5张牌，选择要保留的牌重发其余，按最终牌型固定赔率派彩。"
    multi_step = True
    no_mid_reset = True

    def __init__(self, seed=None):
        super().__init__(seed)
        self.session = None

    def payouts(self):
        return [("皇家同花顺","800:1"),("同花顺","50:1"),("四条","25:1"),("葫芦","9:1"),("同花","6:1"),("顺子","4:1"),("三条","3:1"),("两对","2:1"),("一对 J/A","1:1")]

    def rules(self):
        return [("目标",["下注后发5张牌，选择保留的牌，其余重发一次；按最终牌型查固定赔率派彩，牌型越大赢得越多。"]),("对局流程",["先下注并【发牌】：开出5张牌。","点击【要保留的牌】逐张勾选，再点【换牌】重发其余牌。","每局只能换一次牌；换完后立即结算。"]),("牌型与赔率",["皇家同花顺800:1、同花顺50:1、四条25:1、葫芦9:1、同花6:1、顺子4:1、三条3:1、两对2:1、一对J或更高1:1。","高牌与一对10或更小不派彩。"]),("小贴士",["一对J以上直接保留；两对/三条/葫芦/四条/同花顺等已成型的牌建议全保留。"])]

    def begin(self, bet, options):
        self._check_bet(bet)
        if self.session is not None:
            raise GameError("还有未结算的对局，请先【换牌】结算或【重置】")
        deck = Deck(rng=self.rng)
        hand = deck.draw(5)
        sess = {"bet": bet, "deck": deck, "hand": hand, "drawn": False, "events": ["发牌完成"]}
        self.session = sess
        state = self._state("发牌完成，请点击要保留的牌，其余将重发")
        state["steps"] = [GameStep(i, "deal", {"zone": "player", "card": str(c)}).to_dict() for i, c in enumerate(hand)]
        return state

    def action(self, action, options, credits=0):
        if self.session is None:
            raise GameError("本局已结束，请先下注并重新发牌")
        if self.session.get("status") == "settled":
            raise GameError("本局已结算，请重新发牌")
        act = str(action).lower()
        if act != "draw":
            raise GameError("无效动作：电子梭哈仅支持 换牌(draw)")
        if self.session.get("drawn"):
            raise GameError("本局已经换过牌了，请重新发牌")
        holds = options.get("holds") if isinstance(options, dict) else None
        if holds is None:
            raise GameError("请选择要保留的牌（holds）")
        try:
            hi = sorted({int(i) for i in holds})
        except (TypeError, ValueError):
            raise GameError("持牌下标不合法")
        if hi and (min(hi) < 0 or max(hi) > 4):
            raise GameError("持牌下标需在0~4之间")
        if len(hi) > 5:
            raise GameError("最多只能保留5张牌")
        deck, old = self.session["deck"], self.session["hand"]
        new_hand = [(old[i] if i in hi else deck.draw(1)[0]) for i in range(5)]
        self.session["hand"] = new_hand
        self.session["drawn"] = True
        self.session["events"].append(f"换牌：保留{len(hi)}张，重发{5-len(hi)}张")
        mult, name = payoff_for_hand(new_hand)
        bet = self.session["bet"]
        won = mult > 0
        amount = bet * (1 + mult) if won else 0
        desc = f"最后牌型【{name}】，赔{mult}:1" if won else f"最终牌型【{name}】，未中奖"
        self.session["status"] = "settled"
        self.session.setdefault("multiplier", mult)
        self.session.setdefault("hand_name", name)
        result = self._state(desc, won=won, amount=amount, settled=True)
        steps = []
        for index, card in enumerate(new_hand):
            if index not in hi:
                steps.append(GameStep(len(steps), "reveal", {
                    "zone": "player", "card": str(card), "index_in_hand": index,
                }).to_dict())
        steps.append(GameStep(len(steps), "result", result.copy()).to_dict())
        result["steps"] = steps
        self.session = None
        return result

    def current_state(self):
        if self.session is None or self.session.get("status") == "settled":
            return {"active": False}
        return {"active": True, "data": self._state("对局进行中，请选择要保留的牌")}

    def reset_session(self):
        if self.session is None:
            return 0
        refund = self.session["bet"]
        self.session = None
        return refund

    def _state(self, message, won=False, amount=0, settled=False):
        sess = self.session
        hand = sess["hand"]
        return {"settled": settled, "won": won, "amount": amount, "total_bet": sess["bet"], "message": message, "events": sess["events"], "drawn": sess["drawn"], "hand": {"cards": [str(c) for c in hand], "name": hand_name(hand)}, "multiplier": sess.get("multiplier", 0), "can_draw": (not settled) and (not sess["drawn"])}
