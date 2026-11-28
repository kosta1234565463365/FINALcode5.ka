# core/audit.py v1.0 CANON — обёртка аудита «кто что сделал»
from core import db

def log(actor_id, action, object_type='', object_id='', before=None, after=None, source='bot'):
    st = db.get_staff(actor_id) if actor_id else None
    role = st["role"] if st else ("owner" if actor_id == _owner() else "user")
    name = st["full_name"] if st else ""
    db.audit(actor_id, role, action, object_type, object_id, before, after, source, name)

def _owner():
    from core.config import owner_id
    return owner_id()

def history(actor_id=None, limit=50):
    c = db.get_conn()
    rs = c.execute("SELECT * FROM audit_log WHERE (? IS NULL OR actor_id=?) ORDER BY id DESC LIMIT ?",
                   (actor_id, actor_id, limit)).fetchall()
    c.close(); return rs
