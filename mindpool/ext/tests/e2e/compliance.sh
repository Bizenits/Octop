#!/usr/bin/env bash
# Batch 11: content check, appeals, audit search, spot checks, duties, two-step
# sign-in and memory. After up.sh + enroll.sh + records.sh. One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
OCTOP="$REPO/.venv/bin/octop"; ROOT=${ROOT:-/tmp/mp}; . "$E/env.sh"
F=http://127.0.0.1:19100; ADM=$S/api/mindpool/admin; JS='content-type: application/json'
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
as(){ local t=$1; shift; curl -s -H "authorization: Bearer $t" -H "$JS" "$@"; }
code(){ local t=$1; shift; as "$t" -o /dev/null -w '%{http_code}' "$@"; }
A=$(cat $ROOT/agent); chat(){ $PY $E/chat.py $W $WT $A "$@" 2>&1; }
V=$(as $WT $W/api/mindpool/client/status | j 'd["notice"]["version"]')
as $WT -X POST $W/api/mindpool/client/consent -d "{\"version\":$V}" | j '"1 notice mentions the check:", "敏感内容检查" in d["notice"]["text"], "pending", d["notice"]["pending"]'
as $ADT $ADM/dlp | j '"  rules:", d["ready"], "example", d["example"], len(d["settings"]["rules"])'

# ── The three levels ──
seen(){ curl -s $F/seen | j "$1"; }
# Octop masks phones, IDs and common keys on the computer already; a card number gets through.
chat '客户银行卡6222021234567890128，写个回访提纲' > $ROOT/mask.out; grep -c '"done"' $ROOT/mask.out | sed 's/^/2 masked turn done: /'
seen '"  model got the number:", any("6222021234567890128" in x["text"] for x in d), "placeholder:", any("[已脱敏:银行卡号]" in x["text"] for x in d)'
as $WT "$W/api/mindpool/client/dlp?after=0" | j '"  told on the computer:", [(i["level"], i["rule"]) for i in d["items"]]'
B=$(seen 'len(d)')
chat '机密★ 五年 项目计划' > $ROOT/block.out; TH=$(grep -o '^thread [^ ]*' $ROOT/block.out | cut -d' ' -f2)
grep -o '内容没有发给模型：[^，。]*' $ROOT/block.out | head -1 | sed 's/^/3 blocked: /'
seen "'  reached the model:', any('机密★' in x['text'] for x in d[$B:])"
chat '这是内部资料，帮我润色' > $ROOT/remind.out; grep -c '"done"' $ROOT/remind.out | sed 's/^/4 reminded turn done: /'
as $WT "$W/api/mindpool/client/dlp?after=1" | j '"  told on the computer:", [(i["level"], i["rule"]) for i in d["items"]]'
as $ADT $ADM/dlp/events | j '"  events:", sorted((r["user_label"], r["level"], r["rule_name"], r["context"]) for r in d["rows"])'

# ── Appeal ──
EV=$(as $AT $S/api/mindpool/me/dlp | j '[r["id"] for r in d["rows"] if r["level"]=="block" and not r["background"]][0]')
echo "5 alice appeals: $(code $AT -X POST $S/api/mindpool/me/dlp/$EV/appeal -d '{"reason":"这是公开的样例"}'), twice: $(code $AT -X POST $S/api/mindpool/me/dlp/$EV/appeal -d '{"reason":"再来一次"}'), alice on decide: $(code $AT -X POST $ADM/dlp/events/$EV/decide -d '{"allow":true}')"
as $ADT -X POST $ADM/dlp/events/$EV/decide -d '{"allow":true,"note":"可以"}' | j '"  decided:", d["status"], d["note"]'
chat '机密★ 五年 项目计划' $TH | grep -c '"done"' | sed 's/^/  same conversation goes through: /'
chat '机密★ 五年 项目计划' | grep -c '内容没有发给模型' | sed 's/^/  another conversation is still blocked: /'

