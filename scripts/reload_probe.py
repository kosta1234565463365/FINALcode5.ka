# scripts/reload_probe.py v1.0 — проверка: помогает ли повторная навигация после антибота
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

SITE = "https://5ka.ru/"
URL = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
JS = ('async (u) => { try { const r = await fetch(u, {credentials:"include"}); '
      'return {s:r.status, t:(await r.text()).slice(0,80)}; } catch(e) { return {s:0,t:String(e)}; } }')


def shot(p, tag):
    try:
        u = p.url
    except Exception:
        u = "?"
    try:
        t = p.title()
    except Exception:
        t = "?"
    try:
        r = p.evaluate(JS, URL)
    except Exception as e:
        r = {"s": -1, "t": str(e)[:70]}
    print(f"[{tag}] url={u[:60]} title={t[:40]} status={r.get('s')} {str(r.get('t'))[:70]}", flush=True)


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        p = bm.page
        shot(p, "сразу после start")
        time.sleep(20)
        shot(p, "+20 сек")
        try:
            p.goto(SITE, wait_until="load", timeout=60000)
        except Exception as e:
            print("goto:", str(e)[:80], flush=True)
        time.sleep(5)
        shot(p, "после повторной навигации")
        time.sleep(20)
        shot(p, "+20 сек после навигации")
    finally:
        bm.stop()
        print("=== reload_probe завершён ===", flush=True)


if __name__ == "__main__":
    main()
