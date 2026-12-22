#!/usr/bin/env bash
# Batch 15: archived results, team space, read-only links, server jobs and a
# WebDAV document source. After up.sh + enroll.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"; OCTOP="$REPO/.venv/bin/octop"
. "$E/env.sh"; H="authorization: Bearer $WT"; AH="authorization: Bearer $ADT"; ME="authorization: Bearer $AT"; J='content-type: application/json'
A=$S/api/mindpool/admin; F=http://127.0.0.1:19100
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
P=$(python3 -c "import json;print(json.load(open('/tmp/mp/p.json'))['project_id'])"); AG=$(cat /tmp/mp/agent)
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]'); curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null
C="$PY $E/chat.py $W $WT $AG"
for u in bob:Bob-pass-12345! carol:Carol-pass-1234!; do OCTOP_HOME=/tmp/mp/server env $( [ -s /tmp/mp/server_db ] && echo OCTOP_DATABASE_URL=$(cat /tmp/mp/server_db)) "$OCTOP" user create ${u%%:*} --password "${u#*:}" --role user >/dev/null 2>&1; done
BT=$(tok $S bob 'Bob-pass-12345!'); CT=$(tok $S carol 'Carol-pass-1234!')
ID(){ curl -s $A/departments -H "$AH" | j "[u['id'] for u in d['users'] if u['label']=='$1'][0]"; }
curl -s -X POST $S/api/user-groups -H "$AH" -H "$J" -d '{"user_group_id":"sales","name":"销售部"}' >/dev/null
curl -s -X PUT $S/api/user-groups/sales/members -H "$AH" -H "$J" -d "{\"user_ids\":[$(ID alice),$(ID bob)]}" >/dev/null
curl -s -X PUT $A/departments/order -H "$AH" -H "$J" -d '{"group_ids":["sales"]}' >/dev/null

# 1 Archive result files of the project to the company server.
$C 'CALL write_file {"file_path":"/报告/周报.md","content":"# 周报\n本周签了两单。\n"}' >/dev/null 2>&1
$C 'CALL write_file {"file_path":"/数据.csv","content":"客户,金额\n甲,100\n"}' >/dev/null 2>&1
curl -s "$W/api/mindpool/projects/$P/results" -H "$H" | j '"1 results:", sorted(r["path"] for r in d)'
curl -s -X POST "$W/api/mindpool/projects/$P/archive" -H "$H" -H "$J" -d '{"paths":["报告/周报.md","数据.csv"],"title":"第 52 周周报","note":"给销售部","team":true}' | j '"   archived:", d["files"], "team", d["team"]'
curl -s -X POST "$W/api/mindpool/projects/$P/archive" -H "$H" -H "$J" -d '{"paths":["../outside.txt"]}' | j '"   outside the folder:", d.get("message")'
curl -s $S/api/mindpool/me/archives -H "$ME" | tee /tmp/mp/arch.json | j '"   alice sees:", [(a["title"], [f["path"] for f in a["files"]], a["groups"]) for a in d["items"]]'
AID=$(j 'd["items"][0]["id"]' < /tmp/mp/arch.json)
curl -s $S/api/mindpool/archives/$AID/files/0 -H "$ME" | head -c 40; echo " ← alice downloads"

# 2 Team space: bob (same department) reads it, carol does not.
curl -s $S/api/mindpool/space/archives -H "authorization: Bearer $BT" | j '"2 bob team space:", [(a["title"], a["user_label"]) for a in d["items"]]'
curl -s $S/api/mindpool/archives/$AID/files/1 -H "authorization: Bearer $BT" | head -c 20; echo " ← bob downloads"
curl -s $S/api/mindpool/space/archives -H "authorization: Bearer $CT" | j '"   carol team space:", d["items"]'
curl -s -o /dev/null -w "   carol opens it directly: HTTP %{http_code}\n" $S/api/mindpool/archives/$AID -H "authorization: Bearer $CT"

# 3 A read-only link: carol can open it while it lives; the views are logged.
L=$(curl -s -X POST $S/api/mindpool/me/archives/$AID/links -H "$ME" -H "$J" -d '{"days":7}' | j 'd["token"]')
curl -s $S/api/mindpool/shared/$L -H "authorization: Bearer $CT" | j '"3 carol by link:", d["title"], d["user_label"], d["owner"]'
curl -s -o /dev/null -w "   link without signing in: HTTP %{http_code}\n" $S/api/mindpool/shared/$L
curl -s $A/record-views -H "$AH" | j '"   logged views:", sorted({(v["viewer_label"], v["action"]) for v in d if v["record_id"].startswith("archive:")})'
curl -s $S/api/mindpool/me/archives -H "$ME" | j '"   link views:", [l["views"] for l in d["items"][0]["links"]]'
curl -s -X DELETE $S/api/mindpool/me/archives/$AID/links -H "$ME" | j '"   revoked:", d["revoked"]'
curl -s -o /dev/null -w "   carol after revoke: HTTP %{http_code}\n" $S/api/mindpool/shared/$L -H "authorization: Bearer $CT"
curl -s $A/archives -H "$AH" | j '"   auditor list:", [(a["title"], len(a["files"])) for a in d["items"]]'
curl -s -o /dev/null -w "   employee on the auditor list: HTTP %{http_code}\n" $A/archives -H "$ME"

