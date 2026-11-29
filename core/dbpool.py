# core/dbpool.py v1.0 — кэш SQLite-соединений: убирает тормоза /start и лишних PRAGMA
import threading, sqlite3
from core.config import DB_PATH

_local = threading.local()

class _Conn:
    """Прокси: close() из кода не закрывает кэшированное соединение."""
    def __init__(self, c): self._c = c
    def __getattr__(self, n): return getattr(self._c, n)
    def close(self): pass
    def __enter__(self): return self._c.__enter__()
    def __exit__(self, *a): return self._c.__exit__(*a)

def get_conn(timeout: int = 30):
    c = getattr(_local, "conn", None)
    if c is None:
        c = sqlite3.connect(str(DB_PATH), timeout=timeout, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA busy_timeout=5000")
        _local.conn = c
    return _Conn(c)

def install():
    from core import db
    c = sqlite3.connect(str(DB_PATH), timeout=30)
    c.execute("PRAGMA journal_mode=WAL")
    c.close()
    db.get_conn = get_conn
