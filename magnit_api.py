# magnit_api.py v3.1 — клиент API Магнита: реестр webgate + каталог с учётом типа
from __future__ import annotations

import gzip
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

BASE = "https://middle-api.magnit.ru"
WEBGATE = "https://magnit.ru/webgate"
SITE = "https://magnit.ru"
OWNER = "OWNER_MAGNIT"
CATALOG_TYPE = "1"
MAX_LIMIT = 50
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

MIN_PAUSE = 1.2
MAX_PAUSE = 2.0
ONLY_DISCOUNT = [{"id": "only_discount", "value": "true", "isEnabled": True}]
SORTS = ("discount", "price", "popularity", "rating", "default")
TYPES_V2 = ["MM", "GM", "DG", "MO", "ME", "MC", "DARKSTORE", "MM_MINI", "ZARYAD"]

# числовой storetype для каталога и категорий
STORE_TYPE_NUM = {"MM": "1", "GM": "2", "DG": "3", "MO": "5", "ME": "6",
                  "V1": "8", "MC": "9", "MM_MINI": "13", "ZARYAD": "16",
                  "DARKSTORE": "1"}


def _st_num(store_type):
    if store_type is None:
        return "1"
    s = str(store_type).strip().upper()
    if s.isdigit():
        return s
    return STORE_TYPE_NUM.get(s, "1")


def _headers():
    return {
        "User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip",
        "Accept-Language": "ru-RU,ru;q=0.9", "Content-Type": "application/json",
        "Origin": SITE, "Referer": SITE + "/",
    }


def _bff_headers(device_id="ad92c6a5-2ef5-4589-8d87-ae2f0cef3aa9"):
    return {
        "x-app-version": "2026.12.11-17.15", "x-client-name": "magnit",
        "x-device-id": device_id, "x-device-platform": "Web",
        "x-device-tag": "disabled", "x-magnit-bff": "1",
        "x-platform-version": "Windows Firefox 158",
    }


