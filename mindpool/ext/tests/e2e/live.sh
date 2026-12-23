#!/usr/bin/env bash
# Batch 19: follow a work computer's running conversation on the company web page, and stop it
# from there. Only the employee sees it. After up.sh + enroll.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; AH="authorization: Bearer $ADT"; H="authorization: Bearer $WT"; LH="authorization: Bearer $AT"; J='content-type: application/json'
A=$S/api/mindpool/admin
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
sync(){ curl -s -X POST $W/api/mindpool/client/sync -H "$H" >/dev/null; }
confirm(){ V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]'); curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null; }
live(){ curl -s $S/api/mindpool/me/live -H "$LH"; }

# 1 Off until the employee turns it on; the company allows it by default.
sync; confirm
curl -s $W/api/mindpool/client/status -H "$H" | j '"1 on the computer:", d["policy"]["live_view"], d["live"]["allowed"], d["live"]["enabled"]'
live | j '"   web page:", d["enabled"], [(c["sharing"]) for c in d["computers"]], len(d["sessions"])'

# 2 The employee turns it on.
curl -s -X PUT $W/api/mindpool/client/live -H "$H" -H "$J" -d '{"enabled":true}' | j '"2 turned on:", d["live"]["enabled"]'
for _ in $(seq 1 10); do [ "$(live | j '[c["sharing"] for c in d["computers"]]')" = "[True]" ] && break; sleep 1; done
live | j '"   computer sharing:", [c["sharing"] for c in d["computers"]]'

# 3 A long turn shows up while it runs, with its step.
AG=$(curl -s -X POST $W/api/agents -H "$H" -H "$J" -d '{"name":"长任务","config":{"security":{"tool_guard":{"enabled":false}}}}' | j 'd.get("agent_id")')
START=$(date +%s)
$PY $E/chat.py $W $WT $AG 'CALL execute {"command":"sleep 40 && echo slept-through"}' > /tmp/mp/live-chat.out 2>&1 &
CHAT=$!
SEEN=""
for _ in $(seq 1 25); do
  SEEN=$(live | j '[(s["title"], s["running"], [st["tool"] for t in s["turns"] for st in t["steps"]]) for s in d["sessions"] if s["running"]]')
  [ "$SEEN" != "[]" ] && break; sleep 1
done
echo "3 running on the web page: $SEEN"
TID=$(live | j '[s["thread_id"] for s in d["sessions"] if s["running"]][0]')
DEV=$(live | j '[s["device_id"] for s in d["sessions"] if s["running"]][0]')
live | j '"   question:", [t["question"][:40] for s in d["sessions"] if s["running"] for t in s["turns"]]'

# 4 Nobody else sees it; there is no admin view.
curl -s $S/api/mindpool/me/live -H "$AH" | j '"4 the admin as a person sees:", len(d["sessions"])'
curl -s -o /dev/null -w '   admin route: %{http_code}\n' $A/live -H "$AH"
curl -s -X POST $S/api/mindpool/me/live/stop -H "$AH" -H "$J" -d "{\"device_id\":\"$DEV\",\"thread_id\":\"$TID\"}" | j '"   admin stopping it:", d.get("code")'

# 5 Stop from the web page.
curl -s -X POST $S/api/mindpool/me/live/stop -H "$LH" -H "$J" -d "{\"device_id\":\"$DEV\",\"thread_id\":\"$TID\"}" | j '"5 stop:", d'
live | j '"   marked stopping:", [s["stopping"] for s in d["sessions"] if s["thread_id"] == "'$TID'"]'
for _ in $(seq 1 30); do kill -0 $CHAT 2>/dev/null || break; sleep 1; done
END=$(date +%s)
echo "   turn ended after $((END - START))s (would have run 40s); slept-through printed: $(grep -c slept-through /tmp/mp/live-chat.out)"
for _ in $(seq 1 10); do [ "$(live | j '[s["running"] for s in d["sessions"] if s["thread_id"] == "'$TID'"]')" = "[False]" ] && break; sleep 1; done
live | j '"   now running:", [s["running"] for s in d["sessions"] if s["thread_id"] == "'$TID'"]'
curl -s -X POST $S/api/mindpool/me/live/stop -H "$LH" -H "$J" -d "{\"device_id\":\"$DEV\",\"thread_id\":\"$TID\"}" | j '"   stopping it again:", d.get("code")'

# 6 Secrets are masked before they leave the computer.
$PY $E/chat.py $W $WT $AG '我的卡号是 4111 1111 1111 1111，帮我记一下' > /dev/null 2>&1
sleep 5
live | j '"6 masked:", any("[已脱敏:card]" in t["question"] for s in d["sessions"] for t in s["turns"]), any("4111 1111" in json.dumps(s, ensure_ascii=False) for s in d["sessions"])'

# 7 The company switch: off stops the sharing and clears the page.
curl -s $A/policy -H "$AH" | j 'json.dumps({**d["policy"], "live_view": False})' | curl -s -X PUT $A/policy -H "$AH" -H "$J" -d @- >/dev/null
sync; confirm; sleep 5
curl -s $W/api/mindpool/client/status -H "$H" | j '"7 company off, computer:", d["live"]["allowed"], d["live"]["enabled"]'
live | j '"   web page:", d["enabled"], len(d["sessions"])'
curl -s -X PUT $W/api/mindpool/client/live -H "$H" -H "$J" -d '{"enabled":true}' | j '"   turning it on now:", d.get("message", d.get("live"))'
curl -s $A/policy -H "$AH" | j 'json.dumps({**d["policy"], "live_view": True})' | curl -s -X PUT $A/policy -H "$AH" -H "$J" -d @- >/dev/null
sync; confirm

# 8 The employee turns it off: the server forgets at once.
for _ in $(seq 1 10); do [ "$(live | j 'len(d["sessions"])')" != "0" ] && break; sleep 1; done
live | j '"8 back on, sessions:", len(d["sessions"])'
curl -s -X PUT $W/api/mindpool/client/live -H "$H" -H "$J" -d '{"enabled":false}' | j '"   turned off:", d["live"]["enabled"]'
sleep 7
live | j '"   web page now:", len(d["sessions"])'

echo "9 server 500s: $(grep -c '" 500' /tmp/mp/logs/server.log)  tracebacks: $(grep -c Traceback /tmp/mp/logs/server.log) / work: $(grep -c Traceback /tmp/mp/logs/work.log)"
