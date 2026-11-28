# scripts/backup.py v1.0 CANON — бэкап кода+БД без .env, sha256, хранение 7 копий
import hashlib, zipfile
from datetime import datetime
from pathlib import Path
from core.config import BASE_DIR, MSK, DB_PATH

BACKUP_DIR = BASE_DIR / "backups"

def run_backup():
    BACKUP_DIR.mkdir(exist_ok=True)
    name = BACKUP_DIR / f"backup_{datetime.now(MSK).strftime('%Y%m%d_%H%M%S')}.zip"
    with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(DB_PATH, "5ka_data.db")
        for py in BASE_DIR.rglob("*.py"):
            s = str(py)
            if "venv" not in s and "backups" not in s:
                z.write(py, str(py.relative_to(BASE_DIR)))
    sha = hashlib.sha256(name.read_bytes()).hexdigest()
    (BACKUP_DIR / (name.name + ".sha256")).write_text(sha)
    olds = sorted(BACKUP_DIR.glob("backup_*.zip"))[:-7]
    for o in olds:
        o.unlink(missing_ok=True)
        (BACKUP_DIR / (o.name + ".sha256")).unlink(missing_ok=True)
    return name, sha

if __name__ == "__main__":
    p, s = run_backup(); print(f"[Backup] {p} sha256={s}")
