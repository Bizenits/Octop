#!/usr/bin/env bash
# Batch 14: answer feedback, skill sharing and review, pilot stage, evaluations,
# citations and the overview. After up.sh + enroll.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; H="authorization: Bearer $WT"; AH="authorization: Bearer $ADT"; J='content-type: application/json'
A=$S/api/mindpool/admin
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
P=$(python3 -c "import json;print(json.load(open('/tmp/mp/p.json'))['project_id'])"); AG=$(cat /tmp/mp/agent)
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]'); curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null
C="$PY $E/chat.py $W $WT $AG"

# 1 Feedback on a turn of the project's timeline reaches the company's ledger.
$C '报销流程是什么？按【公司知识：报销流程】回答' >/dev/null 2>&1
TL=$(curl -s "$W/api/mindpool/projects/$P/timeline" -H "$H")
echo "$TL" | j '"1 timeline can rate:", d["feedback"], "turns", len(d["turns"])'
TID=$(echo "$TL" | j 'd["turns"][0]["thread_id"]'); TAT=$(echo "$TL" | j 'd["turns"][0]["started_at"]')
curl -s -X POST "$W/api/mindpool/projects/$P/feedback" -H "$H" -H "$J" -d "{\"thread_id\":\"$TID\",\"turn_at\":$TAT,\"rating\":\"down\",\"comment\":\"流程少了发票这一步，电话 13812345678\"}" | j '"   rated:", d["rating"]'
curl -s "$W/api/mindpool/projects/$P/timeline" -H "$H" | j '"   timeline shows:", d["turns"][0].get("rating")'
curl -s "$A/feedback?status=open&rating=down" -H "$AH" | tee /tmp/mp/fb.json | j '"   ledger:", [(f["user_label"], f["project_name"], f["comment"]) for f in d["items"]]'
FID=$(j 'd["items"][0]["id"]' < /tmp/mp/fb.json)
curl -s -X POST "$A/feedback/$FID" -H "$AH" -H "$J" -d '{"status":"handled","note":"已补上发票步骤"}' >/dev/null
curl -s "$A/feedback?status=handled" -H "$AH" | j '"   handled:", [(f["status"], f["note"]) for f in d["items"]]'
curl -s -o /dev/null -w "   employee on the ledger: HTTP %{http_code}\n" "$A/feedback" -H "authorization: Bearer $AT"
curl -s -o /dev/null -w "   rate a turn that does not exist: HTTP %{http_code}\n" -X POST "$W/api/mindpool/projects/$P/feedback" -H "$H" -H "$J" -d '{"thread_id":"nope","turn_at":1,"rating":"up"}'

# 2 An employee shares a skill package from this computer; the company reviews it.
LP=$(curl -s -X POST $W/api/skill-packages -H "$H" -H "$J" -d '{"name":"客户拜访纪要","description":"拜访后半小时内写好纪要"}' | j 'd["id"]')
curl -s -X POST $W/api/skill-packages/$LP/skills -H "$H" -H "$J" -d '{"name":"visit-notes","content":"---\nname: visit-notes\ndescription: 拜访纪要\n---\n先写客户诉求，再写承诺事项和时间。\n"}' >/dev/null
curl -s $W/api/mindpool/client/skills/local -H "$H" | j '"2 shareable here:", d["can_share"], [p["name"] for p in d["packages"]]'
curl -s -X POST $W/api/mindpool/client/skills/$LP/share -H "$H" -H "$J" -d '{"note":"销售部都在用"}' | j '"   shared:", d["status"]'
curl -s "$A/skill-submissions?status=pending" -H "$AH" | tee /tmp/mp/subs.json | j '"   to review:", [(s["name"], s["user_label"], s["note"]) for s in d["items"]]'
SID=$(j 'd["items"][0]["id"]' < /tmp/mp/subs.json)
curl -s "$A/skill-submissions/$SID" -H "$AH" | j '"   files:", [(f["path"], "承诺事项" in f["text"]) for f in d["files"]]'
for g in pilot:试点组 other:其他部门; do curl -s -X POST $S/api/user-groups -H "$AH" -H "$J" -d "{\"user_group_id\":\"${g%%:*}\",\"name\":\"${g##*:}\"}" >/dev/null; done
ALICE=$(curl -s $A/departments -H "$AH" | j "[u['id'] for u in d['users'] if u['label']=='alice'][0]")
curl -s -X PUT $S/api/user-groups/pilot/members -H "$AH" -H "$J" -d "{\"user_ids\":[$ALICE]}" >/dev/null
curl -s -X PUT $A/departments/order -H "$AH" -H "$J" -d '{"group_ids":["pilot","other"]}' >/dev/null
curl -s -X POST "$A/skill-submissions/$SID/approve" -H "$AH" -H "$J" -d '{"group_ids":["pilot"],"stage":"pilot","note":"先给试点组用"}' | tee /tmp/mp/appr.json | j '"3 approved as pilot:", bool(d["package_id"])'
SP=$(j 'd["package_id"]' < /tmp/mp/appr.json)
curl -s -o /dev/null -w "   approve twice: HTTP %{http_code}\n" -X POST "$A/skill-submissions/$SID/approve" -H "$AH" -H "$J" -d '{}'
curl -s $W/api/mindpool/client/skills/local -H "$H" | j '"   employee sees:", [(s["name"], s["status"], s["review_note"]) for s in d["shared"]]'
curl -s -X POST $W/api/mindpool/client/catalog/sync -H "$H" | j '"   in pilot, alice gets:", [(i["name"], i["stage"]) for i in d["catalog"] if i["name"]=="客户拜访纪要"]'
curl -s -X PUT "$A/catalog/skill_package/$SP/stage" -H "$AH" -H "$J" -d '{"stage":"pilot","pilot_group_ids":["other"]}' >/dev/null
curl -s -X POST $W/api/mindpool/client/catalog/sync -H "$H" | j '"   pilot moved to another dept, alice gets:", [i["name"] for i in d["catalog"] if i["name"]=="客户拜访纪要"]'

