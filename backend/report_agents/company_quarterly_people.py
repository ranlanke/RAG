"""Give quarterly headcount and year-to-date net change a common original locator."""

from datetime import date
import re
from urllib.parse import urlsplit

from .company_diligence import exchange
from .company_evidence import document_pages, get, source_body
from .company_source_review import evidence_id
from .company_text import match_compact


_QUARTER_END = {'第一': (3, 31), '第三': (9, 30)}
_Q3_ACTION = '公司持续优化人员结构、升级人才发展体系并加强干部梯队建设'
_EMPLOYEES = re.compile(
    r'员工与组织发展情况(?:报告期内[，,])?(?P<action>[^。]{1,160})。截至报告期末[，,]'
    r'公司员工数量为(?P<count>[\d,]+)人[，,]比(?P<year>20\d{2})年初(?P<direction>减少|增加)(?P<change>[\d,]+)人。'
)
_SOURCE = r'\[E-[0-9A-F]{12}\]'
_LEGACY_Q3 = (
    '报告期内公司持续优化人员结构，升级人才发展体系，并加强干部梯队建设。'
    '截至{date}（报告期末），公司员工数量为{count}人，较{year}年初{direction}{change}人，官方表述称人员规模保持稳定。',
    '公司在报告期内采取了持续优化人员结构、升级人才发展体系以及加强干部梯队建设的策略。'
    '尽管实施了上述人才结构调整措施，公司官方表述称人员规模保持稳定。'
    '具体数据显示，截至{date}（报告期末），公司员工总数为{count}人；'
    '相较于{year}年初，员工数量{direction}了{change}人。'
    '该数据反映了公司在特定期间内通过优化结构和梯队建设对整体人员规模产生的净影响。',
    '截至{date}（报告期末），公司员工总数为{count}人，较{year}年初{direction}{change}人。'
    '公司表示报告期内持续优化人员结构、升级人才发展体系并加强干部梯队建设，人员规模保持稳定。',
)


def quarterly_workforce_sources(sources, target, cutoff=''):
    """Accept one physical disclosure per issuer and quarter without inferring departures."""
    candidates = {}
    for source in sources:
        meta = get(source, 'source_metadata', {}) or {}
        if meta.get('entity_validation') in {'rejected', 'ambiguous', 'related_entity_context'}:
            continue
        owner=match_compact(target)
        title = match_compact(get(source, 'title'))
        heading = re.fullmatch(re.escape(owner) + r'(?:[:：]公司)?(20\d{2})年(第一|第三)季度报告', title)
        if not heading or source_body(source)[1] == 'discovery_summary':
            continue
        url = str(get(source, 'url') or '')
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        public = parsed.scheme == 'https' and not parsed.username and exchange(source)
        if public and cutoff:
            path_date = re.search(r'/(20\d{2}-\d{2}-\d{2})/', parsed.path)
            publication = str(meta.get('publication_date') or (path_date[1] if path_date else ''))
            if not re.fullmatch(r'20\d{2}-\d{2}-\d{2}', publication) or publication > cutoff:
                continue
        pages = document_pages(source)
        year, kind = heading.groups()
        issued_title=f'{owner}{year}年{kind}季度报告'
        covers = [p for p in pages if p['page'] == 1 and issued_title in match_compact(p['text'])]
        if len(covers) != 1:
            continue
        month, day = _QUARTER_END[kind]
        period = date(int(year), month, day)
        if cutoff and period.isoformat() > cutoff:
            continue
        on_pages = [(p['page'], m) for p in pages if not p.get('native_text_issue')
                    for m in _EMPLOYEES.finditer(match_compact(p['text'])) if m['year'] == year]
        if len(on_pages) != 1:
            continue
        physical, row = on_pages[0]
        count, change = (int(row[key].replace(',', '')) for key in ('count', 'change'))
        delta = change if row['direction'] == '增加' else -change
        if count <= max(0, delta) or change <= 0:
            continue
        candidates[evidence_id(source)] = {
            'id': evidence_id(source), 'page': physical, 'public': public, 'year': year, 'kind': kind,
            'date': f'{year}年{month}月{day}日', 'count': f'{count:,}', 'change': f'{change:,}',
            'direction': row['direction'], 'delta': f'{delta:+,}', 'action': row['action'],
        }
    return candidates


def _official_copy(original, snapshots):
    fields = ('date', 'count', 'delta', 'action')
    copies = [candidate for candidate in snapshots.values()
              if candidate['public'] and all(candidate[key] == original[key] for key in fields)]
    if original['public']:
        return original
    return copies[0] if len(copies) == 1 else None


def _q3_paragraph(row):
    return (
        f"截至{row['date']}，公司员工总数{row['count']}人，较{row['year']}年初净{row['direction']}{row['change']}人。"
        f"公司在同一披露中称持续优化人员结构、升级人才发展体系、加强干部梯队建设，并称人员规模保持稳定"
        f"（三季报 PDF 第 {row['page']} 页）。[{row['id']}]"
        "在职人数的净变动只能反映期末规模变化。该页未分别列示离职、招聘和组织范围变动的影响。"
    )


