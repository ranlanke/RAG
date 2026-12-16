"""Use lockup notices to distinguish plan approval, share transfer and vesting."""

import re
from decimal import Decimal
from datetime import datetime

from .company_growth_review import _exchange_pages
from .company_text import match_compact


_DATE=r'20\d{2}年\d{1,2}月\d{1,2}日'
_AMOUNT=r'[\d,]+'
_TABLE=re.compile(
    r'(?m)^\*\*(?P<plan>20\d{2})年度员工持股计划首次授予部分的考核与归属\*\*\n\n'
    r'\| 考核年度(?: / 届满日)? \|[^\n]+\n\|[^\n]+\n'
    r'(?:\| 20\d{2}(?: / 20\d{2}-\d{2}-\d{2})? \|[^\n]+\n){1,3}'
)
_VESTING_WEIGHT_TABLE = re.compile(
    r'(?m)^\*\*(?P<plan>20\d{2})年度员工持股计划的分层考核权重\*\*\n\n'
    r'(?:\|[^\n]+\n)+\n(?:经营单元考核按实际完成率确定归属比例。[^\n]+\n\n)?'
)
_PLAN_PART=re.compile(
    r'(?P<plan>20\d{2})年8月30日董事会通过草案，9月15日股东大会批准并确定授予日，'
    r'向(?P<employees>[\d,]+)位激励对象授予限制性股票(?P<shares>[\d,]+)股，授予价格(?P<price>[\d.]+)元/股。'
)
_APPROVAL=re.compile(
    r'(?:根据20\d{2}年年度报告披露，)?公司于(?P<approved>'+_DATE+r')召开股东大会审议通过《公司(?P<plan>20\d{2})年员工持股计划[（(]草案[）)]》，并于同日确定授予日。'
    r'该计划最终向(?P<employees>[\d,]+)位激励对象授予限制性股票(?P<shares>[\d,]+)股，'
    r'授予价格为(?P<price>[\d.]+)元/股，股票来源为公司从二级市场回购的A股普通股。'
)
_READER_GRANT=re.compile(
    r'(?P<plan>20\d{2})年员工持股计划于\d{1,2}月\d{1,2}日确定授予，覆盖(?P<employees>[\d,]+)人、'
    r'(?P<shares>[\d,]+)股，授予价格(?P<price>[\d.]+)元/股。股票于'+_DATE+r'完成非交易过户。'
    r'首次授予部分从公告确认最后一笔标的股票过户至计划名下起计算，分12、24、36个月三批归属，'
    r'比例分别为30%、35%、35%。(?:\[E-[0-9A-F]{12}\])+'
)
_VESTING_EXECUTION=re.compile(
    r'(?m)^在员工持股计划的归属执行流程方面，[^\n]+?以(?P<plan>20\d{2})年度员工持股计划为例，'
    rf'其第(?P<ordinal>[一二三])个锁定期于(?P<deadline>{_DATE})届满。[^\n]+?'
    rf'可以归属的股份数量为(?P<shares>{_AMOUNT})股，占公司当前总股本的(?P<ratio>[\d.]+%)。'
    r'这一过程展示了[^\n]+?结果落地（股份归属）的完整闭环流程。(?:\[E-[0-9A-F]{12}\])*$'
)
_RESTRICTED_GRANT=re.compile(
    r'此外，公司(?:亦实施了|还实施了)(?P<plan>20\d{2})年限制性股票激励计划[。，]'
    rf'(?:根据年报披露，该计划)?于(?P<date>{_DATE})(?:经股东大会通过并确定授予日，)?'
    rf'向(?P<people>{_AMOUNT})位激励对象授予(?:限制性股票)?(?P<shares>{_AMOUNT})股，授予价格(?P<price>[\d.]+)元/股'
    r'(?:。其解锁条件挂钩“软件业务收入”与“云服务业务收入”之和的增长率，分别要求'
    r'20\d{2}年度和20\d{2}年度相比20\d{2}年基数增长不低于\d+%和\d+%。|'
    r'，分两期解锁，考核基于“软件业务收入”和“云服务业务收入”之和的增长率。)'
)
_VISIBLE_RESTRICTED_GRANT = re.compile(
    rf'(?m)^(?P<plan>20\d{{2}})年限制性股票激励计划的授予日为(?P<date>{_DATE})。'
    r'独立董事意见记载同意授予[^\n]+?\[E-[0-9A-F]{12}\]'
    rf'{_DATE}披露的授予结果为(?P<people>{_AMOUNT})人、(?P<shares>{_AMOUNT})股，授予价格(?P<price>[\d.]+)元/股'
    r'[^\n]+?\[E-[0-9A-F]{12}\]两期分别以[^\n]+?\[E-[0-9A-F]{12}\]'
)
_SUBSIDIARY_REWARD = '公司对下属子公司均实施了股权激励计划或中长期奖励计划。'
_RESTRICTED_TIMELINE = re.compile(
    rf'(?P<prefix>公司实施了多期股权激励计划：)(?P<date>{_DATE})授予限制性股票(?P<shares>{_AMOUNT})股；'
)
_COMPANY_VESTING_RECAP=re.compile(
    r'对于员工持股计划，若公司层面未达到营业收入增长目标（如(?P<plan>20\d{2})年度不低于'
    r'(?P<first>[\d.]+)亿元、(?P<second_year>20\d{2})年度不低于(?P<second>[\d.]+)亿元等），则归属比例为0%。'
)
_PLAN_VESTING_RULE = re.compile(
    r'(?m)^在考核机制方面，(?P<plan>20\d{2})年计划设定了严格的业绩解锁条件，分为公司层面、经营单元及个人层面考核。'
    r'其中，公司层面业绩目标以20\d{2}年营业收入为基数：'
    r'第一个解除限售期（满12个月）要求(?P=plan)年度营收不低于(?P<first>[\d.]+)亿元（增长率≥[\d.]+%）；'
    r'第二个解除限售期（满24个月）要求(?P<second_year>20\d{2})年度营收不低于(?P<second>[\d.]+)亿元（增长率≥[\d.]+%）；'
    r'第三个解除限售期（满36个月）要求(?P<third_year>20\d{2})年度营收不低于(?P<third>[\d.]+)亿元（增长率≥[\d.]+%）。'
    r'若未达成对应年度公司层面业绩目标，则归属比例为0%，激励对象不得解除限售。$'
)
_EXECUTIVE_GRANTS_TABLE = re.compile(
    r'(?m)^下表列示了(?P<year>20\d{2})年报告期内部分董事及高级管理人员被授予的股票期权及限制性股票情况，'
    r'反映了激励工具的实际持有状态及因考核不达标导致的权益变动：\n\n'
    r'(?P<table>\| 姓名 \| 职务 \| 年初持有股票期权数量[^\n]+\n\| :---[^\n]+\n(?:\|[^\n]+\n)+)'
    r'\n\*注：表中“期末持有”栏位为空或显示为减号，[^\n]+具体个人期末数值未在表格中直接列出[^\n]+\*'
)
_EXECUTIVE_OPTIONS_RECAP = re.compile(
    rf'(?m)^1\. \*\*股票期权作废\*\*：因部分激励对象发生变动或业绩考核不达标，公司于(?P<waiver_day>{_DATE})'
    rf'审议通过作废(?P<waiver_name>[^\n等]+)等(?P<waiver_people>\d+)人放弃行权的股票期权共计(?P<waiver_shares>{_AMOUNT})份；'
    rf'于(?P<done_day>{_DATE})审议通过作废(?P<done_name>[^\n等]+)等(?P<done_people>\d+)人已获授但未获准行权的股票期权共计'
    rf'(?P<done_shares>{_AMOUNT})份。报告期内，公司已实际作废上述股票期权，导致报告期末高管持有的股票期权数量减少。$'
)
_EXECUTIVE_SHARE_CANCELLATION = re.compile(
    r'(?m)^2\. \*\*限制性股票回购注销\*\*：鉴于(?P<name>[^。\n等]+)等(?P<people>\d+)名激励对象发生变动或业绩考核不达标，'
    rf'不具备解锁条件，公司于(?P<board>{_DATE})(?:及(?:20\d{{2}}年)?\d{{1,2}}月\d{{1,2}}日分别决定|审议通过)回购注销'
    rf'已获授但尚未解锁的限制性股票共计(?P<shares>{_AMOUNT})股。'
    rf'(?:报告期内，公司已实际完成上述限制性股票的回购注销。|审议记录见年报 PDF 第 \d+ 页。{_DATE}完成该批限制性股票注销'
    r'（年报 PDF 第 \d+ 页）。\[E-[0-9A-F]{12}\])$'
)
_EXECUTIVE_VESTING_RECAP = re.compile(
    rf'(?m)^3\. \*\*员工持股计划归属\*\*：公司(?P<plan>20\d{{2}})年度员工持股计划第一个锁定期于(?P<day>{_DATE})届满。'
    rf'根据公司层面、经营单元层面及个人层面的绩效考核情况，第一个考核期可归属的股份数量为(?P<shares>{_AMOUNT})股，'
    r'占公司当前总股本的(?P<ratio>[\d.]+)%。$'
)
_PRIOR_GRANT_ACTIONS = re.compile(
    r'(?m)^关于激励计划的实际执行结果，公开资料显示存在行权上市流通及因未达标或离职等原因进行的回购注销操作。'
    r'例如，(?P<date>20\d{2}年\d{1,2}月)有(?P<shares>[\d,]+)股已满足条件的股票行权上市；'
    r'而在20\d{2}年至20\d{2}年间，公司对多批次已获授但尚未解锁的限制性股票实施了回购注销，'
    r'包括(?P<cancellations>[^\n。]+)等。这些具体数量的变动证实了激励机制并非仅停留在制度文本层面，'
    r'而是伴随实际的股本变动与管理动作。$'
)


