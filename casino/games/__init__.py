"""游戏注册表。

集中管理所有游戏实例。新增一款游戏时：
1. 在下面的 import 中导入新类；
2. 把实例加入 GAME_CLASSES 列表；
3. build_games() 会按 id 生成全局单例，后端接口/前端菜单自动出现。
"""
from .baccarat import Baccarat
from .blackjack import Blackjack
from .poker import Poker
from .roulette import Roulette
from .sicbo import SicBo
from .slots import Slots
from .videopoker import VideoPoker
from .base import BaseGame, GameError, GameResult

# 新游戏请在此追加类
GAME_CLASSES = [
    Baccarat,
    SicBo,
    Blackjack,
    Roulette,
    Poker,
    Slots,
    VideoPoker,
]

_registry = None


def build_games(seed=None) -> dict:
    """构建 id -> 游戏实例 的注册表。

    seed 仅供测试注入：传入固定种子时所有游戏结果可复现。
    生产环境不传 seed，每次开局结果随机。
    """
    global _registry
    _registry = {cls.id: cls(seed=seed) for cls in GAME_CLASSES}
    return _registry


def get_registry() -> dict:
    """获取全局游戏注册表（如未构建则按默认随机源构建）"""
    global _registry
    if _registry is None:
        build_games()
    return _registry


__all__ = [
    "BaseGame", "GameError", "GameResult",
    "build_games", "get_registry", "GAME_CLASSES",
]