#!/usr/bin/env bash
# Batch 6 company catalog, after up.sh + enroll.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd)
. "$E/env.sh"; AH="authorization: Bearer $ADT"; H="authorization: Bearer $WT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
J='content-type: application/json'

PK=$(curl -s -X POST $S/api/skill-packages -H "$AH" -H "$J" -d '{"name":"公司写作规范","description":"周报和方案的写法","shared":true}' | j 'd["id"]')
curl -s -X POST $S/api/skill-packages/$PK/skills -H "$AH" -H "$J" -d '{"name":"weekly-report","content":"---\nname: weekly-report\ndescription: 写周报\n---\n先写结论，再列数据。\n"}' | j '"1 server package skill:", d.get("slug") or d.get("name")'
AG=$(curl -s -X POST $S/api/agents -H "$AH" -H "$J" -d '{"name":"合同审阅"}' | j 'd["agent_id"]')
EX=$(curl -s -X POST $S/api/agents/$AG/publish-expert -H "$AH" -H "$J" -d '{"name":"合同审阅专家","description":"按公司模板审合同","slug":"contract-review"}' | j 'd["id"]')
echo "   server expert: $EX"
curl -s $S/api/mindpool/admin/catalog -H "$AH" | j '"2 available:", [a["name"] for a in d["available"]["skill_package"]], [a["name"] for a in d["available"]["expert"]]'
curl -s -X PUT $S/api/mindpool/admin/catalog/skill_package/$PK -H "$AH" -H "$J" -d '{"required":true}' | j '"3 published:", [(i["name"], i["required"]) for i in d["items"]]'
curl -s -X PUT $S/api/mindpool/admin/catalog/expert/$EX -H "$AH" -H "$J" -d '{"required":false,"note":"法务部推荐"}' | j '"   published:", [(i["name"], i["required"]) for i in d["items"]]'
curl -s -o /dev/null -w "   unknown item: HTTP %{http_code}\n" -X PUT $S/api/mindpool/admin/catalog/expert/nope -H "$AH" -H "$J" -d '{}'
curl -s -o /dev/null -w "   employee on admin catalog: HTTP %{http_code}\n" $S/api/mindpool/admin/catalog -H "authorization: Bearer $AT"

curl -s -X POST $W/api/mindpool/client/catalog/sync -H "$H" | j '"4 client catalog:", [(i["name"], i["required"], i["installed"]) for i in d["catalog"]], repr(d["catalog_error"])'
curl -s $W/api/skill-packages -H "$H" | j '"   local packages:", [p["name"] for p in (d if isinstance(d, list) else d.get("items", d.get("packages", [])))]'
curl -s -X POST $W/api/mindpool/client/catalog/expert/$EX/install -H "$H" | j '"5 install optional expert:", [(i["name"], i["installed"]) for i in d["catalog"]]'
curl -s $W/api/experts/published -H "$H" | j '"   local experts:", [e["name"] for e in (d if isinstance(d, list) else d.get("items", []))]'

curl -s -X PUT $S/api/skill-packages/$PK/skills/weekly-report -H "$AH" -H "$J" -d '{"content":"---\nname: weekly-report\ndescription: 写周报\n---\n先写结论，再列数据，最后写风险。\n"}' >/dev/null
curl -s -X POST $W/api/mindpool/client/catalog/sync -H "$H" | j '"6 after server edit:", [(i["name"], i["up_to_date"]) for i in d["catalog"]]'
LP=$(python3 -c "import json;d=json.load(open('/tmp/mp/work/mindpool/client.json'));print(d['catalog_installed']['skill_package:$PK']['local_id'])")
curl -s $W/api/skill-packages/$LP/skills/weekly-report -H "$H" | j '"   local skill now:", "最后写风险" in json.dumps(d, ensure_ascii=False)'
