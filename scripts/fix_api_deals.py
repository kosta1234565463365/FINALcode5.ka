# scripts/fix_api_deals.py v1.0 — санити остатков в ленте + история только по возвращённым парам
import shutil
import sys
from pathlib import Path

P = Path(__file__).resolve().parent.parent / "webapp" / "api.py"
if not P.exists():
    print("❌ webapp/api.py не найден"); sys.exit(1)
s = P.read_text(encoding="utf-8")
orig = s
done, skipped = [], []

# ── 1. санити: остаток > 0 и без складских выбросов ──
A1 = "        WHERE p.store_id IN ({ph}) AND p.regular > p.price AND p.price > 0\n"
B1 = ("        WHERE p.store_id IN ({ph}) AND p.regular > p.price AND p.price > 0\n"
      "          AND p.stock > 0 AND COALESCE(p.stock_suspect,0)=0\n")
if B1 in s:
    skipped.append("санити остатков")
elif A1 in s:
    s = s.replace(A1, B1, 1); done.append("санити остатков")
else:
    print("❌ якорь WHERE не найден — пришли sed -n '301,320p' webapp/api.py"); sys.exit(1)

# ── 2. история только по возвращённым парам (temp-таблица + JOIN) ──
A2 = ('    hrows = c.execute(f"""SELECT store_id, plu, price, regular, ts FROM prices\n'
      '        WHERE store_id IN ({ph}) AND ts>=? ORDER BY ts ASC""", (*sids, since)).fetchall()\n')
B2 = ('    c.execute("CREATE TEMP TABLE IF NOT EXISTS _dpairs(store_id TEXT, plu TEXT)")\n'
      '    c.execute("DELETE FROM _dpairs")\n'
      '    c.executemany("INSERT INTO _dpairs VALUES(?,?)", list(pairs))\n'
      '    c.execute("CREATE INDEX IF NOT EXISTS _dpidx ON _dpairs(store_id,plu)")\n'
      '    hrows = c.execute("""SELECT p.store_id, p.plu, p.price, p.regular, p.ts FROM prices p\n'
      '        JOIN _dpairs d ON d.store_id=p.store_id AND d.plu=p.plu\n'
      '        WHERE p.ts>=? ORDER BY p.ts ASC""", (since,)).fetchall()\n')
if B2 in s:
    skipped.append("история по парам")
elif A2 in s:
    s = s.replace(A2, B2, 1); done.append("история по парам")
else:
    print("❌ якорь истории не найден — пришли sed -n '320,332p' webapp/api.py"); sys.exit(1)

for x in skipped:
    print(f"✅ уже исправлено: {x}")
if not done:
    print("нечего менять"); sys.exit(0)

shutil.copy(P, str(P) + ".bak_deals")
P.write_text(s, encoding="utf-8")
print(f"✅ применено: {', '.join(done)}")
print(f"   бэкап: {P.name}.bak_deals  ({len(orig)} → {len(s)} байт)")
