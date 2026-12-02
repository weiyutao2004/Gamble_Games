"""游戏注册表与玩家专属实例池。

集中管理所有游戏。新增一款游戏时：
1. 在下面的 import 中导入新类；
2. 把实例加入 GAME_CLASSES 列表；
3. 前端在 static/js/games.js 的 gameRenderers 里注册同名渲染函数。

多用户说明：
- get_registry() 返回"原型"实例：仅用于读取元信息（名称/赔率/规则），无对局状态；
- get_game(username, gid) 返回"该玩家专属"实例：多步对局状态（黑杰克/电子梭哈的
  self.session）保存在实例内部，必须按玩家隔离，否则两人同时玩会互相串局；
- 未指定测试种子的一次性游戏共用无状态实例，随机结果由系统随机源生成。
"""
import threading

from .baccarat import Baccarat
from .blackjack import Blackjack
from .holdem import UltimateHoldem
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
    UltimateHoldem,
]

_prototypes = None            # gid -> 原型实例（元信息 + seed 模板）
_pool = {}                    # (username, gid) -> 玩家专属实例
_pool_lock = threading.Lock()


def build_games(seed=None) -> dict:
    """构建 gid -> 原型实例 的注册表。

    seed 仅供测试注入：传入固定种子时所有游戏结果可复现。
    生产环境不传 seed，每次开局结果随机。
    """
    global _prototypes
    _prototypes = {cls.id: cls(seed=seed) for cls in GAME_CLASSES}
    return _prototypes


def get_registry() -> dict:
    """获取原型注册表（如未构建则按默认随机源构建）。

    注意：仅用于元信息（get_rules / rules / payouts）。
    涉及对局状态时一律使用 get_game(username, gid)。
    """
    global _prototypes
    if _prototypes is None:
        build_games()
    return _prototypes


def get_game(username: str, gid: str):
    """获取游戏实例，多步对局和有固定种子的游戏按玩家隔离。

    多步对局（黑杰克/电子梭哈）的状态保存在实例内部，玩家之间互不干扰。
    返回 None 表示游戏 id 不存在。
    """
    proto = get_registry().get(gid)
    if proto is None:
        return None
    if not proto.multi_step and proto._seed is None:
        return proto
    with _pool_lock:
        key = (username, gid)
        inst = _pool.get(key)
        if inst is None:
            inst = type(proto)(seed=proto._seed)
            _pool[key] = inst
        return inst


def drop_user_games(username: str):
    """清空该玩家的全部游戏实例（重置账号 / 登出清理时调用）。"""
    with _pool_lock:
        for key in [k for k in _pool if k[0] == username]:
            del _pool[key]


def active_game_ids(username: str) -> list[str]:
    """List the player's unsettled multi-step games without creating instances."""
    with _pool_lock:
        instances = [(gid, inst) for (user, gid), inst in _pool.items() if user == username]
    return [gid for gid, inst in instances if inst.multi_step and inst.current_state().get("active")]


def has_active_games(username: str) -> bool:
    return bool(active_game_ids(username))


def reset_pool_for_testing():
    """清空实例池（测试 fixture 使用）。"""
    global _prototypes
    with _pool_lock:
        _pool.clear()
        _prototypes = None


__all__ = [
    "BaseGame", "GameError", "GameResult",
    "build_games", "get_registry", "get_game", "drop_user_games",
    "has_active_games", "reset_pool_for_testing", "GAME_CLASSES",
]
