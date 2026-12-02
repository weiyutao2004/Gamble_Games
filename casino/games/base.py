"""游戏抽象基类与统一结果结构。

扩展指南（新增一款游戏只需三步）：
1. 在 casino/games/ 下新建 mygame.py，继承 BaseGame 并实现 play()；
2. 在 casino/games/__init__.py 里把该类加入 build_games()；
3. 前端在 static/js/games.js 的 gameRenderers 里注册同名渲染函数。
之后菜单、接口、统计即全部自动生效。
"""
from abc import ABC, abstractmethod

from ..config import DEFAULT_MAX_BET, DEFAULT_MIN_BET
from ..rng import RNG


class GameError(Exception):
    """规则性错误（下注非法、动作非法等），会被路由层转成 400 返回前端。"""


class GameResult:
    """一次对局的统一结果。

    - won          : 玩家本局是否盈利（净收益 > 0）
    - amount       : 返还给玩家的积分（含本金）。
                     赢：bet*(1+payout)；平：bet；输：0
    - total_bet    : 本局总计投入（黑杰克翻倍后为两倍下注）
    - message      : 供前端直接展示的中文结果文案
    - details      : 详细数据（各家牌面、骰子、轮盘号码等），供前端自定义渲染
    """

    __slots__ = ("won", "amount", "total_bet", "message", "details")

    def __init__(self, won: bool, amount: int, total_bet: int, message: str, details: dict = None):
        self.won = won
        self.amount = int(amount)
        self.total_bet = int(total_bet)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        return {
            "won": self.won,
            "amount": self.amount,
            "total_bet": self.total_bet,
            "net": self.amount - self.total_bet,
            "message": self.message,
            "details": self.details,
            "settled": True,
        }


class GameStep:
    """一个可视化步骤（供前端逐步播放动画）。

    - index : 播放顺序（从 0 开始）
    - type  : 步骤类型，前端 StepController 据此分发动画
    - data  : 该步骤所需的展示数据

    常用 type 约定（前端 games.js 对应实现动画）：
        "deal"   揭示(发)一张牌        data={"zone":"player|banker","card":"A♠","index_in_hand":0,"hidden":false}
        "reveal" 原地翻开或更新一张牌  data={"zone":"player|dealer","card":"A♠"}，可指定 index_in_hand
        "dice"   亮出一颗骰子          data={"dice":5,"symbol":"⚄"}
        "shake"  骰盅晃动（纯动画占位）data={}
        "spin"   轮盘转动              data={"target":17,"color":"red"}
        "reel"   老虎机一列(转轴)停住   data={"reel":0,"symbols":["7","🍋","🍒"]}
        "result" 结算                  data=GameResult.to_dict()
    """

    __slots__ = ("index", "type", "data")

    def __init__(self, index: int, type_: str, data: dict):
        self.index = index
        self.type = type_
        self.data = data or {}

    def to_dict(self) -> dict:
        return {"index": self.index, "type": self.type, "data": self.data}


