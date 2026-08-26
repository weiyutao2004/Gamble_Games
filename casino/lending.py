"""赌场借贷模拟器 - 仅用于学习和娱乐，不涉及真实金钱。

规则（v2）：
- 玩家可以申请多笔虚拟借贷，累计借款总额不能超过当前总积分的 50%（贷款额度）；
- 支持全额 / 部分偿还（优先偿还最早的一笔借款）；
- 资产负债相抵后的权益（权益 = 当前积分 − 累计欠款）为负即视为破产；
- 破产后无法继续下注，需先偿还部分欠款才能恢复。
"""
import itertools
from datetime import datetime, timedelta

from casino.store import get_player

# 每笔借款的递增编号（用于区分多笔借款）
_loan_seq = itertools.count(1)


class Loan:
    """模拟借贷对象。"""

    def __init__(self, player_name, amount, days, annual_rate=0.18):
        self.loan_id = next(_loan_seq)
        self.player_name = player_name
        self.amount = amount          # 剩余本金
        self.days = days
        self.annual_rate = annual_rate
        self.start_date = datetime.now()
        self.end_date = self.start_date + timedelta(days=days)
        self.status = "pending"       # pending / paid / default
        self.interest_accrued = 0.0   # 已生利息（按天实时计算）
        self.penalty = 0.0            # 违约罚息

    @property
    def daily_rate(self):
        """每日利率 = 年化利率 / 365"""
        return self.annual_rate / 365.0

    @property
    def current_owed(self):
        """当前应还 = 剩余本金 + 已生利息 + 违约罚息"""
        days_passed = max(0, (datetime.now() - self.start_date).days)
        self.interest_accrued = self.amount * self.daily_rate * days_passed
        return self.amount + self.interest_accrued + self.penalty

    def is_overdue(self):
        return datetime.now() > self.end_date and self.status != "paid"

    def pay(self, amount):
        """部分/全额还款：先冲罚息，再冲利息，最后冲本金；还清则标记 paid。
        返回本轮实际抵扣的积分。
        """
        if self.status == "paid":
            return 0.0
        owed = self.current_owed
        paid = max(0.0, min(float(amount), owed))
        rem = paid
        # 1) 罚息
        if self.penalty > 0:
            t = min(self.penalty, rem)
            self.penalty -= t
            rem -= t
        # 2) 利息
        if rem > 0 and self.interest_accrued > 0:
            t = min(self.interest_accrued, rem)
            self.interest_accrued -= t
            rem -= t
        # 3) 本金
        if rem > 0:
            self.amount = max(0.0, self.amount - rem)
        if self.amount <= 1e-9:
            self.amount = 0.0
            self.status = "paid"
        return paid

    def default_loan(self):
        """逾期违约：按双倍年化计收 7 天罚息，标记为 default（欠款仍计入负债）。"""
        self.status = "default"
        self.penalty = self.amount * (self.annual_rate * 2 / 365) * 7
        return {
            "status": "default",
            "loan_id": self.loan_id,
            "amount_owed": self.current_owed,
            "penalty_interest": self.penalty,
            "message": "逾期还款，已计收罚息",
        }


class CreditManager:
    """信用管理器 - 管理所有玩家的多笔借贷。"""

    LOAN_QUOTA_RATIO = 0.5   # 贷款额度 = 当前总积分的 50%

    def __init__(self):
        self.loans = {}      # player_name -> [Loan, ...]

    # ---------------- 查询 ----------------
    def get_loans(self, player_name):
        """某玩家的全部借款记录。"""
        return self.loans.get(player_name, [])

    def get_loan(self, player_name, loan_id=None):
        """按编号取一笔借款；不指定时返回最早的一笔未结清借款。"""
        loans = self.get_loans(player_name)
        if loan_id is not None:
            for l in loans:
                if l.loan_id == loan_id:
                    return l
            return None
        for l in loans:
            if l.status != "paid":
                return l
        return loans[0] if loans else None

    def active_loans(self, player_name):
        """仍未结清的借款（含违约）。"""
        return [l for l in self.get_loans(player_name) if l.status != "paid"]

    def outstanding_total(self, player_name):
        """累计未结清欠款（本金+利息+违约罚息），用于负债与额度。"""
        return sum(l.current_owed for l in self.active_loans(player_name))

    # ---------------- 额度与破产 ----------------
    def quota(self):
        """贷款额度 = 当前总积分的 50%。"""
        return get_player().credits * self.LOAN_QUOTA_RATIO

    def available_quota(self, player_name):
        """还可借额度 = 额度 − 累计欠款。"""
        return self.quota() - self.outstanding_total(player_name)

    def is_bankrupt(self, player_name):
        """权益 = 当前积分 − 累计欠款 < 0 即破产。"""
        return get_player().credits - self.outstanding_total(player_name) < 0

    def can_borrow(self, player_name, amount):
        """检查：累计借款（多笔合计）不能超过总积分的 50%。"""
        if amount <= 0:
            return False, "借款金额必须为正"
        if amount > self.available_quota(player_name) + 1e-9:
            return False, "累计借款不能超过总积分的 {}%（含未结清欠款，当前还可借 {:.0f} 积分）".format(
                int(self.LOAN_QUOTA_RATIO * 100), max(0, self.available_quota(player_name)))
        return True, "可以借款"

    def add_loan(self, loan):
        self.loans.setdefault(loan.player_name, []).append(loan)


