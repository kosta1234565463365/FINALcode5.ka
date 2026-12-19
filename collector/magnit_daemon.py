# collector/magnit_daemon.py v1.8 — обходы по кругу (07:00 + каждые 3 ч) + суточная история + защита статусов человека
# + покрытие: цены только в городах пользователей (каталог всероссийский)
from __future__ import annotations
import argparse
import math
import os
import random
import signal
import sqlite3
import sys
import time
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m
import magnit_food as food
import magnit_cats as cats

DB = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"
MSK = timezone(timedelta(hours=3))
PAUSE_MIN, PAUSE_MAX = 1.5, 2.5
ROUND_TIMES = ["07:00", "10:00", "13:00", "16:00", "19:00", "22:00"]
STOCK_SUSPECT = 500
EMPTY_ALARM, EMPTY_BROKEN = 3, 10
IDLE_SLEEP = 60
LOW_YIELD = ("MM_MINI", "V1")
FROZEN = ("paused", "deleted")
HIST_LIMIT_DEFAULT = 40
HIST_DAYS_DEFAULT = 21
OTHER_DAYS_DEFAULT = 3
RET_EVERY = 1800
RUN = True


def _stop(sig, frm):
    global RUN
    RUN = False
    print(f"[signal {sig}] останавливаюсь после текущей точки", flush=True)


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def log(msg):
    print(time.strftime("%H:%M:%S ") + str(msg), flush=True)


def conn():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def day_start():
    n = datetime.now(MSK)
    return int(datetime(n.year, n.month, n.day, tzinfo=MSK).timestamp())


def sget(c, k, d=""):
    r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return r["v"] if r else d


def sset(c, k, v):
    c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES(?,?)", (k, str(v)))
    c.commit()


def migrate(c):
    cols = [r[1] for r in c.execute("PRAGMA table_info(prices)")]
    for col, decl in (("stock_suspect", "INTEGER DEFAULT 0"),
                      ("in_food", "INTEGER DEFAULT -1")):
        if col not in cols:
            c.execute(f"ALTER TABLE prices ADD COLUMN {col} {decl}")
            c.commit()
            log(f"миграция: prices.{col}")
    cols = [r[1] for r in c.execute("PRAGMA table_info(stores)")]
    if "store_type" not in cols:
        c.execute("ALTER TABLE stores ADD COLUMN store_type TEXT DEFAULT ''")
        c.commit()
        log("миграция: stores.store_type")
    c.execute("CREATE INDEX IF NOT EXISTS idx_prices_src ON prices(store_id,plu,source,ts)")
    c.commit()


def db_size_mb():
    t = 0
    for s in ("", "-wal", "-shm"):
        try:
            t += os.path.getsize(DB + s)
        except OSError:
            pass
    return round(t / 1048576, 1)


