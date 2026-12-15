# core/db.py v3.0 CANON — все таблицы §18 + совместимость с v2.1
import sqlite3, json
from datetime import datetime, timezone, timedelta
from core.config import DB_PATH, MSK, DEFAULT_CATS

def now_ts() -> int: return int(datetime.now(MSK).timestamp())

def get_conn(timeout: int = 30) -> sqlite3.Connection:
    c = sqlite3.connect(str(DB_PATH), timeout=timeout)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL;")
    c.execute("PRAGMA foreign_keys=ON;")
    c.execute("PRAGMA synchronous=NORMAL;")
    c.execute("PRAGMA busy_timeout=5000;")
    return c

MIGRATIONS = [
 ("users","seeker_pct","INTEGER DEFAULT 50"), ("users","radar_pct","INTEGER DEFAULT 5"),
 ("users","cats_on","TEXT DEFAULT ''"), ("users","is_mute","INTEGER DEFAULT 0"),
 ("users","blocked","INTEGER DEFAULT 0"), ("users","balance","INTEGER DEFAULT 0"),
 ("users","tariff_version","INTEGER DEFAULT 0"), ("users","ref_by","INTEGER DEFAULT NULL"),
 ("users","last_stores_change","INTEGER DEFAULT 0"),
 ("stores","chronic_count","INTEGER DEFAULT 0"), ("stores","district","TEXT DEFAULT ''"),
 ("stores","last_ping","INTEGER DEFAULT 0"), ("stores","pause_prev","TEXT DEFAULT ''"),
 ("staff","on_shift","INTEGER DEFAULT 0"), ("staff","fail_count","INTEGER DEFAULT 0"),
 ("staff","comp_used","INTEGER DEFAULT 0"), ("staff","shift_start","INTEGER DEFAULT 0"),
 ("radar","enabled","INTEGER DEFAULT 1"), ("radar","plu","TEXT DEFAULT ''"),
 ("notifications","kind","TEXT DEFAULT 'deal'"),
 ("access_codes","created_at","INTEGER DEFAULT 0"),
 ("payments","receipt_url","TEXT DEFAULT ''"), ("payments","tariff_version","INTEGER DEFAULT 0"),
 ("subscriptions","tariff_version","INTEGER DEFAULT 0"),
 ("tariffs","options","TEXT DEFAULT '{}'"),
 ("tickets","first_reply_at","INTEGER DEFAULT NULL"),
 ("owner_alerts","critical","INTEGER DEFAULT 0"), ("owner_alerts","last_repeat","INTEGER DEFAULT 0"),
]

