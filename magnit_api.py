# magnit_api.py v1.0 — клиент API Магнита (без браузера, без авторизации)
from __future__ import annotations

import gzip
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://middle-api.magnit.ru"
SITE = "https://magnit.ru"
OWNER = "OWNER_MAGNIT"
CATALOG_TYPE = "1"
STORE_TYPE = "1"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

MIN_PAUSE = 1.2
MAX_PAUSE = 2.0


def _headers() -> dict:
    return {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "gzip",
        "Accept-Language": "ru-RU,ru;q=0.9",
        "Content-Type": "application/json",
        "Origin": SITE,
        "Referer": SITE + "/",
    }


def _request(method: str, path: str, body=None, query=None,
             timeout: int = 25, retries: int = 3):
    url = BASE + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=_headers(), method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                text = raw.decode("utf-8", "ignore")
                try:
                    return r.status, json.loads(text)
                except Exception:
                    return r.status, text
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                if (e.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
            except Exception:
                pass
            txt = raw.decode("utf-8", "ignore")
            try:
                payload = json.loads(txt)
            except Exception:
                payload = txt
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2.0 * (attempt + 1) + random.random())
                last = (e.code, payload)
                continue
            return e.code, payload
        except Exception as e:
            last = (0, str(e)[:200])
            if attempt < retries - 1:
                time.sleep(2.0 * (attempt + 1))
                continue
            return last
    return last or (0, "unknown")


def _pause():
    time.sleep(random.uniform(MIN_PAUSE, MAX_PAUSE))


def stores_by_geo(lat: float, lon: float) -> list[dict]:
    """Точки Магнита рядом. x=широта, y=долгота (порядок проверен)."""
    st, js = _request("GET", "/shops/v1/shop_by_point", query={"x": lat, "y": lon})
    if st != 200 or not isinstance(js, dict):
        return []
    out = []
    for s in js.get("shops") or []:
        code = str(s.get("xml_id") or "").strip()
        if not code:
            continue
        c = s.get("coordinates") or {}
        out.append({
            "chain": "magnit",
            "store_code": code,
            "name": s.get("name") or "",
            "address": s.get("formatted_address") or "",
            "lat": c.get("x"),
            "lon": c.get("y"),
            "is_active": bool(s.get("active")),
            "store_type": s.get("store_type"),
            "delivery": bool(s.get("delivery")),
        })
    return out


def store_card(code: str) -> dict | None:
    """Карточка магазина: адрес, координаты, тип, часы, активность."""
    st, js = _request("POST", "/v1/stores-facade/store",
                      body={"externalId": {"owner": OWNER, "storeCode": str(code)}})
    if st != 200 or not isinstance(js, dict):
        return None
    c = js.get("coordinates") or {}
    ext = js.get("externalId") or {}
    return {
        "chain": "magnit",
        "store_code": str(ext.get("storeCode") or code),
        "address": js.get("address") or "",
        "city_fias": js.get("cityFiasId"),
        "lat": c.get("latitude"),
        "lon": c.get("longitude"),
        "store_type": js.get("storeTypeV2") or js.get("storeType"),
        "is_active": bool(js.get("isActive")),
        "status": js.get("status"),
        "modes": js.get("deliveryTypeList") or [],
        "timetable": js.get("timetableList") or [],
    }


def _norm_item(it: dict, fallback_code: str = "") -> dict:
    promo = it.get("promotion") or {}
    price = it.get("price")
    old = promo.get("oldPrice")
    badges = [b.get("text") for b in (it.get("badges") or [])
              if isinstance(b, dict) and b.get("text")]
    w = it.get("weighted") or {}
    plu = str(it.get("productId") or it.get("id") or "")
    seo = it.get("seoCode") or ""
    return {
        "chain": "magnit",
        "store_code": str(it.get("storeCode") or fallback_code),
        "plu": plu,
        "name": it.get("name") or "",
        "price": round(price / 100, 2) if isinstance(price, (int, float)) else None,
        "old_price": round(old / 100, 2) if isinstance(old, (int, float)) else None,
        "discount_pct": promo.get("discountPercent"),
        "is_promo": bool(promo.get("isPromotion")),
        "promo_end": promo.get("endDate"),
        "stock": it.get("quantity"),
        "low_stock": it.get("isLowStock"),
        "is_weighted": bool(w.get("isWeighted")),
        "unit_label": w.get("unitLabel"),
        "shelf_label": w.get("shelfLabel"),
        "badges": badges,
        "card_only": any("карте" in (b or "").lower() for b in badges),
        "url": f"{SITE}/product/{plu}-{seo}" if seo else f"{SITE}/product/{plu}",
        "service": it.get("service"),
    }


