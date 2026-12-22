#!/usr/bin/env bash
# Batch 18: adopted company knowledge found by meaning, with the embedding the server's
# knowledge bases use. After up.sh + enroll.sh + records.sh + insight.sh (they leave the
# adopted item "周报：先写结论"). One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"; OCTOP="$REPO/.venv/bin/octop"
. "$E/env.sh"; H="authorization: Bearer $WT"; AH="authorization: Bearer $ADT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
A=$S/api/mindpool/admin; J='content-type: application/json'; AG=$(cat /tmp/mp/agent); F=http://127.0.0.1:19100
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null
ask(){ $PY $E/chat.py $W $WT $AG "$1" 2>&1; }
# The same characters in another order: no shared words, close in (character) meaning.
Q='CALL search_company_knowledge {"query":"论结写先报周"}'

curl -s $A/knowledge-access -H "$AH" | j '"1 by meaning before set-up:", d["settings"]["semantic"], d["semantic"]'
ask "$Q" | grep -o '公司知识库里没有找到相关内容\|周报：先写结论' | head -1 | sed 's/^/   search: /'

OCTOP_HOME=/tmp/mp/server env $( [ -s /tmp/mp/server_db ] && echo OCTOP_DATABASE_URL=$(cat /tmp/mp/server_db)) "$OCTOP" provider create --name emb --kind openai --base-url $F/v1 --api-key sk-upstream-secret --models '[{"id":"fake-embed","name":"Fake Embed","embedding":true}]' >/dev/null 2>&1
EMB=$(curl -s $S/api/admin/providers -H "$AH" | j '[p["id"] for p in (d if isinstance(d,list) else d.get("items",[])) if p["name"]=="emb"][0]')
curl -s -X PUT $S/api/knowledge-bases/feature -H "$AH" -H "$J" -d "{\"enabled\":true,\"backend\":\"remote\",\"model\":\"fake-embed\",\"provider_id\":\"$EMB\"}" | j '"2 knowledge bases:", d.get("usable", d)'
ask "$Q" | grep -o '公司知识库里没有找到相关内容\|周报：先写结论' | head -1 | sed 's/^/   search now: /'
curl -s $A/knowledge-access -H "$AH" | j '"   status:", d["semantic"]'
curl -s $A/knowledge-access -H "$AH" | j 'json.dumps({**d["settings"], "semantic": False})' | curl -s -X PUT $A/knowledge-access -H "$AH" -H "$J" -d @- | j '"3 switched off:", d["settings"]["semantic"], d["semantic"]["ready"]'
ask "$Q" | grep -o '公司知识库里没有找到相关内容\|周报：先写结论' | head -1 | sed 's/^/   search: /'
ask 'CALL search_company_knowledge {"query":"周报 结论"}' | grep -o '周报：先写结论' | head -1 | sed 's/^/   by words still: /'
curl -s $A/knowledge-access -H "$AH" | j 'json.dumps({**d["settings"], "semantic": True})' | curl -s -X PUT $A/knowledge-access -H "$AH" -H "$J" -d @- >/dev/null
