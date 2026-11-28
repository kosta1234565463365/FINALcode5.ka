# sim/cleanup.py v1.0 CANON — очистка симуляций в 1 клик
from core import db

def clean():
    c = db.get_conn()
    n = 0
    for tbl, where in (("prices", "source='sim'"), ("deals", "store_id='SIM01'"),
                       ("notifications", "store_id='SIM01'"), ("radar", "query LIKE '%sim%'")):
        cur = c.execute(f"DELETE FROM {tbl} WHERE {where}")
        n += cur.rowcount
    c.execute("DELETE FROM store_status_history WHERE store_id='SIM01'")
    c.execute("DELETE FROM stores WHERE store_id='SIM01'")
    c.commit(); c.close()
    return n