def _q3_actions_match(row):
    return row['kind'] == '第三' and (
        row['action'].replace(',', '').replace('，', '')
        == (_Q3_ACTION.replace('、', '').replace('并', '') + '人员规模保持稳定')
    )


def _legacy_q3_paragraphs(row, target):
    prefix = f"根据{target}{row['year']}年第三季度报告披露，"
    return [prefix + template.format(**row) for template in _LEGACY_Q3]


def project_quarterly_workforce(section, target, sources, cutoff=''):
    """Upgrade a cited copy only when the complete headcount disclosure matches."""
    if '员工' not in section or not sources:
        return section, []
    snapshots = quarterly_workforce_sources(sources, target, cutoff)
    if not snapshots:
        return section, []
    boundaries = re.compile(
        r'截至(?P<date>20\d{2}年9月30日)，公司披露员工总数(?P<count>[\d,]+)人，较(?P<year>20\d{2})年初'
        r'(?P<direction>减少|增加)(?P<change>[\d,]+)人。三季报同时称，' + _Q3_ACTION
        + r'，人员规模“保持稳定”。这一表述与期末人数的净变化应一并理解。'
        r'公开资料未分拆离职、招聘及组织范围变动各自的影响。\[(?P<source>E-[A-F0-9]{12})\]'
    )

    legacy = {}
    for row in snapshots.values():
        if row['public'] and _q3_actions_match(row):
            for paragraph in _legacy_q3_paragraphs(row, target):
                legacy.setdefault(paragraph, set()).add(_q3_paragraph(row))
    archived = []
    lines = section.splitlines(keepends=True)
    for at, line in enumerate(lines):
        raw = line.rstrip('\r\n')
        legacy_body = re.sub(rf'(?:[ \t]*{_SOURCE})+$', '', raw)
        verified = legacy.get(legacy_body, set())
        if len(verified) == 1:
            lines[at] = next(iter(verified)) + line[len(raw):]
            archived.append(raw)
            continue
        match = boundaries.fullmatch(raw)
        if match:
            cited = snapshots.get(match['source'])
            selected = _official_copy(cited, snapshots) if cited else None
            if (selected and _q3_actions_match(selected)
                    and all(selected[key] == match[key] for key in ('date', 'year', 'count', 'direction', 'change'))):
                lines[at] = _q3_paragraph(selected) + line[len(raw):]
                archived.append(raw)
            continue
        match = re.fullmatch(
            rf'\| (20\d{{2}}年3月31日) \| ([\d,]+)人 \| ([+-][\d,]+)人 \| (?:一季报 PDF 第 \d+ 页 )?({_SOURCE}) \|', raw)
        if not match:
            continue
        cited = snapshots.get(match[4][1:-1])
        selected = _official_copy(cited, snapshots) if cited else None
        if not selected or tuple(selected[key] for key in ('date', 'count', 'delta')) != match.groups()[:3]:
            continue
        citation = f"一季报 PDF 第 {selected['page']} 页 [{selected['id']}]"
        updated = f"| {match[1]} | {match[2]}人 | {match[3]}人 | {citation} |"
        if updated != raw:
            lines[at] = updated + line[len(raw):]
            archived.append(raw)
    return ''.join(lines), archived


def replayed_quarterly_headcount(section, archive, target, sources, indexed_ids, cutoff=''):
    """Match only known superseded headcount wording and its verified replacement."""
    snapshots = quarterly_workforce_sources(sources, target, cutoff)
    current = set(section.splitlines())
    result = {}
    for row in snapshots.values():
        if not row['public'] or row['id'] not in indexed_ids or not _q3_actions_match(row):
            continue
        rendered = _q3_paragraph(row)
        if rendered not in current:
            continue
        for old in _legacy_q3_paragraphs(row, target):
            if any(re.fullmatch(re.escape(old) + rf'(?:[ \t]*{_SOURCE})*', block) for block in archive):
                result[old] = rendered
    return result

def verified_quarterly_history(section, findings, target, sources, indexed_ids, cutoff=''):
    """Recover exact legacy findings after a resumed report already contains the projection."""
    if '在职人数的净变动只能反映期末规模变化' not in section:
        return []
    candidates = [
        block.strip()
        for finding in findings if finding.get('chapter') == 8
        for block in re.split(r'\n\s*\n', finding['text']) if block.strip()
    ]
    evidence = replayed_quarterly_headcount(section, candidates, target, sources, indexed_ids, cutoff)
    return list(evidence)