# 4 A server job: knowledge, team space and the robots.
curl -s -X PUT $A/analysis -H "$AH" -H "$J" -d '{"enabled":false,"provider":"upstream","model":"fake-chat"}' >/dev/null
curl -s -X PUT $A/alerts -H "$AH" -H "$J" -d "{\"robots\":[{\"kind\":\"wecom\",\"name\":\"运营群\",\"url\":\"$F/robot\"}]}" >/dev/null
JID=$(curl -s -X POST $A/jobs -H "$AH" -H "$J" -d '{"name":"每日简报","prompt":"用三条要点总结今天要注意的事","schedule":{"kind":"weekdays","time":"09:00"},"use_knowledge":true,"group_ids":["sales"],"robots":true}' | j 'd["id"]')
curl -s $A/jobs -H "$AH" | j '"4 job:", [(x["name"], x["schedule"]["kind"], x["enabled"]) for x in d["items"]]'
curl -s -X POST $A/jobs/$JID/run -H "$AH" >/dev/null
for _ in $(seq 1 20); do S1=$(curl -s $A/jobs/$JID/runs -H "$AH" | j 'd["items"][0]["status"] if d["items"] else ""'); [ "$S1" = ok ] || [ "$S1" = error ] && break; sleep 1; done
curl -s $A/jobs/$JID/runs -H "$AH" | j '"   run:", d["items"][0]["status"], d["items"][0]["output"][:30], d["items"][0]["error"]'
curl -s $S/api/mindpool/space/archives -H "authorization: Bearer $BT" | j '"   in bob team space:", [(a["title"][:4], a["source"]) for a in d["items"]]'
curl -s $F/robot | j '"   robot got the brief:", any("每日简报" in m for m in d)'

# 5 A WebDAV document source fills a knowledge base, and follows changes.
mkdir -p /tmp/mp/dav/制度/旧; printf '# 报销制度\n差旅住宿每晚不超过五百元。\n' > /tmp/mp/dav/制度/报销.md; printf '旧的\n' > /tmp/mp/dav/制度/旧/作废.txt; printf 'x' > /tmp/mp/dav/图.png
OCTOP_HOME=/tmp/mp/server env $( [ -s /tmp/mp/server_db ] && echo OCTOP_DATABASE_URL=$(cat /tmp/mp/server_db)) "$OCTOP" provider create --name emb --kind openai --base-url $F/v1 --api-key sk-upstream-secret --models '[{"id":"fake-embed","name":"Fake Embed","embedding":true}]' >/dev/null 2>&1
EMB=$(curl -s $S/api/admin/providers -H "$AH" | j '[p["id"] for p in (d if isinstance(d,list) else d.get("items",[])) if p["name"]=="emb"][0]')
curl -s -X PUT $S/api/knowledge-bases/feature -H "$AH" -H "$J" -d "{\"enabled\":true,\"backend\":\"remote\",\"model\":\"fake-embed\",\"provider_id\":\"$EMB\"}" | j '"5 knowledge feature:", d.get("usable", d)'
KB=$(curl -s -X POST $S/api/knowledge-bases -H "$AH" -H "$J" -d '{"name":"公司制度"}' | j 'd["id"]')
SID=$(curl -s -X POST $A/doc-sources -H "$AH" -H "$J" -d "{\"name\":\"内网文档\",\"kind\":\"webdav\",\"kb_id\":\"$KB\",\"url\":\"$F/dav/\",\"username\":\"dav\",\"password\":\"wrong\"}" | j 'd["id"]')
waitsync(){ curl -s -X POST $A/doc-sources/$SID/sync -H "$AH" >/dev/null; for _ in $(seq 1 20); do R=$(curl -s $A/doc-sources -H "$AH" | j 'd["items"][0]["running"]'); [ "$R" = False ] && break; sleep 1; done; }
waitsync; curl -s $A/doc-sources -H "$AH" | j '"   wrong password:", d["items"][0]["last_status"], d["items"][0]["last_error"]'
curl -s -X PUT $A/doc-sources/$SID -H "$AH" -H "$J" -d "{\"name\":\"内网文档\",\"kind\":\"webdav\",\"kb_id\":\"$KB\",\"url\":\"$F/dav/\",\"username\":\"dav\",\"password\":\"dav-pass\",\"prefix\":\"内网\"}" | j '"   saved, password shown:", "password" in d, d["has_password"]'
waitsync; curl -s $A/doc-sources -H "$AH" | j '"   synced:", d["items"][0]["last_status"], d["items"][0]["last_counts"], d["items"][0]["kb_name"]'
docs(){ curl -s $S/api/knowledge-bases/$KB/documents -H "$AH" | j '"'"$1"'", sorted(x.get("path") for x in (d if isinstance(d,list) else d.get("items",d.get("documents",[]))) if not x.get("is_dir"))'; }
docs "   in the knowledge base:"
printf '# 报销制度\n差旅住宿每晚不超过六百元。\n' > /tmp/mp/dav/制度/报销.md; rm -rf /tmp/mp/dav/制度/旧
waitsync; curl -s $A/doc-sources -H "$AH" | j '"   after a change:", d["items"][0]["last_counts"]'
docs "   now:"
for _ in $(seq 1 30); do ST=$(curl -s $S/api/knowledge-bases/$KB/documents -H "$AH" | j '",".join(sorted({x.get("status","") for x in (d if isinstance(d,list) else d.get("items",d.get("documents",[]))) if not x.get("is_dir")}))'); [ "$ST" = ready ] || [ "$ST" = indexed ] || [ "$ST" = done ] && break; sleep 2; done
echo "   index status: $ST"
curl -s -X POST $S/api/knowledge-bases/$KB/hit-test -H "$AH" -H "$J" -d '{"query":"差旅住宿每晚"}' | j '"6 retrieval finds:", "六百" in json.dumps(d, ensure_ascii=False)'
curl -s -X POST $A/doc-sources/$SID/delete -H "$AH" -H "$J" -d '{"remove_documents":true}' | j '"   source deleted, documents removed:", d["removed"]'
docs "   left in the base:"
