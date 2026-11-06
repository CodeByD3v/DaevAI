#!/usr/bin/env bash
# One-page health report for the DaevAI collector. Installed as `daevai-status`.
# Read-only: it only reads the log and the database.
DB="${DB_NAME:-daevai}"
q() { sudo -u postgres psql -X -d "$DB" -P pager=off -c "$1"; }

echo "=== Service ==="
systemctl is-active daevai || true
systemctl show daevai -p ActiveEnterTimestamp -p NRestarts --no-pager

echo; echo "=== Machine ==="
free -m | awk 'NR==1 || /Mem|Swap/'
df -h / | tail -1 | awk '{print "disk: used " $3 " of " $2 " (" $5 " full)"}'
echo "database size: $(sudo -u postgres psql -X -d "$DB" -tAc "SELECT pg_size_pretty(pg_database_size(current_database()))")"

echo; echo "=== Log (last 60 minutes) ==="
LOG="$(sudo journalctl -u daevai --since '-60 min' --no-pager -o cat 2>/dev/null)"
printf 'flush_failed:        %s\n' "$(grep -c 'flush_failed' <<<"$LOG")"
printf 'rate_limited:        %s\n' "$(grep -c 'rate_limited' <<<"$LOG")"
printf 'ws disconnects:      %s\n' "$(grep -c '"ws.disconnected"' <<<"$LOG")"
echo "last health check:"; grep 'daevai.health_check' <<<"$LOG" | tail -1
echo "last liquidation stats:"; grep 'liquidation_stats' <<<"$LOG" | tail -1

echo; echo "=== Runs ==="
q "SELECT network, code_version, to_timestamp(started_ms/1000) AS started,
          to_timestamp(last_heartbeat_ms/1000) AS last_heartbeat, end_reason
   FROM collection_runs ORDER BY started_ms DESC LIMIT 5"

echo "=== Candle freshness (should be within a minute or two for 1m) ==="
q "SELECT timeframe, to_timestamp(max(open_time_ms)/1000) AS latest, now() - to_timestamp(max(open_time_ms)/1000) AS behind
   FROM candles WHERE open_time_ms > (extract(epoch FROM now())*1000)::bigint - 86400000
   GROUP BY 1 ORDER BY 1"

echo "=== Size per table ==="
q "SELECT coalesce(p.relname, c.relname) AS tbl, pg_size_pretty(sum(pg_total_relation_size(c.oid))) AS size
   FROM pg_class c
   LEFT JOIN pg_inherits i ON i.inhrelid = c.oid
   LEFT JOIN pg_class p ON p.oid = i.inhparent
   WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
   GROUP BY 1 ORDER BY sum(pg_total_relation_size(c.oid)) DESC"

echo "=== Liquidations and stream gaps ==="
q "SELECT count(*) AS liquidations_last_hour FROM liquidations
   WHERE trade_time_ms > (extract(epoch FROM now())*1000)::bigint - 3600000"
q "SELECT stream, to_timestamp(started_ms/1000) AS at, round((ended_ms-started_ms)/1000.0,1) AS seconds, reason
   FROM stream_gaps ORDER BY started_ms DESC LIMIT 5"