# collector/scheduler.py v3.0 — непрерывный режим: без волн, без сна, без тихих часов
from datetime import datetime
from core import db
from core.config import MSK

# публичный API сохранён (runner не меняется):
# ensure_today_schedule / get_next_wave / seconds_until_next_wave /
# mark_wave_executed / wave_kind / is_sleep_window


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


def ensure_today_schedule():
    """Непрерывный режим: держим ровно один ожидающий слот, чистим старье."""
    c = db.get_conn()
    c.execute("DELETE FROM wave_schedule WHERE date < date('now','-7 days')")
    c.commit()
    c.close()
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
    """0 = сканировать сейчас. Пауза между проходами — у runner (60 с)."""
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