def offers(term: str, codes: list[str], catalog_type: str = CATALOG_TYPE) -> list[dict]:
    """Поиск товара сразу по нескольким магазинам. Цена в рублях, остаток в штуках."""
    if not codes:
        return []
    body = {
        "catalogType": str(catalog_type),
        "stores": [{"storeCode": str(c), "storeType": STORE_TYPE} for c in codes],
        "term": term,
    }
    st, js = _request("POST", "/v1/goods/multisearch", body=body)
    if st != 200 or not isinstance(js, dict):
        return []
    out = []
    for blk in js.get("stores") or []:
        if not isinstance(blk, dict):
            continue
        for it in blk.get("items") or []:
            if isinstance(it, dict):
                out.append(_norm_item(it))
    return out


def product(plu: str, code: str, catalog_type: str = CATALOG_TYPE) -> dict | None:
    """Товар по PLU в конкретном магазине."""
    path = f"/v2/goods/{plu}/stores/{code}"
    st, js = _request("GET", path,
                      query={"storetype": STORE_TYPE, "catalogtype": str(catalog_type)})
    if st != 200 or not isinstance(js, dict):
        return None
    return _norm_item(js, fallback_code=str(code))


def grid_codes(lat: float, lon: float, span: float = 0.05,
               step: float = 0.025, max_points: int = 9) -> dict:
    """Сбор кодов сеткой вокруг точки. Возвращает {code: store}."""
    found: dict[str, dict] = {}
    offs = []
    k = 0
    while len(offs) < max_points:
        offs.append((k, k))
        offs.append((k, -k))
        offs.append((-k, k))
        offs.append((-k, -k))
        k += 1
        if k > 6:
            break
    seen = set()
    used = 0
    for dla, dlo in offs:
        if used >= max_points:
            break
        key = (round(dla, 4), round(dlo, 4))
        if key in seen:
            continue
        seen.add(key)
        la = round(lat + dla * step, 6)
        lo = round(lon + dlo * step * 1.6, 6)
        for s in stores_by_geo(la, lo):
            found.setdefault(s["store_code"], s)
        used += 1
        _pause()
    return found


if __name__ == "__main__":
    print("=== MAGNIT API v1.0 — САМОПРОВЕРКА ===", flush=True)

    print("\n[1] сетка геоточек (Краснодар, 4 точки)", flush=True)
    found = grid_codes(45.0355, 38.9753, step=0.03, max_points=4)
    print(f"    кодов: {len(found)}", flush=True)
    codes = list(found)[:3]
    for c in codes:
        s = found[c]
        print(f"    {c} | {s['address'][:52]}", flush=True)

    if not codes:
        print("❌ кодов нет — дальше не идём", flush=True)
        raise SystemExit(1)

    print("\n[2] карточка магазина", flush=True)
    card = store_card(codes[0])
    if card:
        print(f"    ✅ {card['store_code']} | {card['store_type']} | active={card['is_active']}", flush=True)
        print(f"    режимы: {card['modes']}", flush=True)
        print(f"    адрес: {card['address'][:60]}", flush=True)
    else:
        print("    ❌ карточка не получена", flush=True)
    _pause()

    print("\n[3] поиск «молоко» по 3 магазинам", flush=True)
    items = offers("молоко", codes)
    print(f"    позиций: {len(items)}", flush=True)
    for it in items[:6]:
        pc = f"-{it['discount_pct']}%" if it["discount_pct"] else "—"
        print(f"    {it['store_code']} | {it['plu']} | {it['price']}₽ "
              f"(было {it['old_price']}) {pc} | ост={it['stock']} | {it['name'][:34]}", flush=True)
    _pause()

    print("\n[4] товар по PLU", flush=True)
    pick = next((x for x in items if x["plu"]), None)
    if pick:
        p = product(pick["plu"], pick["store_code"])
        if p:
            print(f"    ✅ {p['plu']} | {p['price']}₽ | ост={p['stock']} | {p['name'][:40]}", flush=True)
        else:
            print("    ⚠️ по PLU не отдало (multisearch работает)", flush=True)

    print("\n" + "=" * 46, flush=True)
    ok_dir = len(found) > 0
    ok_price = any(x["price"] is not None for x in items)
    ok_stock = any(isinstance(x["stock"], int) for x in items)
    ok_disc = any(x["discount_pct"] for x in items)
    print(("✅" if ok_dir else "❌") + " справочник магазинов", flush=True)
    print(("✅" if ok_price else "❌") + " цены", flush=True)
    print(("✅" if ok_stock else "❌") + " остатки в штуках", flush=True)
    print(("✅" if ok_disc else "⚠️") + " скидки", flush=True)
    print(f"итог: кодов {len(found)}, позиций {len(items)}", flush=True)
