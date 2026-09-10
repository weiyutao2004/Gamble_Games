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

# 玩家数据持久化文件（JSON，可手动删除以重置）
DATA_FILE = PROJECT_ROOT / "data" / "player_state.json"

# 借贷记录持久化文件（重启不丢失，需先清理全部借款才会清空）
LOAN_DATA_FILE = PROJECT_ROOT / "data" / "loans.json"

# 全局默认上下注限额（各游戏可在类中覆盖；None 表示不设上限）
DEFAULT_MIN_BET = 10
DEFAULT_MAX_BET = None

# 百家乐庄家抽水比例（5% 佣金）
BACCARAT_COMMISSION = 0.05