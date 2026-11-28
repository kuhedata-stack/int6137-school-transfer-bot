# INT6137 香港中小学插班学位查询机器人

合规优先的香港插班信息监测与查询系统。从「数据源是否可信、监测是否合规」出发的工程验证，而非一次性爬虫。

> **核心立场**：本系统宁可回答「无法判定」，也不把「接受申请」放大成「有空位」。

---

## 项目状态

| 项 | 值 |
|---|---|
| 阶段 | Phase 3 最终验收完成 |
| 学校主数据 | 1,169 所（教育局公开数据导入） |
| 已抓取公告 | 3,108 条原始记录 / 1,014 条招生公告 |
| 合规拦截 | 125 所停止自动采集（robots / 反爬 / 授权限制） |
| 回归测试 | 71/71 PASS |
| 黄金测试集 | 12 用例 / 36 试次，pass@1 69.4%、pass@k 83.3% |
| 线上地址 | https://project-cmi-11.aidcec-ai-agent.com/ |
| 开源仓库 | https://github.com/kuhedata-stack/int6137-school-transfer-bot |

> 数据快照 2026-11-16T02:17:41+08:00，非实时。学校状态可能已变更，请以官网为准。

---

## 快速开始

```bash
git clone https://github.com/kuhedata-stack/int6137-school-transfer-bot.git
cd int6137-school-transfer-bot
pip install -r requirements.txt

# 导入教育局学校主数据
python -m app.ingest.edb_import

# 跑回归测试（71 项）
python -m app.tests.suite

# 生成知识库
python data/kb/gen_kb.py
```

线上问答工具：<https://project-cmi-11.aidcec-ai-agent.com/>

评估页（黄金测试集）：
<https://project-cmi-11.aidcec-ai-agent.com/_eval/?lang=zh-CN>

---

## 它解决什么问题

香港 1,169 所中小学各自在官网发插班公告，没有统一入口。家长的真实痛点不是「搜不到」，而是「搜到的不确定」：

- 这是今年还是去年的公告？
- 还在接受申请吗？
- 还有没有剩余学位？

前两个可以靠数据解决，第三个**多数学校根本没写**。本系统对此的回答是：不知道就说不知道。

---

## 技术设计：三道硬约束

### 1. 门禁在抓取之前

```
EdB 数据 → 身份校验 → 合规审查 → robots/条款 → 才开始抓取
```

- 4 所 `ROBOTS_DISALLOW_ALL` → 直接跳过，一次不抓
- 2 所 Cloudflare 挑战页 → 不穿透、不伪装、不硬重试
- 分级限速（Tier A/B/C/D），Tier D 不抓

### 2. 四维字段强制隔离（R1–R6）

`page_type` / `application_status` / `academic_year` / `vacancy_status` 独立判定，互不推导：

- **R1** 非公告页（FAQ/导航/无关）→ 招生状态强制 `UNKNOWN`
- **R2** 历史公告 → 不得给 `ACCEPTING_APPLICATION`
- **R3** `VACANCY_CONFIRMED` 只能来自「尚有/仍有学额」强断言
- **R4** 学年必须来自原文明确写出，不得从截止日期反推
- **R5** 菜单型页面 → 状态强制 `UNKNOWN`
- **R6** 「已截止」与「全年接受」并存 → `NOT_STATED`

全库自检：`rules_violated = 0`，`VACANCY_CONFIRMED = 0`（无人写出强断言，所以 0 是真相而非漏判）。

### 3. LLM 失败必留痕

文字理解交给模型，能否下结论由规则决定。LLM 调用失败时降级为规则抽取，字段打 `[LLM_FAILED:<Type>→rules]` 标记，**绝不冒充模型结果**。

---

## 真实测试数据

