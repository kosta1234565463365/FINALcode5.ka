# scripts/reload_probe.py v3.0 — проверка челленджа в режиме виртуального дисплея
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from camoufox.sync_api import Camoufox

SITE = "https://5ka.ru/"
URL = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
JS = ('async (u) => { try { const r = await fetch(u, {credentials:"include"}); '
      'return {s:r.status, t:(await r.text()).slice(0,60)}; } catch(e) { return {s:0,t:String(e)}; } }')


def main():
    db.init_schema()
    t0 = time.time()
    with Camoufox(headless="virtual", i_know_what_im_doing=True) as b:
        p = b.new_page()
        try:
            p.goto(SITE, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print("goto:", str(e)[:80], flush=True)
        for i in range(12):
            try:
                u = p.url
            except Exception:
                u = "?"
            ch = "CHALLENGE" if "back_location" in u else "clean"
            print(f"[{int(time.time()-t0):3d}s] {ch:9} url={u[:70]}", flush=True)
            if ch == "clean":
                try:
                    r = p.evaluate(JS, URL)
                except Exception as e:
                    r = {"s": -1, "t": str(e)[:60]}
                print(f"      fetch status={r.get('s')} {str(r.get('t'))[:60]}", flush=True)
                if r.get("s") == 200:
                    print("✅ ВИРТУАЛЬНЫЙ ДИСПЛЕЙ РЕШАЕТ ЧЕЛЛЕНДЖ", flush=True)
                    return
            time.sleep(15)
        print("❌ и на виртуальном дисплее челлендж не решён", flush=True)


if __name__ == "__main__":
    main()
