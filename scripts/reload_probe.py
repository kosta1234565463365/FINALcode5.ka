# scripts/reload_probe.py v2.0 — сколько времени ServicePipe решает челлендж сам
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

URL = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
JS = ('async (u) => { try { const r = await fetch(u, {credentials:"include"}); '
      'return {s:r.status, t:(await r.text()).slice(0,60)}; } catch(e) { return {s:0,t:String(e)}; } }')


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        p = bm.page
        t0 = time.time()
        for i in range(20):
            try:
                u = p.url
            except Exception:
                u = "?"
            ch = "CHALLENGE" if "back_location" in u else "clean"
            try:
                ck = len(p.context.cookies())
            except Exception:
                ck = -1
            print(f"[{int(time.time()-t0):3d}s] {ch:9} cookies={ck} url={u[:70]}", flush=True)
            if ch == "clean":
                try:
                    r = p.evaluate(JS, URL)
                except Exception as e:
                    r = {"s": -1, "t": str(e)[:60]}
                print(f"      fetch status={r.get('s')} {str(r.get('t'))[:60]}", flush=True)
                if r.get("s") == 200:
                    print("✅ челлендж решён, API отвечает", flush=True)
                    return
            time.sleep(15)
        print("❌ за 5 минут челлендж не решён", flush=True)
    finally:
        bm.stop()
        print("=== reload_probe завершён ===", flush=True)


if __name__ == "__main__":
    main()
