#!/bin/sh
# Watchdog: перезапускает зависшие сервисы и обновляет DuckDNS не чаще раза в 5 минут.
# Запускается таймером 5ka-watchdog.timer (раз в минуту). Лог: /opt/5ka_bot/watchdog.log
LOG=/opt/5ka_bot/watchdog.log
STAMP=/opt/5ka_bot/.duckdns_last
say(){ echo "$(date '+%F %T') $*" >>"$LOG"; }

# Живость = любой HTTP-ответ (401 без initData — норма). Мёртв только таймаут/отказ соединения (000).
code=$(curl -s --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8088/api/health 2>/dev/null || echo 000)
if [ "$code" = "000" ]; then
  say "API не отвечает (000) — restart 5ka-web"
  systemctl restart 5ka-web
fi
code=$(curl -sk --max-time 8 --resolve ckidkolov.duckdns.org:443:127.0.0.1 \
     -o /dev/null -w '%{http_code}' https://ckidkolov.duckdns.org/api/health 2>/dev/null || echo 000)
if [ "$code" = "000" ]; then
  say "nginx/TLS не отвечает (000) — restart nginx"
  systemctl restart nginx
fi
for s in 5ka-bot 5ka-collector magnit-collector; do
  if ! systemctl is-active --quiet "$s"; then
    say "$s не active — restart"
    systemctl restart "$s"
  fi
done

now=$(date +%s)
last=$(cat "$STAMP" 2>/dev/null || echo 0)
if [ $((now - last)) -ge 300 ]; then
  if /opt/5ka_bot/duckdns.sh >/dev/null 2>&1; then
    date +%s >"$STAMP"
  else
    say "duckdns update failed"
  fi
fi