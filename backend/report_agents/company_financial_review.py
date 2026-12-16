"""Check explicit financing amounts and loan directions against cited facts."""
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from urllib.parse import urlparse

from .company_task_batches import digest


NUMBER = r'\d+(?:[,，]\d{3})*(?:\.\d+)?'
UNIT = r'亿元|万元|元'
IPO = r'首次公开发行(?:股票)?|IPO'
IPO_TOTAL = re.compile(rf'(?:募集资金|募资)总额\s*(?:为|是|[:：])?\s*({NUMBER})\s*({UNIT})')
IPO_CLAIM = re.compile(
    rf'(?:{IPO})(?:的|实际|共|最终|\s)*'
    rf'(?:(?:募集资金|募资)总额(?:为|是|[:：])?\s*({NUMBER})\s*({UNIT})'
    rf'|({NUMBER})\s*({UNIT})(?:的)?(?:募集资金|募资)(?:全额|全部))')
PLAN_TABLE = re.compile(
    rf'单位\s*[:：]\s*({UNIT})[\s\S]{{0,1000}}?拟用募集资金投入金额'
    rf'[\s\S]{{0,1800}}?^\s*合计[ \t]+((?:{NUMBER}[ \t]+)*{NUMBER})[ \t]*$', re.M)
LOAN = re.compile(
    rf'(?:^|[,，。；;\n])\s*(?:(?P<year>(?:19|20)\d{{2}})年[度份]?\s*)?'
    rf'(?P<borrower>[\w（）()·]{{2,36}}?)(?:向[^,，。；;\n]{{1,28}}?时)?'
    rf'(?:向|从|自)(?P<lender>[\w（）()·]{{2,36}}?)(?:处)?\s*'
    rf'借(?:款|入)\s*(?P<amount>{NUMBER})\s*(?P<unit>{UNIT})')
RELATION_PREFIX = re.compile(r'^(?:直接|间接)?(?:控股股东|关联方|全资子公司|子公司|母公司|股东)(?=.{2,}$)')
ATTRIBUTABLE_PROFIT = r'归属于(?:上市公司股东|母公司所有者)的净利\s*润'
PROFIT_LINE = re.compile(rf'(?:加\s*[:：]\s*)?本期{ATTRIBUTABLE_PROFIT}\s+([-+]?{NUMBER})\s+([-+]?{NUMBER})$')
COMPARATIVE_GAP = re.compile(
    rf'^\|[^|]*\|\s*{ATTRIBUTABLE_PROFIT}\s*\|\s*([-+]?{NUMBER})\s*元\s*\|\s*'
    r'(?:未直接提供上年数|未列示上年数)\s*\|[^|]*\|\s*(20\d{2})年度\s*;\s*人民币\s*;\s*合并报表\s*\|')
_PERIOD_END=r'20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日'
_COMMITMENT_TABLE=re.compile(rf'资产负债表日存在的对外重要承诺[、,]性质[、,]金额[ \t]*\n'
    rf'\s*(?P<current>{_PERIOD_END})[ \t]+(?P<prior>{_PERIOD_END})[ \t]*\n'
    rf'\s*资本承诺[ \t]+(?P<capital>{NUMBER})[ \t]+(?P<prior_capital>{NUMBER})[ \t]*\n'
    rf'\s*投资承诺[ \t]+(?P<investment>{NUMBER})[ \t]*\n'
    rf'\s*合计[ \t]+(?P<total>{NUMBER})[ \t]+(?P<prior_total>{NUMBER})(?=\s|$)')
_COMMITMENT_CLAIM=re.compile(rf'截至\s*(?P<date>{_PERIOD_END})[，,]\s*'
    rf'(?P<subject>本集团|本公司|集团|公司)?资本承诺(?:为)?\s*(?P<capital>{NUMBER})\s*(?P<capital_unit>{UNIT})[，,]\s*'
    rf'投资承诺(?:为)?\s*(?P<investment>{NUMBER})\s*(?P<investment_unit>{UNIT})'
    rf'(?:[，,]\s*合计(?:为)?\s*(?P<total>{NUMBER})\s*(?P<total_unit>{UNIT}))?'
    r'(?:[，,]\s*(?:显示|说明|表明)[^。；;，,！？\n]+)?')


def money(number, unit):
    return Decimal(number.replace(',', '').replace('，', '')) * {'元': 1, '万元': 10000, '亿元': 100000000}[unit]


def quarterly_operating_cash_fact(sources, target, indexed_ids, year, month):
    """Return the original group cash row for the requested cumulative period."""
    from .company_diligence import exchange, issuer_heading
    from .company_evidence import document_pages
    from .company_financial_statements import interim_operating_cash_flow
    from .company_source_review import evidence_id

    candidates = []
    for source in sources:
        eid = evidence_id(source)
        if eid not in indexed_ids or not exchange(source):
            continue
        pages = document_pages(source)
        if not issuer_heading(pages, target):
            continue
        found = interim_operating_cash_flow(pages, target, year, month)
        if found:
            candidates.append((*found, eid))
    if len({row[:2] for row in candidates}) != 1:
        return None
    current, prior, page, quote, eid = min(candidates, key=lambda row: row[-1])
    return {'current':current, 'previous':prior, 'page':page, 'quote':quote, 'evidence_id':eid}


def supplement_quarterly_cash_flow(section, sources, target, indexed_ids, *, condensed=False):
    """Add cumulative operating cash next to the quarter's existing financial discussion."""
    required = r'(?=[^\n]*归母|[^\n]*归属于)' if condensed else r'(?=[^\n]*营业收入)'
    paragraph = re.search(
        r'(?m)^(?=[^#|\n])'+required+r'[^\n]*?(20\d{2})\s*年\s*(?:第\s*三\s*季度报告|前\s*三\s*季度)[^\n]+$', section)
    if not paragraph:
        return section
    year = int(paragraph[1])
    fact = quarterly_operating_cash_fact(sources, target, indexed_ids, year, 9)
    if not fact:
        return section
    current, previous = fact['current'], fact['previous']
    if condensed:
        divisor = Decimal(100_000_000)
        current_rounded, previous_rounded = (f'{(v/divisor).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP):f}'
                                            for v in (current,previous))
        line = (f'{year}年前三季度合并经营现金流净额为{current_rounded}亿元，上年同期为{previous_rounded}亿元。'
                f'[{fact["evidence_id"]}]')
        existing_amount = (fr'(?:净额为\s*{re.escape(current_rounded)}|净流出\s*{re.escape(current_rounded.lstrip("-"))})\s*亿元'
                           if current < 0 else fr'(?:净额为|净流入)\s*{re.escape(current_rounded)}\s*亿元')
        if re.search(r'经营(?:活动)?现金流[^。\n]{0,24}'+existing_amount,paragraph[0]):
            return section
    else:
        line = (f'{year}年1–9月合并经营活动现金流净额为{current:,f}元，'
                f'上年同期为{previous:,f}元（人民币，未经审计；三季报 PDF 第 {fact["page"]} 页）。'
                f'[{fact["evidence_id"]}]')
    # Already disclosed (possibly formatted in 亿元) in a sourced cash paragraph.
    if line in section or any(re.search(fr'{year}年(?:1[–—-]9月|前三季度).*?(?:合并)?经营活动(?:产生的)?现金流', block)
                              and str(current).replace('-', '') in block.replace(',', '') for block in section.splitlines()):
        return section
    return section[:paragraph.end()]+'\n\n'+line+section[paragraph.end():]


def lead_latest_quarter_in_operations(section, sources, target, indexed_ids):
    """Move the verified current quarter ahead of older operating tables."""
    from .company_evidence import document_pages
    from .company_governance import get
    from .company_source_review import evidence_id

    blocks=section.split('\n\n')
    heading='### 分部门业务运营数据核验表'
    if heading not in blocks:
        return section
    start=blocks.index(heading)+1
    if start>=len(blocks):
        return section
    earlier=re.match(r'\| [^\n]*?(20\d{2})年度[^\n]*\|',blocks[start])
    if not earlier:
        return section
    paragraph=re.compile(
        rf'^根据{re.escape(target)}(?P<year>20\d{{2}})年第三季度报告[^\n]*?'
        rf'营业收入(?P<revenue>{NUMBER})万元[^\n]*?净亏损(?:额)?为(?P<loss>{NUMBER})万元')
    latest=[]
    for index,block in enumerate(blocks[start+1:],start+1):
        match=paragraph.match(block)
        if match and int(match['year'])>int(earlier[1]) and index+1<len(blocks):
            latest.append((match['year'],index,match['revenue'],match['loss']))
    if not latest:
        return section
    year,index,revenue,loss=max(latest)
    months={'第一季度':3,'半年度':6,'第三季度':9,'年度':12}
    for source in sources:
        if evidence_id(source) not in indexed_ids:
            continue
        title=re.sub(r'\s+', '', str(get(source,'title') or ''))
        period=re.search(r'(20\d{2})年(第一季度|半年度|第三季度|年度)报告',title)
        if target in title and period and (int(period[1]),months[period[2]])>(int(year),9):
            return section
    cash=quarterly_operating_cash_fact(sources,target,indexed_ids,int(year),9)
    if not cash:
        return section
    sid=cash['evidence_id']
    current,prior=cash['current'],cash['previous']
    expected=(f'{year}年1–9月合并经营活动现金流净额为{current:,f}元，'
              f'上年同期为{prior:,f}元（人民币，未经审计；三季报 PDF 第 {cash["page"]} 页）。[{sid}]')
    if blocks[index+1].strip()!=expected:
        return section
    native=any(f'公司前三季度实现营业收入{revenue}万元' in text and f'净亏损额为{loss}万元' in text
               for source in sources if evidence_id(source)==sid for page in document_pages(source)
               for text in [re.sub(r'\s+', '',page['text'])])
    if not native:
        return section
    return '\n\n'.join([
        *blocks[:start], f'#### 最新经营数据（{year}年前三季度）', blocks[index], blocks[index+1],
        '#### 历史年度与中期对照', *blocks[start:index], *blocks[index+2:],
    ])


def clarify_contract_revenue_scope(section, sources, target, indexed_ids):
    """Keep the contract breakdown distinct from consolidated revenue and cost."""
    from .company_evidence import document_pages, source_body
    from .company_governance import cited_evidence_ids, compact, get
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id

    total_pattern=re.compile(rf'(?m)^\s*合计[ \t]+({NUMBER})[ \t]+({NUMBER})(?=[ \t\r\n]|$)')
    claim=re.compile(rf'(?P<year>20\d{{2}})年度[^。\n]*营业收入合计(?:为)?(?P<revenue>{NUMBER})元'
                     rf'[，,]营业成本合计(?:为)?(?P<cost>{NUMBER})元')
    marker='合同分类表小计'
    blocks=section.split('\n\n')
    archive=[]
    hosts=None
    for index,block in enumerate(blocks):
        current=claim.search(block)
        if not current or marker in block or not all(k in block for k in ('按商品类型','按地区分类')):
            continue
        cited=set(cited_evidence_ids(block))
        if not cited:
            continue
        hosts=hosts if hosts is not None else _issuer_hosts(sources,target)
        title=compact(target)+current['year']+'年年度报告'
        candidate_bodies={source_body(source)[0] for source in sources
                          if evidence_id(source) in cited and compact(get(source,'title'))==title}
        evidence=set()
        for source in sources:
            sid=evidence_id(source)
            if (sid not in indexed_ids or compact(get(source,'title'))!=title or not issuer(source,target,hosts)
                    or (sid not in cited and source_body(source)[0] not in candidate_bodies)):
                continue
            pages=document_pages(source)
            for prior,following in zip(pages,pages[1:]):
                heading='营业收入、营业成本的分解信息'
                if following['page']!=prior['page']+1 or heading not in prior['text']:
                    continue
                summary,breakdown=prior['text'].split(heading,1)
                combined=total_pattern.search(summary)
                subtotal=total_pattern.search(following['text'].split('其他说明',1)[0])
                if not ((combined and subtotal) and '合同分类' in breakdown and '按经营地区分类' in breakdown
                        and '按销售渠道分类' in compact(following['text'])):
                    continue
                actual=tuple(money(value,'元') for value in combined.groups())
                if actual!=tuple(money(current[k],'元') for k in ('revenue','cost')):
                    continue
                contract=tuple(money(value,'元') for value in subtotal.groups())
                if actual!=contract and all(0<sub<=full for sub,full in zip(contract,actual)):
                    evidence.add((prior['page'],following['page'],contract,sid))
        if len({entry[:3] for entry in evidence})!=1:
            continue
        first,last,(revenue,cost),sid=min(evidence)
        distinction=(f'上述商品与地区数据来自年报的合同分类表。{marker}为营业收入{revenue:,}元、'
                     f'营业成本{cost:,}元，与前述合并报表总额分列（年报 PDF 第 {first}–{last} 页）。[{sid}]')
        blocks[index]=block+distinction
        archive.append(block)
    return '\n\n'.join(blocks),archive


_CONTRACT_BREAKDOWN_PARAGRAPH = re.compile(
    r'(?m)^(?P<year>20\d{2})年度[^\n]*?公司实现营业收入合计[^\n]*?按商品类型分解[^\n]*?'
    r'按地区分类[^\n]*?合同分类表小计[^\n]*?\[(?P<sid>E-[0-9A-F]{12})\]$'
)


def _original_contract_breakdown(target,year,sources,cutoff,indexed_ids,preferred=None):
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    income_labels=('主营业务','其他业务','合计')
    product_labels=('许可销售及技术服务收入','金融服务收入','外购商品销售','其他')
    area_labels=('中国境内','中国境外')

    def read_group(block,labels,columns):
        results=[]
        for label in labels:
            pattern=re.escape(label).replace('及技术服务',r'及技术\s*服务')
            row=re.search(rf'(?m)^\s*{pattern}[ \t]+'+r'[ \t]+'.join([f'({NUMBER})']*columns),block)
            if not row:
                return None
            results.append((label,*row.groups()))
        return results

    def agrees(rows,total):
        return all(sum(money(row[i],'元') for row in rows)==money(value,'元') for i,value in enumerate(total,1))

    matches={}
    cover=re.compile(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)')
    for sid,pages in _exchange_pages(sources,cutoff):
        if (indexed_ids is not None and sid not in indexed_ids) or not cover.search(match_compact(pages[1])):
            continue
        for page,raw in pages.items():
            combined,heading,breakdown=raw.partition('营业收入、营业成本的分解信息')
            products,label,regions=breakdown.partition('按经营地区分类')
            if not (heading and label and '合同分类' in breakdown):
                continue
            income=read_group(combined,income_labels,4)
            product=read_group(products,product_labels,2)
            area=read_group(regions,area_labels,2)
            subtotal=read_group(pages.get(page+1,'').split('其他说明',1)[0],('合计',),2)
            if not all((income,product,area,subtotal)):
                continue
            if (agrees(income[:2],income[-1][1:]) and agrees(product,subtotal[0][1:]) and agrees(area,subtotal[0][1:])
                    and tuple(money(x,'元') for x in income[-1][1:3]) != tuple(money(x,'元') for x in subtotal[0][1:])):
                key=(page,tuple(income),tuple(product),tuple(area),subtotal[0])
                matches.setdefault(key,set()).add(sid)
    if len(matches)!=1:
        return None
    (page,income,product,area,subtotal),ids=next(iter(matches.items()))
    return (preferred if preferred in ids else min(ids),page,income,product,area,subtotal)


def _contract_breakdown_tables(year,facts):
    from .company_governance import _table

    sid,page,income,product,area,subtotal=facts
    annual=_table(['合并口径（元）',f'{year}年收入',f'{year}年成本',f'{int(year)-1}年收入',f'{int(year)-1}年成本'],income)
    contract=_table(['划分口径', '项目', f'{year}年收入（元）', f'{year}年成本（元）'],
                     [('商品',*row) for row in product]+[('地区',*row) for row in area]+[('小计',*subtotal)])
    locating=f'年报原表（PDF 第 {page}、{page+1} 页）。[{sid}]'
    return ('**合并营业收入与营业成本**\n\n'+'\n'.join(annual)+'\n\n'
            f'**{year}年合同分类表**\n\n'+'\n'.join(contract)+'\n\n'
            '商品和地区分别对同一合同小计进行分类。合并报表总额与合同分类小计分列。'+locating)


_CONTRACT_TABLE_LOCATOR = re.compile(
    r'(?m)^\*\*(?P<year>20\d{2})年合同分类表\*\*[\s\S]{1,1600}?'
    r'合并报表总额与合同分类小计分列。年报原表（PDF 第 \d+、\d+ 页）。\[(?P<sid>E-[0-9A-F]{12})\]'
)


def project_contract_breakdown_table(section,target,sources,cutoff='',*,indexed_ids=None):
    claim=_CONTRACT_BREAKDOWN_PARAGRAPH.search(section)
    locator=claim or _CONTRACT_TABLE_LOCATOR.search(section)
    if not locator:
        return section
    year=locator['year']
    facts=_original_contract_breakdown(target,year,sources,cutoff,indexed_ids,locator['sid'])
    if not facts:
        return section
    tables=_contract_breakdown_tables(year,facts)
    if claim:
        result=section[:claim.start()]+tables+section[claim.end():]
    elif tables in section:
        result=section
    else:
        return section
    product_summary=re.compile(
        rf'(?m)^在利润与收入方面，(?P<profit>{year}年度归属于母公司所有者的净利润[^\n。]+。)'
        r'营业收入按商品类型分解显示[：:](?P<products>[^\n。]+)。'
        rf'上述数据均对应{year}会计年度，币种为人民币，单位为元。(?P<ref>\[E-[0-9A-F]{{12}}\])$')
    duplicate=product_summary.search(result,locator.start())
    if not duplicate:
        return result
    pairs=[(label,amount) for label,amount,_ in facts[3]]
    expected='，'.join(label+('' if label.endswith('收入') else '收入')+amount+'元' for label,amount in pairs)
    if pairs[-1][0]=='其他' and duplicate['products'].replace(' ', '')==expected:
        result=result[:duplicate.start()]+duplicate['profit']+duplicate['ref']+result[duplicate.end():]
    return result


def verified_contract_product_relocation(section,old,target,sources,indexed_ids,cutoff=''):
    """Confirm that a shortened paragraph's product amounts survived in the sourced table."""
    if not old.startswith('在利润与收入方面，'):
        return False
    locator=_CONTRACT_TABLE_LOCATOR.search(section)
    if not locator or locator['sid'] not in indexed_ids:
        return False
    facts=_original_contract_breakdown(target,locator['year'],sources,cutoff,{locator['sid']},locator['sid'])
    if not facts:
        return False
    tables=_contract_breakdown_tables(locator['year'],facts)
    if tables not in section:
        return False
    combined=tables+'\n\n'+old
    aligned=project_contract_breakdown_table(combined,target,sources,cutoff,indexed_ids={locator['sid']})
    remaining=aligned.removeprefix(tables+'\n\n')
    return aligned!=combined and remaining in section



def verified_contract_breakdown_table(section,finding,target,sources,indexed_ids,cutoff=''):
    old=finding['text'].strip()
    year=re.search(r'(20\d{2})年度',old)
    if (not year or not all(phrase in old for phrase in ('按商品类型分解','主营业务收入','营业成本'))
            or not re.search(r'按(?:经营)?地区分类',old)):
        return False
    locator=re.search(r'合并报表总额与合同分类小计分列。年报原表（PDF 第 \d+、\d+ 页）。\[(E-[0-9A-F]{12})\]',section)
    if not locator or locator[1] not in indexed_ids:
        return False
    facts=_original_contract_breakdown(target,year[1],sources,cutoff,{locator[1]},locator[1])
    if not facts or _contract_breakdown_tables(year[1],facts) not in section:
        return False
    _,_,income,products,areas,_=facts
    totals={row[0]:row[1:] for row in income}
    for label,values in [('营业收入合计',totals['合计'][::2]),('营业成本合计',totals['合计'][1::2]),
                         ('主营业务收入',totals['主营业务'][::2]),('主营业务成本',totals['主营业务'][1::2]),
                         ('其他业务收入',totals['其他业务'][::2]),
                         *((row[0],row[1:]) for row in (*products,*areas))]:
        lookup=label
        if label.endswith('合计') and label not in old:
            lookup='合计营业'+label[2:4]
        if lookup not in old:
            continue
        for match in re.finditer(rf'{re.escape(lookup)}(?:的收入最高，达|收入为?|为)?({NUMBER})元(?:（成本({NUMBER})元）)?',old):
            if match[1] not in values or (match[2] and match[2]!=values[-1]):
                return False
    numbers=set(re.findall(r'(?<![\d,])\d{1,3}(?:,\d{3})+(?=元)',old))
    return bool(numbers and numbers <= {amount for row in (*income,*products,*areas) for amount in row[1:]})


_UNSTATED_OCCUPATION_BALANCE = re.compile(
    r'(?m)^(\|[^|\n]*\|\s*非经营性资金占用\s*\|\s*)期末余额为0（小计/总计均为斜杠或空）'
    r'(\s*\|[^|\n]*\|[^|\n]*\|\s*(?P<year>20\d{2})年度[^|\n]*专项审计报告附表\s*\|\s*I-[0-9A-Fa-f]+\s*)\|$'
)


def project_unstated_occupation_balance(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep blank currency cells blank, even when other columns display slashes."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    found=_UNSTATED_OCCUPATION_BALANCE.search(section)
    if not found:
        return section
    year=found['year']
    title=match_compact(target+year+'年度非经营性资金占用及其他关联资金往来情况表')
    parties=('现控股股东、实际控制人及其附属企业','前控股股东、实际控制人及其附属企业','其他关联方及其附属企业')
    blank_pattern=''.join(party+r'非经营性占用非经营性占用小计[/／]{5}' for party in parties)+r'总计[/／]{5}'
    witnesses=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        for number,raw in pages.items():
            text=match_compact(raw)
            header,marker,cells=text.partition('占用形成原因占用性质')
            entries,continuation,_=cells.partition('其他关联资金往来')
            if (title in header and marker and continuation and re.search(r'单位[：:]万元',header)
                    and year+'年期末占用资金余额' in header and re.fullmatch(blank_pattern,entries)):
                witnesses.add((sid,number))
    if len(witnesses)!=1:
        return section
    sid,page=witnesses.pop()
    state='期末占用资金余额栏空白'
    revised=found[1]+state+found[2].rstrip()+f'（专项表 PDF 第 {page} 页） [{sid}] |'
    return section[:found.start()]+revised+section[found.end():]


_QUARTER_SUMMARY = re.compile(
    r'(?m)^根据(?P<target>[^。\n]+?)(?P<year>20\d{2})年年度报告摘要，'
    r'(?P<body>[^。\n]+。)上述数据币种为人民币，单位为元，'
    r'会计期间为(?P=year)年各季度，合并范围及调整口径详见年报附注。(?P<annual>[^\n]+)\[(?P<sid>E-[0-9A-F]{12})\]$'
)





def cite_interim_development_policy(section, target, sources, cutoff=''):
    """Add the accounting-note locator only when both policy rows match the original."""
    from .company_evidence import document_pages, get
    from .company_diligence import exchange
    from .company_source_review import evidence_id
    from .company_text import match_compact

    rows=list(re.finditer(r'(?m)^\| \*\*(研发支出会计政策|无形资产摊销（影响利润）)\*\* \| ([^|\n]+) \| 依据'
        r'(20\d{2})年半年度报告披露[^|\n]+\| (I-[0-9a-f]{16}) \|$',section,re.I))
    if len(rows)!=2 or len({row[3] for row in rows})!=1 or {row[1] for row in rows}!={'研发支出会计政策','无形资产摊销（影响利润）'}:
        return section
    year=rows[0][3]
    life=next(row[2] for row in rows if row[1]=='无形资产摊销（影响利润）')
    expected_life=('直线法摊销','软件著作权使用寿命5-10年','云应用系统平台使用寿命5年','软件使用权10年或按合同年限','土地使用权50年')
    if not all(key in life for key in expected_life):
        return section
    results=set()
    for source in sources:
        meta=get(source,'source_metadata') or {}
        if not exchange(source) or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:
            continue
        published=re.search(r'/(20\d{2}-\d{2}-\d{2})/',str(get(source,'url')))
        if not published or cutoff and published[1]>cutoff:
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        if not any(match_compact(target+year+'年半年度报告') in t for n,t in pages.items() if n<=2):
            continue
        anchors=('无形资产在使用寿命内采用直线法摊销','土地使用权50年','软件著作权5-10年',
                 '软件使用权10年/按合同规定的年限','云应用系统平台5年','其他1-10年',
                 '研究阶段的支出，于发生时计入当期损益','技术上具有可行性','具有完成该无形资产并使用或出售的意图',
                 '能够证明其有用性','有足够的技术、财务资源和其他资源支持','开发阶段的支出能够可靠地计量',
                 '不满足上述条件的开发支出，于发生时计入当期损益')
        results.update((evidence_id(source),n) for n,t in pages.items() if all(key in t for key in anchors))
    if len({page for _,page in results})!=1:
        return section
    sid,page=min(results)
    descriptions={
        '研发支出会计政策':'研究支出当期费用化；开发支出须同时满足技术可行性、使用或出售意图、市场或内部有用性、资源支持及可靠计量才资本化，其余当期费用化。',
        '无形资产摊销（影响利润）':'按直线法摊销。软件著作权5–10年，云应用系统平台5年，软件使用权10年或合同约定年限，土地使用权50年，其他1–10年。',
    }
    for row in reversed(rows):
        replacement=(f'| **{row[1]}** | {descriptions[row[1]]} | {year}年半年报集团会计政策 | '
                     f'PDF 第 {page} 页 [{sid}] |')
        section=section[:row.start()]+replacement+section[row.end():]
    return section


_ADJUSTED_REVENUE = re.compile(
    rf'(?m)^\| \*\*收入与利润调整口径\*\* \| 扣除与主营业务无关的业务收入和不具备商业实质的收入后的营业收入为'
    rf'(?P<amount>{NUMBER})元。 \| 依据(?P<year>20\d{{2}})年年度报告披露；币种为人民币，单位为元。'
    r'该数据反映了经调整后的核心业务收入规模。 \| I-[0-9a-f]{16} \|$'
)
_INDUSTRY_COST_SHARE = re.compile(
    rf'(?m)^\| \| 产品及服务成本构成 \| 实施运维人员成本等占云与软件总成本(?P<current>{NUMBER})% \| '
    rf'实施运维人员成本等占云与软件总成本(?P<prior>{NUMBER})% \| 占比下降(?P<change>{NUMBER})个百分点 \| '
    r'(?P<year>20\d{2})年度；人民币；成本分析表 \| I-[0-9a-f]{16} \|$'
)
_OVERSEAS_REVENUE_MARGIN = re.compile(
    rf'(?m)^\| \*\*境外主营业务收入及毛利\*\* \| 中国境外主营业务收入(?P<amount>{NUMBER})元，'
    rf'同比增长(?P<growth>{NUMBER})%；毛利率(?P<margin>{NUMBER})%，同比减少(?P<drop>{NUMBER})个百分点。 \| '
    r'依据(?P<year>20\d{2})年年度报告主营业务分地区表披露；币种为人民币，单位为元。 \| I-[0-9a-f]{16} \|$'
)


_RD_ASSET_SCOPE = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)(?P<year>20\d{2})年半年度报告披露，截至本期末，'
    r'公司通过内部研发形成的无形资产占无形资产余额的比例为(?P<share>\d{1,3}(?:\.\d+)?)%。'
    r'该数据反映了公司在软件及云应用系统平台等领域的研发投入资本化程度较高，'
    r'体现了技术部门在研发落地及产品资产形成方面的实际进展。\[(?P<source>E-[A-F0-9]{12})\]$'
)
_RD_SPENDING_HEADING = '**上半年研发支出（附注口径，人民币元）**'


def project_interim_rd_spending(section,target,sources,cutoff='',*,indexed_ids=None):
    """Compare interim development spending separately from intangible asset balances."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_RD_ASSET_SCOPE.search(section)
    driver='研发人员费用同比下降，但无形资产摊销费用同比增加'
    legacy=re.search(rf'(?P<year>20\d{{2}})年上半年数据显示，{driver}，反映前期研发投入进入集中摊销期。',section)
    if not claim and not legacy:
        return section
    if claim and match_compact(claim['issuer'])!=match_compact(target):
        return section
    year=(claim or legacy)['year']
    cover=match_compact(target+year+'年半年度报告')
    eligible={sid:pages for sid,pages in _exchange_pages(sources,cutoff)
              if (indexed_ids is None or sid in indexed_ids) and (not claim or sid==claim['source'])
              and cover in match_compact(pages[1]) and (claim or any(
                  '研发费用变动原因说明：主要系'+driver+'所致' in match_compact(raw) for raw in pages.values()))}
    if len(eligible)!=1:
        return section
    sid,original=eligible.popitem()
    compact={n:match_compact(body) for n,body in original.items()}
    revised=section
    if claim:
        share='本期末通过公司内部研发形成的无形资产占无形资产余额的比例'+claim['share']+'%'
        asset_pages=[n for n,body in compact.items() if share in body and '期末账面价值' in body]
        if len(asset_pages)!=1:
            return section
        balance=(f'{year}年6月末，内部研发形成的无形资产占公司无形资产余额的{claim["share"]}%，'
                 f'该比例反映期末资产来源结构（半年报 PDF 第 {asset_pages[0]} 页）。[{sid}]')
        balance+=_interim_rd_spending_table(original,compact,year,sid)
        revised=section[:claim.start()]+balance+section[claim.end():]
    driver_pages=[n for n,body in compact.items() if '研发费用变动原因说明：主要系'+driver+'所致' in body]
    if len(driver_pages)==1:
        revised=revised.replace(f'{year}年上半年数据显示，{driver}，反映前期研发投入进入集中摊销期。',
            f'{year}年上半年，公司将研发费用变动归因于{driver}（半年报 PDF 第 {driver_pages[0]} 页）。[{sid}]',1)
    importance=re.search(r'单项研发支出超过(?P<limit>[\d,]+)万元被视为重大资本化项目，显示研发资金密集度高。',revised)
    if importance:
        pages=[n for n,body in compact.items() if '重要性标准确定方法和选择依据' in body
               and '重要的资本化研发项目单项研发支出金额超过人民币'+importance['limit']+'万元' in body]
        if len(pages)==1:
            revised=revised.replace(importance[0],f'半年报将单项研发支出超过{importance["limit"]}万元用于界定'
                f'“重要的资本化研发项目”的披露范围（PDF 第 {pages[0]} 页）。[{sid}]',1)
    return revised


def _interim_rd_spending_table(original,compact,year,sid):
    rows_pattern=(
        rf'(?m)^[ \t]*合计[ \t]+(?P<total>{NUMBER})[ \t]+(?P<prior_total>{NUMBER})[ \t]*\n'
        rf'[ \t]*其中[：:][ \t]*费用化研发支出[ \t]+(?P<expense>{NUMBER})[ \t]+(?P<prior_expense>{NUMBER})[ \t]*\n'
        rf'[ \t]*资本化研发支出[ \t]+(?P<capital>{NUMBER})[ \t]+(?P<prior_capital>{NUMBER})[ \t]*$'
    )
    rows=[]
    for n,body in compact.items():
        if not all(label in body for label in ('八、研发支出','按费用性质列示','项目本期发生额上期发生额')):
            continue
        if not re.search(r'单位[：:]元币种[：:]人民币',body):
            continue
        for position in (n,n+1):
            if found:=re.search(rows_pattern,original.get(position,'')):
                rows.append((n,position,found))
    if len(rows)!=1:
        return ''
    header,values,found=rows[0]
    total,prior_total,expense,prior_expense,capital,prior_capital=(money(value,'元') for value in found.groups())
    if total<=0 or prior_total<=0 or expense+capital!=total or prior_expense+prior_capital!=prior_total:
        return ''
    locator=str(header) if header==values else f'{header}、{values}'
    return (
        f'\n\n{_RD_SPENDING_HEADING}\n\n'
        f'| 项目 | {year}年上半年 | {int(year)-1}年上半年 |\n'
        '| --- | ---: | ---: |\n'
        f'| 研发支出合计 | {found["total"]} | {found["prior_total"]} |\n'
        f'| 费用化研发支出 | {found["expense"]} | {found["prior_expense"]} |\n'
        f'| 资本化研发支出 | {found["capital"]} | {found["prior_capital"]} |\n'
        f'| 资本化支出占比 | {capital/total:.2%} | {prior_capital/prior_total:.2%} |\n\n'
        f'占比按附注的研发支出合计计算（半年报 PDF 第 {locator} 页）。[{sid}]'
    )


def interim_rd_spending_is_verified(section,target,sources,indexed_ids,cutoff=''):
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    if _RD_SPENDING_HEADING not in section:
        return True
    attached=re.search(
        r'(?m)^(?P<year>20\d{2})年6月末，内部研发形成的无形资产占公司无形资产余额的'
        r'(?P<share>\d{1,3}(?:\.\d+)?)%，该比例反映期末资产来源结构'
        r'（半年报 PDF 第 (?P<page>\d+) 页）。\[(?P<id>E-[A-F0-9]{12})\]$',section)
    if not attached or attached['id'] not in indexed_ids or section.count(_RD_SPENDING_HEADING)!=1:
        return False
    for sid,original in _exchange_pages(sources,cutoff):
        if sid!=attached['id'] or match_compact(target+attached['year']+'年半年度报告') not in match_compact(original[1]):
            continue
        compact={n:match_compact(body) for n,body in original.items()}
        share='本期末通过公司内部研发形成的无形资产占无形资产余额的比例'+attached['share']+'%'
        if share not in compact.get(int(attached['page']),''):
            return False
        rebuilt=_interim_rd_spending_table(original,compact,attached['year'],sid)
        return bool(rebuilt and section[attached.end():].startswith(rebuilt+'\n'))
    return False


def verified_rd_asset_scope(section,finding,target,sources,indexed_ids,cutoff=''):
    """Reproduce a historical stock-versus-spending correction from its cited filing."""
    old=str(finding.get('text') or '').strip()
    cited=set(finding.get('evidence_ids',()))
    if len(cited)!=1 or not cited <= indexed_ids:
        return False
    marker=f'[{next(iter(cited))}]'
    seed=old if old.endswith(marker) else old+marker
    if not _RD_ASSET_SCOPE.fullmatch(seed):
        return False
    revised=project_interim_rd_spending(seed,target,sources,cutoff,indexed_ids=cited)
    return revised!=seed and revised+'\n' in section


def project_annual_operating_metric_basis(section,target,sources,cutoff='',*,indexed_ids=None):
    """Bind annual operating metrics to their own disclosures and denominators."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    revenue=_ADJUSTED_REVENUE.search(section)
    share=_INDUSTRY_COST_SHARE.search(section)
    overseas=_OVERSEAS_REVENUE_MARGIN.search(section)
    if not (revenue or share or overseas):
        return section
    matches={}
    for sid,original in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        pages={number:match_compact(body) for number,body in original.items()}
        cover=pages[1]
        for claim in (revenue,share,overseas):
            if not claim or match_compact(target+claim['year']+'年年度报告') not in cover or '年度报告摘要' in cover:
                continue
            group_revenues={row.groups() for n,body in original.items()
                if claim is share and '主要会计数据' in pages[n] and '归属于上市公司股东的净利润' in pages[n]
                and (row:=re.search(rf'(?m)^\s*营业收入[ \t]+({NUMBER})[ \t]+({NUMBER})[ \t]+',body))}
            total_pages=[(n,row.groups()) for n,body in original.items() if claim is share
                if '营业收入和营业成本情况' in pages[n] and '单位：元币种：人民币' in pages[n]
                and (row:=re.search(rf'(?m)^\s*合计[ \t]+({NUMBER})[ \t]+({NUMBER})[ \t]+'
                                   rf'({NUMBER})[ \t]+({NUMBER})[ \t]*$',body))
                and (row[1],row[3]) in group_revenues]
            for n,body in pages.items():
                if claim is revenue:
                    if ('主要会计数据' in body and '扣除与主营业务无关的业务收入和不具备商业实质的收入后的营业收入'
                            +claim['amount'] in body):
                        line=(f'| **营业收入扣除口径** | 扣除后营业收入为{claim["amount"]}元。 | '
                              f'{claim["year"]}年度，人民币元。采用年报主要会计数据中的营业收入扣除口径。 | '
                              f'年报 PDF 第 {n} 页 [{sid}] |')
                        matches.setdefault(claim.span(),set()).add(line)
                    continue
                if claim is overseas:
                    row=re.escape('中国境外'+claim['amount'])+NUMBER+re.escape(claim['margin']+claim['growth'])
                    row+=r'-?\d+\.\d{2}'+re.escape('减少'+claim['drop']+'个百分点')
                    if '主营业务分地区情况' in body and re.search(row,body):
                        line=(f'| **境外主营业务收入及毛利** | 中国境外主营业务收入{claim["amount"]}元，同比增长{claim["growth"]}%；'
                              f'毛利率{claim["margin"]}%，同比减少{claim["drop"]}个百分点。 | '
                              f'{claim["year"]}年度，主营业务分地区口径，人民币元。 | 年报 PDF 第 {n} 页 [{sid}] |')
                        matches.setdefault(claim.span(),set()).add(line)
                    continue
                cost=re.search(r'云与软件业务实施运维人员成本等(\d{1,3}(?:,\d{3})+)'+re.escape(claim['current'])
                               +r'(\d{1,3}(?:,\d{3})+)'+re.escape(claim['prior']),body)
                if not cost or '成本分析表' not in body or '本期占总成本比例' not in body or len(total_pages)!=1:
                    continue
                totals,(_,current_total,_,prior_total)=total_pages[0]
                denominators=[money(x,'元') for x in (current_total,prior_total)]
                if any(amount<=0 for amount in denominators) or any(
                    (money(value,'元')/denominator*100).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)!=Decimal(rate)
                    for value,denominator,rate in zip(cost.groups(),denominators,(claim['current'],claim['prior']))
                ) or Decimal(claim['prior'])-Decimal(claim['current'])!=Decimal(claim['change']):
                    continue
                line=(f'| | 云与软件业务成本占比 | {cost[1]} 元，占合并营业成本{claim["current"]}% | '
                      f'{cost[2]} 元，占合并营业成本{claim["prior"]}% | 占比下降{claim["change"]}个百分点 | '
                      f'{claim["year"]}年度及上年同期，人民币元 | 年报 PDF 第 {n}、{totals} 页 [{sid}] |')
                matches.setdefault(claim.span(),set()).add(line)
    for (start,end),choices in sorted(matches.items(),reverse=True):
        if len(choices)==1:
            section=section[:start]+choices.pop()+section[end:]
    return section


def verified_operating_policy_table(section,finding,target,sources,indexed_ids,cutoff=''):
    """Replay the preceding policy review using the exact rows and their new physical citations."""
    from .company_source_review import evidence_id

    text=str(finding.get('text') or '').strip()
    heading='| 核验维度 | 关键事实与数据 | 会计期间/口径说明 | 证据编号 |'
    table,separator,limitation=text.partition('\n\n**资料局限说明：**\n')
    if not text.startswith(heading+'\n') or not separator or len(table.splitlines())!=5:
        return False
    originals=[source for source in sources if evidence_id(source) in indexed_ids]
    published=cite_interim_development_policy(table,target,originals,cutoff)
    reviewed=project_annual_operating_metric_basis(published,target,originals,cutoff,indexed_ids=indexed_ids)
    if published==table or reviewed==published:
        return False
    expected=reviewed.splitlines()
    for candidate in re.finditer(r'(?m)^'+re.escape(heading)+r'\n(?:\|[^\n]+\|\n)+',section):
        rows=candidate[0].strip().splitlines()
        if [row for row in rows if row in expected]!=expected:
            continue
        expanded=limitation.replace('）及特定调整口径的收入数据，','）、特定调整口径的收入数据及分地区经营数据，',1)
        observed=section[candidate.end():].lstrip('\n')
        if not observed.startswith(('**资料局限说明：**\n'+limitation,
                                    '**资料局限说明：**\n'+expanded)):
            continue
        if expanded!=limitation and observed.startswith('**资料局限说明：**\n'+expanded):
            added=[row for row in rows if row not in expected]
            if len(added)!=1 or not added[0].startswith('| **境外主营业务收入及毛利** |'):
                continue
        return True
    return False


def verified_annual_operating_review(section,finding,records,target,sources,indexed_ids,cutoff=''):
    """Reuse a prior annual table review when all changes can be replayed from originals."""
    from .company_source_review import evidence_id

    old=str(finding.get('text') or '').strip()
    if not (_INDUSTRY_COST_SHARE.search(old) and _UNSTATED_OCCUPATION_BALANCE.search(old)):
        return False
    originals=[source for source in sources if evidence_id(source) in indexed_ids]
    changed,=fill_annual_profit_comparatives(records,[finding])
    revised=project_industry_cost_prior_comparison(changed['text'].strip(),target,originals,cutoff)
    revised=project_main_business_comparatives(revised,target,originals,cutoff)
    revised=project_annual_operating_metric_basis(revised,target,originals,cutoff,indexed_ids=indexed_ids)
    checked=project_unstated_occupation_balance(revised,target,originals,cutoff,indexed_ids=indexed_ids)
    if checked==revised:
        return False
    if checked in section:
        return True
    relocated=re.sub(
        r'(?m)(\| 非经营性资金占用 \| 期末占用资金余额栏空白)(\s+\|[^\n]+?\| I-[0-9a-f]{16})'
        r'(（专项表 PDF 第 \d+ 页）)( \[E-[0-9A-F]{12}\] \|)$',r'\1\3\2\4',checked,count=1)
    return relocated!=checked and relocated in section


def project_industry_cost_prior_comparison(section, target, sources, cutoff=''):
    """Find the actual year-earlier amount in the issuer's separate cost table."""
    from .company_evidence import document_pages, get
    from .company_diligence import exchange
    from .company_source_review import evidence_id
    from .company_text import match_compact

    row=re.search(r'(?m)^\| \| 云与软件业务营业成本 \| (?P<current>[\d,]+) 元 \| 未直接提供上年绝对值 \| '
                  r'(?P<growth>-?\d+(?:\.\d+)?)% \| (?P<year>20\d{2})年度；人民币；主营业务 \| '
                  r'(?P<old>I-[0-9a-f]{16}) \|$',section,re.I)
    if not row:
        return section
    pattern=re.compile(r'云与软件业务实施运维人员成本等'+re.escape(row['current'])+
                       r'\d+\.\d{2}(\d{1,3}(?:,\d{3})+)\d+\.\d{2}'+re.escape(row['growth'])+r'(?!\d)')
    choices=set()
    for source in sources:
        if not exchange(source) or match_compact(get(source,'title'))!=match_compact(target+row['year']+'年年度报告'):
            continue
        published=re.search(r'/(20\d{2}-\d{2}-\d{2})/',str(get(source,'url')))
        if not published or cutoff and published[1]>cutoff:
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        if not any(match_compact(target+row['year']+'年年度报告') in t for n,t in pages.items() if n<=2):
            continue
        for n,t in pages.items():
            if not ('成本分析表' in t and '上年同期金额' in t) or not (match:=pattern.search(t)):
                continue
            prior=match[1]
            if not re.fullmatch(r'[\d]{1,3}(?:,\d{3})+',prior):
                continue
            current,previous=map(lambda value:Decimal(value.replace(',','')),(row['current'],prior))
            if previous and f'{(current-previous)/previous*100:.2f}'==row['growth']:
                choices.add((evidence_id(source),n,prior))
    if len({(page,prior) for _,page,prior in choices})!=1:
        return section
    sid,page,prior=min(choices)
    current=row[0].replace('未直接提供上年绝对值',prior+' 元').replace(
        f"| {row['old']} |",f"| PDF 第 {page} 页 [{sid}] |")
    return section[:row.start()]+current+section[row.end():]


_MISSING_MAIN_BUSINESS_PRIOR = re.compile(
    r'(?m)^\|[^|\n]*\| (?P<metric>云与软件业务营业收入|云与软件业务毛利率|产品许可收入) \| '
    r'(?P<current>[\d,.]+(?: 元|%)) \| 未直接提供上年绝对值 \| (?P<change>[^|\n]+) \| '
    r'(?P<year>20\d{2})年度；人民币；主营业务 \| I-[0-9a-f]{16} \|$'
)
_CLOUD_YEAR_RECAP = re.compile(
    rf'(?m)^(?P<lead>- \*\*云与软件业务收入\*\*。本期 (?P<amount>{NUMBER}) 元，)'
    r'上年同期金额未单列，同比 (?P<change>-?\d+\.\d+)%[^\n]+$'
)


def project_main_business_comparatives(section,target,sources,cutoff=''):
    """Compare the matching industry and product rows in consecutive annual disclosures."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    gaps=list(_MISSING_MAIN_BUSINESS_PRIOR.finditer(section))
    recap=_CLOUD_YEAR_RECAP.search(section)
    if not gaps and not recap:
        return section
    owner=re.escape(match_compact(target))
    by_year={}
    for sid,pages in _exchange_pages(sources,cutoff):
        year=re.search(owner+r'(20\d{2})年年度报告(?!摘要)',match_compact(pages[1]))
        if not year:
            continue
        for page,raw in pages.items():
            text=' '.join(raw.split())
            if not ('主营业务分行业情况' in text and '主营业务分产品情况' in text):
                continue
            cloud=re.search(rf'(?P<label>云(?:服务)?与\s*软件\s*业务)\s+(?P<revenue>{NUMBER})\s+'
                            rf'(?P<cost>{NUMBER})\s+(?P<margin>{NUMBER})\s+-?\d+(?:\.\d+)?',text)
            license_=re.search(rf'产品许可\s+({NUMBER})\s+{NUMBER}\s+{NUMBER}\s+-?\d+(?:\.\d+)?',text)
            if cloud and license_:
                by_year.setdefault(int(year[1]),set()).add(
                    (sid,page,''.join(cloud['label'].split()),cloud['revenue'],cloud['cost'],cloud['margin'],license_[1]))

    def comparison(year):
        current=by_year.get(year,set()); previous=by_year.get(year-1,set())
        if len({row[2:] for row in current})==len({row[2:] for row in previous})==1:
            return min(current),min(previous)
        return None

    def percent(new,old):
        n,p=(Decimal(x.replace(',','')) for x in (new,old))
        return (n-p)/p*100 if p else None

    for gap in gaps:
        paired=comparison(int(gap['year']))
        if not paired:
            continue
        current,prior=paired
        metric=gap['metric']
        column={'云与软件业务营业收入':3,'云与软件业务毛利率':5,'产品许可收入':6}[metric]
        unit='%' if column==5 else ' 元'
        if gap['current']!=current[column]+unit:
            continue
        if column==5:
            revenue,cost,prior_revenue,prior_cost=(Decimal(value.replace(',',''))
                                                  for value in (*current[3:5],*prior[3:5]))
            if not revenue or not prior_revenue:
                continue
            change=(prior_cost/prior_revenue-cost/revenue)*100
            magnitude=f'{abs(change):.2f}'
            expected=('增加' if change>=0 else '减少')+magnitude+'个百分点'
        else:
            change=percent(current[column],prior[column])
            if change is None:
                continue
            expected=f'{change:+.2f}%' if gap['change'].startswith('+') else f'{change:.2f}%'
        if expected!=gap['change']:
            continue
        sid,page=current[:2]; old_sid,old_page=prior[:2]
        refs=f'{gap["year"]}年报 PDF 第 {page} 页 [{sid}]；上年年报 PDF 第 {old_page} 页 [{old_sid}]'
        new=re.sub(r'\| I-[0-9a-f]{16} \|$',f'| {refs} |',gap[0].replace('未直接提供上年绝对值',prior[column]+unit))
        if column==5:
            new=new.replace('年度；人民币；主营业务','年度；主营业务',1)
        section=section.replace(gap[0],new,1)
    if recap:
        heading=list(re.finditer(r'(?m)^\*\*(20\d{2})年度合并经营数据补充\*\*',section.split(recap[0],1)[0]))
        paired=comparison(int(heading[-1][1])) if heading else None
        if paired:
            current,prior=paired
            change=percent(current[3],prior[3])
            if change is not None and recap['amount']==current[3] and recap['change']==f'{change:.2f}':
                old_sid,old_page,label,old_revenue,*_=prior
                old=f'上年同期“{label}”收入 {old_revenue} 元（上年年报 PDF 第 {old_page} 页）。[{old_sid}]同比'
                section=section.replace(recap[0],recap[0].replace('上年同期金额未单列，同比',old),1)
                section=re.sub(r'表格中“云与软件业务”的上年同期绝对值未在提供的片段中直接列示，'
                               r'仅提供了同比变动百分比及本期绝对值；', '',section,count=1)
    return section


def project_annual_financing_cash_attribution(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep a historical financing comparison within the issuer's disclosed explanation."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=re.search(r'(?m)^3\. \*\*筹资活动背景\*\*：筹资活动现金流大幅减少（(?P<rate>-\d+\.\d+)%），'
                    r'[^\n]+?属于正常周期性波动而非持续融资能力丧失的直接证据[^\n]*$',section)
    if not claim:
        return section
    table=re.search(
        rf'(?m)^\| 核验维度 \| 关键指标/事实 \| 数值/状态 \((?P<year>20\d{{2}})年度\)[^\n]+\n'
        rf'(?:\|[^\n]+\n)*?\| \*\*现金流\*\* \| 筹资活动产生的现金流量净额 \| (?P<current>{NUMBER}) 元 \| '
        rf'上年同期: (?P<prior>{NUMBER}) 元<br>变动比例: {re.escape(claim["rate"])}%',
        section[:claim.start()],
    )
    if not table:
        return section
    year=table['year']
    original='筹资活动产生的现金流量净额'+table['current']+table['prior']+claim['rate']
    cause='筹资活动产生的现金流量净额变动原因说明：主要系子公司上年度公开发行股票收到募集资金所致。'
    matches=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        compact={page:match_compact(raw) for page,raw in pages.items()}
        if match_compact(f'{target}{year}年年度报告') not in compact[1]:
            continue
        for page,body in compact.items():
            if '利润表及现金流量表相关科目变动分析表' not in body or original not in body:
                continue
            for with_cause in (page,page+1):
                if cause in compact.get(with_cause,''):
                    matches.add((sid,page,with_cause))
    if len(matches)!=1:
        return section
    sid,page,with_cause=matches.pop()
    locator=str(page) if page==with_cause else f'{page}、{with_cause}'
    replacement=(f'3. **筹资活动背景**。{year}年合并筹资现金流净额同比减少{claim["rate"][1:]}%。'
                 f'公司披露的主要原因是上年子公司公开发行股票收到募集资金（年报 PDF 第 {locator} 页）。[{sid}]'
                 '持续融资能力还需结合可用授信、到期债务和实际续贷核对。')
    revised=section[:claim.start()]+replacement+section[claim.end():]
    duplicate='- **筹资活动现金流量净额**。主要系子公司上年度公开发行股票收到募集资金，本期无此大额流入基数效应所致。'
    return revised.replace(duplicate,'- **筹资活动现金流量净额**。变动原因见上文“筹资活动背景”。',1)


def project_cloud_margin_attribution(section, target, sources, cutoff=''):
    """Match the reported segment margin and avoid an unsupported causal reading."""
    from .company_evidence import document_pages, get
    from .company_diligence import exchange
    from .company_source_review import evidence_id
    from .company_text import match_compact

    claim=re.search(r'其中，“云与软件业务”作为核心板块，毛利率为(?P<rate>\d+\.\d+%)，'
                    r'较上年(?P<change>减少|增加)(?P<points>\d+\.\d+)个百分点，显示市场竞争加剧导致盈利空间收窄。',section)
    segment=re.search(r'(?m)^- \*\*云与软件业务收入\*\*。本期 (?P<revenue>[\d,]+) 元，'
                      r'上年同期金额未单列，同比 (?P<growth>-?\d+\.\d+)%。毛利率为(?P<rate>\d+\.\d+%)，'
                      r'较上年(?P<change>减少|增加)(?P<points>\d+\.\d+)个百分点；'
                      r'营业成本(?P<cost>[\d,]+)元，同比(?P<cost_direction>下降|增长)(?P<cost_growth>\d+\.\d+)%。$',section)
    if not claim:
        return section
    raw=None
    if segment is None:
        raw=re.search(r'(?m)^\|\s*\*\*核心业务板块\*\*\s*\|\s*云与软件业务收入\s*\|\s*(?P<revenue>[\d,]+)\s*\|'
                      r'\s*[^|\n]+\|\s*(?P<growth>-?\d+\.\d+)\s*\|\s*人民币/元\s*\|\s*合并报表\s*\|\s*'
                      r'毛利率为(?P<rate>\d+\.\d+%)，较上年(?P<change>减少|增加)(?P<points>\d+\.\d+)个百分点；'
                      r'营业成本(?P<cost>[\d,]+)元，同比(?P<cost_direction>下降|增长)(?P<cost_growth>\d+\.\d+)%[。]?\s*\|$',section)
        segment=raw
    if segment is None or any(claim[k]!=segment[k] for k in ('rate','change','points')):
        return section
    year_pattern=r'\| 本期数值 \((20\d{2})年度\) \|' if raw else r'\*\*(20\d{2})年度合并经营数据补充\*\*'
    years=list(re.finditer(year_pattern,section[:segment.start()]))
    year=years[-1] if years else None
    if not year:
        return section
    key='云与软件业务'+segment['revenue']+segment['cost']+segment['rate'].rstrip('%')+segment['growth']
    key+=('-' if segment['cost_direction']=='下降' else '')+segment['cost_growth']+segment['change']+segment['points']+'个百分点'
    matches=set()
    for source in sources:
        if not exchange(source) or match_compact(get(source,'title'))!=match_compact(target+year[1]+'年年度报告'):
            continue
        published=re.search(r'/(20\d{2}-\d{2}-\d{2})/',str(get(source,'url')))
        if not published or cutoff and published[1]>cutoff:
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        if not any(match_compact(target+year[1]+'年年度报告') in text for page,text in pages.items() if page<=2):
            continue
        matches.update((evidence_id(source),n) for n,t in pages.items()
                       if key in t and '主营业务分行业' in t and '毛利率比上年' in t)
    if len(matches)!=1:
        return section
    sid,page=matches.pop()
    meaning='该分行业表未将毛利率变动归因到竞争因素。'
    if raw:
        recap=f'云与软件业务毛利率为{claim["rate"]}，同比{claim["change"]}{claim["points"]}个百分点（年报 PDF 第 {page} 页）。[{sid}]'+meaning
        return section[:claim.start()]+recap+section[claim.end():]
    current=segment[0][:-1]+f'（年报 PDF 第 {page} 页）。[{sid}]'+meaning
    return section[:claim.start()]+section[claim.end():segment.start()]+current+section[segment.end():]


def verified_cloud_margin_attribution(section, finding, target, sources, indexed_ids, cutoff=''):
    from .company_growth_review import _exchange_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    old=finding['text'].strip()
    if not old.endswith('显示市场竞争加剧导致盈利空间收窄。'):
        return False
    match=re.search(r'(?m)^(\*\*(20\d{2})年度合并经营数据补充\*\*[^\n]*)\n'
                    r'(?:(?!\*\*资料局限说明)[^\n]*\n)*?'
                    r'(- \*\*云与软件业务收入\*\*。[^\n]+?)'
                    r'（年报 PDF 第 \d+ 页）。\[(E-[0-9A-F]{12})\]'
                    r'该分行业表未将毛利率变动归因到竞争因素。$',section)
    citations=tuple(dict.fromkeys(finding.get('evidence_ids',())))
    if not match or match[4] not in indexed_ids or match[4] not in citations:
        return False
    local=[source for source in sources if evidence_id(source)==match[4]]
    displayed=match[3]
    prior=re.search(r'上年同期“[^”]+”收入 [\d,]+ 元（上年年报 PDF 第 \d+ 页）。\[E-[0-9A-F]{12}\]同比',displayed)
    if prior:
        displayed=displayed.replace(prior[0],'上年同期金额未单列，同比',1)
    joined=old+'\n\n'+match[1]+'\n\n'+displayed+'。'
    revised=project_cloud_margin_attribution(joined,target,local,cutoff)
    if revised==joined:
        return False
    if prior:
        originals=[source for source in sources if evidence_id(source) in indexed_ids]
        revised=project_main_business_comparatives(revised,target,originals,cutoff)
    if '**筹资活动背景**。' in section:
        funding=project_annual_financing_cash_attribution(revised,target,local,cutoff,indexed_ids=indexed_ids)
        if funding==revised:
            return False
        revised=funding
    if _ANNUAL_CASH_BRIDGE in section and _ANNUAL_CASH_PRESSURE.search(revised):
        cash=project_annual_operating_cash_pressure(revised,target,local,cutoff,indexed_ids=indexed_ids)
        if cash==revised:
            return False
        revised=cash
    paragraph,_,bullet=revised.partition('\n\n'+match[1]+'\n\n')
    compact=lambda value:re.sub(r'\s+','',value)
    if not bullet or section.count(bullet)!=1:
        return False
    trail=''.join(f'[{eid}]' for eid in citations)
    visible=compact(section)
    if compact(paragraph+trail) in visible:
        return True
    title=f'{target}{match[2]}年年度报告'
    source_note=f'上述数据源自《{title}》中的“利润表及现金流量表相关科目变动分析表”。'
    expanded=(f'上述表格中的营业收入、研发费用、销售费用及产销量情况源自《{title}》；'
              '经营活动及筹资活动现金流量净额数据亦源自该报告。')
    if source_note not in paragraph or compact(paragraph.replace(source_note,expanded,1)+trail) not in visible:
        return False
    for _,pages in _exchange_pages(local,cutoff):
        if match_compact(title) not in match_compact(pages[1]):
            continue
        text=[match_compact(body) for body in pages.values()]
        if any(all(item in page for item in ('利润表及现金流量表相关科目变动分析表','营业收入','研发费用','销售费用',
                    '经营活动产生的现金流量净额','筹资活动产生的现金流量净额')) for page in text) and any(
                    '产销量情况分析表□适用√不适用' in page for page in text):
            return True
    return False


def project_annual_quarter_summary(section,target,sources,cutoff='',*,indexed_ids=None):
    """Lay out only four quarterly columns verified from an original annual report."""
    from .company_governance import _table
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    found=_QUARTER_SUMMARY.search(section)
    if not found or match_compact(found['target'])!=match_compact(target):
        return section
    year=found['year']
    labels=('营业收入','归属于上市公司股东的净利润','归属于上市公司股东的扣除非经常性损益后的净利润','经营活动产生的现金流量净额')
    short_labels=('营业收入','归母净利润','扣非归母净利润','经营活动现金流量净额')
    figures=tuple(Decimal(amount) for amount in re.findall(r'(-?\d+(?:\.\d+)?)亿元',found['body']))
    matches={}
    for sid,pages in _exchange_pages(sources,cutoff):
        if (indexed_ids is not None and sid not in indexed_ids
                or match_compact(target+year+'年年度报告') not in match_compact(pages[1])):
            continue
        for number,text in pages.items():
            key=match_compact(text)
            if (year+'年分季度主要财务数据' not in key or not re.search(r'单位[：:]元币种[：:]人民币',key)
                    or not all(quarter+'季度' in key for quarter in '一二三四')):
                continue
            columns=[]
            for label in labels:
                label_pattern=r'\s*'.join(map(re.escape,label))
                row=re.search(label_pattern+r'\s+'+r'[ \t]+'.join([rf'(-?{NUMBER})']*4),text)
                if row:
                    columns.append(tuple(money(value,'元') for value in row.groups()))
            actual=tuple((amount/Decimal(100_000_000)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
                         for row in columns for amount in row)
            if len(columns)==4 and actual==figures:
                matches.setdefault((number,actual),set()).add(sid)
    if len(matches)!=1:
        return section
    (page,amounts),ids=next(iter(matches.items()))
    sid=found['sid'] if found['sid'] in ids else min(ids)
    rows=[(label,*(f'{amount:.2f}' for amount in amounts[index*4:index*4+4])) for index,label in enumerate(short_labels)]
    table='\n'.join(_table(['合并口径（亿元）','一季度','二季度','三季度','四季度'],rows))
    result=(f'**{year}年分季度经营数据**\n\n{table}\n\n原列为人民币元，表中按亿元四舍五入'
            f'（年报 PDF 第 {page} 页）。[{sid}]\n\n{found["annual"]}[{found["sid"]}]')
    return section[:found.start()]+result+section[found.end():]


_ARCHIVED_ANNUAL_POLICY='已归并的会计口径与原段落\n'


def consolidate_annual_accounting_policy(section, sources, target, indexed_ids, *, verified_lines=None):
    """Merge repeated policy clauses from one annual report, preserving any other facts."""
    from .company_diligence import exchange, issuer_heading
    from .company_evidence import document_pages, get, source_body
    from .company_governance import compact
    from .company_source_review import evidence_id

    lead=re.compile(rf'^根据{re.escape(target)}(?P<year>20\d{{2}})年年度报告(?:披露)?，')
    clause=re.compile(
        r'(?:公司会计(?:年度自|期间为)公历1月1日(?:起)?至12月31日(?:止)?，记账本位币及财务报表编制货币均为人民币'
        r'|公司财务数据以人民币为记账本位币及报告币种'
        r'|公司财务报表以人民币为记账本位币及报告货币，会计期间为公历1月1日至12月31日'
        r'|(?:合并财务报表的)?合并(?:财务报表)?范围以控制为基础确定，包括本公司及全部子公司'
        r'|内部交易产生的资产、负债、权益、收入、费用和现金流量在合并时全额抵销'
        r'|对于(?:通过)?非同一控制下企业合并取得的子公司，(?:其|被购买方的)经营成果和现金流量自取得控制权之日起纳入合并报表'
        r'(?:，并以购买日公允价值为基础进行调整)?'
        r'|对于(?:通过)?同一控制下企业合并取得的子公司，(?:其|被合并方的)经营成果和现金流量自合并当期期初纳入合并报表'
        r'(?:，比较报表对前期项目进行调整视同一直存在)?|非同一控制下合并则自取得控制权之日起纳入)[。；]')
    parts=re.split(r'(\n[ \t]*\n+)',section)
    groups={}
    heading=''
    for i,part in enumerate(parts):
        if part.startswith('#'):
            heading=part.splitlines()[0]
        intro=lead.match(part)
        trail=re.search(r'\[(E-[0-9A-F]{12})\]$',part)
        if not intro or not trail or trail[1] not in indexed_ids:
            continue
        at=intro.end()
        while match:=clause.match(part,at):
            at=match.end()
        if at!=intro.end():
            groups.setdefault((heading,intro['year'],trail[1]),[]).append((i,part[intro.end():at],part[at:trail.start()]))

    archive=[]
    for (_,year,sid),group in groups.items():
        if len(group)<2:
            continue
        text=''.join(item[1] for item in group)
        if not all(term in text for term in ('1月1日','人民币','及全部子公司','全额抵销','购买日公允价值',
                                             '合并当期期初','比较报表对前期项目进行调整')):
            continue
        annual_title=compact(target)+year+'年年度报告'
        originals=[]
        for source in sources:
            name=compact(get(source,'title'))
            meta=get(source,'source_metadata') or {}
            source_id=evidence_id(source)
            if (source_id not in indexed_ids or name!=annual_title
                    or source_body(source)[1]=='discovery_summary'
                    or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
                continue
            originals.append((source_id,source,source_body(source)[0]))
        cited_bodies={body for source_id,_,body in originals if source_id==sid}
        locations=set()
        verified_sources={}
        for source_id,source,raw in originals:
            if not exchange(source) or raw not in cited_bodies:
                continue
            pages=document_pages(source)
            if not issuer_heading(pages,target):
                continue
            for first,second in zip(pages,pages[1:]):
                body,next_page=compact(first['text']),compact(second['text'])
                if (second['page']==first['page']+1
                        and all(key in body for key in ('会计年度自公历1月1日起至12月31日止',
                                                       '编制本财务报表所采用的货币均为人民币'))
                        and all(key in next_page for key in ('合并范围以控制为基础确定',
                            '资产、负债、权益、收入、费用和现金流量于合并时全额抵销','取得控制权之日起纳入合并财务报表',
                            '以购买日确定的各项可辨认资产','自合并当期期初纳入合并财务报表',
                            '对前期财务报表的相关项目进行调整，视同合并后形成的报告主体自最终控制方开始实施控制时一直存在'))):
                    locations.add((first['page'],second['page']))
                    verified_sources[source_id]=str(get(source,'url') or '')
        if len(locations)!=1:
            continue
        first,last=locations.pop()
        verified_id=sid if sid in verified_sources else min(
            verified_sources,key=lambda key:(not verified_sources[key].startswith('https://static.cninfo.com.cn/'),key))
        summary=(f'{year}年年报采用公历会计年度和人民币记账、列报。合并范围包括公司及其控制的全部子公司，'
                 '内部交易相关余额和发生额在合并时全额抵销。同一控制下企业合并自当期期初纳入经营成果与现金流，'
                 '比较报表按自最终控制方实施控制时已存在的口径调整。非同一控制下企业合并自取得控制权之日起纳入，'
                 f'以购买日可辨认资产、负债及或有负债的公允价值调整（年报 PDF 第 {first}–{last} 页）。[{verified_id}]')
        for offset,(i,_,tail) in enumerate(group):
            retained=tail+f'[{sid}]' if tail.strip() else ''
            replacement='\n\n'.join(text for text in (summary if offset==0 else '',retained) if text)
            if verified_lines is not None:
                verified_lines[parts[i]]=replacement
            archive.append(_ARCHIVED_ANNUAL_POLICY+parts[i])
            parts[i]=replacement
    return re.sub(r'\n{3,}','\n\n',''.join(parts)) if archive else section, archive


def replayed_annual_policy_lines(section, archived, sources, target, indexed_ids):
    before=[block for block in archived if block.startswith(_ARCHIVED_ANNUAL_POLICY)]
    if not before:
        return {}
    lines={}
    _,proof=consolidate_annual_accounting_policy(
        '\n\n'.join(block.removeprefix(_ARCHIVED_ANNUAL_POLICY) for block in before),
        sources,target,indexed_ids,verified_lines=lines)
    if proof!=before or not all(section.count(text)==1 for text in lines.values() if text):
        return {}
    return lines


def align_customer_concentration_periods(section, sources, target, indexed_ids):
    """Resolve an apparent concentration conflict using the issuer's annual figures."""
    from .company_diligence import exchange, host_of
    from .company_evidence import document_pages
    from .company_governance import compact, get
    from .company_source_review import evidence_id

    claim=re.compile(rf'(?P<year>20\d{{2}})年前五(?:大|名)客户销售占比(?:仅|为)?(?P<first>{NUMBER})%'
                     rf'（另一处披露为(?P<second>{NUMBER})%，销售额(?P<amount>{NUMBER})万元）')
    if not claim.search(section):
        return section,[]
    published={}
    target=compact(target)
    for source in sources:
        eid=evidence_id(source)
        title=compact(get(source,'title'))
        annual=re.fullmatch(re.escape(target)+r'(20\d{2})年年度报告', title)
        if eid not in indexed_ids or not annual or not exchange(source):
            continue
        pages=document_pages(source)
        if not pages or title not in compact(pages[0]['text']):
            continue
        for page in pages:
            text=unicodedata.normalize('NFKC',compact(page['text']))
            found=re.search(rf'前五名客户销售额({NUMBER})万元,占年度销售总额({NUMBER})%',text)
            if found:
                year=annual[1]
                published.setdefault(year,set()).add((found[1],found[2],page['page'],eid,host_of(source)))

    def report_record(year):
        options=published.get(year,set())
        if len({(amount,ratio) for amount,ratio,*_ in options})!=1:
            return None
        return min(options,key=lambda item:(item[4]!='static.cninfo.com.cn',item[2],item[3]))[:4]

    archived=[]
    lines=section.splitlines(keepends=True)
    for index,line in enumerate(lines):
        found=claim.search(line)
        if not found or line.startswith('|'):
            continue
        year=found['year']
        first=report_record(year)
        second_year=str(int(year)+1)
        second=report_record(second_year)
        if not first or not second or first[1]!=found['first'] or second[:2]!=(found['amount'],found['second']):
            continue
        first_amount,first_ratio,first_page,first_id=first
        amount,ratio,page,sid=second
        revised=(f'{year}年前五名客户销售额为{first_amount}万元，占年度销售总额的{first_ratio}%'
                 f'（年报 PDF 第 {first_page} 页）[{first_id}]。{second_year}年按相同口径为{amount}万元、占比{ratio}%'
                 f'（年报 PDF 第 {page} 页）[{sid}]')
        archived.append(line.rstrip('\r\n'))
        lines[index]=line[:found.start()]+revised+line[found.end():]
    return ''.join(lines),archived


def align_registration_procedure(section, sources, target, indexed_ids):
    """Keep a board proposal and the amount in the issuer's prospectus separate."""
    from .company_evidence import document_pages, source_body
    from .company_governance import compact, get
    from .company_source_review import evidence_id

    claim = re.compile(
        rf'截至最新披露，公司注册资本为(?P<capital>{NUMBER})万元，实缴资本同为(?P<paid>{NUMBER})万元。'
        rf'近期注册资本变动[^。\n]*?由登记的(?P<old>{NUMBER})元变更为(?P<new>{NUMBER})元'
        r'(?:（即[^）\n]+）)?，该变更事项已通过董事会决议并拟提交股东大会审议。')
    if not claim.search(section):
        return section, []

    indexed = [(sid, source) for source in sources if (sid := evidence_id(source)) in indexed_ids]
    archived = []
    lines = section.splitlines()
    for i, line in enumerate(lines):
        match = claim.search(line)
        if match is None or line.startswith('|'):
            continue
        amount, paid, old, new = (Decimal(match[k].replace(',', '').replace('，', ''))
                                  for k in ('capital','paid','old','new'))
        if amount != paid or amount * 10_000 != new or old == new:
            continue
        boards, prospectuses = set(), set()
        for eid, source in indexed:
            title = compact(get(source, 'title'))
            raw, kind = source_body(source)
            if kind == 'discovery_summary':
                continue
            if compact(target) in title and '董事会' in title and '决议公告' in title:
                for passage in re.findall(r'关于变更注册资本的议案[\s\S]{0,460}', raw):
                    body = compact(unicodedata.normalize('NFKC', passage)).replace(',', '')
                    if (f'登记的注册资本为{old}元' in body and f'注册资本变更为{new}元' in body
                            and re.search(r'将提交公司[^。]*股东大会审议', body)):
                        boards.add(eid)
            if '募集说明书' in title:
                pages = document_pages(source)
                if not pages or compact(target) not in compact(pages[0]['text']):
                    continue
                for page in pages:
                    body = compact(unicodedata.normalize('NFKC', page['text'])).replace(',', '')
                    if (f'注册名称:{compact(target)}' in body
                            and f'注册资本:{amount}万元实缴资本:{amount}万元' in body):
                        prospectuses.add((eid, page['page']))
        if len(boards) != 1 or len(prospectuses) != 1:
            continue
        sid, page = prospectuses.pop()
        replacement = (f'董事会决议公告载明，公司拟将登记注册资本由{old:,}元变更为{new:,}元，'
                       f'公告发布时尚待股东大会审议。[{boards.pop()}] '
                       f'发行人募集说明书列示注册资本及实缴资本均为{amount:,}万元（PDF 第 {page} 页）。'
                       f'[{sid}]工商变更的确切办结日期待核。')
        archived.append(line)
        lines[i] = line[:match.start()] + replacement + line[match.end():]
    return ('\n'.join(lines) + ('\n' if section.endswith('\n') else ''), archived) if archived else (section, [])


_FINANCING_EVIDENCE_GAP = re.compile(
    r'然而，上述信息主要反映制度安排与管理层履历，关于具体大额资金往来的穿透核验、'
    r'特定客户指定业务的实质证据以及融资净额到账的具体原件证明，本章节提供的资料片段'
    r'未包含相关详细数据或独立审计结论，仅能确认其具备规范业务真实性的内控框架基础。'
)


def align_financing_evidence_gap(section, sources, target, indexed_ids):
    """Separate verified capital receipts from transactions still requiring evidence."""
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import issuer, _issuer_hosts, iso
    from .company_source_review import evidence_id

    found = _FINANCING_EVIDENCE_GAP.search(section)
    previous = re.search(
        rf'募集资金专项报告载明，该次发行募集资金净额为(?P<net>{NUMBER})元并已全部到位，'
        r'会计师于(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)出具验资报告'
        r'（专项报告 PDF 第 (?P<page>\d+) 页）。\[(?P<eid>E-[0-9A-F]{12})\]', section,
    )
    if not found and not previous:
        return section, []
    hosts = _issuer_hosts(sources, target)
    witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        title = str(get(source, 'title') or '')
        if (sid not in indexed_ids or '募集资金' not in title or '专项报告' not in title
                or not issuer(source, target, hosts) or source_body(source)[1] == 'discovery_summary'):
            continue
        for page in document_pages(source):
            raw = re.sub(r'\s+', '', unicodedata.normalize('NFKC', page['text']))
            proof = re.search(
                rf'募集资金净额为人民币(?P<net>{NUMBER})元。上述募集资金已全部到位,'
                r'[^。]{0,100}资金到位情况进行了审验,并于(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)出具'
                r'[^。]{0,180}验资报告', raw,
            )
            if proof and iso(proof['date']):
                equity = bool(re.search(r'非公开发行人民币普通股\(A股\)股票验资报告', raw))
                witnesses.add((sid, page['page'], proof['net'], proof['date'], equity))
    if len(witnesses) != 1:
        return section, []
    sid, page, amount, date, equity = witnesses.pop()
    if previous:
        if not equity or (previous['eid'], int(previous['page']), previous['net'], previous['date']) != (sid, page, amount, date):
            return section, []
        start = section.rfind('\n', 0, previous.start()) + 1
        end = section.find('\n', previous.end())
        updated = previous[0].replace('该次发行', '该次非公开发行A股')
        return section[:previous.start()] + updated + section[previous.end():], [section[start:None if end == -1 else end]]
    issuance = '该次非公开发行A股' if equity else '该次发行'
    replacement = (
        '上述材料说明公司的制度安排。'
        f'募集资金专项报告载明，{issuance}募集资金净额为{amount}元并已全部到位，'
        f'会计师于{date}出具验资报告（专项报告 PDF 第 {page} 页）。[{sid}]'
        '具体大额资金流向和特定客户业务的实际履约，仍需结合银行流水、合同和验收记录逐笔核对。'
    )
    start = section.rfind('\n', 0, found.start())+1
    end = section.find('\n', found.end())
    return (section[:found.start()]+replacement+section[found.end():],
            [section[start:None if end == -1 else end]])


def align_bond_issuance_timeline(section, sources, target, indexed_ids, *, as_of=''):
    """Separate registered terms, board decisions, and the issuer's confirmed proceeds."""
    from .company_evidence import document_pages, source_body
    from .company_governance import compact, get
    from .company_management import _issuer_hosts, issuer, iso
    from .company_source_review import evidence_id

    bridge = re.search(r'发行人披露，(?P<year>20\d{2})年度第一期科技创新债券实际发行人民币(?P<amount>[\d.]+)亿元，'
                       r'募集资金于(?P<received>20\d{2}-\d{2}-\d{2})到账（公告 PDF 第 (?P<page>\d+) 页）。'
                       r'\[(?P<eid>E-[0-9A-F]{12})\](?P<lead>下述(?P<prior>20\d{2})年度募集说明书用于核对当期拟发行安排。)',section)
    if not bridge or bridge['prior']>=bridge['year'] or (as_of and bridge['received']>as_of):
        return section,[]

    recorded, extensions, security = set(), set(), set()
    hosts = _issuer_hosts(sources,target)
    for source in sources:
        sid=evidence_id(source)
        if sid not in indexed_ids or not issuer(source,target,hosts) or source_body(source)[1]=='discovery_summary':
            continue
        dated_url=re.search(r'/(20\d{2}-\d{2}-\d{2})/',urlparse(str(get(source,'url') or '')).path)
        published=iso(dated_url[1]) if dated_url else ''
        if as_of and published and published>as_of:
            continue
        pages=document_pages(source)
        if not pages or compact(target) not in compact(pages[0]['text']):
            continue
        cover=compact(pages[0]['text'])
        title=str(get(source,'title') or '')
        for page in pages:
            body=compact(unicodedata.normalize('NFKC',page['text']))
            if (sid==bridge['eid'] and page['page']==int(bridge['page']) and '发行结果' in title
                    and bridge['year']+'年度第一期科技创新债券发行结果的公告' in cover):
                receipt=re.search(r'发行总额为人民币([\d.]+)亿元,募集资金已于(20\d{2}年\d{1,2}月\d{1,2}日)到账',body)
                terms=re.search(r'债券期限(\d+)年起息日',body)
                rate=re.search(r'票面利率([\d.]+%)发行价格',body)
                if receipt and terms and rate and receipt[1]==bridge['amount'] and iso(receipt[2])==bridge['received']:
                    recorded.add((int(terms[1]),rate[1]))
            if '董事会' in title and '决议公告' in title:
                meeting=re.search(r'于(20\d{2}年\d{1,2}月\d{1,2}日).{0,12}召开',cover)
                motion=re.search(r'将已注册未发行的中期票据期限由[“"]不超过(\d+)年\(含本数\)[”"]'
                                 r'调整为[“"]不超过(\d+)年\(含本数\)[”"]。',body)
                if meeting and motion and (day:=iso(meeting[1])) and bridge['prior']<=day<bridge['received']:
                    passage=body[motion.end():motion.end()+380]
                    if re.search(r'同意票数为[1-9]\d*票,反对票数为0票',passage):
                        extensions.add((day,int(motion[1]),int(motion[2]),sid,page['page']))
            if (bridge['year']+'年度第一期科技创新债券提供反担保的公告' in cover
                    and '审议通过了' in cover and '连带责任保证' in cover):
                guarantor=re.search(r'被担保方:([^\n:。]{2,55}有限公司)担保方:',body)
                cap=re.search(r'本金\(不超过人民币([\d.]+)亿元\)及相应票面利息',body)
                if (guarantor and cap and cap[1]==bridge['amount'] and '反担保房地产抵押合同' in body
                        and '取得抵押登记之日起' in body):
                    security.add((guarantor[1],sid,page['page']))
    if len(recorded)!=1 or len(extensions)!=1:
        return section,[]
    term,rate=recorded.pop()
    day,old,new,sid,page=extensions.pop()
    if not old<new or term>new:
        return section,[]
    decision_pages='、'.join(map(str,dict.fromkeys((1,page))))
    timeline=(
        f'{day}董事会审议通过《关于调整中期票据发行期限的议案》。已注册未发行中期票据的期限上限由{old}年调至{new}年'
        f'（董事会决议 PDF 第 {decision_pages} 页）。[{sid}]\n\n'
        f'发行结果公告载明，{bridge["year"]}年度第一期科技创新债券实际发行人民币{bridge["amount"]}亿元，'
        f'期限为{term}年，票面利率{rate}，募集资金于{bridge["received"]}到账（PDF 第 {bridge["page"]} 页）。[{bridge["eid"]}]'
    )
    if len(security)==1:
        guarantor,original,physical=security.pop()
        timeline+=(f'\n\n反担保公告列明，{guarantor}拟就该期债券本金及票面利息提供连带责任保证，公司拟用自有房地产提供反担保'
                   f'（PDF 第 {physical} 页）。[{original}]实际抵押登记及资金用途另核。')
    timeline+=f'\n\n下述{bridge["prior"]}年度募集说明书用于核对当期方案及历史财务数据。'
    start=section.rfind('\n',0,bridge.start())+1
    end=section.find('\n',bridge.end())
    archive=section[start:None if end==-1 else end]
    result=section[:bridge.start()]+timeline+section[bridge.end():]
    planned=re.search(rf'(?m)^根据《[^\n》]+{bridge["prior"]}年度第一期科技创新债券募集说明书》[^\n]*'
                      r'发行人计划发行中期票据。[^\n]*\n\n(?P<table>(?:\|[^\n]+\|\n?)+)',result)
    if not planned:
        return result,[archive]
    old_table=planned['table'].rstrip('\n')
    new_table = _qualify_bond_terms_table(old_table)
    return result.replace(old_table,new_table,1),[archive,old_table] if old_table!=new_table else [archive]


def _qualify_bond_terms_table(table):
    return (table.replace('| **本期发行金额** |', '| **方案拟发行金额** |')
            .replace('| **期限** |', '| **方案拟定期限** |')
            .replace('| **担保情况** |', '| **方案担保安排** |'))


def qualify_historical_bond_plan(section, sources, target, indexed_ids):
    """Separate an announced financing plan from a completed historical event."""
    from .company_evidence import document_pages, source_body
    from .company_governance import compact, get
    from .company_source_review import evidence_id

    plan = re.compile(
        r'(?m)^(?P<label>(?:\d+[.、]\s*)?\*\*(?P<year>20\d{2})年\*\*[：:]\s*)'
        r'拟发行科技创新债券，注册金额(?P<registered>\d+(?:\.\d+)?)亿元，'
        r'本期发行(?P<amount>\d+(?:\.\d+)?)亿元，资金用于补流及偿还借款，该事项处于计划/签约阶段。$'
    )
    matching = list(plan.finditer(section))
    if not matching:
        return section, []
    witnesses = {}
    for source in sources:
        sid = evidence_id(source)
        if (sid not in indexed_ids or '募集说明书' not in str(get(source, 'title') or '')
                or source_body(source)[1] == 'discovery_summary'):
            continue
        pages = document_pages(source)
        cover = compact(pages[0]['text']) if pages and pages[0]['page'] == 1 else ''
        if f'发行人{compact(target)}' not in cover:
            continue
        for line in matching:
            if f'{line["year"]}年度第一期科技创新债券募集说明书' not in cover:
                continue
            amounts = re.search(
                r'注册金额人民币(\d+(?:\.\d+)?)亿元本期发行金额人民币(\d+(?:\.\d+)?)亿元', cover)
            if not amounts or (Decimal(amounts[1]), Decimal(amounts[2])) != (
                Decimal(line['registered']), Decimal(line['amount'])
            ):
                continue
            for page in pages:
                body = compact(unicodedata.normalize('NFKC', page['text']))
                use = re.search(r'(\d+(?:\.\d+)?)亿元拟用于偿还金融机构借款,(\d+(?:\.\d+)?)亿元拟用于补充流动资金', body)
                if use and '募集资金的使用' in body and sum(map(Decimal, use.groups())) == Decimal(line['amount']):
                    witnesses.setdefault(line[0], set()).add((sid, page['page'], use[1], use[2]))

    archive = []

    def replace(line):
        choices = witnesses.get(line[0], set())
        if len(choices) != 1:
            return line[0]
        sid, page, debt, working = next(iter(choices))
        archive.append(line[0])
        return (
            f'{line["label"]}募集说明书列示科技创新债券注册额度{line["registered"]}亿元，'
            f'该期拟发行{line["amount"]}亿元（PDF 第 1 页）。[{sid}]'
            f'其中拟用{debt}亿元偿还金融机构借款、{working}亿元补充流动资金'
            f'（PDF 第 {page} 页）。[{sid}]该期实际发行及到账另核。'
        )

    return plan.sub(replace, section), archive


def qualify_bond_prospectus_amounts(section, sources, target, indexed_ids):
    """Keep the proposed size and use of proceeds distinct from actual receipts."""
    lead = re.compile(
        r'(?m)^根据《[^\n》]*(?P<year>20\d{2})年度第一期科技创新债券募集说明书》，'
        r'发行人本次科技创新债券注册金额为人民币(?P<registered>[\d.]+)亿元，'
        r'本期发行金额为(?P<issue>[\d.]+)亿元。募集资金用途明确划分为两部分：'
        r'(?P<debt>[\d.]+)亿元拟用于偿还金融机构借款，(?P<working>[\d.]+)亿元拟用于补充流动资金。'
    )
    planned = lead.search(section)
    if not planned:
        return section, []

    from .company_evidence import document_pages, source_body
    from .company_governance import compact, get
    from .company_source_review import evidence_id

    year, registered, issue, debt, working = planned.group('year', 'registered', 'issue', 'debt', 'working')
    proof = (
        f'注册金额人民币{registered}亿元',
        f'本期发行金额为{issue}亿元',
        f'{debt}亿元拟用于偿还金融机构借款,{working}亿元拟用于补充流动资金',
    )
    witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        if (sid not in indexed_ids or '募集说明书' not in str(get(source, 'title') or '')
                or source_body(source)[1] == 'discovery_summary'):
            continue
        pages = document_pages(source)
        if not pages:
            continue
        cover = compact(pages[0]['text'])
        if (f'发行人{compact(target)}' not in cover
                or f'{year}年度第一期科技创新债券募集说明书' not in cover):
            continue
        for page in pages:
            body = compact(unicodedata.normalize('NFKC', page['text']))
            if all(phrase in body for phrase in proof):
                witnesses.add((sid, page['page']))
    if len(witnesses) != 1:
        return section, []

    sid, page = witnesses.pop()
    cite = f'（募集说明书 PDF 第 {page} 页）。[{sid}]'
    lines = section.splitlines(keepends=True)
    archived = []
    for index, line in enumerate(lines):
        updated = lead.sub(
            lambda match: (
                f'{year}年度第一期科技创新债券募集说明书列明，注册额度为人民币{registered}亿元，'
                f'当期方案拟发行{issue}亿元，其中{debt}亿元拟偿还金融机构借款、'
                f'{working}亿元拟补充流动资金{cite}实际发行规模和资金使用以相应公告与记录为准。'
            ), line,
        )
        if '此外，募集说明书指出，截至' in updated:
            updated = updated.replace(
                f'关于募集资金用途，本期发行金额{issue}亿元中，拟将{debt}亿元用于偿还金融机构借款，'
                f'{working}亿元用于补充流动资金。',
                f'按{year}年度第一期拟发行方案，{debt}亿元拟偿还金融机构借款、'
                f'{working}亿元拟补充流动资金{cite}', 1,
            )
        if f'{year}年度第一期科技创新债券募集说明书》' in updated:
            updated = updated.replace(
                f'本期募集资金中拟用于补充流动资金的{working}亿元明确指向',
                f'该期方案拟将{working}亿元用于补充流动资金，主要用于', 1,
            )
        if updated != line:
            archived.append(line.rstrip('\r\n'))
            lines[index] = updated
    return ''.join(lines), archived


def replayed_bond_prospectus_lines(section, archived, sources, target, indexed_ids):
    """Recover only issuance-plan transformations reproduced from the original."""
    lines = list(dict.fromkeys(line for block in archived for line in block.splitlines()
                               if '科技创新债券募集说明书》' in line
                               or line.startswith('此外，募集说明书指出，截至')))
    leading = [line for line in lines if '发行人本次科技创新债券注册金额' in line]
    if len(leading) != 1:
        return {}
    raw_lines = leading + [line for line in lines if line not in leading]
    fixed, previous = qualify_bond_prospectus_amounts('\n'.join(raw_lines), sources, target, indexed_ids)
    if not previous:
        return {}
    current_lines = set(section.splitlines())
    pairs = {old: new for old, new in zip(raw_lines, fixed.splitlines())
             if old in previous and new in current_lines}
    limits = re.search(r'注册金额为人民币(\d+(?:\.\d+)?)亿元，本期发行金额为(\d+(?:\.\d+)?)亿元',
                       leading[0])
    if limits is None:
        return pairs
    for table in archived:
        if (not table.startswith('| 项目 | 内容 |') or '| **本期发行金额** |' not in table
                or f'| **融资主体** | {target} |' not in table):
            continue
        table_limits = [re.search(
            rf'(?m)^\| \*\*{label}\*\* \| 人民币\s*(\d+(?:\.\d+)?)\s*亿元 \|$', table)
            for label in ('注册金额', '本期发行金额')]
        if not all(table_limits) or tuple(Decimal(m[1]) for m in table_limits) != tuple(map(Decimal, limits.groups())):
            continue
        updated = _qualify_bond_terms_table(table)
        if updated in section.split('\n\n'):
            pairs[table] = updated
    return pairs


def _shareholder_approval(sources, target, indexed_ids, meeting, motion, as_of):
    """Link the meeting date and vote across contiguous pages of an issuer filing."""
    from .company_diligence import exchange
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import _issuer_hosts, issuer, iso
    from .company_source_review import evidence_id

    hosts = _issuer_hosts(sources, target)
    approvals = {}
    heading = target+meeting+'决议公告'
    motion_result = re.compile(r'议案名称:《(?:公司)?关于'+re.escape(motion)+r'的议案》审议结果:(通过|不通过|未通过|否决)')
    closing = re.compile(re.escape(target)+rf'董事会{_PERIOD_END}')
    for source in sources:
        sid = evidence_id(source)
        title = re.sub(r'\s+', '', str(get(source, 'title') or ''))
        if sid not in indexed_ids or meeting+'决议' not in title:
            continue
        meta = get(source, 'source_metadata') or {}
        location = urlparse(str(get(source, 'url')))
        published = re.search(r'/(20\d{2})[-/](\d{2})[-/](\d{2})(?=/)', location.path)
        if published and as_of and '-'.join(published.groups()) > as_of:
            continue
        original = issuer(source, target, hosts)
        disclosure_copy = (location.scheme == 'https' and location.hostname == 'epaper.cs.com.cn'
                           and meta.get('entity_validation') not in {'rejected','ambiguous','related_entity_context'})
        if not (original or disclosure_copy) or source_body(source)[1] == 'discovery_summary':
            continue
        trusted_original = original and exchange(source) and location.scheme == 'https'
        pages = {p['page']:re.sub(r'\s+', '', unicodedata.normalize('NFKC', p['text']))
                 for p in document_pages(source) if not p.get('native_text_issue')}
        for number, raw in pages.items():
            if heading not in raw:
                continue
            header_body = raw.split(heading, 1)[1]
            date_segment = closing.split(header_body, maxsplit=1)[0]
            when = re.search(rf'股东大会召开的时间:(?P<date>{_PERIOD_END})', date_segment)
            if not when or not iso(when['date']) or (as_of and iso(when['date']) > as_of):
                continue
            results = []
            position = number
            page_body = header_body
            while page_body:
                body = closing.split(page_body, maxsplit=1)[0]
                results.extend((result[1], position) for result in motion_result.finditer(body))
                if (not trusted_original or number != 1 or body != page_body
                        or position + 1 not in pages):
                    break
                position += 1
                page_body = pages[position]
            if {status for status,_ in results} == {'通过'}:
                candidate = (trusted_original,sid,min(page for _,page in results))
                existing = approvals.setdefault(when['date'],candidate)
                if candidate[0] and not existing[0]:
                    approvals[when['date']] = candidate
    if len(approvals) == 1:
        date, (_,sid,page) = approvals.popitem()
        return date,sid,page
    return None


def registration_capital_approval(sources, target, indexed_ids, as_of=''):
    from .company_diligence import exchange
    from .company_evidence import source_body
    from .company_governance import compact, get
    from .company_source_review import evidence_id

    proposal = re.compile(
        rf'关于变更注册资本的议案》[^。]{{0,50}}登记的注册资本为(?P<old>{NUMBER})元,'
        rf'[^。]{{0,160}}注册资本变更为(?P<new>{NUMBER})元[^。]*。'
        r'[^。]{0,100}。该议案将提交公司(?P<meeting>20\d{2}年年度股东大会)审议。'
    )
    proposals = {}
    reported_share_changes = set()
    share_change = re.compile(
        rf'(?P<month>20\d{{2}}年\d{{1,2}}月),发行人[^。]{{0,120}}实施回购注销。'
        rf'注销完成后,发行人的注册资本变更为(?P<capital>{NUMBER})元,股本总额变更为(?P<shares>{NUMBER})股。'
    )
    for source in sources:
        sid = evidence_id(source)
        title = compact(get(source, 'title'))
        if sid not in indexed_ids or not ('募集说明书' in title or all(part in title for part in (compact(target), '董事会', '决议公告'))):
            continue
        raw, kind = source_body(source)
        if kind == 'discovery_summary':
            continue
        body = compact(unicodedata.normalize('NFKC', raw))
        if '募集说明书' in title:
            if f'注册名称:{compact(target)}' in body:
                for match in share_change.finditer(body):
                    if money(match['capital'], '元') == money(match['shares'], '元'):
                        reported_share_changes.add((money(match['capital'], '元'), match['month'], sid))
            continue
        for match in proposal.finditer(body):
            approval = _shareholder_approval(sources, target, indexed_ids, match['meeting'], '变更注册资本', as_of)
            if approval:
                identity = (money(match['old'], '元'), money(match['new'], '元'), *approval)
                location = urlparse(str(get(source, 'url') or ''))
                official = exchange(source) and location.scheme == 'https' and not location.username
                proposals.setdefault(identity, set()).add((official, '更新版' in title or '更正版' in title, sid))
    if len(proposals) != 1:
        return None
    (old, new, date, approval, page), equivalent = proposals.popitem()
    _, _, board = max(equivalent, key=lambda item: (item[0], item[1] if item[0] else False, item[2]))
    history = sorted((month, sid) for capital, month, sid in reported_share_changes if capital == new)
    return (old, new, board, date, approval, page, history[0] if len({month for month, _ in history}) == 1 else None)


def align_registration_vote(section, chapter, change, *, cited_in=''):
    """Use the same approval date in the registry overview and funding chapter."""
    if not change:
        return section, []
    old, new, board, date, decision, page, history = change
    approval = f'{date}股东大会审议通过（决议公告 PDF 第 {page} 页）。[{decision}]'
    if chapter == 3:
        if not history:
            return section, []
        month, prospectus = history
        wording = f'{month}回购注销后变更为{new:,}元。'
        if wording not in section or f'[{prospectus}]' not in (cited_in or section):
            return section, []
        before = next(line for line in section.splitlines() if wording in line)
        after = before.replace(
            wording, f'{month}回购注销后，募集说明书记载股本总额为{new:,}股。'
                     f'所列登记资本变更议案于{date}经股东大会通过。[{decision}]'
                     '股份注销与工商变更分别核对，确切工商办结日待核。')
        after = after.removesuffix('上述工商变更事项均处于“完成”状态。')
        return section.replace(before, after, 1), [before]
    if chapter == 10:
        proposed = (f'董事会决议公告载明，公司拟将登记注册资本由{old:,}元变更为{new:,}元，'
                    f'公告发布时尚待股东大会审议。[{board}]')
        if proposed not in section:
            return section, []
        before = next(line for line in section.splitlines() if proposed in line)
        after = before.replace(proposed, f'董事会提议将登记注册资本由{old:,}元变更为{new:,}元。[{board}]'+approval)
        return section.replace(before, after, 1), [before]
    if chapter != 2:
        return section, []
    rows = list(re.finditer(r'(?m)^\| 注册资本 \| (?P<value>[^|]+) \| (?P<note>[^|]+) \|$', section))
    if len(rows) < 2 or any(section[a.end():b.start()] != '\n' for a,b in zip(rows,rows[1:])):
        return section, []
    known = {old, new}
    amounts = [{money(amount,'万元') for amount in re.findall(rf'({NUMBER})\s*万元', row['value'])} for row in rows]
    if not all(values and values <= known for values in amounts) or set.union(*amounts) != known:
        return section, []
    current = next((row for row,values in zip(rows,amounts) if values == {new} and row['value'].endswith('万元')), None)
    if current is None:
        return section, []
    prior_rows = section[rows[0].start():rows[-1].end()]
    notes = [note for note in current['note'].split('<br>') if '存在口径或时点差异' not in note]
    if history:
        notes.append(f'募集说明书披露值 [{history[1]}]')
    replacement = (f'| 注册资本 | {new/Decimal(10000):,}万元（后续披露） | '
                   f'{"<br>".join(notes)}<br>变更前登记金额为{old/Decimal(10000):,}万元。[{board}] {approval} '
                   '确切工商办结日待核。 |')
    section = section.replace(prior_rows, replacement, 1)
    archive = [prior_rows]
    ambiguous = next((line for line in section.splitlines()
                      if line.startswith('根据提供的资料，不同来源对注册资本的记载存在不一致：')
                      and '现有证据未明确解释两个注册资本数值差异的具体原因' in line
                      and all(value in line for value in (f'{old/Decimal(10000):,}', f'{new/Decimal(10000):,}'))), '')
    if ambiguous:
        recap = (f'董事会将登记金额调整与股票期权行权、部分限制性股票回购注销相联系。[{board}]'
                 '审议日期及金额见上表。后续披露的登记金额与同期财报股本在数值上相符。')
        section = section.replace(ambiguous, recap, 1)
        archive.append(ambiguous)
    for line in section.splitlines():
        if '该核准日期代表了最新的工商备案状态' in line:
            archive.append(line)
            section = section.replace(line, line.replace('该核准日期代表了最新的工商备案状态',
                                                        '该日期为本次取得的平台记录所列核准日期'), 1)
    return section, archive


_FUND_CLOSE = re.compile(
    rf'(?m)^根据公开披露信息，(?P<owner>[^\n，]+?)(?P<issue_year>20\d{{2}})年非公开发行A股'
    rf'募集资金净额为(?P<net>{NUMBER})元（约(?P<rounded>{NUMBER})万元）。截至(?P<year>20\d{{2}})年12月31日，'
    rf'该募投项目已全部结项，募集资金专户余额为(?P<balance>{NUMBER})万元。'
    rf'在资金使用方面，(?P=year)年度投入金额为(?P<annual>{NUMBER})万元，累计投入总额为(?P<total>{NUMBER})万元'
    r'(?:（部分来源表述为[\d,.]+亿元）|，约[\d,.]+亿元，按募集资金专项报告原表列示)'
    rf'。(?P<old_ref>\[E-[0-9A-F]{{12}}\])?节余资金(?P<surplus>{NUMBER})万元已永久补充流动资金并完成销户。'
)
_FUND_CLOSE_ASSURANCE = re.compile(
    r'^\n\n(?:关于合规性与具体执行细节，中信证券出具的专项核查报告指出，[^\n]+。'
    r'|公司专项报告转述保荐机构核查结论，[^\n]+年度内未实施所批准的闲置募集资金现金管理计划'
    r'（PDF 第 \d+[–—-]\d+ 页）。\[E-[0-9A-F]{12}\])'
)


def project_issuer_fund_closure(section,target,sources,cutoff='',*,indexed_ids=None):
    """Bind proceeds and zero-balance account closure to their distinct original disclosures."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_FUND_CLOSE.search(section)
    if not claim or match_compact(claim['owner'])!=match_compact(target):
        return section
    assurance=_FUND_CLOSE_ASSURANCE.match(section[claim.end():])
    if not assurance:
        return section
    observed={}
    title=match_compact(target+'关于'+claim['year']+'年年度募集资金存放与实际使用情况专项报告')
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        first=match_compact(pages[1])
        if title not in first or f'募集资金净额为人民币{claim["net"]}元' not in first:
            continue
        balance=[];accounts=[];spending=[];release=[];check=[]
        for n,raw in pages.items():
            body=match_compact(raw)
            if (f'募集资金净额{claim["rounded"]}' in body
                    and f'报告期期末募集资金余额{claim["balance"]}' in body):
                balance.append(n)
            if ('募集资金专户存放情况' in body and '已注销' in body
                    and f'截至{claim["year"]}年12月31日' in body):
                accounts.append(n)
            if (f'发行名称{claim["issue_year"]}年非公开发行a股股票' in body
                    and f'本年度投入募集资金总额{claim["annual"]}' in body
                    and f'已累计投入募集资金总额{claim["total"]}' in body):
                spending.append(n)
            if (f'所有募集资金投资项目已结项，项目节余募集资金{claim["surplus"]}万元' in body
                    and '未实际实施' in body and '募集资金转出补充流动资金' in body):
                release.append(n)
            if ('保荐机构' in body and '不存在变更募集资金用途、改变实施地点' in body
                    and '年度募集资金存放与使用情况无异议' in body):
                check.append(n)
        if all(len(group)==1 for group in (balance,accounts,spending,release,check)):
            observed.setdefault(tuple(group[0] for group in (balance,accounts,spending,release,check)),set()).add(sid)
    if len(observed)!=1:
        return section
    (balance,accounts,spending,release,check),ids=observed.popitem()
    sid=next((eid for eid in ids if claim['old_ref']==f'[{eid}]'),min(ids))
    replacement=(f'公司专项报告将该次融资列为“{claim["issue_year"]}年非公开发行A股股票”，募集资金净额'
                 f'{claim["net"]}元（PDF 第 1 页）。[{sid}]截至{claim["year"]}年末，项目全部结项，节余'
                 f'{claim["surplus"]}万元转出补充流动资金（PDF 第 {release} 页）。[{sid}]专户已注销，'
                 f'期末募集资金余额为{claim["balance"]}万元（PDF 第 {balance}、{accounts} 页）。[{sid}]'
                 f'当年投入{claim["annual"]}万元，累计投入{claim["total"]}万元'
                 f'（附表 PDF 第 {spending} 页）。[{sid}]\n\n'
                 f'公司专项报告载明，年度内未实际实施已批准的闲置募集资金现金管理计划'
                 f'（PDF 第 {release} 页）。[{sid}]保荐机构对当年募集资金存放与使用无异议，专项报告转述其'
                 f'截至年末未发现用途或实施地点变更的结论（PDF 第 {check} 页）。[{sid}]'
                 '临时补流的用款和归还见本章资金使用合规性。')
    return section[:claim.start()]+replacement+section[claim.end()+assurance.end():]


_CASH_PLAN = re.compile(r'(?ms)^(\*\*\d+[.．]\s*闲置募集资金现金管理\*\*)\n'
                        r'(?P<body>.*?)(?=^\*\*\d+[.．]|^### |\Z)')
_CASH_PLAN_APPROVAL = re.compile(
    rf'公司于(?P<date>{_PERIOD_END}).{{0,180}}?董事会第[一二三四五六七八九十百\d]+次会议'
    rf'.{{0,180}}?使用部分闲置募集资金不超过(?P<cap>{NUMBER})万元'
    r'.{0,90}?有保本约定的期限为(?P<term>\d+)个月以内的理财产品'
    r'[（(]包括(?P<examples>[^。()（）]{2,80})[）)]'
    r'.{0,160}?额度内[，,]资金可循环滚动使用。有效期自董事会审议通过之日起一年')
_DEBT_PROCEEDS_RESTRICTION = (
    r'发行人短期内没有大额投资理财产品的计划[，,]发行人承诺未来债务融资工具募集资金不用于投资理财产品')


def project_cash_management_scope(section, target, sources, cutoff='', *, indexed_ids=None):
    """Keep an equity proceeds plan and restrictions on later debt proceeds separate."""
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
    from .company_text import match_compact

    group = _CASH_PLAN.search(section)
    if not group:
        return section
    old = group['body']
    if not {'额度限制', '产品约束', '禁止事项', '实际执行'} <= set(re.findall(r'\*\*([^*]+)\*\*',old)):
        return section
    if '\n### ' in old or any(token in old for token in ('[E-', '[I-')):
        return section
    observed = {}
    restrictions = {(sid,n) for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids)
                    for n,text in pages.items() if re.search(_DEBT_PROCEEDS_RESTRICTION, text)}
    for sid, pages in _exchange_pages(sources, cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = match_compact(pages[1])
        if match_compact(target) not in cover:
            continue
        if '年度募集资金存放与实际使用情况专项报告' not in cover:
            continue
        for n, text in pages.items():
            raw = match_compact(text)
            approval = _CASH_PLAN_APPROVAL.search(raw)
            if not approval:
                continue
            end = match_compact(pages.get(n+1, ''))
            year = approval['date'][:4]
            if (not re.search(rf'{year}年[，,]公司未实际实施', end)
                    or '购买安全性高、流动性好' not in raw
                    or '不购买以股票及其衍生品、无担保债券为投资标的的产品' not in raw):
                continue
            key = approval['date'], approval['cap'], approval['term'], approval['examples']
            observed.setdefault(key,set()).add((sid,n))
    if len(observed) != 1 or len(restrictions) != 1:
        return section
    (approved, cap, term, examples), pages = observed.popitem()
    if cap not in old or term+'个月' not in old:
        return section
    sid, page = min(pages)
    debt, debt_page = next(iter(restrictions))
    date_text = re.sub(r'\s+', '', approved)
    year = date_text[:4]
    body = (
        f'{date_text}，董事会批准对不超过{cap}万元的闲置募集资金进行现金管理，额度可循环使用，'
        '授权期为董事会通过之日起一年。可购产品须有保本约定、流动性好、安全性高，'
        f'产品期限不超过{term}个月，包括{examples}。资金不得用于其他证券投资，'
        '也不得投向以股票及其衍生品或无担保债券为标的的产品'
        f'（募集资金专项报告 PDF 第 {page} 页）。[{sid}]'
        f'公司报告称{year}年度内未实施该现金管理计划（PDF 第 {page+1} 页）。[{sid}]\n\n'
        '债务融资工具募集资金另按募集说明书执行。发行人在该说明书中披露当时暂无大额理财计划，'
        f'并承诺未来债务融资工具募集资金不用于投资理财产品（募集说明书 PDF 第 {debt_page} 页）。[{debt}]\n\n'
    )
    return section[:group.start('body')]+body+section[group.end('body'):]


_REDUNDANT_FUND_RECAP = re.compile(
    rf'(?m)^根据(?P<owner>[^\n，]+)董事会于{_PERIOD_END}发布的《(?P<title>关于(?P<year>20\d{{2}})年年度'
    rf'募集资金存放与实际使用情况专项报告)》，公司主要融资事项为20\d{{2}}年非公开发行A股股票。'
    rf'该笔募集资金到账日期为(?P<receipt>{_PERIOD_END})，币种单位为人民币万元。\n\n'
    rf'截至(?P=year)年末，该次发行的累计投入募集资金总额为(?P<total>{NUMBER})万元，其中(?P=year)年度（本年度）'
    rf'投入募集资金总额为(?P<annual>{NUMBER})万元。在资金使用方面，(?P=year)年公司募投项目未发生变更，'
    r'不存在用超募资金永久补充流动资金或归还银行贷款的情况，亦不存在超募资金用于在建项目及新项目的情况。'
    rf'此外，公司所有募集资金投资项目已结项，产生节余募集资金(?P<surplus>{NUMBER})万元，'
    r'该部分资金已转出补充流动资金并注销相关账户。报告期内，公司不存在两次以上融资且当年分别存在募集资金运用的情形。'
    r'\n\n\[(?P<sid>E-[0-9A-F]{12})\]$'
)
_PROJECT_SURPLUS_ROW=re.compile(
    rf'股东会审议通过日期(?P<name>[^。，：\n]{{4,60}}建设项目)(?P<amount>{NUMBER})用于补流不适用'
)
_PROJECT_SURPLUS_QUOTE=re.compile(
    rf'据原文披露：「\|(?P<name>[^|\n]{{4,100}}建设项目)\s*\|\s*(?P<amount>{NUMBER})\s*\|'
    r'\s*\|\s*用于补\s*流\s*\|(?:\s*(?:不适用)?\s*\|)+」'
)


def project_issuer_fund_recap(section,target,sources,cutoff=''):
    """Preserve the distinct items in a repeated proceeds recap and link each original."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    recap=_REDUNDANT_FUND_RECAP.search(section)
    if not recap or match_compact(recap['owner'])!=match_compact(target):
        return section
    rest=section[:recap.start()]+section[recap.end():]
    repeated=(recap['receipt'], f'当年投入{recap["annual"]}万元，累计投入{recap["total"]}万元',
              f'节余{recap["surplus"]}万元转出补充流动资金', '专户已注销', '项目全部结项',
              '募投项目的情形', '不存在用超募资金永久补充流动资金或归还银行贷款',
              '不存在超募资金用于在建项目及新项目')
    if not all(item in rest for item in repeated):
        return section
    located=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid!=recap['sid'] or match_compact(target+recap['title']) not in match_compact(pages[1]):
            continue
        normalized={page:match_compact(text) for page,text in pages.items()}
        settlements=[(page,row['name']) for page,text in normalized.items()
                     if '节余募集资金使用情况表' in text and '单位：万元' in text
                     and (row:=_PROJECT_SURPLUS_ROW.search(text)) and row['amount']==recap['surplus']]
        filings=[page for page,text in normalized.items()
                 if '公司存在两次以上融资且当年分别存在募集资金运用的，应在专项报告分别说明。'
                    '报告期内，公司不存在上述情形。' in text]
        if len(settlements)==len(filings)==1:
            page,project=settlements[0]
            located.add((sid,page,project,filings[0]))
    if len(located)!=1:
        return section
    sid,page,project,filing=located.pop()
    revised=(f'节余资金明细表列明，{project}节余{recap["surplus"]}万元，用于补充流动资金'
             f'（PDF 第 {page} 页）。[{sid}]公司专项报告称，{recap["year"]}年度不存在两次以上融资且当年分别使用'
             f'募集资金的情形（PDF 第 {filing} 页）。[{sid}]')
    return section[:recap.start()]+revised+section[recap.end():]


def verified_issuer_fund_recap(section,finding,target,sources,indexed_ids,cutoff=''):
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    prior=str(finding.get('text') or '').strip()
    refs=set(finding.get('evidence_ids') or []) & indexed_ids
    if not refs:
        return False
    paragraph=next((line for line in section.splitlines() if line.startswith('节余资金明细表列明，')), '')
    if not paragraph:
        return False
    quote=_PROJECT_SURPLUS_QUOTE.fullmatch(prior)
    if not quote:
        for sid in refs:
            appended=prior+f'\n\n[{sid}]'
            if not _REDUNDANT_FUND_RECAP.fullmatch(appended):
                continue
            probe=section.replace(paragraph,appended,1)
            if project_issuer_fund_recap(probe,target,sources,cutoff)==section:
                return True
        return False

    visible=re.match(rf'节余资金明细表列明，(?P<name>[^，]+)节余(?P<amount>{NUMBER})万元，用于补充流动资金'
                     r'（PDF 第 (?P<page>\d+) 页）。\[(?P<sid>E-[0-9A-F]{12})\]',paragraph)
    if (not visible or visible['sid'] not in indexed_ids or visible['amount']!=quote['amount']
            or match_compact(visible['name'])!=match_compact(quote['name'])):
        return False
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid!=visible['sid']:
            continue
        cover=match_compact(pages[1])
        body=match_compact(pages.get(int(visible['page']),''))
        row=_PROJECT_SURPLUS_ROW.search(body)
        if (match_compact(target) in cover and '年度募集资金存放与实际使用情况专项报告' in cover
                and '节余募集资金使用情况表' in body and '单位：万元' in body and row
                and row.groupdict()=={'name':match_compact(quote['name']),'amount':quote['amount']}):
            return True
    return False


_FINANCING_LEVERAGE_BACKGROUND = re.compile(
    r'此外，背景信息显示，近三年末（(?P<first>20\d{2})-(?P<last>20\d{2})年末）发行人资产负债率'
    r'分别为(?P<a>[\d.]+%)、(?P<b>[\d.]+%)和(?P<c>[\d.]+%)，'
    r'呈上升趋势但整体保持在较低水平，这构成了公司进行股权融资的财务背景之一。'
)


def project_financing_period_leverage(section,target,sources,cutoff=''):
    """Keep year-end leverage readings on the correct side of the proceeds receipt."""
    from .company_growth_review import _issuer_prospectus_pages, _exchange_pages
    from .company_text import match_compact

    match=_FINANCING_LEVERAGE_BACKGROUND.search(section)
    if not match or int(match['last'])-int(match['first'])!=2:
        return section
    first=match['first']
    owner=match_compact(target)
    displayed=re.search(rf'截至({first}年\d{{1,2}}月\d{{1,2}}日)止，募集资金已到位',section)
    if not displayed:
        return section
    receipt=displayed[1]
    if not any(owner in match_compact(pages[1])
               and '募集资金' in match_compact(pages[1]) and receipt in match_compact(pages[1])
               and '划转至公司指定账户' in match_compact(pages[1])
               for _,pages in _exchange_pages(sources,cutoff)):
        return section
    rates=f'{match["a"]}、{match["b"]}和{match["c"]}'
    found={(sid,n) for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,None)
           for n,text in pages.items() if f'表：{first}-{match["last"]}年发行人偿债能力指标分析表' in text
           and f'近三年末，发行人的资产负债率分别为{rates}' in text}
    if len(found)!=1:
        return section
    sid,page=found.pop()
    new=(f'募集说明书列示，{first}—{match["last"]}年末的合并资产负债率分别为{rates}'
         f'（PDF 第 {page} 页）。[{sid}]上述期末均晚于本次股票发行募集资金到账日。')
    return section[:match.start()]+new+section[match.end():]


def project_parent_loan_guarantees(section,sources,target,cutoff=''):
    """List signed borrower and guarantor terms separately from their credit limits."""
    from .company_evidence import document_pages, source_body
    from .company_governance import _table, get
    from .company_management import _issuer_hosts, issuer
    from .company_source_review import evidence_id
    from .company_text import match_compact

    caption='**全资子公司为上市公司借款提供的保证**'
    finance=re.search(r'(?ms)^### 融资情况\n(?P<body>.*?)(?=^### |\Z)',section)
    if not finance or caption in section:
        return section

    hosts=_issuer_hosts(sources,target)
    owner=match_compact(target)
    name=r'[\u4e00-\u9fff]{4,40}(?:有限责任公司|有限公司|银行)'
    entries={}
    for source in sources:
        if ('全资子公司为公司提供担保的公告' not in str(get(source,'title') or '')
                or not issuer(source,target,hosts) or source_body(source)[1]=='discovery_summary'):
            continue
        published=re.search(r'/(20\d{2}-\d{2}-\d{2})/',str(get(source,'url') or ''))
        if not published or (cutoff and published[1]>cutoff):
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        opening=re.search(
            rf'编号[：:]临(?P<notice>20\d{{2}}-\d+){re.escape(owner)}关于全资子公司为公司提供担保的公告'
            rf'.*?申请(?P<limit>{NUMBER})万元集团综合授信额度.*?（编号[：:]临(?P<credit>20\d{{2}}-\d+)）'
            rf'.*?申请借款(?P<signed>{NUMBER})万元并签订了《企业借款合同》',
            pages.get(1,''))
        if not opening:
            continue
        terms=[(p,m) for p,body in pages.items() if (m:=re.search(
            rf'担保协议的主要内容债权人[：:](?P<bank>{name})保证人[：:](?P<guarantor>{name})'
            rf'债务人[：:]{re.escape(owner)}担保金额[：:]人民币(?P<amount>{NUMBER})万元'
            rf'保证方式[：:]连带责任保证',body))]
        if len(terms)!=1:
            continue
        page,agreement=terms[0]
        if (money(agreement['amount'],'万元')!=money(opening['signed'],'万元')
                or money(agreement['amount'],'万元')>money(opening['limit'],'万元')
                or not any('担保双方关系' in body and '是公司的全资子公司' in body for body in pages.values())):
            continue
        sid=evidence_id(source)
        data=(published[1],opening['credit'],opening['limit'],agreement['amount'],agreement['bank'],agreement['guarantor'])
        entries.setdefault(opening['notice'],{}).setdefault(data,[]).append((sid,page))
    if not entries:
        return section
    rows=[]
    for notice,options in sorted(entries.items()):
        if len(options)!=1:
            continue
        (published,credit,limit,amount,bank,guarantor),locators=next(iter(options.items()))
        sid,page=min(locators)
        rows.append([f'{published}（临{notice}）',f'{bank}，{limit}万元（临{credit}）',
                     f'{amount}万元',f'{guarantor}，连带责任保证',f'PDF 第 1、{page} 页 [{sid}]'])
    if not rows:
        return section
    content=caption+'\n\n'+f'以下公告均列{target}为借款人。\n\n'
    content+='\n'.join(_table(['公告日期及编号','公告所列授信依据','本次签约借款','保证方及方式','原件'],rows))
    content+='\n\n公告披露的签约借款需结合提款及还款资料核对，才能确认期末借款余额及剩余可用授信。'
    position=finance.end('body')
    return section[:position].rstrip()+'\n\n'+content+'\n\n'+section[position:]


def align_related_deposit_approval(section, sources, target, indexed_ids, as_of=''):
    """Distinguish the board proposal, shareholder decision and actual bank balance."""
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import _issuer_hosts, issuer, iso
    from .company_source_review import evidence_id

    pending = re.search(r'(?m)^(?P<line>[^\n]*该议案尚需提交公司(?P<year>20\d{2})年年度股东大会审议。)$', section)
    if not pending:
        return section, []
    previous_break = section.rfind('\n\n', 0, pending.start())
    paragraph_start = previous_break+2 if previous_break != -1 else 0
    context = section[paragraph_start:pending.start()]
    bank = re.search(r'拟在(?P<bank>[\u4e00-\u9fff]{2,24}银行)办理存款业务', context)
    if not bank or '单日存款余额上限' not in context:
        return section, []

    meeting = f'{pending["year"]}年年度股东大会'
    approval = _shareholder_approval(sources, target, indexed_ids, meeting, '使用部分闲置自有资金进行存款业务暨关联交易', as_of)
    if not approval:
        return section, []
    date, sid, decision_page = approval
    hosts = _issuer_hosts(sources, target)
    annual = []
    for source in sources:
        aid = evidence_id(source)
        title = str(get(source, 'title') or '')
        location = urlparse(str(get(source, 'url')))
        published = re.search(r'/(20\d{2})[-/](\d{2})[-/](\d{2})(?=/)', location.path)
        publication_day = '-'.join(published.groups()) if published else ''
        if as_of and publication_day and publication_day > as_of:
            continue
        if (aid not in indexed_ids or not title.endswith(iso(date)[:4]+'年年度报告')
                or not issuer(source, target, hosts)
                or source_body(source)[1] == 'discovery_summary'):
            continue
        for page in document_pages(source):
            raw = re.sub(r'\s+', '', unicodedata.normalize('NFKC', page['text']))
            balance = re.search(
                rf'使用部分闲置自有资金进行存款业务暨关联交易的公告》[^。]{{0,150}}{re.escape(bank["bank"])}[^。]{{0,120}}'
                rf'。截至报告期末,公司及子公司在{re.escape(bank["bank"])}存款金额为(?P<balance>{NUMBER})万元。',
                raw,
            )
            if balance:
                annual.append((balance['balance'], aid, page['page']))
    replacement = f'{date}，股东大会审议通过该关联存款议案（决议公告 PDF 第 {decision_page} 页）。[{sid}]'
    year = iso(date)[:4]
    balances = sorted(annual)
    if balances and len({amount for amount, _, _ in balances}) == 1 and (not as_of or as_of >= year+'-12-31'):
        amount, aid, pg = balances[0]
        replacement += f'截至{year}年末，公司及子公司在该行存款{amount}万元（年报 PDF 第 {pg} 页）。[{aid}]'
    original = pending['line']
    updated = original[:original.index('该议案尚需提交公司')] + replacement
    return section[:pending.start()]+updated+section[pending.end():], [original]


def verified_related_deposit_finding(section, finding, sources, target, indexed_ids, cutoff=''):
    """Reconcile the original pending vote and an auditor paragraph with their separate originals."""
    bounded=re.fullmatch(
        r'(?P<deposit>.+?)\n\n此外，(?P<firm>[\u4e00-\u9fff]{2,24}会计师事务所)出具专项审计报告确认，'
        +re.escape(target.removesuffix('科技股份有限公司'))+
        r'(?P<year>20\d{2})年度非经营性资金占用及其他关联资金往来情况汇总表与审计财务报表内容'
        r'在所有重大方面未发现不一致。该表依据《上市公司监管指引第8号》编制，仅供年度报告披露使用。',
        finding.strip(),re.S)
    if not bounded:
        return False
    before=bounded['deposit']
    prefix=before.rsplit('该议案尚需提交公司',1)[0]
    if prefix==before or section.count(prefix)!=1:
        return False
    visible_tail=section.split(prefix,1)[1].split('\n\n',1)[0]
    visible_ids=set(re.findall(r'E-[0-9A-F]{12}',visible_tail))
    after,proof=align_related_deposit_approval(before,sources,target,indexed_ids & visible_ids,cutoff)
    if not proof or after not in section:
        return False
    short=target.removesuffix('科技股份有限公司')
    quote=(f'据原文披露：「{bounded["firm"]}确认，{short}{bounded["year"]}年度非经营性资金占用及其他关联'
           '资金往来情况汇总表与审计财务报表内容在所有重大方面未发现不一致。'
           '该表依据《上市公司监管指引第8号》编制，仅供年度报告披露使用。」')
    return quote in replayed_occupation_scope(section,[quote],sources,target,indexed_ids)


def bind_equity_receipt_table(section, sources, target, indexed_ids):
    """Bind the financing overview to one original page and label its fields precisely."""
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id

    table = re.search(r'(?m)^\| 项目 \| 具体内容/数值 \| 依据来源 \|\n(?:^\|[^\n]+\|[ \t]*\n?)+', section)
    if not table:
        return section, []
    lines = table[0].rstrip().splitlines()
    rows = [tuple(cell.strip().strip('*') for cell in line.strip().strip('|').split('|')) for line in lines[2:]]
    labels = ('专项委托', '融资主体', '计划签约完成状态', '毛额费用净额', '币种单位', '收款主体', '到账日期', '用途')
    if (any(len(row) != 3 for row in rows) or tuple(row[0] for row in rows) != labels
            or rows[1][1] != target
            or any(not re.fullmatch(r'I-[0-9a-f]{16}(?:,\s*I-[0-9a-f]{16})*', row[2], re.I) for row in rows)):
        return section, []
    approved = re.search(r'证监许可〔20\d{2}〕\d+号', rows[0][1])
    date = re.search(r'20\d{2}年\d{1,2}月\d{1,2}日', rows[6][1])
    amounts = re.findall(NUMBER, rows[2][1]+rows[3][1]+rows[7][1])
    if not approved or not date or len(amounts) != 8:
        return section, []
    hosts = _issuer_hosts(sources,target)
    witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        if (sid not in indexed_ids or '募集资金' not in str(get(source,'title') or '')
                or not issuer(source,target,hosts) or source_body(source)[1] == 'discovery_summary'):
            continue
        for page in document_pages(source):
            raw = re.sub(r'\s+', '', page['text'])
            clauses = ('实际募集资金金额和资金到账时间', approved[0],
                       f'获准非公开发行不超过{amounts[0]}股',
                       f'发行人民币普通股（A股）{amounts[1]}股', f'发行价格为{amounts[2]}元/股',
                       f'募集资金总额人民币{amounts[3]}元',
                       f'募集资金净额为人民币{amounts[5]}元', f'计入股本人民币{amounts[6]}元',
                       f'计入资本公积人民币{amounts[7]}元', date[0]+'，主承销商中信证券股份有限公司',
                       '剩余款项划转至公司指定账户', '天圆全', date[0]+'出具')
            fees = (f'不含税发行费用人民币{amounts[4]}元', f'{amounts[4]}元（不含增值税）')
            if all(clause in raw for clause in clauses) and any(fee in raw for fee in fees):
                witnesses.add((page['page'],sid))
    if len(witnesses) != 1:
        return section, []
    page,sid = witnesses.pop()
    display = ('监管核准', '融资主体', '核准上限与实际发行', '募集总额、费用及净额', '币种单位',
               '首次收款账户', '到账及验资日期', '会计入账')
    values = (f'中国证监会批复（{approved[0]}）', target,
              f'核准上限 {amounts[0]} 股，实际发行 A 股 {amounts[1]} 股，发行价 {amounts[2]} 元/股',
              f'总额 {amounts[3]} 元，发行费用 {amounts[4]} 元（不含税），净额 {amounts[5]} 元',
              '人民币（元）', '主承销商中信证券将认购款余款划至公司指定账户',
              f'{date[0]}划转到账，同日出具验资报告',
              f'计入股本 {amounts[6]} 元，计入资本公积 {amounts[7]} 元')
    updated = '\n'.join([*lines[:2], *(f'| **{label}** | {value} | PDF 第 {page} 页 [{sid}] |'
                         for label,value in zip(display,values))])
    revised = section[:table.start()] + updated + table[0][len(table[0].rstrip()):] + section[table.end():]
    scope = ('上述数据来源于中国证券报刊登的公司公告及天圆全会计师事务所出具的验资报告。'
             '本次核验仅针对已披露的非公开发行股票事项，未涉及其他融资渠道或最新融资计划的执行细节。')
    previous = [table[0].rstrip()]
    if scope in revised:
        revised = revised.replace(scope, f'本表依据公司募集资金专项报告（PDF 第 {page} 页）。[{sid}]'
                                  '表中股本和资本公积为会计入账金额，募集资金的项目投向见本章“资金使用合规性”。',1)
        previous.append(scope)
    return revised, previous


_STRATEGY_REVIEW = re.compile(
    r'(?ms)^(\*\*1\. 核心业务布局与AI战略进展\*\*\n)'
    r'公司在(?P<year>20\d{2})年发布了新一代产品[^\n]+年度“提质增效重回报”行动方案[^\n]+\n\n'
    r'(?P<finance>\*\*2\. 财务承压下的资金分配策略\*\*\n[^\n]+\n\n)'
    r'(?P<governance>\*\*3\. 治理结构优化与激励机制调整\*\*\n)'
    r'为提升管理效率及强化责任落实[^\n]+\n'
    r'[*-][ \t]+\*\*取消监事会\*\*[^\n]+\n'
    r'[*-][ \t]+\*\*强化履职责任\*\*[^\n]+\n'
    r'[*-][ \t]+\*\*员工激励\*\*[^\n]+\n'
    r'[*-][ \t]+\*\*投资者沟通\*\*[^\n]+(?=\n\n\*\*资料局限性说明\*\*)'
)


def project_issuer_strategy_actions(section,target,sources,cutoff='',*,indexed_ids=None):
    """Read the issuer's measured implementation claims and keep plan and use separate."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact, match_text

    claim=_STRATEGY_REVIEW.search(section)
    if not claim:
        return section
    year=claim['year']
    records=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=match_compact(pages[1])
        title=f'关于{year}年度“提质增效重回报”行动方案的评估报告'
        if match_compact(target) not in cover or title not in cover:
            continue
        texts={no:match_compact(raw) for no,raw in pages.items()}
        products=[(no,re.search(r'发布核心产品“([^”]{2,40})”',match_text(pages[no])),
                       re.search(rf'{year}年末[^。]{{1,80}}?相关产品和服务签约客户超(?P<count>\d+)家',text))
                  for no,text in texts.items()]
        purchases=[(no,re.search(
            rf'(?P<start>20\d{{2}}年\d{{1,2}}月\d{{1,2}}日)[-—–至](?P<end>{year}年\d{{1,2}}月\d{{1,2}}日)期间回购了'
            rf'(?P<shares>{NUMBER})股[，,]支付金额合计(?P<cash>{NUMBER})元',text))
                   for no,text in texts.items() if '库存股用于未来员工持股计划或股权激励' in text]
        governance=[(no,re.search(r'等(?P<count>\d+)项内部治理制度进行了修订',text))
                    for no,text in texts.items() if all(value in text for value in
                        ('取消监事会','董事会审计委员会行使','参与监管机构举办的专题培训'))]
        communications=[no for no,text in texts.items() if '组织召开了' in text and '线上业绩说明会' in text]
        if any(len([row for row in group if all(row)])!=1 for group in (products,purchases,governance)) or len(communications)!=1:
            continue
        product_page,product,customer=next(row for row in products if all(row))
        purchase_page,purchase=next(row for row in purchases if all(row))
        governance_page,revised=next(row for row in governance if all(row))
        product_name=' '.join(product[1].split())
        records.add((sid,product_page,product_name,customer['count'],purchase_page,*purchase.groups(),
                     governance_page,revised['count'],communications[0]))
    if len(records)!=1:
        return section
    sid,bip_page,product,customers,buy_page,start,end,shares,cash,gov_page,rules,investor_page=records.pop()
    sales=(f'公司在{year}年发布{product}，并披露截至{year}年末AI相关产品和服务签约客户超过{customers}家'
           f'（行动方案评估报告 PDF 第 {bip_page} 页）。[{sid}]签约客户数量与实际收入、回款分别核对。')
    governance=(
        f'- **监督架构**。公司披露取消监事会，由董事会审计委员会行使相关职权，并修订{rules}项内部治理制度'
        f'（行动方案评估报告 PDF 第 {gov_page} 页）。[{sid}]股东会表决及章程见第4章。\n'
        f'- **履职培训**。公司披露组织重点任职人员参加监管机构专题培训'
        f'（行动方案评估报告 PDF 第 {gov_page} 页）。[{sid}]\n'
        f'- **股份回购**。{start}至{end}累计回购{shares}股，支付{cash}元，留作员工持股计划或股权激励'
        f'（行动方案评估报告 PDF 第 {buy_page} 页）。[{sid}]实际授予和执行见第4、8章。\n'
        f'- **投资者沟通**。公司披露通过上证路演中心召开年度、半年度和三季度业绩说明会'
        f'（行动方案评估报告 PDF 第 {investor_page} 页）。[{sid}]')
    return (section[:claim.start()]+claim[1]+sales+'\n\n'+claim['finance']+claim['governance']+governance+
            section[claim.end():])



def verified_strategy_and_distribution(section, finding, target, sources, indexed_ids, cutoff=''):
    """Recheck the issuer action plan, vote and contradictory cash-flow statements separately."""
    from .company_distribution_history import project_distribution_approval
    from .company_evidence import source_body
    from .company_source_review import evidence_id
    from .company_text import match_compact

    old=str(finding.get('text') or '').strip()
    claim=_STRATEGY_REVIEW.search(old)
    if not claim or not old.startswith(f'根据{target}（以下简称“公司”）披露的'):
        return False
    if old[:claim.start()].strip() not in section or old[claim.end():].strip() not in section:
        return False
    year=claim['year']
    revised=project_issuer_strategy_actions(old,target,sources,cutoff,indexed_ids=indexed_ids)
    if revised==old:
        return False
    head,tail=revised.split(claim['finance'],1)
    actions=head[len(old[:claim.start()]):].strip()
    governance=tail[:tail.index('\n\n**资料局限性说明**')].strip()
    if actions not in section or governance not in section:
        return False
    legacy_sales=old[claim.start():claim.start('finance')]
    product=re.search(r'发布了新一代产品“([^”]+)”',legacy_sales)
    customers=re.search(r'签约客户已超过(\d+)家',legacy_sales)
    if not product or not customers or (
            match_compact(product[1]) not in match_compact(actions) or f'签约客户超过{customers[1]}家' not in actions):
        return False
    old_buy=re.search(r'期间回购股份([\d.]+)万股',claim[0])
    new_buy=re.search(r'累计回购([\d,]+)股',governance)
    old_rules=re.search(r'修订了(\d+)项制度',claim[0])
    if not old_buy or not new_buy or not old_rules or f'修订{old_rules[1]}项内部治理制度' not in governance:
        return False
    rounded=Decimal(old_buy[1])
    if (Decimal(new_buy[1].replace(',',''))/10000).quantize(rounded,rounding=ROUND_HALF_UP)!=rounded:
        return False

    proposal=(f'{year}年年度利润分配方案公告载明，公司拟不派发现金红利、不送红股、不以资本公积金转增股本。')
    approved=project_distribution_approval(proposal,target,sources,cutoff,indexed_ids=indexed_ids)
    if approved==proposal or approved not in section:
        return False
    profit=re.search(
        rf'实现归属于上市公司股东的净利润为(?P<group>-{NUMBER})元，母公司净利润为(?P<parent>-{NUMBER})元，母公司期末未分配利润为(?P<retained>-{NUMBER})元。',
        claim['finance'],
    )
    compare=re.search(
        rf'利润分配方案公告称经营活动现金流量净额为负。(?P<notice>\[E-[A-F0-9]{{12}}\])'
        rf'{year}年经审计年报列示，合并经营活动现金流量净额为(?P<group>{NUMBER})元，上年为(?P<prior>-{NUMBER})元'
        r'（PDF 第 \d+ 页）。母公司同年经营活动现金流量净额为[\d,]+元（PDF 第 \d+ 页）。'
        r'(?P<annual>\[E-[A-F0-9]{12}\])公告未说明该处所用口径，差异原因仍待核实。',section,
    )
    if not profit or not compare or '经营活动产生的现金流量净额为负' not in claim['finance']:
        return False
    profit_line=f'公告列示归母净利润为{profit["group"]}元、母公司净利润为{profit["parent"]}元、母公司期末未分配利润为{profit["retained"]}元。'
    if approved+profit_line+compare[0] not in section:
        return False
    notice = next((source for source in sources if evidence_id(source)==compare['notice'][1:-1]), None)
    if notice is None:
        return False
    original = match_compact(source_body(notice)[0])
    if not all(value in original for value in profit.groupdict().values()):
        return False
    legacy_cash=(
        f'该公告同时表述经营活动现金流量净额为负；{year}年经审计年报列示集团经营活动现金流量净额为'
        f'{compare["group"]}元，上年为{compare["prior"]}元。集团口径按经审计年报列示，公告未在该段说明其现金流口径，差异原因仍待核实。'
        +compare['notice']+compare['annual']
    )
    verified,archived=align_distribution_cash_flow_scope(legacy_cash,sources,target,indexed_ids)
    return bool(archived and verified==compare[0])


def project_independent_director_fund_oversight(section,target,sources,cutoff='',*,indexed_ids=None):
    """Attribute disclosed attendance, oversight and opinions to their signed annual statement."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    anchor=re.search(r'(?m)^### 战略布局\s*$',section)
    if not anchor or '**独立董事履职披露**' in section or '### 资金使用合规性' not in section:
        return section
    title=re.escape(match_compact(target))+r'独立董事(?P<year>20\d{2})年度述职报告'
    records=[]
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        compact={number:match_compact(raw) for number,raw in pages.items()}
        lead=re.search(title,compact[1])
        signers={match[1] for text in compact.values()
                  if (match:=re.search(re.escape(match_compact(target))+r'独立董事([\u4e00-\u9fff]{2,4})二[〇零]',text))}
        if not lead or len(signers)!=1:
            continue
        for no,text in compact.items():
            attendance=re.search(r'公司共召开了(\d+)次董事会[，,](\d+)次股东会[，,]'
                                 r'除(一次|两次|\d+次)股东会因故未参加外[，,]其他会议本人全部出席',text)
            meetings=re.search(r'作为审计委员会主任委员[，,]共召集审计委员会会议(\d+)次',text)
            opinions=compact.get(no+1,'')
            appointment=compact.get(no+2,'')
            if (attendance and meetings and all(phrase in opinions for phrase in
                    ('应当披露的关联交易','没有损害公司及非关联股东的利益','财务会计报告','聘用、解聘承办上市公司审计业务'))
                    and '聘任或者解聘高级管理人员' in appointment):
                absent=int({'一次':'1','两次':'2'}.get(attendance[3],attendance[3][:-1]))
                boards,holders=int(attendance[1]),int(attendance[2])
                if 0<absent<=holders:
                    records.append((sid,lead['year'],signers.pop(),no,boards,holders,absent,meetings[1]))
                break
    if len(records)!=1:
        return section
    sid,year,name,page,boards,holders,absent,meetings=records[0]
    paragraph=(f'**独立董事履职披露**。{name}在{year}年度述职中列示，出席当年{boards}次董事会会议和'
               f'{holders}次股东会中的{holders-absent}次，并召集审计委员会会议{meetings}次'
               f'（述职报告 PDF 第 {page} 页）。[{sid}]'
               '该独立董事在报告中说明了对关联交易、财务报告、聘用审计机构及董事和高管任免事项的关注，'
               f'并判断其所审阅的披露关联交易未损害公司及非关联股东利益（述职报告 PDF 第 {page+1}、{page+2} 页）。[{sid}]')
    return section[:anchor.start()]+paragraph+'\n\n'+section[anchor.start():]

def verified_independent_director_statement(section,old,target,sources,indexed_ids,cutoff=''):
    archived=re.fullmatch(
        r'据原文披露：「独立董事(?P<name>[\u4e00-\u9fff]{2,4})(?P<year>20\d{2})年度出席大部分董事会及股东会会议，'
        r'参与专门委员会工作，对关联交易、财务报告、审计机构聘任、高管提名等事项发表独立意见，'
        r'认为公司决策合法合规，未发现损害股东利益情形。」',old)
    if not archived:
        return False
    before='### 资金使用合规性\n\n'
    after='\n\n### 战略布局'
    replay=project_independent_director_fund_oversight(before+after.lstrip('\n'),target,sources,cutoff,indexed_ids=indexed_ids)
    paragraph=replay.removeprefix(before).removesuffix(after)
    return (paragraph.startswith(f'**独立董事履职披露**。{archived["name"]}在{archived["year"]}年度述职中列示')
            and paragraph in section)


def align_distribution_cash_flow_scope(section, sources, target, indexed_ids):
    """Compare both annual cash flow statements before interpreting the distribution notice."""
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_source_review import evidence_id

    conflict = re.search(
        rf'该公告同时表述经营活动现金流量净额为负；(?P<year>20\d{{2}})年经审计年报列示集团经营活动现金流量净额为'
        rf'(?P<group>{NUMBER})元，上年为(?P<prior>-{NUMBER})元。'
        r'集团口径按经审计年报列示，公告未在该段说明其现金流口径，差异原因仍待核实。'
        r'(?P<refs>(?:\[E-[0-9A-F]{12}\])+)', section)
    if not conflict:
        return section, []
    year = conflict['year']
    references = set(re.findall(r'E-[0-9A-F]{12}', conflict['refs'])) & indexed_ids
    row_label = r'\s*'.join('经营活动产生的现金流量净额')
    amounts = re.compile(rf'(?m)^[ \t]*{row_label}[ \t]+(-?{NUMBER})[ \t]+(-?{NUMBER})[ \t]*$')
    statement = re.compile(r'(?m)^[ \t]*(合并|母公司)现金流量表[ \t]*$')
    witnesses = set()
    announcements = set()
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids:
            continue
        raw,origin = source_body(source)
        meta = get(source, 'source_metadata') or {}
        if (origin == 'discovery_summary' or meta.get('entity_validation') in
                {'rejected','ambiguous','related_entity_context'} or target not in re.sub(r'\s+', '', raw)):
            continue
        if sid in references:
            notice = re.sub(r'\s+', '', raw)
            if (f'公司{year}年度出现亏损且经营活动产生的现金流量净额为负' in notice
                    and re.search(rf'{year}年(?:年)?度利润分配方案', notice)):
                announcements.add(sid)
        title = re.sub(r'\s+', '', str(get(source, 'title') or ''))
        if title != f'{target}{year}年年度报告':
            continue
        pages = {page['page']:unicodedata.normalize('NFKC', page['text']) for page in document_pages(source)}
        readings = {}
        for page,text in pages.items():
            for heading in statement.finditer(text):
                body = (text[heading.end():] + '\n' + pages.get(page+1, '')).lstrip()
                body = statement.split(body, maxsplit=1)[0]
                head = re.sub(r'\s+', '', body[:360])
                if not re.search(rf'^{year}年1[-—–至]12月单位:元币种:人民币', head):
                    continue
                rows = amounts.findall(body)
                if len(rows) == 1:
                    physical = page if amounts.search(text[heading.end():]) else page+1
                    readings.setdefault(heading[1], set()).add((physical, *rows[0]))
        if all(len(readings.get(label,())) == 1 for label in ('合并','母公司')):
            group, = readings['合并']
            parent, = readings['母公司']
            if group[1:] == (conflict['group'], conflict['prior']):
                witnesses.add((group, parent, sid))
    if not announcements or len({(group,parent) for group,parent,_ in witnesses}) != 1:
        return section, []
    group,parent,sid = min(witnesses,key=lambda row:(row[2] not in references,row[2]))
    cited_notice = ''.join(f'[{eid}]' for eid in sorted(announcements))
    replacement = (
        f'利润分配方案公告称经营活动现金流量净额为负。{cited_notice}'
        f'{year}年经审计年报列示，合并经营活动现金流量净额为{group[1]}元，上年为{group[2]}元'
        f'（PDF 第 {group[0]} 页）。母公司同年经营活动现金流量净额为{parent[1]}元'
        f'（PDF 第 {parent[0]} 页）。[{sid}]公告未说明该处所用口径，差异原因仍待核实。')
    revised = section[:conflict.start()] + replacement + section[conflict.end():]
    end = section.find('\n', conflict.end())
    previous_line = section[section.rfind('\n', 0, conflict.start())+1:None if end == -1 else end]
    return revised, [previous_line]


def align_financing_close_summary(section, sources, target, indexed_ids):
    """Distinguish an issue label, regulator approval and the recorded receipt date."""
    from .company_diligence import exchange
    from .company_evidence import source_body
    from .company_governance import get
    from .company_management import issuer, _issuer_hosts, iso
    from .company_source_review import evidence_id

    claim=re.compile(rf'(?P<year>20\d{{2}})年非公开发行(?:A股)?募集资金净额约(?P<amount>{NUMBER})亿元')
    if not claim.search(section):
        return section,[]
    hosts=_issuer_hosts(sources,target)
    receipts=set()
    for source in sources:
        sid=evidence_id(source)
        title=re.sub(r'\s+','',str(get(source,'title') or ''))
        if sid not in indexed_ids or '募集资金' not in title or '专项报告' not in title:
            continue
        raw,origin=source_body(source)
        meta=get(source,'source_metadata',{}) or {}
        if (origin=='discovery_summary' or meta.get('entity_validation') in
                {'rejected','ambiguous','related_entity_context'}):
            continue
        heading=re.search(r'(?m)^#{1,3}[ \t]+'+re.escape(target)+r'[ \t]*$',raw[:700])
        if not (issuer(source,target,hosts) or (exchange(source) and heading)):
            continue
        body=re.sub(r'\s+','',unicodedata.normalize('NFKC',raw))
        approval=re.search(r'证监许可[〔(\[](?P<year>20\d{2})[〕)\]]\d+号',body)
        detail=re.search(r'\|发行名称\|(?P<label>20\d{2}年非公开发行A股股票)\|'
                         r'(?:\|[ :-]+)+\|\|募集资金到账(?:时间|日期)\|'
                         r'(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)\|',body)
        net=set(re.findall(rf'募集资金净额为人民币({NUMBER})元',body))
        if approval and detail and len(net)==1 and iso(detail['date']):
            receipts.add((approval['year'],detail['label'],detail['date'],net.pop(),sid))
    if not receipts:
        return section,[]

    archive=[]
    lines=section.splitlines(keepends=True)
    for index,line in enumerate(lines):
        if line.startswith('|'):
            continue
        found=claim.search(line)
        if not found:
            continue
        amount=Decimal(found['amount'].replace(',',''))
        supported={(label,when,sid) for year,label,when,net,sid in receipts
                   if year==found['year'] and when[:4]!=year
                   and (money(net,'元')/100_000_000).quantize(amount,rounding=ROUND_HALF_UP)==amount}
        if len(supported)!=1:
            continue
        label,when,sid=supported.pop()
        replacement=f'定增方案“{label}”所募资金于{when}到账，净额约{found["amount"]}亿元'
        next_line=line[:found.start()]+replacement+line[found.end():]
        if f'[{sid}]' not in next_line:
            next_line=next_line.rstrip('\r\n')+f'[{sid}]'+('\n' if line.endswith('\n') else '')
        archive.append(line.rstrip('\r\n'))
        lines[index]=next_line
    return ''.join(lines),archive


_FUND_DATE_CORRECTION='已校正的旧表述（审批日期曾写作用款日期，以正文为准）\n'
_FUND_DATE_MERGE='已合并的旧表述（临时补流日期以正文为准）\n'
_FUND_COMPLIANCE_HEADING='### 资金使用合规性'
_RECIPIENT_CONFLATION=re.compile(
    r'(?m)^\*\s+\*\*收款主体\*\*：(?P<parent>[^。\n]+?)及其募投项目实施主体全资子公司'
    r'（如(?P<subsidiary>[^。\n]+)）。$')
_EQUITY_RECEIPT_RECAP=re.compile(
    rf'(?m)^[^\n。]+的融资活动主要包含已完成的(?P<label>20\d{{2}}年非公开发行A股股票)及拟实施的境外发行H股计划。'
    rf'根据公开披露文件，(?P=label)的募集资金总额为人民币(?P<gross>{NUMBER})元，'
    rf'扣除发行费用人民币(?P<fees>{NUMBER})元后，实际到账净额为人民币(?P<net>{NUMBER})元，'
    rf'资金于(?P<date>20\d{{2}}年\d{{1,2}}月\d{{1,2}}日)到账。'
    rf'截至(?P<year>20\d{{2}})年12月31日，该笔募集资金投资项目已全部结项，'
    rf'累计投入募集资金总额达(?P<cumulative>{NUMBER})万元（即约{NUMBER}亿元），'
    rf'其中(?P=year)年度投入金额为(?P<annual>{NUMBER})万元；'
    rf'项目节余募集资金(?P<surplus>{NUMBER})万元已转出补充流动资金，相关专户已注销。$')


def has_equity_receipt_scope_conflict(section):
    return bool(_RECIPIENT_CONFLATION.search(section))


_RELATED_FUNDS_LINES={
    3:re.compile(r'针对关联方资金占用，(?P<year>20\d{2})年度专项审计确认不存在控股股东及其附属企业的非经营性资金占用，仅存在正常的内部借款往来。'),
    6:re.compile(r'(?m)^\*\s+\*\*审计意见与资金往来\*\*：[^\n]+?'
                 rf'截至(?P<year>20\d{{2}})年末，[^\n]*?其他应收款期末余额达(?P<balance>{NUMBER})万元'
                 rf'（约{NUMBER}亿元）[^\n]+$'),
    7:re.compile(r'(?m)^在内部资源调配方面，根据安永华明会计师事务所出具的(?P<year>20\d{2})年度专项审计报告，'
                 rf'[^\n]*?期末往来资金余额为(?P<balance>{NUMBER})元[^\n]*?。(?=外部融资方面)'),
    10:re.compile(r'(?m)^根据安永华明会计师事务所出具的(?P<year>20\d{2})年度非经营性资金占用及其他关联资金往来情况专项审计报告及汇总表，'
                  rf'[^\n]*?非经营性往来期末余额为(?P<balance>{NUMBER})元[^\n]*?。[^\n]*没有发现不一致之处。$'),
}


def related_funds_needs_reconciliation(section,chapter):
    pattern=_RELATED_FUNDS_LINES.get(chapter)
    return bool(pattern and pattern.search(section))


def align_related_funds_across_chapters(section,chapter,sources,target,indexed_ids):
    """Anchor the closing balance to the explicit currency unit in the parent accounts."""
    from .company_diligence import exchange
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id

    if not related_funds_needs_reconciliation(section,chapter):
        return section,[]
    pattern=_RELATED_FUNDS_LINES[chapter]
    original=pattern.search(section)
    year=original['year']
    annual=set()
    reports=set()
    hosts=_issuer_hosts(sources,target)
    for source in sources:
        sid=evidence_id(source)
        if sid not in indexed_ids or source_body(source)[1]=='discovery_summary':
            continue
        title=re.sub(r'\s+','',str(get(source,'title') or ''))
        pages={row['page']:re.sub(r'\s+','',re.sub(r'(?<=\d)\s+(?=\d)','|',row['text']))
               for row in document_pages(source)}
        if title==target+year+'年年度报告' and issuer(source,target,hosts):
            anchors=[page for page,text in pages.items() if '母公司财务报表主要项目注释' in text]
            for page,text in pages.items():
                amount=re.search(rf'单位：元币种：人民币因资金集中管理而列报于其他应收款的金额({NUMBER})',text)
                if amount and any(0<=page-anchor<=12 for anchor in anchors):
                    url=str(get(source,'url') or '')
                    annual.add((sid,page,money(amount[1],'元'),exchange(source) and url.startswith('https://')))
        elif title.startswith('关于'+target+'非经营性资金占用及其他关联资金往来情况') and exchange(source):
            for page,text in pages.items():
                if ('单位：万元' in text and target+year+'年度非经营性资金占用及其他关联资金往来情况表' in text
                        and '子公司及其控制的法人其他应收款' in pages.get(page+1,'')):
                    continued=pages[page+1]
                    row=re.search(rf'子公司及其控制的法人其他应收款(?:{NUMBER}\|){{4}}({NUMBER})借款非经营性往来',
                                  continued)
                    note=re.search(r'注1[：:]本公司向本公司之子公司([^。]+?)等子公司提供的内部借款',continued)
                    if row and note:
                        reports.add((sid,page,money(row[1],'元'),note[1]))
    if len({(page,amount) for _,page,amount,_ in annual})!=1 or len({entry[1:] for entry in reports})!=1:
        return section,[]
    annual_id,annual_page,amount,_=min(annual,key=lambda row:(not row[3],row[0]))
    fund_id,table_page,fund_amount,subsidiaries=min(reports)
    if amount!=fund_amount:
        return section,[]
    known=original.groupdict().get('balance')
    if known and money(known,'万元' if chapter==6 else '元') not in {amount,amount*10}:
        return section,[]
    balance=f'{amount:,.0f}元（约{amount/Decimal(100_000_000):.2f}亿元）'
    annual_reference=f'（年报 PDF 第 {annual_page} 页）。[{annual_id}]'
    table_reference=f'（专项表 PDF 第 {table_page}–{table_page+1} 页）。[{fund_id}]'
    if chapter==3:
        replacement=f'{year}年度专项表分别列示非经营性资金占用与子公司借款，明细见第10章{table_reference}'
    elif chapter==6:
        replacement=(f'*   **母公司关联资金往来**：{year}年末因资金集中管理列报的其他应收款为{balance}'
                     +annual_reference+'子公司还款能力及资产减值风险需结合实际回款核对。明细见第10章。')
    elif chapter==7:
        replacement=f'{year}年末母公司资金集中管理形成的其他应收款为{balance}，明细见第10章'+annual_reference
    else:
        replacement=(f'专项表列示母公司向{subsidiaries}等子公司提供内部借款，计入其他应收款{table_reference}'
                     f'{year}年末余额为{balance}'+annual_reference+
                     f'专项表第 {table_page} 页表头标为“万元”，续表列示的期末数与年报按元披露的金额一致。'
                     '期末余额采用年报单位，期初及当年发生、偿还和利息金额待按原始台账核对。')
    start,end=original.span()
    revised=section[:start]+replacement+section[end:]
    archive=[original[0]]
    if chapter==10:
        missing=re.search(r'(?m)^本次核验仅基于上述片段证据，未获取关于募集资金监管账户流水、关联方存款明细、'
                          r'有息负债具体构成或非经营性资金占用排查的专项审计报告或银行对账单。[^\n]*$',revised)
        if missing:
            archive.append(missing[0])
            revised=(revised[:missing.start()]+'非经营性资金占用及关联资金往来有专项表，主要余额见下文。'
                     '募集资金监管账户流水、关联方存款明细和有息负债的具体构成仍需银行对账单、合同或明细台账支持。'
                     +revised[missing.end():])
    return revised,archive


def reconcile_parent_cash_flow_with_fund_table(section,sources,target,indexed_ids):
    """Show the audited cash-flow comparison without resolving the conflicting table unit."""
    from .company_diligence import exchange
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id

    block=re.search(
        rf'(?m)^专项表列示[^\n]+?专项表 PDF 第 (?P<table_page>\d+)–\d+ 页\）。'
        rf'\[(?P<fund_id>E-[A-F0-9]+)\](?P<year>20\d{{2}})年末余额为{NUMBER}元[^\n]+?'
        rf'\[(?P<annual_id>E-[A-F0-9]+)\][^\n]+?期末余额采用年报单位，'
        r'期初及当年发生、偿还和利息金额待按原始台账核对。$',
        section,
    )
    if not block or not {block['fund_id'],block['annual_id']}<=indexed_ids:
        return section
    originals={
        evidence_id(src):src for src in sources if source_body(src)[1]!='discovery_summary'
    }
    annual,fund=(originals.get(block[key]) for key in ('annual_id','fund_id'))
    if not annual or not fund or not exchange(fund):
        return section
    year=block['year']
    if (not issuer(annual,target,_issuer_hosts(sources,target))
            or re.sub(r'\s+','',str(get(annual,'title') or ''))!=target+year+'年年度报告'):
        return section

    def compact_pages(source):
        return {page['page']:re.sub(r'\s+','',re.sub(r'(?<=\d)\s+(?=\d)','|',page['text']))
                for page in document_pages(source)}

    fund_pages=compact_pages(fund)
    table_page=int(block['table_page'])
    if '单位：万元' not in fund_pages.get(table_page,''):
        return section
    line=re.search(
        rf'子公司及其控制的法人其他应收款{NUMBER}\|({NUMBER})\|{NUMBER}\|({NUMBER})\|{NUMBER}借款非经营性往来',
        fund_pages.get(table_page+1,''),
    )
    if not line:
        return section
    reported_paid,reported_received=(money(value,'元') for value in line.groups())
    pages=compact_pages(annual)
    for page,text in sorted(pages.items()):
        if not re.search(
            rf'母公司现金流量表{year}年1[—–－-]12月单位：元币种：人民币',
            pages.get(page-1,'')+text,
        ):
            continue
        paid=re.search(rf'支付其他与投资活动有关的现金({NUMBER})\|{NUMBER}',text)
        received=re.search(rf'收到其他与投资活动有关的现金({NUMBER})\|{NUMBER}',text)
        if not paid or not received or money(paid[1],'元')!=reported_paid:
            continue
        cash_received=money(received[1],'元')
        difference=abs(cash_received-reported_received)
        if difference>1:
            continue
        comparison=(
            f'同年度母公司现金流量表按人民币元列示其他投资活动现金支出{reported_paid:,.0f}元、'
            f'现金收入{cash_received:,.0f}元（年报 PDF 第 {page} 页）。[{block["annual_id"]}]'
            f'支出与专项表中的往来发生额数字相同，收入与专项表中的偿还额'
            + (f'{reported_received:,.0f}相差1。' if difference else '数字相同。')
            + '专项表的表头单位及字段对应关系仍待发行人澄清，期初、利息和逐笔借还明细留待后续核对。'
        )
        old_tail='期初及当年发生、偿还和利息金额待按原始台账核对。'
        start=block.end()-len(old_tail)
        return section[:start]+comparison+section[block.end():]
    return section


def align_equity_receipt_and_project_accounts(section,sources,target,indexed_ids):
    """Distinguish the first receipt of equity proceeds from project accounts."""
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id

    found=_RECIPIENT_CONFLATION.search(section)
    if not found or found['parent']!=target:
        return section,[]
    hosts=_issuer_hosts(sources,target)
    for source in sources:
        sid=evidence_id(source)
        title=str(get(source,'title') or '')
        if sid not in indexed_ids or '募集资金' not in title or '报告' not in title or not issuer(source,target,hosts):
            continue
        if source_body(source)[1]=='discovery_summary':
            continue
        pages={row['page']:re.sub(r'\s+','',row['text']) for row in document_pages(source)}
        receipts=[page for page,text in pages.items()
                  if '实际募集资金金额和资金到账时间' in text and '剩余款项划转至公司指定账户' in text]
        accounts=[page for page,text in pages.items()
                  if '募集资金存储情况' in text and '账户名称' in text and found['subsidiary'] in text]
        if not receipts or not accounts:
            continue
        replacement=(f'*   **首次收款账户**：主承销商将认购款余款划至{target}指定账户'
                     f'（PDF 第 {min(receipts)} 页）。[{sid}]\n'
                     f'*   **项目专户**：{found["subsidiary"]}列于后续募集资金专户表'
                     f'（PDF 第 {min(accounts)} 页）。[{sid}]')
        revised=section[:found.start()]+replacement+section[found.end():]
        archive=[found[0]]
        for page,text in pages.items():
            if ('募集资金存放与使用情况无异议' not in text or target+'董事会' not in text
                    or '不存在变更募集资金用途、改变实施地点' not in text):
                continue
            old='中信证券专项核查报告列示，'
            claim=re.search(
                re.escape(old)+r'截至20\d{2}年末未变更募集资金用途或实施地点，'
                rf'保荐机构对当年的存放与使用情况无异议（PDF 第 {page} 页）。\[{sid}\]',revised)
            if claim:
                archive.append(claim[0])
                revised=revised[:claim.start()]+'公司专项报告转述保荐机构核查结论，'+revised[claim.start()+len(old):]
                break
        recap=_EQUITY_RECEIPT_RECAP.search(revised)
        if recap:
            before=revised[:recap.start()]
            details=('gross','fees','net','date','cumulative','annual','surplus')
            if (all(recap[key] in before for key in details)
                    and '该募投项目已全部结项' in before and '完成销户' in before):
                revised=(before+f'定增“{recap["label"]}”的到账金额、资金用途和项目结项情况见上文。'
                         '下文列示H股发行申请进展。'+revised[recap.end():])
                archive.append(recap[0])
        return revised,archive
    return section,[]


_FUND_ASSURANCE_PAIR = re.compile(
    r'(?m)^\* +\*\*监管评价\*\*：不存在募集资金管理违规情形。[^\n]+?'
    r'并对(?P<year>20\d{2})年度募集资金存放与使用情况无异议。\n'
    r'\* +\*\*审计意见\*\*：[^\n]+?非经营性资金占用及其他关联资金往来情况汇总表进行了专项审计[^\n]*'
)


def align_fund_assurance_scope(section, sources, target, indexed_ids):
    """Distinguish a sponsor's check, an assurance opinion and a reconciliation."""
    from .company_evidence import document_pages, get, source_body
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id
    from .company_text import match_compact

    summary = _FUND_ASSURANCE_PAIR.search(section)
    if not summary:
        return section, []
    year = summary['year']
    name = match_compact(target)
    hosts = _issuer_hosts(sources, target)
    groups = {'sponsor': set(), 'assurance': set(), 'reconciliation': set()}
    occupation_tables = set()
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or not issuer(source, target, hosts):
            continue
        raw, origin = source_body(source)
        if origin == 'discovery_summary' or '情况' not in str(get(source, 'title') or ''):
            continue
        for page in document_pages(source) or [{'page': None, 'text': raw}]:
            body = match_compact(page['text'])
            where = (sid, page['page'])
            if (f'截至{year}年12月31日' in body and '查阅了公司募集资金存放银行对账单' in body
                    and '抽查了大额募集资金使用原始凭证' in body and '不存在变更募集资金用途、改变实施地点' in body
                    and f'在{year}年度募集资金存放与使用情况无异议' in body and name+'董事会' in body):
                groups['sponsor'].add(where)
            if (name in body and '募集资金存放与实际使用情况鉴证报告' in body
                    and '在所有重大方面按照' in body and f'如实反映了{year}年度' in body
                    and '募集资金存放与实际使用情况' in body):
                groups['assurance'].add(where)
            if (name in body and f'{year}年度' in body and '非经营性资金占用及其他关联资金往来情况的专项说明' in body
                    and '在所有重大方面没有发现不一致之处' in body and '并未对汇总表所载资料执行额外的审计程序' in body):
                groups['reconciliation'].add(where)
            if page['page'] and name+year+'年度非经营性资金占用及其他关联资金往来情况表' in body:
                occupation_tables.add(where)
    if not all(groups.values()):
        return section, []

    def reference(kind):
        sid, page = min(groups[kind], key=lambda row: (row[1] is None, row[1] or 0, row[0]))
        return (f'（PDF 第 {page} 页）' if page is not None else '') + f'。[{sid}]'

    revised = '\n'.join((
        f'* **保荐核查**：公司专项报告转述，保荐机构查阅银行对账单及台账、抽查大额使用凭证并访谈。'
        f'保荐机构未发现募集资金使用违反相关规定的情形，对{year}年度募集资金存放与使用无异议' + reference('sponsor'),
        f'* **募集资金鉴证**：会计师认为，公司专项报告在所有重大方面按适用规则编制，如实反映了{year}年度募集资金存放与实际使用情况'
        + reference('assurance'),
        f'* **关联资金往来专项说明**：会计师将{year}年度公司编制的汇总表与审计时复核的会计资料和已审财务报表核对，'
        '未发现重大不一致。汇总表沿用财报审计程序，会计师未执行额外审计程序' + reference('reconciliation'),
    ))
    result = section[:summary.start()] + revised + section[summary.end():]
    archived = [summary[0]]
    duplicate = re.search(
        r'(?m)^保荐机构及会计师事务所对募集资金管理的核查结论进一步佐证了业务数据的可信度。[^\n]+?'
        r'具体使用情况与已披露情况一致。\[E-[0-9A-F]{12}\]$',
        result,
    )
    if duplicate and year+'年度' in duplicate[0]:
        archived.append(duplicate[0])
        result = (result[:duplicate.start()]
                  + '募集资金的保荐核查和会计师鉴证见本章“资金使用合规性”。'
                  '客户合同、交付验收及回款凭证仍需逐笔核对。'
                  + result[duplicate.end():])
    broad_claim = re.search(
        r'(?m)^([^\n]+闲置募集资金暂时补充流动资金[^\n]+?归还至募集资金专项账户。)'
        r'保荐机构查阅了公司募集资金存放银行对账单[^\n]+?未发现募集资金使用违反相关法律法规的情形。'
        r'([^\n]+?终止。)除上述已披露的关联方内部借款及募集资金临时补流外，'
        rf'审计报告显示[^\n]+?在{year}年度无非经营性资金占用或往来记录。$',
        result,
    )
    tables = sorted((page, sid) for sid, page in occupation_tables
                    if any(item[0] == sid for item in groups['reconciliation']))
    if broad_claim and tables:
        page, sid = tables[0]
        archived.append(broad_claim[0])
        paragraph = (
            broad_claim[1] + broad_claim[2] + '保荐机构的核查范围见本章“资金使用合规性”。'
            + f'关联资金专项表将资金占用与其他关联资金往来分列（PDF 第 {page} 页）。[{sid}]'
            + '已披露的子公司内部借款见上文，逐笔交易仍须查原始台账和银行流水。'
        )
        result = result[:broad_claim.start()] + paragraph + result[broad_claim.end():]
    return result, archived


def _occupation_scope_records(sources, target, indexed_ids):
    from .company_evidence import document_pages, get, source_body
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id
    from .company_text import match_compact

    name = match_compact(target)
    hosts = _issuer_hosts(sources, target)
    for source in sources:
        sid = evidence_id(source)
        if sid not in indexed_ids or not issuer(source, target, hosts):
            continue
        if source_body(source)[1] == 'discovery_summary' or '非经营性资金占用' not in str(get(source, 'title') or ''):
            continue
        pages = document_pages(source)
        if not pages or pages[0]['page'] != 1:
            continue
        firm = re.search(r'审计单位[:：]([\u4e00-\u9fff]{2,28}会计师事务所)', match_compact(pages[0]['text']))
        if not firm:
            continue
        for page in pages:
            body = match_compact(page['text'])
            year = re.search(r'后附的(20\d{2})年度非经营性资金占用及其他关联资金往来情况汇总表', body)
            if (not year or name+'董事会' not in body or '非经营性资金占用及其他关联资金往来情况的专项说明' not in body
                    or '在所有重大方面没有发现不一致之处' not in body
                    or '并未对汇总表所载资料执行额外的审计程序' not in body
                    or not all(field in body for field in ('所复核的会计资料', '经审计的财务报表', '上市公司监管指引第8号'))
                    or not re.search(r'本专项说明仅供'+re.escape(name)+r'为'+year[1]+r'年?度报告披露使用', body)):
                continue
            yield sid, page['page'], year[1], firm[1]


_OCCUPATION_SCOPE = re.compile(
    r'(?m)^\* +\*\*关联资金往来专项说明\*\*：会计师将(?P<year>20\d{2})年度公司编制的汇总表与审计时复核的会计资料和'
    r'已审财务报表核对，未发现重大不一致。汇总表沿用财报审计程序，会计师未执行额外审计程序'
    r'（PDF 第 (?P<page>\d+) 页）。\[(?P<eid>E-[A-F0-9]{12})\]'
)
_OCCUPATION_USE='汇总表依《上市公司监管指引第8号》编制。专项说明供该年度年报披露使用。'


def align_occupation_scope(section, sources, target, indexed_ids):
    match = _OCCUPATION_SCOPE.search(section)
    if not match or section[match.end():].startswith(_OCCUPATION_USE):
        return section, []
    if not any((sid, str(page), year) == (match['eid'], match['page'], match['year'])
               for sid, page, year, _ in _occupation_scope_records(sources, target, indexed_ids)):
        return section, []
    return section[:match.end()] + _OCCUPATION_USE + section[match.end():], [match[0]]


def replayed_occupation_scope(section, archived, sources, target, indexed_ids):
    match = _OCCUPATION_SCOPE.search(section)
    if not match:
        return {}
    complete_scope = section[match.end():].startswith(_OCCUPATION_USE)
    records = {(sid, str(page), year, firm) for sid, page, year, firm in
               _occupation_scope_records(sources, target, indexed_ids)
               if (sid, str(page), year) == (match['eid'], match['page'], match['year'])}
    if len(records) != 1:
        return {}
    _, _, year, firm = records.pop()
    names = {target, target.removesuffix('科技股份有限公司'), target.removesuffix('股份有限公司')}
    names = '|'.join(re.escape(name) for name in sorted(names) if len(name) >= 4)
    if not names:
        return {}
    quote = re.compile(
        rf'据原文披露：「{re.escape(firm)}确认，(?:{names}){year}年度非经营性资金占用及其他关联资金往来情况'
        r'汇总表与审计财务报表内容在所有重大方面未发现不一致。'
        r'(?P<use>该表依据《上市公司监管指引第8号》编制，仅供年度报告披露使用。)?」'
        r'(?P<refs>(?:\s*\[E-[A-F0-9]{12}\])*)'
    )
    rendered = match[0] + (_OCCUPATION_USE if complete_scope else '')
    result = {match[0]: rendered} if complete_scope and match[0] in archived else {}
    for block in archived:
        prior = quote.fullmatch(block.strip())
        if prior and (not prior['use'] or complete_scope):
            result[block.strip()[:prior.start('refs')]] = rendered
    return result


def replayed_fund_assurance_blocks(section, archived, sources, target, indexed_ids):
    summary_prefix = re.compile(r'^\* +\*\*监管评价\*\*：')
    starts = ('保荐机构及会计师事务所对募集资金管理的核查结论进一步佐证了业务数据的可信度。',
              '此外，在募集资金使用方面，')
    related = list(dict.fromkeys(
        block for block in archived if summary_prefix.match(block) or block.startswith(starts)
    ))
    summaries = [block for block in related if summary_prefix.match(block)]
    if len(summaries) != 1:
        return {}
    prior = '\n\n'.join(summaries + [block for block in related if block not in summaries])
    fixed, changed = align_fund_assurance_scope(prior, sources, target, indexed_ids)
    fixed_blocks = fixed.split('\n\n')
    if len(related) != len(fixed_blocks):
        return {}
    pairs = dict(zip(prior.split('\n\n'), fixed_blocks))
    visible = '\n' + section + '\n'
    replayed = {}
    for old in changed:
        current = pairs[old]
        # The recap can be shortened only when a separate, verified actual
        # drawdown and repayment remains visible in the chapter.
        detail = [line for line in section.splitlines() if line.startswith('*   **实际执行**：董事会于')]
        candidate = '\n'.join(detail + [current])
        shortened, _ = align_temporary_fund_dates(candidate, sources, target, indexed_ids)
        if shortened != candidate:
            current = shortened.splitlines()[-1]
        if '\n' + current + '\n' in visible:
            replayed[old] = current
    return replayed


def replayed_fund_balance_quotes(section, archived, sources, target, indexed_ids, *, corrections=()):
    """Trace archived balances and explicit amount corrections to the issuer tables."""
    from .company_diligence import exchange, issuer_heading
    from .company_evidence import document_pages, get, source_body
    from .company_source_review import evidence_id

    recap = re.compile(
        rf'(?m)^根据公开披露信息，{re.escape(target)}(?P<tranche>20\d{{2}})年非公开发行A股募集资金净额为'
        rf'(?P<amount>{NUMBER})元（约(?P<rounded>{NUMBER})万元）。截至'
        rf'(?P<end>(?P<year>20\d{{2}})年12月31日)，该募投项目已全部结项，募集资金专户余额为0\.00万元。'
        r'[^\n]+'
    )
    quote = re.compile(
        rf'据原文披露：「公司(20\d{{2}})年非公开发行(?:A股)?募集资金净额({NUMBER})(万元|元)，'
        r'截至(20\d{2}年12月31日)(?:，募投项目已全部结项，募集资金专户余额为0\.00万元|专户余额为零)。」'
        r'(?P<old_refs>(?:\s*\[E-[0-9A-F]{12}\])*)'
    )
    old_amounts = re.compile(
        rf'据原文披露：「公司(?P<tranche>20\d{{2}})年非公开发行(?:A股)?募集资金净额(?P<net>{NUMBER})元，'
        rf'截至(?P<end>20\d{{2}}年12月31日)专户余额为零。本年度投入(?P<annual>{NUMBER})万元，'
        rf'累计投入(?P<total>{NUMBER})(?P<unit>万元|亿元)。」'
    )
    projected = re.compile(
        rf'(?m)^公司专项报告将该次融资列为“(?P<tranche>20\d{{2}})年非公开发行A股股票”，募集资金净额'
        rf'(?P<amount>{NUMBER})元（PDF 第 1 页）。\[(?P<eid>E-[0-9A-F]{{12}})\]'
        rf'截至(?P<year>20\d{{2}})年末，项目全部结项，节余{NUMBER}万元转出补充流动资金'
        r'（PDF 第 (?P<close>\d+) 页）。\[(?P=eid)\]专户已注销，期末募集资金余额为0\.00万元'
        r'（PDF 第 (?P<balance>\d+)、(?P<accounts>\d+) 页）。\[(?P=eid)\]'
        rf'当年投入(?P<annual>{NUMBER})万元，累计投入(?P<total>{NUMBER})万元'
        r'（附表 PDF 第 (?P<spending>\d+) 页）。\[(?P=eid)\]$'
    )
    summaries = [*recap.finditer(section), *projected.finditer(section)]
    if len(summaries) != 1:
        return {}
    visible = summaries[0]
    summary = visible.groupdict()
    precise = visible.re is projected
    expected = (money(summary['amount'], '元') / Decimal(10000)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if precise:
        summary.update(end=f'{summary["year"]}年12月31日', rounded=f'{expected:,}')
        displayed_amounts = summary
    else:
        match = re.search(
            rf'{summary["year"]}年度投入金额为(?P<annual>{NUMBER})万元，'
            rf'累计投入总额为(?P<total>{NUMBER})万元，约(?P<rounded>{NUMBER})亿元，按募集资金专项报告原表列示。'
            r'\[(?P<eid>E-[0-9A-F]{12})\]', visible[0])
        displayed_amounts = match.groupdict() if match else {}
    witnesses = set()
    investment_witnesses = set()
    for source in sources:
        sid = evidence_id(source)
        if f'[{sid}]' not in visible[0] or sid not in indexed_ids or not exchange(source):
            continue
        if source_body(source)[1] == 'discovery_summary':
            continue
        pages = document_pages(source)
        meta = get(source, 'source_metadata', {}) or {}
        if (not pages or pages[0].get('native_text_issue') or not issuer_heading(pages, target)
                or meta.get('entity_validation') in {'rejected', 'ambiguous', 'related_entity_context'}):
            continue
        raw = {p['page']: re.sub(r'\s+', '', p['text']) for p in pages if not p.get('native_text_issue')}
        def cited_pages(key):
            return [raw.get(int(summary[key]), '')] if precise else raw.values()

        date = summary['end']
        issue = summary['tranche'] + '年非公开发行A股股票'
        amount = summary['amount']
        rounded = summary['rounded']
        headline = f'关于{summary["year"]}年年度募集资金存放与实际使用情况专项报告'
        if headline not in raw.get(1, ''):
            continue
        exact = f'净额为人民币{amount}元' in raw[1] if precise else any(
            f'净额为人民币{amount}元' in page for page in raw.values())
        total = any(issue in page and date in page and f'二、募集资金净额{rounded}' in page
                    and '三、报告期期末募集资金余额0.00' in page for page in cited_pages('balance'))
        accounts = any(f'截至{date}，公司募集资金专户存放情况如下' in page and issue in page
                       and '报告期末余额账户状态' in page and '0.00已注销' in page for page in cited_pages('accounts'))
        closed = any(f'{summary["year"]}年，公司所有募集资金投资项目已结项' in page for page in cited_pages('close'))
        if exact and total and accounts and closed and expected == Decimal(rounded.replace(',', '')):
            witnesses.add(sid)
            if displayed_amounts and displayed_amounts['eid'] == sid:
                annual, cumulative = displayed_amounts['annual'], displayed_amounts['total']
                disposition = (money(cumulative, '万元') / Decimal(100000000)).quantize(
                    Decimal('0.01'), rounding=ROUND_HALF_UP)
                if (precise or disposition == money(displayed_amounts['rounded'], '元')) and any(
                    issue in page and '募集资金使用情况对照表' in page and '单位：万元' in page
                    and f'本年度投入募集资金总额{annual}' in page
                    and re.search(rf'已累计投入募集资金总额[:：]?{re.escape(cumulative)}(?![\d.,])', page)
                    for page in cited_pages('spending')
                ):
                    investment_witnesses.add(sid)
    if len(witnesses) != 1:
        return {}
    verified = {}
    for archived_block in archived:
        match = quote.fullmatch(archived_block.strip())
        if not match:
            continue
        tranche, value, unit, end = match.group(1, 2, 3, 4)
        expected = summary['amount'] if unit == '元' else summary['rounded']
        if tranche == summary['tranche'] and end == summary['end'] and money(value, unit) == money(expected, unit):
            # Keep the exact archived quote as the key. The contract separately
            # requires the current paragraph to appear in the chapter.
            literal = archived_block.strip()[:match.start('old_refs')]
            verified[literal] = visible[0]
    if investment_witnesses == witnesses:
        for old in corrections:
            match = old_amounts.fullmatch(old.strip())
            if not match or match['tranche'] != summary['tranche'] or match['end'] != summary['end']:
                continue
            if (money(match['net'], '元') == money(summary['amount'], '元')
                    and money(match['annual'], '万元') == money(displayed_amounts['annual'], '万元')
                    and money(match['total'], match['unit']) != money(displayed_amounts['total'], '万元')):
                verified[old.strip()] = visible[0]
    return verified


def align_equity_fund_replacement(section, sources, target, indexed_ids):
    """Keep the authorized amount, project outlays, and fees distinct."""
    from .company_evidence import document_pages, get, source_body
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id

    claim = re.search(
        rf'(?m)^在募集资金使用相关的专项穿透核验中，[^\n]*?公司于(?P<approved>{_PERIOD_END})召开[^\n]*?'
        rf'募集资金投资项目自筹资金人民币(?P<total>{NUMBER})元进行置换。[^\n]*?\[E-[0-9A-F]{{12}}\]$',
        section,
    )
    if not claim:
        return section, []
    approved = re.sub(r'\s+', '', claim['approved'])
    total = money(claim['total'], '元')
    facts = {}
    hosts = _issuer_hosts(sources, target)
    for source in sources:
        sid = evidence_id(source)
        title = str(get(source, 'title') or '')
        if (sid not in indexed_ids or '募集资金' not in title or '报告' not in title
                or source_body(source)[1] == 'discovery_summary' or not issuer(source, target, hosts)):
            continue
        for page in document_pages(source):
            text = re.sub(r'\s+', '', page['text'])
            original = re.search(
                rf'{re.escape(approved)}[^。]{{0,180}}?自筹资金人民币({NUMBER})元进行置换'
                rf'[^。]{{0,240}}?实际投资额({NUMBER})元[^。]{{0,160}}?发行费用[，,]共计人民币({NUMBER})元',
                text,
            )
            if not original:
                continue
            completed = re.search(
                rf'截至({_PERIOD_END})上述款项已用募集资金予以置换', text[original.end():original.end()+350],
            )
            if not completed:
                continue
            approved_total, projects, fees = (money(value, '元') for value in original.groups())
            if approved_total == total and projects + fees == approved_total:
                location = (page['page'], sid)
                key = (projects, fees, completed[1])
                facts[key] = min(location, facts.get(key, location))
    if len(facts) != 1:
        return section, []
    (projects, fees, completed), (page, sid) = facts.popitem()
    replacement = (
        f'{approved}，公司董事会审议通过使用募集资金置换前期自筹资金。'
        f'置换总额{total:,.2f}元，其中募投项目先期投入{projects:,.2f}元、已支付的发行费用{fees:,.2f}元。'
        f'截至{completed}，上述款项已完成置换（募集资金专项报告 PDF 第 {page} 页）。[{sid}]'
    )
    return section[:claim.start()] + replacement + section[claim.end():], [claim[0]]


def align_temporary_fund_dates(section, sources, target, indexed_ids):
    from .company_diligence import exchange, issuer_heading
    from .company_evidence import document_pages, get, source_body
    from .company_management import iso
    from .company_source_review import evidence_id

    claim=re.compile(rf'子公司于(?P<start>{_PERIOD_END})使用(?P<amount>{NUMBER})(?P<unit>{UNIT})'
                     r'闲置募集资金(?:临时|暂时)补流，同年(?P<returned>\d{1,2}月\d{1,2}日)归还')
    recap = re.compile(
        rf'此外，在募集资金使用方面，公司全资子公司(?P<company>[^，。\n]{{2,55}}有限公司)'
        rf'曾于(?P<start>{_PERIOD_END})起使用不超过(?P<amount>{NUMBER})(?P<unit>{UNIT})'
        rf'闲置募集资金暂时补充流动资金，并于(?P<returned>{_PERIOD_END})全额归还至募集资金专项账户。'
    )
    details=re.compile(rf'(?:报告期内[，,])?子公司实际使用(?:了)?(?P<amount>{NUMBER})(?P<unit>{UNIT})闲置募集资金进行暂时补流。'
                       rf'起始日期为(?P<start>{_PERIOD_END})，归还日期为(?P<returned>{_PERIOD_END})，'
                       r'已按期全额归还至(?:公司开立的)?募集资金专项账户。')
    if not (claim.search(section) or recap.search(section) or details.search(section)):
        return section,[]
    recap_companies = {}
    table=re.compile(r'闲置募集资金临时补充流动资金明细表[\s\S]{0,450}?人民币万元'
                     r'[\s\S]{0,450}?起始日期[\s\S]{0,150}?董事会审议通过日期'
                     r'[\s\S]{0,120}?归还募集资金日期[\s\S]{0,120}?归还募集资金金额')
    row=re.compile(rf'(?P<amount>{NUMBER})(?P<start>{_PERIOD_END})\d{{1,2}}个月'
                   rf'(?P<approved>{_PERIOD_END})(?P<returned>{_PERIOD_END})(?P<paid>{NUMBER})(?!\d)')
    facts=set()
    for source in sources:
        sid=evidence_id(source)
        meta=get(source,'source_metadata') or {}
        if (sid not in indexed_ids or not exchange(source) or source_body(source)[1]=='discovery_summary'
                or '募集资金' not in str(get(source,'title') or '')
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        pages=document_pages(source)
        if not issuer_heading(pages,target):
            continue
        for page in pages:
            body=re.sub(r'\s+','',page['text'])
            prefix=table.search(body)
            if not prefix:
                continue
            entry=row.match(body,prefix.end())
            if not entry:
                continue
            dates=tuple(iso(entry[key]) for key in ('approved','start','returned'))
            amount=money(entry['amount'],'万元')
            if all(dates) and dates[0]<dates[1]<=dates[2] and amount==money(entry['paid'],'万元'):
                fact = (*dates, amount, sid, page['page'])
                facts.add(fact)
                recap_companies[fact] = set(re.findall(
                    r'全资子公司([^，。]{2,55}有限公司)拟使用', body[:prefix.start()]))
    archive=[]
    original_lines=section.splitlines(keepends=True)
    revised=list(original_lines)
    for index,line in enumerate(original_lines):
        found=claim.search(line)
        if not found or line.lstrip().startswith(('|','>','据原文披露')):
            continue
        when=iso(found['start'])
        returned=iso(when[:4]+'年'+found['returned']) if when else ''
        verified=[fact for fact in facts if fact[0]==when and fact[2]==returned
                  and fact[3]==money(found['amount'],found['unit'])]
        if len({fact[:4] for fact in verified})!=1:
            continue
        approved,start,end,_,sid,page=min(verified)
        replacement=(f'董事会于{approved}审议通过临时补流，子公司于{start}实际使用'
                     f'{found["amount"]}{found["unit"]}，于{end}全额归还')
        citation=f'（专项报告 PDF 第 {page} 页）[{sid}]'
        matches=[]
        for detail_index,detail_line in enumerate(original_lines):
            detail=details.search(detail_line)
            if not detail or detail_index==index or not detail_line.lstrip().startswith(('*','-')):
                continue
            amount,unit,used,returned=detail.groups()
            if iso(used)==start and iso(returned)==end and money(amount,unit)==verified[0][3]:
                matches.append((detail_index,detail))
        if len(matches)==1 and _FUND_COMPLIANCE_HEADING in section:
            detail_index,detail=matches[0]
            detail_line=original_lines[detail_index]
            revised[detail_index]=(detail_line[:detail.start()]+replacement+'至募集资金专项账户'+citation
                                   +'。'+detail_line[detail.end():])
            replacement='临时补流的审批、用款及归还日期见本章“资金使用合规性”'
            archive.append(_FUND_DATE_MERGE+detail_line.rstrip())
        else:
            replacement+=citation
        revised[index]=line[:found.start()]+replacement+line[found.end():]
        archive.append(_FUND_DATE_CORRECTION+line.rstrip())
    if _FUND_COMPLIANCE_HEADING in section:
        for index, line in enumerate(original_lines):
            detail = details.search(line)
            if not detail or revised[index] != line or not line.lstrip().startswith(('*', '-')):
                continue
            at = ''.join(original_lines[max(0, index-4):index])
            expected = iso(detail['start']), iso(detail['returned']), money(detail['amount'], detail['unit'])
            candidates = [fact for fact in facts if fact[1:4] == expected and any(
                f'全资子公司{owner}拟使用' in at for owner in recap_companies[fact])]
            if len({fact[:4] for fact in candidates}) != 1:
                continue
            approved, start, returned, _, sid, page = min(candidates)
            replacement = (f'董事会于{approved}审议通过临时补流，子公司于{start}实际使用'
                           f'{detail["amount"]}{detail["unit"]}，于{returned}全额归还至募集资金专项账户'
                           f'（专项报告 PDF 第 {page} 页）[{sid}]。')
            revised[index] = line[:detail.start()] + replacement + line[detail.end():]
            archive.append(line.rstrip())
    current = ''.join(revised)
    for match in recap.finditer(current):
        expected = iso(match['start']), iso(match['returned']), money(match['amount'], match['unit'])
        linked = [fact for fact in facts if fact[1:4] == expected and match['company'] in recap_companies[fact]]
        if len(linked) != 1:
            continue
        approved, start, returned, _, sid, page = linked[0]
        proof = re.compile(
            rf'董事会于{approved}审议通过临时补流，子公司于{start}实际使用({NUMBER})({UNIT})，'
            rf'于{returned}全额归还至募集资金专项账户（专项报告 PDF 第 {page} 页）\[{sid}\]'
        )
        existing = list(proof.finditer(current))
        if len(existing) != 1 or money(*existing[0].groups()) != expected[2]:
            continue
        line_start = current.rfind('\n', 0, match.start()) + 1
        line_end = current.find('\n', match.end())
        archive.append(current[line_start:line_end if line_end != -1 else None])
        current = current.replace(match[0],
            '临时补流的审批、用款及归还日期见本章“资金使用合规性”。', 1)
        break
    return current, archive


_FUND_PROGRESS_OVERCLAIM='各项目按计划推进，无变更或超募使用情况。'
_FUND_TOTAL_RECAP=re.compile(
    r'(?m)^募集资金专项报告列示，(?P<year>20\d{2})年投入(?P<annual>[\d,.]+)万元，'
    r'累计投入(?P<total>[\d,.]+)万元，约[\d,.]+亿元。此处金额采用专项报告原表口径。'
    r'(?P<citation>\[E-[0-9A-F]{12}\])$')


def verified_parent_fund_reconciliation(section, finding, candidates, target, sources, indexed_ids, cutoff=''):
    """Recheck a composite finding after its balances and assurance were separated."""
    from .company_growth_review import _exchange_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    old = str(finding.get('text') or '').strip()
    balance, separator, recap = old.partition('\n\n')
    claim = _RELATED_FUNDS_LINES[10].fullmatch(balance)
    surplus = re.search(rf'公司已将结余募集资金({NUMBER})万元转出补充流动资金，', recap)
    if not (claim and separator and surplus and recap.startswith('此外，在募集资金使用方面，')):
        return False
    # A separately archived copy of an annual report must not displace the
    # exact original the report cites when rechecking the comparison.
    lines = [line for line in section.splitlines() if line.startswith((
        '专项表列示母公司向', '* **保荐核查**：', '* **募集资金鉴证**：',
        '* **关联资金往来专项说明**：', '*   **实际执行**：董事会于',
    ))]
    cited = {sid for line in lines for sid in re.findall(r'\[(E-[A-F0-9]{12})\]', line)} & indexed_ids
    sources = [source for source in sources if evidence_id(source) in cited]
    amended, archives = align_related_funds_across_chapters(balance, 10, sources, target, indexed_ids)
    observed = reconcile_parent_cash_flow_with_fund_table(amended, sources, target, indexed_ids)
    if archives != [balance] or observed == amended or observed not in section:
        return False
    scope_pairs = {match[0] for block in candidates if (match := _FUND_ASSURANCE_PAIR.search(block))
                   and match['year'] == claim['year']}
    if len(scope_pairs) != 1:
        return False
    scope, _, relocated = align_fund_assurance_scope(scope_pairs.pop()+'\n\n'+recap, sources, target, indexed_ids)[0].partition('\n\n')
    if not relocated or relocated == recap or scope not in section:
        return False
    details = '\n'.join(line for line in section.splitlines() if line.startswith('*   **实际执行**：董事会于'))
    final, changed = align_temporary_fund_dates(details+'\n\n'+relocated, sources, target, indexed_ids)
    if changed != [relocated] or final.split('\n\n', 1)[1] not in section:
        return False
    sponsor = re.search(r'(?m)^\* \*\*保荐核查\*\*：[^\n]+\[(E-[A-F0-9]{12})\]$', scope)
    if not sponsor:
        return False
    for sid, pages in _exchange_pages(sources, cutoff):
        if sid != sponsor[1]:
            continue
        first = match_compact(pages[1])
        if match_compact(target+'关于'+claim['year']+'年年度募集资金存放与实际使用情况专项报告') not in first:
            continue
        required = (
            f'项目节余募集资金{surplus[1]}万元', '将结余募集资金转出补充流动资金',
            '注销该募集资金项目相关账户', '募集资金监管协议也随之终止',
        )
        return any(all(anchor in text for anchor in required) for text in map(match_compact, pages.values()))
    return False


def align_fund_project_progress(section, sources, indexed_ids):
    """Separate a construction delay from a change in use of proceeds."""
    from .company_evidence import get, source_body
    from .company_source_review import evidence_id

    recap=_FUND_TOTAL_RECAP.search(section)
    if not recap and _FUND_PROGRESS_OVERCLAIM not in section:
        return section,[]
    archive=[]
    def progress_source_priority(source):
        title=re.sub(r'\s+', '', str(get(source, 'title') or ''))
        explicit_report=bool(re.search(r'募集资金(?:存放与实际使用情况)?专项报告',title))
        return not explicit_report, evidence_id(source)

    for source in sorted(sources,key=progress_source_priority):
        sid=evidence_id(source)
        if sid not in indexed_ids or f'[{sid}]' not in section:
            continue
        raw,origin=source_body(source)
        if origin=='discovery_summary':
            continue
        raw=re.sub(r'\s+','',raw)
        delay=re.search(
            r'(?P<project>[^。；，：|]{4,60}建设项目)达到预定可使用日期的时间由'
            r'(?P<original>20\d{2}年\d{1,2}月)预计延期至(?P<revised>20\d{2}年\d{1,2}月\d{1,2}日)',
            raw)
        if delay and all(phrase in raw for phrase in (
                '不存在变更募集资金用途、改变实施地点','所有募集资金投资项目已结项',
                '不存在用超募资金永久补充流动资金或归还银行贷款',
                '不存在超募资金用于在建项目及新项目')):
            for line in section.splitlines():
                if _FUND_PROGRESS_OVERCLAIM not in line or not line.lstrip().startswith(('*','-')):
                    continue
                project=delay['project']
                if project not in section or delay['original'] not in section or delay['revised'] not in section:
                    continue
                corrected=(f'{project}的预定可使用日期由{delay["original"]}延至{delay["revised"]}。'
                           f'专项报告披露募集资金用途及实施地点未变更。[{sid}]')
                if not all(phrase in section for phrase in ('不存在用超募资金永久补充流动资金或归还银行贷款',
                                                            '不存在超募资金用于在建项目及新项目')):
                    corrected+=('专项报告亦披露，当期没有将超募资金用于永久补流、'
                                f'偿还银行贷款、在建项目或新项目。[{sid}]')
                section=section.replace(line,line.replace(_FUND_PROGRESS_OVERCLAIM,corrected),1)
                archive.append(line)
        if not recap or recap['citation']!=f'[{sid}]':
            continue
        annual,total=recap['annual'],recap['total']
        if not all(amount in raw for amount in (annual,total)):
            continue
        prior=section.split(recap[0],1)[0].rstrip().split('\n\n')
        if len(prior)<2 or prior[-1]!=recap['citation']:
            continue
        original=prior[-2]
        if (f'累计投入募集资金总额为{total}万元' in original
                and recap['year']+'年度' in original and f'投入募集资金总额为{annual}万元' in original):
            section=section.replace('\n\n'+recap[0],'',1)
            archive.append(recap[0])
    return section,archive


def replayed_temporary_fund_lines(section, archived, sources, target, indexed_ids):
    """Prove a merged disclosure from the delivered old lines and original table."""
    corrections=[s for s in archived if s.startswith(_FUND_DATE_CORRECTION)]
    details=[s for s in archived if s.startswith(_FUND_DATE_MERGE)]
    if len(corrections)!=1 or len(details)!=1 or section.count(_FUND_COMPLIANCE_HEADING)!=1:
        return {}
    old_first=corrections[0].removeprefix(_FUND_DATE_CORRECTION)
    old_detail=details[0].removeprefix(_FUND_DATE_MERGE)
    if any('\n' in text for text in (old_first,old_detail)):
        return {}
    candidate='\n'.join((old_first,_FUND_COMPLIANCE_HEADING,old_detail))
    replayed, proof=align_temporary_fund_dates(candidate,sources,target,indexed_ids)
    if proof!=details+corrections:
        return {}
    first,_,detail=replayed.splitlines()
    earlier,_,compliance=section.partition(_FUND_COMPLIANCE_HEADING)
    if earlier.splitlines().count(first)!=1 or compliance.splitlines().count(detail)!=1:
        return {}
    return {old_detail:detail}


_SHORT_FUND_USE_QUOTE = re.compile(
    rf'据原文披露：「报告期内子公司使用(?P<amount>{NUMBER})(?P<unit>{UNIT})闲置募集资金暂时补流，'
    r'未进行现金管理。各项目按计划推进，无变更或超募使用情况。」'
)
_SHORT_FUND_COMPLIANCE_QUOTE = re.compile(
    r'据原文披露：「(?P<year>20\d{2})年无募集资金置换或变更用途情形，使用及披露符合监管要求。」'
)
_ACTUAL_FUND_USE = re.compile(
    rf'董事会于(?P<approved>20\d{{2}}-\d{{2}}-\d{{2}})审议通过临时补流，子公司于20\d{{2}}-\d{{2}}-\d{{2}}实际使用'
    rf'(?P<amount>{NUMBER})(?P<unit>{UNIT})，于(?P<end>20\d{{2}}-\d{{2}}-\d{{2}})全额归还'
    r'至募集资金专项账户(?:（专项报告 PDF 第 \d+ 页）\[(?P<sid>E-[0-9A-F]{12})\])'
)


def verified_fund_disclosure_quote(section,old,target,sources,indexed_ids,cutoff=''):
    """Reconcile a secondary paraphrase against a visible, narrower filing-backed disclosure."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    use=_SHORT_FUND_USE_QUOTE.fullmatch(old)
    compliance=_SHORT_FUND_COMPLIANCE_QUOTE.fullmatch(old)
    if not use and not compliance:
        return False
    if use:
        actual=_ACTUAL_FUND_USE.search(section)
        if not actual or money(use['amount'],use['unit'])!=money(actual['amount'],actual['unit']):
            return False
        try:
            approved=date.fromisoformat(actual['approved'])
            end=date.fromisoformat(actual['end'])
        except ValueError:
            return False
        year=str(approved.year)
        claim=(f'子公司于{approved.year}年{approved.month}月{approved.day}日使用'
               f'{actual["amount"]}{actual["unit"]}闲置募集资金暂时补流，同年{end.month}月{end.day}日归还')
        corrected,archive=align_temporary_fund_dates(claim,sources,target,{actual['sid']} & indexed_ids)
        if not archive or corrected.partition('（专项报告')[0] not in actual[0]:
            return False
        required=('未实际实施','不存在用超募资金永久补充流动资金或归还银行贷款',
                  '不存在超募资金用于在建项目及新项目')
        shown=required+('全部结项',)
        if not any(phrase in section for phrase in ('募投项目未发生变更', '不存在变更募投项目的情形',
                                                      '募集资金用途及实施地点未变更')):
            return False
    else:
        year=compliance['year']
        required=('不存在募集资金置换预先投入募投项目的自筹资金','未发现募集资金使用违反相关法律法规')
        shown=('不存在募集资金置换预先投入自筹资金','未变更募集资金用途','保荐机构对当年的存放与使用情况无异议')
    projected_check = re.search(
        r'保荐机构对当年募集资金存放与使用无异议，专项报告转述其截至年末未发现用途或实施地点变更的结论'
        r'（PDF 第 (?P<page>\d+) 页）。\[(?P<sid>E-[0-9A-F]{12})\]', section) if compliance else None
    if not all(phrase in section for phrase in shown) and not (projected_check and shown[0] in section):
        return False
    heading=re.escape(match_compact(target))+rf'(?:关于)?{year}年?(?:年度)募集资金存放与实际使用情况(?:的)?专项报告'
    change='不存在变更募集资金用途、改变实施地点'
    for sid,pages in _exchange_pages(sources,cutoff):
        cover=match_compact(pages[1])
        if sid not in indexed_ids or not re.search(heading,cover):
            continue
        text=match_compact('\n'.join(pages.values()))
        if change not in text or not all(phrase in text for phrase in required):
            continue
        if projected_check:
            check_page = match_compact(pages.get(int(projected_check['page']), ''))
            if (sid != projected_check['sid'] or change not in check_page
                    or f'{year}年度募集资金存放与使用情况无异议' not in check_page
                    or required[1] not in check_page):
                continue
        if not use or re.search(r'(?:所有|全部)募集资金投资项目已结项',text):
            return True
    return False


_AUDIT_TRANSACTION_CLAIM=re.compile(r'对(?P<year>20\d{2})年度财务报表出具标准无保留意见审计报告，'
                                    r'确认主营业务收入具备真实交易背景')
_AUDIT_NARRATIVE_OPINION=re.compile(r'(?P<year>20\d{2})年度财务报表出具了?标准无保留意见(?:的)?审计报告')
_AUDIT_NARRATIVE_OVERREACH=(
    '结合前述营业收入扣除专项说明，现有证据支持公司主营业务收入具备真实交易背景且经独立第三方验证，'
    '未发现指向虚构业务的负面证据或重大疑点。')
_FUND_AND_INCOME_OVERREACH=(
    ('这一披露排除了通过违规挪用超募资金虚构项目投资或掩盖资金真实流向的可能性，从资金合规使用的侧面支持了业务活动的真实性。',
     '上述披露说明报告期列示的超募资金用途。具体项目支出及资金去向仍需用原始付款凭证核对。'),
    ('，排除了通过低毛利大宗贸易虚增营收的可能性。',
     '。上述披露限定了报告期的收入分类。客户、合同、验收及回款仍须按交易核对。'),
    ('，这种毛利变动趋势反映了实际交付过程中的成本压力，而非虚构收入的典型特征。', '。'),
    ('，高度分散的结构降低了资金闭环造假风险。', '。集中度反映交易分布，具体交易及资金流向还需结合合同、验收和回款记录核对。'),
    ('募集资金利息收入再投入所致，表明资金流向清晰。','募集资金利息收入再投入所致。'),
)

_JUDICIAL_BUSINESS_INFERENCE='，佐证了其外部交易关系的真实存在。'
_DISCLOSURE_BUSINESS_INFERENCE='，反映了基于实际外汇风险管理的金融衍生工具使用，进一步印证了业务活动的真实性。'
_AFFILIATE_SETTLEMENT_INFERENCE='此类描述表明公司与关联方之间存在基于业务实质的常规资金结算往来，而非单纯的非经营性资金占用。'
_NO_SPECIAL_REVIEW='本次提供的已核证据片段未包含直接证明其合规性或违规性的专项审计意见或详细台账'


def transaction_evidence_overreach(section):
    return any(
        any(phrase in line for phrase in (
            _JUDICIAL_BUSINESS_INFERENCE, _DISCLOSURE_BUSINESS_INFERENCE, _AFFILIATE_SETTLEMENT_INFERENCE))
        for line in section.splitlines() if not line.lstrip().startswith(('据原文披露','>','|','```')))


_OVERSEAS_BUSINESS_OVERVIEW=re.compile(
    r'(?m)^《(?P<prospectus>20\d{2}年度第[^》\n]+科技创新债券募集说明书)》披露，公司持有两家境外一级子公司'
    r'(?P<first>[A-Z][A-Z .(),]+?)和(?P<second>[A-Z][A-Z .(),]+?)，截至(?P<year>20\d{2})年末'
    r'均有明确的资产、负债及营业收入数据，显示具备实际运营实体特征。'
    r'同时，公司披露了美元远期合同套期保值业务。\[(?P<eid>E-[0-9A-F]{12})\]'
    r'逐笔支出、衍生品交割和资金用途仍需原始凭证核对。$')
_PROSPECTUS_DECIMAL=r'-?\d[\d,]*\.\d{2}'


def project_overseas_business_assets(section,target,sources,as_of='',*,indexed_ids=None):
    """Report each named entity's unaudited figures and bind the hedge to its own table."""
    from .company_growth_review import _issuer_prospectus_pages
    from .company_text import match_compact

    claim=_OVERSEAS_BUSINESS_OVERVIEW.search(section)
    if not claim:
        return section
    year=claim['year']
    names=[re.sub(r'\bPRIV\s+ATE\b','PRIVATE',claim[key]) for key in ('first','second')]
    matches=set()
    for sid,pages in _issuer_prospectus_pages(sources,target,as_of,indexed_ids):
        if sid!=claim['eid'] or match_compact(claim['prospectus']) not in pages[1]:
            continue
        for n,page in pages.items():
            if f'截至{year}年末，发行人纳入合并范围一级子公司中有2家境外公司' not in page:
                continue
            header=re.escape(match_compact(target+claim['prospectus']))+str(n+1)
            rows=page+re.sub('^'+header,'',pages.get(n+1,''),count=1)
            if not re.search(rf'截至{year}年末发行人持有的衍生产品情况单位：万元[^。]{{1,130}}'
                             r'美元远期合同套期保值外汇远期',page):
                continue
            hedge=re.search(rf'美元远期合同套期保值外汇远期({_PROSPECTUS_DECIMAL})({_PROSPECTUS_DECIMAL})十一、',page)
            values=[]
            for sequence,name in enumerate(names,1):
                key=re.escape(match_compact(name))
                profile=re.search(
                    rf'{sequence}、{key}：成立于[^。]{{1,250}}。截至{year}年末，该公司未经审计的总资产'
                    rf'({_PROSPECTUS_DECIMAL})万元，总负债({_PROSPECTUS_DECIMAL})万元，[^；]{{1,70}}；'
                    rf'实现营业收入({_PROSPECTUS_DECIMAL})万元，净利润({_PROSPECTUS_DECIMAL})万元',rows)
                ownership=re.search(rf'{key}[^。]{{1,95}}?(\d{{1,3}}\.\d{{2}})%\s*-通过设立或投资等方式取得',page)
                if profile and ownership:
                    values.append((ownership[1],*profile.groups()))
            if hedge and len(values)==2:
                matches.add((sid,n,tuple(values),hedge.groups()))
    if len(matches)!=1:
        return section
    sid,n,values,hedge=matches.pop()
    body=(
        f'募集说明书列示截至{year}年末纳入合并范围的两家境外一级子公司，'
        f'下表财务数据未经审计，单位为人民币万元。'
        f'首家子公司的主要数据见募集说明书 PDF 第 {n} 页。[{sid}]'
        f'第二家子公司的主要数据见募集说明书 PDF 第 {n+1} 页。[{sid}]\n\n'
        '| 境外子公司 | 直接持股 | 年末总资产 | 年末总负债 | 年度营业收入 | 年度净利润 |\n'
        '| --- | ---: | ---: | ---: | ---: | ---: |\n'
        +'\n'.join(f'| {name} | {row[0]}% | '+' | '.join(row[1:])+' |' for name,row in zip(names,values))
        +f'\n\n同期发行人列示美元远期合同用于套期保值，名义本金{hedge[0]}万元，披露盈亏{hedge[1]}万元'
        f'（募集说明书 PDF 第 {n} 页）。[{sid}]逐笔支出、衍生品交割和资金用途仍需原始凭证核对。')
    return section[:claim.start()]+body+section[claim.end():]


def align_transaction_evidence_scope(section, sources, indexed_ids):
    """Keep case records, issuer disclosures and assurance work within their own scope."""
    from .company_evidence import source_body
    from .company_governance import get
    from .company_source_review import evidence_id

    if not transaction_evidence_overreach(section):
        return section,[]
    specialist_review=bool(re.search(
        r'核对了20\d{2}年度非经营性资金占用及其他关联资金往来情况汇总表。',section))
    archive=[]
    lines=section.splitlines(keepends=True)
    for index,line in enumerate(lines):
        if line.lstrip().startswith(('据原文披露','>','|','```')):
            continue
        revised=line.replace(_JUDICIAL_BUSINESS_INFERENCE,'。')
        if _DISCLOSURE_BUSINESS_INFERENCE in revised:
            case,separator,disclosure=revised.partition('此外，《')
            end=re.search(r'\.?(\[E-[0-9A-F]{12}\])\s*$',disclosure)
            names=re.search(r'境外一级子公司(.+?)和(.+?)，截至',disclosure)
            if separator and end and names:
                expected=[re.sub(r'\s+','',value).casefold() for value in (*names.groups(),'远期合同','套期保值')]
                for source in sources:
                    sid=evidence_id(source)
                    title=str(get(source,'title') or '')
                    if sid not in indexed_ids or '科技创新债券募集说明书' not in title:
                        continue
                    raw,origin=source_body(source)
                    compact=re.sub(r'\s+','',raw).casefold()
                    if origin=='discovery_summary' or not all(value in compact for value in expected):
                        continue
                    disclosure=disclosure[:end.start()].replace(_DISCLOSURE_BUSINESS_INFERENCE,'。')
                    revised=(case.rstrip()+end[1]+'\n\n《'+disclosure+f'[{sid}]'
                             '逐笔支出、衍生品交割和资金用途仍需原始凭证核对。'+line[len(line.rstrip('\r\n')):])
                    break
        if _AFFILIATE_SETTLEMENT_INFERENCE in revised and '预计的日常关联交易' in revised:
            revised=revised.replace(
                _AFFILIATE_SETTLEMENT_INFERENCE,'预计交易及其定价原则属于该材料披露主体的口径。实际发生及结算须查合同与流水。')
            start=revised.find('然而，针对',revised.index('实际发生及结算须查合同与流水。'))
            if specialist_review and start!=-1 and _NO_SPECIAL_REVIEW in revised:
                source=re.search(r'\[E-[0-9A-F]{12}\]\s*$',revised)
                if source:
                    revised=(revised[:start]+source[0].strip()+
                             '关联资金往来的专项核对范围见本节。募集资金专户监管协议条款及其他特定大额非经营性往来的逐笔明细仍待核对。'
                             +line[len(line.rstrip('\r\n')):])
        if revised!=line:
            archive.append(line.rstrip('\r\n'))
            lines[index]=revised
    return ''.join(lines),archive


def qualify_financing_inferences(section):
    archive=[]
    lines=section.splitlines(keepends=True)
    for index,line in enumerate(lines):
        if line.lstrip().startswith(('据原文披露','>','|','```')):
            continue
        revised=re.sub(
            r'综上，现有公开披露证据显示，[^，。\n]{0,48}在客户/供应商独立性、核心项目资金流向、'
            r'实体资产建设及研发投入方面均具备明确的业务真实性支撑，未发现指向虚构业务的直接负面证据。',
            '这些公开披露可用于比较客户与供应商集中度、募投项目进度和研发投入。'
            '客户或供应商的独立性、实际履约和逐笔资金去向仍需查合同、验收记录与银行流水。',line)
        revised=re.sub(r'，为[^。；\n]{1,48}的技术迭代和业务真实性提供了底层支撑。','。',revised)
        for original,replacement in _FUND_AND_INCOME_OVERREACH:
            revised=revised.replace(original,replacement)
        if revised!=line:
            archive.append(line.rstrip('\r\n'))
            lines[index]=revised
    return ''.join(lines),archive


_CASH_RECOVERY_OVERREACH = re.compile(
    r'(经营活动(?:产生的)?现金流量?净额[^。；\n]{0,96}转正[^。；\n]{0,38})，'
    r'(?:说明|显示|表明)主业造血能力(?:已)?恢复。')


def qualify_operating_cash_flow(section):
    archive=[]
    lines=section.splitlines(keepends=True)
    for index,line in enumerate(lines):
        if line.lstrip().startswith(('据原文披露','>','|','```')):
            continue
        revised=_CASH_RECOVERY_OVERREACH.sub(
            r'\1。主业现金创造能力能否持续改善，仍需结合后续回款和经营现金流核对。',line)
        if revised!=line:
            archive.append(line.rstrip('\r\n'))
            lines[index]=revised
    return ''.join(lines),archive


_ANNUAL_CASH_PRESSURE = re.compile(
    r'(?m)^2\. \*\*经营稳定性风险点\*\*：经营活动现金流净额由上年同期的[^\n]+'
    r'经营性现金流出压力显著增大。$'
)


_BOND_MARGIN_COMPARISON = re.compile(
    rf'(?m)^\| \*\*整体财务表现\*\* \| 营业毛利率分别为({NUMBER})%、({NUMBER})%和({NUMBER})%，'
    r'呈持续下降趋势；主要系技术服务及培训业务毛利率变动影响。 \| '
    r'(20\d{2})年度、(20\d{2})年度、(20\d{2})年度（[^|\n]+） \| 人民币，万元/% \| '
    r'发行人合并报表口径（[^|\n]+） \| (?:I-[a-f0-9]{16}|\[E-[A-F0-9]{12}\]) \|$'
)


def project_bond_operating_margin(section, target, sources, cutoff='', *, indexed_ids=None):
    """Read the prospectus's dated margin columns instead of guessing their order."""
    from .company_growth_review import _issuer_prospectus_pages

    row = _BOND_MARGIN_COMPARISON.search(section)
    if not row:
        return section
    first, middle, last = row.group(4, 5, 6)
    rates = row.group(1, 2, 3)
    table_heading = f'发行人近三年营业毛利率情况表单位：%项目{last}年度{middle}年度{first}年度'
    total = '合计' + ''.join(rates[::-1])
    explanation = (f'公司营业毛利率分别为{rates[0]}%、{rates[1]}%和{rates[2]}%，营业毛利率水平较高，'
                   '但报告期内持续下降，主要系技术服务及培训业务毛利率变动影响。')
    originals = set()
    for sid, pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        for n, text in pages.items():
            _, heading, table = text.partition(table_heading)
            if heading and table.rstrip().endswith(total) and explanation in pages.get(n+1, ''):
                originals.add((sid,n))
    if len(originals) != 1:
        return section
    sid,n = originals.pop()
    revised = (
        f'| **整体财务表现** | {first}年 {rates[0]}%、{middle}年 {rates[1]}%、{last}年 {rates[2]}%。'
        f'发行人把下降主要归因于技术服务及培训业务毛利率变动（募集说明书 PDF 第 {n+1} 页）[{sid}]。 '
        f'| {first}–{last}年度 | % | 发行人营业毛利率 | 募集说明书 PDF 第 {n} 页 [{sid}] |'
    )
    return section[:row.start()] + revised + section[row.end():]


_BOND_DEDUCTED_PROFIT_GAP = (
    '| **利润及扣非调整** | **资料缺失**：本次提供的证据片段中仅披露了营业毛利润及毛利率，'
    '未披露净利润、归属于母公司股东的净利润或扣除非经常性损益后的净利润数据，无法核验利润的具体调整口径。'
    ' | N/A | N/A | N/A | evidence_gap |'
)
_BOND_DEDUCTED_PROFIT_NOTE = (
    '3. **扣非净利润未直接列示**：表格中引用的是“归属于母公司所有者的净利润”，'
    '原文片段未单独列出“扣除非经常性损益后的净利润”数值，故利润部分以归母净利润为准。'
)


def project_annual_deducted_profit(section, target, sources, cutoff='', *, indexed_ids=None, cited_in=''):
    """Add the annual report's two profit measures when a bond table omits one."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    if _BOND_DEDUCTED_PROFIT_GAP not in section and _BOND_DEDUCTED_PROFIT_NOTE not in section:
        return section
    title = re.compile(re.escape(match_compact(target)) + r'(20\d{2})年年度报告')
    net_label = '归属于上市公司股东的净利润'
    rows = set()
    for sid, pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = title.search(match_compact(pages[1]))
        if not cover:
            continue
        year = cover[1]
        for n, raw in pages.items():
            header = match_compact(raw)
            if not re.search(rf'主要会计数据单位：元币种：人民币主要会计数据{year}年{int(year)-1}年', header):
                continue
            net = re.search(net_label + rf'\s*((?:-)?{NUMBER})(?=\s|$)',raw)
            adjusted = re.search(r'归属于上市公司股东的扣除非\s*经常性损益的\s*净利润' + rf'\s*((?:-)?{NUMBER})(?=\s|$)',raw)
            if net and adjusted:
                rows.add((year,sid,n,net[1],adjusted[1]))
    if not rows:
        return section
    latest = max(row[0] for row in rows)
    matches = [row for row in rows if row[0] == latest and f'[{row[1]}]' in (cited_in or section)]
    if len(matches) != 1:
        return section
    year,sid,page,net,adjusted = matches[0]
    annual_row = (
        f'| **利润及扣非调整** | 归母净利润{net}元，扣非归母净利润{adjusted}元。'
        f' | {year}年度 | 人民币元 | 合并归母口径 | 年报 PDF 第 {page} 页 [{sid}] |'
    )
    annual_note = (
        f'3. **利润口径**。经营补充表列募集说明书的归母净利润。{year}年年报单列归母净利润{net}元和扣非归母净利润{adjusted}元'
        f'（年报 PDF 第 {page} 页）。[{sid}]'
    )
    return section.replace(_BOND_DEDUCTED_PROFIT_GAP, annual_row, 1).replace(_BOND_DEDUCTED_PROFIT_NOTE, annual_note, 1)
_ANNUAL_CASH_DETAIL = re.compile(
    rf'(?m)^\| 核验维度 \| 关键指标/事实 \| 数值/状态 \((?P<year>20\d{{2}})年度\)[^\n]+\n'
    rf'(?:\|[^\n]+\n)*?\| \*\*现金流\*\* \| 经营活动产生的现金流量净额 \| '
    rf'(?P<net>-{NUMBER}) 元 \| 上年同期: (?P<prior>-{NUMBER}) 元<br>变动比例: -?(?P<rate>{NUMBER})%')
_ANNUAL_CASH_BRIDGE = '2. **经营现金流变动**。'


def _annual_operating_cash_pressure_line(section,target,sources,cutoff,indexed_ids):
    from .company_financial_statements import annual_operating_cash_rows
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    note=_ANNUAL_CASH_PRESSURE.search(section) or re.search(r'(?m)^'+re.escape(_ANNUAL_CASH_BRIDGE),section)
    details=list(_ANNUAL_CASH_DETAIL.finditer(section,0,note.start())) if note else []
    if not details:
        return ''
    detail=details[-1]
    year=int(detail['year'])
    choices=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(f'{target}{year}年年度报告') not in match_compact(pages[1]):
            continue
        original=[{'page':n,'text':raw} for n,raw in sorted(pages.items())]
        values=annual_operating_cash_rows(original,target,year)
        if not values:
            continue
        net,inflow,outflow=values
        if net[:2]!=(money(detail['net'],'元'),money(detail['prior'],'元')):
            continue
        lost=inflow[1]-inflow[0]
        saved=outflow[1]-outflow[0]
        wider=net[1]-net[0]
        if not (net[0]<net[1]<0 and lost>saved>0 and lost-saved==wider):
            continue
        ratio=(wider/-net[1]*100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        if ratio!=Decimal(detail['rate']):
            continue
        cause='经营活动产生的现金流量净额变动原因说明：主要系销售商品提供劳务收到的现金同比下降所致。'
        causes=[n for n,raw in pages.items() if cause in match_compact(raw)]
        if len(causes)!=1:
            continue
        locator='、'.join(str(n) for n in sorted({row[2] for row in values}))
        choices.add((sid,locator,causes[0],lost,saved,wider))
    if len(choices)!=1:
        return ''
    sid,locator,cause_page,lost,saved,wider=choices.pop()
    return (f'{_ANNUAL_CASH_BRIDGE}{year}年合并经营现金流入同比减少{lost:,f}元，流出同比减少{saved:,f}元，'
            f'净流出扩大{wider:,f}元（年报 PDF 第 {locator} 页）。[{sid}]'
            f'公司将净流量变动主要归因于销售商品、提供劳务收到的现金减少（年报 PDF 第 {cause_page} 页）。[{sid}]')


def project_annual_operating_cash_pressure(section,target,sources,cutoff='',*,indexed_ids=None):
    if not _ANNUAL_CASH_PRESSURE.search(section):
        return section
    replacement=_annual_operating_cash_pressure_line(section,target,sources,cutoff,indexed_ids)
    return _ANNUAL_CASH_PRESSURE.sub(lambda _:replacement,section,count=1) if replacement else section


def annual_operating_cash_pressure_is_verified(section,target,sources,indexed_ids,cutoff=''):
    if _ANNUAL_CASH_PRESSURE.search(section):
        return False
    if _ANNUAL_CASH_BRIDGE not in section:
        return True
    expected=_annual_operating_cash_pressure_line(section,target,sources,cutoff,indexed_ids)
    return bool(expected and section.splitlines().count(expected)==1 and section.count(_ANNUAL_CASH_BRIDGE)==1)


def verified_annual_operating_comparison(section,finding,target,sources,indexed_ids,cutoff=''):
    """Reconcile a merged annual table without reusing its superseded disclosure limits."""
    from .company_growth_review import _exchange_pages
    from .company_reader_format import _OPERATING_TABLE, merge_annual_operating_comparison
    from .company_source_review import evidence_id
    from .company_text import match_compact

    old=str(finding.get('text') or '').strip()
    header=re.match(r'\| 业务/财务维度 \| 关键指标 \| 本期数值 \((20\d{2})年度\) \|',old)
    cited=set(finding.get('evidence_ids',()))
    if not header or len(cited)!=1 or not cited <= indexed_ids:
        return False
    sid=next(iter(cited))
    year=header[1]
    detail=next((table[0].strip() for table in _OPERATING_TABLE.finditer(section)
                 if table[0].startswith(f'| 核验维度 | 关键指标/事实 | 数值/状态 ({year}年度) |')),'')
    if not detail:
        return False
    citation=f'[{sid}]'
    seed='\n\n'.join((detail,citation,old,citation,detail))
    merged,archive=merge_annual_operating_comparison(seed)
    if archive!=old+'\n\n'+citation:
        return False
    originals=[source for source in sources if evidence_id(source) in indexed_ids]
    compared=project_main_business_comparatives(merged,target,originals,cutoff)
    if compared==merged:
        return False
    heading=f'**{year}年度合并经营数据补充**（本期、上年同期和同比见上表）'
    rebuilt=compared.partition(heading+'\n\n')[2].removesuffix('\n\n'+detail).strip()
    current=section.partition(heading+'\n\n')[2]
    notes,_,limits=rebuilt.partition('\n\n**资料局限说明：**\n')
    remaining=limits.removesuffix('\n\n'+citation).strip()
    lines=notes.splitlines()
    if not remaining or len(lines)!=4 or not current.startswith(lines[0]+'\n'):
        return False
    income,cloud,operating,financing=lines
    if (not financing.startswith('- **筹资活动现金流量净额**。主要系子公司上年度公开发行股票收到募集资金')
            or not operating.startswith('- **经营活动现金流量净额**。主要系销售商品提供劳务收到的现金同比下降')
            or not annual_operating_cash_pressure_is_verified(section,target,originals,indexed_ids,cutoff)):
        return False
    if not _annual_operating_cash_pressure_line(section,target,originals,cutoff,indexed_ids):
        return False
    for source,pages in _exchange_pages(originals,cutoff):
        if source!=sid or match_compact(f'{target}{year}年年度报告') not in match_compact(pages[1]):
            continue
        for number,raw in pages.items():
            body=match_compact(raw)
            if not all(phrase in body for phrase in (
                '主营业务分行业情况','营业收入变动原因说明：主要系受外部宏观环境影响',
                '部分客户需求阶段性延后','全年签约金额同比下降',
                '筹资活动产生的现金流量净额变动原因说明：主要系子公司上年度公开发行股票收到募集资金',
            )):
                continue
            cloud_values=re.search(rf'云与软件业务({NUMBER})({NUMBER})({NUMBER})(-?\d+\.\d{{2}})'
                                   rf'(-?\d+\.\d{{2}})((?:减少|增加){NUMBER}个百分点)',body)
            if not cloud_values:
                continue
            markers=(cloud_values[1],cloud_values[2]+'元','毛利率为'+cloud_values[3]+'%',
                '同比 '+cloud_values[4]+'%',cloud_values[6],
                ('同比下降' if cloud_values[5].startswith('-') else '同比增长')+cloud_values[5].lstrip('-')+'%')
            if not all(marker in cloud for marker in markers):
                continue
            published_cloud=(cloud.removesuffix('。')+f'（年报 PDF 第 {number} 页）。{citation}'
                             '该分行业表未将毛利率变动归因到竞争因素。')
            kept='\n'.join((income,published_cloud,operating,'- **筹资活动现金流量净额**。变动原因见上文“筹资活动背景”。'))
            finance='公司披露的主要原因是上年子公司公开发行股票收到募集资金（年报 PDF 第 '
            if (current.startswith(kept+'\n\n**资料局限说明：**\n'+remaining+'\n\n'+citation)
                    and re.search(re.escape(finance)+rf'\d+、{number} 页）。'+re.escape(citation),section)):
                return True
    return False


def align_operating_cash_drivers(section, chapter, sources, target, indexed_ids):
    """Explain the change using original group cash totals, without inferring collection quality."""
    from .company_diligence import exchange, issuer_heading
    from .company_evidence import document_pages
    from .company_financial_statements import annual_operating_cash_totals
    from .company_governance import get
    from .company_source_review import evidence_id

    phrases = {
        6: '主业现金创造能力能否持续改善，仍需结合后续回款和经营现金流核对。',
        10: '经营性现金流的改善反映了公司在该年度主要业务环节的资金回笼能力有所增强，但整体仍受净利润亏损影响。',
    }
    phrase = phrases.get(chapter)
    if not phrase or phrase not in section:
        return section, []
    before = next(line for line in section.splitlines() if phrase in line)
    years = re.findall(r'(20\d{2})\s*年(?:度)?[，,]?[^。\n]{0,20}经营活动产生的现金流量净额',
                       before.split(phrase,1)[0])
    if not years or before.lstrip().startswith(('据原文披露','>','|')):
        return section, []
    year = int(years[-1])
    originals = []
    for source in sources:
        eid = evidence_id(source)
        if eid not in indexed_ids or not exchange(source):
            continue
        pages = document_pages(source)
        if issuer_heading(pages,target) and (fact:=annual_operating_cash_totals(pages,target,year)):
            location = urlparse(str(get(source,'url') or ''))
            issuer_channel = location.scheme == 'https' and any(
                location.hostname == host or (location.hostname or '').endswith('.'+host)
                for host in ('cninfo.com.cn','sse.com.cn','szse.cn','hkexnews.hk'))
            originals.append((*fact,eid,issuer_channel))
    if len({item[:3] for item in originals}) != 1:
        return section, []
    net, inflow, lower_outflow, page, eid, _ = min(originals,key=lambda row:(not row[-1],row[-2]))
    if not (net > 0 and 0 <= inflow < lower_outflow and lower_outflow+inflow==net):
        return section, []
    if chapter==6:
        ratio = (lower_outflow/net*100).quantize(Decimal('.1'),rounding=ROUND_HALF_UP)
        clarification = (
            f'按同一张合并现金流量表计算，{year}年经营现金流入同比增加{inflow:,f}元，流出减少{lower_outflow:,f}元。'
            f'流出减少贡献净额改善的{ratio}%（年报 PDF 第 {page} 页）。[{eid}]'
            '持续回款表现仍需结合客户账龄和期后收款核对。'
        )
    else:
        clarification = (f'{year}年净额改善主要来自经营现金流出减少（年报 PDF 第 {page} 页）。[{eid}]'
                         '经营现金流变动分解见第6章，回款质量需另核。')
    return section.replace(before,before.replace(phrase,clarification),1),[before]


def add_current_liquidity_to_assessment(section, sources, target, indexed_ids, as_of=''):
    """Carry the same confirmed balance-sheet bridge into the final assessment."""
    from .company_risk_register import annual_liquidity_entry, interim_liquidity_entry
    from .company_source_review import evidence_id

    if '### 核心判断' not in section or '管理层的持续经营判断考虑' not in section:
        return section
    indexed = [source for source in sources if evidence_id(source) in indexed_ids]
    annual = annual_liquidity_entry(target,indexed,{})
    interim = interim_liquidity_entry(target,indexed,{},annual,as_of) if annual else None
    if not interim:
        return section
    row = interim['fact_record']
    cutoff = date.fromisoformat(row['cutoff'])
    if cutoff.isoformat() in section or f'{cutoff.year}年{cutoff.month}月末' in section:
        return section
    assets, liabilities = (row['native_rows'][label] for label in ('流动资产合计','流动负债合计'))
    gap = Decimal(liabilities['current'])-Decimal(assets['current'])
    previous = Decimal(liabilities['prior'])-Decimal(assets['prior'])
    if previous <= 0 or gap <= previous:
        return section
    def billions(amount):
        return (amount/100_000_000).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    pages = '、'.join(map(str, sorted({assets['page'],liabilities['page']})))
    wording = '，未经审计' if '未经审计' in row.get('period','') else ''
    line = (f'截至{cutoff.year}年{cutoff.month}月末，合并流动负债高于流动资产{billions(gap)}亿元，'
            f'上年末相差{billions(previous)}亿元（PDF 第 {pages} 页{wording}）。[{row["evidence_id"]}]'
            '当前可动用授信和到期债务仍需用同期资料核对。')
    found = re.search(r'(?m)^- [^\n]*管理层的持续经营判断考虑[^\n]*$',section)
    return section[:found.end()]+' '+line+section[found.end():] if found else section


def has_financial_scope_overreach(section):
    return bool(qualify_financing_inferences(section)[1] or any(
        _AUDIT_TRANSACTION_CLAIM.search(line) or _AUDIT_NARRATIVE_OVERREACH in line
        for line in section.splitlines() if not line.lstrip().startswith(('据原文披露','>','|','```'))))


def align_audit_opinion_scope(section, sources, target, indexed_ids):
    """Keep the audit opinion within the scope stated in the report."""
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id

    if not _AUDIT_TRANSACTION_CLAIM.search(section) and _AUDIT_NARRATIVE_OVERREACH not in section:
        return section,[]
    hosts=_issuer_hosts(sources,target)
    certified={}
    for source in sources:
        sid=evidence_id(source)
        title=re.sub(r'\s+','',str(get(source,'title') or ''))
        annual=re.fullmatch(re.escape(target)+r'(20\d{2})年年度报告',title)
        if sid not in indexed_ids or not annual or not issuer(source,target,hosts):
            continue
        raw,origin=source_body(source)
        if origin=='discovery_summary':
            continue
        for page in document_pages(source) or [{'page':None,'text':raw}]:
            body=re.sub(r'\s+','',page['text'])
            opinion=re.search(r'一、审计意见(.{0,1100}?)二、形成审计意见',body)
            if (opinion and target in opinion[1] and not re.search(r'除.{0,120}外|保留意见|否定意见|无法表示意见',opinion[1])
                    and '财务报表在所有重大方面按照企业会计准则的规定编制，公允反映' in opinion[1]):
                certified.setdefault(annual[1],(sid,page['page']))
                break
    archive=[]
    lines=section.splitlines(keepends=True)
    for index,line in enumerate(lines):
        short=_AUDIT_TRANSACTION_CLAIM.search(line)
        narrative=_AUDIT_NARRATIVE_OPINION.search(line) if _AUDIT_NARRATIVE_OVERREACH in line else None
        found=short or narrative
        if not found or line.lstrip().startswith(('据原文披露','>','|','```')) or found['year'] not in certified:
            continue
        sid,page=certified[found['year']]
        archive.append(line.rstrip('\r\n'))
        if short:
            revised=(f'对{found["year"]}年度财务报表出具标准无保留意见[{sid}]。'
                     '具体交易仍需对应合同、交付验收、发票及回款资料核验')
            lines[index]=line[:found.start()]+revised+line[found.end():]
        else:
            locator=f'（年报 PDF 第 {page} 页）' if page is not None else ''
            lines[index]=line.replace(_AUDIT_NARRATIVE_OVERREACH,
                f'审计意见适用于财务报表整体{locator}。[{sid}]逐笔交易仍需结合合同、交付验收、发票及回款资料核验。',1)
    return ''.join(lines),archive



_AUDIT_MATTERS = ('商誉减值测试', '非上市股权公允价值计量', '一段时间内确认收入的实施和开发业务')
_AUDIT_CITATIONS = r'(?:[ \t]*\[E-[0-9A-F]{12}\])*'
_AUDIT_MATTER_NARRATIVE = re.compile(
    r'(?m)^(?P<firm>[\u4e00-\u9fff]{2,25})会计师事务所对(?P<issuer>[\u4e00-\u9fff]{2,45})(?P<year>20\d{2})年度'
    r'财务报表出具了标准无保留意见的审计报告，确认财务报表在所有重大方面公允反映了公司的财务状况、经营成果和现金流量。'
    r'关键审计事项涵盖' + '、'.join(_AUDIT_MATTERS[:2]) + '以及' + _AUDIT_MATTERS[2]
    + r'，显示审计机构对核心业务环节进行了重点核查。' + re.escape(_AUDIT_NARRATIVE_OVERREACH)
)
_AUDIT_MATTER_DRAFT = re.compile(
    r'(?m)^(?P<firm>[\u4e00-\u9fff]{2,25})对(?P<issuer>[\u4e00-\u9fff]{2,45})(?P<year>20\d{2})年度财务报表'
    r'出具标准无保留意见。关键审计事项包括商誉减值测试、非上市股权公允价值计量和按履约进度确认的实施开发收入。'
    r'审计意见适用于财务报表整体（年报 PDF 第 \d+ 页）。\[E-[0-9A-F]{12}\]'
    r'逐笔交易仍需对照合同、交付验收、发票及回款资料。'
)


def _audited_key_matter_pages(source, target, year, firm):
    from .company_diligence import exchange
    from .company_evidence import document_pages, get, source_body

    title = re.sub(r'\s+', '', str(get(source, 'title') or ''))
    metadata = get(source, 'source_metadata', {}) or {}
    if (title != f'{target}{year}年年度报告' or not exchange(source)
            or source_body(source)[1] == 'discovery_summary'
            or metadata.get('entity_validation') in {'rejected', 'ambiguous', 'related_entity_context'}):
        return None
    pages = {p['page']:p['text'] for p in document_pages(source) if not p.get('native_text_issue')}
    if f'{target}{year}年年度报告' not in re.sub(r'\s+', '', pages.get(1, '')):
        return None
    candidates = []
    for number, page in pages.items():
        body = re.sub(r'\s+', '', page)
        opinion = re.search(r'一、审计意见(.{1,1000}?)二、形成审计意见', body)
        if not opinion or target not in opinion[1] or '公允反映' not in opinion[1]:
            continue
        if (re.search(r'除.{0,120}外|保留意见|否定意见|无法表示意见',opinion[1])
                or '经营成果和现金流量' not in opinion[1] or year+'年度' not in opinion[1]
                or '我们不对这些事项单独发表意见' not in body
                or _AUDIT_MATTERS[0] not in page.splitlines()):
            continue
        details = pages.get(number + 1, '')
        signed = re.sub(r'\s+', '', pages.get(number + 3, ''))
        sampled = re.sub(r'\s+', '', details).partition(_AUDIT_MATTERS[2])[2]
        if (all(label in {line.strip() for line in details.splitlines()} for label in _AUDIT_MATTERS[1:])
                and all(anchor in sampled for anchor in ('抽取样本对履约进度进行复核','检查重大实施和开发合同的条款','重新测算收入'))
                and firm+'会计师事务所' in signed and '中国注册会计师' in signed):
            candidates.append((number,number+1))
    return candidates[0] if len(candidates) == 1 else None


def align_audited_key_matters(section, sources, target, indexed_ids):
    """Attribute review of sampled contracts separately from the financial statement opinion."""
    from urllib.parse import urlsplit

    from .company_evidence import get
    from .company_source_review import evidence_id

    for pattern in (_AUDIT_MATTER_NARRATIVE, _AUDIT_MATTER_DRAFT):
        match = re.search(pattern.pattern + _AUDIT_CITATIONS + '$', section, pattern.flags)
        if not match or not target.startswith(match['issuer']):
            continue
        confirmed = set()
        secure = set()
        for source in sources:
            sid = evidence_id(source)
            if sid not in indexed_ids:
                continue
            pages = _audited_key_matter_pages(source, target, match['year'], match['firm'])
            if pages:
                proof = (sid,*pages)
                confirmed.add(proof)
                if urlsplit(str(get(source,'url') or '')).scheme == 'https':
                    secure.add(proof)
        # A secondary mirror can carry the same issuer pages. Prefer a bound
        # link already present in the paragraph, then an HTTPS original.
        cited = {proof for proof in confirmed if f'[{proof[0]}]' in match[0]}
        confirmed = cited or secure or confirmed
        if len(confirmed) != 1:
            continue
        sid, opinion, details = confirmed.pop()
        body = (
            f"{match['firm']}对公司{match['year']}年度财务报表出具标准无保留意见。"
            f"审计意见覆盖财务报表整体，包括财务状况、经营成果和现金流量。"
            f"报告将商誉减值测试列为关键审计事项（年报 PDF 第 {opinion} 页）。[{sid}]"
            f"另列非上市股权公允价值计量及按履约进度确认的实施开发收入。"
            f"收入方面的程序包括检查重大合同条款、抽样复核履约进度和重新测算收入（年报 PDF 第 {details} 页）。[{sid}]"
            "具体交易仍需结合合同、交付验收、发票和回款核验。"
        )
        return section[:match.start()] + body + section[match.end():],[match[0]]
    return section,[]


def replayed_audited_key_matters(section, archived, sources, target, indexed_ids):
    """Close archived claims only when the same page-bound rewrite appears in the final prose."""
    lines = set(section.splitlines())
    result = {}
    for block in archived:
        claim = _AUDIT_MATTER_NARRATIVE.match(block)
        if not claim or not re.fullmatch(_AUDIT_CITATIONS,block[claim.end():]):
            continue
        revised, previous = align_audited_key_matters(block, sources, target, indexed_ids)
        if previous != [block] or revised not in lines:
            continue
        result[claim[0]] = revised
        quote = (
            f"据原文披露：「公司发布{claim['year']}年度已审财务报表，审计意见为标准无保留意见。"
            "财务报表在所有重大方面公允反映了公司财务状况、经营成果和现金流量。"
            f"关键审计事项包括{'、'.join(_AUDIT_MATTERS)}。」"
        )
        if any(original.startswith(quote) and re.fullmatch(_AUDIT_CITATIONS,original[len(quote):]) for original in archived):
            result[quote] = revised
    return result


def interim_group_cash_flows(pages, year):
    """Yield the three cash-flow totals in their published column order."""
    statement = re.compile(r'(?m)^[ \t]*合并现金流量表[ \t]*$')
    end = re.compile(r'(?m)^[ \t]*母公司现金流量表[ \t]*$')
    header = re.compile(
        rf'{year}\s*年\s*1\s*[-—–至]\s*6\s*月\s+'
        rf'单位\s*:\s*元\s+币种\s*:\s*人民币\s+'
        rf'项目\s+(?:附注\s+)?{year}\s*年半年度\s+{year-1}\s*年半年度')
    totals = re.compile(
        rf'(?m)^[ \t]*(经营|投资|筹资)活动产生的现金流量净额'
        rf'[ \t]+([-+]?{NUMBER})[ \t]+([-+]?{NUMBER})[ \t]*$')
    by_page = {page['page']: unicodedata.normalize('NFKC', page['text']) for page in pages}
    for page, text in by_page.items():
        start = statement.search(text)
        if not start:
            continue
        current = text[start.end():]
        if not header.match(current.lstrip()):
            continue
        following = by_page.get(page + 1, '')
        combined = end.split(current + '\n' + following, maxsplit=1)[0]
        matches = totals.findall(combined)
        if len(matches) == 3 and {row[0] for row in matches} == {'经营', '投资', '筹资'}:
            last_page = page if len(totals.findall(end.split(current, maxsplit=1)[0])) == 3 else page + 1
            yield page, last_page, tuple(matches)


def verify_interim_cash_flow_tables(section, sources, target):
    """Compare the actual reader tables and source locators to physical PDF pages."""
    from .company_evidence import document_pages, source_body
    from .company_governance import compact, get
    from .company_source_review import evidence_id

    heading=re.compile(r'(?m)^#### (20\d{2})年上半年合并现金流[^\n]*$')
    table=re.compile(
        rf'\n\s*\| 项目 \| (?P<current>20\d{{2}})年上半年 \| (?P<prior>20\d{{2}})年上半年 \|'
        rf'\n\| --- \| --- \| --- \|\n(?P<rows>(?:\| [^\n]+ \|\n)+)'
        r'\n来源：合并现金流量表（PDF 第 (?P<first>\d+)(?:[–-](?P<last>\d+))? 页）'
        r'\[(?P<source>E-[0-9A-F]{12})\](?=\n|$)')
    row_pattern=re.compile(
        rf'(?m)^\| (经营|投资|筹资)活动净额 \| ([-+]?{NUMBER}) \| ([-+]?{NUMBER}) \|$')
    checks=[]
    for match in heading.finditer(section):
        year=int(match[1])
        rendered=table.match(section,match.end())
        if not rendered or match[0]!=f'#### {year}年上半年合并现金流（人民币元）':
            checks.append({'year':year,'status':'layout_mismatch'})
            continue
        sid=rendered['source']
        first=int(rendered['first'])
        last=int(rendered['last'] or rendered['first'])
        rows=row_pattern.findall(rendered['rows'])
        names=('经营','投资','筹资')
        if (int(rendered['current'])!=year or int(rendered['prior'])!=year-1
                or tuple(row[0] for row in rows)!=names or len(rendered['rows'].splitlines())!=3):
            checks.append({'year':year,'source':sid,'status':'columns_or_rows_mismatch'})
            continue
        actual={name:(money(current,'元'),money(prior,'元')) for name,current,prior in rows}
        expected=set()
        for source in sources:
            if evidence_id(source)!=sid or compact(get(source,'title'))!=compact(target)+f'{year}年半年度报告':
                continue
            _,origin=source_body(source)
            pages=document_pages(source) if origin!='discovery_summary' else []
            cover=compact(pages[0]['text']) if pages and pages[0]['page']==1 else ''
            if not cover or compact(target)+f'{year}年半年度报告' not in cover:
                continue
            for start,end,values in interim_group_cash_flows(pages,year):
                if (start,end)==(first,last):
                    expected.add(tuple(sorted((n,money(a,'元'),money(b,'元')) for n,a,b in values)))
        verified=expected=={tuple(sorted((n,*amounts) for n,amounts in actual.items()))}
        checks.append({'year':year,'source':sid,'page_span':[first,last],
                       'status':'passed' if verified else 'source_values_unverified'})
    return checks


def _commitment_period_corrections(rows,findings):
    """Recover column alignment only when the heading and both totals agree."""
    candidates=[(f,tuple(_COMMITMENT_CLAIM.finditer(f['text']))) for f in findings
                if f.get('content_role','body')=='body' and '投资承诺' in f['text']]
    if not any(claims for _,claims in candidates):return

    def period(value):
        y,m,d=(int(item) for item in re.findall(r'\d+',value))
        return date(y,m,d)

    def matches(exact,claim,field):
        reported=money(claim[field],'元')
        unit=claim[field+'_unit']
        given=exact/money('1',unit)
        return given==reported if unit=='元' else given.quantize(reported,rounding=ROUND_HALF_UP)==reported

    observations={}
    for row in rows:
        context=row.get('context',{})
        subject=context.get('subject_binding',{})
        original=row['text']
        if context.get('scope') not in {'target','group'} or not any(
                type(p.get('original_offset')) is int and p['original_offset']>=0 and p.get('native_quote')==original
                for p in row.get('provenance',[])):
            continue
        for table in _COMMITMENT_TABLE.finditer(unicodedata.normalize('NFKC',original)):
            current_capital,previous_capital,investment,current_total,previous_total=(money(table[key],'元') for key in
                ('capital','prior_capital','investment','total','prior_total'))
            # The current total ties to the capital row. All of the only
            # disclosed investment value is accounted for by the prior total.
            if investment<=0 or current_total!=current_capital or previous_total!=previous_capital+investment:
                continue
            if not re.search(rf'资本\s*承诺共计\s*{re.escape(table["capital"])}\s*元',
                             unicodedata.normalize('NFKC',original)[table.end():table.end()+500]):
                continue
            try:
                current,prior=period(table['current']),period(table['prior'])
            except ValueError:
                continue
            if current<=prior:continue
            item=(current,current_capital,investment,prior,previous_total)
            found=observations.setdefault(item,{'originals':set(),'verified_originals':[]})
            found['originals'].add(row['information_id'])
            if subject.get('issuer_document') and subject.get('matched') and subject.get('issuer_name'):
                found['verified_originals'].append(row['information_id'])

    for finding,claims in candidates:
        cited=set(finding['information_ids'])
        for claim in claims:
            try:
                current=period(claim['date'])
            except ValueError:
                continue
            plausible=[(item,v) for item,v in observations.items() if item[0]==current and cited & v['originals']
                       and matches(item[1],claim,'capital') and matches(item[2],claim,'investment')]
            if len(plausible)!=1:continue
            (_,capital,investment,prior,prior_total),evidence=plausible[0]
            if not evidence['verified_originals']:continue
            if claim['total'] and not any(matches(amount,claim,'total') for amount in
                                          (prior_total,capital+investment,capital)):continue
            source=next((i for i in evidence['verified_originals'] if i in cited),evidence['verified_originals'][0])
            previous=f'{prior.year}年{prior.month}月{prior.day}日'
            correction=(f'截至{claim["date"]}，{claim["subject"] or ""}资本承诺为{capital:,f}元，投资承诺栏未列示金额，'
                        f'承诺合计{capital:,f}元；{previous}投资承诺为{investment:,f}元，承诺合计{prior_total:,f}元')
            yield finding['finding_id'],claim,source,correction


def correct_commitment_periods(rows,findings):
    edits={}
    for fid,match,source,text in _commitment_period_corrections(rows,findings):
        edits.setdefault(fid,[]).append((match,source,text))
    updated=[]
    for finding in findings:
        corrections=edits.get(finding['finding_id'])
        if not corrections:
            updated.append(finding)
            continue
        text=finding['text']
        for match,_,replacement in reversed(corrections):
            text=text[:match.start()]+replacement+text[match.end():]
        ids=list(dict.fromkeys(finding['information_ids']+[source for _,source,_ in corrections]))
        updated.append({**finding,'text':text,'information_ids':ids})
    return updated


def loan(match):
    return (RELATION_PREFIX.sub('', match['borrower']), RELATION_PREFIX.sub('', match['lender']),
            money(match['amount'], match['unit']))


def annual_profit_comparatives(rows):
    """Index exact native retained-earnings rows with a verified comparative header."""
    observations={}
    for row in rows:
        context=row.get('context',{})
        if context.get('scope')!='group':continue
        original=row['text']; containing=context.get('context_quote') or ''
        position=containing.find(original)
        if position<0 or containing.find(original,position+1)>=0:continue
        before=unicodedata.normalize('NFKC',containing[max(0,position-250):position])
        if not re.search(r'未分配利润\s*√适用\s*□不适用\s*单位\s*:\s*元\s*币种\s*:\s*人民币\s*项目\s*本期\s*上期',before):continue
        match=PROFIT_LINE.fullmatch(unicodedata.normalize('NFKC',original).strip())
        if not match:continue
        for p in row.get('provenance',[]):
            if type(p.get('original_offset')) is not int or p['original_offset']<0 or p.get('native_quote')!=original:
                continue
            year=re.search(r'(20\d{2})\s*年\s*年度报告',p.get('source_title') or '')
            if year:
                key=(year[1],money(match[1],'元'))
                observations.setdefault(key,{})[money(match[2],'元')]=(row['information_id'],original)
    return observations


def fill_annual_profit_comparatives(rows, findings):
    """Supply a missing annual comparative from the verified group table only."""
    result=[];comparatives=None
    for finding in findings:
        if finding.get('content_role','body')!='body':
            result.append(finding)
            continue
        lines=finding['text'].split('\n'); source_ids=list(finding['information_ids']); changed=False
        for index,line in enumerate(lines):
            claim=COMPARATIVE_GAP.match(unicodedata.normalize('NFKC',line))
            if not claim:continue
            if comparatives is None:comparatives=annual_profit_comparatives(rows)
            matches=comparatives.get((claim[2],money(claim[1],'元')), {})
            if len(matches)!=1:continue
            (prior,(source,_)),=matches.items()
            cells=line.split('|')
            if not re.fullmatch(r'\s*I-[a-fA-F0-9]{16}\s*',cells[-2]):continue
            cells[4]=f' {prior:,f} 元 '
            if cells[-2].strip()!=source:cells[-2]=cells[-2].rstrip()+'，'+source+' '
            lines[index]='|'.join(cells)
            if source not in source_ids:source_ids.append(source)
            changed=True
        result.append({**finding,'text':'\n'.join(lines),'information_ids':source_ids} if changed else finding)
    return result


def confirmed_financial_issues(rows, findings):
    """Flag only an explicit contradiction bound to this paragraph's sources."""
    for fid,claim,source,correction in _commitment_period_corrections(rows,findings):
        yield {'issue_id':'FIN-'+digest([fid,'commitment_period',claim[0]])[:16],
            'kind':'wrong_time','paragraph_ids':[fid],'source_ids':[source],
            'source_meaning':correction,'output_meaning':claim[0],
            'reason':'该段把上期投资承诺金额归入了本期。','origin':'source_bound_financial_check'}
    lookup = {r['information_id']: r for r in rows}
    comparatives=None
    for finding in findings:
        if finding.get('content_role', 'body') != 'body':
            continue
        text = unicodedata.normalize('NFKC', finding['text'])
        sources = [lookup[i] for i in finding['information_ids'] if i in lookup]
        fid = finding['finding_id']

        def issue(kind, claim, refs, evidence):
            return {'issue_id': 'FIN-'+digest([fid,kind,claim])[:16], 'kind': kind,
                    'paragraph_ids': [fid], 'source_ids': list(dict.fromkeys(refs)),
                    'source_meaning': evidence, 'output_meaning': claim,
                    'reason': ('同一年度、同一合并口径的已核原文已经列示上年金额。' if kind=='false_gap'
                               else '现有引用的原文直接支持不同的金额口径或交易方向。'),
                    'origin': 'source_bound_financial_check'}

        for line in text.splitlines():
            claim=COMPARATIVE_GAP.match(line)
            if not claim:continue
            if comparatives is None:comparatives=annual_profit_comparatives(rows)
            matched=comparatives.get((claim[2],money(claim[1],'元')),{})
            if len(matched)==1:
                source,original=next(iter(matched.values()))
                yield issue('false_gap',line,[source],'同一年度报告未分配利润表的本期／上期原行：'+original)

        for claim in IPO_CLAIM.finditer(text):
            amount,unit = claim.groups()[:2] if claim[1] else claim.groups()[2:]
            claimed = money(amount,unit)
            plans = {}; totals = {}
            for row in sources:
                ctx = row.get('context', {})
                if ctx.get('scope') != 'target':
                    continue
                original = unicodedata.normalize('NFKC', row['text'])
                context = unicodedata.normalize('NFKC', ctx.get('context_quote') or original)
                iid = row['information_id']
                for plan in PLAN_TABLE.finditer(context):
                    if money(plan[2].split()[-1], plan[1]) == claimed and plan[2] in original:
                        plans[iid] = plan[2].split()[-1] + plan[1]
                for total in IPO_TOTAL.finditer(original):
                    if re.search(IPO, original[max(0,total.start()-240):total.start()]):
                        totals[money(*total.groups())] = (iid,total[0])
            if plans and len(totals) == 1 and claimed not in totals:
                plan_id, plan_text = next(iter(plans.items()))
                total_id, total_text = next(iter(totals.values()))
                yield issue('wrong_amount',claim[0],[plan_id,total_id],
                            '拟用募集资金投入金额合计'+plan_text+'。实际发行原文为“'+total_text+'”。')

        for claim in LOAN.finditer(text):
            year = claim['year']
            borrower,lender,amount = loan(claim)
            if not year or borrower == lender:
                continue
            directions = {}
            for row in sources:
                if row.get('context', {}).get('scope') != 'target':
                    continue
                original = unicodedata.normalize('NFKC', row['text'])
                for source in LOAN.finditer(original):
                    a,b,source_amount = loan(source)
                    if {a,b} != {borrower,lender} or source_amount != amount:
                        continue
                    table_rows = re.findall(
                        rf'^\s*((?:19|20)\d{{2}})年度?\s+{re.escape(a)}[ \t]+([\d., \t-]{{1,80}})$',
                        original,re.M)
                    table_years = {date for date, values in table_rows
                                   if any(money(n,source['unit'])==amount for n in re.findall(NUMBER,values))}
                    if source['year'] == year or not source['year'] and table_years == {year}:
                        directions[a,b] = (row['information_id'],source[0].strip(',，。；;\n '))
            if (lender,borrower) in directions and (borrower,lender) not in directions:
                source_id, original = directions[lender,borrower]
                yield issue('wrong_subject',claim[0].strip(',，。；;\n '),[source_id],original)


def apply_confirmed_financial_issues(review, rows, findings):
    known = {issue['issue_id'] for issue in review['issues']}
    for issue in confirmed_financial_issues(rows, findings):
        if issue['issue_id'] in known:
            continue
        review['issues'].append(issue)
        pid = issue['paragraph_ids'][0]
        verdict = next(v for v in review['paragraphs'] if v['paragraph_id'] == pid)
        verdict.update(status='block', reason=issue['reason'],
                       source_ids=list(dict.fromkeys(verdict['source_ids']+issue['source_ids'])))
    return review


_SEGMENT_DISCLOSURE_LINE = re.compile(
    r'(?m)^(?P<lead>[-*]\s+\*\*合并范围与分部\*\*[：:])(?P<year>20\d{2})年半年报明确指出'
    r'“不存在经营分部”，未按业务板块独立披露财务信息，增加了核验各业务线盈利差异的难度。'
    r'地域上，\d+(?:\.\d+)?%以上收入来自[^，\n]+，抗风险能力单一。'
)
_SEGMENT_OPENING_LIMIT = (
    '本次核验依据的公开定期报告中，{year}年半年度报告指出“不存在经营分部”，未按业务板块独立披露'
    '详细的收入、利润及现金流数据。因此，无法直接量化验证各细分业务板块（如大型企业、中型企业、云服务、'
    '软件许可等）的具体运营稳定性及新品上市后的实际销售转化率。'
)
_SEGMENT_CURRENCY_SCOPE = (
    '现有证据主要涉及人民币（元/万元）计量的财务数据，未明确提及外币折算的具体调整口径，'
    '但默认以人民币为记账本位币。'
)


def _reported_segment_geography(pages, year, period):
    prior = year - 1
    period_label = f'{year}年度' if period == '年度' else f'{year}年半年度'
    prior_label = f'{prior}年' if period == '年度' else f'{prior}年半年度'
    for page, body in pages.items():
        if not all(phrase in body for phrase in (
            f'于{period_label}及{prior}年度,本集团不存在经营分部',
            '产品和劳务信息', '营业收入和营业成本', '地理信息',
        )):
            continue
        rates = re.search(
            rf'于{period_label}本集团(\d+(?:\.\d+)?%)\({prior_label}:(\d+(?:\.\d+)?%)\)'
            r'的收入均来自于([^。]+)。', body,
        )
        if rates:
            yield page, *rates.groups()


_SEGMENT_CONTRACT_CLAIM = re.compile(
    r'(?m)^(?P<lead>[-*]\s+\*\*收入确认模式\*\*[：:])实施开发服务多按里程碑或验收确认收入'
    r'（某一时段内转让），20\d{2}上半年此类收入远高于时点转让收入。'
    r'这种模式使业绩高度依赖项目执行进度和客户验收，若IT预算削减导致交付延期，'
    r'将引发收入延迟及合同资产减值风险。$'
)


def _interim_transfer_breakdown(pages):
    amount = r'(\d{1,3}(?:,\d{3})+)'
    timing = re.compile(
        rf'按商品转让的时间分类在某一时点转让{amount}{amount}在某一时段内转让{amount}{amount}'
        rf'按合同期限分类按销售渠道分类合计{amount}{amount}'
    )
    for page, body in pages.items():
        match = timing.search(body)
        if not match or not all(phrase in body for phrase in (
            '实施开发服务包括向客户提供服务的时段内履行履约义务及在客户验收时履行履约义务',
            '合同价款通常按里程碑支付',
        )):
            continue
        if '营业收入、营业成本的分解信息' not in pages.get(page - 1, ''):
            continue
        at_point, point_cost, over_time, time_cost, total, cost = (
            int(value.replace(',', '')) for value in match.groups()
        )
        if at_point + over_time == total and point_cost + time_cost == cost:
            yield page, at_point, over_time, total


def project_segment_disclosure_scope(section, target, sources, cutoff='', *, indexed_ids=None):
    """Tie the no-segment disclosure and geographic comparison to their original periods."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim = _SEGMENT_DISCLOSURE_LINE.search(section)
    if not claim:
        return section
    year = int(claim['year'])
    reports = {'年度': set(), '半年度': set()}
    policy = set()
    transfers = set()
    punctuation = str.maketrans('，：（）％', ',:()%')
    period_titles = {match_compact(f'{target}{year}年{period}报告'): period for period in reports}
    policy_title = match_compact(f'{target}{year + 1}年半年度报告')
    for sid, original in _exchange_pages(sources, cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = match_compact(original[1])
        period = next((period for title, period in period_titles.items() if title in cover), '')
        if not period and policy_title not in cover:
            continue
        pages = {page: match_compact(raw).translate(punctuation) for page, raw in original.items()}
        if period:
            reports[period].update((*item, sid) for item in _reported_segment_geography(pages, year, period))
            if period == '半年度':
                transfers.update((*item, sid) for item in _interim_transfer_breakdown(pages))
        if policy_title in cover:
            base = [n for n, body in pages.items() if
                    '本公司记账本位币和编制本财务报表所采用的货币均为人民币' in body]
            conversion = [n for n, body in pages.items() if
                          all(marker in body for marker in ('外币业务和外币报表折算',
                              '外币交易在初始确认时', '资产负债表日即期汇率折算'))]
            equity = [n for n, body in pages.items() if
                      all(marker in body for marker in ('在本公司个别财务报表中采用成本法核算',
                          '本集团对被投资单位具有共同控制或重大影响的,长期股权投资采用权益法核算',
                          '拥有对被投资方的权力'))]
            if len(base) == len(conversion) == len(equity) == 1:
                policy.add((base[0], conversion[0], equity[0], sid))
    if not all(len(candidates) == 1 for candidates in reports.values()):
        return section

    annual_page, annual, annual_prior, region, annual_sid = reports['年度'].pop()
    interim_page, interim, interim_prior, interim_region, interim_sid = reports['半年度'].pop()
    if region != interim_region:
        return section
    replacement = (
        f'{claim["lead"]}{year}年半年报与年报均披露本集团不存在经营分部。'
        f'{year}年上半年集团来自{region}的收入占{interim}，上年同期为{interim_prior}'
        f'（半年报 PDF 第 {interim_page} 页）。[{interim_sid}]'
        f'{year}年全年该比例为{annual}，上年为{annual_prior}'
        f'（年报 PDF 第 {annual_page} 页）。[{annual_sid}]'
        f'两个报告期的披露均显示收入集中于{region}。'
    )
    start, stop = claim.span()
    line_end = section.find('\n', stop)
    if line_end < 0:
        line_end = len(section)
    remainder = section[stop:line_end]
    if len(policy) == 1 and _SEGMENT_CURRENCY_SCOPE in remainder:
        base, conversion, equity, sid = policy.pop()
        remainder = remainder.replace(
            '影响回报金额。', f'影响回报金额（半年报 PDF 第 {equity} 页）。[{sid}]', 1,
        ).replace(
            _SEGMENT_CURRENCY_SCOPE,
            f'公司记账本位币及报表编制货币均为人民币。外币交易初始确认与资产负债表日折算政策见会计政策'
            f'（半年报 PDF 第 {base}、{conversion} 页）。[{sid}]', 1,
        )
    section = section[:start] + replacement + remainder + section[line_end:]
    if len(transfers) == 1:
        page, at_point, over_time, total, sid = transfers.pop()
        section = _SEGMENT_CONTRACT_CLAIM.sub(
            lambda match: (
                f'{match["lead"]}{year}年上半年合同分类表收入合计{total:,}元，'
                f'其中某一时段内转让{over_time:,}元、某一时点转让{at_point:,}元。'
                f'实施开发服务可在提供服务期间或客户验收时履约，合同价款通常按里程碑支付'
                f'（半年报 PDF 第 {page - 1}–{page} 页）。[{sid}]'
                '项目延期可能推迟履约或验收，进而影响收入确认时点。'
            ), section, count=1,
        )
    return section.replace(
        _SEGMENT_OPENING_LIMIT.format(year=year),
        f'{year}年年报将产品及劳务信息列入营业收入和营业成本附注，并单列地区集中度'
        f'（年报 PDF 第 {annual_page} 页）。[{annual_sid}]'
        '本次检索未取得可直接比较的业务线利润、现金流及新品销售转化率。', 1,
    )


_CONSTRUCTION_COST_SCOPE = re.compile(
    rf'(?m)^(?P<lead>[-*]\s+\*\*生产与产能\*\*[：:][^\n]*?)'
    rf'(?P<year>20\d{{2}})年末在建工程余额为(?P<current>{NUMBER})元，较期初的(?P<opening>{NUMBER})元'
    rf'大幅下降(?P<change>{NUMBER})%，年报明确指出主要系“(?P<cause>[^”]+)”。'
    r'这一变动意味着前期投入的大额资本性支出已转化为固定资产，未来期间将产生显著的折旧费用。'
    r'存货包括原材料、库存商品及合同履约成本。于资产负债表日，存货按照成本与可变现净值孰低计量。'
    r'合同履约成本归类为流动资产，若项目交付延期或客户违约，将增加存货跌价准备和坏账准备的计提压力。'
    r'(?P<policy>云应用系统平台等无形资产的摊销年限设定为5年，软件著作权为5-10年)，'
    r'反映了技术生命周期。[^。\n]+转固标志着产能/基础设施布局进入成熟期，但也带来了刚性成本上升的风险。$'
)



def _construction_project_rollforward(pages, opening, closing):
    cash = r'\d{1,3}(?:,\d{3})+'
    row = rf'([^\d]{{2,50}}工程)({cash})({cash})({cash})({cash})(\d{{1,3}})自筹资金'
    table = re.compile(row + row + rf'合计({cash})({cash})({cash})({cash})({cash})')
    for page, body in pages.items():
        if not all(phrase in body for phrase in ('重要在建工程项目本期变动情况', '本期转入固定资产金额', '期末余额')):
            continue
        match = table.match(body.partition('资金来源')[2])
        if not match:
            continue
        first, second = match[1].strip(), match[7].strip()
        first_budget, first_opening, first_addition, transfer = (money(match[i], '元') for i in range(2, 6))
        second_budget, second_opening, second_addition, end = (money(match[i], '元') for i in range(8, 12))
        totals = tuple(money(match[i], '元') for i in range(13, 18))
        if (2 <= len(first) <= 40 and 2 <= len(second) <= 40 and first_opening + first_addition == transfer
                and second_opening + second_addition == end == money(closing, '元')
                and first_opening + second_opening == money(opening, '元')
                and totals == (first_budget + second_budget, first_opening + second_opening,
                               first_addition + second_addition, transfer, end)):
            yield page, first, second, transfer, end


def project_construction_cost_scope(section, target, sources, cutoff='', *, indexed_ids=None):
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim = _CONSTRUCTION_COST_SCOPE.search(section)
    if not claim:
        return section
    year = claim['year']
    current, opening, rate = claim['current'], claim['opening'], claim['change']
    if money(opening, '元') <= 0 or money(current, '元') >= money(opening, '元'):
        return section
    actual = ((1 - money(current, '元') / money(opening, '元')) * 100).quantize(Decimal('.01'), ROUND_HALF_UP)
    if actual != Decimal(rate):
        return section

    compare = re.compile(rf'在建工程{re.escape(current)}\d+\.\d{{2}}{re.escape(opening)}\d+\.\d{{2}}'
                         rf'-{re.escape(rate)}主要系{re.escape(match_compact(claim["cause"]))}')
    choices = set()
    title = match_compact(f'{target}{year}年年度报告')
    for sid, original in _exchange_pages(sources, cutoff):
        if (indexed_ids is not None and sid not in indexed_ids) or title not in match_compact(original[1]):
            continue
        pages = {page: match_compact(raw) for page, raw in original.items()}
        construction = [page for page, body in pages.items() if compare.search(body)]
        inventory = [page for page, body in pages.items() if
                     '归类为流动资产的合同履约成本列示于存货' in body and
                     '可变现净值' in body]
        costs = [page for page, body in pages.items() if all(marker in body for marker in (
            '与合同成本有关的资产包括合同取得成本和合同履约成本',
            '分别列报在存货、其他流动资产和其他非流动资产中',
        ))]
        amortization = [page for page, body in pages.items() if
                        '软件著作权5-10年' in body and '云应用系统平台5年' in body]
        notes = [page for page, body in pages.items() if '现金流量表项目(1).与经营活动有关的现金' in body]
        bridge = [page for page, body in pages.items() if
                  '现金流量表补充资料' in body and '将净利润调节为经营活动现金流量' in body]
        if len(construction) == len(inventory) == len(costs) == len(amortization) == 1:
            cash_notes = (notes[0], bridge[0]) if len(notes) == len(bridge) == 1 else ()
            rollforwards = list(_construction_project_rollforward(pages, opening, current))
            rollforward = rollforwards[0] if len(rollforwards) == 1 else ()
            choices.add((construction[0], inventory[0], costs[0], amortization[0], cash_notes, rollforward, sid))
    if len(choices) != 1:
        return section

    construction, inventory, costs, amortization, cash_notes, rollforward, sid = choices.pop()
    lead = claim['lead']
    project_note = ''
    if rollforward:
        page, first, second, transfer, end = rollforward
        lead = re.sub(
            r'在建工程主要包括[^。]+，截至20\d{2}年末已投资数亿元，旨在支持全球化及研发扩张，'
            r'但未提供具体产能利用率数据。$', '', lead, count=1
        )
        project_note = (
            f'项目变动表列示{first}当年转入固定资产{transfer:,f}元，{second}年末余额为{end:,f}元'
            f'（年报 PDF 第 {page} 页）。[{sid}]'
        )
    cause = claim['cause'].removesuffix('所致')
    replacement = (
        f'{lead}{year}年末合并在建工程余额为{current}元，较期初{opening}元下降{rate}%。'
        f'公司将余额变化主要归因于{cause}（年报 PDF 第 {construction} 页）。[{sid}]'
        f'{project_note}'
        '转固后的折旧影响仍需结合新增固定资产类别、计提起点和使用年限测算。'
        f'存货按成本与可变现净值孰低计量。归类为流动资产的合同履约成本列在存货。'
        f'合同成本相关资产按流动性分别列入存货、其他流动资产和其他非流动资产'
        f'（年报 PDF 第 {inventory}、{costs} 页）。[{sid}]'
        '项目延期后仍应核对履约成本可收回程度和相关应收回款。'
        f'云应用系统平台摊销年限为5年，软件著作权为5–10年（年报 PDF 第 {amortization} 页）。[{sid}]'
    )
    section = section[:claim.start()] + replacement + section[claim.end():]
    if cash_notes:
        notes_page, bridge_page = cash_notes
        section = section.replace(
            '现有证据未包含分部门（研发、市场、生产）的具体实时运营数据、产能利用率明细、'
            '新品销售实绩的分季度追踪或详细的现金流量表附注。'
            '因此，关于“业务运营稳定性”的定量验证存在缺口，'
            '无法排除因宏观环境变化或内部管理问题导致的实际经营偏离既定会计政策假设的风险。',
            f'{year}年年报列有经营活动收支分类及净利润调节为经营活动现金流量的补充资料'
            f'（年报 PDF 第 {notes_page}、{bridge_page} 页）。[{sid}]'
            '公开检索仍缺少分部门实时运营数据、产能利用率及新品季度销售数据，'
            '因此不能量化业务线层面的交付与回款稳定性。', 1,
        )
    return section


_FUND_PROJECT_INPUT = re.compile(
    rf'“(?P<name>[^”\n]+?建设项目)”调整后投资总额(?P<planned>{NUMBER})万元，'
    rf'累计投入(?P<invested>{NUMBER})万元，于(?P<year>20\d{{2}})年(?P<month>\d{{1,2}})月竣工验收，'
    rf'产生节余(?P<surplus>{NUMBER})万元，公司称通过优化供应链降低采购成本。'
)


def project_construction_funding_scope(section, target, sources, cutoff='', *, indexed_ids=None):
    """Separate approved use of proceeds, project savings and accounting transfers."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim = _FUND_PROJECT_INPUT.search(section)
    if not claim:
        return section
    year, month = claim['year'], claim['month']
    report_title = match_compact(f'{target}关于{year}年年度募集资金存放与实际使用情况专项报告')
    annual_title = match_compact(f'{target}{year}年年度报告')
    name = match_compact(claim['name'])
    project_key = name.removesuffix('研发中心建设项目')
    if project_key == name:
        return section
    project_key = project_key.translate(str.maketrans('（）', '()'))
    planned, invested, surplus = (money(claim[key], '万元') for key in ('planned', 'invested', 'surplus'))
    unspent = planned-invested
    if not surplus > unspent > 0:
        return section
    planned_wan, invested_wan, unspent_wan, surplus_wan, difference_wan = (
        f'{value / 10000:,.2f}' for value in (planned, invested, unspent, surplus, surplus-unspent)
    )
    input_pages = set()
    accounting_pages = set()
    for sid, originals in _exchange_pages(sources, cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = match_compact(originals[1])
        if report_title in cover:
            # The issuer separates the settlement total from the annual project-performance attachment.
            pages = {page:match_compact(raw) for page,raw in originals.items()}
            inputs = [n for n, body in pages.items() if
                      '募集资金使用情况对照表' in body and name in body and all(
                          value in body[body.find(name):body.find(name)+165]
                          for value in (planned_wan, invested_wan, unspent_wan)
                      )]
            settlement = [n for n, body in pages.items() if
                          (row := _PROJECT_SURPLUS_ROW.search(body)) and row['name']==name
                          and money(row['amount'],'万元')==surplus]
            dates = [n for n,body in pages.items() if
                     f'{year}年{month}月，{name}达到可使用状态，并完成竣工验收' in body]
            drivers = [n for n,body in pages.items() if '优化供应链体系降低采购成本' in body]
            if all(len(values)==1 for values in (inputs,settlement,dates,drivers)):
                input_pages.add((inputs[0],settlement[0],dates[0],drivers[0],sid))
        elif annual_title in cover:
            for page,raw in originals.items():
                body = match_compact(raw)
                if '重要在建工程项目本期变动情况' not in body:
                    continue
                rows = re.search(
                    rf'资金来源{re.escape(project_key)}工程'
                    r'((?:\d{1,3}(?:,\d{3})+){4})\d{1,3}自筹资金', body,
                )
                if not rows:
                    continue
                values = [int(v.replace(',','')) for v in re.findall(r'\d{1,3}(?:,\d{3})+',rows[1])]
                if len(values)==4 and sum(values[1:3])==values[3]:
                    accounting_pages.add((page,values[3],sid))
    if len(input_pages)!=1 or len(accounting_pages)!=1:
        return section
    inputs,settlement,dates,drivers,sid = input_pages.pop()
    accounting,transfer,annual_sid = accounting_pages.pop()
    replacement = (
        f'“{claim["name"]}”调整后承诺投入募集资金{planned_wan}万元，累计已投入'
        f'{invested_wan}万元，附表列示较承诺少投入{unspent_wan}万元'
        f'（专项报告 PDF 第 {inputs} 页）。[{sid}]'
        f'节余使用表列示用于补流的项目节余{surplus_wan}万元（专项报告 PDF 第 {settlement} 页）。[{sid}]'
        f'两表金额相差{difference_wan}万元，两张原表均未列出项目节余的逐项调节。'
        f'公司披露项目于{year}年{month}月竣工验收，并将优化供应链列作结余原因之一'
        f'（专项报告 PDF 第 {drivers}、{dates} 页）。[{sid}]'
        f'同一园区三期在建工程当年转入固定资产{transfer:,}元'
        f'（年报 PDF 第 {accounting} 页）。[{annual_sid}]工程转固属于合并会计列报。'
    )
    return section[:claim.start()]+replacement+section[claim.end():]


_HISTORICAL_BOND_COMPLETION = re.compile(
    r'(?m)^(?P<line>(?:\d+[.、]\s*)?\*\*(?P<year>20\d{2})年\*\*[：:]'
    r'[^\n]*拟发行[^\n]*?)该期实际发行及到账另核。$'
)


def _historical_bond_completion_note(year, target, sources, cutoff, indexed_ids):
    from .company_growth_review import _exchange_pages
    from .company_listing_funding import debt_funding_events
    from .company_source_review import evidence_id
    from .company_text import match_compact

    instrument = f'{year}年度第一期科技创新债券'
    completed = set()
    for source in sources:
        sid = evidence_id(source)
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        for event in debt_funding_events(source, target, {}, cutoff):
            if event['instrument'] == instrument and event['page'] is not None:
                completed.add((event['value'], event['unit'], event['funding_date'], event['page'], sid))
    if len(completed) == 1:
        value, unit, day, page, sid = completed.pop()
        replacement = (
            f'发行结果公告列示该期实际发行总额为人民币{value}{unit}，募集资金于{day}到账'
            f'（公告 PDF 第 {page} 页）。[{sid}]'
        )
    elif not completed:
        title = match_compact(f'{target}{year}年年度报告')
        end_year = set()
        for sid, pages in _exchange_pages(sources, cutoff):
            if indexed_ids is not None and sid not in indexed_ids:
                continue
            if title not in match_compact(pages[1]):
                continue
            for page, raw in pages.items():
                text = match_compact(unicodedata.normalize('NFKC', raw))
                if re.search(r'第[一二三四五六七八九十]+节债券相关情况'
                             r'一、公司债券\(含企业债券\)和非金融企业债务融资工具□适用[√✓]不适用', text):
                    end_year.add((page, sid))
        if len(end_year) != 1:
            return None
        page, sid = end_year.pop()
        replacement = (
            f'{year}年年报将公司债券及非金融企业债务融资工具相关项目列为不适用'
            f'（年报 PDF 第 {page} 页）。[{sid}]截至报告基准日，公开资料未确认该期发行结果及到账金额。'
        )
    else:
        return None
    return replacement


def project_historical_bond_completion(section, target, sources, cutoff='', *, indexed_ids=None):
    """Follow a prospectus through issuer credit evidence or year-end disclosures."""
    plan = _HISTORICAL_BOND_COMPLETION.search(section)
    if not plan:
        return section
    replacement = _historical_bond_completion_note(plan['year'],target,sources,cutoff,indexed_ids)
    return section if not replacement else section[:plan.start()]+plan['line']+replacement+section[plan.end():]



_GIVING_FUND_SCOPE = re.compile(
    r'(?ms)^根据(?P<issuer>[^。\n]+)公开披露的公司章程及社会责任报告，其大额资金往来主要体现为'
    r'关联交易审批机制、对外捐赠支出及通过基金会进行的长期公益资助。\n\n'
    r'\*\*1\. 关联交易审批门槛与合规性\*\*.*?'
    r'\*\*资料局限说明：\*\*\n(?P<limits>[^\n]+)(?:\n\n(?P<refs>(?:\[E-[0-9A-F]{12}\])+))?(?=\n\n|$)'
)
_GIVING_SCOPE_LIMIT = ('非经营性资金占用及关联资金往来有专项表，主要余额见下文。'
                       '募集资金监管账户流水、关联方存款明细和有息负债的具体构成仍需银行对账单、合同或明细台账支持。')


def project_approval_and_giving_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Show an approval threshold and historic foundation grants at their actual periods."""
    from .company_evidence import document_pages, get, source_body
    from .company_source_review import evidence_id
    from .company_text import match_compact

    claim = _GIVING_FUND_SCOPE.search(section)
    if not claim or match_compact(claim['issuer'])!=match_compact(target):
        return section
    charter=set()
    votes=set()
    grants=set()
    normalized_issuer=match_compact(target)
    for source in sources:
        sid=evidence_id(source)
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        archive=urlparse(str(get(source,'url') or ''))
        hostname=(archive.hostname or '').lower()
        if archive.scheme!='https' or hostname not in {'static.cninfo.com.cn','www.sse.com.cn','mkfs.yybip.com'}:
            continue
        if source_body(source)[1]=='discovery_summary':
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover=pages.get(1,'')
        filing=re.search(r'/finalpage/(20\d{2}-\d{2}-\d{2})/',archive.path)
        if (normalized_issuer+'章程' in cover and hostname=='static.cninfo.com.cn'
                and filing and (not cutoff or filing[1]<=cutoff)):
            for page,body in pages.items():
                rule=re.search(
                    r'金额在人民币(?P<floor>[\d,]+)万元以上[，,]且占公司最近一期经审计净资产'
                    r'（合并报表口径）绝对值(?P<ratio>[\d.]+)%以上的关联交易，应当将该交易提交股东会审议决定',
                    body,
                )
                if rule and '提供担保、财务资助、受赠现金资产、单纯减免公司义务的债务除外' in body:
                    charter.add((filing[1],rule['floor'],rule['ratio'],page,sid))
        if normalized_issuer in cover and '年度股东会决议公告' in cover:
            day=re.search(r'股东会召开的时间[：:](20\d{2})年(\d{1,2})月(\d{1,2})日',cover)
            if not day:
                continue
            iso=f'{int(day[1]):04d}-{int(day[2]):02d}-{int(day[3]):02d}'
            if cutoff and iso>cutoff:
                continue
            for page,body in pages.items():
                if '关于修订〈公司章程〉的议案》审议结果：通过' in body:
                    votes.add((int(day[1]),int(day[2]),int(day[3]),page,sid))
        original_year=re.search(r'(20\d{2})年度企业社会责任报告',cover+pages.get(2,''))
        if not original_year or normalized_issuer not in cover+pages.get(2,''):
            continue
        for page,body in pages.items():
            donation=re.search(r'(20\d{2})年[，,]公司捐赠([\d,.]+)万元发起成立了慈善组织[—-]+([^，,。]+)',body)
            scheme=re.search(
                r'“([^”]+)”资助项目成功开展([一二三四五六七八九十]+)届，立项(\d+)个课题，'
                r'其中重点项目(\d+)个，一般项目(\d+)个，资助总金额([\d,.]+)万元，涵盖(\d+)个院校及科研机构',body)
            if donation and scheme and int(scheme[3])==int(scheme[4])+int(scheme[5]):
                grants.add((original_year[1],*donation.groups(),*scheme.groups(),page,sid))
    if not charter or len({row[:-2] for row in grants})!=1:
        return section
    latest=max(row[0] for row in charter)
    editions_at_latest=[row for row in charter if row[0]==latest]
    if len({row[1:3] for row in editions_at_latest})!=1:
        return section
    _,floor,ratio,charter_page,charter_sid=min(editions_at_latest)
    later_votes=[row for row in votes if str(row[0])==latest[:4]
                 and date(*row[:3]).isoformat()>=latest]
    if not later_votes:
        return section
    year,month,day,vote_page,vote_sid=min(later_votes)
    preferred=set(re.findall(r'E-[0-9A-F]{12}',claim['refs'] or ''))
    grant=min(grants,key=lambda row:(row[-1] not in preferred,row[-1],row[-2]))
    report_year,started,donated,foundation,program,editions,total,priority,regular,amount_value,schools,csr_page,csr_sid=grant
    scope=f'{started}年捐赠{donated}万元' in claim[0] and f'{amount_value}万元' in claim[0] and f'立项{total}个课题' in claim[0]
    if not scope:
        return section
    rendered=(
        '**关联交易审批门槛与历史公益资助**\n\n'
        f'{year}年{month}月{day}日股东会通过章程修订（决议公告 PDF 第 {vote_page} 页）。[{vote_sid}]'
        f'修订文本规定，金额达到人民币{floor}万元且达到最近一期经审计合并净资产绝对值{ratio}%的关联交易，'
        f'提交股东会审议。该条排除提供担保、财务资助、受赠现金资产、单纯减免公司义务的债务'
        f'（章程 PDF 第 {charter_page} 页）。[{charter_sid}]\n\n'
        f'{report_year}年度社会责任报告记载，公司于{started}年捐赠{donated}万元发起成立{foundation}，'
        f'并披露持续资助其公益项目。“{program}”资助项目当时已开展{editions}届，立项{total}个课题'
        f'（重点{priority}个、一般{regular}个），累计资助{amount_value}万元，覆盖{schools}个院校及科研机构'
        f'（社会责任报告 PDF 第 {csr_page} 页）。[{csr_sid}]累计资助金额采用基金会项目口径。\n\n'
        +_GIVING_SCOPE_LIMIT
    )
    return section[:claim.start()]+rendered+section[claim.end():]



_FUND_BALANCE_CLASSIFICATION = re.compile(
    rf'(?m)^\*\*4\. 资金使用概况（基于(?P<year>20\d{{2}})年度核查）\*\*\n'
    rf'截至(?P=year)年12月31日，该笔募集资金专户余额为(?P<balance>{NUMBER})万元，'
    r'所有账户状态均为“已注销”。资金主要用途包括：\n'
    rf'\* +置换先期投入自筹资金：(?P<replace>{NUMBER})万元；\n'
    rf'\* +以前年度已使用金额：(?P<prior>{NUMBER})万元；\n'
    rf'\* +本年度（(?P=year)年）使用金额：(?P<annual>{NUMBER})万元；\n'
    rf'\* +永久补充流动资金：(?P<surplus>{NUMBER})万元；\n'
    rf'\* +利息收入：(?P<interest>{NUMBER})万元。$'
)


def project_fund_balance_movement(section,target,sources,cutoff='',*,indexed_ids=None):
    """Classify proceeds-account inflows, outflows and rounded balance separately."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_FUND_BALANCE_CLASSIFICATION.search(section)
    if not claim:
        return section
    year=claim['year']
    title=match_compact(f'{target}关于{year}年年度募集资金存放与实际使用情况专项报告')
    rows=re.compile(
        rf'二、募集资金净额(?P<net>{NUMBER})减：先期投入置换(?P<replace>{NUMBER})'
        rf'以前年度已使用金额(?P<prior>{NUMBER})本年度使用金额(?P<annual>{NUMBER})'
        rf'暂时补流金额(?P<temporary>{NUMBER})现金管理金额(?P<management>{NUMBER})'
        rf'银行手续费支出及汇兑损益(?P<charges>{NUMBER})永久补充流动资金(?P<surplus>{NUMBER})'
        rf'加：募集资金利息收入(?P<interest>{NUMBER})三、报告期期末募集资金余额(?P<balance>{NUMBER})'
    )
    choices=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if title not in match_compact(pages[1]):
            continue
        matches=[(page,result) for page,raw in pages.items() if
                 match_compact(pages.get(page-1,'')).endswith('募集资金基本情况表单位：万元币种：人民币')
                 and (result:=rows.search(match_compact(raw)))]
        cancelled=[page for page,raw in pages.items() if all(term in match_compact(raw)
                   for term in ('募集资金存储情况','账户状态','已注销'))]
        keys=('balance','replace','prior','annual','surplus','interest')
        if len(matches)!=1 or len(cancelled)!=1:
            continue
        page,result=matches[0]
        if all(money(result[key],'万元')==money(claim[key],'万元') for key in keys):
            choices.add((sid,page,cancelled[0],tuple(result.groupdict().items())))
    if len(choices)!=1:
        return section
    sid,page,cancelled,items=choices.pop()
    values=dict(items)
    amounts={key:Decimal(value.replace(',','').replace('，','')) for key,value in items}
    outflows=('replace','prior','annual','temporary','management','charges','surplus')
    residual=amounts['net']+amounts['interest']-sum(amounts[key] for key in outflows)
    delta=residual-amounts['balance']
    if abs(delta)>Decimal('.05'):
        return section
    rounding=(f'以表内两位小数复算的余额与披露值相差{abs(delta):.2f}万元。' if delta else '')
    rendered=(
        f'**4. 募集资金收支与余额（{year}年度专项报告）**\n\n'
        f'募集资金净额为{values["net"]}万元，利息收入增加{values["interest"]}万元。'
        f'项目支出分别为先期投入置换{values["replace"]}万元、以前年度使用{values["prior"]}万元、'
        f'{year}年使用{values["annual"]}万元。另列永久补流{values["surplus"]}万元、'
        f'手续费支出及汇兑损益{values["charges"]}万元。'
        f'期末表内暂时补流和现金管理金额分别为{values["temporary"]}万元和{values["management"]}万元'
        f'（专项报告 PDF 第 {page-1}–{page} 页）。[{sid}]\n\n'
        f'专项报告列示期末余额{values["balance"]}万元。{rounding}账户状态见专户表'
        f'（专项报告 PDF 第 {page}、{cancelled} 页）。[{sid}]'
    )
    return section[:claim.start()]+rendered+section[claim.end():]



_LIQUIDITY_STOCK_SUMMARY = re.compile(
    rf'货币资金减少(?P<cash_pct>{NUMBER})%至(?P<cash>{NUMBER})元，主要系偿还贷款所致；'
    rf'一年内到期的非流动负债减少(?P<due_pct>{NUMBER})%，长期借款减少(?P<long_pct>{NUMBER})%。'
    r'\n\n\*\*2\. 流动性风险与营运资本结构\*\*\n'
    rf'截至(?P<year>20\d{{2}})年12月31日，本集团流动负债高于流动资产人民币(?P<gap>{NUMBER})元，'
    rf'呈现负营运资本状态。管理层评估称凭借货币资金及不低于(?P<facility>{NUMBER})亿元的可使用授信额度'
    r'能确保未来12个月履行到期负债，以持续经营为基础列报。'
    rf'然而，这一结论高度依赖外部授信的可用性。此外，截至(?P<prior>20\d{{2}})年末'
    rf'受限资产合计(?P<restricted>{NUMBER})万元（主要为保函及受限资金），'
    rf'且存在资本承诺(?P<capital>{NUMBER})万元和投资承诺(?P<investment>{NUMBER})万元，进一步约束了自由现金流。'
)


def project_liquidity_stock_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep repayments, reclassification and management's liquidity assessment distinct."""
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
    from .company_text import match_compact

    claim=_LIQUIDITY_STOCK_SUMMARY.search(section)
    if not claim:
        return section
    year,prior=claim['year'],claim['prior']
    annual_title=match_compact(f'{target}{year}年年度报告')
    management=(
        f'于{year}年12月31日，本集团流动负债高于流动资产人民币{claim["gap"]}元。'
        f'本集团货币资金及不低于{claim["facility"]}亿元的可使用的授信额度，'
        '能确保未来12个月内全面履行到期负债。本财务报表以持续经营为基础列报。'
    )
    cash_row=rf'货币资金{re.escape(claim["cash"])}[\d,.]+-{re.escape(claim["cash_pct"])}主要系公司偿还贷款所致'
    due_row=rf'一年内到期的非流动负债[\d,.]+-{re.escape(claim["due_pct"])}主要系偿还一年内到期的长期借款所致'
    long_row=(rf'长期借款[\d,.]+-{re.escape(claim["long_pct"])}'
              r'主要系长期银行借款一年以内到期部分重分类到一年内到期的非流动负债所致')
    annual=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if annual_title not in match_compact(pages[1]):
            continue
        body={n:match_compact(raw) for n,raw in pages.items()}
        cash=[n for n,page in body.items() if re.search(cash_row,page)]
        debt=[n for n,page in body.items() if re.search(due_row,page) and re.search(long_row,page)]
        assessment=[n for n,page in body.items() if management in page]
        if len(cash)==len(debt)==len(assessment)==1:
            annual.add((sid,cash[0],debt[0],assessment[0]))
    restricted=f'截至{prior}年末，公司受限资产合计{claim["restricted"]}万元'
    capital=f'资本承诺{claim["capital"]}投资承诺{claim["investment"]}'
    restrictions={(sid,n) for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids)
                  for n,page in pages.items()
                  if restricted in page and capital in page and '受限资产主要为货币资金' in page}
    if len(annual)!=1 or len(restrictions)!=1:
        return section
    sid,cash_page,debt_page,management_page=annual.pop()
    debt_sid,restriction_page=restrictions.pop()
    rendered=(
        f'{year}年末货币资金为{claim["cash"]}元，同比减少{claim["cash_pct"]}%。'
        f'公司将变动主要归因于偿还贷款（年报 PDF 第 {cash_page} 页）。[{sid}]'
        f'一年内到期的非流动负债减少{claim["due_pct"]}%，公司主要归因于偿还一年内到期的长期借款。'
        f'长期借款减少{claim["long_pct"]}%，公司主要归因于一年内到期部分重分类'
        f'（年报 PDF 第 {debt_page} 页）。[{sid}]\n\n'
        '**2. 流动性风险与营运资本结构**\n\n'
        f'截至{year}年末，集团流动负债比流动资产高{claim["gap"]}元。管理层编制年报时将货币资金和不低于'
        f'{claim["facility"]}亿元的可用授信一并纳入持续经营评估，判断可履行未来12个月内到期的负债'
        f'（年报 PDF 第 {management_page} 页）。[{sid}]后续偿付能力需结合相应时点的未动用授信、提款条件及债务到期安排核对。\n\n'
        f'作为前期对照，{prior}年末受限资产为{claim["restricted"]}万元，主要为货币资金。'
        f'同期期末资本承诺为{claim["capital"]}万元，投资承诺为{claim["investment"]}万元'
        f'（募集说明书 PDF 第 {restriction_page} 页）。[{debt_sid}]'
    )
    return section[:claim.start()]+rendered+section[claim.end():]



_RELATED_DEPOSIT_RISK_OVERREACH = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)第[^，。\n]{2,20}董事会[^，。\n]{3,24}会议决议公告'
    r'（披露日期(?P<year>20\d{2})年\d{1,2}月\d{1,2}日），公司在资金往来与关联方交易方面存在明确的穿透核验依据。'
    r'公司持有(?P<bank>[^，。\n]+银行)股份有限公司(?P<share>\d+(?:\.\d+)?)%的股权，'
    r'且董事长[^，。\n]+、董事[^，。\n]+担任该行董事。基于上述关系，公司向[^，。\n]+银行进行的存款业务被认定为构成关联交易。'
    r'这一事实表明公司与主要金融机构的资金存放行为受关联关系约束，尽职调查中需重点核查该笔存款业务的定价公允性及'
    r'是否通过此类金融渠道变相占用或输送利益。\[(?P<announcement>E-[0-9A-F]{12})\]$'
)


def project_related_deposit_evidence_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Point to dated bank authorizations and balances where prior prose implied misconduct."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    initial=_RELATED_DEPOSIT_RISK_OVERREACH.search(section)
    if not initial or match_compact(initial['issuer'])!=match_compact(target):
        return section
    bank=initial['bank'].removeprefix('北京')
    year=initial['year']
    parts=section[:initial.start()]
    if (f'持有{bank}{initial["share"]}%的股权' not in parts
            or '回避表决' not in parts or f'截至{year}年末，公司及子公司在该行存款' not in parts):
        return section
    annual=match_compact(f'{target}{year}年年度报告')
    facts=re.compile(
        rf'使用部分闲置自有资金进行存款业务暨关联交易的公告》[^。]+在{re.escape(bank)}[^。]+'
        rf'单日存款余额上限不超过(?P<limit>{NUMBER})万元[^。]+。'
        rf'截至报告期末,公司及子公司在{re.escape(bank)}存款金额为(?P<balance>{NUMBER})万元。'
    )
    matches=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if annual not in match_compact(pages[1]):
            continue
        for n,raw in pages.items():
            found=facts.search(unicodedata.normalize('NFKC',match_compact(raw)))
            if found and (f'单日存款余额上限不超过{found["limit"]}万元' in parts
                          and f'截至{year}年末，公司及子公司在该行存款{found["balance"]}万元' in parts):
                matches.add((sid,n))
    if len(matches)!=1:
        return section
    sid,n=matches.pop()
    revised=(
        f'{bank}关联存款的审批、单日限额及期末余额见本章“大额资金往来”。'
        f'{year}年年报披露的是期末余额（PDF 第 {n} 页）。[{sid}]'
        '判断存款定价及额度执行情况，需要同期限同条件的非关联银行报价、逐日余额和银行对账单。'
    )
    return section[:initial.start()]+revised+section[initial.end():]



def verified_related_deposit_evidence_scope(section, finding, target, sources, indexed_ids, cutoff=''):
    """Rebuild the narrower deposit conclusion while requiring the detailed disclosure."""
    text=str(finding.get('text') or '').strip()
    for sid in finding.get('evidence_ids') or ():
        candidate=text+f'[{sid}]'
        if not _RELATED_DEPOSIT_RISK_OVERREACH.fullmatch(candidate):
            continue
        detail=section.split('### 技术/供应商/资金往来穿透',1)
        if len(detail)!=2 or '### 大额资金往来' not in detail[0]:
            return False
        start=detail[0].index('### 大额资金往来')
        seed=detail[0][start:]+'\n\n'+candidate
        revised=project_related_deposit_evidence_scope(seed,target,sources,cutoff,indexed_ids=indexed_ids)
        return revised!=seed and revised.rsplit('\n\n',1)[-1] in detail[1].split('\n\n')
    return False



_COST_PRESSURE_CLAIM = re.compile(
    r'(?m)^\* +\*\*盈利状况\*\*：公司面临持续巨额亏损。'
    r'(?P<before>[^。\n]+。按归母口径，(?P<prior>20\d{2})年净亏损为[^。\n]+。'
    r'\[(?P<annual>E-[A-F0-9]{12})\])'
    rf'(?P=prior)年管理费用同比增长(?P<management>{NUMBER})%（离职补偿金增加），财务费用激增(?P<finance>{NUMBER})%。'
    r'此外，股权激励成本（含股份支付）对账面利润构成显著非现金挤压。$'
)
_LEGACY_COST_LOSS_COMPARISON = re.compile(
    r'(?m)^\* +\*\*盈利状况\*\*：公司面临持续巨额亏损。[^。\n]*?'
    rf'(?P<year>20\d{{2}})年全年归母净利润为-(?P<current>{NUMBER})元[^。\n]*。'
    rf'(?P<comparison>相较于(?P<prior>20\d{{2}})年净利润-(?P<previous>{NUMBER})元，'
    r'(?P=year)年亏损幅度有所收窄，但仍处于持续亏损状态。(?:期间费用高企是主要原因，)?)'
)


def project_operating_cost_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Distinguish measured cost changes from explanations and unquantified effects."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_COST_PRESSURE_CLAIM.search(section)
    if not claim and (legacy:=_LEGACY_COST_LOSS_COMPARISON.search(section)):
        year,prior=legacy['year'],legacy['prior']
        title=match_compact(f'{target}{year}年年度报告')
        current,previous=(money(legacy[field],'元') for field in ('current','previous'))
        if int(year)!=int(prior)+1 or not 0<current<previous:
            return section
        native=rf'归属于上市公司股东的净利润-{re.escape(legacy["current"])}-{re.escape(legacy["previous"])}(?![\d,])'
        originals={(sid,page) for sid,pages in _exchange_pages(sources,cutoff)
                   if (indexed_ids is None or sid in indexed_ids) and title in match_compact(pages[1])
                   for page,raw in pages.items() if re.search(native,match_compact(raw))}
        if len({page for _,page in originals})!=1:
            return section
        sid,_=min(originals,key=lambda row:(f'[{row[0]}]' not in section,row[0]))
        difference=(previous-current)/Decimal(100_000_000)
        revised=f'按归母口径，{prior}年净亏损为{legacy["previous"]}元，{year}年同比收窄约{difference:.2f}亿元，仍处于亏损。[{sid}]'
        updated=section[:legacy.start('comparison')]+revised+section[legacy.end('comparison'):]
        if _COST_PRESSURE_CLAIM.search(updated):
            section=updated
            claim=_COST_PRESSURE_CLAIM.search(section)
    if not claim:
        return section
    prior=claim['prior']
    year=str(int(prior)+1)
    annual_title=match_compact(f'{target}{year}年年度报告')
    prior_title=match_compact(f'{target}{prior}年年度报告')
    evidence=set()
    payments=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=match_compact(pages[1])
        if not (prior_title in cover or annual_title in cover):
            continue
        pages={n:unicodedata.normalize('NFKC',match_compact(raw)) for n,raw in pages.items()}
        if prior_title in cover:
            ratios=re.compile(rf'管理费用{NUMBER}{NUMBER}{re.escape(claim["management"])}'
                              rf'财务费用{NUMBER}{NUMBER}{re.escape(claim["finance"])}研发费用')
            changes=[n for n,text in pages.items() if ratios.search(text)]
            reasons=[n for n,text in pages.items() if (
                '管理费用变动原因说明:主要系人员优化产生的离职人员经济补偿金增加所致' in text
                and '财务费用变动原因说明:主要系利息收入较上年同期减少较多,利息支出较上年同期小幅增加所致' in text)]
            if len(changes)==len(reasons)==1:
                evidence.add((sid,changes[0],reasons[0]))
        if sid==claim['annual'] and annual_title in cover:
            for n,text in pages.items():
                pay=re.search(rf'以权益结算的股份支付费用以现金结算的股份支付费用销售人员{NUMBER}管理人员{NUMBER}'
                              rf'研发人员{NUMBER}实施人员{NUMBER}合计(?P<total>{NUMBER})',text)
                if pay:
                    payments.add((sid,n,pay['total']))
    if len(evidence)!=1 or len(payments)!=1:
        return section
    sid,table,notes=evidence.pop()
    annual,fee_page,total=payments.pop()
    updated=(
        f'*   **盈利状况**：{claim["before"]}'
        f'{prior}年管理费用同比增长{claim["management"]}%，公司主要归因于人员优化带来的离职人员经济补偿金增加。'
        f'财务费用同比增长{claim["finance"]}%，公司主要归因于利息收入下降和利息支出小幅增加'
        f'（年报 PDF 第 {table}、{notes} 页）。[{sid}]'
        f'{year}年确认以权益结算的股份支付费用{total}元（年报 PDF 第 {fee_page} 页）。[{annual}]'
    )
    return section[:claim.start()]+updated+section[claim.end():]



_INTERIM_CASH_BASIS = re.compile(
    r'尽管(?P<year>20\d{2})年上半年支付给职工的现金同比下降，'
    r'但其他经营性现金支出增加，抵消了部分正向效应。'
)
_INTERIM_CASH_DRIVERS = (
    '经营活动产生的现金流量净额变动原因说明:主要系支付给职工以及为职工支付的现金同比下降,'
    '但支付其他与经营活动有关的现金同比增加所致。'
)


def project_interim_cash_basis(section,target,sources,cutoff='',*,indexed_ids=None):
    """Show the same six-month cash-flow comparison and attribute the explanation."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_INTERIM_CASH_BASIS.search(section)
    if not claim:
        return section
    year=claim['year']
    title=match_compact(f'{target}{year}年半年度报告')
    number=r'-?\d{1,3}(?:,\d{3})+'
    row=re.compile(rf'经营活动产生的现金流量净额(?P<current>{number})(?P<prior>{number})投资活动产生的现金流量净额')
    found=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if title not in match_compact(pages[1]):
            continue
        for n,raw in pages.items():
            body=unicodedata.normalize('NFKC',match_compact(raw))
            values=row.search(body)
            if values and _INTERIM_CASH_DRIVERS in body:
                current,prior=(int(values[key].replace(',','')) for key in ('current','prior'))
                if current<prior<0:
                    found.add((sid,n,current,prior))
    if len(found)!=1:
        return section
    sid,page,current,prior=found.pop()
    updated=(
        f'{year}年上半年经营活动净流出{-current:,}元，上年同期净流出{-prior:,}元，净流出扩大{prior-current:,}元。'
        f'公司解释，支付给职工以及为职工支付的现金同比下降，其他经营性现金支出同比增加'
        f'（半年报 PDF 第 {page} 页）。[{sid}]'
    )
    return section[:claim.start()]+updated+section[claim.end():]



_LISTING_BOARD_TERMS = re.compile(
    r'(?m)^在最新融资计划方面，公司(?P<meeting>第[一二三四五六七八九十]+届董事会第[一二三四五六七八九十]+次会议)'
    r'审议通过了《关于公司于境外公开发行股票（H 股）并在香港联合交易所有限公司主板上市的议案》。'
    rf'方案规定本次发行的H股股数不超过本次发行后公司总股本的(?P<limit>{NUMBER})%（超额配售权执行前），'
    rf'并授权整体协调人行使不超过前述发行H股股数(?P<overallotment>{NUMBER})%的超额配售权。'
)


def project_listing_board_terms_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Link proposed H-share limits to the issuer's board materials."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_LISTING_BOARD_TERMS.search(section)
    if not claim:
        return project_listing_pricing_authority(section,target,sources,cutoff,indexed_ids=indexed_ids)
    issuer=match_compact(target)
    terms=(f'本次发行的h股股数不超过本次发行后公司总股本的{claim["limit"]}%（超额配售权执行前），'
           f'并根据市场情况授权整体协调人行使不超过前述发行的h股股数{claim["overallotment"]}%的超额配售权')
    motion='《关于公司于境外公开发行股票（h股）并在香港联合交易所有限公司主板上市的议案》'
    status=re.search(r'(?P<year>20\d{2})年(?P<month>\d{1,2}月)(?P<day>\d{1,2}日)公司更新申请[；;]'
                     r'(?P=month)(?P<published>\d{1,2}日)公告列明仍需取得有关批准、核准或备案。'
                     r'研究截至日未核得发行完成或募集款到账的原件。\[(?P<source>E-[A-F0-9]{12})\]',
                     section[claim.end():].split('\n',1)[0])
    matches=set()
    status_pages=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=match_compact(pages[1])
        if issuer not in cover:
            continue
        if status and sid==status['source'] and '关于发行h股并上市的进展公告' in cover:
            date_text=status['year']+'年'+status['month']+status['day']
            updated_pages=[n for n,body in pages.items()
                           if f'于{date_text}向香港联交所更新了发行申请' in match_compact(body)]
            permit_pages=[n for n,body in pages.items() if '尚需取得香港证监会和香港联交所' in match_compact(body)
                          and '批准、核准或备案' in match_compact(body)]
            if len(updated_pages)==len(permit_pages)==1:
                status_pages.add((updated_pages[0],permit_pages[0]))
        if claim['meeting']+'决议公告' not in cover:
            continue
        resolution=re.compile(r'[一二三四五六七八九十]+、'+re.escape(motion))
        opening=[n for n,page in pages.items() if resolution.search(match_compact(page))]
        limits=[n for n,page in pages.items() if terms in match_compact(page)]
        if len(opening)==len(limits)==1:
            matches.add((sid,opening[0],limits[0]))
    if len(matches)!=1:
        return section
    sid,vote,limit=matches.pop()
    updated=(
        f'公司{claim["meeting"]}审议通过境外发行H股及在香港联交所主板上市的议案'
        f'（董事会公告 PDF 第 {vote} 页）。[{sid}]'
        f'方案拟发行股数不超过发行后总股本的{claim["limit"]}%（超额配售权执行前），'
        f'超额配售权上限为本次拟发H股股数的{claim["overallotment"]}%'
        f'（董事会公告 PDF 第 {limit} 页）。[{sid}]'
    )
    rest=section[claim.end():]
    if status and len(status_pages)==1:
        change_page,permit_page=status_pages.pop()
        parts=(
            f'{status["year"]}年{status["month"]}{status["day"]}，公司向香港联交所更新发行申请'
            f'（进展公告 PDF 第 {change_page} 页）。[{status["source"]}]'
            f'该公告列明发行上市仍需有关监管机构和交易所批准、核准或备案'
            f'（进展公告 PDF 第 {permit_page} 页）。[{status["source"]}]'
            '截至研究基准日，公开资料未核得发行完成或募集款到账。'
        )
        rest=rest.replace(status[0],parts,1)
    revised=section[:claim.start()]+updated+rest
    return project_listing_pricing_authority(revised,target,sources,cutoff,indexed_ids=indexed_ids)



_LISTING_PRICING_LEGACY = re.compile(
    r'超额配售权上限为本次拟发H股股数的[\d.]+%（董事会公告 PDF 第 '
    r'(?P<page>\d+) 页）。\[(?P<sid>E-[A-F0-9]{12})\]'
    r'(?P<claim>最终发行数量、比例及定价将由股东大会授权董事会根据境内外监管机构批准情况及市场状况确定。)'
)


_HISTORICAL_CREDIT_RECAP = re.compile(
    r'(?m)^下述(?P<year>20\d{2})年度募集说明书用于核对当期方案及历史财务数据。根据募集说明书，'
    r'发行人承诺募集资金将用于符合国家法律法规及政策要求的生产经营活动，不直接用于参股公司、上市公司二级市场股票投资等。'
    r'公司将严格按照中国银行间市场交易商协会规定及内部制度对募集资金进行专项管理，若确需变更用途将及时披露。'
    r'偿债资金来源主要包括稳定的营业收入（近三年分别为(?P<rev1>[\d,.]+)万元、(?P<rev2>[\d,.]+)万元及(?P<rev3>[\d,.]+)万元）、'
    r'充足的货币资金（截至(?P<base>20\d{2})年末为(?P<cash>[\d,.]+)万元）以及外部融资渠道'
    r'（截至(?P=base)年末银行及其他金融机构授信合计(?P<credit>[\d,.]+)亿元，剩余未使用额度(?P<available>[\d,.]+)亿元）。'
    r'此外，公司董事会已审议通过向银行申请综合授信额度的议案，拟申请人民币额度不超过(?P<cny>[\d,]+)万元，'
    r'美元额度不超过(?P<usd>[\d,]+)万美元，具体融资金额视实际经营需求决定。$'
)


_AUDIT_ASSURANCE_SCOPE = re.compile(
    r'(?m)^(?P<firm>[\u4e00-\u9fff]{2,20})就(?P<year>20\d{2})年度非经营性资金占用及其他关联资金往来情况汇总表'
    r'出具专项审计报告，核对范围是汇总表与已审财务报表的重大一致性（PDF 第 (?P<related_page>\d+) 页）。'
    r'\[(?P<related>E-[A-F0-9]{12})\]募集资金存放与使用另有鉴证报告（PDF 第 (?P<fund_page>\d+) 页）。'
    r'\[(?P<fund>E-[A-F0-9]{12})\]'
)
_AUDIT_ASSURANCE_RECAP = (
    '针对{target}的技术、供应商及资金往来穿透核验，现有证据主要集中于外部审计鉴证结论及公司治理程序层面。'
    '在关联方资金占用方面，{firm}会计师事务所出具专项审计报告，确认公司{year}年度非经营性资金占用及其他关联资金往来情况汇总表'
    '与审计财务报表在所有重大方面未发现不一致，该结论依据《上市公司监管指引第8号》编制，但未提供具体交易对手方的逐笔穿透明细。'
    '在募集资金使用鉴证方面，董事会审计委员会评估显示{firm}完成了包括财务报告、内部控制、募集资金使用及关联方资金占用在内的'
    '多项审计工作并出具标准无保留意见；公司于{day}召开第九届董事会第二十八次会议审议通过续聘安永华为{next_year}年度审计机构。'
    '资料提及“YonBIP研发”及“南昌研发中心建设”等战略背景，但未包含针对这些特定项目的技术外包合同或供应商资金流向凭证，'
    '无法进行微观层面的穿透分析。'
)
_AUDIT_ASSURANCE_SHORT_QUOTE = (
    '据原文披露：「该所具备资质，完成财务报告、内控、募集资金使用、关联方资金占用等审计与鉴证，'
    '出具标准无保留意见审计报告。」'
)
_LEGACY_FUND_AUDIT_SUMMARY = re.compile(
    rf'据公司披露，(?P<issuer>[^，。\d]{{2,40}})(?:20\d{{2}})年非公开发行募集资金净额约(?P<net>{NUMBER})亿元，'
    r'截至(?P<year>20\d{2})年末该募投项目已全部结项且专户余额为零。'
    r'(?P<firm>[\u4e00-\u9fff]{2,20})对(?P=year)年度财务报表出具标准无保留意见审计报告，'
    r'确认主营业务收入具备真实交易背景；同时专项审计显示(?P=year)年度非经营性资金占用及关联资金往来情况'
    r'与财务报表在所有重大方面未发现不一致。'
)
_DELIVERED_FUND_AUDIT_SUMMARY = re.compile(
    rf'(?m)^(?P<issue>20\d{{2}})年非公开发行A股募集资金净额约(?P<net>{NUMBER})亿元，'
    rf'资金到位的验资报告于(?P<receipt>{_PERIOD_END})出具（PDF 第 (?P<page>\d+) 页）。\[(?P<fund>E-[A-F0-9]{{12}})\]'
    r'截至(?P<year>20\d{2})年末，募投项目已全部结项，募集资金专户余额为零。\[(?P<closure>E-[A-F0-9]{12})\]'
    r'财务报表审计意见和关联资金往来专项核对均有对应原件，逐笔核验仍要看合同、验收、发票和回款。'
    r'\[(?P<annual>E-[A-F0-9]{12})\]\[(?P<related>E-[A-F0-9]{12})\]$'
)
_AUDIT_RENEWAL_SCOPE = re.compile(
    r'(?P<year>20\d{2})年\d{1,2}月董事会审议了续聘议案（PDF 第 (?P<begin>\d+)[–—-](?P<end>\d+) 页）。'
    r'\[(?P<sid>E-[A-F0-9]{12})\]'
)


def _audit_assurance_scope_text(match, sources, target, cutoff, indexed_ids):
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_growth_review import _exchange_pages
    from .company_management import issuer, _issuer_hosts
    from .company_source_review import evidence_id
    from .company_text import match_compact

    firm, year = match['firm'], match['year']
    related_page, fund_page = int(match['related_page']), int(match['fund_page'])
    if (match['related'],related_page,year,firm+'会计师事务所') not in _occupation_scope_records(sources,target,indexed_ids):
        return None

    hosts = _issuer_hosts(sources,target)
    for source in sources:
        if (evidence_id(source)!=match['fund'] or not issuer(source,target,hosts)
                or source_body(source)[1]=='discovery_summary' or match['fund'] not in indexed_ids):
            continue
        body=next((match_compact(page['text']) for page in document_pages(source)
                   if page['page']==fund_page and not page.get('native_text_issue')), '')
        if all(anchor in body for anchor in (
            match_compact(target), firm, '募集资金存放与实际使用情况鉴证报告',
            '在所有重大方面按照', f'如实反映了{year}年度',
        )):
            break
    else:
        return None

    annual = f'{target}{year}年年度报告'
    witnesses = set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid not in indexed_ids or match_compact(annual) not in match_compact(pages[1]):
            continue
        normalized = {n:match_compact(page) for n,page in pages.items()}
        for number,page in normalized.items():
            audit = re.search(r'一、审计意见(.{1,1000}?)二、形成审计意见',page)
            if not audit or firm not in page[:audit.start()] or (
                match_compact(target) not in audit[1] or '公允反映' not in audit[1]
                or re.search(r'除.{0,120}外|保留意见|否定意见|无法表示意见',audit[1])
            ):
                continue
            disclosures = [n for n,p in normalized.items() if (
                f'{year}年度内部控制审计报告' in p and '内部控制审计报告意见类型：标准的无保留意见' in p
            )]
            engagements = [n for n,p in normalized.items() if (
                firm+'会计师事务所' in p and f'负责公司{year}年度财务审计及内部控制审计工作' in p
            )]
            if len(disclosures)==1 and len(engagements)==1:
                witnesses.add((sid,number,disclosures[0],engagements[0]))
    if len(witnesses)!=1:
        return None
    sid, audit, internal, engagement = witnesses.pop()
    return (
        f'{firm}对{year}年度财务报表出具标准无保留意见，意见覆盖财务报表整体'
        f'（年报 PDF 第 {audit} 页）。[{sid}]公司年报另列该所为当年内部控制审计机构，并列示内控审计意见类型为标准无保留意见'
        f'（年报 PDF 第 {internal}、{engagement} 页）。[{sid}]\n\n'
        f'该所就{year}年度非经营性资金占用及其他关联资金往来出具专项说明。会计师将汇总表与已审财务报表和复核的会计资料核对，'
        f'未发现重大不一致，未对汇总表执行额外审计程序（专项说明 PDF 第 {related_page} 页）。[{match["related"]}]'
        + _OCCUPATION_USE + '募集资金存放与使用鉴证认为，公司专项报告在所有重大方面按规则编制，如实反映了当年的存放和使用情况'
        f'（鉴证报告 PDF 第 {fund_page} 页）。[{match["fund"]}]本次未另查会计师事务所的执业备案。'
    )


def _renewal_disclosure(sources, target, sid, begin, end, year, firm, cutoff):
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    for key,pages in _exchange_pages(sources,cutoff):
        if key!=sid:
            continue
        cover = match_compact(pages[1])
        day = re.search(r'于('+year+r'年\d{1,2}月\d{1,2}日)在',cover)
        board = match_compact(pages.get(begin,''))
        completion = match_compact(pages.get(end,''))
        if (day and match_compact(target) in cover and '董事会第二十八次会议决议公告' in cover
                and '公司关于'+str(int(year)-1)+'年度会计师事务所履职情况的评估报告' in board
                and f'续聘会计师事务所的议案》根据公司董事会审计委员会提议，公司决定继续聘请{firm}会计师事务所' in board
                and f'{year}年度财务报告审计机构和内部控制审计机构' in board
                and '该议案将提交公司'+str(int(year)-1)+'年年度股东会审议' in completion):
            sentence = (f'{day[1]}董事会审议事务所履职评估报告及续聘议案，拟续聘该所承担{year}年度财报和内控审计'
                        f'（董事会公告 PDF 第 {begin}、{end} 页）。[{sid}]')
            return day[1],sentence
    return None


def project_audit_assurance_scopes(section, target, sources, indexed_ids, cutoff=''):
    match = _AUDIT_ASSURANCE_SCOPE.search(section)
    if not match:
        return section
    replacement = _audit_assurance_scope_text(match,sources,target,cutoff,indexed_ids)
    if not replacement:
        return section
    rest = section[match.end():]
    renewal = _AUDIT_RENEWAL_SCOPE.match(rest)
    if renewal and renewal['sid'] in indexed_ids:
        confirmed = _renewal_disclosure(
            sources,target,renewal['sid'],int(renewal['begin']),int(renewal['end']),renewal['year'],match['firm'],cutoff,
        )
        if confirmed:
            rest = confirmed[1]+rest[renewal.end():]
    return section[:match.start()]+replacement+'\n\n'+rest.lstrip()


def _verified_fund_audit_summary(section, old, details, assurance, target, sources, indexed_ids, cutoff):
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    current = _DELIVERED_FUND_AUDIT_SUMMARY.search(section)
    if (not current or not target.startswith(old['issuer'])
            or current['net'] != old['net'] or current['year'] != old['year'] or old['year'] != details['year']
            or old['firm'] != details['firm'] or current['related'] != details['related']
            or current['fund'] != details['fund'] or f'[{current["annual"]}]' not in assurance):
        return False
    originals = {sid: {n:match_compact(text) for n,text in pages.items()}
                 for sid,pages in _exchange_pages(sources,cutoff)
                 if sid in indexed_ids and sid in {current['closure'],current['fund']}}
    closure = originals.get(current['closure'],{})
    certificate = originals.get(current['fund'],{}).get(int(current['page']),'')
    first = closure.get(1,'')
    net = re.search(rf'募集资金净额为人民币({NUMBER})元',first)
    if not net or not all(value in first for value in (
            match_compact(target), f'关于{current["year"]}年年度募集资金存放与实际使用情况专项报告')):
        return False
    rounded = money(net[1],'元') / Decimal(100_000_000)
    label = f'发行名称{current["issue"]}年非公开发行a股股票募集资金到账时间{current["receipt"]}'
    return (rounded.quantize(Decimal('.01'),rounding=ROUND_HALF_UP) == money(current['net'],'元')
            and f'上述募集资金已全部到位' in certificate
            and f'并于{current["receipt"]}出具了' in certificate and f'募集资金净额为人民币{net[1]}元' in certificate
            and any(label in text and '报告期期末募集资金余额0.00' in text for text in closure.values())
            and any(f'{current["year"]}年，公司所有募集资金投资项目已结项' in text for text in closure.values())
            and any('募集资金专户存放情况' in text and '已注销' in text for text in closure.values()))


def verified_audit_assurance_relocation(section, finding, target, sources, indexed_ids, cutoff=''):
    old = str(finding.get('text') or '').strip()
    short_quote = old == _AUDIT_ASSURANCE_SHORT_QUOTE
    summary = _LEGACY_FUND_AUDIT_SUMMARY.fullmatch(old) if finding.get('content_role')=='chapter_summary' else None
    if not (short_quote or summary or old.startswith('针对'+target+'的技术、供应商及资金往来穿透核验，')):
        return False
    lead = re.search(r'(?m)^([\u4e00-\u9fff]{2,20})对(20\d{2})年度财务报表出具标准无保留意见，意见覆盖财务报表整体',section)
    related = re.search(
        r'专项说明 PDF 第 (\d+) 页）。\[(E-[A-F0-9]{12})\]', section
    )
    fund = re.search(r'鉴证报告 PDF 第 (\d+) 页）。\[(E-[A-F0-9]{12})\]本次未另查会计师事务所的执业备案。',section)
    board = re.search(
        r'(20\d{2})年\d{1,2}月\d{1,2}日董事会审议事务所履职评估报告及续聘议案，'
        r'拟续聘该所承担\1年度财报和内控审计（董事会公告 PDF 第 (\d+)、(\d+) 页）。\[(E-[A-F0-9]{12})\]',
        section,
    )
    if not (lead and related and fund and board and board[4] in indexed_ids):
        return False
    renewal = _renewal_disclosure(sources,target,board[4],int(board[2]),int(board[3]),board[1],lead[1],cutoff)
    if not renewal:
        return False
    if not short_quote and not summary and old != _AUDIT_ASSURANCE_RECAP.format(
            target=target,firm=lead[1],year=lead[2],day=renewal[0],next_year=board[1]):
        return False
    details = {'firm':lead[1],'year':lead[2],'related_page':related[1],'related':related[2],
               'fund_page':fund[1],'fund':fund[2]}
    verified = _audit_assurance_scope_text(details,sources,target,cutoff,indexed_ids)
    if not (verified and verified in section and renewal[1] in section
                and '本次仍缺YonBIP及南昌研发中心相关的技术外包合同、验收凭证与供应商付款流水。' in section):
        return False
    return not summary or _verified_fund_audit_summary(section,summary,details,verified,target,sources,indexed_ids,cutoff)


def project_historical_credit_scope(section, target, sources, cutoff='', *, indexed_ids=None):
    """Date prospectus inputs and keep an authorization separate from actual bank credit."""
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
    from .company_management import iso
    from .company_text import match_compact

    claim = _HISTORICAL_CREDIT_RECAP.search(section)
    if not claim:
        return section
    year = int(claim['base'])
    historical = {}
    for sid, pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        if f'{claim["year"]}年度第一期科技创新债券募集说明书' not in pages[1]:
            continue
        purpose = next((page for page, raw in pages.items() if all(phrase in raw for phrase in (
            '对本次发行科技创新债券募集资金进行专项管理',
            '将用于符合国家法律法规及政策要求的生产经营活动',
            '不直接用于参股公司、上市公司二级市场股票投资',
            '变更资金用途前及时披露有关信息',
            f'{year}年末，发行人货币资金{claim["cash"]}万元',
        ))), None)
        credit = next((page for page, raw in pages.items() if (
            f'截至{year}年末，发行人及下属子公司获得银行及其他金融机构授信合计{claim["credit"]}亿元' in raw
            and f'，剩余额度{claim["available"]}亿元' in raw
        )), None)
        revenue = next((page for page, raw in pages.items() if re.search(
            rf'合并利润表单位：万元项目[^营]{{0,28}}{year}年度{year-1}年度{year-2}年度营业总收入'
            r'[\d,.]+' + re.escape(claim['rev3'] + claim['rev2'] + claim['rev1']) + r'营业成本', raw
        )), None)
        if purpose and credit and revenue:
            historical[sid] = (purpose, credit, revenue)
    if len(historical) != 1:
        return section

    decisions = {}
    for sid, pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = match_compact(pages[1])
        day = re.search(r'于(20\d{2}年\d{1,2}月\d{1,2}日)在', cover)
        if not day or not iso(day[1]) or day[1][:4] != claim['year'] or (
            match_compact(target) not in cover or '董事会' not in cover or '会议决议公告' not in cover
        ):
            continue
        for page, raw in pages.items():
            credit_motion = (
                f'关于向银行申请综合授信额度的议案》为满足公司经营资金需求，'
                f'公司拟向银行申请综合授信人民币额度不超过{claim["cny"]}万元，美元额度不超过{claim["usd"]}万美元'
            )
            following = match_compact(pages.get(page+1, ''))
            if credit_motion not in match_compact(raw) or not all(phrase in following for phrase in (
                '最终以各银行机构实际审批的授信额度、授信期限为准',
                '董事会授权管理层具体办理具体事宜并签署相关协议',
                '授权期限自董事会审议通过之日起一年。该议案同意票数为',
            )):
                continue
            decisions[(day[1],page)] = sid
    if len(decisions) != 1:
        return section

    sid, (purpose, credit, revenue) = next(iter(historical.items()))
    (day, board_page), board_sid = next(iter(decisions.items()))
    paragraph = (
        f'{claim["year"]}年度第一期科技创新债券募集说明书列明，募集资金拟用于合规生产经营，实行专项管理，'
        f'变更用途前须披露，且不得直接用于参股公司或上市公司二级市场股票投资（募集说明书 PDF 第 {purpose} 页）。[{sid}]\n\n'
        f'用于偿债能力判断的历史数据中，{year-2}、{year-1}、{year}年合并营业总收入分别为'
        f'{claim["rev1"]}万元、{claim["rev2"]}万元和{claim["rev3"]}万元（募集说明书 PDF 第 {revenue} 页）。[{sid}]'
        f'截至{year}年末，发行人货币资金为{claim["cash"]}万元（募集说明书 PDF 第 {purpose} 页）。[{sid}]'
        f'发行人及下属子公司的金融机构授信合计{claim["credit"]}亿元，尚未使用{claim["available"]}亿元'
        f'（募集说明书 PDF 第 {credit} 页）。[{sid}]\n\n'
        f'{day}董事会批准向银行申请综合授信，人民币申请上限{claim["cny"]}万元，美元申请上限{claim["usd"]}万美元，'
        f'授权管理层办理的期限为一年（董事会公告 PDF 第 {board_page}、{board_page+1} 页）。[{board_sid}]'
        '银行实际核批额度、期限和实际提款仍需分别核对。'
    )
    return section[:claim.start()] + paragraph + section[claim.end():]


_ISSUER_FINANCE_LEAD = (
    '{target}的融资主体资格及历史沿革显示，公司于2001年4月公开发行2,500万股人民币普通股，'
    '并于同年5月18日在上海证券交易所上市，上市后注册资本变更为10,000万元。'
)
_ISSUER_FINANCE_CAPITAL_RECAP = re.compile(
    r'截至最新披露，公司注册资本为(?P<wan>[\d,.]+)万元，实缴资本同为(?P=wan)万元。'
    r'近期注册资本变动源于股权激励对象股票期权行权及部分限制性股票回购注销，'
    r'导致注册资本由登记的(?P<old>[\d,]+)元变更为(?P<new>[\d,]+)元（即(?P=wan)万元），'
    r'该变更事项已通过董事会决议并拟提交股东大会审议。'
)
_ISSUER_FINANCE_BOND = re.compile(
    r'(?m)^根据《(?P<issuer>[^》\n]+?)(?P<year>20\d{2})年度第一期科技创新债券募集说明书》'
    r'（[^）\n]+），发行人计划发行中期票据。具体要素如下：$'
)


def _issuer_finance_history(target, year, sources, cutoff, indexed_ids):
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
    from .company_text import match_compact

    registration = registration_capital_approval(sources,target,indexed_ids,cutoff)
    if not registration:
        return None
    old,new,board,day,vote,vote_page,_ = registration
    wan = f'{new/Decimal(10000):,}'
    issued = set()
    registration_pages = set()
    for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        if f'{year}年度第一期科技创新债券募集说明书' not in pages[1]:
            continue
        for page,text in pages.items():
            if ('2001年4月，发行人公开发行2,500万股人民币普通股，并于2001年5月18日在上海证券交易所上市。'
                '公开发行上市后，发行人的注册资本变更为10,000万元' in text):
                issued.add((sid,page))
            if f'注册资本：{wan}万元实缴资本：{wan}万元' in text and match_compact(target) in text:
                registration_pages.add((sid,page))
    directors = set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid!=board or match_compact(target) not in match_compact(pages[1]):
            continue
        for page,raw in pages.items():
            text=match_compact(raw)
            if all(key in text for key in (
                '关于变更注册资本的议案', f'登记的注册资本为{old:,}元',f'注册资本变更为{new:,}元',
                '股票期权行权','限制性股票回购注销',
            )):
                directors.add(page)
    if len(issued)!=1 or len(registration_pages)!=1 or len(directors)!=1:
        return None
    prospectus,ipo_page=issued.pop()
    other,registered=registration_pages.pop()
    if prospectus!=other:
        return None
    board_page=directors.pop()
    paragraph = (
        '公司于2001年4月公开发行2,500万股人民币普通股，同年5月18日在上海证券交易所上市，'
        f'上市后注册资本为10,000万元（募集说明书 PDF 第 {ipo_page} 页）。[{prospectus}]'
        '董事会公告把登记资本变更与股票期权行权及部分限制性股票回购注销相联系，'
        f'拟由{old:,}元变更为{new:,}元（董事会公告 PDF 第 {board_page} 页）。[{board}]'
        f'{day}股东大会审议通过（决议公告 PDF 第 {vote_page} 页）。[{vote}]'
        f'{year}年募集说明书列示注册资本及实缴资本均为{wan}万元（募集说明书 PDF 第 {registered} 页）。[{prospectus}]'
        '工商变更的确切办结日期待核。'
    )
    return old,new,paragraph


def project_issuer_finance_history(section, target, sources, cutoff='', *, indexed_ids=None):
    plan = _ISSUER_FINANCE_BOND.search(section)
    if not plan or plan['issuer']!=target:
        return section
    if indexed_ids is None:
        from .company_source_review import evidence_id
        indexed_ids={evidence_id(source) for source in sources}
    year=plan['year']
    # The same through-date check is used by the chapter 3 financing timeline.
    state=_historical_bond_completion_note(year,target,sources,cutoff,indexed_ids)
    if state and not section[plan.end():].startswith('\n\n'+state):
        section=section[:plan.end()]+'\n\n'+state+section[plan.end():]
    prior=re.search(
        r'(?m)^'+re.escape(_ISSUER_FINANCE_LEAD.format(target=target))
        +r'董事会提议将登记注册资本由[\d,]+元变更为[\d,]+元。\[E-[A-F0-9]{12}\]'
        r'20\d{2}年\d{1,2}月\d{1,2}日股东大会审议通过（决议公告 PDF 第 \d+ 页）。\[E-[A-F0-9]{12}\] *'
        r'发行人募集说明书列示注册资本及实缴资本均为[\d,.]+万元（PDF 第 \d+ 页）。\[E-[A-F0-9]{12}\]'
        r'工商变更的确切办结日期待核。$',section,
    )
    if not prior:
        return section
    verified=_issuer_finance_history(target,year,sources,cutoff,indexed_ids)
    return section if not verified else section[:prior.start()]+verified[2]+section[prior.end():]


def verified_issuer_finance_history(section, finding, target, sources, indexed_ids, cutoff=''):
    old=str(finding.get('text') or '').strip()
    first,gap,other=old.partition('\n\n')
    lead=_ISSUER_FINANCE_LEAD.format(target=target)
    prior=_ISSUER_FINANCE_CAPITAL_RECAP.fullmatch(first.removeprefix(lead))
    bond=re.match(r'在债务融资方面，公司发行了“(20\d{2})年度第一期科技创新债券”。',other)
    if not gap or not first.startswith(lead) or not prior or not bond or not indexed_ids:
        return False
    year=bond[1]
    # The historical credit paragraph has the same wording after the financing-status lead.
    legacy_credit=(f'下述{year}年度募集说明书用于核对当期方案及历史财务数据。'+other[bond.end():])
    projected=project_historical_credit_scope(legacy_credit,target,sources,cutoff,indexed_ids=indexed_ids)
    if projected==legacy_credit or projected not in section:
        return False
    verified=_issuer_finance_history(target,year,sources,cutoff,indexed_ids)
    if not verified or verified[:2]!=(money(prior['old'],'元'),money(prior['new'],'元')) or (
        money(prior['wan'],'万元')!=verified[1] or verified[2] not in section
    ):
        return False
    state=_historical_bond_completion_note(year,target,sources,cutoff,indexed_ids)
    return bool(state and state in section)


def project_listing_pricing_authority(section,target,sources,cutoff='',*,indexed_ids=None):
    """Preserve the distinction between the size authorization and price negotiations."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_LISTING_PRICING_LEGACY.search(section)
    if not claim or (indexed_ids is not None and claim['sid'] not in indexed_ids):
        return section
    witnesses=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid!=claim['sid']:
            continue
        cover=match_compact(pages[1])
        if match_compact(target) not in cover or '董事会' not in cover or '会议决议公告' not in cover:
            continue
        page=int(claim['page'])
        content=match_compact(pages.get(page,''))
        if (
            '最终发行数量、发行比例及超额配售事宜由股东大会授权董事会及（或）董事会授权人士' in content
            and '境内外监管机构批准或备案进展情况、境内外资本市场状况及其他相关情况确定' in content
            and '通过订单需求和簿记建档，采用市场化定价方式' in content
            and '董事会授权人士和本次发行的整体协调人共同协商确定' in content
        ):
            witnesses.add((sid,page))
    if len(witnesses)!=1:
        return section
    sid,page=witnesses.pop()
    updated=(
        '方案将最终发行数量、比例和超额配售事项交由获股东大会授权的董事会或授权人士确定，'
        '并列明需考虑监管进展和资本市场状况。发行价拟采用市场化簿记建档，'
        f'由获授权一方与整体协调人共同协商（董事会公告 PDF 第 {page} 页）。[{sid}]'
    )
    return section[:claim.start('claim')]+updated+section[claim.end('claim'):]



def verified_equity_and_listing_recap(section,finding,target,sources,indexed_ids,cutoff=''):
    """Reconcile a combined A-share proceeds and H-share proposal recap against both original paths."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    old=str(finding.get('text') or '').strip()
    equity,delimiter,listing=old.partition('\n\n')
    recap=_EQUITY_RECEIPT_RECAP.fullmatch(equity)
    proposal=_LISTING_BOARD_TERMS.match(listing)
    if (not delimiter or not recap or not equity.startswith(target+'的融资活动') or not proposal or listing[proposal.end():]!=
            '最终发行数量、比例及定价将由股东大会授权董事会根据境内外监管机构批准情况及市场状况确定。'
            '目前该事项尚需提交股东大会审议，且需取得中国证监会、香港联交所等监管机构的批准或备案，尚未完成实际发行与资金到账。'):
        return False
    net_wan=Decimal(recap['net'].replace(',',''))/Decimal(10000)
    rounded=f'{net_wan:,.2f}'
    invested_yi=Decimal(recap['cumulative'].replace(',',''))/Decimal(10000)
    balance='0.00'
    # The established closure reader verifies the separate account, project and spending pages.
    probe=(
        f'根据公开披露信息，{target}{recap["label"][:-2]}募集资金净额为{recap["net"]}元（约{rounded}万元）。'
        f'截至{recap["year"]}年12月31日，该募投项目已全部结项，募集资金专户余额为{balance}万元。'
        f'在资金使用方面，{recap["year"]}年度投入金额为{recap["annual"]}万元，累计投入总额为{recap["cumulative"]}万元'
        f'，约{invested_yi:.2f}亿元，按募集资金专项报告原表列示。'
        f'节余资金{recap["surplus"]}万元已永久补充流动资金并完成销户。\n\n'
        '关于合规性与具体执行细节，中信证券出具的专项核查报告指出，公司披露募集资金使用情况。'
    )
    replaced=project_issuer_fund_closure(probe,target,sources,cutoff,indexed_ids=indexed_ids)
    if replaced==probe or replaced.split('\n\n',1)[0] not in section:
        return False
    closure_citation=re.search(r'\[(E-[A-F0-9]{12})\]',replaced)
    if not closure_citation:
        return False
    equity_sid=closure_citation[1]
    amounts=f'总额 {recap["gross"]} 元，发行费用 {recap["fees"]} 元（不含税），净额 {recap["net"]} 元'
    if (f'| **募集总额、费用及净额** | {amounts} | PDF 第 1 页 [{equity_sid}] |' not in section
            or f'| **到账及验资日期** | {recap["date"]}划转到账，同日出具验资报告 | PDF 第 1 页 [{equity_sid}] |' not in section):
        return False
    for sid,pages in _exchange_pages(sources,cutoff):
        if sid==equity_sid:
            first=match_compact(pages[1])
            if all(term in first for term in (
                f'募集资金总额人民币{recap["gross"]}元',
                '扣除不含税发行费用人民币'+recap['fees']+'元',
                f'{recap["date"]}，主承销商', '剩余款项划转至公司指定账户中',
            )):
                break
    else:
        return False
    vote=re.search(
        r'该议案于(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)经股东大会审议通过'
        r'（决议公告 PDF 第 (?P<page>\d+) 页）\[(?P<sid>E-[A-F0-9]{12})\]。'
        r'(?P<year>20\d{2})年(?P<month>\d{1,2}月)(?P<day>\d{1,2}日)，公司向香港联交所更新发行申请'
        r'（进展公告 PDF 第 \d+ 页）。\[(?P<status>E-[A-F0-9]{12})\]',section,
    )
    if not vote:
        return False
    from .company_management import iso as iso_date
    from .company_source_review import evidence_id
    from .company_governance import get
    vote_sources=[source for source in sources if evidence_id(source)==vote['sid']]
    approved=_shareholder_approval(vote_sources,target,indexed_ids,vote['date'][:4]+'年第一次临时股东大会',
                                  '公司于境外公开发行股票(H股)并在香港联合交易所有限公司主板上市',cutoff)
    if approved!=(vote['date'],vote['sid'],int(vote['page'])):
        return False
    status_sources=[source for source in sources if evidence_id(source)==vote['status']]
    publication=next((m[1] for source in status_sources
                      if (m:=re.search(r'/(20\d{2}-\d{2}-\d{2})/',str(get(source,'url') or '')))),None)
    applied=iso_date(vote['year']+'年'+vote['month']+vote['day'])
    if not publication or not applied or not (iso_date(vote['date'])<applied<=publication) or publication[:7]!=applied[:7]:
        return False
    legacy_status=(
        f'{vote["year"]}年{vote["month"]}{vote["day"]}公司更新申请；{vote["month"]}{int(publication[-2:])}日'
        f'公告列明仍需取得有关批准、核准或备案。研究截至日未核得发行完成或募集款到账的原件。[{vote["status"]}]'
    )
    vote_line=vote[0][:vote[0].index(vote['year']+'年'+vote['month'])]
    legacy_terms=listing[:listing.index('目前该事项尚需提交股东大会审议')]
    rewritten=project_listing_board_terms_scope(legacy_terms+vote_line+legacy_status,target,sources,cutoff,indexed_ids=indexed_ids)
    return '（进展公告 PDF 第 ' in rewritten and rewritten in section