def _restricted_grant_text(match,target,originals):
    plan,date,people,shares,price=(match[key] for key in ('plan','date','people','shares','price'))
    decision=re.compile(rf'一致同意公司本次激励计划的授予日为{date}，并同意向符合授予条件的'
                        rf'({_AMOUNT})名激励对象授予({_AMOUNT})股限制性股票')
    result=re.compile(rf'于({_DATE})披露了《公司关于{plan}年限制性股票激励计划授予结果公告》，'
                      rf'以{re.escape(price)}元/股的授予价格向符合条件的{people}名激励对象授予{shares}股限制性股票')
    conditions=re.compile(
        r'第一个解除限售期以(20\d{2})年“软件业务收入”和“云服务业务收入”之和为基数，'
        rf'{plan}年度“软件业务收入”和“云服务业务收入”之和的增长率不低于(\d+%)'
        r'限制性股票第二个解除限售期以\1年“软件业务收入”和“云服务业务收入”之和为基数，'
        rf'{int(plan)+1}年度“软件业务收入”和“云服务业务收入”之和的增长率不低于(\d+%)'
    )
    proposals,results,terms=set(),set(),set()
    owner=match_compact(target)
    for sid,pages in originals:
        cover=match_compact(pages[1])
        if owner not in cover:
            continue
        fiscal=re.search(re.escape(owner)+r'(20\d{2})年年度报告(?!摘要)',cover)
        for page,text in pages.items():
            body=match_compact(text)
            if '独立董事' in cover and (proposal:=decision.search(body)):
                proposals.add((*proposal.groups(),sid,page))
            if fiscal and fiscal[1]==plan and (actual:=result.search(body)):
                if datetime.strptime(actual[1],'%Y年%m月%d日')>datetime.strptime(date,'%Y年%m月%d日'):
                    results.add((actual[1],sid,page))
            if fiscal and (terms_seen:=conditions.search(body)):
                terms.add((*terms_seen.groups(),fiscal[1],sid,page))
    if len(proposals)!=1 or len(results)!=1 or len({row[:3] for row in terms})!=1:
        return None
    proposed_people,proposed_shares,approval,approval_page=proposals.pop()
    result_date,receipt,receipt_page=results.pop()
    base,first,second,year,report,terms_page=max(terms)
    if (int(proposed_people.replace(',',''))<int(people.replace(',',''))
            or int(proposed_shares.replace(',',''))<int(shares.replace(',',''))):
        return None
    return (f'{plan}年限制性股票激励计划的授予日为{date}。独立董事意见记载同意授予{proposed_people}人、'
            f'{proposed_shares}股（独立董事意见 PDF 第 {approval_page} 页）。[{approval}]'
            f'{result_date}披露的授予结果为{people}人、{shares}股，授予价格{price}元/股'
            f'（{plan}年报 PDF 第 {receipt_page} 页）。[{receipt}]'
            f'两期分别以{base}年软件业务与云服务收入之和为基数，'
            f'要求{plan}年增长至少{first}、{int(plan)+1}年增长至少{second}（{year}年报 PDF 第 {terms_page} 页）。[{report}]')


