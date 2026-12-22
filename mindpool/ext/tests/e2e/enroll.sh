#!/usr/bin/env bash
# After up.sh: enroll the work instance as alice and create the test project.
set -euo pipefail
E=$(cd "$(dirname "$0")" && pwd)
. "$E/env.sh"; H="authorization: Bearer $WT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
CODE=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["pending"]["user_code"]')
BACK=$(curl -s -X POST $S/api/mindpool/enroll/decide -H "authorization: Bearer $AT" -H 'content-type: application/json' -d "{\"user_code\":\"$CODE\",\"approve\":true}" | j 'd.get("redirect","")')
[ -n "$BACK" ] && curl -s -o /dev/null "$BACK"; sleep 2
curl -s -X POST $W/api/mindpool/projects -H "$H" -H 'content-type: application/json' -d '{"path":"/tmp/mp/proj"}' > /tmp/mp/p.json
python3 -c "import json;d=json.load(open('/tmp/mp/p.json'));print('enrolled; project', d['alias'], d['agent_id'])"
python3 -c "import json;print(json.load(open('/tmp/mp/p.json'))['agent_id'])" > /tmp/mp/agent
