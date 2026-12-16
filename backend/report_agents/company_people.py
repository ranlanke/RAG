"""Chapter 8: workforce definitions, training and turnover are separate claims."""
import json
import re
from collections import Counter,defaultdict
from decimal import Decimal
from urllib.parse import urlparse

from company_chapters import chapter

from .company_evidence import source_body,document_pages,pending_ocr_notice,annotate_page_notes,labelled_original_note
from .company_governance import cited_evidence_ids
from .company_governance import EID,_table,compact,get,refs
from .company_history import _issuer_hosts
from .company_management import issuer as management_issuer
from .company_business import _cell,_prose
from .company_text import OriginalTextView,match_text,match_compact,issuer_anchor

_CHAPTER=chapter(8)
TITLE=_CHAPTER['title']
HEADINGS=tuple(_CHAPTER['sections'])
VERSION='company-people-v3-primary-source-recovery'
METRICS={
 '员工总人数':('workforce','人'),'员工总数':('workforce','人'),
 '新招聘员工人数':('workforce','人'),'其中：新招聘员工人数':('workforce','人'),
 '生产人员人数':('workforce','人'),'销售人员人数':('workforce','人'),'技术人员人数':('workforce','人'),
 '行政人员人数':('workforce','人'),'外包人员':('workforce','人'),'实习生':('workforce','人'),
 '长期员工人数':('workforce','人'),'临时员工人数':('workforce','人'),
 '员工流失率':('turnover','%'),'中国内地员工流失率':('turnover','%'),'港澳台及海外员工流失率':('turnover','%'),
 '高级管理层流失率':('turnover','%'),'中层管理人员流失率':('turnover','%'),'普通员工流失率':('turnover','%'),
 '销售人员流失率':('turnover','%'),'研发人员流失率':('turnover','%'),'技术人员流失率':('turnover','%'),
 '员工培训次数':('training','次'),'受训员工总人数':('training','人'),'受训员工占比':('training','%'),
 '员工培训总支出':('training','金额'),'年度培训支出金额':('training','金额'),'年度培训人均成本':('training','金额'),
 '员工受训总时数':('training','小时'),'员工受训人均时数':('training','小时'),
 '员工培训覆盖率':('training','%'),'员工人均接受培训小时数':('training','小时'),
 '员工培训支出金额':('training','金额'),'员工培训覆盖人数':('training','人'),
 '员工人均培训时长':('training','小时'),
 '员工ESG相关培训开展场数':('training','场'),'员工ESG相关培训覆盖人次':('training','人次'),
 '绩效管理制度的员工覆盖率':('incentive','%'),
 '支持员工继续教育投入金额':('training','金额'), '累计培训总费用':('training','金额'),
}
VALUE=r'(?:[-+]?\d[\d,]*(?:\.\d+)?|[/—-])'
MONEY=r'(?:万元人民币|人民币万元|人民币元|亿元|万元|千元|元|USD|HKD)'


def table_metrics(page):
    """Read explicit annual columns; no guessing flat integer cell borders."""
    view=OriginalTextView(page.get('text'))
    raw=view.text.replace('|',' ')
    headers=list(re.finditer(r'指标(?:名称)?\s+单位\s+((?:20\d{2}[ \t]*年\s*){1,4})',raw))
    rows=[]
    for i,header in enumerate(headers):
        end=headers[i+1].start() if i+1<len(headers) else len(raw)
        years=re.findall(r'20\d{2}',header[1])
        if len(set(years))!=len(years):continue
        rows+=_metric_block(raw[header.end():end],years,page['page'],view=view,offset=header.end())
    for row in rows:
        if row.get('source_metric'):
            display=annotate_page_notes(row['source_metric'],[page])
            if display!=row['source_metric']:row['display_metric']=display
    return rows


def annual_workforce_rows(pages,period):
    """Single-period annual-report employee tables are not ESG year grids.

    Keep each source label and population; main subsidiaries need not cover
    every consolidated entity. Net headcount cannot establish turnover.
    """
    if not re.fullmatch(r'20\d{2}年',period):return []
    rows=[]
    labels=('报告期末母公司在职员工的数量','报告期末主要子公司在职员工的数量',
            '报告期末在职员工的数量合计','当期领取薪酬员工总人数',
            '母公司及主要子公司需承担费用的离退休职工人数')
    def add(metric,value,page,quote,scope):
        rows.append({'kind':'workforce','metric':metric,'value':value,'previous_value':'—',
                     'period':period,'previous_period':'','unit':'人','page':page,
                     'population_note':scope,'fact':metric+'：'+value+'人（'+period+'年度报告员工表）',
                     'evidence_quote':quote.strip(),'mode':'公司年度报告员工表；原始人数，不推断流失率'})
    profession=False;last_page=0
    for page in pages:
        raw=page['text']
        if page['page']>last_page+1:profession=False
        last_page=page['page']
        staff_section=re.search(r'(?m)^[^\r\n]*报告期末母公司和主要子公司的员工情况[ \t]*\r?$',raw)
        staff_table=re.split(r'(?m)^[ \t]*(?:专业构成|[一二三四五六七八九十]+、[^\r\n]+)[ \t]*\r?$',
                             raw[staff_section.end():],maxsplit=1)[0] if staff_section else ''
        for label in labels:
            pattern=r'(?m)^[ \t]*'+re.escape(label)+r'\s*[（(]人[）)]\s+([0-9][0-9,]*)[ \t]*(?=\r?$)'
            matches=list(re.finditer(pattern,raw))
            if not matches and staff_table:
                short=label.removeprefix('报告期末')
                matches=list(re.finditer(r'(?m)^[ \t]*'+re.escape(short)+r'[ \t]+([0-9][0-9,]*)[ \t]*(?=\r?$)',staff_table))
            for m in matches:
                add(label,m[1],page['page'],m[0],'源表原名及范围；母公司、主要子公司、合计及薪酬人数分列，不能相互替代')
        header=re.search(r'(?m)^[ \t]*专业构成类别\s+专业构成人数(?:[ \t]*[（(]人[）)])?[ \t]*(?=\r?$)',raw)
        if header:profession=True
        if profession:
            remainder=raw[header.end():] if header else raw
            block=re.split(r'教育程度|[二三四五六七八九十]、|\d+[、.]\s*(?:薪酬|培训|劳务)',remainder)[0]
            for m in re.finditer(r'(?m)^[ \t]*([\u4e00-\u9fff]{0,16}人员|合计)[ \t]+([0-9][0-9,]*)[ \t]*(?=\r?$)',block):
                add(m[1]+'（专业构成）',m[2],page['page'],m[0],'年度报告员工专业构成；研发与技术保留源表分类，不替换为关键岗位流失人数')
            if len(block)!=len(remainder):profession=False
    return rows


def cite_annual_workforce_table(text, target, sources):
    """Add an original-page locator after a complete matching employee table."""
    table=re.compile(r'(?m)^\|[ \t]*专业构成类别[ \t]*\|[ \t]*(?:专业构成)?人数[ \t]*(?:[（(]人[）)])?[ \t]*\|[ \t]*\n'
                     r'\|[^\n]+\|\n(?:\|[^\n]+\|[ \t]*(?:\n|$))+')
    if not table.search(text):return text
    from .company_risk_register import source_anchor
    hosts=_issuer_hosts(sources,target)
    def add_locator(match):
        before=text[:match.start()].rstrip().rsplit('\n\n',1)[-1]
        after=text[match.end():].lstrip()
        if after.startswith('表格来源（员工专业构成）：'):return match[0]
        years=set(re.findall(r'(20\d{2})年年度报告',before))
        if len(years)!=1:return match[0]
        year=years.pop()
        values={}
        for line in match[0].strip().splitlines()[2:]:
            cells=[value.strip(' *\t') for value in line.strip().strip('|').split('|')]
            if len(cells)!=2 or cells[0] in values or not re.fullmatch(r'[0-9][0-9,]*',cells[1]):
                return match[0]
            values[cells[0]]=int(cells[1].replace(',',''))
        if len(values)<3 or values.get('合计')!=sum(value for label,value in values.items() if label!='合计'):
            return match[0]
        cited=cited_evidence_ids(text)
        locators=[]
        for source in sources:
            if year+'年年度报告' not in str(get(source,'title')):continue
            origin=source_anchor(source,{})
            if not origin or origin['evidence_id'] not in cited or not management_issuer(source,target,hosts):continue
            by_page=defaultdict(dict)
            for row in annual_workforce_rows(document_pages(source),year+'年'):
                label=row['metric'].removesuffix('（专业构成）')
                if label!=row['metric']:
                    by_page[row['page']][label]=int(row['value'].replace(',',''))
            locators.extend((origin['evidence_id'],page) for page,rows in by_page.items() if rows==values)
        if len(set(locators))!=1:return match[0]
        evidence_id,page=locators[0]
        table_text=match[0]
        separator='\n' if table_text.endswith('\n') else '\n\n'
        return (table_text+separator+'表格来源（员工专业构成）：'+year+'年年度报告'
                f'（PDF 第 {page} 页）。[{evidence_id}]\n')
    return table.sub(add_locator,text)


_EDUCATION_COUNTS = (
    r'大学本科(?:学历员工)?(?P<bachelor>[\d,]+)人，研究生及以上(?P<graduate>[\d,]+)人，'
    r'大学专科(?P<college>[\d,]+)人，大专以下(?P<other>[\d,]+)人。'
)
_EDUCATION_PARAGRAPH = re.compile(
    rf'(?m)^(?P<year>20\d{{2}})年末，{_EDUCATION_COUNTS}'
    r'(?P<next_year>20\d{2})年一季报提到，公司在AI提效基础上进一步优化人员结构并控制人员规模。'
    r'各期总人数见本章“在职人数变化”。$'
)
_EDUCATION_LEGACY = re.compile(
    r'在教育程度方面，大学本科学历员工最多，达(?P<bachelor>[\d,]+)人；'
    r'研究生及以上学历(?P<graduate>[\d,]+)人；大学专科(?P<college>[\d,]+)人；大专以下(?P<other>[\d,]+)人。'
    r'此外，(?P<q3year>20\d{2})年第三季度报告显示，截至(?P=q3year)年9月30日公司员工数量为'
    r'(?P<q3count>[\d,]+)人，较(?P=q3year)年初减少(?P<q3change>[\d,]+)人；'
    r'(?P<q1year>20\d{2})年第一季度报告显示，截至(?P=q1year)年3月31日公司员工数量为'
    r'(?P<q1count>[\d,]+)人，较(?P=q1year)年初减少(?P<q1change>[\d,]+)人，'
    r'公司明确表示在AI提效基础上进一步优化人员结构并控制人员规模。'
)
_EDUCATION_LABELS = (
    ('研究生及以上','graduate'),('大学本科','bachelor'),('大学专科','college'),('大专以下','other'),
)


def _annual_education_original(target, year, counts, sources, indexed_ids):
    from .company_source_review import evidence_id

    title = match_compact(target+year+'年年度报告')
    hosts = _issuer_hosts(sources,target)
    results = set()
    for source in sources:
        sid = evidence_id(source)
        if (sid not in indexed_ids or match_compact(get(source,'title'))!=title
                or not management_issuer(source,target,hosts)):
            continue
        pages = {p['page']:p['text'] for p in document_pages(source) if not p.get('native_text_issue')}
        for n,text in pages.items():
            header = re.search(r'(?m)^[ \t]*教育程度类别[ \t]+数量\s*[（(]人[）)][ \t]*$',text)
            if not header:
                continue
            rows = [(n,line) for line in text[header.end():].splitlines()]
            rows.extend((n+1,line) for line in pages.get(n+1,'').splitlines())
            values = []
            for physical,line in rows:
                if (not line.strip() or re.fullmatch(r'\s*\d+\s*/\s*\d+\s*',line)
                        or (physical==n+1 and match_compact(line)==title)):
                    continue
                row = re.fullmatch(r'\s*(研究生及以上|大学本科|大学专科|大专以下|合计)[ \t]+([\d,]+)\s*',line)
                if not row:
                    break
                values.append((row[1],int(row[2].replace(',','')),physical))
                if row[1]=='合计':
                    break
            expected = [(label,int(counts[key].replace(',',''))) for label,key in _EDUCATION_LABELS]
            expected.append(('合计',sum(value for _,value in expected)))
            if [(label,value) for label,value,_ in values]==expected:
                results.add((sid,tuple(physical for _,_,physical in values[:-1])))
    return results.pop() if len(results)==1 else None


def cite_workforce_education(section, target, sources, indexed_ids, cutoff=''):
    """Cite both physical pages when an annual education table crosses a page break."""
    from .company_quarterly_people import cite_first_quarter_workforce_action, quarterly_workforce_sources

    block = _EDUCATION_PARAGRAPH.search(section)
    if not block:
        return section
    preceding = section[:block.start()].rstrip().rsplit('\n\n',1)[-1]
    prior = re.fullmatch(r'表格来源（员工专业构成）：(20\d{2})年年度报告'
                         r'（PDF 第 \d+ 页）。\[(E-[0-9A-F]{12})\]',preceding)
    annual_ids = indexed_ids
    if prior and prior[1]==block['year']:
        annual_ids = indexed_ids & {prior[2]}
    annual = _annual_education_original(target,block['year'],block,sources,annual_ids)
    snapshots = quarterly_workforce_sources(sources,target,cutoff)
    q1 = [r for r in snapshots.values() if r['id'] in indexed_ids and r['public'] and r['kind']=='第一'
          and r['year']==block['next_year'] and '公司在ai提效基础上，进一步优化人员结构，控制人员规模' in r['action']]
    if not annual or len(q1)!=1:
        return section
    sid,pages = annual
    rows = {}
    for (label,key),physical in zip(_EDUCATION_LABELS,pages):
        rows.setdefault(physical,[]).append(f'{label}{block[key]}人')
    annual_text = ''.join('、'.join(values)+f'（年报 PDF 第 {physical} 页）。[{sid}]'
                          for physical,values in rows.items())
    quarter = q1[0]
    updated = (
        f'{block["year"]}年末员工学历分布为：{annual_text}'
        f'{quarter["year"]}年一季报提到，公司在AI提效基础上进一步优化人员结构并控制人员规模'
        f'（一季报 PDF 第 {quarter["page"]} 页）。[{quarter["id"]}]各期总人数见本章“在职人数变化”。'
    )
    updated=cite_first_quarter_workforce_action(updated,target,sources,cutoff,snapshots=snapshots)
    return section[:block.start()]+updated+section[block.end():]


