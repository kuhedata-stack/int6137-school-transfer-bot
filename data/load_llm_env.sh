# LLM 环境配置。用法：source data/load_llm_env.sh [official|local]
# 默认 official（DeepSeek 官方 API，公网可部署）。
# 密钥从 ~/.dsh/.credentials.yaml 读取，不打印明文、不落盘。

__backend="${1:-official}"

if [ "$__backend" = "local" ]; then
  export INT6137_LLM_BASE="https://api.kanai.world:6860/v1"
  export INT6137_LLM_MODEL="deepseek-v4.1-flash"
  export INT6137_LLM_CA="$HOME/Documents/kanai-local-api-ca.crt"
  __keyname="KANDEEPSEEK_API_KEY"
else
  export INT6137_LLM_BASE="https://api.deepseek.com/v1"
  export INT6137_LLM_MODEL="deepseek-chat"
  export INT6137_LLM_CA=""          # 官方证书由系统信任链校验，不用私有 CA
  __keyname="DEEPSEEK_API_KEY"
fi

__key=$(python3 - "$__keyname" <<'PY'
import re, sys, pathlib
name = sys.argv[1]
p = pathlib.Path.home() / ".dsh" / ".credentials.yaml"
if not p.exists():
    print(""); raise SystemExit
m = re.search(rf'^\s*{name}:\s*(\S+)\s*$', p.read_text(), re.M)
print(m.group(1).strip().strip('"').strip("'") if m else "")
PY
)
export KANDEEPSEEK_API_KEY="$__key"
unset __key __keyname

if [ -n "$KANDEEPSEEK_API_KEY" ]; then
  echo "[llm] $__backend | $INT6137_LLM_BASE | model=$INT6137_LLM_MODEL | key=${KANDEEPSEEK_API_KEY:0:6}****"
else
  echo "[llm] $__backend | 未找到密钥，将降级为纯规则抽取"
fi
