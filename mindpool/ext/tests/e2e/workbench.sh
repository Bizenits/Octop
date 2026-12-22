#!/usr/bin/env bash
# Batch 13: full-text search, Office files, the timeline, folder schedules, two
# projects at once, and undo with the company server down. After up.sh +
# enroll.sh. One line per check. Stops the company server at the end.
set -uo pipefail
E=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$E/../../../.." && pwd); PY="$REPO/.venv/bin/python"
. "$E/env.sh"; H="authorization: Bearer $WT"; J='content-type: application/json'
j(){ python3 -c "import sys,json;d=json.load(sys.stdin);print($1)"; }
P=$(python3 -c "import json;print(json.load(open('/tmp/mp/p.json'))['project_id'])"); AG=$(cat /tmp/mp/agent)
V=$(curl -s $W/api/mindpool/client/status -H "$H" | j 'd["notice"]["version"]'); curl -s -X POST $W/api/mindpool/client/consent -H "$H" -H "$J" -d "{\"version\":$V}" >/dev/null
C="$PY $E/chat.py $W $WT $AG"
sq(){ curl -s -G "$W/api/mindpool/projects/$P/search" --data-urlencode "q=$1" -H "$H"; }

# Search: Chinese text in a Markdown file and in a Word file someone dropped in.
printf '甲方应在三十日内付款，违约金为合同总额的百分之五。\n' > /tmp/mp/proj/docs/合同.md
"$PY" -c 'from docx import Document;d=Document();d.add_paragraph("投标保证金为二十万元");d.save("/tmp/mp/proj/docs/招标.docx")'
sq 违约金 | j '"1 search 违约金:", [(h["path"], h["snippet"][:12]) for h in d["hits"]]'
sq 保证金 | j '"   search in Word:", [h["path"] for h in d["hits"]]'
$C 'CALL search_project_files {"query":"付款"}' 2>&1 | grep -o 'docs/合同.md' | head -1 | sed 's/^/   the AI finds: /'

# Office files: made by the AI, never over an existing file, listed and removable.
$C 'CALL create_office_file {"path":"报告/周报.docx","title":"周报","markdown":"# 进展\n- 招标文件已完成\n| 项目 | 状态 |\n| --- | --- |\n| 甲 | 进行中 |"}' 2>&1 | grep -o '已生成[^"]*字节）' | head -1 | sed 's/^/2 /'
$C 'CALL create_office_file {"path":"数据.xlsx","sheets":[{"name":"销售","rows":[["城市","金额"],["雅加达",120]]}]}' >/dev/null 2>&1
$C 'CALL create_office_file {"path":"汇报.pptx","title":"季度汇报","slides":[{"title":"亮点","bullets":["收入增长"]}]}' >/dev/null 2>&1
$C 'CALL create_office_file {"path":"报告/周报.docx","markdown":"x"}' 2>&1 | grep -o '已经存在[^"]*' | head -1 | sed 's/^/   again: /'
$C 'CALL create_office_file {"path":"../外面.docx","markdown":"x"}' 2>&1 | grep -o '只能写在项目文件夹里' | head -1 | sed 's/^/   outside: /'
ls /tmp/mp/proj/报告/周报.docx /tmp/mp/proj/数据.xlsx /tmp/mp/proj/汇报.pptx 2>&1 | wc -l | sed 's/^/   files on disk: /'
curl -s "$W/api/mindpool/projects/$P/results" -H "$H" | j '"   results:", sorted(r["path"] for r in d if r["op"]=="office")'
sq 雅加达 | j '"   searchable:", [h["path"] for h in d["hits"]]'
curl -s -X POST "$W/api/mindpool/projects/$P/office/remove" -H "$H" -H "$J" -d '{"path":"docs/合同.md"}' | j '"   remove a file it did not make:", d.get("message")'
curl -s -X POST "$W/api/mindpool/projects/$P/office/remove" -H "$H" -H "$J" -d '{"path":"汇报.pptx"}' | j '"   remove its own:", d'

# Timeline: the steps of the last turns, in order.
curl -s "$W/api/mindpool/projects/$P/timeline" -H "$H" | j '"3 timeline:", [(t["question"][:22], [(s["tool"], s["status"]) for s in t["steps"]]) for t in d["turns"][:2]]'

# A schedule on the project's expert runs in the folder.
CR=$(curl -s -X POST "$W/api/agents/$AG/cron" -H "$H" -H "$J" -d '{"name":"每日整理","trigger":"cron:0 9 * * 1-5","prompt":"CALL ls {\"path\":\"/\"}","fresh_thread":true}' | j 'd["id"]')
curl -s "$W/api/agents/$AG/cron" -H "$H" | j '"4 schedule:", [(c["name"], c["trigger"]) for c in d]'
curl -s -X POST "$W/api/agents/$AG/cron/$CR/run-now" -H "$H" -o /dev/null -w "   run now: HTTP %{http_code}\n"
for _ in $(seq 1 30); do N=$(curl -s "$W/api/agents/$AG/cron/$CR" -H "$H" | j 'd.get("last_status") or ""'); [ -n "$N" ] && break; sleep 2; done
echo "   last run: $N"

# Two projects at once.
mkdir -p /tmp/mp/proj2; echo "# 第二个项目" > /tmp/mp/proj2/README.md
curl -s -X POST $W/api/mindpool/projects -H "$H" -H "$J" -d '{"path":"/tmp/mp/proj2"}' > /tmp/mp/p2.json
AG2=$(python3 -c "import json;print(json.load(open('/tmp/mp/p2.json'))['agent_id'])")
( $C 'CALL write_file {"file_path":"/a.md","content":"一号项目\n"}' > /tmp/mp/par1.out 2>&1 & $PY $E/chat.py $W $WT $AG2 'CALL write_file {"file_path":"/b.md","content":"二号项目\n"}' > /tmp/mp/par2.out 2>&1 & wait )
echo "5 two at once: $(cat /tmp/mp/proj/a.md 2>/dev/null)| $(cat /tmp/mp/proj2/b.md 2>/dev/null)| crossed: $(ls /tmp/mp/proj/b.md /tmp/mp/proj2/a.md 2>/dev/null | wc -l)"

# Undo and reading with the company server down.
pkill -f "MINDPOOL_ROLE=server" 2>/dev/null; fuser -k 18090/tcp >/dev/null 2>&1; sleep 2
curl -s -o /dev/null -w "6 server down: %{http_code}\n" $S/api/mindpool/info
T=$(curl -s "$W/api/mindpool/projects/$P/turns" -H "$H" | j "next(t['thread_id']+' '+t['message_id'] for t in d if any(f['rel']=='a.md' for f in t['files']))")
set -- $T
curl -s -X POST "$W/api/mindpool/projects/$P/turns/$1/$2/rewind" -H "$H" -H "$J" -d '{"apply":true}' | j '"   undo offline:", d["applied"]'
test -e /tmp/mp/proj/a.md && echo "   a.md still there" || echo "   a.md removed"
curl -s "$W/api/mindpool/projects/$P/results" -H "$H" | j '"   results offline:", len(d)'
sq 保证金 | j '"   search offline:", [h["path"] for h in d["hits"]]'
