#!/usr/bin/env bash
# Stop whatever runs under $ROOT and start the fake services, the server and the work
# instance again on the data already there, with this checkout's code. Used after an
# older version made the data (see drill.sh). SERVER_DB: the server's PostgreSQL.
set -euo pipefail
ROOT=${ROOT:-/tmp/mp}
REPO=$(cd "$(dirname "$0")/../../../.." && pwd)
PY="$REPO/.venv/bin/python"; OCTOP="$REPO/.venv/bin/octop"
pkill -f "octop run" || true; pkill -f fake_openai.py || true; pkill -f fake_oidc.py || true
for _ in $(seq 1 30); do pgrep -f "octop run" >/dev/null || break; sleep 1; done
THEME_DIR="$REPO/mindpool/theme/build/mindpool-workbench"
theme(){ if [ -d "$THEME_DIR" ]; then mkdir -p "$1/themes"; rm -rf "$1/themes/mindpool-workbench"; cp -r "$THEME_DIR" "$1/themes/"; echo mindpool-workbench; else echo default; fi; }
E="$REPO/mindpool/ext/tests/e2e"
nohup "$PY" "$E/fake_oidc.py" 19200 >> "$ROOT/logs/oidc.log" 2>&1 &
nohup "$PY" "$E/fake_openai.py" 19100 >> "$ROOT/logs/fake.log" 2>&1 &
DB=()
if [ -n "${SERVER_DB:-}" ]; then DB=(env OCTOP_DATABASE_URL="$SERVER_DB"); fi
OCTOP_HOME="$ROOT/server" OCTOP_THEME=$(theme "$ROOT/server") MINDPOOL_FEISHU_BASE=http://127.0.0.1:19100/feishu \
  MINDPOOL_INSTANCE_ID=server-a MINDPOOL_ROLE=server MINDPOOL_ALERT_HOSTS=127.0.0.1 OCTOP_PORT=18090 \
  nohup "${DB[@]}" "$OCTOP" run >> "$ROOT/logs/server.log" 2>&1 &
for _ in $(seq 1 90); do curl -sf http://127.0.0.1:18090/api/mindpool/info >/dev/null 2>&1 && break; sleep 1; done
OCTOP_HOME="$ROOT/work" OCTOP_THEME=$(theme "$ROOT/work") MINDPOOL_ROLE=work MINDPOOL_SERVER_URL=http://127.0.0.1:18090 OCTOP_PORT=18089 \
  nohup "$OCTOP" run >> "$ROOT/logs/work.log" 2>&1 &
for _ in $(seq 1 90); do curl -sf http://127.0.0.1:18089/api/mindpool/info >/dev/null 2>&1 && break; sleep 1; done
echo restarted
