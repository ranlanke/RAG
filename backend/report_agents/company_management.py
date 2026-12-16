"""Chapter 7: dated roles and actual personnel events, never faction inference."""
import json
import re
from collections import Counter,defaultdict
from datetime import date
from urllib.parse import urlparse

from .company_evidence import source_body,document_pages,pending_ocr_notice,without_sequence_footers
from .company_governance import cited_evidence_ids
from .company_governance import EID,_filing_period,_table,compact,get,refs,read_fields,present
from .company_business import _cell,_prose,_clean
from .company_history import _issuer_hosts
from .company_text import issuer_anchor, OriginalTextView, match_text

TITLE='核心管理团队风险研判'
HEADINGS=('管理层履历与岗位配置','任职变动与时间线','产业资源及明确关联关系','管理能力与团队掌控力评估','派系斗争、人事动荡与商业腐败信号')
VERSION='company-management-v3-roster-table-boundaries'
DATE=r'(?:20\d{2}年\d{1,2}月\d{1,2}日|20\d{2}[/.-]\d{1,2}[/.-]\d{1,2})'
PERSON=r'[\u4e00-\u9fff·]{2,8}'
ROLE=r'(?:董事长|副董事长|主席|副主席|非独立董事|独立非执行董事|独立董事|执行董事|非执行董事|职工董事|董事|总裁|总经理|副总裁|财务总监|董事会秘书|公司秘书|内部审计负责人|证券事务代表|首席(?:财务|法务|技术|运营|人才|执行|信息|风险|合规|科学)官|CEO|CFO|CTO|COO)'


_AUDIT_EFFECTIVENESS_OVERREACH=(
    '审计师通过复核假设等方式验证，未发现导致保留意见的重大错报，间接支持管理层在财务技术领域的履职有效性，'
    '但也揭示了其对财务数据生成的实质掌控力及潜在的主观裁量风险。')
_GOVERNANCE_INFERENCES = {
    2: (
        ('未达到80%以上，这一指标排除了因高比例质押导致的极端控制权不稳定情形。',
         '未达到年报列示的80%门槛。控制权风险仍需结合质押公告及后续变化核对。'),
    ),
    4: (
        ('，表明其内部控制制度在财务报告及相关非财务报告领域的有效性得到了独立验证，佐证了其组织架构与治理机制在实际运行中的规范性与合理性。',
         '。年报此处列示的是内控审计意见类型。非财务报告内部控制的核查范围和结论应以对应原件为准。'),
    ),
    7: (
        (_AUDIT_EFFECTIVENESS_OVERREACH,
         '上述为财务报表审计的关键审计事项。管理层履职成效和权限实际执行情况，仍需核对授权、绩效及执行记录。'),
        ('“解任”作为变动原因，相较于正常的任期届满或辞职，可能暗示了非自愿性的人事变动背景。',
         '年报以“解任”列示职务变动原因。离任动机需另有直接材料才能判断。'),
        ('这一事项表明大量激励对象在报告期内离职或未能达到考核标准，侧面反映团队稳定性面临挑战。',
         '这些数字对应限制性股票回购注销和期权作废。披露未分拆激励对象发生变动的具体情况，岗位离职人数仍待单独核对。'),
        ('中层/骨干激励对象的大规模流失或考核失败', '部分激励对象的权益变动'),
        ('此外，股权激励计划的执行情况也反映了人员流动与考核结果的时间线。',
         '以下为股权激励执行时间线。'),
        ('这些时间点表明，2024年上半年至下半年期间，公司持续处理因人员离职或绩效未达标导致的激励工具清理工作。',
         '公告按激励计划列示事项及处理时点，人员离职人数和管理层任职变化需另据人事披露核对。'),
        ('这一数据证实了截至2024年末，尽管存在前述的高管变动和限制性股票回购注销，但大部分参与员工持股计划的人员仍满足基本归属条件，未出现大规模的整体失效，但具体到个人层面的考核差异导致了部分激励工具的作废或回购。',
         '披露的是可归属股份数量和占总股本比例，满足归属条件的人数比例仍待核对。'),
    ),
}
_GROUP_PLEDGE_RATIO = re.compile(r'(?P<prefix>控股股东及其一致行动人合计持股[0-9.]+%[，,]'
                                 r'截至' + DATE + r')质押比例占其持股(?P<ratio>[0-9.]+%)')
_HOLDER_GROUP_TOTAL = re.compile(
    r'(?P<total>(?:上述|上列)[二两三四五六七八九十]+家(?:主要)?股东合计持股比例(?:约)?为\d+(?:\.\d+)?%)'
    r'，(?:显示出较强的控制权集中度|表明控制权高度集中)。')
_BOARD_VOTE_OVERREACH = re.compile(
    r'(?P<vote>董事会[^。；\n]{0,90}?(?:全票|一致)(?:审议)?通过[^。；\n]{0,80}?议案)'
    r'[，,](?:显示|说明|表明)董事会内部高度协同。')


def qualify_governance_inferences(section, number):
    """Limit recurring inferences to what the cited governance records describe."""
    replacements = _GOVERNANCE_INFERENCES.get(number, ())
    archive = []
    blocks = section.split('\n\n')
    for index, block in enumerate(blocks):
        if block.lstrip().startswith(('据原文披露', '>', '|', '```')):
            continue
        revised = block
        for original, replacement in replacements:
            revised = revised.replace(original, replacement)
        if number == 2:
            revised = _HOLDER_GROUP_TOTAL.sub(r'\g<total>。一致行动范围及其持股另外按相关披露核对。', revised)
        if number == 7:
            revised = _GROUP_PLEDGE_RATIO.sub(r'\g<prefix>累计质押股份占该组股东合计持股的\g<ratio>', revised)
            revised = _BOARD_VOTE_OVERREACH.sub(r'\g<vote>。长期决策协同情况仍需结合其他会议及执行记录核对。', revised)
        if revised != block:
            archive.append(block)
            blocks[index] = revised
    return '\n\n'.join(blocks), archive


def reference_governance_warnings(section, case_section, target, sources, indexed_ids, *, as_of=''):
    """Keep the historical warning register in Chapter 9 when its original is verified."""
    from .company_risk_register import issuer_governance_entries, iso_date, usable
    from .company_source_review import evidence_id

    listing=re.search(
        r'(?m)此外，公司历史上曾收到[^\n]*口头警示[^\n]*具体监管事件如下：\n\n'
        r'(?P<items>(?:\d+[.、] [^\n]*口头警示。\n?)+)',section)
    blanket='，亦未发现公开披露的重大负面治理事件。'
    if not (listing or blanket in section) or '口头警示' not in case_section:
        return section,[]
    common=set(cited_evidence_ids(section)) & set(cited_evidence_ids(case_section)) & indexed_ids
    originals=[source for source in sources if evidence_id(source) in common and usable(source)
               and '监管措施' in str(get(source,'title') or '') and '整改情况' in str(get(source,'title') or '')]
    case_dates=set(re.findall(r'(?m)^\|\s*(20\d{2}-\d{2}-\d{2})\s*\|[^\n]*口头警示',case_section))
    listing_dates={iso_date(value) for value in re.findall(DATE,listing['items'])} if listing else set()
    for entry in issuer_governance_entries(target,originals,as_of):
        if entry['kind']!='issuer_oral_warning':
            continue
        dates=set(re.findall(r'20\d{2}-\d{2}-\d{2}',entry['fact_record']['fact']))
        if not dates or not dates<=case_dates or (listing and dates!=listing_dates):
            continue
        sid,=entry['evidence_ids']
        note=f'历史交易所口头警示的事由及公司所述整改见第9章。[{sid}]'
        archive=[]
        if listing:
            paragraph_start=section.rfind('\n\n',0,listing.start())
            start=paragraph_start+2 if paragraph_start>=0 else 0
            archive.append(section[start:listing.end()].strip())
            section=section[:listing.start()]+note+'\n'+section[listing.end():]
        blocks=section.split('\n\n')
        for index,block in enumerate(blocks):
            if blanket in block and not block.lstrip().startswith(('据原文披露','>','|','```')):
                archive.append(block)
                blocks[index]=block.replace(blanket,'。' if listing else '。相关历史监管记录见第9章。')
        return '\n\n'.join(blocks),archive
    return section,[]


def verified_governance_warning_relocation(
        section, case_section, target, sources, indexed_ids, finding, archive, *, as_of=''):
    """Replay only the historical event relocation from the accepted text."""
    from .company_reader_format import reader_text
    from .company_risk_register import iso_date

    if not archive or '具体监管事件如下：' not in finding['text']:
        return False
    original=reader_text(finding['text']).rstrip()+'\n\n'+refs(finding)
    revised,removed=reference_governance_warnings(original,case_section,target,sources,indexed_ids,as_of=as_of)
    if len(removed)!=1 or compact(removed[0]) not in archive or compact(revised) not in compact(section):
        return False
    events=re.findall(r'(?m)^\d+[.、] ([^\n]*口头警示。)$',removed[0])
    if not events:
        return False
    case_lines=case_section.splitlines()
    for event in events:
        dates=re.findall(DATE,event)
        day=iso_date(dates[-1]) if dates else None
        if not day:
            return False
        rows=re.findall(rf'(?m)^\|\s*{re.escape(day)}\s*\|[^\n]*口头警示[^\n]*',case_section)
        details=re.split(r'\*\*[：:]|[，。；]',event)
        phrases={part[i:i+8] for part in details if len(part)>=8
                 for i in range(0,len(part)-7,4) if re.fullmatch(r'[\u3400-\u9fff]{8}',part[i:i+8])
                 and not any(term in part[i:i+8] for term in ('证券交易所','予以口头警示','对公司及'))}
        if not any(any(phrase in compact(row) for phrase in phrases) for row in rows):
            return False
        dated_details=''.join(line for line in case_lines if
                              day in {iso_date(value) for value in re.findall(DATE,line)})
        if any(value not in compact(dated_details) for value in re.findall(r'\d+(?:\.\d+)?%',event)):
            return False
    return True


_SHAREHOLDER_TERM_IN_PROSE = re.compile(
    rf'(?P<firm>[\u4e00-\u9fff（）]{{2,45}}有限公司)任'
    rf'(?P<role>执行董事|董事长|董事)（任期(?:均)?至(?P<date>{DATE})）'
)