def verified_workforce_table_rewrite(section, finding, target, sources, indexed_ids, cutoff=''):
    """Verify a legacy annual table and its relocated two quarterly comparisons."""
    from .company_quarterly_people import quarterly_workforce_sources

    blocks = re.split(r'\n\s*\n',finding['text'].strip())
    if len(blocks)!=3 or not blocks[1].startswith('| 专业构成类别 |'):
        return False
    lead,table,conclusion = blocks
    legacy = _EDUCATION_LEGACY.fullmatch(conclusion)
    if not legacy or lead not in section.split('\n\n') or table not in section.split('\n\n'):
        return False
    year = re.search(r'(20\d{2})年年度报告',lead)
    if not year or legacy['q3year']!=year[1] or int(legacy['q1year'])!=int(year[1])+1:
        return False
    sources_in_finding = set(finding.get('evidence_ids',())) & indexed_ids
    annual = _annual_education_original(target,year[1],legacy,sources,sources_in_finding)
    if not annual:
        return False
    public_table = '\n\n'.join((lead,table,f'[{annual[0]}]'))
    located = cite_annual_workforce_table(public_table,target,sources)
    locator = re.search(r'(?m)^表格来源（员工专业构成）：[^\n]+',located)
    if not locator or locator[0] not in section:
        return False
    snapshots = list(quarterly_workforce_sources(sources,target,cutoff).values())
    def q1_locator(row):
        return (f'| {row["date"]} | {row["count"]}人 | {row["delta"]}人 | '
                f'一季报 PDF 第 {row["page"]} 页 [{row["id"]}] |')

    def q3_visible(row):
        lead = f'截至{row["date"]}，公司员工总数{row["count"]}人，较{row["year"]}年初净减少{row["change"]}人。'
        return any(line.startswith(lead) and f'（三季报 PDF 第 {row["page"]} 页）。[{row["id"]}]' in line
                   for line in section.splitlines())

    q1 = [r for r in snapshots if r['public'] and r['id'] in indexed_ids and r['kind']=='第一'
          and (r['year'],r['count'],r['change'],r['direction'])==
              (legacy['q1year'],legacy['q1count'],legacy['q1change'],'减少') and q1_locator(r) in section.splitlines()]
    q3 = [r for r in snapshots if r['public'] and r['id'] in indexed_ids and r['kind']=='第三'
          and (r['year'],r['count'],r['change'],r['direction'])==
              (legacy['q3year'],legacy['q3count'],legacy['q3change'],'减少') and q3_visible(r)]
    if len(q1)!=1 or len(q3)!=1:
        return False
    first = q1[0]
    counts = ('大学本科学历员工'+legacy['bachelor']+'人，研究生及以上'+legacy['graduate']+'人，'
              '大学专科'+legacy['college']+'人，大专以下'+legacy['other']+'人。')
    old = (year[1]+'年末，'+counts+f'{first["year"]}年一季报提到，公司在AI提效基础上进一步优化人员结构并控制人员规模。'
           '各期总人数见本章“在职人数变化”。')
    rendered = cite_workforce_education(old,target,sources,{annual[0],first["id"]},cutoff)
    return rendered!=old and rendered in section.split('\n\n')


_SATISFACTION = re.compile(
    r'(?P<year>20\d{2})年，公司员工满意度调查得分为(?P<score>\d{1,3})分'
    r'（满分(?P<scale>\d{1,3})分），共计(?P<count>[0-9,]+)名员工参与(?:该|满意度|了此次满意度)调查。'
    r'(?P<cites>(?:\[E-[0-9A-F]{12}\])*)')


_FEEDBACK_DIMENSIONS = re.compile(r'围绕(?P<topics>[^。；\n]{6,80}?)等维度')
_FEEDBACK_ORIGINAL = re.compile(
    r'(?m)^在员工反馈与满意度方面，公司建立了定期展开的员工满意度调查机制，'
    r'围绕[^。\n]{6,150}等维度收集分析员工关切。'
    + _SATISFACTION.pattern
    + r'这一数据反映了当前员工对公司管理、文化及工作环境的整体反馈水平。$'
)
_FEEDBACK_CHANNEL_BLOCK = (
    r'(?m)^在员工反馈机制方面，公司建立了多元化的沟通与申诉渠道。'
    r'针对歧视、骚扰等职场争议事件，员工可通过人力资源部门、公司总经理或集团审计监察部进行反馈或举报申诉，'
    r'公司设有相应的受理、调查与处置机制并保护举报人隐私。'
    r'此外，公司定期开展员工满意度调查，围绕[^。\n]{6,150}等维度收集意见，形成持续改进闭环。'
    + _SATISFACTION.pattern
)
_FEEDBACK_SCOPE_LEGACY = ('问卷发放范围、分项得分和定性反馈仍待核对。'
                          '后续访谈可补查这些信息，比较不同维度的反馈。')
_FEEDBACK_SCOPE_NOTE = ('该项公开披露未列问卷发放范围、分项得分和定性反馈。'
                        '后续访谈可补查这些信息，比较不同维度的反馈。')
_FEEDBACK_LOCATOR = r'调查原件见20\d{2}年可持续发展报告 PDF 第 \d+ 页。\[E-[0-9A-F]{12}\]'
_FEEDBACK_CURRENT = re.compile(
    _FEEDBACK_CHANNEL_BLOCK + _FEEDBACK_LOCATOR
    + r'这项披露提供满意度总分和参与人数。若公开资料中仍未取得问卷覆盖范围、分项得分和定性反馈，'
      r'后续访谈可核对这些信息，以判断哪些体验维度的反馈有差异。$'
)
_FEEDBACK_LEGACY = re.compile(
    r'(?m)^公司披露，员工遇到歧视、骚扰等职场争议时，可以向人力资源部门、公司总经理或集团审计监察部反映。'
    r'公司设有受理、调查与处置机制，并说明会保护举报人隐私。满意度调查围绕[^。\n]{6,80}等维度。'
    r'公司称会组织专题会议研究反馈并制定改进方案。' + _SATISFACTION.pattern
    + _FEEDBACK_LOCATOR + re.escape(_FEEDBACK_SCOPE_LEGACY) + r'$'
)
_FEEDBACK_CHANNELS = '人力资源部门、公司总经理或集团审计监察部'


def _employee_feedback_original(block, target, sources, indexed_ids, cited_ids, cutoff):
    from .company_diligence import exchange
    from .company_source_review import evidence_id

    survey, dimensions = _SATISFACTION.search(block), _FEEDBACK_DIMENSIONS.search(block)
    if not survey or not dimensions:
        return None
    year, score, scale, count = (survey[k] for k in ('year','score','scale','count'))
    topics = dimensions['topics']
    metric = re.compile(
        rf'{year}年[，,]公司员工满意度调查得分为{score}分[（(](?:满分)?{scale}分[）)]'
        rf'[，,]共计{count.replace(",","")}名员工参与满意度调查')
    witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        if (sid not in indexed_ids or sid not in cited_ids or not exchange(source)
                or source_body(source)[1]=='discovery_summary'):
            continue
        url = str(get(source,'url') or '')
        publication = re.search(r'/(20\d{2}-\d{2}-\d{2})/',url)
        if not url.startswith('https://') or not publication or (cutoff and publication[1]>cutoff):
            continue
        pages = document_pages(source)
        cover = match_compact('\n'.join(p['text'] for p in pages if p['page']<=3))
        if match_compact(target) not in cover or year not in cover or '可持续发展' not in cover:
            continue
        for page in pages:
            body = match_compact(page['text'])
            if not page.get('native_text_issue') and all(phrase in body for phrase in (
                    '围绕'+match_compact(topics)+'等维度', _FEEDBACK_CHANNELS,
                    '歧视、骚扰等职场争议事件','受理、调查与处置机制','保护举报人隐私',
                    '组织专题会议','制定落实改进方案')):
                if metric.search(re.sub(r'(?<=\d)[,，](?=\d)','',body)):
                    witnesses.add((sid,page['page']))
    if len(witnesses)!=1:
        return None
    sid, page = witnesses.pop()
    return (
        f'公司披露，员工遇到歧视、骚扰等职场争议时，可以向{_FEEDBACK_CHANNELS}反映。'
        f'公司设有受理、调查与处置机制，并说明会保护举报人隐私。满意度调查围绕{topics}等维度。'
        '公司称会组织专题会议研究反馈并制定改进方案。'
        f'{year}年，公司员工满意度调查得分为{score}分（满分{scale}分），共计{count}名员工参与该调查。'
        f'调查原件见{year}年可持续发展报告 PDF 第 {page} 页。[{sid}]'
        + _FEEDBACK_SCOPE_NOTE
    )


def qualify_employee_feedback(section, target, sources, indexed_ids, cutoff=''):
    current = _FEEDBACK_CURRENT.search(section) or _FEEDBACK_LEGACY.search(section)
    if not current:
        return section
    source_ids = set(cited_evidence_ids(current[0]))
    revised = _employee_feedback_original(current[0],target,sources,indexed_ids,source_ids,cutoff)
    return section[:current.start()]+revised+section[current.end():] if revised else section



_STRATEGY_FIELDS=r'客户成功、生态共荣、全球市场；[Aa][Ii]\s*至上、产品第一、交付革新'
_Q3_STRATEGY = re.compile(
    r'(?m)^根据(?P<entity>[^\n，]+?)(?P<year>20\d{2})年第三季度报告披露，公司在报告期内继续按照“'
    +_STRATEGY_FIELDS+r'”的发展战略和年度经营策略推进工作。这一表述反映了公司当前核心的价值导向与经营文化重点：'
    r'\n\n1\. \*\*客户与生态导向\*\*：[^\n]+\n2\. \*\*全球化视野\*\*：[^\n]+'
    r'\n3\. \*\*技术与产品驱动\*\*：[^\n]+\n4\. \*\*运营革新\*\*：[^\n]+'
    r'(?:\n\n三季报主要披露经营战略、产品与交付动作。\[E-[0-9A-F]{12}\]|'
    r'\n\n此外，在组织发展方面，公司表示持续优化人员结构[^\n]+)'
)


def project_quarter_strategy_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Read operating decisions from the issuer filing and preserve employee feedback separately."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_Q3_STRATEGY.search(section)
    if not claim or match_compact(claim['entity'])!=match_compact(target):
        return section

    from .company_source_review import evidence_id

    expected_heading=match_compact(target+claim['year']+'年第三季度报告')
    titles={evidence_id(source):match_compact(get(source,'title')) for source in sources}
    reports={}
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if expected_heading not in match_compact(pages[1]):
            continue
        originals={p:match_compact(text) for p,text in pages.items()}
        strategies=[p for p,text in originals.items()
                    if re.search(_STRATEGY_FIELDS,text,re.I) and '发展战略和年度经营策略' in text]
        products=[p for p,text in originals.items() if '重大版本“用友bip5”' in text
                  and '以智能交付为核心的交付革新' in text]
        overseas=[p for p,text in originals.items() if '“立足亚太，服务全球”的全球化2.0战略' in text]
        workforce=[(p,m) for p,text in originals.items() if (m:=re.search(
            rf'公司员工数量为(?P<staff>[\d,]+)人，比{claim["year"]}年初减少(?P<delta>[\d,]+)人',text))]
        if all(len(items)==1 for items in (strategies,products,overseas,workforce)):
            page,staff=workforce[0]
            fields=(strategies[0],products[0],overseas[0],page,staff['staff'],staff['delta'])
            reports.setdefault(fields,set()).add(sid)
    if len(reports)!=1:
        return section
    (strategy,product,global_page,staff_page,employees,delta),ids=reports.popitem()
    sid=min(ids,key=lambda item:(titles.get(item)!=expected_heading,item))
    year=claim['year']
    revised=(f'{year}年三季报将“客户成功、生态共荣、全球市场；AI至上、产品第一、交付革新”列为经营战略'
             f'（PDF 第 {strategy} 页）。[{sid}]经营动作包括发布BIP 5、推进智能交付（PDF 第 {product} 页）'
             f'[{sid}]，以及深化亚太业务与加强产品本地化（PDF 第 {global_page} 页）。[{sid}]'
             f'人员规模和干部培养的当期表述见三季报 PDF 第 {staff_page} 页，'
             f'员工{employees}人，较年初净减{delta}人。[{sid}]')
    section=section[:claim.start()]+revised+section[claim.end():]
    repeat=re.compile(
        rf'(?m)^{re.escape(target)}在报告期内继续按照“'+_STRATEGY_FIELDS+r'”的发展战略和年度经营策略推进业务，'
        r'该表述体现了公司当前的核心文化导向与价值主张。在文化践行与员工沟通方面，'
        r'(?P<event>20\d{2}年，公司[^。\n]+CEO友约[^。\n]+累计参与超1万人次)[^。\n]+。'
        r'上述信息来源于公司公开披露文件及原站公开表述，[^\n]+?(?P<eid>\[E-[0-9A-F]{12}\])\[E-[0-9A-F]{12}\]$')
    return repeat.sub(lambda match:match['event']+'。'+match['eid'],section,count=1)


_DISCLOSED_DIALOGUE = re.compile(
    r'(?P<event>(?P<year>20\d{2})年，公司聚焦业务转型和交付能力革新，举办两期“CEO友约”活动，'
    r'线上线下累计参与超1万人次)'
)
_DIALOGUE_RECAP = re.compile(
    r'(?m)^在员工沟通与文化凝聚机制方面，公司建立了多元化的沟通渠道以践行组织文化。'
    r'据(?P<year>20\d{2})年可持续发展（ESG）报告披露，(?P=year)年公司聚焦业务转型和交付能力革新，'
    r'举办了两期“CEO友约”活动，线上线下累计参与超1万人次，旨在拓展员工对话广度与深度，凝聚组织共识并强化共同价值导向。'
    r'同年，公司在各业务单元组织了(?P<count>\d+)场“总经理面对面”活动，'
    r'通过直面沟通现场回应员工关切，推动问题快速解决，以提升组织凝聚力与执行力。'
    r'上述举措体现了公司在治理层面和管理实践层面对文化价值观的具体引导与践行。\n\n'
    r'(?P<refs>(?:\[E-[0-9A-F]{12}\])+\n\n)\Z'
)


def project_employee_dialogue_locator(section,target,sources,cutoff='',*,indexed_ids=None):
    """Link the dialogue figures to the issuer's report preparation scope and event page."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    line=re.search(r'(?m)^'+_DISCLOSED_DIALOGUE.pattern
                   +r'(?:（可持续发展报告 PDF 第 \d+ 页）)?。\[E-[0-9A-F]{12}\]$',section)
    if not line:
        return section
    locators=set()
    recap=_DIALOGUE_RECAP.search(section[:line.start()])
    meetings=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        scope=match_compact(pages.get(2,''))
        if not all(piece in scope for piece in ('报告编制说明'+match_compact(target),
                                                line['year']+'年已发布','可持续发展（esg）报告')):
            continue
        matches=[n for n,body in pages.items() if match_compact(line['event']) in match_compact(body)]
        if len(matches)==1:
            page=matches[0]
            locators.add((page,sid))
            if recap and recap['year']==line['year']:
                searched=match_compact(f'{recap["year"]}年，公司在各业务单元组织{recap["count"]}场'
                                        '“总经理面对面”活动，通过直面沟通现场回应员工关切')
                if searched in match_compact(pages[page]):
                    meetings.add((page,sid))
    if len({p for p,_ in locators})!=1:
        return section
    page,sid=min(locators)
    revised=f'{line["event"]}（可持续发展报告 PDF 第 {page} 页）。[{sid}]'
    if (page,sid) in meetings:
        revised+=(f'各业务单元同年组织{recap["count"]}场“总经理面对面”活动，作为现场回应员工关切的渠道'
                  f'（可持续发展报告 PDF 第 {page} 页）。[{sid}]')
        return section[:recap.start()]+recap['refs']+revised+section[line.end():]
    return section[:line.start()]+revised+section[line.end():]


def verified_quarter_strategy_dialogue(current,finding,target,sources,indexed_ids,cutoff):
    """Reconcile the strategy and dialogue components with two separate issuer originals."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    old=str(finding.get('text') or '')
    event=_DISCLOSED_DIALOGUE.search(old)
    stated=re.search(_STRATEGY_FIELDS,old)
    if (not event or not stated or not old.startswith(target+'在报告期内继续按照')
            or '战略表述来自第三方归因报道或公开资料' not in old):
        return False
    refs=set(finding.get('evidence_ids') or [])
    if not refs & indexed_ids:
        return False
    seed=f'{event["event"]}。[{min(refs & indexed_ids)}]'
    direct=project_employee_dialogue_locator(seed,target,sources,cutoff,indexed_ids=indexed_ids)
    if direct==seed or direct not in current:
        return False
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid not in indexed_ids or match_compact(target+event['year']+'年第三季度报告') not in match_compact(pages[1]):
            continue
        for n,body in pages.items():
            if (match_compact(stated[0]) in match_compact(body)
                    and re.search(rf'三季报将“{_STRATEGY_FIELDS}”列为经营战略'
                                  rf'（PDF 第 {n} 页）。\[{sid}\]',current)):
                return True
    return False


