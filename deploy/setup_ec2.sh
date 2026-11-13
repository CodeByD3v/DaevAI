#!/usr/bin/env bash
#
# DaevAI data-collector setup for a fresh Ubuntu 24.04 server
# (written for an AWS EC2 t4g.small, ARM64; also works on x86_64).
#
# Run it as the normal login user (ubuntu), NOT as root, from the project
# folder that holds main.py:
#
#     bash deploy/setup_ec2.sh
#
# What it does, in order (safe to run again; it never overwrites .env):
#   1. checks disk and memory, installs PostgreSQL 16 and Python tooling
#   2. adds swap and tunes PostgreSQL for a small machine (local access only)
#   3. creates the database, a Python 3.13 environment (collector packages only)
#      and a .env file (asks for your Binance read-only key)
#   4. runs the migrations, tools/check_database.py and the Binance smoke test
#   5. installs a systemd service (restarts on a crash, clean shutdown on stop),
#      a disk-space guard and the `daevai-status` command, then starts it
#
# Optional settings (environment variables):
#   TRADES_RETENTION_DAYS=2        keep only the newest N days of trades
#   MARK_PRICE_SAMPLE_SECONDS=60   store one mark price per symbol per N seconds
#   SWAP_GB=2   SKIP_SMOKE=1   NO_START=1   ALLOW_SMALL_DISK=1
#   BINANCE_API_KEY / BINANCE_API_SECRET   (optional; public data needs no key)
#   NO_BINANCE_KEY=1                       (skip the key prompt, no key)

set -Eeuo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="$(id -un)"
DB_NAME="${DB_NAME:-daevai}"
DB_USER="${DB_USER:-daevai}"
SWAP_GB="${SWAP_GB:-2}"
TRADES_RETENTION_DAYS="${TRADES_RETENTION_DAYS:-2}"
MARK_PRICE_SAMPLE_SECONDS="${MARK_PRICE_SAMPLE_SECONDS:-60}"
SKIP_SMOKE="${SKIP_SMOKE:-0}"
NO_START="${NO_START:-0}"
ALLOW_SMALL_DISK="${ALLOW_SMALL_DISK:-0}"
MIN_FREE_GB=25

say()  { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }
trap 'printf "\nSetup stopped at line %s. Fix the problem above and run the script again.\n" "$LINENO" >&2' ERR

# ---------------------------------------------------------------- 0. checks
say "Checking the machine"
[[ $EUID -ne 0 ]] || die "Run this as a normal user (for example ubuntu), not root. It uses sudo where needed."
command -v sudo >/dev/null || die "sudo is required."
sudo -n true 2>/dev/null || die "sudo asks for a password. On an EC2 Ubuntu instance the ubuntu user has passwordless sudo; run this as that user."
[[ -f "$APP_DIR/main.py" && -f "$APP_DIR/alembic.ini" ]] || die "Cannot find main.py and alembic.ini in $APP_DIR. Keep this script inside the project's deploy/ folder."
[[ -f "$APP_DIR/deploy/requirements-collector.txt" ]] || die "deploy/requirements-collector.txt is missing."
if grep -q $'\r' "$APP_DIR/deploy/requirements-collector.txt"; then
  die "Windows line endings found. Run:  sed -i 's/\\r\$//' $APP_DIR/deploy/*.sh $APP_DIR/deploy/*.txt  and start again."
fi

. /etc/os-release
[[ "${ID:-}" == "ubuntu" ]] || warn "Written for Ubuntu 24.04; this is ${PRETTY_NAME:-unknown}."

mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
free_gb=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
echo "Memory: ${mem_mb} MB   Free disk: ${free_gb} GB   Architecture: $(uname -m)"
(( mem_mb >= 1800 )) || warn "Less than 2 GiB of RAM. PostgreSQL and the collector will be tight; use at least a t4g.small."
if (( free_gb < MIN_FREE_GB )); then
  [[ "$ALLOW_SMALL_DISK" == "1" ]] || die "Only ${free_gb} GB free (need ${MIN_FREE_GB}+; 48 hours of collection needs about 35 GB with the default settings). Enlarge the volume to 60 GB, or set ALLOW_SMALL_DISK=1 to ignore this."
  warn "Continuing with little disk space (ALLOW_SMALL_DISK=1)."
fi

# ---------------------------------------------------------------- 1. packages
say "Installing packages (PostgreSQL, Python tooling)"
sudo DEBIAN_FRONTEND=noninteractive apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  -o Dpkg::Options::=--force-confold \
  postgresql postgresql-client python3-venv python3-pip curl ca-certificates cron openssl

PG_VER="$(ls /etc/postgresql | sort -V | tail -1)"
[[ -n "$PG_VER" ]] || die "PostgreSQL did not install."
echo "PostgreSQL version: $PG_VER"

# ---------------------------------------------------------------- 2. swap + tuning
say "Swap and PostgreSQL tuning"
if [[ "$(swapon --noheadings | wc -l)" -eq 0 && ! -e /swapfile ]]; then
  sudo fallocate -l "${SWAP_GB}G" /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  echo "Created ${SWAP_GB} GB swap."
else
  echo "Swap already present; leaving it alone."
fi
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-daevai.conf >/dev/null
sudo sysctl -q -p /etc/sysctl.d/99-daevai.conf

shared_mb=$(( mem_mb / 8 )); (( shared_mb < 128 )) && shared_mb=128; (( shared_mb > 512 )) && shared_mb=512
cache_mb=$(( mem_mb * 40 / 100 ))
# synchronous_commit=off: a power cut can lose the last fraction of a second of
# commits but never corrupts the database. Fine for a live feed that is
# re-collected anyway, and it makes the constant stream of writes much cheaper.
sudo tee "/etc/postgresql/${PG_VER}/main/conf.d/90-daevai.conf" >/dev/null <<EOF
# Written by DaevAI deploy/setup_ec2.sh
listen_addresses = 'localhost'
max_connections = 40
shared_buffers = ${shared_mb}MB
effective_cache_size = ${cache_mb}MB
work_mem = 4MB
maintenance_work_mem = 64MB
wal_buffers = 16MB
checkpoint_timeout = 15min
checkpoint_completion_target = 0.9
max_wal_size = 2GB
min_wal_size = 256MB
synchronous_commit = off
random_page_cost = 1.1
effective_io_concurrency = 200
log_min_duration_statement = 5000
EOF
sudo systemctl enable postgresql >/dev/null 2>&1 || true
sudo systemctl restart postgresql
for _ in $(seq 1 30); do sudo -u postgres pg_isready -q && break; sleep 1; done
sudo -u postgres pg_isready -q || die "PostgreSQL did not come up. Check: sudo journalctl -u postgresql -n 50"

# ---------------------------------------------------------------- 3a. .env
say "Configuration (.env)"
ENV_FILE="$APP_DIR/.env"
if [[ -f "$ENV_FILE" ]]; then
  echo ".env already exists; keeping it (not overwritten)."
  chmod 600 "$ENV_FILE"
  PG_PASS="$(grep -E '^POSTGRES_PASSWORD=' "$ENV_FILE" | head -1 | cut -d= -f2- || true)"
  [[ -n "${PG_PASS:-}" ]] || die ".env has no POSTGRES_PASSWORD. Delete .env and rerun to create a fresh one."
