"""Chapter 6: operational disclosures, with cells, periods and stages intact."""
import json
import re
from collections import Counter,defaultdict
from decimal import Decimal
from urllib.parse import urlparse

from .company_evidence import source_body,document_pages,pending_ocr_notice
from .company_governance import cited_evidence_ids
from .company_governance import EID,_table,_filing_period,_period_rank,_primary_filing,compact,get,refs
from .company_history import _issuer_hosts
from .company_financial_statements import fiscal_segment_revenue_rows
from .company_product_releases import product_release_rows

TITLE='主营业务真实经营情况核验'
HEADINGS=('分部门业务运营数据核验表','核心业务板块运营进展核验表','关键经营事实与风险研判')
VERSION='company-business-v3-header-bound-operating-tables'
NUMBER=r'[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
PERCENT=r'[-+]?\d+(?:\.\d+)?%'
DIMENSIONS={'分行业','分产品','分地区','分销售模式'}


_ENTITY_OPERATING_HEADERS=(
    '主体/板块','会计期间','币种及单位','合并范围/持股关系','营业收入 (元)','营业成本 (元)',
    '净利润 (元)','经营活动现金流净额 (元)','关键经营事实与口径说明',
)
_ENTITY_AMOUNT_HEADERS=['主体/板块','会计期间、币种及单位','营业收入','营业成本','净利润','经营活动现金流净额']
_ENTITY_SCOPE_HEADERS=['主体/板块','会计期间','合并范围或持股关系','关键经营事实及口径']


def _keep_reader_cells(headers,records):
    return ['| '+' | '.join(row)+' |' for row in (headers,['---']*len(headers),*records)]


def project_entity_operating_comparison(section):
    """Keep precise currency amounts readable alongside their scope and business notes."""
    header='| '+' | '.join(_ENTITY_OPERATING_HEADERS)+' |'
    table=re.search(r'(?m)^'+re.escape(header)+r'\n\|[^\n]+\|\n(?P<rows>(?:\|[^\n]+\|\n?)+)',section)
    if not table:
        return section
    rows=[tuple(cell.strip() for cell in re.split(r'(?<!\\)\|',line.strip('|')))
          for line in table['rows'].splitlines()]
    if not rows or any(len(row)!=len(_ENTITY_OPERATING_HEADERS) for row in rows):
        return section
    amounts=[(subject,period+'<br>'+currency,revenue,cost,profit,cash)
             for subject,period,currency,scope,revenue,cost,profit,cash,note in rows]
    context=[(subject,period,scope,note) for subject,period,currency,scope,revenue,cost,profit,cash,note in rows]
    financial=_keep_reader_cells(_ENTITY_AMOUNT_HEADERS,amounts)
    details=_keep_reader_cells(_ENTITY_SCOPE_HEADERS,context)
    return section[:table.start()]+'\n'.join(financial+['']+details)+'\n'+section[table.end():]


def _clean(text,target=''):
    text=re.sub(r'--- PDF page \d+ ---',' ',str(text))
    if target:
        text=re.sub(re.escape(target)+r'\s*20\d{2}\s*年(?:半年度|年度)报告(?:全文|摘要)?\s*\d{0,3}',' ',text)
    return text



_GOODWILL_EDUCATION_RECAP = (
    '关于资产组构成变化对经营核验的影响，根据{year}年半年度报告披露，'
    '数智教育业务资产组由原北京红亚华宇科技有限公司与新道科技股份有限公司融合构成。公司在报告期内实现了销售体系统一、'
    '研发资源共用、交付服务一体化及后台职能全面统筹，导致原红亚华宇与新道科技业务无法单独识别现金流入，'
    '故认定为单一资产组进行商誉减值测试。这一调整反映了公司内部管理架构及业务运营模式的实质性整合，'
    '验证了该板块业务运营的协同性与稳定性。'
)

_GOODWILL_GROUP_RECAP = (
    '据{target}{year}年半年度报告披露，公司在商誉减值测试中调整了资产组认定口径：自{year}年起，'
    '将原独立核算的用友政合业务与用友政务业务整合为一个资产组，理由是基于AI技术发展下政务业务对历史票据数据融合、'
    '预算编制及合规审批的需求，双方在客户销售端统一台账与渠道，研发与技术端建立统一架构与底座，'
    '交付服务及后台职能全面统筹，导致现金流入高度一体化且无法单独识别。同时，'
    '公司将原红亚华宇业务与新道科技业务各环节实现深度一体化融合，认定为单一资产组，依据是销售体系高度统一、'
    '研发资源共用、交付服务不可分割及后台职能全面统筹，二者已无法独立产生稳定、可区分的现金流入。'
    '这一调整反映了公司内部对政务及教育板块业务运营稳定性及协同效应的重新评估。'
)