def verified_employee_dialogue_recap(current,finding,target,sources,indexed_ids,cutoff):
    """Reconcile the removed duplicate while preserving the preceding governance disclosure."""
    from .company_governance import refs

    prior=str(finding.get('text') or '').strip()
    citations=refs(finding)
    if not citations or not set(finding.get('evidence_ids') or []) <= indexed_ids:
        return False
    old=prior+'\n\n'+citations+'\n\n'
    recap=_DIALOGUE_RECAP.search(old)
    if not recap or not old[:recap.start()].strip():
        return False
    old+=(f'{recap["year"]}年，公司聚焦业务转型和交付能力革新，举办两期“CEO友约”活动，'
          f'线上线下累计参与超1万人次。[{finding["evidence_ids"][0]}]')
    expected=project_employee_dialogue_locator(old,target,sources,cutoff,indexed_ids=indexed_ids)
    return f'各业务单元同年组织{recap["count"]}场' in expected and expected in current


_TALENT_RULES_RECAP = re.compile(
    r'(?m)^在制度保障层面，公司于(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)召开'
    r'(?P<meeting>第[一二三四五六七八九十]+届董事会第[一二三四五六七八九十]+次会议)，审议通过并修订了'
    r'《(?P<owner>[^》]+?)董事会薪酬与考核委员会实施细则》及《(?P=owner)董事会提名委员会实施细则》'
    r'等内部治理制度（表决结果均为(?P<votes>\d+票同意、\d+票反对、\d+票弃权)）。'
    r'这些细则构成了公司人才管理与激励的制度框架，为文化践行提供规范依据。$'
)


def project_board_talent_rules(section,target,sources,cutoff='',*,indexed_ids=None):
    """Distinguish adopted management procedures from conditional listing drafts."""
    from .company_growth_review import _exchange_pages

    claim=_TALENT_RULES_RECAP.search(section)
    if not claim or match_compact(claim['owner'])!=match_compact(target):
        return section
    matches=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=match_compact(pages[1])
        if not all(term in cover for term in (
                match_compact(target+claim['meeting']+'决议公告'), claim['date'], '现行内部治理制度进行了修订')):
            continue
        for page,text in pages.items():
            body=match_compact(text)
            if all(match_compact(f'《{target}董事会{name}实施细则》；表决结果：{claim["votes"]}。') in body
                   for name in ('薪酬与考核委员会','提名委员会')):
                matches.add((sid,page))
    if len(matches)!=1:
        return section
    sid,page=matches.pop()
    summary=(f'{claim["date"]}，{claim["meeting"]}逐项审议薪酬与考核委员会、提名委员会的现行实施细则修订，'
             f'两项表决均为{claim["votes"]}（董事会决议 PDF 第 1、{page} 页）。[{sid}]')
    return section[:claim.start()]+summary+section[claim.end():]


def verified_governance_dialogue(current,finding,target,sources,indexed_ids,cutoff):
    from .company_growth_review import _exchange_pages

    prior=str(finding.get('text') or '').strip()
    claim=_TALENT_RULES_RECAP.search(prior)
    event=re.search(r'在(20\d{2})年通过高层对话机制.+?公司聚焦业务转型和交付能力革新，'
                    r'举办两期“CEO友约”活动，线上线下累计参与超1万人次.+?'
                    r'在各业务单元组织(\d+)场“总经理面对面”活动',prior)
    if not claim or not event or not prior.startswith(target):
        return False
    refs=set(finding.get('evidence_ids') or []) & indexed_ids
    if not refs:
        return False
    legacy=claim[0]
    governance=project_board_talent_rules(legacy,target,sources,cutoff,indexed_ids=indexed_ids)
    if governance==legacy or governance not in current:
        return False
    seed=(f'{event[1]}年，公司聚焦业务转型和交付能力革新，举办两期“CEO友约”活动，'
          f'线上线下累计参与超1万人次。[{min(refs)}]')
    direct=project_employee_dialogue_locator(seed,target,sources,cutoff,indexed_ids=indexed_ids)
    if direct==seed:
        return False
    locator=re.search(r'（可持续发展报告 PDF 第 (\d+) 页）。\[(E-[0-9A-F]{12})\]$',direct)
    if not locator:
        return False
    summary=(f'{direct}各业务单元同年组织{event[2]}场“总经理面对面”活动，作为现场回应员工关切的渠道'
             + locator[0])
    actual=match_compact(f'{event[1]}年，公司在各业务单元组织{event[2]}场“总经理面对面”活动，通过直面沟通现场回应员工关切')
    return summary in current and any(sid==locator[2] and actual in match_compact(pages.get(int(locator[1]),''))
                                      for sid,pages in _exchange_pages(sources,cutoff))


def project_historical_employee_dialogue(section, target, sources, cutoff=''):
    """Show actual historical feedback activity alongside the latest survey."""
    from .company_source_review import evidence_id

    label='**历年员工沟通记录**'
    scope=section.find(_FEEDBACK_SCOPE_NOTE)
    if scope<0 or label in section:
        return section
    start=section.rfind('\n\n',0,scope)+2
    survey=_SATISFACTION.search(section,start,scope)
    if not survey:
        return section
    hosts=_issuer_hosts(sources,target)
    older=[]
    for source in sources:
        if not management_issuer(source,target,hosts):
            continue
        meta=get(source,'source_metadata',{}) or {}
        published=re.search(r'20\d{2}-\d{2}-\d{2}',str(meta.get('published_at') or get(source,'url') or ''))
        if not published or cutoff and published[0]>cutoff:
            continue
        pages=document_pages(source)
        front=match_compact(''.join(p['text'] for p in pages if p['page']<=3))
        if match_compact(target) not in front or '可持续发展' not in front:
            continue
        for page in pages:
            if page.get('native_text_issue'):
                continue
            body=match_compact(page['text'])
            m=re.search(r'(20\d{2})年，我们实现全集团([\d,]+)余人的轻量化敏捷考核，'
                        r'并持续推动落实绩效考核结果沟通反馈机制。全年共实现([\d,]+)人次的沟通反馈，'
                        r'组织覆盖率达(\d+(?:\.\d+)?)%',body)
            if not m or m[1] not in front or int(m[1])>=int(survey['year']):
                continue
            dialog=re.search(r'共征集到员工问题([\d,]+)个，并在现场解答([\d,]+)个',body)
            if dialog and re.search(r'举办了(\d+)期集团级文化栏目ceo友约',body):
                older.append((m[1],evidence_id(source),page['page'],*m.groups()[1:],*dialog.groups()))
    by_year={}
    for year,sid,page,assessed,feedback,org,questions,answered in sorted(older):
        by_year.setdefault(year,{}).setdefault((assessed,feedback,org,questions,answered),(sid,page))
    rows=[]
    for year,observations in by_year.items():
        if len(observations)!=1:
            continue
        (assessed,feedback,org,questions,answered),(sid,page)=next(iter(observations.items()))
        rows.append(f'{year}年可持续发展报告称，集团绩效考核覆盖{assessed}余人，绩效反馈为{feedback}人次，'
                    f'组织覆盖率为{org}%。员工对话活动征集{questions}个问题，现场答复{answered}个'
                    f'（PDF 第 {page} 页）。[{sid}]')
    if not rows:
        return section
    addition=(label+'\n\n'+'\n\n'.join(rows)+'这些指标反映沟通渠道的使用情况。调查分项及员工意见仍需通过后续访谈核对。')
    end=scope+len(_FEEDBACK_SCOPE_NOTE)
    return section[:end]+'\n\n'+addition+section[end:]


_UNSCOPED_EMPLOYEE_RELIEF = re.compile(
    r'(?m)^(?P<body>[^\n]*(?:短期激励包括月度基本工资|福利体系方面，公司依法)[^\n]*)'
    r'此外，公司自(?P<year>20\d{2})年起由(?P<founders>[^。\n]{5,140})自发捐助建立'
    r'“(?P<fund>[^”\n]+员工救助基金)”，每年定期投入资金(?P<amount>[\d,.]+)万元[^。\n]*。'
    r'(?P<cites>(?:\[E-[A-F0-9]{12}\])+)$'
)


def project_employee_relief_scope(section, target, sources, cutoff=''):
    """Separate current issuer disclosures from a historical annual relief-fund description."""
    from .company_source_review import evidence_id

    claim = _UNSCOPED_EMPLOYEE_RELIEF.search(section)
    if not claim:
        return section
    known_topics = ('短期、中短期与中长期相结合的激励机制', '短期激励包括月度基本工资',
                    '针对高级管理人员，公司实行', '福利体系方面，公司依法')
    if any(sentence and not any(topic in sentence for topic in known_topics)
           for sentence in claim['body'].split('。')):
        return section
    cited = cited_evidence_ids(claim['cites'])
    hosts = _issuer_hosts(sources, target)
    observed = {}
    signatures = {
        'pay': ('月度基本工资、季度绩效奖金、年度绩效奖金', '季度个人业绩挂钩', '公司经营目标完成情况',
                '部门目标实现情况', '个人年度绩效挂钩', '股权激励计划'),
        'executive': ('绩效评价制度是公司董事会按年度', '考评结果决定下一年度的年薪定级',
                      '岗位安排直至聘用与否', '公司年度经营业绩挂钩的绩效奖金制'),
        'benefits': ('依法为全体员工足额缴纳养老保险', '医疗保险', '失业保险', '工伤保险',
                     '生育保险', '住房公积金', '落实带薪年假', '法定休假权益'),
        'relief': (claim['year']+'年起', '初创人员', claim['fund'],
                   '每年定期投入资金'+claim['amount']+'万元用于基金运行',
                   '重大事件造成经济特别困难的员工', '其父母、未成年子女'),
    }
    for source in sources:
        sid = evidence_id(source)
        host = urlparse(str(get(source, 'url') or '')).hostname or ''
        exchange_copy = any(host == domain or host.endswith('.'+domain)
                            for domain in ('cninfo.com.cn', 'sse.com.cn', 'szse.cn', 'hkexnews.hk'))
        metadata = get(source, 'source_metadata', {}) or {}
        if ((sid not in cited and not exchange_copy)
                or metadata.get('entity_validation') in {'rejected', 'ambiguous', 'related_entity_context'}):
            continue
        pages = document_pages(source)
        first = match_compact(''.join(p['text'] for p in pages if p['page'] <= 2))
        target_key = match_compact(target)
        esg_scope = exchange_copy and '报告编制说明'+target_key in first and '报告时间范围' in first
        if target_key not in first or not (esg_scope or management_issuer(source, target, hosts)):
            continue
        published = re.search(r'20\d{2}-\d{2}-\d{2}', str(get(source, 'url') or ''))
        if published and cutoff and published[0] > cutoff:
            continue
        for kind, terms in signatures.items():
            title = (r'(20\d{2})年年度报告' if kind in {'pay', 'executive'} else
                     r'(20\d{2})年度?企业社会责任报告' if kind == 'relief' else
                     r'报告时间范围[:：](20\d{2})年1月1日至\1年12月31日')
            year = re.search(title, first)
            if not year or cutoff and year[1] > cutoff[:4] or kind == 'benefits' and '可持续发展' not in first:
                continue
            for page in pages:
                if page.get('native_text_issue'):
                    continue
                body = match_compact(page['text'])
                if all(term in body for term in terms):
                    observed.setdefault(kind, set()).add((year[1], page['page'], sid))
    selected = {kind: {hit for hit in hits if hit[2] in cited} or hits for kind, hits in observed.items()}
    if len(selected) != len(signatures) or any(len({year for year, _, _ in hits}) != 1 for hits in selected.values()):
        return section
    pay, executive, benefits, relief = (min(selected[k]) for k in ('pay', 'executive', 'benefits', 'relief'))
    revised = (
        f'{pay[0]}年报列示月度基本工资、季度和年度绩效奖金。季度奖金与个人业绩挂钩，年度奖金与公司、'
        f'部门及个人业绩挂钩。公司另有股权激励（PDF 第 {pay[1]} 页）。[{pay[2]}]'
        f'董事会按年度考评高管，考评关系次年定薪、岗位及聘用，高管绩效奖金与当年公司经营业绩挂钩'
        f'（{executive[0]}年报 PDF 第 {executive[1]} 页）。[{executive[2]}]'
        f'公司在{benefits[0]}年可持续发展报告称，为全体员工足额缴纳五险一金并落实带薪年假等法定休假'
        f'（PDF 第 {benefits[1]} 页）。[{benefits[2]}]'
        f'{relief[0]}年社会责任报告记载，初创人员于{claim["year"]}年发起{claim["fund"]}。'
        f'该报告列示当时每年投入{claim["amount"]}万元用于基金运行，帮助遇到重大困难的员工及家属'
        f'（PDF 第 {relief[1]} 页）。[{relief[2]}]后续年度实际投入仍待核对。'
    )
    return section[:claim.start()] + revised + section[claim.end():]


def verified_employee_feedback_rewrite(section, finding, target, sources, indexed_ids, cutoff=''):
    """Verify the old survey observations against the current source-bound disclosure."""
    text = finding['text'].strip()
    old = _FEEDBACK_ORIGINAL.fullmatch(text) or re.fullmatch(_FEEDBACK_CHANNEL_BLOCK,text)
    if not old:
        return False
    revised = _employee_feedback_original(old[0],target,sources,indexed_ids,
                                          set(finding.get('evidence_ids',())),cutoff)
    return bool(revised and revised in section.split('\n\n'))

