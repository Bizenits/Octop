#!/usr/bin/env bash
# Batch 7: personal mode connected with a company account. After up.sh + enroll.sh
# (the work instance stays enrolled). Starts a personal instance on 18091.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd)
PY="$REPO/.venv/bin/python"; OCTOP="$REPO/.venv/bin/octop"; ROOT=${ROOT:-/tmp/mp}
. "$E/env.sh"; AH="authorization: Bearer $ADT"; P=http://127.0.0.1:18091
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }

export OCTOP_HOME="$ROOT/personal"; rm -rf "$OCTOP_HOME"
"$OCTOP" init --admin-username me --admin-password 'Me-pass-12345!' --yes >/dev/null
# The employee's own key, configured before connecting.
"$OCTOP" provider create --name mine --kind openai --base-url http://127.0.0.1:19100/v1 --api-key sk-my-own --models '[{"id":"fake-chat","name":"My model"}]' >/dev/null
MINDPOOL_ROLE=personal MINDPOOL_SERVER_URL=$S OCTOP_PORT=18091 nohup "$OCTOP" run > "$ROOT/logs/personal.log" 2>&1 &
for _ in $(seq 1 60); do curl -sf $P/api/mindpool/info >/dev/null 2>&1 && break; sleep 1; done
PT=$(tok $P me 'Me-pass-12345!'); H="authorization: Bearer $PT"
curl -s $P/api/mindpool/info | j '"1 role:", d["role"]'

CODE=$(curl -s $P/api/mindpool/client/status -H "$H" | j 'd["pending"]["user_code"]')
curl -s "$S/api/mindpool/enroll/lookup?code=$CODE" -H "authorization: Bearer $AT" | j '"2 approve page sees mode:", d["device"]["mode"]'
BACK=$(curl -s -X POST $S/api/mindpool/enroll/decide -H "authorization: Bearer $AT" -H 'content-type: application/json' -d "{\"user_code\":\"$CODE\",\"approve\":true}" | j 'd.get("redirect","")')
[ -n "$BACK" ] && curl -s -o /dev/null "$BACK"; sleep 3
curl -s $P/api/mindpool/client/status -H "$H" | tee $ROOT/pst.json | j '"3 status:", d["status"], d["role"], "lock", d["policy"]["lock_model_settings"], "own_keys", d["policy"]["own_keys"], "upload", d["policy"]["upload_records"]'
curl -s $S/api/mindpool/admin/devices -H "$AH" | j '"   devices by mode:", sorted((x["user_label"], x["mode"]) for x in d if x["status"]=="active")'
curl -s $P/api/admin/providers -H "$H" | j '"4 own provider enabled:", [(p["name"], p["enabled"]) for p in (d if isinstance(d,list) else d.get("items",[]))]'
MINE=$(curl -s $P/api/admin/providers -H "$H" | j '[p["id"] for p in (d if isinstance(d,list) else d.get("items",[])) if p["name"]=="mine"][0]')
curl -s -X PATCH $P/api/admin/providers/$MINE -H "$H" -H 'content-type: application/json' -d '{"enabled":true}' | j '"   turn own key back on:", d.get("code"), d.get("message")'

