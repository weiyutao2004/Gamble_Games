"""骰宝（Sic Bo / 大小）。

三颗骰子摇点，押注项目与赔率：
- 大 (11~17) / 小 (4~10)：1:1，开全围时大/小均输
- 单 / 双：1:1（全围判单双输，与部分赌场规则一致）
- 任一全围（三颗点数相同）：24:1
- 指定全围（指定某点数三颗相同）：180:1
- 具体点数总和：4/17=50:1，5/16=18:1，6/15=14:1，7/14=12:1，8/13=8:1，9~12=6:1
"""
from .base import BaseGame, GameError, GameResult, GameStep

# 点数总和赔率表（value -> 赔率倍数，不含本金）
SUM_PAYOUT = {
    4: 50, 5: 18, 6: 14, 7: 12, 8: 8, 9: 6,
    10: 6, 11: 6, 12: 6, 13: 8, 14: 12, 15: 14, 16: 18, 17: 50,
}

# 选择项中文名
TYPE_NAMES = {
    "big": "大", "small": "小", "odd": "单", "even": "双",
    "triple_any": "任一全围", "triple_specific": "指定全围", "sum": "点数",
}


def settle_bet(kind, value, dice) -> tuple:
    """纯函数：根据 3 颗骰子结果判定投注是否命中。

    参数：
        kind  : big/small  |  odd/even  |  triple_any / triple_specific  |  sum
        value : triple_specific 时的点数(1-6)、sum 时的点数(4-17)
        dice  : [x, y, z] 三颗骰子的点数
    返回：(是否命中, 赔率倍数)。未命中时倍率为 0。
    """
    total = sum(dice)
    is_triple = dice[0] == dice[1] == dice[2]

    if kind in ("big", "small"):
        if is_triple:                      # 全围时大小皆输
            return False, 1
        return (total >= 11 if kind == "big" else total <= 10), 1
    if kind in ("odd", "even"):
        if is_triple:                      # 全围时单双判负（部分赌场规则）
            return False, 1
        return (total % 2 == 1) == (kind == "odd"), 1
    if kind == "triple_any":
        return is_triple, 24
    if kind == "triple_specific":
        try:
            target = int(value)
        except (TypeError, ValueError):
            raise GameError("指定全围的点数必须在 1~6 之间")
        if target not in range(1, 7):
            raise GameError("指定全围的点数必须在 1~6 之间")
        return is_triple and dice[0] == target, 180
    if kind == "sum":
        try:
            target = int(value)
        except (TypeError, ValueError):
            raise GameError("点数总和的取值范围是 4~17")
        if target not in SUM_PAYOUT:
            raise GameError("点数总和的取值范围是 4~17")
        return total == target, SUM_PAYOUT[target]
    raise GameError("无效的骰宝下注选项")


