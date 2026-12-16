"""Reconcile a board proposal with the issuer's recorded shareholder vote."""
from datetime import date
from decimal import Decimal
import re
from urllib.parse import urlparse

from .company_evidence import document_pages, source_body
from .company_governance import cited_evidence_ids, get
from .company_history import _issuer_hosts
from .company_management import issuer
from .company_risk_register import source_anchor


_DAY=r'(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日'
_AUDIT_RENEWAL = r'续聘会计师事务所'
_DIRECTOR_TYPES = r'确认公司董事类型'
_AGENDAS=(
    _AUDIT_RENEWAL,
    r'取消(?:公司)?监事会并修订[^。]{0,140}章程',
    r'境外公开发行股票[（(]H股[）)]并在香港联合交易所有限公司主板上市',
    _DIRECTOR_TYPES,
)
_PENDING=re.compile(r'目前[，,]?\s*(?:该|本)(?:议案|事项)尚需提交股东(?:大会|会)审议')
_AUDIT_PENDING = re.compile(
    r'(?P<decision>(?P<year>20\d{2})年(?P<month>\d{1,2})月董事会审议了续聘议案)'
    r'，公告载明将提交年度股东会(?P<locator>（PDF 第 [\d–—、 ]+ 页）)。'
    r'(?P<cite>\[(?P<eid>E-[A-F0-9]{12})\])'
)
_TRAILING_REFS=re.compile(r'\s*(?:\[E-[A-F0-9]{12}\]\s*)*(?:[。．]\s*)?(?:\[E-[A-F0-9]{12}\]\s*)*')
_VOTE=re.compile(r'议案名称\s*[：:]\s*([^\n]{0,220}?)\s*审议结果\s*[：:]\s*(不通过|未通过|通过)')
_HISTORICAL_DIRECTORS=re.compile(
    r'(?m)^根据(?P<entity>[^\n，]{4,65})董事会于(?P<posted>20\d{2}年\d{1,2}月\d{1,2}日)发布的'
    r'《(?P<title>第[^》]{2,32}次会议决议公告)》，公司就发行H股并上市事宜确认了董事类型及组成成员。'
    r'该议案尚需提交股东大会审议，且部分安排以修订后的《公司章程》经股东会审议通过为前提。'
    r'(?P<roster>\n\n具体岗位配置如下：\n(?:\*[^\n]+\n)+)\n上述人员构成自本次发行H股并上市之日起生效。'
)
_HOLDING_COLUMNS = re.compile(
    r'(?m)^此外，(?P<first>[^（\n]+)（简称“[^”\n]+”）的直接持股比例为(?P<a>[\d.]+)%，'
    r'间接持股比例为(?P<b>[\d.]+)%（注：原文表格列示为直接[\d.]+、间接[\d.]+，通常合计超过100%[^\n]+?），'
    r'(?P<second>[^（\n]+)（简称“[^”\n]+”）的直接持股比例为(?P<c>[\d.]+)%，间接持股比例为(?P<d>[\d.]+)%。'
    r'这些数据显示母公司[^\n]+?少数股东权益[^\n]+。$'
)
_UNLOCATED_INTERIM_HOLDERS = re.compile(
    r'(?P<year>20\d{2})年半年报未提供完整前十大股东明细对比，故主要依赖年报及最新公告数据。'
)
_MIXED_HOLDER_ROW = re.compile(
    r'(?m)^\|\s*\*\*主要股东结构\*\*\s*\|[^|\n]+\|\s*(?P<year>20\d{2})年年度报告期末数据'
    r'(?:<br>部分数据参考[^|\n]+)?\s*\|[^|\n]+\|[ \t]*$'
)
_ANNUAL_HOLDER_ROW = re.compile(
    r'(?P<name>[^,|]+?)\s+(?:-?[\d,]+\s+)?(?P<shares>\d[\d,]*)\s+(?P<ratio>\d{1,3}\.\d{2})\s+'
    r'(?:[\d,]+\s+)?(?P<state>质押|冻结|标记|无)(?:\s+(?P<affected>[\d,]+))?\s+'
    r'(?:境\s*内\s*)?(?:非\s*)?(?:国\s*有\s*法\s*人|自\s*然\s*人|其他)'
)
_TREASURY_SHARE_INFERENCE = re.compile(
    r'(?m)^(?P<label>\d+\. \*\*库存股影响\*\*：)[^\n]*?截至(?P<year>20\d{2})年6月30日，'
    r'库存股期末余额为(?P<closing>[\d,]+)元，本期因回购增加(?P<added>[\d,]+)元，'
    r'因出售减少(?P<disposed>[\d,]+)元。[^\n]*?实际流通股本可能低于注册股本\s*。$'
)
_RELATED_NOTICE_PUBLICATION = re.compile(
    rf'(?m)^根据(?P<publisher>[^，。\n]{{5,75}}?)(?P<posted>{_DAY})发布的'
    r'《(?P<title>关于预计20\d{2}年度日常关联交易的公告)》，(?P<body>[^\n]+?)\[(?P<eid>E-[0-9A-F]{12})\]$'
)
_RELATED_CONTROL_RECAP = re.compile(
    r'(?m)^在股权与治理结构方面，上述公告披露(?P<entity>[^\n，：]+)的主要股东构成为：'
    r'(?P<first>[^，。]+)持股(?P<a>[\d.]+)%，(?P<second>[^，。]+)持股(?P<b>[\d.]+)%（注：公告注明此为持股5%以上主要股东）。'
    r'公告明确指出[^\n]+?董事会审议关联交易时回避表决[^\n]+?此外，公告还列示了[^\n]+?'
    r'如(?P<one>[^（\n]+)（[^）\n]+持股(?P<c>[\d.]+)%）、(?P<two>[^（\n]+)（[^）\n]+持股(?P<d>[\d.]+)%）'
    r'和(?P<three>[^（\n]+)（[^）\n]+持股(?P<e>[\d.]+)%），进一步印证了其作为集团核心主体的治理底盘和控制力。'
    r'(?:\[(?P<eid>E-[0-9A-F]{12})\])?$'
)


def project_related_party_control_roles(section,target,sources,as_of,*,indexed_ids=None,review_ids=()):
    """Bind investee stakes and recusal to the entities named in the related party's notice."""
    from .company_source_review import evidence_id
    from .company_text import match_compact

    block=_RELATED_CONTROL_RECAP.search(section)
    if not block or block['entity']!=target:
        return section
    cited={block['eid']} if block['eid'] else set(review_ids)
    witnesses=set()
    for source in sources:
        sid=evidence_id(source)
        if sid not in cited or (indexed_ids is not None and sid not in indexed_ids):
            continue
        host=(urlparse(str(get(source,'url') or '')).hostname or '').lower()
        if not any(host==base or host.endswith('.'+base) for base in ('cninfo.com.cn','sse.com.cn','szse.cn')):
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover=pages.get(1,'')
        publisher=re.search(r'(?P<name>[^。]{5,70}?股份有限公司)关于预计20\d{2}年度日常关联交易的公告',cover)
        recusal=re.search(r'关联董事(?P<names>[^。]{2,50})已回避表决',cover)
        signed=[d for raw in pages.values() if (d:=_day(re.search(r'董事会'+_DAY+r'$',raw))) and (not as_of or d.isoformat()<=as_of)]
        if not publisher or not recusal or '王文京' not in recusal['names'] or len(set(signed))!=1:
            continue
        name=re.sub(r'^.*?公告编号[:：]\d{4}-\d+','',publisher['name'])
        owners=(match_compact(block['first'])+'持股'+block['a']+'%，'+match_compact(block['second'])+'持股'+block['b']+'%')
        context=r'公司名称'+re.escape(match_compact(target))+r'[^。]{0,250}?股东构成'+re.escape(owners)
        anchors=[p for p,raw in pages.items() if p+1 in pages and re.search(context,raw+pages[p+1])
                 and '与公司的关联关系该关联人系公司控股股东' in pages[p+1]]
        stakes=[]
        for field,ratio in zip(('one','two','three'),('c','d','e')):
            row=(r'公司名称'+re.escape(match_compact(block[field]))+r'[^。]{0,240}?股东构成'
                 +re.escape(match_compact(target)+'持股'+block[ratio]+'%'))
            stakes.append([p for p,raw in pages.items() if re.search(row,raw)])
        if len(anchors)==1 and all(len(p)==1 for p in stakes):
            witnesses.add((sid,name,recusal['names'],anchors[0],tuple(p[0] for p in stakes)))
    if len(witnesses)!=1:
        return section
    sid,publisher,recusal,owners_page,stakes=witnesses.pop()
    entities='、'.join(f'{block[key]}{block[ratio]}%' for key,ratio in zip(('one','two','three'),('c','d','e')))
    locations='、'.join(str(p) for p in sorted(set(stakes)))
    revised=(f'{publisher}在关联交易公告中将{target}列为本公司的控股股东。'
             f'公告列示{block["first"]}持有用友网络{block["a"]}%、{block["second"]}持有{block["b"]}%'
             f'（公告 PDF 第 {owners_page}、{owners_page+1} 页）。[{sid}]'
             f'该公告另列用友网络对{entities}的持股比例（公告 PDF 第 {locations} 页）。[{sid}]'
             f'{publisher}的关联董事{recusal}回避表决的是发布方的关联交易议案（公告 PDF 第 1 页）。[{sid}]')
    return section[:block.start()]+revised+section[block.end():]


def verified_related_control_roles(section,finding,target,sources,indexed_ids,as_of):
    old=finding['text'].strip()
    revised=project_related_party_control_roles(old,target,sources,as_of,indexed_ids=indexed_ids,
                                                review_ids=finding.get('evidence_ids',()))
    return revised!=old and revised in section


_RELATED_TRADE_SCOPE=re.compile(
    r'(?m)^关于日常经营中的关联方资金往来性质，根据相关公开资料（注：来源主体标注为[^。\n]+），'
    r'公司预计的日常关联交易主要包括[^。\n]+。交易价格遵循公允定价原则，参照市场价格协商确定。'
    r'(?:预计交易及其定价原则属于该材料披露主体的口径。实际发生及结算须查合同与流水。'
    r'\[E-[0-9A-F]{12}\]|此类描述表明公司[^\n]+?本次提供的已核证据片段未包含[^。\n]+。)')
_GROUP_TRADE_SCOPE=re.compile(
    r'公司与关联方之间存在日常经营性关联交易，如向(?P<publisher>[^，。\n]+股份有限公司)销售产品及提供服务等，'
    r'均遵循市场化原则并履行相应审议程序。(?:\[E-[0-9A-F]{12}\])*')
_TABLE_CURRENCY=r'单位[:：]元币种[:：]人民币'
_ROW_MONEY=r'\d{1,3}(?:,\d{3})*\.\d{2}'
_PRIOR_TRADE_INFERENCE=re.compile(
    rf'但关联方(?P<alias>[^。\n]{{2,12}}?)(?P<year>20\d{{2}})年实际采购金额远低于预计'
    rf'（(?P<actual>{_ROW_MONEY})万元\s+vs\s+(?P<estimate>{_ROW_MONEY})万元），'
    r'原因归结为“采购需求延期”，折射出下游需求疲软。')