def align_shareholder_appointment_periods(section, sources, target, indexed_ids):
    """Correct start dates mistaken for end dates using the issuer's appointment table."""
    from .company_source_review import evidence_id

    lines = section.splitlines(keepends=True)
    yearly = [(i, re.search(r'根据《?[^》\n]{2,70}?(20\d{2})年年度报告', line))
              for i, line in enumerate(lines) if _SHAREHOLDER_TERM_IN_PROSE.search(line)]
    leads = [(i, match[1]) for i, match in yearly if match]
    if len(leads) != 1:
        return section, []
    lead, year = leads[0]

    originals = {}
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or source_body(source)[1] == 'discovery_summary':
            continue
        pages = document_pages(source)
        cover = compact(pages[0]['text']) if pages and pages[0]['page'] == 1 else ''
        if compact(target) not in cover or f'{year}年年度报告' not in cover:
            continue
        for page in pages:
            text = compact(page['text'])
            header = re.search(r'在股东单位担任的职务任期起始日期任期终止日期', text)
            if not header:
                continue
            shareholder, delimiter, other = text[header.end():].partition('在其他单位任职情况')
            if delimiter:
                key = (page['page'], shareholder, other)
                host = urlparse(str(get(source, 'url') or '')).hostname
                originals.setdefault(key, []).append((host != 'static.cninfo.com.cn', sid))
    if len(originals) != 1:
        return section, []
    (page, shareholder, other), locators = next(iter(originals.items()))
    _, sid = min(locators)

    archived = []
    following = next((j for j in range(lead + 1, len(lines)) if lines[j].strip()), None)
    affected = [lead]
    if following is not None and _SHAREHOLDER_TERM_IN_PROSE.search(lines[following]):
        affected.append(following)
    for i in affected:
        line = lines[i]
        main = re.search(r'创始人兼董事长(?P<name>'+PERSON+r'?)在', line)
        others = re.search(r'联合创始人(?P<first>'+PERSON+r'?)与(?P<second>'+PERSON+r'?)同样', line)
        people = main.groups() if main else others.groups() if others else ()
        if not people:
            continue
        dates = []

        def correct_term(match):
            firm = re.sub(r'^(?:并)?在', '', match['firm'])
            position, person = max((line.rfind(name, 0, match.start()), name) for name in people)
            if position < 0:
                return match[0]
            date_open = re.escape(compact(match['date']))
            period = re.compile(
                re.escape(compact(person + firm))+r'(?:法定代表人、)?'+re.escape(match['role'])
                +r'(?:、经理)?(?P<start>'+date_open+r')(?P<end>'+DATE+r')')
            matches = {(iso(raw['start']), iso(raw['end'])) for raw in period.finditer(shareholder)}
            if len(matches) != 1:
                return match[0]
            start, end = matches.pop()
            if not (start and end and start < end):
                return match[0]
            dates.append((start, end))
            return match[0][:match[0].rfind('（')] + f'（表列任期 {start} 至 {end}）'

        updated = _SHAREHOLDER_TERM_IN_PROSE.sub(correct_term, line)
        if not dates:
            continue
        phrase = re.search(r'以及(?P<org>[^，。；、\n]{2,45}股份有限公司)董事长(?:等)?职务', updated)
        if phrase and main:
            prefix = re.escape(compact(main['name'] + phrase['org']))
            if re.search(prefix+r'董事'+DATE, other) and not re.search(prefix+r'董事长'+DATE, other):
                updated = updated[:phrase.start()]+phrase[0].replace('董事长','董事',1)+updated[phrase.end():]
        # This annual-report paragraph retains its detail; attach the exact
        # appointment-table locator for the corrected claims.
        text = updated.rstrip('\r\n')
        if f'[{sid}]' not in text:
            text += f'任职表见{year}年年报 PDF 第 {page} 页。[{sid}]'
        else:
            text += f'股东单位任期见年报 PDF 第 {page} 页。[{sid}]'
        lines[i] = text + updated[len(updated.rstrip('\r\n')):]
        archived.append(line.rstrip('\r\n'))
    return ''.join(lines), archived


def replayed_shareholder_appointment_lines(section, archived, sources, target, indexed_ids):
    """Check that the edited prose is the exact original-backed projection."""
    updates = {}
    for before in dict.fromkeys(archived):
        term = _SHAREHOLDER_TERM_IN_PROSE.search(before)
        if not term or '\n' in before:
            continue
        prefix = before[:term.start('date')].rsplit('（', 1)[0]
        active = [line for line in section.splitlines() if line.startswith(prefix+'（表列任期 ')]
        if len(active) == 1:
            updates[before] = active[0]
    if not updates or len(set(updates.values())) != len(updates):
        return {}
    restored = section
    for before, after in updates.items():
        restored = restored.replace(after, before, 1)
    projected, previous = align_shareholder_appointment_periods(restored,sources,target,indexed_ids)
    return updates if projected == section and set(previous) == set(updates) else {}


def align_management_roster_scope(section, sources, target, indexed_ids):
    """Separate changes to the disclosed executive roster from actual internal departures."""
    from .company_source_review import evidence_id

    names = rf'{PERSON}(?:、{PERSON})+'
    change = re.compile(rf'(?P<names>{names})不再担任公司高级管理人员[，,。]其公司内部职务保持不变')
    overreach = re.compile(
        rf'(?P<names>{names})(?:[三四五六七八九十]人因高管定义调整不再担任高级副总裁职务'
        rf'|等多名高级副总裁因[“"]高管定义调整[”"]离任)')
    if not overreach.search(section):
        return section, []
    hosts = _issuer_hosts(sources,target)
    events = defaultdict(set)
    for source in sources:
        sid = evidence_id(source)
        title = compact(get(source,'title') or '')
        if (sid not in indexed_ids or not re.fullmatch(re.escape(compact(target))+r'20\d{2}年年度报告', title)
                or not issuer(source,target,hosts) or source_body(source)[1]=='discovery_summary'):
            continue
        for page in document_pages(source):
            raw = compact(page['text'])
            for event in change.finditer(raw):
                events[frozenset(event['names'].split('、'))].add((page['page'],sid))
    blocks = section.split('\n\n')
    archive = []
    for index,block in enumerate(blocks):
        if block.lstrip().startswith(('#','|','>','据原文披露')):
            continue
        match = overreach.search(block)
        if not match:
            continue
        proofs = events.get(frozenset(match['names'].split('、')),set())
        cited = set(cited_evidence_ids(block))
        proofs = {proof for proof in proofs if proof[1] in cited}
        if len(proofs) != 1:
            continue
        page,sid = proofs.pop()
        revised = overreach.sub(
            f'{match["names"]}退出披露的高级管理人员名单，公司称其内部职务保持不变（年报 PDF 第 {page} 页）[{sid}]',
            block,count=1,
        )
        revised = revised.replace('尽管存在频繁的高管更替，但年报明确说明','年报另说明')
        revised = revised.replace(
            '上述变动虽反映组织架构优化意图，但短期内多位高管集中离任可能带来管理连续性挑战，需关注新任总裁王文京回归后的整合能力。',
            '管理连续性应结合总裁交接和实际职责变化判断。名单调整本身无法说明员工离职或团队流失。')
        archive.append(block)
        blocks[index] = revised
    return '\n\n'.join(blocks),archive


def align_control_holder_date_label(section, target, sources, indexed_ids):
    """Keep the native shareholding snapshot date separate from publication."""
    from .company_diligence import exchange, issuer_heading
    from .company_source_review import evidence_id

    row = re.compile(r'(?m)^\|\s*\*{0,2}控股股东\*{0,2}\s*\|\s*(?P<holder>[^|<]+)'
                     r'<br>持股[：:]\s*(?P<shares>[\d,]+)股\s*[(（](?P<rate>\d+(?:\.\d+)?)%[)）][^|\n]*'
                     r'\|\s*截至(?P<cutoff>20\d{2}年\d{1,2}月\d{1,2}日)（公告披露日）[^|\n]*'
                     r'\|[^|\n]*\|[^\S\n]*$')
    if not row.search(section):
        return section, []
    originals = []
    cited = set(cited_evidence_ids(section))
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or not exchange(source) or source_body(source)[1]=='discovery_summary':
            continue
        pages = document_pages(source)
        if issuer_heading(pages, target):
            address = str(get(source, 'url') or '')
            url = address.removeprefix('http:').removeprefix('https:')
            originals.extend((sid, url or sid, page['page'], compact(page['text']), address.startswith('https:'))
                             for page in pages)

    archived = []

    def correct(match):
        holder = compact(match['holder'])
        declared = re.compile(r'截至'+match['cutoff']+r'[，,][^。]{1,160}一致行动人[^。]{0,180}持有本公司股份')
        position = re.compile(re.escape(holder+match['shares']+match['rate']))
        proofs = {}
        for sid, url, page, text, secure in originals:
            if declared.search(text) and position.search(text):
                proofs.setdefault((url, page), set()).add((sid not in cited, not secure, sid))
        if len(proofs) != 1:
            return match[0]
        (_, page), candidates = proofs.popitem()
        _, _, sid = min(candidates)
        archived.append(match[0])
        revised = match[0].replace('（公告披露日）', '（持股数据时点）', 1)
        return revised.rstrip().removesuffix('|').rstrip()+f'<br>持股数据见公告 PDF 第 {page} 页。[{sid}] |'

    return row.sub(correct, section), archived


def align_control_holder_snapshot(section, target, sources, indexed_ids, *, as_of=''):
    """Use one dated issuer table for the controlling shareholder and its concert group."""
    from decimal import Decimal
    from types import SimpleNamespace
    from .company_research_completeness import issuer_concert_edges
    from .company_source_review import evidence_id

    table = re.search(
        r'(?m)^\| 主体名称 \| 角色/关系 \| 持股数量\s*\(股\) \| 占总股本比例\s*\(%\) \| 数据截止日 \|\n'
        r'(?:\|[^\n]+\|(?:\n|$))+', section,
    )
    if not table:
        return section, []
    old_table = table[0].rstrip('\n')
    rows = [line.strip('|').split('|') for line in old_table.splitlines()[2:]]
    parties = {row[0].strip(): row[1].strip() for row in rows if len(row)==5 and row[1].strip() in {'控股股东','一致行动人'}}
    owners = [name for name, role in parties.items() if role=='控股股东']
    if len(owners)!=1 or len(parties)<2 or len({row[-1].strip() for row in rows})<2:
        return section, []
    owner = owners[0]
    originals = [source for source in sources if evidence_id(source) in indexed_ids]
    project = SimpleNamespace(target_name=target, sources=originals, company_research_intake={'as_of_date': as_of})
    control = {'edges': [{'source': name, 'target': target} for name in parties]}
    edges = issuer_concert_edges(project, control, lambda url, title: evidence_id({'url': url, 'title': title}))
    if not edges or {edge['source'] for edge in edges}!={owner} or {edge['target'] for edge in edges}!=set(parties)-{owner}:
        return section, []
    sid = edges[0]['evidence_ids'][0]
    at = edges[0]['period'].removeprefix('截至')
    year, month, day = map(int, at.split('-'))
    date_text = f'{year}年{month}月{day}日'
    share = r'\d+(?:,\d{3})*'
    rate = r'\d+(?:\.\d+)?'
    record = rf'\s+({share})\s+({rate})\s+({share})\s+({share})\s+({rate})\s+({rate})(?=\s|$)'
    snapshots = {}
    for source in originals:
        if evidence_id(source)!=sid:
            continue
        for page in document_pages(source):
            raw = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','',page['text'])
            flat = re.sub(r'\s+','',raw)
            if not all(token in flat for token in (f'截至{date_text}', '本次解除质押后累计质押数量', '占公司总股本比例')):
                continue
            found = [re.findall(re.escape(name)+record,raw) for name in (*parties,'合计')]
            if any(len(values)!=1 for values in found):
                continue
            values = tuple(row[0] for row in found)
            total = values[-1]
            if not all(sum(int(row[col].replace(',','')) for row in values[:-1])==int(total[col].replace(',',''))
                       for col in (0,3)):
                continue
            if abs(sum(Decimal(row[1]) for row in values[:-1])-Decimal(total[1]))>Decimal('.01')*len(parties):
                continue
            if any(not int(row[0].replace(',','')) or
                   abs(Decimal(row[3].replace(',',''))*100 / Decimal(row[0].replace(',',''))-Decimal(row[4]))>Decimal('.01')
                   for row in values):
                continue
            snapshots[values] = min(page['page'], snapshots.get(values,page['page']))
    if len(snapshots)!=1:
        return section, []
    values, page = snapshots.popitem()
    total = values[-1]
    citation = f'（公告 PDF 第 {page} 页）。[{sid}]'
    new_table = '\n'.join(_table(
        ['主体名称','角色','持股数量（股）','占总股本','累计质押（股）','占各自持股'],
        [[name, parties[name], row[0], row[1]+'%', row[3], row[4]+'%'] for name,row in zip(parties,values)]
        + [['合计','控股股东及一致行动人',total[0],total[1]+'%',total[3],total[4]+'%']],
    ))
    result = section.replace(old_table, f'**截至{date_text}的持股和质押**\n\n'+new_table+'\n\n数据来自同一份解除质押公告'+citation,1)
    archived = [old_table]
    narrative = re.search(r'(?m)^截至[^\n]+?及[^\n]+?年末相关披露时点，[^\n]+?作为一致行动人[^\n]+$',result)
    if narrative and all(value in narrative[0] for value in (owner,total[0],total[1]+'%')):
        result = result[:narrative.start()]+(
            f'截至{date_text}，{owner}与公告列明的一致行动人合计持股{total[0]}股，占总股本{total[1]}%'
            +citation+'各股东持股及解除质押后的累计质押见本节表格。'
        )+result[narrative.end():]
        archived.append(narrative[0])
    risk = re.search(r'(?m)^(\*\*六、风险信号：股权质押与控制权稳定性\*\*\n)([^\n]+)',result)
    if risk and '累计质押数量' in risk[2]:
        latest = (f'截至{date_text}，控股股东及一致行动人累计质押{total[3]}股，'
                  f'占该组股东合计持股的{total[4]}%，占公司总股本的{total[5]}%'+citation)
        result=result[:risk.start(2)]+latest+'\n\n**历史对照。** '+result[risk.start(2):]
    return result, archived


