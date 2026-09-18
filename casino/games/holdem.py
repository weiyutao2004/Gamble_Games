"""德州扑克 · 赌场版（Casino Hold'em）。

为什么是"赌场版"而不是真·德州？
本项目所有游戏都是**对庄结算**（玩家 vs 庄家，赔率固定）。真正的德州扑克是
玩家互相对战、有底池/盲注/多轮加注/边池，那是另一套对局编排系统，不是一个
游戏类能承载的。赌场德州是真实赌场里的标准玩法，玩家只和庄家比牌，正好套进
本项目已有的多步对局模式（同二十一点 / 电子梭哈）。

对局流程：
1. 下**底注（Ante）**并发牌：玩家 2 张底牌、庄家 2 张暗牌、3 张公共牌（翻牌）；
2. 玩家二选一：
   - **弃牌（fold）**：直接输掉底注，本局结束；
   - **跟注（call）**：再押 **2 倍底注**，继续发转牌与河牌；
3. 摊牌：双方各用「2 张底牌 + 5 张公共牌」中最强的 5 张比大小。

结算规则（标准赌场德州）：
- 庄家需要**一对 4 或更大**才算"合格"；
- 庄家不合格：**底注按赔付表派彩，跟注原样退还**（跟注不输不赢）；
- 庄家合格且玩家赢：底注按赔付表派彩，**跟注 1:1**；
- 庄家合格且玩家输：底注与跟注全输；
- 平局：底注与跟注**全部退还**。

底注赔付表（按玩家最终牌型，与输赢无关，只要赢就按这个赔）：
    皇家同花顺 100:1 · 同花顺 20:1 · 四条 10:1 · 葫芦 3:1 · 同花 2:1 · 顺子及以下 1:1
"""
from __future__ import annotations

from ..cards import Deck, best_hand, hand_name
from .base import BaseGame, GameError, GameStep

# 跟注额 = 底注 × 该倍数（标准赌场德州为 2 倍）
CALL_MULTIPLIER = 2

# 庄家合格线：至少一对 4（一对且对子点数 >= 4，或任何比一对更大的牌型）
DEALER_QUALIFY_PAIR = 4

# 底注赔付表：(牌型等级, 净赔率)。等级见 cards.HAND_NAMES
_ANTE_PAYTABLE = {
    7: 10,   # 四条
    6: 3,    # 葫芦
    5: 2,    # 同花
}


def ante_multiplier(score: tuple) -> tuple:
    """按玩家最终牌型返回 (底注净赔率, 该档位的中文名)。"""
    rank, tiebreak = score
    if rank == 8:                                    # 同花顺 / 皇家同花顺
        return (100, "皇家同花顺") if tiebreak == 14 else (20, "同花顺")
    if rank in _ANTE_PAYTABLE:
        from ..cards import HAND_NAMES
        return _ANTE_PAYTABLE[rank], HAND_NAMES[rank]
    return 1, "顺子及以下"                            # 顺子/三条/两对/一对/高牌都是 1:1


def dealer_qualifies(score: tuple) -> bool:
    """庄家是否合格：一对 4 或更大。

    evaluate_hand 对"一对"返回的比值元组里，首位就是对子的点数
    （_groups_tiebreak 按 (出现次数, 点数) 降序展平），所以直接取 [0] 比较。
    """
    rank, tiebreak = score
    if rank >= 2:                                    # 两对及以上一定合格
        return True
    if rank == 1:                                    # 一对：要看对子大小
        return tiebreak[0] >= DEALER_QUALIFY_PAIR
    return False                                     # 高牌不合格