def hav(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def hist_stores(c, limit):
    """Точки с полной суточной историей: ближайшие к геолокации платящих.
    Гео нет — берём точки с наибольшим числом акционных пар."""
    if limit <= 0:
        return set()
    rows = [dict(r) for r in c.execute(
        """SELECT store_id, lon, lat FROM stores
           WHERE network=? AND COALESCE(status,'') NOT IN ('paused','deleted')""",
        (NET,))]
    if not rows:
        return set()
    geos = []
    for u in c.execute("SELECT user_id FROM users WHERE active_until>?", (int(time.time()),)):
        raw = sget(c, f"ugeo:{u['user_id']}", "")
        if "," in raw:
            try:
                lon, lat = raw.split(",")
                geos.append((float(lon), float(lat)))
            except ValueError:
                pass
    if geos:
        def dist(r):
            return min(hav(g[0], g[1], r["lon"] or 0, r["lat"] or 0) for g in geos)
        rows.sort(key=dist)
        picked = [r["store_id"] for r in rows[:limit]]
        log(f"история: {len(picked)} ближайших к гео точек (гео найдено: {len(geos)})")
    else:
        cnt = {r["store_id"]: 0 for r in rows}
        for r in c.execute("SELECT store_id, COUNT(*) n FROM prices WHERE source='api' GROUP BY store_id"):
            if r["store_id"] in cnt:
                cnt[r["store_id"]] = r["n"]
        picked = sorted(cnt, key=lambda k: -cnt[k])[:limit]
        log(f"история: гео нет — взял {len(picked)} точек с максимумом цен")
    return set(picked)


def backfill_cats(c):
    rows = c.execute("""SELECT DISTINCT pr.plu, pr.name, pr.category_name
                        FROM products pr JOIN prices p ON p.plu=pr.plu
                        JOIN stores s ON s.store_id=p.store_id
                        WHERE s.network=?""", (NET,)).fetchall()
    log(f"товаров Магнита к разметке: {len(rows)}")
    upd, dist = [], {}
    for r in rows:
        cat = cats.category_of(r["name"])
        if not cat:
            continue
        dist[cat] = dist.get(cat, 0) + 1
        if cat != (r["category_name"] or ""):
            upd.append((cat, r["plu"]))
    c.executemany("UPDATE products SET category_name=? WHERE plu=?", upd)
    c.commit()
    log(f"обновлено категорий: {len(upd)}")
    for cat in cats.CATS:
        log(f"   {dist.get(cat, 0):>7}  {cat}")


def pick(c, batch, city, low_hours):
    cutoff = int(time.time()) - int(low_hours * 3600)
    ph = ",".join("?" * len(LOW_YIELD))
    fz = ",".join("?" * len(FROZEN))
    q = f"""SELECT store_id, COALESCE(NULLIF(store_type,''),'MM') st,
                   COALESCE(empty_streak,0) es
            FROM stores WHERE network=?
              AND COALESCE(status,'') NOT IN ({fz})
              AND (COALESCE(NULLIF(store_type,''),'MM') NOT IN ({ph})
                   OR COALESCE(last_ping,0) < ?)
              AND (COALESCE(status,'') != 'broken' OR COALESCE(last_ping,0) < ?)"""
    args = [NET, *FROZEN, *LOW_YIELD, cutoff, cutoff]
    if city:
        q += " AND city=?"
        args.append(city)
    q += " ORDER BY COALESCE(last_ping,0) ASC LIMIT ?"
    args.append(batch)
    return [(r["store_id"], r["st"], r["es"]) for r in c.execute(q, args)]


def covered_cities(c):
    """Города, где есть пользователи: выбранные магазины (любых сетей) + ближайшее к гео пользователя.
    Каталог магазинов всероссийский, но цены собираются только там, где они кому-то нужны;
    выбор магазина в новом городе автоматически подключает город к следующему обходу."""
    cities = {r["city"] for r in c.execute(
        """SELECT DISTINCT s.city FROM user_stores us JOIN stores s ON s.store_id=us.store_id
           WHERE COALESCE(s.city,'')!=''""")}
    cities |= {r["city"] for r in c.execute(
        "SELECT DISTINCT city FROM users WHERE COALESCE(city,'')!=''")}
    geos = c.execute("SELECT v FROM settings WHERE k LIKE 'ugeo:%'").fetchall()
    if geos:
        stores = c.execute("""SELECT city, lat, lon FROM stores
            WHERE COALESCE(city,'')!='' AND lat IS NOT NULL AND lon IS NOT NULL""").fetchall()
        for g in geos:
            try:
                lon, lat = map(float, g["v"].split(","))
            except Exception:
                continue
            best, bd = None, 1e9
            for s in stores:
                d = (s["lat"] - lat) ** 2 + ((s["lon"] - lon) * 0.56) ** 2
                if d < bd:
                    bd, best = d, s["city"]
            if best:
                cities.add(best)
    return cities


def round_stores(c, city="", cities=None):
    """Полный круг: магазины Магнита кроме паузы/удалённых, по давности обхода.
    cities — ограничение городов покрытия (None = все)."""
    fz = ",".join("?" * len(FROZEN))
    q = f"""SELECT store_id, COALESCE(NULLIF(store_type,''),'MM') st,
                   COALESCE(empty_streak,0) es
            FROM stores WHERE network=? AND COALESCE(status,'') NOT IN ({fz})"""
    args = [NET, *FROZEN]
    if city:
        q += " AND city=?"
        args.append(city)
    if cities:
        q += f" AND city IN ({','.join('?' * len(cities))})"
        args.extend(sorted(cities))
    q += " ORDER BY COALESCE(last_ping,0) ASC"
    return [(r["store_id"], r["st"], r["es"]) for r in c.execute(q, args)]


def next_round_after(base_ts):
    now = datetime.now(MSK)
    cands = []
    for day_off in (-1, 0, 1):
        d = now + timedelta(days=day_off)
        for t in ROUND_TIMES:
            h, mm = map(int, t.split(":"))
            dt = datetime(d.year, d.month, d.day, h, mm, tzinfo=MSK)
            if dt.timestamp() >= base_ts:
                cands.append(dt.timestamp())
    return min(cands) if cands else None


def wait_round(last_end, c=None):
    """Ждём ближайший слот обхода после завершения предыдущего круга.
    Если обход длился дольше 3 часов и слот уже прошёл — стартуем сразу,
    обходы не наслаиваются. При старте демона догоняем последний прошедший слот.
    magnit_kick_ts (новый город/гео пользователя) запускает обход немедленно."""
    base = last_end if last_end else time.time() - 3 * 3600
    nxt = next_round_after(base)
    if nxt and nxt > time.time():
        log(f"следующий обход в {datetime.fromtimestamp(nxt, MSK).strftime('%H:%M')} "
            f"(через {int((nxt - time.time()) // 60)} мин)")
    while RUN and nxt and time.time() < nxt:
        if c is not None:
            try:
                kick = int(c.execute("SELECT v FROM settings WHERE k='magnit_kick_ts'").fetchone()["v"] or 0)
            except Exception:
                kick = 0
            if kick > base:
                log("kick: новый город/гео пользователя — обход сейчас")
                return time.time()
        time.sleep(min(30, max(1, nxt - time.time())))
    return nxt


def scan_store(code, stype, until_pct, max_pages):
    out, seen, offset, pages = [], set(), 0, 0
    while pages < max_pages and RUN:
        res = m.catalog(code, offset=offset, sort="discount", order="desc",
                        only_discount=True, store_type=stype, strict=True)
        items, pg = res["items"], res["pagination"]
        pages += 1
        if not items:
            break
        below = False
        for it in items:
            if it["plu"] and it["plu"] not in seen:
                seen.add(it["plu"])
                out.append(it)
            if (it["discount_pct"] or 0) < until_pct:
                below = True
        if below or not pg.get("hasMore"):
            break
        offset = pg.get("nextOffset") or (offset + 50)
        m._pause()
    return out, pages


def upsert_product(c, plu, name, now, img=""):
    if not plu or not name:
        return
    cat = cats.category_of(name) or "Сезонные и прочие"
    if c.execute("SELECT plu FROM products WHERE plu=?", (plu,)).fetchone():
        c.execute("""UPDATE products SET name=?, category_name=?, last_seen_at=?,
                            img_url=COALESCE(NULLIF(?,''),img_url)
                     WHERE plu=?""", (name, cat, now, img or "", plu))
    else:
        c.execute("""INSERT INTO products
                     (plu, barcode, name, category_id, category_name, img_url,
                      first_seen_at, last_seen_at)
                     VALUES (?,?,?,?,?,?,?,?)""",
                  (plu, "", name, "", cat, img or "", now, now))


def _same(a, b):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(a - b) < 0.01


def write_items(c, code, items, now, ds, full):
    """full=True  — одно наблюдение В СУТКИ на пару (+ строка при смене цены).
       full=False — прежний дедуп по цене: UPDATE ts, строку не плодим."""
    ins, skip, susp, edible, days_new = 0, 0, 0, 0, 0
    for x in items:
        if not x["plu"] or x["price"] is None:
            continue
        stock = x["stock"]
        bad = 1 if isinstance(stock, (int, float)) and stock > STOCK_SUSPECT else 0
        susp += bad
        f = food.classify(x["name"])
        if f == 1:
            edible += 1
        reg, price = x["old_price"], x["price"]
        upsert_product(c, x["plu"], x["name"], now, x.get("img_url", ""))
        promo = "card" if x["card_only"] else "promo"

        if full:
            today = c.execute("""SELECT id, regular, price FROM prices
                                 WHERE store_id=? AND plu=? AND source='api' AND ts>=?
                                 ORDER BY ts DESC, id DESC LIMIT 1""",
                              (code, x["plu"], ds)).fetchone()
            if today is not None and _same(today["price"], price) and _same(today["regular"], reg):
                c.execute("""UPDATE prices SET ts=?, stock=?, stock_suspect=?, in_food=?
                             WHERE id=?""", (now, stock, bad, f, today["id"]))
                skip += 1
                continue
            if today is None:
                days_new += 1
        else:
            last = c.execute("""SELECT id, regular, price FROM prices
                                WHERE store_id=? AND plu=? AND source='api'
                                ORDER BY ts DESC, id DESC LIMIT 1""",
                             (code, x["plu"])).fetchone()
            if last is not None and _same(last["price"], price) and _same(last["regular"], reg):
                c.execute("""UPDATE prices SET ts=?, stock=?, stock_suspect=?, in_food=?
                             WHERE id=?""", (now, stock, bad, f, last["id"]))
                skip += 1
                continue

        c.execute("""INSERT INTO prices
                     (store_id, plu, regular, price, discount_pct, stock, source,
                      promo_type, ts, stock_suspect, in_food)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (code, x["plu"], reg, price, x["discount_pct"], stock,
                   "api", promo, now, bad, f))
        ins += 1
    return ins, skip, susp, edible, days_new


def update_status(c, code, n_items, prev_es, now):
    """Статусы человека (paused/deleted) — неприкосновенны."""
    row = c.execute("SELECT status FROM stores WHERE store_id=?", (code,)).fetchone()
    cur = (row["status"] if row else "") or ""
    if cur in FROZEN:
        c.execute("UPDATE stores SET last_ping=? WHERE store_id=?", (now, code))
        return cur
    if n_items == 0:
        # HTTP 200 без акционных товаров — магазин жив, просто нет акций сейчас
        c.execute("""UPDATE stores SET empty_streak=0, status='active', last_ping=?,
                            last_seen_at=?, last_error='' WHERE store_id=?""", (now, now, code))
        return "active"
    c.execute("""UPDATE stores SET empty_streak=0, status='active', last_ping=?,
                        last_seen_at=?, last_error='' WHERE store_id=?""", (now, now, code))
    return "active"


def retention(c, hist_set, hist_days, other_days):
    """Двухуровневая чистка. Последняя строка каждой пары неприкосновенна."""
    if hist_days <= 0 and other_days <= 0:
        return 0
    now = int(time.time())
    c.execute("CREATE TEMP TABLE IF NOT EXISTS _keep(id INTEGER PRIMARY KEY)")
    c.execute("DELETE FROM _keep")
    c.execute("INSERT INTO _keep SELECT MAX(id) FROM prices GROUP BY store_id, plu")
    c.execute("CREATE TEMP TABLE IF NOT EXISTS _hist(store_id TEXT PRIMARY KEY)")
    c.execute("DELETE FROM _hist")
    if hist_set:
        c.executemany("INSERT OR IGNORE INTO _hist VALUES(?)", [(s,) for s in hist_set])
    n = 0
    if other_days > 0:
        n += c.execute("""DELETE FROM prices WHERE id IN (
            SELECT p.id FROM prices p
            LEFT JOIN _keep k ON k.id=p.id
            LEFT JOIN _hist h ON h.store_id=p.store_id
            WHERE k.id IS NULL AND h.store_id IS NULL AND p.ts<?
              AND p.store_id IN (SELECT store_id FROM stores WHERE network=?))""",
                       (now - other_days * 86400, NET)).rowcount
    if hist_days > 0:
        n += c.execute("""DELETE FROM prices WHERE id IN (
            SELECT p.id FROM prices p
            LEFT JOIN _keep k ON k.id=p.id
            JOIN _hist h ON h.store_id=p.store_id
            WHERE k.id IS NULL AND p.ts<?)""",
                       (now - hist_days * 86400,)).rowcount
    c.commit()
    return n


def deep_pairs(c):
    return c.execute("""SELECT COUNT(*) FROM (
        SELECT 1 FROM prices GROUP BY store_id, plu
        HAVING COUNT(DISTINCT ts/86400)>=3)""").fetchone()[0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--city", default="")
    p.add_argument("--batch", type=int, default=20)
    p.add_argument("--pages", type=int, default=12)
    p.add_argument("--until-pct", dest="until_pct", type=int, default=50)
    p.add_argument("--dedup-hours", dest="dedup_hours", type=float, default=6.0)
    p.add_argument("--low-yield-hours", dest="low_yield_hours", type=float, default=24.0)
    p.add_argument("--hist-limit", dest="hist_limit", type=int, default=-1)
    p.add_argument("--hist-days", dest="hist_days", type=int, default=-1)
    p.add_argument("--other-days", dest="other_days", type=int, default=-1)
    p.add_argument("--retention-days", dest="retention_days", type=int, default=0)
    p.add_argument("--backfill-cats", dest="backfill_cats", action="store_true")
    p.add_argument("--once", action="store_true")
    p.add_argument("--max-cycles", type=int, default=0)
    a = p.parse_args()

    c = conn()
    migrate(c)
    if a.backfill_cats:
        log("=== РАЗМЕТКА КАТЕГОРИЙ МАГНИТА ===")
        backfill_cats(c)
        c.close()
        return

    hl = a.hist_limit if a.hist_limit >= 0 else int(sget(c, "hist_full_limit", HIST_LIMIT_DEFAULT) or 0)
    hd = a.hist_days if a.hist_days >= 0 else int(sget(c, "hist_days", HIST_DAYS_DEFAULT) or 0)
    od = a.other_days if a.other_days >= 0 else int(sget(c, "hist_other_days", OTHER_DAYS_DEFAULT) or 0)
    sset(c, "hist_full_limit", hl)
    sset(c, "hist_days", hd)
    sset(c, "hist_other_days", od)
    hist_set = hist_stores(c, hl)

    total = c.execute("SELECT COUNT(*) FROM stores WHERE network=?", (NET,)).fetchone()[0]
    frozen = c.execute(f"""SELECT COUNT(*) FROM stores WHERE network=?
                           AND COALESCE(status,'') IN ({",".join("?"*len(FROZEN))})""",
                       (NET, *FROZEN)).fetchone()[0]
    log(f"=== MAGNIT DAEMON v1.8 === магазинов: {total} (на паузе/удалено: {frozen})")
    log(f"история: {len(hist_set)} точек × {hd} дн суточно | остальные {od} дн | "
        f"батч={a.batch} порог={a.until_pct}% стр≤{a.pages} БД={db_size_mb()}МБ")

    cycles = 0
    g_ins = g_skip = g_days = g_susp = g_empty = g_pages = g_cap = g_food = 0
    last_ret = 0
    last_end = 0.0
    deep = deep_pairs(c)
    while RUN:
        slot = wait_round(last_end, c)
        if not RUN:
            break
        cities = covered_cities(c) if not a.city else None
        stores = round_stores(c, a.city, cities)
        if not stores:
            log("нет магазинов для обхода — жду")
            time.sleep(IDLE_SLEEP)
            continue
        cycles += 1
        cov = f" · городов покрытия: {len(cities)}" if cities else ""
        log(f"=== ОБХОД {cycles} старт {datetime.now(MSK).strftime('%H:%M')} · магазинов: {len(stores)}{cov} ===")
        ds = day_start()
        c_ins = c_skip = c_days = c_susp = c_empty = c_pages = c_cap = c_food = 0
        for code, stype, es in stores:
            if not RUN:
                break
            try:
                items, pages = scan_store(code, stype, a.until_pct, a.pages)
            except Exception as e:
                log(f"{code} ошибка: {str(e)[:90]}")
                time.sleep(5)
                continue
            now = int(time.time())
            full = code in hist_set
            ins, skip, susp, edible, dnew = write_items(c, code, items, now, ds, full)
            st = update_status(c, code, len(items), es, now)
            c.commit()
            c_ins += ins; c_skip += skip; c_days += dnew; c_susp += susp
            c_pages += pages; c_food += edible
            if pages >= a.pages and items and all((x["discount_pct"] or 0) >= a.until_pct for x in items):
                c_cap += 1
            if not items:
                c_empty += 1
            dp = sum(1 for x in items if (x["discount_pct"] or 0) >= a.until_pct)
            log(f"{code} [{stype}] стр={pages} акц={len(items)} глуб={dp} еда={edible} "
                f"+цен={ins} новых_суток={dnew} дубл={skip} подозр={susp} "
                f"{'ИСТ' if full else 'дедуп'} → {st}")
            time.sleep(random.uniform(PAUSE_MIN, PAUSE_MAX))

        g_ins += c_ins; g_skip += c_skip; g_days += c_days; g_susp += c_susp
        g_empty += c_empty; g_pages += c_pages; g_cap += c_cap; g_food += c_food
        done = c.execute("""SELECT COUNT(*) FROM stores WHERE network=?
                            AND COALESCE(last_ping,0)>0""", (NET,)).fetchone()[0]
        rows = c.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
        log(f"--- цикл {cycles}: +цен={c_ins} новых_суток={c_days} дубл={c_skip} "
            f"стр={c_pages} упоров={c_cap} пустых={c_empty} | пройдено {done}/{total} "
            f"| строк={rows} | пар≥3сут={deep} | БД={db_size_mb()}МБ")

        try:
            lastn = int(sget(c, "magnit_notify_ts", "0") or 0)
            if int(time.time()) - lastn >= 1800:
                from core import notify as _notify
                n = _notify.build_notifications()
                sset(c, "magnit_notify_ts", int(time.time()))
                log(f"уведомлений поставлено: {n}")
        except Exception as e:
            log(f"notify: {str(e)[:90]}")

        if time.time() - last_ret >= RET_EVERY:
            last_ret = time.time()
            rm = retention(c, hist_set, hd, od)
            if a.retention_days > 0:
                cut = int(time.time()) - a.retention_days * 86400
                rm += c.execute("""DELETE FROM prices WHERE ts<? AND store_id IN
                                   (SELECT store_id FROM stores WHERE network=?)""",
                                (cut, NET)).rowcount
                c.commit()
            deep = deep_pairs(c)
            log(f"ретенция: удалено {rm} | пар≥3сут={deep} | БД={db_size_mb()}МБ")

        if a.once or (a.max_cycles and cycles >= a.max_cycles):
            break
        last_end = time.time()

    log(f"ИТОГ: циклов={cycles} +цен={g_ins} новых_суток={g_days} дубл={g_skip} "
        f"стр={g_pages} упоров={g_cap} пустых={g_empty} БД={db_size_mb()}МБ")
    c.close()


if __name__ == "__main__":
    main()
