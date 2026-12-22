#!/usr/bin/env bash
# Batch 12: directory sync, leavers, revocation within seconds, health and versions.
# After up.sh + enroll.sh. One line per check. Locks alice's computer at the end.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd)
. "$E/env.sh"; AH="authorization: Bearer $ADT"; H="authorization: Bearer $WT"; J='content-type: application/json'
A=$S/api/mindpool/admin
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
OCTOP_HOME=/tmp/mp/server env $( [ -s /tmp/mp/server_db ] && echo OCTOP_DATABASE_URL=$(cat /tmp/mp/server_db)) "$REPO/.venv/bin/octop" user create carol --password 'Carol-pass-123!' --role user >/dev/null 2>&1

curl -s $W/api/mindpool/client/status -H "$H" | j '"1 alice computer:", d["status"]'
curl -s $S/api/mindpool/device/status -o /dev/null -w "   quick check without token: HTTP %{http_code}\n"

ORG='{"departments":[{"id":"1","name":"公司"},{"id":"2","name":"研发部","parent":"1"},{"id":"3","name":"财务部","parent":"1"}],
 "people":[{"id":"p-alice","name":"Alice","username":"alice","departments":["2"]},
           {"id":"p-carol","name":"Carol","username":"carol","departments":["3"],"manager":"p-alice"},
           {"id":"p-new","name":"新人","email":"new@corp.cn","departments":["2"]}]}'
curl -s -X PUT $A/org -H "$AH" -H "$J" -d '{"source":"file","group_prefix":"组织/"}' | j '"2 settings:", d["source"], d["group_prefix"]'
curl -s -X POST $A/org/file -H "$AH" -H "$J" -d "$ORG" | j '"   uploaded:", d'
curl -s -X POST $A/org/run -H "$AH" -H "$J" -d '{"dry_run":true}' | j '"   preview:", d["status"], d["summary"]["matched"], d["summary"]["create_count"], d["summary"]["unmatched_sample"]'
curl -s $S/api/user-groups -H "$AH" | j '"   groups after preview:", sorted(g["name"] for g in (d if isinstance(d,list) else d.get("items",d.get("groups",[]))) if g["name"].startswith("组织/"))'
curl -s -X POST $A/org/run -H "$AH" -H "$J" -d '{"dry_run":false}' | j '"3 sync:", d["status"], "changes", d["summary"]["membership_changes"]'
curl -s $A/departments -H "$AH" | j '"   departments:", sorted((x["name"], x["members"]) for x in d["departments"] if x["name"].startswith("组织/"))'

# The directory says carol left; the guard lets one of two through only above 50%.
ORG2=$(echo "$ORG" | python3 -c 'import sys,json;d=json.load(sys.stdin);d["people"][1]["active"]=False;print(json.dumps(d))')
curl -s -X POST $A/org/file -H "$AH" -H "$J" -d "$ORG2" >/dev/null
curl -s -X POST $A/org/run -H "$AH" -H "$J" -d '{"dry_run":false}' | j '"4 guard at 20%:", d["status"], d["summary"]["held"][:24]'
curl -s -X PUT $A/org -H "$AH" -H "$J" -d '{"source":"file","group_prefix":"组织/","max_leaver_percent":60}' >/dev/null
curl -s -X POST $A/org/run -H "$AH" -H "$J" -d '{"dry_run":false}' | j '"   at 60%:", d["status"], "leavers", d["summary"]["leavers"]'
curl -s $A/leavers -H "$AH" | j '"   to handle:", [(x["user_label"], x["status"], x["reason"]) for x in d["leavers"]]'

# Health and versions.
curl -s $A/health -H "$AH" | j '"5 health:", d["level"], [(c["key"], c["level"]) for c in d["checks"]]'
curl -s $A/versions -H "$AH" | j '"   versions:", [(r["version"], r["mode"], r["count"]) for r in d["rows"]], "server", d["server_version"]'
curl -s $A/admin-log -H "$AH" | j '"   admin log:", sorted({r["action"] for r in d["rows"] if "/org" in r["action"] or "/leavers" in r["action"]})'

# Offboard alice by hand: her computer locks at its next quick check (about 20 s).
ALICE=$(curl -s $A/leavers -H "$AH" | j '[p["id"] for p in d["people"] if p["label"]=="alice"][0]')
T0=$(date +%s)
curl -s -X POST $A/leavers/$ALICE/offboard -H "$AH" -H "$J" -d '{"successor_id":0}' | j '"6 offboard alice:", d'
for _ in $(seq 1 40); do S2=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["status"]'); [ "$S2" = locked ] && break; sleep 1; done
echo "   alice computer: $S2 after $(( $(date +%s) - T0 )) s"
curl -s -X POST $S/api/auth/login -H "$J" -d '{"username":"alice","password":"Alice-pass-123!"}' -o /dev/null -w "   alice signs in: HTTP %{http_code}\n"
curl -s $A/leavers -H "$AH" | j '"   list:", [(x["user_label"], x["status"]) for x in d["leavers"]]'