def init_schema() -> None:
    c = get_conn(); x = c.cursor()
    x.execute("""CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', full_name TEXT DEFAULT '',
        role TEXT DEFAULT 'user', city TEXT DEFAULT 'Москва', threshold_pct INTEGER DEFAULT 50,
        max_price REAL DEFAULT 0, stop_words TEXT DEFAULT '', off_cats TEXT DEFAULT '',
        created_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL, active_until INTEGER DEFAULT 0,
        tariff_id INTEGER DEFAULT NULL, referral_by INTEGER DEFAULT NULL,
        is_muted INTEGER DEFAULT 0, panel_msg_id INTEGER DEFAULT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS staff (
        user_id INTEGER PRIMARY KEY, role TEXT NOT NULL, full_name TEXT DEFAULT '',
        username TEXT DEFAULT '', is_active INTEGER DEFAULT 1, added_by INTEGER DEFAULT NULL,
        added_at INTEGER NOT NULL, last_action_at INTEGER DEFAULT 0);""")
    x.execute("""CREATE TABLE IF NOT EXISTS stores (
        store_id TEXT PRIMARY KEY, sap_code TEXT, network TEXT DEFAULT 'pyaterochka',
        city TEXT NOT NULL, district TEXT DEFAULT '', address TEXT NOT NULL,
        lon REAL NOT NULL, lat REAL NOT NULL, status TEXT DEFAULT 'expected',
        prev_status TEXT DEFAULT NULL, last_seen_at INTEGER DEFAULT 0,
        empty_streak INTEGER DEFAULT 0, last_error TEXT DEFAULT '', created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS store_status_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, store_id TEXT NOT NULL, from_status TEXT,
        to_status TEXT NOT NULL, reason TEXT DEFAULT '', actor_type TEXT,
        actor_id INTEGER DEFAULT NULL, ts INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS user_stores (
        user_id INTEGER NOT NULL, store_id TEXT NOT NULL, priority INTEGER DEFAULT 0,
        PRIMARY KEY(user_id, store_id));""")
    x.execute("""CREATE TABLE IF NOT EXISTS radar (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, query TEXT NOT NULL,
        UNIQUE(user_id, query));""")
    x.execute("""CREATE TABLE IF NOT EXISTS products (
        plu TEXT PRIMARY KEY, barcode TEXT DEFAULT '', name TEXT NOT NULL,
        category_id TEXT DEFAULT '', category_name TEXT DEFAULT '', img_url TEXT DEFAULT '',
        first_seen_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS prices (
        id INTEGER PRIMARY KEY AUTOINCREMENT, store_id TEXT NOT NULL, plu TEXT NOT NULL,
        regular REAL NOT NULL, price REAL NOT NULL, discount_pct REAL DEFAULT 0,
        stock REAL DEFAULT 0, source TEXT, promo_type TEXT DEFAULT '', ts INTEGER NOT NULL);""")
    x.execute("CREATE INDEX IF NOT EXISTS idx_prices_store_plu_ts ON prices(store_id,plu,ts);")
    x.execute("CREATE INDEX IF NOT EXISTS idx_prices_ts ON prices(ts);")
    x.execute("""CREATE TABLE IF NOT EXISTS baselines (
        store_id TEXT NOT NULL, plu TEXT NOT NULL, baseline_price REAL NOT NULL,
        method TEXT, calculated_at INTEGER NOT NULL, PRIMARY KEY(store_id, plu));""")
    x.execute("""CREATE TABLE IF NOT EXISTS deals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, store_id TEXT NOT NULL, plu TEXT NOT NULL,
        status TEXT DEFAULT 'active', price REAL, regular REAL, stock REAL DEFAULT 0,
        promo_type TEXT DEFAULT '', first_ts INTEGER, last_ts INTEGER,
        UNIQUE(store_id, plu));""")
    x.execute("""CREATE TABLE IF NOT EXISTS active_alerts (
        user_id INTEGER NOT NULL, store_id TEXT NOT NULL, plu TEXT NOT NULL,
        price REAL, ts INTEGER NOT NULL, PRIMARY KEY(user_id, store_id, plu));""")
    x.execute("""CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, store_id TEXT NOT NULL,
        addr TEXT DEFAULT '', plu TEXT NOT NULL, name TEXT NOT NULL, reg REAL, price REAL,
        pct INTEGER, stock REAL, silent INTEGER DEFAULT 0, sent INTEGER DEFAULT 0,
        img_url TEXT DEFAULT '', tag TEXT DEFAULT '', created_at INTEGER NOT NULL);""")
    x.execute("CREATE INDEX IF NOT EXISTS idx_notif_sent ON notifications(sent, id);")
    x.execute("""CREATE TABLE IF NOT EXISTS message_map (
        user_id INTEGER NOT NULL, store_id TEXT NOT NULL, plu TEXT NOT NULL,
        kind TEXT NOT NULL, msg_id INTEGER NOT NULL, ts INTEGER NOT NULL,
        PRIMARY KEY(user_id, store_id, plu, kind));""")
    x.execute("""CREATE TABLE IF NOT EXISTS tariffs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, price_rub INTEGER NOT NULL,
        duration_days INTEGER NOT NULL, max_stores INTEGER NOT NULL, max_radars INTEGER NOT NULL,
        is_active INTEGER DEFAULT 1, version INTEGER DEFAULT 1, created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tariff_id INTEGER NOT NULL,
        starts_at INTEGER NOT NULL, ends_at INTEGER NOT NULL, status TEXT, created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, tariff_id INTEGER NOT NULL,
        amount_rub INTEGER NOT NULL, payment_method TEXT DEFAULT '', payment_id TEXT DEFAULT '',
        status TEXT, confirmed_by INTEGER DEFAULT NULL, confirmed_at INTEGER DEFAULT NULL, created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS refunds (
        id INTEGER PRIMARY KEY AUTOINCREMENT, payment_id INTEGER NOT NULL, refund_type TEXT,
        amount_rub INTEGER NOT NULL, initiated_by INTEGER NOT NULL, approved_by INTEGER DEFAULT NULL,
        executed_by INTEGER DEFAULT NULL, status TEXT, reason TEXT DEFAULT '', created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS balance_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount INTEGER NOT NULL,
        op_type TEXT, ref_id INTEGER DEFAULT NULL, description TEXT DEFAULT '', ts INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS referrals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER NOT NULL, referred_id INTEGER NOT NULL UNIQUE,
        bonus_rub INTEGER DEFAULT 30, bonus_granted_at INTEGER DEFAULT NULL, bonus_revoked_at INTEGER DEFAULT NULL,
        created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, assigned_to INTEGER DEFAULT NULL,
        closed_by INTEGER DEFAULT NULL, status TEXT, rating INTEGER DEFAULT NULL, rating_comment TEXT DEFAULT '',
        created_at INTEGER NOT NULL, closed_at INTEGER DEFAULT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS ticket_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL, sender_type TEXT,
        sender_id INTEGER DEFAULT NULL, text TEXT NOT NULL, ts INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS user_errors (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, store_id TEXT DEFAULT '',
        plu TEXT DEFAULT '', name TEXT DEFAULT '', text TEXT DEFAULT '', source TEXT DEFAULT 'user',
        status TEXT DEFAULT 'open', assigned_to INTEGER DEFAULT NULL,
        created_at INTEGER NOT NULL, resolved_at INTEGER DEFAULT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS tester_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, tester_id INTEGER NOT NULL, store_id TEXT NOT NULL,
        started_at INTEGER NOT NULL, finished_at INTEGER DEFAULT NULL, total_items INTEGER DEFAULT 0,
        errors_found INTEGER DEFAULT 0, finalized INTEGER DEFAULT 0);""")
    x.execute("""CREATE TABLE IF NOT EXISTS tester_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL, plu TEXT NOT NULL,
        api_price REAL, tsd_price REAL DEFAULT NULL, paper_price REAL DEFAULT NULL, api_stock REAL,
        real_stock REAL DEFAULT NULL, promo_type TEXT DEFAULT '', photo_msg_id INTEGER DEFAULT NULL, ts INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS tester_assignments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_type TEXT, source_id INTEGER DEFAULT NULL, store_id TEXT NOT NULL,
        assigned_to INTEGER NOT NULL, assigned_by INTEGER NOT NULL, status TEXT, sla_deadline INTEGER NOT NULL,
        created_at INTEGER NOT NULL, finished_at INTEGER DEFAULT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS access_codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, store_id TEXT NOT NULL, action TEXT,
        generated_for INTEGER NOT NULL, expires_at INTEGER NOT NULL, used INTEGER DEFAULT 0,
        used_by INTEGER DEFAULT NULL, used_at INTEGER DEFAULT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS code_bans (
        user_id INTEGER PRIMARY KEY, until_ts INTEGER NOT NULL, reason TEXT DEFAULT '');""")
    x.execute("""CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, actor_id INTEGER DEFAULT NULL,
        actor_role TEXT DEFAULT '', actor_name TEXT DEFAULT '', action TEXT NOT NULL, object_type TEXT DEFAULT '',
        object_id TEXT DEFAULT '', before_json TEXT DEFAULT '{}', after_json TEXT DEFAULT '{}', source TEXT DEFAULT 'system');""")
    x.execute("""CREATE TABLE IF NOT EXISTS task_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT, priority INTEGER NOT NULL, task_type TEXT NOT NULL,
        payload_json TEXT DEFAULT '{}', status TEXT, created_at INTEGER NOT NULL,
        started_at INTEGER DEFAULT NULL, finished_at INTEGER DEFAULT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS wave_schedule (
        id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, wave_number INTEGER NOT NULL,
        base_time TEXT NOT NULL, actual_time TEXT NOT NULL, executed INTEGER DEFAULT 0, UNIQUE(date,wave_number));""")
    x.execute("""CREATE TABLE IF NOT EXISTS wave_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, wave_number INTEGER NOT NULL, started_at INTEGER NOT NULL,
        finished_at INTEGER DEFAULT NULL, stores_scanned INTEGER DEFAULT 0, products_found INTEGER DEFAULT 0, status TEXT DEFAULT 'running');""")
    x.execute("""CREATE TABLE IF NOT EXISTS channel_config (
        id INTEGER PRIMARY KEY CHECK(id=1), channel_id INTEGER DEFAULT NULL, channel_username TEXT DEFAULT '',
        is_active INTEGER DEFAULT 0, bound_at INTEGER DEFAULT NULL);""")
    x.execute("INSERT OR IGNORE INTO channel_config (id) VALUES (1);")
    x.execute("""CREATE TABLE IF NOT EXISTS posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, channel_message_id INTEGER DEFAULT NULL, style TEXT DEFAULT 'expert',
        text TEXT NOT NULL, media_url TEXT DEFAULT '', button_text TEXT DEFAULT '', button_url TEXT DEFAULT '',
        utm_tag TEXT DEFAULT '', status TEXT, scheduled_at INTEGER DEFAULT NULL, published_at INTEGER DEFAULT NULL,
        author_id INTEGER NOT NULL, created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS post_clicks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL, user_id INTEGER NOT NULL, clicked_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS bot_texts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, template_key TEXT NOT NULL UNIQUE, text TEXT NOT NULL,
        is_default INTEGER DEFAULT 0, edited_by INTEGER DEFAULT NULL, edited_at INTEGER DEFAULT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS sim_users (
        user_id INTEGER PRIMARY KEY, sim_group TEXT DEFAULT '', created_at INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS sim_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, sim_type TEXT, started_at INTEGER NOT NULL, finished_at INTEGER DEFAULT NULL,
        virtual_users INTEGER DEFAULT 0, total_actions INTEGER DEFAULT 0, p50_ms REAL DEFAULT 0, p95_ms REAL DEFAULT 0,
        p99_ms REAL DEFAULT 0, peak_ram_mb INTEGER DEFAULT 0, errors INTEGER DEFAULT 0, author_id INTEGER NOT NULL);""")
    x.execute("""CREATE TABLE IF NOT EXISTS owner_alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, level TEXT, text TEXT NOT NULL,
        store_id TEXT DEFAULT '', acknowledged INTEGER DEFAULT 0, ack_by INTEGER DEFAULT NULL,
        ack_at INTEGER DEFAULT NULL, repeat_group TEXT DEFAULT '');""")
    x.execute("""CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);""")
    x.execute("INSERT OR IGNORE INTO settings VALUES ('kill_switch','0');")
    x.execute("""CREATE TABLE IF NOT EXISTS crash_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, service TEXT, file TEXT, line INTEGER, error TEXT);""")
    x.execute("""CREATE TABLE IF NOT EXISTS proxy_stats (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, proxy TEXT, network TEXT, code INTEGER);""")
    for t, col, decl in MIGRATIONS:
        cols = [r["name"] for r in x.execute(f"PRAGMA table_info({t})")]
        if col not in cols:
            x.execute(f"ALTER TABLE {t} ADD COLUMN {col} {decl}")
    c.commit(); c.close()
    print("[DB] Схема v3.0 готова")

