# scripts/reload_probe.py v5.0 — решающая проба доступа после остывания IP
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

URL = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
JS = ('async (u) => { try { const r = await fetch(u, {credentials:"include"}); '
      'return {s:r.status, t:(await r.text()).slice(0,120)}; } catch(e) { return {s:0,t:String(e)}; } }')


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        p = bm.page
        for i in range(5):
            time.sleep(20)
            try:
                r = p.evaluate(JS, URL)
            except Exception as e:
                r = {"s": -1, "t": str(e)[:80]}
            try:
                html = p.content()
            except Exception:
                html = ""
            mark = "captcha" in html.lower()
            try:
                u = p.url
            except Exception:
                u = "?"
            print(f"[{(i+1)*20:3d}s] status={r.get('s')} captcha_html={mark} url={u[:45]} | {str(r.get('t'))[:80]}", flush=True)
            if r.get("s") == 200:
                print("✅ ДОСТУП ЕСТЬ — можно запускать парсинг", flush=True)
                return
        print("❌ доступа нет — капча держит", flush=True)
    finally:
        bm.stop()
        print("=== проба завершена ===", flush=True)


if __name__ == "__main__":
    main()