def grant_event_reference(chapter4, sources, target):
    """Authorize a shortcut only for events already covered by Chapter 4 and its filing."""
    from .company_source_review import evidence_id

    match=re.search(r'(?ms)^### 内部激励\n(?P<body>.*?)(?=^### |\Z)',chapter4)
    if not match:
        return None
    body=compact(match['body']).replace(',','').replace('，','')
    citations=cited_evidence_ids(match['body'])
    if not citations:
        return None
    events={
        'options':r'(\d+)人[^。；]{0,155}?(\d{6,})份',
        'shares':r'(\d+)(?:名激励对象|人)[^。]{0,155}?回购注销[^。]{0,50}?(\d{6,})股',
        'waiver':r'(\d+)人放弃[^。；]{0,55}?(\d{3,})份',
    }
    anchors={kind:list(re.finditer(pattern,body)) for kind,pattern in events.items()}
    hosts=_issuer_hosts(sources,target)
    for source in sources:
        sid=evidence_id(source)
        if sid not in citations or not issuer(source,target,hosts):
            continue
        for page in document_pages(source):
            text=compact(page['text']).replace(',','').replace('，','')
            if not all(token in text for token in ('业绩考核不达标','股票期权','限制性股票','放弃第')):
                continue
            common={kind:{m.groups() for m in matches} &
                    {m.groups() for m in re.finditer(events[kind],text)} for kind,matches in anchors.items()}
            if all(len(matches)==1 for matches in common.values()):
                dates=set(re.findall(DATE,body)) & set(re.findall(DATE,text))
                return sid,page['page'],{kind:next(iter(matches)) for kind,matches in common.items()},dates
    return None


def reference_grant_events(section, reference):
    """Shorten the employee-reputation account of identical grant events."""
    if not reference:
        return section,[]
    sid,page,events,dates=reference
    match=re.search(r'(?ms)^### 员工评价\n\n(?P<body>.*?)(?=^### |\Z)',section)
    if not match:
        return section,[]
    body=match['body']
    paragraphs=body.split('\n\n')
    def has_facts(block, kind):
        plain=compact(block).replace(',','').replace('，','')
        return all(re.search(r'(?<!\d)'+re.escape(value)+r'(?!\d)',plain) for value in events[kind])
    for index,(options,shares) in enumerate(zip(paragraphs,paragraphs[1:])):
        if not (options.startswith('1. **股票期权作废') and shares.startswith('2. **限制性股票回购注销')):
            continue
        if not (has_facts(options,'options') and has_facts(shares,'shares') and has_facts(shares,'waiver')):
            continue
        declared=set(re.findall(DATE,options+'\n'+shares))
        if not declared or not declared<=dates:
            continue
        associated=cited_evidence_ids('\n\n'.join(paragraphs[index:index+7]))
        if sid not in associated or set(cited_evidence_ids(options+'\n'+shares))-{sid}:
            continue
        paragraphs[index:index+2]=[
            f'股票期权作废和限制性股票回购注销的日期、人数和数量见第4章“内部激励”'
            f'（年度报告 PDF 第 {page} 页）。[{sid}]']
        for pos,label in ((index+1,'3. **员工持股计划'),(index+2,'4. **高管考评')):
            if pos<len(paragraphs) and paragraphs[pos].startswith(label):
                paragraphs[pos]=paragraphs[pos][3:]
        return section[:match.start('body')]+'\n\n'.join(paragraphs)+section[match.end('body'):],[options,shares]
    return section,[]


_VESTING_RESULT = (
    r'(可以|可)归属的股份数量为(?P<shares>[\d,]+)股，占公司当前总股本的(?P<ratio>[\d.]+)%'
)
_FIRST_VESTING = re.compile(
    r'(?m)^3\. \*\*员工持股计划归属\*\*：公司(?P<plan>20\d{2})年度员工持股计划'
    r'第一个锁定期于(?P<day>'+DATE+r')届满。'
    r'根据公司层面、经营单元层面及个人层面的绩效考核情况，第一个考核期'
    +_VESTING_RESULT+r'。(?P<cite>\[E-[0-9A-F]{12}\])?$'
)
_RECONCILED_FIRST_VESTING = re.compile(
    r'(?m)^(?P<plan>20\d{2})年度员工持股计划第一个锁定期于(?P<day>'+DATE+r')届满。'
    r'公告确认[\d,]+人可归属(?P<shares>[\d,]+)股，占当时公司总股本的(?P<ratio>[\d.]+)%'
    r'（届满公告 PDF 第 \d+ 页）。\[E-[0-9A-F]{12}\]'
)


def first_vesting_reference(section, target, sources, indexed_ids):
    """Resolve the exact first vesting event retained under internal incentives."""
    from .company_source_review import evidence_id

    internal = re.search(r'(?ms)^### 内部激励\n.*?(?=^### |\Z)', section)
    anchor = _FIRST_VESTING.search(internal[0]) if internal else None
    cite=None
    if anchor:
        cite=anchor['cite']
    elif internal:
        results=list(_RECONCILED_FIRST_VESTING.finditer(section))
        if len(results)==1 and (
            f'第一个考核期确认的可归属数量为{results[0]["shares"]}股' in internal[0]
        ):
            anchor=results[0]
    if not anchor:
        return None
    event = {name: anchor[name] for name in ('plan', 'day', 'shares', 'ratio')}
    if not anchor['day'].endswith('日'):
        return None
    hosts = _issuer_hosts(sources, target)
    witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        if (sid not in indexed_ids or cite not in (None, f'[{sid}]')
                or not issuer(source, target, hosts)):
            continue
        for page in document_pages(source):
            text = compact(page['text'])
            disclosed = re.search(
                rf"{event['plan']}年度?员工持股计划第一个锁定期(?:已)?于{event['day']}届满[^。]{{0,200}}?"
                r'第一个考核期'+_VESTING_RESULT+r'。', text,
            )
            if disclosed and all(disclosed[key] == event[key] for key in ('shares', 'ratio')):
                witnesses.add((sid, page['page']))
    if len(witnesses) != 1:
        return None
    sid, page = witnesses.pop()
    return event, sid, page


def project_first_vesting(section, number, reference):
    """Keep the detail in Chapter 4 and the event date in Chapter 7."""
    if not reference:
        return section, []
    event, sid, page = reference
    citation = f'（年报 PDF 第 {page} 页）。[{sid}]'
    if number == 4:
        anchor = _FIRST_VESTING.search(section)
        if not anchor or anchor['cite']:
            return section, []
        locator = '\n\n员工持股计划归属来源'+citation
        if section.startswith(locator, anchor.end()):
            return section, []
        return section[:anchor.end()] + locator + section[anchor.end():], []
    plan, day, shares, ratio = (re.escape(event[key]) for key in ('plan', 'day', 'shares', 'ratio'))
    result = rf'可以归属的股份数量为{shares}股，占公司当前总股本的{ratio}%'
    if number == 5:
        claim = (
            rf'(?m)^\*\*员工持股计划归属情况\*\*：{plan}年度员工持股计划第一个锁定期于{day}届满。'
            r'根据公司层面、经营单元层面及个人层面的绩效考核结果，该考核期'+result+r'。$'
        )
        replacement = '**员工持股计划归属情况**：考核和归属结果见第4章“内部激励”'+citation
        recap = re.search(
            rf'(?m)^(\*[ \t]+\*\*激励调整[：:]\*\*[^\n]*?)'
            rf'{plan}年度员工持股计划第一个锁定期届满，经考核可归属股份数量为 '
            rf'\*\*{shares}股\*\*，占总股本 \*\*{ratio}%\*\*。$', section,
        )
        if recap:
            section = (section[:recap.start()] + recap[1] + '持股归属结果见第4章“内部激励”'
                       + citation + section[recap.end():])
        archives = [recap[0]] if recap else []
    else:
        claim = (
            rf'(?m)^在员工持股计划方面，{day}是关键时间节点。公司{plan}年度员工持股计划的第一个锁定期于当日届满。'
            rf'根据{plan}年度公司层面、经营单元层面及个人层面的绩效考核情况，该计划第一个考核期'
            +result+r'。披露的是可归属股份数量和占总股本比例，满足归属条件的人数比例仍待核对。$'
        )
        replacement = (f"**{event['day']}**，{event['plan']}年度员工持股计划第一个锁定期届满。"
                       '考核和归属结果见第4章“内部激励”'+citation+'满足归属条件的人数比例仍待核对。')
        archives = []
    match = re.search(claim, section)
    if not match:
        return section, archives
    return section[:match.start()] + replacement + section[match.end():], [match[0], *archives]


def restricted_share_cancellations(sources,target,indexed_ids,*,as_of=''):
    """Match the issuer's approval and completed cancellation with one share count."""
    from .company_source_review import evidence_id

    hosts=_issuer_hosts(sources,target)
    records=[]
    approval=re.compile(r'原股权激励对象[^。]{0,35}?(?P<people>\d{1,6})人发生了[^。]{0,100}?'
                        r'激励对象发生变动或业绩考核不达标[^。]{0,60}?公司于(?P<date>'+DATE+r')'
                        r'[^。]{0,110}?审议通过回购注销[^。]{0,45}?(?P<shares>[\d,]+)股')
    completion=re.compile(r'公司于(?P<date>'+DATE+r')合计注销了(?P<shares>[\d,]+)股限制性股票')
    for source in sources:
        sid=evidence_id(source)
        if sid not in indexed_ids or not issuer(source,target,hosts):
            continue
        pages=document_pages(source)
        if not pages or not re.search(r'20\d{2}年年度报告',compact(pages[0]['text'])):
            continue
        decisions=defaultdict(set)
        implemented=defaultdict(set)
        for page in pages:
            text=compact(page['text'])
            for match in approval.finditer(text):
                decisions[match['shares'].replace(',','')].add((match['date'],match['people'],page['page']))
            for match in completion.finditer(text):
                implemented[match['shares'].replace(',','')].add((match['date'],page['page']))
        for shares in decisions.keys() & implemented.keys():
            approved=decisions[shares]
            completed=implemented[shares]
            if len({item[:2] for item in approved})!=1 or len({item[0] for item in completed})!=1:
                continue
            decision,people,decision_page=min(approved)
            actual,actual_page=min(completed)
            if iso(decision) and iso(decision)<iso(actual) and (not as_of or iso(actual)<=as_of):
                records.append((sid,decision,actual,shares,people,decision_page,actual_page))
    return records