def _related_trade_originals(target,sources,as_of,indexed_ids):
    from .company_source_review import evidence_id
    from .company_text import match_compact

    for source in sources:
        sid=evidence_id(source)
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        url=str(get(source,'url') or '')
        link=urlparse(url)
        if link.hostname not in {'static.cninfo.com.cn','dataclouds.cninfo.com.cn','www.sse.com.cn','www.szse.cn'}:
            continue
        meta=get(source,'source_metadata',{}) or {}
        if (source_body(source)[1]=='discovery_summary' or not as_of
                or meta.get('entity_validation') in {'rejected','ambiguous'}):
            continue
        published=re.search(r'/(20\d{2})-?(\d{2})-?(\d{2})/',link.path)
        if not published or '-'.join(published.groups())>as_of:
            continue
        pages={p['page']:p['text'] for p in document_pages(source) if not p.get('native_text_issue')}
        cover=match_compact(pages.get(1,''))
        code=re.search(r'(?:证券|公司)代码[:：](\d{6})(?:证券|公司)简称[:：]',cover)
        if not code:
            continue
        owner=match_compact(target)
        notice=re.search(r'([^。\n]{5,80}?股份有限公司)关于预计(20\d{2})年度日常关联交易的公告',cover)
        if notice:
            pages={n:match_compact(raw) for n,raw in pages.items()}
            publisher=re.sub(r'^.*?公告编号[:：]\d{4}-\d+','',notice[1])
            signed={d for raw in pages.values() if (d:=_day(re.search(r'董事会'+_DAY+r'$',raw)))}
            table=pages.get(2,'')
            purchase=re.search(r'向关联人购买产品、接受关联人提供的劳务或服务'+re.escape(owner)+rf'({_ROW_MONEY})',table)
            sale=re.search(r'向关联人销售产品、提供服务'+re.escape(owner)+rf'({_ROW_MONEY})',table)
            relation=pages.get(3,'')+pages.get(4,'')
            if (purchase and sale and len(signed)==1 and next(iter(signed)).isoformat()<=as_of
                and '本次日常关联交易预计金额和类别' in table and '单位:万元' in table.replace('：',':') and re.search(
                r'公司名称'+re.escape(owner)+r'.{1,1500}?与公司的关联关系该关联人系公司控股股东',relation
            )):
                yield ('notice',sid,code[1],publisher,notice[2],(purchase[1],sale[1]),2)
                before=int(notice[2])-1
                previous=pages.get(3,'').partition(f'{before}年日常关联交易的预计和执行情况')[2]
                alias=re.search(r'证券简称[:：]([^。]{2,12})公告编号',cover)
                buy=re.search(r'向关联人购买产品、接受关联人提供的劳务或服务'+re.escape(owner)+
                    rf'({_ROW_MONEY})({_ROW_MONEY})采购需求延期',previous)
                sell=re.search(r'向关联人销售产品、提供服务'+re.escape(owner)+
                    rf'({_ROW_MONEY})({_ROW_MONEY})采购需求延期',previous)
                if alias and buy and sell and '单位:万元' in previous.replace('：',':'):
                    yield ('prior_execution',sid,alias[1],publisher,str(before),(*buy.groups(),*sell.groups()),3)
        interim=re.search(r'([^。\d]{5,80}?股份有限公司)(20\d{2})年半年度报告',cover)
        if not interim or not re.search(r'(?:本|该)半年度报告未经审计',match_compact(pages.get(2,''))):
            continue
        glossary='\n'.join(raw for n,raw in pages.items() if n<=5)
        labels=re.findall(r'([^\n、\s]{2,12})、控股股东\s*指\s*'+re.escape(target),glossary)
        if len(set(labels))!=1:
            continue
        alias=re.escape(labels[0])
        for n,raw in pages.items():
            if '采购商品' not in raw or '出售商品' not in raw:
                continue
            if not re.search(r'本公司的母公司为'+alias+r'[,，]',match_compact(pages.get(n-1,''))):
                continue
            table=match_compact(raw)
            buy=re.search(
                r'采购商品/接受劳务情况表[^。]{1,150}?'+_TABLE_CURRENCY+
                r'关联方关联交易内容本期发生额获批的交易额度[（(]如适用[）)]是否超过交易额度[（(]如适用[）)]上期发生额'
                +alias+rf'采购软件与服务({_ROW_MONEY})({_ROW_MONEY})(?:是|否)({_ROW_MONEY})',table)
            sell=re.search(r'出售商品/提供劳务情况表[^。]{1,150}?'+_TABLE_CURRENCY+
                r'关联方关联交易内容本期发生额上期发生额'+alias+rf'提供服务({_ROW_MONEY})({_ROW_MONEY})',table)
            if buy and sell:
                yield ('interim',sid,code[1],interim[1],interim[2],(*buy.groups(),*sell.groups()),n)


_DUPLICATE_TRADE_SUBJECT = re.compile(
    r'(?m)^在关联方认定方面，(?P<issuer>[^\n，]{5,60}?股份有限公司)被[^\n（]{2,14}'
    r'（目标公司的另一主体或相关方，此处依据证据语境[^\n。]+）认定为控股股东。'
    r'具体而言，在涉及[^\n。]+预计公告中，(?P=issuer)被列为“公司控股股东”，'
    r'双方存在向关联人购买产品、接受劳务或服务以及向关联人销售产品、提供服务等交易安排。'
    r'这表明(?P=issuer)在特定业务体系中处于控股地位，其治理底盘通过股权控制及关联交易网络得以体现。'
    r'\[(?P<source>E-[0-9A-F]{12})\]\n\n'
)


def _remove_duplicate_related_trade_subject(section,target,sources,as_of,indexed_ids):
    duplicate=_DUPLICATE_TRADE_SUBJECT.search(section)
    if not duplicate or duplicate['issuer']!=target:
        return section
    witnesses=[row for row in _related_trade_originals(target,sources,as_of,indexed_ids)
               if row[0]=='notice' and row[1]==duplicate['source']]
    if len(witnesses)!=1:
        return section
    _,src,_,publisher,year,_,_=witnesses[0]
    relationship=f'{publisher}在关联交易公告中将{target}列为本公司的控股股东。'
    actual=f'{publisher}在{year}年半年报中分别披露向{target}采购软件与服务及向其提供服务'
    before=section[:duplicate.start()]
    if relationship not in before or actual not in before or f'[{src}]' not in before:
        return section
    return before+section[duplicate.end():]


def verified_duplicate_related_trade_subject(section,finding,target,sources,indexed_ids,as_of):
    """Recheck that an archived duplicate can be removed without losing its source-backed facts."""
    ids=finding.get('evidence_ids') or []
    if len(ids)!=1 or ids[0] not in indexed_ids:
        return False
    before=section.rstrip()+'\n\n'
    old=finding['text'].strip()+f'[{ids[0]}]\n\n'
    return _remove_duplicate_related_trade_subject(before+old,target,sources,as_of,indexed_ids)==before


def project_related_trade_execution(section,number,target,sources,as_of,*,indexed_ids=None,review_ids=()):
    """Separate the publication subject, direction, annual plan and actual interim activity."""
    match=(_GROUP_TRADE_SCOPE if number==2 else _RELATED_TRADE_SCOPE).search(section)
    if not match:
        return (_remove_duplicate_related_trade_subject(section,target,sources,as_of,indexed_ids)
                if number==2 else section)
    refs=cited_evidence_ids(match[0]) or review_ids
    if not refs:
        return section
    originals=set(_related_trade_originals(target,sources,as_of,indexed_ids))
    pairs={(a,b) for a in originals for b in originals
           if a[0]=='notice' and a[1] in refs and b[0]=='interim' and a[2:5]==b[2:5]
           and (number!=2 or a[3]==match['publisher'])
           and Decimal(a[5][0].replace(',',''))*10_000==Decimal(b[5][1].replace(',',''))}
    if len(pairs)!=1:
        return section
    notice,interim=pairs.pop()
    _,nid,_,publisher,year,(buy_plan,sell_plan),np=notice
    _,iid,_,_,_,(bought,_,prior_buy,sold,prior_sell),ip=interim
    if number==2:
        rendered=(f'{publisher}在{year}年半年报中分别披露向{target}采购软件与服务及向其提供服务'
                  f'（半年报 PDF 第 {ip} 页）。[{iid}]预计额度和实际发生额见第10章。')
        rendered+=''.join(f'[{eid}]' for eid in refs if eid!=nid)
    else:
        rendered=(
            f'{publisher}披露了{year}年日常关联交易预计，以下金额按该公司交易方向列示'
            f'（预计公告 PDF 第 {np} 页）。[{nid}]'
            f'{year}年上半年实际发生额及上年同期比较数来自该公司未经审计的半年报'
            f'（半年报 PDF 第 {ip} 页）。[{iid}]\n\n'
            f'| {publisher}与{target}的交易方向 | {year}年度预计（万元） | {year}年上半年发生额（元） | 上年同期发生额（元） |\n'
            '| --- | ---: | ---: | ---: |\n'
            f'| 向{target}采购 | {buy_plan} | {bought} | {prior_buy} |\n'
            f'| 向{target}销售或提供服务 | {sell_plan} | {sold} | {prior_sell} |\n\n'
            '年度预计按采购产品或接受劳务、销售产品或提供服务列示。半年报发生额分别对应采购软件与服务、提供服务。'
            '上述金额为披露方口径。'
            f'核对实际结算和对{target}合并报表的影响，需查看合同、对账单及合并抵销资料。')
    suffix=section[match.end():]
    if number==10 and suffix and not suffix.startswith('\n'):
        suffix='\n\n'+suffix
    revised=section[:match.start()]+rendered+suffix
    return (_remove_duplicate_related_trade_subject(revised,target,sources,as_of,indexed_ids)
            if number==2 else revised)


def project_prior_related_trade_direction(section,target,sources,as_of,*,indexed_ids=None):
    claim=_PRIOR_TRADE_INFERENCE.search(section)
    if not claim:
        return section
    matches=[row for row in _related_trade_originals(target,sources,as_of,indexed_ids)
             if row[0]=='prior_execution' and row[2]==claim['alias'] and row[4]==claim['year']
             and row[5][2:]==(claim['estimate'],claim['actual'])]
    if len(matches)!=1:
        return section
    _,fid,_,publisher,year,(planned_purchase,actual_purchase,planned_sale,actual_sale),page=matches[0]
    replacement=(
        f'{publisher}列示，{year}年向{target}采购产品或接受服务预计{planned_purchase}万元、实际{actual_purchase}万元，'
        f'向其销售产品或提供服务预计{planned_sale}万元、实际{actual_sale}万元。'
        f'公告列示的差额原因为采购需求延期（关联交易公告 PDF 第 {page} 页）。[{fid}]')
    return section[:claim.start()]+replacement+section[claim.end():]


def _distinct_filing_witness(witnesses,sources):
    """Allow mirrors only when they supplied the same period and physical pages."""
    from .company_source_review import evidence_id

    if len({(year,*pages) for year,_,*pages in witnesses})!=1:
        return None
    official={evidence_id(s) for s in sources
              if (urlparse(str(get(s,'url') or '')).hostname or '').lower()=='static.cninfo.com.cn'}
    return min(witnesses,key=lambda row:(row[1] not in official,row[1]))


def _interim_filing_sources(sources,year):
    # A copied or cross-linked interim report can adopt the wrong record's title
    # or text. For the same-year disclosure bind the archive date as well.
    return [source for source in sources if f'/{year}-' in urlparse(str(get(source,'url') or '')).path]


_COMMITTEE_ACTIVITY_GAP = (
    '然而，现有证据仅证实了上述委员会的**制度性设立**，未提供各委员会实际运作频率、具体决议内容或独立性的执行细节，'
    '因此无法仅凭章程条款认定其实际治理效能已完全落地。'
)


_COMMITTEE_TRANSITION_MENTION = re.compile(
    r'(?P<day>20\d{2}-\d{2}-\d{2})董事会另行通过取消关联交易控制委员会，'
    r'其工作及职责纳入独立董事专门会议（董事会决议 PDF 第 (?P<page>\d+) 页）。'
    r'\[(?P<source>E-[A-F0-9]{12})\]'
)


def project_historical_committee_reference(section,target,sources,cutoff='',*,indexed_ids=None):
    """Date the earlier committee list and preserve who sets the committee procedures."""
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
    from .company_text import match_compact

    committee_list = '下设' + _CHARTER_COMMITTEE_NAMES + '、关联交易控制委员会等专门委员会'
    misattributed = re.compile(r'(?<![仍未曾])(?:曾)?' + re.escape(committee_list + '，协助行使职权并制定实施细则。'))
    if misattributed.search(section):
        official_rule = '董事会设立' + _CHARTER_COMMITTEE_NAMES + '、关联交易控制委员会等专门委员会，'
        official_rule += '协助董事会行使其职权。' + _CHARTER_COMMITTEE_RULE
        for sid, pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
            for page, raw in pages.items():
                if official_rule in raw:
                    corrected = (
                        f'曾{committee_list}，协助董事会行使职权。各委员会的实施细则由董事会另行制定'
                        f'（募集说明书 PDF 第 {page} 页）。[{sid}]'
                    )
                    section = misattributed.sub(corrected, section)
                    break
            if not misattributed.search(section):
                break

    old='并设立战略与可持续发展、审计、提名、薪酬与考核、关联交易控制等专门委员会协助履职。'
    if old not in section:
        return section
    mention=_COMMITTEE_TRANSITION_MENTION.search(section)
    if not mention:
        return section
    try:
        when=date.fromisoformat(mention['day'])
    except ValueError:
        return section
    day=f'{when.year}年{when.month}月{when.day}日'
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid!=mention['source']:
            continue
        cover=match_compact(pages[1])
        body=match_compact(pages.get(int(mention['page']),''))
        if (match_compact(target) in cover and day in cover and '次会议决议公告' in cover
                and '董事会同意取消关联交易控制委员会' in body
                and '相关工作及职责纳入独立董事专门会议' in body):
            revised=('。该期募集说明书将战略与可持续发展、审计、提名、薪酬与考核及关联交易控制列为董事会专门委员会。'
                     f'{day}的委员会调整见本章“组织架构合理性”。')
            return section.replace('，'+old,revised,1)
    return section