# ---------- users ----------
def upsert_user(user_id, username='', full_name='', role='user'):
    c = get_conn(); n = now_ts()
    c.execute("""INSERT INTO users (user_id,username,full_name,role,created_at,last_seen_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
        username=excluded.username, full_name=excluded.full_name, last_seen_at=excluded.last_seen_at""",
        (user_id, username, full_name, role, n, n))
    c.commit(); c.close()

def get_user(uid):
    c = get_conn(); r = c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone(); c.close(); return r

FIELDS = {"city","threshold_pct","max_price","stop_words","off_cats","panel_msg_id","is_muted",
          "seeker_pct","radar_pct","cats_on","is_mute","blocked","balance","tariff_version",
          "ref_by","last_stores_change","active_until","tariff_id","role"}
def set_user_field(uid, field, value):
    if field not in FIELDS: raise ValueError("bad field")
    if field == "balance" and int(value) < 0: raise ValueError("balance<0")
    c = get_conn(); c.execute(f"UPDATE users SET {field}=? WHERE user_id=?", (value, uid)); c.commit(); c.close()

def get_user_stores(uid):
    c = get_conn(); rs = c.execute("SELECT store_id FROM user_stores WHERE user_id=?", (uid,)).fetchall(); c.close()
    return [r["store_id"] for r in rs]

