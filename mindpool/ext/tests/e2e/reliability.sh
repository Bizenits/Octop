#!/usr/bin/env bash
# Batch 16: failover to a fallback channel, the per-minute limit, record bodies in a
# folder and moving them out and back, instances and leases. After up.sh + enroll.sh.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; AH="authorization: Bearer $ADT"; H="authorization: Bearer $WT"; J='content-type: application/json'
A=$S/api/mindpool/admin
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
sync(){ curl -s -X POST $W/api/mindpool/client/sync -H "$H" >/dev/null; }
pol(){ curl -s $A/policy -H "$AH" | j "json.dumps({**d['policy'], **$1})" | curl -s -X PUT $A/policy -H "$AH" -H "$J" -d @-; }
confirm(){ V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]'); curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null; }
C="$PY $E/chat.py $W $WT $(cat /tmp/mp/agent)"

# 1 A provider that always answers 503, with the working one as its fallback.
OCTOP_HOME=/tmp/mp/server env $( [ -s /tmp/mp/server_db ] && echo OCTOP_DATABASE_URL=$(cat /tmp/mp/server_db)) "$REPO/.venv/bin/octop" provider create --name down --kind openai \
  --base-url http://127.0.0.1:19100/down/v1 --api-key sk-down --models '[{"id":"fake-chat","name":"Fake Chat","context_window":32000}]' >/dev/null 2>&1
curl -s -X POST $S/api/providers -o /dev/null
OLD=$(curl -s $A/policy -H "$AH" | j 'json.dumps({k: d["policy"][k] for k in ("models", "default_model")})')
pol '{"models":[{"id":"fake-chat","provider":"down","model":"fake-chat","fallbacks":[{"provider":"upstream","model":"fake-chat"}]}],"default_model":"fake-chat"}' \
  | j '"1 policy with a fallback, version", d["version"]'
sync; confirm
for i in 1 2 3 4; do $C "failover turn $i" > /tmp/mp/f$i.out 2>&1; done
grep -c "失败\|error" /tmp/mp/f4.out | sed 's/^/   errors seen by the employee: /'
curl -s $A/cluster -H "$AH" | j '"   channels:", [(c["provider"], c["open"], c["tripped"]) for c in d["channels"]]'
curl -s $A/health -H "$AH" | j '"   failovers:", d["gateway"]["failovers"] > 0, "| failure rate counts them:", d["gateway"]["failure_rate"]'
curl -s $A/health -H "$AH" | j '"   check:", [c["text"] for c in d["checks"] if c["key"]=="channels"]'
curl -s -X POST $W/api/mindpool/client/sync -H "$H" | j '"   the work side sees no fallbacks:", "fallbacks" not in json.dumps(d["policy"])'

# 2 The per-minute limit.
pol "{**$OLD, \"calls_per_minute\": 2}" >/dev/null; sync; confirm
sleep $(( 61 - $(date +%S | sed 's/^0//') ))
for i in 1 2 3; do $C "rate turn $i" > /tmp/mp/r$i.out 2>&1; done
grep -ho "'message': '[^']*频繁[^']*'" /tmp/mp/r*.out | head -1 | sed 's/^/2 over the limit, the employee sees: /'
pol '{"calls_per_minute":0}' >/dev/null; sync; confirm

# 3 Record bodies in a folder.
curl -s -X PUT $A/storage -H "$AH" -H "$J" -d '{"kind":"files","directory":"relative/path"}' | j '"3 relative folder refused:", d.get("message") or d'
rm -rf /tmp/mp/bodies
for _ in $(seq 1 45); do [ "$(curl -s $A/storage -H "$AH" | j 'd["counts"]["records"]')" -gt 0 ] && break; sleep 2; done
curl -s -X PUT $A/storage -H "$AH" -H "$J" -d '{"kind":"files","directory":"/tmp/mp/bodies"}' | j '"   saved:", d["settings"]["kind"], d["counts"]'
$C "a body kept in the folder" >/dev/null 2>&1
for _ in $(seq 1 30); do [ "$(curl -s $A/storage -H "$AH" | j 'd["counts"]["outside"]')" -gt 0 ] && break; sleep 2; done
curl -s $A/storage -H "$AH" | j '"   after a new turn:", d["counts"]'
echo "   files in the folder: $(find /tmp/mp/bodies -type f | wc -l)"
curl -s -X POST $A/storage/migrate -H "$AH" -H "$J" -d '{"to":"store"}' >/dev/null
for _ in $(seq 1 60); do [ "$(curl -s $A/storage -H "$AH" | j 'd["migration"]["running"]')" = "False" ] && break; sleep 1; done
curl -s $A/storage -H "$AH" | j '"   moved out:", d["counts"], d["migration"]["moved"], "failed", d["migration"]["failed"]'
R=$(curl -s "$A/records?limit=1" -H "$AH" | j 'd[0]["id"] if isinstance(d,list) else d["records"][0]["id"]')
curl -s "$A/records/$R" -H "$AH" | j '"   a record still opens:", bool(d.get("title")), "missing" if "missing_body" in json.dumps(d) else "whole"'
curl -s -X POST $A/storage/migrate -H "$AH" -H "$J" -d '{"to":"db"}' >/dev/null
for _ in $(seq 1 60); do [ "$(curl -s $A/storage -H "$AH" | j 'd["migration"]["running"]')" = "False" ] && break; sleep 1; done
curl -s -X PUT $A/storage -H "$AH" -H "$J" -d '{"kind":"db"}' >/dev/null
curl -s $A/storage -H "$AH" | j '"   back in the database:", d["counts"], d["settings"]["kind"]'
curl -s "$A/records/$R" -H "$AH" | j '"   still opens:", "missing" if "missing_body" in json.dumps(d) else "whole"'

# 4 Instances and leases.
curl -s $A/cluster -H "$AH" | j '"4 instances:", [(i["alive"], i["me"]) for i in d["instances"]], "| leases:", sorted(l["name"] for l in d["leases"] if l["active"])'
curl -s -o /dev/null -w "   employee on cluster: HTTP %{http_code}\n" $A/cluster -H "authorization: Bearer $AT"
curl -s $A/admin-log -H "$AH" 2>/dev/null | j '"   storage change logged:", any("storage" in json.dumps(x) for x in d["rows"])'
