# sim/store_status.py v1.0 CANON — виртуальная точка [SIM-01], все переходы статусов
from core import db

def ensure():
    if not db.get_store("SIM01"):
        db.upsert_store("SIM01", "SIM01", "Москва", "ул. Тестовая, 1", 37.6, 55.7)
    return db.get_store("SIM01")

def trigger(kind):
    s = ensure(); sid = s["store_id"]
    if kind == "alarm":
        db.set_store_status(sid, "alarm", "sim", None, "симуляция: 2 таймаута подряд")
    elif kind == "empty":
        db.set_store_status(sid, "broken", "sim", None, "симуляция: HTTP 200 + пустой каталог")
    elif kind == "bad":
        db.set_store_status(sid, "broken", "sim", None, "симуляция: битые цены")
    elif kind == "tsd":
        db.set_store_status(sid, "broken", "sim", None, "симуляция: ТСД >=20%")
        db.add_alert(f"📉 {sid}: симуляция брака ТСД >=20%", "warn", sid)
    elif kind == "sub":
        cur = s["status"]
        db.set_store_status(sid, "expected" if cur == "active" else "active", "sim", None, "симуляция: отписка/подписка")
    return db.get_store(sid)["status"]
