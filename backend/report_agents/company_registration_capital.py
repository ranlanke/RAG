"""Tie company capital changes to distinct registered and charter values."""

import re
from urllib.parse import urlsplit

from .company_diligence import exchange
from .company_evidence import document_pages, get, source_body
from .company_financial_review import NUMBER, money, registration_capital_approval
from .company_management import iso
from .company_source_review import evidence_id
from .company_text import match_compact


_EID = r'E-[0-9A-F]{12}'
_ROW = re.compile(
    rf'(?m)^\| 注册资本 \| (?P<new>{NUMBER})万元（后续披露） \| (?P<notes>[^|\n]+?)<br>'
    rf'变更前登记金额为(?P<old>{NUMBER})万元(?:（董事会决议 PDF 第 \d+ 页）)?。\[(?P<board>{_EID})\] '
    rf'(?P<date>20\d{{2}}年\d{{1,2}}月\d{{1,2}}日)股东大会审议通过（决议公告 PDF 第 \d+ 页）。'
    rf'\[(?P<vote>{_EID})\] 确切工商办结日待核。 \|$'
)
_RECAP = re.compile(
    rf'(?m)^董事会将登记金额调整与股票期权行权、部分限制性股票回购注销相联系。\[{_EID}\]'
    r'审议日期及金额见上表。后续披露的登记金额与同期财报股本在数值上相符。$'
)
_DIRECT_AMOUNT = re.compile(rf'第五条公司注册资本为人民币(?P<amount>{NUMBER})元')
_CANCELLATION_TIMELINE = re.compile(
    rf'(?m)^\* +\*\*(?P<earlier>20\d{{2}}年\d{{1,2}}月)\*\*：回购注销(?P<removed>{NUMBER})股限制性股票，'
    rf'注册资本变更为(?P<base>{NUMBER})元。\n'
    rf'\* +\*\*(?P<later>20\d{{2}}年\d{{1,2}}月)\*\*：回购注销(?P<last>{NUMBER})股限制性股票，'
    rf'注册资本变更为(?P<end>{NUMBER})元（即当前注册资本）。'
)
_CANCELLATION = re.compile(
    rf'(?P<month>20\d{{2}}年\d{{1,2}}月)，发行人[^。]{{1,85}}?(?P<shares>{NUMBER})股限制性股票实施回购注销。'
    rf'注销完成后，发行人的注册资本变更为(?P<capital>{NUMBER})元，股本总额变更为(?P<total>{NUMBER})股。'
)


