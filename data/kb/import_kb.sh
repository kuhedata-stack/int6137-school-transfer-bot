#!/bin/bash
# 导入拆分后的知识库两片，成功后删除旧来源
set -u
export PATH="/Users/pengjianhui/.nvm/versions/node/v22.23.3/bin:$PATH"
export TOKENPROXY_API_KEY="${TOKENPROXY_API_KEY:?需要 TOKENPROXY_API_KEY}"

cd /Users/pengjianhui/Desktop/6136

call() {
  local label="$1" args="$2"
  local i
  for i in 1 2 3 4 5; do
    out=$(aiep tools call "$label" --args-file "$args" 2>&1 | grep -v "Warning\|trace-warnings")
    if echo "$out" | head -1 | grep -q '{'; then
      echo "$out"
      return 0
    fi
    echo "  重试 $i: $(echo "$out" | head -2 | tr '\n' ' ')"
    sleep 8
  done
  return 1
}

echo "== 导入 part1 =="
python3 -c "
import json
t=open('data/kb/parts/kb_part1.md',encoding='utf-8').read()
json.dump({'markdown':t},open('/tmp/part1.json','w'),ensure_ascii=False)
print('载荷字符数:',len(t))
"
call kb_text_add /tmp/part1.json || { echo "part1 失败"; exit 1; }

echo "== 导入 part2 =="
python3 -c "
import json
t=open('data/kb/parts/kb_part2.md',encoding='utf-8').read()
json.dump({'markdown':t},open('/tmp/part2.json','w'),ensure_ascii=False)
print('载荷字符数:',len(t))
"
call kb_text_add /tmp/part2.json || { echo "part2 失败"; exit 1; }

echo "== 完成，等待索引 =="
sleep 10