else
  KEY="${BINANCE_API_KEY:-}"
  SECRET="${BINANCE_API_SECRET:-}"
  # The collector only reads PUBLIC market data (candles, trades, funding,
  # open interest, liquidations, mark prices), which needs no API key. A key is
  # optional; leave it blank (or set NO_BINANCE_KEY=1) and nothing will prompt.
  if [[ -z "$KEY" || -z "$SECRET" ]] && [[ "${NO_BINANCE_KEY:-0}" != "1" ]] && [[ -t 0 ]]; then
    PUB_IP=""
    TOKEN="$(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' || true)"
    [[ -n "$TOKEN" ]] && PUB_IP="$(curl -s -m 2 -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/public-ipv4 || true)"
    [[ -n "$PUB_IP" ]] && echo "This server's public IP is $PUB_IP (whitelist it on the API key if you restrict by IP)."
    echo "A Binance key is OPTIONAL (public data needs none). Press Enter at the first prompt to skip."
    echo "If you do use one, make it READ-ONLY (no trading, no withdrawals)."
    read -r -p "Binance API key (Enter to skip): " KEY
    if [[ -n "$KEY" ]]; then
      read -r -s -p "Binance API secret (not shown): " SECRET; echo
    fi
  fi
  if [[ -z "$KEY" || -z "$SECRET" ]]; then
    KEY=""; SECRET=""
    echo "No Binance API key set: the collector will use public market data only."
  fi
  PG_PASS="$(openssl rand -hex 16)"
  ( umask 077
    cat > "$ENV_FILE" <<EOF
ENVIRONMENT=local
BINANCE_API_KEY=${KEY}
BINANCE_API_SECRET=${SECRET}
BINANCE_TESTNET=false
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=${DB_NAME}
POSTGRES_USER=${DB_USER}
POSTGRES_PASSWORD=${PG_PASS}
COLLECT_LIQUIDATIONS=true
TRADES_RETENTION_DAYS=${TRADES_RETENTION_DAYS}
MARK_PRICE_SAMPLE_SECONDS=${MARK_PRICE_SAMPLE_SECONDS}
LOG_LEVEL=INFO
LOG_FORMAT=json
EOF
  )
  chmod 600 "$ENV_FILE"
  echo "Created .env (permissions 600): mainnet, trades kept ${TRADES_RETENTION_DAYS} days, mark prices every ${MARK_PRICE_SAMPLE_SECONDS}s."
fi

# ---------------------------------------------------------------- 3b. database
say "Creating the database and user"
sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 -v pw="$PG_PASS" -v dbuser="$DB_USER" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'dbuser', :'pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'dbuser')
\gexec
SELECT format('ALTER ROLE %I PASSWORD %L', :'dbuser', :'pw')
\gexec
SQL
if ! sudo -u postgres psql -X -tAc "SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'" | grep -q 1; then
  sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 -c \
    "CREATE DATABASE \"${DB_NAME}\" OWNER \"${DB_USER}\" ENCODING 'UTF8' LC_COLLATE 'C.UTF-8' LC_CTYPE 'C.UTF-8' TEMPLATE template0"
  echo "Created database ${DB_NAME}."
else
  echo "Database ${DB_NAME} already exists."
fi

# ---------------------------------------------------------------- 3c. python
say "Python 3.13 environment"
BOOT="$HOME/.local/share/daevai-bootstrap"
if [[ ! -x "$BOOT/bin/uv" ]]; then
  python3 -m venv "$BOOT"
  "$BOOT/bin/pip" install -q --upgrade pip uv
fi
UV="$BOOT/bin/uv"
"$UV" python find 3.13 >/dev/null 2>&1 || "$UV" python install 3.13
if [[ ! -x "$APP_DIR/.venv/bin/python" ]]; then
  "$UV" venv --python 3.13 "$APP_DIR/.venv"
fi
"$UV" pip install -q --python "$APP_DIR/.venv/bin/python" -r "$APP_DIR/deploy/requirements-collector.txt"
"$APP_DIR/.venv/bin/python" --version

# ---------------------------------------------------------------- 4. verify
say "Running migrations and checks"
cd "$APP_DIR"
PY="$APP_DIR/.venv/bin/python"
"$PY" -m alembic upgrade head
"$PY" tools/check_database.py || die "tools/check_database.py failed. Fix this before collecting."

