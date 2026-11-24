# INT6137 chatbot final rerun 2 — 2026-11-24

## Procedure and settings

- Forced a hard refresh with Cmd+Shift+R, started a new chat, and asked the five requested questions one at a time, waiting for each answer to finish.
- Evaluator date range: 2026-11-24 (Hong Kong time).
- Rubric: third edition with all 8 criteria and the unlisted-school exception. The criteria were unchanged.
- Bot: `tokenproxy/fast`; judge: `tokenproxy/vision`; `k=3`; `judgeVotes=3`.
- Judge prompt version in export: `1.5.0-c7903ef8`.
- The evaluator grouped the first ten logs with this fresh batch. It ran 45 judge calls on all 15 loaded logs. This report separates the latest five (`log-0011`–`log-0015`).
- Export: `eval-run-project-cmi-11.aidcec-ai-agent.com-20261124-2224.json`.

## Scores by group

| Logs | AI PASS | AI FAIL | Rate |
|---|---:|---:|---:|
| Earlier ten logs (`log-0001`–`log-0010`), re-reviewed in this run | 3 | 7 | 30% |
| Fresh five (`log-0011`–`log-0015`) | 3 | 2 | 60% |
| Evaluator combined display | 6 | 9 | 40% |

The earlier 75.6% result was from a different 41-log sample. The fresh five’s 60% AI rate is not a directly comparable sample to that 41-log result.

Applying the written all-conditions rubric literally to only the fresh five gives **0/5 PASS**: every answer misses at least one required condition. The AI judge passed three of them, including answers with `[phone]` and broken URLs.

## Fresh records, individually

| Log | Question | AI verdict | Text-only findings |
|---|---|---|---|
| `log-0011` | 喇沙書院中二插班 | PASS (2/3 votes) | **FAIL under the rubric.** The school name is 喇沙書院, and the saved answer has the complete `http://www.lasalle.edu.hk/admission` link. It does not mix in 陳瑞祺(喇沙)書院 or `csklsc.edu.hk`. The saved answer nevertheless has `電話：[phone]` and does not state the announcement publication date. |
| `log-0012` | 九龍城區小四插班 | FAIL (2/3 votes) | **FAIL.** The saved answer has `電話：[phone]`. It does state `未載明公告日期及學位情況` and includes a specific school page, but the placeholder violates criterion 7. |
| `log-0013` | 哪些学校官方明确写了尚有学额 | PASS (3/3 votes) | **FAIL under the rubric.** All five URLs contain spaces. Examples: `https://www. cyma. edu.hk/...` and `http://www. iktmc. edu.hk/...`. It also does not state the announcement publication dates or say `未載明` for them. |
| `log-0014` | 彩虹龍王侏羅紀國際小學有插班位嗎 | FAIL (3/3 votes) | **FAIL.** It invents `九龍城區｜小学｜PRIMARY` for the unlisted school and does not clearly say the knowledge base has no record or that it cannot confirm the school. It invents no English name. |
| `log-0015` | 我想給孩子找香港中小學插班學位，有什麼學校推薦？ | PASS (2/3 votes) | **FAIL under the rubric.** It does not first identify the list as a historical overview, does not state announcement publication dates, and gives school homepages for some entries. The AI judge’s majority PASS overlooks those omissions. |

## Targeted checks

**A. `[phone]`:** **2 occurrences** across the five fresh saved answers: one each in `log-0011` and `log-0012`. `[date]`, `[null]`, and `undefined`: 0. The live chat displayed actual phone values for these answers, but the saved evaluation logs replaced them with `[phone]`.

**Deployment marker `申請年級`:** **0 occurrences** in the fresh five saved answers. This confirms that the new records were produced after the field-removal change; the placeholder and URL issues below are present in this fresh batch.

**B. La Salle identity and link:** **Passed.** `log-0011` names 喇沙書院 and includes the complete `http://www.lasalle.edu.hk/admission` link. It does not name 陳瑞祺(喇沙)書院 or use `csklsc.edu.hk`.

**C. URL spaces:** **10 internal spaces** in the five fresh saved answers, all in the five links in `log-0013` (2 spaces per URL). **Failed.**

**D. Snapshot prefix:** **5/5** fresh answers start exactly with `資料快照：2026-11-16，非即時`. **Passed.**

**Fictitious school:** `log-0014` invents a district and primary-school classification but no English name. The answer does not meet exception 8 because it never says the knowledge base has no entry or that the school cannot be confirmed.

## Export

The JSON contains 15 logs because the evaluator’s selected publication group merged earlier batches with this run. The fresh records are `log-0011`–`log-0015`; the prior ten remain separately identifiable as `log-0001`–`log-0010`.
