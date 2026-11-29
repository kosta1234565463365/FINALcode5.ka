# scripts/fix_schema.py v1.0 — доктор схемы: добавляет недостающие колонки во все таблицы канона
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db

CANON = {
 "users": {"username": "TEXT DEFAULT ''", "full_name": "TEXT DEFAULT ''", "role": "TEXT DEFAULT 'user'",
           "city": "TEXT DEFAULT 'Москва'", "threshold_pct": "INTEGER DEFAULT 50", "max_price": "REAL DEFAULT 0",
           "stop_words": "TEXT DEFAULT ''", "off_cats": "TEXT DEFAULT ''", "created_at": "INTEGER DEFAULT 0",
           "last_seen_at": "INTEGER DEFAULT 0", "active_until": "INTEGER DEFAULT 0", "tariff_id": "INTEGER",
           "referral_by": "INTEGER", "is_muted": "INTEGER DEFAULT 0", "panel_msg_id": "INTEGER",
           "seeker_pct": "INTEGER DEFAULT 50", "radar_pct": "INTEGER DEFAULT 5", "cats_on": "TEXT DEFAULT ''",
           "is_mute": "INTEGER DEFAULT 0", "blocked": "INTEGER DEFAULT 0", "balance": "INTEGER DEFAULT 0",
           "tariff_version": "INTEGER DEFAULT 0", "ref_by": "INTEGER", "last_stores_change": "INTEGER DEFAULT 0"},
 "staff": {"role": "TEXT DEFAULT ''", "full_name": "TEXT DEFAULT ''", "username": "TEXT DEFAULT ''",
           "is_active": "INTEGER DEFAULT 1", "added_by": "INTEGER", "added_at": "INTEGER DEFAULT 0",
           "last_action_at": "INTEGER DEFAULT 0", "on_shift": "INTEGER DEFAULT 0", "fail_count": "INTEGER DEFAULT 0",
           "comp_used": "INTEGER DEFAULT 0", "shift_start": "INTEGER DEFAULT 0"},
 "stores": {"sap_code": "TEXT DEFAULT ''", "network": "TEXT DEFAULT 'pyaterochka'", "city": "TEXT DEFAULT ''",
            "district": "TEXT DEFAULT ''", "address": "TEXT DEFAULT ''", "lon": "REAL DEFAULT 0", "lat": "REAL DEFAULT 0",
            "status": "TEXT DEFAULT 'expected'", "prev_status": "TEXT", "last_seen_at": "INTEGER DEFAULT 0",
            "empty_streak": "INTEGER DEFAULT 0", "last_error": "TEXT DEFAULT ''", "created_at": "INTEGER DEFAULT 0",
            "chronic_count": "INTEGER DEFAULT 0", "last_ping": "INTEGER DEFAULT 0", "pause_prev": "TEXT DEFAULT ''"},
 "store_status_history": {"store_id": "TEXT DEFAULT ''", "from_status": "TEXT", "to_status": "TEXT DEFAULT ''",
                          "reason": "TEXT DEFAULT ''", "actor_type": "TEXT", "actor_id": "INTEGER", "ts": "INTEGER DEFAULT 0"},
 "user_stores": {"priority": "INTEGER DEFAULT 0"},
 "radar": {"query": "TEXT DEFAULT ''", "enabled": "INTEGER DEFAULT 1", "plu": "TEXT DEFAULT ''"},
 "products": {"barcode": "TEXT DEFAULT ''", "name": "TEXT DEFAULT ''", "category_id": "TEXT DEFAULT ''",
              "category_name": "TEXT DEFAULT ''", "img_url": "TEXT DEFAULT ''",
              "first_seen_at": "INTEGER DEFAULT 0", "last_seen_at": "INTEGER DEFAULT 0"},
 "prices": {"regular": "REAL DEFAULT 0", "price": "REAL DEFAULT 0", "discount_pct": "REAL DEFAULT 0",
            "stock": "REAL DEFAULT 0", "source": "TEXT", "promo_type": "TEXT DEFAULT ''", "ts": "INTEGER DEFAULT 0"},
 "baselines": {"baseline_price": "REAL DEFAULT 0", "method": "TEXT", "calculated_at": "INTEGER DEFAULT 0"},
 "deals": {"status": "TEXT DEFAULT 'active'", "price": "REAL DEFAULT 0", "regular": "REAL DEFAULT 0",
           "stock": "REAL DEFAULT 0", "promo_type": "TEXT DEFAULT ''", "first_ts": "INTEGER DEFAULT 0", "last_ts": "INTEGER DEFAULT 0"},
 "active_alerts": {"price": "REAL DEFAULT 0", "ts": "INTEGER DEFAULT 0"},
 "notifications": {"addr": "TEXT DEFAULT ''", "reg": "REAL DEFAULT 0", "price": "REAL DEFAULT 0", "pct": "INTEGER DEFAULT 0",
                   "stock": "REAL DEFAULT 0", "silent": "INTEGER DEFAULT 0", "sent": "INTEGER DEFAULT 0",
                   "img_url": "TEXT DEFAULT ''", "tag": "TEXT DEFAULT ''", "created_at": "INTEGER DEFAULT 0", "kind": "TEXT DEFAULT 'deal'"},
 "message_map": {"msg_id": "INTEGER DEFAULT 0", "ts": "INTEGER DEFAULT 0"},
 "tariffs": {"price_rub": "INTEGER DEFAULT 0", "duration_days": "INTEGER DEFAULT 30", "max_stores": "INTEGER DEFAULT 15",
             "max_radars": "INTEGER DEFAULT 5", "is_active": "INTEGER DEFAULT 1", "version": "INTEGER DEFAULT 1",
             "created_at": "INTEGER DEFAULT 0", "options": "TEXT DEFAULT '{}'"},
 "subscriptions": {"starts_at": "INTEGER DEFAULT 0", "ends_at": "INTEGER DEFAULT 0", "status": "TEXT",
                   "created_at": "INTEGER DEFAULT 0", "tariff_version": "INTEGER DEFAULT 0"},
 "payments": {"amount_rub": "INTEGER DEFAULT 0", "payment_method": "TEXT DEFAULT ''", "payment_id": "TEXT DEFAULT ''",
              "status": "TEXT", "confirmed_by": "INTEGER", "confirmed_at": "INTEGER", "created_at": "INTEGER DEFAULT 0",
              "receipt_url": "TEXT DEFAULT ''", "tariff_version": "INTEGER DEFAULT 0"},
 "refunds": {"refund_type": "TEXT", "amount_rub": "INTEGER DEFAULT 0", "initiated_by": "INTEGER", "approved_by": "INTEGER",
             "executed_by": "INTEGER", "status": "TEXT", "reason": "TEXT DEFAULT ''", "created_at": "INTEGER DEFAULT 0"},
 "balance_ledger": {"amount": "INTEGER DEFAULT 0", "op_type": "TEXT", "ref_id": "INTEGER",
                    "description": "TEXT DEFAULT ''", "ts": "INTEGER DEFAULT 0"},
 "referrals": {"bonus_rub": "INTEGER DEFAULT 30", "bonus_granted_at": "INTEGER", "bonus_revoked_at": "INTEGER",
               "created_at": "INTEGER DEFAULT 0"},
 "tickets": {"assigned_to": "INTEGER", "closed_by": "INTEGER", "status": "TEXT", "rating": "INTEGER",
             "rating_comment": "TEXT DEFAULT ''", "created_at": "INTEGER DEFAULT 0", "closed_at": "INTEGER",
             "first_reply_at": "INTEGER"},
 "ticket_messages": {"sender_type": "TEXT", "sender_id": "INTEGER", "text": "TEXT DEFAULT ''", "ts": "INTEGER DEFAULT 0"},
 "user_errors": {"store_id": "TEXT DEFAULT ''", "plu": "TEXT DEFAULT ''", "name": "TEXT DEFAULT ''", "text": "TEXT DEFAULT ''",
                 "source": "TEXT DEFAULT 'user'", "status": "TEXT DEFAULT 'open'", "assigned_to": "INTEGER",
                 "created_at": "INTEGER DEFAULT 0", "resolved_at": "INTEGER"},
 "tester_sessions": {"started_at": "INTEGER DEFAULT 0", "finished_at": "INTEGER", "total_items": "INTEGER DEFAULT 0",
                     "errors_found": "INTEGER DEFAULT 0", "finalized": "INTEGER DEFAULT 0"},
 "tester_reports": {"api_price": "REAL", "tsd_price": "REAL", "paper_price": "REAL", "api_stock": "REAL",
                    "real_stock": "REAL", "promo_type": "TEXT DEFAULT ''", "photo_msg_id": "INTEGER", "ts": "INTEGER DEFAULT 0"},
 "tester_assignments": {"ticket_type": "TEXT", "source_id": "INTEGER", "store_id": "TEXT DEFAULT ''", "assigned_to": "INTEGER",
                        "assigned_by": "INTEGER", "status": "TEXT", "sla_deadline": "INTEGER DEFAULT 0",
                        "created_at": "INTEGER DEFAULT 0", "finished_at": "INTEGER"},
 "access_codes": {"code": "TEXT DEFAULT ''", "store_id": "TEXT DEFAULT ''", "action": "TEXT", "generated_for": "INTEGER",
                  "expires_at": "INTEGER DEFAULT 0", "used": "INTEGER DEFAULT 0", "used_by": "INTEGER",
                  "used_at": "INTEGER", "created_at": "INTEGER DEFAULT 0"},
 "code_bans": {"until_ts": "INTEGER DEFAULT 0", "reason": "TEXT DEFAULT ''"},
 "audit_log": {"ts": "INTEGER DEFAULT 0", "actor_id": "INTEGER", "actor_role": "TEXT DEFAULT ''", "actor_name": "TEXT DEFAULT ''",
               "action": "TEXT DEFAULT ''", "object_type": "TEXT DEFAULT ''", "object_id": "TEXT DEFAULT ''",
               "before_json": "TEXT DEFAULT '{}'", "after_json": "TEXT DEFAULT '{}'", "source": "TEXT DEFAULT 'system'"},
 "task_queue": {"priority": "INTEGER DEFAULT 3", "task_type": "TEXT DEFAULT ''", "payload_json": "TEXT DEFAULT '{}'",
                "status": "TEXT", "created_at": "INTEGER DEFAULT 0", "started_at": "INTEGER", "finished_at": "INTEGER"},
 "wave_schedule": {"date": "TEXT DEFAULT ''", "wave_number": "INTEGER DEFAULT 0", "base_time": "TEXT DEFAULT ''",
                   "actual_time": "TEXT DEFAULT ''", "executed": "INTEGER DEFAULT 0"},
 "wave_runs": {"wave_number": "INTEGER DEFAULT 0", "started_at": "INTEGER DEFAULT 0", "finished_at": "INTEGER",
               "stores_scanned": "INTEGER DEFAULT 0", "products_found": "INTEGER DEFAULT 0", "status": "TEXT DEFAULT 'running'"},
 "channel_config": {"channel_id": "INTEGER", "channel_username": "TEXT DEFAULT ''", "is_active": "INTEGER DEFAULT 0", "bound_at": "INTEGER"},
 "posts": {"channel_message_id": "INTEGER", "style": "TEXT DEFAULT 'expert'", "text": "TEXT DEFAULT ''",
           "media_url": "TEXT DEFAULT ''", "button_text": "TEXT DEFAULT ''", "button_url": "TEXT DEFAULT ''",
           "utm_tag": "TEXT DEFAULT ''", "status": "TEXT", "scheduled_at": "INTEGER", "published_at": "INTEGER",
           "author_id": "INTEGER", "created_at": "INTEGER DEFAULT 0"},
 "post_clicks": {"post_id": "INTEGER DEFAULT 0", "user_id": "INTEGER DEFAULT 0", "clicked_at": "INTEGER DEFAULT 0"},
 "bot_texts": {"template_key": "TEXT DEFAULT ''", "text": "TEXT DEFAULT ''", "is_default": "INTEGER DEFAULT 0",
               "edited_by": "INTEGER", "edited_at": "INTEGER"},
 "sim_users": {"sim_group": "TEXT DEFAULT ''", "created_at": "INTEGER DEFAULT 0"},
 "sim_runs": {"sim_type": "TEXT", "started_at": "INTEGER DEFAULT 0", "finished_at": "INTEGER", "virtual_users": "INTEGER DEFAULT 0",
              "total_actions": "INTEGER DEFAULT 0", "p50_ms": "REAL DEFAULT 0", "p95_ms": "REAL DEFAULT 0",
              "p99_ms": "REAL DEFAULT 0", "peak_ram_mb": "INTEGER DEFAULT 0", "errors": "INTEGER DEFAULT 0", "author_id": "INTEGER"},
 "owner_alerts": {"ts": "INTEGER DEFAULT 0", "level": "TEXT", "text": "TEXT DEFAULT ''", "store_id": "TEXT DEFAULT ''",
                  "acknowledged": "INTEGER DEFAULT 0", "ack_by": "INTEGER", "ack_at": "INTEGER",
                  "repeat_group": "TEXT DEFAULT ''", "critical": "INTEGER DEFAULT 0", "last_repeat": "INTEGER DEFAULT 0"},
 "crash_log": {"ts": "INTEGER DEFAULT 0", "service": "TEXT", "file": "TEXT", "line": "INTEGER", "error": "TEXT"},
 "proxy_stats": {"ts": "INTEGER DEFAULT 0", "proxy": "TEXT", "network": "TEXT", "code": "INTEGER"},
}

def main():
    db.init_schema()
    c = db.get_conn()
    added = 0
    for table, cols in CANON.items():
        exists = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not exists:
            print(f"⚠️ нет таблицы {table} (создастся init_schema при следующем старте)"); continue
        have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
        for col, decl in cols.items():
            if col not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
                print(f"➕ {table}.{col}")
                added += 1
    c.execute("UPDATE users SET created_at=last_seen_at WHERE (created_at IS NULL OR created_at=0) AND last_seen_at>0")
    c.execute("UPDATE stores SET created_at=? WHERE created_at IS NULL OR created_at=0", (db.now_ts(),))
    c.commit(); c.close()
    print(f"✅ Схема вылечена: добавлено колонок — {added}")

if __name__ == "__main__":
    main()
