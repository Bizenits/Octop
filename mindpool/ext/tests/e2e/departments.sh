#!/usr/bin/env bash
# Batch 8: departments, budgets and alerts, allowed connectors, command rules, the
# auto model and Azure. After up.sh + enroll.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; AH="authorization: Bearer $ADT"; H="authorization: Bearer $WT"; J='content-type: application/json'
A=$S/api/mindpool/admin; F=http://127.0.0.1:19100
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
sync(){ curl -s -X POST $W/api/mindpool/client/sync -H "$H"; }
pol(){ curl -s $A/policy -H "$AH" | j "json.dumps({**d['policy'], **$1})" | curl -s -X PUT $A/policy -H "$AH" -H "$J" -d @-; }
dept(){ curl -s -X PUT $A/departments/$1 -H "$AH" -H "$J" -d "$2"; }
confirm(){ V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]'); curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null; }
confirm; C="$PY $E/chat.py $W $WT $(cat /tmp/mp/agent)"

curl -s -X POST $S/api/providers -o /dev/null
OCTOP_HOME=/tmp/mp/server env $( [ -s /tmp/mp/server_db ] && echo OCTOP_DATABASE_URL=$(cat /tmp/mp/server_db)) "$REPO/.venv/bin/octop" user create bob --password 'Bob-pass-12345!' --role user >/dev/null
ID(){ curl -s $A/departments -H "$AH" | j "[u['id'] for u in d['users'] if u['label']=='$1'][0]"; }
ALICE=$(ID alice); BOB=$(ID bob)
for g in sales:销售部 dev:研发部; do curl -s -X POST $S/api/user-groups -H "$AH" -H "$J" -d "{\"user_group_id\":\"${g%%:*}\",\"name\":\"${g##*:}\"}" >/dev/null; curl -s -X PUT $S/api/user-groups/${g%%:*}/members -H "$AH" -H "$J" -d "{\"user_ids\":[$ALICE]}" >/dev/null; done
curl -s -X PUT $A/departments/order -H "$AH" -H "$J" -d '{"group_ids":["sales","dev"]}' | j '"1 departments:", [(x["name"], x["members"]) for x in d["departments"]]'
dept dev '{"work":{"daily_token_quota":999,"approval_tools":["write_file"]}}' >/dev/null
dept sales '{"work":{"daily_token_quota":500000}}' >/dev/null
sync | j '"2 alice in two departments:", d["policy"]["department"], d["policy"]["daily_token_quota"], "policy v", d["policy"]["version"]'
$C 'CALL write_file {"file_path":"/a.md","content":"x"}' 2>&1 | grep -o hitl_required | head -1 | sed 's/^/   approval from the second department: /'

# A department manager: sees the members, nothing before.
BT=$(tok $S bob 'Bob-pass-12345!'); BH="authorization: Bearer $BT"; T=$S/api/mindpool/team
curl -s -o /dev/null -w "3 bob before: HTTP %{http_code}\n" $T/records -H "$BH"
dept sales "{\"managers\":[$BOB],\"work\":{\"daily_token_quota\":500000,\"approval_tools\":[]}}" >/dev/null
sync | j '"   manager named, confirm again:", d["notice"]["pending"], "主管" in d["notice"]["text"]'
confirm; $C 'department turn' >/dev/null 2>&1; echo "   waiting for the record…"
for _ in $(seq 1 45); do [ "$(curl -s $T/records -H "$BH" | j 'len(d)')" -gt 0 ] && break; sleep 2; done
curl -s $T/records -H "$BH" | j '"   bob now sees:", {(r["user_label"], r["mode"]) for r in d}'
R=$(curl -s $T/records -H "$BH" | j 'd[0]["id"]'); curl -s "$T/records/$R" -H "$BH" | j '"   opens one:", d["user_label"]'
curl -s $T/profiles -H "$BH" | j '"   profiles:", [p["user_label"] for p in d["people"]]'
curl -s -o /dev/null -w "   admin profile via team: HTTP %{http_code}\n" $T/profiles/1 -H "$BH"
curl -s -o /dev/null -w "   bob on admin pages: HTTP %{http_code}\n" $A/records -H "$BH"
curl -s $A/record-views -H "$AH" | j '"   logged:", sorted({(v["viewer_label"], v["action"]) for v in d if v["viewer_label"]=="bob"})'

