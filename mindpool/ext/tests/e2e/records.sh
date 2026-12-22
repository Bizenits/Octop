#!/usr/bin/env bash
# Batch 3 work records, against up.sh + enroll.sh. Prints one line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; H="authorization: Bearer $WT"; AH="authorization: Bearer $ADT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
A=$(cat /tmp/mp/agent); C="$PY $E/chat.py $W $WT $A"

curl -s $W/api/mindpool/client/status -H "$H" | j '"1 notice:", d["notice"]["version"], "pending", d["notice"]["pending"]'
$C 'CALL write_file {"file_path":"/docs/blocked.md","content":"x\n"}' 2>&1 | grep -o '请先在[^"]*' | head -1 | sed 's/^/2 chat before confirming: /'
test -f /tmp/mp/proj/docs/blocked.md && echo "   FILE WRITTEN" || echo "   nothing written"
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H 'content-type: application/json' -d "{\"version\":$V}" | j '"3 confirmed:", d["notice"]["confirmed"], "pending", d["notice"]["pending"]'
curl -s $S/api/mindpool/admin/consents -H "$AH" | j '"   server consents:", [(c["user_label"], c["version"]) for c in d]'

$C 'CALL write_file {"file_path":"/docs/report.md","content":"周报\napi_key=sk-abcdefghijklmnopqrstuvwx\n"}' 2>&1 | grep -q '"done"' && echo "4 full-level turn done"
echo "   waiting for upload…"; sleep 80
curl -s "$S/api/mindpool/admin/records" -H "$AH" | tee /tmp/mp/recs.json | j '"5 records:", [(r["user_label"], r["project_alias"], r["level"], r["file_count"], r["tool_count"]) for r in d]'
RID=$(j 'd[0]["id"]' < /tmp/mp/recs.json)
curl -s "$S/api/mindpool/admin/records/$RID" -H "$AH" > /tmp/mp/rec.json
j '"6 question:", d["question"][:60]' < /tmp/mp/rec.json
j '"   files:", [(f["path"], f["op"], f.get("content","")) for f in d["files"]]' < /tmp/mp/rec.json
j '"   tool args redacted:", "sk-abc" not in json.dumps(d), "redactions", d["redactions"]' < /tmp/mp/rec.json
curl -s "$S/api/mindpool/admin/record-views" -H "$AH" | j '"7 views logged:", [(v["viewer_label"], v["owner_label"], v["action"]) for v in d][:3]'
curl -s "$S/api/mindpool/me/records" -H "authorization: Bearer $AT" | j '"8 alice sees own:", len(d)'
curl -s -o /dev/null -w "   alice on admin records: HTTP %{http_code}\n" "$S/api/mindpool/admin/records" -H "authorization: Bearer $AT"

POL=$(curl -s $S/api/mindpool/admin/policy -H "$AH" | j 'json.dumps({**d["policy"], "record_level":"summary"})')
curl -s -X PUT $S/api/mindpool/admin/policy -H "$AH" -H 'content-type: application/json' -d "$POL" >/dev/null
curl -s -X POST $W/api/mindpool/client/sync -H "$H" | j '"9 level now:", d["policy"]["record_level"], "asks again:", d["notice"]["pending"]'
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H 'content-type: application/json' -d "{\"version\":$V}" | j '"   confirmed again:", d["notice"]["confirmed"]'
$C 'CALL write_file {"file_path":"/docs/summary.md","content":"摘要级别\n"}' >/dev/null 2>&1
sleep 80
NID=$(curl -s "$S/api/mindpool/admin/records?q=summary.md" -H "$AH" | j 'd[0]["id"]')
curl -s "$S/api/mindpool/admin/records/$NID" -H "$AH" | j '"10 summary record:", d["level"], "content" in json.dumps(d["files"]), "args" in json.dumps(d["tools"])'
