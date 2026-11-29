# scripts/resolve_store.py v1.1 — кладёт задачу резолва в очередь парсера (браузер НЕ поднимает)
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db, tasks

def main():
    url, key = sys.argv[1], sys.argv[2]
    tasks.enqueue("resolve_store", {"url": url, "key": key}, priority=tasks.P_ADD)
    print(json.dumps({"queued": True, "key": key}))

if __name__ == "__main__":
    main()