def reference_repeated_restricted_grant(section, governance, target, sources, cutoff='', *, indexed_ids):
    """Keep the verified grant and its conditions in the governance chapter."""
    incentive = governance.partition('\n### 内部激励\n')[2].split('\n### ', 1)[0]
    matches = list(_VISIBLE_RESTRICTED_GRANT.finditer(section))
    if not incentive or len(matches) != 1:
        return section, []
    match = matches[0]
    if incentive.splitlines().count(match[0]) != 1:
        return section, []
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff) if sid in indexed_ids]
    cited = set(re.findall(r'\[(E-[0-9A-F]{12})\]', match[0]))
    if _restricted_grant_text(match,target,[(sid,pages) for sid,pages in originals if sid in cited]) != match[0]:
        return section, []
    end = match.end()
    reference = (f'{match["plan"]}年限制性股票的授予意见、实际授予结果和两期解除限售条件，见第4章“内部激励”。')
    if section.startswith(_SUBSIDIARY_REWARD, end):
        issuer = re.escape(match_compact(target))
        claim = re.escape(match_compact(_SUBSIDIARY_REWARD.removesuffix('。'))) + r'[，,。]'
        reports = set()
        for sid,pages in originals:
            for page,text in pages.items():
                native = match_compact(text)
                if re.search(claim, native) and (report := re.search(rf'{issuer}(20\d{{2}})年可持续发展', native)):
                    reports.add((report[1], sid, page))
        if not reports:
            return section, []
        year, sid, page = max(reports)
        reference += (f'公司在{year}年可持续发展报告中称，各下属子公司均已实施股权激励或中长期奖励计划'
                      f'（可持续发展报告 PDF 第 {page} 页）。[{sid}]')
        end += len(_SUBSIDIARY_REWARD)
    return section[:match.start()] + reference + section[end:], [section[match.start():end]]


def _restricted_timeline_text(claim,target,originals):
    date,shares=claim['date'],claim['shares']
    year=date[:4]
    approval=re.compile(rf'本次激励计划的授予日为{date}，并同意向符合授予条件的{_AMOUNT}名激励对象授予({_AMOUNT})股限制性股票')
    outcome=re.compile(rf'于({_DATE})披露了《公司关于{year}年限制性股票激励计划授予结果公告》，'
                       rf'以[\d.]+元/股的授予价格向符合条件的{_AMOUNT}名激励对象授予{shares}股限制性股票')
    approved,finished=set(),set()
    owner=match_compact(target)
    for sid,pages in originals:
        cover=match_compact(pages[1])
        if owner not in cover:
            continue
        for number,text in pages.items():
            body=match_compact(text)
            if '独立董事' in cover and (announced:=approval.search(body)):
                approved.add((sid,number,announced[1]))
            if owner+year+'年年度报告' in cover and (released:=outcome.search(body)):
                finished.add((sid,number,released[1]))
    if len(approved)!=1 or len(finished)!=1:
        return None
    _,_,initial=approved.pop()
    sid,page,result_date=finished.pop()
    if (int(initial.replace(',',''))<int(shares.replace(',',''))
            or datetime.strptime(result_date,'%Y年%m月%d日')<=datetime.strptime(date,'%Y年%m月%d日')):
        return None
    return (f'{claim["prefix"]}{year}年限制性股票计划的授予日为{date}，'
            f'{result_date}披露实际授予{shares}股（{year}年报 PDF 第 {page} 页）。[{sid}]'
            '授予意见与结果见第4章。')


def _notices(originals, target, plan):
    for sid, pages in originals:
        cover=match_compact(pages[1])
        if match_compact(target) not in cover or plan+'年度员工持股计划' not in cover:
            continue
        title=re.search(r'第([一二三])个锁定期届满的提示性公告',cover[:250])
        if title:
            yield sid,pages,cover,title[1]


def _company_vesting_scope(claim,target,originals):
    plan,first,next_year,second=(claim[key] for key in ('plan','first','second_year','second'))
    candidates=[]
    for sid,pages,_,ordinal in _notices(originals,target,plan):
        if ordinal!='一':
            continue
        for page,text in pages.items():
            policy=match_compact(text)
            if not all(term in policy for term in (
                    f'{plan}年度公司营业收入不低于{first}亿元',f'{next_year}年度公司营业收入不低于{second}亿元',
                    '公司层面归属比例为100%，否则为0%', '年度经营单元层面归属比例','年度个人层面归属比例')):
                continue
            outcome=match_compact(pages.get(page+1,''))
            actual=re.search(rf'{plan}年度公司营业收入([\d.]+)亿(?:元)?，未达成第一个考核期公司层面业绩考核目标'
                             rf'.{{0,86}}?本次实际可归属人数为({_AMOUNT})人，可归属股份数量为({_AMOUNT})股',outcome)
            if actual and Decimal(actual[1])<Decimal(first):
                candidates.append((sid,page,*actual.groups()))
    if len({item[1:] for item in candidates})!=1:
        return None
    sid,page,actual,people,shares=min(candidates)
    return (f'{plan}年员工持股计划在公司营收未达门槛时，公司层面归属比例为0%。'
            f'公告按参与者类别分别规定公司、经营单元和个人考核所占权重（届满公告 PDF 第 {page} 页）。[{sid}]'
            f'{plan}年营收{actual}亿元，低于{first}亿元门槛，公告结合后两类考核仍确认{people}人可归属{shares}股'
            f'（届满公告 PDF 第 {page+1} 页）。[{sid}]')


def _plan_vesting_rule(claim,target,originals):
    plan=claim['plan']
    periods=((claim['second_year'],claim['second'],'二'),(claim['third_year'],claim['third'],'三'))
    notices=list(_notices(originals,target,plan))
    first_conditions=[match_compact(raw) for _,pages,_,ordinal in notices if ordinal=='一' for raw in pages.values()]
    thresholds=((plan,claim['first']),*((year,amount) for year,amount,_ in periods))
    if not any(all(f'{year}年度公司营业收入不低于{amount}亿元' in body for year,amount in thresholds)
               and '年度经营单元层面归属比例' in body and '年度个人层面归属比例' in body
               for body in first_conditions):
        return None
    confirmations=[]
    for year,amount,ordinal in periods:
        matches={(sid,n,found[2]) for sid,pages,_,number in notices if ordinal==number for n,raw in pages.items()
                 if (found:=re.search(rf'{year}年度公司营业收入([\d.]+)亿(?:元)?，未达成第{ordinal}个考核期公司层面业绩考核目标'
                                      rf'.{{0,86}}?可归属股份数量为({_AMOUNT})股',match_compact(raw)))
                 and Decimal(found[1])<Decimal(amount)}
        if len({(n,shares) for _,n,shares in matches})!=1:
            return None
        sid,page,shares=min(matches)
        confirmations.append(f'{shares}股（PDF 第 {page} 页）[{sid}]')
    return (f'{plan}年度员工持股计划按公司、经营单元和个人三个层级考核，具体权重随参与人类别而异。'
            f'{periods[0][0]}、{periods[1][0]}年度实际营业收入均未达到公司层面目标。'
            f'两期公告分别确认{"和".join(confirmations)}可归属。三期考核及归属对照见第8章。')


