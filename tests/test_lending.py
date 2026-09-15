"""借贷模块回归测试。

这些用例对应 v3 修掉的几个真实账务 BUG，
改坏了会立刻红，别删。
"""
from datetime import datetime, timedelta

import casino.lending as lending
import casino.store as store
from casino.lending import Loan, apply_loan, credit_manager, default_loan, repay_loan

from conftest import simulate_restart


def _age_loan(loan, days):
    """把一笔借款整体回拨 days 天（计息基准也要一起拨，否则不会计息）。"""
    back = datetime.now() - timedelta(days=days)
    loan.start_date = back
    loan.end_date = back + timedelta(days=loan.days)
    loan._last_accrual = back


# ---------------------------------------------------------------------------
# BUG：利息按"总天数"重算，导致已还的利息在下次查询时复活
# ---------------------------------------------------------------------------
def test_利息累计是幂等的():
    loan = Loan("player", 10000, 7)
    _age_loan(loan, 30)
    first = loan.current_owed
    assert loan.current_owed == first
    assert loan.current_owed == first          # 查多少次都不该变多


def test_还掉的利息不会复活():
    loan = Loan("player", 10000, 7)
    _age_loan(loan, 30)
    interest = loan.current_owed - loan.amount
    assert interest > 0

    loan.pay(interest)
    assert loan.interest_accrued == 0
    # 关键断言：再查一次，应还只剩本金，利息不能被重新算回来
    assert loan.current_owed == 10000


def test_不足一天不计息():
    loan = Loan("player", 10000, 7)
    assert loan.current_owed == 10000


# ---------------------------------------------------------------------------
# BUG：借贷记录不落盘，重启即免除全部欠款
# ---------------------------------------------------------------------------
def test_借款重启后仍然欠着(player):
    apply_loan("player", 5000, 7)
    assert player.credits == 15000
    assert credit_manager.outstanding_total("player") == 5000

    restarted = simulate_restart()
    assert restarted.credits == 15000
    # 重启前后净资产必须一致，否则就是白拿 5000
    assert credit_manager.outstanding_total("player") == 5000
    assert restarted.credits - credit_manager.outstanding_total("player") == 10000


def test_重启后借款编号不重复(player):
    apply_loan("player", 1000, 7)
    apply_loan("player", 1000, 7)
    simulate_restart()
    apply_loan("player", 1000, 7)
    ids = [l.loan_id for l in credit_manager.get_loans("player")]
    assert len(ids) == len(set(ids)), f"借款编号重复了：{ids}"


def test_违约罚息会落盘(player):
    apply_loan("player", 4000, 7)
    default_loan("player")
    owed_before = credit_manager.outstanding_total("player")
    assert owed_before > 4000                  # 含罚息

    simulate_restart()
    assert credit_manager.outstanding_total("player") == owed_before


# ---------------------------------------------------------------------------
# BUG：扣款失败但欠款被一笔勾销（送分）
# ---------------------------------------------------------------------------
def test_积分不足时还款整体失败(player):
    apply_loan("player", 5000, 7)
    player.credits = 10                        # 手动把积分压到还不起
    before = credit_manager.outstanding_total("player")

    result = repay_loan("player", 5000)
    assert result["status"] == "error"
    assert player.credits == 10                        # 没被扣
    assert credit_manager.outstanding_total("player") == before   # 债也没被清


def test_部分还款只冲掉对应金额(player):
    apply_loan("player", 5000, 7)
    before = credit_manager.outstanding_total("player")
    result = repay_loan("player", 2000)
    assert result["status"] == "success"
    assert player.credits == 13000             # 10000 + 5000 - 2000
    assert abs(credit_manager.outstanding_total("player") - (before - 2000)) < 1e-6


def test_全额还款后无负债(player):
    apply_loan("player", 5000, 7)
    result = repay_loan("player")
    assert result["status"] == "success"
    assert credit_manager.outstanding_total("player") == 0
    assert credit_manager.active_loans("player") == []


# ---------------------------------------------------------------------------
# BUG：重置时先写盘再清空借贷，欠款会在重启后"复活"
# ---------------------------------------------------------------------------
def test_重置后欠款不会复活(player):
    apply_loan("player", 5000, 7)
    store.reset_player()
    assert credit_manager.outstanding_total("player") == 0

    restarted = simulate_restart()
    assert restarted.credits == 10000
    assert credit_manager.outstanding_total("player") == 0


# ---------------------------------------------------------------------------
# 额度与破产判定
# ---------------------------------------------------------------------------
def test_借款不能超过额度(player):
    result = apply_loan("player", 6000, 7)     # 额度 = 10000 * 50%
    assert result["status"] == "error"
    assert player.credits == 10000


def test_权益为负即破产(player):
    apply_loan("player", 5000, 7)
    assert not credit_manager.is_bankrupt("player")
    player.credits = 4000                      # 输光到资不抵债
    assert credit_manager.is_bankrupt("player")
