"""Bind historical earnings and distribution decisions to distinct dated evidence."""

import re
from datetime import date
from urllib.parse import urlsplit

from .company_diligence import exchange
from .company_evidence import document_pages, get, source_body
from .company_growth_review import _exchange_pages
from .company_source_review import evidence_id
from .company_text import match_compact, match_text


_AMOUNT = r'[\d,]+'
_RECAP = re.compile(
    r'(?m)^\*[ \t]+\*\*盈利与分红状况：\*\* (?P<year>20\d{2})年年度报告显示，公司最近三个会计年度年均净利润为 '
    rf'\*\*(?P<mean>-{_AMOUNT})元\*\*，处于持续亏损状态。受此影响，尽管最近三年累计现金分红金额（含税）为 '
    rf'\*\*(?P<prior>{_AMOUNT})元\*\*，但现金分红比例因分母为负值标注为“不适用”。'
    r'鉴于(?P=year)年度亏损及20\d{2}年经营计划资金需求，董事会审议拟不派发(?P=year)年度现金红利。'
    rf'合并报表中归属于上市公司普通股股东的净利润为 \*\*(?P<loss>-{_AMOUNT})元\*\*。'
    rf'报告期内，公司以现金方式回购股份计入现金分红的金额为 \*\*(?P<repurchase>{_AMOUNT})元\*\*，'
    r'合计分红金额（含税）亦为该数值，表明公司在盈利承压下仍通过股份回购维持资本回报机制。$'
)
_GOVERNANCE = re.compile(
    r'(?m)^在利润分配方面，鉴于公司(?P<year>20\d{2})年度合并报表中归属于上市公司普通股股东的净利润为'
    rf'(?P<loss>-{_AMOUNT})元（亏损），结合20\d{{2}}年经营计划和资金需求，经董事会审议，'
    r'拟不派发现金红利、不送红股、不以资本公积金转增股本。该利润分配方案尚待(?P=year)年年度股东大会审议批准，'
    r'显示了董事会在财务分配预案制定中的核心职权以及股东大会的最终审批权。$'
)
_DIVIDEND_ROWS = re.compile(
    rf'以现金方式回购股份计入现金分红的金额(?P<repurchase>{_AMOUNT})'
    r'合计分红金额（含税）(?P=repurchase).*?最近三个会计年度现金分红情况'
    rf'.*?累计现金分红金额（含税）\(1\)(?P<prior>{_AMOUNT})'
    rf'.*?年均净利润金额\(4\)(?P<mean>-{_AMOUNT})'
    r'最近三个会计年度现金分红比例（%）\(5\)=\(3\)/\(4\)不适用'
)
_NET_PROFIT = re.compile(
    r'(?m)^\s*' + r'\s*'.join('归属于上市公司股东的净利润')
    + rf'[ \t]+(?P<current>-{_AMOUNT})[ \t]+(?P<previous>-?{_AMOUNT})'
      rf'[ \t]+(?:-?\d+\.\d+|不适用)[ \t]+(?P<earliest>-?{_AMOUNT})[ \t]*$'
)
_PUBLIC_FILING_HOSTS = {'epaper.cs.com.cn','paper.cnstock.com'}


def _annual_distribution(target, year, sources, cutoff, indexed_ids):
    proposals = '拟不派发现金红利、不送红股、不以资本公积金转增股本。'
    result = []
    for sid,pages in _exchange_pages(sources,cutoff):
        if ((indexed_ids is not None and sid not in indexed_ids)
                or match_compact(target+year+'年年度报告') not in match_compact(pages[1])):
            continue
        texts = {page:match_compact(body) for page,body in pages.items()}
        board = [page for page,body in texts.items() if proposals in body
                 and f'本利润分配方案尚待{year}年年度股东大会审议批准' in body]
        heading = f'主要会计数据{year}年{int(year)-1}年'
        results = [(page,m.groupdict()) for page,body in texts.items()
                   if heading in body and f'{int(year)-2}年营业收入' in body
                   if (m:=_NET_PROFIT.search(match_text(pages[page])))]
        dividends = [(page,m.groupdict()) for page,body in texts.items() if (m:=_DIVIDEND_ROWS.search(body))]
        if board and len(results)==len(dividends)==1:
            result.append((sid,min(board),results[0],dividends[0]))
    return result[0] if len(result)==1 else None


def _shareholder_approval(target, year, sources, cutoff, indexed_ids):
    title = match_compact(target) + year + '年年度股东大会决议公告'
    witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        url = urlsplit(str(get(source,'url') or ''))
        meta = get(source,'source_metadata') or {}
        publication = re.search(r'/(20\d{2})-(\d{2})[-/](\d{2})/',url.path)
        if ((indexed_ids is not None and sid not in indexed_ids)
                or url.scheme!='https' or url.username or not (exchange(source) or url.hostname in _PUBLIC_FILING_HOSTS)
                or title!=match_compact(get(source,'title'))
                or not publication or (cutoff and '-'.join(publication.groups())>cutoff)
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}
                or source_body(source)[1]=='discovery_summary'):
            continue
        for page in document_pages(source):
            if page.get('native_text_issue'):
                continue
            body = match_compact(page['text'])
            start = body.find(title)
            if start<0:
                continue
            filing = re.split(r'证券代码[:：]',body[start:],maxsplit=1)[0]
            meeting = re.search(r'股东大会召开的时间[:：](20\d{2})年(\d+)月(\d+)日',filing)
            item = rf'议案名称[:：]《公司{year}年度利润分配方案》审议结果[:：]通过表决情况[:：]'
            if not meeting or not re.search(item,filing):
                continue
            try:
                day = date(*map(int,meeting.groups()))
            except ValueError:
                continue
            if day.year==int(year)+1 and (not cutoff or day.isoformat()<=cutoff):
                witnesses.add((sid,page['page'],f'{day.year}年{day.month}月{day.day}日'))
    return witnesses.pop() if len(witnesses)==1 else None


