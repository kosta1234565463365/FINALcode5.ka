# collector/magnit_daemon.py v1.5 — категории в 18 канонов + backfill, глубина 12, санити
from __future__ import annotations

import argparse
import os
import random
import signal
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m
import magnit_food as food
import magnit_cats as cats

DB = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"
PAUSE_MIN = 1.5
PAUSE_MAX = 2.5
STOCK_SUSPECT = 500
EMPTY_ALARM = 3
EMPTY_BROKEN = 10
IDLE_SLEEP = 60
LOW_YIELD = ("MM_MINI", "V1")
RUN = True


def _stop(sig, frm):
    global RUN
    RUN = False
    print(f"[signal {sig}] останавливаюсь после текущей точки", flush=True)


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def conn():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def migrate(c):
    cols = [r[1] for r in c.execute("PRAGMA table_info(prices)")]
    if "stock_suspect" not in cols:
        c.execute("ALTER TABLE prices ADD COLUMN stock_suspect INTEGER DEFAULT 0")
        c.commit()
        log("миграция: prices.stock_suspect")
    if "in_food" not in cols:
        c.execute("ALTER TABLE prices ADD COLUMN in_food INTEGER DEFAULT -1")
        c.commit()
        log("миграция: prices.in_food")
    cols = [r[1] for r in c.execute("PRAGMA table_info(stores)")]
    if "store_type" not in cols:
        c.execute("ALTER TABLE stores ADD COLUMN store_type TEXT DEFAULT ''")
        c.commit()
        log("миграция: stores.store_type")


def db_size_mb():
    t = 0
    for s in ("", "-wal", "-shm"):
        try:
            t += os.path.getsize(DB + s)
        except OSError:
            pass
    return round(t / 1048576, 1)


def backfill_cats(c):
    """Проставить канонические категории всем товарам Магнита. X5 не трогаем."""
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
    left = c.execute("""SELECT COUNT(DISTINCT pr.plu) FROM products pr
        JOIN prices p ON p.plu=pr.plu JOIN stores s ON s.store_id=p.store_id
        WHERE s.network=? AND pr.category_name IN ('Магнит','')""", (NET,)).fetchone()[0]
    log(f"осталось без канона: {left}")
    log(f"X5 не тронут: {c.execute(chr(83)+'ELECT COUNT(*) FROM stores WHERE network=' + chr(39) + 'pyaterochka' + chr(39)).fetchone()[0]}")


def pick(c, batch, city, low_hours):
    cutoff = int(time.time()) - int(low_hours * 3600)
    ph = ",".join("?" * len(LOW_YIELD))
    q = f"""SELECT store_id, COALESCE(NULLIF(store_type,''),'MM') st,
                   COALESCE(empty_streak,0) es
            FROM stores WHERE network=?
              AND (COALESCE(NULLIF(store_type,''),'MM') NOT IN ({ph})
                   OR COALESCE(last_ping,0) < ?)
              AND (COALESCE(status,'') != 'broken' OR COALESCE(last_ping,0) < ?)"""
    args = [NET, *LOW_YIELD, cutoff, cutoff]
    if city:
        q += " AND city=?"
        args.append(city)
    q += " ORDER BY COALESCE(last_ping,0) ASC LIMIT ?"
    args.append(batch)
    return [(r["store_id"], r["st"], r["es"]) for r in c.execute(q, args)]


