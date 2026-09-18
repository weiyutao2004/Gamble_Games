"""全局配置常量。

本模块集中管理所有"魔法数字"，方便学习与调整：
- 修改初始积分只需改 INITIAL_CREDITS
- 修改某个游戏的最低/最高下注，只需改 games/base.py 的基类字段（各游戏可覆盖）
"""
from pathlib import Path

# 项目根目录（config.py 位于 casino/ 下，故上溯两级）
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 玩家初始虚拟积分
INITIAL_CREDITS = 10_000

# 旧版单人存档（仅用于首次启动时自动迁移到 players/ 目录）
DATA_FILE = PROJECT_ROOT / "data" / "player_state.json"

# 多用户存档目录：每人一个 <username>.json（积分/统计）
PLAYERS_DIR = PROJECT_ROOT / "data" / "players"

# 账号注册表：用户名 -> 密码哈希（werkzeug pbkdf2）
USERS_FILE = PROJECT_ROOT / "data" / "users.json"

# 借贷记录持久化文件（重启不丢失，需先清理全部借款才会清空）
LOAN_DATA_FILE = PROJECT_ROOT / "data" / "loans.json"

# 引导管理员账号（应用启动时由 app.create_app 调用 users.ensure_admin_user 创建/校正）
# 可用环境变量覆盖：CASINO_ADMIN_USER（默认 admin）、CASINO_ADMIN_PASS（默认 Admin@2024）
DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "administrator@2024"
# 启动时是否强制把管理员密码重置为上述配置值（False=已存在的管理员保留其当前密码）
ADMIN_RESET_PASSWORD_ON_START = False

# 全局默认上下注限额（各游戏可在类中覆盖；None 表示不设上限）
DEFAULT_MIN_BET = 10
DEFAULT_MAX_BET = None

# 百家乐庄家抽水比例（5% 佣金）
BACCARAT_COMMISSION = 0.05

# ---------------------------------------------------------------------------
# 多人牌桌（同桌下注）节奏参数
# 一张公共牌桌按固定节奏循环：下注窗口 -> 开牌(播放动画) -> 结算展示 -> 下一轮
# ---------------------------------------------------------------------------
TABLE_BETTING_SECONDS = 20      # 下注窗口时长（此期间可下注/改注/撤注）
TABLE_DEALING_SECONDS = 6       # 开牌动画时长（前端播放 steps 的时长）
TABLE_PAYOUT_SECONDS = 6        # 结算展示时长（之后自动开下一轮）
TABLE_TICK_SECONDS = 0.25       # 后台推进线程的轮询间隔
TABLE_IDLE_SECONDS = 30.0       # 多久没轮询算离线（离线玩家的未结算注照常结算）
TABLE_HISTORY_LIMIT = 10        # 牌桌保留的历史轮次条数