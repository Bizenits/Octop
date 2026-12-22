#!/usr/bin/env bash
# Company-published desktop releases, against up.sh. Prints one line per check.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd)
. "$E/env.sh"; AH="authorization: Bearer $ADT"
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
T=$(mktemp -d); head -c 200000 /dev/urandom > "$T/Mindpool-desktop-linux-amd64-1.1.0.deb"; printf 'exe' > "$T/Mindpool-desktop-windows-amd64-1.1.0.exe"
SHA=$(sha256sum "$T/Mindpool-desktop-linux-amd64-1.1.0.deb" | cut -d' ' -f1)

curl -s $S/api/mindpool/desktop/downloads | j '"1 empty manifest:", d["success"], d["data"]["client"], repr(d["data"]["min_version"])'
curl -s -X POST $S/api/mindpool/admin/releases -H "$AH" -H 'content-type: application/json' -d '{"version":"1.1.0","notes":"第一版","required":true}' | j '"2 created:", d["version"], d["published"], d["required"]'
curl -s -o /dev/null -w "   publish without installers: HTTP %{http_code}\n" -X PATCH $S/api/mindpool/admin/releases/1.1.0 -H "$AH" -H 'content-type: application/json' -d '{"published":true}'
curl -s -X POST $S/api/mindpool/admin/releases/1.1.0/assets/linux_x64/upload -H "$AH" -F "file=@$T/Mindpool-desktop-linux-amd64-1.1.0.deb" | j '"3 uploaded:", d["assets"]["linux_x64"]["name"], d["assets"]["linux_x64"]["size"], d["assets"]["linux_x64"]["sha256"]=="'$SHA'"'
curl -s -X PUT $S/api/mindpool/admin/releases/1.1.0/assets/win_x64/link -H "$AH" -H 'content-type: application/json' -d '{"url":"https://files.example.com/Mindpool-1.1.0.exe","sha256":"'$(printf 'a%.0s' $(seq 64))'"}' | j '"   linked:", d["assets"]["win_x64"]["url"]'
curl -s -o /dev/null -w "   http link refused: HTTP %{http_code}\n" -X PUT $S/api/mindpool/admin/releases/1.1.0/assets/win_x64/link -H "$AH" -H 'content-type: application/json' -d '{"url":"http://x/a.exe","sha256":"'$(printf 'a%.0s' $(seq 64))'"}'
curl -s -o /dev/null -w "   bad type refused: HTTP %{http_code}\n" -X POST $S/api/mindpool/admin/releases/1.1.0/assets/mac_arm/upload -H "$AH" -F "file=@$T/Mindpool-desktop-linux-amd64-1.1.0.deb;filename=evil.sh"
curl -s $S/api/mindpool/desktop/downloads | j '"4 before publish:", d["data"]["client"]'
curl -s -X PATCH $S/api/mindpool/admin/releases/1.1.0 -H "$AH" -H 'content-type: application/json' -d '{"published":true}' | j '"5 published:", d["published"]'
curl -s $S/api/mindpool/desktop/downloads > "$T/m.json"
j '"6 manifest:", d["data"]["client"]["stable"]["tag"], sorted(d["data"]["client"]["stable"]["assets"]), "min", d["data"]["min_version"]' < "$T/m.json"
URL=$(j 'd["data"]["client"]["stable"]["assets"]["linux_x64"]["url"]' < "$T/m.json")
curl -s "$URL" -o "$T/got.deb"; echo "7 download without login matches: $([ "$(sha256sum "$T/got.deb" | cut -d' ' -f1)" = "$SHA" ] && echo yes || echo NO)"
curl -s -o /dev/null -w "   other file: HTTP %{http_code}\n" "$S/api/mindpool/desktop/files/1.1.0/..%2Fconfig.json"
curl -s -o /dev/null -w "8 admin list as employee: HTTP %{http_code}\n" $S/api/mindpool/admin/releases -H "authorization: Bearer $AT"
curl -s -X POST $S/api/update/upgrade -H "$AH" -H 'content-type: application/json' -d '{}' | j '"9 upstream upgrade:", d["error"]["code"]'
curl -s -X POST $W/api/update/check -H "authorization: Bearer $WT" | j '"   on work instance:", d["error"]["code"]'
