# 兼容别名：实际的切换逻辑在 load_llm_env.sh
# 用法：source data/llm_backends.sh [official|local]
source "$(dirname "${BASH_SOURCE[0]}")/load_llm_env.sh" "${1:-official}"