def project_goodwill_group_scope(section, target, sources, cutoff=''):
    """Keep goodwill unit changes separate from trading and cash-flow conclusions."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    citation = r'\[(?P<sid>E-[A-F0-9]{12})\]$'
    education_pattern = re.escape(_GOODWILL_EDUCATION_RECAP.format(year='YYYY'))
    education = re.search(r'(?m)^' + education_pattern.replace('YYYY', r'(?P<year>20\d{2})') + citation, section)
    if not education:
        return section
    year = education['year']
    groups_pattern = re.escape(_GOODWILL_GROUP_RECAP.format(target=target, year=year))
    groups = re.search(r'(?m)^' + groups_pattern + citation, section)
    if not groups or education['sid'] != groups['sid']:
        return section
    title = match_compact(f'{target}{year}年半年度报告')
    disclosures = set()
    for sid, pages in _exchange_pages(sources, cutoff):
        if title not in match_compact(pages[1]):
            continue
        for page, raw in pages.items():
            current = match_compact(raw)
            if ('原红亚华宇业务及新道科技业务已无法单独识别' not in current
                    or '本集团以融合后的业务作为单一资产组' not in current
                    or '销售体系高度统一' not in current or '研发体系资源共用' not in current
                    or '交付服务体系不可分割' not in current or '后台职能管理全面统筹' not in current):
                continue
            following = match_compact(pages.get(page+1, ''))
            government_facts = (
                f'从{year}年开始整合用友政合业务与用友政务业务，形成一个资产组',
                '历史政务票据数据', '预算编制、合规审批', '统一客户台账、报价体系、销售渠道',
                '统一技术架构', '不具备独立产生可辨认现金流入的能力',
            )
            if all(fact in following for fact in government_facts):
                disclosures.add((sid, page))
    cited_disclosures = {entry for entry in disclosures if entry[0] == education['sid']}
    candidates = cited_disclosures or disclosures
    if len(candidates) != 1:
        return section
    sid, page = candidates.pop()
    reference = f'（{year}年中报 PDF 第 {page}–{page+1} 页）。[{sid}]'
    detail = (
        f'{year}年中报披露，公司将红亚华宇与新道科技的数智教育业务合为一个商誉测试资产组，依据是统一销售、共用研发资源、'
        f'统一交付和后台职能。政务业务因历史票据数据整合、预算编制及合规审批等需求，自{year}年起由两个资产组合为一个。'
        f'用友政合与用友政务统一客户台账和销售渠道，整合技术底座、交付和后台职能。'
        f'公司披露，两组各自的原有业务已难以单独辨认现金流入{reference}'
        '评估后续减值风险应分别比较两个合并后资产组的现金流预测和实际回款，单靠划分变化无法判断经营稳定性。'
    )
    # The table already states the education unit; keep the source-bound interpretation in the risk discussion.
    education_end = education.end() + len(section[education.end():]) - len(section[education.end():].lstrip('\n'))
    revisions = [(education.start(), education_end, ''), (groups.start(), groups.end(), detail)]
    for begin, end, replacement in sorted(revisions, reverse=True):
        section = section[:begin] + replacement + section[end:]
    return section


def verified_goodwill_group_relocation(section, finding, chapter_findings, target, sources, indexed_ids, cutoff=''):
    """Check the two replaced observations against their combined, source-bound discussion."""
    from .company_source_review import evidence_id

    education = '关于资产组构成变化对经营核验的影响，'
    government = f'据{target}'
    endings = {
        education: '验证了该板块业务运营的协同性与稳定性。',
        government: '这一调整反映了公司内部对政务及教育板块业务运营稳定性及协同效应的重新评估。',
    }
    old = str(finding.get('text') or '').strip()
    if not any(old.startswith(start) and old.endswith(end) for start, end in endings.items()):
        return False

    matched = []
    for start, end in endings.items():
        candidates = {
            (text, sid)
            for row in chapter_findings
            if row.get('chapter') == 6 and (text := str(row.get('text') or '').strip()).startswith(start) and text.endswith(end)
            for sid in (row.get('evidence_ids') or ())
            if sid in indexed_ids
        }
        if len(candidates) != 1:
            return False
        matched.append(candidates.pop())
    if old not in {text for text, _ in matched}:
        return False

    legacy = '\n\n'.join(f'{text}[{sid}]' for text, sid in matched)
    originals = [source for source in sources if evidence_id(source) in indexed_ids]
    projected = project_goodwill_group_scope(legacy, target, originals, cutoff)
    return projected != legacy and projected in section


def project_disclosed_subsidiary_amounts(section,target,sources,cutoff=''):
    """Retain the operating metrics the annual report discloses for the subsidiaries themselves."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    header='| '+' | '.join(_ENTITY_AMOUNT_HEADERS)+' |'
    table=re.search(r'(?m)^'+re.escape(header)+r'\n\|[^\n]+\|\n(?P<rows>(?:\|[^\n]+\|\n?)+)',section)
    if not table:
        return section
    rows=table['rows'].splitlines()
    year=re.search(r'(20\d{2})年度',rows[0])
    if not year or len(rows)!=2 or f'**{target}**' not in rows[0]:
        return section
    observed=[cell.strip() for cell in rows[1].strip('|').split('|')]
    if len(observed)!=6:
        return section
    note=re.search(r'(?m)^本次提供的证据片段中，仅包含公司整体合并层面的收入、成本及经营性现金流数据，以及一家'
                   r'主要控股子公司[^\n]+$',section[table.end():])
    if not note:
        return section
    year=year[1]
    amount=r'-?\s*\d{1,3}(?:,\d{3})+'
    data_row=re.compile(r'(?P<name>[\u4e00-\u9fff]+(?:\s+[\u4e00-\u9fff]+)?)\s+'
                        +r'\s+'.join([rf'({amount})']*8)+r'(?![\d,])')
    verified=[]
    for sid,pages in _exchange_pages(sources,cutoff):
        if match_compact(target+year+'年年度报告') not in match_compact(pages[1]):
            continue
        for number,raw in pages.items():
            prior=match_compact(pages.get(number-1,''))
            text=' '.join(raw.split())
            if ('重要非全资子公司的主要财务信息' not in prior or '单位：元币种：人民币' not in prior
                    or '本期发生额 上期发生额' not in text):
                continue
            entries={}
            for row in data_row.finditer(text.split('本期发生额 上期发生额',1)[1].split('其他说明',1)[0]):
                name=''.join(row['name'].split())
                revenue,profit,_,cash=(''.join(value.split()) for value in row.groups()[1:5])
                entries[name]=(revenue,profit,cash)
            matched=[values for name,values in entries.items() if name in observed[0]]
            if len(entries)>2 and len(matched)==1 and matched[0][:2]==(observed[2],observed[4]):
                verified.append((sid,number,entries))
    if len(verified)!=1:
        return section
    sid,source_page,entries=verified[0]
    extra=[(name,f'{year}年度<br>人民币元',revenue,'-',profit,cash) for name,(revenue,profit,cash) in entries.items()]
    financial='\n'.join(_keep_reader_cells(_ENTITY_AMOUNT_HEADERS,[]) + [rows[0]]
                        + ['| '+' | '.join(row)+' |' for row in extra])
    caption=(f'子公司收入、净利润和经营活动现金流取自{year}年年报附注（PDF 第 {source_page-1}、{source_page} 页）。[{sid}]'
             '上市公司的合并金额列于首行。')
    remaining=section[table.end():].replace(note[0],
        '上述年报附注列出各法人主体的财务数据。业务部门的利润、经营现金流及集团内部交易抵销明细仍需另按同一期间核对。',1)
    return section[:table.start()]+financial+'\n\n'+caption+'\n'+remaining


def _annual_subsidiary_profiles(pages):
    formatted=r'\d{1,3}(?:,\d{3})+'
    tail=re.compile(rf'(?m)^[ \t]*(?P<stake>\d{{1,3}}\.\d{{2}})[ \t]+(?P<revenue>{formatted})[ \t]+'
                    rf'(?P<assets>[\d,]+(?:[ \t]*\r?\n[ \t]*\d{{1,2}})?)[ \t]+(?P<profit>-?{formatted})[ \t]*$')
    for page,raw in pages.items():
        if not all(term in ''.join(raw.split()) for term in ('主要控股参股公司分析','公司直接持股比例','净利润')):
            continue
        start=0
        for row in tail.finditer(raw):
            text=''.join(raw[start:row.start()].split())
            start=row.end()
            text=re.split(r'净亏损[）)][（(]元[）)]',text)[-1]
            identity=re.search(rf'(?P<name>[\u4e00-\u9fffA-Za-z（）()·]{{4,45}}?有限公司)(?P<capital>{formatted})',text)
            assets=''.join(row['assets'].split())
            if not identity or not re.fullmatch(formatted,assets):
                continue
            activity=re.match(r'([^。]{2,35}?(?:行业|培训服务))',text[identity.end():])
            if activity:
                yield row['revenue'],row['profit'],identity['name'],identity['capital'],row['stake'],assets,activity[1],page


