# -*- coding: utf-8 -*-
"""从 int6137.db 生成知识库 markdown。
修复评估报告指出的四个问题：
1. 用 source_url（公告页）而非 website_norm（首页）
2. 输出公告日期与公告标题，可核对
3. 每校择优选一条主记录，避免同一学校状态矛盾
4. 明确标注快照日期，避免被误读为实时
"""
import sqlite3, re, json, datetime

DB='/Users/pengjianhui/Desktop/6136/data/int6137.db'
LV={'PRIMARY':'小学','SECONDARY':'中学','SPECIAL':'特殊学校','KINDERGARTEN':'幼稚园'}
ST={'ACCEPTING_APPLICATION':'正在接受申请','CLOSED':'已截止','NOT_YET_OPEN':'尚未开放','NOT_STATED':'官方未载明申请状态','UNKNOWN':'官方未载明申请状态'}
DS={'EXPIRED':'截止日已过','OPEN_UNTIL':'截止日未到','NO_DATE':'截止日期未载明','NOT_APPLICABLE':'无截止日期要求'}

db=sqlite3.connect(DB); db.row_factory=sqlite3.Row

snap=db.execute("select max(finished_at) from crawl_log").fetchone()[0] or '未载明'

q="""select a.ann_id,a.school_id,a.title,a.source_url,a.publish_date_raw,
  sm.name_cn,sm.name_en,sm.level,sm.district_cn,sm.phone,sm.address_cn,
  ac.application_status,ac.academic_year,ac.vacancy_status,ac.deadline_state
  from announcements a join ann_classification ac on ac.ann_id=a.ann_id
  left join school_master sm on sm.school_id=a.school_id
  where a.source_url is not null and a.source_url like 'http%'"""
rows=[dict(r) for r in db.execute(q)]

# 年级
gf={}
for r in db.execute("""select a.ann_id, af.raw_value from ann_fields af
    join announcements a on a.ann_id=af.ann_id
    where af.field='application_grade' and af.raw_value is not null"""):
    gf.setdefault(r['ann_id'],r['raw_value'])

def clean(s,n=100):
    if not s: return ''
    return re.sub(r'\s+',' ',str(s)).strip()[:n]

def norm_year(y):
    if not y: return None
    m=re.match(r'^(20\d{2})-(20\d{2})$',y)
    return (int(m.group(1)),m.group(0)) if m else None

# 每校择优：优先 VACANCY_CONFIRMED > ACCEPTING > NOT_YET > CLOSED；同年优先有公告页的
def phone_like(u):
    # 平台会把网址中形如 2027-2028 或 8 位连号的数字判成电话号码并脱敏成 [phone]
    return 1 if re.search(r'(?<!\d)(\d{8}|\d{4}-\d{4})(?!\d)',u or '') else 0

def rank(r):
    v=0 if r['vacancy_status']=='VACANCY_CONFIRMED' else 1
    s={'ACCEPTING_APPLICATION':0,'NOT_YET_OPEN':1,'CLOSED':2}.get(r['application_status'],3)
    u=r['source_url'] or ''
    deep=0 if not re.match(r'https?://[^/]+/?$',u) else 1   # 深链优先，0 最好
    pl=phone_like(u)                                        # 避开会被脱敏的网址
    yr=norm_year(r['academic_year'])
    y=-(yr[0] if yr else 0)
    return (deep,v,pl,s,y)

best={}
for r in rows:
    sid=r['school_id']
    if sid not in best or rank(r)<rank(best[sid]):
        best[sid]=r
recs=list(best.values())

secs=[]
secs.append('# 香港中小学插班学位信息库')
secs.append('')
secs.append(f'数据快照：{str(snap)[:19]}（香港时间）。**这不是实时状态**，学校可能已变动。')
secs.append('数据来源：香港教育局公开学校名单 + 各校官方网站招生公告。官方未载明的一律标注，不作推断。')
secs.append('')
secs.append('## 三条铁律')
secs.append('')
secs.append('1. 「正在接受申请」≠「确认有空缺学位」。两者必须分开表述，不得合并。')
secs.append('2. 只有官方原文出现「尚有学额」或「仍有学额」时才可说「有空缺」。「有学额」也≠「现在开放申请」。')
secs.append('3. 官方未载明的一律回答「未载明」或「无法判定」，不得猜测、不得用常识补全。')
secs.append('')
secs.append('## 字段说明与回答要求')
secs.append('')
secs.append('每条记录含：学校名（地区｜学段）、学位情况、申请状态、学年、申请年级、截止日期、公告标题、公告链接。')
secs.append('')
secs.append('**回答时必须遵守：**')
secs.append('- 校名逐字照抄记录中的中文校名，不得翻译、不得中英混写、不得自创英文名。')
secs.append('- 引用链接必须**逐字复制**记录里的「公告链接」字段，禁止改写、禁止换成你认为的官网、禁止凭记忆补全。')
secs.append('  记录给的链接就是唯一权威来源，即使你觉得有更合适的网址，也必须用记录里的。')
secs.append('- 「公告标题」为空或「未载明」时，明确说该状态缺少公告出处，让读者知道依据强度。')
secs.append('- 回答开头**必须**写出一句话：「資料快照：2026-11-16，非即時，學校狀態可能已變更」。这是强制项，不得省略。')
secs.append('  若用户问的是「现在有没有」，更要先讲快照日期，再说数据内容。')
secs.append('- 学年必须照抄，不得改写。若学年与当前（2026/27）不符，须提示可能已过期。')
secs.append('')
secs.append('学段：小学=PRIMARY，中学=SECONDARY。回答小学问题只引用 PRIMARY，中学问题只引用 SECONDARY；')
secs.append('用户未指定学段时，小学与中学分开列出，不要混在一张推荐里。')
secs.append('')
secs.append('**用户未说明年级/地区/学年时（模糊提问）的处理：**')
secs.append('先在开头用一句话说明「下面是按地区列举的历史记录概览，不是个性化推荐；想更准确请告诉我孩子的年级、地区或学年」，')
secs.append('再给概览。不要默认当成个性化推荐，也不要把某个学年的记录说成「当前建议」。')
secs.append('概览中如有学年明显早于 2026/27 的记录，须标注「该记录学年为 XXXX，可能已过期」。')
secs.append('')

