"""Keep bank credit proposals, lender terms and delegated signing authority distinct."""

import re

from .company_growth_review import _exchange_pages
from .company_evidence import get
from .company_management import DATE, iso
from .company_source_review import evidence_id
from .company_text import match_compact, match_text


_AUTHORITY = re.compile(
    r'(?P<board>第[一二三四五六七八九十]+届董事会第[一二三四五六七八九十]+次会议)'
    rf'（(?P<published>{DATE})披露）授权管理层办理不超过(?P<total>[\d,]+)万元银行授信，'
    r'期限一年，体现常规授权机制。'
)
_CREDIT_INFERENCE = re.compile(
    r'外部融资方面，公司拟向(?P<first>[^、。]{2,12})、(?P<second>[^、。]{2,12})等申请总额'
    r'不超过(?P<total>[\d,]+)万元（(?P<billion>[\d.]+)亿元）的综合授信额度，显示其在主流商业银行中具备较强的融资能力。'
)
_MEETING = re.compile(
    rf'(?m)^此外，根据公开报道及(?P<board>第[一二三四五六七八九十]+届董事会第[一二三四五六七八九十]+次会议)决议公告'
    rf'（披露日期(?P<published>{DATE})，会议日期(?P<meeting>{DATE})），公司管理层在后续治理周期中保持了决策一致性。'
    r'该次会议应到董事(?P<total>\d+)名，实到董事(?P=total)名（现场参会(?P<onsite>\d+)名，在线参会(?P<online>\d+)名），'
    r'全票（(?P=total)票同意、0票反对、0票弃权）审议通过了《公司(?P<year>20\d{2})年半年度报告及摘要》'
    r'及《公司关于向银行申请综合授信额度的议案》。'
    r'这表明在20\d{2}年下半年，董事会内部对于定期报告披露及重大融资事项未出现分歧或动荡迹象，'
    r'全员出席且表决一致，未显示人事动荡或派系斗争迹象，但仅凭此单次正常履职记录无法全面评估管理团队的长期掌控力或潜在治理隐患。$'
)
_BANK_ROW = re.compile(r'(?m)^[ \t]*(?P<name>[^\s]{2,50}银行股份有限公司)[ \t]+'
                       r'(?P<amount>[\d,]+)[ \t]+(?P<years>\d+)[ \t]*年[ \t]*$')
_VOTE = '该议案同意票数为{n}票，反对票数为0票，弃权票数为0票。'


def _board_credit(target, anchor, sources, cutoff, ids):
    proofs = []
    day, board = anchor['published'], anchor['board']
    published = iso(day)
    matching_date = {evidence_id(s) for s in sources if f'/{published}/' in str(get(s,'url') or '')}
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid not in matching_date or (ids is not None and sid not in ids):
            continue
        raw = match_compact(pages[1])
        if match_compact(target+board+'决议公告') not in raw:
            continue
        meeting = re.search(rf'于(?P<day>{DATE})在[^。]+召开了{board}，现有董事(?P<n>\d+)名，实到董事(?P=n)名，'
                            r'其中参加现场会议的董事(?P<onsite>\d+)名，采用在线方式参加会议的董事(?P<online>\d+)名',raw)
        cap = anchor['total']
        if not meeting or iso(meeting['day'])>published:
            continue
        vote = _VOTE.format(n=meeting['n'])
        banks = [m.groupdict() for m in _BANK_ROW.finditer(match_text(pages[1]))]
        if (not banks or sum(int(r['amount'].replace(',','')) for r in banks)!=int(cap.replace(',',''))
                or f'拟向银行申请综合授信人民币额度不超过{cap}万元' not in raw
                or f'合计{cap}/' not in raw
                or f'《公司{meeting["day"][:4]}年半年度报告及摘要》' not in raw or vote not in raw
                or '上述授信额度、授信期限、授信业务品种最终以各银行机构实际审批的为准' not in raw):
            continue
        auth = [(page,m[1]) for page,text in pages.items()
                if (m:=re.search(r'授权期限自董事会审议通过之日起([一二三四五六七八九十\d]+年)。', match_compact(text)))
                and vote in match_compact(text)]
        if len(auth)!=1:
            continue
        proofs.append((sid,meeting.groupdict(),banks,auth[0]))
    return proofs[0] if len(proofs)==1 else None