# Budget and alerts.
curl -s -X PUT $A/alerts -H "$AH" -H "$J" -d '{"robots":[{"kind":"wecom","name":"坏地址","url":"https://example.com/x"}]}' | j '"4 other hosts refused:", d.get("detail") or d'
RID=$(curl -s -X PUT $A/alerts -H "$AH" -H "$J" -d "{\"robots\":[{\"kind\":\"wecom\",\"name\":\"运营群\",\"url\":\"$F/robot\"}]}" | j 'd["robots"][0]["id"]')
curl -s -X POST $A/alerts/robots/$RID/test -H "$AH" | j '"   test message:", d'
USED=$(curl -s $A/departments -H "$AH" | j 'd["departments"][0]["used_this_month"]')
dept sales "{\"managers\":[$BOB],\"monthly_token_quota\":$((USED + 20)),\"work\":{\"daily_token_quota\":0,\"approval_tools\":[]}}" >/dev/null; sync >/dev/null
for i in 1 2 3; do $C "spend $i" > /tmp/mp/b$i.out 2>&1; done; sleep 1
grep -ho '部门[^"]*额度已用完[^"]*' /tmp/mp/b3.out | head -1 | sed 's/^/   over budget: /'
curl -s $A/alerts -H "$AH" | j '"   alerts:", sorted((a["label"], a["threshold"], a["delivery"]) for a in d["alerts"])'
curl -s $F/robot | j '"   robot got:", len(d), d[-1][:60]'
dept sales "{\"managers\":[$BOB],\"work\":{\"approval_tools\":[]}}" >/dev/null

# The company's monthly total stops everyone, before any department budget.
cq(){ curl -s -X PUT $A/company-quota -H "$AH" -H "$J" -d "{\"monthly_token_quota\":$1}"; }
CU=$(cq 0 | j 'd["company"]["used_this_month"]'); cq $((CU + 1)) | j '"4b company total saved:", d["company"]["monthly_token_quota"] == d["company"]["used_this_month"] + 1'
for i in 1 2; do $C "company spend $i" > /tmp/mp/c$i.out 2>&1; done; sleep 1
grep -ho '公司本月[^"]*额度已用完[^"]*' /tmp/mp/c2.out | head -1 | sed 's/^/   over the total: /'
curl -s $A/alerts -H "$AH" | j '"   alerts:", sorted((a["threshold"], a["delivery"]) for a in d["alerts"] if a["scope"]=="company")'
curl -s $F/robot | j '"   robot got:", [t[:60] for t in d if "全公司" in t]'
cq 0 >/dev/null; $C "after the total" 2>&1 | grep -c '额度已用完' | sed 's/^/   refusals once lifted: /'

# Everything the admin did above is in the operation log; bob cannot read it.
curl -s "$A/admin-log?limit=200" -H "$AH" > /tmp/mp/log.json
j '"4c operations:", sorted({r["action"] for r in d["rows"]})' < /tmp/mp/log.json
j '"   total:", [[c["before"], c["after"]] for r in d["rows"] if r["action"]=="PUT /company-quota" for c in r["changes"]][:1], "department:", sorted({r["target"] for r in d["rows"] if r["action"].startswith("PUT /departments/{")})' < /tmp/mp/log.json
j '"   manager by name:", [c["after"] for r in d["rows"] for c in r["changes"] if c["field"]=="managers"][-1:]' < /tmp/mp/log.json
echo "   robot address in the log: $(grep -c '/robot"' /tmp/mp/log.json)"
curl -s -o /dev/null -w "   bob reading it: HTTP %{http_code}\n" $A/admin-log -H "$BH"

# Catalog items for one department.
PK=$(curl -s -X POST $S/api/skill-packages -H "$AH" -H "$J" -d '{"name":"研发规范","description":"x","shared":true}' | j 'd["id"]')
curl -s -X POST $S/api/skill-packages/$PK/skills -H "$AH" -H "$J" -d '{"name":"rev","content":"---\nname: rev\ndescription: r\n---\nx\n"}' >/dev/null
curl -s -X POST $S/api/user-groups -H "$AH" -H "$J" -d '{"user_group_id":"legal","name":"法务部"}' >/dev/null
for g in legal dev; do curl -s -X PUT $A/catalog/skill_package/$PK -H "$AH" -H "$J" -d "{\"required\":true,\"group_ids\":[\"$g\"]}" >/dev/null; curl -s -X POST $W/api/mindpool/client/catalog/sync -H "$H" | j "\"5 published to $g, alice gets:\", [(i['name'], i['installed']) for i in d['catalog']]"; done

