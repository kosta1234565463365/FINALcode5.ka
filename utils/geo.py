# utils/geo.py v1.3 CANON — ссылки/коды/округа, геокод, координаты из HTML, гео-запрос по cookie (HTTP)
import re, math, json, urllib.request, urllib.parse
from urllib.parse import unquote

GEO_URL = "https://5d." + "5ka.ru/api/orders/v1/orders/stores/?lon={lon}&lat={lat}"
UA = {"User-Agent": "5ka-discount-bot/1.0 (personal project; contact owner)"}

MOSCOW_DISTRICTS = {
    "ЦАО": (55.752, 37.617), "САО": (55.838, 37.520), "СВАО": (55.856, 37.640),
    "ВАО": (55.790, 37.760), "ЮВАО": (55.700, 37.760), "ЮАО": (55.640, 37.660),
    "ЮЗАО": (55.620, 37.520), "ЗАО": (55.720, 37.440), "СЗАО": (55.820, 37.420),
    "ЗелАО": (55.980, 37.180),
}

def haversine(lon1, lat1, lon2, lat2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))

def district(lat, lon):
    return min(MOSCOW_DISTRICTS, key=lambda k: haversine(lon, lat, MOSCOW_DISTRICTS[k][1], MOSCOW_DISTRICTS[k][0]))

def maps_url(address, lon, lat):
    from urllib.parse import quote
    return f"https://yandex.ru/maps/?ll={lon}%2C{lat}&z=17&text={quote(address)}"

def parse_coords(html):
    if not html:
        return None
    for pat in (
        r'"coordinates"\s*:\s*\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]',
        r'"lon"\s*:\s*([-\d.]+)\s*,\s*"lat"\s*:\s*([-\d.]+)',
        r'"longitude"\s*:\s*([-\d.]+)\s*,\s*"latitude"\s*:\s*([-\d.]+)',
        r'"latitude"\s*:\s*([-\d.]+)\s*,\s*"longitude"\s*:\s*([-\d.]+)',
        r'll=([-\d.]+)(?:%2C|,)([-\d.]+)',
    ):
        m = re.search(pat, html)
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            if pat.startswith(r'"latitude"'):
                return b, a
            return a, b
    return None

def fetch_html(url):
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read().decode("utf-8", "ignore")
    except Exception:
        return None

def geocode(address):
    if not address:
        return None
    q = urllib.parse.urlencode({"q": address, "format": "jsonv2", "limit": 1})
    try:
        req = urllib.request.Request("https://nominatim.openstreetmap.org/search?" + q, headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
        if data:
            return float(data[0]["lon"]), float(data[0]["lat"])
    except Exception:
        return None
    return None

def as_store_list(data):
    if isinstance(data, dict):
        if data.get("sap_code") or data.get("shop_address") or data.get("id"):
            return [data]
        data = (data.get("stores") or data.get("items") or data.get("data") or data.get("results") or [])
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []

def geo_http(lon, lat, spuid):
    """Гео-запрос обычным HTTP с сохранённым cookie _SPUID. Без браузера."""
    if not spuid:
        return []
    urls = [GEO_URL.format(lon=lon, lat=lat),
            "https://5d.5ka.ru/api/orders/v1/orders/stores/?longitude=%s&latitude=%s" % (lon, lat)]
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={**UA, "Cookie": "_SPUID=%s" % spuid, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            st = as_store_list(data)
            if st:
                return st
        except Exception:
            continue
    return []

def parse_query(text):
    t = unquote((text or "").strip())
    if not t:
        return None
    m = re.search(r"\[([A-Z0-9]{4})\]", t) or (re.fullmatch(r"[A-Z0-9]{4}", t) and re.match(r"([A-Z0-9]{4})", t))
    if m:
        return ("code", m.group(1))
    m = re.search(r"(?:ll|point|whatshere\[point\])=([-\d.]+)[,%C]([-\d.]+)", t)
    if m:
        return ("coords", (float(m.group(1)), float(m.group(2))))
    m = re.search(r"/org/[^/]+/(\d+)", t)
    if m:
        return ("org", m.group(1))
    if "yandex" in t and "maps" in t:
        return ("address", t)
    if len(t) <= 120:
        return ("address", t)
    return None
