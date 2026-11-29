"""赌场借贷模拟器 - 仅用于学习和娱乐，不涉及真实金钱。

规则（v2）：
- 玩家可以申请多笔虚拟借贷，累计借款总额不能超过当前总积分的 50%（贷款额度）；
- 支持全额 / 部分偿还（优先偿还最早的一笔借款）；
- 资产负债相抵后的权益（权益 = 当前积分 − 累计欠款）为负即视为破产；
- 破产后无法继续下注，需先偿还部分欠款才能恢复。
"""
import json
import os
import tempfile
import threading
from datetime import datetime, timedelta
from math import ceil

# 每笔借款的递增编号（用于区分多笔借款）；启动时从存档恢复，避免重启后 id 冲突
_loan_seq = 0

# 每笔注资（赌场出资、须归还）的递增编号；与借款共用 loans.json，但编号序列独立
_injection_seq = 0

_save_lock = threading.Lock()


def _loan_file():
    """运行时读取配置（测试 fixture 会把 LOAN_DATA_FILE 指向临时目录）。"""
    from casino.config import LOAN_DATA_FILE
    return LOAN_DATA_FILE


def _atomic_write(path, text: str):
    """原子落盘，避免并发写撕裂 JSON。"""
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


def _alloc_loan_id():
    global _loan_seq
    _loan_seq += 1
    return _loan_seq


def _prime_loan_seq(max_id):
    global _loan_seq
    if max_id > _loan_seq:
        _loan_seq = max_id


def _alloc_injection_id():
    global _injection_seq
    _injection_seq += 1
    return _injection_seq


def _prime_injection_seq(max_id):
    global _injection_seq
    if max_id > _injection_seq:
        _injection_seq = max_id