_C10_DISTRIBUTION_PROPOSAL = re.compile(
    r'(?m)^(?P<year>20\d{2})年年度利润分配方案公告载明，公司拟不派发现金红利、不送红股、不以资本公积金转增股本。'
)


def project_distribution_approval(section,target,sources,cutoff='',*,indexed_ids=None):
    """Join the proposal wording to the meeting date and the adopted item on its own page."""
    proposal=_C10_DISTRIBUTION_PROPOSAL.search(section)
    if not proposal:
        return section
    year=proposal['year']
    title=re.escape(match_compact(target))+rf'{year}年(?:度|年度)股东(?:大会|会)决议公告'
    approvals={}
    item=rf'议案名称[：:]《公司{year}年度利润分配方案》审议结果[：:]通过表决情况[：:]'
    for sid,pages in _exchange_pages(sources,cutoff):
        cover=match_compact(pages[1])
        if (indexed_ids is not None and sid not in indexed_ids) or not re.search(title,cover):
            continue
        meeting=re.search(r'股东(?:大会|会)召开的时间[：:](20\d{2})年(\d{1,2})月(\d{1,2})日',cover)
        if not meeting:
            continue
        try:
            day=date(*map(int,meeting.groups()))
        except ValueError:
            continue
        if day.year!=int(year)+1 or (cutoff and day.isoformat()>cutoff):
            continue
        for page,text in pages.items():
            if re.search(item,match_compact(text)):
                approvals.setdefault(day,set()).add((sid,page))
    if len(approvals)!=1:
        return section
    day,locators=next(iter(approvals.items()))
    if len({page for _,page in locators})!=1:
        return section
    sid,page=min(locators)
    decision=(f'{day.year}年{day.month}月{day.day}日，年度股东会审议通过{year}年度利润分配方案，'
              f'方案为不派发现金红利、不送红股、不以资本公积金转增股本（股东会决议 PDF 第 {page} 页）。[{sid}]')
    head=section[:proposal.start()]+decision
    return head+section[proposal.end():]


def _historical_result(value):
    return ('亏损' if value.startswith('-') else '为')+value.lstrip('-')+'元'


def project_annual_distribution_history(section, number, target, sources, cutoff='', *, indexed_ids=None):
    match = (_GOVERNANCE if number==4 else _RECAP).search(section)
    if not match:
        return section
    year = match['year']
    annual = _annual_distribution(target,year,sources,cutoff,indexed_ids)
    approval = _shareholder_approval(target,year,sources,cutoff,indexed_ids)
    if not annual:
        return section
    sid, proposal_page, (performance_page,profit), (dividend_page,dividends) = annual
    if profit['current']!=match['loss']:
        return section
    proposal = (f'董事会提出的{year}年度方案为不派发现金红利、不送红股、不以资本公积金转增股本'
                f'（年报 PDF 第 {proposal_page} 页）。[{sid}]')
    decision = ''
    if approval:
        decision_id, page, day = approval
        decision = f'{day}召开的年度股东大会审议通过该方案（股东大会决议 PDF 第 {page} 页）。[{decision_id}]'
    if number==4:
        if not decision:
            return section
        replacement = (f'{year}年度合并归母净利润{_historical_result(profit["current"])}'
                       f'（年报 PDF 第 {performance_page} 页）。[{sid}]'+proposal+decision)
    else:
        if any(match[key]!=dividends[key] for key in dividends) or profit['earliest'].startswith('-'):
            return section
        replacement = (
            f'*   **盈利与分红状况：** {int(year)-2}年、{int(year)-1}年和{year}年归母净利润依次为'
            f'{profit["earliest"]}元、{profit["previous"]}元和{profit["current"]}元'
            f'（年报 PDF 第 {performance_page} 页）。[{sid}]'
            f'这三年年均净利润{_historical_result(dividends["mean"])}，累计现金分红{dividends["prior"]}元（含税）。'
            f'年报列三年现金分红比例为“不适用”。{year}年度现金回购计入分红{dividends["repurchase"]}元'
            f'（年报 PDF 第 {dividend_page} 页）。[{sid}]'+proposal+decision)
    return section[:match.start()]+replacement+section[match.end():]


def verified_distribution_governance(section, finding, target, sources, indexed_ids, cutoff=''):
    if finding.get('aspect') != '决策机制':
        return False
    old = finding['text'].strip()
    match = _GOVERNANCE.search(old)
    if not match:
        return False
    annual = _annual_distribution(target,match['year'],sources,cutoff,
                                  indexed_ids.intersection(finding.get('evidence_ids',())))
    if not annual:
        return False
    revised = project_annual_distribution_history(old,4,target,sources,cutoff,indexed_ids=indexed_ids)
    return revised != old and f'[{annual[0]}]' in revised and match_compact(revised) in match_compact(section)
