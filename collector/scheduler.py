# collector/scheduler.py v2.0 CANON — 9 волн + точечная 08:00, джиттер, сон
import random
from datetime import datetime, timedelta
from core import db
from core.config import (MSK, WAVE_BASE, POINT_CHECK_TIME, STRICT_WAVES,
                         WAVE_JITTER_MIN, WAVE_MIN_GAP_MIN, SLEEP_UNTIL)

# нумерация: 1=07:00, 2=08:00(точечная), 3..10 = остальные базы
def _slots():
    bases = [WAVE_BASE[0], POINT_CHECK_TIME] + WAVE_BASE[1:]
    return sorted(enumerate(bases, 1), key=lambda t: t[1])

def _hm(s):
    h, m = map(int, s.split(":")); return h * 60 + m

def _fmt(mins):
    return f"{mins // 60:02d}:{mins % 60:02d}"

def ensure_today_schedule():
    date = datetime.now(MSK).strftime("%Y-%m-%d")
    c = db.get_conn()
    have = c.execute("SELECT COUNT(*) c FROM wave_schedule WHERE date=?", (date,)).fetchone()["c"]
    if have:
        c.close(); return
    prev = None
    for num, base in _slots():
        bm = _hm(base)
        if base in STRICT_WAVES:
            actual = bm
        else:
            lo, hi = -WAVE_JITTER_MIN, WAVE_JITTER_MIN
            if base == WAVE_BASE[-1]: hi = 0  # финальная волна не позже 21:30
            actual = bm + random.randint(lo, hi)
            if prev is not None and actual - prev < WAVE_MIN_GAP_MIN:
                actual = prev + WAVE_MIN_GAP_MIN
        prev = actual
        c.execute("INSERT OR IGNORE INTO wave_schedule (date,wave_number,base_time,actual_time,executed) VALUES(?,?,?,?,0)",
                  (date, num, base, _fmt(actual)))
    c.commit(); c.close()

def _next_row():
    date = datetime.now(MSK).strftime("%Y-%m-%d")
    c = db.get_conn()
    r = c.execute("SELECT * FROM wave_schedule WHERE date=? AND executed=0 ORDER BY wave_number LIMIT 1", (date,)).fetchone()
    c.close(); return r

def get_next_wave():
    r = _next_row()
    return dict(r) if r else None

def seconds_until_next_wave():
    r = _next_row()
    if not r: return None
    now = datetime.now(MSK)
    target = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=_hm(r["actual_time"]))
    return int((target - now).total_seconds())

def mark_wave_executed(num):
    date = datetime.now(MSK).strftime("%Y-%m-%d")
    c = db.get_conn()
    c.execute("UPDATE wave_schedule SET executed=1 WHERE date=? AND wave_number=?", (date, num))
    c.commit(); c.close()

def wave_kind(num):
    return "morning7" if num == 1 else ("morning8" if num == 2 else "normal")

def is_sleep_window():
    now = datetime.now(MSK)
    if now.hour < _hm(SLEEP_UNTIL) // 60: return True
    if now.hour >= 22: return True
    date = now.strftime("%Y-%m-%d")
    c = db.get_conn()
    left = c.execute("SELECT COUNT(*) c FROM wave_schedule WHERE date=? AND executed=0", (date,)).fetchone()["c"]
    c.close()
    return left == 0