def project_subsidiary_profile_context(section,target,sources,cutoff='',*,indexed_ids=None):
    """Link legal names, holding scope and balance figures to the corresponding annual rows."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    header='| '+' | '.join(_ENTITY_SCOPE_HEADERS)+' |'
    table=re.search(r'(?m)^'+re.escape(header)+r'\n\|[^\n]+\|\n(?:\|[^\n]+\|\n?)+',section)
    financial=re.search(r'(?m)^\| 主体/板块 \| 会计期间、币种及单位 \| 营业收入 \| 营业成本 \| 净利润 \| 经营活动现金流净额 \|'
                        r'\n\|[^\n]+\|\n(?P<rows>(?:\|[^\n]+\|\n?)+)',section)
    if not table or not financial:
        return section
    rows=[tuple(cell.strip() for cell in line.strip('|').split('|')) for line in financial['rows'].splitlines()[1:]]
    year=re.search(r'子公司收入、净利润和经营活动现金流取自(20\d{2})年年报附注',section)
    if not year or not rows or any(len(row)!=6 for row in rows):
        return section
    year=year[1]
    amounts={(row[2],row[4]):row[0] for row in rows}
    additions=[]
    for sid,pages in _exchange_pages(sources,cutoff):
        if (indexed_ids is not None and sid not in indexed_ids) or match_compact(target+year+'年年度报告') not in match_compact(pages[1]):
            continue
        for revenue,profit,name,capital,stake,assets,activity,page in _annual_subsidiary_profiles(pages):
            short=amounts.get((revenue,profit))
            if not short or short in table[0] or name in table[0]:
                continue
            note=f'{activity}。期末总资产{assets}元，注册资本{capital}元（PDF 第 {page} 页）。[{sid}]'
            additions.append((name,f'{year}年度',f'上市公司直接持股{stake}%',note))
    if not additions or len({row[0] for row in additions})!=len(additions):
        return section
    return section[:table.end()].rstrip('\n')+'\n'+'\n'.join(_keep_reader_cells(_ENTITY_SCOPE_HEADERS,additions)[2:])+'\n'+section[table.end():]


def verified_operating_entity_relayout(section,finding,target,sources,indexed_ids,cutoff=''):
    """Recheck every original row against the two delivered tables and the issuer's source."""
    from .company_growth_review import _exchange_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    prior=str(finding.get('text') or '').strip()
    original,_,limits=prior.partition('\n\n')
    rows=original.splitlines()
    if not rows or rows[0]!='| '+' | '.join(_ENTITY_OPERATING_HEADERS)+' |':
        return False
    if len(rows)==4 and '一家主要控股子公司' in limits:
        seed=prior
    elif len(rows)==5 and '两家主要控股子公司' in limits:
        seed='\n'.join(rows[:-1])+ '\n\n'+limits.replace('两家主要控股子公司','一家主要控股子公司',1)
    else:
        return False
    citations=set(finding.get('evidence_ids') or []) & indexed_ids
    proofs=[item for item in sources if evidence_id(item) in citations]
    split=project_entity_operating_comparison(seed)
    projected=project_disclosed_subsidiary_amounts(split,target,proofs,cutoff)
    if projected==split:
        return False
    revised=project_subsidiary_profile_context(projected,target,proofs,cutoff,indexed_ids=indexed_ids)
    if revised.strip() not in section:
        return False
    values=tuple(cell.strip() for cell in rows[-1].strip('|').split('|'))
    if len(values)!=9 or any(values[i]!='-' for i in (5,7)):
        return False
    subject,period,unit,scope,revenue,_,profit,_,note=values
    name=re.fullmatch(r'\*\*([^*]+)\*\*<br>\(控股子公司\)',subject)
    stake=re.fullmatch(r'直接持股([\d.]+)%',scope)
    detail=re.fullmatch(r'1\. 主营([^。]+)。<br>2\. 总资产([\d,]+)元。<br>3\. 注册资本([\d,]+)元。',note)
    if not all((name,stake,detail)) or unit!='人民币<br>元':
        return False
    return any(name[1] in {company,re.sub(r'(?:股份有限公司|有限责任公司|有限公司)$','',company)}
               and capital==detail[3] and direct==stake[1] and assets==detail[2]
               and activity==detail[1] and sales==revenue and result==profit
               and match_compact(target+period.replace('年度','年年度报告')) in match_compact(pages[1])
               for _,pages in _exchange_pages(proofs,cutoff)
               for sales,result,company,capital,direct,assets,activity,_ in _annual_subsidiary_profiles(pages))


def _unit(text):
    m=re.search(r'单位\s*[:：]\s*((?:(?:人民币|美元|港元|欧元|日元|英镑|RMB|CNY|USD|HKD|US\$)\s*)?(?:亿|万|千)?元|(?:万|千)?(?:美元|港元|欧元|吨|辆|件|台)|(?:USD|HKD|RMB|CNY|US\$)(?:[\x27’]000|\s+(?:thousand|million|billion)s?)?)',text,re.I)
    return m[1] if m else ''


def _money_value(record, key):
    currency=record.get('currency','');unit=record['unit']
    return (currency if currency and currency not in unit else '')+record[key]+unit


def _cell(value):
    return re.sub(r'\s+','',value or '')


def _prose(value):
    text=re.sub(r'\s+',' ',value or '').strip()
    return re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])','',text)


def _num(value):
    return bool(re.fullmatch(NUMBER,compact(value)))


def _pct(value):
    return bool(re.fullmatch(PERCENT,compact(value)))


def _periods(header,period):
    years=re.findall(r'(20\d{2})年',compact(header))
    y=re.search(r'20\d{2}',period)
    if len(years)>=2 and years[0]!=years[1]:
        if y and max(years[:2])!=y[0]:return None
        return years[0]+'年',years[1]+'年'
    if y and '本报告期' in compact(header) and '上年同期' in compact(header):
        return period,period.replace(y[0],str(int(y[0])-1),1)
    return None


def revenue_rows(raw,period,target=''):
    """Bound the composition table; numeric signatures survive PDF wrapping.

    This fallback requires two-decimal money cells. Vector grids below also
    handle delimited integer amounts without guessing flat integer boundaries.
    """
    text=compact(_clean(raw,target)).replace('|','')
    start=text.find('营业收入构成')
    if start<0:return []
    section=re.split(r'[（(]2[）)]|占公司营业收入或营业利润|营业收入比上年同期增减',text[start:])[0]
    unit=_unit(raw[raw.find('营业收入构成'):raw.find('营业收入构成')+400])
    periods=_periods(section[:400],period)
    if not unit or not periods:return []
    money=r'[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}'
    signature='('+money+')('+PERCENT+')('+money+')('+PERCENT+')('+PERCENT+')'
    rows=[];dimension='合计'
    for chunk in re.split(r'(分行业|分产品|分地区|分销售模式)',section):
        if chunk in DIMENSIONS:dimension=chunk;continue
        for m in re.finditer(r'([^%]{1,120}?)'+signature,chunk):
            label=m[1].strip('-:：')
            if dimension=='合计':
                if '营业收入合计' not in label:continue
                label='营业收入合计'
            elif re.search(r'同比|金额|占营业收入',label):continue
            a,share,b,prior_share,change=m.groups()[1:]
            if periods[0]>periods[1]:current,previous,ratio,previous_ratio=a,b,share,prior_share
            else:current,previous,ratio,previous_ratio=b,a,prior_share,share
            rows.append({'kind':'revenue','dimension':dimension,'entity':label,'value':current,'previous_value':previous,
                         'share':ratio,'previous_share':previous_ratio,'yoy':change,'unit':unit,
                         'period':period,'value_period':max(periods),'previous_period':min(periods),
                         'evidence_quote':m[0],'page':None})
    return mark_subcategories(rows)