A=$(curl -s $P/api/agents -H "$H" | j '([x["agent_id"] for x in (d if isinstance(d,list) else d.get("items",[]))] or [""])[0]')
[ -n "$A" ] || A=$(curl -s -X POST $P/api/agents -H "$H" -H 'content-type: application/json' -d '{"name":"助手"}' | j 'd.get("agent_id") or d.get("id")')
C="$PY $E/chat.py $P $PT $A"
$C 'hello before confirming' 2>&1 | grep -o '请先在[^"]*' | head -1 | sed 's/^/5 company model before confirming: /'
V=$(curl -s $P/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $P/api/mindpool/client/consent -H "$H" -H 'content-type: application/json' -d "{\"version\":$V}" | j '"6 confirmed:", d["notice"]["confirmed"], "text starts:", d["notice"]["text"][:12]'
$C 'hello from personal mode' 2>&1 | grep -c '^END' | sed 's/^/7 company model turns done: /'
$C '电话13800138000' >/dev/null 2>&1
curl -s "$S/api/mindpool/admin/dlp/events" -H "$AH" | j '"   content check in personal mode (no content kept):", [(r["level"], r["rule_name"], r["context"]) for r in d["rows"] if r["mode"]=="personal"]'
curl -s -X POST $P/api/mindpool/client/sync -H "$H" >/dev/null  # also reports usage
curl -s "$S/api/mindpool/admin/usage?days=1" -H "$AH" | j '"8 gateway usage:", sorted((r["user_label"], r["mode"], r["calls"]) for r in d["rows"])'
curl -s "$S/api/mindpool/admin/events" -H "$AH" | j '"   personal events (title kept?):", [(e["mode"], "title" in e["payload"]) for e in d if e["mode"]=="personal"][:3]'
curl -s "$S/api/mindpool/admin/records" -H "$AH" | j '"   records from personal mode:", sum(1 for r in d if r.get("mode")=="personal")'

# Collection of personal-mode records: off until the admin turns it on and the employee confirms again.
PPOL=$(curl -s $S/api/mindpool/admin/policy/personal -H "$AH" | j 'json.dumps({**d["policy"], "upload_records": True})')
curl -s -X PUT $S/api/mindpool/admin/policy/personal -H "$AH" -H 'content-type: application/json' -d "$PPOL" >/dev/null
curl -s -X POST $P/api/mindpool/client/sync -H "$H" | j '"   collection on: must confirm again:", d["notice"]["pending"], "upload", d["policy"]["upload_records"]'
V=$(curl -s $P/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]')
curl -s -X POST $P/api/mindpool/client/consent -H "$H" -H 'content-type: application/json' -d "{\"version\":$V}" >/dev/null
$C 'record this turn' >/dev/null 2>&1
echo "   waiting for the record…"
for _ in $(seq 1 45); do
  N=$(curl -s "$S/api/mindpool/admin/records" -H "$AH" | j 'sum(1 for r in d if r.get("mode")=="personal")'); [ "${N:-0}" -gt 0 ] && break; sleep 2
done
curl -s "$S/api/mindpool/admin/records" -H "$AH" | j '"   records from personal mode now:", [(r["level"], r["question"]) for r in d if r.get("mode")=="personal"]'

PPOL=$(curl -s $S/api/mindpool/admin/policy/personal -H "$AH" | j 'json.dumps({**d["policy"], "daily_token_quota": 1})')
curl -s -X PUT $S/api/mindpool/admin/policy/personal -H "$AH" -H 'content-type: application/json' -d "$PPOL" | j '"9 personal quota set:", d["policy"]["daily_token_quota"]'
$C 'over quota?' > $ROOT/quota.out 2>&1; grep -o '额度已用完[^"]*' $ROOT/quota.out | head -1 | sed 's/^/   personal turn: /'
WH="authorization: Bearer $WT"; WV=$(curl -s $W/api/mindpool/client/status -H "$WH" | j 'd["notice"]["version"]')
curl -s -X POST $W/api/mindpool/client/consent -H "$WH" -H 'content-type: application/json' -d "{\"version\":$WV}" >/dev/null
WA=$(cat $ROOT/agent); $PY $E/chat.py $W $WT $WA 'work mode still fine' 2>&1 | grep -c '^END' | sed 's/^/   work-mode turns done (own quota): /'

AID=$(curl -s $S/api/mindpool/admin/policy/personal -H "$AH" | j '[u["id"] for u in d["users"] if u["label"]=="alice"][0]')
PPOL=$(curl -s $S/api/mindpool/admin/policy/personal -H "$AH" | j "json.dumps({**d['policy'], 'own_key_users': [$AID]})")
curl -s -X PUT $S/api/mindpool/admin/policy/personal -H "$AH" -H 'content-type: application/json' -d "$PPOL" >/dev/null
curl -s -X POST $P/api/mindpool/client/sync -H "$H" | j '"10 granted own keys:", d["policy"]["own_keys"], "lock", d["policy"]["lock_model_settings"]'
curl -s -X PATCH $P/api/admin/providers/$MINE -H "$H" -H 'content-type: application/json' -d '{"enabled":true}' | j '"   own key on:", d.get("enabled"), d.get("code")'
curl -s -X PUT $P/api/providers/active-model -H "$H" -H 'content-type: application/json' -d '{"provider_name":"mine","model":"fake-chat"}' >/dev/null
curl -s -X POST $P/api/mindpool/client/sync -H "$H" >/dev/null  # also turns on token counts for own models
$C 'with my own key' 2>&1 | tee $ROOT/own.txt | grep -c '^END' | sed 's/^/   own-key turns done (company quota is used up): /'
curl -s -X POST $P/api/mindpool/client/sync -H "$H" >/dev/null
curl -s "$S/api/mindpool/admin/usage?days=1" -H "$AH" | j '"   own-key usage in the report:", [(r["user_label"], r["mode"], r["model"], r["total_tokens"]>0) for r in d["rows"] if r["own_key"]]'
PPOL=$(curl -s $S/api/mindpool/admin/policy/personal -H "$AH" | j "json.dumps({**d['policy'], 'own_key_users': []})")
curl -s -X PUT $S/api/mindpool/admin/policy/personal -H "$AH" -H 'content-type: application/json' -d "$PPOL" >/dev/null
curl -s -X POST $P/api/mindpool/client/sync -H "$H" >/dev/null
curl -s $P/api/admin/providers -H "$H" | j '"11 grant taken back, own provider:", [(p["name"], p["enabled"]) for p in (d if isinstance(d,list) else d.get("items",[])) if p["name"]=="mine"]'

DID=$(curl -s $S/api/mindpool/admin/devices -H "$AH" | j '[x["device_id"] for x in d if x["mode"]=="personal" and x["status"]=="active"][0]')
curl -s -X POST $S/api/mindpool/admin/devices/$DID/revoke -H "$AH" >/dev/null
curl -s -X POST $P/api/mindpool/client/sync -H "$H" | j '"12 after revoke:", d["status"]'
curl -s -o /dev/null -w "   personal app still usable: HTTP %{http_code}\n" $P/api/agents -H "$H"
