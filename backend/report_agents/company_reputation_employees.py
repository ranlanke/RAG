"""Verify staffing and campus recruitment disclosures cited as reputation context."""

import re
from decimal import Decimal

from .company_growth_review import _exchange_pages
from .company_text import match_compact


_HEADCOUNT = re.compile(
    r'此外，现有证据还提供了公司在(?P<year>20\d{2})年年度报告中披露的员工数量变动客观事实：'
    r'截至报告期末，公司员工数量为(?P<total>[\d,]+)人，比(?P=year)年初减少(?P<decrease>[\d,]+)人；'
    r'公司称此举旨在优化组织和人才结构，控制人员规模，加大AI应用以提升人效。'
)
_CAMPUS = re.compile(
    r'在外部人才吸引与雇主口碑方面，报告显示公司深化与(?P<schools>\d+)余所国内重点高校的联系，'
    r'(?P<year>20\d{2})年累计举办各类校企活动(?P<events>\d+)场，学生参与人数超(?P<attendance>[\d,]+)人，'
    r'宣传辐射人数达(?P<reach>[\d,]+)\+；其中高潜人才Open Day活动满意度达满分，'
    r'收获学生“有趣、惊艳”的积极反馈，提升了应聘体验与雇主品牌吸引力。'
    r'此外，截至(?P=year)年末，参与公司员工持股计划的员工人数超(?P<holders>[\d,]+)人，'
    r'公司通过股权激励与绩效挂钩机制强化核心员工激励。'
)
_REFS = r'(?:\[E-[0-9A-F]{12}\])+'
_EMPLOYEE_SUBSECTION = re.compile(r'(?ms)^### 员工评价\n\n(?P<body>.*?)(?=^### |\Z)')
_HEADCOUNT_LINE = re.compile(r'(?m)^' + _HEADCOUNT.pattern + _REFS + r'$')
_CAMPUS_LINE = re.compile(r'(?m)^以下是公司披露的校招活动和学生反馈。' + _CAMPUS.pattern + _REFS + r'$')
_SURVEY_HEADCOUNT_LEAD = re.compile(
    r'本次核验的资料中包含了来自员工的主观评价数据。根据(?P<target>[^。\n]+?)'
    r'(?P<year>20\d{2})年可持续发展（ESG）报告披露，公司定期展开员工满意度调查，'
    r'围绕(?P<topics>[^。\n]+?)等维度收集反馈。'
)
_SURVEY_CAMPUS_LEAD = re.compile(
    r'根据(?P<target>[^。\n]+?)发布的《(?P<year>20\d{2})年可持续发展（ESG）报告》，'
    r'在员工评价维度，公司披露了内部满意度调查数据及雇主品牌反馈。'
)
_STAFF_RECAP = re.compile(
    r'(?m)^\*[ \t]+\*\*人员规模与结构：\*\* 截至(?P<year>20\d{2})年末，母公司及主要子公司在职员工合计 '
    r'\*\*(?P<total>[\d,]+)人\*\*，其中技术人员 \*\*(?P<technical>[\d,]+)人\*\*，'
    r'实施运营人员 \*\*(?P<implementation>[\d,]+)人\*\*，销售人员 \*\*(?P<sales>[\d,]+)人\*\*。'
    r'大学本科及以上学历占比约 \*\*(?P<education>[\d.]+)%\*\*。公司建立三级培训体系并投入数千万用于员工培训。$'
)
_RANKINGS_RECAP = re.compile(
    r'(?m)^\*[ \t]+\*\*全球与国内排名：\*\* 公司自述其企业数智化品牌领导地位持续强化，'
    r'是全球高生产力aPaaS、ERP SaaS、财务（FMS）市场TOP10中唯一的亚太厂商，'
    r'也是全球资产管理（EAM）市场TOP10中唯一的亚洲厂商。[^。\n]+。入选Gartner[^。\n]+。$'
)
_EXECUTIVE_RECAP = re.compile(
    r'(?m)^\*[ \t]+\*\*高管治理：\*\* (?P<year>20\d{2})年年报披露，公司对高级管理人员实行年度绩效评价制度，'
    r'结果直接决定年薪定级及聘用，且聘任过程公开透明。$'
)