def set_user_store(uid, sid):
    c = get_conn(); c.execute("INSERT OR IGNORE INTO user_stores (user_id,store_id) VALUES(?,?)", (uid, sid)); c.commit(); c.close()

def del_user_store(uid, sid):
    c = get_conn(); c.execute("DELETE FROM user_stores WHERE user_id=? AND store_id=?", (uid, sid)); c.commit(); c.close()

def stores_change_allowed(uid) -> bool:
    u = get_user(uid)
    return not u or (now_ts() - (u["last_stores_change"] or 0)) >= 86400

def mark_stores_change(uid):
    set_user_field(uid, "last_stores_change", now_ts())

def parse_cats(raw):
    """cats_on разделён запятой, но внутри названий категорий тоже есть запятые.
    Жадно склеиваем куски до совпадения с одним из 18 канонов."""
    from core.config import ALL_CATS
    s = (raw or "").strip()
    if not s or s == "!":
        return []
    known = set(ALL_CATS)
    out, buf = [], ""
    for part in s.split(","):
        p = part.strip()
        if not p:
            continue
        cand = (buf + ", " + p) if buf else p
        if cand in known:
            out.append(cand); buf = ""
        elif p in known:
            out.append(p); buf = ""
        else:
            buf = cand
    return out


def cats_on(u):
    raw = (u["cats_on"] or "") if u else ""
    return parse_cats(raw) or list(DEFAULT_CATS)

# ---------- radar ----------
def add_radar(uid, query):
    c = get_conn(); c.execute("INSERT OR IGNORE INTO radar (user_id,query) VALUES(?,?)", (uid, query.strip().lower())); c.commit(); c.close()