def align_restricted_share_cancellations(section, records):
    """Distinguish the approval date from execution when prose merges them."""
    blocks=section.split('\n\n')
    archive=[]
    for i,block in enumerate(blocks):
        if block.lstrip().startswith(('|','>','据原文披露','```')):
            continue
        revised=block
        for sid,approved,actual,shares,people,approval_page,actual_page in records:
            plain=compact(block).replace(',','')
            if not all(token in plain for token in (shares+'股',people,approved,'限制性股票')):
                continue
            short=actual.split('年',1)[-1]
            done=f'{actual}完成该批限制性股票注销（年报 PDF 第 {actual_page} 页）。[{sid}]'
            revised=re.sub(r'同年'+re.escape(short)+r'[，,]公司正式决定回购注销上述人员获授但尚未解锁的限制性股票。',done,revised)
            revised=re.sub(r'[；;]并于'+re.escape(actual)+
                           r'再次确认[^。\n]{0,130}?决定回购注销相应限制性股票。','。'+done,revised)
            if f'{approved}及{short}分别决定回购注销' in revised:
                revised=revised.replace(f'{approved}及{short}分别决定回购注销',
                                        f'{approved}审议通过回购注销')
                revised=revised.replace('报告期内，公司已实际完成上述限制性股票的回购注销。',
                    f'审议记录见年报 PDF 第 {approval_page} 页。'+done,1)
        if revised!=block:
            blocks[i]=revised
            archive.append(block)
    return '\n\n'.join(blocks),archive


def replayed_cancellation_blocks(section, archived, records):
    verified={}
    reader_blocks=set(re.split(r'\n\s*\n',section.strip()))
    for block in archived:
        corrected,old=align_restricted_share_cancellations(block,records)
        if old==[block] and corrected in reader_blocks:
            verified[block]=corrected
    return verified


def iso(value):
    m=re.fullmatch(r'(20\d{2})[年/.-](\d{1,2})[月/.-](\d{1,2})日?',_cell(value))
    if not m:return ''
    try:return date(*map(int,m.groups())).isoformat()
    except ValueError:return ''


def period_date(period):
    exact=iso(period)
    if exact:return exact
    explicit=re.search(r'截至(20\d{2}-\d{2}-\d{2})',period)
    if explicit:return iso(explicit[1])
    if '财年' in period:return ''
    y=re.search(r'20\d{2}',period)
    if not y:return ''
    return y[0]+('-06-30' if '半年度' in period else '-03-31' if '第一季度' in period else '-09-30' if '第三季度' in period else '-12-31')


def announcement_date(raw):
    t=_cell(raw)
    m=re.search(r'(?:董事会|特此公告[。！]?)('+DATE+')',t)
    if not m:m=re.search(r'(?:会议|职工代表大会)(?:于|时间[:：])('+DATE+')',t)
    return iso(m[1]) if m else ''


def _cites_related_committee_decision(section, day, sid):
    year,month,date=map(int,day.split('-'))
    return any(
        f'[{sid}]' in line and '独立董事专门会议' in line
        and re.search(r'董事会(?:另行)?(?:通过|决议)取消关联交易控制委员会',line)
        and (day in line or f'{year}年{month}月{date}日' in line)
        for line in section.splitlines()
    )


def supervisory_transition(sources, target, indexed_ids, *, as_of='', related_section=''):
    """Find the issuer's approved changes and their indexed original disclosures."""
    from .company_diligence import exchange, folded
    from .company_source_review import evidence_id

    votes={}
    charters=set()
    related_reviews={}
    for source in sources:
        sid=evidence_id(source)
        if sid not in indexed_ids or not exchange(source):
            continue
        raw,origin=source_body(source)
        if origin=='discovery_summary':
            continue
        body=folded(raw)
        owner=folded(target)
        if re.search(r'^(?:#{1,3})?'+re.escape(owner)+r'(?:#{1,4})?章程(?:#|二|20)',body):
            if '董事会设置审计委员会,行使《公司法》规定的监事会的职权' in body:
                charters.add(sid)
            continue
        board_cover=re.search(re.escape(owner)+r'第[^。]{0,22}次会议决议公告',body[:450])
        if board_cover:
            meeting=re.search(r'于('+DATE+r')[^。]{0,30}召开[^。]{0,24}董事会[^。]{0,28}会议',body[:2000])
            meeting_date=iso(meeting[1]) if meeting else ''
            if meeting_date and (not as_of or meeting_date<=as_of):
                for page in document_pages(source):
                    if ('董事会同意取消关联交易控制委员会,将关联交易控制委员会相关工作及职责纳入独立董事专门会议'
                            in folded(page['text'])):
                        matches_title=board_cover[0] in folded(str(get(source,'title') or ''))
                        related_reviews.setdefault(meeting_date,set()).add((not matches_title,sid,page['page']))
                        break
        if not re.search(re.escape(owner)+r'20\d{2}年[^。]{0,24}股东大会决议公告',body[:450]):
            continue
        meeting=re.search(r'股东大会召开的时间[:：]('+DATE+r')',body[:3000])
        meeting_date=iso(meeting[1]) if meeting else ''
        if not meeting_date or (as_of and meeting_date>as_of):
            continue
        for page in document_pages(source):
            motion=re.search(r'议案名称[:：][^。]{0,110}?取消(?:公司)?监事会并修订[^。]{0,110}?相关议事规则的议案'
                             r'[》”\"]*审议结果[:：]通过',folded(page['text']))
            if motion:
                votes.setdefault(meeting_date,(sid,page['page']))
                break
    status=''
    if votes and charters:
        changed=max(votes)
        vote,page=votes[changed]
        charter=min(charters)
        status=(f'{changed}股东大会通过取消监事会并修订章程的议案'
                f'（决议公告 PDF 第 {page} 页）。[{vote}]现行章程规定由董事会审计委员会行使监事会职权。[{charter}]'
                '下文的监事会会议记录均按其原披露期间理解。')
    if related_reviews:
        changed=max(related_reviews)
        choices=related_reviews[changed]
        cited={item for item in choices if _cites_related_committee_decision(related_section,changed,item[1])}
        _,sid,page=min(cited or choices)
        related=(f'{changed}董事会通过取消关联交易控制委员会，其工作及职责纳入独立董事专门会议'
                 f'（董事会决议 PDF 第 {page} 页）。[{sid}]')
        return status, related
    return status, ''


_RELATED_COMMITTEE_SETUP = re.compile(
    r'(?<!曾)(?:下设|设立了?|设置了?)[^。；\n]{0,110}?关联交易控制委员会[^。；\n]*。'
)
_RELATED_CHARTER_PROPOSAL = re.compile(
    r'(?:股东大会|股东会)会议资料[^。\n]{0,120}?拟取消[“「]?关联交易控制委员会'
    r'[^。\n]{0,160}?(?:修订|修改)[^。\n]{0,80}?章程[^。\n]*。'
    r'(?:\[E-[A-Z0-9-]+\])+'
)


def align_supervisory_transition(section, number, transition):
    """Date historical committee descriptions without changing the original excerpts."""
    status,related=transition
    previous=[]
    if related:
        blocks=section.split('\n\n')
        needs_reference=number==2 and related.rsplit('[',1)[-1] not in section
        for index,block in enumerate(blocks):
            if block.lstrip().startswith(('据原文披露','>','|','```')) or '历史制度安排' in block:
                continue
            if number==7:
                proposal=_RELATED_CHARTER_PROPOSAL.search(block)
                if not proposal or related in block:
                    continue
                previous.append(block)
                clarifier=('该材料列示的是提交股东会审议的章程修订议案。'+related+
                           '章程修订的股东会表决结果以决议公告为准。')
                blocks[index]=block[:proposal.end()]+clarifier+block[proposal.end():]
                continue
            match=_RELATED_COMMITTEE_SETUP.search(block)
            if not match:
                continue
            previous.append(block)
            note=related if needs_reference else ''
            blocks[index]=block[:match.start()]+'曾'+match[0]+note+block[match.end():]
            needs_reference=False
        section='\n\n'.join(blocks)
    heading='### 组织架构合理性\n'
    if number==4 and heading in section and '现行监督架构' not in section and (status or related):
        section=section.replace(heading,heading+'\n**现行监督架构**。'+status+related+'\n',1)
    return section,previous


def replayed_supervisory_block(block, chapter, section, transition):
    """Return the same source-backed edit only if the report shows the decision."""
    _,related=transition
    if not related or '关联交易控制委员会' not in block:
        return block
    day=related[:10]
    sid=related.rsplit('[',1)[-1].rstrip(']')
    if not _cites_related_committee_decision(section,day,sid):
        return block
    # The chapter already cites the decision. Compare only the changed wording.
    corrected,_=align_supervisory_transition(block,7 if chapter==7 else 4,transition)
    return corrected


def issuer(source,target,hosts):
    meta=get(source,'source_metadata',{}) or {}
    if meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:return False
    host=(urlparse(str(get(source,'url'))).hostname or '').lower().removeprefix('www.')
    if not (host in hosts or any(host==d or host.endswith('.'+d) for d in ('cninfo.com.cn','szse.cn','sse.com.cn','hkexnews.hk'))):return False
    from .company_issuer_identity import publisher_anchor
    # A corporate footer can bind publisher-owned website material. It never
    # overrides a conflicting subsidiary filing heading or a rejected source.
    return bool(publisher_anchor(source,target,{'roots':set(hosts)}))


def roster_rows(pages,period):
    rows=[];active=False;person='';status='';last_page=0
    for page in pages:
        if page['page']>last_page+1:active=False;person='';status=''
        for table in page.get('tables') or []:
            head=''.join(_cell(c) for row in table[:4] for c in row if c)
            if all(x in head for x in ('姓名','职务','任职状态','任期起始')):active=True;person='';status=''
            elif re.search(r'会议届次|会议名称|召开日期|披露日期|会议决议|董事出席会议|出席董事会',head):
                active=False;person='';status=''
            if not active:continue
            for raw_row in table:
                cells=[_cell(c) for c in raw_row if c and _cell(c)]
                if len(cells)>=7 and cells[1] in {'男','女'} and cells[2].isdigit():
                    name,_,_,role,state,start,end=cells[:7]
                    if not iso(start) or not position_role(role):continue
                    person=name;status=state
                elif person and len(cells)>=3 and position_role(cells[0]):
                    role=cells[0]
                    if cells[1] in {'现任','离任','任期满离任'}:state,start,end=cells[1:4] if len(cells)>=4 else ('','','')
                    else:state= status;start,end=cells[1:3]
                    if not iso(start):continue
                    status=state;name=person
                else:continue
                rows.append({'kind':'role','entity':name,'role':role,'status':state,'start':iso(start),'end':iso(end) or end,
                             'period':period,'as_of':period_date(period),'page':page['page'],
                             'fact':name+'：'+role+'；源表状态'+state+'；任期'+start+'至'+end,
                             'evidence_quote':' | '.join(cells),'mode':'法定报告任职表，现任仅指文件基准期'})
        last_page=page['page']
    return rows


def position_role(value):
    """A position may contain 董事; a 董事会会议 is still an event."""
    return bool(value and len(value)<=80 and re.search(ROLE+r'|监事|执行总裁|副总经理',value)
                and not re.search(r'会议|议案|决议|公告|召开|披露日期',value))


