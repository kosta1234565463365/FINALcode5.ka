# collector/scheduler.py v3.1 — непрерывный режим + сторож зависших задач и барьера
import time
from datetime import datetime
from core import db
from core.config import MSK

STUCK_AFTER_S = 1800


def _hm(s):
    h, m = map(int, s.split(":"))
    return h * 60 + m


def _fmt(mins):
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _date():
    return datetime.now(MSK).strftime("%Y-%m-%d")


def _pending():
    c = db.get_conn()
    r = c.execute("""SELECT * FROM wave_schedule WHERE date=? AND executed=0
                     ORDER BY wave_number LIMIT 1""", (_date(),)).fetchone()
    c.close()
    return r


def _heal():
    """Сторож: задачи, застрявшие в running >30 мин, и барьер без живого прозвона.
    Раньше такая хватка останавливала коллектор навсегда и без единой записи в лог."""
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
            db.sset("watch_tasks_ts", "0")
            healed = len(ids)
    else:
        db.sset("watch_tasks", sig)
        db.sset("watch_tasks_ts", str(now))
    if db.sget("call_barrier", "0") == "1" and not mc:
        db.sset("call_barrier", "0")
        healed += 1
    return healed


def ensure_today_schedule():
    """Непрерывный режим: ровно один ожидающий слот + сторож + чистка старья."""
    c = db.get_conn()
    c.execute("DELETE FROM wave_schedule WHERE date < date('now','-7 days')")
    c.commit()
    c.close()
    try:
        _heal()
    except Exception:
        pass
    if _pending():
        return
    c = db.get_conn()
    n = c.execute("SELECT COALESCE(MAX(wave_number),0)+1 n FROM wave_schedule WHERE date=?",
                  (_date(),)).fetchone()["n"]
    hm = datetime.now(MSK).strftime("%H:%M")
    c.execute("""INSERT OR IGNORE INTO wave_schedule
                 (date,wave_number,base_time,actual_time,executed) VALUES(?,?,?,?,0)""",
              (_date(), n, hm, hm))
    c.commit()
    c.close()


def get_next_wave():
    ensure_today_schedule()
    r = _pending()
    return dict(r) if r else None


def seconds_until_next_wave():
    return 0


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
