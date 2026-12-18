# scripts/import_magnit_ru.py — импорт магазинов Магнита по всей России.
# Адаптивная сетка (quadtree): большой bbox делится на 4, пока в нём >600 магазинов
# (лимит пагинации API); пустые регионы пропускаются одним запросом. Очередь bbox
# хранится в таблице import_queue — запуск можно прерывать и продолжать.
# Город парсится из адреса API (не из CLI-аргумента, как старый cmd_import).
import argparse
import os
import re
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import magnit_api as m

DB = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"
# API не принимает слишком большие bbox (вся Россия одним запросом → 0),
# поэтому стартуем сеткой 4°×6.4°; плотные ячейки делятся quadtree до ≤600 магазинов.
LAT_MIN, LAT_MAX = 41.2, 69.5
LON_MIN, LON_MAX = 19.5, 180.0
SEED_LAT_STEP, SEED_LON_STEP = 4.0, 6.4
MIN_LAT_STEP = 0.02
MAX_PER_BOX = 600
SORT = {"sortBy": "SORT_BY_CITY", "sortType": "SORT_TYPE_ASC"}


def conn():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=60000")
    return c


def init_queue(c):
    c.execute("""CREATE TABLE IF NOT EXISTS import_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lat_min REAL, lat_max REAL, lon_min REAL, lon_max REAL,
        done INTEGER DEFAULT 0)""")
    if not c.execute("SELECT COUNT(*) n FROM import_queue").fetchone()["n"]:
        la = LAT_MIN
        while la < LAT_MAX:
            lo = LON_MIN
            while lo < LON_MAX:
                c.execute("INSERT INTO import_queue (lat_min,lat_max,lon_min,lon_max) VALUES (?,?,?,?)",
                          (la, min(la + SEED_LAT_STEP, LAT_MAX), lo, min(lo + SEED_LON_STEP, LON_MAX)))
                lo += SEED_LON_STEP
            la += SEED_LAT_STEP
    c.commit()


CITY_STOP = {"ул", "улица", "пр-кт", "проспект", "пер", "переулок", "мкр", "микрорайон",
             "ш", "шоссе", "б-р", "бульвар", "пл", "площадь", "наб", "набережная",
             "туп", "тупик", "проезд", "пр-д", "линия", "км", "зд", "д", "стр", "к",
             "корпус", "помещ", "помещение", "литера", "офис", "оф", "кв", "квартира",
             "тер", "территория", "сад", "снт", "промзона", "им", "г", "с", "село",
             "деревня", "пос", "пгт", "аул", "хутор", "станица", "ст-ца", "рп", "кп"}


def _clean_city(s):
    words = []
    for w in s.split():
        wl = w.lower().strip(".,")
        if wl in CITY_STOP or re.match(r"^\d", wl):
            break
        words.append(w.strip(".,"))
    return " ".join(words)


def city_of(addr):
    a = (addr or "").strip()
    mm = re.search(r"\bг\.?\s+([^,]+)", a)  # "г Казань", "г Нижний Новгород", "г Южно-Сухокумск"
    if mm:
        c = _clean_city(mm.group(1))
        if c:
            return c
    mm = re.search(r"([А-ЯЁ][А-ЯЁа-яё\-]+(?:\s+[А-ЯЁ][А-ЯЁа-яё\-]+)?)\s+г\b", a)  # "Москва г"
    if mm:
        return mm.group(1)
    mm = re.search(r"\b(?:пгт|село|с|п|пос|д|рп|аул|хутор|станица|ст-ца)\.?\s+([А-ЯЁ][А-ЯЁа-яё\-]+)", a)
    if mm:
        return mm.group(1)
    # город без префикса после региона: "Респ Дагестан, Буйнакск, ..." / "X обл, Домодедово, ..."
    for p in [p.strip() for p in a.split(",")][1:]:
        if not p or re.match(r"^(респ|республика)|\b(обл|край|АО|округ)\b", p, re.I):
            continue
        c = _clean_city(p)
        if c and c[0].isupper():
            return c
    return ""


