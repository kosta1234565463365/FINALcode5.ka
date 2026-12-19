# scripts/x5_audit.py — перепроверка Пятёрочек:
# 1) живые OSM (Overpass): закрытые/переименованные/удалённые объекты скрыть, новые добавить,
#    уехавшие ноды — поправить координаты;
# 2) реальные магазины с кодами X5: хронический alarm (≥10 дней без ответа API) — скрыть.
# Лог: /opt/5ka_bot/x5_audit.log. Темп Nominatim ≤1 запрос/с.
import json
import sqlite3
import sys
import time
import urllib.parse
import urllib.request

DB = "/opt/5ka_bot/5ka_data.db"
UA = {"User-Agent": "skidki-ryadom-bot/1.0 (x5 audit)"}
NOW = int(time.time())


def log(*a):
    print(*a, flush=True)


def hav(lon1, lat1, lon2, lat2):
    from math import radians, sin, cos, asin, sqrt
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl = radians(lat2 - lat1), radians(lon2 - lon1)
    h = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(h))


def overpass(q, timeout=200):
    data = urllib.parse.urlencode({"data": q}).encode()
    for attempt in range(4):
        try:
            req = urllib.request.Request("https://overpass-api.de/api/interpreter", data=data, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:
            log("overpass fail", attempt + 1, type(e).__name__, e)
            time.sleep(30 * (attempt + 1))
    raise SystemExit("ERROR: overpass недоступен после 4 попыток")


def reverse(lat, lon):
    u = "https://nominatim.openstreetmap.org/reverse?" + urllib.parse.urlencode(
        {"lat": lat, "lon": lon, "format": "json", "zoom": 16})
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20) as r:
        return json.load(r)


def is_py(tags):
    n = (tags.get("name") or "") + " " + (tags.get("brand") or "")
    return ("Пятёрочка" in n or "Пятерочка" in n)


def dead_tags(tags):
    if tags.get("disused:shop") or tags.get("abandoned:shop") or tags.get("shop") in ("no", "vacant"):
        return True
    return False


c = sqlite3.connect(DB, timeout=60)
c.row_factory = sqlite3.Row

live = [dict(r) for r in c.execute("""SELECT store_id,lat,lon,address,city,status FROM stores
    WHERE network='pyaterochka' AND store_id LIKE 'OSM%' AND status IN ('active','expected','alarm')""")]
log("БД живых OSM-точек:", len(live))
lats = [s["lat"] for s in live]
lons = [s["lon"] for s in live]
bbox = (min(lats) - 0.05, min(lons) - 0.05, max(lats) + 0.05, max(lons) + 0.05)

d = overpass(f'[out:json][timeout:180];nwr["name"~"Пятёрочка|Пятерочка"]'
             f'({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]});out center;')
els = []
for e in d.get("elements", []):
    lat = e.get("lat") or (e.get("center") or {}).get("lat")
    lon = e.get("lon") or (e.get("center") or {}).get("lon")
    if lat is None or lon is None:
        continue
    els.append({"id": e["id"], "type": e["type"], "lat": lat, "lon": lon, "tags": e.get("tags") or {}})
log("Overpass живых объектов:", len(els))
if len(els) < len(live) * 0.5:
    log("ERROR: Overpass вернул подозрительно мало — OSM-часть пропущена")
    els = []


def cell(lat, lon):
    return (round(lat, 2), round(lon, 2))


idx = {}
for e in els:
    idx.setdefault(cell(e["lat"], e["lon"]), []).append(e)


def near(lat, lon, km=0.06):
    la, lo = cell(lat, lon)
    out = []
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            out.extend(idx.get((round(la + i * 0.01, 2), round(lo + j * 0.01, 2)), []))
    return [e for e in out if hav(lon, lat, e["lon"], e["lat"]) <= km]


db_idx = {}
for s in live:
    db_idx.setdefault(cell(s["lat"], s["lon"]), []).append(s)


def near_db(lat, lon, km=0.06):
    la, lo = cell(lat, lon)
    out = []
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            out.extend(db_idx.get((round(la + i * 0.01, 2), round(lo + j * 0.01, 2)), []))
    return [s for s in out if hav(lon, lat, s["lon"], s["lat"]) <= km]


live_by_id = {}
for e in els:
    pref = {"node": "OSM", "way": "OSMW", "relation": "OSMR"}[e["type"]]
    live_by_id[pref + str(e["id"])] = e

gone, moved = [], []
for s in live:
    if near(s["lat"], s["lon"]):
        continue
    e = live_by_id.get(s["store_id"])
    if e and is_py(e["tags"]) and not dead_tags(e["tags"]):
        moved.append((s, e))
    else:
        gone.append(s)