def project_board_credit(section, target, sources, cutoff='', *, indexed_ids=None):
    anchor = _AUTHORITY.search(section)
    credit = _CREDIT_INFERENCE.search(section)
    meeting_note = _MEETING.search(section)
    if not anchor or not credit or credit['total']!=anchor['total']:
        return section
    proof = _board_credit(target,anchor,sources,cutoff,indexed_ids)
    if not proof:
        return section
    sid, meeting, banks, (auth_page,term) = proof
    if (len(banks)<2 or any(credit[key] not in (bank['name'].removesuffix('股份有限公司'),
                                               bank['name'].removesuffix('股份有限公司').removeprefix('中国'))
                           for key,bank in zip(('first','second'),banks))):
        return section
    proposal = '、'.join(f'{r["name"].removesuffix("股份有限公司")}{r["amount"]}万元（{r["years"]}年）' for r in banks)
    cite = f'（董事会决议 PDF 第 1 页）。[{sid}]'
    auth_cite = f'（董事会决议 PDF 第 {auth_page} 页）。[{sid}]'
    rewritten = (f'外部融资方面，{meeting["day"]}董事会通过拟申请不超过{anchor["total"]}万元的综合授信议案。'
                 f'申报额度及期限为{proposal}。额度、期限和业务品种以各银行实际审批为准{cite}'
                 f'董事会授权管理层办理并签约，授权期自决议起{term}{auth_cite}'
                 '额度实际获批和提款情况需以银行批复及后续财务披露核对。')
    edits = [(credit,rewritten),(anchor,
        f'{meeting["day"]}董事会关于授信申请和签约授权的期限见本章“产业资源及明确关联关系”。')]
    if meeting_note and (meeting_note['board'],meeting_note['published'],meeting_note['meeting'],meeting_note['total'],
                         meeting_note['onsite'],meeting_note['online']) == (
            anchor['board'],anchor['published'],meeting['day'],meeting['n'],meeting['onsite'],meeting['online']):
        edits.append((meeting_note,
            f'{meeting["day"]}召开的{anchor["board"]}应到、实到董事均为{meeting["n"]}名'
            f'（现场{meeting["onsite"]}名、在线{meeting["online"]}名）。'
            f'半年报及申请综合授信两项议案均获{meeting["n"]}票同意，反对、弃权均为0票'
            f'（董事会决议 PDF 第 1、{auth_page} 页）。[{sid}]长期决策协同仍需结合多期会议及执行情况。'))
    for match, revised in sorted(edits,key=lambda item:item[0].start(),reverse=True):
        section=section[:match.start()]+revised+section[match.end():]
    return section

def project_board_meeting_votes(section, target, sources, cutoff='', *, indexed_ids=None):
    """Locate the two item votes independently of the loan amount and authorization."""
    claim = _MEETING.search(section)
    if not claim or int(claim['onsite'])+int(claim['online'])!=int(claim['total']):
        return section
    published = iso(claim['published'])
    matching = {evidence_id(s) for s in sources if f'/{published}/' in str(get(s,'url') or '')}
    results = set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid not in matching or (indexed_ids is not None and sid not in indexed_ids):
            continue
        lead = match_compact(pages[1])
        if match_compact(target+claim['board']+'决议公告') not in lead:
            continue
        pattern = (
            rf'于{re.escape(claim["meeting"])}在[^。]+召开了{re.escape(claim["board"])}，'
            rf'现有董事{claim["total"]}名，实到董事{claim["total"]}名，'
            rf'其中参加现场会议的董事{claim["onsite"]}名，采用在线方式参加会议的董事{claim["online"]}名'
        )
        if not re.search(pattern,lead) or iso(claim['meeting'])>published:
            continue
        report = f'《公司{claim["year"]}年半年度报告及摘要》'
        credit = '《公司关于向银行申请综合授信额度的议案》'
        vote = _VOTE.format(n=claim['total'])
        start, split = lead.find(report), lead.find(credit)
        if not 0 <= start < split or vote not in lead[start:split]:
            continue
        if vote in lead[split:]:
            results.add((sid,1))
        elif 2 in pages and vote in match_compact(pages[2]):
            results.add((sid,2))
    if len(results)!=1:
        return section
    sid,page = results.pop()
    physical = '1' if page==1 else f'1、{page}'
    revised = (
        f'{claim["meeting"]}召开的{claim["board"]}应到、实到董事均为{claim["total"]}名'
        f'（现场{claim["onsite"]}名、在线{claim["online"]}名）。'
        f'半年报及申请综合授信两项议案均获{claim["total"]}票同意，反对、弃权均为0票'
        f'（董事会决议 PDF 第 {physical} 页）。[{sid}]长期决策协同仍需结合多期会议及执行情况。'
    )
    return section[:claim.start()]+revised+section[claim.end():]
