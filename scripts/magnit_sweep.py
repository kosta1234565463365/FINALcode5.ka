# scripts/magnit_sweep.py — по 1 запросу на каждый магазин Магнита (вся РФ):
# проверка работоспособности перед открытием сервиса. Возобновляемый (таблица magnit_sweep),
# 2 потока с адаптивными паузами при серии отказов, без уведомлений во время работы.
# TG-отчёт владельцу по завершении (ночью — откладывается до 08:00 МСК). Лог: magnit_sweep.log
import random
import sqlite3
import sys
import threading
import time
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

DB = "/opt/5ka_bot/5ka_data.db"
MSK = timezone(timedelta(hours=3))
WORKERS = 2

lock = threading.Lock()
cnt = {"ok": 0, "fail": 0, "done": 0, "streak": 0}
local = threading.local()


def conn():
    if not hasattr(local, "c"):
        local.c = sqlite3.connect(DB, timeout=60)
        local.c.row_factory = sqlite3.Row
    return local.c


def tg(text):
    try:
        h = datetime.now(MSK).hour
        if h >= 23 or h < 8:
            wait = (8 - h) % 24
            print(f"tg отложен до 08:00 МСК ({wait} ч)", flush=True)
            time.sleep(wait * 3600)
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
        for attempt in range(3):
            try:
                urllib.request.urlopen(urllib.request.Request(
                    f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=15)
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 2:
                    time.sleep(30)
                    continue
                raise
    except Exception as e:
        print("tg fail:", e, flush=True)


c0 = sqlite3.connect(DB, timeout=60)
c0.row_factory = sqlite3.Row
c0.execute("""CREATE TABLE IF NOT EXISTS magnit_sweep (
    store_id TEXT PRIMARY KEY, ok INTEGER, items INTEGER, ts INTEGER, err TEXT DEFAULT '')""")
c0.commit()
rows = c0.execute("""SELECT store_id, store_type, status FROM stores
    WHERE network='magnit' AND status!='deleted'
    AND store_id NOT IN (SELECT store_id FROM magnit_sweep)""").fetchall()
total_all = c0.execute("SELECT COUNT(*) FROM stores WHERE network='magnit' AND status!='deleted'").fetchone()[0]
c0.close()
queue = iter(rows)
print(f"=== SWEEP старт: осталось {len(rows)} из {total_all}, потоков {WORKERS} ===", flush=True)
t0 = time.time()


def worker():
    c = conn()
    while True:
        with lock:
            r = next(queue, None)
        if r is None:
            return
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
            c.execute("INSERT OR REPLACE INTO magnit_sweep VALUES (?,?,?,?,?)", (code, 1, n, now, ""))
            if r["status"] in ("alarm", "broken"):
                c.execute("""UPDATE stores SET status=?, empty_streak=0, last_ping=?, last_error=''
                    WHERE store_id=?""", ("active" if n else "expected", now, code))
            else:
                c.execute("UPDATE stores SET last_ping=?, empty_streak=0 WHERE store_id=?", (now, code))
        else:
            c.execute("INSERT OR REPLACE INTO magnit_sweep VALUES (?,?,?,?,?)", (code, 0, 0, now, err))
        c.commit()
        with lock:
            cnt["done"] += 1
            cnt["ok" if n >= 0 else "fail"] += 1
            cnt["streak"] = 0 if n >= 0 else cnt["streak"] + 1
            streak = cnt["streak"]
            done = cnt["done"]
            if done % 500 == 0:
                el = time.time() - t0
                eta = (len(rows) - done) * el / done / 3600
                print(f"прогресс {done}/{len(rows)} ok={cnt['ok']} fail={cnt['fail']} ETA {eta:.1f} ч", flush=True)
        if n < 0:
            if streak >= 15:
                print(f"пауза 600с: {streak} отказов подряд", flush=True)
                time.sleep(600)
                with lock:
                    cnt["streak"] = 0
            elif streak >= 5:
                print(f"пауза 120с: {streak} отказов подряд", flush=True)
                time.sleep(120)
        time.sleep(random.uniform(0.6, 1.0))


ths = [threading.Thread(target=worker, daemon=True) for _ in range(WORKERS)]
for t in ths:
    t.start()
for t in ths:
    t.join()

c = sqlite3.connect(DB, timeout=60)
cum_ok = c.execute("SELECT COUNT(*) FROM magnit_sweep WHERE ok=1").fetchone()[0]
cum_fail = c.execute("SELECT COUNT(*) FROM magnit_sweep WHERE ok=0").fetchone()[0]
fails = [r[0] for r in c.execute("SELECT store_id FROM magnit_sweep WHERE ok=0")]
with open("/opt/5ka_bot/magnit_sweep_fails.txt", "w") as f:
    f.write("\n".join(fails))
print(f"=== SWEEP итог прогона: ok={cnt['ok']} fail={cnt['fail']} | всего ok={cum_ok} fail={cum_fail} ===", flush=True)
tg(f"✅ Sweep Магнита завершён: ответили {cum_ok} из {total_all}, отказов {cum_fail}. "
   f"Список отказов: /opt/5ka_bot/magnit_sweep_fails.txt")
c.close()