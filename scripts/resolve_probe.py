# scripts/resolve_probe.py v9.0 — хук fetch/XHR до загрузки: снимаем РЕАЛЬНЫЕ заголовки сайта и повторяем запрос списка
import sys
import json
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import db
from collector.browser import BrowserManager

CAT = "https://5d.5ka.ru/api/catalog/v2/stores/5156/categories?mode=store&include_restrict=true"
HOME = "https://5ka.ru/"
STORES = "https://5d.5ka.ru/api/orders/v1/orders/stores/?lon=37.62&lat=55.75"
JS = ('async (a) => { try { const r = await fetch(a.u, {credentials:"include", headers:a.h||{}}); '
      'return {s:r.status, t:(await r.text()).slice(0,250)}; } catch(e) { return {s:0,t:String(e)}; } }')

HOOK = """
window.__cap = [];
(function(){
  function keep(u){ return u && (u.indexOf('5d.5ka.ru')>=0 || u.indexOf('/api/orders')>=0 || u.indexOf('/api/catalog')>=0); }
  function dump(h){
    var o = {};
    try {
      if (h && typeof h.forEach === 'function') { h.forEach(function(v,k){ o[k]=v; }); }
      else if (h) { for (var k in h) { o[k]=h[k]; } }
    } catch(e){}
    return o;
  }
  var of = window.fetch;
  window.fetch = function(input, init){
    try {
      var u = (typeof input === 'string') ? input : (input && input.url) || '';
      if (keep(u)) { window.__cap.push({u:u, h:dump((init && init.headers) || (input && input.headers))}); }
    } catch(e){}
    return of.apply(this, arguments);
  };
  var xo = XMLHttpRequest.prototype.open, xs = XMLHttpRequest.prototype.setRequestHeader, xd = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m,u){ this.__u = u; this.__h = {}; return xo.apply(this, arguments); };
  XMLHttpRequest.prototype.setRequestHeader = function(k,v){ try { this.__h = this.__h || {}; this.__h[k]=v; } catch(e){} return xs.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function(){ try { if (keep(this.__u)) window.__cap.push({u:this.__u, h:this.__h||{}}); } catch(e){} return xd.apply(this, arguments); };
})();
"""


def show(n, r):
    s = r.get("s") if isinstance(r, dict) else None
    print(("✅" if s == 200 else "❌"), n, "| status =", s, "|", str(r.get("t"))[:200].replace("\n", " "), flush=True)
    return s == 200


def _probe(p):
    r = p.evaluate(JS, {"u": CAT})
    return bool(r and r.get("s") == 200)


def _mature(p):
    if _probe(p):
        print("✅ каталог 200", flush=True)
        return True
    for _ in range(2):
        try:
            p.goto(CAT, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        time.sleep(15)
        if _probe(p):
            return True
        try:
            p.goto(HOME, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            pass
        time.sleep(25)
    return False


def main():
    db.init_schema()
    bm = BrowserManager()
    try:
        bm.start()
        p = bm.page
        time.sleep(15)
        if not _mature(p):
            print("❌ сессия не дозрела", flush=True)
            return

        p.add_init_script(HOOK)
        try:
            p.goto(HOME, wait_until="domcontentloaded", timeout=60000)
        except Exception:
            pass
        print("⏳ 30 сек: сайт сам делает запросы, снимаем заголовки…", flush=True)
        time.sleep(30)
        cap = p.evaluate("window.__cap || []") or []
        print(f"📡 Перехвачено запросов: {len(cap)}", flush=True)

        sets, seen = [], set()
        for e in cap:
            h = {k: v for k, v in (e.get("h") or {}).items()
                 if k.lower().startswith("x-") or k.lower() in ("authorization", "x-capabilities")}
            if not h:
                continue
            key = json.dumps(h, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            sets.append((e.get("u", "")[:90], h))
        for u, h in sets[:5]:
            print("   ", u, "->", json.dumps(h, ensure_ascii=False)[:400], flush=True)
        if not sets:
            print("❌ заголовки не перехвачены", flush=True)
            return

        for u, h in sets[:5]:
            hh = {k: v for k, v in h.items() if k.lower() not in ("content-type", "content-length", "host")}
            r = p.evaluate(JS, {"u": STORES, "h": hh})
            if show(f"заголовки сайта ({u[:40]})", r):
                db.sset("geo_url", STORES)
                db.sset("geo_method", "GET")
                db.sset("geo_headers", json.dumps(hh))
                db.sset("geo_body", "")
                print("   ^^^ РАБОЧИЙ ЗАПРОС СПИСКА сохранён", flush=True)
                return
    finally:
        bm.stop()
        print("=== probe9 завершён ===", flush=True)


if __name__ == "__main__":
    main()
