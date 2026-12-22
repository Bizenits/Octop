#!/usr/bin/env bash
# Batch 17: personal exceptions and where settings come from, the failure-rate alert line,
# work-mode watermark and strip, knowledge in profiles, choosing twin material, a model
# per project, and Feishu Minutes with the employee's own authorization.
# After up.sh + enroll.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; AH="authorization: Bearer $ADT"; H="authorization: Bearer $WT"; LH="authorization: Bearer $AT"; J='content-type: application/json'
A=$S/api/mindpool/admin
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
sync(){ curl -s -X POST $W/api/mindpool/client/sync -H "$H" >/dev/null; }
confirm(){ V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]'); curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null; }
P=$(python3 -c "import json;print(json.load(open('/tmp/mp/p.json'))['project_id'])")
ALICE=$(curl -s $A/departments -H "$AH" | j "[u['id'] for u in d['users'] if u['label']=='alice'][0]")
confirm

# 1 A personal exception wins over the company, and says so on both sides.
curl -s -X PUT $A/exceptions/$ALICE -H "$AH" -H "$J" -d '{"note":"季度项目","until":"2999-12-31","work":{"daily_token_quota":777777}}' \
  | j '"1 exception saved:", [(x["label"], x["active"], x["work"]) for x in d["exceptions"]]'
curl -s "$A/people/$ALICE/effective?mode=work" -H "$AH" | j '"   effective:", d["values"]["daily_token_quota"], d["sources"]["daily_token_quota"], d["sources"]["models"]'
sync
curl -s $W/api/mindpool/client/status -H "$H" | j '"   on the computer:", d["policy"]["daily_token_quota"], d["policy"]["sources"]["daily_token_quota"]["kind"]'
curl -s -X PUT $A/exceptions/$ALICE -H "$AH" -H "$J" -d '{"until":"2000-01-01","work":{"daily_token_quota":777777}}' >/dev/null; sync
curl -s $W/api/mindpool/client/status -H "$H" | j '"   past its last day:", d["policy"]["daily_token_quota"], d["policy"]["sources"]["daily_token_quota"]["kind"]'
curl -s -X DELETE $A/exceptions/$ALICE -H "$AH" | j '"   removed:", d["exceptions"]'
curl -s -o /dev/null -w "   alice setting one: HTTP %{http_code}\n" -X PUT $A/exceptions/$ALICE -H "$LH" -H "$J" -d '{}'
curl -s "$A/admin-log" -H "$AH" | j '"   logged:", sorted({r["action"] for r in d["rows"] if "exceptions" in r["action"]})'

# 2 The failure-rate alert line.
curl -s -X PUT $A/alerts -H "$AH" -H "$J" -d '{"robots":[],"failure_percent":10,"failure_min_calls":5}' >/dev/null
curl -s $A/alerts -H "$AH" | j '"2 failure alert line:", d["settings"]["failure_percent"], d["settings"]["failure_min_calls"]'

# 3 Watermark and strip reach the work computer; the admin can change the strip.
curl -s $W/api/mindpool/client/status -H "$H" | j '"3 marks:", d["policy"]["watermark"], d["policy"]["banner"], repr(d["policy"]["banner_text"])'
curl -s $A/policy -H "$AH" | j 'json.dumps({**d["policy"], "banner_text": "工作模式 · 研发中心"})' | curl -s -X PUT $A/policy -H "$AH" -H "$J" -d @- >/dev/null
sync; confirm
curl -s $W/api/mindpool/client/status -H "$H" | j '"   strip now:", d["policy"]["banner_text"]'

# 4 A model per project, only from the company's list.
curl -s -X PUT $W/api/mindpool/projects/$P/model -H "$H" -H "$J" -d '{"model":"fake-chat"}' | j '"4 project model:", d["model"], d["models"]'
curl -s -X PUT $W/api/mindpool/projects/$P/model -H "$H" -H "$J" -d '{"model":"gpt-unknown"}' | j '"   not offered:", d["message"]'
"$PY" "$E/chat.py" $W $WT $(cat /tmp/mp/agent) "用项目的模型" 2>&1 | grep -c "ERROR" | sed 's/^/   errors in a turn: /'
curl -s -X PUT $W/api/mindpool/projects/$P/model -H "$H" -H "$J" -d '{"model":""}' | j '"   back to the default:", repr(d["model"])'

