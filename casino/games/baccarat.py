"""百家乐（Baccarat）。

规则要点（与常见赌场一致）：
- 发庄、闲各 2 张牌，点数 = 牌面之和的个位数，接近 9 者胜；
- 双方任意一方拿到天然 8 或 9（Natural）立即定胜负，不再补牌；
- 否则按"第三者补牌规则"补牌（补几张见函数注释）；
- 押注项：庄 / 闲 / 和：
    闲胜 1:1；庄胜 1:0.95（抽 5% 佣金）；和 8:1；闲与庄在下注"和"之外平局时退还。
"""
from ..cards import Deck, Card, baccarat_total
from ..config import BACCARAT_COMMISSION
from .base import BaseGame, GameError, GameResult, GameStep

COMMISSION = BACCARAT_COMMISSION


# 第三者补牌规则 ------------------------------------------------------------------
def player_wants_third(player_total: int) -> bool:
    """闲家：0~5 点必须补牌，6~7 点停牌。"""
    return player_total <= 5


def banker_wants_third(banker_total: int, player_third: Card | None) -> bool:
    """庄家的补牌决策，取决于闲家是否补了第三张：

    - 闲家未补（点数 6/7）：庄 0~5 补，6~7 停；
    - 闲家补了第三张 T：查标准规则表（庄 0~2 必补；3 视 T≠8；4 视 T∈2-7；
      5 视 T∈4-7；6 视 T∈{6,7}；7 停）。
    """
    if player_third is None:
        return banker_total <= 5
    third = player_third.value
    if banker_total <= 2:
        return True
    if banker_total == 3:
        return third != 8
    if banker_total == 4:
        return 2 <= third <= 7
    if banker_total == 5:
        return 4 <= third <= 7
    if banker_total == 6:
        return third in (6, 7)
    return False  # banker_total >= 7 停