def simple_annual_roster_rows(pages,period):
    """Read an explicit name/age/title roster, never an award or meeting list.

    A report period orders disclosures; it does not supply a missing roster
    effective date or tenure. Native names/quotes and source titles are kept.
    """
    rows=[]
    for page in pages:
        text=match_text(page['text'])
        head=re.search(r'姓名\s*(?:[（(]\d+[）)]\s*)?年龄\s+(?:职位|职务)(?:\s*[╱/／]\s*职衔)?',text)
        if not head:continue
        context=text[max(0,head.start()-450):head.start()]
        if not re.search(r'董事[、，,及和\s]+高级管理人员',context) or re.search(r'候选|候任|拟聘',context):continue
        stop=re.search(r'(?m)^\s*†\s*[\u4e00-\u9fff]|履历资料|简历资料|注[:：]',text[head.end():])
        end=head.end()+stop.start() if stop else min(len(text),head.end()+2200)
        view=OriginalTextView(page['text'])
        pattern=(r'(?m)^[ \t]*(?P<name>[\u4e00-\u9fff·]{2,12}|[A-Za-z][A-Za-z. \'-]{2,70})[ \t]*'
                 r'(?:\n[ \t]*)?(?:[†*‡]\s*)?(?:\([a-z0-9]+\)\s*)*'
                 r'(?P<age>\d{1,3})[ \t]+(?P<role>[^\n]+)')
        for m in re.finditer(pattern,text[head.end():end]):
            role=m['role'].strip()
            if not position_role(role):continue
            offset=head.end();name=view.quote(offset+m.start('name'),offset+m.end('name')).strip()
            quote=view.quote(offset+m.start(),offset+m.end()).strip()
            rows.append({'kind':'role','entity':name,'role':role,'source_role':view.quote(offset+m.start('role'),offset+m.end('role')).strip(),
                         'source_age':m['age'],'status':'文件列示，名册时点未另载','start':'未绑定任期起始','end':'届期及生效条款按原表脚注核对',
                         'period':period,'as_of':'','document_period_end':period_date(period),'page':page['page'],
                         'roster_format':'simple_annual','temporal_basis':'roster_effective_date_not_stated',
                         'fact':name+'：'+role+'；本轮仅绑定文件列示，完整任期及精确时点待核',
                         'evidence_quote':quote,'mode':'原件姓名/年龄/职衔表；不以财年末代替任职生效日，不认定截至今天仍在任'})
    return rows


def narrative_annual_biographies(pages,names,period):
    if not names:return []
    name_key=lambda name:re.sub(r'\s+',' ',match_text(name)).casefold()
    normalized={name_key(name):name for name in names}
    alternatives='|'.join(re.escape(n).replace(r'\ ',r'\s+') for n in sorted(normalized,key=len,reverse=True))
    raw='';spans=[];active=False
    for page in pages:
        text=page['text'];matching=match_text(text)
        if not active:
            marker=re.search(r'履历资料|简历资料',matching)
            if not marker:continue
            text=OriginalTextView(text).quote(marker.end(),len(matching));active=True
        boundary=re.search(r'(?m)^\s*[B-D][.．]\s*(?:薪酬|报酬|董事会|员工|雇员)',match_text(text))
        if boundary:text=OriginalTextView(text).quote(0,boundary.start())
        spans.append((len(raw),page['page']));raw+=text+'\n'
        if boundary:break
    view=OriginalTextView(raw)
    matches=list(re.finditer(r'(?m)^\s*(?P<name>'+alternatives+r')(?=\s*(?:于|自|为|目前|曾|是|现任|has\b|is\b))',view.text,re.I))
    rows=[]
    for i,m in enumerate(matches):
        end=matches[i+1].start() if i+1<len(matches) else len(view.text)
        block=view.text[m.end():end]
        section=re.search(r'(?m)^\s*[^\n。；]{2,35}(?:合伙|制度|治理|薪酬|提名|委员会|股权激励|董事会)\s*$',block)
        if section:block=block[:section.start()]
        sentences=list(re.finditer(r'[^。]+[。]?',block));chosen=[];used=0
        for sentence in sentences:
            if used+len(sentence[0])>900 or m.end()+sentence.end()-m.start()>1200:break
            if re.search(r'加入|担任|毕业|学位|学历|曾任|历任|供职|任职|负责|大学|学院',sentence[0]):chosen.append(sentence);used+=len(sentence[0])
        if not chosen:continue
        finish=m.end()+chosen[-1].end();start=m.start();quote=view.quote(start,finish).strip()
        page=next(n for offset,n in reversed(spans) if offset<=len(view.quote(0,start)))
        used_pages=[n for offset,n in spans if len(view.quote(0,start))<=offset<len(view.quote(0,finish))]
        rows.append({'kind':'biography','entity':normalized[name_key(m['name'])],'period':period,'as_of':'',
                     'document_period_end':period_date(period),'page':page,'pages':list(dict.fromkeys([page]+used_pages)),
                     'fact':quote,'evidence_quote':quote,'biography_format':'narrative_annual',
                     'mode':'公司年报公开履历原文；既往经历不认定为当前任职或个人绩效'})
    return rows


def registered_roster_rows(governance,sources,target):
    """Reuse verified registration fields without promoting them to current jobs."""
    by_url={str(get(s,'url') or ''):s for s in sources or []};rows=[]
    for row in (governance or {}).get('facts',[]):
        if row.get('kind')!='personnel' or row.get('evidence_scope')!='target_direct' or row.get('eligible_for_report') is False:continue
        source=by_url.get(str(row.get('source_url') or ''));meta=get(source,'source_metadata',{}) or {}
        if meta.get('tool')!='get_key_personnel' or meta.get('entity_validation')!='verified':continue
        url=str(get(source,'url') or '')
        if not (url.startswith('structured://') or str(meta.get('content_kind') or '').startswith('structured_data')):continue
        fields,_=read_fields(source_body(source)[0])
        if compact(fields.get('企业名称',''))!=compact(target):continue
        name,role=str(row.get('entity') or ''),str(row.get('role') or '')
        if not present(name) or not present(role) or len(role)>160 or re.search(r'会议|议案|决议|公告|召开|披露日期',role):continue
        period=str(row.get('period') or '')
        if period in {'数据基准日未载','未载','未披露'}:period=''
        rows.append({**row,'kind':'registered_role','as_of':'','period':period,
                     'temporal_basis':'platform_registered_snapshot' if period else 'undated_platform_snapshot',
                     'fact':name+'：平台本次返回的主要人员原职务字段为'+role+'；数据基准日'+(period or '未载')+'。',
                     'mode':'已核对目标企业名称的平台注册主要人员表；不等于独立工商档案核查、正式任命或完整现任团队'})
    return rows


def platform_team_profiles(cleaned,sources,target):
    """Keep explicitly returned team descriptions separate from formal jobs."""
    cards=defaultdict(list)
    for c in cleaned.get('facts') or []:
        if (isinstance(c,dict) and EID.fullmatch(str(c.get('evidence_id') or ''))
                and c.get('eligible_for_report') is not False
                and c.get('evidence_scope')=='target_direct'
                and c.get('entity_match') not in {'mismatch','ambiguous','out_of_scope'}
                and c.get('source_entity_validation')!='rejected'):
            cards[str(c.get('source_url') or '')].append(c)
    result=[];seen=set()
    for source in sources or []:
        url=str(get(source,'url') or '');meta=get(source,'source_metadata',{}) or {}
        if (meta.get('provider')!='xiniu' or meta.get('tool')!='get_company_info'
                or meta.get('entity_validation')!='verified' or not url.startswith('structured://') or not cards[url]):continue
        raw=source_body(source)[0];fields,rows=read_fields(raw)
        if compact(fields.get('企业名称',''))!=compact(target):continue
        c=cards[url][0]
        for row in rows:
            if not all(k in row for k in ('职位','姓名','教育经历','介绍')):continue
            name,role=str(row['姓名']),str(row['职位'])
            if not present(name) or not present(role) or len(name)>80 or len(role)>160:continue
            quote=next((line.strip() for line in raw.splitlines() if line.strip().startswith('|') and name in line and role in line),'')
            key=(name,role,row['教育经历'],row['介绍'])
            if not quote or key in seen:continue
            seen.add(key)
            result.append({'kind':'platform_team_profile','entity':name,'role':role,'education':row['教育经历'],
                           'profile':row['介绍'],'period':fields.get('数据日期') or '', 'as_of':'',
                           'fact':name+'；平台职位原字段：'+role+'；平台教育原字段：'+row['教育经历']+'；平台介绍：'+row['介绍'],
                           'evidence_quote':quote,'source_url':url,'source_title':c.get('source_title',''),
                           'evidence_id':c['evidence_id'],'evidence_ids':[c['evidence_id']],'evidence_scope':'target_direct',
                           'mode':'平台二次整理的团队人物描述；非独立履历核验、正式任命或截至查询日的完整现任团队'})
    return result


def change_rows(pages,period):
    rows=[];person=''
    for page in pages:
        for table in page.get('tables') or []:
            head=''.join(_cell(c) for row in table[:2] for c in row if c)
            if not all(x in head for x in ('姓名','担任的职务','类型','日期','原因')):continue
            for raw_row in table:
                c=[_cell(x) for x in raw_row if x is not None]
                nonempty=[x for x in c if x]
                if len(nonempty)==5 and iso(nonempty[3]):person,role,action,when,reason=nonempty
                elif person and len(nonempty)==4 and iso(nonempty[2]):role,action,when,reason=nonempty
                else:continue
                rows.append({'kind':'change','entity':person,'role':role,'action':action,'start':iso(when),'as_of':iso(when),
                             'period':period,'reason':reason,'page':page['page'],'mode':'法定报告人员变动表',
                             'fact':person+'：'+role+'；'+action+'；'+when+'；原因原文：'+reason,'evidence_quote':' | '.join(nonempty)})
    return rows


def appointments(pages,raw):
    when=announcement_date(raw)
    if not when:return []
    rows=[]
    # Signature dates identify the announcement, while each action must be
    # an adopted resolution or an explicitly elected candidate.
    for page in pages:
        t=_cell(page['text'])
        for m in re.finditer(r'(?:董事会同意|同意)(?:选举|聘任)(?P<names>(?:'+PERSON+r'(?:先生|女士)[、，,]?)+)为(?P<role>[^，。；（(]{2,45})',t):
            role=re.sub(r'^本?公司','',m['role'])
            # Board ordinal is context, not part of a position name.
            role=re.sub(r'^第[一二三四五六七八九十0-9]+届董事会','',role)
            if not re.fullmatch(ROLE+r'(?:(?:兼|及|、|和)'+ROLE+r')*',role):continue
            names=re.findall(r'('+PERSON+r')(?:先生|女士)',m['names'])
            term=re.search(r'任期[一二三四五六七八九十两0-9]+年[^。]{0,160}(?:。|$)',t[m.end():])
            for name in names:
                rows.append({'kind':'appointment','entity':name,'role':role,'action':'正式选举/聘任决议','start':when,'end':term[0].rstrip('。') if term else '按原公告任期条款核对',
                             'status':'任命/当选披露','as_of':when,'period':when,'page':page['page'],'fact':m[0],
                             'evidence_quote':m[0],'mode':'公司已通过决议，非候选提名'})
    # Election results can span physical pages; retain the per-row page and
    # role category from the actual adopted proposal, not the word candidate.
    category=''
    for page in pages:
        text=page['text'];flat=_cell(text)
        if '关于公司董事会换届选举非独立董事的议案' in flat and '表决结果：通过' in flat:category='非独立董事'
        for segment in re.split(r'(关于公司董事会换届选举独立董事的议案|关于公司董事会换届选举非独立董事的议案)',text):
            if '换届选举' in _cell(segment) and len(_cell(segment))<40:
                category='非独立董事' if '非独立' in _cell(segment) else '独立董事';continue
            for m in re.finditer(r'('+PERSON+r')(?:先生|女士)[\d,.%\s]+当选',segment):
                if not category:continue
                rows.append({'kind':'appointment','entity':m[1],'role':category,'action':'股东会表决当选','start':when,'end':'按换届公告任期条款核对',
                             'status':'任命/当选披露','as_of':when,'period':when,'page':page['page'],'fact':m[0],
                             'evidence_quote':m[0],'mode':'股东会实际表决结果'})
    return rows