def scan_store(code, stype, until_pct, max_pages):
    out, seen, offset, pages = [], set(), 0, 0
    while pages < max_pages:
        res = m.catalog(code, offset=offset, sort="discount", order="desc",
                        only_discount=True, store_type=stype)
        items = res["items"]
        pg = res["pagination"]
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
            (plu, barcode, name, category_id, category_name, img_url, first_seen_at, last_seen_at)
            VALUES (?,?,?,?,?,?,?,?)""",
                  (plu, "", name, "", cat, img or "", now, now))


def write_items(c, code, items, now, window):
    """Дедуп по ЦЕНЕ без временного окна: те же regular+price → UPDATE ts/stock, строку не плодим.
    window оставлен в сигнатуре для совместимости с вызовом."""
    ins, skip, susp, edible = 0, 0, 0, 0
    for x in items:
        if not x["plu"] or x["price"] is None:
            continue
        stock = x["stock"]
        bad = 1 if isinstance(stock, (int, float)) and stock > STOCK_SUSPECT else 0
        susp += bad
        f = food.classify(x["name"])
        if f == 1:
            edible += 1
        reg = x["old_price"]
        price = x["price"]
        last = c.execute("""SELECT id, regular, price FROM prices
            WHERE store_id=? AND plu=? AND source='api'
            ORDER BY ts DESC, id DESC LIMIT 1""", (code, x["plu"])).fetchone()
        same = False
        if last is not None and last["price"] is not None:
            price_eq = abs(last["price"] - price) < 0.01
            if last["regular"] is None and reg is None:
                reg_eq = True
            elif last["regular"] is not None and reg is not None:
                reg_eq = abs(last["regular"] - reg) < 0.01
            else:
                reg_eq = False
            same = price_eq and reg_eq
        upsert_product(c, x["plu"], x["name"], now, x.get("img_url", ""))
        if same:
            c.execute("""UPDATE prices SET ts=?, stock=?, stock_suspect=?, in_food=?
                         WHERE id=?""", (now, stock, bad, f, last["id"]))
            skip += 1
            continue
        c.execute("""INSERT INTO prices
            (store_id, plu, regular, price, discount_pct, stock, source, promo_type,
             ts, stock_suspect, in_food)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (code, x["plu"], reg, price, x["discount_pct"],
                   stock, "api", "card" if x["card_only"] else "promo", now, bad, f))
        ins += 1
    return ins, skip, susp, edible


def update_status(c, code, n_items, prev_es, now):
    if n_items == 0:
        es = prev_es + 1
        st = "broken" if es >= EMPTY_BROKEN else ("alarm" if es >= EMPTY_ALARM else "expected")
        c.execute("""UPDATE stores SET empty_streak=?, status=?, last_ping=?, last_seen_at=?,
                     last_error=? WHERE store_id=?""",
                  (es, st, now, now, f"пусто {es} раз", code))
        return st
    c.execute("""UPDATE stores SET empty_streak=0, status='active', last_ping=?,
                 last_seen_at=?, last_error='' WHERE store_id=?""", (now, now, code))
    return "active"