def _prior_grant_actions(claim,target,sources,cutoff,indexed_ids):
    from .company_growth_review import _issuer_prospectus_pages

    events=re.findall(r'(20\d{2}年\d{1,2}月)的([\d,]+)股',claim['cancellations'])
    if not events:
        return None
    exercised=f'{claim["date"]}，已满足行权条件的激励对象行权的{claim["shares"]}股股票上市流通'
    cancelled=[f'{date}，发行人对股权激励对象已获授但尚未解锁的{quantity}股限制性股票实施回购注销'
               for date,quantity in events]
    references={(sid,page) for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids)
                for page,body in pages.items() if exercised in body and all(item in body for item in cancelled)}
    if len(references)!=1:
        return None
    sid,page=references.pop()
    details='、'.join(f'{date}注销{quantity}股' for date,quantity in events)
    return (f'{claim["date"]}，已满足行权条件的{claim["shares"]}股上市流通。'
            f'募集说明书另列限制性股票的回购注销，包括{details}（募集说明书 PDF 第 {page} 页）。[{sid}]'
            '这些记录属于对应期间的股份处理，人员去留原因需另据相关披露核对。')


def _executive_grant_scopes(section,target,originals):
    table=_EXECUTIVE_GRANTS_TABLE.search(section)
    options=_EXECUTIVE_OPTIONS_RECAP.search(section)
    if not (table and options):
        return section
    year=table['year']
    cancellation=_EXECUTIVE_SHARE_CANCELLATION.search(section)
    vesting=_EXECUTIVE_VESTING_RECAP.search(section)
    rows=[row.split('|')[1:3] for row in table['table'].splitlines()[2:] if '**合计**' not in row]
    amounts=re.search(r'\*\*合计\*\* \| / \| \*\*([\d,]+)\*\*[^\n]+?\| \*\*([\d,]+)\*\* \| \*\*/\*\* \|',table['table'])
    if not amounts:
        return section
    executive_names=[re.sub(r'\s','',row[0]+row[1]) for row in rows]
    verified={}
    for sid,pages in originals:
        if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        for number,raw in pages.items():
            body=match_compact(raw)
            if not all(term in body for term in ('董事、高级管理人员报告期内被授予的股权激励情况',
                    '合计/'+amounts[1],'合计/'+amounts[2],f'股票期权共计{options["done_shares"]}份',
                    '公司已实际作废上述股票期权',*executive_names)):
                continue
            previous=match_compact(pages.get(number-1,''))
            if all(term in previous for term in (
                    f'{options["waiver_name"]}等{options["waiver_people"]}人放弃',
                    options['waiver_day'],f'审议通过作废股票期权共计{options["waiver_shares"]}份',
                    f'{options["done_name"]}等{options["done_people"]}人',options['done_day'])):
                verified[sid,number]=pages
    if len(verified)!=1:
        return section
    (sid,page),checked_pages=next(iter(verified.items()))
    waiver_people,waiver_shares=options['waiver_people'],options['waiver_shares']
    done_people,done_shares=options['done_people'],options['done_shares']
    revised=(f'1. **股票期权作废**。{options["waiver_day"]}董事会审议通过作废{waiver_people}人放弃行权的期权{waiver_shares}份。'
             f'{options["done_day"]}董事会审议通过作废{done_people}人未获准行权的期权{done_shares}份'
             f'（年报 PDF 第 {page-1} 页）。[{sid}]年报另确认报告期内实际作废后者（PDF 第 {page} 页）。[{sid}]')
    table_text=(f'{year}年报分列董事、高级管理人员报告期内的期权及限制性股票（年报 PDF 第 {page} 页）。[{sid}]\n\n'
                + re.sub(r'(?<=\| )-(?= \|)','—',table['table']).rstrip()+
                '\n\n表中“—”表示原表相应栏位留空。具体个人的期末余额按原表列示。')
    if cancellation:
        previous=match_compact(checked_pages[page-1])
        ordered=(cancellation['board'],f'{cancellation["name"]}等{cancellation["people"]}人',
                 f'审议通过回购注销部分已授出限制性股票共计{cancellation["shares"]}股')
        if all(term in previous for term in ordered):
            executed=[(n,match[1]) for n,raw in checked_pages.items() if '限售股份变动情况' in (body:=match_compact(raw))
                      and (match:=re.search(rf'于({_DATE})合计注销了{cancellation["shares"]}股限制性股票',body))]
            if len(executed)==1:
                source_page,day=executed[0]
                details=(f'2. **限制性股票回购注销**。{cancellation["board"]}董事会审议通过对{cancellation["people"]}名'
                         f'激励对象所持限制性股票的回购注销，涉及{cancellation["shares"]}股（年报 PDF 第 {page-1} 页）。[{sid}]'
                         f'{day}完成该批注销（年报 PDF 第 {source_page} 页）。[{sid}]')
                section=section.replace(cancellation[0],details,1)
    if vesting:
        earlier=match_compact(checked_pages[page-1])
        matches={(ref,n) for ref,pages,_,ordinal in _notices(originals,target,vesting['plan']) if ordinal=='一'
                 for n,raw in pages.items() if (body:=match_compact(raw)) and all(term in body for term in (
                     vesting['day']+'届满',
                     f'第一个考核期可以归属的股份数量为{vesting["shares"]}股',f'总股本的{vesting["ratio"]}%'))}
        if len(matches)==1 and all(term in earlier for term in (vesting['day'],
                f'第一个考核期可以归属的股份数量为{vesting["shares"]}股',f'总股本的{vesting["ratio"]}%')):
            ref,vesting_page=matches.pop()
            section=section.replace(vesting[0],f'3. **员工持股计划归属**：第一个考核期确认的可归属数量为'
                f'{vesting["shares"]}股（届满公告 PDF 第 {vesting_page} 页）。[{ref}]后续处置见本章相关说明。',1)
    standalone=f'\n\n员工持股计划归属来源（年报 PDF 第 {page-1} 页）。[{sid}]'
    if '第一个考核期确认的可归属数量为' in section:
        section=section.replace(standalone,'',1)
    return section.replace(table[0],table_text,1).replace(options[0],revised,1)