# ── Rules, and failing closed ──
echo "6 rules without a usable one: $(code $ADT -X PUT $ADM/dlp -d '{"enabled":true,"rules":[]}')"
as $ADT -X POST $ADM/dlp/test -d '{"text":"Orion 13800138000","rules":{"enabled":true,"rules":[{"name":"项目代号","level":"block","words":["orion"]}]}}' | j '"  trying a rule:", d["blocked"], d["hits"]'
db(){ $PY - "$1" <<'P'
import glob,sqlite3,sys
p=[f for f in glob.glob('/tmp/mp/server/**/*.db',recursive=True) if 'octop' in f.rsplit('/',1)[-1]][0]
c=sqlite3.connect(p,timeout=20)
if sys.argv[1]=="break":
    c.execute("CREATE TABLE IF NOT EXISTS e2e_keep AS SELECT body FROM mindpool_policies WHERE name='dlp'")
    c.execute("UPDATE mindpool_policies SET body='{\"enabled\":true,\"rules\":[]}', version=version+1 WHERE name='dlp'")
else:
    c.execute("UPDATE mindpool_policies SET body=(SELECT body FROM e2e_keep), version=version+1 WHERE name='dlp'"); c.execute("DROP TABLE e2e_keep")
c.commit(); print("  rules in the database:", sys.argv[1])
P
}
db break; B=$(seen 'len(d)')
chat 'hello without rules' | grep -o '敏感内容检查暂时不能用' | head -1 | sed 's/^/7 no usable rules: /'
seen "'  calls that reached the model:', sum('hello without rules' in x['text'] for x in d[$B:])"
db restore; chat 'hello again' | grep -c '"done"' | sed 's/^/  rules back, turn done: /'

# ── Audit search ──
as $ADT "$ADM/audit" | j '"8 audit kinds:", sorted({a["kind"] for a in d["actions"]}), "rows", d["total"] > 10'
as $ADT "$ADM/audit?kind=system&action=auth.login" | j '"  sign-ins by:", sorted({r["actor"] for r in d["rows"]})'
AID=$(as $ADT $ADM/access | j '[p["id"] for p in d["people"] if p["label"]=="alice"][0]')
as $ADT "$ADM/audit?kind=consent&actor=$AID" | j '"  alice confirmed:", [r["target"] for r in d["rows"]][:3]'
as $ADT "$ADM/audit?until=1000" | j '"  before 1970-01-01 00:16:", d["total"]'

# ── Spot check ──
M=$(date +%Y-%m); CK=$(as $ADT -X POST $ADM/spot-checks -d "{\"month\":\"$M\"}" | tee $ROOT/spot.json | j 'd["id"]')
j '"9 drawn:", len(d["items"]) > 0, len(d["items"]) <= 3, "records", d["totals"]["records"] > 0, "partial", d["totals"]["partial"], "dlp", d["totals"]["dlp"]' < $ROOT/spot.json
IT=$(j 'd["items"][0]["id"]' < $ROOT/spot.json)
echo "  problem without a note: $(code $ADT -X PUT $ADM/spot-checks/$CK/items/$IT -d '{"result":"issue"}')"
as $ADT -X PUT $ADM/spot-checks/$CK/items/$IT -d '{"result":"issue","note":"写了客户电话"}' | j '"  marked:", d["reviewed"], d["issues"]'
echo "  drawing again once started: $(code $ADT -X POST $ADM/spot-checks -d "{\"month\":\"$M\"}")"
as $ADT $ADM/spot-checks/$CK/report | grep -E '^# |发现问题|写了客户电话' | sed 's/^/  report: /'

# ── Memory on the employee's computer ──
chat 'CALL memory_save {"content":"用户喜欢简短","kind":"Preference"}' > $ROOT/mem.out
grep -o 'hitl_required\|interrupt[a-z_.]*\|approval[a-z_.]*' $ROOT/mem.out | sort -u | tr '\n' ' ' | sed 's/^/10 saving a memory waits for approval: /'; echo

