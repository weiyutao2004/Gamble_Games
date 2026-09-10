"""老虎机（Slots）。

- 3×3 转轮盘面，5 条赔付线：上/中/下三行 + 两条对角线；
- 每个符号带权重（7 最稀有），同一条线同符号 3 连即按赔率表派彩；
- 多条线同时命中时累加；赔率随符号稀有度递增。
"""
from .base import BaseGame, GameResult, GameStep

# 符号、权重与单线赔率（权重越大越常见）
SYMBOLS = ["7", "BAR", "💎", "🍀", "🔔", "🍉", "🍋", "🍒"]
SYMBOL_WEIGHTS = [1, 2, 4, 7, 11, 16, 24, 35]
PAYOUT = {"7": 50, "BAR": 30, "💎": 20, "🍀": 12, "🔔": 8, "🍉": 6, "🍋": 4, "🍒": 2}

# 五条赔付线的坐标（列, 行）—— grid 为 3 列（每列一根转轴），前端逐列停住
LINES = [
    [(0, 0), (1, 0), (2, 0)],   # 顶行 0
    [(0, 1), (1, 1), (2, 1)],   # 中行 1
    [(0, 2), (1, 2), (2, 2)],   # 底行 2
    [(0, 0), (1, 1), (2, 2)],   # 主对角线 3
    [(2, 0), (1, 1), (0, 2)],   # 副对角线 4
]
LINE_NAMES = ["顶行", "中行", "底行", "左上→右下", "左下→右上"]


def settle_lines(grid) -> tuple:
    """纯函数：结算 3×3 盘面上全部 5 条赔付线。

    grid 为 3 列 × 3 行（grid[列][行]）。返回：
        (wins, total_multiplier)
        wins 形如 [{"line", "name", "symbol", "multiplier"}, ...]
    """
    wins = []
    total_multiplier = 0
    for i, positions in enumerate(LINES):
        symbols = [grid[col][row] for col, row in positions]   # (列, 行)
        if len(set(symbols)) == 1:                 # 三点同号
            symbol = symbols[0]
            mult = PAYOUT[symbol]
            wins.append({"line": i, "name": LINE_NAMES[i], "symbol": symbol, "multiplier": mult})
            total_multiplier += mult
    return wins, total_multiplier


class Slots(BaseGame):
    id = "slots"
    name = "老虎机"
    description = "经典 3×3 转轮，五条赔付线，符号 3 连即中奖。"

    def payouts(self):
        return [(f"{s}×3", f"{m} 倍") for s, m in PAYOUT.items()]

    def rules(self):
        return [
            ("盘面", [
                "经典 3×3 转轮（三列 × 三行）。",
                "共 5 条赔付线：上/中/下三行 + 两条对角线。",
            ]),
            ("中奖规则", [
                "任意一条赔付线的 3 个符号相同即中奖，按该符号赔率派彩并返还本金。",
                "多条线同时命中时，赔率累加。",
            ]),
            ("符号赔率", [
                "符号越稀有赔率越高：7=50 倍、BAR=30 倍、💎=20 倍、🍀=12 倍、🔔=8 倍、🍉=6 倍、🍋=4 倍、🍒=2 倍。",
            ]),
        ]

    def _round(self, bet: int, options: dict) -> tuple:
        """旋转一次 3×3 转轮并结算，返回 (grid, result)。

        唯一随机数消费点；play() 与 build_steps() 共用，保证动画与结算一致。
        grid 为 3 列，每列 3 个符号（转轴竖向排列，前端逐列停住）。
        """
        self._check_bet(bet)
        grid = [self.rng.choices(SYMBOLS, weights=SYMBOL_WEIGHTS, k=3) for _ in range(3)]
        wins, total_multiplier = settle_lines(grid)
        if wins:
            amount = bet * (1 + total_multiplier)
            message = f"命中 {len(wins)} 条线，总赔率 {total_multiplier}:1"
            return grid, GameResult(True, amount, bet, message, {"grid": grid, "wins": wins})
        return grid, GameResult(False, 0, bet, "很可惜，这一转没有中奖", {"grid": grid, "wins": wins})

    def play(self, bet: int, options: dict) -> GameResult:
        _, result = self._round(bet, options)
        return result

    def build_steps(self, bet: int, options: dict) -> tuple:
        """产物：三个转轴逐列停住（滚动动画）-> 结果。"""
        grid, result = self._round(bet, options)
        steps = []
        for i, col in enumerate(grid):
            steps.append(GameStep(i, "reel", {"reel": i, "symbols": col}))
        final = result.to_dict()
        steps.append(GameStep(len(steps), "result", final))
        return steps, final