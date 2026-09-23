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

# ---------------------------------------------------------------------------
# 引导账号（启动时由 app.create_app 自动创建/校正）—— 调参就改这里，无需环境变量
# ---------------------------------------------------------------------------
# 普通管理员账号
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "Admin@2024"
# True = 每次启动把管理员密码重置为上面的配置值；False = 已存在的管理员保留当前密码
ADMIN_RESET_PASSWORD_ON_START = False

# 超级管理员 = 赌场开设者 / 庄家：代表赌场本身，初始 0 分、允许为负（见 casino/house.py）。
# 赌场账户是系统账号：默认每次启动都把密码同步为配置值 —— 保证这里写的账号密码
# 永远能登录，不会因为历史运行残留的旧密码而登录失败。
SUPER_ADMIN_USERNAME = "boss"
SUPER_ADMIN_PASSWORD = "Boss@2024"
SUPER_ADMIN_RESET_PASSWORD_ON_START = True
# 赌场账户的初始积分（0 = 从零开始记盈亏；重置 / 删档后仍回到该值，不会变成玩家初始积分）
SUPER_ADMIN_INITIAL_CREDITS = 0

# Flask session 签名密钥（仅学习用途；正式部署请改成随机长字符串）
SECRET_KEY = "casino-demo-secret"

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

# ---------------------------------------------------------------------------
# 德州扑克多人对战房间（玩家互相对赌：底池 / 行动顺序 / 加注弃牌 / 边池 / 摊牌）
# 与「多人牌桌」不同：这里不是各自对庄，而是同一张桌上的玩家互相博弈，玩家之间零和。
# ---------------------------------------------------------------------------
POKER_ROOM_ID = "holdem"        # 默认房间 id（同时用作统计口径的 game_id）
POKER_ROOM_NAME = "德州扑克 · 多人对战"
POKER_MAX_SEATS = 6             # 座位数上限（2~6）
POKER_MIN_SEATS = 2             # 少于 2 人不开新一手
POKER_SMALL_BLIND = 20          # 小盲
POKER_BIG_BLIND = 40            # 大盲（= 最小加注幅度）
POKER_MIN_BUYIN = 500           # 买入下限
POKER_MAX_BUYIN = 5000          # 买入上限
POKER_BUYIN_STEP = 100          # 买入步进（前端输入框用）
POKER_ACTION_SECONDS = 25       # 每人行动时限（超时自动过牌/弃牌）
POKER_SHOWDOWN_SECONDS = 6      # 摊牌展示时长
POKER_NEXT_HAND_SECONDS = 4     # 下一手开始前的间隔
POKER_RUNOUT_SECONDS = 1.5      # 全下后逐街发完公共牌的节奏
POKER_IDLE_HANDS = 3            # 连续 N 手因超时被自动弃牌 -> 自动站起并退回筹码
POKER_HISTORY_LIMIT = 10        # 房间保留的历史手数
POKER_RAKE_PERCENT = 0          # 抽水比例（默认 0：玩家之间严格零和）