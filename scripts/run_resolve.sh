#!/bin/bash
cd /opt/5ka_bot || exit 1
if [ ! -f scripts/resolve_sap.py ]; then echo "❌ нет scripts/resolve_sap.py"; exit 1; fi
venv/bin/python -m py_compile scripts/resolve_sap.py || { echo "❌ синтаксис"; exit 1; }
pkill -f resolve_sap.py
systemctl stop 5ka-collector
sleep 2
nohup venv/bin/python scripts/resolve_sap.py > resolve_sap.log 2>&1 &
sleep 100
tail -8 resolve_sap.log
pgrep -f resolve_sap.py >/dev/null && echo "✅ работает" || echo "❌ завершился"
