#!/usr/bin/env bash
# Start a fake model, a Mindpool server instance and a work instance under $ROOT (default /tmp/mp).
set -euo pipefail
ROOT=${ROOT:-/tmp/mp}
REPO=$(cd "$(dirname "$0")/../../../.." && pwd)
PY="$REPO/.venv/bin/python"; OCTOP="$REPO/.venv/bin/octop"
pkill -f "octop run" || true; pkill -f fake_openai.py || true; pkill -f fake_oidc.py || true
# A server still shutting down would write into the folder removed below.
for _ in $(seq 1 30); do pgrep -f "octop run" >/dev/null || break; sleep 1; done
rm -rf "$ROOT"; mkdir -p "$ROOT/logs" "$ROOT/proj/docs"
echo "# 项目说明" > "$ROOT/proj/README.md"; echo "secret" > "$ROOT/outside.txt"; ln -s "$ROOT/outside.txt" "$ROOT/proj/link.txt"
# Use the built theme when it exists, so the pages can be checked in a browser too.
THEME_DIR="$REPO/mindpool/theme/build/mindpool-workbench"
theme(){ if [ -d "$THEME_DIR" ]; then mkdir -p "$1/themes"; cp -r "$THEME_DIR" "$1/themes/"; echo mindpool-workbench; else echo default; fi; }
nohup "$PY" "$REPO/mindpool/ext/tests/e2e/fake_oidc.py" 19200 > "$ROOT/logs/oidc.log" 2>&1 &
nohup "$PY" "$REPO/mindpool/ext/tests/e2e/fake_openai.py" 19100 > "$ROOT/logs/fake.log" 2>&1 &
export OCTOP_HOME="$ROOT/server"
# SERVER_DB=postgresql://user:pass@host/db runs the server on PostgreSQL (the database
# is dropped and created again); SECOND_SERVER=1 also starts a second server on 18092.
if [ -n "${SERVER_DB:-}" ]; then
  "$PY" - "$SERVER_DB" <<'PYEOF'
import sys, urllib.parse, psycopg
u = urllib.parse.urlparse(sys.argv[1]); name = u.path.lstrip("/")
with psycopg.connect(sys.argv[1].replace("/" + name, "/postgres", 1), autocommit=True) as c:
    c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'); c.execute(f'CREATE DATABASE "{name}"')
PYEOF
  export OCTOP_DATABASE_URL="$SERVER_DB"; echo "$SERVER_DB" > "$ROOT/server_db"
fi
"$OCTOP" init --admin-username admin --admin-password 'Adm1n-pass-123!' --yes >/dev/null
"$OCTOP" user create alice --password 'Alice-pass-123!' --role user >/dev/null
"$OCTOP" provider create --name upstream --kind openai --base-url http://127.0.0.1:19100/v1 --api-key sk-upstream-secret --models '[{"id":"fake-chat","name":"Fake Chat","context_window":32000}]' >/dev/null
OCTOP_THEME=$(theme "$OCTOP_HOME") MINDPOOL_FEISHU_BASE=http://127.0.0.1:19100/feishu MINDPOOL_INSTANCE_ID=server-a MINDPOOL_ROLE=server MINDPOOL_ALERT_HOSTS=127.0.0.1 OCTOP_PORT=18090 nohup "$OCTOP" run > "$ROOT/logs/server.log" 2>&1 &
# Company sign-in: point the server's OIDC login at the fake identity provider.
for _ in $(seq 1 60); do curl -sf http://127.0.0.1:18090/api/mindpool/info >/dev/null 2>&1 && break; sleep 1; done
if [ -n "${SECOND_SERVER:-}" ]; then
  # Started once the first is up: two instances creating a new database at once collide
  # upstream. Same database, its own home folder; archives would need a shared folder in production.
  mkdir -p "$ROOT/server2"; cp -r "$OCTOP_HOME/." "$ROOT/server2/"
  OCTOP_HOME="$ROOT/server2" OCTOP_THEME=$(theme "$ROOT/server2") MINDPOOL_FEISHU_BASE=http://127.0.0.1:19100/feishu MINDPOOL_INSTANCE_ID=server-b MINDPOOL_ROLE=server MINDPOOL_ALERT_HOSTS=127.0.0.1 OCTOP_PORT=18092 nohup "$OCTOP" run > "$ROOT/logs/server2.log" 2>&1 &
fi
ADT=$(curl -s -X POST http://127.0.0.1:18090/api/auth/login -H 'content-type: application/json' -d '{"username":"admin","password":"Adm1n-pass-123!"}' | "$PY" -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -sf -X PUT http://127.0.0.1:18090/api/auth/oidc/config -H "authorization: Bearer $ADT" -H 'content-type: application/json' \
  -d '{"enabled":true,"display_name":"公司账号","issuer":"http://127.0.0.1:19200","client_id":"mindpool-test","client_secret":"test-only","scopes":"openid profile email"}' >/dev/null
unset OCTOP_DATABASE_URL
export OCTOP_HOME="$ROOT/work"
"$OCTOP" init --admin-username me --admin-password 'Me-pass-12345!' --yes >/dev/null
sleep 10
OCTOP_THEME=$(theme "$OCTOP_HOME") MINDPOOL_ROLE=work MINDPOOL_SERVER_URL=http://127.0.0.1:18090 OCTOP_PORT=18089 nohup "$OCTOP" run > "$ROOT/logs/work.log" 2>&1 &
for _ in $(seq 1 60); do curl -sf http://127.0.0.1:18089/api/mindpool/info >/dev/null 2>&1 && break; sleep 1; done
if [ -n "${SECOND_SERVER:-}" ]; then for _ in $(seq 1 60); do curl -sf http://127.0.0.1:18092/api/mindpool/info >/dev/null 2>&1 && break; sleep 1; done; fi
echo up