def align_people_source_scope(text, target, sources, *, survey_source_ids=()):
    """Bind workforce statements to the physical page that supports them."""
    missing_training = '报告未直接提供关于内部培训体系、导师制、轮岗机制等常规“人才培养”手段的具体描述'
    survey = _SATISFACTION.search(text)
    if survey and text[survey.end():].startswith('调查原件见'):
        survey = None
    training_context = re.search(
        r'本次依据主要为(?P<year>20\d{2})年年度报告中的股份支付章节[^\n]+?'
        + re.escape(missing_training), text)
    if not (survey or training_context):
        return text, []

    from .company_source_review import evidence_id

    cited = {eid.upper() for eid in cited_evidence_ids(text)}
    hosts = _issuer_hosts(sources, target)
    originals = {
        evidence_id(source): source for source in sources
        if evidence_id(source) in cited and management_issuer(source, target, hosts)
    }
    if survey:
        claim = re.compile(
            r'员工满意度调查得分为' + survey['score'] + '分[（(]' + survey['scale']
            + r'分[）)]，共计' + re.escape(survey['count'].replace(',', ''))
            + '名员工参与满意度调查')
        survey_originals=originals | {
            evidence_id(source): source for source in sources
            if evidence_id(source) in survey_source_ids and management_issuer(source,target,hosts)
        }
        for eid, source in survey_originals.items():
            pages = document_pages(source)
            cover = compact('\n'.join(page['text'] for page in pages if page['page'] <= 3))
            if not (survey['year'] in cover and compact(target) in cover and '可持续发展' in cover):
                continue
            found = next((p['page'] for p in pages if claim.search(compact(p['text']).replace(',', ''))), None)
            if found:
                locator = f'调查原件见{survey["year"]}年可持续发展报告 PDF 第 {found} 页。[{eid}]'
                text = text.replace(survey[0], survey[0]+locator, 1)
                break

    if training_context:
        year = training_context['year']
        for eid, source in originals.items():
            if compact(get(source, 'title')) != compact(target)+year+'年年度报告':
                continue
            for p in document_pages(source):
                body = compact(p['text'])
                if '三级培训培养体系' not in body or '训战结合' not in body:
                    continue
                updated = (f'同一年度报告的员工章节披露了三级培训培养体系和训战结合的培养方式'
                           f'（PDF 第 {p["page"]} 页）。[{eid}]股份支付章节未列导师制、轮岗的具体执行情况')
                return text.replace(missing_training, updated, 1), [
                    '已校正的旧句（把股份支付附注的范围当成整份年报，以正文为准）\n'+training_context[0]]
    return text, []


def annual_turnover_disclosure(target, sources, indexed_ids):
    """Recover the overall annual measure without calculating it from headcount."""
    from .company_source_review import evidence_id

    hosts = _issuer_hosts(sources, target)
    candidates = []
    for source in sources:
        eid = evidence_id(source)
        if eid not in indexed_ids or not management_issuer(source,target,hosts):
            continue
        pages = document_pages(source)
        if not pages or pages[0]['page'] != 1:
            continue
        opening = match_compact('\n'.join(page['text'] for page in pages if page['page']<=3))
        period = (re.search(r'报告(?:时间|期间)范围[:：]?(20\d{2})年1月1日至\1年12月31日',opening)
                  or re.search(r'(20\d{2})年(?:度)?(?:可持续发展|社会责任|ESG)报告',opening,re.I))
        if (not period or match_compact(target) not in opening
                or not re.search(r'可持续发展|社会责任|esg',opening,re.I)):
            continue
        for page in pages:
            rows=[row for row in table_metrics(page) if row['period']==period[1]+'年']
            new_hires={int(row['value'].replace(',','')) for row in rows
                       if row['metric'] in {'新招聘员工人数','其中：新招聘员工人数'}
                       and row['unit']=='人' and re.fullmatch(r'\d[\d,]*',row['value'])}
            for row in rows:
                if (row['metric']=='员工流失率' and re.fullmatch(r'\d+(?:\.\d+)?',row['value'])
                        and 0<=Decimal(row['value'])<=100):
                    candidates.append({**row,'evidence_id':eid, 'new_hires':next(iter(new_hires)) if len(new_hires)==1 else None})
    if not candidates:
        return None
    latest = max(row['period'] for row in candidates)
    latest_rows = [row for row in candidates if row['period']==latest]
    if len({Decimal(row['value']) for row in latest_rows}) != 1:
        return None
    hires={row['new_hires'] for row in latest_rows if row['new_hires'] is not None}
    selected=min(latest_rows,key=lambda row:(not (len(hires)==1 and row['new_hires'] in hires),row['evidence_id'],row['page']))
    return {**selected,'new_hires':selected['new_hires'] if len(hires)==1 else None}


def supplement_annual_turnover(section, target, sources, indexed_ids):
    heading = re.search(r'(?m)^### [^\n]*流失[^\n]*\n',section)
    if not heading:
        return section
    row = annual_turnover_disclosure(target,sources,indexed_ids)
    if not row:
        return section
    reported = row['value']+'%'
    subsection = re.split(r'(?m)^### ',section[heading.end():],maxsplit=1)[0]
    expected=(f'公司{row["period"]}度可持续发展资料披露的整体员工流失率为{reported}（PDF 第 {row["page"]} 页）。'
              f'[{row["evidence_id"]}]')
    hires = (f'同页列示当年新招聘员工{row["new_hires"]:,}人。' if row['new_hires'] is not None else '')
    hire_note = hires + '新招聘人数、期末员工净变化与离职人数需分别统计。' if hires else ''
    if any('员工流失率' in line and reported in line for line in subsection.splitlines()):
        if hires and expected in subsection and hires not in subsection:
            return section[:heading.end()]+section[heading.end():].replace(expected,expected+hire_note,1)
        return section
    text=(expected+hire_note+'分岗位流失、主动与被动离职及统计分母需另核。'
          '随后各报告期的期末人数变化按在职存量列示。')
    return section[:heading.end()]+'\n'+text+'\n'+section[heading.end():]


def add_prior_recruitment(section, target, sources, cutoff='', *, indexed_ids=None):
    """Add a dated prior-year recruitment count to a source-bound turnover paragraph."""
    from .company_diligence import exchange
    from .company_source_review import evidence_id

    line = re.search(
        r'(?m)^公司(?P<year>20\d{2})年度可持续发展资料披露的整体员工流失率为[\d.]+%'
        r'（PDF 第 \d+ 页）。\[(?P<current>E-[0-9A-F]{12})\]同页列示当年新招聘员工'
        r'(?P<hires>[\d,]+)人。(?=新招聘人数、期末员工净变化与离职人数需分别统计。)',
        section,
    )
    if not line:
        return section
    permitted = {evidence_id(s) for s in sources} if indexed_ids is None else indexed_ids
    turnover = annual_turnover_disclosure(target,sources,permitted & {line['current']})
    if (not turnover or turnover['period']!=line['year']+'年'
            or turnover['new_hires']!=int(line['hires'].replace(',',''))):
        return section
    year = str(int(line['year'])-1)
    if cutoff and cutoff < year+'-12-31':
        return section
    rows = set()
    for source in sources:
        sid = evidence_id(source)
        url = str(get(source,'url') or '')
        publication = re.search(r'/(20\d{2}-\d{2}-\d{2})/',url)
        pages = document_pages(source)
        if (sid not in permitted or not exchange(source) or not url.startswith('https://')
                or not publication or (cutoff and publication[1]>cutoff) or not pages):
            continue
        opening = match_compact('\n'.join(p['text'] for p in pages if p['page']<=3))
        period = re.search(rf'报告(?:时间|期间)范围[:：]?{year}年1月1日至{year}年12月31日',opening)
        if match_compact(target) not in opening or '可持续发展' not in opening or not period:
            continue
        for page in pages:
            if page.get('native_text_issue'):
                continue
            body = match_compact(page['text'])
            for count in re.findall(rf'{year}年[，,]公司共招聘新员工([\d,]+)人',body):
                rows.add((int(count.replace(',','')),page['page'],sid))
    if len(rows)!=1:
        return section
    count,page,sid = rows.pop()
    note = f'{year}年可持续发展报告列示当年招聘新员工{count:,}人（PDF 第 {page} 页）。[{sid}]'
    return section[:line.end()]+note+section[line.end():]

_FEE_COVERAGE='这反映了公司对上述核心岗位的激励覆盖现状，但不能直接等同于人员留存或流失数据。'
_FEE_BOUNDARY='这些金额只反映已确认的股份支付费用。激励覆盖人数、人员留存和离职情况须分别核对。'
_ARCHIVED_WORKFORCE='已归并的人员流失口径说明\n'
_UNDATED_RESEARCH_STAFF=re.compile(
    r'(?m)^(?P<lead>关于具体岗位结构，文中提及公司研发团队超过'
    r'(?P<threshold>[\d,]+)人，研发中心总部设在北京。)')


def has_undated_research_headcount(section):
    return bool(_UNDATED_RESEARCH_STAFF.search(section))


_RESEARCH_TEAM_TOTAL = re.compile(
    r'(?:此外，|在研发资源投入方面，截至相关披露期间，)公司研发团队规模超过(?P<floor>[\d,]+)人，'
    r'研发中心总部设在北京(?:，旨在通过与SAP、Oracle等国际厂商竞争来巩固核心技术与产品优势，'
    r'以应对激烈的市场竞争风险)?。'
)


def project_research_team_comparatives(section,target,sources,cutoff='',*,indexed_ids=None):
    """Bind an undated research staffing threshold to both annual rosters."""
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages

    claim=_RESEARCH_TEAM_TOTAL.search(section)
    if not claim:
        return section
    rows={}
    owner=match_compact(target)
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=re.search(re.escape(owner)+r'(20\d{2})年年度报告',match_compact(pages[1]))
        if not cover:
            continue
        for n,raw in pages.items():
            match=re.search(r'研发人员情况表.{0,80}?公司研发人员的数量([\d,]+)'
                            r'研发人员数量占公司总人数的比例[（(]%[）)]([\d.]+)',match_compact(raw))
            if match:
                rows.setdefault(cover[1],set()).add((*match.groups(),sid,n))
    years=sorted(rows)[-2:]
    if len(years)!=2 or int(years[1])-int(years[0])!=1:
        return section
    if any(len({row[:2] for row in rows[year]})!=1 for year in years):
        return section
    first,latest=(min(rows[year]) for year in years)
    baseline=int(claim['floor'].replace(',',''))
    if not int(first[0].replace(',',''))>baseline>=int(latest[0].replace(',','')):
        return section
    history=set()
    for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        for n,text in pages.items():
            if f'研发团队超过{claim["floor"]}人，研发中心总部设在北京' in text:
                history.add((sid,n))
    if len(history)!=1:
        return section
    original,page=history.pop()
    revised=''.join(f'{year}年末研发人员为{count}人，占公司总人数的{ratio}%（年报 PDF 第 {n} 页）。[{sid}]'
                    for year,(count,ratio,sid,n) in zip(years,(first,latest),strict=True))
    revised+=f'募集说明书列北京为研发中心总部（募集说明书 PDF 第 {page} 页）。[{original}]'
    return section[:claim.start()]+revised+section[claim.end():]


def align_research_headcount_period(section,target,sources,indexed_ids):
    """Tie historical research staffing to a dated filing and the newer annual count."""
    from .company_source_review import evidence_id

    found=_UNDATED_RESEARCH_STAFF.search(section)
    if not found:
        return section,[]
    target=match_compact(target)
    historical=set()
    annual=set()
    hosts=_issuer_hosts(sources,target)
    for source in sources:
        sid=evidence_id(source)
        if sid not in indexed_ids:
            continue
        title=match_compact(str(get(source,'title') or ''))
        if '科技创新债券募集说明书' in title:
            raw,origin=source_body(source)
            clean=match_compact(raw)
            if origin=='discovery_summary' or target not in clean:
                continue
            if f'研发团队超过{found["threshold"]}人，研发中心总部设在北京' not in clean:
                continue
            for record in re.finditer(r'(20\d{2})年12月31日，公司(?:的)?研发团队规模(?:已)?达([\d,]+)人',clean):
                count=int(record[2].replace(',',''))
                if count>int(found['threshold'].replace(',','')):
                    historical.add((record[1],count,sid))
        else:
            period=re.fullmatch(re.escape(target)+r'(20\d{2})年年度报告',title)
            if not period or not management_issuer(source,target,hosts):
                continue
            for page in document_pages(source):
                text=match_compact(page['text'])
                count=re.search(r'研发人员情况表.{0,80}?公司研发人员的数量([\d,]+)研发人员数量占公司总人数',text)
                if count:
                    annual.add((period[1],int(count[1].replace(',','')),sid,page['page']))
    if len({(year,count) for year,count,_ in historical})!=1 or not annual:
        return section,[]
    year,count,source=min(historical)
    latest=max(row[0] for row in annual)
    current=[row for row in annual if row[0]==latest]
    if latest<=year or len({row[1] for row in current})!=1:
        return section,[]
    _,new_count,new_source,page=min(current)
    new=(f'募集说明书披露，{year}年末研发团队为{count:,}人，研发中心总部设在北京。[{source}]'
         f'{latest}年年报披露，年末研发人员为{new_count:,}人（PDF 第 {page} 页）。[{new_source}]')
    end=section.find('\n',found.end())
    old=section[found.start():None if end==-1 else end]
    return section[:found.start()]+new+section[found.end():], [old]


def qualify_workforce_fee_inferences(section):
    archive=[]
    blocks=section.split('\n\n')
    for i,block in enumerate(blocks):
        if block.lstrip().startswith(('据原文披露','>','|','```')) or '股份支付费用' not in block:
            continue
        revised=block.replace(_FEE_COVERAGE,_FEE_BOUNDARY).replace(
            '**激励覆盖范围参考**：虽然缺乏直接的流失率计算数据，但','**分岗位股份支付费用**：')
        if revised!=block:
            archive.append(block)
            blocks[i]=revised
    return '\n\n'.join(blocks),archive


def consolidate_annual_share_payment_expense(section, target, sources, indexed_ids):
    """Separate issuer and subsidiary expenses using the annual report note."""
    from .company_source_review import evidence_id

    repeated = re.search(
        r'(?m)^\*[ \t]+\*\*岗位分布\*\*：股权激励覆盖[^\n]*?(20\d{2})年度([^\n]*?)合计([\d,]+)元。\n'
        r'\*\s+\*\*子公司激励\*\*：[^\n]+通常指合并报表口径下的分摊或独立核算部分[^\n]*',
        section,
    )
    if not repeated:
        return section, []
    year, details, total = repeated.groups()
    earlier = re.search(
        rf'(?m)^[^\n]*{year}年度公司以权益结算的股份支付费用总额为{re.escape(total)}元[^\n]*',
        section[:repeated.start()],
    )
    if not earlier or any(f'{amount}元' not in earlier[0] for amount in re.findall(r'\d[\d,]*', details)):
        return section, []

    witnesses = set()
    hosts = _issuer_hosts(sources, target)
    for source in sources:
        sid = evidence_id(source)
        title = match_compact(get(source, 'title'))
        if (sid not in indexed_ids or title != match_compact(f'{target}{year}年年度报告')
                or not management_issuer(source, target, hosts)):
            continue
        for page in document_pages(source):
            raw = match_compact(page['text'])
            amounts = re.search(
                r'本年本公司确认的股份支付费用为([\d,]+)元[，,]本公司之子公司确认的股份支付费用为([\d,]+)元',
                raw,
            )
            if amounts and f'合计{total}' in raw and '以权益结算的股份支付费用' in raw:
                if sum(int(amount.replace(',', '')) for amount in amounts.groups()) == int(total.replace(',', '')):
                    subsidiary_plan = bool(re.search(
                        r'子公司实行的限制性股票激励计划[，,]设定了以公司业绩考核以及个人绩效考核', raw,
                    ))
                    witnesses.add((*amounts.groups(), sid, page['page'], subsidiary_plan))
    if len({(issuer, subsidiaries, page, plan) for issuer, subsidiaries, _, page, plan in witnesses}) != 1:
        return section, []
    issuer, subsidiaries, sid, page, subsidiary_plan = min(
        witnesses, key=lambda witness: (f'[{witness[2]}]' not in earlier[0], witness[2]))
    replacement = (
        ('年报披露，子公司的限制性股票激励计划设有公司业绩和个人绩效考核。' if subsidiary_plan else '')
        + f'{year}年年报分别列示本公司确认股份支付费用{issuer}元、子公司确认{subsidiaries}元，'
        f'两项合计{total}元，与同页按授予对象类别列示的权益结算费用合计一致（PDF 第 {page} 页）。[{sid}]'
        '分岗位金额见本章“团队激励与人才结构现状”。'
    )
    return section[:repeated.start()] + replacement + section[repeated.end():], [repeated[0]]


