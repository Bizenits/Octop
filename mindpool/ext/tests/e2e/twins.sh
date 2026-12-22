#!/usr/bin/env bash
# Batch 10 digital twins, after up.sh + enroll.sh + records.sh + insight.sh
# (alice has work records and a model for reading them is chosen). One line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd)
. "$E/env.sh"; AH="authorization: Bearer $ADT"; ME="authorization: Bearer $AT"; H="authorization: Bearer $WT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
J='content-type: application/json'; A=$S/api/mindpool/admin/twins; T=$S/api/mindpool/me/twin
UID_OF(){ curl -s $A -H "$AH" | j "next(u['id'] for u in d['users'] if u['label'] == '$1')"; }
catalog(){ curl -s -X POST $W/api/mindpool/client/catalog/sync -H "$H" | j "\"$1\", [(i[\"note\"], i[\"required\"], i[\"installed\"], i[\"up_to_date\"]) for i in d[\"catalog\"] if i[\"ref_id\"].startswith(\"twin-\")]"; }

curl -s -X POST $T/refresh -H "$ME" | j '"1 while closed:", d["detail"]'
curl -s -X PUT $A/settings -H "$AH" -H "$J" -d '{"enabled":true}' | j '"   opened:", d["settings"], "model ready", d["model_ready"]'
curl -s $S/api/mindpool/team/pages -H "$ME" | j '"   alice sees the page:", d["twin"]'
curl -s $T -H "$ME" | j '"2 before:", d["twin"], "records to read", d["unread"]'
curl -s -X POST $T/refresh -H "$ME" >/dev/null; sleep 3
curl -s $T -H "$ME" > /tmp/mp/twin.json; j '"   built:", [(i["kind"], i["title"]) for i in d["items"]], "left", d["unread"], repr(d["twin"]["error"])' < /tmp/mp/twin.json
curl -s -X POST $T/refresh -H "$ME" | j '"   again at once:", d["detail"]'
ALICE=$(UID_OF alice)
curl -s -o /dev/null -w "3 admin reads it unasked: HTTP %{http_code}\n" $A/$ALICE -H "$AH"
curl -s -o /dev/null -w "   alice on the admin page: HTTP %{http_code}\n" $A -H "$ME"
catalog "4 on her own computer:"
curl -s $W/api/experts/published -H "$H" | j '"   local experts:", [e["name"] for e in (d if isinstance(d, list) else d.get("items", []))]'
IID=$(j 'd["items"][1]["id"]' < /tmp/mp/twin.json)
curl -s -X PATCH $T/items/$IID -H "$ME" -H "$J" -d '{"content":"先写结论，再列数据，最后写风险。"}' >/dev/null
catalog "   after an edit:"

curl -s -X POST $S/api/users -H "$AH" -H "$J" -d '{"username":"bob","password":"Bob-pass-12345!","role":"user"}' >/dev/null
BT=$(curl -s -X POST $S/api/auth/login -H "$J" -d '{"username":"bob","password":"Bob-pass-12345!"}' | j 'd["access_token"]'); BH="authorization: Bearer $BT"; BOB=$(UID_OF bob)
curl -s -X POST $T/refresh -H "$BH" >/dev/null; sleep 1
curl -s -X POST $T/items -H "$BH" -H "$J" -d '{"kind":"habit","title":"私人习惯","content":"只给自己"}' >/dev/null
curl -s -X POST $T/share -H "$BH" | j '"5 bob shares only habits:", d["detail"]'
curl -s -X POST $T/items -H "$BH" -H "$J" -d '{"kind":"practice","title":"先看合同金额","content":"先核对金额和日期。"}' >/dev/null
curl -s -o /dev/null -w "   bob edits an item of alice: HTTP %{http_code}" -X PATCH $T/items/$IID -H "$BH" -H "$J" -d '{"content":"改掉"}'; curl -s $T -H "$ME" | j '", kept:", d["items"][1]["content"]'
curl -s -X POST $T/share -H "$BH" | j '"   request:", d["twin"]["share"]'
catalog "   before approval, alice:"
curl -s $A/$BOB -H "$AH" | j '"   admin sees:", [i["title"] for i in d["items"]]'
curl -s -X POST $A/$BOB/share -H "$AH" -H "$J" -d '{"approve":true}' | j '"6 approved:", [t["share"] for t in d["twins"] if t["user_label"] == "bob"]'
catalog "   alice can install:"
curl -s -X POST $W/api/mindpool/client/catalog/expert/twin-$BOB/install -H "$H" >/dev/null; catalog "   installed:"

curl -s -X POST $A/$ALICE/handover -H "$AH" -H "$J" -d "{\"frozen\":true,\"successor_id\":$BOB}" | j '"7 handed over:", [(t["status"], t["successor_label"]) for t in d["twins"] if t["user_label"] == "alice"]'
curl -s -X PATCH $T/items/$IID -H "$ME" -H "$J" -d '{"content":"x"}' | j '"   alice edits:", d["detail"]'
curl -s $A/$ALICE -H "$AH" | j '"   admin sees without habits:", [i["title"] for i in d["items"]]'
catalog "   no longer hers:"
curl -s -X POST $A/$ALICE/handover -H "$AH" -H "$J" -d '{"frozen":false}' | j '"   given back:", [t["status"] for t in d["twins"] if t["user_label"] == "alice"]'
curl -s "$S/api/mindpool/admin/record-views" -H "$AH" | j '"   looks logged:", [(v["viewer_label"], v["owner_label"]) for v in d if v["action"] == "twin"]'
curl -s -X POST $S/api/mindpool/admin/privacy/$ALICE/erase -H "$AH" -H "$J" -d '{"confirm":"alice"}' | j '"8 erased with her data:", d["counts"].get("twin")'
curl -s $T -H "$ME" | j '"   left:", d["twin"], d["items"]'