# 5 Knowledge in profiles.
curl -s "$S/api/mindpool/me/profile?days=30" -H "$LH" | j '"5 profile has:", sorted(k for k in d if k in ("cited_turns","cited_titles","reused","reused_by","reused_items"))'

# 6 Choosing the twin's material.
curl -s -X PUT $A/twins/settings -H "$AH" -H "$J" -d '{"enabled":true,"min_score":0}' >/dev/null
C=$(curl -s $S/api/mindpool/me/twin/candidates -H "$LH")
echo "$C" | j '"6 twin candidates:", len(d["candidates"]) > 0, "floor", d["min_score"], "limit", d["limit"]'
RID=$(echo "$C" | j 'd["candidates"][0]["record_id"]')
curl -s -X PUT "$S/api/mindpool/me/twin/candidates/$RID" -H "$LH" -H "$J" -d '{"use":false}' >/dev/null
curl -s $S/api/mindpool/me/twin/candidates -H "$LH" | j '"   left out:", [c["skipped"] for c in d["candidates"] if c["record_id"]=="'"$RID"'"]'
curl -s -X PUT $A/twins/settings -H "$AH" -H "$J" -d '{"enabled":true,"min_score":4}' >/dev/null
curl -s $S/api/mindpool/me/twin/candidates -H "$LH" | j '"   with a floor of 4:", d["min_score"], "eligible", sum(c["eligible"] for c in d["candidates"])'

# 7 Feishu Minutes, read as the employee.
curl -s -X POST $W/api/mindpool/projects/$P/minutes -H "$H" -H "$J" -d '{"link":"https://acme.feishu.cn/minutes/obcnweekly0001"}' \
  | j '"7 before any setup:", d.get("message") or d'
curl -s -X PUT $A/org -H "$AH" -H "$J" -d '{"source":"feishu","app":{"app_id":"cli_test","app_secret":"app-secret-1"}}' >/dev/null
curl -s -X POST $W/api/mindpool/projects/$P/minutes -H "$H" -H "$J" -d '{"link":"https://acme.feishu.cn/minutes/obcnweekly0001"}' \
  | j '"   before connecting:", d["connected"], d["connect_url"]'
curl -s $S/api/mindpool/me/feishu -H "$LH" | j '"   alice status:", d'
URL=$(curl -s -X POST $S/api/mindpool/me/feishu/authorize -H "$LH" -H "$J" -d '{}' | j 'd["url"]')
CB=$(curl -s -o /dev/null -w "%{redirect_url}" "$URL")
BACK=$(curl -s -o /dev/null -w "%{redirect_url}" "$CB")
echo "   back on the page: ${BACK#*$S}"
curl -s -o /dev/null -w "   the same code twice: %{redirect_url}\n" "$CB" | sed 's/%[0-9A-F][0-9A-F]/·/g' | cut -c1-90
curl -s $S/api/mindpool/me/feishu -H "$LH" | j '"   connected:", d["connected"], d["name"]'
curl -s -X POST $W/api/mindpool/projects/$P/minutes -H "$H" -H "$J" -d '{"link":"https://acme.feishu.cn/minutes/obcnweekly0001"}' \
  | j '"   imported:", d["connected"], d["path"]'
F=$(ls /tmp/mp/proj/飞书妙记/ | head -1); echo "   file: $F"; head -3 "/tmp/mp/proj/飞书妙记/$F" | sed 's/^/     /'
curl -s -X POST $W/api/mindpool/projects/$P/minutes -H "$H" -H "$J" -d '{"link":"https://acme.feishu.cn/minutes/obcnsomeoneelse"}' | j '"   a minute alice cannot open:", d.get("message")'
curl -s -X POST $W/api/mindpool/projects/$P/minutes -H "$H" -H "$J" -d '{"link":"https://acme.feishu.cn/docx/abc/../../x"}' | j '"   not a minute link:", d.get("message")'
curl -s -X DELETE $S/api/mindpool/me/feishu -H "$LH" | j '"   disconnected:", d'
