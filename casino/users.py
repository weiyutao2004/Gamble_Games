"""账号注册表：用户名 + 密码哈希（仅学习用途）。

职责：
- 注册（用户名校验 + pbkdf2 密码哈希）与登录校验
- 支持 role 字段（"player" / "admin"）
- JSON 持久化到 data/users.json（原子写 + 线程锁）

用户名规则：
- 2~16 个字符；允许中文、字母、数字、下划线、连字符
- 大小写不敏感查重（Windows 文件系统大小写不敏感，避免两个账户共用一份存档）
- 排除 Windows 保留文件名，保证 <username>.json 落盘安全

会话不在此模块管理：登录态由 Flask session 承载（见 routes/api.py）。
管理员身份由用户的 role 字段决定，由 routes 层检查。
"""
import hmac
import json
import os
import re
import tempfile
import threading
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from .config import USERS_FILE

# 用户名：中文/字母/数字/下划线/连字符，2~16 个（re.UNICODE 下 \w 覆盖中文）
_USERNAME_RE = re.compile(r"^[\w\-]{2,16}$", re.UNICODE)
# Windows 保留设备名（不区分大小写，可带扩展名）
_WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_lock = threading.Lock()
_save_lock = threading.Lock()
_cache = None          # {"user_key(小写)": {"username":..., "password_hash":..., "role":..., ...}}

_VALID_ROLES = ("player", "admin", "superadmin")
_PASSWORD_METHOD = "pbkdf2:sha256:600000"


class AuthError(Exception):
    """注册/登录失败（会被路由层转成 400 返回）。"""


def _file():
    from .config import USERS_FILE as f
    return f


def _load() -> dict:
    global _cache
    if _cache is not None:
        return _cache
    try:
        raw = json.loads(_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("账号存档格式无效")
    _cache = raw
    return _cache


def _save():
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_cache, ensure_ascii=False, indent=2)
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


def validate_username(username) -> str:
    """校验并规范化用户名（去除首尾空白）。不合法抛 AuthError。"""
    if not isinstance(username, str):
        raise AuthError("用户名必须是字符串")
    username = username.strip()
    if not _USERNAME_RE.match(username):
        raise AuthError("用户名需为 2~16 个字符，仅限中文、字母、数字、下划线、连字符")
    if username.upper() in _WIN_RESERVED:
        raise AuthError("该用户名为系统保留名，请换一个")
    return username


def validate_password(password) -> str:
    if not isinstance(password, str) or len(password) < 4:
        raise AuthError("密码至少 4 个字符")
    if len(password) > 64:
        raise AuthError("密码最长 64 个字符")
    try:
        password.encode()
    except UnicodeEncodeError:
        raise AuthError("密码包含无效字符") from None
    return password


def session_marker(username: str, secret_key: str) -> str | None:
    """Bind a signed browser session to the current account and password."""
    with _lock:
        user = _load().get(username.lower())
        if user is None or user["username"] != username:
            return None
        password_hash = user["password_hash"]
    return hmac.digest(secret_key.encode(), password_hash.encode(), "sha256").hex()


def _validate_role(role: str) -> str:
    """校验角色字符串，合法返回，否则抛 AuthError。"""
    if not isinstance(role, str) or role not in _VALID_ROLES:
        raise AuthError(f"角色必须是 {_VALID_ROLES} 之一")
    return role


