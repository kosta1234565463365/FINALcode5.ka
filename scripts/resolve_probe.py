# scripts/resolve_probe.py v11 — реальные заголовки сайта + X-SESSION-ID варианты + жилые точки
import sys
import json
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
HOME = "https://5ka.ru/"
BASE = "https://5d.5ka.ru/api/orders/v1/orders/stores/"
CAP = "tenant=ts5;clientVersion=0.1.1;timezone=+3;OS=webapp/;teamId=x5m;"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,300)}; } catch(e) { return {s:0,t:String(e)}; } }')

POINTS = [
    (37.6481, 55.8543, "Снежная 16"),
    (37.70, 55.80, "Северо-восток"),
    (37.55, 55.70, "Запад"),
    (37.85, 55.75, "Восток"),
    (37.40, 55.85, "Северо-запад"),
    (37.60, 55.65, "Юг"),
    (37.75, 55.90, "Мытищи"),
    (37.62, 55.75, "Центр"),
]


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:220].replace("\n", " "), flush=True)
    return s == 200


def _probe(p):
    try:
        r = p.evaluate(JS, {"u": CAT})
        return bool(r and r.get("s") == 200)
    except Exception:
        return False


def _mature(p):
    if _probe(p):
        return True
    try:
        p.goto(CAT, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    time.sleep(10)
    if _probe(p):
        return True
    try:
        p.goto(HOME, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    time.sleep(15)
    return _probe(p)


def _get_session(bm):
    for attempt in range(1, 4):
        p = bm.page
        time.sleep(20)
        if _mature(p):
            print(f"✅ каталог 200 (попытка {attempt}/3)", flush=True)
            return p
        print(f"♻️ Перезапуск браузера (попытка {attempt}/3)", flush=True)
        try:
            bm.restart()
        except Exception as e:
            print("❌ перезапуск:", str(e)[:80], flush=True)
    return None


def _headers(dev, sess=None):
    h = {
        "x-tenant-id": "TC5",
        "x-device-id": dev,
        "x-app-version": "0.1.1.dev",
        "x-platform": "webapp",
        "x-package-name": "ru.pyaterochka.app.browser.debug",
        "x-capabilities": CAP,
    }
    if sess:
        h["x-session-id"] = sess
    return h


def _url(lon, lat):
    return f"{BASE}?lon={lon}&lat={lat}"


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        p = _get_session(bm)
        if p is None:
            print("❌ сессия не дозрела за 3 попытки", flush=True)
            return
        ck = {c["name"]: c["value"] for c in p.context.cookies()}
        ls = p.evaluate("Object.fromEntries(Object.entries(localStorage))") or {}
        dev = ck.get("_SPUID") or ls.get("encryptedUniqueWebId") or str(uuid.uuid4())
        if len(dev) == 32:
            dev = f"{dev[:8]}-{dev[8:12]}-{dev[12:16]}-{dev[16:20]}-{dev[20:]}"
        print(f"🔑 device={dev}", flush=True)

        sess_cands = [
            ("без session", None),
            ("encryptedSessionId", ck.get("encryptedSessionId") or ""),
            ("_SPUID", ck.get("_SPUID") or ""),
            ("uuid4", str(uuid.uuid4())),
        ]
        lon0, lat0, name0 = POINTS[0]
        chosen = None
        for label, sv in sess_cands:
            if sv == "":
                continue
            h = _headers(dev, sv)
            r = p.evaluate(JS, {"u": _url(lon0, lat0), "h": h})
            if show(f"{name0} | {label}", r):
                chosen = h
                break
        if chosen is None:
            print("--- Пробую другие точки без session ---", flush=True)
            h = _headers(dev)
            for lon, lat, name in POINTS[1:]:
                r = p.evaluate(JS, {"u": _url(lon, lat), "h": h})
                if show(name, r):
                    chosen = h
                    break
                time.sleep(1.5)
        if chosen is None:
            print("❌ Ни одна комбинация не дала список", flush=True)
            return
        db.sset("geo_url", BASE)
        db.sset("geo_method", "GET")
        db.sset("geo_headers", json.dumps(chosen))
        db.sset("geo_body", "")
        print("💾 РАБОЧИЕ ЗАГОЛОВКИ сохранены", flush=True)
        ok = 0
        for lon, lat, name in POINTS:
            r = p.evaluate(JS, {"u": _url(lon, lat), "h": chosen})
            if show(f"проверка {name}", r):
                ok += 1
            time.sleep(1.5)
        print(f"📊 Точек с ответом 200: {ok}/{len(POINTS)}", flush=True)
    finally:
        bm.stop()
        print("=== probe11 завершён ===", flush=True)


if __name__ == "__main__":
    main()
