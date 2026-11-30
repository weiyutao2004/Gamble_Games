"""Persist a paid practice table's balance with the player's account."""
from contextlib import contextmanager

from . import house, users
from .concurrency import state_lock
from .lending import credit_manager
from .store import players


class WalletError(Exception):
    pass


class WalletClosed(WalletError):
    pass


@contextmanager
def _write(player):
    credits = player.credits
    wallet = player.holdem_wallet
    stats = player.stats.copy()
    by_game = {key: table.copy() for key, table in player.by_game.items()}
    try:
        yield
        player.save()
    except OSError:
        player.credits = credits
        player.holdem_wallet = wallet
        player.stats = stats
        player.by_game = by_game
        raise WalletError("积分暂时无法保存，请稍后再试。") from None


def _player(username):
    if not users.user_exists(username):
        raise WalletError("账号不存在")
    return players.get(username)


def _current(player, table_id):
    wallet = player.holdem_wallet
    if not wallet or wallet["id"] != table_id:
        raise WalletClosed("积分对局已关闭，请重新开桌。")
    return wallet


def open_wallet(username, table_id, mode, buyin):
    with state_lock:
        player = _player(username)
        if users.is_super_admin(username):
            raise WalletError("赌场账户只能选择自由练习。")
        if player.holdem_wallet is not None:
            _close(player, player.holdem_wallet)
        if buyin and (credit_manager.is_bankrupt(player) or player.credits < buyin):
            raise WalletError("当前积分或净资产不足以买入。")
        with _write(player):
            player.deduct(buyin)
            player.holdem_wallet = {"id": table_id, "mode": mode, "buyin": buyin, "refund": buyin}
        return player.credits


def sync_cash(username, table_id, refundable):
    with state_lock:
        player = _player(username)
        wallet = _current(player, table_id)
        if wallet["refund"] != refundable:
            with _write(player):
                player.holdem_wallet = {**wallet, "refund": refundable}
        return player.credits


def award_rank(username, table_id, prize):
    with state_lock:
        player = _player(username)
        _current(player, table_id)
        with _write(player):
            player.credit(prize)
            player.holdem_wallet = None
        return player.credits


def check_rank(username, table_id):
    with state_lock:
        player = _player(username)
        _current(player, table_id)
        return player.credits


def _close(player, wallet):
    with _write(player):
        player.holdem_wallet = None
        if wallet["mode"] == "cash":
            player.credit(wallet["refund"])
            player.record_result("holdem-practice-cash", wallet["buyin"], wallet["refund"])
    if wallet["mode"] == "cash":
        house.post_player_result(wallet["refund"] - wallet["buyin"])


def close_wallet(username, table_id=None):
    """A missing table id recovers a balance from a restarted or expired table."""
    with state_lock:
        player = _player(username)
        wallet = player.holdem_wallet
        if wallet and (table_id is None or wallet["id"] == table_id):
            _close(player, wallet)
            return wallet["refund"]
        return 0