vac=[r for r in recs if r['vacancy_status']=='VACANCY_CONFIRMED']
if vac:
    secs.append('## 官方明确写出有学额的学校（全库仅此几所）')
    secs.append('')
    secs.append('**总名单（全库唯一 %d 所）**：%s'%(len(vac),'、'.join(r['name_cn'] for r in vac)))
    secs.append('')
    secs.append('这 %d 所是数据库中 VACANCY_CONFIRMED 的全部。除此之外任何学校都不能说「有空缺学位」，'%len(vac))
    secs.append('只能说「正在接受申请」或「未载明」。注意有学额 ≠ 现在开放申请，须分别表述。')
    secs.append('')
    secs.append('**回答此问题时，必须一次列出上述 %d 所，不得只列其中一两所。**'%len(vac))
    secs.append('')
    for r in vac:
        secs.append(f"- {r['name_cn']}（{r['district_cn'] or '未分區'}｜{LV.get(r['level'],'中小学')}）｜申请状态：{ST.get(r['application_status'],'未载明')}｜学年：{r['academic_year'] or '未载明'}")
    secs.append('')
    for r in vac:
        nm=r['name_cn'] or f"学校{r['school_id']}"
        secs.append(f"**{nm}**（{r['district_cn'] or '未分區'}｜{LV.get(r['level'],'中小学')}｜{r['level'] or ''}）")
        secs.append('- 学位情况：官方原文明确写出「尚有学额」或「仍有学额」（条件句亦照录，不等于现在有位）')
        secs.append(f"- 申请状态：{ST.get(r['application_status'],r['application_status'] or '未载明')}")
        secs.append(f"- 学年：{r['academic_year'] or '未载明'}")
        g=clean(gf.get(r['ann_id']))
        if g: secs.append(f"- 申请年级：{g}")
        secs.append(f"- 截止日期：{DS.get(r['deadline_state'],r['deadline_state'] or '未载明')}")
        if r['phone'] and str(r['phone']).strip(): secs.append(f"- 电话：{r['phone']}")
        if r['address_cn']: secs.append(f"- 地址：{clean(r['address_cn'])}")
        secs.append(f"- 公告标题：{clean(r['title'],80) or '未载明'}")
        secs.append(f"- 公告链接：{r['source_url'] or '未载明'}")
        secs.append(f"- 公告日期：{clean(r['publish_date_raw'],35) or '未载明（官网未标注发布日期）'}")
        secs.append(f"- 数据快照：{str(snap)[:10]}（非实时，学校状态可能已变）")
        secs.append('')
    secs.append('')

groups={}
for r in recs:
    groups.setdefault(r['district_cn'] or '未分區',[]).append(r)

for d in sorted(groups):
    secs.append(f'## {d}')
    secs.append('')
    for r in sorted(groups[d],key=lambda x:(x['level'] or '',x['name_cn'] or '')):
        nm=r['name_cn'] or f"学校{r['school_id']}"
        head=f"**{nm}**（{d}｜{LV.get(r['level'],'中小学')}｜{r['level'] or ''}）"
        if r['vacancy_status']=='VACANCY_CONFIRMED': head+=' ★有学额'
        secs.append(head)
        if r['name_en']:
            secs.append(f"- 英文名：{clean(r['name_en'],90)}（用于区分同名学校，回答时不得替换或混用中文名）")
        secs.append('- 学位情况：'+('官方明确写出「尚有学额」或「仍有学额」' if r['vacancy_status']=='VACANCY_CONFIRMED' else '官方未载明是否有空缺学位'))
        secs.append(f"- 申请状态：{ST.get(r['application_status'],r['application_status'] or '未载明')}")
        secs.append(f"- 学年：{r['academic_year'] or '未载明'}")
        g=clean(gf.get(r['ann_id']))
        if g: secs.append(f"- 申请年级：{g}")
        secs.append(f"- 截止日期：{DS.get(r['deadline_state'],r['deadline_state'] or '未载明')}")
        if r['phone'] and str(r['phone']).strip(): secs.append(f"- 电话：{r['phone']}")
        if r['address_cn']: secs.append(f"- 地址：{clean(r['address_cn'])}")
        secs.append(f"- 公告标题：{clean(r['title'],80) or '未载明'}")
        secs.append(f"- 公告链接：{r['source_url'] or '未载明'}")
        secs.append(f"- 公告日期：{clean(r['publish_date_raw'],35) or '未载明（官网未标注发布日期）'}")
        secs.append(f"- 数据快照：{str(snap)[:10]}（非实时，学校状态可能已变）")
        secs.append('')

md='\n'.join(secs)
open('/Users/pengjianhui/Desktop/6136/data/kb/kb_schools_final.md','w',encoding='utf-8').write(md)
print('学校数:',len(recs))
print('有学额:',len(vac))
print('快照:',snap)
print('大小: %.2f MB'%(len(md.encode())/1024/1024))
withdate=sum(1 for r in recs if r['publish_date_raw'])
print('含公告日的记录:',withdate,'/',len(recs))
annpage=sum(1 for r in recs if r['source_url'] and not re.match(r'https?://[^/]+/?$',r['source_url']))
print('公告页链接:',annpage,'/',len(recs))
db.close()
