# collector/magnit_report.py v1.0 — отчёт владельца: топ еды + готовность антифейка
from __future__ import annotations

import argparse
import os
import sqlite3
import time

DB = os.environ.get("DB_PATH", "/opt/5ka_bot/5ka_data.db")
NET = "magnit"


def conn():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def readiness(c):
    print("\n── ГОТОВНОСТЬ АНТИФЕЙКА ──", flush=True)
    r = c.execute("""SELECT MIN(p.ts) a, MAX(p.ts) b, COUNT(*) n
                     FROM prices p JOIN stores s ON s.store_id=p.store_id
                     WHERE s.network=?""", (NET,)).fetchone()
    if not r["n"]:
        print("истории нет", flush=True)
        return
    days = (r["b"] - r["a"]) / 86400.0
    print(f"строк истории: {r['n']}", flush=True)
    print(f"первая запись: {time.strftime('%d.%m %H:%M', time.localtime(r['a']))}", flush=True)
    print(f"глубина истории: {days:.2f} суток", flush=True)
    q = """SELECT d, COUNT(*) cnt FROM (
             SELECT p.plu, COUNT(DISTINCT p.ts/86400) d
             FROM prices p JOIN stores s ON s.store_id=p.store_id
             WHERE s.network=? GROUP BY p.plu) GROUP BY d ORDER BY d"""
    dist = dict(c.execute(q, (NET,)).fetchall())
    print("товаров по числу суток наблюдения:", dist, flush=True)
    ge7 = sum(v for k, v in dist.items() if k >= 7)
    ge21 = sum(v for k, v in dist.items() if k >= 21)
    print(f"готовы к 7-дневной стабильности: {ge7}", flush=True)
    print(f"готовы к p80 за 21 день: {ge21}", flush=True)
    need7 = max(0.0, 7 - days)
    need21 = max(0.0, 21 - days)
    print(f"до 7 суток осталось: {need7:.1f} | до 21 суток: {need21:.1f}", flush=True)
    if ge7 == 0:
        print("⚠️ пользователям отдавать НЕЛЬЗЯ — базлайнов нет", flush=True)
    else:
        print("часть товаров уже можно проверять антифейком", flush=True)


def report(c, a):
    where = ["s.network=?", "p.discount_pct>=?"]
    args = [NET, a.min_pct]
    if a.food_only:
        where.append("p.in_food=1")
    if not a.allow_suspect:
        where.append("COALESCE(p.stock_suspect,0)=0")
    if a.city:
        where.append("s.city=?")
        args.append(a.city)
    if a.district:
        where.append("s.district=?")
        args.append(a.district)
    if a.max_stock:
        where.append("(p.stock IS NULL OR p.stock<=?)")
        args.append(a.max_stock)
    w = " AND ".join(where)

    excluded = c.execute(f"""SELECT COUNT(*) FROM prices p
        JOIN stores s ON s.store_id=p.store_id
        WHERE s.network=? AND COALESCE(p.stock_suspect,0)=1""", (NET,)).fetchone()[0]

    q = f"""WITH last AS (
              SELECT store_id, plu, MAX(ts) mts FROM prices GROUP BY store_id, plu)
            SELECT p.store_id, p.plu, p.price, p.regular, p.discount_pct, p.stock,
                   p.promo_type, p.ts, pr.name, s.city, s.district, s.address, s.store_type
            FROM prices p
            JOIN last l ON l.store_id=p.store_id AND l.plu=p.plu AND l.mts=p.ts
            JOIN stores s ON s.store_id=p.store_id
            LEFT JOIN products pr ON pr.plu=p.plu
            WHERE {w}
            ORDER BY p.discount_pct DESC, p.price ASC
            LIMIT ?"""
    rows = c.execute(q, args + [a.limit]).fetchall()

    lines = []
    head = (f"МАГНИТ · ТОП-{a.limit} продуктовых скидок ≥{a.min_pct}%"
            f"{' · ' + a.city if a.city else ''}"
            f"{' · ' + a.district if a.district else ''}")
    lines.append(head)
    lines.append(f"отсечено складских выбросов: {excluded}")
    lines.append("")
    if not rows:
        lines.append("подходящих позиций нет")
    for i, r in enumerate(rows, 1):
        stock = "нет данных" if r["stock"] is None else f"{int(r['stock'])} шт"
        card = " [по карте]" if r["promo_type"] == "card" else ""
        loc = r["district"] or r["city"]
        lines.append(
            f"{i:>2}. -{r['discount_pct']}%  {r['price']}₽ вместо {r['regular']}₽{card}\n"
            f"    {r['name']}\n"
            f"    {loc} · {r['address'] or 'адрес не указан'}\n"
            f"    магазин {r['store_id']} [{r['store_type']}] · остаток {stock}")
    txt = "\n".join(lines)
    print("\n" + txt, flush=True)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(txt + "\n")
        print(f"\nсохранено: {a.out}", flush=True)

    print("\n── РАЗРЕЗ ПО ГОРОДАМ ──", flush=True)
    q2 = f"""WITH last AS (
               SELECT store_id, plu, MAX(ts) mts FROM prices GROUP BY store_id, plu)
             SELECT s.city, COUNT(*) n, COUNT(DISTINCT p.store_id) stores,
                    MAX(p.discount_pct) best
             FROM prices p
             JOIN last l ON l.store_id=p.store_id AND l.plu=p.plu AND l.mts=p.ts
             JOIN stores s ON s.store_id=p.store_id
             WHERE {w} GROUP BY s.city ORDER BY n DESC"""
    for r in c.execute(q2, args):
        print(f"   {r['city']}: позиций={r['n']} магазинов={r['stores']} "
              f"лучшая=-{r['best']}%", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--city", default="")
    p.add_argument("--district", default="")
    p.add_argument("--min-pct", dest="min_pct", type=int, default=50)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--max-stock", dest="max_stock", type=int, default=500)
    p.add_argument("--all-goods", dest="food_only", action="store_false", default=True)
    p.add_argument("--allow-suspect", dest="allow_suspect", action="store_true")
    p.add_argument("--out", default="")
    p.add_argument("--readiness-only", dest="readiness_only", action="store_true")
    a = p.parse_args()
    print("=== MAGNIT REPORT v1.0 (только для владельца) ===", flush=True)
    c = conn()
    if not a.readiness_only:
        report(c, a)
    readiness(c)
    c.close()


if __name__ == "__main__":
    main()