def remove_radar(uid, rid):
    c = get_conn(); c.execute("DELETE FROM radar WHERE id=? AND user_id=?", (rid, uid)); c.commit(); c.close()

def list_radar(uid):
    c = get_conn(); rs = c.execute("SELECT id,query,enabled,plu FROM radar WHERE user_id=? ORDER BY id", (uid,)).fetchall(); c.close()
    return [dict(r) for r in rs]

def set_radar_enabled(uid, rid, val):
    c = get_conn(); c.execute("UPDATE radar SET enabled=? WHERE id=? AND user_id=?", (val, rid, uid)); c.commit(); c.close()

def radar_all_enabled(uid, val):
    c = get_conn(); c.execute("UPDATE radar SET enabled=? WHERE user_id=?", (val, uid)); c.commit(); c.close()

# ---------- stores ----------
def upsert_store(store_id, sap_code, city, address, lon, lat, network='pyaterochka'):
    c = get_conn(); n = now_ts()
    c.execute("""INSERT INTO stores (store_id,sap_code,city,address,lon,lat,network,status,created_at)
        VALUES(?,?,?,?,?,?,?,'expected',?) ON CONFLICT(store_id) DO UPDATE SET
        sap_code=excluded.sap_code, city=excluded.city, address=excluded.address, lon=excluded.lon, lat=excluded.lat""",
        (store_id, sap_code, city, address, lon, lat, network, n))
    c.commit(); c.close()

def get_store(sid):
    c = get_conn(); r = c.execute("SELECT * FROM stores WHERE store_id=?", (sid,)).fetchone(); c.close(); return r

def set_store_status(sid, new_status, actor_type='system', actor_id=None, reason=''):
    c = get_conn(); n = now_ts()
    row = c.execute("SELECT status FROM stores WHERE store_id=?", (sid,)).fetchone()
    if not row: c.close(); raise ValueError(f"store {sid} not found")
    old = row["status"]
    if old == new_status: c.close(); return old
    if new_status == "paused":
        c.execute("UPDATE stores SET pause_prev=? WHERE store_id=?", (old, sid))
    c.execute("UPDATE stores SET status=?, prev_status=?, last_seen_at=? WHERE store_id=?", (new_status, old, n, sid))
    c.execute("""INSERT INTO store_status_history (store_id,from_status,to_status,reason,actor_type,actor_id,ts)
        VALUES(?,?,?,?,?,?,?)""", (sid, old, new_status, reason, actor_type, actor_id, n))
    c.commit(); c.close(); return old

def bump_empty_streak(sid, reset=False):
    c = get_conn()
    if reset: c.execute("UPDATE stores SET empty_streak=0, last_seen_at=? WHERE store_id=?", (now_ts(), sid))
    else: c.execute("UPDATE stores SET empty_streak=empty_streak+1 WHERE store_id=?", (sid,))
    c.commit(); v = c.execute("SELECT empty_streak FROM stores WHERE store_id=?", (sid,)).fetchone(); c.close()
    return v["empty_streak"] if v else 0

def stores_by_status(status):
    c = get_conn(); rs = c.execute("SELECT * FROM stores WHERE status=? ORDER BY city,address", (status,)).fetchall(); c.close(); return rs

def stores_in_city(city, limit=10):
    c = get_conn()
    rs = c.execute("SELECT store_id,address,status FROM stores WHERE city=? AND status IN ('active','expected') LIMIT ?", (city, limit)).fetchall()
    c.close(); return rs

def store_addresses(ids):
    if not ids: return []
    c = get_conn()
    rs = c.execute("SELECT store_id,address,status FROM stores WHERE store_id IN (%s)" % ",".join("?"*len(ids)), ids).fetchall()
    c.close(); return rs

def search_store(q):
    c = get_conn()
    r = c.execute("SELECT * FROM stores WHERE store_id=? OR sap_code=? OR address LIKE ?", (q, q, f"%{q}%")).fetchone()
    c.close(); return r

# ---------- prices / baselines / deals ----------
def record_price(store_id, plu, name, regular, price, stock, source='api', category_name='', img_url='', promo_type=''):
    c = get_conn(); n = now_ts()
    c.execute("""INSERT INTO products (plu,name,category_name,img_url,first_seen_at,last_seen_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(plu) DO UPDATE SET name=excluded.name,
        category_name=COALESCE(NULLIF(excluded.category_name,''),products.category_name),
        img_url=COALESCE(NULLIF(excluded.img_url,''),products.img_url), last_seen_at=excluded.last_seen_at""",
        (plu, name, category_name, img_url, n, n))
    last = c.execute("SELECT regular,price,stock FROM prices WHERE store_id=? AND plu=? ORDER BY ts DESC LIMIT 1", (store_id, plu)).fetchone()
    if last and abs(last["regular"]-regular)<0.01 and abs(last["price"]-price)<0.01 and abs(last["stock"]-stock)<0.01:
        c.close(); return False
    disc = round((1-price/regular)*100, 1) if regular > 0 else 0
    c.execute("""INSERT INTO prices (store_id,plu,regular,price,discount_pct,stock,source,promo_type,ts)
        VALUES(?,?,?,?,?,?,?,?,?)""", (store_id, plu, regular, price, disc, stock, source, promo_type, n))
    c.commit(); c.close(); return True

