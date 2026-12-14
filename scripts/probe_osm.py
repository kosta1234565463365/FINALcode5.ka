# scripts/probe_osm.py v1.0 — почему OSM-точки не резолвятся в SAP-коды
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db
from collector.browser import BrowserManager

BASE = "https://5d.5ka.ru/api/orders/v1/orders/stores/"
CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,400)}; } catch(e) { return {s:0,t:String(e)}; } }')
CONTROL = (37.6481, 55.8543, "5156 Снежная 16к2")


def geo_stats():
    c = db.get_conn()
    tot = c.execute("SELECT COUNT(*) c FROM stores WHERE network='pyaterochka'").fetchone()["c"]
    osm = c.execute("SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'").fetchone()["c"]
    real = c.execute("""SELECT COUNT(*) c FROM stores WHERE network='pyaterochka'
                        AND store_id NOT LIKE 'OSM%' AND store_id NOT LIKE 'L%'""").fetchone()["c"]
    zero = c.execute("""SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'
                        AND (lon=0 OR lat=0 OR lon IS NULL OR lat IS NULL)""").fetchone()["c"]
    far = c.execute("""SELECT COUNT(*) c FROM stores WHERE store_id LIKE 'OSM%'
                       AND (lat<55.0 OR lat>56.5 OR lon<36.5 OR lon>39.0)""").fetchone()["c"]
    rows = c.execute("""SELECT store_id, address, city, lon, lat FROM stores
                        WHERE store_id LIKE 'OSM%' AND lon!=0 AND lat!=0
                        ORDER BY RANDOM() LIMIT 5""").fetchall()
    c.close()
    print(f"Πятёрочка всего: {tot} | заглушек OSM: {osm} | реальных кодов: {real}")
    print(f"OSM с нулевыми координатами: {zero} | вне Москвы±: {far}")
    print(f"примеры OSM: {[(r['store_id'], r['city'], round(r['lon'],4), round(r['lat'],4)) for r in rows]}")
    return [dict(r) for r in rows]


def main():
    print("=== ДИАГНОСТИКА OSM → SAP v1.0 ===", flush=True)
    pts = geo_stats()
    H = json.loads(db.sget("geo_headers", "{}") or "{}")
    print(f"\ngeo_headers в БД: {'есть, ключи=' + str(sorted(H)) if H else '❌ ПУСТО'}", flush=True)
    print(f"spuid в БД: {'есть' if db.sget('spuid','') else '❌ нет'}", flush=True)
    if not pts:
        print("❌ нет OSM-точек с координатами", flush=True)
        return

    bm = BrowserManager()
    try:
        p = bm.page
        ok = False
        for t in range(3):
            time.sleep(20)
            try:
                r = p.evaluate(JS, {"u": CAT})
            except Exception as e:
                r = {"s": -1, "t": str(e)[:80]}
            print(f"проба сессии {t+1}/3: status={r.get('s')}", flush=True)
            if r and r.get("s") == 200:
                ok = True
                break
        if not ok:
            print("❌ СЕССИЯ НЕ ДОЗРЕЛА — резолв невозможен, дело не в координатах", flush=True)
            return
        print("✅ сессия готова\n", flush=True)

        def hit(lon, lat, label, headers):
            try:
                r = p.evaluate(JS, {"u": f"{BASE}?lon={lon}&lat={lat}", "h": headers})
            except Exception as e:
                r = {"s": -1, "t": str(e)[:90]}
            s = r.get("s")
            body = str(r.get("t") or "")
            sap = ""
            try:
                d = json.loads(body)
                if isinstance(d, list) and d:
                    sap = str(d[0].get("sap_code") or "")
                elif isinstance(d, dict):
                    sap = str(d.get("sap_code") or "")
            except Exception:
                pass
            mark = "✅" if sap else ("🟡" if s == 200 else "❌")
            print(f"{mark} {label[:34]:34} [{s}] sap={sap or '—'} | {body[:150]}", flush=True)
            time.sleep(2)
            return bool(sap)

        print("── КОНТРОЛЬ (заведомо рабочая точка) ──", flush=True)
        c_ok_h = hit(*CONTROL, H)
        c_ok_plain = hit(*CONTROL, {})

        print("\n── OSM-ТОЧКИ с сохранёнными заголовками ──", flush=True)
        got_h = sum(hit(r["lon"], r["lat"], r["store_id"], H) for r in pts)
        print("\n── OSM-ТОЧКИ без заголовков ──", flush=True)
        got_p = sum(hit(r["lon"], r["lat"], r["store_id"], {}) for r in pts)

        print("\n" + "=" * 56, flush=True)
        print(f"контроль: с заголовками={c_ok_h} без={c_ok_plain}", flush=True)
        print(f"OSM resolved: с заголовками {got_h}/{len(pts)} | без {got_p}/{len(pts)}", flush=True)
        if not c_ok_h and not c_ok_plain:
            print("→ эндпоинт/сессия не отдают список даже для рабочей точки", flush=True)
        elif got_h or got_p:
            best = H if got_h >= got_p else {}
            db.sset("geo_headers", json.dumps(best))
            print(f"→ резолв РАБОТАЕТ, лучшие заголовки сохранены. Можно запускать resolve_sap", flush=True)
        else:
            print("→ координаты OSM не дают магазинов: точки вне зоны обслуживания или мусорные", flush=True)
    finally:
        bm.stop()
        print("=== диагностика завершена ===", flush=True)


if __name__ == "__main__":
    main()
