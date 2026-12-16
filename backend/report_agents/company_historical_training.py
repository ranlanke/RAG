"""Separate historical workforce plans from later disclosures of implementation."""

import re
from urllib.parse import urlsplit

from .company_diligence import exchange
from .company_evidence import document_pages, get, source_body
from .company_source_review import evidence_id
from .company_text import match_compact


_SOURCE = r'\[E-[0-9A-F]{12}\]'
_ANNUAL_TRAINING_RECAP = re.compile(
    r'(?m)^根据(?P<issuer>[^。,\n]{4,65})(?P<year>20\d{2})年年度报告披露，公司在人才培养体系方面建立了'
    r'“三级培训培养体系”，具体由用友大学、总部业务单元培训岗及一线机构构成。'
    r'公司投入一定费用用于员工的培训与培养，旨在以公司战略及业务目标对各岗位员工的能力要求与员工的成长需求为核心。'
    r'\n\n(?:在培养方式上，公司采取“训战结合、以考促学”的模式，并实施分序列、分层的培训与培养机制。'
    r'该描述体现了公司对内部人才梯队建设的制度化安排，但年报中未提供具体的培训人次、人均培训时长或各层级晋升率'
    r'等量化执行数据，亦未包含员工对培训效果的直接反馈信息。|'
    r'公司以“训战结合、以考促学”的方式分序列分层开展培训与培养（年报 PDF 第 \d+ 页）。'
    + _SOURCE + r'各层级晋升率和员工对培训效果的直接反馈仍待核对。)(?:\n\n'+_SOURCE+r')?'
)
_PLAN_LEAD = (
    '为落实上述文化价值观并支撑人才梯队建设，公司在经营计划中明确了具体的执行路径与机制。'
    '在组织能力构建上，公司计划结合业务组织体系升级与员工发展体系完善，通过“打胜仗”提升组织能力。具体举措包括：'
)
_VARIANT_LEAD = '此外，公司在过往年度经营计划及风险应对措施中提及的人才培养具体举措包括：'
_LEGACY_COMPARISON = re.compile(
    r'上述关于双通道、干部轮岗及具体引进方式的描述主要源自公司(?P<year>20\d{2})年度报告'
    r'（发布于(?P<publication>20\d{2})年(?P<month>\d{1,2})月）中的未来发展规划及风险应对章节，'
    r'而20\d{2}年三季报确认了当前仍在执行“升级人才发展体系”和“加强干部梯队建设”的总体方向，'
    r'但未在当期报告中重复列出所有历史细节措施。'
)
_ITEMS = (
    ('双通道发展体系','关键人才建设','人才盘点与保留','全员学习认证'),
    ('双通道发展体系','干部梯队与轮岗','关键岗位与高潜人才','人才引进策略','赋能平台'),
    ('关键岗位人才建设与引进','干部梯队与轮岗机制','员工发展与盘点体系','培训与赋能'),
)


_DETAILS = (
    (
        '继续完善和执行各项员工双通道发展体系，加强各类专业类员工的发展。',
        '采用“内部选拔、外部引进、应届生培养+外部顾问”的“3+1”方式加强关键岗位人才建设，重点引进具备2B云服务技术和运营经验、国际厂商研发背景及名校毕业生等人才。',
        '例行开展组织检视与人才盘点工作，针对核心人才、高潜人才及值得关注人才制定发展计划；升级干部体系，加强干部梯队培养并执行干部轮岗制度；加强新员工融入、培养和发展以做好人才保留。',
        '继续实施全员学习考试和认证制度，利用集团知识服务和在线学习平台为员工、生态伙伴和客户赋能。',
    ),
    (
        '继续完善和执行员工双通道发展体系，加强各类专业类员工的发展。',
        '升级干部体系，加强对干部梯队的培养，推进落实好干部轮岗制度。',
        '常态化开展组织检视与人才盘点工作，重点加强关键岗位人才建设及高潜人才培养。',
        '加大研发与技术高级人才、数智化咨询人才和高素质应届生的引进力度；采用“内部选拔、外部引进、应届生培养+外部顾问”的3+1方式加强关键岗位人才建设。',
        '通过集团知识服务和在线学习平台为员工、生态和客户赋能，实施全员学习考试和认证制度。',
    ),
    (
        '公司采用“内部选拔、外部引进、应届生培养+外部顾问”的“3+1”方式加强关键岗位人才建设。在人才引进方向上，重点聚焦于具备2B云服务技术和运营经验、国际厂商研发背景以及名校毕业生的人才；同时继续加大研发与技术高级人才、数智化咨询人才和高素质应届生的引进力度。',
        '公司致力于升级干部体系，加强对干部梯队的培养，并推进落实干部轮岗制度，以优化管理人才结构。',
        '完善和执行员工双通道发展体系，加强各类专业类员工的发展。常态化开展组织检视与人才盘点工作，重点关注核心人才、高潜人才及值得关注人才的发展，并做好新员工融入、培养和发展以实现人才保留。',
        '继续实施全员学习考试和认证制度，通过集团知识服务和在线学习平台为员工、生态伙伴和客户进行赋能。',
    ),
)


