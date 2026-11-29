# scripts/resolve_store.py v1.0 — резолв org-ссылки Яндекс.Карт → магазин Пятёрочки (Camoufox)
import sys, json, re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db
from utils import geo
from collector.browser import BrowserManager
from collector.fetcher import Fetcher

def main():
    url, key = sys.argv[1], sys.argv[2]
    bm = BrowserManager(); f = Fetcher(bm)
    out = {"ok": False}
    try:
        bm.ensure_ready()
        page = bm.page
        page.goto(url, timeout=45000, wait_until="domcontentloaded")
        html = page.content()
        coords = geo.parse_coords(html)
        if coords:
            lon, lat = coords
            r = f._api(geo.GEO_URL.format(lon=lon, lat=lat))
            if r and r.get("s") == 200:
                data = json.loads(r.get("t") or "[]")
                if isinstance(data, dict): data = data.get("stores") or data.get("items") or []
                if data:
                    s = data[0]
                    sid = str(s.get("id") or s.get("store_id") or s.get("sap_code") or "")
                    addr = str(s.get("address") or s.get("name") or "")
                    slon = float(s.get("lon") or s.get("longitude") or lon)
                    slat = float(s.get("lat") or s.get("latitude") or lat)
                    city = str(s.get("city") or "Москва")
                    if sid:
                        db.upsert_store(sid, str(s.get("sap_code") or sid), city, addr, slon, slat)
                        db.set_store_status(sid, "expected", "system", None, "добавлен по ссылке Яндекс.Карт")
                        out = {"ok": True, "store_id": sid, "address": addr, "city": city}
    except Exception as e:
        out = {"ok": False, "error": str(e)[:120]}
    finally:
        try: bm.stop()
        except Exception: pass
    db.sset(f"resolve:{key}", json.dumps(out, ensure_ascii=False))
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
