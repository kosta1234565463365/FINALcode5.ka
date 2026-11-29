# utils/geo.py v1.2 CANON — ссылки Яндекс.Карт, коды, округа, гео-эндпоинт, извлечение URL и координат
import re, math
from urllib.parse import unquote

GEO_URL = "https://5d." + "5ka.ru/api/orders/v1/orders/stores/?lon={lon}&lat={lat}"

MOSCOW_DISTRICTS = {
    "ЦАО": (55.752, 37.617), "САО": (55.838, 37.520), "СВАО": (55.856, 37.640),
    "ВАО": (55.790, 37.760), "ЮВАО": (55.700, 37.760), "ЮАО": (55.640, 37.660),
    "ЮЗАО": (55.620, 37.520), "ЗАО": (55.720, 37.440), "СЗАО": (55.820, 37.420),
    "ЗелАО": (55.980, 37.180),
}

def haversine(lon1, lat1, lon2, lat2):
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

def extract_url(text):
    """Вытаскивает ПЕРВЫЙ http-URL из любого текста (превью, пересланное сообщение, подпись)."""
    if not text: return None
    m = re.search(r'https?://[^\s<>"\)\]]+', text)
    return m.group(0).rstrip('.,;') if m else None

def parse_ll(url):
    if not url: return None
    m = re.search(r'll=([-\d.]+)(?:%2C|,)([-\d.]+)', url)
    if m: return float(m.group(1)), float(m.group(2))
    m = re.search(r'(?:point|whatshere\[point\])=([-\d.]+)(?:%2C|,)([-\d.]+)', url)
    if m: return float(m.group(1)), float(m.group(2))
    return None

def parse_coords(html):
    if not html: return None
    pats = [
        r'"coordinates"\s*:\s*\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]',
        r'coordinates\\?"\s*:\s*\\?\[\s*([-\d.]+)\s*,\s*([-\d.]+)',
        r'"lon"\s*:\s*([-\d.]+)\s*,\s*"lat"\s*:\s*([-\d.]+)',
        r'"latitude"\s*:\s*([-\d.]+)\s*,\s*"longitude"\s*:\s*([-\d.]+)',
        r'"point"\s*:\s*\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]',
    ]
    for p in pats:
        m = re.search(p, html)
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            # порядок lon,lat или lat,lon — нормализуем по диапазонам Москвы
            if 30 < a < 45 and 50 < b < 62: return a, b
            if 30 < b < 45 and 50 < a < 62: return b, a
            return a, b
    return parse_ll(html)

def parse_query(text):
    t = unquote((text or "").strip())
    if not t: return None
    m = re.search(r"\[([A-Z0-9]{4})\]", t) or (re.fullmatch(r"[A-Z0-9]{4}", t) and re.match(r"([A-Z0-9]{4})", t))
    if m: return ("code", m.group(1))
    c = parse_ll(t)
    if c: return ("coords", c)
    m = re.search(r"/org/[^/]+/(\d+)", t)
    if m: return ("org", m.group(1))
    if "yandex" in t and "maps" in t: return ("address", t)
    if len(t) <= 120: return ("address", t)
    return None
