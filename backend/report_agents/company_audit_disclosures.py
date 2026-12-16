"""Source-bound combined audit opinions and recorded goodwill impairments."""
import re
from datetime import date
from decimal import Decimal

from .company_text import OriginalTextView,match_compact

DAY=r'20\d{2}年\d{1,2}月\d{1,2}日'
NUMBER=r'\d[\d,]*(?:\.\d+)?'

_LOSS_LABELS=('应收账款坏账损失','合同资产减值损失','长期股权投资减值损失')
_NOTICE_TOTAL=re.compile(r'信用(?:减值损失和|及)资产减值损失(?:金额)?合计(?P<amount>'+NUMBER+r')元'
                         r'|合计计提信用及资产减值损失(?P<prior>'+NUMBER+r')元')
_FIRST_NOTICE=re.compile(
    rf'(?m)^(?:在资产质量与业务回款方面，公司于|董事会于)(?P<meeting>{DAY})'
    r'审议通过计提资产减值准备议案[，。][^\n]+?'
    r'(?:提示需重点核查对应客户的真实性及交易背景。|还需调取客户账龄、项目验收及投资估值底稿。)$')
_NOTICE_QUOTE=re.compile(
    r'(?m)^据原文披露：「合计计提信用及资产减值损失'+NUMBER+r'元。其中'
    +r'，'.join(label+NUMBER+r'元' for label in _LOSS_LABELS)+r'。」(?:\[E-[A-Z0-9]{12}\])*$')


def project_issuer_impairment(section,target,sources,as_of='',*,indexed_ids=None,canonical=''):
    """Reproduce issuer notice figures without inferring individual transaction quality."""
    from .company_evidence import document_pages
    from .company_risk_register import folded, issuer_impairment_entries

    claim=_FIRST_NOTICE.search(section)
    quote=_NOTICE_QUOTE.search(section) if canonical else None
    if not claim and not quote:
        return section
    raw=(claim or quote)[0]
    total=_NOTICE_TOTAL.search(raw)
    labels=[re.search(label+rf'\s*({NUMBER})元',raw) for label in _LOSS_LABELS]
    parent=re.search(r'(?:归母净利润减少)(?:约)?('+NUMBER+r')元',raw)
    if not total or not all(labels) or (claim and not parent):
        return section
    expected=Decimal((total['amount'] or total['prior']).replace(',',''))
    agreed=set()
    for source in sources:
        entries=issuer_impairment_entries(target,[source],{},as_of)
        for entry in entries:
            fact=entry['fact_record']
            sid=fact['evidence_id']
            if indexed_ids is not None and sid not in indexed_ids:
                continue
            if expected!=fact['loss_amount'] or (parent and Decimal(parent[1].replace(',',''))!=fact['parent_profit_decrease']):
                continue
            for page in document_pages(source):
                flat=folded(page['text'])
                meeting=re.search(rf'于({DAY})召开[^。]{{1,120}}审议通过了[^。]{{0,35}}计提资产减值准备的议案',flat)
                if not meeting or (claim and meeting[1]!=claim['meeting']) or not all(
                    (native:=re.search(label+rf'({NUMBER})',flat))
                    and Decimal(native[1].replace(',',''))==Decimal(value[1].replace(',',''))
                    for label,value in zip(_LOSS_LABELS,labels)
                ):
                    continue
                tag=f'[{sid}]'
                components='、'.join(label+value[1]+'元' for label,value in zip(_LOSS_LABELS,labels))
                agreed.add(f'董事会于{meeting[1]}审议通过计提资产减值准备议案（公告 PDF 第 {page["page"]} 页）。{tag}'
                           +fact['fact']+tag+f'主要项目包括{components}（公告 PDF 第 {page["page"]} 页）。{tag}'
                           '核对逐项形成原因和可回收金额，需查看对应账龄、验收及投资估值资料。')
    if len(agreed)!=1:
        return section
    projected=agreed.pop()
    if canonical and projected not in canonical:
        return section
    match=claim or quote
    return section[:match.start()]+projected+section[match.end():]


def _view(page):
    view=OriginalTextView(page['text'])
    positions=[i for i,c in enumerate(view.text) if not c.isspace()]
    flat=''.join(view.text[i] for i in positions)
    def quote(start,end):return view.quote(positions[start],positions[end-1]+1) if start<end else ''
    return flat,quote


def _day(value):
    m=re.fullmatch(r'(20\d{2})年(\d{1,2})月(\d{1,2})日',value)
    if not m:return ''
    try:return date(*(int(x) for x in m.groups())).isoformat()
    except ValueError:return ''


def _audit_addressee(flat,target):
    if not target:return False
    return bool(re.search(r'独立(?:注册公众)?会计师(?:事务所)?报告|独立核数师报告',flat[:350])
        and re.search(r'致'+re.escape(match_compact(target))+r'(?:董事会|全体股东|股东)',flat[:650].casefold()))


