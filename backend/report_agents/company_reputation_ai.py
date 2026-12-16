"""Bind workflow claims, management-system certification, and named awards separately."""

import re

from .company_growth_review import _exchange_pages
from .company_text import match_compact


_RESEARCH_BRIEF = re.compile(
    r'(?m)^年报披露了公司将 AI 用于研发流程的做法。判断这些做法的相对成效，'
    r'仍需同口径的第三方测试或同业数据。\[(?P<sid>E-[0-9A-F]{12})\]$'
)
_AWARD_BLOCK = re.compile(
    r'(?m)^根据[^。\n]{4,44}(?P<year>20\d{2})年年度报告披露，公司在人工智能管理体系认证及行业奖项方面取得进展。'
    r'报告期内，公司成功通过 ISO/IEC 42001:2023 人工智能管理体系国际认证，被描述为国内企业级软件领域率先获此认证的厂商之一。'
    r'此外，公司荣获国际人工智能产业联盟颁发的(?P=year)年度“人工智能创新标杆企业”奖；'
    r'入选虎嗅评选的“(?P=year) GenAI 最强落地公司企业运营 TOP10”；用友 BIP 5\.0 Data Agent 入选'
    r'“(?P=year) 中国 AI 智能体百强”榜单；用友 BIP \| iuap 平台斩获“(?P=year) 年度 Data&AI 最具价值产品/平台”奖。'
    r'上述信息均源自公司自我披露，未提供第三方独立验证报告或具体评审标准细节。\[(?P<sid>E-[0-9A-F]{12})\]$'
)
_MIRRORED_RESEARCH_TEXT = (
    r'公司在人工智能技术应用方面已实现研发流程的深度渗透。据披露，公司已实现AI技术对研发过程的全面赋能，'
    r'具体包括AI代码辅助生成、异常排查以及评审优化等环节，形成了研发工作的流程闭环。'
    r'这一技术实践表明公司将AI工具整合到了内部软件开发与维护的核心环节中，以提升研发效率和质量控制能力。'
)
_MIRRORED_RESEARCH = re.compile(_MIRRORED_RESEARCH_TEXT)
_MIRRORED_DETAIL = re.compile(
    r'(?m)^' + _MIRRORED_RESEARCH_TEXT +
    r'\[(?P<mirror>E-[0-9A-F]{12})\]\n\n'
    r'在产品认可度方面，公司公开披露资料\[(?P=mirror)\]显示，用友BIP 5\.0 Data Agent入选了'
    r'“(?P<year>20\d{2})中国AI智能体百强”榜单。上述信息均源自公司自身披露，'
    r'未提供第三方独立验证数据或具体的技术指标分母（如研发投入占比、专利数量对比等），'
    r'仅能反映公司在特定时间点的资质获取及产品获奖情况。\n\n'
    r'\[(?P=mirror)\]\[E-[0-9A-F]{12}\]\n\n'
)
_RESEARCH_FINDING = re.compile(
    r'^在人工智能研发赋能及管理体系认证方面具备行业领先地位。根据(?P<year>20\d{2})年年度报告披露，'
    r'公司已实现AI技术对研发过程的深度渗透与全面赋能，具体涵盖AI代码辅助生成、异常排查及评审优化等研发工作的流程闭环。'
    r'此外，公司通过了ISO/IEC 42001:2023人工智能管理体系国际认证，成为国内企业级软件领域率先获此认证的厂商之一。'
    r'上述信息源自公司官方披露，反映了其在AI工程化落地及合规管理方面的技术积累。'
    r'\n\n(?P<continuation>在产品战略层面，据20\d{2}年度第一期科技创新债券募集说明书显示，[^\n]+)$'
)
_AWARD_FINDING = re.compile(
    r'^在人工智能研发流程管理及具体产品落地方面具备一定技术积累。根据'
    r'(?P<disclosure>20\d{2}年\d{1,2}月\d{1,2}日)披露的董事会文件，公司已实现AI技术对研发过程的深度渗透与全面赋能，'
    r'具体包括AI代码辅助生成、异常排查及评审优化等研发工作的流程闭环。'
    r'此外，公司通过了ISO/IEC 42001:2023人工智能管理体系国际认证，被描述为国内企业级软件领域率先获此认证的厂商之一。'
    r'\n\n在产品认可度方面，同一来源显示，用友BIP 5\.0 Data Agent入选了“(?P<year>20\d{2})中国AI智能体百强”榜单。'
    r'上述信息均源自公司自身披露，未提供第三方独立验证数据或具体的技术指标分母（如研发投入占比、专利数量对比等），'
    r'仅能反映公司在特定时间点的资质获取及产品获奖情况。$'
)
_SOFTWARE_ENGINEERING = re.compile(
    r'(?m)^关于软件工程能力与资质认证，公司在公开表述中称坚持自主创新发展，构建安全可信的软件工程能力，'
    r'积极建设国家级研发平台、导入\s*IPD\s*体系与自建智能化开发管理平台，并通过\s*CMMI\s*5\s*软件能力成熟度最高级别认证。'
    r'该信息出自《[^。\n]+?(?P<year>20\d{2})年年度报告》及相关公开资料，作为公司对自身技术管理体系的陈述予以记录。'
    r'(?P<refs>(?:\[E-[0-9A-F]{12}\])*)$'
)


