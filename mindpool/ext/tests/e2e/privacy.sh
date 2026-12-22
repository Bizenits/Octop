#!/usr/bin/env bash
# My computers and deleting one employee's data, against up.sh + enroll.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; H="authorization: Bearer $WT"; AH="authorization: Bearer $ADT"; ME="authorization: Bearer $AT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
A=$S/api/mindpool/admin/privacy; J='content-type: application/json'; AG=$(cat /tmp/mp/agent)
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null
$PY $E/chat.py $W $WT $AG 'hello' >/dev/null 2>&1
$PY $E/chat.py $W $WT $AG 'CALL search_company_knowledge {"query":"周报"}' >/dev/null 2>&1
echo "   waiting for the record…"; sleep 80

curl -s $S/api/mindpool/me/devices -H "$ME" | j '"1 alice sees her computers:", [(x["mode"], x["status"]) for x in d]'
U=$(curl -s $A -H "$AH" | j '[u["id"] for u in d["users"] if u["username"]=="alice"][0]')
curl -s $A/$U -H "$AH" | j '"2 held about alice:", {k: v for k, v in d.items() if v}'
curl -s -o /dev/null -w "   alice on this page: HTTP %{http_code}\n" $A/$U -H "$ME"
curl -s -X POST $A/$U/erase -H "$AH" -H "$J" -d '{"confirm":"alicia"}' | j '"3 wrong name:", d.get("detail") or d'
T0=$(curl -s "$S/api/mindpool/admin/usage?days=1" -H "$AH" | j 'sum(r["calls"] for r in d["rows"])')
curl -s -X POST $A/$U/erase -H "$AH" -H "$J" -d '{"confirm":"alice"}' | j '"4 deleted:", {k: v for k, v in d["counts"].items() if v}'
curl -s $A/$U -H "$AH" | j '"   left:", {k: v for k, v in d.items() if v}'
curl -s "$S/api/mindpool/admin/usage?days=1" -H "$AH" | j "\"   usage total kept:\", sum(r[\"calls\"] for r in d[\"rows\"]) == $T0, {r[\"user_label\"] for r in d[\"rows\"]}"
curl -s $S/api/mindpool/admin/consents -H "$AH" | j '"   confirmations kept:", len(d)'
curl -s $A -H "$AH" | j '"   logged:", [(e["user_label"], e["done_by_label"]) for e in d["erasures"]]'
curl -s -X POST $W/api/mindpool/client/sync -H "$H" >/dev/null; sleep 1
curl -s $W/api/mindpool/client/status -H "$H" | j '"5 the computer is now:", d["status"]'
