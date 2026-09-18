"""欧式轮盘（European Roulette，单 0）。

- 0~36 共 37 个号码，1 和 0 均为绿色；
- 押注项与赔率：
    单号 straight: 35:1     红/黑 color: 1:1    单/双 odd_even: 1:1
    低(1-18)/高(19-36) low_high: 1:1
    打 1-12/13-24/25-36: 2:1    列 1/2/3: 2:1
- 0 为绿色，红黑/单双/低高对 0 一律判输。
"""
from .base import BaseGame, GameError, GameResult, GameStep

# 欧洲轮盘红色号码（标准排列）
RED_NUMBERS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
BLACK_NUMBERS = {n for n in range(1, 37)} - RED_NUMBERS

COLOR_NAMES = {"red": "红", "black": "黑", "green": "绿"}


def color_of(number: int) -> str:
    if number == 0:
        return "green"
    return "red" if number in RED_NUMBERS else "black"


def _as_int(value, error_msg: str) -> int:
    """把用户输入安全转成 int，失败抛出 GameError 而不是崩 500。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise GameError(error_msg)


class Roulette(BaseGame):
    name = "轮盘"
    description = "欧式轮盘（37 格单 0）：押号、押颜色、押区间，种类丰富。"
    id = "roulette"

    def payouts(self):
        return [
            ("单号", "35:1"),
            ("红/黑、单/双、低/高", "1:1"),
            ("区域 1-12 / 2打 13-24 / 3打 25-36", "2:1"),
            ("三条列", "2:1"),
        ]

    def rules(self):
        return [
            ("盘面", [
                "欧式轮盘共 37 格：号码 1~36（红黑相间）+ 0（绿色）。",
                "开出 0 时，红/黑、单/双、低/高所有押注一律判输（庄家通吃）。",
            ]),
            ("下注与赔率", [
                "单号 straight：押一个具体号码，赔 35:1。",
                "红/黑、单/双、低(1-18)/高(19-36)：各赔 1:1。",
                "区域(1-12 / 13-24 / 25-36)、列(1/2/3)：各赔 2:1。",
            ]),
            ("庄家优势", ["欧式单 0 轮盘的任意下注项庄家优势恒为 2.70%（37 格中的 0 让庄通吃）。"]),
        ]

    def _round(self, bet: int, options: dict) -> tuple:
        """转轮一次并结算，返回 (number, result)。

        唯一随机数消费点；play() 与 build_steps() 共用，保证动画与结算一致。
        """
        self._check_bet(bet)
        number = self._spin()
        return number, self._settle_number(
            number, options.get("kind"), options.get("value"), bet)

    def _spin(self) -> int:
        """转一次轮盘，返回开出的号码（唯一随机数消费点）。"""
        return self.rng.randint(0, 36)

    def _settle_number(self, number: int, kind, value, bet: int) -> GameResult:
        """按已开出的号码给单个玩家结算（纯计算，不再消费随机数）。"""
        hit, multiplier = self._resolve(kind, value, number)
        pick_name = self._pick_name(kind, value)
        if hit:
            message = f"开出 {self._ball(number)}，押中【{pick_name}】赔 {multiplier}:1"
            return GameResult(True, bet * (1 + multiplier), bet, message, self._details(number))
        message = f"开出 {self._ball(number)}，押【{pick_name}】未中"
        return GameResult(False, 0, bet, message, self._details(number))

    def play(self, bet: int, options: dict) -> GameResult:
        _, result = self._round(bet, options)
        return result

    def build_steps(self, bet: int, options: dict) -> tuple:
        """产物：转盘旋转（动画参数）-> 结果。"""
        self._check_bet(bet)
        kind = options.get("kind")
        value = options.get("value")
        # 先解析规则使非法下注尽早抛错，再消费随机数
        self._pick_name(kind, value)
        number, result = self._round(bet, options)
        final = result.to_dict()
        steps = [
            GameStep(0, "spin", {"target": number, "color": color_of(number)}),
            GameStep(1, "result", final),
        ]
        return steps, final

    # ---------------- 规则解析 ----------------
    def _resolve(self, kind, value, number):
        """返回 (是否命中, 倍数)。非法输入抛出 GameError。"""
        if kind == "straight":
            return number == _as_int(value, "请选择要押的号码"), 35
        if kind == "color":
            return color_of(number) == value, 1
        if kind == "odd_even":
            if number == 0:
                return False, 1
            return (number % 2 == 1) == (value == "odd"), 1
        if kind == "low_high":
            if number == 0:
                return False, 1
            return (number <= 18) == (value == "low"), 1
        if kind == "dozen":
            lo = {"1": 1, "2": 13, "3": 25}.get(str(value))
            if lo is None:
                raise GameError("无效的区域(dozen)选项")
            return lo <= number <= lo + 11, 2
        if kind == "column":
            col = {"1": 1, "2": 2, "3": 0}.get(str(value))   # 第 3 列按 number%3==0 判定
            if col is None:
                raise GameError("无效的列(column)选项")
            return number != 0 and number % 3 == col, 2
        raise GameError("无效的轮盘下注选项")

    def _pick_name(self, kind, value) -> str:
        """投注项的中文名。
        注意：用 if/elif 而非 dict 字面量，避免无关分支被急切求值（如押单号 17 时
        dozen/column 查表的 int(value) 会触发 KeyError）。
        """
        if kind == "straight":
            return f"号 {value}"
        if kind == "color":
            return COLOR_NAMES.get(value, value)
        if kind == "odd_even":
            return "单数" if value == "odd" else "双数"
        if kind == "low_high":
            return "低区 1-18" if value == "low" else "高区 19-36"
        if kind == "dozen":
            return {1: "1-12", 2: "13-24", 3: "25-36"}[int(value)]
        if kind == "column":
            return f"第{value}列"
        return str(value)

    @staticmethod
    def _ball(number: int) -> str:
        return f"{COLOR_NAMES[color_of(number)]} {number}"

    @staticmethod
    def _details(number: int) -> dict:
        return {"number": number, "color": color_of(number), "red_numbers": sorted(RED_NUMBERS)}

    # ---------------- 多人牌桌钩子（见 casino/tables.py） ----------------
    # 牌桌押注键约定为 "kind:value"（如 color:red），与 _resolve 的参数一一对应，
    # 因此押注项可以直接在桌面上当字符串键使用。
    table_ready = True
    table_note = "全桌押同一个开奖号码：下注窗口结束一起转轮，押中按赔率派彩。"

    def table_picks(self) -> dict:
        return {
            "color:red": "红 1:1", "color:black": "黑 1:1",
            "odd_even:odd": "单 1:1", "odd_even:even": "双 1:1",
            "low_high:low": "低 1-18 1:1", "low_high:high": "高 19-36 1:1",
            "dozen:1": "1-12 2:1", "dozen:2": "13-24 2:1", "dozen:3": "25-36 2:1",
        }

    def run_round(self) -> dict:
        """公共牌局：转一次轮盘，全桌共享（唯一随机数消费点）。"""
        return {"number": self._spin()}

    def round_board(self, round_data: dict) -> dict:
        number = round_data["number"]
        return {"number": number, "color": color_of(number), "red_numbers": sorted(RED_NUMBERS)}

    def round_steps(self, round_data: dict) -> list:
        """公共动画：转盘旋转 -> 开奖号码。"""
        board = self.round_board(round_data)
        return [GameStep(0, "spin", {"target": board["number"], "color": board["color"]}),
                GameStep(1, "result", {"board": board})]

    def round_summary(self, round_data: dict) -> str:
        board = self.round_board(round_data)
        return f"开出 {COLOR_NAMES[board['color']]} {board['number']}"

    def settle_on(self, round_data: dict, pick: str, bet: int) -> GameResult:
        if pick not in self.table_picks():
            raise GameError("无效的轮盘押注项")
        kind, _, value = str(pick).partition(":")
        return self._settle_number(round_data["number"], kind, value, bet)