def vector_financial_rows(pages,period):
    rows=[];dimension='';active=False;unit='';periods=None;last_page=0;mode=''
    for page in pages:
        if page['page']>last_page+1:active=False;dimension='';mode=''
        for table in page.get('tables') or []:
            head=''.join(compact(c) for row in table[:3] for c in row if c)
            if '占营业收入' in head and ('金额' in head):
                periods=_periods(head,period);unit=_unit(page['text']);active=bool(periods and unit);dimension='合计'
                mode='revenue'
            elif '营业成本' in head and '毛利率' in head:
                mode='margin';active=False;dimension='';unit=_unit(page['text']) or unit
            for row in table:
                cells=[_cell(c) for c in row if c and compact(c)]
                if len(cells)==1 and cells[0] in DIMENSIONS:dimension=cells[0]
                if mode=='margin' and unit and len(cells)==7 and dimension and _num(cells[1]) and _num(cells[2]) and all(_pct(x) for x in cells[3:]):
                    rows.append({'kind':'margin','dimension':dimension,'entity':cells[0],'value':cells[1],
                                 'cost':cells[2],'margin':cells[3],'revenue_yoy':cells[4],
                                 'cost_yoy':cells[5],'margin_change_source':cells[6],'unit':unit,
                                 'period':period,'page':page['page'],'evidence_quote':' | '.join(cells)})
                if mode=='revenue' and active and len(cells)==6 and _num(cells[1]) and _pct(cells[2]) and _num(cells[3]) and all(_pct(x) for x in cells[4:]):
                    label=cells[0]
                    if label=='营业收入合计':dimension='合计'
                    if not dimension:continue
                    a,share,b,prior_share,change=cells[1:]
                    if periods[0]>periods[1]:current,previous,ratio,previous_ratio=a,b,share,prior_share
                    else:current,previous,ratio,previous_ratio=b,a,prior_share,share
                    rows.append({'kind':'revenue','dimension':dimension,'entity':label,'value':current,'previous_value':previous,
                                 'share':ratio,'previous_share':previous_ratio,'yoy':change,'unit':unit,'period':period,
                                 'value_period':max(periods),'previous_period':min(periods),'page':page['page'],
                                 'evidence_quote':' | '.join(cells)})
        last_page=page['page']
    return mark_subcategories(rows)


def main_business_margin_rows(pages, period):
    """Read the seven-column operating table without guessing percentage units.

    Some issuer forms print bare numbers under explicit (%) column headers and
    express the last column in percentage points. Keep that last wording intact.
    Labels and values may wrap within a physical page; quotes remain contiguous.
    """
    result=[]
    money=r'[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}'
    point=r'个\s*百\s*分\s*点'
    change=rf'(?:(?:增加|减少|下降|上升)\s*{NUMBER}\s*{point}|{NUMBER}\s*(?:{point}|[%％]))'
    row_pattern=re.compile(
        r'(?m)^[ \t]*(?![^\n]*(?:毛利率|营业收入|营业成本|增减))'
        r'(?![（(]\s*[%％]\s*[）)][ \t]*(?:\n|$))'
        r'(?!单位\s*[:：]|币种\s*[:：])'
        r'(?P<label>[^\n]{1,100}?(?:\n[^\n]{1,100}?)?)\s+'
        rf'(?P<value>{money})\s+(?P<cost>{money})\s+'
        rf'(?P<margin>{NUMBER}[%％]?)\s+(?P<revenue_yoy>{NUMBER}[%％]?)\s+'
        rf'(?P<cost_yoy>{NUMBER}[%％]?)\s+(?P<change>{change})(?=\s|$)')
    caption=re.compile(r'(?m)^[ \t]*主营业务(?P<dimension>分行业|分产品|分地区|分销售模式)情况[ \t]*$')
    for page in pages:
        raw=page['text']
        headings=list(caption.finditer(raw))
        for index, heading in enumerate(headings):
            stop=headings[index+1].start() if index+1<len(headings) else len(raw)
            section=raw[heading.end():stop]
            matches=list(row_pattern.finditer(section))
            if not matches:continue
            first_row_start=heading.end()+matches[0].start()
            for row in matches:
                header=section[:matches[0].start()]
                compact_header=compact(header)
                percent_headers=(r'毛利率[（(][%％][）)]',
                    r'营业收入比上年(?:同期)?增减[（(][%％][）)]',
                    r'营业成本比上年(?:同期)?增减[（(][%％][）)]')
                if not all(re.search(pattern,compact_header) for pattern in percent_headers):continue
                unit_markers=list(re.finditer(r'单位\s*[:：]',raw[:first_row_start]))
                if not unit_markers:continue
                unit_start=unit_markers[-1].start();unit_context=raw[unit_start:first_row_start]
                unit=_unit(unit_context)
                if not unit:continue
                currency_matches=list(re.finditer(r'币种\s*[:：]\s*(人民币|美元|港元|欧元|日元|英镑)',unit_context))
                currency=currency_matches[-1][1] if currency_matches else ''
                unit_quote=unit_context.split('\n',1)[0].strip()
                label=_prose(row['label'])
                if not label or len(label)>80:continue
                def percent(name):return row[name].replace('％','%').removesuffix('%')+'%'
                result.append({'kind':'margin','dimension':heading['dimension'],'entity':label,
                    'value':row['value'],'cost':row['cost'],'margin':percent('margin'),
                    'revenue_yoy':percent('revenue_yoy'),'cost_yoy':percent('cost_yoy'),
                    'margin_change_source':compact(row['change']),'unit':unit,'currency':currency,
                    'period':period,'page':page['page'],'evidence_quote':row[0].strip(),
                    'context_quote':raw[heading.start():first_row_start].strip(),
                    'context':{'unit_quote':unit_quote,
                               'currency_quote':currency_matches[-1][0] if currency_matches else ''},
                    'percentage_basis':'百分比单位由原表列头明示；毛利率变动保留原文，不把百分点改为相对增幅。'})
    return result


def mark_subcategories(rows):
    """Resolve explicit '其中' branches only when both year sums reconcile."""
    for i,row in enumerate(rows):
        if row['kind']!='revenue' or not row['entity'].startswith(('其中：','其中:')) or not i:continue
        parent=rows[i-1]
        if parent['kind']!='revenue' or parent['dimension']!=row['dimension']:continue
        branch=[];current=Decimal(0);prior=Decimal(0)
        for child in rows[i:i+12]:
            if child['kind']!='revenue' or any(child.get(k)!=parent.get(k) for k in ('dimension','unit','period')):break
            try:
                current+=Decimal(child['value'].replace(',',''));prior+=Decimal(child['previous_value'].replace(',',''))
                total=Decimal(parent['value'].replace(',',''));old=Decimal(parent['previous_value'].replace(',',''))
            except Exception:break
            branch.append(child)
            if current==total and prior==old:
                for record in branch:record['parent_entity']=parent['entity']
                break
            if current>total or prior>old:break
        row.setdefault('parent_entity',parent['entity'])  # Explicit first subrow.
    return rows