def _claim_page(originals, target, year, report_title, anchors):
    witnesses = set()
    needles = tuple(map(match_compact, anchors))
    issuer = match_compact(target)
    annual = re.compile(re.escape(issuer+year+'年年度报告')+r'(?!摘要)') if report_title=='年度报告' else None
    for sid, pages in originals:
        cover = match_compact(''.join(text for page, text in sorted(pages.items()) if page <= 3))
        if annual:
            if not annual.search(match_compact(pages[1])):
                continue
        elif not all(marker in cover for marker in (issuer, year, report_title)):
            continue
        for page, text in pages.items():
            compact = match_compact(text)
            if all(needle in compact for needle in needles):
                witnesses.add((sid,page))
    return witnesses.pop() if len(witnesses) == 1 else None


def _staffing(claim, target, originals):
    year, total, decrease = (claim[key] for key in ('year','total','decrease'))
    witness = _claim_page(originals, target, year, '年度报告', (
        '员工与组织发展情况', '优化组织和人才结构，控制人员规模，加大AI应用',
        f'截至报告期末，公司员工数量为{total}人，比{year}年初减少{decrease}人'))
    if not witness:
        return None
    sid, page = witness
    return (
        f'人员规模方面，{year}年末员工{total}人，较年初净减少{decrease}人'
        f'（年报 PDF 第 {page} 页）。[{sid}]公司同期披露了组织调整和AI应用。'
        '人员存量和离职口径见第8章。')


def _staffing_snapshot(claim, target, originals):
    year,total,technical,implementation,sales=(claim[k] for k in ('year','total','technical','implementation','sales'))
    staff=_claim_page(originals,target,year,'年度报告',(
        '报告期末母公司和主要子公司的员工情况',f'在职员工的数量合计{total}',
        f'销售人员{sales}',f'技术人员{technical}',f'实施运营人员{implementation}'))
    training=_claim_page(originals,target,year,'年度报告',(
        '用友大学、总部业务单元培训岗、一线机构三级培训培养体系','投入数千万用于员工的培训与培养'))
    if not staff or not training or staff[0]!=training[0]:
        return None
    sid,page=staff
    pages=dict(originals)[sid]
    education=re.search(r'研究生及以上([\d,]+)大学本科([\d,]+)大学专科[\d,]+大专以下[\d,]+合计'+total,
                         match_compact(pages[page]))
    if not education:
        return None
    numerator=sum(int(x.replace(',','')) for x in education.groups())
    percent=Decimal(numerator)*100/int(total.replace(',',''))
    if f'{percent:.1f}'!=claim['education']:
        return None
    return (f'* **人员规模与结构**：{year}年末，母公司及主要子公司在职员工{total}人。'
            f'其中技术人员{technical}人、实施运营人员{implementation}人、销售人员{sales}人。'
            f'本科及以上占{percent:.1f}%（按{numerator:,}人除以{total}人计算，年报 PDF 第 {page} 页）。[{sid}]'
            f'同年报披露三级培训体系及数千万元级的员工培训投入（年报 PDF 第 {training[1]} 页）。[{sid}]')



_REPUTATION_BRANDS = re.compile(
    r'(?m)^\*[ \t]+\*\*奖项与认证：\*\* 荣获“中国软件产业40周年贡献企业”，'
    r'入选“(?P<year>20\d{2})年度BrandZ最具价值中国品牌100强”。在AI领域，[^\n]+$'
)
_REPUTATION_CSR = re.compile(
    r'(?m)^\*[ \t]+\*\*CSR举措：\*\* (?P<year>20\d{2})年组织员工公益活动支持留守儿童家庭；'
    r'建立供应商社会责任管理系统，要求签署《阳光合作协议》及《社会责任承诺书》，'
    r'(?P=year)年本地化采购比例达(?P<local>[\d.]+)%。\n'
    r'\*[ \t]+\*\*数据安全：\*\* 成立信息安全管理委员会，[^\n]+\n'
    r'\*[ \t]+\*\*反舞弊：\*\* 集团审计监察部直接向董事会汇报，[^\n]+$'
)


def _brand_history(claim,target,originals):
    year=claim['year']
    first=_claim_page(originals,target,year,'年度报告',(
        '中国软件产业40周年贡献企业',f'{year}年度BrandZ最具价值中国品牌100强'))
    last=_claim_page(originals,target,str(int(year)+1),'年度报告',(
        'ISO/IEC 42001:2023人工智能管理体系国际认证',
        '人工智能创新标杆企业','Data&AI最具价值产品/平台','2025中国AI智能体百强'))
    if not first or not last:
        return ''
    return (f'* **奖项与认证**：{year}年报披露“中国软件产业40周年贡献企业”和当年BrandZ榜单入选情况'
            f'（年报 PDF 第 {first[1]} 页）。[{first[0]}]'
            f'{int(year)+1}年报披露公司通过ISO/IEC 42001:2023，并列出企业及产品所获的奖项和榜单'
            f'（年报 PDF 第 {last[1]} 页）。[{last[0]}]认证及奖项可核对授予事项，技术表现仍需产品测试数据。')


