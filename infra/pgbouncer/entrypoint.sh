#!/bin/sh
# PgBouncer for DevSync (spec §15.2; D451, D468, D469, D479).
# The config and the password list are written at start to the container's tmpfs (mode 0600)
# from environment variables; nothing secret is in the image, the repository or a log.
set -eu
umask 077

: "${PGB_APP_PASSWORD:?PGB_APP_PASSWORD is empty: run make env}"
: "${PGB_WORKER_PASSWORD:?PGB_WORKER_PASSWORD is empty: run make env}"
PGB_READONLY_PASSWORD="${PGB_READONLY_PASSWORD:-}"
PGB_POSTGRES_HOST="${PGB_POSTGRES_HOST:-postgres}"
PGB_POOL_APP="${PGB_POOL_APP:-20}"
PGB_POOL_WORKER="${PGB_POOL_WORKER:-10}"
PGB_RESERVE="${PGB_RESERVE:-5}"
PGB_MAX_DB_CONNECTIONS="${PGB_MAX_DB_CONNECTIONS:-40}"
PGB_MAX_CLIENT_CONN="${PGB_MAX_CLIENT_CONN:-400}"

for n in "$PGB_POOL_APP" "$PGB_POOL_WORKER" "$PGB_RESERVE" "$PGB_MAX_DB_CONNECTIONS" "$PGB_MAX_CLIENT_CONN"; do
  case "$n" in ''|*[!0-9]*) echo "pgbouncer: pool sizes must be whole numbers" >&2; exit 1 ;; esac
done
case "$PGB_POSTGRES_HOST" in ''|*[!A-Za-z0-9._-]*) echo "pgbouncer: bad PGB_POSTGRES_HOST" >&2; exit 1 ;; esac

dir=/tmp/pgbouncer
mkdir -p "$dir"

# userlist.txt: "name" "password", a double quote inside written twice (PgBouncer's format).
quote() { printf '"%s"' "$(printf '%s' "$1" | sed 's/"/""/g')"; }
{
  printf '%s %s\n' "$(quote devsync_app)" "$(quote "$PGB_APP_PASSWORD")"
  printf '%s %s\n' "$(quote devsync_worker)" "$(quote "$PGB_WORKER_PASSWORD")"
  if [ -n "$PGB_READONLY_PASSWORD" ]; then
    printf '%s %s\n' "$(quote devsync_readonly)" "$(quote "$PGB_READONLY_PASSWORD")"
  fi
} > "$dir/userlist.txt"
stats_users=""
[ -n "$PGB_READONLY_PASSWORD" ] && stats_users="devsync_readonly"
unset PGB_APP_PASSWORD PGB_WORKER_PASSWORD PGB_READONLY_PASSWORD

cat > "$dir/pgbouncer.ini" <<INI
[databases]
* = host=${PGB_POSTGRES_HOST} port=5432

[users]
devsync_app = pool_size=${PGB_POOL_APP}
devsync_worker = pool_size=${PGB_POOL_WORKER}

[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
unix_socket_dir =
auth_type = scram-sha-256
auth_file = ${dir}/userlist.txt
pool_mode = transaction
default_pool_size = 2
reserve_pool_size = ${PGB_RESERVE}
reserve_pool_timeout = 1
max_db_connections = ${PGB_MAX_DB_CONNECTIONS}
max_client_conn = ${PGB_MAX_CLIENT_CONN}
max_prepared_statements = 200
; Ignored at the pooler: the roles' ALTER ROLE values apply instead (D469).
ignore_startup_parameters = statement_timeout,lock_timeout,idle_in_transaction_session_timeout,extra_float_digits
server_reset_query =
server_check_query = select 1
; After Postgres comes back, try again within a second; the default (15 s) kept the API on
; 503 for 30 s after Postgres was healthy (chaos, D496). Connect bound as the API's (3 s).
server_login_retry = 1
server_connect_timeout = 3
server_idle_timeout = 300
query_wait_timeout = 10
client_tls_sslmode = disable
server_tls_sslmode = disable
stats_users = ${stats_users}
log_connections = 0
log_disconnections = 0
log_pooler_errors = 1
INI

exec pgbouncer "$dir/pgbouncer.ini"