def label_annual_share_payment_expense(section, target, sources, indexed_ids):
    """Bind role amounts to the proven annual period before the interim comparison."""
    from .company_source_review import evidence_id

    paragraph = re.search(
        r'(?m)^[^\n]*?(20\d{2})年度公司以权益结算的股份支付费用总额为([\d,]+)元[^\n]*?'
        r'(分岗位来看，[^。\n]+。)(?:这表明公司在激励资源分配上[^。\n]+。)?'
        r'(具体半年度数据如下表所示[：:])[^\n]*$', section,
    )
    if not paragraph:
        return section, []
    year, total, roles_sentence, _ = paragraph.groups()
    role_value = r'(研发|销售|实施|管理)人员(?:获得的股份支付费用最高)?[（(]([\d,]+)元[）)]'
    if not re.fullmatch(rf'分岗位来看，{role_value}，其次是{role_value}、{role_value}和{role_value}。', roles_sentence):
        return section, []
    roles = dict(re.findall(role_value, roles_sentence))
    if len(roles) != 4 or sum(int(value.replace(',', '')) for value in roles.values()) != int(total.replace(',', '')):
        return section, []

    witnesses = set()
    hosts = _issuer_hosts(sources, target)
    for source in sources:
        sid = evidence_id(source)
        if (sid not in indexed_ids or match_compact(get(source, 'title')) != match_compact(f'{target}{year}年年度报告')
                or not management_issuer(source, target, hosts)):
            continue
        for page in document_pages(source):
            raw = match_compact(page['text'])
            if ('以权益结算的股份支付费用' in raw and f'合计{total}' in raw
                    and all(f'{role}人员{amount}' in raw for role, amount in roles.items())):
                witnesses.add((sid, page['page']))
    if len({page for _, page in witnesses}) != 1:
        return section, []
    sid, page = min(witnesses, key=lambda witness: (f'[{witness[0]}]' not in section, witness[0]))
    role_amounts = '、'.join(f'{role}人员{value}元' for role, value in roles.items())
    replacement = (
        f'{year}年全年按授予对象类别确认的权益结算股份支付费用为{role_amounts}'
        f'（年报 PDF 第 {page} 页）。[{sid}]费用金额反映会计确认结果。'
        '各类岗位的获授人数和留任效果需另行核对。'
    )
    prefix = section[:paragraph.start(3)]
    period_claim = re.search(
        r'其中，本公司确认的费用为人民币(?P<parent>[\d,]+)元，子公司确认的费用为人民币(?P<child>[\d,]+)元。$',
        paragraph[0][:paragraph.start(3)-paragraph.start()])
    if period_claim:
        from .company_share_payments import verified_interim_fee_grid

        half = verified_interim_fee_grid(section, sources, target, indexed_ids, year)
        if not half:
            return section, []
        values, half_page, half_id = half
        parent, child = period_claim['parent'], period_claim['child']
        if sum(int(value.replace(',', '')) for value in (parent, child)) != values[-1][1]:
            return section, []
        exact = re.compile(rf'本公司确认的股份支付费用为人民币{parent}元[，,]'
                           rf'本公司之子公司确认的股份支付费用为人民币{child}元')
        if not any(exact.search(match_compact(row['text'])) for source in sources if evidence_id(source) == half_id
                   for row in document_pages(source) if row['page'] == half_page):
            return section, []
        prefix = (prefix[:-len(period_claim[0])] + f'{year}年半年度报告另列母公司确认{parent}元、'
                  f'子公司确认{child}元，两项为半年度口径。[{half_id}]')
    updated = prefix + ' ' + replacement + ' ' + section[paragraph.start(4):]
    return updated, [paragraph[0]]


def consolidate_turnover_disclosures(section,target,sources,indexed_ids):
    """Bring comparable headcounts forward and retain the original grid and its limits."""
    from .company_share_payments import checked_share_payment_grids

    heading=re.search(r'(?m)^### [^\n]*核心岗位[^\n]*流失[^\n]*\n',section)
    if not heading:
        return section,[]
    end=re.search(r'(?m)^### ',section[heading.end():])
    finish=heading.end()+end.start() if end else len(section)
    body=section[heading.end():finish]
    periods=re.search(r'(?m)^\*\*在职人数变化\*\*\n\n'
                      r'\| 披露时点 \| 公司员工总数 \| 较20\d{2}年初净变动 \| 原件 \|\n(?:\|[^\n]+\|\n?)+',body)
    if not periods:
        return section,[]
    row=annual_turnover_disclosure(target,sources,indexed_ids)
    if not row:
        return section,[]
    lead=re.match(r'\s*公司'+re.escape(row['period'])+r'度可持续发展资料披露的整体员工流失率为'
                  +re.escape(row['value'])+r'%（PDF 第 '+str(row['page'])+r' 页）。\['
                  +re.escape(row['evidence_id'])+r'\][^\n]*\n\n',body)
    if not lead:
        return section,[]
    if lead.end()<periods.start():
        body=body[:lead.end()]+periods[0].rstrip()+'\n\n'+body[lead.end():periods.start()]+body[periods.end():].lstrip('\n')

    limits=re.search(
        r'(?m)^\*\*资料局限与口径说明：\*\*\n'
        r'1\. \*\*非直接流失率数据\*\*：上述“失效”数据仅反映股权激励权益的变动情况，并非公司官方披露的员工人数流失率或离职人数。无法据此计算具体的分岗位人员流失百分比。\n'
        r'2\. \*\*缺失分母与公式\*\*：原文未提供各岗位期初/期末在职员工总数，也未提供人员流失率的计算公式及分母定义，因此无法进行量化的人均流失分析。\n'
        r'3\. \*\*期间界定\*\*：数据所属期间为(?P<period>(?P<year>20\d{2})年1月1日至(?P=year)年6月30日)（基于(?P=year)年半年度报告）。\n'
        r'4\. \*\*原因未明确\*\*：(?P<reason>[^\n]+)\n\n(?P<cite>\[E-[0-9A-F]{12}\])(?=\n|$)',body)
    note=re.search(r'(?m)^表中“—”表示原表该单元格留空。股份支付原表（PDF 第 \d+ 页）。'
                   r'\[(E-[0-9A-F]{12})\]权益工具失效数不能用于计算员工离职人数或流失率。$',body)
    archive=[]
    if limits and note and note.end()<limits.start():
        _,checks=checked_share_payment_grids(body,sources,target,indexed_ids)
        if (len(checks)==1 and checks[0]['status']=='passed' and checks[0]['source']==note[1]
                and checks[0]['period'].startswith(limits['year'])):
            summary=(f'统计期间为{limits["period"]}。分岗位期初、期末在职人数及流失率分母和公式仍待核对。'
                     f'{limits["reason"]}{limits["cite"]}')
            archive.append(_ARCHIVED_WORKFORCE+limits[0])
            body=(body[:note.end()]+summary+body[note.end():limits.start()]
                  +body[limits.end():].lstrip('\n'))
    return section[:heading.end()]+body+section[finish:],archive


def reference_employee_survey(section, people_section, target, sources, indexed_ids):
    """Keep the governance interpretation while pointing to the verified workforce detail."""
    survey=_SATISFACTION.search(people_section)
    if not survey or not indexed_ids:
        return section,[]
    verified,_=align_people_source_scope(survey[0],target,sources,survey_source_ids=indexed_ids)
    locator=re.search(r'调查原件见[^。]+。\[(E-[0-9A-F]{12})\]',verified)
    if not locator or locator[1] not in indexed_ids:
        return section,[]
    year,score,scale,count=(re.escape(survey[name]) for name in ('year','score','scale','count'))
    short=re.compile(year+r'年员工满意度调查得分为'+score+r'分（'+count+r'人参与）')
    long=re.compile(r'公司定期开展员工满意度调查，'+year+r'年得分为'+score+
                    r'分（满分'+scale+r'分），共有'+count+r'名员工参与[ \t]*。')
    archive=[]
    blocks=section.split('\n\n')
    for index,before in enumerate(blocks):
        if before.lstrip().startswith(('据原文披露','>','|','!','<','`')):
            continue
        after=short.sub(year+'年员工满意度调查结果见第8章',before)
        after=long.sub('公司定期开展员工满意度调查，结果见第8章。',after)
        if '调查结果见第8章' in after or '员工满意度调查，结果见第8章' in after:
            boundary='本次调查记录了参与员工的反馈，缺少同口径比较，暂无法判断满意度变化'
            after=after.replace(survey['score']+'分的满意度得分提示仍存在改进空间',boundary)
            after=after.replace('调查结果提示员工满意度仍有改进空间',boundary)
        if before!=after:
            archive.append(before)
            blocks[index]=after
    return '\n\n'.join(blocks),archive


def note_leadership_training_overlap(section,target,sources,indexed_ids):
    """Two counts from separate descriptions do not establish distinct participants."""
    from .company_source_review import evidence_id

    table=re.search(r'(?m)^\| 培养/储备项目 \| 对象/范围 \| 关键数据/成果 \| 状态 \|\n(?:\|[^\n]+\|\n?)+',section)
    if not table or '领导力工作坊/课程' not in table[0] or '“启航计划”' not in table[0]:
        return section
    if any(note in section for note in ('两处披露未说明人数是否重叠',
                                       '这个人数与上表工作坊覆盖人数的重叠范围未披露')):
        return section
    hosts=_issuer_hosts(sources,target)
    for source in sources:
        eid=evidence_id(source)
        if eid not in indexed_ids or f'[{eid}]' not in section or not management_issuer(source,target,hosts):
            continue
        for page in document_pages(source):
            raw=match_compact(page['text'])
            coverage=re.search(r'覆盖中高层[、及和]基层(\d+)余位人员',raw)
            workshops=re.search(r'面向中高层干部开设领导力工作坊和领导力课程[，,]覆盖干部(\d+)\+人',raw)
            junior=re.search(r'赋能(\d+)位新任基层干部',raw)
            if not (coverage and workshops and junior):
                continue
            if f'{workshops[1]}+人' not in table[0] or f'{junior[1]}位基层干部' not in table[0]:
                continue
            note=(f'报告另列多项领导力项目合计覆盖中高层及基层{coverage[1]}余位。'
                  f'两处披露未说明人数是否重叠，表内工作坊与“启航计划”人数也不相加'
                  f'（可持续发展报告 PDF 第 {page["page"]} 页）。[{eid}]')
            point=table.end()
            existing_note=re.match(r'\n+(?:\*注：[^\n]+\n+)?\['+re.escape(eid)+r'\](?=\n|$)',
                                   section[point:])
            if existing_note:
                point+=existing_note.end()
            return section[:point].rstrip('\n')+'\n\n'+note+'\n\n'+section[point:].lstrip('\n')
    return section


_LEADERSHIP_RECAP = re.compile(
    r'(?m)^(?P<issuer>[^。\n]{2,45})在人才梯队建设方面，针对中高层干部实施了系统化的领导力培养项目。'
    r'根据(?P<year>20\d{2})年可持续发展（ESG）报告披露，公司面向中高层干部开设领导力工作坊和领导力课程，'
    r'覆盖干部人数超过(?P<count>\d+)人，旨在解决领导力与管理能力提升的共性问题。'
    r'此外，公司通过“优才专项”及各专业序列梯队建设项目，加速高潜人才成长，确保关键岗位具备充足后备力量，'
    r'以应对核心骨干非预期离职带来的业务连续性风险。\n\n'
)


def remove_duplicate_leadership_recap(section, target, sources, indexed_ids):
    """Keep source-backed leadership counts in the comparison table and retain their limits."""
    from .company_source_review import evidence_id

    recap = _LEADERSHIP_RECAP.search(section)
    if not recap or recap['issuer'] != target:
        return section, []
    start=section.rfind('### 人才储备、培养与梯队建设',0,recap.start())
    if start<0 or re.search(r'(?m)^### ',section[start+4:recap.start()]):
        return section,[]
    finish=re.search(r'(?m)^### ',section[recap.end():])
    body=section[recap.end():recap.end()+finish.start()] if finish else section[recap.end():]
    if not all(term in body for term in (
        '领导力工作坊/课程 | 中高层干部 | 覆盖'+recap['count']+'+人',
        '客户经营机构后备总经理', '海外关键岗位', '已完成',
        '这个人数与上表工作坊覆盖人数的重叠范围未披露',
    )):
        return section,[]
    hosts=_issuer_hosts(sources,target)
    confirmed=set()
    for source in sources:
        sid=evidence_id(source)
        if sid not in indexed_ids or not management_issuer(source,target,hosts):
            continue
        pages=document_pages(source)
        cover=''.join(match_compact(p['text']) for p in pages if p['page']<=2)
        year=recap['year']
        if (year+'年可持续发展' not in cover
                and f'报告时间范围：{year}年1月1日至{year}年12月31日' not in cover):
            continue
        for page in pages:
            raw=match_compact(page['text'])
            count=recap['count']
            if (not page.get('native_text_issue') and '客户经营机构后备总经理训练营' in raw
                    and re.search(rf'面向中高层干部开设领导力工作坊和领导力课程[，,]覆盖干部{count}\+人',raw)
                    and re.search(rf'覆盖中高层[、及和]基层{count}余位人员',raw)
                    and f'（可持续发展报告 PDF 第 {page["page"]} 页）。[{sid}]' in body):
                confirmed.add((sid,page['page']))
    if len(confirmed)!=1:
        return section,[]
    return section[:recap.start()]+section[recap.end():],[recap[0].strip()]


def verified_duplicate_leadership_recap(section,finding,target,sources,indexed_ids):
    removed,separator,retained=finding['text'].strip().partition('\n\n')
    if not separator or section.count(retained)!=1 or removed in section:
        return False
    candidate=section.replace(retained,removed+'\n\n'+retained,1)
    restored,archive=remove_duplicate_leadership_recap(candidate,target,sources,indexed_ids)
    return restored==section and archive==[removed]