def project_rows(pages,period):
    """Read only the actual progress column; stitch explicit continuations."""
    rows=[];active=False;last_page=0
    for page in pages:
        stop=re.search(r'公司研发人员情况|公司研发投入情况',compact(page['text']))
        if page['page']>last_page+1 or (stop and stop.start()<150):active=False
        for table in page.get('tables') or []:
            header=''.join(compact(c) for row in table[:2] for c in row if c)
            is_project='项目进展' in header and '项目目的' in header and '拟达到' in header
            if is_project:active=True
            elif active and not (page['page']==last_page+1 and len(table[0])==5):active=False
            if not active:continue
            for row_index,raw_row in enumerate(table):
                cells=[_prose(c) for c in raw_row]
                nonempty=[c for c in cells if c]
                if '项目进展' in ''.join(nonempty) or not nonempty:continue
                if len(cells)==5 and not cells[0] and cells[2] and rows and row_index==0 and page['page']==last_page+1:
                    rows[-1]['progress']=_prose(rows[-1]['progress']+' '+cells[2])
                    rows[-1]['evidence_quote']=rows[-1]['progress']
                    rows[-1]['pages'].append(page['page'])
                    continue
                if len(nonempty)!=5:continue
                name,purpose,progress,goal,impact=nonempty
                # PDF tables can add empty grid slivers on one page and use
                # five real columns on the next. At the page boundary require
                # an unfinished preceding sentence AND a fragment name; a
                # complete new project must never be attached by proximity.
                if (rows and row_index==0 and page['page']==last_page+1
                        and rows[-1]['pages'][-1]==last_page
                        and len(compact(name))<=6
                        and not re.search(r'[。！？；;]$',rows[-1]['progress'])
                        and re.search(r'(?:[年月日至，,、]|开始|进行|完成了|搭|首款|的)$',compact(rows[-1]['progress']))):
                    previous=rows[-1]
                    previous['entity']=_cell(previous['entity']+name)
                    for field,value in [('purpose',purpose),('progress',progress),('goal',goal),('impact',impact)]:
                        previous[field]=_prose(previous.get(field,'')+value)
                    previous['evidence_quote']=previous['progress']
                    previous['pages'].append(page['page'])
                    continue
                if name in {'目名称','主要研发项目名称'} or len(name)>100 or len(progress)<8:continue
                rows.append({'kind':'project','entity':_cell(name),'purpose':purpose,'progress':progress,'goal':goal,'impact':impact,
                             'period':period,'page':page['page'],'pages':[page['page']],
                             'evidence_quote':progress,'mode':'公司项目进展披露／非独立性能测试'})
        last_page=page['page']
        if stop:active=False
    for row in rows:
        row['status']=project_status(row['progress'])
        row['timing_note']=timing_note(row['progress'],period)
        row['after_period']=bool(row['timing_note'])
        row['fact']=row['entity']+'：'+row['progress']
    return rows


def project_status(text):
    text=compact(text)
    if re.search(r'尚未|未完成|未投产|未上市',text):return '尚未完成相应节点'
    if re.search(r'预计|计划|拟|将于|规划|即将|未来将',text):
        return '阶段进展与后续计划并存，未将计划视为完成' if re.search(r'完成|达到|发布|交付|量产|投产|通线|下线|应用验证|新增应用|运行',text) else '计划／拟议'
    if re.search(r'交付|量产|规模化生产|投产|通线|下线',text):return '原文记载交付/生产动作；产能与商业成果另核'
    if re.search(r'发布|上市',text):return '原文记载发布/上市动作；不等于销量或量产'
    return '研发阶段或公司技术自述；实际效果待核验'


def timing_note(text,period):
    text=_cell(text);year=re.search(r'20\d{2}',period)
    if not year:return ''
    year=int(year[0]);end=6 if '半年度' in period else 3 if '第一季度' in period else 9 if '第三季度' in period else 12
    dates=list(re.finditer(r'(20\d{2})年(?:([01]?\d)月)?',text))
    if any(int(m[1])>year or (int(m[1])==year and m[2] and int(m[2])>end) for m in dates):
        return '包含报告期后日期，不计为报告期内完成'
    months={'一':1,'二':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9,'十':10,'十一':11,'十二':12}
    if end<12:
        for m in re.finditer(r'(十一|十二|[一二三四五六七八九十]|1[012]|0?[1-9])月',text):
            if any(d.start()<=m.start()<d.end() for d in dates):continue
            value=months[m[1]] if m[1] in months else int(m[1])
            if value>end:return '含晚于报告期末的月份，年份按原文核对，不计为报告期内完成'
    return ''


def production_rows(pages,period):
    rows=[];annual=False;monthly=False;unit='';capacity_note=''
    for page in pages:
        text=compact(page['text'])
        note=re.search(r'产能状况指[^。]{1,100}',text)
        if note:capacity_note=note[0]
        for table in page.get('tables') or []:
            head=''.join(compact(c) for row in table[:3] for c in row if c)
            if '本月' in head and '本年累计' in head and '产量' in head and '销量' in head:
                monthly=True;annual=False;unit=_unit(page['text'])
            elif '快报产量' in head and '快报销量' in head and '上年同期' in head:
                annual=True;monthly=False;unit=_unit(page['text'])
            for raw_row in table:
                cells=[_cell(c) for c in raw_row if c and compact(c)]
                if annual and unit and len(cells)==7 and all(_num(cells[i]) for i in (1,2,4,5)) and _pct(cells[3]) and _pct(cells[6]):
                    rows.append({'kind':'production','entity':cells[0].lstrip('-'),'period':period,'unit':unit,
                                 'produced':cells[1],'previous_produced':cells[2],'production_yoy':cells[3],
                                 'sold':cells[4],'previous_sold':cells[5],'sales_yoy':cells[6],
                                 'page':page['page'],'evidence_quote':' | '.join(cells),'mode':'年报产销披露，非终端零售/上险'})
                if monthly and unit and len(cells)==11 and all(_num(cells[i]) for i in (1,2,3,4,6,7,8,9)) and _pct(cells[5]) and _pct(cells[10]):
                    rows.append({'kind':'monthly','entity':cells[0].lstrip('-'),'period':period,'unit':unit,
                                 'produced':cells[1],'previous_produced':cells[2],'cumulative_produced':cells[3],
                                 'previous_cumulative_produced':cells[4],'production_yoy':cells[5],
                                 'sold':cells[6],'previous_sold':cells[7],'cumulative_sold':cells[8],
                                 'previous_cumulative_sold':cells[9],'sales_yoy':cells[10],
                                 'page':page['page'],'evidence_quote':' | '.join(cells),'mode':'月度产销快报，未视为审计确认/终端零售'})
    for row in rows:
        row['capacity_note']=capacity_note
        row['fact']=row['entity']+'：产量'+row['produced']+row['unit']+'，销量'+row['sold']+row['unit']
        if row['kind']=='monthly':row['fact']+='；本年累计销量'+row['cumulative_sold']+row['unit']
    return rows


def _issuer(source,target,hosts):
    meta=get(source,'source_metadata',{}) or {};raw=str(get(source,'content'));host=(urlparse(str(get(source,'url'))).hostname or '').lower().removeprefix('www.')
    if meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:return False
    if _primary_filing(source,target):return True
    exchange=any(host==d or host.endswith('.'+d) for d in ('szse.cn','sse.com.cn','cninfo.com.cn','hkexnews.hk'))
    return (exchange or host in hosts) and bool(re.search(re.escape(compact(target))+r'(?:[（(][^）)]{0,25}[）)])?(?:20\d{2}年|关于)',compact(raw[:1600])))


def operating_updates(pages,period,target):
    """Literal issuer operating updates, separate from table measurements."""
    rows=[]
    for page in pages:
        if page['page']>80:break
        text=_cell(_clean(page['text'],target))
        # Do not parse the annual R&D table twice through its flattened text.
        if any('项目进展' in ''.join(str(c) for row in t[:2] for c in row) for t in page.get('tables') or []):continue
        for sentence in re.split(r'(?<=[。；])',text):
            if not (40<=len(sentence)<=700):continue
            if not re.search(r'本公司|本集团|我们',sentence):continue
            if not re.search(r'工厂|基地|生产线|产线|生产设施',sentence):continue
            if not re.search(r'投产|下线|交付|开通|奠基|扩产|在建|建设|规划',sentence):continue
            if not re.search(r'\d|一月|二月|三月|四月|五月|六月|七月|八月|九月|十月|十一月|十二月',sentence):continue
            rows.append({'kind':'operating_update','entity':'产线/基地进展','period':period,'page':page['page'],
                         'fact':sentence,'evidence_quote':sentence,'status':project_status(sentence),
                         'timing_note':timing_note(sentence,period),
                         'mode':'公司经营自述，开工/首车下线/投产/交付分开，非独立现场核验'})
    return rows