def _grant_text(match, target, originals, chapter):
    plan, employees, shares, price=(match[k] for k in ('plan','employees','shares','price'))
    annual=set()
    transfers={}
    for sid,pages,cover,_ in _notices(originals,target,plan):
        transfer=re.search(r'回购专用证券账户中所持有的'+re.escape(shares)+r'股公司股票已于('+_DATE+r')'
                           +r'非交易过户至公司'+plan+r'年员工持股计划账户，过户价格为'+re.escape(price)+r'元/股',cover)
        approval=re.search(r'于('+_DATE+r')召开了'+plan+r'年第[一二三四五]次临时股东大会，审议通过了',cover)
        if transfer and approval:
            transfers.setdefault((approval[1],transfer[1]),[]).append((sid,pages,cover))
    for sid,pages in originals:
        if not re.search(re.escape(match_compact(target))+r'20\d{2}年年度报告',match_compact(pages[1])):
            continue
        for page,text in pages.items():
            body=match_compact(text)
            grant=re.search(r'本公司'+plan+r'年授予计划的授予日为('+_DATE+r')',body)
            terms=f'最终向{employees}位激励对象授予限制性股票{shares}股，限制性股票的授予价格为{price}元/股'
            if grant and terms in body:
                annual.add((grant[1],sid,page))
    if len(transfers)!=1:
        return None
    (approved,transfer),notices=next(iter(transfers.items()))
    notice,pages,cover=min(notices,key=lambda result: result[0])
    supporting=sorted(value for value in annual if value[0]==approved)
    if not supporting or (match.groupdict().get('approved') not in (None,approved)):
        return None
    _,annual_id,annual_page=supporting[0]
    text=(f'{approved}，股东会通过{plan}年员工持股计划。公司披露授予日为同日，首次授予涉及{employees}人'
          f'（年报 PDF 第 {annual_page} 页）。[{annual_id}]'
          f'{transfer}，{shares}股从公司回购专用账户非交易过户至员工持股计划账户，过户价格为{price}元/股'
          f'（届满公告 PDF 第 1 页）。[{notice}]')
    if chapter==3:
        board=re.search(r'公司于('+_DATE+r')召开了第[^，。]{2,35}董事会第[^，。]{2,25}会议',cover)
        if not board:
            return None
        text=f'{board[1]}，董事会审议持股计划草案（届满公告 PDF 第 1 页）。[{notice}]'+text
    if chapter==8:
        schedule=[n for n,page in pages.items() if
                  '12个月、24个月、36个月' in match_compact(page)
                  and '30%、35%、35%' in match_compact(page)]
        if len(schedule)!=1:
            return None
        text+=f'首次授予部分分12、24、36个月三批考核，计划比例分别为30%、35%、35%（届满公告 PDF 第 {schedule[0]} 页）。[{notice}]'
    return text


def _vesting_table(match, target, originals):
    plan=match['plan']
    old_rows=match[0].splitlines()[4:]
    rows=[]
    for year,pct in enumerate(('一','二','三'),int(plan)):
        options=[]
        for sid,pages,_,ordinal in _notices(originals,target,plan):
            if pct!=ordinal or f'[{sid}]' not in match[0]:
                continue
            compact={n:match_compact(s) for n,s in pages.items()}
            for number,body in compact.items():
                threshold=re.search(rf'{year}年度公司营业收入不低于([\d.]+)亿元',body)
                if threshold:
                    gate,page=threshold[1],number
                    break
            else:
                continue
            for number,body in compact.items():
                result=re.search(rf'{year}年度公司营业收入([\d.]+)亿(?:元)?，未达成第{ordinal}个考核期公司层面业绩考核目标'
                                 rf'.{{0,86}}?本次实际可归属人数为({_AMOUNT})人，可归属股份数量为({_AMOUNT})股',body)
                day=re.search(rf'第{ordinal}个锁定期(?:已)?于({_DATE})届满',body)
                if result and day and Decimal(result[1])<Decimal(gate):
                    options.append((sid,page,number,day[1],gate,*result.groups()))
        if len(options)!=1:
            return None
        sid,gate_page,outcome,day,gate,actual,people,shares=options[0]
        deadline=datetime.strptime(day,'%Y年%m月%d日').date().isoformat()
        current_row = (f'| {year} / {deadline} | {gate} / {actual} | {people} | {shares} | '
                       f'门槛 PDF 第 {gate_page} 页 [{sid}]、结果 PDF 第 {outcome} 页 [{sid}] |')
        old_prefix = f'| {year} | {gate}亿元 | {actual}亿元 | 未达标 | {people}人 | {shares}股 |'
        if not any(row == current_row or row.startswith(old_prefix) for row in old_rows):
            return None
        rows.append(current_row)
    return (f'**{plan}年度员工持股计划首次授予部分的考核与归属**\n\n'
            '| 考核年度 / 届满日 | 营收门槛 / 实际（亿元） | 可归属人数 | 可归属股数 | 公告原页 |\n'
            '| --- | --- | --- | --- | --- |\n'+'\n'.join(rows)+'\n')


def _vesting_weights(plan, target, originals, table):
    """Read the participant categories and their exact weights from a cited notice."""
    tiers = ('公司', '经营单元', '个人')
    modes = re.compile(r'四类业绩考核模式。[^。]+。考核模式如下[：:](.+?)上述年度拟归属股票权益数量=')
    row_pattern = re.compile(
        r'[（(]([1-4])[）)]([\u3400-\u9fff、，：,.：（）()12]{5,140}?)'
        r'年度归属股票权益数量=年度拟归属股票权益数量×(.+?)(?=[（(][1-4][）)]|$)'
    )
    term = r'(\d{1,3})%×年度(公司|经营单元|个人)层面归属比例'
    witnesses = []
    notice_pages = {}
    for sid, pages, _, ordinal in _notices(originals, target, plan):
        if f'[{sid}]' not in table:
            continue
        notice_pages[sid] = pages
        for page, text in pages.items():
            match = modes.search(match_compact(text))
            if not match:
                continue
            parts = row_pattern.findall(match[1])
            if [number for number, _, _ in parts] != list('1234'):
                return ''
            rows = []
            for _, role, formula in parts:
                components = formula.strip('（）()').split('+')
                parsed = [re.fullmatch(term, value) for value in components]
                if any(value is None for value in parsed):
                    return ''
                amounts = {value[2]: int(value[1]) for value in parsed}
                if len(amounts) != len(parsed) or sum(amounts.values()) != 100:
                    return ''
                rows.append((role, *(amounts.get(tier, 0) for tier in tiers)))
            witnesses.append((ordinal, sid, page, tuple(rows)))
    if len({rows for _, _, _, rows in witnesses}) != 1:
        return ''
    _, sid, page, rows = max(witnesses, key=lambda witness: ('一二三'.index(witness[0]), witness[1], -witness[2]))
    rendered = '\n'.join(f'| {role} | {company}% | {unit}% | {person}% | PDF 第 {page} 页 [{sid}] |'
                         for role, company, unit, person in rows)
    result = (f'**{plan}年度员工持股计划的分层考核权重**\n\n'
              '| 参与对象 | 公司 | 经营单元 | 个人 | 届满公告原页 |\n'
              '| --- | ---: | ---: | ---: | --- |\n'+rendered+'\n\n')
    return result + _vesting_assessment_levels(sid, notice_pages[sid])


