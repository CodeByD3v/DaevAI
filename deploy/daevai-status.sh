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
printf 'incomplete bars:     %s\n' "$(grep -c 'candle_aggregator.incomplete_bar' <<<"$LOG")"
printf 'quality rejections:  %s\n' "$(grep -c 'paper_trading.candle_rejected' <<<"$LOG")"
printf 'recovered intents:   %s\n' "$(grep -c 'paper_trading.recovered_intent_discarded' <<<"$LOG")"
printf 'paper save failures: %s\n' "$(grep -c 'paper_exchange.persist_failed' <<<"$LOG")"
echo "last health check:"; grep 'daevai.health_check' <<<"$LOG" | tail -1
echo "last liquidation stats:"; grep 'liquidation_stats' <<<"$LOG" | tail -1

echo; echo "=== Runs ==="
q "SELECT network, code_version, to_timestamp(started_ms/1000) AS started,
          to_timestamp(last_heartbeat_ms/1000) AS last_heartbeat, end_reason
   FROM collection_runs ORDER BY started_ms DESC LIMIT 5"

echo "=== Candle quality (last 24 hours) ==="
q "SELECT timeframe, quality, count(*) AS rows,
          to_timestamp(max(open_time_ms)/1000) AS latest
   FROM candles
   WHERE open_time_ms >= (extract(epoch FROM now())*1000)::bigint - 86400000
   GROUP BY timeframe, quality ORDER BY timeframe, quality"

echo "=== Active-symbol 1m freshness (bounded to 24h; stale means >2m behind) ==="
q "WITH bounds AS (
       SELECT (floor(extract(epoch FROM now())*1000/60000)*60000-60000)::bigint AS expected_open
     ), active AS (
       SELECT s.symbol,
              (SELECT max(c.open_time_ms) FROM candles c
               WHERE c.symbol=s.symbol AND c.timeframe='1m' AND c.quality='COMPLETE'
                 AND c.open_time_ms >= (extract(epoch FROM now())*1000)::bigint - 86400000) AS latest_open
       FROM symbols s WHERE s.status='TRADING' AND s.quote_asset='USDT'
     )
   SELECT count(*) AS active_symbols,
          count(*) FILTER (WHERE a.latest_open IS NULL OR a.latest_open < b.expected_open-120000) AS stale_symbols,
          to_timestamp(b.expected_open/1000) AS expected_latest_closed
   FROM active a CROSS JOIN bounds b GROUP BY b.expected_open"
q "WITH bounds AS (
       SELECT (floor(extract(epoch FROM now())*1000/60000)*60000-60000)::bigint AS expected_open
     )
   SELECT s.symbol, to_timestamp(max(c.open_time_ms)/1000) AS latest_complete_1m,
          round((b.expected_open-max(c.open_time_ms))/60000.0,1) AS minutes_behind
   FROM symbols s CROSS JOIN bounds b
   LEFT JOIN candles c ON c.symbol=s.symbol AND c.timeframe='1m' AND c.quality='COMPLETE'
      AND c.open_time_ms >= (extract(epoch FROM now())*1000)::bigint - 86400000
   WHERE s.status='TRADING' AND s.quote_asset='USDT'
   GROUP BY s.symbol,b.expected_open
   HAVING max(c.open_time_ms) IS NULL OR max(c.open_time_ms) < b.expected_open-120000
   ORDER BY max(c.open_time_ms) NULLS FIRST LIMIT 10"

echo "=== Size per table ==="
q "SELECT coalesce(p.relname, c.relname) AS tbl, pg_size_pretty(sum(pg_total_relation_size(c.oid))) AS size
   FROM pg_class c
   LEFT JOIN pg_inherits i ON i.inhrelid = c.oid
   LEFT JOIN pg_class p ON p.oid = i.inhparent
   WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace
   GROUP BY 1 ORDER BY sum(pg_total_relation_size(c.oid)) DESC"

echo "=== Liquidations and stream gaps (last 24h) ==="
q "SELECT count(*) AS liquidations_last_hour FROM liquidations
   WHERE trade_time_ms > (extract(epoch FROM now())*1000)::bigint - 3600000"
q "SELECT stream, recoverable, recovery_status, count(*) AS gaps,
          round(avg((ended_ms-started_ms)/1000.0),1) AS avg_seconds,
          to_timestamp(max(started_ms)/1000) AS latest_start
   FROM stream_gaps
   WHERE started_ms >= (extract(epoch FROM now())*1000)::bigint - 86400000
   GROUP BY stream, recoverable, recovery_status
   ORDER BY stream, recoverable, recovery_status"