def project_esg_software_engineering(section,target,sources,cutoff='',*,indexed_ids=None):
    """Attribute the software management claims to their dated issuer original."""
    from .company_historical_training import _esg_original_pages
    from .company_source_review import evidence_id

    claim = _SOFTWARE_ENGINEERING.search(section)
    if not claim:
        return section
    terms = ('坚持自主创新发展','构建安全可信的软件工程能力','建设国家级研发平台',
             '导入ipd体系与自建智能化开发管理平台','通过cmmi5软件能力成熟度最高级别认证')
    matches = set()
    for source in sources:
        sid = evidence_id(source)
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        for page,text in _esg_original_pages(source,target,claim['year'],cutoff).items():
            positions = [text.find(term) for term in terms]
            if positions[0] >= 0 and positions == sorted(positions) and positions[-1]-positions[0] <= 180:
                matches.add((sid,page))
    cited = set(re.findall(r'\[(E-[0-9A-F]{12})\]',claim['refs']))
    matches = {match for match in matches if match[0] in cited} or matches
    if len(matches)!=1:
        return section
    sid,page = matches.pop()
    replacement = (f'公司在{claim["year"]}年可持续发展报告中披露，持续推进自主创新并建设安全可信的软件工程能力。'
                   f'具体包括建设国家级研发平台、导入集成产品开发（IPD）体系、自建智能化开发管理平台，'
                   f'并通过软件能力成熟度 CMMI 5 级认证'
                   f'（可持续发展报告 PDF 第 {page} 页）。[{sid}]'
                   '这些披露可用于核对研发管理体系和认证，产品性能仍需结合具体测试。')
    return section[:claim.start()]+replacement+section[claim.end():]


def _issuer_ai_pages(target,sources,year,cutoff,indexed_ids,*,sid=None):
    cover=match_compact(target+year+'年年度报告')
    matches=set()
    for eid,pages in _exchange_pages(sources,cutoff):
        if ((sid and eid!=sid) or (indexed_ids is not None and eid not in indexed_ids)
                or cover not in match_compact(pages[1]) or '公司代码' not in match_compact(pages[1])):
            continue
        workflow=set()
        workflow_with_certification=set()
        recognition=set()
        for page,body in pages.items():
            native=match_compact(body)
            if '实现ai代码辅助生成、异常排查、评审优化等研发工作的流程闭环' in native:
                workflow.add(page)
                if '通过iso/iec42001:2023人工智能管理体系国际认证' in native:
                    workflow_with_certification.add(page)
            if all(token in native for token in (
                    '品牌发展情况','通过iso/iec42001:2023人工智能管理体系国际认证',
                    '国际人工智能产业联盟颁发的'+year+'年度“人工智能创新标杆企业”奖',
                    '入选虎嗅评选的“'+year+'genai最强落地公司企业运营top10”',
                    '用友bip5.0dataagent入选“'+year+'中国ai智能体百强”榜单',
                    '用友bip|iuap平台斩获“'+year+'年度data&ai最具价值产品/平台”奖')):
                recognition.add(page)
        workflow=workflow_with_certification or workflow
        if len(workflow)==len(recognition)==1:
            matches.add((eid,workflow.pop(),recognition.pop()))
    return matches.pop() if len(matches)==1 else None