def consolidate_young_manager_training(section, target, sources, indexed_ids):
    """Keep one source-backed account of the training camp and preserve other programmes."""
    from .company_source_review import evidence_id

    first = re.search(
        r'(?m)^为推进干部年轻化、激发队伍活力并搭建基于业务发展的干部人才梯队，[^。\n]+。'
        r'具体措施包括举办青年干部训练营，采用[“"]?721原则[”"]?(?:（(?:即)?70%实践、20%辅导、10%培训）)?'
        r'、线上线下结合、授课辅导及实践复盘[^。\n]+。$', section,
    )
    repeat = re.search(
        r'(?m)^(?P<other>此外，公司还针对预备干部、后备分公司总经理、现任总经理等特定岗位开展专项培养。)'
        r'为激发队伍活力，公司制定了相关制度建立青年干部培养体系，举办青年干部训练营，'
        r'采用[“"]?721原则[”"]?(?:（(?:即)?70%实践、20%辅导、10%培训）)?及线上线下结合的方式进行全方位培养。$', section,
    )
    if not first or not repeat or first.end() >= repeat.start():
        return section, []
    context = section[first.end():repeat.start()]
    period = re.search(r'(20\d{2})年度(?:企业)?社会责任报告', context)
    if not period:
        return section, []

    verified = set()
    formula = '70%实践、20%辅导、10%培训'
    year = period[1]
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or f'[{sid}]' not in context or source_body(source)[1] == 'discovery_summary':
            continue
        pages = document_pages(source)
        if not pages or pages[0]['page'] != 1:
            continue
        cover = match_compact(pages[0]['text'])
        if match_compact(target) not in cover or not re.search(fr'{year}年度(?:企业)?社会责任报告', cover):
            continue
        for page in pages:
            raw = match_compact(page['text'])
            if (re.search(r'青年干部训练营[,，]采用721原则、线上线下、授课辅导、实践复盘', raw)
                    and '预备干部、新任干部、后备分公司总经理、新任总裁、现任总经理等培养项目' in raw):
                verified.add((sid, page['page'], formula in raw))
    if len(verified) != 1:
        return section, []
    sid, page, has_formula = verified.pop()
    rule = '“721原则”' + (f'（{formula}）' if has_formula else '')
    cite = f'（社会责任报告 PDF 第 {page} 页）。[{sid}]'
    lead = (f'{year}年度公司为推进干部年轻化举办青年干部训练营，采用{rule}，'
            f'结合线上线下学习、授课辅导和实践复盘培养青年干部{cite}')
    detail = repeat['other'].removesuffix('。') + cite
    result = section[:first.start()] + lead + context + detail + section[repeat.end():]
    return result, [first[0], repeat[0]]


def replayed_young_manager_training_lines(section, archived, target, sources, indexed_ids):
    """Recognize both changed lines only when the original-backed projection reproduces them."""
    old_leads = [block for block in dict.fromkeys(archived)
                 if '\n' not in block and block.startswith('为推进干部年轻化、激发队伍活力')]
    old_details = [block for block in dict.fromkeys(archived)
                   if '\n' not in block and block.startswith('此外，公司还针对预备干部、后备分公司总经理')]
    new_leads = re.findall(r'(?m)^20\d{2}年度公司为推进干部年轻化举办青年干部训练营[^\n]*$', section)
    new_details = re.findall(r'(?m)^此外，公司还针对预备干部、后备分公司总经理[^\n]*社会责任报告 PDF 第 [^\n]*$', section)
    if any(len(lines) != 1 for lines in (old_leads, old_details, new_leads, new_details)):
        return {}
    updates = {old_leads[0]: new_leads[0], old_details[0]: new_details[0]}
    restored = section
    for before, after in updates.items():
        restored = restored.replace(after, before, 1)
    projected, previous = consolidate_young_manager_training(restored, target, sources, indexed_ids)
    return updates if projected == section and previous == list(updates) else {}


def highlight_annual_turnover(section, target, sources, indexed_ids):
    """Carry the original reported turnover into the chapter summary with its own period."""
    body, marker, summary = section.rpartition('\n### 本章小结\n')
    if not marker or '流失率' in summary:
        return section
    row = annual_turnover_disclosure(target, sources, indexed_ids)
    if not row:
        return section
    rate = row['value'] + '%'
    sid = row['evidence_id']
    if not any(rate in line and f'[{sid}]' in line and '员工流失率' in line
               for line in body.splitlines()):
        return section
    sentence = (f'{row["period"]}度公司披露的整体员工流失率为{rate}'
                f'（可持续发展资料 PDF 第 {row["page"]} 页）。[{sid}]')
    return body + marker + '\n' + sentence + '\n\n' + summary.lstrip('\n')


def _issuer_annual_people_pages(source, target, year):
    """Use original pages, including consecutive printed page markers in older filings."""
    pages = document_pages(source)
    if not pages:
        host = urlparse(str(get(source, 'url') or '')).hostname
        metadata = get(source, 'source_metadata') or {}
        if host != 'static.cninfo.com.cn' or metadata.get('identity_status') != 'accepted':
            return []
        raw, kind = source_body(source)
        front = match_compact(raw[:800])
        if kind == 'discovery_summary' or match_compact(target) not in front or f'{year}年年度报告' not in front:
            return []
        markers = list(re.finditer(r'(?m)^[ \t]*(\d+)[ \t]*/[ \t]*(\d+)[ \t]*\r?$', raw))
        if not markers or markers[0].start() > 250:
            return []
        total = markers[0][2]
        numbers = [int(m[1]) for m in markers]
        if numbers[0] != 1 or numbers[-1] != int(total) or numbers != sorted(set(numbers)) or any(
            m[2] != total for m in markers
        ):
            return []
        pages = [
            {'page': int(marker[1]), 'text': raw[marker.end():markers[i + 1].start() if i + 1 < len(markers) else len(raw)]}
            for i, marker in enumerate(markers)
            if i + 1 == len(markers) or numbers[i + 1] == numbers[i] + 1
        ]
    cover = match_compact(pages[0]['text']) if pages[0]['page'] == 1 else ''
    return pages if match_compact(target) in cover and f'{year}年年度报告' in cover else []


def supplement_historical_workforce(section, target, sources, indexed_ids):
    """Show the preceding annual headcount only after matching the original population."""
    from .company_source_review import evidence_id

    lead = re.search(r'(?m)^在整体人员规模方面，(?P<first>20\d{2})年末至20\d{2}年末，发行人人员数量分别为', section)
    if not lead:
        return section
    year = str(int(lead['first']) - 1)
    if f'{year}年末母公司及主要子公司' in section:
        return section
    hosts = _issuer_hosts(sources, target)
    found = set()
    digits = r'(\d[\d,]*)(?![\d,])'
    table = re.compile(
        r'报告期末母公司和主要子公司的员工情况.{0,90}?母公司在职员工的数量'+digits
        + r'主要子公司在职员工的数量'+digits+r'在职员工的数量合计'+digits)
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or (document_pages(source) and not management_issuer(source, target, hosts)):
            continue
        for page in _issuer_annual_people_pages(source, target, year):
            raw = match_compact(page['text']).replace('|', '')
            match = table.search(raw)
            if match:
                parent, sub, total = [int(value.replace(',', '')) for value in match.groups()]
                if parent and sub and parent + sub == total:
                    found.add((total, page['page'], sid))
    if len(found) != 1:
        return section
    total, page, sid = found.pop()
    note = (f'{year}年末母公司及主要子公司在职员工合计{total:,}人（{year}年年报第 {page} 页）。[{sid}]'
            '该数据为期末在职存量。')
    return section[:lead.start()] + note + '\n\n' + section[lead.start():]


def distinguish_annual_training_amounts(section, target, sources, indexed_ids):
    """Label a broad annual report amount and a later ESG metric without asserting a trend."""
    from .company_source_review import evidence_id

    heading = re.search(r'(?m)^\*\*(20\d{2})年培训概况\*\*$', section)
    if not heading or '两份报告未说明培训费用项目是否一致' in section:
        return section
    year = heading[1]
    earlier = str(int(year) - 1)
    caption = re.search(r'(?m)^来源：公司可持续发展报告，PDF 第 (\d+) 页。\[(E-[0-9A-F]{12})\][^\n]*$', section[heading.end():])
    if not caption:
        return section
    tail = section[heading.end():]
    amount = re.search(r'(?m)^\| 员工培训支出金额 \| ([\d,.]+)万元 \|$', tail[:caption.start()])
    if not amount or caption[2] not in indexed_ids:
        return section
    exact_recent = False
    historical = set()
    hosts = _issuer_hosts(sources, target)
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or not management_issuer(source, target, hosts):
            continue
        if sid == caption[2]:
            for page in document_pages(source):
                if page['page'] != int(caption[1]):
                    continue
                raw = match_compact(page['text']).replace('|', '')
                exact_recent |= (year+'年' in raw and '员工培训支出金额万元'+amount[1] in raw)
        for page in _issuer_annual_people_pages(source, target, earlier):
            raw = match_compact(page['text'])
            if '投入数千万用于员工的培训与培养' in raw:
                historical.add((page['page'], sid))
    if not exact_recent or len(historical) != 1:
        return section
    page, sid = historical.pop()
    note = (f'{earlier}年年报称投入“数千万”用于员工培训与培养（PDF 第 {page} 页）。[{sid}]'
            f'{year}年可持续发展报告的表内指标为“员工培训支出金额”。[{caption[2]}]'
            '两份报告未说明培训费用项目是否一致，金额暂不作同比。')
    at = heading.end() + caption.end()
    return section[:at] + '\n\n' + note + section[at:]


def _reconcile_esg_benefits(section, year, candidates):
    """Reuse the more detailed paragraph when it cites the same ESG disclosures."""
    heading = '### '+HEADINGS[1]+'\n\n'
    if not candidates or heading not in section:
        return section
    start = section.index(heading)+len(heading)
    next_heading = section.find('\n### ',start)
    end = len(section) if next_heading == -1 else next_heading
    body = section[start:end]

    def summary(sid, benefits_page, care_page):
        return (
            f'**福利与员工关怀（公司披露）**。{year}年可持续发展报告列出五项社会保险、住房公积金'
            f'及带薪休假安排（PDF 第 {benefits_page} 页）。[{sid}]'
            f'员工关怀另列意外险、重大疾病保障及年度健康体检（PDF 第 {care_page} 页）。[{sid}]'
            '各岗位的薪酬档位和奖金标准仍待取得内部制度。'
        )

    def detailed(sid, benefits_page, care_page):
        return (
            '公司披露为员工缴纳养老保险、医疗保险、失业保险、工伤保险、生育保险及住房公积金，落实带薪年假等法定休假'
            f'（可持续发展报告 PDF 第 {benefits_page} 页）。[{sid}]'
            f'员工关怀项目包括意外险、重大疾病保障、年度健康体检（PDF 第 {care_page} 页）。[{sid}]'
            '各岗位薪酬档位和奖金标准待查内部制度。'
        )

    paragraphs = body.split('\n\n')
    if any(detailed(*proof) in paragraphs for proof in candidates):
        summaries = {summary(*proof) for proof in candidates}
        body = '\n\n'.join(p for p in paragraphs if p not in summaries)
    elif '福利与员工关怀（公司披露）' not in body:
        body = summary(*candidates[0])+'\n\n'+body
    return section[:start]+body+section[end:]


def supplement_people_esg_scope(section, target, sources, indexed_ids):
    """Keep annual training, year-end headcount and employee feedback in their own scopes."""
    from .company_source_review import evidence_id

    year_match = re.search(r'(?m)^\*\*(20\d{2})年培训概况\*\*$',section)
    if not year_match:
        return section
    year = year_match[1]
    survey = _SATISFACTION.search(section)
    survey_pattern = None
    if survey and survey['year']==year:
        survey_pattern = re.compile(
            rf'员工满意度调查得分为{survey["score"]}分[（(]{survey["scale"]}分[）)]，共计'
            + re.escape(survey['count'].replace(',','')) + r'名员工参与满意度调查',
        )
    hosts = _issuer_hosts(sources,target)
    benefits_candidates = []
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or not management_issuer(source,target,hosts):
            continue
        pages = document_pages(source)
        cover = match_compact('\n'.join(page['text'] for page in pages if page['page']<=3))
        if (match_compact(target) not in cover or '可持续发展' not in cover or not re.search(
            rf'报告(?:时间|期间)范围[:：]?{year}年1月1日至{year}年12月31日|{year}年(?:度)?可持续发展(?:\(esg\)|（esg）)?报告',
            cover,
        )):
            continue
        found = {}
        for page in pages:
            raw = match_compact(page['text'])
            if all(anchor in raw for anchor in (
                '养老保险、医疗保险、失业保险、工伤保险、生育保险', '住房公积金', '带薪年假',
            )):
                found['benefits'] = page['page']
            if all(anchor in raw for anchor in ('员工关怀','意外险、重大疾病保障、年度健康体检')):
                found['care'] = page['page']
            if survey_pattern and survey_pattern.search(re.sub(r'(?<=\d)[,，](?=\d)','',raw)):
                found['survey'] = page['page']
            if ('员工培训覆盖人数' in raw or '员工多元化' in raw) and year+'年' in raw:
                for row in table_metrics(page):
                    if row['period']==year+'年' and row['metric'] in {'员工总人数','员工培训覆盖人数','员工培训覆盖率'}:
                        found.setdefault(row['metric'],set()).add((row['value'],page['page']))
        if {'benefits','care'} <= found.keys():
            benefits_candidates.append((sid,found['benefits'],found['care']))
        if 'survey' in found:
            locator = re.search(
                rf'调查原件见{year}年可持续发展报告 PDF 第 {found["survey"]} 页。\[E-[0-9A-F]{{12}}\]',section,
            )
            if locator:
                note = ('这项披露提供满意度总分和参与人数。若公开资料中仍未取得问卷覆盖范围、分项得分和定性反馈，'
                        '后续访谈可核对这些信息，以判断哪些体验维度的反馈有差异。')
                tail = section[locator.end():]
                if not tail.startswith((note,_FEEDBACK_SCOPE_NOTE,_FEEDBACK_SCOPE_LEGACY)):
                    tail = tail.removeprefix('问卷发放范围、分项结果和开放题反馈仍待核对。')
                    section = section[:locator.end()] + note + tail
        keys = ('员工总人数','员工培训覆盖人数','员工培训覆盖率')
        if '培训覆盖率的统计分母仍待核对' in section or not all(len(found.get(key,()))==1 for key in keys):
            continue
        (headcount, head_page), (participants, training_page), (rate, _) = (next(iter(found[key])) for key in keys)
        caption = '年度培训覆盖人数与下文的 BIP 单项考试参加人数按各自口径列示。'
        if (all(re.fullmatch(r'\d+(?:,\d{3})*',value) for value in (participants,headcount))
                and f'| 员工培训覆盖人数 | {participants}人 |' in section and f'| 员工培训覆盖率 | {rate}% |' in section
                and int(participants.replace(',',''))>int(headcount.replace(',',''))):
            section = section.replace(caption,caption+
                f'同份报告列示年度覆盖{participants}人（PDF 第 {training_page} 页）和员工总人数{headcount}人'
                f'（PDF 第 {head_page} 页）。[{sid}]培训覆盖率的统计分母仍待核对。',1)
    return _reconcile_esg_benefits(section,year,benefits_candidates)


