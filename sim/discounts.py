# sim/discounts.py v1.0 CANON — 5 сценариев испытаний, всё is_sim, только сим-пользователи
from core import db

def sim_users():
    c = db.get_conn(); rs = c.execute("SELECT user_id FROM staff WHERE role='sim' AND is_active=1").fetchall(); c.close()
    return [r["user_id"] for r in rs]

def _push(uid, sid, plu, name, reg, price, pct, stock, tag, kind):
    db.push_notification(uid, sid, "SIM-магазин, ул. Тестовая, 1", plu, name, reg, price, pct, stock, 0, "", tag, kind)

def _store():
    s = db.get_store("SIM01")
    if not s:
        db.upsert_store("SIM01", "SIM01", "Москва", "ул. Тестовая, 1", 37.6, 55.7)
    return "SIM01"

def scenario_wave():
    sid = _store(); n = 0
    for i in range(9):
        plu = f"90000{i}"; reg = 100 + i * 30; price = round(reg * (1 - (35 + i * 6) / 100))
        db.record_price(sid, plu, f"SIM товар {i}", reg, price, 10, source="sim", promo_type="SIM")
        db.upsert_deal(sid, plu, price, reg, 10, "SIM")
        for u in sim_users(): _push(u, sid, plu, f"SIM товар {i}", reg, price, 35 + i * 6, 10, f"🔥 СКИДКА -{35 + i * 6}%", "deal")
        n += 1
    return n

def scenario_hidden():
    sid = _store(); plu = "910001"
    db.record_price(sid, plu, "Кофе Lavazza SIM", 499, 49, 5, source="sim")
    db.set_baseline(sid, plu, 499, "stable_7d")
    db.record_price(sid, plu, "Кофе Lavazza SIM", 49, 49, 5, source="sim")
    for u in sim_users(): _push(u, sid, plu, "Кофе Lavazza SIM", 499, 49, 90, 5, "⚡️ СКРЫТЫЙ ОБВАЛ (-90%)", "hidden")

def scenario_radar():
    sid = _store(); plu = "910002"
    db.record_price(sid, plu, "Сыр Российский SIM", 200, 170, 2, source="sim")
    for u in sim_users():
        db.add_radar(u, "сыр российский sim")
        _push(u, sid, plu, "Сыр Российский SIM", 200, 170, 15, 2, "🎯 РАДАР (-15%)", "deal")
    db.record_price(sid, plu, "Сыр Российский SIM", 200, 170, 14, source="sim")
    for u in sim_users(): _push(u, sid, plu, "Сыр Российский SIM", 170, 170, 0, 14, "📦 ПОПОЛНЕНИЕ ОСТАТКА! было 2 → стало 14", "restock")

def scenario_break():
    sid = _store()
    db.set_store_status(sid, "broken", "sim", None, "симуляция: 2 сбоя подряд")
    db.add_alert(f"💥 {sid}: симуляция поломки (автолечение проверяется)", "warn", sid)