def _unpack(b, enc):
    enc = (enc or "").lower()
    if "gzip" in enc or b[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(b)
        except Exception:
            pass
    for w in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            return zlib.decompress(b, w)
        except Exception:
            pass
    try:
        import brotli
        return brotli.decompress(b)
    except Exception:
        pass
    return b


def _request(method, path, body=None, query=None, timeout=25, retries=3,
             base=BASE, extra_headers=None):
    url = base + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hd = _headers()
    if extra_headers:
        hd.update(extra_headers)
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=hd, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = _unpack(r.read(), r.headers.get("Content-Encoding"))
                text = raw.decode("utf-8", "ignore")
                try:
                    return r.status, json.loads(text)
                except Exception:
                    return r.status, text
        except urllib.error.HTTPError as e:
            raw = _unpack(e.read(), e.headers.get("Content-Encoding") if e.headers else None)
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


# ─────────── РЕЕСТР ───────────

def stores_in_box(lat_top, lon_left, lat_bottom, lon_right,
                  types=None, delivery=None, pagination=None, sorting=None):
    f = {"geo": {"typeName": "box",
                 "leftTopPoint": {"latitude": lat_top, "longitude": lon_left},
                 "rightBottomPoint": {"latitude": lat_bottom, "longitude": lon_right}},
         "storeTypeListV2": types or TYPES_V2}
    if delivery:
        f["deliveryTypeList"] = delivery if isinstance(delivery, list) else [delivery]
    body = {"filters": f}
    if pagination:
        body["pagination"] = pagination
    if sorting:
        body["sorting"] = sorting
    path = "/v1/stores-facade/search/detail" if (pagination or sorting) else "/v1/stores-facade/search"
    st, js = _request("POST", path, body=body, base=WEBGATE, extra_headers=_bff_headers())
    if st != 200 or not isinstance(js, dict):
        return [], 0
    data = js.get("data") or []
    items = js.get("items") or []
    if isinstance(items, dict):
        items = items.get("items") or []
    merged = (data if data else items) or []
    total = js.get("totalCount") or len(merged)
    return [d for d in merged if isinstance(d, dict)], total


def stores_grid(lat_min, lat_max, lon_min, lon_max, step=0.10, types=None, verbose=False):
    found = {}
    step_lon = step * 1.6
    la = lat_min
    while la < lat_max:
        lo = lon_min
        while lo < lon_max:
            lat_t = min(la + step, lat_max)
            lon_r = min(lo + step_lon, lon_max)
            pg = {"offset": 0, "size": 50}
            srt = {"sortBy": "SORT_BY_CITY", "sortType": "SORT_TYPE_ASC"}
            rows, total = stores_in_box(lat_t, lo, la, lon_r, types=types,
                                        pagination=pg, sorting=srt)
            for r in rows:
                ex = r.get("externalId") or {}
                if ex.get("owner") == OWNER and ex.get("storeCode"):
                    found.setdefault(ex["storeCode"], r)
            off = 50
            while total and off < total and off < 600:
                rows2, _ = stores_in_box(lat_t, lo, la, lon_r, types=types,
                                         pagination={"offset": off, "size": 50}, sorting=srt)
                for r in rows2:
                    ex = r.get("externalId") or {}
                    if ex.get("owner") == OWNER and ex.get("storeCode"):
                        found.setdefault(ex["storeCode"], r)
                off += 50
                time.sleep(1.1)
            if verbose:
                print(f"  {la:.2f},{lo:.2f} total={total} всего={len(found)}", flush=True)
            lo += step_lon
            _pause()
        la += step
    return found


def normalize_store(code, raw):
    c = raw.get("coordinates") or {}
    return {
        "chain": "magnit", "store_code": code,
        "address": raw.get("address") or "",
        "lat": c.get("latitude"), "lon": c.get("longitude"),
        "city_fias": raw.get("cityFiasId"),
        "store_type": raw.get("storeTypeV2") or raw.get("storeType") or "MM",
        "is_active": bool(raw.get("isActive")),
        "modes": raw.get("deliveryTypeList") or [],
    }


def store_card(code):
    st, js = _request("POST", "/v1/stores-facade/store",
                      body={"externalId": {"owner": OWNER, "storeCode": str(code)}})
    if st != 200 or not isinstance(js, dict):
        return None
    return normalize_store(str(code), js)


def stores_by_geo(lat, lon):
    st, js = _request("GET", "/shops/v1/shop_by_point", query={"x": lat, "y": lon})
    if st != 200 or not isinstance(js, dict):
        return []
    out = []
    for s in js.get("shops") or []:
        code = str(s.get("xml_id") or "").strip()
        if not code:
            continue
        c = s.get("coordinates") or {}
        out.append({"chain": "magnit", "store_code": code,
                    "name": s.get("name") or "",
                    "address": s.get("formatted_address") or "",
                    "lat": c.get("x"), "lon": c.get("y"),
                    "is_active": bool(s.get("active")),
                    "store_type": s.get("store_type"),
                    "delivery": bool(s.get("delivery"))})
    return out


# ─────────── ТОВАРЫ ───────────

def _norm_item(it, fallback_code=""):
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
        "plu": plu, "name": it.get("name") or "",
        "price": round(price / 100, 2) if isinstance(price, (int, float)) else None,
        "old_price": round(old / 100, 2) if isinstance(old, (int, float)) else None,
        "discount_pct": promo.get("discountPercent"),
        "is_promo": bool(promo.get("isPromotion")),
        "promo_end": promo.get("endDate"),
        "stock": it.get("quantity"), "low_stock": it.get("isLowStock"),
        "is_weighted": bool(w.get("isWeighted")),
        "unit_label": w.get("unitLabel"), "shelf_label": w.get("shelfLabel"),
        "badges": badges,
        "card_only": any("карте" in (b or "").lower() for b in badges),
        "url": f"{SITE}/product/{plu}-{seo}" if seo else f"{SITE}/product/{plu}",
        "service": it.get("service"),
    }


def offers(term, stores, limit=MAX_LIMIT):
    """stores: список кодов (тип MM) или список dict {store_code, store_type}."""
    if not stores:
        return []
    lst = []
    for s in stores:
        if isinstance(s, dict):
            lst.append({"storeCode": str(s.get("store_code") or s.get("storeCode")),
                        "storeType": _st_num(s.get("store_type") or s.get("storeType"))})
        else:
            lst.append({"storeCode": str(s), "storeType": "1"})
    body = {"catalogType": CATALOG_TYPE, "stores": lst, "term": term,
            "limit": max(1, min(int(limit), MAX_LIMIT))}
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