def save_store(c, code, raw, now):
    s = m.normalize_store(code, raw)
    if not s["lat"] or not s["lon"]:
        return "nocoords"
    ex = c.execute("SELECT status FROM stores WHERE store_id=?", (code,)).fetchone()
    city = city_of(s["address"])
    if ex:
        if ex["status"] == "deleted":
            c.execute("""UPDATE stores SET status='expected', address=?, lat=?, lon=?, store_type=?,
                city=CASE WHEN ?!='' THEN ? ELSE city END, last_seen_at=? WHERE store_id=?""",
                      (s["address"], s["lat"], s["lon"], s["store_type"], city, city, now, code))
            return "reactivated"
        return "skip"
    c.execute("""INSERT INTO stores
        (store_id, sap_code, network, city, district, address, lon, lat,
         status, created_at, last_seen_at, store_type)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
              (code, code, NET, city, "", s["address"], s["lon"], s["lat"],
               "expected", now, now, s["store_type"]))
    return "new"


def fetch_box(lat_min, lat_max, lon_min, lon_max, offset=0):
    return m.stores_in_box(lat_max, lon_min, lat_min, lon_max,
                           pagination={"offset": offset, "size": 50}, sorting=SORT)


def process_box(c, box, now, stats):
    lat_min, lat_max, lon_min, lon_max = box
    rows, total = fetch_box(lat_min, lat_max, lon_min, lon_max)
    if not total:
        return "empty"
    if total > MAX_PER_BOX and (lat_max - lat_min) > MIN_LAT_STEP:
        mid_la = (lat_min + lat_max) / 2
        mid_lo = (lon_min + lon_max) / 2
        children = [(lat_min, mid_la, lon_min, mid_lo), (lat_min, mid_la, mid_lo, lon_max),
                    (mid_la, lat_max, lon_min, mid_lo), (mid_la, lat_max, mid_lo, lon_max)]
        for ch in sorted(children, key=lambda b: (b[2], b[0])):  # запад→восток: сначала европейская часть
            c.execute("INSERT INTO import_queue (lat_min,lat_max,lon_min,lon_max) VALUES (?,?,?,?)", ch)
        return f"split(total={total})"
    allrows = list(rows)
    off = 50
    while off < min(total, MAX_PER_BOX):
        rows2, _ = fetch_box(lat_min, lat_max, lon_min, lon_max, offset=off)
        allrows.extend(rows2)
        off += 50
        time.sleep(1.1)
    for r in allrows:
        ex = r.get("externalId") or {}
        if ex.get("owner") == m.OWNER and ex.get("storeCode"):
            stats[save_store(c, str(ex["storeCode"]), r, now)] += 1
    if total > MAX_PER_BOX:
        print(f"⚠️ bbox {box} total={total} > {MAX_PER_BOX} на минимальном шаге — взяты первые {MAX_PER_BOX}", flush=True)
    return f"imported(total={total})"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit-boxes", type=int, default=0, help="остановиться после N bbox (тест)")
    ap.add_argument("--probe", action="store_true", help="только запросить корневой bbox и выйти")
    a = ap.parse_args()

    c = conn()
    if a.probe:
        rows, total = fetch_box(55.5, 56.0, 37.2, 38.0)
        mg = sum(1 for r in rows if (r.get("externalId") or {}).get("owner") == m.OWNER)
        print(f"Москва центр: total={total}, получено {len(rows)}, Магнит в первых 50: {mg}", flush=True)
        return
    init_queue(c)
    now = int(time.time())
    stats = {"new": 0, "skip": 0, "reactivated": 0, "nocoords": 0}
    done = 0
    t0 = time.time()
    while True:
        row = c.execute("SELECT * FROM import_queue WHERE done=0 ORDER BY id LIMIT 1").fetchone()
        if not row:
            break
        box = (row["lat_min"], row["lat_max"], row["lon_min"], row["lon_max"])
        try:
            res = process_box(c, box, now, stats)
        except Exception as e:
            print(f"ERR bbox {box}: {str(e)[:120]}", flush=True)
            res = "error"
        c.execute("UPDATE import_queue SET done=1 WHERE id=?", (row["id"],))
        c.commit()
        done += 1
        left = c.execute("SELECT COUNT(*) n FROM import_queue WHERE done=0").fetchone()["n"]
        if done % 20 == 0 or res.startswith("imported"):
            el = time.time() - t0
            eta = el / done * left / 3600 if left else 0
            print(f"[{done}] {res} | очередь: {left} | новых: {stats['new']} | реактив: {stats['reactivated']} | "
                  f"пропущ: {stats['skip']} | ETA {eta:.1f} ч", flush=True)
        m._pause()
        if a.limit_boxes and done >= a.limit_boxes:
            print(f"лимит {a.limit_boxes} bbox достигнут", flush=True)
            break
    total_stores = c.execute("SELECT COUNT(*) n FROM stores WHERE network=?", (NET,)).fetchone()["n"]
    cities = c.execute("SELECT COUNT(DISTINCT city) n FROM stores WHERE network=? AND city!=''", (NET,)).fetchone()["n"]
    print(f"ИТОГ: bbox обработано {done} | новых {stats['new']} | реактивировано {stats['reactivated']} | "
          f"пропущено {stats['skip']} | без координат {stats['nocoords']} | "
          f"в базе Магнита: {total_stores} магазинов, {cities} городов", flush=True)
    c.close()


if __name__ == "__main__":
    main()