# scripts/import_osm.py v2.0 — расширенный bbox + больше вариантов тегов
import sys
import json
import urllib.request
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from utils import geo

OVERPASS = "https://overpass-api.de/api/interpreter"

# Москва + Московская область; за этими границами точки получали неверный город
# и висели в Тверской/Ярославской/Ивановской областях (538 шт. скрыты 2026-12-18)
BBOX = (54.80, 35.60, 56.95, 40.30)

# Границы города Москва для определения city
MOW_BBOX = (55.14, 36.80, 56.02, 37.96)

# Больше вариантов тегов (включая разные написания)
QUERY = f"""
[out:json][timeout:300];
(
  nwr["name"="Пятёрочка"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
  nwr["name"="Пятерочка"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
  nwr["name"="Pyaterochka"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
  nwr["brand"="Пятёрочка"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
  nwr["brand"="Пятерочка"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
  nwr["brand"="Pyaterochka"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
  nwr["brand:en"="Pyaterochka"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
);
out center tags;
"""


def _fetch():
    print("Запрос к Overpass (расширенный bbox)...", flush=True)
    req = urllib.request.Request(
        OVERPASS,
        data=urllib.parse.urlencode({"data": QUERY}).encode(),
        headers={"User-Agent": "5ka-discount-bot/1.0 (personal project; contact owner)"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def _coords(el):
    if "lat" in el and "lon" in el:
        return el["lon"], el["lat"]
    c = el.get("center") or {}
    return c.get("lon"), c.get("lat")


def _address(tags, lon, lat):
    street = tags.get("addr:street", "").strip()
    house = tags.get("addr:housenumber", "").strip()
    if street and house:
        return f"{street}, {house}"
    if street:
        return street
    return f"Пятёрочка (точка карты {lat:.4f},{lon:.4f})"


def _city(tags, lon, lat):
    c = tags.get("addr:city", "").strip()
    if c:
        return c
    if MOW_BBOX[0] <= lat <= MOW_BBOX[2] and MOW_BBOX[1] <= lon <= MOW_BBOX[3]:
        return "Москва"
    return "Московская область"


def main():
    db.init_schema()
    print("=== ИМПОРТ OSM v2.0: расширенный bbox ===", flush=True)
    try:
        data = _fetch()
    except Exception as e:
        print("❌ Overpass недоступен:", str(e)[:120], flush=True)
        return
    els = data.get("elements", [])
    print(f"✅ Точек получено: {len(els)}", flush=True)

    c = db.get_conn()
    real = [dict(r) for r in c.execute("SELECT lon,lat FROM stores WHERE store_id NOT LIKE 'OSM%'").fetchall()]
    have = {r["store_id"] for r in c.execute("SELECT store_id FROM stores WHERE store_id LIKE 'OSM%'").fetchall()}
    c.close()

    added = skipped_near = 0
    for i, el in enumerate(els, 1):
        lon, lat = _coords(el)
        if not lon or not lat:
            continue
        sid = "OSM" + str(el.get("id", ""))
        if sid in have:
            continue
        if any(geo.haversine(lon, lat, r["lon"], r["lat"]) < 0.12 for r in real):
            skipped_near += 1
            continue
        tags = el.get("tags", {}) or {}
        db.upsert_store(sid, sid, _city(tags, lon, lat), _address(tags, lon, lat), lon, lat)
        c = db.get_conn()
        c.execute("UPDATE stores SET last_ping=?, created_at=? WHERE store_id=?", (db.now_ts(), db.now_ts(), sid))
        c.commit()
        c.close()
        have.add(sid)
        added += 1
        if added % 200 == 0:
            print(f"✅ записано: {added} (точка {i}/{len(els)})", flush=True)

    db.sset("osm_import_ts", str(db.now_ts()))
    c = db.get_conn()
    st = {r["status"]: r["c"] for r in c.execute("SELECT status, COUNT(*) c FROM stores GROUP BY status").fetchall()}
    cities = {r["city"]: r["c"] for r in c.execute("SELECT city, COUNT(*) c FROM stores GROUP BY city ORDER BY c DESC LIMIT 15").fetchall()}
    total = c.execute("SELECT COUNT(*) c FROM stores").fetchone()["c"]
    c.close()
    print(f"✅ ГОТОВО: добавлено {added} | пропущено дублей рядом (<120 м): {skipped_near}", flush=True)
    print(f"📊 Магазинов в базе: {total} | по статусам: {st}", flush=True)
    print(f"📊 Топ-15 городов: {cities}", flush=True)


if __name__ == "__main__":
    main()