class SicBo(BaseGame):
    id = "sicbo"
    name = "骰宝"
    description = "三颗骰子比大小、单双与点数，全围押单点大赢。"

    def payouts(self):
        return [
            ("大 / 小", "1:1（开全围输）"),
            ("单 / 双", "1:1（开全围输）"),
            ("任一全围", "24:1"),
            ("指定全围", "180:1"),
            ("点数 4~17", "6:1 ~ 50:1"),
        ]

    def rules(self):
        return [
            ("目标", ["三颗骰子摇点，玩家押注点数结果，命中即按赔率派彩（含本金返还）。"]),
            ("大 / 小 / 单 / 双", [
                "大：三骰合计 11~17；小：合计 4~10（各赔 1:1）。",
                "单：合计为奇数；双：合计为偶数（各赔 1:1）。",
                "三颗同点（全围）时，大/小/单/双全部判输。",
            ]),
            ("全围", [
                "任一全围：三颗任意同点（111~666），赔 24:1。",
                "指定全围：押中某个具体点数三颗全同（如押 3 开出 333），赔 180:1。",
            ]),
            ("点数总和", [
                "押三骰合计正好等于指定点数，赔率随出现概率递减：4/17=50:1、5/16=18:1、6/15=14:1、7/14=12:1、8/13=8:1、9~12=6:1。",
            ]),
        ]

    def _roll(self) -> dict:
        """摇出三颗骰子，返回该局公共数据（唯一随机数消费点）。"""
        dice = [self.rng.randint(1, 6) for _ in range(3)]
        total = sum(dice)
        is_triple = dice[0] == dice[1] == dice[2]
        symbols = ["⚀", "⚁", "⚂", "⚃", "⚄", "⚅"]
        syms = [symbols[d - 1] for d in dice]

        return {
            "dice": dice,
            "dice_symbols": syms,
            "total": total,
            "is_triple": is_triple,
        }

    def _settle_dice(self, rolled: dict, kind, value, bet: int) -> GameResult:
        """按已摇出的骰子给单个玩家结算（纯计算，不再消费随机数）。"""
        dice = rolled["dice"]
        total = rolled["total"]
        hit, multiplier = settle_bet(kind, value, dice)
        amount = bet * (1 + multiplier) if hit else 0
        pick_name = TYPE_NAMES.get(kind, "")
        details = {
            "dice": dice, "dice_symbols": rolled["dice_symbols"], "total": total,
            "is_triple": rolled["is_triple"], "kind": kind, "value": value,
            "multiplier": multiplier if hit else None,
        }
        if hit:
            message = f"骰子 {score_line(dice)} 合计 {total} 点，押中【{pick_name}】赔 {multiplier}:1"
            return GameResult(True, amount, bet, message, details)
        else:
            message = f"骰子 {score_line(dice)} 合计 {total} 点，押【{pick_name}】未中"
            return GameResult(False, amount, bet, message, details)

    def _round(self, bet: int, options: dict) -> tuple:
        """摇出 3 颗骰子并结算，返回 (dice, symbols, result)（单人模式入口）。

        play() 与 build_steps() 共用 _roll 的结果，保证动画与结算一致。
        """
        self._check_bet(bet)
        rolled = self._roll()
        return rolled["dice"], rolled["dice_symbols"], self._settle_dice(
            rolled, options.get("kind"), options.get("value"), bet)

    def play(self, bet: int, options: dict) -> GameResult:
        _, _, result = self._round(bet, options)
        return result

    def build_steps(self, bet: int, options: dict) -> tuple:
        """产物：摇盅动画 -> 三颗骰子逐个亮出 -> 结果。"""
        dice, syms, result = self._round(bet, options)
        steps = [GameStep(0, "shake", {})]
        for i, (d, s) in enumerate(zip(dice, syms), start=1):
            steps.append(GameStep(i, "dice", {"dice": d, "symbol": s}))
        final = result.to_dict()
        steps.append(GameStep(len(steps), "result", final))
        return steps, final

    # ---------------- 多人牌桌钩子（见 casino/tables.py） ----------------
    # 牌桌上只开放"一眼看懂"的押法（大小单双/任一全围）；指定全围、点数总和
    # 属单人玩法，放到牌桌上会让注区过于拥挤。
    table_ready = True
    table_note = "全桌押同一把骰子：下注窗口结束一起摇骰，押中按赔率派彩。"

    def table_picks(self) -> dict:
        return {
            "big": "大 1:1", "small": "小 1:1",
            "odd": "单 1:1", "even": "双 1:1",
            "triple_any": "任一全围 24:1",
        }

    def run_round(self) -> dict:
        """公共牌局：摇一次子，全桌共享（唯一随机数消费点）。"""
        return self._roll()

    def round_board(self, round_data: dict) -> dict:
        rolled = round_data
        return {
            "dice": rolled["dice"],
            "dice_symbols": rolled["dice_symbols"],
            "total": rolled["total"],
            "is_triple": rolled["is_triple"],
        }

    def round_steps(self, round_data: dict) -> list:
        """公共摇骰动画：盅晃动 -> 三颗逐个亮出 -> 结果。"""
        steps = [GameStep(0, "shake", {})]
        for i, (d, s) in enumerate(zip(round_data["dice"], round_data["dice_symbols"]), start=1):
            steps.append(GameStep(i, "dice", {"dice": d, "symbol": s}))
        steps.append(GameStep(len(steps), "result", {"board": self.round_board(round_data)}))
        return steps

    def round_summary(self, round_data: dict) -> str:
        rolled = round_data
        tag = "全围" if rolled["is_triple"] else ("大" if rolled["total"] >= 11 else "小")
        return f"{score_line(rolled['dice'])} 合计 {rolled['total']} 点 · {tag}"

    def settle_on(self, round_data: dict, pick: str, bet: int) -> GameResult:
        if pick not in self.table_picks():
            raise GameError("无效的骰宝押注项")
        return self._settle_dice(round_data, pick, None, bet)


# 供结果文案使用的简易分隔（如 3-5-2）
def score_line(dice):
    return "-".join(str(d) for d in dice)