# Connectors.
curl -s $W/api/connectors/catalog -H "$H" | j '"6 connectors before:", len(d) > 10'
pol '{"connector_access":"listed","connectors":["github"]}' >/dev/null; sync | j '"   company allows:", d["policy"]["connectors"]'
curl -s $W/api/connectors/catalog -H "$H" | j '"   catalog now:", [c["kind"] for c in d]'
curl -s -X PUT $W/api/connectors/custom-mcp -H "$H" -H "$J" -d '{"servers":{}}' | j '"   custom MCP:", d.get("message")'
curl -s -X POST $W/api/connector-instances -H "$H" -H "$J" -d '{"kind":"notion","display_name":"n","description":"d","credentials":{"token":"x"}}' | j '"   notion by API:", d.get("code"), (d.get("error") or {}).get("code", "")'
dept sales '{"work":{"connector_access":"all","approval_tools":[]}}' >/dev/null; sync | j '"   department opens all:", d["policy"]["connectors"]'
curl -s $W/api/connectors/catalog -H "$H" | j '"   catalog again:", len(d) > 10'

# Command rules.
pol '{"command_guard":"block","command_rules":[{"pattern":"\\bnpm publish\\b","description":"禁止发布公司代码"}]}' | j '"7 rule saved:", d["policy"]["command_guard"]'
sync | j '"   guard on this computer:", d["policy"]["command_guard"]'
curl -s -X PUT $W/api/admin/security/tool-guard/rules/raw -H "$H" -H "$J" -d '{"content":"[]"}' | j '"   edit rules here:", d.get("message")'
pol '{"lock_model_settings":False}' >/dev/null; sync >/dev/null
curl -s -X PUT $W/api/admin/security -H "$H" -H "$J" -d '{"tool_guard":{"enabled":false,"mode":"warn"}}' | j '"   turn the guard off here, stays:", d["tool_guard"]'
AG=$(curl -s -X POST $W/api/agents -H "$H" -H "$J" -d '{"name":"命令助手","config":{"security":{"tool_guard":{"enabled":false}}}}' | j 'd.get("agent_id")')
$PY $E/chat.py $W $WT $AG 'CALL execute {"command":"npm publish --dry-run"}' > /tmp/mp/cmd.out 2>&1; grep -o '禁止发布公司代码\|blocked by security policy' /tmp/mp/cmd.out | sort -u | head -2 | sed 's/^/   blocked: /'
$PY $E/chat.py $W $WT $AG 'CALL execute {"command":"echo still-fine"}' 2>&1 | grep -o 'still-fine' | sort -u | sed 's/^/   other commands: /' | tail -1

# Azure through the gateway, and the auto model.
OCTOP_HOME=/tmp/mp/server env $( [ -s /tmp/mp/server_db ] && echo OCTOP_DATABASE_URL=$(cat /tmp/mp/server_db)) "$REPO/.venv/bin/octop" provider create --name az --kind azure --base-url $F --api-key az-secret --models '[{"id":"vision-model","name":"V","input":["text","image"]},{"id":"long-model","name":"L"}]' >/dev/null
M='[{"id":"fake-chat","provider":"upstream","model":"fake-chat"},{"id":"vision-model","provider":"az","model":"vision-model"},{"id":"long-model","provider":"az","model":"long-model"}]'
pol "{\"models\":$M,\"default_model\":\"auto\",\"auto_model\":{\"enabled\":True,\"text_model\":\"fake-chat\",\"vision_model\":\"vision-model\",\"long_model\":\"long-model\",\"long_chars\":5000}}" | j '"8 auto on:", d["policy"]["auto_model"]["enabled"]'
sync | j '"   models here:", d["policy"]["models"], d["policy"]["default_model"]'
$PY - "$S" <<'P'
import json, sys, httpx
s = sys.argv[1]
st = json.load(open("/tmp/mp/work/mindpool/client.json"))
h = {"authorization": "Bearer " + st["device_token"]}
t = httpx.post(f"{s}/api/mindpool/device/sessions", headers=h, json={"session_id": "auto-test-1"}).json()["ticket"]
h["x-mindpool-ticket"] = t
def call(model, content):
    r = httpx.post(f"{s}/api/mindpool/gw/v1/chat/completions", headers=h, json={"model": model, "messages": [{"role": "user", "content": content}]})
    return r.status_code, r.json().get("model")
img = [{"type": "text", "text": "看图"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 9000}}]
print("   text →", call("auto", "你好"), " long →", call("auto", "长" * 6000), " image →", call("auto", img), " azure by name →", call("vision-model", "hi"))
P
curl -s $F/seen | j '"   upstream saw:", [x["model"] for x in d][-4:]'
curl -s "$A/usage?days=1" -H "$AH" | j '"   usage counts the real models:", sorted({r["model"] for r in d["rows"]})'
