"""Resolve share pledge comparisons to the issuer's original dated disclosures."""

import re
from urllib.parse import urlsplit

from .company_diligence import exchange
from .company_evidence import document_pages, get, source_body
from .company_management import iso
from .company_source_review import evidence_id
from .company_text import match_compact


_SHARES = r'\d{1,3}(?:,\d{3})+'
_PERCENT = r'\d+(?:\.\d+)?%'
_DAY = r'20\d{2}年\d{1,2}月\d{1,2}日'
_GROUP = re.compile(
    rf'截至(?P<day>{_DAY})[，,](?P<parties>[^。]{{5,220}}及其一致行动人[^。]{{2,180}})'
    rf'持有公司股份(?P<holding>{_SHARES})股[，,]占公司总股本的?(?P<holding_pct>{_PERCENT})。'
    rf'[^。]{{1,120}}累计质押数量为(?P<pledged>{_SHARES})股[，,]'
    rf'占(?:其)?持股数量的?(?P<pct>{_PERCENT})[，,]占公司总股本的?(?P<total_pct>{_PERCENT})。'
)
_HOLDING = re.compile(
    rf'控股股东[^。]{{3,120}}持有公司股份(?P<held>{_SHARES})股[，,]占公司总股本(?P<pct>{_PERCENT})'
)
_COMPARISON = re.compile(
    rf'(?m)^\*\s+\*\*质押比例[：:]\*\*[^\n]*?(?P<first>{_DAY})[^。；\n]*?'
    rf'(?P<first_pledged>{_SHARES})股[，,][^。；\n]*?(?P<first_pct>{_PERCENT})[；;]'
    rf'而(?P<second>{_DAY})[^。\n]*?(?P<second_pledged>{_SHARES})股[，,][^。\n]*?'
    rf'(?P<second_pct>{_PERCENT})。(?:[^\n]*?后续质押、到期及实际履约情况仍需跟踪。'
    r'(?:\[E-[0-9A-F]{12}\])+|尽管存在质押，但披露方均强调“本次质押风险在可控范围之内，'
    r'不存在可能导致公司实际控制权发生变更的情形”。)$'
)
_REGISTRY = re.compile(
    r'(?ms)^1\. \*\*数据口径差异提示\*\*：(?P<body>[^\n]+)\n'
    r'2\. \*\*资料来源性质\*\*：上述信息来源于公开披露文件及第三方转载的上市公司公告，'
    r'属于“attributed_publication”类型，非直接调取的工商行政管理部门官方登记档案。\n\n'
    r'(?P<cites>(?:\[E-[0-9A-F]{12}\])+)$'
)
_PLEDGE_RISK_NOTE = re.compile(
    r'(?m)^\*\s+\*\*平仓风险：\*\*\s*公告称“(?P<quote>控股股东[^。\n]{4,90}?目前不存在平仓风险，'
    r'也不会导致公司实际控股权发生变更)”。$'
)
_PLEDGE_CREDIT_NOTE = re.compile(
    r'(?m)^\*\s+\*\*资信状况：\*\*\s*(?P<holder>[^，。\n]{3,32})被描述为“资信状况良好，具备资金偿还能力”，'
    r'其未来还款来源主要包括营业收入、营业利润及投资收益等。$'
)
_PLEDGE_GOVERNANCE_OPENING = re.compile(
    r'(?m)^基于现有披露证据，(?P<issuer>[^。\n]+?)的治理底盘呈现控制权高度集中且相对稳定的特征，'
    r'关联关系清晰，日常交易遵循公允定价原则。\n\n'
    r'(?P<heading>\*\*1\. 控制权稳定性与质押风险\*\*)\n'
    rf'(?P<identity>公司控股股东为(?P<holder>[^（\n]+)（以下简称“(?P<alias>[^”]+)”）。截至(?P<day>{_DAY})，'
    rf'[^。\n]+及其一致行动人（(?P<parties>[^）\n]+)）合计持有公司股份(?P<shares>{_SHARES})股，占公司总股本的(?P<pct>{_PERCENT}))，'
    r'持股比例较高，显示核心决策权较为集中。在股份质押方面，虽然存在一定比例的质押行为，但官方披露明确指出相关风险可控：$'
)


