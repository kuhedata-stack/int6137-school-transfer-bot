# INT6137 Phase 2 — 端到端 MVP 实施与验收报告

**日期**：2026-11-14（Asia/Hong_Kong）
**范围**：可运行、可测试、可现场 Demo 的 MVP
**判定**：**9 项验收中 8 项 PASS，1 项 PARTIAL（附具体差距）**；未验证能力已单独标注。

---

## 0. 结论先行

| 项 | 结论 | 证据强度 |
|---|---|---|
系统可运行 | ✅ 运行中，真实抓取 12 所合规学校、91 条公告 | 真实 HTTP、日志落盘 |
身份校验与隔离 | ✅ 三类错误域名全部隔离，禁自动归属 | 真实 DNS/HTTP 探测 |
合规门禁 | ✅ robots/Cloudflare 站点抓取次数=0 | SQL 层证明 |
不编造机制 | ✅ 三态分离，非 VALID 字段 **0 例**返回猜测值 | 程序化扫描 756 字段 |
测试 | ✅ 35/35 PASS，覆盖 8 类 | 逐案落盘 |
LLM 抽取 | ⚠️ **未验证**（本机无凭证，已降级规则抽取） | 能力边界如实标注 |

---

## 1. 交付物清单

| 模块 | 文件 | 状态 |
|---|---|---|
配置与常量 | [app/config.py](app/config.py) | 完成 |
数据库 schema（15 表） | [app/db.py](app/db.py) | 完成 |
M1 EDB 导入 | [app/ingest/edb_import.py](app/ingest/edb_import.py) | 完成 |
M2 身份校验/隔离 | [app/identity/verify.py](app/identity/verify.py) | 完成 |
M3 合规门禁 | [app/compliance/gate.py](app/compliance/gate.py) · [bootstrap.py](app/compliance/bootstrap.py) | 完成 |
M4 监测服务 | [app/monitor/crawler.py](app/monitor/crawler.py) | 完成 |
M5 抽取+校验 | [app/extract/rules.py](app/extract/rules.py) · [validator.py](app/extract/validator.py) · [llm.py](app/extract/llm.py) · [pipeline.py](app/extract/pipeline.py) | 完成（LLM 分支未验证） |
M6 查询 API | [app/api/server.py](app/api/server.py) | 完成 |
M7 Chatbot | [app/api/chatbot.py](app/api/chatbot.py) | 完成 |
简繁转换 | [app/util/zh.py](app/util/zh.py) | 完成 |
M8 测试 | [app/tests/suite.py](app/tests/suite.py) · [data/test_results.json](data/test_results.json) | 完成 |
现场 Demo | [web/demo.html](web/demo.html) | 完成 |

---

## 2. 逐项验收（对照 Phase 2 十项要求）

### 要求 1｜导入 EDB 开放数据，建立标准化学校主数据表 — **PASS**

实际执行结果：
- 源数据 3,496 行 → 过滤非中小学 2,165 行、特殊学校 162 行 → **入库 1,169 所**（小学 618、中学 551，覆盖 18 区）
- 26 所无官网（`N.A.`），41 条办学团体总站标记 `SHARED_DOMAIN`，**1,102 所进入抓取候选池**
- 数据质量标记真实生效：`NA` 26、`SHARED_DOMAIN` 41；`BAD_URL`/`ZERO_STRING` 均已拦截

**过程中修正的两个真实缺陷**：
1. 初版把「同校中小学双记录」误判为共用域名，导致 SPCC/CKY 被错误排除（203 → 41 条，现按「不同校名数 ≥2」判定团体总站）。
2. EDB 中 `smcc.edu.hk` 属「聖公會聖瑪利亞堂莫慶堯中學」，与 Phase 1 手工输入的同名不同校问题同源——说明手工整理的学校清单不可信，必须以 EDB 为准。

### 要求 2｜学校身份校验，发现不匹配时隔离，禁止自动归属 — **PASS**

实现四层判定：DNS 解析 → 页面 title/og:site_name 抓取 → 校名相似度 → **决定性词元互斥否决**。

实测隔离证据（真实网络请求）：

| 案例 | 结果 | 机制 |
|---|---|---|
| `smcc.edu.hk`（属别校） | **quarantine 0.25** | 词元冲突 `{canossian}` vs `{hing,mok,yiu}` |
| `lasalleprimary.edu.hk` | **quarantine** | NXDOMAIN |
| `dbsps.edu.hk` | **quarantine** | NXDOMAIN |
| `la-salle.edu.hk`（正确站） | active 1.00 | 标题精确匹配 |
| `cfss.edu.hk`（仅缩写） | active 0.70 | 缩写 `CFSS`（EDB 存 "THE CHINESE FOUNDATION..."，已剥离冠词） |

**关键设计发现**：单纯字符串相似度**不足以**区分「姊妹校」与「错配」。`La Salle College` vs `La Salle Primary School` 相似度 0.59，而真实错配的 `smcc` 为 0.49——分数高低关系是反的。因此加入「决定性词元互斥」硬否决，将错配压到 0.25，同时保留同集团合法站点。