class CasinoHoldem(BaseGame):
    id = "holdem"
    name = "德州扑克（赌场版）"
    description = "下底注发牌，看过翻牌后选择跟注或弃牌；与庄家比最强五张。"
    multi_step = True
    no_mid_reset = True                   # 发牌后不允许中途放弃退款（防套现）

    def __init__(self, seed=None):
        super().__init__(seed)
        self.session = None

    # ---------------- 元信息 ----------------
    def payouts(self):
        return [
            ("底注 · 皇家同花顺", "100:1"),
            ("底注 · 同花顺", "20:1"),
            ("底注 · 四条", "10:1"),
            ("底注 · 葫芦", "3:1"),
            ("底注 · 同花", "2:1"),
            ("底注 · 顺子及以下", "1:1"),
            ("跟注（庄家合格且玩家胜）", "1:1"),
            ("庄家不合格", "跟注退还"),
        ]

    def rules(self):
        return [
            ("目标", [
                "用你的 2 张底牌 + 5 张公共牌，组成最强的 5 张，比庄家大即可获胜。",
                "牌型等级：同花顺 > 四条 > 葫芦 > 同花 > 顺子 > 三条 > 两对 > 一对 > 高牌。",
            ]),
            ("对局流程", [
                "1) 下【底注】并发牌：你 2 张明牌，庄家 2 张暗牌，外加 3 张公共牌（翻牌）。",
                "2) 看过翻牌后二选一：【弃牌】直接输掉底注；【跟注】再押 2 倍底注继续。",
                "3) 跟注后发出转牌与河牌（共 5 张公共牌），亮出庄家底牌摊牌比大小。",
            ]),
            ("庄家合格线", [
                "庄家需要**一对 4 或更大**才算合格。",
                "庄家不合格：底注照常按赔付表派彩，**跟注原样退还**（这是玩家的优势所在）。",
            ]),
            ("赔付", [
                "底注按你的最终牌型查表：皇家同花顺 100:1、同花顺 20:1、四条 10:1、葫芦 3:1、同花 2:1、顺子及以下 1:1。",
                "跟注在「庄家合格且你赢」时按 1:1 派彩；庄家合格且你输则底注跟注全输。",
                "平局：底注与跟注全部退还。",
            ]),
            ("小贴士", [
                "跟注要押 2 倍底注，所以一局最多投入 3 倍底注，下注前请预留余额。",
                "弃牌只输掉底注，但赌场德州里翻牌后弃牌的期望通常不如跟注——除非牌面实在没救。",
            ]),
        ]

    # ---------------- 追加押注（跟注） ----------------
    def extra_stake(self, action, options) -> int:
        """跟注需要路由层再扣 2 倍底注。见 base.BaseGame.extra_stake。"""
        if str(action).lower() == "call":
            if self.session is None:
                raise GameError("本局已结束，请重新发牌")
            if self.session.get("called"):
                raise GameError("本局已经跟过注了")
            return self.session["ante"] * CALL_MULTIPLIER
        return 0

    # ---------------- 发牌 ----------------
    def begin(self, bet: int, options: dict) -> dict:
        self._check_bet(bet)
        if self.session is not None:
            raise GameError("还有未结算的对局，请先【跟注】或【弃牌】")

        deck = Deck(rng=self.rng)
        player_hole = deck.draw(2)
        dealer_hole = deck.draw(2)
        flop = deck.draw(3)

        self.session = {
            "ante": bet,
            "deck": deck,
            "player_hole": player_hole,
            "dealer_hole": dealer_hole,
            "board": flop,
            "called": False,
            "events": ["发牌完成：翻牌已开"],
        }

        state = self._state("看过翻牌了，请选择【跟注】或【弃牌】")
        steps = [GameStep(i, "deal", {"zone": "player", "card": str(c)}).to_dict()
                 for i, c in enumerate(player_hole)]
        steps += [GameStep(len(steps) + i, "deal", {"zone": "dealer", "card": "?", "hidden": True}).to_dict()
                  for i in range(2)]
        steps += [GameStep(len(steps) + i, "deal", {"zone": "board", "card": str(c)}).to_dict()
                  for i, c in enumerate(flop)]
        state["steps"] = steps
        return state

    # ---------------- 跟注 / 弃牌 ----------------
    def action(self, action: str, options: dict, credits: int = 0) -> dict:
        if self.session is None:
            raise GameError("本局已结束，请先下注并重新发牌")
        act = str(action).lower()

        if act == "fold":
            return self._settle_fold()
        if act == "call":
            return self._settle_call()
        raise GameError("无效动作：仅支持 跟注(call) / 弃牌(fold)")

    def _settle_fold(self) -> dict:
        """弃牌：输掉底注，庄家牌不亮（与真实赌场一致）。"""
        sess = self.session
        ante = sess["ante"]
        sess["events"].append("弃牌，输掉底注")
        result = self._state(f"弃牌，输掉底注 {ante} 积分",
                             settled=True, won=False, amount=0, total_bet=ante)
        self.session = None
        payload = {k: v for k, v in result.items() if k != "steps"}
        result["steps"] = [GameStep(0, "result", payload).to_dict()]
        return result

    def _settle_call(self) -> dict:
        """跟注：发转牌河牌，摊牌结算。"""
        sess = self.session
        if sess["called"]:
            raise GameError("本局已经跟过注了")
        sess["called"] = True

        turn_river = sess["deck"].draw(2)
        sess["board"].extend(turn_river)
        sess["events"].append("跟注，发出转牌与河牌")

        ante = sess["ante"]
        call_bet = ante * CALL_MULTIPLIER
        total_bet = ante + call_bet

        player_score, player_five = best_hand(sess["player_hole"] + sess["board"])
        dealer_score, dealer_five = best_hand(sess["dealer_hole"] + sess["board"])
        qualified = dealer_qualifies(dealer_score)
        mult, tier = ante_multiplier(player_score)

        # --- 派彩（amount 为返还给玩家的总额，含本金）---
        if player_score > dealer_score:
            if qualified:
                amount = ante * (1 + mult) + call_bet * 2
                desc = f"你的【{hand_name(player_five)}】胜庄家【{hand_name(dealer_five)}】，底注 {mult}:1 + 跟注 1:1"
            else:
                amount = ante * (1 + mult) + call_bet          # 跟注退还
                desc = f"庄家不合格，底注 {mult}:1 派彩，跟注退还"
        elif player_score < dealer_score:
            if qualified:
                amount = 0
                desc = f"庄家【{hand_name(dealer_five)}】胜你的【{hand_name(player_five)}】，底注与跟注全输"
            else:
                # 庄家不合格但牌更大：底注仍按赔付表派彩，跟注退还
                amount = ante * (1 + mult) + call_bet
                desc = f"庄家不合格（{hand_name(dealer_five)}），底注 {mult}:1 派彩，跟注退还"
        else:
            amount = total_bet
            desc = f"双方同为【{hand_name(player_five)}】，平局，底注与跟注全部退还"

        sess["events"].append(desc)
        result = self._state(desc, settled=True, won=amount > total_bet,
                             amount=amount, total_bet=total_bet,
                             player_five=player_five, dealer_five=dealer_five,
                             qualified=qualified, ante_mult=mult, ante_tier=tier)
        self.session = None

        # --- 动画：转牌、河牌，再亮庄家两张，最后结果横幅 ---
        steps = [GameStep(i, "deal", {"zone": "board", "card": str(c)}).to_dict()
                 for i, c in enumerate(turn_river)]
        steps += [GameStep(len(steps) + i, "deal", {"zone": "dealer", "card": str(c), "hidden": False}).to_dict()
                  for i, c in enumerate(result["dealer"]["cards"])]
        payload = {k: v for k, v in result.items() if k != "steps"}
        steps.append(GameStep(len(steps), "result", payload).to_dict())
        result["steps"] = steps
        return result

    # ---------------- 查询进行中对局 ----------------
    def current_state(self) -> dict:
        if self.session is None:
            return {"active": False}
        return {"active": True, "data": self._state("对局进行中，请选择【跟注】或【弃牌】")}

    def reset_session(self) -> int:
        if self.session is None:
            return 0
        # 只退底注：跟注只会在结算那一步发生，不存在"跟了注还没结算"的中间态
        refund = self.session["ante"]
        self.session = None
        return refund

    # ---------------- 状态快照 ----------------
    def _state(self, message, settled=False, won=False, amount=0, total_bet=None,
               player_five=None, dealer_five=None, qualified=None,
               ante_mult=0, ante_tier="") -> dict:
        sess = self.session
        ante = sess["ante"]
        board = sess["board"]
        # 未摊牌时庄家两张牌不能泄露给前端，否则 F12 就能看穿
        reveal_dealer = settled and dealer_five is not None
        return {
            "settled": settled,
            "won": won,
            "amount": amount,
            "total_bet": total_bet if total_bet is not None else ante,
            "message": message,
            "events": sess["events"],
            "ante": ante,
            "call_bet": ante * CALL_MULTIPLIER,
            "called": sess["called"],
            "can_call": not settled,
            "can_fold": not settled,
            "qualified": qualified,
            "ante_mult": ante_mult,
            "ante_tier": ante_tier,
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
            "board": {"cards": [str(c) for c in board]},
        }
