"""Helpers for protecting the simulator's process-wide mutable state.

The player wallet, loans and in-progress multi-step games are singletons. A
production WSGI server handles requests on multiple threads, so state-changing
views must run as one transaction.
"""
import threading
from functools import wraps

state_lock = threading.RLock()


def with_state_lock(fn):
    """Serialize a Flask view that reads or changes shared simulator state."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        with state_lock:
            return fn(*args, **kwargs)
    return wrapper
