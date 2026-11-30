"""玩家状态与统计（多用户注册表）。

职责：
- Player：单个玩家的虚拟积分与对局统计（总局数/胜场/和局/投入/返还/净收益）
- PlayerStore：用户名 -> Player 的注册表；每人独立 JSON 存档（data/players/<username>.json）
- 旧版单人存档 data/player_state.json 在首次访问时自动迁移为 players/player.json

扩展提示：
- 想换成 SQLite / Redis，只需替换 PlayerStore 的 _load/_save 与 all_summaries，
  上层（路由层）不需要任何改动。
"""
import json
import os
import tempfile
import threading

from .config import INITIAL_CREDITS, SUPER_ADMIN_INITIAL_CREDITS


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


def initial_credits(username: str) -> int:
    """该账号“全新存档”时的初始积分。

    - 普通玩家 / 管理员 = INITIAL_CREDITS（系统赠币，不计入赌场盈亏）
    - 超级管理员（赌场开设者）= SUPER_ADMIN_INITIAL_CREDITS(0)：赌场账户从零开始记盈亏，
      之后可以被扣成负数（赌场亏钱），因此存档里必须允许负的 credits。

    这里延迟导入 users（users 只依赖 config），避免与账号表的循环依赖。
    """
    try:
        from . import users as users_mod
        if users_mod.is_super_admin(username):
            return SUPER_ADMIN_INITIAL_CREDITS
    except ImportError:              # 账号模块不可用时按普通玩家处理
        pass
    return INITIAL_CREDITS


class Player:
    """单个玩家虚拟身份：积分 + 统计（pid 即用户名）"""

    def __init__(self, credits: int = INITIAL_CREDITS, pid: str = "player"):
        self.pid = pid
        self.credits = credits
        self.stats = _zero_stats()          # 全游戏汇总
        self.by_game = {}                   # game_id -> 统计子表
        self.holdem_wallet = None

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
        """落盘该玩家存档（委托 PlayerStore 的原子写）。"""
        data = self.to_dict()
        if self.holdem_wallet is not None:
            data["holdem_wallet"] = self.holdem_wallet
        _atomic_write(_player_file(self.pid), json.dumps(data, ensure_ascii=False, indent=2))

    def reset(self, credits: int | None = None):
        """重置为初始状态。

        credits 省略时按账号类型取初始积分（超级管理员=0，见 initial_credits）。
        """
        self.credits = initial_credits(self.pid) if credits is None else int(credits)
        self.stats = _zero_stats()
        self.by_game = {}
        self.holdem_wallet = None


def _decorate(table: dict) -> dict:
    """在原始统计表上追加派生的展示字段"""
    return {
        **table,
        "net": table["total_returned"] - table["total_wagered"],
        "win_rate": round(table["games_won"] / table["games_played"], 4) if table["games_played"] else 0,
    }


# ---------------- 多用户注册表 ----------------

def _players_dir():
    from .config import PLAYERS_DIR
    return PLAYERS_DIR


def _player_file(username: str):
    """玩家存档路径。

    username 必须是不含路径分隔符的普通名字（防御性检查：万一将来用户名
    来源变化，也不会把存档写到 data/players/ 之外）。
    """
    name = str(username or "").strip()
    if not name or name != os.path.basename(name) or name in (".", ".."):
        raise ValueError(f"非法用户名：{username!r}")
    return _players_dir() / f"{name}.json"