def _csr_history(claim,target,originals):
    year,ratio=claim['year'],claim['local']
    community=_claim_page(originals,target,year,'社会责任报告',('支持和帮助流动与留守儿童家庭',))
    procurement=_claim_page(originals,target,year,'社会责任报告',(
        '阳光合作协议','社会责任承诺书',f'本地化采购比例达{ratio}%','成立了信息安全管理委员会'))
    compliance=_claim_page(originals,target,year,'社会责任报告',(
        '获得ISO 27001、C-STAR、EAL3+','该部门直接向公司董事会进行汇报','用友员工商业行为守则',
        '集团审计监察部对于所有线索事项进行了全部调查','成为阳光诚信联盟决策委员会成员单位'))
    if not all((community,procurement,compliance)) or len({match[0] for match in (community,procurement,compliance)})!=1:
        return ''
    sid=community[0]
    return (
        f'* **社会责任及合规披露**：{year}年社会责任报告披露员工志愿服务涉及流动与留守儿童家庭'
        f'（PDF 第 {community[1]} 页）。[{sid}]公司要求供应商签署阳光合作及社会责任文件，'
        f'当年本地化采购比例为{ratio}%，并披露成立信息安全管理委员会'
        f'（PDF 第 {procurement[1]} 页）。[{sid}]同一报告列出ISO 27001等认证以及集团审计监察部向'
        f'董事会汇报、处理已接获线索的安排（PDF 第 {compliance[1]} 页）。[{sid}]'
        '制度及认证按当年报告列示。'
    )


_REPUTATION_ECOSYSTEM = re.compile(
    r'(?m)^\*[ \t]+\*\*伙伴规模：\*\* 截至(?P<year>20\d{2})年末，注册ISV伙伴总计 \*\*(?P<isv>[\d,]+)家\*\*，'
    r'新增BIP原生开发ISV伙伴(?P<new>\d+)家；用友BIP开发者生态注册开发者累计达 \*\*(?P<developers>[\d.]+)万\*\*。'
    r'(?P<prior>20\d{2})年生态伙伴超过(?P<partners>[\d,]+)家，融合伙伴云服务产品超过(?P<products>[\d,]+)多款。$'
)
_REPUTATION_FOUNDATION = re.compile(
    r'(?m)^\*[ \t]+\*\*公益基金：\*\* 用友基金会“商的长城”资助项目开展(?P<edition>[一二三四五六七八九十]+)届，'
    r'累计立项(?P<projects>\d+)个课题，资助总金额(?P<grants>[\d.]+)万元，覆盖(?P<institutions>\d+)个院校及科研机构。$'
)
_CURRENT_ECOSYSTEM = re.compile(
    r'截至(?P<year>20\d{2})年末，公司注册isv伙伴总计(?P<isv>[\d,]+)家，'
    r'[^。]+?新增联合解决方案(?P<solutions>[\d,]+)个、生态解决方案总数累计达到(?P<total>[\d,]+)个，'
    r'[^。]+?注册开发者已达(?P<developers>[\d.]+)万。'
)
_CURRENT_FOUNDATION = re.compile(
    r'发布第(?P<edition>[一二三四五六七八九十]+)届“商的长城”资助项目，[^。]+。[^。]*。'
    r'截至(?P<year>20\d{2})年末，项目累计拨付资金(?P<disbursed>[\d,.]+)万元'
)


def _latest_reputation_stat(originals,target,pattern):
    rows = set()
    for sid,pages in originals:
        cover = match_compact(pages[1]+pages.get(2,''))
        if match_compact(target) not in cover or '可持续发展（esg）报告' not in cover:
            continue
        for page,text in pages.items():
            match = pattern.search(match_compact(text))
            if match and match['year']+'年' in cover:
                rows.add((int(match['year']),sid,page,tuple(match.groupdict().items())))
    if not rows:
        return None
    latest = max(item[0] for item in rows)
    rows = [row for row in rows if row[0]==latest]
    if len(rows)==1:
        year,sid,page,fields=rows[0]
        return year,sid,page,dict(fields)
    return None