if [[ "$SKIP_SMOKE" == "1" ]]; then
  warn "Skipping the Binance smoke test (SKIP_SMOKE=1)."
else
  echo "Checking that Binance is reachable from this server (about 1 minute)..."
  if ! "$PY" tools/smoke_test_binance.py; then
    die "Binance checks failed from this server. An HTTP 451 means Binance blocks this region, so collection here is pointless: use another region (for example Mumbai or Tokyo). Other errors: read the lines above."
  fi
fi

# ---------------------------------------------------------------- 5. service
say "Installing the service, disk guard and status command"
sudo tee /etc/systemd/system/daevai.service >/dev/null <<EOF
[Unit]
Description=DaevAI market data collector
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
Type=simple
User=${APP_USER}
WorkingDirectory=${APP_DIR}
Environment=PYTHONUNBUFFERED=1
ExecStart=${APP_DIR}/.venv/bin/python main.py
Restart=on-failure
RestartSec=10
TimeoutStopSec=60
LimitNOFILE=65536
SyslogIdentifier=daevai

[Install]
WantedBy=multi-user.target
EOF

sudo mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=1G\n' | sudo tee /etc/systemd/journald.conf.d/daevai.conf >/dev/null
sudo systemctl restart systemd-journald

# Automatic OS updates must not restart Postgres mid-collection (a nightly
# update once did, for 3 seconds, and a batch of writes was lost). Postgres is
# excluded from unattended upgrades, and needrestart only lists services that
# need a restart instead of restarting them. Security updates for everything
# else still install; apply Postgres updates by hand at a quiet moment.
say "Stopping automatic updates from restarting PostgreSQL"
printf 'Unattended-Upgrade::Package-Blacklist:: "postgresql.*";\n' | sudo tee /etc/apt/apt.conf.d/52daevai-no-db-upgrade >/dev/null
sudo mkdir -p /etc/needrestart/conf.d
printf '$nrconf{restart} = "l";\n' | sudo tee /etc/needrestart/conf.d/90-daevai.conf >/dev/null

# Stops the collector cleanly if the disk gets nearly full, so PostgreSQL never
# has to run out of space mid-write.
sudo tee /usr/local/bin/daevai-disk-guard >/dev/null <<'EOF'
#!/bin/sh
USE=$(df --output=pcent / | tail -1 | tr -dc 0-9)
if [ "${USE:-0}" -ge 92 ] && systemctl is-active --quiet daevai; then
  logger -t daevai-disk-guard "root disk ${USE}% full: stopping daevai to protect PostgreSQL"
  systemctl stop daevai
fi
EOF
sudo chmod 755 /usr/local/bin/daevai-disk-guard
echo '*/5 * * * * root /usr/local/bin/daevai-disk-guard' | sudo tee /etc/cron.d/daevai-disk-guard >/dev/null
sudo chmod 644 /etc/cron.d/daevai-disk-guard

sudo install -m 755 "$APP_DIR/deploy/daevai-status.sh" /usr/local/bin/daevai-status
sudo systemctl daemon-reload
sudo systemctl enable daevai >/dev/null 2>&1

if [[ "$NO_START" == "1" ]]; then
  say "Not starting (NO_START=1). Start it with: sudo systemctl start daevai"
else
  sudo systemctl restart daevai
  sleep 8
  sudo systemctl is-active --quiet daevai || die "The service did not stay up. See: sudo journalctl -u daevai -n 80"
  say "Collector is running"
fi

cat <<EOF

Done. Useful commands:
  daevai-status                         one-page health report
  sudo journalctl -u daevai -f          live log (Ctrl+C leaves it running)
  sudo systemctl stop daevai            clean stop (flushes the last buffered data)
  sudo systemctl start daevai           start again

The collector starts on its own after a reboot and restarts after a crash.
It stops itself, cleanly, if the disk passes 92% full.
EOF