_Q1_ACTION = re.compile(
    r'公司在ai提效基础上[，,]进一步优化人员结构[，,]控制人员规模[，,]同时加强行业顶尖ai人才引进'
)
_Q1_CURRENT = re.compile(
    r'(?P<year>20\d{2})年一季报提到，公司在AI提效基础上进一步优化人员结构并控制人员规模'
    r'（一季报 PDF 第 (?P<page>\d+) 页）。\[(?P<source>E-[0-9A-F]{12})\]'
)
_Q1_LEGACY = re.compile(
    r'截至(?P<year>20\d{2})年3月31日（报告期末），公司员工总数为(?P<count>[\d,]+)人，'
    r'较(?P=year)年初减少(?P<change>[\d,]+)人。公司表示在报告期内基于AI提效进一步优化人员结构、'
    r'控制人员规模，并加强行业顶尖AI人才引进。'
)
_Q1_OLD_BOUNDARY = (
    '**数据局限说明：**\n本次提供的资料仅包含公司整体员工数量的变动数据，未提供分岗位（如销售、研发、技术、管理等）的具体人员结构明细，'
    '也未披露各核心部门重要岗位的人员流失人数或人次。因此，无法计算分岗位的流失率，亦无法确定分岗位流失数据的期间、分母及具体计算公式。'
    '现有证据仅支持对公司整体人员规模缩减情况的描述，不支持对特定核心岗位人员流失情况的量化分析。'
)
_WORKFORCE_LIMIT = re.compile(
    r'(?m)^本次提供的资料片段主要涉及员工持股计划参与人数、满意度调查样本量、分岗位股份支付费用及期末人员结构统计，'
    r'未包含分岗位人员结构的详细流失统计数据（如各序列具体离职人数），'
    r'也未提供(?:人员流失率的计算公式、分母定义及具体的期间流失数据|分岗位流失率的计算公式、分母或期间离职数据)。'
    r'因此，无法基于现有证据回答关于“分岗位人员结构与流失数据的期间、分母和计算公式”的具体问题，'
    r'仅能反映激励资源在不同职能岗位间的投入规模差异及期末在职人数分布。$'
)
_WORKFORCE_LIMIT_REFERENCE = '岗位在职结构及离职统计的证据缺口见本章“上市申请稿的分职能在岗数据”。'

_LEGACY_JOB_TURNOVER_LIMIT = re.compile(
    r'\A(?:本次核验的资料片段中，未包含(?P<issuer>[^，。\n]+)分岗位（如销售、研发、管理等）的人员数量统计、'
    r'期间定义、计算分母及具体的流失率公式或数据。现有证据仅涉及股份支付费用在销售人员、管理人员、研发人员及实施人员之间的金额分布，'
    r'以及业务融合对资产组认定的影响，无法据此推导人员结构或流失情况。'
    r'|本次提供的资料片段主要涉及(?P<plan_issuer>[^，。\n]+)20\d{2}年年度报告中的股份支付计划细节'
    r'（包括20\d{2}年及20\d{2}年限制性股票激励计划的授予对象、数量、价格、解锁条件及业绩考核目标）以及关联方交易数据。'
    r'虽然资料中列示了销售人员、管理人员、研发人员和实施人员在股份支付中的本期授予、行权、解锁及失效的数量和金额，'
    r'但这属于股权激励会计处理范畴，并未直接提供分岗位的人员总数、离职人数或明确的“人员流失率”计算公式及期间数据。'
    r'因此，无法依据现有材料计算或陈述具体的分岗位人员流失情况。)\Z'
)
_JOB_TURNOVER_LIMIT = (
    '公开资料可核对期末在岗人数及不同岗位的股份支付费用。'
    '离职统计需要另有同期间的离职人数、人员范围、分母和计算口径。'
    '股份支付金额、权益变动和资产组划分不能用于计算分岗位流失率。'
)


_LEGACY_WORKFORCE_SUMMARY = re.compile(
    r'据公司(?P<annual>20\d{2})年年报及(?P<esg>20\d{2})年ESG报告披露，(?P<issuer>[^，。]+?)'
    r'建立了绩效导向的高管考评与多元薪酬激励体系，并通过“CEO友约”、领导力工作坊及校招项目强化文化凝聚与人才梯队建设。'
    r'在人员变动方面，截至(?P<quarter>20\d{2}年9月30日)公司员工总数较年初减少(?P<reduction>[\d,]+)人；'
    r'因激励对象变动或业绩不达标，报告期内涉及数百名核心员工（如[^）\n]+?等(?P<count>\d+)人）'
    r'的限制性股票回购注销或期权作废，但公司未直接公布分岗位的具体流失率数值。'
)
_LEGACY_WORKFORCE_COUNT_SUMMARY = re.compile(
    r'据公司披露，(?P<issuer>[^，。]+?)实行绩效导向的高管考评及短期至中长期结合的激励机制，'
    r'并通过“CEO友约”等活动践行文化凝聚。人才建设方面，公司面向中高层干部开展领导力培养，'
    r'覆盖超(?P<workshops>\d+)人，并推进校招储备。人员结构上，截至(?P<quarter>(?P<year>20\d{2})年9月30日)'
    r'员工总数为(?P<total>[\d,]+)人，较年初减少(?P<reduction>[\d,]+)人；因缺乏分岗位具体流失数据，无法计算核心部门流失率。'
)