def retention(c, days):
    if days <= 0:
        return 0
    cutoff = int(time.time()) - days * 86400
    n = c.execute("""DELETE FROM prices WHERE ts<? AND store_id IN
                     (SELECT store_id FROM stores WHERE network=?)""", (cutoff, NET)).rowcount
    c.commit()
    return n


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--city", default="")
    p.add_argument("--batch", type=int, default=20)
    p.add_argument("--pages", type=int, default=12)
    p.add_argument("--until-pct", dest="until_pct", type=int, default=50)
    p.add_argument("--dedup-hours", dest="dedup_hours", type=float, default=6.0)
    p.add_argument("--low-yield-hours", dest="low_yield_hours", type=float, default=24.0)
    p.add_argument("--retention-days", dest="retention_days", type=int, default=0)
    p.add_argument("--backfill-cats", dest="backfill_cats", action="store_true")
    p.add_argument("--once", action="store_true")
    p.add_argument("--max-cycles", type=int, default=0)
    a = p.parse_args()
    window = int(a.dedup_hours * 3600)

    c = conn()
    migrate(c)
    if a.backfill_cats:
        log("=== РАЗМЕТКА КАТЕГОРИЙ МАГНИТА ===")
        backfill_cats(c)
        c.close()
        return

    total = c.execute("SELECT COUNT(*) FROM stores WHERE network=?", (NET,)).fetchone()[0]
    low = c.execute(f"""SELECT COUNT(*) FROM stores WHERE network=?
                        AND COALESCE(NULLIF(store_type,''),'MM')
                        IN ({",".join("?"*len(LOW_YIELD))})""",
                    (NET, *LOW_YIELD)).fetchone()[0]
    log(f"=== MAGNIT DAEMON v1.5 === магазинов: {total} (малоурожайных {low}) | город={a.city or 'все'}")
    log(f"батч={a.batch} порог={a.until_pct}% макс_страниц={a.pages} "
        f"дедуп={a.dedup_hours}ч пустые_форматы={a.low_yield_hours}ч "
        f"санити>{STOCK_SUSPECT} БД={db_size_mb()}МБ")

    cycles = 0
    g_ins = g_skip = g_susp = g_empty = g_pages = g_cap = g_food = 0
    while RUN:
        stores = pick(c, a.batch, a.city, a.low_yield_hours)
        if not stores:
            log("очередь пуста — жду")
            time.sleep(IDLE_SLEEP)
            continue
        cycles += 1
        c_ins = c_skip = c_susp = c_empty = c_pages = c_cap = c_food = 0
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
            ins, skip, susp, edible = write_items(c, code, items, now, window)
            st = update_status(c, code, len(items), es, now)
            c.commit()
            c_ins += ins
            c_skip += skip
            c_susp += susp
            c_pages += pages
            c_food += edible
            hit_cap = pages >= a.pages and items and all(
                (x["discount_pct"] or 0) >= a.until_pct for x in items)
            if hit_cap:
                c_cap += 1
            if not items:
                c_empty += 1
            deep = sum(1 for x in items if (x["discount_pct"] or 0) >= a.until_pct)
            log(f"{code} [{stype}] стр={pages}{'⚠️ЛИМИТ' if hit_cap else ''} "
                f"акц={len(items)} глуб={deep} еда={edible} +цен={ins} "
                f"дубл={skip} подозр={susp} → {st}")
            time.sleep(random.uniform(PAUSE_MIN, PAUSE_MAX))
        g_ins += c_ins
        g_skip += c_skip
        g_susp += c_susp
        g_empty += c_empty
        g_pages += c_pages
        g_cap += c_cap
        g_food += c_food
        done = c.execute("""SELECT COUNT(*) FROM stores WHERE network=?
                            AND COALESCE(last_ping,0)>0""", (NET,)).fetchone()[0]
        rows = c.execute("""SELECT COUNT(*) FROM prices p JOIN stores s ON s.store_id=p.store_id
                            WHERE s.network=?""", (NET,)).fetchone()[0]
        log(f"--- цикл {cycles}: +цен={c_ins} еда={c_food} дубл={c_skip} "
            f"страниц={c_pages} упоров={c_cap} подозр={c_susp} пустых={c_empty} "
            f"| пройдено {done}/{total} | строк={rows} | БД={db_size_mb()}МБ")
        # генерация уведомлений: не чаще раза в 30 мин (ритм ближе к канонным волнам)
        try:
            _r = c.execute("SELECT v FROM settings WHERE k='magnit_notify_ts'").fetchone()
            _lastn = int((_r["v"] if _r else "0") or 0)
            _now = int(time.time())
            if _now - _lastn >= 1800:
                from core import notify as _notify
                _n = _notify.build_notifications()
                c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES (?,?)",
                          ("magnit_notify_ts", str(_now)))
                c.commit()
                log(f"уведомлений поставлено: {_n}")
        except Exception as e:
            log(f"notify: {str(e)[:90]}")
        rm = retention(c, a.retention_days)
        if rm:
            log(f"ретенция: удалено {rm}")
        if a.once or (a.max_cycles and cycles >= a.max_cycles):
            break
        time.sleep(random.uniform(3, 6))

    log(f"ИТОГ: циклов={cycles} +цен={g_ins} еда={g_food} дублей={g_skip} "
        f"страниц={g_pages} упоров={g_cap} подозр={g_susp} пустых={g_empty} "
        f"БД={db_size_mb()}МБ")
    c.close()


if __name__ == "__main__":
    main()