def project_training_indicators(text, target, sources):
    """Show a recent training scorecard once using the original ESG table."""
    heading = '### '+HEADINGS[2]
    if heading not in text:
        return text, []
    section_start = text.index(heading)+len(heading)
    following = re.search(r'(?m)^### ',text[section_start:])
    end = section_start+following.start() if following else len(text)
    section = text[section_start:end]
    recap = re.search(
        r'同期ESG报告披露，(?P<year>20\d{2})年共开展员工培训(?P<times>[0-9,]+)次，'
        r'覆盖(?P<people>[0-9,]+)人，覆盖率(?P<rate>[0-9.]+)%，人均培训(?P<hours>[0-9.]+)小时；'
        r'以上为ESG报告的年度培训指标，前述BIP考试参加人数为单项学习数据。'
        r'(?P<tail>[^\n]*?)\[(?P<eid>E-[0-9A-F]{12})\]', section)
    if not recap:
        return text, []

    from .company_source_review import evidence_id

    source = next((s for s in sources if evidence_id(s)==recap['eid']),None)
    if source is None or not management_issuer(source,target,_issuer_hosts(sources,target)):
        return text, []
    labels = ('员工培训次数','员工培训覆盖人数','员工培训覆盖率','员工人均培训时长','员工培训支出金额')
    expected = dict(zip(labels,(recap['times'],recap['people'],recap['rate'],recap['hours'])))
    for page in document_pages(source):
        rows = [row for row in table_metrics(page) if row['metric'] in labels and row['period']==recap['year']+'年']
        by_metric = {row['metric']:row for row in rows}
        if len(rows)!=len(labels) or set(by_metric)!=set(labels):
            continue
        if any(float(by_metric[label]['value'].replace(',',''))!=float(value.replace(',',''))
               for label,value in expected.items()):
            continue
        table = '\n'.join(_table(['培训指标','原表数据'],[
            [label,by_metric[label]['value']+by_metric[label]['unit']]
            for label in labels]))
        scorecard = (f'**{recap["year"]}年培训概况**\n\n'+table
                     +f'\n\n来源：公司可持续发展报告，PDF 第 {page["page"]} 页。[{recap["eid"]}]'
                     + '年度培训覆盖人数与下文的 BIP 单项考试参加人数按各自口径列示。')
        shorter = '年度培训指标见上表。'+recap['tail']+f'[{recap["eid"]}]'
        section = section[:recap.start()]+shorter+section[recap.end():]
        previous = [recap[0]]
        legacy = re.search(
            r'公司年度投入数千万用于员工培训，采取“训战结合、以考促学”的方式分序列分层开展培训。'
            r'据(?P<year>20\d{2})年度社会责任报告披露，[^\n]+\n\n'
            r'[^\n]*\n\n\[(?P<eid>E-[0-9A-F]{12})\]', section)
        if legacy:
            for historical in sources:
                if evidence_id(historical)!=legacy['eid']:
                    continue
                pages = document_pages(historical)
                cover = pages[0]['text'] if pages and pages[0]['page']==1 else ''
                validation = (get(historical,'source_metadata') or {}).get('entity_validation')
                if (validation in {'rejected','ambiguous','related_entity_context'}
                        or not issuer_anchor(cover,target).get('standalone')
                        or legacy['year']+'年度' not in compact(cover) or '社会责任报告' not in compact(cover)):
                    continue
                for original in pages:
                    body = compact(original['text'])
                    if '数千万用于公司员工的培训与培养' not in body or '在线考试达到' not in body:
                        continue
                    original_claim = '公司年度投入数千万用于员工培训'
                    historical_claim = (f'{legacy["year"]}年度社会责任报告记载，当时每年用于员工培训与培养的投入为数千万元'
                                        f'（PDF 第 {original["page"]} 页）。[{legacy["eid"]}]当时公司')
                    section = section.replace(original_claim+'，',historical_claim,1)
                    previous.append('历史支出口径校正前的段落（以正文和原件时点为准）\n'+legacy[0].splitlines()[0])
                    break
                break
        return text[:section_start]+'\n\n'+scorecard+section+text[end:], previous
    return text, []


def _metric_block(raw,years,page,*,view=None,offset=0):
    order=sorted(range(len(years)),key=lambda i:years[i]);new=order[-1];old=order[-2] if len(order)>1 else None
    view=view or OriginalTextView(raw)
    rows=[]
    for metric,(kind,unit) in METRICS.items():
        label=r'\s*(?:\n\s*\d{1,3}\s*\n)?\s*'.join(map(re.escape,metric))
        units=MONEY if unit=='金额' else r'(?:千人|万人|人)' if unit=='人' and kind=='workforce' else re.escape(unit)
        # A wrapped superscript is a note ID, not the first data cell.
        pattern=r'(?m)^\s*(?P<label>'+label+r')\s*(?:\n\s*\d{1,3}\s*)?(?P<unit>'+units+r')\s+'+r'\s+'.join('('+VALUE+')' for _ in years)+r'[ \t]*$'
        for m in re.finditer(pattern,raw):
            values=list(m.groups()[2:])
            if values[new] in {'/','—','-'}:continue
            source_label=view.quote(offset+m.start('label'),offset+m.end('label')).strip()
            fact=source_label+'：'+years[new]+'年'+values[new]+m['unit']
            if old is not None:fact+='；'+years[old]+'年'+values[old]+m['unit']
            record={'kind':kind,'metric':metric,'source_metric':source_label,'value':values[new],
                    'previous_value':values[old] if old is not None else '—',
                    'period':years[new]+'年','previous_period':years[old]+'年' if old is not None else '', 'unit':m['unit'],
                    'page':page,'fact':fact,'evidence_quote':view.quote(offset+m.start(),offset+m.end()).strip(),
                    'mode':'公司披露原表，未作为独立员工调查'}
            if m['unit'] in {'千人','万人'}:record['population_note']='保留原表'+m['unit']+'单位，不推定精确人数或据此与年报人数作差'
            rows.append(record)
    return rows


def formula_notes(page):
    raw=str(page.get('text') or '')
    lines=[]
    for line in raw.splitlines():
        if re.search(r'流失率\s*[=＝]|流失率.*计算公式|计算公式.*流失率|各类别.*(?:受训|培训).*占比.*[=＝]|类别.*培训覆盖率\s*[=＝]|受训员工占比\s*[=＝]|受训(?:员工|雇员)比例计算公式',OriginalTextView(line).text):
            lines.append(_prose(line).strip())
    return lines


def source_notes(pages):
    notes=[]
    for p in pages:
        for line in str(p['text']).splitlines():
            if re.search(r'涵盖员工[（(]|不适用.*公司法|申诉系统新增|培训总支出下降的原因|培训数据为|未含部分线下|应以简体中文版本为准',match_compact(line)):
                notes.append({'page':p['page'],'text':_prose(line)})
    return notes


def practice_topic(text):
    for topic,pattern in [('postdoctoral',r'博士后'),('new_employee',r'新员工|应届生|入职培训'),
                          ('leadership',r'管理人才|领导力|班组长|干部培养'),('skills',r'技能人才|师带徒|技能认证'),
                          ('communication',r'员工沟通|HR面对面|申诉渠道|反馈机制'),('inclusion',r'反歧视|反骚扰'),
                          ('career_path',r'晋升机制|人才发展通道|晋升通道')]:
        if re.search(pattern,text):return topic
    return 'general'


def policy_rows(pages,period,target=''):
    rows=[]
    for page in pages:
        view=OriginalTextView(page['text'])
        found=_policy_rows([{**page,'text':view.text}],period,match_text(target))
        for row in found:
            if view.text!=view.original:
                pattern=r'\s*'.join(map(re.escape,re.sub(r'\s+','',row['evidence_quote'])))
                match=re.search(pattern,view.text)
                if not match:continue
                original=view.quote(match.start(),match.end())
                row.update(fact=_prose(original),evidence_quote=original)
            rows.append(row)
    return rows


def _policy_rows(pages,period,target=''):
    rows=[]
    short=re.sub(r'(?:股份有限公司|有限责任公司|有限公司)$','',target)
    for page in pages:
        text=re.sub(r'(?m)^\d*\s*20\d{2}[^\n]{0,100}(?:报告|Report)\s*$','',page['text'])
        text=re.sub(r'(?m)^开篇[^\n]*鉴证声明\s*$','',text)
        for raw in re.split(r'(?<=[。；])',text):
            quote=_prose(raw)
            if not 25<=len(quote)<=650:continue
            if re.search(r'若未遵守|可能使.{0,120}(?:罚款|处罚)|被处以.{0,80}(?:罚款|处罚)|承担责任或受到处罚',quote):continue
            if re.search(r'(?:为其提供|向其支付|该等人士|上述人员)',quote):continue
            if re.search(r'会计期间|会计政策|计入当期损益|确认为负债|摊销|预计负债|包括短期薪酬|其他长期职工福利|合并财务报表|财务报表主要项目注释|库存股',quote):continue
            if re.search(r'设定提存计划|设定受益计划',quote) and re.search(r'期初余额|本期增加|本期减少|期末余额|缴费基数|计提和缴纳',quote):continue
            if quote.count('•')>3 or quote.count('%')>4 or re.search(r'B[1-9]\.\d|主要绩效指标摘要',quote):continue
            if re.search(r'以下措施|如下|下表|流程图',quote):continue
            subjects=['我们','本公司','本集团','公司']+([target,short] if target else [])
            anchored=list(re.finditer('|'.join(re.escape(x) for x in sorted(set(subjects),key=len,reverse=True)),quote))
            if not anchored:continue
            start=None
            for m in anchored:
                tail=quote[m.end():m.end()+70]
                if m[0]=='公司' and not re.match(r'已|将|正|在|于|根据|按照|依据|结合|通过|建立|高度重视|积极|坚持|制定|开展|为员工|致力|设立|构建|组织|推出|搭建|决定|同步|面向|累计',tail):continue
                if re.search(r'制定|建立|构建|提供|核定|开展|组织|举办|完善|搭建|推出|培养|优化|设立|增加',tail):start=m.start();break
            if start is None:continue
            quote=quote[start:]
            if not re.search(r'员工|人才|岗位|人事|培训|价值观|晋升|职业|师带徒|薪酬|博士后',quote):continue
            if re.search(r'供应商|客户|经销商',quote) and not re.search(r'员工|人才|人事|职业|研发人才',quote):continue
            if not re.search(r'制定|建立|构建|提供|核定|开展|组织|举办|完善|搭建|推出|培养|优化|设立|培训|晋升|增加',quote):continue
            if re.search(r'员工沟通|员工申诉|投诉渠道|反馈机制|文化交流|价值观|反歧视|反骚扰|人权保障|员工手册|文化宣贯',quote):aspect=HEADINGS[0]
            elif re.search(r'员工持股|股权激励|薪酬|绩效考核|绩效评估|绩效管理|员工绩效|晋升机制|发展通道',quote):aspect=HEADINGS[1]
            elif re.search(r'人才培养|专项培训|培训体系|新员工.*培训|训练营|导师带教|博士后|人才梯队|继任|人才储备',quote):aspect=HEADINGS[2]
            else:continue
            focused=bool(re.search(r'人才培养体系|新员工|应届生|师带徒|博士后|领导力|晋升机制|人才发展通道|员工沟通|HR面对面|反歧视和反骚扰',quote))
            topic=practice_topic(quote)
            planned=bool(re.search(r'目标|致力于|旨在|将于|未来|到20\d{2}年|决定实施',quote))
            rows.append({'kind':'practice','aspect':aspect,'period':period,'page':page['page'],'fact':quote,'evidence_quote':quote,'topic':topic,'selection_priority':int(focused)+int(topic!='general'),
                         'mode':'公司计划/制度目标，非完成或效果证明' if planned else '公司制度/实践自述，执行效果与员工体验仍需独立核验'})
    return rows


def build_people_package(cleaned,target,sources=None,*,limit=60000):
    cards=defaultdict(list)
    for c in cleaned.get('facts') or []:
        if isinstance(c,dict) and EID.fullmatch(str(c.get('evidence_id') or '')):cards[str(c.get('source_url') or '')].append(c)
    hosts=_issuer_hosts(sources,target);records=[];notes=[];counts=Counter()
    for s in sources or []:
        raw,origin=source_body(s);url=str(get(s,'url'));meta=get(s,'source_metadata',{}) or {}
        if origin=='discovery_summary' or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:continue
        host=(urlparse(url).hostname or '').lower().removeprefix('www.')
        anchor=issuer_anchor(raw,target)
        statement=not anchor.get('conflicting_heading') and bool(re.search(r'本报告(?:为|由|是).{0,30}'+re.escape(match_compact(target)),match_compact(raw[:6000])))
        scoped_report=host in hosts and statement
        # A retrieved PDF may itself establish who issued the report even
        # when no earlier stock-exchange filing supplied the website field.
        # Require both the standalone full issuer heading and the explicit
        # report ownership statement; a search title or parent mention fails.
        extracted_pdf=(meta.get('document_extraction') or {}).get('method') in {'embedded_pdf_text','embedded_pdf_text_with_selective_ocr'}
        named_pdf=extracted_pdf and statement and anchor.get('standalone') and management_issuer(s,target,hosts|{host})
        if not (management_issuer(s,target,hosts) or scoped_report or named_pdf):continue
        usable=[c for c in cards[url] if c.get('eligible_for_report') is not False and c.get('entity_match') not in {'mismatch','ambiguous','out_of_scope'} and c.get('source_entity_validation')!='rejected']
        # Recover a locator only after authenticating the original issuer.
        # Explicit cleaner exclusions remain exclusions, as in chapter 5.
        if not usable and not cards[url]:
            from .company_risk_register import source_anchor
            recovered=source_anchor(s,{})
            if recovered:
                usable=[recovered];counts['original_locator_recovered']+=1
        if not usable:continue
        c=usable[0];pages=document_pages(s)
        year=re.search(r'(20\d{2})\s*年',raw[:6000]);period=year[1]+'年' if year else '报告年度未绑定'
        records.extend((c,r) for r in annual_workforce_rows(pages,period))
        local_notes=source_notes(pages)
        for note in local_notes:notes.append({**note,'kind':'source_note','fact':note['text'],
                                                     'evidence_id':c['evidence_id'],'evidence_ids':[c['evidence_id']],
                                                     'source_url':url,'source_title':c.get('source_title',''),'evidence_scope':'target_direct'})
        formulas=[{'page':p['page'],'text':t} for p in pages for t in formula_notes(p)]
        for page in pages:
            for r in table_metrics(page):
                word='流失率' if r['kind']=='turnover' else '培训|受训' if r['kind']=='training' else r'(?!)'
                r['definitions']=[n for n in formulas if n['page'] in {page['page'],page['page']+1}
                                  and re.search(word,match_compact(n['text']))
                                  and (r['kind']!='training' or match_compact(r['metric']) in match_compact(n['text']))]
                if '高级管理层' in r['metric'] and any(re.search(r'不适用.*公司法',n['text']) for n in local_notes):
                    r['population_note']='公司管理架构口径，不等同第七章法定高管名单'
                records.append((c,r))
        records.extend((c,r) for r in policy_rows(pages,period,target))
        ext=meta.get('document_extraction') or {};counts['omitted_pages']+=int(ext.get('omitted_pages') or 0);counts['needs_ocr_pages']+=len(ext.get('needs_ocr_pages') or [])
    unique=[];seen={}
    for c,r in records:
        key=(r['kind'],r.get('aspect'),r.get('metric'),r['period'],r.get('unit'),compact(r['fact']),
             tuple(compact(n['text']) for n in r.get('definitions') or []))
        if key in seen:seen[key]['evidence_ids']=list(dict.fromkeys(seen[key]['evidence_ids']+[c['evidence_id']]));counts['duplicate_claim']+=1;continue
        r.update(evidence_id=c['evidence_id'],evidence_ids=[c['evidence_id']],source_url=c['source_url'],source_title=c.get('source_title',''),evidence_scope='target_direct')
        seen[key]=r;unique.append(r)
    metrics=[r for r in unique if r['kind']!='practice'];practices=[]
    latest={}
    for r in metrics:latest[(r['metric'],r['unit'])]=max(latest.get((r['metric'],r['unit']),''),r['period'])
    metrics=[r for r in metrics if r['period']==latest[(r['metric'],r['unit'])]]
    groups=defaultdict(list)
    for r in metrics:groups[(r['metric'],r['unit'],r['period'])].append(r)
    for group in groups.values():
        if len(group)>1:
            counts['same_name_differences']+=1
            for r in group:r['difference']=True
    for aspect in HEADINGS[:3]:
        rows=sorted([r for r in unique if r.get('aspect')==aspect],key=lambda r:(r['period'],r['selection_priority']),reverse=True)
        chosen=[];topics=set();diverse=[]
        for r in rows:
            if r['topic'] not in topics:diverse.append(r);topics.add(r['topic'])
        for r in diverse+rows:
            if any(compact(r['fact']) in compact(old['fact']) or compact(old['fact']) in compact(r['fact']) for old in chosen):continue
            titles=set(re.findall(r'《([^》]+)》',compact(r['fact'])))
            numbers=set(re.findall(r'\d+(?:\.\d+)?',r['fact']))
            if titles and any(r['period']==old['period'] and r['mode']==old['mode'] and r['topic']==old['topic']
                              and titles & set(re.findall(r'《([^》]+)》',compact(old['fact'])))
                              and numbers==set(re.findall(r'\d+(?:\.\d+)?',old['fact'])) for old in chosen):continue
            chosen.append(r)
            if len(chosen)==4:break
        practices+=chosen
    delivered=[]
    for r in metrics+practices:
        if len(json.dumps(delivered+[r],ensure_ascii=False))<=max(0,limit-5000):delivered.append(r)
        else:counts['budget_excluded']+=1
    gaps=['集团员工、法人参保、劳务派遣/外包、实习与统计时点分别核对，不能将不同人群的数量当冲突或社保缺口。',
          '流失率保留原名、公式、统计期、主动/被动离职范围与分母；不从净减员反推离职、裁员或稳定性，不机械换算为年度离职率。',
          '已得整体或管理层流失率不能代替销售、研发、技术关键岗位流失；岗位离任、招聘人数、晋升人数与离开企业人数分别核对。',
          '培训人数、次数、人次、时数、支出与覆盖定义分别保留；培养计划及完成培训不证明晋升公平、留任或人才能力已改善。',
          '文化制度、具体实践、员工感受与独立执行核验分开；信息缺口不直接判为文化脱节、管理失效或高流失风险。']
    if counts['omitted_pages']:gaps.append('原件尚未提取全文，未选到指标不等于未披露。')
    if counts['needs_ocr_pages']:gaps.append(pending_ocr_notice(sources,'存在低文字页尚未执行OCR；已得可读文字与扫描页识别分开。'))
    if counts['same_name_differences']:gaps.append('同名同期间指标存在不同值或公式，均保留出处；范围、定义及重述版本需核对，未择一或跨表拼接。')
    if counts['budget_excluded']:gaps.append('部分已识别记录超出本章展示预算，不代表该信息不存在或未披露。')
    missing=[m for m in ('销售人员流失率','研发人员流失率','技术人员流失率') if not any(r.get('metric')==m for r in delivered)]
    if missing:gaps.append('本章尚未形成可绑定原表的'+ '、'.join(missing)+'；不能改写成企业全文未披露。')
    from .company_selection_audit import selection_audit
    return {'version':VERSION,'target_name':target,'facts':delivered,'source_notes':notes,'information_gaps':gaps,
            'selection_audit':selection_audit(records,delivered),
            'diagnostic':{'candidate_claims':len(records),'delivered_claims':len(delivered),'by_kind':dict(Counter(r['kind'] for r in delivered)),'filters':dict(counts)}}


