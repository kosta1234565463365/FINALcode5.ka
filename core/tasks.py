# core/tasks.py v1.0 CANON — единый диспетчер запросов, барьер прозвона
import json
from core import db

P_REFRESH, P_CALL, P_ADD, P_WAVE = 0, 1, 2, 3

def enqueue(task_type, payload=None, priority=P_WAVE):
    c = db.get_conn()
    cur = c.execute("INSERT INTO task_queue (priority,task_type,payload_json,status,created_at) VALUES(?,?,?,?,?)",
                    (priority, task_type, json.dumps(payload or {}, ensure_ascii=False), "pending", db.now_ts()))
    tid = cur.lastrowid; c.commit(); c.close(); return tid

def next_task():
    if db.sget("call_barrier", "0") == "1": return None
    c = db.get_conn()
    r = c.execute("SELECT * FROM task_queue WHERE status='pending' ORDER BY priority ASC, id ASC LIMIT 1").fetchone()
    if r: c.execute("UPDATE task_queue SET status='running', started_at=? WHERE id=?", (db.now_ts(), r["id"]))
    c.commit(); c.close(); return r

def finish(tid, ok=True):
    c = db.get_conn(); c.execute("UPDATE task_queue SET status=?, finished_at=? WHERE id=?",
        ("done" if ok else "error", db.now_ts(), tid)); c.commit(); c.close()

def active_count():
    c = db.get_conn(); n = c.execute("SELECT COUNT(*) c FROM task_queue WHERE status='running'").fetchone()["c"]; c.close(); return n

def barrier_on():  db.sset("call_barrier", "1")
def barrier_off(): db.sset("call_barrier", "0")
def barrier_ready(): return active_count() == 0
