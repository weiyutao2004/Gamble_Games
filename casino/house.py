"""赌场账户（超级管理员）的账本操作。

设计意图（与 README「赌场账本」一节一致）：
- 赌场账户 = 超级管理员账号的积分：初始 0、允许为负（负数=赌场亏钱，正数=赌场盈利）；
- 只记「赌博与注资」产生的真实资金流，不记系统赠币：
    * 每局结算：玩家净收益 net   ->  赌场账户 -net（玩家赢则赌场减，玩家输则赌场增）
    * 注资     ：赌场出资 amount ->  赌场账户 -amount（玩家欠赌场，须归还）
    * 归还注资 ：玩家还回 amount ->  赌场账户 +amount
- 不记账的事件：注册发放的初始积分、管理员「重置」补足的积分、虚拟借贷的放款与还款
  （视为“系统赠币”与独立的虚拟银行，不是赌场的盈亏）。
  因此「重置」之后赌场余额与「Σ玩家净收益」不再严格相等——这是既定口径。

为什么不用 player.deduct()：Player.deduct 在余额不足时返回 False（下注校验用），
而赌场账户必须允许透支（余额变负），所以放款/收款一律用 credit(±x)。
"""
from . import users as users_mod
from .config import SUPER_ADMIN_USERNAME
from .store import players


def super_admin_username() -> str:
    """赌场账户用户名（唯一来源：casino/config.py 的 SUPER_ADMIN_USERNAME）。"""
    return SUPER_ADMIN_USERNAME


def house_player():
    """取赌场账户的 Player；账号尚未引导（不存在）时返回 None（此情况下不入账）。"""
    name = super_admin_username()
    if not users_mod.user_exists(name):
        return None
    return players.get(name)


def casino_credits():
    """赌场账户当前余额（可为负）；账号不存在返回 None。"""
    house = house_player()
    return None if house is None else int(house.credits)


def post_player_result(net: int) -> int:
    """把某位玩家的本局净收益反向计入赌场账户；返回本次记账额（负值 = 赌场亏）。"""
    net = int(net)
    if net == 0:
        return 0
    house = house_player()
    if house is None:
        return 0
    house.credit(-net)
    house.save()
    return -net


def pay_out(amount: int) -> int:
    """赌场出资（注资给玩家）：赌场账户 -amount；返回本次记账额。"""
    amount = int(amount)
    house = house_player()
    if house is None or amount <= 0:
        return 0
    house.credit(-amount)
    house.save()
    return -amount


def receive(amount: int) -> int:
    """玩家归还注资：赌场账户 +amount；返回本次记账额。"""
    amount = int(amount)
    house = house_player()
    if house is None or amount <= 0:
        return 0
    house.credit(amount)
    house.save()
    return amount