def _originals(sources, target, cutoff, index):
    for source in sources:
        try:
            url = urlsplit(str(get(source, 'url') or ''))
        except ValueError:
            continue
        published = re.search(r'/(20\d{2}-\d{2}-\d{2})/', url.path)
        sid = evidence_id(source)
        metadata = get(source, 'source_metadata') or {}
        if (url.scheme != 'https' or url.username or not exchange(source) or not published or not url.path.lower().endswith('.pdf')
                or (cutoff and published[1] > cutoff) or (index is not None and sid not in index)
                or metadata.get('entity_validation') in {'rejected', 'ambiguous', 'related_entity_context'}
                or source_body(source)[1] == 'discovery_summary'):
            continue
        for page in document_pages(source):
            if page['page'] != 1 or page.get('native_text_issue'):
                continue
            body = match_compact(page['text'])
            group, holding = _GROUP.search(body), _HOLDING.search(body)
            notice = re.search(r'编号[:：]临?(20\d{2}-\d+)'+re.escape(match_compact(target))+r'关于控股股东[^。]{2,38}质押的公告', body)
            if group and holding and notice and iso(group['day']) <= published[1]:
                yield sid, published[1], notice[1], group, holding, page['text']


def project_pledge_disclosures(section, target, sources, cutoff='', *, index=None):
    """Amend a comparison only when both disclosed snapshots match the text."""
    comparison = _COMPARISON.search(section)
    registry = _REGISTRY.search(section)
    risk = _PLEDGE_RISK_NOTE.search(section)
    credit = _PLEDGE_CREDIT_NOTE.search(section)
    opening = _PLEDGE_GOVERNANCE_OPENING.search(section)
    if not target or not (comparison or registry or risk or credit or opening):
        return section, []
    originals = list(_originals(sources, target, cutoff, index))
    archived = []
    if opening and opening['issuer']==target and '### 股权控制路径' in section:
        witnesses={(sid,short[1]) for sid,_,_,row,_,raw in originals
                   if (row['day'],row['holding'],row['holding_pct'])==(opening['day'],opening['shares'],opening['pct'])
                   and f'{opening["holder"]}（以下简称“{opening["alias"]}”）' in match_compact(raw)
                   and all(value in row['parties'] for value in (opening['alias'],*opening['parties'].split('、')))
                   and (short:=re.search(r'(?:证券简称|股票简称)[：:]([\u4e00-\u9fff]{2,10})(?:公告编号|证券代码|股票代码|编号)',match_compact(raw)))}
        if len(witnesses)==1:
            sid,short=witnesses.pop()
            source=next(item for item in sources if evidence_id(item)==sid)
            address=str(get(source,'url') or '')
            page_texts={row['page']:match_compact(row['text']) for row in document_pages(source)}
            attached=set(re.findall(r'\[(E-[0-9A-F]{12})\]',section))
            aliases={evidence_id(item) for item in sources if evidence_id(item) in attached
                     and (index is None or evidence_id(item) in index)
                     and str(get(item,'url') or '').split(':',1)[-1]==address.split(':',1)[-1]
                     and all(page_texts.get(row['page'])==match_compact(row['text']) for row in document_pages(item))
                     and {row['page'] for row in document_pages(item)}>={1,2}}
            ref=min(aliases or {sid})
            revised=(f'{short}的控制链详见股权图。下文按原件和披露时点列示质押状态、关联关系及治理条款。\n\n'
                     f'{opening["heading"]}\n{opening["identity"]}。数据来自解除质押公告（PDF 第 1–2 页）。[{ref}]'
                     '公告列示本次质押变动及公司的风险判断：')
            section=section[:opening.start()]+revised+section[opening.end():]
            archived.append(opening[0])
            comparison = _COMPARISON.search(section)
            registry = _REGISTRY.search(section)
            risk = _PLEDGE_RISK_NOTE.search(section)
            credit = _PLEDGE_CREDIT_NOTE.search(section)
    edits = []
    if risk or credit:
        dates = {sid: published for sid,published,*_ in originals if f'[{sid}]' in section}
        if comparison:
            observed={(comparison[key],comparison[key+'_pledged'],comparison[key+'_pct']) for key in ('first','second')}
            dates.update({sid: published for sid,published,_,row,*_ in originals
                          if (row['day'],row['pledged'],row['pct']) in observed})
        matches = {'risk':set(), 'credit':set()}
        for source in sources:
            sid = evidence_id(source)
            if sid not in dates:
                continue
            for page in document_pages(source):
                if page.get('native_text_issue'):
                    continue
                body = match_compact(page['text'])
                locator = dates[sid],sid,page['page']
                if risk and match_compact(risk['quote'])+'。' in body:
                    matches['risk'].add(locator)
                if credit and (match_compact(credit['holder'])+'资信状况良好，具备资金偿还能力，'
                               '未来资金还款来源主要包括营业收入、营业利润、投资收益等。') in body:
                    matches['credit'].add(locator)
        for key, note in (('risk',risk),('credit',credit)):
            if not note or len(matches[key])!=1:
                continue
            day,sid,page = matches[key].pop()
            label = '平仓风险' if key=='risk' else '资信及还款来源'
            detail = (f'公司在{day}公告中称，“{note["quote"]}”' if key=='risk' else
                      f'公司在{day}公告中称，{note["holder"]}资信状况良好，具备资金偿还能力，'
                      '其还款来源主要包括营业收入、营业利润及投资收益等')
            edits.append((note,f'* **{label}**。{detail}（PDF 第 {page} 页）。[{sid}]'))
    if comparison:
        rows = [
            { (sid, group['parties'], group['holding'], group['total_pct'])
              for sid, _, _, group, _, _ in originals
              if (group['day'], group['pledged'], group['pct'])
              == tuple(comparison[key+n] for n in ('', '_pledged', '_pct')) }
            for key in ('first', 'second')
        ]
        if all(len(row) == 1 for row in rows):
            first, second = (row.pop() for row in rows)
            if first[1:3] == second[1:3] and iso(comparison['first']) < iso(comparison['second']):
                edits.append((comparison, (
                    f"* **质押比例：** 两份公告所列控股股东及其一致行动人合计持股均为{first[2]}股。"
                    f"截至{comparison['first']}，累计质押{comparison['first_pledged']}股，"
                    f"占合计持股{comparison['first_pct']}、占公司总股本{first[3]}（PDF 第 1 页）。[{first[0]}]"
                    f"截至{comparison['second']}，累计质押{comparison['second_pledged']}股，"
                    f"占合计持股{comparison['second_pct']}、占公司总股本{second[3]}（PDF 第 1 页）。[{second[0]}]"
                    "两个时点之间，累计质押股数和占合计持股比例均下降。后续质押、到期及实际履约情况仍需跟踪。"
                )))
    if registry:
        body = registry['body']
        filing, separator, related = body.partition('；而在')
        findings = {(sid, published) for sid, published, notice, _, holding, _ in originals
                    if published in filing and notice in filing and re.search(r'(?<![\d.])'+re.escape(holding['pct']), filing)}
        if separator and len(findings) == 1 and '差异原因未核得' in related:
            sid, _ = findings.pop()
            # Keep the other disclosure and the old references for independent traceability.
            edits.append((registry, (
                f"1. **数据口径差异提示**：{filing}（交易所披露原件 PDF 第 1 页）。[{sid}]"
                f"另一份{related.removeprefix('另一份')}\n"
                "2. **资料来源性质**：本段数据来自上市公司公开披露，未取得工商登记档案。\n\n"
                f"{registry['cites']}"
            )))
    for match, replacement in sorted(edits, key=lambda item: item[0].start(), reverse=True):
        section = section[:match.start()] + replacement + section[match.end():]
    return section, archived+[match[0] for match, _ in edits]



