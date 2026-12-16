"""Separate dated timeline events when issuer originals establish their scope."""

import re
from urllib.parse import urlsplit

from .company_evidence import document_pages, get, source_body
from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
from .company_management import iso
from .company_source_review import evidence_id
from .company_text import match_compact


_DATE = r'20\d{2}年\d{1,2}月\d{1,2}日'
_SHARES = r'\d{1,3}(?:,\d{3})+'


def _name_changes(sources, cutoff, code, before, after):
    for source in sources:
        url=urlsplit(str(get(source,'url') or ''))
        if (url.scheme!='https' or url.hostname not in {'www.sse.com.cn','static.sse.com.cn'}
                or '/publication/factbook/' not in url.path or source_body(source)[1]=='discovery_summary'):
            continue
        originals={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        year=re.search(r'(20\d{2})年市场资料',originals.get(1,''))
        if not year or (cutoff and cutoff[:4]<=year[0]):
            continue
        for page,text in originals.items():
            if '上市公司简称更改一览表股票代码更名日期新股票简称原股票简称' not in text:
                continue
            change=re.search(re.escape(code)+rf'({int(year[1])-1}-\d{{1,2}}-\d{{1,2}})'
                             +re.escape(after+before),text)
            if change:
                when=iso(change[1])
                if when and (not cutoff or when<=cutoff):
                    yield when,evidence_id(source),page


def _listing(event, sources, target, cutoff):
    names=re.search(r'股票代码(\d{6})[，,]简称由([^，。]+)变更为([^，。]+)',event.get('note',''))
    if not names or '上市' not in event['label']:
        return ()
    code,before,after=names.groups()
    old=set()
    from .company_history_timeline import date_window
    date=date_window(event['date_label'])
    if not date:
        return ()
    for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,None):
        for page,text in pages.items():
            issued=re.search(
                r'公司名称变更为[“"](?P<entity>[^”"]{4,60}股份有限公司)[”"]。[^。]{0,120}。'
                r'[^。]{0,100}?并于(?P<day>'+_DATE+r')在上海证券交易所上市。', text)
            if issued and iso(issued['day'])==date[2] and before in issued['entity']:
                old.add((issued['entity'],sid,page))
    if len(old)!=1:
        return ()
    entity,sid,page=old.pop()
    rename=set(_name_changes(sources,cutoff,code,before,after))
    listing=(event['date_label'],entity,event['label'],'完成',f'股票代码{code}',sid,(page,))
    if len(rename)!=1:
        return (listing,)
    day,rename_id,n=rename.pop()
    if day<=date[2]:
        return (listing,)
    return (listing,(day,target,'证券简称变更','生效',f'{before}改为{after}',rename_id,(n,)))


def _employee_transfer(event,target,originals):
    label=re.search(r'(20\d{2})年员工持股计划授予',event['label'])
    shares=re.search(r'授予('+_SHARES+')股',event.get('note',''))
    if not label or not shares:
        return ()
    plan,shares=label[1],shares[1]
    matches=[]
    for sid,pages in originals:
        flat=match_compact(pages[1])
        if match_compact(target)+'关于'+plan+'年度员工持股计划首次授予部分' not in flat[:200]:
            continue
        day=re.search(rf'于({_DATE})召开了{plan}年第[^，。]{{2,25}}股东大会，审议通过',flat)
        transfer=re.search(rf'回购专用证券账户中所持有的{shares}股公司股票已于({_DATE})非交易过户'
                           rf'至公司{plan}年员工持股计划账户',flat)
        if day and transfer and iso(day[1])==iso(event['date_label']) and iso(transfer[1])>iso(day[1]):
            matches.append((day[1],transfer[1],sid))
    if len({row[:2] for row in matches})!=1:
        return ()
    covers={sid:match_compact(pages[1]) for sid,pages in originals}
    day,transfer,sid=min(matches,key=lambda row:('第一个锁定期届满' not in covers[row[2]],row[2]))
    grant=(day,target,f'{plan}年员工持股计划','股东会通过','',sid,(1,))
    annual=set()
    for annual_id,pages in originals:
        if not re.search(re.escape(match_compact(target))+r'20\d{2}年年度报告',covers[annual_id]):
            continue
        for page,text in pages.items():
            flat=match_compact(text)
            if (f'于{day}召开了{plan}年' in flat
                    and f'本公司{plan}年授予计划的授予日为{day}' in flat):
                annual.add((annual_id,page))
    if annual:
        annual_id,page=min(annual)
        grant=(day,target,f'{plan}年员工持股计划','股东会通过','公司披露授予日为同日',annual_id,(page,))
    return (grant,
            (transfer,target,'股票过户至员工持股计划','完成',shares+'股非交易过户',sid,(1,)))


def _corporate_rename(event,target,originals):
    if event['label']!=f'更名为{target}':
        return ()
    year=re.match(r'20\d{2}',event['date_label'])
    if not year:
        return ()
    owner=match_compact(target)
    question=re.compile(rf'根据({year[0]}年\d{{1,2}}月\d{{1,2}}日)召开的[^。，]{{3,55}}?股东大会通过的决议，'
                        rf'公司名称由[“"]([^”"]+)[”"]变更为[“"]{re.escape(owner)}[”"]')
    matches=set()
    for sid,pages in originals:
        if not re.search(re.escape(owner)+r'20\d{2}年年度报告',match_compact(pages[1])):
            continue
        for page,text in pages.items():
            found=question.search(match_compact(text))
            if found:
                matches.add((found[1],found[2],sid,page))
    if len({row[:2] for row in matches})!=1:
        return ()
    day,former,sid,page=min(matches)
    return ((day,former,'公司名称变更议案','股东会通过','新名称：'+target,sid,(page,)),)


def _pledge_events(event,target,originals):
    quantity=re.search(r'新增质押('+_SHARES+')股',event.get('note',''))
    if '解除' not in event['label'] or '质押' not in event['label'] or not quantity:
        return ()
    group=match_compact(event['entity'])
    shares=quantity[1]
    matches=set()
    for sid,pages in originals:
        first,second=(match_compact(pages.get(n,'')) for n in (1,2))
        if not re.search(re.escape(match_compact(target))+r'关于控股股东[^。]{2,35}质押的公告',first[:220]):
            continue
        owner=re.escape(group)+r'[^，。]{0,12}'
        pledge=re.search(rf'({_DATE})[，,]{owner}将其持有公司{shares}股[^。]{{5,170}}?'
                         rf'登记手续已于({_DATE})办理完毕。公司于({_DATE})接到',first)
        release=re.search(rf'股东名称{owner}本次解质股份[（(]股[）)]({_SHARES})[^。]{{0,110}}解质时间({_DATE})',second)
        if pledge and release and iso(pledge[3])==iso(event['date_label']) and iso(pledge[1])<=iso(pledge[2])<iso(pledge[3]):
            if iso(release[2])<iso(pledge[3]):
                matches.add((sid,*pledge.groups(),*release.groups()))
    if len(matches)!=1:
        return ()
    sid,pledge,registered,received,released,release_day=matches.pop()
    return ((pledge,event['entity'],'新增股份质押','发生',shares+'股，'+registered+'办妥登记',sid,(1,)),
            (release_day,event['entity'],'解除股份质押','完成',released+'股',sid,(2,)),
            (received,target,'收到股份质押及解除通知','获悉','新增质押及解除事项',sid,(1,2)))


def original_events(event,target,sources,cutoff,originals):
    return (_listing(event,sources,target,cutoff) or _employee_transfer(event,target,originals)
            or _corporate_rename(event,target,originals) or _pledge_events(event,target,originals))