def _ecosystem_history(claim,target,originals):
    year,prior=claim['year'],claim['prior']
    annual=_claim_page(originals,target,year,'年度报告',(
        f'注册ISV伙伴总计{claim["isv"]}家',f'新增BIP原生开发ISV伙伴{claim["new"]}家',
        f'注册开发者累计已达{claim["developers"]}万'))
    archived=_claim_page(originals,target,prior,'社会责任报告',(
        f'{prior}年用友集团生态伙伴超过{claim["partners"]}家',f'融合伙伴云服务产品超过{claim["products"]}多款'))
    latest=_latest_reputation_stat(originals,target,_CURRENT_ECOSYSTEM)
    if not annual or not archived:
        return ''
    annual_id,annual_page=annual
    old_id,old_page=archived
    revised = (
        f'* **伙伴规模与口径**：{year}年末注册ISV伙伴{claim["isv"]}家，当年新增BIP原生开发ISV伙伴'
        f'{claim["new"]}家，BIP生态注册开发者累计{claim["developers"]}万'
        f'（年报 PDF 第 {annual_page} 页）。[{annual_id}]'
    )
    if latest and latest[0]>int(year):
        new_year,sid,page,values=latest
        revised+=(f'{new_year}年末注册ISV伙伴{values["isv"]}家，注册开发者{values["developers"]}万，'
                  f'累计生态解决方案{values["total"]}个（可持续发展报告 PDF 第 {page} 页）。[{sid}]')
    return (revised+f'{prior}年披露的生态伙伴超过{claim["partners"]}家、融合伙伴云服务产品超过'
            f'{claim["products"]}款（社会责任报告 PDF 第 {old_page} 页）。[{old_id}]'
            '生态伙伴与注册ISV伙伴的统计范围不同。')


def _foundation_history(claim,target,originals):
    old=_claim_page(originals,target,'2020','社会责任报告',(
        f'成功开展{claim["edition"]}届',f'立项{claim["projects"]}个课题',f'资助总金额{claim["grants"]}万元',
        f'涵盖{claim["institutions"]}个院校及科研机构'))
    latest=_latest_reputation_stat(originals,target,_CURRENT_FOUNDATION)
    if not old:
        return ''
    old_id,old_page=old
    revised = (f'* **公益基金**：2020年社会责任报告披露，“商的长城”资助项目已开展{claim["edition"]}届，'
               f'立项{claim["projects"]}项，披露资助总金额{claim["grants"]}万元，覆盖{claim["institutions"]}个院校'
               f'及科研机构（PDF 第 {old_page} 页）。[{old_id}]')
    if latest and latest[0]>2020:
        year,sid,page,values=latest
        revised += (f'{year}年发布第{values["edition"]}届资助项目，截至{year}年末累计拨付'
                    f'{values["disbursed"]}万元（可持续发展报告 PDF 第 {page} 页）。[{sid}]'
                    '资助金额与已拨付金额按各期披露口径列示。')
    return revised


