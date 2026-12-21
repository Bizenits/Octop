#!/usr/bin/env bash
# Start a fake model, a Mindpool server instance and a work instance under $ROOT (default /tmp/mp).
set -euo pipefail
ROOT=${ROOT:-/tmp/mp}
REPO=$(cd "$(dirname "$0")/../../../.." && pwd)
PY="$REPO/.venv/bin/python"; OCTOP="$REPO/.venv/bin/octop"
pkill -f "octop run" || true; pkill -f fake_openai.py || true; sleep 2
rm -rf "$ROOT"; mkdir -p "$ROOT/logs" "$ROOT/proj/docs"
echo "# 项目说明" > "$ROOT/proj/README.md"; echo "secret" > "$ROOT/outside.txt"; ln -s "$ROOT/outside.txt" "$ROOT/proj/link.txt"
# Use the built theme when it exists, so the pages can be checked in a browser too.
THEME_DIR="$REPO/mindpool/theme/build/mindpool-workbench"
theme(){ if [ -d "$THEME_DIR" ]; then mkdir -p "$1/themes"; cp -r "$THEME_DIR" "$1/themes/"; echo mindpool-workbench; else echo default; fi; }
nohup "$PY" "$REPO/mindpool/ext/tests/e2e/fake_openai.py" 19100 > "$ROOT/logs/fake.log" 2>&1 &
export OCTOP_HOME="$ROOT/server"
"$OCTOP" init --admin-username admin --admin-password 'Adm1n-pass-123!' --yes >/dev/null
"$OCTOP" user create alice --password 'Alice-pass-123!' --role user >/dev/null
"$OCTOP" provider create --name upstream --kind openai --base-url http://127.0.0.1:19100/v1 --api-key sk-upstream-secret --models '[{"id":"fake-chat","name":"Fake Chat","context_window":32000}]' >/dev/null
OCTOP_THEME=$(theme "$OCTOP_HOME") MINDPOOL_ROLE=server OCTOP_PORT=18090 nohup "$OCTOP" run > "$ROOT/logs/server.log" 2>&1 &
export OCTOP_HOME="$ROOT/work"
"$OCTOP" init --admin-username me --admin-password 'Me-pass-12345!' --yes >/dev/null
sleep 10
OCTOP_THEME=$(theme "$OCTOP_HOME") MINDPOOL_ROLE=work MINDPOOL_SERVER_URL=http://127.0.0.1:18090 OCTOP_PORT=18089 nohup "$OCTOP" run > "$ROOT/logs/work.log" 2>&1 &
for _ in $(seq 1 60); do curl -sf http://127.0.0.1:18089/api/mindpool/info >/dev/null 2>&1 && break; sleep 1; done
echo up