def _original_filings(sources, cutoff):
    for source in sources:
        try:
            href = urlsplit(str(get(source,'url') or ''))
        except ValueError:
            continue
        date = re.search(r'/(20\d{2}-\d{2}-\d{2})(?:/|$)',href.path)
        meta = get(source,'source_metadata',{}) or {}
        if (href.scheme != 'https' or href.username or not exchange(source)
                or not date or (cutoff and date[1]>cutoff)
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        title = match_compact(get(source,'title'))
        if not any(name in title for name in ('董事会','股东大会','公司章程','会议资料')):
            continue
        if source_body(source)[1]!='discovery_summary':
            yield source,date[1],title


def _capital_context(sources, target, cutoff):
    originals = list(_original_filings(sources,cutoff))
    if not originals:
        return None
    original_by_id = {evidence_id(src):src for src,_,_ in originals}
    decision = registration_capital_approval(list(original_by_id.values()),target,set(original_by_id),cutoff)
    if not decision:
        return None
    old,new,board,held,vote,vote_page,_ = decision
    held_iso = iso(held)
    if not held_iso:
        return None
    board_pages = [
        p['page'] for p in document_pages(original_by_id[board]) if not p.get('native_text_issue')
        and all(anchor in match_compact(p['text']) for anchor in ('关于变更注册资本的议案',f'{old:,}元',f'{new:,}元'))
    ]
    if len(board_pages)!=1:
        return None
    owner = match_compact(target)
    session = f'{int(held[:4])-1}年年度股东大会会议资料'
    packets = set()
    charters = set()
    for source,published,title in originals:
        if '会议资料' not in title and ('章程' not in title or '草案' in title):
            continue
        pages = {p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover = pages.get(1,'')
        if owner not in cover:
            continue
        sid = evidence_id(source)
        if published<=held_iso and session in cover:
            for n,body in pages.items():
                if not all(phrase in body for phrase in (owner,'关于变更注册资本的议案',
                           f'登记的注册资本为{old:,}元',f'注册资本变更为{new:,}元','请审议')):
                    continue
                memo = pages.get(n+1,'')
                earlier, marker, later = re.sub(r'修订为[：:]','修订为:',memo).partition('修订为:')
                former,revised = _DIRECT_AMOUNT.search(earlier),_DIRECT_AMOUNT.search(later)
                if (marker and owner in earlier and '原条款' in earlier and '关于修订' in earlier
                        and former and revised and money(revised['amount'],'元') == new):
                    packets.add((sid,n,n+1,money(former['amount'],'元')))
        elif published>=held_iso and title in {owner+'章程',owner+'公司章程'} and '章程' in cover:
            for n,body in pages.items():
                amount = _DIRECT_AMOUNT.search(body)
                if amount and owner in body and '第三条公司注册名称' in body:
                    charters.add((published,sid,n,money(amount['amount'],'元')))
    if len(packets)!=1 or not charters:
        return None
    newest = max(row[0] for row in charters)
    current = {row for row in charters if row[0]==newest}
    if len(current)!=1 or next(iter(current))[3]!=new:
        return None
    packet,proposal_page,charter_draft_page,former_charter = packets.pop()
    published,charter,charter_page,_ = current.pop()
    if former_charter in {old,new}:
        return None
    return {
        'old':old,'new':new,'former_charter':former_charter,'board':board,'board_page':board_pages[0],
        'held':held,'vote':vote,'vote_page':vote_page,'packet':packet,'proposal_page':proposal_page,
        'charter_draft_page':charter_draft_page,'charter':charter,'charter_page':charter_page,'charter_date':published,
    }


def _capital_note(proof):
    return (
        f"同一股东大会的会议资料分别列示两种旧口径。资本变更议案载明原登记金额为{proof['old']:,}元"
        f"（会议资料 PDF 第 {proof['proposal_page']} 页）。[{proof['packet']}]"
        f"章程修订议案引述原章程金额为{proof['former_charter']:,}元"
        f"（会议资料 PDF 第 {proof['charter_draft_page']} 页）。[{proof['packet']}]"
        f"{proof['charter_date']}披露的公司章程列示注册资本为{proof['new']:,}元"
        f"（章程 PDF 第 {proof['charter_page']} 页）。[{proof['charter']}]"
        "股东大会通过议案和后续章程披露可分别核验，确切工商变更办结日仍待登记原件确认。"
    )


def _reconcile_cancellation_timeline(section,target,sources,cutoff,index,proof):
    claim=_CANCELLATION_TIMELINE.search(section)
    if not claim:
        return section,[]
    bounds=tuple(money(claim[key],'元') for key in ('removed','base','last','end'))
    if bounds[3]!=proof['new']:
        return section,[]
    owner=match_compact(target)
    witnesses=set()
    months=('一','二','三','四','五','六','七','八','九','十','十一','十二')
    for source in sources:
        sid=evidence_id(source)
        if ((index is not None and sid not in index) or '募集说明书' not in str(get(source,'title') or '')
                or source_body(source)[1]=='discovery_summary'):
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover=pages.get(1,'')
        title=re.search(r'(?P<year>20\d{2})年度[^。]{0,55}?债券募集说明书',cover)
        if '发行人'+owner not in cover or not title:
            continue
        signed=re.search(r'([二〇零一三四五六七八九]{4})年(十[一二]?|[一二三四五六七八九])月$',cover)
        if not signed:
            continue
        year=signed[1].translate(str.maketrans('〇零一二三四五六七八九','00123456789'))
        if year!=title['year'] or (cutoff and cutoff[:7]<=f'{year}-{months.index(signed[2])+1:02}'):
            continue
        for page,body in pages.items():
            events=[(event['month'],*(money(event[key],'元') for key in ('shares','capital','total')))
                    for event in _CANCELLATION.finditer(body)]
            for first,middle,last in zip(events,events[1:],events[2:]):
                if (first==(claim['earlier'],bounds[0],bounds[1],bounds[1])
                        and last==(claim['later'],bounds[2],bounds[3],bounds[3])
                        and middle[2]==middle[3]==proof['former_charter']
                        and first[3]-middle[1]==middle[3] and middle[3]-last[1]==last[3]):
                    witnesses.add((sid,page,(first,middle,last)))
    if len(witnesses)!=1:
        return section,[]
    sid,page,events=witnesses.pop()
    summary='；'.join(f'{month}回购注销{shares:,}股后为{total:,}股' for month,shares,_,total in events)
    revised=(f'*   **限制性股票注销与股本**：募集说明书逐次列示，{summary}'
             f'（募集说明书 PDF 第 {page} 页）。[{sid}]'
             f'登记资本变更议案于{proof["held"]}经股东大会通过'
             f'（决议公告 PDF 第 {proof["vote_page"]} 页）。[{proof["vote"]}]工商变更办结日待核。')
    return section[:claim.start()]+revised+section[claim.end():],[claim[0]]


def verified_cancellation_timeline(section,finding,target,sources,index,cutoff):
    old=finding['text'].strip()
    if not _CANCELLATION_TIMELINE.search(old):
        return False
    proof=_capital_context(sources,target,cutoff)
    if not proof or proof['vote'] not in index:
        return False
    revised,previous=_reconcile_cancellation_timeline(old,target,sources,cutoff,index,proof)
    return bool(previous and revised in section)


def project_primary_capital(section, target, sources, cutoff='', *, index=None, seed=False):
    """Render the primary capital records and retain the reader's earlier wording."""
    if '### 主体工商信息表' not in section or '注册资本' not in section:
        return section,[]
    proof = _capital_context(sources,target,cutoff)
    if not proof or (index is not None and not set(proof[k] for k in ('packet','board','vote','charter')) <= index):
        return section,[]
    row = _ROW.search(section)
    archived = []
    date_and_vote = f"{proof['held']}股东大会审议通过（决议公告 PDF 第 {proof['vote_page']} 页）。[{proof['vote']}]"
    if row:
        if (money(row['old'],'万元'),money(row['new'],'万元'),row['date']) != (proof['old'],proof['new'],proof['held']):
            return section,[]
        updated = (
            f"| 注册资本 | {row['new']}万元（后续披露） | {row['notes']}<br>"
            f"变更前登记金额为{row['old']}万元（董事会决议 PDF 第 {proof['board_page']} 页）。[{proof['board']}] "
            f"{date_and_vote} 确切工商办结日待核。 |"
        )
        if updated != row[0]:
            section = section[:row.start()] + updated + section[row.end():]
            archived.append(row[0])
    section, previous_timeline = _reconcile_cancellation_timeline(section,target,sources,cutoff,index,proof)
    archived.extend(previous_timeline)
    note = _capital_note(proof)
    standalone = f"董事会提出变更登记资本（董事会决议 PDF 第 {proof['board_page']} 页）。[{proof['board']}] {date_and_vote}"
    if note in section:
        if row:
            section = section.replace(standalone+'\n\n'+note,note,1)
        return section,archived
    if not row:
        if not seed:
            return section,archived
        # Prior to indexing the registry may still have separate legacy tables.
        heading = section.index('### 主体工商信息表')
        region = section[heading:].split('\n### ',1)[0]
        capital_rows = re.findall(r'(?m)^\|\s*\**注册资本\**\s*\|[^\n]+',region)
        values = {money(value,'万元') for value in re.findall(rf'({NUMBER})\s*万元','\n'.join(capital_rows))}
        if not {proof['old'],proof['new']} <= values:
            return section,archived
    old_note = _RECAP.search(section)
    if old_note:
        archived.append(old_note[0])
        detail = note if row else standalone+'\n\n'+note
        return section[:old_note.start()]+detail+section[old_note.end():],archived
    boundary = section.index('\n',section.index('### 主体工商信息表'))
    next_heading = section.find('\n### ',boundary+1)
    end = next_heading if next_heading >= 0 else len(section)
    detail = note if row else standalone+'\n\n'+note
    return section[:end].rstrip()+'\n\n'+detail+'\n\n'+section[end:].lstrip('\n'),archived