def verified_workforce_summary_relocation(section,finding,target,sources,indexed_ids,cutoff=''):
    """Check the summary after separating headcount from share cancellations."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    if finding.get('content_role')!='chapter_summary':
        return False
    old=finding['text'].strip()
    match=_LEGACY_WORKFORCE_SUMMARY.fullmatch(old) or _LEGACY_WORKFORCE_COUNT_SUMMARY.fullmatch(old)
    if not match or not target.startswith(match['issuer']):
        return False
    prior=match.groupdict()
    annual_year=prior.get('annual') or str(int(prior['year'])-1)
    esg_year=prior.get('esg') or prior['year']
    body,heading,summary=section.rpartition('\n### 本章小结\n')
    if not heading or not all(label in summary for label in ('高管考评','激励机制','CEO友约','领导力项目','校招')):
        return False
    if not any(all(label in line for label in ('访谈','离职人数','分母','口径')) for line in body.splitlines()):
        return False
    if not any(row['date']==prior['quarter'] and row['change']==prior['reduction'] and row['direction']=='减少'
               and (not prior.get('total') or row['count']==prior['total'])
               and row['public'] and row['id'] in indexed_ids and _q3_paragraph(row) in body
               for row in quarterly_workforce_sources(sources,target,cutoff).values()):
        return False
    names=match_compact(target)
    annual_ok=esg_ok=False
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid not in indexed_ids or f'[{sid}]' not in body:
            continue
        cover=''.join(match_compact(text) for number,text in pages.items() if number<=2)
        if names not in cover:
            continue
        compact_pages=[match_compact(text) for text in pages.values()]
        if names+annual_year+'年年度报告' in cover:
            incentives=any('高级管理人员绩效评价制度' in page for page in compact_pages)
            incentives &= any(all(label in page for label in ('季度绩效奖金','年度绩效奖金')) for page in compact_pages)
            if count:=prior.get('count'):
                incentives &= any(count+'人发生了' in page and '激励对象发生变动或业绩考核不达标' in page
                                  for page in compact_pages)
                incentives &= any(count+'人是涉及激励对象变动或考核不达标两类情形的合计' in line
                                  and '实际离职' in line and f'[{sid}]' in line for line in body.splitlines())
            annual_ok=annual_ok or incentives
        year=esg_year
        if (year+'年可持续发展' in cover or
                f'报告时间范围：{year}年1月1日至{year}年12月31日' in cover):
            counts={match[1] for page in compact_pages
                    if (match:=re.search(r'覆盖中高层、基层(\d+)余位人员实现领导力提升',page))}
            if workshops:=prior.get('workshops'):
                if not any('开设领导力工作坊和领导力课程，覆盖干部'+workshops+'+人' in page for page in compact_pages):
                    continue
            esg_ok|=(len(counts)==1 and f'{year}年领导力项目覆盖中高层和基层共{next(iter(counts))}余人' in summary
                     and all(any(label in page for page in compact_pages) for label in ('ceo友约','持续完善校招体系')))
    return annual_ok and esg_ok


def deduplicate_workforce_summary_gap(section):
    """Keep the detailed attrition interview scope with the workforce evidence."""
    body, heading, summary = section.rpartition('\n### 本章小结\n')
    if not heading:
        return section, []
    interview = next((line for line in body.splitlines()
                      if all(term in line for term in ('访谈', '离职人数', '分母', '口径'))), '')
    breakdown = any(all(term in line for term in ('主动', '被动', '离职', '分母'))
                    for line in body.splitlines())
    if not interview or not breakdown:
        return section, []
    repeated = re.search(r'(?:核心|关键)岗位离职人数、分母以及主动与被动离职仍待核对。(?=\s*\Z)', summary)
    if not repeated:
        return section, []
    return body + heading + summary[:repeated.start()] + summary[repeated.end():], [repeated[0]]



def cite_first_quarter_workforce_action(section, target, sources, cutoff='', *, snapshots=None):
    """Retain the issuer's personnel actions alongside its same-period headcount."""
    if not _Q1_CURRENT.search(section):
        return section
    if snapshots is None:
        snapshots = quarterly_workforce_sources(sources,target,cutoff)

    def enrich(match):
        row = snapshots.get(match['source'])
        if (not row or not row['public'] or row['kind']!='第一' or row['year']!=match['year']
                or row['page']!=int(match['page']) or not _Q1_ACTION.fullmatch(row['action'])):
            return match[0]
        return match[0].replace('并控制人员规模（','、控制人员规模，同时加强行业顶尖AI人才引进（',1)

    return _Q1_CURRENT.sub(enrich,section)


