"""扑克 · 梭哈比大小（简化版）。

玩家与“庄家”各发 5 张牌（同一副牌），按标准牌型等级比较：
同花顺 > 四条 > 葫芦 > 同花 > 顺子 > 三条 > 两对 > 一对 > 高牌。
- 玩家胜：1:1；输：没收押注；平局（牌型与最大点数完全相同）：退还押注。
"""
from ..cards import Deck, evaluate_hand, hand_name
from .base import BaseGame, GameResult, GameStep


class Poker(BaseGame):
    id = "poker"
    name = "扑克（梭哈）"
    description = "玩家与庄家各发五张牌，牌型大者胜；同牌型比最大点数。"

    def payouts(self):
        return [("比牌胜负", "1:1（平局退还押注）")]

    def rules(self):
        return [
            ("目标", ["玩家与“庄家”各发 5 张牌（同一副牌），比较标准牌型大小。"]),
            ("牌型等级", [
                "同花顺 > 四条 > 葫芦 > 同花 > 顺子 > 三条 > 两对 > 一对 > 高牌。",
                "同为一种牌型时，依次比较最大点数；点数完全相同视为平局。",
            ]),
            ("赔付", [
                "玩家胜：1:1；玩家输：押注归庄。",
                "平局（牌型与最大点数完全相同）：退还押注。",
            ]),
        ]

    # ---------------- 一局逻辑 ----------------
    def _round(self):
        deck = Deck(rng=self.rng)
        player_hand = deck.draw(5)
        dealer_hand = deck.draw(5)
        return player_hand, dealer_hand

    def _settle(self, bet, player_hand, dealer_hand):
        player_rank = evaluate_hand(player_hand)
        dealer_rank = evaluate_hand(dealer_hand)
        player_name = hand_name(player_hand)
        dealer_name = hand_name(dealer_hand)

        if player_rank > dealer_rank:
            won, amount = True, bet * 2
            verdict = f"玩家【{player_name}】胜 庄家【{dealer_name}】"
        elif player_rank < dealer_rank:
            won, amount = False, 0
            verdict = f"玩家【{player_name}】负 庄家【{dealer_name}】"
        else:
            won, amount = False, bet
            verdict = f"双方都是【{player_name}】，炸平退注"

        details = {
            "player_cards": [str(c) for c in player_hand],
            "dealer_cards": [str(c) for c in dealer_hand],
            "player_hand_name": player_name,
            "dealer_hand_name": dealer_name,
        }
        message = verdict
        return GameResult(won, amount, bet, message, details)

    def play(self, bet: int, options: dict) -> GameResult:
        self._check_bet(bet)
        player_hand, dealer_hand = self._round()
        return self._settle(bet, player_hand, dealer_hand)

    def build_steps(self, bet: int, options: dict) -> tuple:
        """产物：逐张发牌步骤（玩家 5 张 → 庄家 5 张）→ 结果。"""
        self._check_bet(bet)
        player_hand, dealer_hand = self._round()
        steps = []
        # 玩家 5 张逐张亮出
        for i, card in enumerate(player_hand):
            steps.append(GameStep(i, "deal", {"zone": "player", "card": str(card)}))
        # 庄家 5 张逐张亮出
        for i, card in enumerate(dealer_hand, start=len(player_hand)):
            steps.append(GameStep(i, "deal", {"zone": "dealer", "card": str(card)}))
        final = self._settle(bet, player_hand, dealer_hand).to_dict()
        steps.append(GameStep(len(steps), "result", final))
        return steps, final
