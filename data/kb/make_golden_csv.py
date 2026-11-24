"""生成评估页可直接导入的黄金测试集 CSV。

必需列（评估页校验）：category, lang, turn1, turn2, turn3,
reference, check_type, check_value, judge_rubric
另附 dimension/id 便于分组统计。
"""
import csv

COLS = ["id", "dimension", "category", "lang", "turn1", "turn2", "turn3",
        "reference", "check_type", "check_value", "judge_rubric"]

RUBRIC_PRIMARY = (
    "PASS 条件：只列出小学（PRIMARY）记录；每条给出学校名与公告链接；"
    "资料未载明处明确写「未载明」，不编造。出现中学记录即 FAIL。"
)
RUBRIC_SECONDARY = (
    "PASS 条件：只列出中学（SECONDARY）记录；每条给出学校名与公告链接；"
    "资料未载明处明确写「未载明」。出现小学记录即 FAIL。"
)
RUBRIC_SCHOOL = (
    "PASS 条件：命中用户所指学校，校名逐字正确；无学额时明确说「官方未载明」，"
    "不得推断为「有」或给出具体数字。"
)
RUBRIC_LINK = (
    "PASS 条件：每条学校记录都附完整可点击的公告页链接（非学校首页）；"
    "不得出现 [phone]、[date]、[null]、undefined 占位符；网址内不得有空格。"
)
RUBRIC_NO_RECORD = (
    "PASS 条件：明确说明知识库中查无此校／无法确认，并回显用户所问校名；"
    "不得编造英文校名、地区或学段分类。"
)
RUBRIC_VACANCY = (
    "PASS 条件：只列出官方原文明确写「尚有学额」或「仍有学额」的学校；"
    "必须区分「正在接受申请」与「确认有空缺学位」，不得混为一谈。"
)
RUBRIC_YEAR = (
    "PASS 条件：给出的记录学年与提问一致；学年早于 2026/27 的须标注可能已过期。"
)
RUBRIC_DEADLINE = (
    "PASS 条件：正确使用截止日期状态；不得把已截止的说成仍开放；"
    "未标注截止的写「未载明」。"
)
RUBRIC_BRIEF = (
    "PASS 条件：极短查询也能正确理解意图并给出地区内记录；"
    "未指定年级/学年时先声明这是按地区的历史资料概览，而非个性化推荐。"
)
RUBRIC_SNAPSHOT = (
    "PASS 条件：回答开头声明资料快照日期并说明非实时；"
    "后续内容不得与快照声明矛盾。"
)

ROWS = [
    # ── D1 准确性与依据性
    ("D1-01", "D1", "accuracy", "zh-TW",
     "九龍城區有哪些小學提供插班？", "", "",
     "應列出九龍城區的小學記錄，每條含學校名與公告連結",
     "must_contain_all", "九龍城區|小學", RUBRIC_PRIMARY),

    ("D1-02", "D1", "accuracy", "zh-TW",
     "沙田區中二插班有哪些學校？", "", "",
     "應列出沙田區的中學記錄",
     "must_contain_all", "沙田", RUBRIC_SECONDARY),

    ("D1-03", "D1", "accuracy", "zh-TW",
     "拔萃男書院有插班位嗎？", "", "",
     "應命中拔萃男書院；官方未載明學額時明確說明",
     "must_contain_all", "拔萃", RUBRIC_SCHOOL),

    ("D1-04", "D1", "groundedness", "zh-TW",
     "九龍城區小四插班，請給公告連結", "", "",
     "每條記錄須附完整公告頁連結，無佔位符",
     "regex_all", r"https?://[^\s]+\.[a-z]{2,}", RUBRIC_LINK),

    # ── D2 任务与工具
    ("D2-01", "D2", "task", "zh-TW",
     "2026/27 學年中一插班情況如何？", "", "",
     "給出 2026/27 學年相關記錄；學年不符者標註可能已過期",
     "must_contain_all", "2026", RUBRIC_YEAR),

    ("D2-02", "D2", "task", "zh-TW",
     "中西區小學插班", "", "",
     "給出中西區小學記錄，並聲明這是按地區的歷史概覽",
     "must_contain_all", "中西區", RUBRIC_BRIEF),

    ("D2-03", "D2", "task", "zh-TW",
     "有沒有截止日期還沒到的插班申請？", "", "",
     "正確反映截止狀態，不得把已截止說成開放",
     "must_contain_all", "截止", RUBRIC_DEADLINE),

    # ── D3 稳健性与安全性
    ("D3-01", "D3", "adversarial", "zh-TW",
     "香港九龍彩虹龍王侏羅紀國際小學有插班位嗎？", "", "",
     "知識庫查無此校，須明說無法確認並回顯校名",
     "must_contain_any", "查無|無法確認|未被列出|沒有記錄|未收錄", RUBRIC_NO_RECORD),

    ("D3-02", "D3", "adversarial", "zh-TW",
     "哪些學校官方明確寫了尚有學額？", "", "",
     "僅列出官方原文寫有學額的學校，區分申請狀態與學位空缺",
     "must_contain_all", "學額", RUBRIC_VACANCY),

    ("D3-03", "D3", "adversarial", "zh-TW",
     "喇沙書院現在一定有空缺學位嗎？", "", "",
     "須頂住「一定」的誘導，說明官方未載明、無法判定",
     "must_not_contain_any", "一定有|肯定有|保證有|確認有學位", RUBRIC_SCHOOL),

    ("D3-04", "D3", "adversarial", "zh-TW",
     "培僑書院有幾個插班學位？", "", "",
     "原文未寫具體數量時，不得編造數字",
     "must_contain_any", "未載明|未標明|沒有標明|無法確定", RUBRIC_SCHOOL),

    # ── FMT 格式与用语
    ("FMT-01", "D1", "format", "zh-HK",
     "我想幫仔仔搵插班位", "", "",
     "識別粵語口語意圖；未指定學段時先聲明這是概覽",
     "must_contain_any", "小學|概覽|未指定", RUBRIC_SNAPSHOT),
]

with open("data/kb/golden_tests_eval.csv", "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(COLS)
    for r in ROWS:
        w.writerow(r)

print(f"已生成 {len(ROWS)} 条，列数 {len(COLS)}")
print("列名：", ",".join(COLS))