def render_people(p):
    facts=p['facts'];lines=['## 8. '+TITLE,'']
    for i,heading in enumerate(HEADINGS[:3]):
        lines+=['### '+heading,'']
        if i==1:group=[r for r in facts if r['kind'] in {'workforce','incentive'}]
        elif i==2:group=[r for r in facts if r['kind']=='training']
        else:group=[]
        if group:lines+=metric_table(group)
        for r in facts:
            if r.get('aspect')==heading:lines+=['- '+r['period']+'公司披露：'+r['fact']+'（'+r['mode']+'） '+refs(r)+f"（物理页{r['page']}）"]
        if not group and not any(r.get('aspect')==heading for r in facts):lines+=['尚未形成可绑定原文的对应记录，不能据此认定企业没有相关制度或实践。']
        lines+=['']
    lines+=['### '+HEADINGS[3],''];turnover=[r for r in facts if r['kind']=='turnover']
    if turnover:lines+=metric_table(turnover)
    else:lines+=['尚未形成可绑定公式和时期的流失率记录，不据此判为高风险或无人员流失。']
    formulas=[]
    for r in facts:
        for n in r.get('definitions') or []:
            key=(n['text'],n['page'],r['evidence_id'])
            if key not in formulas:formulas.append(key)
    if formulas:
        lines+=['','原表定义（不自动统一为年度口径）：']
        for text,page,eid in formulas:lines+=['- '+labelled_original_note(text)+f' [{eid}]（物理页{page}）']
    lines+=['','总体与分类公式可能采用不同分子/分母；未确认定义一致前，不做同业流失率排名。','']
    for n in p['source_notes']:lines+=['- 原页范围/说明：'+labelled_original_note(n['text'])+f" [{n['evidence_id']}]（物理页{n['page']}）"]
    lines+=['- '+g for g in p['information_gaps']]
    return '\n'.join(lines)


def metric_table(rows):
    return _table(['指标原名','统计期','本期值／原单位','比较期值','口径及来源'],[
        [r.get('display_metric') or r.get('source_metric',r['metric']),r['period'],r['value']+r['unit'],r['previous_period']+' '+(r['previous_value']+r['unit'] if r['previous_value'] not in {'/','—','-'} else '未载'),
         ('同名值/公式差异待核；' if r.get('difference') else '')+r.get('population_note','公司自报；按原定义核对')+'；'+refs(r)+f"（物理页{r['page']}）"] for r in rows])


def people_errors(text,p):
    errors=[]
    if text.strip()!=render_people(p).strip():errors.append('第八章出现未受文化与人员原始证据支持的改写')
    if not p['facts']:errors.append('第八章尚无可核对的文化与人员记录')
    allowed={e for r in p['facts'] for e in r['evidence_ids']}|{n['evidence_id'] for n in p['source_notes']}
    if set(cited_evidence_ids(text))-allowed:errors.append('第八章存在未知证据编号')
    return errors



_SALES_ROLE_SUMMARY = '销售星级体系和历史高管任职个案可说明岗位管理及个别任免，覆盖范围有限。'
_SALES_ESG_STANDARD = (
    '统一销售序列评价标准，建立并运行覆盖多渠道的销售星级评价体系，促进专业化发展。'
)


def project_sales_role_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Distinguish a sales evaluation program from an employment-flow statistic."""
    from .company_growth_review import _exchange_pages

    if _SALES_ROLE_SUMMARY not in section:
        return section
    records=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        scope = match_compact(pages.get(2,''))
        if f'本报告以{match_compact(target)}为主体' not in scope or '可持续发展' not in scope:
            continue
        report = re.search(r'报告时间范围[：:](20\d{2})年1月1日至\1年12月31日',scope)
        if not report:
            continue
        for page,raw in pages.items():
            if _SALES_ESG_STANDARD in match_compact(raw):
                records.add((int(report[1]),page,sid))
    if not records:
        return section
    year=max(record[0] for record in records)
    current=[row for row in records if row[0]==year]
    if len(current)!=1:
        return section
    _,page,sid=current[0]
    note=(
        f'{year}年可持续发展报告披露，公司统一销售序列评价标准，建立覆盖多渠道的销售星级评价体系'
        f'（PDF 第 {page} 页）。[{sid}]该页用于核对销售岗位评价制度。'
        '历史高管任职个案见第7章，分岗位离职比较仍需同期统计。'
    )
    return section.replace(_SALES_ROLE_SUMMARY,note,1)



def verified_sales_role_limited_scope(section, management_section, finding, target, sources, indexed_ids, cutoff):
    """Confirm an updated public-evidence boundary for sales roles and a historical example."""
    from .company_quarterly_people import _verified_job_structure
    from .company_source_review import evidence_id

    old = finding['text'].strip()
    case = re.search(
        r'新浪财经页面显示一名(?P<role>[^（。\n]+)（(?P<name>[^）]+)）的任职起止日期为'
        r'(?P<start>20\d{2}-\d{2}-\d{2})至(?P<end>20\d{2}-\d{2}-\d{2})',old)
    if not case or '统一销售序列评价标准，建立并运行覆盖多渠道的销售星级评价体系' not in old:
        return False
    current = project_sales_role_scope(_SALES_ROLE_SUMMARY,target,sources,cutoff,indexed_ids=indexed_ids)
    if current==_SALES_ROLE_SUMMARY or current not in section:
        return False
    verified_case = re.search(
        re.escape(f'新浪财经的历史高管资料将{case["name"]}列为公司{case["role"]}，'
                  f'任职表列示{case["start"]}至{case["end"]}。')
        + r'[^\n]+?任职起点仍需对应任命公告核实。\[(E-[0-9A-F]{12})\]', management_section)
    if not verified_case or verified_case[1] not in indexed_ids:
        return False
    for source in sources:
        if evidence_id(source)!=verified_case[1]:
            continue
        raw,origin=source_body(source)
        body=match_compact(raw)
        record=match_compact(f'{target}{case["role"]}{case["start"]}{case["end"]}')
        if origin!='discovery_summary' and match_compact(case['name']) in body and record in body:
            return _verified_job_structure(section,target,sources,indexed_ids,cutoff)
    return False



_STAFF_PIPELINE_LIMIT = re.compile(
    r'(?m)^本次依据主要为(?P<year>20\d{2})年年度报告中的股份支付章节，详细列示了激励计划的制度设计、授予数量、价格及考核标准。'
    r'然而，同一年度报告的员工章节披露了三级培训培养体系和训战结合的培养方式（PDF 第 (?P<page>\d+) 页）。'
    r'\[(?P<annual>E-[A-F0-9]{12})\]股份支付章节未列导师制、轮岗的具体执行情况，也未提供各层级员工'
    r'（如初级、中级、高级）的具体人数结构或晋升通道细节。'
    r'因此，对于“人才储备”的理解主要局限于通过长期股权绑定保留关键人才的机制，而非全面的职业发展支持体系。$'
)


def qualify_succession_target(section, target, sources, cutoff='', *, indexed_ids=None):
    """Keep the issuer's completion label separate from measured succession outcomes."""
    from .company_growth_review import _exchange_pages

    claim = re.search(
        r'(?m)^' + re.escape(target) + r'在(?P<year>20\d{2})年通过系统化的人才盘点、梯队建设和专项培养项目，'
        r'确保经营机构负责人及海外等关键岗位的人才储备与继任能力。公司披露该目标已完成。$', section,
    )
    if not claim:
        return section
    year = claim['year']
    target_text = match_compact(target)
    goal = '通过系统化的人才盘点、梯队建设和专项培养项目确保经营机构负责人及海外等关键岗位的人才储备与继任能力。'
    originals = set()
    for sid, pages in _exchange_pages(sources, cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = match_compact(pages[1] + pages.get(2, ''))
        if (f'本报告以{target_text}为主体' not in cover or '可持续发展' not in cover
                or f'报告时间范围：{year}年1月1日至{year}年12月31日' not in cover):
            continue
        originals.update((sid, n) for n, raw in pages.items()
                         if goal + '已完成关键岗位人才供给' in match_compact(raw))
    if len(originals) != 1:
        return section
    sid, page = originals.pop()
    updated = (
        f'{year}年可持续发展报告把经营机构负责人、海外等关键岗位的人才储备与继任目标登记为“已完成”'
        f'（PDF 第 {page} 页）。[{sid}]该项披露未列后备人数、实际接任人数或接任后的留任情况。'
    )
    section = section[:claim.start()] + updated + section[claim.end():]
    section = section.replace(
        '通过系统化的人才盘点、梯队建设和专项培养项目，确保经营机构负责人及海外等关键岗位的人才储备与继任能力。'
        '根据披露，该目标状态为“已完成”。',
        '公司把人才盘点、梯队建设和专项培养列为实现关键岗位继任目标的措施。',
        1,
    )
    return section.replace(
        '| 关键岗位人才供给 | 经营机构负责人、海外关键岗位 | 确保人才储备与继任能力 | 已完成 |',
        f'| 关键岗位人才供给 | 经营机构负责人、海外关键岗位 | 人才储备与继任目标 | 公司披露“已完成”（PDF 第 {page} 页）[{sid}] |',
        1,
    )


def verified_succession_disclosure(section, finding, target, sources, indexed_ids, cutoff=''):
    """Recheck an archived block against the same native-source rewrite used in delivery."""
    old = str(finding.get('text') or '').strip()
    rewritten = qualify_succession_target(old, target, sources, cutoff, indexed_ids=indexed_ids)
    if old != rewritten:
        return rewritten in section
    dated = re.match(r'(20\d{2})年，' + re.escape(target) + r'通过定制化赋能项目推进人才储备与领导力梯队建设。', old)
    if not dated or '| 关键岗位人才供给 |' not in old:
        return False
    lead = (f'{target}在{dated[1]}年通过系统化的人才盘点、梯队建设和专项培养项目，'
            '确保经营机构负责人及海外等关键岗位的人才储备与继任能力。公司披露该目标已完成。')
    rewritten = qualify_succession_target(lead + '\n\n' + old, target, sources, cutoff, indexed_ids=indexed_ids)
    retained_lead, _, retained_block = rewritten.partition('\n\n')
    return retained_lead != lead and retained_block != old and retained_lead in section and retained_block in section


def project_staff_pipeline_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Distinguish disclosed development programs from their unmeasured outcomes."""
    from .company_growth_review import _exchange_pages

    draft=_STAFF_PIPELINE_LIMIT.search(section)
    if not draft:
        return section
    issuer=match_compact(target)
    year=draft['year']
    annual=match_compact(f'{target}{year}年年度报告')
    training=False
    programs=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=match_compact(pages[1])
        if sid==draft['annual'] and annual in cover:
            text=match_compact(pages.get(int(draft['page']),''))
            training=all(name in text for name in ('三级培训培养体系','训战结合','以考促学'))
        report_scope=cover+match_compact(pages.get(2,''))
        if (f'本报告以{issuer}为主体' not in report_scope or '可持续发展' not in report_scope
                or f'报告时间范围：{year}年1月1日至{year}年12月31日' not in report_scope):
            continue
        for n,raw in pages.items():
            text=match_compact(raw)
            scope=re.search(rf'{year}年，通过([^。\n]{{2,45}})等定制化赋能项目，公司支持覆盖中高层、基层(\d+)余位人员实现领导力提升',text)
            if scope:
                programs.add((sid,n,*scope.groups()))
    if not training or len(programs)!=1:
        return section
    sid,n,names,count=programs.pop()
    updated=(
        f'{year}年年报披露公司三级培训体系和训战结合、以考促学的培养方式'
        f'（年报 PDF 第 {draft["page"]} 页）。[{draft["annual"]}]'
        f'公司可持续发展报告称，{names}等项目当年覆盖中高层和基层人员{count}余人'
        f'（可持续发展报告 PDF 第 {n} 页）。[{sid}]'
        '已披露的培养安排和股权激励分别反映人才发展的投入及留任安排。'
        '关键岗位后备人数、导师制与轮岗执行情况、实际晋升及留任结果仍需结合人员台账和访谈核验。'
    )
    return section[:draft.start()]+updated+section[draft.end():]