def project_reported_training_approach(section,target,sources,cutoff='',*,indexed_ids=None):
    from .company_growth_review import _exchange_pages

    recap=_ANNUAL_TRAINING_RECAP.search(section)
    if not recap or match_compact(recap['issuer'])!=match_compact(target):
        return section
    year=recap['year']
    matches=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(f'{target}{year}年年度报告') not in match_compact(pages[1]):
            continue
        for page,raw in pages.items():
            text=match_compact(raw)
            if all(phrase in text for phrase in (
                    '培训计划', '用友大学、总部业务单元培训岗、一线机构三级培训培养体系',
                    '投入一定费用用于员工的培训与培养',
                    '以公司战略及业务目标对各岗位员工的能力要求与员工的成长需求为核心',
                    '采取训战结合、以考促学的方式分序列分层开展培训与培养')):
                matches.add((sid,page))
    if len(matches)!=1:
        return section
    sid,page=matches.pop()
    replacement=(f'{year}年年报列示三级培训分工，由用友大学、总部业务单元培训岗和一线机构承担。'
                 '公司按业务目标和员工发展需求安排培训，以“训战结合、以考促学”的方式分序列、分层培养。'
                 f'培训费用在年报该项仅作定性披露（年报 PDF 第 {page} 页）。[{sid}]'
                 '各层级晋升率及员工对培训效果的直接反馈留待后续访谈核对。')
    return section[:recap.start()]+replacement+section[recap.end():]