def build_business_package(cleaned,target,sources=None,*,limit=50000,as_of=''):
    by_url=defaultdict(list)
    for card in cleaned.get('facts') or []:
        if isinstance(card,dict) and EID.fullmatch(str(card.get('evidence_id') or '')):by_url[str(card.get('source_url') or '')].append(card)
    hosts=_issuer_hosts(sources,target);records=[];counts=Counter()
    for source in sources or []:
        raw,origin=source_body(source);url=str(get(source,'url'))
        cards=[c for c in by_url[url] if c.get('eligible_for_report') is not False and c.get('entity_match') not in {'mismatch','ambiguous','out_of_scope'} and c.get('source_entity_validation')!='rejected']
        direct=[c for c in cards if c.get('evidence_scope')=='target_direct']
        # A clipped broad excerpt can lose a footer's full legal name and be
        # auto-labelled noise. Keep that card excluded. New native dated fields
        # may use its locator only after independent full-page attribution;
        # rejected entities, untruncated/atomic exclusions and summaries stay out.
        clipped=[c for c in by_url[url] if c.get('claim_type')=='source_excerpt'
                 and c.get('evidence_scope')=='noise' and c.get('entity_match')=='unknown'
                 and c.get('text_origin')=='retrieved_content' and '[truncated]' in str(c.get('fact') or '')
                 and not c.get('source_entity_validation') and not c.get('exclusion_reason') and not c.get('rejected_reason')]
        release_locator=direct[0] if direct else clipped[0] if clipped else None
        if release_locator:
            for row in product_release_rows(source,target,as_of):
                row.update(evidence_id=release_locator['evidence_id'],evidence_ids=[release_locator['evidence_id']],source_url=url,
                           source_title=release_locator.get('source_title',''),evidence_scope='target_direct',eligible_for_risk_scoring=False)
                if not direct:
                    row['locator_recovery']='Original broad clipped source_excerpt remains excluded; new dated native fields and full-page copyright independently bound'
                    counts['clipped_release_original_fields_recovered']+=1
                records.append(row)
        if origin=='discovery_summary' or not _issuer(source,target,hosts):continue
        if not cards:continue
        card=cards[0];period=_filing_period({'content':raw,'title':''})
        if not period:
            m=re.search(r'20\d{2}\s*年\s*\d{1,2}\s*月产销快报',raw[:1600])
            period=compact(m[0]).replace('产销快报','') if m else ''
        if not period:continue
        pages=document_pages(source)
        financial=vector_financial_rows(pages,period)
        revenue=[r for r in financial if r['kind']=='revenue'] or revenue_rows(raw,period,target)
        native_margins=main_business_margin_rows(pages,period)
        native_keys={(r['page'],r['dimension'],compact(r['entity'])) for r in native_margins}
        margins=native_margins+[r for r in financial if r['kind']=='margin' and
            (r['page'],r['dimension'],compact(r['entity'])) not in native_keys]
        rows=revenue+margins+fiscal_segment_revenue_rows(pages,target,period)+project_rows(pages,period)+production_rows(pages,period)+operating_updates(pages,period,target)
        extraction=(get(source,'source_metadata',{}) or {}).get('document_extraction') or {}
        counts['table_pages_pending']+=len((extraction.get('business_tables') or {}).get('pending_pages') or [])
        counts['empty_grid_pages']+=len((extraction.get('business_tables') or {}).get('empty_grid_pages') or [])
        counts['omitted_document_pages']+=int(extraction.get('omitted_pages') or 0)
        counts['needs_ocr_pages']+=len(extraction.get('needs_ocr_pages') or [])
        for row in rows:
            if row['kind']=='revenue':row['fact']=row['dimension']+'，'+row['entity']+'：收入'+row['value']+row['unit']+'，占比'+row['share']+'，上年同期'+row['previous_value']+row['unit']+'，同比'+row['yoy']
            elif row['kind']=='margin':row['fact']=row['dimension']+'，'+row['entity']+'：收入'+_money_value(row,'value')+'，营业成本'+_money_value(row,'cost')+'，毛利率'+row['margin']
            row.update(evidence_id=card['evidence_id'],evidence_ids=[card['evidence_id']],source_url=url,source_title=card.get('source_title',''),evidence_scope='target_direct')
            records.append(row)
    # Merge mirrors, retain exact period/dimension/unit and any true conflicts.
    unique=[];seen={}
    for row in records:
        data={k:v for k,v in row.items() if k not in {'source_url','source_title','evidence_id','evidence_ids','page','pages','evidence_quote','evidence_scope'}}
        key=json.dumps(data,ensure_ascii=False,sort_keys=True)
        if key in seen:
            seen[key]['evidence_ids']=list(dict.fromkeys(seen[key]['evidence_ids']+row['evidence_ids']));counts['duplicate_claim']+=1
        else:seen[key]=row;unique.append(row)
    groups=defaultdict(list)
    for row in unique:
        if row['kind']!='operating_update':groups[(row['kind'],row['period'],row.get('dimension'),row['entity'],row.get('unit'))].append(row)
    conflicts=[]
    for key,group in groups.items():
        if len(group)>1:
            conflicts.append({'kind':key[0],'period':key[1],'entity':key[3],'evidence_ids':list(dict.fromkeys(e for r in group for e in r['evidence_ids']))})
            for row in group:row['conflict']=True
    periods=sorted({r['period'] for r in unique if r['kind'] in {'revenue','margin'}},key=_period_rank,reverse=True)
    annual=next((p for p in periods if '年度' in p and '半年度' not in p),None)
    interim=next((p for p in periods if '半年度' in p),None)
    selected_periods={p for p in (annual,interim) if p}
    latest=periods[0] if periods else None
    selected=[r for r in unique if r['kind'] in {'revenue','margin'} and r['period'] in selected_periods
              and (r.get('dimension') in {'分产品','合计'} or (r['period']==latest and r.get('dimension') in {'分地区','分销售模式'}))]
    segment_rows=[r for r in unique if r['kind']=='segment_revenue']
    if segment_rows:
        latest_segment=max((r['period'] for r in segment_rows),key=_period_rank)
        selected.extend(r for r in segment_rows if r['period']==latest_segment)
    selected.extend(sorted([r for r in unique if r['kind']=='product_release'],key=lambda r:r['release_date'],reverse=True)[:8])
    projects=sorted([r for r in unique if r['kind']=='project'],key=lambda r:_period_rank(r['period']),reverse=True)
    # Cover original table pages and stages before filling the remaining slots;
    # first-N rows can omit whole business lines at the end of a filing.
    names=set();covered_pages=set();covered_stages=set();ordered=[]
    for r in projects:
        original_pages={(r['period'],page) for page in r.get('pages') or [r['page']]}
        if original_pages-covered_pages:
            ordered.append(r);covered_pages.update(original_pages)
    for r in projects:
        if r['status'] not in covered_stages:ordered.append(r);covered_stages.add(r['status'])
    for r in ordered+projects:
        if r['entity'] not in names and len(names)<12:
            selected += [x for x in projects if x['entity']==r['entity'] and x['period']==r['period']]
            names.add(r['entity'])
    updates=sorted([r for r in unique if r['kind']=='operating_update'],key=lambda r:_period_rank(r['period']),reverse=True)
    selected+=updates[:6]
    for kind in ('production','monthly'):
        rows=[r for r in unique if r['kind']==kind]
        if rows:
            if kind=='monthly':newest=max(rows,key=lambda r:tuple(map(int,re.findall(r'\d+',r['period']))))['period']
            else:newest=max(rows,key=lambda r:_period_rank(r['period']))['period']
            eligible=[r for r in rows if r['period']==newest and not r['entity'].startswith(('轿车','SUV','MPV','客车','其他'))]
            totals=[r for r in eligible if r['entity'] in {'合计','总计'}]
            if totals:
                eligible=[r for r in eligible if r in totals or not any(all(r.get(k)==t.get(k) for k in ('produced','sold','cumulative_produced','cumulative_sold')) for t in totals)]
            selected += eligible[:6]
    delivered=[]
    for r in selected:
        if len(json.dumps(delivered+[r],ensure_ascii=False))<max(0,limit-3500):delivered.append(r)
        else:counts['budget_excluded']+=1
    gaps=['核对产品级订单、交付/验收、发票及回款；财务披露不替代业务真实性独立验证。',
          '核对设计产能、可用产能、实际产量和统计期间；不把产量列当设计产能，不据此计算100%利用率。',
          '研发进展、拟达到目标、预计上市及商业化收入分开；报告期后动作不计为报告期内完成。',
          '集团分产品统计不等于部门账或单个业务独立营收，不拆分未单独披露业务的独立收入。']
    if not any(r['kind']=='project' for r in delivered):gaps.append('研发项目进度尚未取得可绑定原表单元格的记录，不能由投入、专利或宣传补写量产。')
    if counts['table_pages_pending']:gaps.append('部分业务表格页尚待单元格提取/原页核对，未选到数据不等于企业未披露。')
    if counts['empty_grid_pages']:gaps.append('部分候选页未识别出向量网格；文字可读也不等于表格单元格已绑定，需补做版面核对。')
    if counts['omitted_document_pages']:gaps.append('部分原件因提取上限尚未覆盖全文；本章仅使用已取得原页，不把未提取部分视为无披露。')
    if counts['needs_ocr_pages']:gaps.append(pending_ocr_notice(sources,'原件含低文字页，尚未实际执行OCR；嵌入文本/向量表格提取不能代表扫描页已识别。'))
    if conflicts:gaps.append('同主体、期间、维度与单位的来源记录存在差异，保留各值及出处，需核对重述、范围或版本；未择一认定。')
    if counts['clipped_release_original_fields_recovered']:gaps.append('原宽泛节选因截断未绑定目标而被自动排除，仍保留原排除状态；本章仅从完整归档重新绑定日期块和页脚署名，不将宽泛节选或宣传性能作为已核经营结论。')
    from .company_selection_audit import selection_audit
    return {'version':VERSION,'target_name':target,'facts':delivered,'information_gaps':gaps,
            'selection_audit':selection_audit(records,delivered),
            'conflicts':conflicts,
            'diagnostic':{'candidate_claims':len(records),'delivered_claims':len(delivered),
                          'by_kind':dict(Counter(r['kind'] for r in delivered)),'filters':dict(counts)}}


