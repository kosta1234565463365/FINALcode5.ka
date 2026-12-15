# scripts/fix_dedup.py v1.0 — дедуп по цене без временного окна + чистка накопленных дублей
import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
P = ROOT / "collector" / "magnit_daemon.py"

MARK = "Дедуп по ЦЕНЕ"
NEW = '''def write_items(c, code, items, now, window):
    """Дедуп по ЦЕНЕ без временного окна: те же regular+price → UPDATE ts/stock, строку не плодим.
    window оставлен в сигнатуре для совместимости с вызовом."""
    ins, skip, susp, edible = 0, 0, 0, 0
    for x in items:
        if not x["plu"] or x["price"] is None:
            continue
        stock = x["stock"]
        bad = 1 if isinstance(stock, (int, float)) and stock > STOCK_SUSPECT else 0
        susp += bad
        f = food.classify(x["name"])
        if f == 1:
            edible += 1
        reg = x["old_price"]
        price = x["price"]
        last = c.execute("""SELECT id, regular, price FROM prices
            WHERE store_id=? AND plu=? AND source='api'
            ORDER BY ts DESC, id DESC LIMIT 1""", (code, x["plu"])).fetchone()
        same = False
        if last is not None and last["price"] is not None:
            price_eq = abs(last["price"] - price) < 0.01
            if last["regular"] is None and reg is None:
                reg_eq = True
            elif last["regular"] is not None and reg is not None:
                reg_eq = abs(last["regular"] - reg) < 0.01
            else:
                reg_eq = False
            same = price_eq and reg_eq
        upsert_product(c, x["plu"], x["name"], now, x.get("img_url", ""))
        if same:
            c.execute("""UPDATE prices SET ts=?, stock=?, stock_suspect=?, in_food=?
                         WHERE id=?""", (now, stock, bad, f, last["id"]))
            skip += 1
            continue
        c.execute("""INSERT INTO prices
            (store_id, plu, regular, price, discount_pct, stock, source, promo_type,
             ts, stock_suspect, in_food)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (code, x["plu"], reg, price, x["discount_pct"],
                   stock, "api", "card" if x["card_only"] else "promo", now, bad, f))
        ins += 1
    return ins, skip, susp, edible

'''


def patch():
    if not P.exists():
        print("❌ collector/magnit_daemon.py не найден"); sys.exit(1)
    s = P.read_text(encoding="utf-8")
    if MARK in s:
        print("✅ дедуп уже исправлен")
        return
    pat = re.compile(r"def write_items\(c, code, items, now, window\):.*?(?=\ndef update_status\()", re.S)
    found = pat.findall(s)
    if len(found) != 1:
        print(f"❌ границ функции найдено {len(found)}, ожидалась 1")
        print("   пришли: sed -n '155,195p' collector/magnit_daemon.py")
        sys.exit(1)
    shutil.copy(P, str(P) + ".bak_dedup")
    P.write_text(pat.sub(NEW, s, count=1), encoding="utf-8")
    print("✅ write_items: дедуп по цене, UPDATE вместо INSERT, upsert_product всегда")
    print(f"   бэкап: {P.name}.bak_dedup")


def purge(apply):
    from core import db
    c = db.get_conn()
    total = c.execute("SELECT COUNT(*) c FROM prices WHERE source='api'").fetchone()["c"]
    c.execute("CREATE TEMP TABLE IF NOT EXISTS _k(id INTEGER PRIMARY KEY)")
    c.execute("DELETE FROM _k")
    c.execute("""INSERT INTO _k SELECT MAX(id) FROM prices
                 WHERE source='api' GROUP BY store_id, plu, regular, price""")
    keep = c.execute("SELECT COUNT(*) c FROM _k").fetchone()["c"]
    print(f"\napi-строк: {total:,} | уникальных (пара+цена): {keep:,}")
    print(f"дублей к удалению: {total - keep:,} ({(total-keep)/max(1,total)*100:.0f}%)")
    print("последняя строка каждой пары сохраняется автоматически")
    if not apply:
        print("режим DRY-RUN — для чистки: --purge")
        c.close(); return
    import time
    t0 = time.time()
    c.execute("""DELETE FROM prices WHERE source='api' AND id NOT IN (SELECT id FROM _k)""")
    c.commit()
    left = c.execute("SELECT COUNT(*) c FROM prices WHERE source='api'").fetchone()["c"]
    print(f"✅ удалено {total-left:,} за {time.time()-t0:.0f} с | осталось {left:,}")
    c.execute("DROP TABLE IF EXISTS _k")
    c.close()
    print("для сжатия файла: venv/bin/python scripts/retention_db.py --apply --vacuum")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--purge-dry", action="store_true", help="показать дубли, не удалять")
    ap.add_argument("--purge", action="store_true", help="удалить накопленные дубли")
    a = ap.parse_args()
    if a.purge_dry:
        purge(False)
    elif a.purge:
        patch()
        purge(True)
    else:
        patch()