def verified_historical_committee_reference(section,finding,target,sources,indexed_ids,cutoff=''):
    mention=_COMMITTEE_TRANSITION_MENTION.search(section)
    if not mention or mention['source'] not in indexed_ids:
        return False
    old=str(finding.get('text') or '').strip()
    context='\n\n'+mention[0]
    revised=project_historical_committee_reference(old+context,target,sources,cutoff,indexed_ids=indexed_ids).removesuffix(context)
    return revised!=old and revised in section


def project_board_committee_activity(section,target,sources,cutoff='',*,indexed_ids=None):
    """Use the annual report's meeting schedule to check actual committee activity."""
    from .company_growth_review import _exchange_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    if _COMMITTEE_ACTIVITY_GAP not in section:
        return section
    disclosure=re.search(re.escape(target)+r'(?P<year>20\d{2})年年度报告摘要及公司章程',section)
    if not disclosure:
        return section
    year=disclosure['year']
    material={}
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(target+year+'年年度报告') not in match_compact(pages[1]):
            continue
        totals=[]
        rows={}
        for page,text in sorted(pages.items()):
            body=''.join(text.split())
            total=re.search(r'报告期内，公司共召开了\d+次董事会和(?P<count>\d+)次董事会专门委员会会议',body)
            if total:
                totals.append((page,int(total['count'])))
            for row in re.finditer(
                    r'报告期内(?P<name>[\u4e00-\u9fff]{2,24}委员会)召开(?P<count>\d+)次会议'
                    r'召开日期会议内容重要意见和建议其他履行职责情况'
                    rf'{year}年\d{{1,2}}月\d{{1,2}}日(?:[（(]一[）)])?审议《(?P<topic>[^》]{{4,80}})》',body):
                name=row['name']
                count=int(row['count'])
                if name not in rows:
                    rows[name]=(count,re.sub(r'^公司(?:关于)?|的议案$', '', row['topic']),page)
        if len(totals)!=1 or not rows or sum(count for count,_,_ in rows.values())!=totals[0][1]:
            continue
        material[sid]=(totals[0],rows)
    shapes={(total,tuple(rows.items())) for total,rows in material.values()}
    if len(shapes)!=1:
        return section
    preferred={evidence_id(item) for item in sources
               if urlparse(str(get(item,'url') or '')).hostname=='static.cninfo.com.cn'}
    sid=min(material,key=lambda key:(key not in preferred,key))
    (total_page,total),rows=material[sid]
    replacement=(f'{year}年年报列示董事会专门委员会全年开会{total}次（PDF 第 {total_page} 页）。[{sid}]'
                 '各委员会会议次数与披露的议题如下。\n\n'
                 '| 委员会 | 全年会议次数 | 披露议题举例 | 原件 |\n| --- | ---: | --- | --- |\n'
                 +'\n'.join(f'| {name} | {count} | {topic} | PDF 第 {page} 页 [{sid}] |'
                             for name,(count,topic,page) in rows.items())
                 +'\n\n会议记录可核对公司披露的审议事项。评价独立性及意见采纳情况仍需结合相关表决与执行材料。')
    scope='这一制度安排符合上市公司治理准则对专业化分工的要求，旨在提升决策科学性与监督有效性。'
    legacy=scope+_COMMITTEE_ACTIVITY_GAP
    if legacy in section:
        return section.replace(legacy,replacement,1)
    return section.replace(_COMMITTEE_ACTIVITY_GAP,replacement,1)


def project_annual_ranked_holders(section,target,sources,as_of,*,indexed_ids=None):
    """Replace a mixed-period ranking with the issuer's same-period holder table."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_MIXED_HOLDER_ROW.search(section)
    if not claim:
        return section
    year=claim['year']
    witnesses={}
    for sid,pages in _exchange_pages(sources,as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(target+year+'年年度报告') not in match_compact(pages[1]):
            continue
        for page,raw in pages.items():
            heading, marker, first=raw.partition('前十名股东持股情况')
            if not marker or '截至报告期末前十名股东' not in heading or '单位：股' not in heading:
                continue
            columns=re.search(r'期末持股数\s*量\s*比例\(%\).*?态\s*数量',first,re.S)
            next_lines=pages.get(page+1,'').splitlines()
            if not columns or len(next_lines)<3 or target not in next_lines[0] or not re.fullmatch(r'\s*\d+\s*/\s*\d+\s*',next_lines[1]):
                continue
            first=first[columns.end():]
            second, separator, crosscheck='\n'.join(next_lines[2:]).partition('前十名无限售条件股东持股情况')
            if not separator:
                continue
            body=' '.join((first+' '+second).split())
            matches=list(_ANNUAL_HOLDER_ROW.finditer(body))
            if len(matches)!=10 or matches[0].start()!=0 or matches[-1].end()!=len(body):
                continue
            if any(body[a.end():b.start()].strip() for a,b in zip(matches,matches[1:])):
                continue
            rows=tuple((''.join(row['name'].split()),row['shares'],row['ratio'],row['state'],row['affected'] or '—')
                       for row in matches)
            counts=[int(row[1].replace(',','')) for row in rows]
            lookup=match_compact(crosscheck)
            if counts!=sorted(counts,reverse=True) or any(
                match_compact(name)+shares+'人民币普通股'+shares not in lookup for name,shares,*_ in rows
            ):
                continue
            witnesses[(year,sid,page,page+1)]=rows
    witness=_distinct_filing_witness(witnesses,sources)
    if not witness or len(set(witnesses.values()))!=1:
        return section
    _,sid,first,last=witness
    ref=f'年报 PDF 第 {first}、{last} 页'
    revised=(f'| **主要股东结构** | 前十名股东及持股比例见下表 | {year}年末 | '
             f'{ref}[{sid}] |')
    end=section.find('\n\n',claim.end())
    if end<0:
        return section
    rows=witnesses[witness]
    table='\n'.join([
        f'**{year}年末前十名股东**（{ref}）。[{sid}]','',
        '| 排名 | 股东 | 期末持股（股） | 占总股本 | 质押、标记或冻结 | 涉及股数 |',
        '| ---: | --- | ---: | ---: | --- | ---: |',
        *(f'| {rank} | {name} | {count} | {ratio}% | {state} | {affected} |'
          for rank,(name,count,ratio,state,affected) in enumerate(rows,1)),
    ])
    return section[:claim.start()]+revised+section[claim.end():end]+'\n\n'+table+section[end:]


def project_registry_filing_footnotes(section, target, sources, cutoff='', *, indexed_ids=None):
    """Reproduce the issuer's capital unit and date the address and control disclosures."""
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
    from .company_text import match_compact

    capital=re.search(r'(?m)^(?P<label>\d+\. \*\*注册信息一致性\*\*：)上述核心注册信息主要源自《20\d{2}[^》]+募集说明书》'
        r'中“发行人基本情况”章节，[^\n]+?募集说明书中以“元”为单位表述为(?P<amount>\d[\d,]*)元，'
        r'与年报摘要中的“万元”单位表述一致。$',section)
    address=re.search(r'(?m)^(?P<label>\d+\. \*\*地址变更细节\*\*：)根据(?P<year>20\d{2})年半年度报告，'
        r'公司当前注册地址与办公地址均为“(?P<current>[^”\n]+)”，历史地址曾为“(?P<previous>[^”\n]+)”。'
        r'在(?P=year)年上半年报告期内，公司基本情况（含注册地址）未发生新的变更。$',section)
    control=re.search(r'(?m)^(?P<label>\d+\. \*\*股权与控制权稳定性\*\*：)根据《(?P<year>20\d{2})年年度报告》，'
        r'公司明确声明“报告期内公司控制权发生变更的情况说明：□适用 √不适用”，且“报告期内，公司股份总数及股本结构未发生变化。”'
        r'表明在报告期间内，公司的实际控制关系保持稳定，未发生导致控制权转移的重大股权变动或增减资行为。$',section)
    if not (capital or address or control):
        return section
    edits=[]
    if capital:
        annual_value=Decimal(capital['amount'].replace(',',''))/10000
        observations=set()
        for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
            for n,body in pages.items():
                amount=r'(\d[\d,]*(?:\.\d+)?)'
                values=re.search(r'注册资本[：:]'+amount+r'万元实缴资本[：:]'+amount+r'万元',body)
                if values and '发行人基本情况' in body and all(Decimal(v.replace(',',''))==annual_value for v in values.groups()):
                    observations.add((sid,n,values[1]))
        if len(observations)==1:
            sid,n,amount=observations.pop()
            edits.append((capital,f'{capital["label"]}募集说明书“发行人基本情况”列示注册资本和实缴资本均为{amount}万元'
                                  f'（PDF 第 {n} 页）。[{sid}]按原表单位换算，对应{capital["amount"]}元。'))
    for claim,report_kind in ((address,'半年度报告'),(control,'年度报告')):
        if not claim:
            continue
        year=claim['year']
        witnesses=set()
        for sid,raw_pages in _exchange_pages(sources,cutoff):
            if indexed_ids is not None and sid not in indexed_ids:
                continue
            pages={p:match_compact(t) for p,t in raw_pages.items()}
            if match_compact(target+year+'年'+report_kind) not in pages[1]:
                continue
            if claim is address:
                current,previous=map(match_compact,(address['current'],address['previous']))
                key='公司注册地址'+current+'公司注册地址的历史变更情况'+previous+'公司办公地址'+current
                for n,t in pages.items():
                    basic=t.partition('基本情况变更简介')[2].partition('信息披露及备置地点变更情况简介')[0]
                    if key in basic and '报告期内变更情况查询索引无' in basic:
                        witnesses.add((year,sid,n))
            else:
                capital_pages=[n for n,t in pages.items() if '股份变动情况表报告期内，公司股份总数及股本结构未发生变化。' in t]
                control_pages=[n for n,t in pages.items() if '报告期内公司控制权发生变更的情况说明□适用√不适用' in t]
                if len(capital_pages)==len(control_pages)==1:
                    witnesses.add((year,sid,capital_pages[0],control_pages[0]))
        result=_distinct_filing_witness(witnesses,sources)
        if not result:
            continue
        _,sid,*pages=result
        if claim is address:
            text=(f'{year}年半年报所列注册地址和办公地址均为{address["current"]}，'
                  f'历史注册地址为{address["previous"]}。基本情况项的报告期内变更查询索引列为“无”'
                  f'（PDF 第 {pages[0]} 页）。[{sid}]')
        else:
            text=(f'{year}年年报称当年股份总数及股本结构未发生变化（PDF 第 {pages[0]} 页）。[{sid}]'
                  f'当年控制权变更一栏勾选“不适用”（PDF 第 {pages[1]} 页）。[{sid}]')
        edits.append((claim,claim['label']+text))
    for claim,text in sorted(edits,key=lambda item:item[0].start(),reverse=True):
        section=section[:claim.start()]+text+section[claim.end():]
    return section


