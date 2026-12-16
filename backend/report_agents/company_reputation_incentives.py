"""Keep governance details under internal incentives and distinguish employee feedback."""

import re

from .company_growth_review import _exchange_pages
from .company_management import first_vesting_reference, grant_event_reference
from .company_text import match_compact


_POLICY = (
    r'根据(?P<target>[^。\n]+?)(?P<year>20\d{2})年年度报告披露，公司建立了针对高级管理人员的绩效评价制度。'
    r'该制度由公司董事会按年度对高级管理人员的业绩和履行职责情况进行考评，'
    r'并根据考评结果决定下一年度的年薪定级、岗位安排直至聘用与否。'
    r'此外，公司对高级管理人员实行与公司年度经营业绩挂钩的绩效奖金制。'
)
_GRANT_POLICY = (
    r'在激励机制方面，公司根据发展需要对包括高级管理人员在内的骨干员工实施股权激励计划，该计划在符合规定条件时实施。'
    r'报告期内，公司披露了董事及高级管理人员被授予股权激励的具体情况，并说明了因激励对象发生变动或业绩考核不达标等原因，'
    r'部分已授出股票期权被作废、限制性股票被回购注销的实际执行结果。'
    r'上述信息反映了公司在员工（特别是高管及骨干）评价与激励方面的制度安排及阶段性执行情况'
)
_GRANT_LEAD = (
    r'根据(?P=target)(?P=year)年年度报告披露，公司通过严格的股权激励考核机制'
    r'反映对员工（含高管及核心骨干）业绩表现的内部评价与约束。具体事实如下：'
)
_VISIBLE = re.compile(
    r'(?m)^' + _POLICY + r'\n\n' + _GRANT_POLICY
    + r'。(?P<gap>本次核对尚未见到第三方独立访谈记录。公司已披露20\d{2}年整体员工流失率，'
      r'具体口径见第8章。\[E-[0-9A-F]{12}\])\n\n'
      r'\[(?P<sid>E-[0-9A-F]{12})\]\n\n' + _GRANT_LEAD + r'\n\n'
      r'股票期权作废和限制性股票回购注销的日期、人数和数量见第4章“内部激励”'
      r'（年度报告 PDF 第 (?P<grant>\d+) 页）。\[(?P=sid)\]\n\n'
      r'\*\*员工持股计划归属情况\*\*：考核和归属结果见第4章“内部激励”'
      r'（年报 PDF 第 (?P<vesting>\d+) 页）。\[(?P=sid)\]\n\n'
      r'\*\*局限说明\*\*：上述信息仅展示了公司内部基于既定规则执行的客观结果（如考核不达标导致的权益作废），'
      r'反映了公司激励约束机制的执行力度。这些激励执行数据应与员工反馈分开解读。'
      r'因此，无法据此全面评估员工对公司的整体口碑或满意度。\n\n\[(?P=sid)\]$'
)
_ORIGINAL_POLICY = re.compile(
    _POLICY + r'\n\n' + _GRANT_POLICY
    + r'，但本次(?:提供的)?(?:本次)?已核对的资料中尚未见到普通员工的满意度调查、'
      r'第三方独立访谈记录或具体的员工离职率等量化评价指标。'
)
_ORIGINAL_GRANTS = re.compile(
    r'根据(?P<target>[^。\n]+?)(?P<year>20\d{2})年年度报告披露，公司通过严格的股权激励考核机制'
    r'反映对员工（含高管及核心骨干）业绩表现的内部评价与约束。具体事实如下：\n\n'
    r'1\. \*\*股票期权作废情况\*\*：(?P<options_day>20\d{2}年\d+月\d+日)，公司第[^。\n]+会议审议通过议案，'
    r'因部分股权激励对象发生[^。\n]+，决定作废(?P<options_people>\d+)人已获授但未获准行权的股票期权共计'
    r'(?P<options>[\d,]+)份。报告期内公司已实际执行上述作废操作。\n\n'
    r'2\. \*\*限制性股票回购注销情况\*\*：(?P<shares_day>20\d{2}年\d+月\d+日)，公司董事会及监事会审议通过议案，'
    r'因原股权激励对象[^等。\n]+等(?P<shares_people>\d+)人发生[^。\n]+，'
    r'决定回购注销已获授但尚未解锁的限制性股票共计(?P<shares>[\d,]+)股。'
    r'此外，另有[^等。\n]+等(?P<waiver_people>\d+)人放弃[^。\n]+股票期权行权共计(?P<waiver>[\d,]+)份，公司予以作废。\n\n'
    r'3\. \*\*员工持股计划归属情况\*\*：(?P<plan>20\d{2})年度员工持股计划第一个锁定期于'
    r'(?P<vest_day>20\d{2}年\d+月\d+日)届满。根据公司层面、经营单元层面及个人层面的绩效考核结果，'
    r'该考核期可以归属的股份数量为(?P<vest_shares>[\d,]+)股，占公司当前总股本的(?P<ratio>[\d.]+)%。\n\n'
    r'4\. \*\*高管考评机制\*\*：公司对高级管理人员实施绩效评价制度，由董事会按年度对业绩和履职情况进行考评，'
    r'结果直接决定下一年度的年薪定级、岗位安排及聘用与否，并实行与公司年度经营业绩挂钩的绩效奖金制。\n\n'
    r'\*\*局限说明\*\*：上述信息仅展示了公司内部基于既定规则执行的客观结果（如考核不达标导致的权益作废），'
    r'反映了公司激励约束机制的执行力度，但并未提供员工对公司管理、文化或工作环境的主动主观评价数据'
    r'（如满意度调查、离职率分析或员工访谈记录）。因此，无法据此全面评估员工对公司的整体口碑或满意度。'
)


