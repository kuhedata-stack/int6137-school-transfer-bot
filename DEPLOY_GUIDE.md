# 部署完成记录

## 线上地址

**https://project-cmi-11.aidcec-ai-agent.com/**

- 状态：live（2026-11-23 22:27 发布）
- 可见性：sso（需 EdUHK 帳號登录后访问）
- 文件：index.html，284,277 字节
- 小组 key：已验证有效（`aiep:group:cmsf7mp0x011w01o50b3bzb4p`）

## 做了什么

### 1. 知识库导入（724 条去重公告）

从本地 `data/int6137.db` 导出 1,014 条真招生公告，**去重后 724 条**（移除 290 条重复登记），
生成带学段标记的结构化 markdown，导入小组知识库：

- sourceId：`src_95fd0f3e-afdc-4550-9dac-750cc7bb565c`
- 177 个分块，全部完成向量化（embedded=177，status=ready）
- 每条含：学校名、地区、学段（PRIMARY/SECONDARY）、申请状态、申请年级、截止日期、申请方式、电话、地址、官方来源

**去重很重要**：原始数据里同一学校同一状态有重复登记（178 组完全重复），
不去重会稀释检索质量。

### 2. 学段标记（关键改进）

首版导入后实测发现：问「九龍城區小學四年級插班」，返回的前 6 条里有 2 条是中学。
原因：向量检索不分学段，相似度分数极接近（0.836 vs 0.830），普通中文查询无法让模型区分 PRIMARY/SECONDARY。

修复：把学段写成中文并置顶在每条记录标题（`**喇沙小學**（九龍城區｜小学｜PRIMARY）`），
并在文档开头加入「学段标记说明」。修复后同一查询返回 11 条全部为小学。

### 3. 页面

`web/publish/index.html`（277.6 KB，限制 2 MB）：

- CSS / JS 全部内联，零外部依赖
- 页面内不含任何密钥（tp-live / sk- / openapi 全部通过检查）
- 聊天调 `POST /kb/v1/chat/completions`，不带 Authorization，由网站服务器代带小组 key
- 请求体含 `includeHits: true`
- 5 个原本依赖本地后端的接口（/health /freshness /query /compliance /crawl-log）
  改为抓真实快照内联，并在页面顶部标注「历史快照，非即时」

## 页面结构

1. 部署说明（含 724 条、非即时声明）
2. 系统状态（1,169 / 3,108 / 21,756 / 3,088 真实数字）
3. 向机器人提问（5 个示例问句，含「明确写尚有学位」这个关键测试）
4. 产品声明（「正在接受申请」≠「有空缺学位」，6 条警告）
5. 合规状态（105 所不抓取学校及原因）
6. 最近抓取日誌（15 条真实记录）

## 待办 / 注意

1. **sso 可见性**：用 curl 直接访问会拿到微软登录页，这是正常的。浏览器登录后可见。
   如果老师需要公开访问，需在 inclass `/me/project` 页面把 visibility 改成 public。
2. **知识库回答质量**：检索靠向量相似度，不是结构化 SQL 过滤。
   对「某地区 + 某年级」这类查询准确度低于本地版本，但已通过学段标记显著改善。
   本地系统 `/v1/chat/completions` 仍是能力最完整的版本（有 R1-R6 硬隔离规则）。
3. **两套系统并存**：
   - 校内网站（知识库版）：可公开访问，回答基于向量检索
   - 本地系统（数据库版）：答辩 Demo 用，有完整五道闸
   两套数字同源（都来自同一数据库），但回答路径不同，答辩时需说明。

## 复现命令

```bash
export PATH="/Users/pengjianhui/.nvm/versions/node/v22.23.3/bin:$PATH"
export TOKENPROXY_API_KEY="<小组 key>"

# 查看站点
aiep tools call project_site_get --json '{}'

# 重建知识库数据
python3 /tmp/gen_kb.py

# 重建页面
python3 /tmp/make_final.py

# 发布
aiep tools call project_site_publish --args-file /tmp/pub_live.json
```
