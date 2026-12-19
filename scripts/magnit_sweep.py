# scripts/magnit_sweep.py — по 1 запросу на каждый магазин Магнита (вся РФ):
# проверка работоспособности перед открытием сервиса. Возобновляемый (таблица magnit_sweep),
# без уведомлений, адаптивные паузы при серии отказов. Лог: /opt/5ka_bot/magnit_sweep.log
import random
import sqlite3
import sys
import time
import os
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m


def tg(text):
    try:
        env = {}
        for line in open("/opt/5ka_bot/.env", encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip())
        tok = env.get("BOT_TOKEN") or os.getenv("BOT_TOKEN")
        oid = env.get("OWNER_ID") or os.getenv("OWNER_ID")
        if not tok or not oid:
            return
        data = urllib.parse.urlencode({"chat_id": oid, "text": text}).encode()
        urllib.request.urlopen(urllib.request.Request(
            f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=15)
    except Exception as e:
        print("tg fail:", e, flush=True)

DB = "/opt/5ka_bot/5ka_data.db"
c = sqlite3.connect(DB, timeout=60)
c.row_factory = sqlite3.Row
c.execute("""CREATE TABLE IF NOT EXISTS magnit_sweep (
    store_id TEXT PRIMARY KEY, ok INTEGER, items INTEGER, ts INTEGER, err TEXT DEFAULT '')""")
c.commit()
rows = c.execute("""SELECT store_id, store_type, status FROM stores
    WHERE network='magnit' AND status!='deleted'
    AND store_id NOT IN (SELECT store_id FROM magnit_sweep)""").fetchall()
total_all = c.execute("SELECT COUNT(*) FROM stores WHERE network='magnit' AND status!='deleted'").fetchone()[0]
print(f"=== SWEEP старт: осталось {len(rows)} из {total_all} ===", flush=True)
ok = fail = 0
streak_fail = 0
t0 = time.time()
for i, r in enumerate(rows, 1):
    code, stype = r["store_id"], r["store_type"] or "MM"
    err, n = "", -1
    for attempt in range(3):
        try:
            res = m.catalog(code, limit=1, only_discount=True, store_type=stype, strict=True)
            n = len(res["items"])
            break
        except Exception as e:
            err = str(e)[:120]
            time.sleep(5 * (attempt + 1))
    now = int(time.time())
    if n >= 0:
        ok += 1
        streak_fail = 0
        c.execute("INSERT OR REPLACE INTO magnit_sweep VALUES (?,?,?,?,?)", (code, 1, n, now, ""))
        if r["status"] in ("alarm", "broken"):
            c.execute("""UPDATE stores SET status=?, empty_streak=0, last_ping=?, last_error=''
                WHERE store_id=?""", ("active" if n else "expected", now, code))
        else:
            c.execute("UPDATE stores SET last_ping=?, empty_streak=0 WHERE store_id=?", (now, code))
    else:
        fail += 1
        streak_fail += 1
        c.execute("INSERT OR REPLACE INTO magnit_sweep VALUES (?,?,?,?,?)", (code, 0, 0, now, err))
        if streak_fail >= 15:
            print(f"пауза 600с: {streak_fail} отказов подряд", flush=True)
            time.sleep(600)
            streak_fail = 0
        elif streak_fail >= 5:
            print(f"пауза 120с: {streak_fail} отказов подряд", flush=True)
            time.sleep(120)
    c.commit()
    if i % 500 == 0:
        el = time.time() - t0
        eta = (len(rows) - i) * el / i / 3600
        print(f"прогресс {i}/{len(rows)} ok={ok} fail={fail} ETA {eta:.1f} ч", flush=True)
    time.sleep(random.uniform(0.6, 1.0))
cum_ok = c.execute("SELECT COUNT(*) FROM magnit_sweep WHERE ok=1").fetchone()[0]
cum_fail = c.execute("SELECT COUNT(*) FROM magnit_sweep WHERE ok=0").fetchone()[0]
fails = [r["store_id"] for r in c.execute("SELECT store_id FROM magnit_sweep WHERE ok=0")]
with open("/opt/5ka_bot/magnit_sweep_fails.txt", "w") as f:
    f.write("\n".join(fails))
print(f"=== SWEEP итог прогона: ok={ok} fail={fail} | всего ok={cum_ok} fail={cum_fail} ===", flush=True)
tg(f"✅ Sweep Магнита завершён: ответили {cum_ok} из {total_all}, отказов {cum_fail}. "
   f"Список отказов: /opt/5ka_bot/magnit_sweep_fails.txt")
c.close()