def _atomic_write(path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with _save_lock:
        fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(tmp_path, path)
        except BaseException:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise


def _migrate_legacy_save():
    """旧版单人存档 data/player_state.json -> players/player.json（一次性）。"""
    from .config import DATA_FILE
    target = _player_file("player")
    try:
        if DATA_FILE.exists() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            DATA_FILE.replace(target)
    except OSError:
        pass  # 迁移失败不致命：目标玩家会拿到全新存档


class PlayerStore:
    """用户名 -> Player 注册表（进程内缓存 + 每人一份 JSON 存档）。"""

    def __init__(self):
        self._players = {}
        self._lock = threading.Lock()

    # ---------------- 读取 ----------------
    def get(self, username: str) -> Player:
        """取该用户的 Player；无存档则初始化新档（按账号类型发放初始积分）。"""
        _migrate_legacy_save()
        with self._lock:
            player = self._players.get(username)
            if player is None:
                player = self._load(username) or Player(credits=initial_credits(username), pid=username)
                self._players[username] = player
            return player

    def _load(self, username: str):
        try:
            data = json.loads(_player_file(username).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return None
        if not isinstance(data, dict):
            return None
        credits = data.get("credits")
        if isinstance(credits, bool) or not isinstance(credits, int):
            credits = initial_credits(username)          # 损坏/缺失 -> 按账号类型兜底
        p = Player(credits=credits, pid=username)
        p.stats = _sanitize_stats(data)
        by_game = data.get("by_game")
        p.by_game = {gid: _sanitize_stats(table) for gid, table in by_game.items()} if isinstance(by_game, dict) else {}
        wallet = data.get("holdem_wallet")
        if isinstance(wallet, dict):
            p.holdem_wallet = wallet
        return p

    # ---------------- 写入 ----------------
    def save(self, player: Player):
        player.save()

    # ---------------- 重置 ----------------
    def reset(self, player: Player, credits: int | None = None) -> Player:
        """重置该玩家积分统计并清空其借款/注资，落盘新档。

        credits 省略时按账号类型取初始积分（超级管理员 = 0，赌场账本从零开始）。
        注意：重置补足的积分属于“系统赠币”，不计入赌场账本（见 casino/house.py 的说明）。
        """
        player.reset(credits)
        # Delayed import prevents the store/lending module import cycle.
        from .lending import credit_manager
        credit_manager.clear_all(player.pid)
        self.save(player)
        return player

    # ---------------- 排行榜 ----------------
    def all_summaries(self) -> list:
        """扫描存档目录返回所有玩家摘要（内存缓存与磁盘并集）。

        摘要字段：username / credits / net / games_played / games_won / win_rate
        """
        _migrate_legacy_save()
        usernames = {p.pid for p in self._players.values()}
        try:
            usernames |= {path.stem for path in _players_dir().glob("*.json")}
        except OSError:
            pass

        rows = []
        for username in sorted(usernames):
            player = self._players.get(username) or self._load(username)
            if player is None:
                continue
            d = player.to_dict()
            rows.append({
                "username": username,
                "credits": d["credits"],
                "net": d["net"],
                "games_played": d["games_played"],
                "games_won": d["games_won"],
                "win_rate": d["win_rate"],
            })
        return rows

    # ---------------- 删除（管理员操作） ----------------
    def delete(self, username: str) -> bool:
        """删除该玩家的内存缓存与磁盘存档；返回是否真的删掉了文件。"""
        with self._lock:
            self._players.pop(username, None)
        try:
            _player_file(username).unlink()
            return True
        except (FileNotFoundError, OSError):
            return False

    def save_exists(self, username: str) -> bool:
        """该玩家是否已有落盘存档（管理员面板用它区分"未玩过"与"有存档"）。

        注意：不能只看内存缓存 —— players.get() 会为已登录用户创建占位对象
        （尚未写盘），summary_of() 对占位对象同样会返回摘要，因此必须以文件为准。
        """
        try:
            return _player_file(username).is_file()
        except OSError:
            return False

    def summary_of(self, username: str) -> dict | None:
        """单个玩家的摘要（管理员面板用；无存档返回 None）。"""
        player = self._players.get(username) or self._load(username)
        if player is None:
            return None
        d = player.to_dict()
        return {
            "username": username,
            "credits": d["credits"],
            "net": d["net"],
            "games_played": d["games_played"],
            "games_won": d["games_won"],
            "games_pushed": d["games_pushed"],
            "total_wagered": d["total_wagered"],
            "total_returned": d["total_returned"],
            "win_rate": d["win_rate"],
        }

    # ---------------- 测试辅助 ----------------
    def reset_for_testing(self):
        """清空内存缓存（fixture 会把存档目录指向临时位置后调用）。"""
        with self._lock:
            self._players = {}


players = PlayerStore()