def _vesting_assessment_levels(sid, pages):
    by_page = {page: match_compact(text) for page,text in pages.items()}
    unit = re.compile(r'考核结果实际业绩完成情况经营单元层面归属比例'
                      r'达标p≥(?P<upper>\d+%)100%(?P<lower>\d+%)≤p[＜<](?P=upper)p不达标p[＜<](?P=lower)无法归属')
    units = [(page, parsed['lower'], parsed['upper']) for page, text in by_page.items()
             if (parsed := unit.search(text))]
    individuals = [page for page, text in by_page.items()
                   if '考核结果合格不合格个人层面归属比例100%0%' in text]
    if len(units) != 1 or len(individuals) != 1:
        return ''
    page, lower, upper = units[0]
    if not 0 < int(lower[:-1]) < int(upper[:-1]):
        return ''
    return (f'经营单元考核按实际完成率确定归属比例。完成率达到 {upper} 时归属比例为 100%，'
            f'达到 {lower} 而低于 {upper} 时按实际完成率归属，低于 {lower} 时该层面无法归属'
            f'（届满公告 PDF 第 {page} 页）。[{sid}]个人考核合格和不合格分别对应 100% 和 0%'
            f'（届满公告 PDF 第 {individuals[0]} 页）。[{sid}]\n\n')


def _vesting_execution(section,claim,target,originals):
    plan,ordinal,deadline,shares,ratio=(claim[k] for k in ('plan','ordinal','deadline','shares','ratio'))
    witnesses=set()
    for sid,pages,_,notice_order in _notices(originals,target,plan):
        if ordinal!=notice_order:
            continue
        scope=f'第{ordinal}个考核期可以归属的股份数量为{shares}股，占公司当前总股本的{ratio}'
        for n,raw in pages.items():
            text=match_compact(raw)
            if (scope in text and f'第{ordinal}个锁定期已于{deadline}届满' in text
                    and '可归属部分由管理委员会择机出售' in text
                    and '将对应的标的股票过户至' in text):
                people=re.search(rf'本次实际可归属人数为({_AMOUNT})人，可归属股份数量为{shares}股',text)
                if people:
                    witnesses.add((sid,n,people[1]))
    if len(witnesses)!=1:
        return section
    sid,page,people=witnesses.pop()
    ref=f'（届满公告 PDF 第 {page} 页）。[{sid}]'
    report=(f'{plan}年度员工持股计划第{ordinal}个锁定期于{deadline}届满。'
            f'公告确认{people}人可归属{shares}股，占当时公司总股本的{ratio}{ref}'
            '公告将择机出售后分配或向持有人过户列为后续安排，实际处置进度需核对后续执行记录。')
    accounted=set()
    year=deadline[:4]
    notes=re.compile(
        rf'出售{plan}年员工持股计划第{ordinal}批未解锁部分股票({_AMOUNT})股，确认股本溢价{_AMOUNT}元[；;]'
        rf'本公司{plan}年员工持股计划第{ordinal}批有部分股票解锁，将以前年度确认的股权激励成本转入股本溢价，金额为({_AMOUNT})元'
    )
    for annual_id,pages in originals:
        if match_compact(target+year+'年年度报告') not in match_compact(pages[1]):
            continue
        for n,raw in pages.items():
            facts=notes.search(match_compact(raw))
            if facts:
                accounted.add((annual_id,n,*facts.groups()))
    if len(accounted)==1:
        annual_id,n,sold,recognized=accounted.pop()
        report+=(f'{year}年报另披露公司出售该批未解锁股份{sold}股，并因部分股票解锁将'
                 f'{recognized}元股权激励成本转入股本溢价（年报 PDF 第 {n} 页）。[{annual_id}]'
                 f'{shares}股可归属股份的最终出售、分配或逐户过户状态仍待核对。')
    section=section[:claim.start()]+report+section[claim.end():]
    section=re.sub(
        rf'(?m)^(?P<label>\d+\. \*\*员工持股计划归属\*\*：)公司{plan}年度员工持股计划第{ordinal}个锁定期于'
        rf'{deadline}届满。[^\n]*?第{ordinal}个考核期可归属的股份数量为{shares}股，占公司当前总股本的{ratio}。$',
        lambda m: f'{m["label"]}第{ordinal}个考核期确认的可归属数量为{shares}股{ref}后续处置见本章相关说明。',
        section,
    )
    section=section.replace(f'员工持股计划归属{shares}股等。',f'员工持股计划确认可归属{shares}股等。')
    return section.replace(f'{plan}年员工持股计划第{ordinal}个考核期归属股份{shares}股。',
                           f'{plan}年员工持股计划第{ordinal}个考核期公告确认可归属{shares}股{ref}')


def project_employee_plan(section, chapter, target, sources, cutoff='', *, indexed_ids=None):
    """Reconcile equivalent source-backed disclosures within each reading view."""
    if chapter==8:
        section=project_historical_equity_staff_boundary(section,target,sources,cutoff,indexed_ids=indexed_ids)
    pattern={3:_PLAN_PART,4:_APPROVAL,8:_READER_GRANT}.get(chapter)
    if pattern is None:
        return section
    grant=pattern.search(section)
    table=_TABLE.search(section) if chapter==8 else None
    restricted=_RESTRICTED_GRANT.search(section) if chapter in (4,8) else None
    timeline=_RESTRICTED_TIMELINE.search(section) if chapter==3 else None
    company_scope=_COMPANY_VESTING_RECAP.search(section) if chapter==4 else None
    plan_rule=_PLAN_VESTING_RULE.search(section) if chapter==4 else None
    prior_actions=_PRIOR_GRANT_ACTIONS.search(section) if chapter==4 else None
    executives=chapter==4 and _EXECUTIVE_GRANTS_TABLE.search(section)
    if not (grant or table or restricted or timeline or company_scope or plan_rule or prior_actions or executives
            or (chapter==4 and _VESTING_EXECUTION.search(section))):
        return section
    originals=[(sid,pages) for sid,pages in _exchange_pages(sources,cutoff)
               if indexed_ids is None or sid in indexed_ids]
    if restricted and (updated:=_restricted_grant_text(restricted,target,originals)):
        section=section.replace(restricted[0],updated,1)
        grant=pattern.search(section)
    if timeline and (updated:=_restricted_timeline_text(timeline,target,originals)):
        section=section.replace(timeline[0],updated,1)
        grant=pattern.search(section)
    if grant:
        if updated:=_grant_text(grant,target,originals,chapter):
            if chapter==8:
                updated+='各期公告确认的可归属数量见前表。'
            section=section[:grant.start()]+updated+section[grant.end():]
    if table and (updated:=_vesting_table(table,target,originals)):
        section=section.replace(table[0],updated,1)
        start=section.index(updated)+len(updated)
        scope=re.match(r'\n(?:门槛取自20\d{2}年年报 PDF 第 \d+ 页。\[E-[0-9A-F]{12}\])?'
                       r'(?P<rule>[^\n]+?)表中为公告确认的可归属人数和股份数。',section[start:])
        if scope:
            note='表中人数和股数为公告确认的可归属数量，实际分配进度仍待核对。'
            outcome='三期的公司营收均未达到各自的考核门槛。'
            section=section[:start]+'\n'+outcome+scope['rule']+note+section[start+scope.end():]
        if weights := _vesting_weights(table['plan'], target, originals, updated):
            existing = _VESTING_WEIGHT_TABLE.search(section)
            if existing and existing['plan'] == table['plan']:
                section = section[:existing.start()] + weights + section[existing.end():]
            elif not existing:
                section = section.replace(updated, weights+updated, 1)
    if chapter==4 and (execution:=_VESTING_EXECUTION.search(section)):
        section=_vesting_execution(section,execution,target,originals)
    if company_scope and (updated:=_company_vesting_scope(company_scope,target,originals)):
        section=section.replace(company_scope[0],updated,1)
    if plan_rule and (updated:=_plan_vesting_rule(plan_rule,target,originals)):
        section=section.replace(plan_rule[0],updated,1)
    if prior_actions and (updated:=_prior_grant_actions(prior_actions,target,sources,cutoff,indexed_ids)):
        section=section.replace(prior_actions[0],updated,1)
    if executives:
        section=_executive_grant_scopes(section,target,originals)
    return section


