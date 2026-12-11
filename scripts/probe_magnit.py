# scripts/probe_magnit.py v13.0 — биндинг реестра: URL без тела, form, content-type, категории
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/5ka_bot")
import magnit_api as m

print("=== БИНДИНГ РЕЕСТРА v13.0 ===", flush=True)
CODE = "230999"
FIAS_MSK = "0c5b2444-70a0-4932-980c-b4dc0d3f02b5"
DEV = "probe-0001-abcd"


def raw(method, path, body=None, query=None, extra=None,
        ctype="application/json", form=None):
    url = m.BASE + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        ctype = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode()
    else:
        data = None
    hd = m._headers()
    hd["x-device-id"] = DEV
    hd["x-device-platform"] = "Web"
    hd["x-app-version"] = "0.1.0"
    if data is None:
        hd.pop("Content-Type", None)
    else:
        hd["Content-Type"] = ctype
    if extra:
        hd.update(extra)
    try:
        req = urllib.request.Request(url, data=data, headers=hd, method=method)
        with urllib.request.urlopen(req, timeout=25) as r:
            b = r.read()
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                b = gzip.decompress(b)
            t = b.decode("utf-8", "ignore")
            try:
                return r.status, json.loads(t)
            except Exception:
                return r.status, t
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            if (e.headers.get("Content-Encoding") or "").lower() == "gzip":
                b = gzip.decompress(b)
        except Exception:
            pass
        t = b.decode("utf-8", "ignore")
        try:
            return e.code, json.loads(t)
        except Exception:
            return e.code, t
    except Exception as e:
        return 0, str(e)[:150]


def brief(lbl, st, js, n=200):
    if isinstance(js, dict) and "message" in js and "code" in js:
        msg = str(js["message"])
        short = "BIND-FAIL" if "is required" in msg and "query or" in msg else msg[:n]
        print(f"{lbl:<42} [{st}] {short}", flush=True)
        return None
    if not isinstance(js, dict):
        print(f"{lbl:<42} [{st}] {str(js)[:110]}", flush=True)
        return None
    keys = sorted(js.keys())
    items = js.get("stores") or js.get("items") or js.get("categories") or []
    print(f"{lbl:<42} [{st}] ✅ ключи={keys[:10]} items={len(items) if isinstance(items,list) else '?'}", flush=True)
    print("   ", json.dumps(js, ensure_ascii=False)[:400], flush=True)
    return js


P = "/v1/stores-facade/search"

print("\n── 1. POST + ПАРАМЕТРЫ В URL, БЕЗ ТЕЛА ──", flush=True)
for q in [{"query": "Moskva"}, {"query": "Москва"}, {"cityFIASID": FIAS_MSK},
          {"cityFiasId": FIAS_MSK}, {"favorites": "true"},
          {"circle": "55.88,37.6,10000"}]:
    st, js = raw("POST", P, query=q)
    brief(f"URL {list(q)[0]} без тела", st, js)
    time.sleep(1.1)

print("\n── 2. FORM-URLENCODED ──", flush=True)
for fm in [{"query": "Москва"}, {"cityFIASID": FIAS_MSK}, {"favorites": "true"}]:
    st, js = raw("POST", P, form=fm)
    brief(f"form {list(fm)[0]}", st, js)
    time.sleep(1.1)

print("\n── 3. CONTENT-TYPE ВАРИАНТЫ ──", flush=True)
for ct in ["application/json; charset=utf-8", "text/plain", "application/x-json",
           "application/json;charset=UTF-8"]:
    st, js = raw("POST", P, body={"query": "Москва"}, ctype=ct)
    brief(f"ct={ct[:28]}", st, js)
    time.sleep(1.1)

print("\n── 4. ОБЁРТКИ ТЕЛА ──", flush=True)
for k in ["filter", "params", "search", "data", "criteria", "body", "searchParams", "request"]:
    st, js = raw("POST", P, body={k: {"query": "Москва"}})
    brief(f"обёртка {k}", st, js)
    time.sleep(1.0)

print("\n── 5. КОРОТКИЕ ИМЕНА ПОЛЕЙ ──", flush=True)
for b in [{"q": "Москва"}, {"text": "Москва"}, {"city": "Москва"},
          {"fias": FIAS_MSK}, {"cityFiasID": FIAS_MSK}, {"city_fias_id": FIAS_MSK},
          {"address": "Москва"}, {"term": "Москва"}]:
    st, js = raw("POST", P, body=b)
    brief(f"поле {list(b)[0]}", st, js)
    time.sleep(1.0)

print("\n── 6. КАТЕГОРИИ: ЧИСЛОВОЙ storetype ──", flush=True)
for stype, cat in [("1", "1"), ("1", "2"), ("2", "1"), ("4", "1"), ("6", "6"), ("MM", "6")]:
    st, js = raw("GET", f"/v3/categories/store/{CODE}",
                 query={"storetype": stype, "catalogtype": cat})
    brief(f"cat storetype={stype} catalogtype={cat}", st, js, 130)
    time.sleep(1.1)

print("\n" + "=" * 56, flush=True)
print("ищем: любую строку БЕЗ 'BIND-FAIL' у реестра", flush=True)
print("и ✅ у категорий", flush=True)