_GOVERNANCE_HISTORICAL_SNAPSHOT = re.compile(
    rf'(?m)^(?:\*\*历史对照。\*\* )?尽管公司公告定性认为质押风险可控，'
    rf'但控股股东及其一致行动人存在较高比例的股份质押行为。'
    rf'截至(?P<day>{_DAY})，(?P<holder>[^，。\n]+?)及其一致行动人累计质押数量为'
    rf'(?P<total>{_SHARES})股，占其持股总数的(?P<group_pct>{_PERCENT})，'
    rf'占公司总股本的(?P<total_pct>{_PERCENT})。其中，(?P=holder)单独累计质押'
    rf'(?P<own>{_SHARES})股，占其持股总数的(?P<own_pct>{_PERCENT})。'
    r'高比例质押可能影响控制权的绝对稳定性，需关注后续平仓风险及补充质押措施的执行情况。$'
)


def project_historical_pledge_snapshot(section, target, sources, cutoff='', *, index=None):
    """Verify the older comparison point using both denominators in the same filing."""
    claim = _GOVERNANCE_HISTORICAL_SNAPSHOT.search(section)
    if not claim:
        return section
    filings = set()
    own = re.compile(rf'累计质押(?:公司股份|数量为)?{re.escape(claim["own"])}股[，,]'
                     rf'占其持股(?:总数|数量)(?:的|比例)?{re.escape(claim["own_pct"])}')
    for sid, _, _, group, _, page in _originals(sources, target, cutoff, index):
        if ((group['day'], group['pledged'], group['pct'], group['total_pct'])
                == (claim['day'], claim['total'], claim['group_pct'], claim['total_pct'])
                and group['parties'].startswith(match_compact(claim['holder']))
                and own.search(match_compact(page).split('截至'+claim['day']+'，'+group['parties'],1)[0])):
            filings.add(sid)
    if len(filings) != 1:
        return section
    sid = filings.pop()
    revised = (
        f'**历史对照。** 截至{claim["day"]}，{claim["holder"]}及其一致行动人累计质押{claim["total"]}股，'
        f'占该组股东合计持股的{claim["group_pct"]}，占公司总股本的{claim["total_pct"]}。'
        f'{claim["holder"]}单独累计质押{claim["own"]}股，占其自身持股的{claim["own_pct"]}'
        f'（公告 PDF 第 1 页）。[{sid}]'
        '两组持股比例使用不同分母。后续需跟踪质押到期、补充担保与实际履约情况。'
    )
    return section[:claim.start()] + revised + section[claim.end():]