def disclosed_president_handover(sources, target, citations):
    """Read a linked resignation, interim appointment and subsequent handover."""
    from .company_source_review import evidence_id

    resignation = re.compile(
        rf'(?P<when>{DATE})收到公司董事兼总裁(?P<name>{PERSON})先生提交的书面辞职函'
        r'[^。]{0,90}辞去所担任的公司总裁职务[^。]{0,80}自辞职函送达公司董事会之日起生效。')
    interim = re.compile(
        rf'(?P<month>\d{{1,2}})月(?P<day>\d{{1,2}})日召开[^。]{{0,36}}会议，决定聘任'
        rf'(?P<name>{PERSON})先生担任公司总裁。')
    successor = re.compile(
        rf'(?P<decision>{DATE})召开[^。]{{0,36}}会议，公司决定聘任董事长(?P<name>{PERSON})先生兼任公司总裁。'
        rf'(?P<outgoing>{PERSON})先生自(?P<effective>{DATE})起不再担任公司总裁职务。')
    hosts = _issuer_hosts(sources,target)
    candidates = set()
    for source in sources:
        source_id=evidence_id(source)
        if source_id not in citations or source_body(source)[1]=='discovery_summary' or not issuer(source,target,hosts):
            continue
        title=compact(get(source,'title'))
        annual=re.fullmatch(re.escape(compact(target))+r'(20\d{2})年年度报告',title)
        if not annual:
            continue
        pages=document_pages(source)
        for page in pages:
            body=re.sub(r'\s+','',page['text'])
            first=resignation.search(body)
            if not first:
                continue
            second=interim.search(body,first.end(),min(len(body),first.end()+140))
            if not second:
                continue
            third=successor.search(body,second.end(),min(len(body),second.end()+240))
            if not third or third['outgoing']!=second['name']:
                continue
            left=iso(first['when'])
            appointed=iso(f"{annual[1]}年{second['month']}月{second['day']}日")
            decided=iso(third['decision'])
            outgoing=iso(third['effective'])
            if not (left.startswith(annual[1]) and left<=appointed<=decided<=outgoing
                    and len({first['name'],second['name'],third['name']})==3):
                continue
            # The outgoing officer's last date and the successor's start are
            # distinct facts. Require the incoming officer's roster date too.
            roster=re.compile(rf'(?m)^[ \t]*{re.escape(third["name"])}[ \t]+董事长'
                              rf'[^\n]{{0,120}}(?:\n[ \t]*)?总裁[ \t]+({DATE})')
            confirmed={iso(m[1]) for p in pages for m in roster.finditer(p['text'])}
            if confirmed=={outgoing}:
                candidates.add((first['name'],second['name'],third['name'],left,appointed,decided,outgoing,
                                source_id,page['page']))
    facts={candidate[:7] for candidate in candidates}
    return min(candidates) if len(facts)==1 else None


def align_president_handover(section, sources, target, *, save_svg=None):
    handover=disclosed_president_handover(sources,target,{eid.upper() for eid in cited_evidence_ids(section)})
    if not handover:
        return section,[]
    first,second,third,left,appointed,decided,effective,eid,page=handover
    cite=f'[{eid}]'
    term=f'{int(effective[:4])}年{int(effective[5:7])}月{int(effective[-2:])}日'
    archive=[]
    for old,new in (
        (f'{third}长期担任董事长兼总裁',f'{third}担任董事长，并于{term}起再次兼任总裁{cite}'),
        (f'{third}继续担任董事长兼总裁',f'{third}于{term}起再次兼任总裁{cite}'),
        (f'**{third}**：继续担任董事长兼总裁。',f'**{third}**：继续担任董事长，于{term}起再次兼任总裁。{cite}'),
        ('现任公司董事长，已离任总裁职务', '2024年报所载职务为董事长，当期已离任总裁职务'),
    ):
        for line in section.splitlines():
            if old in line and (old.lstrip('*').startswith(third) or (third in line and '2024年年度报告' in line)):
                archive.append(line)
                section=section.replace(line,line.replace(old,new),1)
    heading='### '+HEADINGS[1]
    title='总裁交接（按生效与决议日期）'
    if heading in section and (archive or save_svg):
        rows=[
            [left,f'{first}辞去总裁，辞职函送达当日生效'],
            [appointed,f'董事会决定聘任{second}担任总裁'],
            [decided,f'董事会决定聘任董事长{third}兼任总裁'],
            [effective,f'{second}卸任总裁，{third}自该日起兼任总裁'],
        ]
        intro='**'+title+'**\n\n'
        table='\n'.join(_table(['日期','事项'],rows))
        note=f'\n\n来源：年度报告治理说明及任职表，治理说明见 PDF 第 {page} 页。{cite}'
        previous=intro+table+note
        if save_svg and (previous in section or title not in section):
            from .company_optional_visuals import render_svg
            try:
                asset=save_svg(render_svg('timeline',[(row,[eid]) for row in rows],numbered_sources=False))
            except Exception:
                asset=None
            if asset:
                visual=f'![{title}]({asset})'+note
                if previous in section:
                    return section.replace(previous,visual,1),[*archive,previous]
                return section.replace(heading,heading+'\n\n'+visual,1),[*archive,previous]
        if title not in section:
            section=section.replace(heading,heading+'\n\n'+previous,1)
    return section,archive


def align_history_governance_dates(section, sources, target):
    """Split a mixed-year recap when both years are bound to issuer filings."""
    mixed = re.compile(
        rf'在资本运作与公司治理方面，(?P<year>20\d{{2}})年发生显著变动：'
        rf'(?P<outgoing>{PERSON})辞去总裁职务，(?P<incoming>{PERSON})兼任总裁；'
        rf'(?P<director>{PERSON})当选独立董事，(?P<supervisor>{PERSON})当选监事会主席。')
    match = mixed.search(section)
    if not match:
        return section, []

    citations = {eid.upper() for eid in cited_evidence_ids(section)}
    handover = disclosed_president_handover(sources, target, citations)
    if not handover or (handover[0], handover[2], handover[3][:4], handover[6][:4]) != (
            match['outgoing'], match['incoming'], match['year'], match['year']):
        return section, []

    from .company_source_review import evidence_id

    prior_year = str(int(match['year']) - 1)
    prior_title = compact(target) + prior_year + '年年度报告'
    positions = re.compile(
        rf'(?m)^\s*(?:{re.escape(match["director"])}[ \t]+独立董事|'
        rf'{re.escape(match["supervisor"])}[ \t]+监事会主席)[ \t]+选举[ \t]+新聘任[ \t]*$')
    hosts = _issuer_hosts(sources, target)
    prior_eids = []
    for source in sources:
        eid = evidence_id(source)
        if (eid not in citations or compact(get(source, 'title')) != prior_title
                or source_body(source)[1] == 'discovery_summary' or not issuer(source, target, hosts)):
            continue
        matched = {line.split()[0] for page in document_pages(source) for line in positions.findall(page['text'])}
        if matched == {match['director'], match['supervisor']}:
            prior_eids.append(eid)
    if len(set(prior_eids)) != 1:
        return section, []

    revised = (
        f'{prior_year}年度，{match["director"]}当选独立董事，{match["supervisor"]}当选监事会主席。[{prior_eids[0]}]'
        f'{match["year"]}年，{match["outgoing"]}辞去总裁职务，董事会于{handover[4]}决定聘任{handover[1]}担任总裁。'
        f'{match["incoming"]}于'
        f'{handover[6]}起再次兼任总裁，交接过程见第7章。[{handover[7]}]'
    )
    return section[:match.start()] + revised + section[match.end():], [
        '已校正的旧句（任职年份混写，以正文为准）\n' + match[0]]


_OLD_HANDOVER_RECAP='已校正的旧表述（总裁交接次序以正文为准）\n'


def complete_president_handover_summary(section, sources, target, chapter):
    """Restore the intermediate appointment when a recap skips or reverses it."""
    if not re.search(r'(?:辞去总裁职务|原总裁.{2,8}因工作调动离任)',section):
        return section,[]
    handover=disclosed_president_handover(sources,target,{eid.upper() for eid in cited_evidence_ids(section)})
    if not handover:
        return section,[]
    first,second,third,left,appointed,_,effective,eid,page=handover
    title=f'（年报 PDF 第 {page} 页）。[{eid}]'
    if chapter==3:
        intermediate=rf'董事会于{re.escape(appointed)}决定聘任{re.escape(second)}担任总裁。'
        recap=re.compile(rf'{left[:4]}年，{re.escape(first)}辞去总裁职务，(?:{intermediate})?{re.escape(third)}于'
                         rf'(?P<effective>{DATE})起再次兼任总裁，交接过程见第7章。\[{eid}\]')
        replacement=(f'{left}，{first}辞去总裁职务。{appointed}，董事会决定聘任{second}担任总裁。'
                     f'{effective}起，{third}再次兼任总裁，交接过程见第7章{title}')
    else:
        recap=re.compile(rf'原总裁{re.escape(first)}因工作调动离任，{re.escape(third)}重新聘任为总裁；'
                         rf'{re.escape(second)}先被聘任为总裁后亦因工作调动离任，随后由{re.escape(third)}接任。')
        replacement=(f'{left}，{first}辞去总裁职务。{appointed}，董事会决定聘任{second}担任总裁。'
                     f'{effective}起，{second}不再担任总裁，{third}兼任总裁{title}')
    archive=[]
    revised=[]
    for line in section.splitlines(keepends=True):
        match=recap.search(line)
        if (match and not line.lstrip().startswith(('|','>','据原文披露'))
                and (chapter!=3 or iso(match['effective'])==effective)):
            archive.append(_OLD_HANDOVER_RECAP+line.rstrip())
            line=line[:match.start()]+replacement+line[match.end():]
        revised.append(line)
    return ''.join(revised),archive


def replayed_president_handover_lines(section, archived, sources, target, chapter):
    verified={}
    for block in archived:
        if not block.startswith(_OLD_HANDOVER_RECAP):
            continue
        previous=block.removeprefix(_OLD_HANDOVER_RECAP)
        if '\n' in previous:
            continue
        corrected, retired=complete_president_handover_summary(previous,sources,target,chapter)
        if retired==[block] and section.splitlines().count(corrected)==1:
            verified[previous]=corrected
    return verified


def biography_rows(pages,names,period,target):
    text='';spans=[]
    prose_pages=without_sequence_footers(pages)
    for page in prose_pages:
        body=_prose(_clean(page['text'],target));spans.append((len(text),page['page']));text+=body+'\n'
    alternatives='|'.join(re.escape(n) for n in sorted(names,key=len,reverse=True))
    if not alternatives:return []
    pattern=r'(?P<name>'+alternatives+r')(?:先生|女士)?[，,](?=[男女一二三四五六七八九十〇零0-9]|中国|硕士|博士)'
    matches=list(re.finditer(pattern,text));rows=[]
    for i,m in enumerate(matches):
        block=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]
        # Qualifying declarations are separate from professional experience.
        block=re.split(r'截至目前|且不存在以下|与持有公司|董事、高级管理人员报告期内',block)[0]
        selected=[];last_offset=0
        for match in re.finditer(r'[^。；]+[。；]?',block):
            sentence=match[0]
            if not re.search(r'毕业|学位|学历|曾任|历任|加入|创办|创立|任职|供职|现任|负责|担任',sentence):continue
            if re.search(r'入选|榜单|最具影响力|法》|任职资格',sentence):continue
            if sum(map(len,selected))+len(sentence)>680:break
            selected.append(sentence);last_offset=match.end()
        fact=_prose(''.join(selected)).strip()
        if not fact:continue
        page=next(n for start,n in reversed(spans) if start<=m.start())
        end=m.end()+last_offset;used=[n for start,n in spans if m.start()<=start<=end]
        rows.append({'kind':'biography','entity':m['name'],'period':period,'as_of':period_date(period) or period,
                     'page':page,'pages':list(dict.fromkeys([page]+used)),'fact':fact,'evidence_quote':fact,
                     'source_text_transformations':[change for p in prose_pages if p['page'] in [page]+used
                                                    for change in p.get('source_text_transformations',[])],
                     'mode':'公司公开履历自述，历史经历不等于现职或个人业绩核验'})
    return rows