def last_price(sid, plu):
    c = get_conn(); r = c.execute("SELECT * FROM prices WHERE store_id=? AND plu=? ORDER BY ts DESC LIMIT 1", (sid, plu)).fetchone(); c.close(); return r

def get_baseline(sid, plu):
    c = get_conn(); r = c.execute("SELECT * FROM baselines WHERE store_id=? AND plu=?", (sid, plu)).fetchone(); c.close(); return r

def set_baseline(sid, plu, value, method):
    c = get_conn(); c.execute("INSERT OR REPLACE INTO baselines (store_id,plu,baseline_price,method,calculated_at) VALUES(?,?,?,?,?)",
        (sid, plu, value, method, now_ts())); c.commit(); c.close()

def upsert_deal(sid, plu, price, regular, stock, promo_type=''):
    c = get_conn(); n = now_ts()
    old = c.execute("SELECT * FROM deals WHERE store_id=? AND plu=?", (sid, plu)).fetchone()
    status = "active" if stock > 0 else "paused_stock"
    if old:
        c.execute("UPDATE deals SET price=?,regular=?,stock=?,promo_type=?,status=?,last_ts=? WHERE store_id=? AND plu=?",
            (price, regular, stock, promo_type, status, n, sid, plu))
    else:
        c.execute("INSERT INTO deals (store_id,plu,status,price,regular,stock,promo_type,first_ts,last_ts) VALUES(?,?,?,?,?,?,?,?,?)",
            (sid, plu, status, price, regular, stock, promo_type, n, n))
    c.commit(); c.close(); return old

def get_deal(sid, plu):
    c = get_conn(); r = c.execute("SELECT * FROM deals WHERE store_id=? AND plu=?", (sid, plu)).fetchone(); c.close(); return r

def set_deal_status(sid, plu, status):
    c = get_conn(); c.execute("UPDATE deals SET status=? WHERE store_id=? AND plu=?", (status, sid, plu)); c.commit(); c.close()

# ---------- alerts ----------
def add_alert(text, level='info', store_id='', repeat_group='', critical=0):
    c = get_conn()
    try:
        if repeat_group:
            dup = c.execute("SELECT id FROM owner_alerts WHERE repeat_group=? AND ts>?",
                            (repeat_group, now_ts() - 6*3600)).fetchone()
            if dup:
                return
        c.execute("INSERT INTO owner_alerts (ts,level,text,store_id,repeat_group,critical) VALUES(?,?,?,?,?,?)",
            (now_ts(), level, text, store_id, repeat_group, critical)); c.commit()
    finally:
        c.close()

def fetch_unacked_alerts(limit=5):
    c = get_conn(); rs = c.execute("SELECT id,level,text,store_id,critical FROM owner_alerts WHERE acknowledged=0 ORDER BY ts DESC LIMIT ?", (limit,)).fetchall(); c.close(); return rs

def ack_alert(aid, by):
    c = get_conn(); c.execute("UPDATE owner_alerts SET acknowledged=1, ack_by=?, ack_at=? WHERE id=?", (by, now_ts(), aid)); c.commit(); c.close()

def due_critical_alerts():
    c = get_conn(); rs = c.execute("SELECT * FROM owner_alerts WHERE acknowledged=0 AND critical=1 AND last_repeat<=?", (now_ts()-300,)).fetchall(); c.close(); return rs

def mark_repeat(aid):
    c = get_conn(); c.execute("UPDATE owner_alerts SET last_repeat=? WHERE id=?", (now_ts(), aid)); c.commit(); c.close()

# ---------- tickets / errors ----------
def create_ticket(uid):
    c = get_conn()
    n = c.execute("SELECT COUNT(*) c FROM tickets WHERE user_id=? AND created_at>=?", (uid, now_ts()-86400)).fetchone()["c"]
    if n >= 5: c.close(); return None
    cur = c.execute("INSERT INTO tickets (user_id,status,created_at) VALUES(?,?,?)", (uid, 'open', now_ts()))
    tid = cur.lastrowid; c.commit(); c.close(); return tid