_Q1_TRAINING_DUPLICATE = re.compile(
    r'(?m)^在人员结构方面，截至(?P<year>20\d{2})年第一季度报告期末，公司员工数量为(?P<count>[\d,]+)人，'
    r'较(?P=year)年初减少(?P<change>[\d,]+)人。公司在AI提效基础上进一步优化人员结构并控制人员规模，'
    r'同时加强行业顶尖AI人才的引进。$'
)


def quarterly_training_snapshot_is_represented(section, old, target, sources, cutoff='', *, indexed_ids=None):
    claim = _Q1_TRAINING_DUPLICATE.fullmatch(old)
    if not claim:
        return False
    snapshots = quarterly_workforce_sources(sources,target,cutoff)
    for row in snapshots.values():
        if (not row['public'] or row['kind']!='第一' or row['direction']!='减少'
                or (indexed_ids is not None and row['id'] not in indexed_ids)
                or any(row[key]!=claim[key] for key in ('year','count','change'))):
            continue
        data = (f'| {row["date"]} | {row["count"]}人 | {row["delta"]}人 | '
                f'一季报 PDF 第 {row["page"]} 页 [{row["id"]}] |')
        former = (f'{row["year"]}年一季报提到，公司在AI提效基础上进一步优化人员结构并控制人员规模'
                  f'（一季报 PDF 第 {row["page"]} 页）。[{row["id"]}]')
        action = cite_first_quarter_workforce_action(former,target,sources,cutoff,snapshots=snapshots)
        if data in section.splitlines() and action!=former and action in section:
            return True
    return False


def remove_redundant_training_workforce(section, target, sources, cutoff='', *, indexed_ids=None):
    repeated = _Q1_TRAINING_DUPLICATE.search(section)
    if not repeated or not quarterly_training_snapshot_is_represented(
        section,repeated[0],target,sources,cutoff,indexed_ids=indexed_ids
    ):
        return section
    suffix = section[repeated.end():]
    references = re.match(rf'\n\n(?P<refs>(?:{_SOURCE})+)(?=\n\n|$)',suffix)
    if references:
        prefix = section[:repeated.start()]
        native_snapshots = quarterly_workforce_sources(sources,target,cutoff)
        ids = re.findall(r'\[(E-[0-9A-F]{12})\]',references['refs'])
        if all(f'[{sid}]' in prefix or (sid in native_snapshots and
               native_snapshots[sid]['year']==repeated['year']
               and native_snapshots[sid]['kind']=='第一') for sid in ids):
            suffix = suffix[references.end():]
    return section[:repeated.start()].rstrip('\n') + suffix


def _verified_job_structure(section, target, sources, indexed_ids, cutoff):
    from .company_listing_application import add_application_evidence

    scoped=[source for source in sources if evidence_id(source) in indexed_ids]
    heading='### 销售/研发/技术等核心岗位人员流失情况'
    original=add_application_evidence({8:heading},target,scoped,cutoff)[8]
    if original==heading:
        return False
    return original[len(heading):].strip() in section


def _legacy_job_turnover_limit(old,target):
    match=_LEGACY_JOB_TURNOVER_LIMIT.fullmatch(old.strip())
    return bool(match and match_compact(match['issuer'] or match['plan_issuer'])==match_compact(target))


def _job_turnover_originals(section,target,sources,indexed_ids,cutoff):
    from .company_share_payments import verified_interim_fee_grid

    if not _verified_job_structure(section,target,sources,indexed_ids,cutoff):
        return False
    period=re.search(r'(?m)^根据'+re.escape(target)+r'(20\d{2})年半年度报告披露的股份支付明细',section)
    return bool(period and verified_interim_fee_grid(section,sources,target,indexed_ids,period[1])
                and '权益工具失效数不能用于计算员工离职人数或流失率' in section)


_TURNOVER_HISTORICAL_RISK = (
    '根据{target}{year}年度第一期科技创新债券募集说明书披露，公司面临核心技术人员和管理人员离职的风险。'
    '作为技术密集型企业，人力资源是成败关键，研发团队与专业服务团队的稳定性构成核心竞争力，但行业特性导致人员素质高、流动性大。'
)
_TURNOVER_HISTORICAL_COUNTS = re.compile(
    r'在整体人员规模方面，(?P<start>20\d{2})年末至(?P<end>20\d{2})年末，发行人人员数量分别为'
    r'(?P<a>[\d,]+)人、(?P<b>[\d,]+)人和(?P<c>[\d,]+)人，呈现持续下降趋势。'
    r'募集说明书指出，(?P=end)年离职人员较多，主要系发行人根据目前业务发展情况对团队进行的调整。'
    r'若后续高级管理人员变动频繁或离职人员持续较多，可能对经营产生不利影响。'
)
_TURNOVER_HISTORICAL_SCOPE = re.compile(
    r'募集说明书披露，(?P<end>20\d{2})年末研发团队为(?P<staff>[\d,]+)人，研发中心总部设在北京。'
    +_SOURCE+r'(?P<annual>20\d{2}年年报披露，年末研发人员为[\d,]+人（PDF 第 \d+ 页）。'+_SOURCE+r')'
    r'然而，本次已核对的资料中尚未见到分岗位（如销售、研发、技术等）的具体流失人数、期间分母及流失率计算公式，'
    r'期末人数变化与年度整体流失率见本节，分岗位明细仍待补证。'
)
_TURNOVER_HISTORICAL_REORG = (
    '此外，子公司层面的组织结构调整可能间接影响特定团队稳定性：2022年12月，北京点聚出售乌鲁木齐点聚55%股权并出表；'
    '2023年度，红火台网络科技有限公司（基础软件开发）及用友长伴管理咨询（上海）有限公司因注销不再纳入合并范围。'
    '上述事项涉及业务剥离或主体注销，虽未直接披露对应岗位人员流失数据，但属于可能导致相关人员变动的背景因素。'
)
_TURNOVER_HISTORICAL_OLD_SCOPE = (
    '关于具体岗位结构，文中提及公司研发团队超过7,000人，研发中心总部设在北京。'
    '然而，本次已核对的资料中尚未见到分岗位（如销售、研发、技术等）的具体流失人数、期间分母及流失率计算公式，'
    '仅提供了全公司层面的期末总人数变化及定性风险描述。'
)