class BaseGame(ABC):
    """所有游戏的父类。

    字段：
        id          唯一标识（URL 与前端菜单使用）
        name        中文显示名
        description 玩法简介
        min/max_bet 上下注限额（子类可覆盖）
        multi_step  是否多步对局（只有二十一点为 True）
    """

    id = "base"
    name = "基础游戏"
    description = ""
    min_bet = DEFAULT_MIN_BET
    max_bet = DEFAULT_MAX_BET
    multi_step = False
    no_mid_reset = False                     # True 时发牌后禁止中途放弃退款（防套现）

    def __init__(self, seed=None):
        self.rng = RNG(seed if seed is not None else None)
        self._seed = seed                # 记录种子：实例池复制玩家专属实例时保持可复现性

    # ---------------- 元信息 ----------------
    def get_rules(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "min_bet": self.min_bet,
            "max_bet": self.max_bet,
            "multi_step": self.multi_step,
            "table_ready": self.table_ready,     # 前端据此在菜单里提供"多人牌桌"入口
            "table_note": self.table_note,
            "payouts": self.payouts(),   # 各赌法说明表
            "rules": self.rules(),       # 详细规则（章节 -> 要点，前端弹窗）
        }

    def rules(self) -> list:
        """可选：返回详细规则 [(章节标题, [要点, ...]), ...]，前端「游戏规则」弹窗渲染。

        子类未覆盖时默认回退为一行玩法简介。
        """
        return [("玩法简介", [self.description])]

    def payouts(self) -> list:
        """可选：返回 (投注项/插图, 赔率说明) 列表，用于前端展示"""
        return []

    # ---------------- 校验 ----------------
    def _check_bet(self, bet):
        if not isinstance(bet, int) or isinstance(bet, bool) or bet <= 0:
            raise GameError("下注金额必须是正整数")
        if bet < self.min_bet:
            raise GameError(f"该玩法最低下注为 {self.min_bet}")
        if self.max_bet is not None and bet > self.max_bet:
            raise GameError(f"该玩法最高下注为 {self.max_bet}")

    # ---------------- 对局接口 ----------------
    def play(self, bet: int, options: dict) -> GameResult:
        """一次性游戏入口：检查下注 -> 发牌/摇奖 -> 结算，一步到位。

        子类必须实现。options 为各游戏自己的投注选项（如押 庄/闲/和）。
        """
        raise NotImplementedError

    def build_steps(self, bet: int, options: dict) -> tuple:
        """产出一次对局的"可视化步骤序列"，供前端逐步播放动画。

        返回 (steps, final)：
            steps : list[GameStep] —— 按播放顺序排列的步骤
            final : GameResult.to_dict() —— 最终结算结果（含 won/amount/message）

        默认实现只有一个 "result" 步骤（等价于旧的一步出结果），
        因此扑克等无需动画的游戏保持最简，且旧逻辑零改动。
        需要"完整过程"的游戏（百家乐/骰宝/轮盘/老虎机/黑杰克）
        可重写本方法，产出 发牌 / 摇骰 / 转轮 / 转轴 等分步步骤。
        """
        result = self.play(bet, options).to_dict()
        return [GameStep(0, "result", result)], result

    def begin(self, bet: int, options: dict) -> dict:
        """多步游戏（黑杰克）的发牌阶段，返回对局状态 dict。"""
        raise GameError(f"{self.name} 不支持多步对局")

    def action(self, action: str, options: dict, credits: int = 0) -> dict:
        """多步游戏的后续动作（hit/stand/double），返回更新后的状态 dict。"""
        raise GameError(f"{self.name} 不支持多步动作")

    def extra_on_begin(self, bet: int, options: dict) -> int:
        """开局时除下注额(bet)外还要**额外**扣多少（0 表示不额外扣）。

        路由层只认识"一个下注额"，但有些玩法开局就有多个注区。
        例：德州扑克的盲注（与底注等额）与可选的三条边注。
        扣款失败或 begin 抛错时，路由层会把这部分一并退回。
        """
        return 0

    def extra_stake(self, action: str, options: dict) -> int:
        """该动作需要**额外**投入多少积分（0 表示不追加）。

        路由层在调用 action() 之前先按这个数额扣款，扣不动就直接报错，
        动作抛错时也由路由层原样退回。这样"哪个动作要加注、加多少"由各游戏
        自己说了算，路由层不必知道 double / call 这些游戏专属的动作名。

        例：二十一点的 double 追加 1 倍原注；德州扑克（对庄版）的 play 按街追加 N 倍底注。
        """
        return 0

    def reset_session(self) -> int:
        """放弃当前未结算的多步对局；返回应退还给玩家的押注（默认不退）。"""
        return 0

    # ---------------- 多人同桌（牌桌）钩子 ----------------
    # 说明：只有"多人可同时对同一局下注"的游戏才把 table_ready 置 True，
    # 并实现下面 5 个方法。单人模式（play/build_steps/begin/action）与牌桌模式
    # 互不影响、可同时使用；牌桌状态机见 casino/tables.py 顶部说明。
    table_ready = False          # 是否支持多人牌桌
    table_note = ""              # 牌桌玩法提示（前端展示）

    def table_configurations(self) -> dict:
        """公共桌 ID 与该桌游戏实例的构造参数。"""
        return {self.id: {}}

    def table_identity(self) -> dict:
        return {"note": self.table_note}

    def table_picks(self) -> dict:
        """牌桌可下注项 {押注键: 展示名(含赔率)}；前端据此渲染筹码与注区。"""
        raise GameError(f"{self.name} 不支持多人同桌")

    def run_round(self) -> dict:
        """跑一局公共牌局，返回该局数据。

        这是牌桌上唯一的随机数消费点：一局只调用一次，所有下注者共享结果。
        """
        raise GameError(f"{self.name} 不支持多人同桌")

    def round_board(self, round_data: dict) -> dict:
        """把公共牌局数据整理成"公共牌面"（前端静态渲染用，不依赖动画）。"""
        raise GameError(f"{self.name} 不支持多人同桌")

    def round_steps(self, round_data: dict) -> list:
        """公共牌局的动画步骤（前半段：发牌/摇骰/转轮；不含任何玩家的输赢）。"""
        raise GameError(f"{self.name} 不支持多人同桌")

    def round_summary(self, round_data: dict) -> str:
        """一句话概括该局公共结果（牌桌历史记录用），如 "闲 8 : 庄 7"。"""
        return ""

    def settle_on(self, round_data: dict, pick: str, bet: int) -> GameResult:
        """按公共牌局结果给单个玩家结算（纯计算，不再消费随机数）。"""
        raise GameError(f"{self.name} 不支持多人同桌")