def cite_pledge_archive(blocks, target, sources, cutoff, index):
    """Provide an original page for a verbatim excerpt whose source was omitted."""
    from .company_editorial import compact
    from .company_reader_format import _EXCERPT

    if not any('控股股东' in block and '持有公司股份' in block for block in blocks):
        return blocks
    originals = [(published, sid, compact(page)) for sid, published, _, _, _, page
                 in _originals(sources, target, cutoff, index)]
    result = []
    for block in blocks:
        quote = _EXCERPT.fullmatch(block)
        literal = compact(quote['quoted']) if quote and not quote['inline'].strip() else ''
        if literal and '控股股东' in literal and '持有公司股份' in literal:
            matches = [(day, sid) for day, sid, page in originals if literal in page]
            if matches:
                block += f"\n\n[{min(matches)[1]}]"
        result.append(block)
    return list(dict.fromkeys(result))


_GOVERNANCE_PLEDGE=re.compile(
    rf'(?m)^在控股股东行为层面，存在控制权稳定性相关的质押压力信号。(?P<day>{_DAY})，'
    rf'控股股东(?P<holder>[^，。\n]+)将其持有的(?P<shares>{_SHARES})股无限售流通股'
    r'质押给(?P<lender>[^，。\n]+)，并于次日完成登记(?:\[3\]|。\[E-[0-9A-F]{12}\])。?'
    r'尽管公司在公告中声明[^\n]+但上述新增质押行为仍反映了控股股东的融资需求及潜在的股权流动性压力，'
    r'需持续关注其后续平仓风险对治理稳定性的影响。$')


def project_governance_pledge_notice(section,target,sources,cutoff='',*,index=None):
    """Keep the execution, registration, risk statement and observation date distinct."""
    match=_GOVERNANCE_PLEDGE.search(section)
    if not match:
        return section
    originals={evidence_id(source):source for source in sources}
    witnesses=set()
    for sid,_,_,_,_,page in _originals(sources,target,cutoff,index):
        expected=match_compact(f'{match["day"]}，{match["holder"]}将其持有公司{match["shares"]}股'
                               f'无限售流通股质押给{match["lender"]}，该股份质押登记手续已于')
        body=match_compact(page)
        event=re.search(re.escape(expected)+rf'(?P<registered>{_DAY})办理完毕。'
                        rf'公司于(?P<notified>{_DAY})接到'+re.escape(match['holder'])+'通知',body)
        if not event or not iso(match['day'])<=iso(event['registered'])<=iso(event['notified']):
            continue
        risk_pages=[row['page'] for row in document_pages(originals[sid])
                    if not row.get('native_text_issue') and
                    '本次质押风险在可控范围之内，不存在可能导致公司实际控制权发生变更的情形'
                    in match_compact(row['text'])]
        if len(risk_pages)==1:
            witnesses.add((sid,event['registered'],event['notified'],risk_pages[0]))
    if len(witnesses)!=1:
        return section
    sid,registered,notified,risk_page=witnesses.pop()
    revised=(f'{match["day"]}，控股股东{match["holder"]}将{match["shares"]}股质押给{match["lender"]}。'
             f'{registered}办妥登记，上市公司于{notified}接到通知（公告 PDF 第 1 页）。[{sid}]'
             f'公司称该次质押风险可控，未发现可能导致实际控制权变更的情形（公告 PDF 第 {risk_page} 页）。[{sid}]'
             '后续仍需核对质押到期、补充担保和解除记录。')
    return section[:match.start()]+revised+section[match.end():]