def _historical_turnover_original(sources, target, year, c, cutoff, indexed_ids):
    from .company_growth_review import _issuer_prospectus_pages

    originals = set()
    for sid, pages in _issuer_prospectus_pages(sources, target, cutoff, indexed_ids):
        if f'{year}年度第一期科技创新债券募集说明书' not in pages[1]:
            continue
        risk = next((p for p,t in pages.items() if '核心技术人员和管理人员离职的风险' in t
                     and '研发团队超过7,000人，研发中心总部设在北京' in t), None)
        history = next((p for p,t in pages.items() if (
            f'{c["start"]}-{c["end"]}年末，发行人人员数量分别为{c["a"]}、{c["b"]}和{c["c"]}。' in t
            and f'{c["end"]}年离职人员较多，主要系发行人根据目前业务发展情况对团队进行的调整' in t
            and '高级管理人员变动频繁、公司离职人员持续较多，则可能会对发行人的经营产生不利影响' in t
        )), None)
        research = next(((p,hit[1]) for p,t in pages.items() if (hit := re.search(
            rf'截止{c["end"]}年12月31日，公司的研发团队规模已达([\d,]+)人',t
        ))), None)
        scope = next((p for p,t in pages.items() if (
            '出售其所持有乌鲁木齐点聚的55%股权' in t
            and '自2022年12月起，发行人不再将乌鲁木齐点聚纳入合并范围' in t
            and '2023年度发行人不再纳入合并的子公司情况如下' in pages.get(p+1,'')
            and '红火台网络科技有限公司基础软件开发注销用友长伴管理咨询（上海）有限公司企业管理服务注销' in pages.get(p+1,'')
        )), None)
        if risk and history and research and scope and int(research[1].replace(',',''))>7000:
            originals.add((sid,risk,history,research,scope))
    return originals.pop() if len(originals)==1 else None


def _historical_turnover_text(original, c, year):
    sid, risk, history, (research, staff), scope = original
    return (
        f'{year}年度第一期科技创新债券募集说明书将核心技术人员和管理人员离职列为经营风险（募集说明书 PDF 第 {risk} 页）。[{sid}]',
        (f'{c["start"]}年至{c["end"]}年各年末，公司员工分别为{c["a"]}人、{c["b"]}人和{c["c"]}人。'
         f'发行人解释，{c["end"]}年离职人员较多与团队调整有关，并提示人员持续流失可能影响经营'
         f'（募集说明书 PDF 第 {history} 页）。[{sid}]这些是期末人数，无法拆出期间离职和新入职人数。'),
        f'{c["end"]}年末研发团队为{staff}人，研发中心总部在北京（募集说明书 PDF 第 {risk}、{research} 页）。[{sid}]',
        ('2022年12月，北京点聚出售乌鲁木齐点聚55%股权并完成交割，自当月停止并表。'
         '2023年度，红火台网络科技及用友长伴管理咨询（上海）因注销退出合并范围'
         f'（募集说明书 PDF 第 {scope}、{scope+1} 页）。[{sid}]这些变更涉及合并范围，原件未披露对应岗位的离职人数。'
         '按销售、研发、技术岗位计算流失率，还需要同期离职人数、期间分母及计算口径。'),
    )


def project_historical_headcount(section, target, sources, indexed_ids, cutoff=''):
    historical = re.escape(_TURNOVER_HISTORICAL_RISK.format(target=target,year='YYYY')).replace('YYYY',r'(20\d{2})')
    risk = re.search(historical,section)
    counts = _TURNOVER_HISTORICAL_COUNTS.search(section)
    current = _TURNOVER_HISTORICAL_SCOPE.search(section)
    if not risk or not counts or not current or current['end']!=counts['end']:
        return section
    if not section.startswith(_TURNOVER_HISTORICAL_REORG,current.end()) or not risk.start()<counts.start()<current.start():
        return section
    original = _historical_turnover_original(sources,target,risk[1],counts,cutoff,indexed_ids)
    if not original or original[3][1]!=current['staff']:
        return section
    lead, trend, research, scope = _historical_turnover_text(original,counts,risk[1])
    return (section[:risk.start()]+lead+section[risk.end():counts.start()]+trend
            +section[counts.end():current.start()]+research+current['annual']+'\n\n'+scope
            +section[current.end()+len(_TURNOVER_HISTORICAL_REORG):])


