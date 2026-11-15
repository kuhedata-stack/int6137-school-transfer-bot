# 从 DSH 凭据库读取 KANDEEPSEEK_API_KEY 到环境变量。不打印、不落盘明文。
# 用法： source data/load_llm_env.sh
__key=$(python3 - <<'PY'
import re
txt = open('/Users/pengjianhui/.dsh/.credentials.yaml').read()
m = re.search(r'^\s+KANDEEPSEEK_API_KEY:\s*(\S+)\s*$', txt, re.M)
print(m.group(1).strip().strip('"').strip("'") if m else '')
PY
)
export KANDEEPSEEK_API_KEY="$__key"
export INT6137_LLM_BASE="https://api.kanai.world:6860/v1"
export INT6137_LLM_MODEL="deepseek-v4.1-flash"
unset __key