# 4 Evaluation decides whether it may become official (the fake model echoes the question).
curl -s -X PUT $A/analysis -H "$AH" -H "$J" -d '{"enabled":false,"provider":"upstream","model":"fake-chat"}' >/dev/null
curl -s -X PUT "$A/catalog/skill_package/$SP/stage" -H "$AH" -H "$J" -d '{"stage":"official"}' | j '"4 promote before evaluating:", d.get("message")'
curl -s -X PUT "$A/catalog/skill_package/$SP/cases" -H "$AH" -H "$J" -d '{"cases":[{"question":"拜访纪要先写什么","must_include":["拜访纪要"]},{"question":"纪要要写承诺吗","must_include":["主管审批"]}]}' | j '"   cases:", len(d["cases"])'
ev(){ curl -s -X POST "$A/catalog/skill_package/$SP/eval" -H "$AH" >/dev/null; for _ in $(seq 1 20); do R=$(curl -s "$A/catalog/skill_package/$SP/quality" -H "$AH" | j 'd["running"]'); [ "$R" = False ] && break; sleep 1; done; }
ev; curl -s "$A/catalog/skill_package/$SP/quality" -H "$AH" | j '"   run:", d["runs"][0]["status"], d["runs"][0]["passed"], "/", d["runs"][0]["total"], d["runs"][0]["results"][1]["missing"]'
curl -s -X PUT "$A/catalog/skill_package/$SP/stage" -H "$AH" -H "$J" -d '{"stage":"official"}' | j '"   promote at 50%:", d.get("message")'
curl -s -X PUT "$A/catalog/skill_package/$SP/cases" -H "$AH" -H "$J" -d '{"cases":[{"question":"拜访纪要先写什么","must_include":["拜访纪要"],"must_not":["报价"]}]}' >/dev/null
ev; curl -s -X PUT "$A/catalog/skill_package/$SP/stage" -H "$AH" -H "$J" -d '{"stage":"official"}' | j '"   promote at 100%:", d.get("stage")'
curl -s -X POST $W/api/mindpool/client/catalog/sync -H "$H" | j '"   official, alice gets:", [(i["name"], i["stage"]) for i in d["catalog"] if i["name"]=="客户拜访纪要"]'
curl -s $A/catalog -H "$AH" | j '"   admin catalog:", [(i["name"], i["stage"], (i["last_eval"] or {}).get("passed")) for i in d["items"] if i["ref_id"]=="'$SP'"]'

# 5 Citations: company knowledge search asks for them; records and the overview show them.
echo "   waiting for the record upload…"
for _ in $(seq 1 30); do RID=$(curl -s "$A/records" -H "$AH" | j 'next((r["id"] for r in d if "报销流程" in r["question"]), "")'); [ -n "$RID" ] && break; sleep 5; done
curl -s "$A/records/$RID" -H "$AH" | j '"5 record citations:", d["citations"]'
curl -s "$A/overview?days=7" -H "$AH" | j '"6 overview:", {k: d[k] for k in ("enrolled_people","active_today","turns","cited_turns")}, d["feedback"], d["top_cited"][:1], d["catalog"], d["submissions_pending"]'
curl -s -o /dev/null -w "   employee on overview: HTTP %{http_code}\n" "$A/overview" -H "authorization: Bearer $AT"
curl -s -X PUT $A/ops -H "$AH" -H "$J" -d '{"feedback_enabled":false}' >/dev/null
curl -s -X POST "$W/api/mindpool/projects/$P/feedback" -H "$H" -H "$J" -d "{\"thread_id\":\"$TID\",\"turn_at\":$TAT,\"rating\":\"up\"}" | j '"7 rating switched off:", d.get("message")'
curl -s -X PUT $A/ops -H "$AH" -H "$J" -d '{}' >/dev/null
