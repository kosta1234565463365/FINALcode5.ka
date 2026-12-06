# scripts/mode_probe.py v1.0 — сравнение mode=store и mode=delivery для новых кодов
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

HOST = "https://5d.5ka.ru"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include"}); '
      'return {s:r.status, t:(await r.text()).slice(0,160)}; } catch(e) { return {s:0,t:String(e)}; } }')
CODES = ["5156", "35XY", "3C0H", "3BG8"]


def url(code, mode):
    return f"{HOST}/api/catalog/v2/stores/{code}/categories?mode={mode}&include_restrict=true"


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        p = bm.page
        ok = False
        for t in range(3):
            time.sleep(20)
            try:
                r = p.evaluate(JS, {"u": url("5156", "store")})
            except Exception:
                r = None
            if r and r.get("s") == 200:
                ok = True
                print(f"✅ сессия готова (проба {t+1}/3)", flush=True)
                break
        if not ok:
            print("❌ сессия не дозрела", flush=True)
            return
        for code in CODES:
            for mode in ("store", "delivery"):
                try:
                    r = p.evaluate(JS, {"u": url(code, mode)})
                except Exception as e:
                    r = {"s": -1, "t": str(e)[:80]}
                s = r.get("s")
                body = str(r.get("t", ""))
                mark = "✅" if s == 200 else "❌"
                print(f"{mark} {code:6} mode={mode:8} status={s} len={len(body)} {body[:100]}", flush=True)
                time.sleep(2)
    finally:
        bm.stop()
        print("=== mode_probe завершён ===", flush=True)


if __name__ == "__main__":
    main()