def add_ticket_msg(tid, sender_type, sender_id, text):
    c = get_conn(); c.execute("INSERT INTO ticket_messages (ticket_id,sender_type,sender_id,text,ts) VALUES(?,?,?,?,?)",
        (tid, sender_type, sender_id, text, now_ts()))
    if sender_type == "operator":
        c.execute("UPDATE tickets SET first_reply_at=COALESCE(first_reply_at,?) WHERE id=?", (now_ts(), tid))
    c.commit(); c.close()

def assign_operator():
    c = get_conn()
    r = c.execute("""SELECT s.user_id FROM staff s WHERE s.role='operator' AND s.is_active=1 AND s.on_shift=1
        ORDER BY (SELECT COUNT(*) FROM tickets t WHERE t.assigned_to=s.user_id AND t.status='open') ASC LIMIT 1""").fetchone()
    c.close(); return r["user_id"] if r else None

def open_tickets(op=None):
    c = get_conn()
    rs = c.execute("SELECT * FROM tickets WHERE status='open' AND (? IS NULL OR assigned_to=?) ORDER BY id", (op, op)).fetchall()
    c.close(); return rs

def get_ticket(tid):
    c = get_conn(); r = c.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone(); c.close(); return r

def close_ticket(tid, by):
    c = get_conn(); c.execute("UPDATE tickets SET status='closed', closed_by=?, closed_at=? WHERE id=?", (by, now_ts(), tid)); c.commit(); c.close()

def rate_ticket(tid, stars, comment=''):
    c = get_conn(); c.execute("UPDATE tickets SET rating=?, rating_comment=? WHERE id=?", (stars, comment, tid)); c.commit(); c.close()

def create_user_error(uid, sid, plu, name, text, source='user'):
    c = get_conn()
    n = c.execute("SELECT COUNT(*) c FROM user_errors WHERE user_id=? AND source='user' AND created_at>=?", (uid, now_ts()-86400)).fetchone()["c"]
    if n >= 10: c.close(); return None
    cur = c.execute("INSERT INTO user_errors (user_id,store_id,plu,name,text,source,created_at) VALUES(?,?,?,?,?,?,?)",
        (uid, sid, plu, name, text, source, now_ts()))
    eid = cur.lastrowid; c.commit(); c.close(); return eid

def list_errors(source=None, status='open'):
    c = get_conn()
    rs = c.execute("SELECT * FROM user_errors WHERE status=? AND (? IS NULL OR source=?) ORDER BY id DESC", (status, source, source)).fetchall()
    c.close(); return rs

def assign_error(eid, tester):
    c = get_conn(); c.execute("UPDATE user_errors SET status='assigned', assigned_to=? WHERE id=?", (tester, eid)); c.commit(); c.close()

def archive_error(eid):
    c = get_conn(); c.execute("UPDATE user_errors SET status='archived', resolved_at=? WHERE id=?", (now_ts(), eid)); c.commit(); c.close()

# ---------- codes / staff ----------
def gen_code(sid, action, for_user):
    import random
    c = get_conn()
    n = c.execute("SELECT COUNT(*) c FROM access_codes WHERE created_at>=?", (now_ts()-86400,)).fetchone()["c"]
    if n >= 10: c.close(); return None
    code = "".join(random.choice("0123456789") for _ in range(7))
    c.execute("INSERT INTO access_codes (code,store_id,action,generated_for,expires_at,created_at) VALUES(?,?,?,?,?,?)",
        (code, sid, action, for_user, now_ts()+86400, now_ts()))
    c.commit(); c.close(); return code

def is_code_banned(uid):
    c = get_conn(); r = c.execute("SELECT until_ts FROM code_bans WHERE user_id=?", (uid,)).fetchone(); c.close()
    return bool(r and r["until_ts"] > now_ts())

def check_code(uid, code, sid, action):
    if is_code_banned(uid): return "banned"
    c = get_conn()
    r = c.execute("SELECT * FROM access_codes WHERE code=? AND store_id=? AND action=? AND generated_for=? AND used=0 AND expires_at>?",
        (code, sid, action, uid, now_ts())).fetchone()
    if r:
        c.execute("UPDATE access_codes SET used=1, used_by=?, used_at=? WHERE id=?", (uid, now_ts(), r["id"]))
        c.execute("UPDATE staff SET fail_count=0 WHERE user_id=?", (uid,))
        c.commit(); c.close(); return "ok"
    row = c.execute("SELECT fail_count FROM staff WHERE user_id=?", (uid,)).fetchone()
    fc = (row["fail_count"] if row else 0) + 1
    c.execute("UPDATE staff SET fail_count=? WHERE user_id=?", (fc, uid))
    if fc >= 5:
        c.execute("INSERT OR REPLACE INTO code_bans (user_id,until_ts,reason) VALUES(?,?,?)", (uid, now_ts()+86400, "5 неверных кодов"))
        c.execute("INSERT INTO owner_alerts (ts,level,text,critical) VALUES(?,?,?,1)", (now_ts(), "critical", f"🚫 Админ {uid} забанен на 24ч: 5 неверных кодов"))
    c.commit(); c.close(); return "fail"

