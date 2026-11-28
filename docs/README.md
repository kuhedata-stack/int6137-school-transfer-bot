# 文档索引

本目录存放项目的过程文档、验收报告与答辩材料。
代码在 `app/`，数据管道与知识库在 `data/`，线上页面在 `web/`。

---

## 权威交付物

| 文件 | 说明 |
|---|---|
| [答辩PPT_26页](ppt/INT6137_答辩PPT_26页.pptx) | 最终汇报用 PPT，26 页 |
| [答辩材料_完整版](INT6137_答辩材料_完整版.docx) | 完整书面材料 |
| [质量改进一页纸](INT6137_质量改进一页纸.html) | 质量改进实录单页，另附 [PDF](INT6137_质量改进一页纸.pdf) |

---

## 演讲稿（按岗位拆分）

| 文件 | 岗位 | 主讲页 |
|---|---|---|
| [Speech_INDEX](speech/INT6137_Speech_INDEX.md) | 全组索引与上台顺序 | — |
| [Speech_CEO_CTO](speech/INT6137_Speech_CEO_CTO.md) | CEO 潘梓豪、CTO 彭建辉 | P1-P6、P9、P13、P16、P17、P20、P21 |
| [Speech_CDO_COO](speech/INT6137_Speech_CDO_COO.md) | CDO 陈慧齐、COO A/B | P7、P8、P11、P19 |
| [Speech_CMO_CQO](speech/INT6137_Speech_CMO_CQO.md) | CMO 关卓茜、CQO 黄傲阳 | P10、P12、P14、P15、P18 |

---

## 验收与测试报告

| 文件 | 阶段 |
|---|---|
| [MVP可行性验证报告](reports/INT6137_MVP可行性验证报告.md) | Phase 1 数据源可证伪性 |
| [P0_LLM验证报告](reports/INT6137_P0_LLM验证报告.md) | LLM 抽取可行性 |
| [P1_规模化验证报告](reports/INT6137_P1_规模化验证报告.md) | 规模化抽取验证 |
| [P1_缺陷修复与100所扩容报告](reports/INT6137_P1_缺陷修复与100所扩容报告.md) | 缺陷修复与扩容 |
| [Phase2_MVP验收报告](reports/INT6137_Phase2_MVP验收报告.md) | MVP 验收 |
| [Final_System_Test_Report](reports/INT6137_Final_System_Test_Report.md) | 最终系统测试 |
| [Version_History](reports/INT6137_Version_History.md) | 版本演进记录（七轮迭代） |

---

## 其他

| 文件 | 说明 |
|---|---|
| [QA_Preparation](INT6137_QA_Preparation.md) | 答辩预设问答 |
| [Individual_Contributions](INT6137_Individual_Contributions.md) | 七人分工与可核验贡献 |
| [Demo_Script](INT6137_Demo_Script.md) | 现场演示脚本 |
| [DEPLOY_GUIDE](DEPLOY_GUIDE.md) | 部署说明 |
| [build_pptx.py](build_pptx.py) | PPT 生成脚本 |

---

## 评估与数据记录

在 `data/kb/`：

- `eval_golden_2026-11-25.json` — 黄金测试集运行结果（12 用例 / 36 试次）
- `golden_tests_eval_C.csv` — 黄金测试集用例定义（可直接导入评估页）
- `final_eval_after_fix_2026-11-24.json` — 修复后评估记录
- `kb_schools_final.md` — 知识库全文
- `demo_录制操作单.md` — Demo 录制流程

---

## 数据快照

所有数据截至 **2026-11-16T02:17:41+08:00**，非实时。
学校状态可能已变更，请以官网为准。