def project_interim_treasury_share_balance(section,target,sources,as_of,*,indexed_ids=None):
    """Keep a treasury-share carrying amount separate from issued and tradable shares."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_TREASURY_SHARE_INFERENCE.search(section)
    if not claim:
        return section
    year=claim['year']
    amounts=tuple(int(claim[key].replace(',','')) for key in ('added','disposed','closing'))
    witnesses={}
    for sid,pages in _exchange_pages(_interim_filing_sources(sources,year),as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(target+year+'年半年度报告') not in match_compact(pages[1]):
            continue
        for page,raw in pages.items():
            header=match_compact(raw)
            row=re.search(r'(?m)^\s*库存股[ \t]+([\d,]+)[ \t]+([\d,]+)[ \t]+([\d,]+)[ \t]+([\d,]+)\s*$',raw)
            if not row or not re.search(r'单位[:：]元币种[:：]人民币项目期初余额本期增加本期减少期末余额',header):
                continue
            opening,added,disposed,closing=(int(value.replace(',','')) for value in row.groups())
            if (added,disposed,closing)!=amounts or opening+added-disposed!=closing:
                continue
            shares=re.search(rf'截至{year}年6月30日[，,]本公司共发行股份([\d,]+)股[，,]每股价值人民币([\d.]+)元',
                             match_compact(pages.get(page-1,'')))
            if shares:
                witnesses[(year,sid,page)]=shares.groups()
    witness=_distinct_filing_witness(witnesses,sources)
    if not witness or len(set(witnesses.values()))!=1:
        return section
    _,sid,page=witness
    shares,par_value=witnesses[witness]
    added,disposed,closing=amounts
    revised=(f'{claim["label"]}{year}年6月30日发行股份为{shares}股，每股面值{par_value}元'
             f'（半年报 PDF 第 {page-1} 页）。[{sid}]同期库存股账面期末余额为{closing:,}元，'
             f'本期回购增加{added:,}元、出售减少{disposed:,}元（半年报 PDF 第 {page} 页）。[{sid}]'
             '核对实际可交易股份数量时，应采用同期间的股份性质和限售情况，库存股账面金额仅用于核对权益项目。')
    return section[:claim.start()]+revised+section[claim.end():]


def project_related_notice_signature(section,target,sources,as_of,*,indexed_ids=None):
    """Describe a related party's notice by its printed signing date."""
    from .company_source_review import evidence_id
    from .company_text import match_compact

    notice=_RELATED_NOTICE_PUBLICATION.search(section)
    if not notice or target not in notice['body']:
        return section
    candidates=set()
    publisher=match_compact(notice['publisher'])
    for source in sources:
        sid=evidence_id(source)
        if sid!=notice['eid'] or (indexed_ids is not None and sid not in indexed_ids):
            continue
        hostname=(urlparse(str(get(source,'url') or '')).hostname or '').lower()
        if not any(hostname==base or hostname.endswith('.'+base) for base in ('cninfo.com.cn','sse.com.cn','szse.cn')):
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover=pages.get(1,'')
        if publisher not in cover or match_compact(notice['title']) not in cover:
            continue
        for page,text in pages.items():
            signature=_day(re.search(re.escape(publisher)+r'董事会'+_DAY+r'$',text))
            if signature and (not as_of or signature.isoformat()<=as_of):
                candidates.add((signature,page))
    if len(candidates)!=1:
        return section
    (signature,page),=candidates
    rendered=(f'{notice["publisher"]}的《{notice["title"]}》署日为'
              f'{signature.year}年{signature.month}月{signature.day}日（公告 PDF 第 {page} 页）。[{notice["eid"]}]'
              +notice['body']+f'[{notice["eid"]}]')
    return section[:notice.start()]+rendered+section[notice.end():]