_HISTORY_PLEDGE = re.compile(
    rf'控股股东(?P<holder>[^，。\n]{{3,40}})存在股份质押行为[：:]'
    rf'(?P<start>{_DAY})质押(?P<released>{_SHARES})股，已于(?P<notice>{_DAY})解除；'
    rf'(?P<pledge>{_DAY})新增质押(?P<new>{_SHARES})股。'
    rf'截至(?P=notice)，(?P<group>[^，。\n]{{5,65}}及其一致行动人)累计质押股份数量为'
    rf'(?P<total>{_SHARES})股，占其持股数量的(?P<rate>{_PERCENT})，占公司总股本的(?P<all_rate>{_PERCENT})。'
    r'公告指出本次质押风险在可控范围内，不存在导致实际控制权变更的情形。'
)


def qualify_historical_pledge_dates(section, target, sources, cutoff='', *, index=None):
    """Separate execution dates, registration dates and issuer notification dates."""
    claim = _HISTORY_PLEDGE.search(section)
    if not claim:
        return section
    matches = set()
    by_id = {evidence_id(source):source for source in sources}
    for sid, _, _, group, _, first_page in _originals(sources,target,cutoff,index):
        keys = ('day','pledged','pct','total_pct')
        if tuple(group[k] for k in keys)!=tuple(claim[k] for k in ('notice','total','rate','all_rate')):
            continue
        pages = {p['page']:match_compact(p['text']) for p in document_pages(by_id[sid])
                 if not p.get('native_text_issue')}
        first = match_compact(first_page)
        release = pages.get(2,'')
        risks = pages.get(3,'')
        title = re.escape(match_compact(claim['holder']))
        date = claim['notice']
        receive = f'公司于{date}接到'
        normalized_holder = match_compact(claim['group'].removesuffix('及其一致行动人'))
        registered = re.search(
            rf'{claim["pledge"]}[，,]{re.escape(normalized_holder)}将其持有公司{claim["new"]}股'
            rf'[^。]{{4,135}}该股份质押登记手续已于(?P<day>{_DAY})办理完毕',first,
        )
        old_pledge = re.search(
            rf'{claim["start"]}[，,]{re.escape(normalized_holder)}将其持有公司{claim["released"]}股[^。]{{1,130}}质押给',
            release,
        )
        discharged = re.search(rf'本次解质股份[（(]股[）)]{claim["released"]}[^。]{{0,130}}解质时间(?P<day>{_DAY})',release)
        if (not registered or not old_pledge or not discharged or receive not in first or receive not in release
                or not re.search(r'股东名称'+title,release)
                or '本次质押风险在可控范围之内，不存在可能导致公司实际控制权发生变更的情形' not in risks
                or iso(registered['day'])>iso(date) or iso(discharged['day'])>=iso(date)):
            continue
        matches.add((sid,registered['day'],discharged['day']))
    if len(matches)!=1:
        return section
    sid,registered,discharged = matches.pop()
    updated = (
        f'控股股东{claim["holder"]}于{claim["start"]}质押的{claim["released"]}股在{discharged}解除，'
        f'公司于{claim["notice"]}接到通知（公告 PDF 第 2 页）。[{sid}]'
        f'{claim["pledge"]}新增质押{claim["new"]}股，{registered}办妥登记（公告 PDF 第 1 页）。[{sid}]'
        f'截至{claim["notice"]}，{claim["group"]}累计质押{claim["total"]}股，'
        f'占该组股东持股的{claim["rate"]}，占公司总股本的{claim["all_rate"]}（公告 PDF 第 1 页）。[{sid}]'
        f'公司公告称本次质押风险可控，未发现可能导致实际控制权变更的情形（公告 PDF 第 3 页）。[{sid}]'
    )
    return section[:claim.start()]+updated+section[claim.end():]
