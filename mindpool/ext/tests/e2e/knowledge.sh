#!/usr/bin/env bash
# Batch 9 company knowledge, against up.sh + enroll.sh + records.sh + insight.sh
# (they leave an adopted item, "周报：先写结论"). One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; H="authorization: Bearer $WT"; AH="authorization: Bearer $ADT"; ME="authorization: Bearer $AT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
A=$S/api/mindpool/admin; J='content-type: application/json'; AG=$(cat /tmp/mp/agent)
sync(){ curl -s -X POST $W/api/mindpool/client/sync -H "$H" >/dev/null; sleep 6; }
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null
ask(){ $PY $E/chat.py $W $WT $AG "$1" 2>&1; }
Q='CALL search_company_knowledge {"query":"周报 结论"}'

KID=$(curl -s "$A/knowledge?status=approved" -H "$AH" | j 'd[0]["id"]'); echo "1 adopted item: $KID"
sync; ask "$Q" | grep -o '周报：先写结论（id[^)）]*' | head -1 | sed 's/^/   work-mode expert finds: /'
ask "CALL read_company_knowledge {\"id\":\"$KID\"}" | grep -o '# 周报：先写结论' | head -1 | sed 's/^/   and reads: /'

curl -s -X POST $S/api/user-groups -H "$AH" -H "$J" -d '{"user_group_id":"law","name":"法务部"}' >/dev/null
curl -s -X PATCH $A/knowledge/$KID -H "$AH" -H "$J" -d '{"group_ids":["law"]}' >/dev/null
ask "$Q" | grep -o '公司知识库里没有找到' | head -1 | sed 's/^/2 only for legal, alice: /'
curl -s -X PATCH $A/knowledge/$KID -H "$AH" -H "$J" -d '{"group_ids":[]}' >/dev/null

M=$S/api/mindpool/mcp/knowledge
curl -s -o /dev/null -w "3 MCP while closed: HTTP %{http_code}\n" -X POST $M -H "$J" -d '{}'
curl -s -X PUT $A/knowledge-access -H "$AH" -H "$J" -d '{"work_tools":true,"mcp":true}' | j '"   opened:", d["settings"], d["mcp_url"]'
curl -s -D - -o /dev/null -X POST $M -H "$J" -d '{}' | grep -i "^HTTP\|www-auth" | tr -d '\r' | sed 's/^/   /'
$PY $E/mcp_client.py $S $AT > /tmp/mp/mcp.out 2>&1; grep -v ^TOKEN /tmp/mp/mcp.out
T=$(sed -n 's/^TOKEN //p' /tmp/mp/mcp.out)
curl -s -o /dev/null -w "4 this token elsewhere: records HTTP %{http_code}" $S/api/mindpool/me/records -H "authorization: Bearer $T"
curl -s -o /dev/null -w ", device HTTP %{http_code}\n" $S/api/mindpool/device/bundle -H "authorization: Bearer $T"
curl -s $S/api/mindpool/me/apps -H "$ME" | tee /tmp/mp/apps.json | j '"5 alice sees her apps:", [a["name"] for a in d["apps"]]'
curl -s -X POST $S/api/mindpool/me/apps/$(j 'd["apps"][0]["id"]' < /tmp/mp/apps.json)/revoke -H "$ME" | j '"   disconnected:", d["revoked"]'
curl -s -o /dev/null -w "   its token now: HTTP %{http_code}\n" -X POST $M -H "authorization: Bearer $T" -H "$J" -d '{"jsonrpc":"2.0","id":1,"method":"ping"}'
curl -s -o /dev/null -w "   sign-in page itself: HTTP %{http_code}\n" "$S/mindpool/authorize?client_id=x"

curl -s -X PUT $A/knowledge-access -H "$AH" -H "$J" -d '{"work_tools":false,"mcp":false}' >/dev/null; sync
ask "$Q" | grep -o 'search_company_knowledge is not a valid tool' | head -1 | sed 's/^/6 work-mode search closed: /'
curl -s http://127.0.0.1:19100/seen | j '"   offered to the model:", "search_company_knowledge" in d[-1]["tools"]'
curl -s -X PUT $A/knowledge-access -H "$AH" -H "$J" -d '{"work_tools":true,"mcp":false}' >/dev/null

curl -s "$A/knowledge-access/log?limit=200" -H "$AH" > /tmp/mp/klog.json
j '"7 logged:", sorted({(r["user_label"], r["via"], r["action"], r["found"]) for r in d["rows"]})' < /tmp/mp/klog.json
j '"   items by title:", sorted({i for r in d["rows"] if r["found"] for i in r["items"]})' < /tmp/mp/klog.json
j '"   search words kept:", any("周报 结论" in json.dumps(r, ensure_ascii=False) for r in d["rows"])' < /tmp/mp/klog.json
curl -s $S/api/mindpool/me/knowledge-access -H "$ME" | j '"   alice sees her own:", d["total"] > 0, {r["user_label"] for r in d["rows"]}'
curl -s -o /dev/null -w "   alice reading everyone's: HTTP %{http_code}\n" $A/knowledge-access/log -H "$ME"
curl -s $A/record-views -H "$AH" | j '"   the view is logged:", any(v["action"]=="knowledge_log" for v in d)'
