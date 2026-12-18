# collector/scheduler.py v4.0 — обходы по кругу: старт 07:00, каждые 3 часа, без волн
import time
from datetime import datetime
from core import db
from core.config import MSK, ROUND_TIMES

STUCK_AFTER_S = 1800


def _hm(s):
    h, m = map(int, s.split(":"))
    return h * 60 + m


def _fmt(mins):
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _date():
    return datetime.now(MSK).strftime("%Y-%m-%d")


def _now_min():
    n = datetime.now(MSK)
    return n.hour * 60 + n.minute


def _pending():
    """Ближайший слот обхода, время которого уже наступило."""
    c = db.get_conn()
    rows = c.execute("""SELECT * FROM wave_schedule WHERE date=? AND executed=0
                        ORDER BY wave_number""", (_date(),)).fetchall()
    c.close()
    nm = _now_min()
    for r in rows:
        if _hm(r["actual_time"]) <= nm:
            return r
    return None


def _heal():
    """Сторож: задачи, застрявшие в running >30 мин, и барьер без живого прозвона."""
    now = int(time.time())
    healed = 0
    c = db.get_conn()
    ids = [r["id"] for r in c.execute("SELECT id FROM task_queue WHERE status='running' ORDER BY id")]
    mc = c.execute("SELECT COUNT(*) c FROM task_queue WHERE task_type='mass_call' AND status='running'").fetchone()["c"]
    c.close()
    sig = ",".join(str(i) for i in ids)
    if ids and sig == db.sget("watch_tasks", ""):
        since = int(db.sget("watch_tasks_ts", "0") or 0)
        if since and now - since > STUCK_AFTER_S:
            c = db.get_conn()
            c.execute("UPDATE task_queue SET status='failed' WHERE status='running'")
            c.commit()
            c.close()
            db.sset("watch_tasks", "")
            db.sset("watch_tasks_ts", str(now))
            healed = len(ids)
    else:
        db.sset("watch_tasks", sig)
        db.sset("watch_tasks_ts", str(now))
    if db.sget("call_barrier", "0") == "1" and not mc:
        db.sset("call_barrier", "0")
        healed += 1
    return healed


def ensure_today_schedule():
    """Слоты обходов на сегодня: 07:00, 10:00, 13:00, 16:00, 19:00, 22:00.
    Прошлые слоты помечаем пропущенными, кроме последнего прошедшего —
    он выполняется как догоняющий обход при старте."""
    c = db.get_conn()
    c.execute("DELETE FROM wave_schedule WHERE date < date('now','-7 days')")
    c.commit()
    c.close()
    try:
        _heal()
    except Exception:
        pass
    day = _date()
    c = db.get_conn()
    for i, t in enumerate(ROUND_TIMES, 1):
        c.execute("""INSERT OR IGNORE INTO wave_schedule
                     (date,wave_number,base_time,actual_time,executed) VALUES(?,?,?,?,0)""",
                  (day, i, t, t))
    nm = _now_min()
    past = [i for i, t in enumerate(ROUND_TIMES, 1) if _hm(t) <= nm]
    for i in past[:-1]:
        c.execute("UPDATE wave_schedule SET executed=2 WHERE date=? AND wave_number=? AND executed=0",
                  (day, i))
    c.commit()
    c.close()


def get_next_wave():
    ensure_today_schedule()
    r = _pending()
    return dict(r) if r else None


def seconds_until_next_wave():
    c = db.get_conn()
    rows = c.execute("""SELECT * FROM wave_schedule WHERE date=? AND executed=0
                        ORDER BY wave_number""", (_date(),)).fetchall()
    c.close()
    n = datetime.now(MSK)
    nm = n.hour * 60 + n.minute
    for r in rows:
        d = _hm(r["actual_time"]) - nm
        if d <= 0:
            return 0
        return d * 60 - n.second
    return ((24 * 60 - nm) + _hm(ROUND_TIMES[0])) * 60 - n.second


def mark_wave_executed(num):
    c = db.get_conn()
    c.execute("UPDATE wave_schedule SET executed=1 WHERE date=? AND wave_number=?",
              (_date(), num))
    c.commit()
    c.close()
    ensure_today_schedule()


def wave_kind(num):
    return "normal"


def is_sleep_window():
    return False