# 全局信用管理器实例
credit_manager = CreditManager()


def apply_loan(player_name, amount, days, annual_rate=0.18):
    """申请借款：额度校验通过后到账加积分，借款记录累计。"""
    can, message = credit_manager.can_borrow(player_name, amount)
    if not can:
        return {"status": "error", "message": message}

    player = get_player()
    loan = Loan(player_name, amount, days, annual_rate)
    credit_manager.add_loan(loan)
    player.credit(amount)
    player.save()

    seq = len(credit_manager.get_loans(player_name))
    return {
        "status": "success",
        "loan_id": loan.loan_id,
        "amount": amount,
        "days": days,
        "annual_rate": annual_rate,
        "start_date": loan.start_date.strftime("%Y-%m-%d"),
        "end_date": loan.end_date.strftime("%Y-%m-%d"),
        "total_loans": seq,
        "total_outstanding": credit_manager.outstanding_total(player_name),
        "available_quota": credit_manager.available_quota(player_name),
        "bankrupt": credit_manager.is_bankrupt(player_name),
        "message": "借款申请成功（第 {} 笔），{} 天后需偿还 {:.2f} 积分".format(
            seq, days, amount + amount * annual_rate * days / 365),
    }


def repay_loan(player_name, amount=None):
    """全额或部分偿还；留空为全额，优先偿还最早的一笔借款。"""
    active = credit_manager.active_loans(player_name)
    if not active:
        return {"status": "error", "message": "没有待偿还的借款"}

    player = get_player()
    total_owe = sum(l.current_owed for l in active)
    pay_total = total_owe if amount is None else float(amount)
    if pay_total <= 0:
        return {"status": "error", "message": "还款金额必须为正"}
    if pay_total > total_owe + 1e-9:
        return {"status": "error", "message": f"还款金额超过应还总额（{total_owe:.0f} 积分）"}
    if pay_total > player.credits:
        return {"status": "error", "message": f"积分不足，需要 {pay_total:.0f} 积分"}

    player.deduct(int(round(pay_total)))
    remaining = pay_total
    detail = []
    for loan in sorted(active, key=lambda l: l.loan_id):
        if remaining <= 0:
            break
        paid = loan.pay(remaining)
        remaining -= paid
        detail.append({"loan_id": loan.loan_id, "paid": round(paid, 2)})

    # 清理已结清的记录（保留未结清 / 违约的）
    credit_manager.loans[player_name] = [l for l in credit_manager.get_loans(player_name) if l.status != "paid"]
    player.save()

    return {
        "status": "success",
        "message": f"还款成功，本次共还 {pay_total:.0f} 积分",
        "paid_total": pay_total,
        "paid_detail": detail,
        "total_outstanding": credit_manager.outstanding_total(player_name),
        "remaining_loans": len(credit_manager.active_loans(player_name)),
        "bankrupt": credit_manager.is_bankrupt(player_name),
    }


def default_loan(player_name):
    """对最早的一笔未结清借款触发违约（罚息计入负债）。"""
    active = credit_manager.active_loans(player_name)
    if not active:
        return {"status": "error", "message": "没有待偿还的借款"}
    loan = min(active, key=lambda l: l.loan_id)
    result = loan.default_loan()
    return {
        "status": "default",
        "loan_id": loan.loan_id,
        "message": result["message"],
        "amount_owed": result["amount_owed"],
        "total_outstanding": credit_manager.outstanding_total(player_name),
        "bankrupt": credit_manager.is_bankrupt(player_name),
    }