log("кандидатов «нет в живых OSM»:", len(gone), "| уехавших нод:", len(moved))

hidden = 0
if els and len(gone) <= len(live) * 0.4:
    ids = [s["store_id"][3:] for s in gone if s["store_id"][3:].isdigit()]
    tags_by_id = {}
    for i in range(0, len(ids), 250):
        chunk = ids[i:i + 250]
        td = overpass(f'[out:json][timeout:120];node(id:{",".join(chunk)});out tags;', timeout=140)
        for e in td.get("elements", []):
            tags_by_id[str(e["id"])] = e.get("tags") or {}
        time.sleep(2)
    for s in gone:
        nid = s["store_id"][3:]
        tags = tags_by_id.get(nid)
        if tags is None:
            why = "объект удалён из OSM"
        elif is_py(tags) and not dead_tags(tags):
            continue
        elif dead_tags(tags):
            why = "OSM: disused/abandoned/shop=no"
        else:
            why = "OSM: переименован в «" + (tags.get("name") or "?") + "»"
        c.execute("UPDATE stores SET prev_status=status, status='deleted' WHERE store_id=?", (s["store_id"],))
        hidden += 1
        log("HIDE", s["store_id"], "|", why, "|", s["address"][:50])
    c.commit()
elif els:
    log("ERROR: кандидатов слишком много (>40%) — скрытие пропущено")

for s, e in moved:
    c.execute("UPDATE stores SET lat=?, lon=? WHERE store_id=?", (e["lat"], e["lon"], s["store_id"]))
    log("MOVE", s["store_id"], "->", e["lat"], e["lon"])
c.commit()

added = 0
if els:
    known = {r["store_id"] for r in c.execute("SELECT store_id FROM stores WHERE network='pyaterochka'")}
    stype = c.execute("SELECT store_type FROM stores WHERE store_id LIKE 'OSM%' LIMIT 1").fetchone()[0]
    for e in els:
        pref = {"node": "OSM", "way": "OSMW", "relation": "OSMR"}[e["type"]]
        sid = pref + str(e["id"])
        if sid in known or dead_tags(e["tags"]) or not is_py(e["tags"]):
            continue
        if near_db(e["lat"], e["lon"]):
            continue
        if added >= 500:
            log("WARN: новых >500 — остаток пропущен")
            break
        try:
            r = reverse(e["lat"], e["lon"])
        except Exception as ex:
            log("reverse fail", sid, ex)
            time.sleep(1.2)
            continue
        a = r.get("address") or {}
        if a.get("state") not in ("Москва", "Московская область"):
            log("SKIP-ZONE", sid, "|", a.get("state"), "|", a.get("city") or a.get("town") or "")
            time.sleep(1.2)
            continue
        city = a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or "Москва"
        road = a.get("road") or ""
        house = a.get("house_number") or ""
        address = ", ".join(x for x in (city, road, house) if x) or (r.get("display_name") or "")[:80]
        c.execute("""INSERT INTO stores (store_id,sap_code,network,city,district,address,lon,lat,
            status,created_at,last_seen_at,store_type) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (sid, None, "pyaterochka", city, "", address, e["lon"], e["lat"],
                   "expected", NOW, NOW, stype))
        known.add(sid)
        added += 1
        log("NEW", sid, "|", address[:60])
        time.sleep(1.2)
    c.commit()
log("OSM итог: скрыто", hidden, "| координат поправлено", len(moved), "| добавлено", added)

chronic = 0
rows = [dict(r) for r in c.execute("""SELECT store_id,address,lat,lon,last_ping FROM stores
    WHERE network='pyaterochka' AND store_id NOT LIKE 'OSM%' AND status='alarm'""")]
for s in rows:
    h = c.execute("""SELECT MIN(ts) t FROM store_status_history
        WHERE store_id=? AND to_status='alarm' AND ts>=?""", (s["store_id"], NOW - 45 * 86400)).fetchone()["t"]
    if not h or NOW - h < 10 * 86400 or (s["last_ping"] or 0) > NOW - 7 * 86400:
        continue
    why = "хронический alarm X5 API ≥10 дней"
    try:
        r = reverse(s["lat"], s["lon"])
        nm = r.get("name") or ""
        if nm and "Пятёрочка" not in nm and "Пятерочка" not in nm:
            why += "; на месте «" + nm + "»"
        time.sleep(1.2)
    except Exception:
        pass
    c.execute("UPDATE stores SET prev_status=status, status='deleted' WHERE store_id=?", (s["store_id"],))
    chronic += 1
    log("HIDE-X5", s["store_id"], "|", why, "|", s["address"][:50])
c.commit()
log("ИТОГ: OSM скрыто", hidden, "| поправлено", len(moved), "| добавлено", added, "| x5 скрыто", chronic)
c.close()