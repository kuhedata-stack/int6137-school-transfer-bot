# -*- coding: utf-8 -*-
import sqlite3, re, json
db=sqlite3.connect('/Users/pengjianhui/Desktop/6136/data/int6137.db')
db.row_factory=sqlite3.Row

LV={'PRIMARY':'小学','SECONDARY':'中学','SPECIAL':'特殊学校'}
ST={'ACCEPTING_APPLICATION':'正在接受申请','CLOSED':'已截止','NOT_YET_OPEN':'尚未开放','UNKNOWN':'官方未载明'}
DS={'EXPIRED':'截止日已过','OPEN_UNTIL':'截止日未到','NO_DATE':'未载明截止日期','NOT_APPLICABLE':'无截止日期要求'}

q="""select a.ann_id,a.school_id,a.title,a.source_url,
  sm.name_cn,sm.level,sm.district_cn,sm.phone,sm.address_cn,sm.website_norm,
  ac.application_status,ac.academic_year,ac.vacancy_status,ac.deadline_state
  from announcements a join ann_classification ac on ac.ann_id=a.ann_id
  left join school_master sm on sm.school_id=a.school_id
  where ac.application_status in ('ACCEPTING_APPLICATION','NOT_YET_OPEN','CLOSED')
     or ac.vacancy_status='VACANCY_CONFIRMED'"""

rows=[dict(r) for r in db.execute(q)]
print('原始记录:',len(rows))

# 年级信息
gf={}
for r in db.execute("select a.ann_id, af.raw_value from ann_fields af join announcements a on a.ann_id=af.ann_id where af.field='application_grade' and af.raw_value is not null"):
    gf.setdefault(r['ann_id'],r['raw_value'])

def clean(s,n=90):
    if not s: return ''
    s=re.sub(r'\s+',' ',str(s)).strip()
    return s[:n]

# 去重
seen=set(); recs=[]
for r in rows:
    k=(r['school_id'],r['application_status'],r['academic_year'],r['vacancy_status'],r['deadline_state'])
    if k in seen: continue
    seen.add(k); recs.append(r)
print('去重后:',len(recs))

# 按地区+学段分组，但每校独立成段
groups={}
for r in recs:
    d=r['district_cn'] or '未分區'
    groups.setdefault(d,[]).append(r)

lines=[]
lines.append('# 香港中小学插班学位信息库')
lines.append('')
lines.append('数据来源：香港教育局公开学校名单 + 各校官方网站招生公告。')
lines.append('官方未载明的一律标注「未载明」，不作推断。')
lines.append('')

# 铁律单独且精炼（避免抢分）
lines.append('## 三条铁律')
lines.append('')
lines.append('1. 「正在接受申请」≠「确认有空缺学位」。两者必须分开表述。')
lines.append('2. 只有官方原文出现「尚有学额」或「仍有学额」时才可说「有空缺」。全库仅 6 条，学校名已在该条记录首行标注。')
lines.append('3. 官方未载明的一律回答「未载明」或「无法判定」，不得猜测。')
lines.append('')
lines.append('## 字段说明')
lines.append('')
lines.append('每条记录格式：学校名（地区｜学段）。字段含申请状态、学位情况、学年、申请年级、截止日期、电话、地址、官方来源。')
lines.append('学段：小学=PRIMARY，中学=SECONDARY。回答小学问题只引用 PRIMARY，中学问题只引用 SECONDARY。')
lines.append('')

# 先把明确有学位的 6 条置顶
vac=[r for r in recs if r['vacancy_status']=='VACANCY_CONFIRMED']
if vac:
    lines.append('## 官方明确写出有学额的学校（全库仅此几所）')
    lines.append('')
    for r in vac:
        nm=r['name_cn'] or f"学校{r['school_id']}"
        lines.append(f"**{nm}**（{r['district_cn'] or '未分區'}｜{LV.get(r['level'],'中小学')}｜{r['level'] or ''}）")
        lines.append('- 学位情况：官方原文明确写出「尚有学额」或「仍有学额」（条件句亦照录，不等于现在有位）')
        lines.append(f"- 申请状态：{ST.get(r['application_status'],r['application_status'])}")
        lines.append(f"- 学年：{r['academic_year'] or '未载明'}")
        g=clean(gf.get(r['ann_id']),90)
        if g: lines.append(f"- 申请年级：{g}")
        lines.append(f"- 截止日期：{DS.get(r['deadline_state'],r['deadline_state'])}")
        if r['phone']: lines.append(f"- 电话：{r['phone']}")
        if r['address_cn']: lines.append(f"- 地址：{clean(r['address_cn'])}")
        if r['website_norm']: lines.append(f"- 官网：{r['website_norm']}")
        lines.append('')
    lines.append('')

# 各地区
for d in sorted(groups):
    grp=groups[d]
    lines.append(f'## {d}')
    lines.append('')
    for r in grp:
        nm=r['name_cn'] or f"学校{r['school_id']}"
        lv=LV.get(r['level'],'中小学')
        head=f"**{nm}**（{d}｜{lv}｜{r['level'] or ''}）"
        if r['vacancy_status']=='VACANCY_CONFIRMED':
            head+=' ★有学额'
        lines.append(head)
        # 学位情况优先，仅在有信息时写
        if r['vacancy_status']=='VACANCY_CONFIRMED':
            lines.append('- 学位情况：官方明确写出「尚有学额」或「仍有学额」')
        else:
            lines.append('- 学位情况：官方未载明是否有空缺学位')
        lines.append(f"- 申请状态：{ST.get(r['application_status'],r['application_status'])}")
        lines.append(f"- 学年：{r['academic_year'] or '未载明'}")
        g=clean(gf.get(r['ann_id']),90)
        if g: lines.append(f"- 申请年级：{g}")
        lines.append(f"- 截止日期：{DS.get(r['deadline_state'],r['deadline_state'])}")
        if r['phone']: lines.append(f"- 电话：{r['phone']}")
        if r['address_cn']: lines.append(f"- 地址：{clean(r['address_cn'])}")
        if r['website_norm']: lines.append(f"- 官网：{r['website_norm']}")
        lines.append('')

md='\n'.join(lines)
open('/tmp/kb2_schools.md','w',encoding='utf-8').write(md)
print('生成: %.2f MB, %d 字符'%(len(md.encode())/1024/1024,len(md)))
print('学校记录数:',len(recs))
print('明确有学位:',len(vac))
db.close()
