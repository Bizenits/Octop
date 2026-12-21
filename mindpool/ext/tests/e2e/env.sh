# Source after up.sh: W/S base URLs and tokens for the work owner (WT), an employee (AT) and the server admin (ADT).
W=http://127.0.0.1:18089; S=http://127.0.0.1:18090
tok(){ curl -s -X POST "$1/api/auth/login" -H 'content-type: application/json' -d "{\"username\":\"$2\",\"password\":\"$3\"}" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])'; }
WT=$(tok $W me 'Me-pass-12345!'); AT=$(tok $S alice 'Alice-pass-123!'); ADT=$(tok $S admin 'Adm1n-pass-123!')