def catalog(code, limit=MAX_LIMIT, offset=0, sort="discount", order="desc",
            only_discount=True, term=None, store_type="MM"):
    body = {
        "pagination": {"limit": max(1, min(int(limit), MAX_LIMIT)), "offset": int(offset)},
        "sort": {"type": sort if sort in SORTS else "discount", "order": order},
        "storeCode": str(code), "catalogType": CATALOG_TYPE,
        "storeType": _st_num(store_type), "includeAdultGoods": True,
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


def catalog_all(code, max_pages=10, only_discount=True, sort="discount", store_type="MM"):
    out, seen, offset = [], set(), 0
    for _ in range(max_pages):
        res = catalog(code, offset=offset, sort=sort,
                      only_discount=only_discount, store_type=store_type)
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


def deep(code, min_pct=50, max_pages=6, store_type="MM"):
    items = catalog_all(code, max_pages=max_pages, only_discount=True,
                        sort="discount", store_type=store_type)
    res = [x for x in items if (x["discount_pct"] or 0) >= min_pct]
    return sorted(res, key=lambda x: x["discount_pct"] or 0, reverse=True)


def product(plu, code, store_type="MM"):
    st, js = _request("GET", f"/v2/goods/{plu}/stores/{code}",
                      query={"storetype": _st_num(store_type), "catalogtype": CATALOG_TYPE})
    if st != 200 or not isinstance(js, dict):
        return None
    return _norm_item(js, fallback_code=str(code))


def categories(code, store_type="MM"):
    st, js = _request("GET", f"/v3/categories/store/{code}",
                      query={"storetype": _st_num(store_type), "catalogtype": CATALOG_TYPE})
    if st != 200 or not isinstance(js, dict):
        return []
    return js.get("items") or []


if __name__ == "__main__":
    import os
    print("=== MAGNIT API v3.1 — ТИПЫ МАГАЗИНОВ ===", flush=True)
    p = "/tmp/msk_magnit.json"
    if not os.path.exists(p):
        raise SystemExit("нет /tmp/msk_magnit.json")
    data = json.load(open(p))
    by_type = {}
    for code, raw in data.items():
        t = raw.get("storeTypeV2") or "?"
        by_type.setdefault(t, []).append(code)
    print("типов:", {k: len(v) for k, v in by_type.items()}, flush=True)

    print("\n── каталог: свой тип vs MM ──", flush=True)
    for t in ["MM", "DG", "MM_MINI", "ZARYAD", "MC", "DARKSTORE"]:
        codes = by_type.get(t) or []
        if not codes:
            continue
        c = codes[0]
        a = catalog(c, store_type=t)["pagination"].get("totalCount")
        _pause()
        b = catalog(c, store_type="MM")["pagination"].get("totalCount")
        mark = "✅" if (a or 0) > 0 else "❌"
        print(f"  {mark} {t:<10} {c} | свой тип={a} | как MM={b}", flush=True)
        _pause()

    print("\n── категории по типам ──", flush=True)
    for t in ["MM", "DG", "MM_MINI"]:
        codes = by_type.get(t) or []
        if codes:
            cats = categories(codes[0], store_type=t)
            names = [x.get("name") for x in cats[:5] if isinstance(x, dict)]
            print(f"  {t}: {len(cats)} категорий → {names}", flush=True)
            _pause()

    print("\n── поиск по магазинам разных типов ──", flush=True)
    mix = [{"store_code": by_type[t][0], "store_type": t}
           for t in ["MM", "DG", "MM_MINI"] if by_type.get(t)]
    items = offers("хлеб", mix, limit=10)
    dist = {}
    for x in items:
        dist[x["store_code"]] = dist.get(x["store_code"], 0) + 1
    print(f"  позиций={len(items)} по магазинам={dist}", flush=True)
    print("\n" + "=" * 46, flush=True)