def combined_control_rows(pages,target,base):
    records=[]
    for page in pages:
        flat,quote=_view(page)
        if not _audit_addressee(flat,target):continue
        heading=re.search(r'关于财务报表及财务报告内部控制之意见',flat)
        if not heading:continue
        end=re.search(r'形成审计意见的基础|财务报告内部控制的定义',flat[heading.end():])
        stop=heading.end()+end.start() if end else min(len(flat),heading.end()+2200)
        for m in re.finditer(r'我们认为[^。]{5,650}。',flat[heading.end():stop]):
            text=m[0]
            if '财务报告内部控制' not in text:continue
            state=('ineffective' if re.search(r'未能?在所有重大方面保持有效|财务报告内部控制无效',text)
                else 'qualified' if re.search(r'除.{1,120}外.{1,120}有效',text)
                else 'effective' if '在所有重大方面保持了有效的财务报告内部控制' in text else None)
            dt=re.search(r'于('+DAY+r')',text)
            if not state or not dt or not _day(dt[1]):continue
            original=quote(heading.end()+m.start(),heading.end()+m.end())
            records.append({**base,'kind':'internal_control_opinion','cutoff':_day(dt[1]),'state':state,
                'page':page['page'],'period':_day(dt[1])+'财务报告内控','fact':original,'evidence_quote':original,
                'opinion_format':'combined_auditor_report','mode':'年报所载内控审计意见；不扩展为全部非财务控制或团队能力评价'})
    return records


def standalone_control_rows(pages,target,base):
    """Bind an independent control opinion to its dated audit engagement."""
    if not target or not pages:
        return []
    # Without physical pages, the preserved text is one block and no page is
    # asserted. With physical pages, keep the opinion's own native page.
    name=re.escape(match_compact(target))
    cover,_=_view(pages[0])
    if not re.search(name+r'.{0,20}内部控制审计报告',cover[:220]):
        return []
    scope=None
    records=[]
    for page in pages[:4]:
        flat,quote=_view(page)
        scope=scope or re.search(
            name+r'(?:全体股东|董事会)[：:].{0,150}我们审计了'+name+
            r'(?:[（(]以下简称[“"]?(?P<alias>[^（）()“”"]{2,32})[”"]?[）)])?'
            r'(?:于)?(?P<date>'+DAY+r')(?:的)?财务报告内部控制的有效性。',flat)
        if not scope or not _day(scope['date']):
            continue
        heading=re.search(r'四[、.]财务报告内部控制审计意见',flat)
        if not heading:
            continue
        entity = f'(?:{name}|{re.escape(scope["alias"])})' if scope['alias'] else name
        opinion=re.match(r'我们认为[，,：:]?'+entity+r'[^。]{5,400}。',flat[heading.end():])
        if not opinion:
            continue
        text=opinion[0]
        state=('ineffective' if re.search(r'未能?在所有重大方面保持有效|财务报告内部控制无效',text)
               else 'qualified' if re.search(r'除.{1,100}外.{1,100}有效',text)
               else 'effective' if '在所有重大方面保持了有效的财务报告内部控制' in text else None)
        if not state:
            continue
        cutoff=_day(scope['date'])
        opinion_date=re.search(r'于('+DAY+r')',text)
        if opinion_date and _day(opinion_date[1])!=cutoff:
            continue
        original=quote(heading.end(),heading.end()+opinion.end())
        records.append({**base,'kind':'internal_control_opinion','cutoff':cutoff,'state':state,
            'page':page['page'],'period':cutoff+'财务报告内控','fact':original,'evidence_quote':original,
            'opinion_format':'standalone_auditor_report','mode':'独立内控审计原报告，意见限于财务报告内部控制。'})
    return records


def goodwill_impairment_rows(pages,target,base):
    rows=[];ordered=sorted(pages,key=lambda p:p['page']);views=[_view(p) for p in ordered]
    for i,page in enumerate(ordered):
        flat,quote=views[i]
        heading=re.search(r'关于[^。]{0,35}商誉减值评估',flat)
        if not heading:continue
        preceding=range(max(0,i-2),i+1)
        owner=next((j for j in preceding if _audit_addressee(views[j][0],target)
                   and all(ordered[k+1]['page']==ordered[k]['page']+1 for k in range(j,i))),None)
        if owner is None:continue
        scope=('审计报告原定义的公司及子公司合并范围' if '及其子公司' in views[owner][0][:900]
               else '审计报告原定义的目标主体范围')
        pattern=(r'截至(?P<date>'+DAY+r')止年度(?:本公司|本集团|贵公司)'
                 r'(?:确认|销录|录得|计提)(?:了)?(?:商誉)?减值(?:亏损|损失)(?:为)?'
                 r'(?P<currency>人民币|港元|美元)(?P<value>'+NUMBER+r')(?P<unit>百万元|千元|万元|亿元|元)[。；]')
        for m in re.finditer(pattern,flat[heading.end():]):
            dt=_day(m['date'])
            if not dt or Decimal(m['value'].replace(',',''))<=0:continue
            original=quote(heading.end()+m.start(),heading.end()+m.end())
            rows.append({**base,'kind':'goodwill_impairment_loss','stream':'战略布局','entity':target,
                'period':dt+'止年度','as_of':dt,'cutoff':dt,'page':page['page'],
                'value':m['value'],'currency':m['currency'],'unit':m['unit'],
                'statement_scope':scope,
                'fact':original,'evidence_quote':original,'audit_heading':quote(heading.start(),heading.end()),
                'mode':scope+'；审计报告关键事项列示的已确认年度商誉减值；非全部商誉余额、非现金付款',
                'stage_note':'该损失已包含在原财务报表，不再从已披露利润中重复扣减；不直接推断集团全部商誉已减值或流动性违约。'})
    return rows