def project_composite_reputation_sources(section,target,sources,cutoff='',*,indexed_ids=None):
    staff,rank,executive=_STAFF_RECAP.search(section),_RANKINGS_RECAP.search(section),_EXECUTIVE_RECAP.search(section)
    claims = [(pattern.search(section),project) for pattern,project in (
        (_REPUTATION_ECOSYSTEM,_ecosystem_history),(_REPUTATION_FOUNDATION,_foundation_history),
        (_REPUTATION_BRANDS,_brand_history),(_REPUTATION_CSR,_csr_history),
    )]
    if not any((staff,rank,executive)) and not any(claim for claim,_ in claims):
        return section
    originals=[(sid,pages) for sid,pages in _exchange_pages(sources,cutoff)
               if indexed_ids is None or sid in indexed_ids]
    for claim,project in claims:
        if claim and (revised:=project(claim,target,originals)):
            section=section.replace(claim[0],revised,1)
    staffing=_staffing_snapshot(staff,target,originals) if staff else None
    if staffing:
        section=section.replace(staff[0],staffing,1)
    if rank and staffing:
        year=staff['year']
        # Use the same issuer filing already selected for the dated summary.
        ids=set(re.findall(r'\[(E-[0-9A-F]{12})\]',staffing))
        ranked_sources=[(sid,pages) for sid,pages in originals if sid in ids]
        witness=_claim_page(ranked_sources,target,year,'年度报告',(
            '全球高生产力aPaaS市场、全球ERP SaaS市场、全球财务（FMS）市场TOP10中唯一的亚太厂商',
            '全球资产管理（EAM）市场TOP10中唯一的亚洲厂商','源自Gartner报告','源自IDC、赛迪报告'))
        if witness:
            sid,page=witness
            section=section.replace(rank[0],
                f'* **全球与国内排名**：{year}年报转引Gartner、IDC及赛迪研究，覆盖不同地域和软件细分市场'
                f'（年报 PDF 第 {page} 页）。[{sid}]各市场的排名范围和原件见本章“同业对标”。',1)
    if executive:
        year=executive['year']
        annual_refs=set(re.findall(
            rf'{year}年末研发人员为[\d,]+人，占公司总人数的[\d.]+%（年报 PDF 第 \d+ 页）。\[(E-[0-9A-F]{{12}})\]',
            section,
        ))
        staff_sources=[(sid,pages) for sid,pages in originals if sid in annual_refs] if annual_refs else originals
        witness=_claim_page(staff_sources,target,year,'年度报告',(
            '董事会按年度对公司高级管理人员的业绩和履行职责情况进行考评',
            '根据考评结果决定下一年度的年薪定级、岗位安排直至聘用与否','高级管理人员的聘任公开、透明'))
        if witness:
            sid,page=witness
            section=section.replace(executive[0],
                f'* **高管考评**：{year}年报披露，董事会每年考评高管业绩和履职情况，考评结果用于决定下一年度'
                f'薪酬定级、岗位安排和聘用。公司称聘任过程公开透明（年报 PDF 第 {page} 页）。[{sid}]',1)
    return section


def _campus(claim, target, originals):
    year, schools, events, attendance, reach, holders = (
        claim[key] for key in ('year','schools','events','attendance','reach','holders'))
    campus_page = _claim_page(originals,target,year,'可持续发展',(
        f'深化与{schools}余所国内重点高校', f'累计举办各类校企活动{events}场',
        f'学生参与人数超{attendance}人', f'宣传辐射人数达{reach}+',
        '高潜人才Open Day活动（满意度达满分）'))
    shares_page = _claim_page(originals,target,year,'可持续发展',(
        '绩效考核与绩效激励', '员工持股计划', f'工人数超{holders}人'))
    if not campus_page or not shares_page or campus_page[0] != shares_page[0]:
        return None
    sid, page = campus_page
    return (
        f'校招方面，公司披露{year}年与{schools}余所国内重点高校深化联系，举办{events}场校企活动，'
        f'学生参与人数超{attendance}人，宣传触达{reach}人以上。公司称一项高潜人才开放日活动满意度达到满分'
        f'（可持续发展报告 PDF 第 {page} 页）。[{sid}]活动样本量和计分规则未见披露。'
        '\n\n'
        f'公司另披露，截至{year}年末参与员工持股计划的人数超{holders}人'
        f'（可持续发展报告 PDF 第 {shares_page[1]} 页）。[{sid}]')


def project_employee_context(section, target, sources, cutoff='', *, indexed_ids=None):
    match = _EMPLOYEE_SUBSECTION.search(section)
    if not match:
        return section
    body = match['body']
    if not (_HEADCOUNT_LINE.search(body) or _CAMPUS_LINE.search(body)):
        return section
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff)
                 if indexed_ids is None or sid in indexed_ids]
    body = _HEADCOUNT_LINE.sub(lambda claim: _staffing(claim,target,originals) or claim[0],body)
    body = _CAMPUS_LINE.sub(lambda claim: _campus(claim,target,originals) or claim[0],body)
    return section[:match.start('body')] + body + section[match.end('body'):]