class Loan:
    """模拟借贷对象。"""

    def __init__(self, player_name, amount, days, annual_rate=0.18):
        self.loan_id = _alloc_loan_id()
        self.player_name = player_name
        self.amount = amount          # 剩余本金
        self.days = days
        self.annual_rate = annual_rate
        self.start_date = datetime.now()
        self.end_date = self.start_date + timedelta(days=days)
        self.status = "pending"       # pending / paid / default
        self.interest_accrued = 0.0   # 已生但尚未偿还的利息
        self.penalty = 0.0            # 违约罚息
        self._last_accrual = self.start_date

    @property
    def daily_rate(self):
        """每日利率 = 年化利率 / 365"""
        return self.annual_rate / 365.0

    @property
    def current_owed(self):
        """Current principal plus interest accrued since the last settlement."""
        self._accrue()
        return self.amount + self.interest_accrued + self.penalty

    def _accrue(self, now=None):
        """Accrue only newly elapsed whole days (idempotent across reads)."""
        now = now or datetime.now()
        whole_days = (now - self._last_accrual).days
        if whole_days > 0:
            self.interest_accrued += self.amount * self.daily_rate * whole_days
            self._last_accrual += timedelta(days=whole_days)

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

    # ---------------- 序列化（持久化用） ----------------
    def to_dict(self) -> dict:
        return {
            "loan_id": self.loan_id,
            "player_name": self.player_name,
            "amount": self.amount,
            "days": self.days,
            "annual_rate": self.annual_rate,
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "status": self.status,
            "interest_accrued": self.interest_accrued,
            "penalty": self.penalty,
            "last_accrual": self._last_accrual.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Loan":
        loan = cls.__new__(cls)
        loan.loan_id = int(d["loan_id"])
        loan.player_name = d["player_name"]
        loan.amount = float(d["amount"])
        loan.days = int(d["days"])
        loan.annual_rate = float(d["annual_rate"])
        loan.start_date = datetime.fromisoformat(d["start_date"])
        loan.end_date = datetime.fromisoformat(d["end_date"])
        loan.status = d.get("status", "pending")
        loan.interest_accrued = float(d.get("interest_accrued", 0.0))
        loan.penalty = float(d.get("penalty", 0.0))
        last_accrual = d.get("last_accrual")
        loan._last_accrual = datetime.fromisoformat(last_accrual) if last_accrual else loan.start_date
        return loan


class Injection:
    """赌场（超级管理员）向玩家注入的积分：**不计息，但必须归还**。

    与 Loan 的区别：
    - 资金来自赌场账户（超级管理员），因此资金守恒：注资时赌场账户等额扣减（见 casino/house.py）；
    - 不计利息、不占借款额度（额度仍只由借款决定）；
    - 未归还的注资会让该玩家在排行榜上被排到「无注资玩家」之后。
    """

    def __init__(self, player_name, amount, actor=None):
        self.injection_id = _alloc_injection_id()
        self.player_name = player_name
        self.amount = float(amount)          # 剩余未归还金额
        self.repaid = 0.0                    # 累计已归还
        self.actor = actor or ""             # 注资操作者（超级管理员用户名）
        self.start_date = datetime.now()
        self.status = "pending"              # pending / paid

    def pay(self, amount):
        """归还：返回本轮实际归还额；还清则标记 paid。"""
        if self.status == "paid":
            return 0.0
        paid = max(0.0, min(float(amount), self.amount))
        self.amount = max(0.0, self.amount - paid)
        self.repaid += paid
        if self.amount <= 1e-9:
            self.amount = 0.0
            self.status = "paid"
        return paid

    # ---------------- 序列化（持久化用） ----------------
    def to_dict(self) -> dict:
        return {
            "injection_id": self.injection_id,
            "player_name": self.player_name,
            "amount": self.amount,
            "repaid": self.repaid,
            "actor": self.actor,
            "start_date": self.start_date.isoformat(),
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Injection":
        obj = cls.__new__(cls)
        obj.injection_id = int(d["injection_id"])
        obj.player_name = d["player_name"]
        obj.amount = float(d.get("amount", 0.0))
        obj.repaid = float(d.get("repaid", 0.0))
        obj.actor = d.get("actor", "")
        start = d.get("start_date")
        obj.start_date = datetime.fromisoformat(start) if start else datetime.now()
        obj.status = d.get("status", "pending")
        return obj


class CreditManager:
    """信用管理器 - 管理所有玩家的多笔借贷。"""

    LOAN_QUOTA_RATIO = 0.5   # 贷款额度 = 当前总积分的 50%

    def __init__(self):
        self.loans = {}      # player_name -> [Loan, ...]
        self.injections = {}  # player_name -> [Injection, ...]（赌场注资，须归还）
        self.load()

    # ---------------- 持久化 ----------------
    def save(self):
        """把当前全部借款与注资写入 LOAN_DATA_FILE（JSON，原子写）。"""
        data = {
            "next_loan_id": _loan_seq,
            "next_injection_id": _injection_seq,
            "loans": [l.to_dict() for lst in self.loans.values() for l in lst],
            "injections": [i.to_dict() for lst in self.injections.values() for i in lst],
        }
        _atomic_write(_loan_file(), json.dumps(data, ensure_ascii=False, indent=2))

    def load(self):
        """从 LOAN_DATA_FILE 读取恢复借款/注资记录；文件不存在或损坏则留在空态。"""
        try:
            raw = json.loads(_loan_file().read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return
        self.loans = {}
        for d in raw.get("loans", []):
            loan = Loan.from_dict(d)
            self.loans.setdefault(loan.player_name, []).append(loan)
        self.injections = {}
        for d in raw.get("injections", []):        # 旧存档没有该键 -> 视为无注资
            inj = Injection.from_dict(d)
            self.injections.setdefault(inj.player_name, []).append(inj)
        # 从存档推进序号，避免重启后 loan_id / injection_id 冲突
        max_id = max((l.loan_id for lst in self.loans.values() for l in lst), default=0)
        _prime_loan_seq(max_id)
        max_inj = max((i.injection_id for lst in self.injections.values() for i in lst), default=0)
        _prime_injection_seq(max_inj)

    def clear_all(self, player_name=None):
        """清空借款与注资：指定玩家名则只清该玩家的，否则清空全部并删除存档。"""
        if player_name is None:
            self.loans = {}
            self.injections = {}
            try:
                _loan_file().unlink()
            except (FileNotFoundError, OSError):
                pass
            return
        self.loans.pop(player_name, None)
        self.injections.pop(player_name, None)
        self.save()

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
    def quota(self, player):
        """贷款额度 = 该玩家当前总积分的 50%（player 为 store.Player）。"""
        return player.credits * self.LOAN_QUOTA_RATIO

    def available_quota(self, player):
        """还可借额度 = 额度 − 该玩家累计欠款。"""
        return self.quota(player) - self.outstanding_total(player.pid)

    def is_bankrupt(self, player):
        """权益 = 当前积分 − 累计欠款 < 0 即破产。

        例外：赌场账户（超级管理员）初始 0 分、余额允许为负——负余额是
        「赌场对玩家总体亏损」的正常记账，不是资不抵债，因此**永不判破产**。
        （延迟导入 users 避免循环依赖，与 store.initial_credits 同模式；
        赌场账户不能参与游戏/借贷由路由层 _house_blocked 保证，这里只是
        让 /api/stats、排行榜、牌桌下注等出口不再把负余额误报成破产。）
        """
        try:
            from . import users as users_mod
            if users_mod.is_super_admin(player.pid):
                return False
        except ImportError:              # 账号模块不可用时按普通玩家处理
            pass
        return player.credits - self.outstanding_total(player.pid) < 0

    def can_borrow(self, player, amount):
        """检查：累计借款（多笔合计）不能超过总积分的 50%。"""
        if amount <= 0:
            return False, "借款金额必须为正"
        if amount > self.available_quota(player) + 1e-9:
            return False, "累计借款不能超过总积分的 {}%（含未结清欠款，当前还可借 {:.0f} 积分）".format(
                int(self.LOAN_QUOTA_RATIO * 100), max(0, self.available_quota(player)))
        return True, "可以借款"

    def add_loan(self, loan):
        self.loans.setdefault(loan.player_name, []).append(loan)

    # ---------------- 注资（赌场出资，须归还） ----------------
    def get_injections(self, player_name):
        """某玩家的全部注资记录（含已归还）。"""
        return self.injections.get(player_name, [])

    def active_injections(self, player_name):
        """仍未归还的注资。"""
        return [i for i in self.get_injections(player_name) if i.status != "paid"]

    def outstanding_injection(self, player_name):
        """未归还注资合计：计入净资产展示，并让该玩家在排行榜上后置。"""
        return sum(i.amount for i in self.active_injections(player_name))

    def add_injection(self, injection):
        self.injections.setdefault(injection.player_name, []).append(injection)


# 全局信用管理器实例
credit_manager = CreditManager()


def apply_loan(player, amount, days, annual_rate=0.18):
    """申请借款：额度校验通过后到账加积分，借款记录累计。

    player 为 store.Player 对象（多用户下由路由层从登录态取得）。
    """
    player_name = player.pid
    can, message = credit_manager.can_borrow(player, amount)
    if not can:
        return {"status": "error", "message": message}

    loan = Loan(player_name, amount, days, annual_rate)
    credit_manager.add_loan(loan)
    player.credit(amount)
    player.save()
    credit_manager.save()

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
        "available_quota": credit_manager.available_quota(player),
        "bankrupt": credit_manager.is_bankrupt(player),
        "message": "借款申请成功（第 {} 笔），{} 天后需偿还 {:.2f} 积分".format(
            seq, days, amount + amount * annual_rate * days / 365),
    }


def repay_loan(player, amount=None):
    """全额或部分偿还；留空为全额，优先偿还最早的一笔借款。"""
    if amount is not None and (type(amount) is not int or amount <= 0):
        return {"status": "error", "message": "还款金额必须是正整数"}
    player_name = player.pid
    active = credit_manager.active_loans(player_name)
    if not active:
        return {"status": "error", "message": "没有待偿还的借款"}

    total_owe = sum(l.current_owed for l in active)
    full_cost = ceil(total_owe)
    cost = full_cost if amount is None else amount
    if cost > full_cost:
        return {"status": "error", "message": f"还款金额超过应还总额（{full_cost} 积分）"}
    if not player.deduct(cost):
        return {"status": "error", "message": f"积分不足，需要 {cost} 积分"}

    pay_total = min(cost, total_owe)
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
    credit_manager.save()

    return {
        "status": "success",
        "message": f"还款成功，本次扣除 {cost} 积分",
        "paid_total": pay_total,
        "credits_paid": cost,
        "paid_detail": detail,
        "total_outstanding": credit_manager.outstanding_total(player_name),
        "remaining_loans": len(credit_manager.active_loans(player_name)),
        "bankrupt": credit_manager.is_bankrupt(player),
    }


def default_loan(player):
    """对最早的一笔未结清借款触发违约（罚息计入负债）。"""
    player_name = player.pid
    active = credit_manager.active_loans(player_name)
    if not active:
        return {"status": "error", "message": "没有待偿还的借款"}
    loan = min(active, key=lambda l: l.loan_id)
    result = loan.default_loan()
    credit_manager.save()
    return {
        "status": "default",
        "loan_id": loan.loan_id,
        "message": result["message"],
        "amount_owed": result["amount_owed"],
        "total_outstanding": credit_manager.outstanding_total(player_name),
        "bankrupt": credit_manager.is_bankrupt(player),
    }


# ---------------------------------------------------------------------------
# 注资（超级管理员 / 赌场 → 玩家）：赌场出资，必须归还
# ---------------------------------------------------------------------------
def inject_credits(player, amount, actor=None):
    """赌场（超级管理员）向玩家注资：玩家 +amount、赌场账户 -amount，落一笔须归还的记录。

    这是旧版“管理员凭空调分”的替代品：现在是**真实资金转移**（赌场余额等额减少），
    而且注资**必须归还**——归还入口在玩家借贷弹窗（见 repay_injection）。
    """
    from . import house as house_mod

    if player is None:
        return {"status": "error", "message": "账号不存在"}
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        return {"status": "error", "message": "注资金额必须是数字"}
    if amount <= 0:
        return {"status": "error", "message": "注资金额必须为正"}

    house = house_mod.house_player()
    if house is None:
        return {"status": "error", "message": "赌场账户不存在（请先引导超级管理员账号）"}
    if player.pid == house.pid:
        return {"status": "error", "message": "不能给赌场账户自身注资"}

    injection = Injection(player.pid, amount, actor=actor)
    credit_manager.add_injection(injection)
    player.credit(amount)
    house.credit(-amount)          # 赌场出资：允许透支（余额变负 = 赌场亏钱）
    player.save()
    house.save()
    credit_manager.save()
    return {
        "status": "success",
        "message": f"已向 {player.pid} 注资 {amount} 积分（须归还）",
        "injection_id": injection.injection_id,
        "amount": amount,
        "player_credits": player.credits,
        "casino_credits": house.credits,
        "injection_outstanding": credit_manager.outstanding_injection(player.pid),
    }


def repay_injection(player, amount=None):
    """玩家归还注资（全额或部分，优先归还最早一笔）：玩家 -paid、赌场账户 +paid。"""
    from . import house as house_mod

    if amount is not None and (type(amount) is not int or amount <= 0):
        return {"status": "error", "message": "还款金额必须是正整数"}
    player_name = player.pid
    active = credit_manager.active_injections(player_name)
    if not active:
        return {"status": "error", "message": "没有待归还的注资"}

    total = sum(i.amount for i in active)
    full_cost = ceil(total)
    cost = full_cost if amount is None else amount
    if cost > full_cost:
        return {"status": "error", "message": f"归还金额超过未归还注资（{full_cost} 积分）"}
    if not player.deduct(cost):
        return {"status": "error", "message": f"积分不足，需要 {cost} 积分"}

    pay_total = min(cost, total)
    remaining = pay_total
    detail = []
    for injection in sorted(active, key=lambda i: i.injection_id):
        if remaining <= 0:
            break
        paid = injection.pay(remaining)
        remaining -= paid
        detail.append({"injection_id": injection.injection_id, "paid": round(paid, 2)})
    house = house_mod.house_player()
    if house is not None:
        house.credit(cost)
        house.save()
    # 已还清的注资不再保留（与借款的清理方式一致）
    credit_manager.injections[player_name] = [
        i for i in credit_manager.get_injections(player_name) if i.status != "paid"
    ]
    player.save()
    credit_manager.save()

    return {
        "status": "success",
        "message": f"归还注资成功，本次扣除 {cost} 积分",
        "paid_total": pay_total,
        "credits_paid": cost,
        "paid_detail": detail,
        "injection_outstanding": credit_manager.outstanding_injection(player_name),
        "remaining_injections": len(credit_manager.active_injections(player_name)),
        "casino_credits": None if house is None else house.credits,
    }