**修复的 3 个实现缺陷**（均为真实测试暴露）：裸域无 A 记录需回退 www；meta-refresh 跳转页需跟随；缩写需剥离冠词。

### 要求 3｜仅从已完成合规审查的学校选 10–20 所；禁止访问/需授权/反爬页面不抓取 — **PASS**

- **15 条合规策略入库**：A 级 8、B 级 2、C 级 2、D 级 3
- **12 所允许抓取并已实际抓取**，3 所被禁且**抓取次数为 0**（SQL 验证，见 T26/T27/T35）
- 门禁为强制而非建议：`get_targets()` 在 SQL 层 `crawl_allowed=1` 过滤，抓取器无法绕过

被禁明细（含原因）：

| 学校 | 级别 | 阻碍（原文依据） |
|---|---|---|
| 瑪利曼小學 | D | `robots.txt`: `User-agent: * / Disallow: /`（仅放行 Googlebot） |
| 保良局蔡繼有學校 | D | Cloudflare Managed Challenge，全路径 403 `cf-mitigated` |
| 保良局蔡繼有學校（中学部） | D | 同上 |

robots 解析经真实样本验证：`Disallow: /` 正确判禁、空行正确终止 UA 组、`Allow` 最长匹配优先（RFC 9309）。

### 要求 4｜公告定期检测服务，记录时间/变化/来源/失败原因 — **PASS**

真实运行数据：**93 次抓取记录**，p50 698ms、mean 807ms、max 4444ms，共抓取 9.8MB 页面。

- `crawl_log` 记录：run_id、school_id、url、started/finished、http_status、elapsed_ms、bytes、outcome、**failure_reason**、user_agent
- `raw_snapshots`：原文按 sha256 落盘（6.7MB / 93 份），可审计回放
- 失败必带原因码（TLS_ERROR / TIMEOUT / CONN_ERROR / RATE_LIMIT / ROBOTS_DISALLOW_ALL / META_REFRESH_TARGET_FAILED）

**修复的两个真实缺陷**：① 频率限制误按「页面数」计数导致 12 校中 5 校被误判 RATE_LIMIT（改为按 run 轮次计数）；② 空壳 meta-refresh 页只抓到 97 字节（la-salle），加跟随逻辑后抓到 48KB 正文。

### 要求 5｜LLM 提取插班学年/年级/申请方式/截止日期/联系电话/状态/官方来源 — **PARTIAL（LLM 分支未验证）**

**必须如实说明**：本机 shell 环境**无 LLM 凭证**（`KANDEEPSEEK_API_KEY` 未注入），网关返回 401。因此：

- LLM 抽取器代码已完成（含幻觉检测：`source_span` 不在原文即判 `EXTRACT_FAILED`）
- 实际运行使用 **`local_rules` 抽取器**，7 个字段全部产出，`ann_fields.extractor` 如实标注来源
- 系统的降级行为本身已验证（T28：`llm_available=False` → `effective=local_rules`，不假装调用）

规则抽取器在 **91 条真实公告 / 756 个字段**上的实际分布：

| 状态 | 数量 | 含义 |
|---|---|---|
| VALID | 423 | 有原文依据并通过规则校验 |
| SOURCE_MISSING | 263 | 官方页面确实没写 |
| CONFLICT | 53 | 多值互斥，拒绝臆选 |
| EXTRACT_FAILED | 17 | 页面有但抽取/回验失败 |
| UNEXTRACTED | 0 | 抽取器可用，无降级残留 |

**LLM 分支待验证的具体内容**：抽取质量对比、成本、幻觉率——需在有凭证环境重跑同一数据集。

### 要求 6｜规则验证电话/日期/年级/学年；区分源缺失/抽取失败/信息冲突；不编造 — **PASS**

三重机制均经实测：
1. **规则校验**：电话（8 位 + 首位 2–9 + 排除学年伪装）、日期（5 种格式 + 学年区间校验）、年级（P/S 层级 + 区间合法性 + 跨学段拒绝）、学年（连续年 + 范围）
2. **三态分离**：`SOURCE_MISSING` / `EXTRACT_FAILED` / `CONFLICT` 语义严格区分。抓取失败时全部字段标 `EXTRACT_FAILED`（T25），而非误报「源缺失」
3. **不编造的程序化证明**（T17）：扫描全部已存字段，**非 VALID 字段中带 value 的实例数 = 0**

代表性证据：多日期无截止语境时（T16）输出 `CONFLICT, value=None`，并在答复中写明「官方页面出现多个日期，需人工核对」，不回退到任选一个。

### 要求 7｜结构化数据库 + AI Chatbot，支持按地区/学校/学段/年级查询 — **PASS**

- API 实时运行于 `127.0.0.1:8137`，端点：`/health` `/schools` `/schools/{id}` `/announcements` `/query` `/chat` `/crawl-log` `/run-logs` `/compliance`
- 年级查询支持**区间包含**（问 P3 可命中 P2-P6 的学校）
- **发现并修复简体输入缺陷**：用户「拔萃男书院」查不到「拔萃男書院」。已加简繁双向转换（这是主要用户群的真实使用场景，非边缘情况）
- 同一学校多公告按信息完整度去重，避免刷屏

