#!/usr/bin/env bash
# Batch 4 knowledge and capability, after up.sh + enroll.sh + records.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd)
. "$E/env.sh"; AH="authorization: Bearer $ADT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }

curl -s $S/api/mindpool/admin/analysis -H "$AH" | j '"1 settings:", d["settings"]["enabled"], "models", [m["model"] for m in d["models"]], "pending", d["pending"]'
curl -s -X POST $S/api/mindpool/admin/analysis/run -H "$AH" | j '"2 run without a model:", d'; sleep 2
curl -s $S/api/mindpool/admin/analysis -H "$AH" | j '"   last run:", d["runs"][0]["status"], d["runs"][0]["error"]'
curl -s -o /dev/null -w "   enable without model: HTTP %{http_code}\n" -X PUT $S/api/mindpool/admin/analysis -H "$AH" -H 'content-type: application/json' -d '{"enabled":true}'
curl -s -X PUT $S/api/mindpool/admin/analysis -H "$AH" -H 'content-type: application/json' -d '{"enabled":true,"provider":"upstream","model":"fake-chat"}' | j '"3 saved:", d["enabled"], d["model"]'
curl -s -X POST $S/api/mindpool/admin/analysis/run -H "$AH" | j '"4 run:", d'; sleep 4
curl -s $S/api/mindpool/admin/analysis -H "$AH" | j '"   last run:", {k: d["runs"][0][k] for k in ("status","records","items","tokens","error")}, "pending", d["pending"]'
curl -s "$S/api/mindpool/admin/knowledge?status=pending" -H "$AH" > /tmp/mp/k.json
j '"5 knowledge:", [(k["title"], k["kind"], k["user_label"], len(k["sources"])) for k in d]' < /tmp/mp/k.json
KID=$(j 'd[0]["id"]' < /tmp/mp/k.json)
curl -s -X PATCH $S/api/mindpool/admin/knowledge/$KID -H "$AH" -H 'content-type: application/json' -d '{"status":"approved","title":"周报：先写结论"}' | j '"6 approve:", d'
curl -s $S/api/mindpool/admin/knowledge/export -H "$AH" | head -5 | sed 's/^/   /'
curl -s "$S/api/mindpool/me/profile?days=30" -H "authorization: Bearer $AT" | j '"7 alice profile:", {k: d[k] for k in ("records","active_days","avg_score","scored","task_types","files","knowledge_approved")}'
curl -s "$S/api/mindpool/admin/profiles?days=30" -H "$AH" | j '"8 overview:", [(p["user_label"], p["records"], p["avg_score"], p["knowledge_approved"]) for p in d["people"]], len(d["daily"]), "days"'
curl -s -o /dev/null -w "   alice on overview: HTTP %{http_code}\n" "$S/api/mindpool/admin/profiles" -H "authorization: Bearer $AT"
curl -s "$S/api/mindpool/admin/record-views" -H "$AH" | j '"9 views logged:", [v["action"] for v in d][:3]'
