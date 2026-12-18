# scripts/fill_images.py v1.0 — дозаполнение img_url и badges у товаров без картинок через API Магнита
from __future__ import annotations

import json
import os
import random
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DB = os.environ.get("DB_PATH", str(ROOT / "5ka_data.db"))

import magnit_api


def main() -> None:
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        c.execute("ALTER TABLE products ADD COLUMN badges TEXT DEFAULT ''")
        c.commit()
        print("column badges added", flush=True)
    except sqlite3.OperationalError:
        pass

    rows = c.execute("""
        WITH mg AS (SELECT p.plu, p.store_id, MAX(p.ts) mts FROM prices p
                    JOIN stores st ON st.store_id=p.store_id
                    WHERE st.network='magnit' GROUP BY p.plu)
        SELECT pr.plu, pr.name, mg.store_id, st.store_type
        FROM products pr JOIN mg ON mg.plu=pr.plu
        JOIN stores st ON st.store_id=mg.store_id
        WHERE pr.img_url IS NULL OR pr.img_url=''
        ORDER BY mg.mts DESC""").fetchall()
    print(f"missing images (mg): {len(rows)}", flush=True)

    ok = fail = 0
    for i, r in enumerate(rows, 1):
        plu, sid = str(r["plu"]), str(r["store_id"])
        try:
            it = magnit_api.product(plu, sid, store_type=r["store_type"] or "MM")
        except Exception as e:
            it = None
            print(f"err {plu}: {e}", flush=True)
        if it and it.get("img_url"):
            badges = [b for b in (it.get("badges") or []) if b and len(b) <= 24][:4]
            c.execute("UPDATE products SET img_url=?, badges=? WHERE plu=?",
                      (it["img_url"], json.dumps(badges, ensure_ascii=False), plu))
            ok += 1
            if ok % 20 == 0:
                c.commit()
                print(f"{i}/{len(rows)} filled={ok} fail={fail}", flush=True)
        else:
            fail += 1
        time.sleep(random.uniform(1.0, 1.6))
    c.commit()
    left = c.execute("SELECT COUNT(*) FROM products WHERE img_url IS NULL OR img_url=''").fetchone()[0]
    print(f"DONE filled={ok} fail={fail} still_missing={left}", flush=True)
    c.close()


if __name__ == "__main__":
    main()