### 要求 8｜区分可申请/确认有空缺/暂无官方确认/已截止，不得把接受申请等同存在学位 — **PASS**

状态机五态：`ACCEPTING_APPLICATION` / `VACANCY_CONFIRMED` / `NO_OFFICIAL_CONFIRMATION` / `CLOSED` / `UNKNOWN`。

措辞强制分离（代码级）：
- `ACCEPTING_APPLICATION` → 「正在接受申请，但**官方并未表示一定有学位空缺**（接受申请 ≠ 有空缺）」
- `VACANCY_CONFIRMED` **仅当**原文出现「尚餘學額/仍有學位/空缺」类词条才置位

T33 自动化断言：答复中出现「接受申请」时必须同时出现「未确认是否有空缺」，实测通过。

### 要求 9｜≥30 测试案例，覆盖 8 类 — **PASS（35 案例，35 PASS）**

| 类别 | 数量 | 结果 |
|---|---|---|
正常查询 | 6 | 6 PASS |
模糊提问 | 4 | 4 PASS |
错误域名 | 4 | 4 PASS |
缺失日期 | 5 | 5 PASS |
附件提取 | 3 | 3 PASS |
公告过期 | 3 | 3 PASS |
网页不可用 | 5 | 5 PASS |
模型错误 | 5 | 5 PASS |

**测试自身的诚实性说明**：首轮运行 32/35，3 个失败经逐个排查——其中 1 个是产品真实缺陷（简繁查询），2 个是我写的断言过窄（T13 把「現正接受申請」错当无日期；T24 错误码白名单漏了 TLS_ERROR）。**均已修正并复测，未通过放宽标准来消除失败。**

### 要求 10｜保留真实运行日志、测试结果、性能统计、失败案例 — **PASS**

- 运行日志：[data/logs/api.log](data/logs/api.log)、`run_logs` 表 8 条运行记录（含 identity+compliance、monitor×5、extract×2）
- 测试证据：[data/test_results.json](data/test_results.json) + `data/test_evidence/` 逐案 JSON
- 性能：抓取 p50 698ms / mean 807ms；DB 0.91MB；快照 6.7MB
- 失败案例保留在 `crawl_log.failure_reason` 与测试 `notes` 中

---

## 3. Phase 1 证据保护 — **PASS**

- 建立 97 个文件的 sha256 基线：[phase1_evidence_baseline.sha256](phase1_evidence_baseline.sha256)
- 校验结果：**0 处 FAILED**，`evidence/` 目录未被覆盖
- Phase 2 所有新产物写入 `data/`、`app/`、`web/`，与审计基线物理隔离

---

## 4. 未验证 / 已知局限（不标 PASS）

| 项 | 状态 | 原因与差距 |
|---|---|---|
LLM 抽取分支 | **未验证** | 本机无 API 凭证（网关 401）。代码就绪，需有凭证环境重跑对比 |
LLM 幻觉率量化 | **未验证** | 同上；仅单测了「span 不在原文即拒绝」的逻辑分支 |
全域监测（1,102 所） | **未验证** | 本次仅 12 所。按实测 807ms/页估算全量约 15 分钟/轮，但未实跑 |
旺季负载 | **未验证** | 测试期为 11 月；5–7 月与 11–1 月插班公告集中期变更率更高 |
公告过期自动流转 | **部分实现** | 能识别「已截止」文本与历史日期，但未建定时任务自动翻转 lifecycle |
表格/图片型公告 | **未覆盖** | 本次样本无表格类公告；PDF 全有文字层，零扫描件，故 OCR 路径未启用 |
中文分词式模糊匹配 | **弱** | 学校名识别靠子串匹配，同集团同名（如拔萃男书院中学部/小学部）可能歧义 |

---

## 5. 如何复现（现场 Demo 步骤）

```bash
cd /Users/pengjianhui/Desktop/6136
python3 -m app.db                                  # 建库（15 表）
python3 -m app.ingest.edb_import                   # M1 导入 1169 所
python3 -m app.compliance.bootstrap                # M2+M3 身份校验与合规门禁
python3 -m app.monitor.crawler --force             # M4 抓取（仅合规白名单）
python3 -m app.extract.pipeline                    # M5 抽取与校验
python3 -m uvicorn app.api.server:app --port 8137  # API + Demo 页面
python3 -m app.tests.suite                         # M8 35 案例
```

Demo 页面：`http://127.0.0.1:8137/`

---

## 6. 是否建议进入正式开发

**建议进入，但需先补齐两项**：

1. **接入 LLM 凭证并复跑同一数据集**——当前「LLM 是架构性必需」仍是 Phase 1 的推断，尚未在本系统实测。这是唯一未闭环的核心假设。
2. **扩样到 100–200 所学校实跑**——12 所不足以估计「二跳率 / PDF-only 率 / Cloudflare 率」的真实分布。

已证实的部分可直接支撑开发：数据源、身份隔离、合规门禁、不编造机制、查询与问答链路均为真实运行状态，非演示桩。
