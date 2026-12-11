# magnit_api.py v2.0 — клиент API Магнита: каталог со скидками + пагинация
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
MAX_LIMIT = 50
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

MIN_PAUSE = 1.2
MAX_PAUSE = 2.0
ONLY_DISCOUNT = [{"id": "only_discount", "value": "true", "isEnabled": True}]
SORTS = ("discount", "price", "popularity", "rating", "default")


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
    """Точки рядом. x=широта, y=долгота. Отдаёт точки с доставкой, коды розничные."""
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


def grid_codes(lat: float, lon: float, step: float = 0.03,
               max_points: int = 9) -> dict:
    """Сбор кодов сеткой вокруг точки. {code: store}."""
    found: dict[str, dict] = {}
    offs = [(0, 0)]
    k = 1
    while len(offs) < max_points and k <= 6:
        offs += [(k, k), (k, -k), (-k, k), (-k, -k), (k, 0), (-k, 0), (0, k), (0, -k)]
        k += 1
    used = 0
    for dla, dlo in offs:
        if used >= max_points:
            break
        la = round(lat + dla * step, 6)
        lo = round(lon + dlo * step * 1.6, 6)
        for s in stores_by_geo(la, lo):
            found.setdefault(s["store_code"], s)
        used += 1
        _pause()
    return found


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


def offers(term: str, codes: list[str], limit: int = MAX_LIMIT) -> list[dict]:
    """Поиск товара сразу по нескольким магазинам. limit — на магазин (макс 50)."""
    if not codes:
        return []
    body = {
        "catalogType": CATALOG_TYPE,
        "stores": [{"storeCode": str(c), "storeType": STORE_TYPE} for c in codes],
        "term": term,
        "limit": max(1, min(int(limit), MAX_LIMIT)),
    }
    st, js = _request("POST", "/v1/goods/multisearch", body=body)
    if st != 200 or not isinstance(js, dict):
        return []
    out = []
    for blk in js.get("stores") or []:
        if isinstance(blk, dict):
            for it in blk.get("items") or []:
                if isinstance(it, dict):
                    out.append(_norm_item(it))
    return out


def catalog(code: str, limit: int = MAX_LIMIT, offset: int = 0,
            sort: str = "discount", order: str = "desc",
            only_discount: bool = True, term: str | None = None) -> dict:
    """Каталог магазина. Возвращает {items, pagination}."""
    body = {
        "pagination": {"limit": max(1, min(int(limit), MAX_LIMIT)), "offset": int(offset)},
        "sort": {"type": sort if sort in SORTS else "discount", "order": order},
        "storeCode": str(code),
        "catalogType": CATALOG_TYPE,
        "storeType": STORE_TYPE,
        "includeAdultGoods": True,
    }
    if only_discount:
        body["filters"] = ONLY_DISCOUNT
    if term:
        body["term"] = term
    st, js = _request("POST", "/v2/goods/search", body=body)
    if st != 200 or not isinstance(js, dict):
        return {"items": [], "pagination": {}}
    items = [_norm_item(i, fallback_code=str(code))
             for i in (js.get("items") or []) if isinstance(i, dict)]
    return {"items": items, "pagination": js.get("pagination") or {}}


def catalog_all(code: str, max_pages: int = 10, only_discount: bool = True,
                sort: str = "discount") -> list[dict]:
    """Листает каталог по nextOffset до hasMore=false."""
    out, seen, offset = [], set(), 0
    for _ in range(max_pages):
        res = catalog(code, offset=offset, sort=sort, only_discount=only_discount)
        items = res["items"]
        if not items:
            break
        for it in items:
            if it["plu"] and it["plu"] not in seen:
                seen.add(it["plu"])
                out.append(it)
        pg = res["pagination"]
        if not pg.get("hasMore"):
            break
        offset = pg.get("nextOffset") or (offset + MAX_LIMIT)
        _pause()
    return out


def deep(code: str, min_pct: int = 50, max_pages: int = 6) -> list[dict]:
    """Искатель: товары со скидкой >= min_pct, отсортированы по убыванию."""
    items = catalog_all(code, max_pages=max_pages, only_discount=True, sort="discount")
    res = [x for x in items if (x["discount_pct"] or 0) >= min_pct]
    return sorted(res, key=lambda x: x["discount_pct"] or 0, reverse=True)


def product(plu: str, code: str) -> dict | None:
    st, js = _request("GET", f"/v2/goods/{plu}/stores/{code}",
                      query={"storetype": STORE_TYPE, "catalogtype": CATALOG_TYPE})
    if st != 200 or not isinstance(js, dict):
        return None
    return _norm_item(js, fallback_code=str(code))


if __name__ == "__main__":
    print("=== MAGNIT API v2.0 — САМОПРОВЕРКА ===", flush=True)
    found = grid_codes(45.0355, 38.9753, step=0.03, max_points=4)
    codes = list(found)
    print(f"[1] кодов: {len(codes)} → {codes}", flush=True)
    if not codes:
        raise SystemExit("❌ кодов нет")

    print("\n[2] каталог магазина, страница 1", flush=True)
    res = catalog(codes[0])
    pg = res["pagination"]
    print(f"    всего акционных: {pg.get('totalCount')} | hasMore={pg.get('hasMore')}", flush=True)
    for x in res["items"][:5]:
        print(f"    -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
              f"ост={x['stock']} | {x['name'][:38]}", flush=True)
    _pause()

    print("\n[3] Искатель: скидка >=50%, 3 страницы", flush=True)
    d = deep(codes[0], min_pct=50, max_pages=3)
    print(f"    найдено: {len(d)}", flush=True)
    for x in d[:6]:
        print(f"    -{x['discount_pct']}% | {x['price']}₽ было {x['old_price']}₽ | "
              f"ост={x['stock']} | {x['plu']} | {x['name'][:34]}", flush=True)
    _pause()

    print("\n[4] поиск по 4 магазинам", flush=True)
    it = offers("хлеб", codes, limit=20)
    dist = {}
    for x in it:
        dist[x["store_code"]] = dist.get(x["store_code"], 0) + 1
    print(f"    позиций={len(it)} по магазинам={dist}", flush=True)

    print("\n" + "=" * 46, flush=True)
    print(("✅" if codes else "❌") + " справочник", flush=True)
    print(("✅" if pg.get("totalCount") else "❌") + " каталог со скидками", flush=True)
    print(("✅" if pg.get("hasMore") else "⚠️") + " пагинация", flush=True)
    print(("✅" if d else "❌") + f " Искатель >=50%: {len(d)}", flush=True)
    print(("✅" if len(dist) > 1 else "⚠️") + " мультимагазинность", flush=True)