def project_interim_holder_disclosure(section,target,sources,as_of,*,indexed_ids=None):
    """Correct missing-table language only when the issuer's full table is available."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_UNLOCATED_INTERIM_HOLDERS.search(section)
    if not claim:
        return section
    locations=set()
    for sid,pages in _exchange_pages(_interim_filing_sources(sources,claim['year']),as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(target+claim['year']+'年半年度报告') not in match_compact(pages[1]):
            continue
        for page,raw in pages.items():
            if page+1 not in pages:
                continue
            first,second=match_compact(raw),match_compact(pages[page+1])
            if ('截至报告期末前十名股东' in first and '前十名股东持股情况' in first
                    and '期末持股数量' in first and '质押、标记或冻结情况' in first
                    and '前十名无限售条件股东持股情况' in second):
                locations.add((sid,page))
    witness=_distinct_filing_witness({(claim['year'],sid,page) for sid,page in locations},sources)
    if not witness:
        return section
    _,sid,page=witness
    revised=(f'{claim["year"]}年半年报列示期末前十名股东持股和质押、标记或冻结情况'
             f'（半年报 PDF 第 {page}、{page+1} 页）。[{sid}]比较时使用各份定期报告各自的期末数据。')
    return section[:claim.start()]+revised+section[claim.end():]


def project_subsidiary_holding_columns(section,target,sources,as_of,*,indexed_ids=None):
    """Use the original direct and indirect columns before interpreting ownership."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    block=_HOLDING_COLUMNS.search(section)
    if not block:
        return section
    context=section[max(0,block.start()-1250):block.start()]
    periods=set(re.findall(re.escape(target)+r'(20\d{2})年半年度报告披露的子公司权益结构',context))
    if len(periods)!=1:
        return section
    period=periods.pop()
    names=(block['first'],block['second'])
    pairs=[(block['a'],block['b']),(block['c'],block['d'])]
    witnesses=set()
    for sid,pages in _exchange_pages(_interim_filing_sources(sources,period),as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(target+period+'年半年度报告') not in match_compact(pages[1]):
            continue
        headers=[p for p,raw in pages.items() if '持股比例(%)取得方式直接间接' in match_compact(raw)]
        if not headers:
            continue
        local=[]
        for name,(direct,indirect) in zip(names,pairs):
            expression=(re.escape(match_compact(name))+r'\(以下简称[^)]{1,36}\)[^%]{1,105}?'
                        +re.escape(direct+indirect)+r'通过设立或投资等方式取得')
            local.append([p for p,raw in pages.items() if min(headers)<=p<=min(headers)+12
                          and re.search(expression,match_compact(raw))])
        if all(len(rows)==1 for rows in local):
            witnesses.add((period,sid,local[0][0],local[1][0]))
    witness=_distinct_filing_witness(witnesses,sources)
    if not witness:
        return section
    year,sid,first,second=witness
    if any(sum(map(Decimal,pair))!=100 for pair in pairs):
        return section
    revised=(f'截至{year}年6月末，公司披露对{names[0]}直接持股{pairs[0][0]}%、间接持股{pairs[0][1]}%（半年报 PDF 第 {first} 页）。[{sid}]'
             f'对{names[1]}直接持股{pairs[1][0]}%、间接持股{pairs[1][1]}%（半年报 PDF 第 {second} 页）。[{sid}]'
             '两家公司各自的直接和间接持股比例合计均为100%。具体间接持股链及少数股东权益以相应附注为准。')
    return section[:block.start()]+revised+section[block.end():]


_GROUP_HOLDING_EXAMPLES = re.compile(
    r'(?m)^\| \*\*重要子公司持股示例\*\* \| '
    r'(?P<first>[^：|\n]+)：(?P<direct_first>\d+(?:\.\d+)?)%<br>'
    r'(?P<second>[^：|\n]+)：(?P<direct_second>\d+(?:\.\d+)?)%<br>'
    r'(?P<third>[^：|\n]+)：直接(?P<direct_third>\d+(?:\.\d+)?)%，间接(?P<indirect_third>\d+(?:\.\d+)?)%'
    r' \| (?P<year>20\d{2})年6月30日口径(?:<br>[^|\n]+)? \| [^|\n]*持股未过半[^|\n]* \|$'
)


def project_group_holding_examples(section, target, sources, as_of, *, indexed_ids=None):
    """Use both investment columns when the summary omitted indirect holdings."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact, match_text

    claim = _GROUP_HOLDING_EXAMPLES.search(section)
    if not claim:
        return section
    year = claim['year']
    names = tuple(claim[label] for label in ('first', 'second', 'third'))
    direct_values = tuple(claim[f'direct_{label}'] for label in ('first', 'second', 'third'))
    witnesses = {}
    row_end = r'(?P<direct>\d+(?:\.\d+)?)\s+(?P<indirect>\d+(?:\.\d+)?)\s+通过设立或投资\s*等方式取得'
    for sid, pages in _exchange_pages(_interim_filing_sources(sources, year), as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(f'{target}{year}年半年度报告') not in match_compact(pages[1]):
            continue
        headers = [n for n, raw in pages.items() if
                   '持股比例(%)取得方式直接间接' in match_compact(raw)]
        if not headers:
            continue
        header = min(headers)
        grid = {n: re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])', '', match_text(raw))
                for n, raw in pages.items() if header <= n <= header+12}
        local = []
        for name, direct in zip(names, direct_values):
            found = set()
            expression = re.compile(re.escape(name)+r'(?:(?!通过设立或投资)[\s\S]){0,225}?'+row_end)
            for n, raw in grid.items():
                for match in expression.finditer(raw):
                    if Decimal(match['direct']) == Decimal(direct):
                        found.add((n, Decimal(match['direct']), Decimal(match['indirect'])))
            local.append(found)
        if not all(len(rows)==1 for rows in local):
            continue
        pairs = tuple(next(iter(rows)) for rows in local)
        if pairs[-1][2] != Decimal(claim['indirect_third']) or any(
            not 0 < direct+indirect <= 100 for _,direct,indirect in pairs
        ):
            continue
        witnesses[(year,sid,header)] = pairs
    witness = _distinct_filing_witness(witnesses,sources)
    if not witness or len(set(witnesses.values()))!=1:
        return section
    _, sid, header = witness
    pairs = witnesses[witness]
    holding_values = '<br>'.join(
        f'{name}：直接{direct:.2f}%、间接{indirect:.2f}%、合计{direct+indirect:.2f}%'
        for name, (_,direct,indirect) in zip(names,pairs)
    )
    body_pages = '、'.join(str(page) for page in sorted({page for page,_,_ in pairs}))
    row = (
        f'| **重要子公司持股示例** | {holding_values} | {year}年6月30日 | '
        f'发行人半年报按直接及间接持股两列披露，表头见 PDF 第 {header} 页。[{sid}]'
        f'原表行见 PDF 第 {body_pages} 页。[{sid}] |'
    )
    return section[:claim.start()]+row+section[claim.end():]


def verified_registry_original_rewrite(section,finding,target,sources,indexed_ids,as_of):
    old=finding['text'].strip()
    revised=project_subsidiary_holding_columns(old,target,sources,as_of,indexed_ids=indexed_ids)
    if revised!=old:
        return revised in section
    refs=set(finding.get('evidence_ids',()))
    if len(refs)!=1 or not refs<=indexed_ids:
        return False
    quoted=old+f'[{next(iter(refs))}]' if not cited_evidence_ids(old) else old
    revised=project_related_notice_signature(quoted,target,sources,as_of,indexed_ids=indexed_ids)
    return revised!=quoted and revised in section


def project_historical_director_proposal(section,target,sources,as_of,*,indexed_ids=None):
    """Resolve the vote while keeping the old proposed roster tied to its condition."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact
    from .company_source_review import evidence_id

    block=_HISTORICAL_DIRECTORS.search(section)
    if not block or block['entity']!=target:
        return section
    try:
        cutoff=date.fromisoformat(as_of)
    except (ValueError,TypeError):
        return section
    published=_day(re.fullmatch(_DAY,block['posted']))
    if not published or published>cutoff:
        return section
    eligible=[source for source in sources if indexed_ids is None or evidence_id(source) in indexed_ids]
    board_ids={evidence_id(source) for source in eligible
               if f'/{published.isoformat()}/' in str(get(source,'url') or '')}
    proposals=set()
    executive=re.search(r'\*\*执行董事\*\*：([^；\n]+)',block['roster'])
    independent=re.search(r'\*\*独立非执行董事\*\*：([^。\n]+)',block['roster'])
    if not executive or not independent:
        return section
    for sid,pages in _exchange_pages(eligible,as_of):
        cover=match_compact(pages[1])
        if sid not in board_ids or match_compact(target+block['title']) not in cover:
            continue
        when=_day(re.search(r'于'+_DAY+r'[^。]{0,45}召开',cover))
        if not when or when>published:
            continue
        for page,raw in pages.items():
            native=match_compact(raw)
            if all(token in native for token in ('《关于确认公司董事类型的议案》','自本次发行h股并上市之日起',
                   '届时选举',match_compact(executive[1])+'为执行董事',match_compact(independent[1])+'为独立非执行董事',
                   '本议案尚需提交股东大会审议')):
                proposals.add((sid,page,when))
    if len(proposals)!=1:
        return section
    bid,bpage,board_date=proposals.pop()
    hosts=_issuer_hosts(eligible,target)
    votes={(meeting,result,page,eid) for source in eligible
           for pattern,meeting,result,page,eid in _shareholder_resolutions(source,target,hosts,cutoff)
           if pattern==_DIRECTOR_TYPES and meeting>board_date}
    if len({(meeting,result) for meeting,result,_,_ in votes})!=1:
        return section
    meeting,result,page,eid=min(votes)
    if result!='通过':
        return section
    revised=(f'{board_date.isoformat()}，第九届董事会提出H股上市后的董事类型方案（董事会决议 PDF 第 {bpage} 页）。[{bid}]'
             f'{meeting.isoformat()}，股东大会审议通过该议案（股东大会决议 PDF 第 {page} 页）。[{eid}]'
             '该方案的适用条件为本次H股发行并上市。章程和董事会此后的变动还需以相应股东会决议和最新原件核对。'
             +block['roster'].replace('具体岗位配置如下：','当时议案所列岗位配置如下：'))
    return section[:block.start()]+revised.rstrip()+section[block.end():]


def verified_historical_director_proposal(section,finding,target,sources,indexed_ids,as_of):
    old=finding['text'].strip().replace('\r\n','\n')
    updated=project_historical_director_proposal(old,target,sources,as_of,indexed_ids=indexed_ids)
    return updated!=old and updated in section


def _day(match):
    if not match:return None
    try:return date(*map(int,match.groups()))
    except ValueError:return None


def _shareholder_resolutions(source,target,hosts,as_of):
    title=str(get(source,'title') or '')
    if not re.search(r'股东(?:大会|会).{0,12}决议',title) or not issuer(source,target,hosts):
        return []
    path=urlparse(str(get(source,'url') or '')).path
    disclosure=_day(re.search(r'/finalpage/(20\d{2})-(\d{2})-(\d{2})/',path,re.I))
    if disclosure and disclosure>as_of:return []
    pages=document_pages(source)
    if not pages:return []
    first=' '.join(p['text'] for p in pages[:2])
    meeting=_day(re.search(r'股东(?:大会|会)召开的时间\s*[：:]\s*'+_DAY,first))
    if not meeting or meeting>as_of:return []
    matches={pattern:set() for pattern in _AGENDAS}
    for page in pages:
        native=re.sub(r'\s+','',page['text'])
        for match in _VOTE.finditer(native):
            agenda=re.split(r'议案名称[：:]',match[1])[-1]
            for pattern in _AGENDAS:
                if re.search(pattern,agenda):matches[pattern].add((match[2],page['page']))
    anchor=source_anchor(source,{})
    if not anchor:return []
    return [(pattern,meeting,result,page,anchor['evidence_id']) for pattern,results in matches.items()
            if len(results)==1 for result,page in results]


def reconcile_governance_votes(section,target,sources,as_of):
    """Change only a stale pending statement on the same, originally cited agenda."""
    if not (_PENDING.search(section) or _AUDIT_PENDING.search(section)):
        return section
    try:cutoff=date.fromisoformat(as_of)
    except (ValueError,TypeError):return section
    hosts=_issuer_hosts(sources,target)
    approvals=[item for source in sources for item in _shareholder_resolutions(source,target,hosts,cutoff)]
    if not approvals:return section
    proposals={}
    cited=set(cited_evidence_ids(section))
    for source in sources:
        host=(urlparse(str(get(source,'url') or '')).hostname or '').lower()
        meta=get(source,'source_metadata',{}) or {}
        if not any(host==d or host.endswith('.'+d) for d in ('cninfo.com.cn','sse.com.cn','szse.cn')):
            continue
        if meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:continue
        anchor=source_anchor(source,{})
        if not anchor or anchor['evidence_id'] not in cited:continue
        raw,origin=source_body(source)
        if origin=='discovery_summary':continue
        heading=re.sub(r'\s+','',raw[:500])
        if not re.search(re.escape(re.sub(r'\s+','',target))+r'第[^。]{1,48}董事会[^。]{1,45}决议公告',heading):continue
        meeting=_day(re.search(r'于\s*'+_DAY+r'[^。]{0,55}召开[^。]{0,42}董事会',raw[:1800]))
        native=re.sub(r'\s+','',raw[:4000])
        if meeting:
            proposals[anchor['evidence_id']]=meeting,{pattern for pattern in _AGENDAS if re.search(pattern,native)}

    def finish_audit_renewal(match):
        proposal = proposals.get(match['eid'])
        if not proposal or _AUDIT_RENEWAL not in proposal[1]:
            return match[0]
        board_date = proposal[0]
        if (board_date.year, board_date.month) != (int(match['year']), int(match['month'])):
            return match[0]
        votes = {(when, result, page, eid) for agenda, when, result, page, eid in approvals
                 if agenda == _AUDIT_RENEWAL and when > board_date}
        if len({(when, result) for when, result, _, _ in votes}) != 1:
            return match[0]
        when, result, page, eid = min(votes)
        if result != '通过':
            return match[0]
        return (f'{match["decision"]}{match["locator"]}。{match["cite"]}'
                f'{when.year}年{when.month}月{when.day}日股东会审议通过续聘会计师事务所议案'
                f'（决议公告 PDF 第 {page} 页）。[{eid}]')

    section = _AUDIT_PENDING.sub(finish_audit_renewal, section)

    def fix(block,extra_citations):
        pending=list(_PENDING.finditer(block))
        candidates=[(pattern,match) for pattern in _AGENDAS
                    if (match:=re.search(r'董事会[^。]{0,100}'+pattern.replace('H股',r'H\s*股')+r'[^。]{0,55}?议案',block))]
        if len(pending)!=1 or len(candidates)!=1:
            return block
        pending=pending[0]
        pattern,agenda=candidates[0]
        if agenda.end()>pending.start():return block
        bridge=block[agenda.end():pending.start()]
        if len(bridge)>320 or re.search(r'另外|另有|另行|另一[项件]|其他议案|《关于[^》]{0,100}议案》',bridge):
            return block
        dates={proposals[e][0] for e in (*cited_evidence_ids(block),*extra_citations)
               if e in proposals and pattern in proposals[e][1]}
        if len(dates)!=1:return block
        board_date=dates.pop()
        # Multiple publishers may mirror a vote. Different dates or an
        # opposing result need a separate review before any replacement.
        votes=[(when,result,page,eid) for agenda_key,when,result,page,eid in approvals
               if agenda_key==pattern and when>board_date]
        if len({(when,result) for when,result,_,_ in votes})!=1:return block
        when,result,page,eid=sorted(votes)[0]
        if result!='通过':return block
        tail=_TRAILING_REFS.match(block,pending.end())
        original_citations=''.join(f'[{ref}]' for ref in dict.fromkeys(cited_evidence_ids(tail[0])))
        before=block[:pending.start()].rstrip(' ，,')
        stop='' if before.endswith(('。','！','？','；')) else '。'
        remainder=block[tail.end():]
        punctuation='' if remainder.startswith(('，',',','；',';')) else '。'
        replacement=f'该议案于{when.year}年{when.month}月{when.day}日经股东大会审议通过（决议公告 PDF 第 {page} 页）{punctuation}[{eid}]'
        spaces=re.search(r'\s*$',tail[0])[0]
        return before+stop+original_citations+replacement+spaces+remainder

    parts=re.split(r'(\n(?:[ \t]*\n)+)',section)
    rendered=[]
    for index,part in enumerate(parts):
        next_block=parts[index+2] if index+2<len(parts) else ''
        extra=cited_evidence_ids(next_block) if re.fullmatch(r'\s*(?:\[E-[A-F0-9]{12}\]\s*)+',next_block) else []
        rendered.append(fix(part,extra) if index%2==0 else part)
    return ''.join(rendered)


_DISCLOSURE_RULE_VOTE = re.compile(
    r'《(?P<issuer>[^》]+?)信息披露管理制度》[；;]表决结果[：:]'
    r'(?P<votes>\d+票同意、\d+票反对、\d+票弃权)'
)
_FUND_CONTROL_POLICY = re.compile(
    r'(?m)^\*[ \t]+\*\*制度建设\*\*：[^\n]*《关联交易管理制度》[^\n]+$'
)


def _information_disclosure_vote_summaries(target,sources,cutoff,indexed_ids):
    from .company_growth_review import _exchange_pages

    issuer_name=re.sub(r'\s+','',target)
    summaries={}
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid not in indexed_ids:
            continue
        first=re.sub(r'\s+','',pages[1])
        meeting=re.search(re.escape(issuer_name)+r'(第[一二三四五六七八九十百]+届董事会'
                          r'第[一二三四五六七八九十百]+次会议)决议公告',first)
        when=_day(re.search(r'于'+_DAY+r'[^。]{0,30}召开',first))
        if not meeting or not when or (cutoff and when.isoformat()>cutoff):
            continue
        if '现行内部治理制度进行了修订' not in first:
            continue
        for n,page in sorted(pages.items()):
            plain=re.sub(r'\s+','',page)
            for found in _DISCLOSURE_RULE_VOTE.finditer(plain):
                if found['issuer']!=issuer_name:
                    continue
                votes=found['votes']
                date_text=f'{when.year}年{when.month}月{when.day}日'
                locator='1' if n==1 else f'1、{n}'
                summary=(f'{date_text}，{meeting[1]}审议通过现行《信息披露管理制度》修订，'
                         f'表决为{votes}（董事会决议 PDF 第 {locator} 页）。[{sid}]')
                summaries.setdefault((sid,votes),summary)
    return summaries


def project_information_disclosure_vote(section,target,sources,cutoff='',*,indexed_ids=None):
    """Use the actual vote on the operating policy in the financial-control section."""
    heading=_FUND_CONTROL_POLICY.search(section)
    if not heading or '审议通过现行《信息披露管理制度》修订' in section:
        return section
    cited=set(cited_evidence_ids(section))
    if indexed_ids is not None:
        cited &= indexed_ids
    summaries=_information_disclosure_vote_summaries(target,sources,cutoff,cited)
    if len(summaries)!=1:
        return section
    updated=section[:heading.end()]+next(iter(summaries.values()))+section[heading.end():]
    if '**独立董事履职披露**' in updated and '其所审阅的披露关联交易' in updated:
        updated=updated.replace('独立董事对关联交易、财务报告等事项发表独立意见，认为公司决策合法合规。',
                                '独立董事的实际审阅范围见本节履职披露。')
    return updated


def verified_information_disclosure_vote(section,finding,target,sources,indexed_ids,cutoff):
    raw=re.sub(r'\s+','',str(finding.get('text') or '').replace('**',''))
    prior=_DISCLOSURE_RULE_VOTE.search(raw)
    referenced=set(finding.get('evidence_ids') or [])
    if not prior or prior['issuer']!=re.sub(r'\s+','',target) or len(referenced)!=1 or not referenced<=indexed_ids:
        return False
    summaries=_information_disclosure_vote_summaries(target,sources,cutoff,referenced)
    expected=summaries.get((min(referenced),prior['votes']))
    return bool(expected and expected in section)


def verified_governance_vote_rewrite(section,finding,target,sources,indexed_ids,as_of):
    old=finding['text'].strip()
    if not _PENDING.search(old):
        return False
    from .company_source_review import evidence_id
    selected=[source for source in sources if evidence_id(source) in indexed_ids]
    revised=reconcile_governance_votes(old,target,selected,as_of)
    return revised!=old and revised in section


_HOLDER_PAIR = re.compile(
    r'([^，。；<>|*\s]{2,55}(?:公司|企业))持股\s*(\d{1,3}(?:\.\d+)?)[%％]'
)
_REGISTRY_HOLDER_ROW = re.compile(
    r'(?m)^\|[ \t]*\**主要股东构成\**[ \t]*\|(?P<holdings>[^|\n]+)\|(?P<references>[^|\n]+)\|[ \t]*$'
)


def qualify_related_party_holdings(section, target, sources, aliases, as_of):
    """Label related-party notice figures with the disclosure context proved by the original."""
    rows = list(_REGISTRY_HOLDER_ROW.finditer(section))
    if not rows:
        return section
    from .company_source_review import evidence_id
    from .company_text import match_compact

    references = {}
    for row in rows:
        keys = re.findall(r'\bI-[0-9A-F]{16}\b', row['references'], re.I)
        cited = set(cited_evidence_ids(row['references']))
        for key in keys:
            cited.update(aliases.get(key.upper(), ()))
        references[row[0]] = cited
    wanted = set().union(*references.values())
    if not wanted:
        return section

    observations = {}
    for source in sources:
        sid = evidence_id(source)
        if sid not in wanted:
            continue
        url = urlparse(str(get(source, 'url') or ''))
        host = url.hostname or ''
        if not any(host == base or host.endswith('.' + base) for base in ('cninfo.com.cn', 'sse.com.cn', 'szse.cn')):
            continue
        if source_body(source)[1] == 'discovery_summary':
            continue
        pages = document_pages(source)
        cover = match_compact(pages[0]['text']) if pages and pages[0]['page'] == 1 else ''
        if '年度日常关联交易' not in cover:
            continue
        date_from_archive = _day(re.search(r'/finalpage/(20\d{2})-(\d{2})-(\d{2})/', url.path))
        date_from_notice = _day(re.search(
            r'(?:董事会|监事会)' + _DAY + r'$', match_compact(pages[-1]['text'])))
        dates = [when for when in (date_from_archive, date_from_notice) if when]
        if not dates or (as_of and any(when.isoformat() > as_of for when in dates)):
            continue
        disclosed = date_from_archive or date_from_notice
        date_label = '披露' if date_from_archive else '公告署日'
        owner = match_compact(target)
        table = re.compile(r'公司名称[|:]?' + re.escape(owner) + r'[^。]{0,350}?股东构成[|:]?(?P<row>[^。]{2,250})')
        for idx, page in enumerate(pages):
            raw = match_compact(page['text'])
            if '股东构成' not in raw or owner not in raw:
                continue
            following = pages[idx+1:idx+2]
            if following and following[0]['page'] == page['page'] + 1:
                raw += match_compact(following[0]['text'][:300])
            match = table.search(raw)
            if match:
                values = tuple(_HOLDER_PAIR.findall(match['row'].replace('|', '')))
                if values:
                    observations.setdefault(sid, set()).add((disclosed, date_label, page['page'], values))

    labeled = set()

    def label(row):
        # A row can contain only independent statements about these same
        # holders. Match both the legal names and printed percentages.
        values = tuple(_HOLDER_PAIR.findall(match_compact(row['holdings'])))
        candidates = {(sid, when, kind, page) for sid in references[row[0]]
                      for when, kind, page, actual in observations.get(sid, ()) if len(values) >= 2 and actual == values}
        if len(candidates) != 1:
            return row[0]
        sid, when, kind, page = candidates.pop()
        labeled.add(sid)
        labeled.update(key.upper() for key in re.findall(r'\bI-[0-9A-F]{16}\b', row['references'], re.I)
                       if sid in aliases.get(key.upper(), ()))
        label = '关联方资料（' + when.isoformat() + kind + '）'
        holdings = '；'.join(f'{name}持股{ratio}%' for name, ratio in values)
        holdings += '。持股统计日未单列。'
        reference = (row['references'].strip() + f'<br>PDF 第 {page} 页[{sid}]'
                     if sid not in cited_evidence_ids(row['references']) else row['references'].strip())
        return f'| {label} | {holdings} | {reference} |'

    updated = _REGISTRY_HOLDER_ROW.sub(label, section)
    if labeled:
        def explain_difference(match):
            if not any(ref in match[1].upper() for ref in labeled):
                return match[0]
            return match[1] + '两份材料列示的比例不同。关联方资料未披露持股统计日或计算分母，差异原因未核得。'

        updated = re.sub(
            r'(数据口径差异提示[^\n]{0,450}?。)两者存在微小差异，可能源于不同统计时点、股本变动'
            r'或四舍五入规则，但原文未明确解释该差异的具体原因。',
            explain_difference,
            updated,
        )
    return updated

_INVESTEE_PARAGRAPH = re.compile(
    r'(?m)^公司通过直接或间接持股整合了多个垂直领域子公司。以“(?P<mobile>[^”\n]+)”为例，其股东结构集中了'
    r'(?P<mobile_owners>[^。\n]+)，形成紧密的内部业务协同网络。此外，'
    r'(?P<controlled>[^。\n]+)等均为控股股东的控股子公司或孙公司。$'
)
_INVESTEE_ROW = re.compile(
    r'(?m)^(?P<lead>\| \*\*(?P<name>[^*\n]+)\*\* \|(?: [^|\n]* \|){3} (?P<stake>[\d.]+) \(直接\) \| )'
    r'(?P<relation>控股股东的控股子公司|控股股东实际控制的公司/合营联营企业)(?P<extra>[^|\n]*) \|$'
)
_INVESTEE_STAKE = re.compile(r'(?P<name>[^、（]+?)（(?:[^）]*?持股)?(?P<ratio>[\d.]+)%）')


def _investee_owners(pages, name):
    """Read the subject and ownership fields in a single issuer-notice entry."""
    from .company_text import match_compact
    entity = re.escape(match_compact(name))+('有限公司' if not name.endswith('有限公司') else '')
    row = re.compile(r'公司名称'+entity+r'统一社会信用代码[^。]{0,390}?股东构成(?P<owners>[^。]{1,390}?)(?:。?经营范围|。)')
    matches = []
    for page,raw in pages.items():
        body = match_compact(raw)
        pattern = re.search(r'公司名称'+entity+r'统一社会信用代码',body)
        if not pattern:
            continue
        following = match_compact(pages.get(page+1,''))
        m = row.match(body+following,pattern.start())
        if m:
            location = page if m.start('owners') < len(body) else page+1
            matches.append((location,m['owners']))
    return matches


def project_related_investee_scopes(section,target,sources,as_of,*,indexed_ids=None):
    """Attribute related-party descriptions to the notice's publisher and named investors."""
    from .company_source_review import evidence_id
    from .company_text import match_compact
    from decimal import Decimal

    block = _INVESTEE_PARAGRAPH.search(section)
    rows = list(_INVESTEE_ROW.finditer(section))
    if not (block or rows):
        return section
    notices = {entry[1]:entry[3] for entry in _related_trade_originals(target,sources,as_of,indexed_ids)
               if entry[0]=='notice'}
    edits = []
    for source in sources:
        sid = evidence_id(source)
        if sid not in notices:
            continue
        pages = {p['page']:p['text'] for p in document_pages(source) if not p.get('native_text_issue')}
        for entry in rows:
            matches = [(page,t) for page,t in _investee_owners(pages,entry['name'])
                       if (m:=re.search(re.escape(match_compact(target))+r'持股([\d.]+)%',t))
                       and Decimal(entry['stake'])==Decimal(m[1])]
            if len(matches)==1:
                page, _ = matches[0]
                role = f'{target}直接持股{entry["stake"]}%'
                role+=entry['extra']
                location=str(page)
                if (entry['relation'].startswith('控股股东实际控制的公司')
                        and match_compact(pages.get(page+1,'')).startswith(
                            '与公司的关联关系该关联人系公司控股股东实际控制的公司')):
                    role+=f'；{notices[sid]}列为{target}实际控制的公司'
                    location=f'{page}、{page+1}'
                edits.append((entry,entry['lead']+f'{role}（公告 PDF 第 {location} 页）[{sid}] |'))
        if not block:
            continue
        mobile_claim = [(m['name'],m['ratio']) for m in _INVESTEE_STAKE.finditer(block['mobile_owners'])]
        direct_claim = [(m['name'],m['ratio']) for m in _INVESTEE_STAKE.finditer(block['controlled'])]
        mobile = _investee_owners(pages,block['mobile'])
        direct = []
        for name,percent in direct_claim:
            exact = [(p,owners) for p,owners in _investee_owners(pages,name)
                     if match_compact(target)+f'持股{percent}%' in owners]
            if len(exact)==1:
                direct.append((name,percent,exact[0][0]))
        if len(mobile)!=1 or not mobile_claim or not direct_claim or len(direct)!=len(direct_claim):
            continue
        mobile_page,owners = mobile[0]
        # A short alias must still identify one shareholder in the recorded row.
        verified = []
        for name,ratio in mobile_claim:
            options = re.findall(r'([^，、；]+)持股([\d.]+)%',owners)
            candidates = [(n,p) for n,p in options if match_compact(name) in n and p==ratio]
            if len(candidates)==1:
                verified.append((name,ratio))
        if len(verified)!=len(mobile_claim):
            continue
        direct_text = '、'.join(f'{name}{ratio}%' for name,ratio,_ in direct)
        locations = '、'.join(str(p) for p in sorted({p for _,_,p in direct}))
        mobile_text = '、'.join(f'{name}{ratio}%' for name,ratio in verified)
        revised = (
            f'{notices[sid]}的关联交易公告列示，{target}直接持有{direct_text}'
            f'（公告 PDF 第 {locations} 页）。[{sid}]'
            f'该公告另列{block["mobile"]}的股东，包括{mobile_text}'
            f'（公告 PDF 第 {mobile_page} 页）。[{sid}]'
            '公告可核对持股关系。业务协同和管理成效仍需结合交易、经营和治理执行资料。'
        )
        edits.append((block,revised))
    for match,revised in sorted(edits,key=lambda item:item[0].start(),reverse=True):
        if sum(other.span()==match.span() for other,_ in edits)==1:
            section=section[:match.start()]+revised+section[match.end():]
    return section



_RELATED_APPROVAL_SCOPE = re.compile(
    r'(?ms)^基于现有公开披露文件，(?P<target>[^（\n]+)（以下简称“[^”]+”）的治理结构'
    r'在关联交易管控方面表现出一定的规范性与独立性特征，'
    r'但需结合具体证据层级进行审慎解读。\n\n\*\*1\. 股权结构与控制依据\*\*'
    r'(?P<body>.*?)^\n\[(?P<prior>E-[0-9A-F]{12})\]\[(?P<current>E-[0-9A-F]{12})\]$'
)


def project_related_approval_issuer_scope(section, target, sources, as_of, *, indexed_ids=None):
    """Attribute board actions and an adviser opinion to the entity that disclosed them."""
    from .company_source_review import evidence_id
    from .company_text import match_compact

    claim = _RELATED_APPROVAL_SCOPE.search(section)
    if not claim or match_compact(claim['target']) != match_compact(target):
        revised = project_related_pricing_recap(section,target,sources,as_of,indexed_ids=indexed_ids)
        if "公司与关联方之间存在明确的股权控制链条" not in revised:
            return revised
        scoped = re.search(
            r'(?ms)^\*\*(?P<alias>[^*\n]+)日常关联交易审议\*\*\n\n.{0,900}?'
            r'该公告注明议案发布时尚待其股东会审议（预计公告 PDF 第 1 页）。\[(?P<sid>E-[0-9A-F]{12})\]',
            revised)
        if not scoped or (indexed_ids is not None and scoped['sid'] not in indexed_ids):
            return revised
        notices = {sid for kind,sid,*_ in _related_trade_originals(target,sources,as_of,indexed_ids) if kind=='notice'}
        if scoped['sid'] not in notices:
            return revised
        source = next(item for item in sources if evidence_id(item)==scoped['sid'])
        pages = {row['page']:match_compact(row['text']) for row in document_pages(source) if not row.get('native_text_issue')}
        return _project_disclosed_related_holdings(revised,target,scoped['alias'],scoped['sid'],pages)
    issuer = re.search(r'涉及(?P<alias>[\u4e00-\u9fff]+)（(?P<name>[^\n]{4,60}?股份有限公司)）的日常关联交易', claim['body'])
    rates = re.search(
        r'([^。；，、\n]+?有限公司)持股(\d+(?:\.\d+)?)%，([^。；，、\n]+?有限公司)持股(\d+(?:\.\d+)?)%',
        claim['body'],
    )
    actors = re.search(r'关联董事（如(?P<actors>[\u4e00-\u9fff]+、[\u4e00-\u9fff]+)）', claim['body'])
    years = re.findall(r'针对(20\d{2})年度预计日常关联交易|关于(20\d{2})年度日常性关联交易预计的议案',claim['body'])
    periods = sorted({first or second for first,second in years})
    if not issuer or not rates or not actors or len(periods)!=2:
        return section
    prior_year, current_year = periods
    publisher = issuer['name']
    expected = {(claim['prior'], prior_year), (claim['current'], current_year)}
    records = {}
    for source in sources:
        sid = evidence_id(source)
        year = next((year for source_id,year in expected if source_id==sid),None)
        if year is None or (indexed_ids is not None and sid not in indexed_ids):
            continue
        url = urlparse(str(get(source,'url') or ''))
        if not url.hostname or not url.hostname.endswith(('.cninfo.com.cn','.sse.com.cn','.szse.cn')):
            continue
        filed = re.search(r'/(20\d{2}-\d{2}-\d{2})/|/(20\d{2})(\d{2})(\d{2})/',url.path)
        if filed is None or (as_of and (filed[1] or '-'.join(filed.groups()[1:])) > as_of):
            continue
        pages = {p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover = pages.get(1,'')
        known = match_compact(publisher)
        decision = f'审议通过了《关于{year}年度日常性关联交易预计的议案》'
        if not all(marker in cover for marker in (
            known,
            f'{year}年度日常性关联交易预计的议案',
            decision,
            '非关联董事一致同意',
            f'关联董事{actors["actors"]}已回避表决',
            '独立董事专门会议',
        )):
            continue
        meeting = _day(re.search(r'公司于'+_DAY+r'召开独立董事专门会议',cover))
        if not meeting or meeting.year!=int(year) or (as_of and meeting.isoformat()>as_of):
            continue
        records[year] = (sid, meeting, pages)
    if len(records)!=2:
        return section
    prior_id, prior_date, prior_pages = records[prior_year]
    current_id, current_date, current_pages = records[current_year]
    first_holder, first_rate, second_holder, second_rate = rates.groups()
    holdings = [page for page,text in prior_pages.items() if all(marker in text for marker in (
        f'{match_compact(first_holder)}持股{first_rate}%',
        f'{match_compact(second_holder)}持股{second_rate}%',
        match_compact(target),
    ))]
    opinions = [page for page,text in prior_pages.items() if all(marker in text for marker in (
        '不会对上市公司独立性产生影响', '不会因此类交易而对关联方产生依赖',
        f'预计{prior_year}年度日常关联交易事项无异议',
    ))]
    if (len(holdings)!=1 or len(opinions)!=1
            or '尚需提交公司' not in current_pages[1] or '临时股东会审议' not in current_pages[1]):
        return section
    replacement = (
        f'**{issuer["alias"]}日常关联交易审议**\n\n'
        f'{prior_date.year}年{prior_date.month}月{prior_date.day}日，{publisher}的独立董事专门会议审议当年度日常关联交易预计。'
        f'其董事会审议该议案时，{actors["actors"]}回避表决，出席会议的非关联董事一致同意'
        f'（保荐核查意见 PDF 第 1 页）。[{prior_id}]'
        f'该份核查意见当时引用的{target}股东资料列示，{first_holder}持股{first_rate}%，'
        f'{second_holder}持股{second_rate}%（PDF 第 {holdings[0]} 页）。[{prior_id}]\n\n'
        f'{current_date.year}年{current_date.month}月{current_date.day}日，{issuer["alias"]}独立董事专门会议及董事会审议'
        f'{current_year}年度预计议案，关联董事同样回避。该公告注明议案发布时尚待其股东会审议'
        f'（预计公告 PDF 第 1 页）。[{current_id}]\n\n'
        f'保荐人对{issuer["alias"]}的{prior_year}年度预计事项无异议，并就该公司的独立性和对关联方的依赖出具意见'
        f'（保荐核查意见 PDF 第 {opinions[0]} 页）。[{prior_id}]'
        f'上述原件记录的是{issuer["alias"]}的审议过程。{target}本体的回避执行和交易定价仍以其自身决议、合同及执行记录核对。'
    )
    revised = section[:claim.start()]+replacement+section[claim.end():]
    revised=project_related_pricing_recap(revised,target,sources,as_of,indexed_ids=indexed_ids)
    return _project_disclosed_related_holdings(revised,target,issuer["alias"],current_id,current_pages)


def _project_disclosed_related_holdings(revised, target, alias, current_id, current_pages):
    """Use the supplier notice for the disclosed holders rather than the snippet framing."""
    from .company_text import match_compact

    relationship = re.search(
        r'(?ms)^\*\*2\. 关联关系与控制依据\*\*\n'
        r'公司与关联方之间存在明确的股权控制链条，主要体现为控股股东对子公司的全资或控股地位：\n'
        r'\* +\*\*全资子公司：\*\* (?P<full>[^被\n]+)被明确界定为“公司控股股东的全资子公司”。\n'
        r'\* +\*\*控股子公司：\*\* (?P<first>[^和\n]+)和(?P<second>[^被\n]+)被界定为“公司控股股东的控股子公司”。'
        r'其中，[^。\n]+。\n'
        r'\* +\*\*其他关联实体：\*\* (?P<overseas>[^被\n]+)被界定为“公司控股股东的全资孙公司”，'
        r'由(?P<holding_company>[^持\n]+)持股100\.00%。\n'
        r'上述关系表明，集团内部通过直接持股或间接控制形成了紧密的股权网络，控制依据主要为直接的股权投资关系。$',
        revised,
    )
    if not relationship:
        return revised

    disclosures = {}
    for key in ('full','first','second','overseas'):
        label = match_compact(relationship[key])
        locators = [n for n,text in current_pages.items() if '公司名称'+label in text]
        if len(locators)!=1:
            return revised
        first = locators[0]
        nearby = current_pages[first] + current_pages.get(first+1,'')
        position = nearby.index('公司名称'+label)
        remainder = nearby[position+len('公司名称'+label):]
        next_entity = re.search(r'\d{1,2}、[^\n]{2,70}?公司名称',remainder)
        if next_entity:
            remainder = remainder[:next_entity.start()]
        shareholder = match_compact(relationship['holding_company']) if key=='overseas' else match_compact(target)
        owned = re.search(re.escape(shareholder)+r'持股(\d+(?:\.\d+)?)%',remainder)
        if not owned:
            return revised
        label_on_next = '持股'+owned[1]+'%' not in current_pages[first][current_pages[first].index('公司名称'+label):]
        disclosures[key] = (owned[1],first+int(label_on_next))
    if any(Decimal(disclosures[key][0])!=100 for key in ('full','overseas')):
        return revised

    def fact(key):
        fraction,page = disclosures[key]
        shareholder = relationship['holding_company'] if key=='overseas' else target
        return f'{shareholder}持有{relationship[key]}{fraction}%（预计公告 PDF 第 {page} 页）。[{current_id}]'

    group = (
        '**2. 关联关系与控制依据**\n\n'
        f'{alias}的关联方公告列示{relationship["full"]}等实体与公告主体的关系，同时列示相应股东。'
        +''.join(fact(key) for key in ('full','first','second','overseas'))
        +'上市公司的合并持股情况见本章子公司持股表。'
    )
    return revised[:relationship.start()]+group+revised[relationship.end():]



_COMMITTEE_DESIGN_AND_ACTIVITY = re.compile(
    r'(?m)^(?:为支撑上述制衡机制的有效运行，公司章程明确了董事会曾下设多个专门委员会，'
    r'包括战略与可持续发展委员会、审计委员会、提名委员会、薪酬与考核委员会及关联交易控制委员会。'
    r'这些委员会协助董事会行使职权，并通过另行制定的实施细则规范职责与议事程序，进一步细化了治理分工。\n\n'
    r'本段的章程资料说明董事会的制度安排。持股比例与实际控制人另见本章年报、股东公告和控制路径图。'
    r'独立董事具体履职情况仍需按实际会议及表决记录核对。\n\n(?:\[E-[0-9A-F]{12}\])+\n\n)?'
    r'根据(?P<issuer>[^。\n]+?)(?P<year>20\d{2})年年度报告摘要及公司章程披露信息，'
    r'公司治理架构呈现“形式合规、股权集中但存在质押风险、关联方关系明确”的特征。\n\n'
    r'(?:### |\*\*)1\. 董事会专门委员会设置与制度安排(?:\*\*)?\n'
    r'公司章程第一百三十三条明确规定，董事会(?:曾)?设立战略与可持续发展委员会、审计委员会、提名委员会、'
    r'薪酬与考核委员会、关联交易控制委员会等专门委员会，协助董事会行使其职权。(?:这里列示的是历史制度安排。)?'
    r'(?P<when>20\d{2}(?:年\d{1,2}月\d{1,2}日|-\d{2}-\d{2}))[，,]?董事会(?:决议|通过)取消关联交易控制委员会，'
    r'(?:相关工作|其工作)及职责纳入独立董事专门会议(?:（董事会决议 PDF 第 \d+ 页）)?。\[(?P<decision>E-[A-F0-9]{12})\]'
    r'(?:现行监督架构及股东大会决议见第4章。)?(?P<activity>(?P=year)年年报列示董事会专门委员会全年开会'
    r'(?P<count>\d+)次（PDF 第 (?P<activity_page>\d+) 页）。\[(?P<annual>E-[A-F0-9]{12})\]各委员会会议次数与披露的议题如下。)'
)


def project_committee_design_and_activity(section,target,sources,cutoff='',*,indexed_ids=None):
    """Separate committees named in an approved charter from a past year's activity."""
    from .company_growth_review import _exchange_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    claim=_COMMITTEE_DESIGN_AND_ACTIVITY.search(section)
    if not claim or match_compact(claim['issuer'])!=match_compact(target):
        return project_committee_rules(section,target,sources,cutoff,indexed_ids=indexed_ids)
    issuer=match_compact(target)
    year=claim['year']
    year_of_transition,month,day=(int(value) for value in re.findall(r'\d+',claim['when']))
    when=f'{year_of_transition}年{month}月{day}日'
    charter={}
    votes=set()
    decision=False
    activity=False
    charter_names='战略与可持续发展委员会、审计委员会、提名委员会、薪酬与考核委员会'
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        pages={n:match_compact(raw) for n,raw in pages.items()}
        cover=pages[1]
        if issuer not in cover:
            continue
        if sid==claim['annual'] and issuer+year+'年年度报告' in cover:
            page=pages.get(int(claim['activity_page']),'')
            activity=f'次董事会和{claim["count"]}次董事会专门委员会会议' in page
        if sid==claim['decision'] and when in cover and '会议决议公告' in cover:
            decision=any('取消关联交易控制委员会' in raw and '相关工作及职责纳入独立董事专门会议' in raw
                         for raw in pages.values())
        if issuer+'章程' in cover:
            for n,raw in pages.items():
                if ('第一百三十三条董事会设立'+charter_names+'等专门委员会' in raw
                        and '董事会另行制定各专门委员会的实施细则' in raw):
                    archive=next((str(get(source,'url') or '') for source in sources
                                  if evidence_id(source)==sid),'')
                    day=re.search(r'/finalpage/(20\d{2}-\d{2}-\d{2})/',archive)
                    if day:
                        charter[sid]=(day[1],n)
        if '年度股东会决议公告' in cover:
            meeting=re.search(r'股东会召开的时间[：:](20\d{2})年(\d{1,2})月(\d{1,2})日',cover)
            if not meeting:
                continue
            published=f'{int(meeting[1]):04d}-{int(meeting[2]):02d}-{int(meeting[3]):02d}'
            for n,raw in pages.items():
                if '关于修订〈公司章程〉的议案》审议结果：通过' in raw:
                    votes.add((published,n,sid))
    if not decision or not charter or not activity:
        return section
    latest=max(day for day,_ in charter.values())
    choices={(sid,n) for sid,(day,n) in charter.items() if day==latest}
    corresponding_votes={row for row in votes if row[0]>=latest and row[0][:4]==latest[:4]}
    if len(choices)!=1 or len(corresponding_votes)!=1:
        return section
    charter_id,charter_page=choices.pop()
    approved,vote_page,vote_id=corresponding_votes.pop()
    approved=date.fromisoformat(approved)
    if not (year<str(approved.year)):
        return section
    rendered=(
        '**1. 董事会专门委员会设置与实际运作**\n\n'
        f'{when}，董事会决议取消关联交易控制委员会，相关工作及职责纳入独立董事专门会议。[{claim["decision"]}]'
        f'{approved.year}年{approved.month}月{approved.day}日，股东会通过章程修订'
        f'（决议公告 PDF 第 {vote_page} 页）。[{vote_id}]该版章程列示{charter_names}'
        f'（章程 PDF 第 {charter_page} 页）。[{charter_id}]审计委员会承接监督职责的程序见第4章。\n\n'
        f'{claim["activity"]}'
    )
    revised=section[:claim.start()]+rendered+section[claim.end():]
    return project_committee_rules(revised,target,sources,cutoff,indexed_ids=indexed_ids)



_RELATED_PRICING_RECAP = re.compile(
    r'(?m)^\*\*3\. 关联交易治理机制\*\*\n'
    r'在日常经营中，公司与关联方发生采购、销售、劳务服务及房屋租赁等交易。'
    r'披露信息显示，这些交易旨在满足正常业务需求，并建立了相应的治理约束：\n'
    r'\* +\*\*定价原则：\*\* 相关交易价格遵循“公允定价原则，参照市场价格进行协商确定”。\n'
    r'\* +\*\*独立性保障：\*\* 公司声明与关联人在业务、人员、资产、机构、财务等方面保持独立，'
    r'不会对关联人形成较大依赖，亦不会损害上市公司和非关联股东利益。\n'
    r'\* +\*\*程序合规性：\*\* 保荐人核查意见指出，预计日常关联交易事项已经董事会审议通过，'
    r'关联董事回避表决，独立董事专门会议审议通过，符合法律法规及《公司章程》规定。\n\n'
    r'\*\*局限性说明：\*\*\n'
    r'\* +上述结论主要基于20\d{2}年发布的关于股份质押及日常关联交易的公告片段。'
    r'对于更早期的历史变更细节、非公开层面的治理冲突或潜在未披露的利益输送风险，本次提供的本次已核对的资料中尚未见到。'
)


def project_related_pricing_recap(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep a subsidiary's prospective pricing policy distinct from executed group transactions."""
    from .company_source_review import evidence_id
    from .company_text import match_compact

    recap_heading=re.compile(r'(?m)^(\*\*3\. 关联交易的预计定价与执行核验\*\*\n\n[^\n]+\n\n)'
                            r'\*\*局限性说明：\*\*\n\* +(?=[^\n]+控制路径及各段持股比例见本章股权图)')
    section=recap_heading.sub(r'\1',section,count=1)
    repeated=_RELATED_PRICING_RECAP.search(section)
    if not repeated:
        return section
    earlier=re.search(
        r'保荐人对(?P<alias>[^。\n]+?)的(?P<year>20\d{2})年度预计事项无异议，并就该公司的独立性和对关联方的依赖出具意见'
        r'（保荐核查意见 PDF 第 (?P<page>\d+) 页）。\[(?P<sid>E-[0-9A-F]{12})\]'
        r'上述原件记录的是(?P=alias)的审议过程。'+re.escape(target),section[:repeated.start()],
    )
    if not earlier or (indexed_ids is not None and earlier['sid'] not in indexed_ids):
        return section
    originals=set()
    for source in sources:
        if evidence_id(source)!=earlier['sid']:
            continue
        url=urlparse(str(get(source,'url') or ''))
        filed=re.search(r'/(20\d{2}-\d{2}-\d{2})/',url.path)
        if not url.hostname or not url.hostname.endswith(('.cninfo.com.cn','.sse.com.cn','.szse.cn')):
            continue
        if not filed or (cutoff and filed[1]>cutoff):
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        publisher=re.search(r'关于([^。\n]{4,55}?股份有限公司)(?:预计)?'+earlier['year']+r'年度日常',pages.get(1,''))
        opinion=pages.get(int(earlier['page']),'')
        if not publisher or match_compact(target)==publisher[1] or match_compact(target) not in ''.join(pages.values()):
            continue
        if not all(term in opinion for term in ('不会对上市公司独立性产生影响','不会因此类交易而对关联方产生依赖',
                                                f'预计{earlier["year"]}年度日常关联交易事项无异议')):
            continue
        for n,body in pages.items():
            if '参照市场价格进行协商确定' in body and '相关交易价格将遵循公允定价原则' in body:
                originals.add((n,publisher[1]))
    if len(originals)!=1:
        return section
    page,publisher=originals.pop()
    revised=(
        '**3. 关联交易的预计定价与执行核验**\n\n'
        f'{publisher}对{earlier["year"]}年度日常关联交易的预计文件列示，拟参照市场价格协商定价'
        f'（保荐核查意见 PDF 第 {page} 页）。[{earlier["sid"]}]该公司审议及保荐意见见本章前文。'
        f'核对{target}实际执行的价格和条件，仍需该公司的合同、结算记录及同条件市场比价。'
    )
    suffix=section[repeated.end():]
    graph_reference=re.match(r'\n\* +(?=[^\n]+控制路径及各段持股比例见本章股权图)',suffix)
    if graph_reference:
        return section[:repeated.start()]+revised+'\n\n'+suffix[graph_reference.end():]
    return section[:repeated.start()]+revised+'\n\n**局限性说明：**'+suffix



_CHARTER_COMMITTEE_NAMES = '战略与可持续发展委员会、审计委员会、提名委员会、薪酬与考核委员会'
_CHARTER_COMMITTEE_RULE = '董事会另行制定各专门委员会的实施细则，规定其职责、议事程序、工作权限等。'
_COMMITTEE_CURRENT_CHARTER = re.compile(
    r'该版章程列示(?P<names>[^。]+?)（章程 PDF 第 (?P<page>\d+) 页）。\[(?P<source>E-[A-F0-9]{12})\]'
)
_COMMITTEE_LEGACY_FINDING = re.compile(
    r'为支撑上述制衡机制的有效运行，公司章程明确了董事会下设多个专门委员会，包括'
    +_CHARTER_COMMITTEE_NAMES+r'及关联交易控制委员会。'
    r'这些委员会协助董事会行使职权，并通过另行制定的实施细则规范职责与议事程序，进一步细化了治理分工。\n\n'
    r'需要指出的是，现有证据仅展示了章程层面的制度设计，即“应然”状态下的控制依据和治理框架。'
    r'关于股东实际持股比例、实际控制人身份及其对董事会席位的实际控制力、以及独立董事在实际运作中的履职情况'
    r'（如是否真正独立于大股东、专门会议的实际召开频率与决议效力等），本次提供的资料片段未包含相关股权登记信息或实际执行记录。'
    r'因此，仅能确认公司具备基于章程规定的制度化制衡底盘，但无法据此判定当前股权结构下的实际控制权集中度或股东间关系的实质稳定性。'
)


def _committee_charters(sources,target,cutoff,indexed_ids):
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    for sid,pages in _exchange_pages(sources,cutoff):
        if (indexed_ids is not None and sid not in indexed_ids) or match_compact(target)+'章程' not in match_compact(pages[1]):
            continue
        for page,raw in pages.items():
            rule=re.search(
                r'第一百三十三条董事会设立('+_CHARTER_COMMITTEE_NAMES+r'(?:、关联交易控制委员会)?)等专门委员会，'
                r'协助董事会行使其职权。'+re.escape(_CHARTER_COMMITTEE_RULE),match_compact(raw))
            if rule:
                yield sid,page,rule[1]


def _committee_rule_note(sid,page):
    return f'章程规定，董事会另行制定委员会实施细则，明确职责、议事程序和工作权限（章程 PDF 第 {page} 页）。[{sid}]'


def project_committee_rules(section,target,sources,cutoff='',*,indexed_ids=None):
    charter=_COMMITTEE_CURRENT_CHARTER.search(section)
    if not charter or section[charter.end():].startswith('章程规定，董事会另行制定'):
        return section
    witness=(charter['source'],int(charter['page']),charter['names'])
    if witness not in _committee_charters(sources,target,cutoff,indexed_ids):
        return section
    return section[:charter.end()]+_committee_rule_note(*witness[:2])+section[charter.end():]


def project_annual_holder_relationship_recap(section, target, sources, cutoff='', *, indexed_ids=None):
    """Tie the shareholder comparisons to one annual table and its relationship notes."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    lead = '截至报告期末，公司前四大股东均为境内非国有法人，且持股较为集中：'
    if lead not in section:
        return section
    rows = re.search(re.escape(lead)+r'\n(?P<rows>(?:\* [^\n]+\n){4})',section)
    if not rows:
        return section
    holders = re.findall(r'\* +\*\*([^*]+)\*\*（简称“[^”]+”）：持股([\d,]+)股，占比([\d.]+)%；其中质押([\d,]+)股。',
                         rows['rows'])
    if len(holders)!=4:
        return section
    expected = ''.join(f'{match_compact(name)}{shares}{percent}质押{pledged}境内非国有法人'
                       for name,shares,percent,pledged in holders)
    witnesses = {}
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=re.search(re.escape(match_compact(target))+r'(20\d{2})年年度报告(?!摘要)',match_compact(pages[1]))
        if not cover:
            continue
        for page,raw in pages.items():
            if expected not in match_compact(raw) or '前十名股东持股情况' not in match_compact(raw):
                continue
            note=match_compact(pages.get(page+2,''))
            if '前十名无限售条件股东持股情况' not in match_compact(pages.get(page+1,'')):
                continue
            if all(term in note for term in ('因受相同控股股东控制而存在关联关系','因受不同控股股东控制',
                    '不了解其他股东之间是否存在关联关系或是否是一致行动人')):
                witnesses[(cover[1],sid,page,page+2)]=True
    witness=_distinct_filing_witness(witnesses,sources)
    if not witness:
        return section
    year,sid,first,last=witness
    revised=section.replace(lead,f'{year}年末，年报列示下列四家股东的持股比例与质押数量（PDF 第 {first}–{last} 页）。[{sid}]',1)
    conclusion=re.compile(r'(?m)^基于现有证据，[^。\n]+的治理底盘表现为核心股东阵营通过共同控股股东及董事交叉任职形成紧密关联，'
                          r'前十大股东中前三大关联方合计持股超过40%，控制权结构相对稳固。然而，对于非核心中小股东之间的潜在一致行动关系，'
                          r'公司未提供进一步核实信息，构成一定的透明度局限。$')
    return conclusion.sub(f'年报所列共同控制关系与交叉任职分开核对。其他股东之间是否存在关联或一致行动关系，'
                          f'按年报保留为未知（PDF 第 {last} 页）。[{sid}]',revised,count=1)


def verified_committee_rule_relocation(section,finding,target,sources,indexed_ids,cutoff=''):
    """Reuse the historical finding only when both editions and retained limits are supported."""
    if not _COMMITTEE_LEGACY_FINDING.fullmatch(str(finding.get('text') or '').strip()):
        return False
    charter=_COMMITTEE_CURRENT_CHARTER.search(section)
    if not charter:
        return False
    sid,page=charter['source'],int(charter['page'])
    required=(
        _committee_rule_note(sid,page), '董事会决议取消关联交易控制委员会，相关工作及职责纳入独立董事专门会议',
        '会议记录可核对公司披露的审议事项。评价独立性及意见采纳情况仍需结合相关表决与执行材料。',
        '股权控制路径', '**2. 股权结构与控制权集中度**',
    )
    if not all(text in section for text in required):
        return False
    from .company_growth_review import _exchange_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    transition=re.search(r'(20\d{2}年\d{1,2}月\d{1,2}日)，董事会决议取消关联交易控制委员会，'
                         r'相关工作及职责纳入独立董事专门会议。\[(E-[A-F0-9]{12})\]',section)
    if not transition or transition[2] not in indexed_ids:
        return False
    relevant=[source for source in sources if evidence_id(source)==transition[2]]
    if not any(match_compact(target) in match_compact(pages[1]) and transition[1] in match_compact(pages[1])
               and any('取消关联交易控制委员会' in match_compact(text)
                       and '相关工作及职责纳入独立董事专门会议' in match_compact(text) for text in pages.values())
               for _,pages in _exchange_pages(relevant,cutoff)):
        return False
    witnesses=set(_committee_charters(sources,target,cutoff,indexed_ids))
    return ((sid,page,_CHARTER_COMMITTEE_NAMES) in witnesses
            and any(old_sid in (finding.get('evidence_ids') or ()) and old_sid!=sid
                    and names==_CHARTER_COMMITTEE_NAMES+'、关联交易控制委员会'
                    for old_sid,_,names in witnesses))



def project_shareholder_governance_disclosures(section, target, sources, cutoff, aliases, official_identifier):
    """Apply the ownership and issuer-governance source projections during report composition."""
    from .company_governance import bind_dedicated_registry_rows
    from .company_pledge_disclosure import project_pledge_disclosures
    from .company_registration_capital import project_primary_capital
    from .company_research_completeness import project_control_period_recaps

    section=project_control_period_recaps(section,target,sources,cutoff)
    section=project_subsidiary_holding_columns(section,target,sources,cutoff)
    section=project_group_holding_examples(section,target,sources,cutoff)
    section=project_related_approval_issuer_scope(section,target,sources,cutoff)
    section=project_interim_holder_disclosure(section,target,sources,cutoff)
    section=project_annual_ranked_holders(section,target,sources,cutoff)
    section=project_board_committee_activity(section,target,sources,cutoff)
    section=project_committee_design_and_activity(section,target,sources,cutoff)
    section=project_annual_holder_relationship_recap(section,target,sources,cutoff)
    section=project_interim_treasury_share_balance(section,target,sources,cutoff)
    section=project_registry_filing_footnotes(section,target,sources,cutoff)
    section=project_related_notice_signature(section,target,sources,cutoff)
    section=project_related_party_control_roles(section,target,sources,cutoff)
    section=project_related_investee_scopes(section,target,sources,cutoff)
    section=bind_dedicated_registry_rows(section,target,
        official_identifier,sources,cutoff)
    section=qualify_related_party_holdings(section,target,sources,aliases,cutoff)
    section, prior_capital=project_primary_capital(section,target,sources,cutoff,seed=True)
    section, prior_pledge=project_pledge_disclosures(section,target,sources,cutoff)
    return section, prior_capital, prior_pledge