def verified_historical_headcount(section, finding, target, sources, indexed_ids, cutoff=''):
    paragraphs = finding['text'].strip().split('\n\n')
    if len(paragraphs)!=3 or paragraphs[2]!=_TURNOVER_HISTORICAL_OLD_SCOPE+_TURNOVER_HISTORICAL_REORG:
        return False
    historical = re.escape(_TURNOVER_HISTORICAL_RISK.format(target=target,year='YYYY')).replace('YYYY',r'(20\d{2})')
    risk = re.fullmatch(historical,paragraphs[0])
    counts = _TURNOVER_HISTORICAL_COUNTS.fullmatch(paragraphs[1])
    if not risk or not counts:
        return False
    original = _historical_turnover_original(sources,target,risk[1],counts,cutoff,indexed_ids)
    if not original or original[0] not in (finding.get('evidence_ids') or ()):
        return False
    positions = [section.find(claim) for claim in _historical_turnover_text(original,counts,risk[1])]
    return positions[0]>=0 and all(a<b for a,b in zip(positions,positions[1:]))


def consolidate_job_turnover_limit(section,target,sources,indexed_ids,cutoff=''):
    scope=re.search(r'(?ms)^### 销售/研发/技术等核心岗位人员流失情况\n.*?(?=^### |\Z)',section)
    if not scope:
        return section
    repeated=re.search(
        r'(?m)^(?:20\d{2}年上半年分岗位股份支付费用见本章“团队激励与人才结构现状”的对照表。'
        r'费用反映激励投入，无法据此推算岗位离职人数或流失率。|'
        r'本次(?:核验|提供)的资料片段(?:中，未包含|主要涉及)[^\n]+)(?:\[E-[0-9A-F]{12}\])*(?=\n\n|$)',scope[0])
    if not repeated:
        return section
    visible=re.sub(r'(?:\[E-[0-9A-F]{12}\])+$','',repeated[0])
    if not (visible.endswith('费用反映激励投入，无法据此推算岗位离职人数或流失率。')
            or _legacy_job_turnover_limit(visible,target)):
        return section
    if not _job_turnover_originals(section,target,sources,indexed_ids,cutoff):
        return section
    return (section[:scope.start()+repeated.start()]+_JOB_TURNOVER_LIMIT+repeated[0][len(visible):]
            +section[scope.start()+repeated.end():])


def refer_to_workforce_limits(section, target, sources, indexed_ids, cutoff=''):
    if not _WORKFORCE_LIMIT.search(section):
        return section
    if not _verified_job_structure(section,target,sources,indexed_ids,cutoff):
        return section
    return _WORKFORCE_LIMIT.sub(_WORKFORCE_LIMIT_REFERENCE,section,count=1)


def verified_workforce_limit_rewrite(section, finding, target, sources, indexed_ids, cutoff=''):
    if (not finding.get('evidence_ids') and _legacy_job_turnover_limit(finding['text'],target)
            and _JOB_TURNOVER_LIMIT in section):
        return _job_turnover_originals(section,target,sources,indexed_ids,cutoff)
    if (_WORKFORCE_LIMIT.fullmatch(finding['text'].strip())
            and _WORKFORCE_LIMIT_REFERENCE in section.split('\n\n')):
        return _verified_job_structure(section,target,sources,indexed_ids,cutoff)
    chunks = re.split(r'\n\s*\n',finding['text'].strip(),maxsplit=1)
    if len(chunks)!=2 or chunks[1]!=_Q1_OLD_BOUNDARY:
        return False
    lead, _ = chunks
    prefix = f'根据{target}'
    if not lead.startswith(prefix):
        return False
    year = re.match(r'(20\d{2})年第一季度报告披露，',lead[len(prefix):])
    if not year:
        return False
    legacy = _Q1_LEGACY.fullmatch(lead[len(prefix)+year.end():])
    if not legacy or legacy['year']!=year[1]:
        return False
    snapshots = quarterly_workforce_sources(sources,target,cutoff)
    for row in snapshots.values():
        if (row['kind']!='第一' or not row['public'] or row['id'] not in indexed_ids or row['direction']!='减少'
                or any(row[key]!=legacy[key] for key in ('year','count','change'))):
            continue
        row_text = (f'| {row["date"]} | {row["count"]}人 | {row["delta"]}人 | '
                    f'一季报 PDF 第 {row["page"]} 页 [{row["id"]}] |')
        former = (f'{row["year"]}年一季报提到，公司在AI提效基础上进一步优化人员结构并控制人员规模'
                  f'（一季报 PDF 第 {row["page"]} 页）。[{row["id"]}]')
        action = cite_first_quarter_workforce_action(former,target,sources,cutoff,snapshots=snapshots)
        if (row_text in section.splitlines() and action!=former and action in section
                and f'截至{row["date"]}的分职能全职在岗人数' in section):
            return _verified_job_structure(section,target,sources,indexed_ids,cutoff)
    return False



