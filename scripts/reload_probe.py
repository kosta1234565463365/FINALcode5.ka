# scripts/reload_probe.py v4.0 — почему не дорешивается челлендж: ошибки JS и сети
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

SITE = "https://5ka.ru/"


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        p = bm.page
        p.on("console", lambda m: print(f"CONSOLE {m.type}: {m.text[:160]}", flush=True))
        p.on("pageerror", lambda e: print(f"PAGEERROR: {str(e)[:160]}", flush=True))
        p.on("requestfailed", lambda r: print(f"REQFAIL: {r.url[:90]} :: {r.failure}", flush=True))
        try:
            p.goto(SITE, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            print("goto:", str(e)[:90], flush=True)
        t0 = time.time()
        for i in range(6):
            time.sleep(15)
            try:
                u = p.url
            except Exception:
                u = "?"
            print(f"[{int(time.time()-t0):3d}s] url={u[:80]}", flush=True)
        try:
            html = p.content()
            print("HTML_LEN:", len(html), flush=True)
            print("HTML_HEAD:", html[:400].replace("\n", " "), flush=True)
        except Exception as e:
            print("content:", str(e)[:90], flush=True)
    finally:
        bm.stop()
        print("=== reload_probe завершён ===", flush=True)


if __name__ == "__main__":
    main()