def get_staff(uid):
    c = get_conn(); r = c.execute("SELECT * FROM staff WHERE user_id=? AND is_active=1", (uid,)).fetchone(); c.close(); return r

def set_staff_role(uid, role, full_name, username, added_by):
    c = get_conn(); c.execute("""INSERT INTO staff (user_id,role,full_name,username,added_by,added_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET role=excluded.role, full_name=excluded.full_name,
        username=excluded.username, is_active=1""", (uid, role, full_name, username, added_by, now_ts()))
    c.commit(); c.close()

def list_staff():
    c = get_conn(); rs = c.execute("SELECT * FROM staff WHERE is_active=1 ORDER BY role,full_name").fetchall(); c.close(); return rs

# ---------- settings / queue / map ----------
def sget(k, default=''):
    c = get_conn(); r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone(); c.close()
    return r["v"] if r else default

def sset(k, v):
    c = get_conn(); c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES(?,?)", (k, str(v))); c.commit(); c.close()

def kill_switch() -> bool: return sget("kill_switch", "0") == "1"

def push_notification(uid, sid, addr, plu, name, reg, price, pct, stock, silent, img, tag, kind='deal'):
    c = get_conn()
    try:
        c.execute("""INSERT INTO notifications
        (user_id,store_id,addr,plu,name,reg,price,pct,stock,silent,img_url,tag,kind,created_at,ts)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (uid, sid, addr, plu, name, reg, price, pct, stock, silent, img, tag, kind, now_ts(), now_ts()))
        c.commit()
    finally:
        c.close()

def pending_notifications(limit=30):
    c = get_conn(); rs = c.execute("SELECT * FROM notifications WHERE sent=0 ORDER BY id LIMIT ?", (limit,)).fetchall(); c.close(); return rs

def mark_sent(ids):
    if not ids: return
    c = get_conn(); c.execute("UPDATE notifications SET sent=1 WHERE id IN (%s)" % ",".join("?"*len(ids)), ids); c.commit(); c.close()

def save_msg(uid, sid, plu, kind, msg_id):
    c = get_conn(); c.execute("INSERT OR REPLACE INTO message_map (user_id,store_id,plu,kind,msg_id,ts) VALUES(?,?,?,?,?,?)",
        (uid, sid, plu, kind, msg_id, now_ts())); c.commit(); c.close()

def get_msg(uid, sid, plu, kind='deal'):
    c = get_conn(); r = c.execute("SELECT msg_id FROM message_map WHERE user_id=? AND store_id=? AND plu=? AND kind=?",
        (uid, sid, plu, kind)).fetchone(); c.close(); return r["msg_id"] if r else None

def radar_rows(threshold, limit=10):
    c = get_conn()
    rs = c.execute("""SELECT p.plu, pr.name, p.regular, p.price, p.discount_pct, p.stock, s.address, s.store_id
        FROM prices p JOIN products pr ON pr.plu=p.plu JOIN stores s ON s.store_id=p.store_id
        WHERE p.discount_pct>=? AND p.stock>0
          AND p.ts=(SELECT MAX(ts) FROM prices x WHERE x.store_id=p.store_id AND x.plu=p.plu)
        ORDER BY p.discount_pct DESC LIMIT ?""", (threshold, limit)).fetchall()
    c.close(); return rs

def search_products(q, limit=10):
    c = get_conn()
    rs = c.execute("""SELECT pr.name, MIN(p.price) AS best, MAX(p.regular) AS reg
        FROM prices p JOIN products pr ON pr.plu=p.plu
        WHERE pr.name LIKE ? AND p.stock>0 GROUP BY pr.plu ORDER BY best ASC LIMIT ?""", (f"%{q}%", limit)).fetchall()
    c.close(); return rs

def audit(actor_id, actor_role, action, object_type='', object_id='', before=None, after=None, source='system', actor_name=''):
    c = get_conn()
    c.execute("""INSERT INTO audit_log (ts,actor_id,actor_role,actor_name,action,object_type,object_id,before_json,after_json,source)
        VALUES(?,?,?,?,?,?,?,?,?,?)""", (now_ts(), actor_id, actor_role, actor_name, action, object_type, str(object_id),
        json.dumps(before or {}, ensure_ascii=False), json.dumps(after or {}, ensure_ascii=False), source))
    c.commit(); c.close()

if __name__ == "__main__":
    init_schema(); print("[DB] OK")
