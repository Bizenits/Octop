#!/usr/bin/env bash
# Upgrade drill: an older checkout makes data with its own e2e scripts, then this
# checkout's code starts on the same data and must keep it and work.
#   drill.sh /path/to/old/checkout        (SQLite)
#   SERVER_DB=postgresql://… drill.sh …   (the server on PostgreSQL)
set -uo pipefail
OLD=$(cd "$1" && pwd)
NEW=$(cd "$(dirname "$0")/../../../.." && pwd)
U="$NEW/mindpool/ext/tests/upgrade"; OE="$OLD/mindpool/ext/tests/e2e"; NE="$NEW/mindpool/ext/tests/e2e"
OUT=${OUT:-/tmp/drill}; rm -rf "$OUT"; mkdir -p "$OUT"
echo "1 old version: $(cat "$OLD/mindpool/VERSION")"
if [ -n "${SERVER_DB:-}" ]; then
  # Older up.sh has no PostgreSQL switch: run its server on the database through the env.
  "$NEW/.venv/bin/python" - "$SERVER_DB" <<'PYEOF'
import sys, urllib.parse, psycopg
u = urllib.parse.urlparse(sys.argv[1]); name = u.path.lstrip("/")
with psycopg.connect(sys.argv[1].replace("/" + name, "/postgres", 1), autocommit=True) as c:
    c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'); c.execute(f'CREATE DATABASE "{name}"')
PYEOF
  export OCTOP_DATABASE_URL="$SERVER_DB"
  # The old up.sh would also put the work instance on it; give the work side its own home only.
  sed 's#^export OCTOP_HOME="\$ROOT/work"#unset OCTOP_DATABASE_URL; export OCTOP_HOME="$ROOT/work"#' "$OE/up.sh" > "$OUT/old-up.sh"
  cp "$OUT/old-up.sh" "$OE/.drill-up.sh"; UP="$OE/.drill-up.sh"
else
  UP="$OE/up.sh"
fi
bash "$UP" > "$OUT/old-up.log" 2>&1; rm -f "$OE/.drill-up.sh"
echo "   old up: $(tail -1 "$OUT/old-up.log")"
bash "$OE/enroll.sh" > "$OUT/old-enroll.log" 2>&1; echo "   $(tail -1 "$OUT/old-enroll.log")"
for s in records.sh insight.sh knowledge.sh departments.sh; do
  timeout 900 bash "$OE/$s" > "$OUT/old-$s.log" 2>&1; echo "   old $s: $(grep -c '' "$OUT/old-$s.log") lines"
done
unset OCTOP_DATABASE_URL
. "$NE/env.sh"
# Let the work computer send its queued records first (it sends every minute).
for _ in $(seq 1 12); do
  N1=$(curl -s "$S/api/mindpool/admin/records?limit=500" -H "authorization: Bearer $ADT" | python3 -c 'import sys,json;print(len(json.load(sys.stdin)))')
  sleep 30
  N2=$(curl -s "$S/api/mindpool/admin/records?limit=500" -H "authorization: Bearer $ADT" | python3 -c 'import sys,json;print(len(json.load(sys.stdin)))')
  [ "$N1" = "$N2" ] && break
done
"$NEW/.venv/bin/python" "$U/snapshot.py" "$S" "$ADT" "$W" "$WT" > "$OUT/before.json"
echo "2 before: $(python3 -c "import json;d=json.load(open('$OUT/before.json'));print(d['version'].get('version'), 'records', d['records'], 'knowledge', d['knowledge'], 'usage rows', d['usage_rows'])")"

ROOT=/tmp/mp bash "$U/restart.sh" > "$OUT/restart.log" 2>&1; echo "3 new code: $(tail -1 "$OUT/restart.log")"
sleep 20
. "$NE/env.sh"
curl -s -X POST "$W/api/mindpool/client/sync" -H "authorization: Bearer $WT" >/dev/null; sleep 3
"$NEW/.venv/bin/python" "$U/snapshot.py" "$S" "$ADT" "$W" "$WT" > "$OUT/after.json"
python3 - "$OUT/before.json" "$OUT/after.json" <<'PYEOF'
import json, sys
b, a = (json.load(open(p)) for p in sys.argv[1:3])
print("   version now:", a["version"].get("version"))
lost = [i for i in b["record_bodies"] if i not in a["record_bodies"]]
changed = [i for i, h in b["record_bodies"].items() if i in a["record_bodies"] and a["record_bodies"][i] != h]
print(f"   records: {len(b['record_bodies'])} before, {len(a['record_bodies'])} after, lost {len(lost)}, bodies changed {len(changed)}")
for k in ("usage_rows", "usage_tokens", "departments", "policy_version", "policy_models",
          "devices", "knowledge"):
    print(f"   {k}: {'kept' if a[k] == b[k] else 'CHANGED ' + json.dumps([b[k], a[k]], ensure_ascii=False)[:300]}")
print("   client:", a["client"])
PYEOF
H="authorization: Bearer $WT"; J='content-type: application/json'
V=$(curl -s $W/api/mindpool/client/status -H "$H" | python3 -c 'import sys,json;print(json.load(sys.stdin)["notice"]["version"])')
curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null
"$NEW/.venv/bin/python" "$NE/chat.py" $W $WT $(cat /tmp/mp/agent) "升级后的第一轮" 2>&1 | grep -c '"done"\|done' | sed 's/^/4 a turn after the upgrade, done lines: /'
curl -s "$S/api/mindpool/admin/health" -H "authorization: Bearer $ADT" | python3 -c 'import sys,json;d=json.load(sys.stdin);print("   health:", d["level"], [(c["key"],c["level"]) for c in d["checks"] if c["level"]!="ok"])'
curl -s "$S/api/mindpool/admin/usage?days=30" -H "authorization: Bearer $ADT" | python3 -c 'import sys,json;d=json.load(sys.stdin);print("   usage rows now:", len(d["rows"]))'
grep -c " 500 " /tmp/mp/logs/server.log | sed 's/^/   server 500s: /'
grep -c "Traceback" /tmp/mp/logs/server.log | sed 's/^/   server tracebacks: /'