def register(username, password, role="player") -> dict:
    """注册新账号；用户名重复（大小写不敏感）或非法时抛 AuthError。

    参数：
        role: 默认 "player"，管理员创建时传 "admin"。
    """
    username = validate_username(username)
    password = validate_password(password)
    role = _validate_role(role)
    with _lock:
        users = _load()
        key = username.lower()
        if key in users:
            raise AuthError("该用户名已被注册")
        user = {
            "username": username,
            "password_hash": generate_password_hash(password, method=_PASSWORD_METHOD),
            "role": role,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        users[key] = user
        _save()
        return {"username": username, "role": role}


def verify_login(username, password) -> dict:
    """校验账号密码；成功返回用户信息字典（含 role），失败抛 AuthError。"""
    try:
        username = validate_username(username)
        password = validate_password(password)
    except AuthError:
        raise AuthError("账号或密码错误") from None
    with _lock:
        users = _load()
        user = users.get(username.lower())
    if user is None or not check_password_hash(user["password_hash"], password):
        raise AuthError("账号或密码错误")
    return {
        "username": user["username"],
        "role": user.get("role", "player"),
    }


def user_exists(username) -> bool:
    if not isinstance(username, str):
        return False
    with _lock:
        return username.strip().lower() in _load()


def all_usernames() -> list:
    """全部已注册用户名（按注册时的原始大小写）。"""
    with _lock:
        return [u["username"] for u in _load().values()]


def get_user(username: str) -> dict | None:
    """取用户信息（不含 password_hash），返回 None 表示不存在。"""
    if not isinstance(username, str):
        return None
    with _lock:
        raw = _load().get(username.strip().lower())
        if raw is None:
            return None
        role = raw.get("role", "player")
        return {
            "username": raw["username"],
            "role": role,
            "created_at": raw.get("created_at"),
            "research_access": role in ("admin", "superadmin") or raw.get("research_access") is True,
        }


def is_admin(username: str) -> bool:
    """指定用户名是否管理员（线程安全读）。"""
    user = get_user(username)
    return user is not None and user.get("role") == "admin"


def is_super_admin(username: str) -> bool:
    """指定用户名是否超级管理员（赌场开设者 / 庄家，持有赌场账户）。"""
    user = get_user(username)
    return user is not None and user.get("role") == "superadmin"


def is_admin_or_above(username: str) -> bool:
    """管理员或超级管理员（管理面板所有接口的最低门槛）。"""
    user = get_user(username)
    return user is not None and user.get("role") in ("admin", "superadmin")


def set_research_access(username: str, enabled: bool) -> bool:
    """保存普通玩家的访问权限。管理员的访问权限由角色决定。"""
    with _lock:
        users = _load()
        key = username.lower()
        previous = users.get(key)
        if previous is None or previous.get("role", "player") != "player":
            return False
        if previous.get("research_access", False) is enabled:
            return True
        users[key] = {**previous, "research_access": enabled}
        try:
            _save()
        except OSError:
            users[key] = previous
            raise
        return True


def set_role(username: str, role: str) -> bool:
    """设置用户角色（线程安全）。用户不存在返回 False；非法角色抛 AuthError。

    超级管理员（赌场开设者）**不可被降级**：他持有赌场账本，降级会让账本失去主人。
    """
    role = _validate_role(role)
    if not isinstance(username, str):
        return False
    with _lock:
        users = _load()
        user = users.get(username.strip().lower())
        if user is None:
            return False
        if user.get("role") == "superadmin" and role != "superadmin":
            return False
        user["role"] = role
        _save()
        return True


def promote_to_admin(username: str) -> bool:
    """将指定用户提升为管理员（超级管理员账号保持不变）。成功返回 True。"""
    if not isinstance(username, str):
        return False
    user = get_user(username)
    if user is None or user.get("role") == "superadmin":
        return False
    return set_role(username, "admin")


def demote_from_admin(username: str) -> bool:
    """将管理员降级为普通玩家。成功 True；不存在 / 不是管理员 / 是超级管理员返回 False。"""
    if not isinstance(username, str):
        return False
    user = get_user(username)
    if user is None or user.get("role") != "admin":
        return False
    return set_role(username, "player")


def _ensure_role_user(username: str, password: str, role: str, reset_password: bool = False) -> dict:
    """保证指定角色的账号存在；返回 {"username","role","created","promoted","password_reset"}。

    启动引导规则（同时防止“抢注 admin 用户名”提权）：
    - 账号不存在          -> 创建为目标角色（密码取传入值）
    - 账号存在但角色不同  -> 改角色 **并同步密码**（否则抢注者可白拿权限）
    - 账号已是目标角色    -> 默认保留其现有密码；仅 reset_password=True 时才重置
    - 账号已是超级管理员  -> 角色保持 superadmin（最高权限不下调），仅按需重置密码
    """
    username = validate_username(username)
    password = validate_password(password)
    target = _validate_role(role)
    created = promoted = password_reset = False
    with _lock:
        users = _load()
        key = username.lower()
        if key not in users:
            users[key] = {
                "username": username,
                "password_hash": generate_password_hash(password, method=_PASSWORD_METHOD),
                "role": target,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            created = password_reset = True
            _save()
        else:
            user = users[key]
            current = user.get("role", "player")
            if current == "superadmin":
                target = "superadmin"
            if current != target:
                user["role"] = target
                user["password_hash"] = generate_password_hash(password, method=_PASSWORD_METHOD)
                promoted = password_reset = True
                _save()
            elif reset_password and not check_password_hash(user["password_hash"], password):
                user["password_hash"] = generate_password_hash(password, method=_PASSWORD_METHOD)
                password_reset = True
                _save()
    return {
        "username": username,
        "role": target,
        "created": created,
        "promoted": promoted,
        "password_reset": password_reset,
    }


def ensure_admin_user(username: str, password: str, reset_password: bool = False) -> dict:
    """保证管理员账号存在（引导规则见 _ensure_role_user）。"""
    return _ensure_role_user(username, password, "admin", reset_password)


def ensure_super_admin(username: str, password: str, reset_password: bool = False) -> dict:
    """保证超级管理员（赌场开设者）账号存在。"""
    return _ensure_role_user(username, password, "superadmin", reset_password)


def delete_user(username: str) -> bool:
    """删除账号（管理员操作，调用方负责同时清理存档与借款）。成功 True。"""
    if not isinstance(username, str) or not username.strip():
        return False
    with _lock:
        users = _load()
        key = username.strip().lower()
        if key not in users:
            return False
        del users[key]
        _save()
        return True


def reset_for_testing():
    """清空内存缓存（测试 fixture 会把 USERS_FILE 指向临时目录后调用）。"""
    global _cache
    with _lock:
        _cache = None