def _plan_evidence(sources, target, year, cutoff=''):
    """Only extract the plan when the original section and its risk response can both be located."""
    found = {}
    for source in sources:
        meta = get(source,'source_metadata',{}) or {}
        if meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:
            continue
        url = str(get(source,'url') or '')
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        publication = re.search(r'/(20\d{2}-\d{2}-\d{2})/',parsed.path)
        if (parsed.scheme != 'https' or parsed.username or not exchange(source)
                or not publication or (cutoff and publication[1] > cutoff)
                or not publication[1].startswith(str(int(year) + 1) + '-')
                or source_body(source)[1] == 'discovery_summary'):
            continue
        pages = {p['page']: match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover = pages.get(1,'')
        if match_compact(target) not in cover or f'{year}年年度报告' not in cover[:500]:
            continue
        prior, planning, response = (
            '(三)经营计划',
            ('双通道发展体系','内部选拔、外部引进、应届生培养+外部顾问','3+1方式','2b云服务技术和运营经验',
             '国际厂商研发背景','名校毕业生','高潜人才','干部轮岗制度','全员学习考试和认证制度',
             '集团知识服务和在线学习平台','通过打胜仗，提升组织能力'),
            ('应对措施','干部轮岗','人才盘点工作','高潜人才培养','研发与技术高级人才','数智化咨询人才和高素质应届生'),
        )
        plan_year = int(year) + 1
        for n, text in pages.items():
            if (not all(anchor in text.lower() for anchor in planning)
                    or prior not in pages.get(n - 1,'')
                    or str(plan_year)+'年，公司将' not in pages.get(n - 1,'')
                    or not all(anchor in pages.get(n + 1,'') for anchor in response)
                    or f'{plan_year}年度经营策略' not in pages.get(n + 1,'')):
                continue
            key = evidence_id(source)
            found[(key,n)] = {'id':key,'publication':publication[1],'plan_year':plan_year,'page':n,'risk_page':n+1,
                             'host':parsed.hostname,'path':parsed.path}
    return next(iter(found.values())) if len(found) == 1 else None


def _plan_body(proof, year):
    return (
        f"**{proof['plan_year']}年度人才培养计划**。公司在{year}年年报中提出升级业务组织和员工发展体系，以实战提升组织能力。计划包括完善专业人员双通道，"
        "通过内部选拔、外部引进、应届生培养和外部顾问的“3+1”方式补充关键岗位，"
        "重点引进具备企业云服务技术和运营经验或国际厂商研发背景的人才，以及名校毕业生。"
        "公司还计划盘点人才，关注核心、高潜及值得关注人员的发展，加强新员工融入和培养，"
        "推进干部梯队建设和轮岗。公司提出继续开展全员学习考试和认证，依托知识服务与在线学习平台支持员工、生态伙伴及客户"
        f"（年报 PDF 第 {proof['page']} 页）。[{proof['id']}]"
        "人才竞争风险应对措施同时列出加强高潜人才培养，并加大研发与技术、数智化咨询人才及应届生引进"
        f"（年报 PDF 第 {proof['risk_page']} 页）。[{proof['id']}]"
        "这些内容是公司披露的经营计划。实际轮岗人数、招聘完成率、培养结果和岗位流失仍需执行记录核验。"
    )


def _supported_list(block, index):
    items = [re.fullmatch(r'\d+\. \*\*([^*]+)\*\*：(.*)',line) for line in block.splitlines()]
    pairs = items if all(items) else items[1:]
    return (
        all(pairs) and tuple(pair[1] for pair in pairs) == _ITEMS[index]
        and tuple(pair[2] for pair in pairs) == _DETAILS[index]
    )


def _historical_heading(target, year, publication):
    return (f'根据{target}{year}年年度报告（披露日期：{publication}），'
            '公司在人才储备、培养及梯队建设方面制定了具体的策略与措施，主要包含以下维度：')


def _historical_limits(plan_year):
    return (
        f'上述内容均为公司基于{plan_year}年度经营计划提出的战略导向与应对措施，属于规划性表述。'
        '本次提供的资料片段中未包含上述措施的具体执行结果数据（如实际轮岗人数、具体流失率数值或特定岗位的招聘完成率等）。'
    )


def merge_historical_training_plan(section, target, sources, cutoff=''):
    """Publish a single period-bound plan and retain the reader text it replaced."""
    parts = section.split('\n\n')
    legacy_middle = [i for i, text in enumerate(parts[:-1])
                     if text.partition('\n')[0] == _VARIANT_LEAD and _supported_list(text, 1)
                     and _LEGACY_COMPARISON.fullmatch(parts[i+1])]
    if len(legacy_middle) != 1:
        return section,[]
    middle = legacy_middle[0]
    comparison = _LEGACY_COMPARISON.fullmatch(parts[middle+1])
    year = comparison['year']
    evidence = _plan_evidence(sources,target,year,cutoff)
    if not evidence or not evidence['publication'].startswith(
        f"{comparison['publication']}-{int(comparison['month']):02d}-"
    ):
        return section,[]
    source_ids = set()
    for source in sources:
        try:
            parsed = urlsplit(str(get(source,'url') or ''))
        except ValueError:
            continue
        if parsed.hostname == evidence['host'] and parsed.path == evidence['path']:
            source_ids.add(evidence_id(source))
    if middle+2 >= len(parts) or not any(f'[{sid}]' in parts[middle+2] for sid in source_ids):
        return section,[]

    lead = [i for i, text in enumerate(parts[:-1]) if i < middle and text.partition('\n')[0] == _PLAN_LEAD
            and _supported_list(text, 0) and any(f'[{sid}]' in parts[i+1] for sid in source_ids)]
    last = [i for i,text in enumerate(parts[middle+3:],middle+3)
            if text == _historical_heading(target,year,evidence['publication'])
            and i+6 < len(parts) and _supported_list('\n'.join(parts[i+1:i+5]), 2)
            and parts[i+5] == _historical_limits(evidence['plan_year'])
            and any(f'[{sid}]' in parts[i+6] for sid in source_ids)]
    if len(lead)>1 or len(last)>1:
        return section,[]
    historical = {middle:_plan_body(evidence,year), middle+1:'', middle+2:''}
    if lead:
        at, = lead
        historical.update({at:f'{evidence["plan_year"]}年度人才培养计划见本章“人才储备、培养与梯队建设”。',at+1:''})
    if last:
        at, = last
        historical.update({at+i:'' for i in range(7)})
    # A citation-only neighbor may carry another paragraph's source. Leave
    # mixed prose intact and retain old locators in the original reader archive.
    citation_indices = [middle+2, *[i+1 for i in lead], *[i+6 for i in last]]
    if any(not re.fullmatch(rf'(?:[ \t]*{_SOURCE})+',parts[i]) for i in citation_indices):
        return section,[]
    archived = [parts[i] for i in sorted(historical) if parts[i]]
    for i in sorted(historical,reverse=True):
        replacement = historical[i]
        if replacement:
            parts[i] = replacement
        else:
            parts.pop(i)
    return '\n\n'.join(parts),archived


def verified_historical_training_move(section, finding, archived, target, sources, indexed_ids, cutoff=''):
    """Recheck source-bound historical lists collapsed by the report projection."""
    from .company_editorial import compact
    from .company_quarterly_people import replayed_quarterly_headcount

    if finding.get('chapter') != 8 or '年度人才培养计划**。' not in section:
        return False
    blocks = [block.strip() for block in re.split(r'\n\s*\n',finding.get('text','')) if block.strip()]
    if not blocks or not all(compact(block) in archived for block in blocks):
        return False
    rendered = re.search(r'(?m)^\*\*(20\d{2})年度人才培养计划\*\*。公司在(20\d{2})年年报中提出[^\n]+$',section)
    if not rendered:
        return False
    year = rendered[2]
    source = _plan_evidence(sources,target,year,cutoff)
    if not source or source['id'] not in indexed_ids or _plan_body(source,year) != rendered[0]:
        return False
    if len(blocks)==1:
        return blocks[0].partition('\n')[0] == _PLAN_LEAD and _supported_list(blocks[0],0)
    if len(blocks)==6:
        return (
            blocks[0] == _historical_heading(target,year,source['publication'])
            and _supported_list('\n'.join(blocks[1:5]),2)
            and blocks[5] == _historical_limits(source['plan_year'])
        )
    if len(blocks)!=3:
        return False
    quarter, training, comparison = blocks
    match = _LEGACY_COMPARISON.fullmatch(comparison)
    if (not match or match['year'] != year or training.partition('\n')[0] != _VARIANT_LEAD
            or not _supported_list(training,1) or not source['publication'].startswith(
                f"{match['publication']}-{int(match['month']):02d}-"
            )):
        return False
    return quarter in replayed_quarterly_headcount(section,[quarter],target,sources,indexed_ids,cutoff)


_TRAINING_HEADING = '### 人才储备、培养与梯队建设'


_LEGACY_TRAINING_RECAPS = re.compile(
    r'(?ms)^根据(?P<issuer>[^\n，]{2,76})发布的《(?P<year>20\d{2})年度社会责任报告》，'
    r'公司在人才储备、培养及梯队建设方面建立了分层级、分对象的制度体系.*?'
    r'^(?P=issuer)在(?P=year)年度社会责任报告中披露了较为系统化的人才培养与梯队建设体系.*?'
    r'^(?P=issuer)建立了由用友大学、总部业务单元培训岗及各一线机构培训岗构成的三级培训体系。'
    r'[^\n]*年度发展千名干部、专家兼职讲师。$'
)


def consolidate_disclosed_training(section, target, sources, cutoff=''):
    """Fold overlapping descriptions only when the issuer report confirms their details."""
    prior=_LEGACY_TRAINING_RECAPS.search(section)
    if not prior or prior['issuer']!=target or re.search(r'(?m)^### ',prior[0]):
        return section,[]
    start=section.rfind(_TRAINING_HEADING,0,prior.start())
    if start<0 or re.search(r'(?m)^### ',section[start+len(_TRAINING_HEADING):prior.start()]):
        return section,[]
    year=prior['year']
    cited=set(re.findall(r'\[(E-[0-9A-F]{12})\]',prior[0]))
    results=set()
    for source in sources:
        eid=evidence_id(source)
        meta=get(source,'source_metadata') or {}
        url=urlsplit(str(get(source,'url') or ''))
        if (eid not in cited or url.scheme!='https' or
                meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        publication=re.search(r'20\d{2}-\d{2}-\d{2}',str(meta.get('published_at') or url.path))
        if publication and cutoff and publication[0]>cutoff:
            continue
        pages={p['page']:match_compact(p['text']).replace(',','') for p in document_pages(source)
               if not p.get('native_text_issue')}
        cover=''.join(body for n,body in pages.items() if n<=2)
        if match_compact(target) not in cover or year+'年度企业社会责任报告' not in cover:
            continue
        learning=[n for n,t in pages.items() if all(k in t for k in (
            '用友大学、总部业务单元培训岗、各一线机构培训岗的三级培训体系',
            '数千万用于公司员工的培训与培养','训战结合、以考促学',
            '在线学习率为99.99%','人均月度学习时长123分钟','在线考试达到43777人次'))]
        professional=[n for n,t in pages.items() if all(k in t for k in (
            '近100个职位小类','95%以上职位小类','25种社会职业资格机构认证证书','任职认证课程10余门',
            '转身计划','登山者计划','管理三板斧','业务研讨项目','总裁研修会','emba项目',
            '青年干部训练营','采用721原则','年度发展千名','got','文化共识会','价值观复盘会','领导力工作坊',
            '2729名干部与专家','后备分公司总经理','职业生涯规划','成果举证认证流程','鼓励员工业余时间获得学位',
            '进修资助与emba项目','预备干部','现任总经理','线上线下、授课辅导、实践复盘','7月公司举办“从erp到bip',
            '干部管理制度','专业人员发展与管理制度'))]
        if len(learning)==len(professional)==1 and 0<=professional[0]-learning[0]<=2:
            results.add((eid,learning[0],professional[0]))
    if len(results)!=1:
        return section,[]
    eid,learning,professional=results.pop()
    old_table=re.compile(r'(?m)^<!-- optional-visual -->\n\| 项目/指标 \| 数值/内容 \| 资料来源 \|\n'
        r'\| --- \| --- \| --- \|\n'
        rf'\| {year}年在线学习率 \| 99\.99% \| \[{eid}\] \|\n'
        rf'\| {year}年人均月度学习时长 \| 123分钟 \| \[{eid}\] \|\n')
    detail=(
        f'**{year}年培训与晋升制度**\n\n'
        f'公司当时由用友大学、总部业务单元和一线机构分三级负责培训，披露年度投入数千万元。'
        f'{_TRAINING_METHOD_STATEMENT}当年在线学习率为99.99%，人均月度在线学习123分钟，'
        f'在线考试43,777人次（社会责任报告 PDF 第 {learning} 页）。[{eid}]\n\n'
        '| 核验维度 | 公司当年披露的制度和执行记录 | 原件 |\n| --- | --- | --- |\n'
        f'| 专业发展 | 入职时提供职业规划课程和辅导，可从近100个职位小类选择方向。95%以上职位小类设分级成果标准，并要求提交成果举证。公司支持学习和认证。25种职业资格证书可作晋升参考，另有10余门内部认证课程 | PDF 第 {professional} 页 [{eid}] |\n'
        f'| 干部梯队 | 新任、后备及基层干部对应转身计划、登山者计划和管理三板斧。中高层参加业务研讨，高管安排包括总裁研修、进修资助及EMBA项目。'
        f'另有预备干部、后备分公司总经理和现任总经理等专项。青年干部训练营采用721原则，结合线上线下学习、授课辅导及实践复盘 | PDF 第 {professional} 页 [{eid}] |\n'
        f'| 课程与讲师 | 课程面向领导力、销售、售前、交付及新员工。公司组织目标共识会、文化共识会、价值观复盘会及领导力工作坊。'
        f'7月举办从ERP到BIP的夏令营，2,729名干部和专家在线参加战略研讨。依据干部与专业人员管理制度，公司倡导培养兼职讲师和导师，提出每年发展千名干部及专家兼职讲师 | PDF 第 {professional} 页 [{eid}] |\n\n'
        '相关数据反映当年培训安排和参与情况。各类人员晋升、继任和后续留任的实际结果仍待核对。'
    )
    previous=[prior[0]]
    updated=section[:prior.start()]+detail+section[prior.end():]
    if table:=old_table.search(updated,start,prior.start()):
        previous.append(table[0].rstrip())
        updated=updated[:table.start()]+updated[table.end():]
    return updated,previous



def verified_disclosed_training_rewrite(section, finding, archived, target, sources, indexed_ids, cutoff=''):
    """Replay the retained prior training copy and its source-bound consolidation."""
    ids=set(finding.get('evidence_ids',()))
    if len(ids)!=1 or not ids<=indexed_ids:
        return False
    eid=next(iter(ids))
    old=finding['text'].strip()
    if '721原则' not in old or 'EMBA项目' not in old:
        return False
    variants=(
        (
            '为推进干部年轻化、激发队伍活力并搭建基于业务发展的干部人才梯队，公司制定了相关制度，建立了青年干部培养体系。'
            '具体措施包括举办青年干部训练营，采用721原则（70%实践、20%辅导、10%培训）、线上线下结合、授课辅导及实践复盘等训战结合方式，'
            '全方位培养青年干部队伍，促进高素质、高潜力干部脱颖而出。',
            r'20\d{2}年度公司为推进干部年轻化举办青年干部训练营，采用“721原则”，结合线上线下学习、授课辅导和实践复盘培养青年干部'
            r'（社会责任报告 PDF 第 \d+ 页）。',
        ),
        (
            '此外，公司还针对预备干部、后备分公司总经理、现任总经理等特定岗位开展专项培养。'
            '为激发队伍活力，公司制定了相关制度建立青年干部培养体系，举办青年干部训练营，'
            '采用“721原则”（即70%实践、20%辅导、10%培训）及线上线下结合的方式进行全方位培养。',
            r'此外，公司还针对预备干部、后备分公司总经理、现任总经理等特定岗位开展专项培养（社会责任报告 PDF 第 \d+ 页）。',
        ),
    )
    for block in archived:
        if not _LEGACY_TRAINING_RECAPS.fullmatch(block.strip()):
            continue
        applicable=False
        for previous,current in variants:
            if previous not in old:
                continue
            quoted=re.search(current+rf'\[{eid}\]',block)
            applicable=bool(quoted and old.replace(previous,quoted[0]) in block)
            if applicable:
                break
        if not applicable:
            continue
        prefix=_TRAINING_HEADING+'\n\n'
        rendered,retained=consolidate_disclosed_training(prefix+block.strip(),target,
            [source for source in sources if evidence_id(source)==eid],cutoff)
        replacement=rendered.removeprefix(prefix)
        if retained==[block.strip()] and section.count(replacement)==1:
            return True
    return False



_CURRENT_RECRUITMENT = re.compile(
    r'(?m)^在青年人才储备方面，公司持续完善校招体系，重点推动“友新星”实习留用项目及高潜人才计划，'
    r'构建高质量校招人才储备库。(?P<year>20\d{2})年深化与(?P<schools>\d+)余所国内重点高校联系，'
    r'举办各类校企活动(?P<events>\d+)场，学生参与人数超(?P<students>[\d,]+)人；'
    r'秋招空宣观看人次逾(?P<online>\d+)万。$'
)
_CURRENT_CERTIFICATION = re.compile(
    r'(?m)^3\. \*\*专业资格认证激励\*\*：[^\n]+?'
    r'(?P<year>20\d{2})年累计投入(?P<amount>\d+\.\d+)万元，支持(?P<total>\d+)名员工获得相关认证'
    r'（PMP®(?P<pmp>\d+)人、ITIL®(?P<itil>\d+)人、托业(?P<toeic>\d+)人）。$'
)
_CURRENT_LEADERSHIP = re.compile(
    r'(?m)^在管理层领导力提升方面，公司规模化赋能新任基层干部，定制化支持各机构核心团队发展，'
    r'实现干部能力提升与组织需求的有效对接，该目标亦披露为已完成。具体执行上，面向新任一线干部开展“启航计划”，'
    r'通过全年四阶段系统培养，赋能(?P<junior>\d+)位新任基层干部；面向中高层干部开设领导力工作坊和课程，'
    r'覆盖干部(?P<workshop>\d+)余人。此外，通过优才专项（如客户经营机构后备总经理训练营）等定制化赋能项目，'
    r'支持覆盖中高层、基层(?P<combined>\d+)余位人员实现领导力提升。\n\n'
)
_ESG_TRAINING_HEADING = re.compile(r'(?ms)^### 人才储备、培养与梯队建设\n\n(?P<body>.*?)(?=^### |\Z)')
_ESG_TRAINING_PAGE = r'（可持续发展报告 PDF 第 [1-9]\d* 页）。\[E-[A-F0-9]{12}\]'


def consolidate_esg_training_recaps(section, target, sources, cutoff=''):
    """Merge repeated recruiting, certification and leadership claims from one issuer report."""
    heading = _ESG_TRAINING_HEADING.search(section)
    if not heading:
        return section
    body = heading['body']
    recruitment, certification, leadership = (
        pattern.search(body) for pattern in (_CURRENT_RECRUITMENT, _CURRENT_CERTIFICATION, _CURRENT_LEADERSHIP)
    )
    if not (recruitment and certification and leadership and recruitment['year'] == certification['year']):
        return section
    year = recruitment['year']
    r, c, a = (m.groupdict() for m in (recruitment, certification, leadership))
    recruitment_recap = re.compile(
        rf'(?m)^{re.escape(target)}在人才储备方面重点推进校企合作与校园招聘体系建设。{year}年，公司深化与{r["schools"]}余所'
        rf'国内重点高校的联系，通过“走出去、请进来”系列校企互动活动强化品牌认知与人才链接；全年累计举办各类校企活动{r["events"]}场，'
        rf'学生参与人数超{r["students"]}人，宣传辐射人数达(?P<reach>[\d,]+)\+。此外，公司创新设计沉浸式、强互动的高潜人才Open Day活动，'
        r'该活动满意度达满分，收获学生“有趣、惊艳”的积极反馈，旨在提升应聘体验与雇主品牌吸引力，促进人才转化。\n\n'
    ).search(body)
    certification_recap = re.compile(
        rf'(?m)^在人才培养与专业认证支持方面，公司执行相关激励制度以鼓励员工考取专业资格证书。{year}年，'
        rf'公司累计投入{re.escape(c["amount"])}万元，支持{c["total"]}名员工获得相关认证，具体分布为：PMP®认证{c["pmp"]}人、'
        rf'ITIL®认证{c["itil"]}人、托业考试{c["toeic"]}人。上述数据来源于《{re.escape(target)}\s*{year}\s*年可持续发展'
        r'（ESG）报告》。\n\n'
    ).search(body)
    leadership_overlap = '这个人数与上表工作坊覆盖人数的重叠范围未披露。'
    if not (recruitment_recap and certification_recap and all(term in body for term in (
        f'通过全年四阶段的系统培养，赋能{a["junior"]}位新任基层干部',
        f'领导力工作坊/课程 | 中高层干部 | 覆盖{a["workshop"]}+人',
        f'中高层、基层{a["combined"]}余位人员提升领导力',
        leadership_overlap,
        '客户经营机构后备总经理训练营',
    ))):
        return section
    source = _esg_training_original(body, target, sources, cutoff, r, c, a, recruitment_recap['reach'])
    if not source:
        return section
    eid, recruitment_page, training_page, completion_page = source
    campus = recruitment[0].removesuffix('。') + (
        f'。公司披露通过“走出去、请进来”开展校企互动，活动宣传触达{recruitment_recap["reach"]}人以上。'
        '公司称高潜人才开放日采用沉浸式互动，活动满意度为满分，并引用部分学生的积极反馈'
        f'（可持续发展报告 PDF 第 {recruitment_page} 页）。[{eid}]'
    )
    credential = _located_esg_certification(certification[0], eid, training_page)
    completion = (
        f'{year}年可持续发展报告将新任基层干部培养及核心团队定制支持列入管理层领导力目标，'
        f'公司把该目标列为“已完成”（PDF 第 {completion_page} 页）。[{eid}]'
        '公司披露了项目覆盖人数，干部能力变化及业务成效仍待核对。'
    )
    for block in (recruitment_recap, certification_recap, leadership):
        body = body.replace(block[0], '', 1)
    body = body.replace(recruitment[0], campus, 1).replace(certification[0], credential, 1)
    body = body.replace(leadership_overlap, leadership_overlap + '\n\n' + completion, 1)
    return section[:heading.start('body')] + body + section[heading.end('body'):]


def verified_esg_training_recaps(section, findings, target, sources, indexed_ids, cutoff=''):
    """Replay the exact consolidation of two reviewed findings against indexed original pages."""
    from .company_people import qualify_succession_target

    heading = _ESG_TRAINING_HEADING.search(section)
    if not heading:
        return set()
    body = heading['body']
    policy, outcomes = [], []
    for finding in findings:
        if finding.get('chapter') != 8:
            continue
        parts = finding['text'].strip().split('\n\n')
        if (len(parts) == 3 and _CURRENT_LEADERSHIP.fullmatch(parts[1]+'\n\n')
                and _CURRENT_RECRUITMENT.fullmatch(parts[2])):
            policy.append((finding['finding_id'],parts))
        elif (len(parts) == 2 and parts[0].startswith(target+'在人才储备方面重点推进校企合作')
                and parts[1].startswith('在人才培养与专业认证支持方面')):
            outcomes.append((finding['finding_id'],parts))
    if len(policy) != 1 or len(outcomes) != 1:
        return set()
    (policy_id,(succession,leadership,recruitment)), = policy
    (outcomes_id,(recruitment_recap,certification_recap)), = outcomes
    campus_pattern = r'(?m)^'+re.escape(recruitment)+r'公司披露通过[^\n]+'+_ESG_TRAINING_PAGE+r'$'
    certificate_pattern = (r'(?m)^(?P<old>3\. \*\*专业资格认证激励\*\*：[^\n]+)'
                           +_ESG_TRAINING_PAGE+r'$')
    status_pattern = r'(?m)^20\d{2}年可持续发展报告将新任基层干部培养及核心团队定制支持[^\n]+\n\n'
    campus, certificate, status = (list(re.finditer(pattern,body))
                                   for pattern in (campus_pattern,certificate_pattern,status_pattern))
    if not all(len(matches) == 1 for matches in (campus,certificate,status)):
        return set()
    cited = [set(re.findall(r'\[(E-[A-F0-9]{12})\]',matches[0][0]))
             for matches in (campus,certificate,status)]
    if len(cited[0]) != 1 or cited[0] != cited[1] or cited[0] != cited[2] or not cited[0] <= indexed_ids:
        return set()
    originals = [source for source in sources if evidence_id(source) in cited[0]]
    if succession not in body:
        checked = qualify_succession_target(succession,target,originals,cutoff,indexed_ids=cited[0])
        if checked == succession or checked not in body:
            return set()
    old_certificate = certificate[0]['old']+'。'
    if not _CURRENT_CERTIFICATION.fullmatch(old_certificate):
        return set()
    draft = body.replace(status[0][0],'',1).replace(campus[0][0],recruitment,1)
    draft = draft.replace(certificate[0][0],old_certificate,1)
    draft = '\n\n'.join((leadership,recruitment_recap,certification_recap,draft))
    candidate = section[:heading.start('body')]+draft+section[heading.end('body'):]
    if consolidate_esg_training_recaps(candidate,target,originals,cutoff) != section:
        return set()
    return {policy_id,outcomes_id}


def _located_esg_certification(text, evidence, page):
    return text.removesuffix('。') + f'（可持续发展报告 PDF 第 {page} 页）。[{evidence}]'


def _esg_certification_terms(values):
    return (f'累计投入{values["amount"]}万元', f'支持{values["total"]}名员工获得相关认证',
            f'pmp®{values["pmp"]}人', f'itil®{values["itil"]}人', f'托业{values["toeic"]}人')


def _esg_original_pages(source, target, year, cutoff):
    url = urlsplit(str(get(source, 'url') or ''))
    meta = get(source, 'source_metadata') or {}
    if not exchange(source) or meta.get('entity_validation') in {
        'rejected', 'ambiguous', 'related_entity_context',
    }:
        return {}
    publication = re.search(r'20\d{2}-\d{2}-\d{2}', str(meta.get('published_at') or url.path))
    if publication and cutoff and publication[0] > cutoff:
        return {}
    pages = {p['page']: match_compact(p['text']) for p in document_pages(source)
             if not p.get('native_text_issue')}
    cover = ''.join(text for n, text in sorted(pages.items()) if n <= 2)
    if (match_compact(target) not in cover or '可持续发展' not in cover
            or not re.search(rf'报告时间范围[:：]{year}年1月1日至{year}年12月31日', cover)):
        return {}
    return pages


def verified_esg_certification_locator(section, finding, target, sources, indexed_ids, cutoff=''):
    """Accept an original-page citation added to an otherwise identical reviewed finding."""
    prior = finding['text'].strip()
    matches = list(_CURRENT_CERTIFICATION.finditer(prior))
    if len(matches) != 1:
        return False
    certification, = matches
    terms = _esg_certification_terms(certification)
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or f'[{sid}]' not in section:
            continue
        pages = _esg_original_pages(source, target, certification['year'], cutoff)
        for page, text in pages.items():
            if not all(term in text for term in terms):
                continue
            line = _located_esg_certification(certification[0], sid, page)
            if prior[:certification.start()] + line + prior[certification.end():] in section:
                return True
    return False


def _esg_training_original(body, target, sources, cutoff, recruitment, certificate, leadership, reach):
    r, c, a = recruitment, certificate, leadership
    campus = (
        f'{r["schools"]}余所国内重点高校', f'校企活动{r["events"]}场', f'学生参与人数超{r["students"]}人',
        f'宣传辐射人数达{reach}+', f'秋招空宣观看人次逾{r["online"]}万', 'openday活动', '满意度达满分',
        '友新星', '有趣、惊艳', '走出去、请进来', '沉浸式、强互动',
    )
    professional = (*_esg_certification_terms(c), '全年四阶段系统培养',
        f'赋能{a["junior"]}位新任基层干部', f'覆盖干部{a["workshop"]}+人',
        f'覆盖中高层、基层{a["combined"]}余位人员', '客户经营机构后备总经理训练营',
    )
    leadership_status = ('规模化赋能新任基层干部', '定制化支持各机构核心团队发展',
                         '已完成管理层领导力')
    year, originals = r['year'], set()
    for source in sources:
        sid = evidence_id(source)
        if f'[{sid}]' not in body:
            continue
        pages = _esg_original_pages(source, target, year, cutoff)
        hits = [[n for n, text in pages.items() if all(word in text for word in required)]
                for required in (campus, professional, leadership_status)]
        if all(len(page_hits) == 1 for page_hits in hits):
            originals.add((sid, *(page_hits[0] for page_hits in hits)))
    return next(iter(originals)) if len(originals) == 1 else None


_TRAINING_METHOD_STATEMENT = '公司采用训战结合、以考促学的方式分序列分层培养员工。'
_TRAINING_METHOD_SUMMARY = '公司当时由用友大学、总部业务单元和一线机构分三级负责培训，披露年度投入数千万元。'
_TRAINING_OUTPUT = re.compile(
    rf'(?m)^\*\*(?P<year>20\d{{2}})年培训与晋升制度\*\*\n\n{re.escape(_TRAINING_METHOD_SUMMARY)}'
    rf'(?P<method>{re.escape(_TRAINING_METHOD_STATEMENT)})?'
    r'当年在线学习率为99\.99%，人均月度在线学习123分钟，在线考试43,777人次'
    r'（社会责任报告 PDF 第 (?P<page>\d+) 页）。\[(?P<source>E-[0-9A-F]{12})\]$'
)


def _training_method_original(section,target,sources,indexed_ids=None):
    from .company_text import match_compact

    output = _TRAINING_OUTPUT.search(section)
    if not output or (indexed_ids is not None and output['source'] not in indexed_ids):
        return None
    for source in sources:
        if evidence_id(source)!=output['source']:
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover=''.join(text for number,text in pages.items() if number<=2)
        if match_compact(target) not in cover or output['year']+'年度企业社会责任报告' not in cover:
            continue
        main = pages.get(int(output['page']), '')
        if not all(marker in main for marker in (
            '用友大学、总部业务单元培训岗、各一线机构培训岗的三级培训体系',
            '数千万用于公司员工的培训与培养',
            '采取训战结合、以考促学的方式分序列分层开展培训与培养',
            '员工在线学习率为99.99%','人均月度学习时长123分钟','在线考试达到43,777人次',
        )):
            continue
        lecturers=[number for number,body in pages.items() if all(marker in body for marker in (
            '《干部管理制度》和《专业人员发展与管理制度》',
            '年度发展千名干部、专家兼职讲师',
        ))]
        if len(lecturers)==1:
            return output,lecturers[0]
    return None


def retain_disclosed_training_method(section,target,sources,*,indexed_ids=None):
    original = _training_method_original(section,target,sources,indexed_ids)
    if not original or original[0]['method']:
        return section
    output,_=original
    replacement=output[0].replace(_TRAINING_METHOD_SUMMARY,_TRAINING_METHOD_SUMMARY+_TRAINING_METHOD_STATEMENT,1)
    return section[:output.start()]+replacement+section[output.end():]


_LEGACY_TRAINING_WITH_Q1 = re.compile(
    r'(?P<target>[^。\n]+?股份有限公司)建立了由用友大学、总部业务单元培训岗及各一线机构培训岗构成的三级培训体系。'
    r'公司年度投入数千万用于员工培训，采取“训战结合、以考促学”的方式分序列分层开展培训。'
    r'据(?P<year>20\d{2})年度社会责任报告披露，员工在线学习率为99\.99%，人均月度学习时长为123分钟，'
    r'在线考试达到43,777人次。此外，公司通过《干部管理制度》和《专业人员发展与管理制度》推进内部讲师制度，'
    r'年度发展千名干部、专家兼职讲师。\n\n(?P<quarter>[^\n]+)'
)


def verified_training_and_quarterly_workforce(section,finding,target,sources,indexed_ids,cutoff=''):
    from .company_quarterly_people import quarterly_training_snapshot_is_represented

    prior = _LEGACY_TRAINING_WITH_Q1.fullmatch(finding['text'].strip())
    if not prior or prior['target']!=target or prior['quarter'] in section:
        return False
    original = _training_method_original(section,target,sources,indexed_ids)
    if not original:
        return False
    output,lecturers = original
    if (not output['method'] or prior['year']!=output['year']
            or output['source'] not in finding.get('evidence_ids',())):
        return False
    lecturer_fact = (
        '依据干部与专业人员管理制度，公司倡导培养兼职讲师和导师，提出每年发展千名干部及专家兼职讲师'
        f' | PDF 第 {lecturers} 页 [{output["source"]}] |'
    )
    return lecturer_fact in section and quarterly_training_snapshot_is_represented(
        section,prior['quarter'],target,sources,cutoff,indexed_ids=indexed_ids)
