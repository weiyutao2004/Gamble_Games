"""玩家状态与统计（单例）。

职责：
- 维护玩家虚拟积分与对局统计（总局数/胜场/和局/投入/返还/净收益）
- 按游戏维度记录各子表的统计
- JSON 持久化：改动即落盘，重启不丢数据；删除 data/player_state.json 即重置

扩展提示：
- 想换成 SQLite / Redis，只需把 save/load 两个函数替换为数据库读写，
  上层（路由层）不需要任何改动。
"""
import json
import os
import tempfile
import threading

from .config import DATA_FILE, INITIAL_CREDITS


# Atomic replacement prevents truncated JSON; the lock also avoids Windows
# PermissionError when concurrent requests try to replace the same file.
_save_lock = threading.Lock()


def _zero_stats() -> dict:
    """零值统计结构（总表与单一游戏子表共用）"""
    return {
        "games_played": 0,
        "games_won": 0,
        "games_pushed": 0,
        "total_wagered": 0,
        "total_returned": 0,
    }


def _sanitize_stats(raw) -> dict:
    table = _zero_stats()
    if isinstance(raw, dict):
        for key in table:
            value = raw.get(key)
            if not isinstance(value, bool) and isinstance(value, (int, float)):
                table[key] = int(value)
    return table


class Player:
    """单玩家虚拟身份：积分 + 统计"""

    def __init__(self, credits: int = INITIAL_CREDITS):
        self.pid = "player"
        self.credits = credits
        self.stats = _zero_stats()          # 全游戏汇总
        self.by_game = {}                   # game_id -> 统计子表

    # ---------------- 积分流水 ----------------
    def deduct(self, amount: int) -> bool:
        """扣款（下注）。余额不足返回 False。"""
        if amount > self.credits:
            return False
        self.credits -= amount
        return True

    def credit(self, amount: int):
        """入账（结算返还 / 退款）。amount 需 >= 0。"""
        self.credits += amount

    # ---------------- 对局统计 ----------------
    def record_result(self, game_id: str, wagered: int, returned: int):
        """登记一盘已结算的对局。

        参数：
            wagered  : 本局总计下注（黑杰克双倍后为两倍下注额）
            returned : 本局返还给玩家的积分（含本金，未中则 0）
        净收益 = returned - wagered：>0 记为胜，=0 记为和，<0 记为负。
        """
        net = returned - wagered
        for table in (self.stats, self.by_game.setdefault(game_id, _zero_stats())):
            table["games_played"] += 1
            table["total_wagered"] += wagered
            table["total_returned"] += returned
            if net > 0:
                table["games_won"] += 1
            elif net == 0:
                table["games_pushed"] += 1

    # ---------------- 汇总与持久化 ----------------
    def to_dict(self) -> dict:
        played = self.stats["games_played"]
        return {
            "pid": self.pid,
            "credits": self.credits,
            **_decorate(self.stats),
            "win_rate": round(self.stats["games_won"] / played, 4) if played else 0,
            "by_game": {
                gid: _decorate(table)
                for gid, table in self.by_game.items()
            },
        }

    def save(self):
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
        with _save_lock:
            fd, tmp_path = tempfile.mkstemp(dir=str(DATA_FILE.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(text)
                os.replace(tmp_path, DATA_FILE)
            except BaseException:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
                raise

    def reset(self):
        """重置为初始状态"""
        self.credits = INITIAL_CREDITS
        self.stats = _zero_stats()
        self.by_game = {}


def _decorate(table: dict) -> dict:
    """在原始统计表上追加派生的展示字段"""
    return {
        **table,
        "net": table["total_returned"] - table["total_wagered"],
        "win_rate": round(table["games_won"] / table["games_played"], 4) if table["games_played"] else 0,
    }


# ---------------- 模块级单例 ----------------

_player = None


def get_player() -> Player:
    """获取全局唯一玩家；首次调用时尝试从磁盘加载。"""
    global _player
    if _player is None:
        _player = _load() or Player()
    return _player


def _load():
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    credits = data.get("credits", INITIAL_CREDITS)
    p = Player(credits=credits if isinstance(credits, int) else INITIAL_CREDITS)
    p.stats = _sanitize_stats(data)
    by_game = data.get("by_game")
    p.by_game = {gid: _sanitize_stats(table) for gid, table in by_game.items()} if isinstance(by_game, dict) else {}
    return p


def reset_player() -> Player:
    """Reset player and loans before persisting the fresh state."""
    global _player
    p = get_player()
    p.reset()
    # Delayed import prevents the store/lending module import cycle.
    from .lending import credit_manager
    credit_manager.clear_all()
    p.save()
    return p