def render_business(package):
    records=package['facts'];lines=['## 6. '+TITLE,'','### '+HEADINGS[0],'']
    revenue=[r for r in records if r['kind']=='revenue' and r['dimension']!='合计']
    margins=defaultdict(list)
    for r in records:
        if r['kind']=='margin':margins[(r['period'],r['dimension'],r['entity'],r['unit'])].append(r)
    if revenue:
        rows=[]
        for r in revenue:
            candidates=margins.get((r['period'],r['dimension'],r['entity'],r['unit']),[])
            margin=candidates[0] if len(candidates)==1 and not candidates[0].get('conflict') and not r.get('conflict') else None
            values='收入'+r['value']+r['unit']+'；占营业收入'+r['share']+'；源表同比'+r['yoy']
            if margin and margin['value']==r['value']:values+='；毛利率'+margin['margin']
            citation=refs(r)+(f"（物理页{r['page']}）" if r.get('page') else '')
            if margin and margin['value']==r['value'] and margin['page']!=r.get('page'):citation+='；毛利率'+refs(margin)+f"（物理页{margin['page']}）"
            boundary='同口径来源差异待核，未择一' if r.get('conflict') else '集团披露口径，非单一部门台账'
            if r.get('parent_entity'):boundary+='；包含在“'+r['parent_entity']+'”中，勿与上级加总'
            rows.append([r['dimension']+'：'+r['entity'],r['period'],values,boundary,citation])
        lines+=_table(['市场/业务范围','期间','源表数据','核验边界','来源'],rows)
        lines+=['','分产品、分地区、销售模式各为不同观察维度；同表总项与“其中”子项不能相加。各期名称/范围按原表保留，名称变化不视为完全可比。']
    elif any(r['kind']=='segment_revenue' for r in records):
        lines+=['原件按报告分部列示收入，见下表；报告分部不直接当产品类别或单个部门台账。']
    elif margins:
        lines+=['原件按主营业务分类列示收入、成本及毛利率，按各表的期间与维度分别核对。']
    else:lines+=['尚未形成可核对的分产品收入表，不能把评级预估或经营范围当实际收入。']
    unpaired=[r for r in records if r['kind']=='margin' and (r.get('percentage_basis') or not revenue) and not any(
        all(r.get(k)==s.get(k) for k in ('period','dimension','entity','unit','value')) for s in revenue)]
    if unpaired:
        lines+=['','主营业务原表收入、成本和毛利率（不由比例倒推金额）：','']
        lines+=_table(['市场/业务范围','期间','源表数据','核验边界','来源'],[
            [r['dimension']+'：'+r['entity'],r['period'],
             '收入'+_money_value(r,'value')+'；营业成本'+_money_value(r,'cost')+'；毛利率'+r['margin']+
             '；收入同比'+r['revenue_yoy']+'；成本同比'+r['cost_yoy']+'；毛利率变动原文：'+r['margin_change_source'],
             '同口径来源差异待核，未择一' if r.get('conflict') else '原表业务分类，不等于单一部门台账；百分点与相对增幅分开。',
             refs(r)+(f"（物理页{r['page']}）" if r.get('page') else '')] for r in unpaired])
    segments=[r for r in records if r['kind']=='segment_revenue']
    if segments:
        lines+=['','原件财年分部收入与合并调节（人民币原列）：','']
        lines+=_table(['原表顶层分部／调节行','财年期间','本期','上期','来源'],[
            [r['entity'],r['period'],r['value']+r['unit']+'人民币',r['previous_value']+r['unit']+'人民币',refs(r)+f"（物理页{r['page']}）"] for r in segments])
        lines+=['','表内分部、未分摊及抵消按原表逐年勾稽至合并收入；分部间抵消前收入不能直接相加当外部客户收入。已排除嵌套业务明细，美元换算列未参与比较。未由收入差额推毛利、产能或订单兑现。']
        for note in dict.fromkeys(r['reclassification_note'] for r in segments if r.get('reclassification_note')):
            lines+=['','原表范围／重分类说明：“'+note+'”。跨期比较使用该表已列示口径，不能将旧分部名称直接拼接。']
        for note in dict.fromkeys(r['source_translation_note'] for r in segments if r.get('source_translation_note')):
            lines+=['','原文件版本说明：“'+note+'”。']
    releases=[r for r in records if r['kind']=='product_release']
    if releases:
        lines+=['','带日期的产品发布自述（页面页脚自署目标企业版权，非独立商业化核验）：','']
        lines+=_table(['发布页日期','标题原文','发布页原文（公司自述）','边界及来源'],[
            [r['release_date'],r['entity'],r['release_description'],'署名不等于独立真实性/性能核验；'+refs(r)] for r in releases])
        lines+=['','发布、开源或预览版上线分别按原文保留，不当作已实现收入、付费客户、订单、实际交付、独立性能测试或公司商业化能力评分。相关服务可能由目标及关联公司共同运营，单体收入、合同及收款主体仍需分别核对。']
    lines+=['','**生产与销售数量核对**','']
    production=[r for r in records if r['kind'] in {'production','monthly'}]
    if production:
        lines+=_table(['范围','期间','当期产量','当期销量','累计及同比口径','性质／来源'],[
            [r['entity'],r['period'],r['produced']+r['unit'],r['sold']+r['unit'],
             ('本年累计销量'+r['cumulative_sold']+r['unit']+'；累计销量同比'+r['sales_yoy']) if r['kind']=='monthly' else '销量较上年同期'+r['sales_yoy'],
             r['mode']+'；'+refs(r)] for r in production])
        notes=list(dict.fromkeys(r['capacity_note'] for r in production if r.get('capacity_note')))
        for note in notes:lines+=['','原表注释：“'+note+'”。该字段不作为设计产能，未据此计算产能利用率。']
        lines+=['','年报、半年报、单月快报与本年累计分开；快报披露不当作审计确认或终端零售/上险。产销差额也不能直接当库存变动。表内总计与下级分类互有包含，不能逐行相加。']
    else:lines+=['本章尚未形成可绑定期间和单位的产销表，产量、产能、交付和终端销量分别待核。']
    lines+=['','### '+HEADINGS[1],'']
    projects=[r for r in records if r['kind']=='project']
    if projects:
        lines+=_table(['技术/项目','披露期与动作时点','项目进展栏原文（公司自述）','阶段边界','来源'],[
            [r['entity'],r['period']+('；'+r['timing_note'] if r['after_period'] else ''),r['progress'],r['status'],
             refs(r)+'（物理页'+','.join(map(str,r['pages']))+'）'] for r in projects])
        lines+=['','上表只使用“项目进展”栏；“拟达到的目标”和“预计影响”未转写为已实现结果。性能、零失效、领先等表述仍为公司自述，需试验条件、样本及外部测试核验。研发投入及资本化见第四章，未由高投入推导商业化效率。']
    else:lines+=['项目级研发/投产进度尚待原表核对，未用目标栏、专利数量或产品官图补写已量产。']
    updates=[r for r in records if r['kind']=='operating_update']
    if updates:
        lines+=['','生产设施进展另按公司经营自述列示；首车下线、周年交付和在建不互相替代，也不证明设计产能达产。','']
        for r in updates:lines+=['- '+r['period']+'：'+r['fact']+'（'+r['status']+('；'+r['timing_note'] if r['timing_note'] else '')+'）'+refs(r)+f"（物理页{r['page']}）"]
    lines+=['','### '+HEADINGS[2],'']
    for r in records:
        if r.get('conflict') and r['kind']=='margin':
            lines+=['- 同口径来源差异待核，未择一：'+r['period']+'，'+r['fact']+'。'+refs(r)+f"（物理页{r['page']}）"]
    for r in records:
        if r['kind']=='margin' and r['dimension']=='分产品':
            try:divergence=Decimal(r['cost_yoy'].rstrip('%'))>Decimal(r['revenue_yoy'].rstrip('%'))
            except Exception:divergence=False
            if divergence and not r.get('conflict'):lines+=['- '+r['period']+'，'+r['entity']+'收入同比'+r['revenue_yoy']+'、营业成本同比'+r['cost_yoy']+'，毛利率'+r['margin']+'；成本变动率高于收入变动率，经营效益仍需结合毛利及其他费用核对。'+refs(r)]
    lines+=['- 经营登记、产品图片和技术发布不能证明订单、实际交付及收款；缺少某一明细也不能直接判定声量大销量弱、海外产能脱节或重炒作轻业务。',
            '','**经营数据的资料限制**','']+['- '+g for g in package['information_gaps']]
    return '\n'.join(lines)


