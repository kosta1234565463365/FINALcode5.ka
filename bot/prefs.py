# bot/prefs.py v1.0 — радиус и геопозиция пользователя в settings (без миграций схемы)
from core import db
from utils import geo

RADIUS_DEFAULT = 3
RADIUS_CHOICES = (1, 2, 3, 5, 10, 0)   # 0 = без ограничения
NET_ALL = ("pyaterochka", "magnit", "dixy")


def get_radius(uid):
    try:
        return int(db.sget(f"uradius:{uid}", str(RADIUS_DEFAULT)))
    except Exception:
        return RADIUS_DEFAULT


def set_radius(uid, km):
    db.sset(f"uradius:{uid}", int(km))


def radius_label(km):
    return "без ограничения" if not km else f"{km} км"


def get_geo(uid):
    raw = db.sget(f"ugeo:{uid}", "")
    if not raw:
        return None
    try:
        lon, lat = raw.split(",")
        return float(lon), float(lat)
    except Exception:
        return None


def set_geo(uid, lon, lat):
    db.sset(f"ugeo:{uid}", f"{lon},{lat}")


def has_geo(uid):
    return get_geo(uid) is not None


def _rows_by_ids(ids):
    if not ids:
        return []
    c = db.get_conn()
    rows = [dict(r) for r in c.execute(
        """SELECT store_id, address, city, district, lon, lat, status, network
           FROM stores WHERE store_id IN (%s)""" % ",".join("?" * len(ids)), ids)]
    c.close()
    return rows


def my_stores_in_radius(uid, networks=None, limit=200):
    """Магазины пользователя, ограниченные радиусом. Без гео — все его магазины."""
    rows = _rows_by_ids(db.get_user_stores(uid))
    if networks:
        rows = [r for r in rows if (r.get("network") or "pyaterochka") in networks]
    g, km = get_geo(uid), get_radius(uid)
    if g and km:
        for r in rows:
            r["km"] = geo.haversine(g[0], g[1], r["lon"], r["lat"])
        rows = [r for r in rows if r["km"] <= km]
        rows.sort(key=lambda r: r["km"])
    return rows[:limit]


def nearby_stores(lon, lat, km, networks=None, limit=30):
    """Все магазины сетей в радиусе от точки — для Скана и подбора магазинов."""
    c = db.get_conn()
    rows = [dict(r) for r in c.execute(
        """SELECT store_id, address, city, lon, lat, status, network
           FROM stores WHERE status IN ('active','expected')""")]
    c.close()
    out = []
    for r in rows:
        if networks and (r.get("network") or "pyaterochka") not in networks:
            continue
        d = geo.haversine(lon, lat, r["lon"], r["lat"])
        if not km or d <= km:
            r["km"] = d
            out.append(r)
    out.sort(key=lambda r: r["km"])
    return out[:limit]


def summary(uid):
    g = get_geo(uid)
    km = get_radius(uid)
    n = len(my_stores_in_radius(uid))
    return (f"📍 Радиус: <b>{radius_label(km)}</b>\n"
            f"🗺 Геопозиция: {'задана ✅' if g else 'не задана'}\n"
            f"🏪 Магазинов в радиусе: <b>{n}</b>")