_FEE_LEGACY_CHAPTER8 = re.compile(
    r'关于分岗位人员结构与流失数据的具体期间、分母及计算公式：\n'
    r'1\. \*\*总体变动\*\*：现有证据仅提供了全公司层面的期初与期末人数对比，未披露按“销售”、“研发”、“技术”等具体职能划分的期初人数、期末人数或离职人次。\n'
    r'2\. \*\*激励覆盖范围参考\*\*：虽然缺乏直接的流失率计算数据，但'
    r'(?P<year>20\d{2})年半年度报告显示，公司在股份支付费用中区分了销售人员、管理人员、研发人员和实施人员四类对象，'
    r'其中销售人员以权益结算的股份支付费用最高（(?P<sales>[\d,]+)元），其次为研发人员（(?P<research>[\d,]+)元）。'
    r'这反映了公司对上述核心岗位的激励覆盖现状，但不能直接等同于人员留存或流失数据。\n'
    r'3\. \*\*数据局限\*\*：本次核验的资料片段中，未包含分岗位的人员流动明细表、离职率计算公式或具体的分母定义'
    r'（如平均在职人数或期初人数）。因此，无法基于现有证据计算销售、研发等核心岗位的具体流失率。'
)
_FEE_CURRENT_CHAPTER8 = re.compile(
    r'(?m)^2\. \*\*分岗位股份支付费用\*\*：'
    r'(?P<year>20\d{2})年半年度报告显示，公司在股份支付费用中区分了销售人员、管理人员、研发人员和实施人员四类对象，'
    r'其中销售人员以权益结算的股份支付费用最高（(?P<sales>[\d,]+)元），其次为研发人员（(?P<research>[\d,]+)元）。'
    r'这些金额只反映已确认的股份支付费用。激励覆盖人数、人员留存和离职情况须分别核对。$'
)
_FEE_SCOPE_LINE = '3. **数据局限**：本次核验的资料片段中，未包含分岗位的人员流动明细表、离职率计算公式或具体的分母定义（如平均在职人数或期初人数）。因此，无法基于现有证据计算销售、研发等核心岗位的具体流失率。'


def _verified_fee_scope_line(section, claim, target, sources, indexed_ids):
    from .company_share_payments import verified_interim_fee_grid

    proof = verified_interim_fee_grid(section,sources,target,indexed_ids,claim['year'])
    if not proof:
        return None
    values,page,sid = proof
    by_role = dict(values[:-1])
    if set(by_role)!={'销售人员','管理人员','研发人员','实施人员'}:
        return None
    ranking = sorted(by_role,key=by_role.get,reverse=True)
    if (ranking[:2]!=['销售人员','研发人员']
            or any(by_role[ranking[i]]<=by_role[ranking[i+1]] for i in (0,1))
            or by_role['销售人员']!=int(claim['sales'].replace(',',''))
            or by_role['研发人员']!=int(claim['research'].replace(',',''))):
        return None
    return (
        f'2. **分岗位股份支付费用**：{claim["year"]}年上半年的分类金额见本章'
        f'“团队激励与人才结构现状”的对照表（半年报 PDF 第 {page} 页）。[{sid}]'
        '该表按授予对象分类列示会计确认的费用。激励覆盖人数、留任和离职情况仍须另行核对。'
    )


def refer_to_verified_interim_fees(section, target, sources, indexed_ids):
    repeated = _FEE_CURRENT_CHAPTER8.search(section)
    if not repeated:
        return section
    line = _verified_fee_scope_line(section,repeated,target,sources,indexed_ids)
    return section[:repeated.start()]+line+section[repeated.end():] if line else section


def verified_quarterly_fee_rewrite(section, finding, target, sources, indexed_ids, cutoff=''):
    """Check both the retained quarterly fact and the independently bound fee table."""
    parts = re.split(r'\n\s*\n',finding['text'].strip(),maxsplit=1)
    if len(parts)!=2:
        return False
    lead, conclusion = parts
    claim = _FEE_LEGACY_CHAPTER8.fullmatch(conclusion)
    if not claim or not lead.startswith(f'根据{target}'):
        return False
    line = _verified_fee_scope_line(section,claim,target,sources,indexed_ids)
    return bool(line and line in section.splitlines() and _FEE_SCOPE_LINE in section.splitlines()
                and lead in replayed_quarterly_headcount(section,[lead],target,sources,indexed_ids,cutoff))