def business_errors(text,package):
    errors=[]
    if text.strip()!=render_business(package).strip():errors.append('第六章出现未受原始业务数据支持的改写')
    allowed={eid for r in package['facts'] for eid in r['evidence_ids']}
    if set(cited_evidence_ids(text))-allowed:errors.append('第六章存在未知证据编号')
    if not package['facts']:errors.append('第六章没有可核对的经营数据')
    return errors



def project_operating_disclosures(section, target, sources, cutoff=""):
    """Apply the issuer-backed business projections used in report composition."""
    from .company_governance_resolution import project_prior_related_trade_direction
    from .company_financial_review import (
        cite_interim_development_policy, project_annual_quarter_summary, project_cloud_margin_attribution,
        project_annual_financing_cash_attribution, project_annual_operating_cash_pressure,
        project_annual_operating_metric_basis, project_bond_operating_margin, project_annual_deducted_profit,
        project_contract_breakdown_table, project_industry_cost_prior_comparison,
        project_construction_cost_scope, project_interim_rd_spending, project_main_business_comparatives,
        project_interim_cash_basis, project_liquidity_stock_scope, project_operating_cost_scope,
        project_segment_disclosure_scope,
        project_unstated_occupation_balance,
    )

    section=project_prior_related_trade_direction(section,target,sources,cutoff)
    section=project_contract_breakdown_table(section,target,sources,cutoff)
    section=project_cloud_margin_attribution(section,target,sources,cutoff)
    section=project_annual_financing_cash_attribution(section,target,sources,cutoff)
    section=project_annual_operating_cash_pressure(section,target,sources,cutoff)
    section=project_industry_cost_prior_comparison(section,target,sources,cutoff)
    section=project_main_business_comparatives(section,target,sources,cutoff)
    section=project_annual_operating_metric_basis(section,target,sources,cutoff)
    section=project_bond_operating_margin(section,target,sources,cutoff)
    section=project_annual_deducted_profit(section,target,sources,cutoff)
    section=project_entity_operating_comparison(section)
    section=project_disclosed_subsidiary_amounts(section,target,sources,cutoff)
    section=project_subsidiary_profile_context(section,target,sources,cutoff)
    section=project_goodwill_group_scope(section,target,sources,cutoff)
    section=cite_interim_development_policy(section,target,sources,cutoff)
    section=project_interim_rd_spending(section,target,sources,cutoff)
    section=project_segment_disclosure_scope(section,target,sources,cutoff)
    section=project_construction_cost_scope(section,target,sources,cutoff)
    section=project_liquidity_stock_scope(section,target,sources,cutoff)
    section=project_operating_cost_scope(section,target,sources,cutoff)
    section=project_interim_cash_basis(section,target,sources,cutoff)
    section=project_unstated_occupation_balance(section,target,sources,cutoff)
    section=project_annual_quarter_summary(section,target,sources,cutoff)
    return section
