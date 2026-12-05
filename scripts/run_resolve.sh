#!/bin/bash
cd /opt/5ka_bot || exit 1
if [ ! -f scripts/resolve_sap.py ]; then echo "❌ нет scripts/resolve_sap.py"; exit 1; fi
venv/bin/python -m py_compile scripts/resolve_sap.py || { echo "❌ синтаксис"; exit 1; }
pkill -f resolve_sap.py
systemctl stop 5ka-collector
sleep 2
nohup bash -c 'cd /opt/5ka_bot; for i in 1 2 3 4 5 6 7 8 9 10 11 12; do systemctl stop 5ka-collector; echo "=== ЗАПУСК $i ===" >> resolve_sap.log; venv/bin/python scripts/resolve_sap.py >> resolve_sap.log 2>&1; if grep -q "ГОТОВО" resolve_sap.log; then break; fi; sleep 60; done; systemctl start 5ka-collector' > /dev/null 2>&1 &
sleep 100
tail -8 resolve_sap.log
echo "--- статус ---"
pgrep -f resolve_sap.py >/dev/null && echo "✅ работает" || echo "⏳ пауза между попытками"
