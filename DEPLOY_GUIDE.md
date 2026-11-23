# 部署到校内项目网站 · 操作记录

> 依据老师文档《用 Cursor + aiep 把 chatbot 部署到校内项目网站》（2026-11-20）

## 已完成（本机）

| 项目 | 状态 |
|---|---|
| Node.js ≥ 22.12 | 已有 v22.23.3（`/Users/pengjianhui/.nvm/versions/node/v22.23.3/bin/node`） |
| aiep CLI | **已安装** v2026.10.31 |
| 可发布 index.html | **已生成** `web/publish/index.html`，285 KB |
| `/v1/chat/completions` 兼容路由 | **已实现**于 `app/api/server.py` |
| 小组 key | **待填**（tp-live- 开头，只有组员手上有） |

## 发布步骤（拿到 key 后）

```bash
# 1. 用 Node 22（aiep 需要）
export PATH="/Users/pengjianhui/.nvm/versions/node/v22.23.3/bin:$PATH"

# 2. 设置小组 key（替换成真实的 tp-live-...）
export TOKENPROXY_API_KEY="tp-live-在此填入小组key"

# 3. 确认身份
aiep hub whoami

# 4. 查看现有站点
aiep mcp config --client cursor    # 可选，Cursor 里用

# 5. 发布（先草稿）
#    通过 Cursor Agent 调 project_site_publish 并设 publish:false
#    草稿通过后再正式发布
```

## 页面改造说明

老师要求「单一 index.html，CSS/JS 内联，不含 key，调相对路径 `/v1/chat/completions`」。已按此改造：

**改造前**（`web/demo.html`）调用 6 个本地后端接口：
`/health`、`/freshness`、`/chat`、`/query`、`/compliance`、`/crawl-log`

**改造后**（`web/publish/index.html`）：
- 聊天 → `/v1/chat/completions`（相对路径，不带 Authorization）
- 结构化查询 → 改为组自然语言问题走同一接口（零后端依赖，功能等价）
- 统计数字 / 合规清单 / 抓取日志 → 抓取真实快照后硬编码进页面，并在顶部横幅标注「历史快照，非即时」

页面内不含任何密钥，7 项合规自检全部通过。

## 关键：`/v1/chat/completions` 路由

校内网站的静态页会调这个 OpenAI 格式接口。原项目只有 `POST /chat`（收 `{question}`），**格式不兼容，会 404**。

已在 `app/api/server.py` 末尾补上兼容层：
- 接收 `{messages:[{role,content}], stream, session_id}`
- 取最后一条 user 消息，转给现有 `answer()`
- 返回标准 `choices[0].message.content` 结构
- 额外附带 `int6137` 字段（session_id / intent / result_count / cited）便于调试

**注意**：这个路由是给本地验证和自建部署用的。正式部署到校内网站后，页面调的是**网站自己**的 `/v1/chat/completions`，由网站服务器代带小组 key 并转发到我们的后端。届时需要确认网站侧如何把请求转给我们。

## 待确认事项

1. 小组 key（`tp-live-` 开头）——发布必需
2. 班别编号——网址形式是 `https://project-<班别>-NN.aidcec-ai-agent.com/`
3. 校内网站的 `/v1/chat/completions` 如何路由到本项目的回答逻辑