def employee_vesting_weights_verified(section, target, sources, cutoff='', *, indexed_ids):
    table = _TABLE.search(section)
    actual = _VESTING_WEIGHT_TABLE.search(section)
    if not table:
        return actual is None
    originals = [(sid, pages) for sid, pages in _exchange_pages(sources, cutoff) if sid in indexed_ids]
    outcomes = _vesting_table(table, target, originals)
    expected = _vesting_weights(table['plan'], target, originals, outcomes) if outcomes else ''
    return (actual[0] if actual else '') == expected


_DUPLICATE_STAFF_PLANS = re.compile(
    r'(?m)^(?P<issuer>[^\n。]+?股份有限公司)通过实施限制性股票激励计划及员工持股计划，[^\n]+?'
    r'根据(?P<fiscal>20\d{2})年年度报告披露，[^\n]+?\n\n'
    r'\*\*1\. (?P<restricted>20\d{2})年限制性股票激励计划[^\n]+\n'
    rf'\*[ \t]+\*\*授予情况\*\*：于(?P<date>{_DATE})授予，向(?P<people>{_AMOUNT})位激励对象授予'
    rf'限制性股票(?P<restricted_shares>{_AMOUNT})股，授予价格(?P<restricted_price>[\d.]+)元/股。\n'
    r'\*[ \t]+\*\*解锁机制\*\*：[^\n]+每期比例均为(?P<weight>\d+%)。\n'
    r'\*[ \t]+\*\*考核约束\*\*：[^\n]+第一期要求较(?P<base>20\d{2})年增长不低于(?P<first>\d+%)，'
    r'第二期不低于(?P<second>\d+%)[^\n]+\n\n'
    r'\*\*2\. (?P<plan>20\d{2})年员工持股计划[^\n]+\n'
    rf'\*[ \t]+\*\*授予情况\*\*：于(?P<approved>{_DATE})授予，最终向(?P<employees>{_AMOUNT})位激励对象授予'
    rf'限制性股票(?P<shares>{_AMOUNT})股，授予价格(?P<price>[\d.]+)元/股。\n'
    r'\*[ \t]+\*\*解锁机制\*\*：[^\n]+\n\*[ \t]+\*\*多维考核体系\*\*：[^\n]+\n'
    r'(?:[ \t]+\*[ \t]+\*\*(?:公司|经营单元|个人)层面\*\*：[^\n]+\n){3}'
    r'\n\*\*3\. 激励覆盖范围与费用确认\*\*'
)
_VISIBLE_VESTING_TABLE = re.compile(
    r'(?m)^\*\*(?P<plan>20\d{2})年度员工持股计划首次授予部分的考核与归属\*\*\n\n'
    r'\| 考核年度 / 届满日 \|[^\n]+\n\|[^\n]+\n(?:\| 20\d{2} / 20\d{2}-\d{2}-\d{2} \|[^\n]+\n){3}'
)
_STAFF_GRANT_RECAP = re.compile(
    r'(?m)^在长期激励执行方面，公司于(?P<plan>20\d{2})年开始实施《(?P<issuer>[^\n》]+?股份有限公司)员工持股计划》。'
    rf'该计划于(?P<approved>{_DATE})授予，向(?P<employees>{_AMOUNT})位激励对象授予限制性股票'
    rf'(?P<shares>{_AMOUNT})股，授予价格为(?P<price>[\d.]+)元/股，[^\n]+?'
    rf'截至(?P<fiscal>20\d{{2}})年末，参与该持股计划的员工人数超过(?P<count>{_AMOUNT})人。'
    rf'[^\n]+?并于(?P<deadline>{_DATE})届满第二个锁定期，[^\n]+?该考核期可归属股份数量为'
    rf'(?P<eligible>{_AMOUNT})股，占公司当前总股本的[\d.]+%。$'
)


def consolidate_staff_grant_recap(section, target, sources, cutoff='', *, indexed_ids):
    """Preserve the filing's distinction between presentation of results and execution."""
    from .company_diligence import exchange
    from .company_evidence import document_pages, source_body
    from .company_management import _issuer_hosts, iso, issuer
    from .company_source_review import evidence_id

    claim = _STAFF_GRANT_RECAP.search(section)
    if not claim or match_compact(claim['issuer']) != match_compact(target):
        return section, []
    earlier = section[:claim.start()]
    used_ids = set(re.findall(r'\[(E-[0-9A-F]{12})\]', earlier)) & indexed_ids
    originals = [(sid, pages) for sid, pages in _exchange_pages(sources, cutoff) if sid in used_ids]
    table = _VISIBLE_VESTING_TABLE.search(earlier)
    grant = _grant_text(claim, target, originals, 8)
    deadline = iso(claim['deadline'])
    if not deadline:
        return section, []
    line = rf'^\| {int(claim["plan"])+1} / {deadline} \|[^\n]+? \| {re.escape(claim["eligible"])} \|'
    if (not grant or not table or table['plan'] != claim['plan'] or not re.search(line, table[0], re.M)
            or _vesting_table(table, target, originals) != table[0]):
        return section, []
    year, count = claim['fiscal'], claim['count']
    participation = re.compile(rf'截至{year}年末[，,]参与持股计划的员工人数超(?:过)?{re.escape(count)}人。')
    hosts = _issuer_hosts(sources, target)
    publisher = match_compact(target)
    witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        if sid not in used_ids or not issuer(source, target, hosts) or source_body(source)[1] == 'discovery_summary':
            continue
        for page in document_pages(source):
            raw = match_compact(page['text'])
            if f'{publisher}{year}年可持续发展' in raw and participation.search(raw):
                witnesses.add((exchange(source), sid))
    if not witnesses:
        return section, []
    _, sid = min(witnesses)
    updated = (grant + '各期公告确认的可归属数量见前表。'
               f'公司{year}年可持续发展报告称，截至年末，参与计划员工超过{count}人。[{sid}]')
    return section[:claim.start()] + updated + section[claim.end():], [claim[0]]