def verified_employee_context_rewrite(section, finding, target, sources, indexed_ids, cutoff='', *, people_section=''):
    from .company_people import _SATISFACTION

    if finding.get('aspect') != '员工评价' or not indexed_ids.intersection(finding.get('evidence_ids',())):
        return False
    text = finding['text'].strip()
    headcount, campus = _HEADCOUNT.search(text), _CAMPUS.search(text)
    if bool(headcount) == bool(campus):
        return False
    survey = _SATISFACTION.search(text.replace('参与该调查；','参与该调查。',1))
    if not survey:
        return False
    lead = (_SURVEY_HEADCOUNT_LEAD if headcount else _SURVEY_CAMPUS_LEAD).fullmatch(text[:survey.start()])
    if not lead or lead['target'] != target or lead['year'] != survey['year']:
        return False
    claim = headcount or campus
    if claim['year'] != survey['year']:
        return False
    if headcount:
        if (text[survey.end():claim.start()] or
                text[claim.end():] != '基于上述满意度得分及参与人数，可对员工对公司的整体评价进行初步研判。'):
            return False
        topics = lead['topics']
    else:
        continuation = re.fullmatch(r'调查围绕(?P<topics>[^。\n]+?)等维度展开，并形成了持续改进的闭环管理机制。',
                                    text[survey.end():claim.start()])
        if not continuation or claim.end() != len(text):
            return False
        topics = continuation['topics']
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff) if sid in indexed_ids]
    year, score, scale, count = (survey[key] for key in ('year','score','scale','count'))
    witness = _claim_page(originals,target,year,'可持续发展',(
        f'围绕{topics}等维度', f'{year}年，公司员工满意度调查得分为{score}分（{scale}分）',
        f'共计{count}名员工参与满意度调查'))
    if not witness:
        return False
    sid, page = witness
    locator = f'调查原件见{year}年可持续发展报告 PDF 第 {page} 页。[{sid}]'
    summary = f'{year}年，公司员工满意度调查得分为{score}分（满分{scale}分），共计{count}名员工参与满意度调查。'
    if summary + locator + '参与者反馈及调查口径见第8章。' not in section:
        return False
    if f'满意度调查围绕{topics}等维度' not in people_section or locator not in people_section:
        return False
    revised = (_staffing if headcount else _campus)(claim,target,originals)
    return bool(revised and revised in section)

_COMPOSITE_REPUTATION = re.compile(r'(?ms)^### 综合软实力\n\n(?P<body>.*?)(?=^### |\Z)')


def verified_composite_reputation_rewrite(section,finding,target,sources,ids,cutoff='',*,governance=''):
    """Require a complete reproduction of the historical synthesis and scoped relocations."""
    from .company_distribution_history import project_annual_distribution_history
    from .company_interim_governance import project_dividend_charter_vote
    from .company_management import first_vesting_reference, project_first_vesting
    from .company_reputation import project_annual_rankings, project_overseas_service_scope

    old = str(finding.get('text') or '').strip()
    if (finding.get('aspect') != '综合软实力'
            or not all(marker.search(old) for marker in (_REPUTATION_ECOSYSTEM,_REPUTATION_FOUNDATION,_REPUTATION_BRANDS,_REPUTATION_CSR))):
        return False
    current = _COMPOSITE_REPUTATION.search(section)
    if not current:
        return False
    projected = project_annual_distribution_history(old,5,target,sources,cutoff,indexed_ids=ids)
    projected = project_dividend_charter_vote(projected,target,sources,cutoff,indexed_ids=ids)
    with_comparison = section[:current.start('body')]+projected+'\n\n'+section[current.end('body'):]
    with_comparison = project_annual_rankings(with_comparison,target,sources,cutoff,indexed_ids=ids)
    projected = _COMPOSITE_REPUTATION.search(with_comparison)['body'].strip()
    current_ids=set(re.findall(r'\[(E-[0-9A-F]{12})\]',current['body']))
    projected = project_overseas_service_scope(projected,target,sources,cutoff,indexed_ids=ids,preferred_ids=current_ids)
    projected = project_composite_reputation_sources(projected,target,sources,cutoff,indexed_ids=ids)
    vesting = first_vesting_reference(governance,target,sources,ids)
    projected,archive = project_first_vesting(projected,5,vesting)
    result = current['body'].strip()
    reference = re.compile(r'(?m)^(?:\[E-[0-9A-F]{12}\])+$')
    cited = set(re.findall(r'\[(E-[0-9A-F]{12})\]',result))
    if not archive or not cited or not cited<=ids:
        return False
    missing_independence = '尚未见到来自员工、竞品或合作方的独立交叉访谈记录、量化满意度评分（如NPS）'
    clarified = '尚未见到来自员工、竞品或合作方的独立交叉访谈记录、独立采集的量化满意度评分（如NPS）'
    if clarified in result and re.search(r'公司员工满意度调查得分为[\d.]+分[^\n]+参与满意度调查',section):
        projected = projected.replace(missing_independence,clarified,1)
    return projected.strip()==reference.sub('',result).strip()
