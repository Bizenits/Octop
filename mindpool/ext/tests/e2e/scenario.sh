#!/usr/bin/env bash
# End-to-end walk through batch 1 against up.sh. Prints one line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; H="authorization: Bearer $WT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
CODE=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["pending"]["user_code"]')
echo "1 enroll code: $CODE"
curl -s "$S/api/mindpool/enroll/lookup?code=$CODE" -H "authorization: Bearer $AT" | j '"  lookup:", d["status"], d["device"]["name"]'
# The approval page sends the browser back to this computer; follow it like a browser would.
BACK=$(curl -s -X POST $S/api/mindpool/enroll/decide -H "authorization: Bearer $AT" -H 'content-type: application/json' -d "{\"user_code\":\"$CODE\",\"approve\":true}" | j 'd.get("redirect","")')
[ -n "$BACK" ] && curl -s -o /dev/null "$BACK"; sleep 2
curl -s $W/api/mindpool/client/status -H "$H" | j '"2 status:", d["status"], d["user"].get("label"), d["policy"]["models"]'
# AI stays off until the notice is confirmed (batch 3; records.sh covers the refusal).
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H 'content-type: application/json' -d "{\"version\":$V}" | j '"   notice pending:", d["notice"]["pending"]'
curl -s -X POST $W/api/mindpool/projects -H "$H" -H 'content-type: application/json' -d '{"path":"/tmp/mp/proj"}' > /tmp/mp/p.json
P=$(j 'd["project_id"]' < /tmp/mp/p.json); A=$(j 'd["agent_id"]' < /tmp/mp/p.json); echo "$A" > /tmp/mp/agent
j '"3 project:", d["name"], d["alias"], d["overview"]["kinds"], d["overview"]["key_files"]' < /tmp/mp/p.json
C="$PY $E/chat.py $W $WT $A"
$C 'CALL write_file {"file_path":"/docs/plan.md","content":"第一版计划\n"}' 2>&1 | grep -q '"done"' && echo "4 write turn done: $(cat /tmp/mp/proj/docs/plan.md)"
$C 'CALL read_file {"file_path":"/link.txt"}' 2>&1 | grep -o 'Error: [^"]*' | head -1 | sed 's/^/5 symlink escape: /'
$C 'CALL read_file {"file_path":"/../outside.txt"}' 2>&1 | grep -o 'Error: [^"]*' | head -1 | sed 's/^/6 traversal: /'
$C 'CALL delete {"file_path":"/README.md"}' 2>&1 | grep -o 'hitl_required' | head -1 | sed 's/^/7 delete asks: /'; test -f /tmp/mp/proj/README.md && echo "  README kept"
curl -s -X PUT "$W/api/agents/$A/computer-use" -H "$H" -H 'content-type: application/json' -d '{"enabled":true}' | j '"  computer use in a project:", d.get("code")'
test -d /tmp/mp/proj/tmp && echo "8 STRAY NESTED DIR" || echo "8 no stray nested dir"
curl -s "$W/api/mindpool/projects/$P/turns" -H "$H" | j '"9 turns:", [(t["title"][:12], [f["rel"]+":"+f["op"] for f in t["files"]]) for t in d]'
curl -s "$W/api/mindpool/projects/$P/results" -H "$H" | j '"10 results:", [(r["path"], r["size"]) for r in d]'
curl -s $S/api/mindpool/admin/sessions -H "authorization: Bearer $ADT" | j '"11 sessions:", [(s["user_label"], s["project_alias"], s["calls"], s["total_tokens"]) for s in d]'
DT=$(python3 -c 'import json;print(json.load(open("/tmp/mp/work/mindpool/client.json"))["device_token"])')
curl -s -X POST $S/api/mindpool/gw/v1/chat/completions -H "authorization: Bearer $DT" -H 'content-type: application/json' -d '{"model":"fake-chat","messages":[{"role":"user","content":"hi"}]}' | j '"12 gateway without ticket:", d["error"]["code"]'
curl -s -X POST $S/api/mindpool/gw/v1/chat/completions -H 'content-type: application/json' -d '{"model":"fake-chat","messages":[]}' | j '"13 gateway without token:", d["error"]["code"]'
curl -s -X POST $W/api/admin/providers -H "$H" -H 'content-type: application/json' -d '{"name":"x","kind":"openai"}' | j '"14 local provider add:", d.get("code")'
rw(){ curl -s -X POST "$W/api/mindpool/projects/$P/turns/$1/$2/rewind" -H "$H" -H 'content-type: application/json' -d "$3"; }
# The turn that touched a file: two quick turns can share a second, so "newest" is ambiguous.
turn_of(){ curl -s "$W/api/mindpool/projects/$P/turns" -H "$H" | j "next(t['thread_id']+' '+t['message_id'] for t in d if any(f['rel']=='$1' for f in t['files']))"; }
$C 'CALL write_file {"file_path":"/README.md","content":"被 AI 改过\n"}' >/dev/null 2>&1
set -- $(turn_of README.md); rw $1 $2 '{}' | j '"16 preview:", d["safe"], d["can_apply"]'
rw $1 $2 '{"apply":true}' | j '"   applied:", d["applied"]'; echo "   README now: $(cat /tmp/mp/proj/README.md)"
$C 'CALL write_file {"file_path":"/docs/notes.md","content":"AI 写的\n"}' >/dev/null 2>&1
echo "我手动改了" > /tmp/mp/proj/docs/notes.md
set -- $(turn_of docs/notes.md); rw $1 $2 '{}' | j '"17 changed outside:", d["changed_outside"], d["can_apply"]'
rw $1 $2 '{"apply":true}' | j '"   apply without consent:", d.get("message")'
rw $1 $2 '{"apply":true,"overwrite":["docs/notes.md"]}' | j '"   apply with consent:", d["applied"]'; test -f /tmp/mp/proj/docs/notes.md && echo "   notes.md still there" || echo "   notes.md removed"
curl -s -X POST $W/api/mindpool/client/sync -H "$H" >/dev/null; curl -s $S/api/mindpool/admin/events -H "authorization: Bearer $ADT" | j '"15 events:", len(d), sorted({(e["payload"].get("project_alias"), e["level"]) for e in d})'
DID=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["device"]["device_id"]')
curl -s -X POST $S/api/mindpool/admin/devices/$DID/revoke -H "authorization: Bearer $ADT" | j '"18 revoke:", d'
curl -s -X POST $W/api/mindpool/client/sync -H "$H" | j '"   client:", d["status"], d["last_error"]'
curl -s -o /dev/null -w "   agents API: HTTP %{http_code}\n" $W/api/agents -H "$H"
