# utils/geo.py v1.0 CANON — ссылки Яндекс.Карт, коды, округа, гео-эндпоинт
import re, math
from urllib.parse import unquote

GEO_URL = "https://5d." + "5ka.ru/api/orders/v1/orders/stores/?lon={lon}&lat={lat}"  # строго lon первым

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

def district(lat: float, lon: float) -> str:
    return min(MOSCOW_DISTRICTS, key=lambda k: haversine(lon, lat, MOSCOW_DISTRICTS[k][1], MOSCOW_DISTRICTS[k][0]))

def maps_url(address: str, lon: float, lat: float) -> str:
    from urllib.parse import quote
    return f"https://yandex.ru/maps/?ll={lon}%2C{lat}&z=17&text={quote(address)}"

def parse_query(text: str):
    """→ ('code', code) | ('coords', (lon, lat)) | ('org', id) | ('address', text) | None"""
    t = unquote((text or "").strip())
    if not t: return None
    m = re.search(r"\[([A-Z0-9]{4})\]", t) or (re.fullmatch(r"[A-Z0-9]{4}", t) and re.match(r"([A-Z0-9]{4})", t))
    if m: return ("code", m.group(1))
    m = re.search(r"(?:ll|point|whatshere\[point\])=([-\d.]+)[,%C]([-\d.]+)", t)
    if m: return ("coords", (float(m.group(1)), float(m.group(2))))
    m = re.search(r"/org/[^/]+/(\d+)", t)
    if m: return ("org", m.group(1))
    if "yandex" in t and "maps" in t: return ("address", t)
    if len(t) <= 120: return ("address", t)
    return None