| 指标 | 实测值 |
|---|---|
抓取成功率 | 96.1%（788/820） |
字段 VALID 率 | 75.6%，其中 23.4% 是源数据本身未写 |
内容去重 | 693 → 277 组，**原始行 0 删除** |
VACANCY 过度声明 | **0 例** |
`page_type` 准确率 | 91.1%（41/45 人工标注） |
`application_status` 准确率 | 95.6%（43/45） |
回归测试 | 53/53 PASS |

### 已知限制（如实标注，不掩盖）

| 能力 | 状态 | 原因 |
|---|---|---|
历史公告识别 | PARTIAL | 全库样本 0 条，那个「0 误判」分母为 0 |
年级级状态 | PARTIAL | 277 条跨年级公告，无法表达「中一已截止、插班仍收」 |
变更检测 | PARTIAL | 21 条变化中 2 条是页面元素位移误报 |
多轮对话 | NOT IMPLEMENTED | 每次提问独立，无上下文继承 |

---

## 快速开始

```bash
git clone <repo>
cd 6136

# 配置 LLM 凭证（可选，无凭证时降级为纯规则）
export KANDEEPSEEK_API_KEY=<your-key>
export INT6137_LLM_CA=/path/to/ca.crt   # 私有 CA，必须 pinning

# 启动查询服务
python3 -m uvicorn app.api.server:app --port 8137
# 打开 http://127.0.0.1:8137/
```

```bash
python3 -m app.tests.suite              # 53 项回归
python3 -m app.eval.calibration         # 人工标注评测
python3 -m app.extract.classify         # 四维分类
python3 -m app.monitor.change_detect    # 更新检测
```

**注意**：仓库不含原始快照（66MB）与数据库。首次运行需重新抓取：

```bash
python3 -m app.pipeline.batch --target 100 --tag initial
```

---

## 目录结构

```
app/
├── ingest/          EdB 数据导入
├── identity/        学校身份校验（防张冠李戴）
├── compliance/      robots/条款审查门禁
├── monitor/         抓取、去重、更新检测
├── extract/         规则抽取、LLM 抽取、四维分类
├── eval/            指标口径、人工标注评测
├── api/             FastAPI 查询服务
├── pipeline/        批次编排
└── tests/           53 项回归测试

data/
├── p1_calibration_labels.json    45 条人工标注（含纠错记录）
├── p1_calibration_result.json    评测结果
└── ground_truth.json             P0 验证基准
```

---

## 文档

| 文件 | 内容 |
|---|---|
[版本演进史](INT6137_Version_History.md) | V0–V6 完整升级路径 |
[最终系统测试报告](INT6137_Final_System_Test_Report.md) | 13 项缺陷修复、3 PARTIAL 如实标注 |
[可行性验证报告](INT6137_MVP可行性验证报告.md) | Phase 1：数据源可用性与合规性 |
[P1 扩容报告](INT6137_P1_缺陷修复与100所扩容报告.md) | 100 所实测 |
[Demo 脚本](INT6137_Demo_Script.md) | 三个真实演示场景 |
[答辩准备](INT6137_QA_Preparation.md) | 16 道技术问答 |
[个人贡献](INT6137_Individual_Contributions.md) | 模块级产出清单 |

---

## 数据来源与许可

- 学校基础数据：香港教育局公开数据（data.gov.hk），允许商用，需署名
- 各校公告：抓取前逐站审查 robots.txt 与使用条款，不绕过任何访问限制
- Page 1 证据基线：`phase1_evidence_baseline.sha256`（97 文件，0 FAILED）

---

## 一个开发中的教训

调试分类器时我连续三轮调阈值，`page_type` 准确率在 61%→53%→64% 之间乱跳，一度以为模型不行。最后回读真实网页原文才发现真因：`strip_chrome` 把无标点的 PDF 标题行整行丢掉了，而招生关键词只列了「入學申請」这类复合词——港校实际最常写的是「自行分配學位報名須知」，一个都匹配不上。

**指标好看没有意义。能解释指标怎么来的，才有意义。**