def relationship_rows(pages,names,period,target):
    rows=[];context='';context_age=0
    for page in pages:
        text=_cell(_clean(page['text'],target))
        for sentence in re.split(r'(?<=[。；])',text):
            context_age+=len(sentence)
            if context_age>2000:context=''
            for n in names:
                if re.search(re.escape(n)+r'(?:先生|女士)，[一二三四五六七八九十〇零0-9]',sentence):context=n;context_age=0
            sentence=re.split(r'且不存在以下情形',sentence)[0]
            sentence=re.sub(r'^.*?关联关系或一致行动的说明\d*[、.]?','',sentence)
            mentioned=sorted((n for n in names if n in sentence),key=sentence.find)
            abbreviated=re.match(r'^([\u4e00-\u9fff])(?:先生|女士)',sentence)
            if abbreviated:
                if not context or not context.startswith(abbreviated[1]):continue
                if context not in mentioned:mentioned=[context]+mentioned
            if len(mentioned)<2 or not re.search(r'兄弟|兄长|姐妹|夫妻|父子|父女|母子|母女|表兄|表姐|表弟|表妹|表亲|亲属|一致行动',sentence):continue
            if not 10<=len(sentence)<=550:continue
            rows.append({'kind':'relationship','entity':'、'.join(mentioned),'subject':context if abbreviated else mentioned[0],
                         'period':period,'as_of':period_date(period) or period,
                         'page':page['page'],'fact':sentence,'evidence_quote':sentence,'mode':'公司明确关系披露，非派系或利益输送认定'})
    return rows


def outside_roles(pages,period):
    rows=[];active=False;category='';last=0
    for page in pages:
        if page['page']>last+1:active=False
        for table in page.get('tables') or []:
            header=''.join(_cell(c) for row in table[:3] for c in row if c)
            if '任职人员姓名' in header and ('股东单位名称' in header or '其他单位名称' in header):
                active=True;category='股东单位' if '股东单位名称' in header else '其他单位'
            elif any(w in header for w in ('税前报酬','董事出席','任职状态')):active=False
            if not active:continue
            for raw_row in table:
                c=[_cell(x) for x in raw_row if x and _cell(x)]
                if len(c)!=6 or not re.search(ROLE+r'|主席|总经理|合伙人',c[2]) or c[-1] not in {'是','否'}:continue
                if not re.fullmatch(PERSON,c[0]) or not re.search(r'20\d{2}',c[3]):continue
                rows.append({'kind':'outside_role','entity':c[0],'organisation':c[1],'role':c[2],'start':iso(c[3]) or c[3],
                             'end':iso(c[4]) or c[4],'remunerated':c[5],'period':period,'as_of':period_date(period),
                             'page':page['page'],'fact':' | '.join(c),'evidence_quote':' | '.join(c),
                             'mode':category+'任职字段，不推导控制权或商业合作'})
        last=page['page']
    return rows


def build_management_package(cleaned,target,sources=None,*,limit=160000,governance=None):
    by_url=defaultdict(list)
    for c in cleaned.get('facts') or []:
        if isinstance(c,dict) and EID.fullmatch(str(c.get('evidence_id') or '')):by_url[str(c.get('source_url') or '')].append(c)
    hosts=_issuer_hosts(sources,target);records=[];documents=[];counts=Counter()
    for source in sources or []:
        raw,origin=source_body(source);url=str(get(source,'url'))
        if origin=='discovery_summary' or not issuer(source,target,hosts):continue
        cards=[c for c in by_url[url] if c.get('eligible_for_report') is not False and c.get('entity_match') not in {'mismatch','ambiguous','out_of_scope'} and c.get('source_entity_validation')!='rejected']
        if not cards:continue
        c=cards[0];period=_filing_period({'content':raw,'title':''}) or announcement_date(raw)
        if not period:continue
        pages=document_pages(source);roster=roster_rows(pages,period)
        simple=simple_annual_roster_rows(pages,period) if not roster and '财年' in period else []
        base=roster+simple+change_rows(pages,period)+outside_roles(pages,period)
        if not _filing_period({'content':raw,'title':''}):base+=appointments(pages,raw)
        documents.append((c,pages,period,{r['entity'] for r in simple}));records.extend((c,r) for r in base)
        ext=(get(source,'source_metadata',{}) or {}).get('document_extraction') or {}
        counts['omitted_pages']+=int(ext.get('omitted_pages') or 0);counts['needs_ocr_pages']+=len(ext.get('needs_ocr_pages') or [])
        counts['table_pages_pending']+=len((ext.get('management_tables') or {}).get('pending_pages') or [])
    names={r['entity'] for c,r in records if r['kind'] in {'role','change','appointment'}}
    for c,pages,period,simple_names in documents:
        bios=biography_rows(pages,names,period,target)
        bios+=narrative_annual_biographies(pages,simple_names-{r['entity'] for r in bios},period)
        records.extend((c,r) for r in bios+relationship_rows(pages,names,period,target))
    unique=[];seen={}
    for c,r in records:
        key=json.dumps({k:v for k,v in r.items() if k not in {'page','pages','evidence_quote'}},ensure_ascii=False,sort_keys=True)
        location={'evidence_id':c['evidence_id'],'source_url':c['source_url'],'page':r['page'],'pages':r.get('pages') or [r['page']]}
        if key in seen:
            seen[key]['evidence_ids']=list(dict.fromkeys(seen[key]['evidence_ids']+[c['evidence_id']]))
            if location not in seen[key]['evidence_locations']:seen[key]['evidence_locations'].append(location)
            counts['duplicate_claim']+=1;continue
        r.update(evidence_id=c['evidence_id'],evidence_ids=[c['evidence_id']],source_url=c['source_url'],source_title=c.get('source_title',''),evidence_scope='target_direct')
        r['evidence_locations']=[location]
        seen[key]=r;unique.append(r)
    selected=[]
    for kind in ('role','appointment','change'):
        selected.extend(r for r in unique if r['kind']==kind)
    relations={}
    for r in sorted([r for r in unique if r['kind']=='relationship'],key=lambda x:x['as_of'],reverse=True):
        key=tuple(sorted(r['entity'].split('、')))
        previous=relations.get(key)
        if previous is None:relations[key]=[r]
        elif r['as_of']==previous[0]['as_of'] and r['fact'] not in {x['fact'] for x in previous}:previous.append(r)
        else:counts['older_or_duplicate_relationship']+=1
    for rows in relations.values():selected.extend(rows)
    # Keep each named person's latest biography. Do not reduce the roster to
    # financial signatories, or carry a prior director class into a new term.
    bios={}
    for r in sorted([r for r in unique if r['kind']=='biography'],key=_observation_date,reverse=True):bios.setdefault(r['entity'],r)
    selected.extend(bios.values())
    selected.extend([r for r in unique if r['kind']=='outside_role'][:24])
    registered=[];platform_profiles=[]
    if not any(r['kind'] in {'role','appointment'} for r in selected):
        registered=registered_roster_rows(governance,sources,target)
        selected.extend(registered)
        platform_profiles=platform_team_profiles(cleaned,sources,target)
        selected.extend(platform_profiles)
    delivered=[]
    for r in selected:
        if len(json.dumps(delivered+[r],ensure_ascii=False))<=max(0,limit-4000):delivered.append(r)
        else:counts['budget_excluded']+=1
    gaps=['补核报告基准日之后的任命、续聘、辞任及生效条件；文件中的“现任”不保证截至今天仍在任。',
          '核对关键岗位实际授权、继任梯队、交接及履职结果；团队履历和集团业绩不能直接证明个人贡献或团队掌控力。',
          '对具体管理人员核对事件主体、日期、程序阶段、责任与处置结果；关联企业数量、同姓、共同任职或亲属关系本身不等于派系、腐败或利益输送。',
          '工商人员、董事会、法定高管及财务签署人范围分别核对，不把单一接口名单视为完整团队。']
    if counts['table_pages_pending']:gaps.append('部分人员表格页尚未完成单元格提取；未选到任职字段不能写为企业未披露。')
    if counts['omitted_pages']:gaps.append('原件提取尚未覆盖全文；仅以已取得原页作核对。')
    if counts['needs_ocr_pages']:gaps.append(pending_ocr_notice(sources,'低文字页尚未执行OCR，不能据此认定缺少履历或人员信息。'))
    if counts['budget_excluded']:gaps.append('本章预算未容纳全部已识别记录，不能根据展示名单推断其余岗位不存在。')
    if any(r.get('roster_format')=='simple_annual' for r in delivered):gaps.append('简式年报名册的完整任期与精确时点尚未逐人绑定；届期及生效条款需结合原表脚注复核，不把财年截止日当任职生效日。')
    if registered:gaps.append('本次已得平台注册主要人员记录，但正式任命、完整任期和个人履历仍待核对；登记职务不直接等于创始人、业务负责人、实际控制人或完整现任团队。')
    if platform_profiles:gaps.append('平台团队描述与登记人员范围不同，未逐人核验学历、经历及离职/在任时间；不将创始人描述替代登记职务或实际控制证明。')
    from .company_selection_audit import selection_audit
    return {'version':VERSION,'target_name':target,'facts':delivered,'information_gaps':gaps,
            'selection_audit':selection_audit(records+registered+platform_profiles,delivered),
            'diagnostic':{'candidate_claims':len(records)+len(registered)+len(platform_profiles),'delivered_claims':len(delivered),'by_kind':dict(Counter(r['kind'] for r in delivered)),'filters':dict(counts)}}


def _observation_date(row):
    return row.get('as_of') or row.get('document_period_end') or ''


def latest_roles(records):
    announcements=[r for r in records if r['kind']=='appointment']
    board_elections=[r for r in announcements if r['action']=='股东会表决当选']
    dates={r['as_of'] for r in board_elections}
    reset=max((d for d in dates if {'独立董事','非独立董事'}<={r['role'] for r in board_elections if r['as_of']==d}),default='')
    people=defaultdict(list)
    candidates=[r for r in records if r['kind'] in {'role','appointment'}]
    for r in records:
        if r['kind']=='change' and re.search(r'离任|辞任|辞职|解聘|免职|聘任|被选举',r['action']):
            leaving=bool(re.search(r'离任|辞任|辞职|解聘|免职',r['action']))
            candidates.append({**r,'status':'离任' if leaving else '变动表任职披露','end':r['start'] if leaving else '源表未载终止日'})
    for r in sorted(candidates,key=lambda r:(_observation_date(r),r['kind']=='appointment'),reverse=True):
        if not position_role(r['role']):continue
        for role in re.split(r'、|兼|及',r['role']):
            # A chair appointment does not itself reclassify independent vs
            # non-independent directorship, and a company secretary is not
            # automatically replaced by a board-secretary appointment.
            family=('board_secretary' if role=='董事会秘书' else
                    'company_secretary' if role=='公司秘书' else
                    'board_leadership' if '董事长' in role else
                    'board_class' if '董事' in role else
                    'vice_president' if '副总裁' in role else role)
            people[r['entity']].append({**r,'role':role,'family':family})
    result=[]
    for person,rows in people.items():
        newest={family:max(_observation_date(r) for r in rows if r['family']==family) for family in {r['family'] for r in rows}}
        chosen=[r for r in rows if _observation_date(r)==newest[r['family']] and r.get('status') not in {'离任','任期满离任'}]
        if reset:chosen=[r for r in chosen if _observation_date(r)>=reset or r['family'] not in {'board_class','board_leadership'}]
        if chosen:result.append((person,chosen))
    return result


def _locations(rows):
    """Cite a source once with all supporting physical pages."""
    locations={}
    for r in rows:
        # The physical page here belongs to the primary original. Alternate
        # sources may paginate differently; keep their individual locations
        # in the package instead of attaching this page to every citation.
        for eid in r['evidence_ids'][:1]:
            locations.setdefault(eid,[])
            for page in r.get('pages') or [r['page']]:
                if page not in locations[eid]:locations[eid].append(page)
    return '；'.join('['+eid+']（物理页'+ '、'.join(map(str,sorted(pages)))+'）' for eid,pages in locations.items())


