# scripts/fix_api_scope.py v1.0 — свои магазины не вытесняются чужими 99%
import shutil
import sys
from pathlib import Path

P = Path(__file__).resolve().parent.parent / "webapp" / "api.py"
if not P.exists():
    print("❌ webapp/api.py не найден"); sys.exit(1)
s = P.read_text(encoding="utf-8")
orig = s

A = ("        scan_ids = sorted(ids | sel_set)\n"
     "        deals = build_deals(c, scan_ids, BOOT_DEALS)\n")

B = ("        scan_ids = sorted(ids | sel_set)\n"
     "        # свои точки: квота на магазин, чтобы чужие 99% не вытеснили мой магазин\n"
     "        mine = []\n"
     "        for _sid in sorted(sel_set):\n"
     "            mine += build_deals(c, [_sid], 60)\n"
     "        mine.sort(key=lambda d: -d[\"pct\"])\n"
     "        mine = mine[:BOOT_DEALS // 2]\n"
     "        seen = {(d[\"store\"], d[\"plu\"]) for d in mine}\n"
     "        room = max(0, BOOT_DEALS - len(mine))\n"
     "        city = build_deals(c, scan_ids, BOOT_DEALS) if room else []\n"
     "        deals = mine + [d for d in city if (d[\"store\"], d[\"plu\"]) not in seen][:room]\n"
     "        for _i, _d in enumerate(deals, 1):\n"
     "            _d[\"id\"] = f\"d{_i}\"\n")

if B in s:
    print("✅ уже исправлено: приоритет своих магазинов"); sys.exit(0)
if A not in s:
    print("❌ якорь bootstrap не найден — пришли sed -n '478,492p' webapp/api.py")
    sys.exit(1)

s = s.replace(A, B, 1)
shutil.copy(P, str(P) + ".bak_scope")
P.write_text(s, encoding="utf-8")
print("✅ применено: свои магазины идут первыми, город добирает остаток")
print(f"   бэкап: {P.name}.bak_scope  ({len(orig)} → {len(s)} байт)")