def _render_issuer_ai(year,native):
    sid,workflow,recognition=native
    practice=(
        f'{year}年年报披露，公司已将AI用于研发环节的代码辅助生成、异常排查和评审优化'
        f'（年报 PDF 第 {workflow} 页）。[{sid}]比较研发效率或产品性能仍需同口径测试。')
    awards=(
        f'同一年度报告披露公司通过 ISO/IEC 42001:2023 人工智能管理体系认证'
        f'（年报 PDF 第 {recognition} 页）。[{sid}]'
        '该证书针对管理体系。'
        f'公司另披露获得国际人工智能产业联盟{year}年度“人工智能创新标杆企业”奖，'
        f'入选虎嗅“{year} GenAI 最强落地公司企业运营 TOP10”，'
        f'用友 BIP 5.0 Data Agent 入选“{year} 中国 AI 智能体百强”，'
        f'用友 BIP | iuap 平台获得“{year} 年度 Data&AI 最具价值产品/平台”奖'
        f'（年报 PDF 第 {recognition} 页）。[{sid}]榜单和奖项的评审标准及同口径测试结果还需另核。')
    return practice,awards


def project_issuer_ai_disclosures(section,target,sources,cutoff='',*,indexed_ids=None):
    research=_RESEARCH_BRIEF.search(section)
    awards=_AWARD_BLOCK.search(section)
    if not research or not awards or research['sid']!=awards['sid']:
        return section
    proof=_issuer_ai_pages(target,sources,awards['year'],cutoff,indexed_ids,sid=awards['sid'])
    if not proof:
        return section
    practice,recognition=_render_issuer_ai(awards['year'],proof)
    section=section[:awards.start()]+recognition+section[awards.end():]
    section=section[:research.start()]+practice+section[research.end():]
    duplicate=_MIRRORED_DETAIL.search(section)
    if duplicate and duplicate['year']==awards['year']:
        section=section[:duplicate.start()]+section[duplicate.end():]
    return section


def verified_issuer_ai_rewrite(section,finding,target,sources,indexed_ids,cutoff=''):
    original_ids=set(finding.get('evidence_ids',()))&indexed_ids
    if finding.get('aspect')!='技术实力' or not original_ids:
        return False
    text=finding['text'].strip()
    old=text.removeprefix(target)
    research=_RESEARCH_FINDING.fullmatch(old)
    award=_AWARD_FINDING.fullmatch(old)
    match=research or award
    if match:
        year,sid=match['year'],None
    elif len(original_ids)==1 and (match:=_AWARD_BLOCK.fullmatch(text+f'[{next(iter(original_ids))}]')):
        if f'根据{target}{match["year"]}年年度报告披露' not in text:
            return False
        year,sid=match['year'],match['sid']
    elif _MIRRORED_RESEARCH.fullmatch(text):
        published=re.findall(r'(?m)^(20\d{2})年年报披露，公司已将AI用于研发环节的代码辅助生成、异常排查和评审优化',section)
        if len(published)!=1:
            return False
        year,sid=published[0],None
    else:
        return False
    proof=_issuer_ai_pages(target,sources,year,cutoff,indexed_ids,sid=sid)
    if not proof:
        return False
    practice,recognition=_render_issuer_ai(year,proof)
    return (practice in section and recognition in section
            and (not research or research['continuation'] in section))