def _term_text(row):
    # Attachment pointers are not tenure terms. The complete untouched field
    # remains in the evidence package alongside the original page and quote.
    text=re.sub(r'（[^（）]*简历详见附件[^（）]*）','',row.get('end') or '').strip()
    if not text or text.startswith('按'):
        return '终止条款待按原公告核对'
    return text


def _role_parts(row):
    return [x for x in re.split(r'、|兼|及',row['role']) if x]


def render_management(p):
    facts=p['facts'];lines=['## 7. '+TITLE,'','### '+HEADINGS[0],'']
    roster=latest_roles(facts);bios={r['entity']:r for r in facts if r['kind']=='biography'}
    if roster:
        lines+=['已得任职披露涉及'+str(len(roster))+'名人员，含董事、高管及其他岗位；不将此数直接当作完整法定高管人数。','']
        if any(r.get('roster_format')=='simple_annual' for _,rows in roster for r in rows):
            lines+=['简式年报名册仅表示原件列示；其完整任期和精确时点未逐人绑定。财年截止日只用于排列文件期，不当任职生效日；个别届期及生效信息仍需结合原表脚注核对。','']
        shared={r['period'] if r['kind']=='role' else r['as_of'] for _,rows in roster for r in rows}
        common_date=next(iter(shared)) if len(shared)==1 else ''
        if common_date:lines+=['下表各岗位已得最新任职披露的公告日／文件期均为'+common_date+'；任期条款集中列于表后，履历仅摘录教育及既往经历。','']
        lines+=_table(['姓名','职务／披露时点','履历要点（公司自述）','出处'],[
            [name,'；'.join(dict.fromkeys(r['role']+('' if common_date else '（'+(r['period'] if r['kind']=='role' else r['as_of'])+'）') for r in rows)),
             biography_excerpt(bios[name],rows) if name in bios else '未选到可绑定个人的履历，不能据此认定公司未披露。',
             _locations(rows+([bios[name]] if name in bios else []))] for name,rows in roster])
        terms={}
        for name,rows in roster:
            for r in rows:
                key=(r['start'],_term_text(r))
                terms.setdefault(key,[]).append(r)
        lines+=['','任期对应（共同条款只列一次；不推算日历终止日）：','']
        lines+=_table(['起始字段','对应人员及职务','终止字段／条款','出处'],[
            [key[0],'；'.join(name+'（'+'、'.join(dict.fromkeys(r['role'] for r in rows if r['entity']==name))+'）' for name in dict.fromkeys(r['entity'] for r in rows)),key[1],_locations(rows)]
            for key,rows in terms.items()])
        lines+=['','任职表保留各职位的最新已得披露，文件时点不同不保证同时有效，亦不保证今天状态。董事类别、董事长/副董事长、董秘/公司秘书分别更新，不由一个岗位的续聘推断其他岗位续任或董事类别变更。年报标签指该文件任职披露，未另认定为精确年末时点；任期起始字段不直接当本届董事会统一起始日。财务签署人名单不代表完整高管名单。']
    else:lines+=['尚未形成可绑定任职时点的正式人员表；不以搜索简介或财务签字名单补造完整团队。']
    limits=p.get('diagnostic',{}).get('filters',{})
    if limits.get('needs_ocr_pages') or limits.get('table_pages_pending'):
        lines+=['','部分人员原页尚未完成文字或表格提取，未取得的任职字段不能写为企业未披露。']
        if limits.get('needs_ocr_pages'):
            lines+=['低文字页尚未执行OCR。']
    registered=[r for r in facts if r['kind']=='registered_role']
    if registered:
        lines+=['','本次平台返回的主要人员登记快照（独立列示，不当作正式任命或完整现任团队）：','']
        lines+=_table(['姓名','平台原职务字段','数据基准日及边界','出处'],[
            [r['entity'],r['role'],(r['period'] or '未载')+'；仅为本次平台返回登记记录',refs(r)] for r in registered])
        lines+=['','数据基准日未载时不能按查询日认定仍在任。登记职务、业务负责人、创始人及实际控制人分别核对，不将“财务负责人”直接改写为CFO，也不由登记名册推断个人贡献或团队稳定性。']
    profiles=[r for r in facts if r['kind']=='platform_team_profile']
    if profiles:
        lines+=['','平台另载团队人物描述（与上面的登记人员范围不同，未经独立履历核验）：','']
        lines+=_table(['姓名','平台职位／教育原字段','平台介绍原文','日期及边界／来源'],[
            [r['entity'],r['role']+'；'+r['education'],r['profile'],(r['period'] or '数据基准日未载')+'；平台二次整理，任职/离职时间待核；'+refs(r)] for r in profiles])
        lines+=['','原职务中的“已离职”等限定按平台返回保留，不推定具体离职日期或团队流失率；创始人、技术负责人、登记人员及实际控制人分别核对。此表不证明其学历经历、个人绩效或截至查询日仍在任。']
    lines+=['','### '+HEADINGS[1],'']
    changes=[r for r in facts if r['kind'] in {'change','appointment'}]
    if changes:
        latest={(name,r['as_of'],r['role']) for name,rows in roster for r in rows}
        represented=[r for r in changes if r['kind']=='appointment' and all((r['entity'],r['as_of'],role) in latest for role in _role_parts(r))]
        summaries={}
        for r in represented:summaries.setdefault((r['start'],r['action']),[]).append(r)
        for key,rows in summaries.items():
            lines+=['- '+key[0]+'：'+key[1]+'，涉及'+str(len({r['entity'] for r in rows}))+'名人员；具体人员、岗位及任期见上表。'+_locations(rows)]
        changes=[r for r in changes if r not in represented]
        grouped={}
        for r in sorted(changes,key=lambda x:x['start'],reverse=True):
            key=(r['start'],r['role'],r['action'],r.get('reason') or r['mode'])
            if key not in grouped:grouped[key]=[r]
            elif r['entity'] not in {x['entity'] for x in grouped[key]}:grouped[key].append(r)
        if grouped:lines+=_table(['人员','职务','日期／动作','原因与边界','出处'],[
            ['、'.join(r['entity'] for r in rows),key[1],key[0]+'；'+key[2],key[3],
             ' '.join(dict.fromkeys(refs(r)+f"（物理页{r['page']}）" for r in rows))] for key,rows in grouped.items()])
        lines+=['','聘任、升迁、岗位调整、换届、治理架构调整与离任分开；候选提名不当正式任职，正常离任不直接判为内斗或动荡。历史人员表不覆盖更新后的董事独立性类别。']
    else:lines+=['未选到可绑定具体人员与日期的变动记录，不等于无变动。']
    lines+=['','### '+HEADINGS[2],'']
    relationships=[r for r in facts if r['kind']=='relationship']
    for r in relationships:
        subject='（'+r['subject']+'相关原文）' if r.get('subject') else ''
        lines+=['- '+r['period']+'公司披露'+subject+'：'+r['fact']+' '+refs(r)+f"（物理页{r['page']}）"]
    outside=[r for r in facts if r['kind']=='outside_role']
    if outside:
        lines+=_table(['人员','披露兼职单位及职务','统计期／任期字段','是否领取报酬津贴','出处'],[
            [r['entity'],r['organisation']+'：'+r['role'],r['period']+'；'+r['start']+'至'+r['end'],r['remunerated'],refs(r)+f"（物理页{r['page']}）"] for r in outside])
    if not relationships and not outside:lines+=['尚未形成可逐项绑定的公开关系/兼职记录；不从关联企业总数补造控制、合作或亲属关系。']
    lines+=['','兼职、教育经历及前雇主可作为后续能力访谈线索，不能据此证明客户资源、商业合作、控制权或个人商业化贡献。股权比例、名义持有人及控制关系以第二章已核对字段为准，不由持股比例阈值或共同创始经历自行认定。',
            '','### '+HEADINGS[3],'','已得履历只支持对应教育、工作经历和岗位职责。公司营收、研发投入、员工规模、估值和展会活动不足以归因到某位高管的战略能力、执行力或利益联盟；仍需具体决策、授权、业务结果及独立反馈核对。',
            '','### '+HEADINGS[4],'','本章尚未形成同时绑定具体人员、事件日期、程序状态和处置结果的独立风险记录，不能据此判断不存在风险。任职资格附件中的“未受处罚/不存在所列情形”属于公司声明，不能改写为本项目完成司法、制裁或廉洁核验，也不能把条款列举当作已发生处罚。公司层面的案件、诉讼数量或数据库自身风险条数不直接归为管理人员个人责任；具体事件见第九章核对与后续穿透。',
            '','供应商、采购与经销商的稳定/无腐败结论不由本章模板示例推导；只有涉及明确管理人员的关系及具体行为证据才能支持相应判断。']
    return '\n'.join(lines)


def biography_excerpt(bio,roles):
    text=bio['fact']
    if bio.get('biography_format')=='narrative_annual':
        sentences=[x.strip() for x in re.findall(r'[^。]+[。]?',text) if x.strip()]
        education=[x for x in sentences if re.search(r'毕业|学位|学历',match_text(x))]
        career=[x for x in sentences if re.search(r'曾任|曾担任|历任|加入|创办|创立|任职|供职',match_text(x))]
        chosen=[]
        for sentence in education[:1]+career[:2]:
            if sentence not in chosen and sum(map(len,chosen))+len(sentence)<=260:chosen.append(sentence)
        prefix='' if {r['as_of'] for r in roles}=={bio['as_of']} else bio['period']+'履历：'
        return prefix+('；'.join(x.rstrip('。') for x in chosen) or '教育及既往经历详见原履历')+'（节选；完整履历见证据包）'
    # Current posts are already in the dated roster and outside-role table.
    # Repeating them here obscures education/prior experience and may revive
    # an older title. Preserve the full biography in the package, not the body.
    text=re.sub(r'(?:现任|目前担任)[^。；]*(?:[。；]|$)','',text)
    text=re.sub(r'(?:自)?[一二三四五六七八九〇零\d]{4}年[^。；]{0,35}至今(?:任|担任)[^。；]*(?:[。；]|$)','',text)
    clauses=[x.strip('，,。；; ') for x in re.split(r'[，,。；;]',text) if x.strip('，,。；; ')]
    matching=match_text if bio.get('biography_format')=='narrative_annual' else lambda x:x
    schools=[x for x in clauses if '毕业' in matching(x)]
    qualifications=[x for x in clauses if re.search(r'学位|学历',matching(x)) and '毕业' not in matching(x)]
    education=schools[:1]+qualifications[:1]
    # Prefer the actual school/degree over birth, nationality, honours or
    # society titles. Prior employment is a separate dated career excerpt.
    career=[x for x in clauses if re.search(r'曾任|历任|加入|创办|创立|任职|供职',matching(x))]
    pieces=[]
    for group in (education[:2],career[:2]):
        for part in group:
            if part not in pieces and sum(map(len,pieces))+len(part)<=140:pieces.append(part)
    excerpt='；'.join(pieces)
    period='' if {r['as_of'] for r in roles}=={bio['as_of']} else bio['period']+'履历：'
    return period+(excerpt or '教育及既往经历详见原履历')+'（节选；完整履历见证据包）'


def management_errors(text,p):
    errors=[]
    if text.strip()!=render_management(p).strip():errors.append('第七章出现未受任职与履历证据支持的改写')
    if not any(r['kind'] in {'role','appointment','change','registered_role','platform_team_profile'} for r in p['facts']):errors.append('第七章尚无可核对的管理团队记录')
    if any(r['kind'] in {'role','appointment','change'} and not position_role(r['role']) for r in p['facts']):errors.append('第七章任职字段含会议或其他非职务内容')
    allowed={e for r in p['facts'] for e in r['evidence_ids']}
    if set(cited_evidence_ids(text))-allowed:errors.append('第七章存在未知证据编号')
    return errors