# ── Two-step sign-in of local admins ──
as $ADT -X PUT $ADM/access/mfa -d '{"require":true}' | j '"11 without my own second step:", d["error"]["message"] if "error" in d else d.get("detail")'
export OCTOP_HOME=$ROOT/server; [ -s "$ROOT/server_db" ] && export OCTOP_DATABASE_URL=$(cat "$ROOT/server_db")
"$OCTOP" user create boss2 --password 'Boss2-pass-123!' --role admin >/dev/null
"$OCTOP" user create carol --password 'Carol-pass-123!' --role user >/dev/null
"$OCTOP" user create dave --password 'Dave-pass-1234!' --role user >/dev/null
RE=$(as $ADT -X POST $S/api/auth/mfa/reauth -d '{"password":"Adm1n-pass-123!"}' | j 'd["reauth_token"]')
SEC=$(as $ADT -X POST $S/api/auth/mfa/totp/begin -d "{\"reauth_token\":\"$RE\"}" | j 'd["secret"]')
otp(){ python3 -c "
import base64,hmac,struct,sys,time
s=sys.argv[1]; k=base64.b32decode(s+'='*(-len(s)%8)); h=hmac.new(k,struct.pack('>Q',int(time.time())//30),'sha1').digest(); o=h[-1]&15
print(f'{(struct.unpack(\">I\",h[o:o+4])[0]&0x7fffffff)%10**6:06d}')" "$SEC"; }
echo "  admin turns on two-step: $(code $ADT -X POST $S/api/auth/mfa/totp/confirm -d "{\"code\":\"$(otp)\",\"reauth_token\":\"$RE\"}")"
PEND=$(curl -s -X POST $S/api/auth/login -H "$JS" -d '{"username":"admin","password":"Adm1n-pass-123!"}' | j 'd["mfa_token"]')
sleep $((31 - $(date +%s) % 30))  # a code works once
ADT=$(curl -s -X POST $S/api/auth/mfa/verify -H "$JS" -d "{\"mfa_token\":\"$PEND\",\"method\":\"totp\",\"code\":\"$(otp)\"}" | j 'd["access_token"]')
as $ADT -X PUT $ADM/access/mfa -d '{"require":true}' | j '"  required now:", d["mfa"]["require"], [(p["label"], p["mfa"]) for p in d["people"] if p["admin"]]'
B2=$(tok $S boss2 'Boss2-pass-123!')
as $B2 $S/api/mindpool/me/access | j '"  boss2 told to add it:", d["needs_mfa"]'
echo "  boss2 on Mindpool admin: $(code $B2 $ADM/devices), on Octop users: $(code $B2 $S/api/users), own account page: $(code $B2 $S/api/auth/mfa/status)"
echo "  admin on Mindpool admin: $(code $ADT $ADM/devices), on Octop users: $(code $ADT $S/api/users)"
as $ADT -X PUT $ADM/access/mfa -d '{"require":false}' >/dev/null
echo "  not required: boss2 on Octop users: $(code $B2 $S/api/users)"

# ── Separated duties ──
id(){ as $ADT $ADM/access | j "[p['id'] for p in d['people'] if p['label']=='$1'][0]"; }
I1=$(id admin); I2=$(id boss2); I3=$(id carol); I4=$(id dave)
CT=$(tok $S carol 'Carol-pass-123!'); DT=$(tok $S dave 'Dave-pass-1234!')
as $ADT -X PUT $ADM/access/duties -d "{\"enabled\":true,\"system\":[$I1],\"audit\":[$I2],\"business\":[$I4]}" | j '"12 an Octop admin as auditor:", d.get("detail") or d["error"]["message"]'
as $ADT -X PUT $ADM/access/duties -d "{\"enabled\":true,\"system\":[$I1],\"audit\":[$I3],\"business\":[$I4]}" | j '"  on:", d["applied"], d["duties"]["enabled"]'
row(){ echo "  $1: policy $(code $2 $ADM/policy) records $(code $2 $ADM/records) events $(code $2 $ADM/events) audit $(code $2 $ADM/audit) departments $(code $2 $ADM/departments) devices $(code $2 $ADM/devices) edit-rules $(code $2 -X PUT $ADM/dlp -d '{}')"; }
row 'system  ' $ADT; row 'auditor ' $CT; row 'business' $DT; row 'no duty ' $B2
as $CT $S/api/mindpool/team/pages | j '"  auditor sees the admin entry:", d["admin"]'
echo "  admin resets auditor's password: $(code $ADT -X POST $S/api/users/$I3/reset-password -d '{"password":"Taken-over-123!"}'), an ordinary user's: $(code $ADT -X PATCH $S/api/users/$AID -d '{"display_name":"alice"}')"
OFF="{\"enabled\":false,\"system\":[$I1],\"audit\":[$I3],\"business\":[$I4]}"
TS=$(as $ADT -X PUT $ADM/access/duties -d "$OFF" | tee $ROOT/prop.json | j 'd["proposal"]["ts"]')
j '"  turning it off alone:", d["applied"], "still on", d["duties"]["enabled"]' < $ROOT/prop.json
echo "  admin confirms own change: $(code $ADT -X POST $ADM/access/duties/confirm -d "{\"ts\":$TS}"), auditor confirms: $(code $CT -X POST $ADM/access/duties/confirm -d "{\"ts\":$TS}")"
as $ADT $ADM/access | j '"  separated:", d["duties"]["enabled"]'
as $ADT "$ADM/audit?kind=change&limit=100" | j '"13 logged:", sorted({r["action"] for r in d["rows"] if "access" in r["action"] or "dlp" in r["action"] or "spot" in r["action"]})'
