#!/bin/bash
cd /opt/5ka_bot || exit 1
if [ ! -f scripts/resolve_sap.py ]; then echo "❌ нет scripts/resolve_sap.py"; exit 1; fi
venv/bin/python -m py_compile scripts/resolve_sap.py || { echo "❌ синтаксис"; exit 1; }
pkill -f resolve_sap.py
systemctl stop 5ka-collector
sleep 3
nohup bash -c 'cd /opt/5ka_bot; for i in $(seq 1 20); do systemctl stop 5ka-collector; echo "=== ЗАПУСК $i $(date +%H:%M) ===" >> resolve_sap.log; venv/bin/python scripts/resolve_sap.py >> resolve_sap.log 2>&1; systemctl stop 5ka-collector; if grep -q "ГОТОВО" resolve_sap.log; then break; fi; echo "--- пауза 15 мин ---" >> resolve_sap.log; sleep 900; done; systemctl start 5ka-collector' > /dev/null 2>&1 &
sleep 60
tail -4 resolve_sap.log
echo "--- статус ---"
pgrep -f resolve_sap.py >/dev/null && echo "✅ работает" || echo "⏳ пауза (нормально)"