class Baccarat(BaseGame):
    id = "baccarat"
    name = "百家乐"
    description = "押注庄家或闲家，点数接近 9 的一方获胜；和盘赔 8 倍。"

    def __init__(self, seed=None):
        super().__init__(seed)
        self.picks = {"banker": "庄", "player": "闲", "tie": "和"}

    def payouts(self):
        return [
            ("闲家", "1:1"),
            ("庄家", "0.95:1（抽 5% 佣金）"),
            ("和局", "8:1"),
        ]

    def rules(self):
        return [
            ("目标", ["押注庄家（Banker）或闲家（Player），比“点数更接近 9”的一方获胜；也可押和（Tie）。"]),
            ("点数计算", [
                "A 计 1 点；2~9 按面值；10、J、Q、K 计 0 点（人头牌不计算）。",
                "两手牌点数相加后只取个位数：如 7+6=13 → 3 点。",
            ]),
            ("发牌与补牌", [
                "庄、闲各先发 2 张；任一方为天然 8 或 9（Natural）立即定胜负，不再补牌。",
                "否则闲家 0~5 点补第三张、6~7 点停；庄家按“闲家是否补牌及点数”查标准补牌表。",
            ]),
            ("赔付", [
                "闲胜 1:1；庄胜 0.95:1（抽取 5% 佣金）；和 8:1。",
                "押庄/闲时若开和，押注退还（不输不赢）。",
            ]),
        ]

    def _run_round(self) -> dict:
        """执行一次百家乐的发牌与补牌，返回这一过程的完整信息。

        这是唯一的随机数消费点；play() 与 build_steps() 共用同一结果，
        保证"分步动画"与"最终结算"完全一致。
        """
        deck = Deck(decks=8, rng=self.rng)
        p1, b1, p2, b2 = deck.draw(4)              # 发 4 张：闲1/庄1/闲2/庄2
        player_cards = [p1, p2]
        banker_cards = [b1, b2]

        # 揭露顺序：闲1 -> 庄1 -> 闲2 -> 庄2（前端按此顺序发牌动画）
        order = [("player", p1), ("banker", b1), ("player", p2), ("banker", b2)]

        player_total = baccarat_total(player_cards)
        banker_total = baccarat_total(banker_cards)

        # 天然 8/9：双方都不补牌
        natural = player_total >= 8 or banker_total >= 8
        player_extra = banker_extra = None
        if not natural:
            if player_wants_third(player_total):
                player_extra = deck.draw(1)[0]
                order.append(("player", player_extra))
                if banker_wants_third(banker_total, player_extra):
                    banker_extra = deck.draw(1)[0]
                    order.append(("banker", banker_extra))
            elif banker_wants_third(banker_total, None):
                banker_extra = deck.draw(1)[0]
                order.append(("banker", banker_extra))

        if player_extra:
            player_cards.append(player_extra)
        if banker_extra:
            banker_cards.append(banker_extra)

        final_p = baccarat_total(player_cards)
        final_b = baccarat_total(banker_cards)
        if final_p > final_b:
            winner = "player"
        elif final_b > final_p:
            winner = "banker"
        else:
            winner = "tie"

        return {
            "order": order,                  # [(zone, Card), ...] 按揭示顺序
            "player_cards": player_cards,
            "banker_cards": banker_cards,
            "player_total": final_p,
            "banker_total": final_b,
            "winner": winner,
            "natural": natural,
            "player_draw": player_extra is not None,
            "banker_draw": banker_extra is not None,
        }

    def _settle_result(self, bet: int, pick: str, r: dict) -> GameResult:
        """根据押注与单局结果计算结算（纯计算，不再消费随机数）。"""
        final_p, final_b, winner = r["player_total"], r["banker_total"], r["winner"]
        bet_name = self.picks[pick]
        win_name = self.picks[winner]

        if pick == winner:
            if winner == "tie":
                amount = bet * 9                     # 8:1，含本金
                message = f"和局！庄闲各 {final_p} 点，押对 和，赔 8:1"
            elif winner == "player":
                amount = bet * 2                     # 1:1
                message = f"闲家 {final_p} 点 胜 庄家 {final_b} 点，押中 闲，赔 1:1"
            else:
                amount = bet + int(bet * (1 - COMMISSION))   # 1:0.95，抽水
                message = f"庄家 {final_b} 点 胜 闲家 {final_p} 点，押中 庄，赔 0.95:1（抽水 5%）"
            won = True
        elif winner == "tie" and pick in ("banker", "player"):
            amount = bet                             # 平局退回押金
            won = False
            message = f"庄闲和点为 {final_p}，押注退回"
        else:
            amount = 0
            won = False
            message = (f"开牌【{win_name}】胜，"
                       f"闲 {final_p} 点 vs 庄 {final_b} 点，押注【{bet_name}】未中")

        details = {
            "pick": pick,
            "winner": winner,
            "player_cards": [str(c) for c in r["player_cards"]],
            "banker_cards": [str(c) for c in r["banker_cards"]],
            "player_total": final_p,
            "banker_total": final_b,
            "natural": r["natural"],
        }
        return GameResult(won, amount, bet, message, details)

    def play(self, bet: int, options: dict) -> GameResult:
        self._check_bet(bet)
        pick = options.get("pick", "player")
        if pick not in self.picks:
            raise GameError("请选择：庄(banker) / 闲(player) / 和(tie)")
        r = self._run_round()
        return self._settle_result(bet, pick, r)

    def build_steps(self, bet: int, options: dict) -> tuple:
        """产物：按 闲1->庄1->闲2->庄2->(补牌)->结果 的分步发牌动画。"""
        self._check_bet(bet)
        pick = options.get("pick", "player")
        if pick not in self.picks:
            raise GameError("请选择：庄(banker) / 闲(player) / 和(tie)")

        r = self._run_round()
        steps = []
        for i, (zone, card) in enumerate(r["order"]):
            steps.append(GameStep(i, "deal", {"zone": zone, "card": str(card)}))
        final = self._settle_result(bet, pick, r).to_dict()
        steps.append(GameStep(len(steps), "result", final))
        return steps, final

    # ---------------- 多人牌桌钩子（见 casino/tables.py） ----------------
    table_ready = True
    table_note = "同一局牌面供全桌下注：下注窗口结束统一开牌，押中按赔率派彩。"

    def table_picks(self) -> dict:
        return {"player": "闲 1:1", "banker": "庄 0.95:1", "tie": "和 8:1"}

    def run_round(self) -> dict:
        """公共牌局：发一次牌，全桌共享（唯一随机数消费点）。"""
        return self._run_round()

    def round_board(self, round_data: dict) -> dict:
        r = round_data
        return {
            "winner": r["winner"],
            "winner_name": self.picks[r["winner"]],
            "player_cards": [str(c) for c in r["player_cards"]],
            "banker_cards": [str(c) for c in r["banker_cards"]],
            "player_total": r["player_total"],
            "banker_total": r["banker_total"],
            "natural": r["natural"],
        }

    def round_steps(self, round_data: dict) -> list:
        """公共发牌动画：闲1 -> 庄1 -> 闲2 -> 庄2 -> (补牌) -> 牌面结果。"""
        steps = [GameStep(i, "deal", {"zone": zone, "card": str(card)})
                 for i, (zone, card) in enumerate(round_data["order"])]
        steps.append(GameStep(len(steps), "result", {"board": self.round_board(round_data)}))
        return steps

    def round_summary(self, round_data: dict) -> str:
        board = self.round_board(round_data)
        return f"{board['winner_name']}胜 · 闲 {board['player_total']} : 庄 {board['banker_total']}"

    def settle_on(self, round_data: dict, pick: str, bet: int) -> GameResult:
        if pick not in self.picks:
            raise GameError("请选择：庄(banker) / 闲(player) / 和(tie)")
        return self._settle_result(bet, pick, round_data)