def consolidate_staff_plan_recap(section, target, sources, cutoff='', *, indexed_ids):
    """Keep the plan terms that add to the already verified grants and outcomes."""
    claim = _DUPLICATE_STAFF_PLANS.search(section)
    if not claim or match_compact(claim['issuer']) != match_compact(target):
        return section, []
    earlier = section[:claim.start()]
    used_ids = set(re.findall(r'\[(E-[0-9A-F]{12})\]', earlier)) & indexed_ids
    originals = [(sid, pages) for sid, pages in _exchange_pages(sources, cutoff) if sid in used_ids]
    restricted = _restricted_grant_text({
        'plan': claim['restricted'], 'date': claim['date'], 'people': claim['people'],
        'shares': claim['restricted_shares'], 'price': claim['restricted_price'],
    }, target, originals)
    grant = _grant_text(claim, target, originals, 8)
    table = _VISIBLE_VESTING_TABLE.search(earlier)
    if (not restricted or restricted not in earlier or not grant or grant not in earlier or not table
            or table['plan'] != claim['plan'] or _vesting_table(table, target, originals) != table[0]):
        return section, []
    year, fiscal, base, first, second, weight = (claim[key] for key in
        ('restricted', 'fiscal', 'base', 'first', 'second', 'weight'))
    later = int(year) + 1
    annual = match_compact(f'{target}{fiscal}年年度报告')
    rules = re.compile(
        rf'第一个解除限售期自授予登记完成之日起12个月后[^。]{{0,130}}?{re.escape(weight)}'
        rf'限制性股票第二个解除限售期自授予登记完成之日起24个月后[^。]{{0,130}}?{re.escape(weight)}'
        r'公司未满足业绩考核目标的[^。]+?由公司回购注销[，,]回购价格为授予价格。'
        rf'[^。]+?以{base}年“软件业务收入”和“云服务业务收入”之和为基数[，,]{year}年度[^。]+?不低于{first}'
        rf'限制性股票第二个解除限售期以{base}年“软件业务收入”和“云服务业务收入”之和为基数[，,]'
        rf'{later}年度[^。]+?不低于{second}'
    )
    witnesses = {(sid, page) for sid, pages in originals if annual in match_compact(pages[1])
                 for page, raw in pages.items() if rules.search(match_compact(raw))}
    if len(witnesses) != 1:
        return section, []
    sid, page = witnesses.pop()
    text = (f'{year}年限制性股票计划的两个解除限售期各对应{weight}，按授予登记完成日起算。'
            f'两期分别要求{year}年、{later}年软件及云服务收入合计较{base}年增长至少{first}、{second}。'
            f'公司未达目标时，对应股份按授予价格回购注销（年报 PDF 第 {page} 页）。[{sid}]'
            f'{claim["plan"]}年员工持股计划的考核与实施结果见本章前表。\n\n**激励覆盖范围与费用确认**')
    return section[:claim.start()] + text + section[claim.end():], [claim[0]]




_HISTORICAL_EQUITY_STAFF = re.compile(
    r'(?ms)^根据(?P<issuer>[^。\n]+?股份有限公司)(?P<year>20\d{2})年年度报告披露，'
    r'公司在报告期内未直接公布分岗位[^\n]+?'
    r'可间接反映部分核心骨干人员的流动情况。\n\n'
    r'具体而言[^\n]+?公司原股权激励对象(?P<holder>[^等。\n]+)等(?P<people>\d+)人发生了'
    r'激励对象变动或业绩考核不达标的情形。公司于(?P<decision>20\d{2}年\d{1,2}月\d{1,2}日)'
    r'审议通过回购注销上述人员已获授但尚未解锁的限制性股票共计(?P<shares>[\d,]+)股'
    r'(?P<stale>；并于(?P<completed>20\d{2}年\d{1,2}月\d{1,2}日)再次确认[^\n]+。)\n\n'
    r'此外[^\n]+?原股权激励对象(?P<failed>[^等。\n]+)等(?P<failed_count>\d+)人因业绩考核不达标，'
    r'公司董事会于(?P<failed_date>20\d{2}年\d{1,2}月\d{1,2}日)决定作废'
    r'其已获授但未获准行权的股票期权共计(?P<options>[\d,]+)份。'
    r'另有(?P<waived>[^等。\n]+)等(?P<waived_count>\d+)人放弃第三期股票期权行权，导致(?P<waived_options>[\d,]+)份期权作废。'
    r'[^\n]+仅能确认存在数百名激励对象层面的人员变动事实。$'
)


def project_historical_equity_staff_boundary(section, target, sources, cutoff='', *, indexed_ids=None):
    """Distinguish counts of people in an equity decision from a headcount of departures."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim = _HISTORICAL_EQUITY_STAFF.search(section)
    if not claim or match_compact(claim['issuer']) != match_compact(target):
        return section
    options = (
        f'{claim["failed"]}等{claim["failed_count"]}人',
        claim['failed_date'],
        f'审议通过作废股票期权共计{claim["options"]}份',
    )
    waiver = (
        f'{claim["waived"]}等{claim["waived_count"]}人放弃第三期股票期权行权共计{claim["waived_options"]}份',
        f'审议通过作废股票期权共计{claim["waived_options"]}份',
    )
    approval = (
        f'{claim["holder"]}等{claim["people"]}人发生了',
        '激励对象发生变动或业绩考核不达标的情形',
        claim['decision'],
        f'回购注销部分已授出限制性股票共计{claim["shares"]}股',
    )
    witnesses = set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(f'{target}{claim["year"]}年年度报告') not in match_compact(pages[1]):
            continue
        native = {n:match_compact(raw) for n,raw in pages.items()}
        decisions = [n for n,body in native.items() if
                     all(match_compact(term) in body for term in (*approval,*options,*waiver))]
        completions = [n for n,body in native.items() if
                       f'公司于{claim["completed"]}合计注销了{claim["shares"]}股限制性股票。' in body]
        if len(decisions) == 1 and completions:
            witnesses.add((sid,min(completions)))
    if len(witnesses) != 1:
        return section
    sid, page = witnesses.pop()
    revised = claim[0].replace(
        '可间接反映部分核心骨干人员的流动情况。','只能确认相关激励权益的处理情况。',1
    ).replace(
        claim['stale'],
        f'。{claim["completed"]}完成该批限制性股票注销（年报 PDF 第 {page} 页）。[{sid}]'
        f'{claim["people"]}人是涉及激励对象变动或考核不达标两类情形的合计，'
        '原文未分列两类人数，也未披露其中实际离职或调岗人数。',1
    ).replace('仅能确认存在数百名激励对象层面的人员变动事实。','仅能确认上述激励权益处理事项。',1)
    return section[:claim.start()]+revised+section[claim.end():]