def _evidence(target, year, sources, cutoff, ids, governance):
    grants = grant_event_reference(governance, sources, target)
    vesting = first_vesting_reference(governance, target, sources, ids)
    if not grants or not vesting or grants[0] != vesting[1] or grants[0] not in ids:
        return None
    known_pages = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff)
                   if sid == grants[0] and match_compact(target+year+'年年度报告') in match_compact(pages[1])]
    if len(known_pages) != 1:
        return None
    sid, pages = known_pages[0]
    normalized = {page: match_compact(text) for page,text in pages.items()}
    policy = [page for page,text in normalized.items() if all(
        term in text for term in ('董事会按年度对公司高级管理人员的业绩和履行职责情况进行考评',
            '年薪定级、岗位安排直至聘用与否','经营业绩挂钩的绩效奖金制','包括高级管理人员在内的骨干员工实施股权激励计划',
            '符合计划中规定的条件时实施'))]
    if len(policy) != 1 or '### 内部激励' not in governance:
        return None
    executions = []
    for kind, unit, label in (('options','份','作废上述股票期权'),('shares','股','回购注销上述限制性股票')):
        _, quantity = grants[2][kind]
        signature = re.compile(rf'{quantity}{unit}。报告期内，公司已实际{label}')
        matches = [page for page,text in normalized.items() if signature.search(text.replace(',',''))]
        if len(matches) != 1:
            return None
        executions.append(matches[0])
    return sid, policy[0], grants, vesting, executions


def _render(year, proof):
    sid, policy_page, grants, _, execution_pages = proof
    return (
        f'高管考评和激励方面，{year}年年报披露，董事会按年考评高级管理人员的业绩与履职，'
        '考评结果用于确定次年薪酬、岗位及是否续聘。绩效奖金与公司经营业绩挂钩。'
        f'长期股权激励按计划条件实施（年报 PDF 第 {policy_page} 页）。[{sid}]'
        f'董事会审议及可归属股份见年报 PDF 第 {grants[1]} 页。[{sid}]'
        f'期权作废见年报 PDF 第 {execution_pages[0]} 页。[{sid}]'
        f'限制性股票实际回购注销见年报 PDF 第 {execution_pages[1]} 页。[{sid}]'
        '第4章“内部激励”列有具体执行记录。'
        '这些记录反映考核和激励的执行情况。员工满意度以上述调查为准。')


def project_employee_incentives(section, target, sources, cutoff='', *, indexed_ids=None, governance=''):
    match = _VISIBLE.search(section)
    if not match or match['target'] != target:
        return section
    sid = match['sid']
    if indexed_ids is not None and sid not in indexed_ids:
        return section
    proof = _evidence(target,match['year'],sources,cutoff,{sid},governance)
    if not proof or (str(proof[2][1]),str(proof[3][2])) != (match['grant'],match['vesting']):
        return section
    return section[:match.start()] + _render(match['year'],proof) + '\n\n' + match['gap'] + section[match.end():]


def verified_employee_incentives(section, finding, target, sources, ids, cutoff='', *, governance=''):
    if finding.get('aspect') != '员工评价':
        return False
    old = finding['text'].strip()
    policy, grants = _ORIGINAL_POLICY.fullmatch(old), _ORIGINAL_GRANTS.fullmatch(old)
    match = policy or grants
    if not match or match['target'] != target:
        return False
    proof = _evidence(target,match['year'],sources,cutoff,ids.intersection(finding.get('evidence_ids',())),governance)
    if not proof or _render(match['year'],proof) not in section:
        return False
    if policy:
        return '本次核对尚未见到第三方独立访谈记录。' in section and '整体员工流失率，具体口径见第8章。' in section
    events, dates = proof[2][2:]
    for key in events:
        if events[key] != (grants[key+'_people'],grants[key].replace(',','')):
            return False
    event = proof[3][0]
    return ({grants['options_day'],grants['shares_day']} <= dates
            and (grants['plan'],grants['vest_day'],grants['vest_shares'],grants['ratio']) ==
            (event['plan'],event['day'],event['shares'],event['ratio']))
