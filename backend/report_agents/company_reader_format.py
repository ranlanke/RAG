"""Reader-facing citations; facts and structured evidence IDs stay intact."""
import re
import html
import unicodedata


_DIAGRAM = re.compile(r'(?im)^[ \t]*\x60{3}mermaid[^\n]*\n(?:(?!^\x60{3}[ \t]*$|^#{1,3} ).*\n?)*?(?:^\x60{3}[ \t]*$|(?=^#{1,3} |\Z))')
_EXCERPT = re.compile(
    r'(?m)^据原文披露[ \t]*[：:][ \t]*「(?P<quoted>(?:(?!\n(?:据原文披露|#{1,6} ))[\s\S])*?)」'
    r'[ \t]*(?:\*\*)?(?P<inline>(?:[ \t]*\[(?:E|I)-[\w-]+\])*)[ \t]*(?=\n|$)')
_SOURCE_LINE = re.compile(r'\n(?:[ \t]*\n)?[ \t]*\[(?:E|I)-[\w-]+\][ \t]*(?=\n|$)')
_CHAPTER = re.compile(r'(?m)(?=^##\s*\d{1,2}[.、．]\s*)')
_OPERATING_TABLE = re.compile(r'(?m)^\|[^\n]+\n(?:\|[^\n]+\n?)+')
_SOURCE_IDS = re.compile(r'\[E-[\w-]+\]')
SHARE_PAYMENT_REVIEW_PENDING = '股份支付表已按原表校正，本段待独立复核。'
INTERIM_CASH_FLOW_REVIEW_PENDING = '半年报现金流已按合并现金流量表补列，本段待独立复核。'
_INTERIM_CASH_FLOW_GAP = '本次提供片段未披露具体经营活动、投资活动或筹资活动现金流量净额数值。'
_ANNUAL_CURRENT = re.compile(r'(?:数值/状态|本期数值)\s*[（(](20\d{2})年度[）)]')
_COMPARISON = re.compile(r'上年同期[:：]\s*([-\d,.]+)\s*元<br>变动比例[:：]\s*([-+\d.]+)%')
_METRICS = {
    '营业收入': '营业收入',
    '经营活动产生的现金流量净额': '经营活动现金流量净额',
    '筹资活动产生的现金流量净额': '筹资活动现金流量净额',
}
_AMOUNT = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_BASE_OPERATIONS = (
    rf'(?P<year>20\d{{2}})年度（本期）[，,]?公司实现营业收入合计(?P<revenue>{_AMOUNT})元，'
    rf'营业成本合计(?P<cost>{_AMOUNT})元[；。]'
)
_FIRST_DETAIL = re.compile(
    r'(?m)^在收入与成本运营数据方面，' + _BASE_OPERATIONS
    + rf'其中主营业务收入为(?P<main>{_AMOUNT})元，主营业务成本为(?P<main_cost>{_AMOUNT})元。'
    + rf'作为比较数，上期营业收入合计为(?P<prior_revenue>{_AMOUNT})元，营业成本合计为(?P<prior_cost>{_AMOUNT})元。'
    + rf'按商品类型分解，许可销售及技术服务的收入最高，达(?P<license>{_AMOUNT})元，'
    + rf'金融服务收入为(?P<finance>{_AMOUNT})元，外购商品销售收入为(?P<goods>{_AMOUNT})元。'
    + rf'按经营地区分类，中国境内收入为(?P<domestic>{_AMOUNT})元，中国境外收入为(?P<overseas>{_AMOUNT})元。'
    + r'(?P<source>\[E-[\w-]+\])$'
)
_SECOND_DETAIL = re.compile(
    r'(?m)^' + _BASE_OPERATIONS
    + rf'其中主营业务收入(?P<main>{_AMOUNT})元，其他业务收入(?P<other>{_AMOUNT})元。'
    + rf'按商品类型分解，许可销售及技术服务收入为(?P<license>{_AMOUNT})元，金融服务收入(?P<finance>{_AMOUNT})元，'
    + rf'(?P<goods_label>外购商品销售(?:收入)?)(?P<goods>{_AMOUNT})元，其他收入{_AMOUNT}元。'
    + rf'按地区分类，中国境内收入(?P<domestic>{_AMOUNT})元，中国境外收入(?P<overseas>{_AMOUNT})元。'
    + rf'上期（(?P<prior_year>20\d{{2}})年度）营业收入合计为(?P<prior_revenue>{_AMOUNT})元，'
    + rf'营业成本合计为(?P<prior_cost>{_AMOUNT})元。(?P<source>\[E-[\w-]+\])$'
)
_COST_DETAIL = re.compile(
    rf'(?m)^在业务运营数据方面，(?P<year>20\d{{2}})年度公司合计营业收入为(?P<revenue>{_AMOUNT})元，'
    rf'营业成本为(?P<cost>{_AMOUNT})元。其中主营业务收入(?P<main>{_AMOUNT})元，'
    rf'其他业务收入(?P<other>{_AMOUNT})元。按商品类型分解，'
    rf'许可销售及技术服务收入为(?P<license>{_AMOUNT})元（成本(?P<license_cost>{_AMOUNT})元），'
    rf'金融服务收入(?P<finance>{_AMOUNT})元（成本(?P<finance_cost>{_AMOUNT})元），'
    rf'外购商品销售收入(?P<goods>{_AMOUNT})元（成本(?P<goods_cost>{_AMOUNT})元）。'
    rf'按经营地区分类，中国境内收入(?P<domestic>{_AMOUNT})元（成本(?P<domestic_cost>{_AMOUNT})元），'
    rf'中国境外收入(?P<overseas>{_AMOUNT})元（成本(?P<overseas_cost>{_AMOUNT})元）。(?P<source>\[E-[\w-]+\])$'
)


def strip_legacy_diagrams(text):
    return _DIAGRAM.sub('', text)


_REGISTRATION_HEADING = re.compile(r'(?m)^### 主体工商信息表[ \t]*\n')
_REGISTRATION_HEADERS = {
    ('项目','内容/数值','来源说明'),('项目','内容/数值','来源依据'),
    ('项目','内容/数值','来源依据与说明'),('项目','内容/数值','备注/来源依据'),
    ('项目','内容','来源/备注'),('项目','内容','证据编号'),('字段','登记记录','来源'),
}
_REGISTRATION_LABELS = {'成立时间':'成立日期','注册资本及单位':'注册资本','实缴资本及单位':'实缴资本'}
_REGISTRATION_REFERENCE = re.compile(r'(?:E|I)-[0-9A-Fa-f]{8,20}')
_REFERENCE_SEPARATORS = re.compile(r'[\s\[\],，、；;]+')
_REGISTRATION_ARCHIVE = '合并前的主体工商表\n'
_REGISTRATION_ANNEX_LINK = '各来源的完整工商表及证据编号见[章节证据附件](evidence-annex.html)第2章。'


def prune_repeated_registry_summary(section):
    """Keep unique fields from the secondary registry row and archive its original."""
    heading=_REGISTRATION_HEADING.search(section)
    if not heading:
        return section,[]
    boundary=re.search(r'(?m)^### ',section[heading.end():])
    if not boundary:
        return section,[]
    end=heading.end()+boundary.start()
    table=_OPERATING_TABLE.search(section,heading.end(),end)
    if not table:
        return section,[]
    aliases={'成立时间':'成立日期','注册资本及单位':'注册资本','经营状态':'登记状态'}

    def normalize(value):
        return (unicodedata.normalize('NFKC',value).replace(' ','').replace(',','')
                .replace('万元人民币','万元').replace('万人民币','万元'))

    known={}
    for line in table[0].splitlines()[2:]:
        cells=[cell.strip() for cell in line.strip().strip('|').split('|')]
        if len(cells)==3:
            label=cells[0].strip('* ')
            known.setdefault(aliases.get(label,label),set()).add(normalize(cells[1]))
    row=re.search(r'(?m)^\|[ \t]*\*{0,2}工商登记基本信息\*{0,2}[ \t]*\|(?P<fields>[^|\n]+)\|(?P<note>[^|\n]*)\|[ \t]*$',
                  section[end:])
    if not row:
        return section,[]
    fields=[re.fullmatch(r'\s*\d+\.[ \t]*([^：:]+)[：:](.+?)\s*',part) for part in row['fields'].split('<br>')]
    if not all(fields):
        return section,[]
    remaining=[(part[1],part[2]) for part in fields if normalize(part[2]) not in known.get(aliases.get(part[1],part[1]),set())]
    if len(remaining)==len(fields):
        return section,[]
    if remaining:
        values='<br>'.join(label+'：'+value for label,value in remaining)
        replacement=f"| **工商登记补充字段** | {values} | {row['note'].strip()} |"
    else:
        replacement=''
    start,stop=(end+row.start(),end+row.end())
    if (replacement or section[stop:].startswith('\n|')) and section[:start].endswith('\n\n'):
        replacement='| 核对事项 | 记录 | 来源与口径 |\n| --- | --- | --- |\n'+replacement
        if replacement.endswith('\n'):
            replacement=replacement.rstrip('\n')
    return section[:start]+replacement+section[stop:],['工商登记补充项归并前的表述\n'+row[0]]


def refine_registry_display(section,target,indexed_ids):
    """Make the main registry table distinguish status, legal form and capital."""
    from .company_governance import cited_evidence_ids

    heading=_REGISTRATION_HEADING.search(section)
    if not heading or not target:
        return section,[]
    table=_OPERATING_TABLE.match(section,heading.end()) or _OPERATING_TABLE.search(section,heading.end())
    next_heading=re.search(r'(?m)^### ',section[heading.end():])
    if not table or (next_heading and table.start()>=heading.end()+next_heading.start()):
        return section,[]
    lines=table[0].rstrip().splitlines()
    if lines[0]!='| 字段 | 登记记录 | 来源 |':
        return section,[]
    rows=[[cell.strip() for cell in line.strip('|').split('|')] for line in lines[2:]]
    if any(len(row)!=3 for row in rows) or ['企业全称',target] not in [row[:2] for row in rows]:
        return section,[]
    status=re.compile(r'(?:存续|在营|开业|在册|吊销|注销|撤销|迁出|清算)(?:[（(](?:在营|开业|在册)(?:[、，,](?:在营|开业|在册))*[）)])?')
    explicit_status={v for k,v,note in rows if k=='登记状态' and status.fullmatch(v)
                     and set(cited_evidence_ids(note))&indexed_ids}
    legal_form=r'[^。；;<>]{0,18}(?:有限责任公司|股份有限公司|有限合伙)(?:[（(]上市[）)])?'
    enterprise_types={v for k,v,_ in rows if k=='企业类型'}
    perpetual_term=any(k=='营业期限' and v.endswith(('至无固定期限','至无期限')) for k,v,_ in rows)
    values={}
    for label,value,note in rows:
        form,_,term=value.partition('；')
        if label=='登记状态/类型' and perpetual_term and term=='营业期限至无固定期限' and form in enterprise_types:
            continue
        if label in {'登记状态','登记状态/类型'} and re.fullmatch(legal_form,value):
            label='企业类型'
        if (label=='登记状态' and len(explicit_status)==1
                and next(iter(explicit_status)).startswith(('存续','在营','开业','在册'))
                and re.fullmatch(r'存续[（(](?:隐含于|基于)[^）)<>]+[）)]',value)):
            continue
        normalized=unicodedata.normalize('NFKC',value).replace(' ','')
        if label in {'注册资本','实缴资本'}:
            amount=re.fullmatch(r'([\d,]+(?:\.\d+)?)万元(?:人民币|（源自募集说明书）)?',
                                value.replace(' ',''))
            if amount:
                normalized=amount[1].replace(',','')+'万元'
        slot=values.setdefault((label,normalized),[label,value,[]])
        if note not in slot[2]:
            slot[2].append(note)
    refined='\n'.join(lines[:2]+[f'| {label} | {value} | {"<br>".join(notes)} |'
                                 for label,value,notes in values.values()])
    if refined==table[0].rstrip():
        return section,[]
    return section[:table.start()]+refined+table[0][len(table[0].rstrip()):]+section[table.end():],[table[0].rstrip()]


def consolidate_registration_tables(section,target,indexed_ids):
    """Group registry tables for one entity while retaining variants and their sources."""
    heading=_REGISTRATION_HEADING.search(section)
    if not heading or not target or not indexed_ids:
        return section,[]
    stop=re.search(r'(?m)^### ',section[heading.end():])
    end=heading.end()+stop.start() if stop else len(section)
    body=section[heading.end():end]
    tables=list(_OPERATING_TABLE.finditer(body))
    positions=[]
    registered={}
    archive=[]
    company_codes=set()

    def cells(line):
        return [cell.strip() for cell in line.strip().strip('|').split('|')]

    for index,table in enumerate(tables):
        lines=table[0].strip().splitlines()
        if tuple(cells(lines[0])) not in _REGISTRATION_HEADERS:
            continue
        rows=[cells(line) for line in lines[2:]]
        if any(len(row)!=3 for row in rows):
            continue
        fields={label.strip('* '):value for label,value,_ in rows}
        name=fields.get('企业全称') or fields.get('公司全称')
        code=fields.get('统一社会信用代码','')
        if name!=target or not re.fullmatch(r'[0-9A-Z]{18}',code):
            continue
        company_codes.add(code)
        until=tables[index+1].start() if index+1<len(tables) else len(body)
        cited=re.search(r'(?m)^\s*((?:\[E-[0-9A-F]{12}\])+)[ \t]*$',body[table.end():until])
        cited_ids=set(re.findall(r'E-[0-9A-F]{12}',cited[1])) if cited else set()
        valid_source=bool(cited_ids and cited_ids<=indexed_ids)
        if not valid_source and not all(_REGISTRATION_REFERENCE.search(note) for _,_,note in rows):
            continue
        for label,value,note in rows:
            label=label.strip('* ')
            field=_REGISTRATION_LABELS.get(label,label)
            normalized=re.sub(r'\s+','',unicodedata.normalize('NFKC',value))
            if field=='成立日期':
                date=re.fullmatch(r'(\d{4})[年-](\d{1,2})[月-](\d{1,2})日?',normalized)
                if date:
                    normalized=f'{int(date[1]):04d}-{int(date[2]):02d}-{int(date[3]):02d}'
            options=registered.setdefault(field,{})
            saved=options.setdefault(normalized,[value,[]])
            evidence=note
            if valid_source and not _REGISTRATION_REFERENCE.search(note):
                evidence=(note if note!='-' else '')+' '+cited[1]
            evidence=evidence.strip()
            if evidence and evidence not in saved[1]:
                saved[1].append(evidence)
        positions.append(table.span())
        archive.append(_REGISTRATION_ARCHIVE+table[0].rstrip()+('\n\n'+cited[1] if valid_source else ''))
    if len(positions)<2 or len(company_codes)!=1:
        return section,[]

    combined=['| 字段 | 登记记录 | 来源 |','| --- | --- | --- |']
    for label,values in registered.items():
        for value,notes in values.values():
            explanatory=[note for note in notes
                         if _REFERENCE_SEPARATORS.sub('',_REGISTRATION_REFERENCE.sub('',note))]
            if any(_REGISTRATION_REFERENCE.search(note) for note in explanatory):
                visible=explanatory
            else:
                visible=explanatory+[note for note in notes if note not in explanatory][:2]
            combined.append(f'| {label} | {value} | '+('<br>'.join(visible) or '—')+' |')
    combined='\n'.join(combined)+'\n\n'+_REGISTRATION_ANNEX_LINK+'\n'
    for index,(start,finish) in reversed(list(enumerate(positions))):
        body=body[:start]+(combined if index==0 else '')+body[finish:]
    return section[:heading.end()]+body+section[end:],archive


def replayed_registration_tables(section, archived, target, indexed_ids, capital_approval=None, *, registry_projection=None):
    """Verify that exact, archived registry tables can reproduce the reader table."""
    originals=[value for value in archived if value.startswith(_REGISTRATION_ARCHIVE)]
    if not originals or section.count(_REGISTRATION_ANNEX_LINK)!=1:
        return set()
    stripped=[value.removeprefix(_REGISTRATION_ARCHIVE) for value in originals]
    draft='### 主体工商信息表\n\n'+'\n\n'.join(stripped)
    rebuilt,proof=consolidate_registration_tables(draft,target,indexed_ids)
    refined,_=refine_registry_display(rebuilt,target,indexed_ids)
    from .company_financial_review import align_registration_vote
    updated,_=align_registration_vote(refined,2,capital_approval)
    variants = (rebuilt, refined, updated)
    if registry_projection is not None:
        variants += tuple(registry_projection(text) for text in variants)
    tables = [_OPERATING_TABLE.search(text) for text in variants]
    if proof!=originals or not any(table and section.count(table[0].rstrip())==1 for table in tables):
        return set()
    return {re.sub(r'\s+','',_OPERATING_TABLE.match(old)[0]) for old in stripped}


def merge_annual_operating_comparison(section):
    """Fold an overlapping annual comparison into its preceding sourced table."""
    tables=list(_OPERATING_TABLE.finditer(section))
    if len(tables)<3:
        return section,None
    first,second,following=tables[:3]
    def rows(table):
        return [[cell.strip() for cell in line.strip('|').split('|')] for line in table[0].splitlines()]
    a,b=rows(first),rows(second)
    if a[0][:2]!=['核验维度','关键指标/事实'] or len(a[0])!=6 or b[0][:2]!=['业务/财务维度','关键指标'] or len(b[0])!=8:
        return section,None
    if a[0][3]!='比较数/变动' or b[0][3:]!=['上年同期数值','变动比例 (%)','币种及单位','合并范围/口径说明','备注/原因分析']:
        return section,None
    left_year,right_year=(_ANNUAL_CURRENT.fullmatch(h[2]) for h in (a[0],b[0]))
    if not left_year or not right_year or left_year[1]!=right_year[1]:
        return section,None
    originals=section[second.start():following.start()].rstrip()
    sources=set(_SOURCE_IDS.findall(originals))
    if not sources or not sources <= set(_SOURCE_IDS.findall(section[first.end():second.start()])):
        return section,None
    confirmed={}
    consolidated=False
    for r in a[2:]:
        if len(r)!=6:
            return section,None
        if not r[4].startswith('同上'):
            consolidated=all(word in r[4] for word in ('合并范围','人民币',left_year[1]+'年度'))
        if consolidated and r[1] in _METRICS:
            amount=re.fullmatch(r'([-\d,.]+)\s*元',r[2])
            comparison=_COMPARISON.fullmatch(r[3])
            if amount and comparison:
                confirmed[r[1]]=(amount[1],comparison[1],comparison[2].lstrip('+'))
    repeats=0
    notes=[]
    for r in b[2:]:
        if len(r)!=8 or r[5]!='人民币/元' or r[6]!='合并报表':
            return section,None
        if r[1] in confirmed:
            if tuple(r[2:4])+ (r[4].lstrip('+'),)!=confirmed[r[1]]:
                return section,None
            repeats+=1
            if r[7] and r[7]!='-':
                notes.append(f'- **{_METRICS[r[1]]}**。{r[7]}')
        elif r[1]=='云与软件业务收入':
            if not re.fullmatch(_AMOUNT,r[2]) or not re.fullmatch(r'[+-]?\d+(?:\.\d+)?',r[4]):
                return section,None
            if r[3] in {'未单列','N/A (仅披露同比增减)'}:
                prior='上年同期金额未单列'
            elif re.fullmatch(_AMOUNT,r[3]):
                prior=f'上年同期 {r[3]} 元'
            else:
                return section,None
            notes.append(f'- **{r[1]}**。本期 {r[2]} 元，{prior}，同比 {r[4]}%。{r[7]}')
        else:
            return section,None
    if repeats<2:
        return section,None
    notes='\n'.join(notes)
    remaining=section[second.end():following.start()]
    replacement=f'**{left_year[1]}年度合并经营数据补充**（本期、上年同期和同比见上表）\n\n{notes}'
    return section[:second.start()]+replacement+'\n\n'+remaining.lstrip('\n')+section[following.start():],originals


def merge_bond_cash_flow_tables(section):
    """Consolidate two views of the same annual financing cash-flow rows."""
    detail_header = ['核验维度','具体指标/事项']
    recap_header = ['业务/财务维度','会计期间','币种及单位','合并范围']
    tables = list(_OPERATING_TABLE.finditer(section))
    for position,(first,second) in enumerate(zip(tables,tables[1:])):
        detail,recap = ([[cell.strip() for cell in line.strip('|').split('|')]
                         for line in table[0].splitlines()] for table in (first,second))
        if (detail[0][:2]!=detail_header or detail[0][5:]!=['会计期间与口径说明','数据来源']
                or recap[0][:4]!=recap_header or recap[0][7:]!=['变动原因/备注']
                or any(len(row)!=7 for row in detail)
                or any(len(row)!=8 for row in recap)):
            continue
        periods = [re.fullmatch(r'(20\d{2})年度/年末数值或状态', column) for column in detail[0][2:5]]
        if not all(periods):
            continue
        years = [int(period[1]) for period in periods]
        if years != [years[0],years[0]-1,years[0]-2] or recap[0][4:7]!=[f'关键数值 ({year}年度)' for year in years]:
            continue
        before = section[first.end():second.start()]
        next_start = tables[position+2].start() if position+2<len(tables) else len(section)
        after = section[second.end():next_start]
        if re.search(r'(?m)^#',before) or '发行人合并报表' not in before:
            continue
        sources = _SOURCE_IDS.findall(before)
        if len(set(sources))!=1 or set(_SOURCE_IDS.findall(after))!=set(sources):
            continue
        source = sources[0]
        indicators = ['筹资活动现金流入小计','筹资活动现金流出小计','筹资活动产生的现金流量净额']
        financing = [row for row in detail[2:] if row[1] in indicators]
        if sorted(row[1] for row in financing)!=sorted(indicators) or any(
                row[5]!='合并报表；人民币；经审计' or not re.fullmatch(r'I-[0-9a-f]{16}',row[6],re.I)
                for row in financing):
            continue
        summaries = [row for row in recap[2:] if row[0].strip('*')=='筹资活动现金流']
        if (len(summaries)!=1 or summaries[0][1:3]!=[f'{years[-1]}-{years[0]}年度','人民币，万元']
                or not re.fullmatch(r'发行人（[^（）\n]+）',summaries[0][3])):
            continue
        summary = summaries[0]
        if any(row[1:4]!=summary[1:4] for row in recap[2:]):
            continue
        by_indicator = {row[1]:row for row in financing}
        amounts = [re.fullmatch(rf'净额: ({_AMOUNT})<br>流入: ({_AMOUNT})<br>流出: ({_AMOUNT})',cell) for cell in summary[4:7]]
        if not all(amounts) or any(
                [f'{amount[index]}万元' for amount in amounts]!=by_indicator[name][2:5]
                for name,index in zip(indicators,(2,3,1))):
            continue
        by_indicator[indicators[-1]][5]+='。'+summary[7]
        for row in recap[2:]:
            if row!=summary:
                detail.append([row[0],row[0].strip('*'),*row[4:7],
                               '；'.join(cell for cell in (*row[1:4],row[7]) if cell),source])
        merged='\n'.join('| '+' | '.join(row)+' |' for row in detail)
        return section[:first.start()]+merged+'\n'+before.rstrip()+'\n\n'+after.lstrip('\n')+section[next_start:], [section[first.start():next_start].strip()]
    return section,[]


def replayed_bond_cash_flow_tables(section, archived):
    """Authenticate only paired table text whose exact consolidation is visible."""
    from .company_editorial import compact

    accepted=set()
    for block in archived:
        if not block.startswith('| 核验维度 | 具体指标/事项 |'):
            continue
        rebuilt,proof=merge_bond_cash_flow_tables(block)
        if proof and rebuilt.strip() in section:
            accepted.update(compact(table[0]) for table in _OPERATING_TABLE.finditer(block))
    return accepted


def shorten_bond_operating_comparison(section):
    """Keep one copy of identical annual values and retain the distinct quarter."""
    tables=list(_OPERATING_TABLE.finditer(section))
    for index,later in enumerate(tables):
        rows=[[cell.strip() for cell in line.strip('|').split('|')] for line in later[0].splitlines()]
        if index==0 or any(len(row)!=7 for row in rows):
            continue
        header=rows[0]
        if header[:2]!=['核验维度','具体指标/事项'] or header[6]!='口径与备注':
            continue
        quarter=re.fullmatch(r'(20\d{2})年1-3月',header[2])
        if not quarter:
            continue
        years=[int(quarter[1])-offset for offset in (1,2,3)]
        if header[3:6]!=[f'{year}年度' for year in years]:
            continue
        data={row[1]:row for row in rows[2:]}
        if len(data)!=len(rows)-2:
            continue
        if (data.get('货币单位',['']*7)[2:6]!=['人民币万元']*4
                or data.get('报表类型',['']*7)[2:6]!=['合并财务报表']*4):
            continue
        after=section[later.end():(tables[index+1].start() if index+1<len(tables) else len(section))]
        for earlier_index in range(index-1,-1,-1):
            earlier=tables[earlier_index]
            if re.search(r'(?m)^#',section[earlier.end():later.start()]):
                break
            detail=[[cell.strip() for cell in line.strip('|').split('|')] for line in earlier[0].splitlines()]
            if (any(len(row)!=7 for row in detail) or detail[0][:2]!=['核验维度','具体指标/事项']
                    or detail[0][2:5]!=[f'{year}年度/年末数值或状态' for year in years]):
                continue
            metrics={row[1]:row for row in detail[2:]}
            revenue=metrics.get('营业收入')
            cash=metrics.get('经营活动现金流')
            if not revenue or not cash or revenue[6]!=cash[6] or not _SOURCE_IDS.fullmatch(revenue[6]):
                continue
            source=revenue[6]
            scope_note=section[earlier.end():tables[earlier_index+1].start()]
            scopes=[row[5] for row in (revenue,cash)]
            if source not in after or any(
                    '人民币，万元' not in scope or '发行人' not in scope or re.search(r'单体|母公司口径',scope)
                    or ('合并报表' not in scope and not ('发行人合并报表' in scope_note and source in scope_note))
                    for scope in scopes):
                continue
            annual_cash=[re.fullmatch(rf'净额: ({_AMOUNT})<br>流入: {_AMOUNT}<br>流出: {_AMOUNT}',cell)
                         for cell in cash[2:5]]
            if not all(annual_cash):
                continue
            comparisons=(('营业总收入',revenue[2:5]),('经营活动产生的现金流量净额',[m[1] for m in annual_cash]))
            if any(key not in data or data[key][3:6]!=amounts for key,amounts in comparisons):
                continue
            for key,_ in comparisons:
                data[key][3:6]=['见上表']*3
            notes=[]
            display=rows[:2]
            for row in rows[2:]:
                label=row[1]
                if label in {'报告期覆盖','货币单位','报表类型'}:
                    values=list(dict.fromkeys(row[2:6]))
                    summary=values[0] if len(values)==1 else '；'.join(
                        value if value.startswith(period) else f'{period} {value}'
                        for period,value in zip(header[2:6],row[2:6]))
                    notes.append(f'- **{label}**。{summary}。{row[6].replace("<br>","；")}')
                    continue
                if len(row[6])>75:
                    notes.append(f'- **{label}**。{row[6].replace("<br>","；")}')
                    row[6]='见表后说明'
                display.append(row)
            table='\n'.join('| '+' | '.join(row[1:])+' |' for row in display)
            lead=(f'**{quarter[1]}年一季度与历年经营补充数据**（合并口径，人民币万元）。'
                  f'标为“见上表”的营业收入及经营活动现金流净额见前面的历期财务表。{source}')
            footnotes='\n'.join(['**经营补充表口径说明**',*notes])
            return (section[:later.start()]+lead+'\n\n'+table+'\n\n'+footnotes+'\n'
                    +section[later.end():]),[later[0].strip()]
    return section,[]


def replayed_bond_operating_tables(section, archived):
    from .company_editorial import compact

    narrowed=re.search(r'(?m)^\*\*20\d{2}年一季度与历年经营补充数据\*\*[^\n]*\n\n'
                       r'\|[^\n]+\n(?:\|[^\n]+\n)+\n\*\*经营补充表口径说明\*\*\n'
                       r'(?:- \*\*[^\n]+\n)+',section)
    if not narrowed:
        return set()
    for block in archived:
        if not block.startswith('| 核验维度 | 具体指标/事项 |'):
            continue
        restored=section[:narrowed.start()]+block+'\n'+section[narrowed.end():]
        rebuilt,prior=shorten_bond_operating_comparison(restored)
        if prior==[block] and rebuilt==section:
            return {compact(block)}
    return set()


def verified_bond_cash_flow_finding(audited, reader_section, table_proofs):
    from .company_editorial import compact

    table=_OPERATING_TABLE.match(audited)
    if not table or compact(table[0]) not in table_proofs:
        return False
    # The editor may have approved a table and its explanatory paragraph together.
    return compact(audited[table.end():]) in reader_section


def merge_annual_operating_prose(section):
    first=list(_FIRST_DETAIL.finditer(section))
    second=list(_SECOND_DETAIL.finditer(section))
    if len(first)!=1 or len(second)!=1:
        return section,[]
    left,right=first[0],second[0]
    a,b=left.groupdict(),right.groupdict()
    between=section[left.end():right.start()]
    if left.end()>right.start() or len(between)>800 or re.search(r'(?m)^\s*(?:#|\|)',between):
        return section,[]
    if any(a[key]!=b[key] for key in a.keys() & b.keys()) or int(b['prior_year'])!=int(a['year'])-1:
        return section,[]
    text=right[0].replace(f"其中主营业务收入{b['main']}元，",
                          f"其中主营业务收入{b['main']}元，主营业务成本{a['main_cost']}元，",1)
    license_income=f"许可销售及技术服务收入为{b['license']}元"
    text=text.replace(license_income,f"{license_income}，在所列商品类型中最高",1)
    prefix=section[:left.start()]
    archive=[left[0],right[0]]
    # A third paragraph may add cost for the same products and regions.
    # Move it only when it shares the source and every overlapping amount.
    extra=list(_COST_DETAIL.finditer(prefix))
    if len(extra)==1:
        original=extra[0]
        values=original.groupdict()
        crossing=prefix[original.end():]
        mappings=[(license_income,'license_cost'),
                  (f"金融服务收入{b['finance']}元",'finance_cost'),
                  (f"{b['goods_label']}{b['goods']}元",'goods_cost'),
                  (f"中国境内收入{b['domestic']}元",'domestic_cost'),
                  (f"中国境外收入{b['overseas']}元",'overseas_cost')]
        if (len(crossing)<=1200 and not re.search(r'(?m)^\s*(?:#|\|)',crossing)
                and all(values[key]==b[key] for key in values.keys() & b.keys())
                and all(text.count(label)==1 for label,_ in mappings)):
            for label,key in mappings:
                text=text.replace(label,f"{label}（成本{values[key]}元）",1)
            archive.insert(0,original[0])
            prefix=prefix[:original.start()]+crossing.lstrip('\n')
    return prefix+between.lstrip('\n')+text+section[right.end():],archive


def separate_interim_cash_flow_heading(section):
    interim=re.compile(r'(?m)^#### 20\d{2}年上半年合并现金流（人民币元）[ \t]*$')
    annual=re.compile(r'(?m)^\|\s*核验维度\s*\|\s*具体指标/事项\s*\|\s*20\d{2}年度/年末数值或状态\s*\|')
    boundary=re.compile(r'(?m)^#{1,6} ')
    for heading in reversed(list(interim.finditer(section))):
        following=boundary.search(section,heading.end())
        end=following.start() if following else len(section)
        table=annual.search(section,heading.end(),end)
        if table:
            section=section[:table.start()]+'#### 历期财务及经营数据\n\n'+section[table.start():]
    return section


def restore_annual_expense_amounts(section,target,sources):
    """Fill a truncated expense only beside a matching printed expense and citation."""
    from .company_evidence import document_pages
    from .company_financial_statements import annual_expense_statements
    from .company_governance import get
    from .company_risk_register import source_anchor

    labels=r'销售费用|管理费用|研发费用|财务费用'
    truncated=re.compile(
        rf'(?:年报显示|年报披露)(?P<year>20\d{{2}})年度(?P<anchor>{labels})合计(?P<known>{_AMOUNT})元，'
        rf'(?P<missing>{labels})合计(?P<prefix>\d{{1,3}}(?:,\d{{3}})+),[xX]{{2,}}元'
        r'(?:（注：原文截断，仅引用可见部分或概括）)?')
    archived=[]
    by_evidence=None
    statements={}
    blocks=re.split(r'(\n[ \t]*\n+)',section)
    for index,block in enumerate(blocks):
        if block.lstrip().startswith(('#','|','据原文披露','>','!','```')) or re.search(r'母公司|单体',block):
            continue
        matches=list(truncated.finditer(block))
        if len(matches)!=1:
            continue
        match=matches[0]
        cited={ref[1:-1] for ref in _SOURCE_IDS.findall(block)}
        if not cited:
            continue
        if by_evidence is None:
            by_evidence={}
            for source in sources:
                if (get(source,'source_metadata',{}) or {}).get('entity_validation') in {
                        'rejected','ambiguous','related_entity_context'}:
                    continue
                base=source_anchor(source,{})
                if base:
                    by_evidence.setdefault(base['evidence_id'],[]).append(source)
        for eid in cited-statements.keys():
            statements[eid]=[item for source in by_evidence.get(eid,[])
                             for item in annual_expense_statements(document_pages(source),target)]
        supported={(values[match['missing']],page) for eid in cited
                   for year,page,values in statements.get(eid,[])
                   if str(year)==match['year'] and values.get(match['anchor'])==match['known']
                   and match['missing'] in values}
        if len(supported)!=1:
            continue
        amount,page=supported.pop()
        if not re.fullmatch(re.escape(match['prefix'])+r',\d{3}',amount):
            continue
        replacement=(f"年报合并利润表（PDF 第 {page} 页）列示，{match['year']}年度"
                     f"{match['anchor']}合计{match['known']}元，{match['missing']}合计{amount}元")
        archived.append(block)
        blocks[index]=block[:match.start()]+replacement+block[match.end():]
    return ''.join(blocks),archived


def preview_share_payment_corrections(section, target, sources, records, findings):
    """Project exact grid corrections into a draft without approving old prose."""
    from .company_share_payments import correct_share_payment_findings

    chapter_findings=[f for f in findings if f.get('chapter')==8
                      and f.get('content_role','body')=='body' and section.count(reader_text(f['text']))==1]
    rows=[r for r in records if r.get('decision',{}).get('status')=='use' and r['decision'].get('chapter')==8]
    if not chapter_findings or not rows:
        return section,[]
    revised=correct_share_payment_findings(chapter_findings,rows,sources,target)
    archive=[]
    for old,new in zip(chapter_findings,revised):
        if old==new:
            continue
        before=reader_text(old['text'])
        after=reader_text(new['text'])
        if section.count(before)!=1:
            continue
        section=section.replace(before,'> '+SHARE_PAYMENT_REVIEW_PENDING+'\n\n'+after,1)
        archive.append(before)
    return section,archive


def preview_interim_cash_flows(section, target, sources, records):
    from unicodedata import normalize

    from .company_evidence import document_pages, source_body
    from .company_financial_review import interim_group_cash_flows
    from .company_governance import get
    from .company_source_review import evidence_id

    gap = _INTERIM_CASH_FLOW_GAP
    if gap not in section:
        return section, []

    source_by_id = {str(get(source, 'id')): source for source in sources}
    admitted = {row['information_id'].lower(): row for row in records
                if row.get('information_id') and row.get('decision', {}).get('status') == 'use'
                and row.get('context', {}).get('scope') in {'group', 'target'}}
    lines = section.splitlines(keepends=True)
    archive = []
    tables_after = {}
    for index, line in enumerate(lines):
        if not line.startswith('|') or gap not in line:
            continue
        cells = line.strip().strip('|').split('|')
        if len(cells) < 6:
            continue
        kind, period, issuer, unit = (normalize('NFKC', cell.strip().strip('*')) for cell in cells[:4])
        year = re.fullmatch(r'(20\d{2})年(?:半年度|上半年)', period)
        if (kind != '整体经营业绩' or not year or issuer != normalize('NFKC', target) + '(本集团)'
                or unit != '人民币,元' or sum(cell.strip() == gap for cell in cells) != 1):
            continue
        cited = set(re.findall(r'\bI-[0-9a-f]{16}\b', line, re.I))
        supported = set()
        for reference in cited:
            record = admitted.get(reference.lower(), {})
            for original in record.get('provenance', []):
                offset = original.get('original_offset')
                if type(offset) is not int or offset < 0 or original.get('native_quote') != record.get('text'):
                    continue
                source = source_by_id.get(str(original.get('source_id')))
                if not source:
                    continue
                title = re.sub(r'\s+', '', normalize('NFKC', str(get(source, 'title') or '')))
                expected = re.sub(r'\s+', '', normalize('NFKC', f'{target}{year[1]}年半年度报告'))
                body, origin = source_body(source)
                quote = record.get('text')
                if (title != expected or origin == 'discovery_summary' or not quote
                        or body[offset:offset + len(quote)] != quote):
                    continue
                supported.update((evidence_id(source), first, last, amounts)
                                 for first, last, amounts in interim_group_cash_flows(document_pages(source), int(year[1])))
        if len(supported) != 1:
            continue
        eid, first, last, amounts = supported.pop()
        page = str(first) if first == last else f'{first}–{last}'
        label=f'{year[1]}年上半年合并现金流'
        values={name:(current,prior) for name,current,prior in amounts}
        table=(
            f'#### {label}（人民币元）\n\n'
            f'| 项目 | {year[1]}年上半年 | {int(year[1])-1}年上半年 |\n'
            '| --- | --- | --- |\n'
            + ''.join(f'| {name}活动净额 | {values[name][0]} | {values[name][1]} |\n'
                      for name in ('经营','投资','筹资'))
            + f'\n来源：合并现金流量表（PDF 第 {page} 页）[{eid}]\n')
        end=index+1
        while end<len(lines) and lines[end].startswith('|'):
            end+=1
        tables_after.setdefault(end, []).append((table, eid))
        lines[index] = line.replace(gap, f'见下方“{label}”表。[{eid}]',1)
        archive.append(line.rstrip('\r\n'))
    if not archive:
        return section, []
    for end, tables in sorted(tables_after.items(), reverse=True):
        if len(tables) == 1:
            updated_tail, removed = _refresh_interim_cash_flow_note(''.join(lines[end:]), tables[0][1])
            if removed:
                lines[end:] = updated_tail.splitlines(keepends=True)
                archive.append(removed)
        lines[end:end] = ['\n' + '\n'.join(table for table, _ in tables) + '\n']
    lines[1:1] = [f'\n> {INTERIM_CASH_FLOW_REVIEW_PENDING}\n']
    return re.sub(r'\n{3,}', '\n\n', ''.join(lines)), archive


def _refresh_interim_cash_flow_note(text, evidence_id):
    """Keep the segment limitation in the notes adjacent to a verified group table."""
    notes = re.match(r'\s*\*\*说明[：:]\*\*[^\S\n]*\n(?:[ \t]*\d+\. [^\n]+\n?)+', text)
    if not notes:
        return text, ''
    stale = re.search(
        r'(?m)^(\d+\. )\*\*现金流缺失\*\*[：:][^\n]*未包含现金流量表的具体数值'
        r'[^\n]*无法核验各业务板块对应的经营性现金流情况。[ \t]*$', notes[0])
    if not stale:
        return text, ''
    replacement = (stale[1] + '**现金流口径**：上表为合并口径。'
                   f'该表未按业务板块列示经营活动现金流。[{evidence_id}]')
    return text[:stale.start()] + replacement + text[stale.end():], stale[0]


def replayed_interim_cash_flow_lines(section, archived, checks, target):
    """Reproduce only the previously archived corrections to a verified table."""
    current_lines=set(section.splitlines())
    updates={}
    for before in archived:
        if '\n' in before:
            continue
        matches=set()
        for check in checks:
            if check['status']!='passed':
                continue
            year,sid=check['year'],check['source']
            if _INTERIM_CASH_FLOW_GAP in before and before.startswith('|'):
                raw_cells=[cell.strip() for cell in before.strip('|').split('|')]
                cells=[unicodedata.normalize('NFKC',cell) for cell in raw_cells[:4]]
                if (len(raw_cells)<6 or cells[0].strip('*')!='整体经营业绩'
                        or cells[1] not in (f'{year}年半年度',f'{year}年上半年')
                        or cells[2]!=unicodedata.normalize('NFKC',target)+'(本集团)'
                        or cells[3]!='人民币,元'
                        or raw_cells.count(_INTERIM_CASH_FLOW_GAP)!=1):
                    continue
                after=before.replace(_INTERIM_CASH_FLOW_GAP,f'见下方“{year}年上半年合并现金流”表。[{sid}]',1)
            else:
                after,old=_refresh_interim_cash_flow_note('**说明：**\n'+before,sid)
                if old!=before:
                    continue
                after=after.split('\n',1)[1]
            if after in current_lines:
                matches.add(after)
        if len(matches)==1:
            updates[before]=matches.pop()
    return updates


def _people_practice_repeat(text, target):
    pattern = re.compile(r'(?P<intro>' + re.escape(target) + r'在(?P<year>20\d{2})年[^。\n]+。)'
                         r'具体实践包括[：:](?P<details>[^\n]+)(?=\n\n|$)')
    return pattern.match(text)


def _people_practice_shortcut(before, repeated):
    return repeated['intro'] + '活动安排及参与规模见本节前述披露。' + before[repeated.end():]


def merge_repeated_people_practices(section, target, findings):
    """Condense a repeated list of activities only when every clause already appears above."""
    from company_chapters import chapter
    from .company_editorial import compact

    heading = '### ' + chapter(8)['sections'][0] + '\n'
    prefix, marker, rest = section.partition(heading)
    if not marker:
        return section, []
    next_heading = re.search(r'(?m)^### ', rest)
    end = next_heading.start() if next_heading else len(rest)
    subsection, tail = rest[:end], rest[end:]
    archive = []

    def clauses(text, year):
        parts = re.split(r'[，。；;]|(?<!\d),|,(?!\d)', compact(_SOURCE_IDS.sub('', text)))
        parts = [re.sub(r'^(?:' + year + r'年)?(?:公司)?', '', part) for part in parts]
        return [re.sub(r'(举办|组织)了', r'\1', part) for part in parts if part and part not in {'同时','同年'}]

    def already_supported(paragraph, next_block, repeated):
        year = repeated['year']
        if set(re.findall(r'(20\d{2})年', paragraph)) != {year}:
            return False
        citation_block = _SOURCE_IDS.search(next_block) and not _SOURCE_IDS.sub('', next_block).strip()
        if not (_SOURCE_IDS.search(paragraph) or citation_block):
            return False
        remaining = iter(clauses(paragraph, year))
        return all(any(prior == part for prior in remaining) for part in clauses(repeated['details'], year))

    for finding in findings:
        if finding.get('chapter') != 8 or finding.get('content_role','body') != 'body':
            continue
        before = reader_text(finding['text'])
        repeated = _people_practice_repeat(before,target)
        if not repeated or subsection.count(before) != 1 or not re.search(r'\d', repeated['details']):
            continue
        start = subsection.index(before)
        earlier = subsection[:start].split('\n\n')
        if not any(already_supported(paragraph, next_block, repeated)
                   for paragraph, next_block in zip(earlier, earlier[1:])):
            continue
        end_of_finding = start + len(before)
        citation = _SOURCE_LINE.match(subsection, end_of_finding)
        archive.append(subsection[start:citation.end() if citation else end_of_finding])
        after = _people_practice_shortcut(before,repeated)
        subsection = subsection[:start] + after + subsection[end_of_finding:]
    return prefix + marker + subsection + tail, archive


def verified_people_practice_merge(section, target, finding, archived):
    """Re-run the precise deduplication against the actual reader text."""
    from .company_editorial import compact

    if finding.get('chapter')!=8 or not archived:
        return False
    before=reader_text(finding['text'])
    repeated=_people_practice_repeat(before,target)
    if not repeated:
        return False
    after=_people_practice_shortcut(before,repeated)
    if section.count(after)!=1:
        return False
    restored=section.replace(after,before,1)
    reproduced,archive=merge_repeated_people_practices(restored,target,[finding])
    return reproduced==section and len(archive)==1 and compact(archive[0]) in archived


def retain_verified_excerpts(archived, chapter, findings, sources, indexed_ids):
    """Keep verbatim editorial excerpts when assembly summarized or reformatted them."""
    from .company_corpus import PLATFORM_PROVIDERS
    from .company_editorial import compact
    from .company_evidence import document_pages, source_body
    from .company_governance import get
    from .company_source_review import evidence_id

    excerpts=[]
    for finding in findings:
        if finding['chapter']!=chapter:
            continue
        original=str(finding['text']).strip()
        quote=_EXCERPT.fullmatch(original)
        ids=tuple(dict.fromkeys(str(sid).upper() for sid in finding.get('evidence_ids',())))
        if quote and ids and set(ids)<=indexed_ids:
            excerpts.append((original,compact(original.split('「',1)[1].rsplit('」',1)[0]),ids))
    if not excerpts:
        return []

    needs={sid for _,_,ids in excerpts for sid in ids}
    originals={}
    for source in sources:
        sid=evidence_id(source)
        if sid not in needs:
            continue
        body,origin=source_body(source)
        pages=document_pages(source)
        meta=get(source,'source_metadata',{}) or {}
        if origin!='discovery_summary' and pages:
            originals[sid]=[compact(page['text']) for page in pages]
        elif (origin=='retrieved_content' and str(get(source,'url') or '').startswith('structured://')
              and meta.get('provider') in PLATFORM_PROVIDERS and meta.get('query_status')=='success'
              and meta.get('entity_validation')=='verified' and meta.get('evidence_scope')=='target_direct'
              and str(meta.get('content_kind') or '').startswith('structured_data')):
            originals[sid]=[compact(body)]

    prior=[compact(value) for value in archived]
    restored=[]
    for original,excerpt,ids in excerpts:
        if any(compact(original) in item and all(sid in item for sid in ids) for item in prior):
            continue
        if not all(any(excerpt in page for page in originals.get(sid,())) for sid in ids):
            continue
        quote=original[:original.rindex('」')+1]+' '+''.join(f'[{sid}]' for sid in ids)
        prior.append(compact(quote))
        restored.append(quote)
    return restored


def reading_projection(report,*,target='',sources=(),records=(),findings=(),save_svg=None,as_of=''):
    """Keep evidence in the appendix and consolidate exact financial overlaps."""
    chapters=[]; archive={}
    projected_sources={1:set(),2:set(),3:set(),4:set(),5:set(),6:set(),7:set(),8:set(),10:set(),12:set()}
    indexed_ids=set(re.findall(r'(?m)^\|\s*(E-[0-9A-F]{12})\s*\|',report,re.I))
    transition=()
    cancellations=()
    if target and sources and indexed_ids:
        from .company_management import restricted_share_cancellations, supervisory_transition
        transition=supervisory_transition(sources,target,indexed_ids,as_of=as_of)
        if any(phrase in report for phrase in ('分别决定回购注销','正式决定回购注销','决定回购注销相应限制性股票')):
            cancellations=restricted_share_cancellations(sources,target,indexed_ids,as_of=as_of)
    grant_reference=None
    vesting_reference=None
    report_sections=_CHAPTER.split(report)
    case_section=next((text for text in report_sections if re.match(r'^##\s*9[.、．]',text)),'')
    source_section=next((text for text in report_sections if re.match(r'^##\s*13[.、．]',text)),'')
    people_section=next((text for text in report_sections if re.match(r'^##\s*8[.、．]',text)),'')
    governance_section=next((text for text in report_sections if re.match(r'^##\s*4[.、．]',text)),'')
    delivered_governance=''
    for section in report_sections:
        heading=re.match(r'^##\s*(\d{1,2})[.、．]',section)
        if not heading or int(heading[1])==13:
            chapters.append(section)
            continue
        number=int(heading[1])
        blocks=[]
        removed=[]
        if number in {4,7,8} and cancellations:
            from .company_management import align_restricted_share_cancellations
            before=set(_SOURCE_IDS.findall(section))
            section,previous_cancellations=align_restricted_share_cancellations(section,cancellations)
            blocks.extend(previous_cancellations)
            projected_sources[number].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number in {2,4,7}:
            from .company_management import qualify_governance_inferences
            section,overstated=qualify_governance_inferences(section,number)
            blocks.extend(overstated)
        if number==2:
            section,registry_tables=consolidate_registration_tables(section,target,indexed_ids)
            blocks.extend(registry_tables)
            section,prior_registry=refine_registry_display(section,target,indexed_ids)
            blocks.extend(prior_registry)
            section,repeated_registry=prune_repeated_registry_summary(section)
            blocks.extend(repeated_registry)
            if target and sources and indexed_ids:
                from .company_financial_review import align_registration_vote, registration_capital_approval
                from .company_governance_resolution import (
                    project_annual_holder_relationship_recap, project_annual_ranked_holders,
                    project_board_committee_activity, project_interim_holder_disclosure,
                    project_related_notice_signature, project_related_party_control_roles,
                    project_interim_treasury_share_balance, project_related_investee_scopes,
                    project_group_holding_examples, project_related_approval_issuer_scope,
                    project_related_trade_execution, project_subsidiary_holding_columns,
                )
                from .company_management import align_control_holder_date_label
                from .company_pledge_disclosure import project_pledge_disclosures
                from .company_registration_capital import project_primary_capital
                from .company_research_completeness import align_appointment_prose
                before=set(_SOURCE_IDS.findall(section))
                section,prior_holder_dates=align_control_holder_date_label(section,target,sources,indexed_ids)
                blocks.extend(prior_holder_dates)
                section,prior_appointments=align_appointment_prose(section,sources,target,indexed_ids)
                blocks.extend(prior_appointments)
                if section.count('| 注册资本 |') > 1:
                    section,prior_capital=align_registration_vote(
                        section,2,registration_capital_approval(sources,target,indexed_ids,as_of))
                    blocks.extend(prior_capital)
                section,primary_capital=project_primary_capital(section,target,sources,as_of,index=indexed_ids)
                blocks.extend(primary_capital)
                section,prior_pledge=project_pledge_disclosures(section,target,sources,as_of,index=indexed_ids)
                blocks.extend(prior_pledge)
                section=project_subsidiary_holding_columns(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_group_holding_examples(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_related_approval_issuer_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_interim_holder_disclosure(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_annual_ranked_holders(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_board_committee_activity(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_annual_holder_relationship_recap(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_interim_treasury_share_balance(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_related_notice_signature(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_related_party_control_roles(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_related_investee_scopes(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_related_trade_execution(section,2,target,sources,as_of,indexed_ids=indexed_ids)
                projected_sources[2].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number==4 and target and sources:
            from .company_management import first_vesting_reference, grant_event_reference
            grant_reference=grant_event_reference(section,sources,target)
            vesting_reference=first_vesting_reference(section,target,sources,indexed_ids)
        if number in {2,4,7} and any(transition):
            from .company_management import align_supervisory_transition
            before=set(_SOURCE_IDS.findall(section))
            section,historical=align_supervisory_transition(section,number,transition)
            blocks.extend(historical)
            projected_sources[number].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number==2 and target and sources and indexed_ids:
            from .company_governance_resolution import project_committee_design_and_activity
            before=set(_SOURCE_IDS.findall(section))
            section=project_committee_design_and_activity(section,target,sources,as_of,indexed_ids=indexed_ids)
            projected_sources[2].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number==10:
            from .company_financial_review import qualify_financing_inferences
            section,prior_inferences=qualify_financing_inferences(section)
            blocks.extend(prior_inferences)
        if number==6:
            from .company_financial_review import (align_customer_concentration_periods, align_operating_cash_drivers,
                                                   project_annual_operating_cash_pressure, qualify_operating_cash_flow)
            from .company_governance_resolution import project_prior_related_trade_direction
            section,prior_cash_flow=qualify_operating_cash_flow(section)
            blocks.extend(prior_cash_flow)
            if target and sources and indexed_ids:
                before=set(_SOURCE_IDS.findall(section))
                section=project_prior_related_trade_direction(section,target,sources,as_of,indexed_ids=indexed_ids)
                section,prior_concentration=align_customer_concentration_periods(section,sources,target,indexed_ids)
                blocks.extend(prior_concentration)
                section,prior_drivers=align_operating_cash_drivers(section,6,sources,target,indexed_ids)
                blocks.extend(prior_drivers)
                section=project_annual_operating_cash_pressure(section,target,sources,as_of,indexed_ids=indexed_ids)
                projected_sources[6].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number==3 and target and sources:
            from .company_financial_review import (align_registration_vote, qualify_historical_bond_plan,
                                                   registration_capital_approval)
            from .company_history import (align_history_issuer_scope, project_capital_distribution_timing,
                                          project_dated_contingencies, project_early_registration_history, project_growth_cost_comparison,
                                          project_history_charter_disputes, project_history_consolidation_scope, project_history_registration_ledger,
                                          project_history_listing_progress, project_history_rename_timing, project_history_subsidy,
                                          supplement_comparable_annual_history)
            from .company_management import align_history_governance_dates, complete_president_handover_summary
            section,previous_dates=align_history_governance_dates(section,sources,target)
            blocks.extend(previous_dates)
            section,previous_recaps=complete_president_handover_summary(section,sources,target,number)
            blocks.extend(previous_recaps)
            before=set(_SOURCE_IDS.findall(section))
            section=project_early_registration_history(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_capital_distribution_timing(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_growth_cost_comparison(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_history_subsidy(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_history_rename_timing(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_history_registration_ledger(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_history_consolidation_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section, previous_bond_plan = qualify_historical_bond_plan(section, sources, target, indexed_ids)
            from .company_financial_review import project_historical_bond_completion
            section=project_historical_bond_completion(section,target,sources,as_of,indexed_ids=indexed_ids)
            blocks.extend(previous_bond_plan)
            from .company_growth_review import project_historical_business_disclosures, project_operating_history_originals
            section=project_historical_business_disclosures(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_operating_history_originals(section,target,sources,as_of,indexed_ids=indexed_ids)
            section,previous_scope=align_history_issuer_scope(section,sources,target,indexed_ids,case_section)
            blocks.extend(previous_scope)
            section=project_dated_contingencies(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_history_charter_disputes(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_history_listing_progress(section,target,sources,as_of,indexed_ids=indexed_ids)
            if '回购注销后变更为' in section:
                section,previous_capital=align_registration_vote(
                    section,3,registration_capital_approval(sources,target,indexed_ids,as_of))
                blocks.extend(previous_capital)
            section=supplement_comparable_annual_history(section,target,sources,indexed_ids,as_of)
            from .company_history import project_parent_annual_history
            section=project_parent_annual_history(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_commitments import show_commitment_comparatives
            from .company_pledge_disclosure import qualify_historical_pledge_dates
            section=show_commitment_comparatives(section,target,sources,indexed_ids,as_of)
            section=qualify_historical_pledge_dates(section,target,sources,as_of,index=indexed_ids)
            from .company_growth_review import align_growth_disclosures
            section=align_growth_disclosures(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_historical_risks import project_historical_risk_evidence, project_personnel_penalty_scope
            section=project_historical_risk_evidence({3:section},target,sources,as_of,indexed_ids=indexed_ids)[3]
            section=project_personnel_penalty_scope(section,3,target,sources,as_of,indexed_ids=indexed_ids)
            projected_sources[3]={token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before}
        if number==4 and target and sources and indexed_ids:
            from .company_historical_risks import project_historical_risk_evidence
            section=project_historical_risk_evidence({4:section},target,sources,as_of,indexed_ids=indexed_ids)[4]
            from .company_interim_governance import (
                project_audit_charter_vote, project_budget_governance_scope, project_interim_governance,
                project_related_vote_threshold,
            )
            section=project_interim_governance(section,target,sources,as_of,indexed_ids=indexed_ids,
                                               people_section=people_section)
            before=set(_SOURCE_IDS.findall(section))
            section=project_audit_charter_vote(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_related_vote_threshold(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_budget_governance_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_growth_review import align_historical_staffing
            from .company_management_role_changes import project_historical_board_snapshot
            section=align_historical_staffing(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_historical_board_snapshot(section,target,sources,as_of,indexed_ids=indexed_ids)
            projected_sources.setdefault(number,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number in (3,4,8) and target and sources and indexed_ids:
            from .company_employee_plan import (consolidate_staff_grant_recap, consolidate_staff_plan_recap,
                                                project_employee_plan)
            before=set(_SOURCE_IDS.findall(section))
            section=project_employee_plan(section,number,target,sources,as_of,indexed_ids=indexed_ids)
            if number == 8:
                section, grant_recaps = consolidate_staff_grant_recap(
                    section, target, sources, as_of, indexed_ids=indexed_ids)
                blocks.extend(grant_recaps)
                section, plan_recaps = consolidate_staff_plan_recap(
                    section, target, sources, as_of, indexed_ids=indexed_ids)
                blocks.extend(plan_recaps)
            projected_sources.setdefault(number,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number in (4,5) and target and sources and indexed_ids:
            from .company_interim_governance import project_dividend_charter_vote
            from .company_people import project_research_team_comparatives
            from .company_reputation_employees import project_composite_reputation_sources
            before=set(_SOURCE_IDS.findall(section))
            section=project_dividend_charter_vote(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_research_team_comparatives(section,target,sources,as_of,indexed_ids=indexed_ids)
            if number==5:
                section=project_composite_reputation_sources(section,target,sources,as_of,indexed_ids=indexed_ids)
            projected_sources.setdefault(number,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number==5 and target and sources and indexed_ids:
            from .company_management import reference_grant_events
            from .company_reputation import (align_employee_feedback, consolidate_research_certification,
                                             project_annual_rankings, project_interim_customer_scope,
                                             project_overseas_service_scope)
            before=set(_SOURCE_IDS.findall(section))
            section,prior_research=consolidate_research_certification(section,target,sources,indexed_ids)
            blocks.extend(prior_research)
            section=project_annual_rankings(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_overseas_service_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_interim_customer_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_reputation_ai import project_esg_software_engineering, project_issuer_ai_disclosures
            section=project_issuer_ai_disclosures(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_esg_software_engineering(section,target,sources,as_of,indexed_ids=indexed_ids)
            section,previous_feedback=align_employee_feedback(section,target,sources,indexed_ids,people_section=people_section)
            blocks.extend(previous_feedback)
            from .company_reputation_employees import project_employee_context
            section=project_employee_context(section,target,sources,as_of,indexed_ids=indexed_ids)
            section,previous_grants=reference_grant_events(section,grant_reference)
            blocks.extend(previous_grants)
            projected_sources[5]={token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before}
        if number==7 and target and sources:
            from .company_management import (align_control_holder_snapshot, align_management_roster_scope, align_president_handover,
                                             complete_president_handover_summary, reference_governance_warnings)
            from .company_people import reference_employee_survey
            section,previous_roles=align_president_handover(section,sources,target,save_svg=save_svg)
            blocks.extend(previous_roles)
            section,previous_recaps=complete_president_handover_summary(section,sources,target,number)
            blocks.extend(previous_recaps)
            section,previous_roster=align_management_roster_scope(section,sources,target,indexed_ids)
            blocks.extend(previous_roster)
            from .company_management_role_changes import (
                project_annual_roster_and_awards, project_annual_roster_changes, project_board_election_timeline, project_executive_bio_table,
                project_interim_board_scope, project_media_tenure_conflict,
                project_interim_roster_changes)
            before=set(_SOURCE_IDS.findall(section))
            section=project_annual_roster_changes(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_annual_roster_and_awards(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_interim_roster_changes(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_board_election_timeline(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_board_credit import project_board_credit
            section=project_board_credit(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_interim_board_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_interim_governance import (project_adopted_director_rules, project_control_risk_sources,
                                                     project_associated_governance_scope, project_board_decision_scope,
                                                     project_chapter7_management_summary,
                                                     project_employee_governance_scope, project_management_esg_scope)
            from .company_pledge_disclosure import project_governance_pledge_notice
            section=project_adopted_director_rules(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_governance_pledge_notice(section,target,sources,as_of,index=indexed_ids)
            section=project_management_esg_scope(section,target,sources,as_of,indexed_ids=indexed_ids,
                                                 people_section=people_section)
            from .company_governance_resolution import project_historical_director_proposal, project_related_investee_scopes
            section=project_employee_governance_scope(section,target,sources,as_of,indexed_ids=indexed_ids,
                                                       people_section=people_section)
            section=project_related_investee_scopes(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_associated_governance_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_chapter7_management_summary(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_board_decision_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_executive_bio_table(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_control_risk_sources(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_media_tenure_conflict(section,target,sources,indexed_ids=indexed_ids)
            section=project_historical_director_proposal(section,target,sources,as_of,indexed_ids=indexed_ids)
            projected_sources.setdefault(number,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
            from .company_management import align_shareholder_appointment_periods
            before=set(_SOURCE_IDS.findall(section))
            section,previous_appointments=align_shareholder_appointment_periods(section,sources,target,indexed_ids)
            blocks.extend(previous_appointments)
            projected_sources[7].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
            section,previous_survey=reference_employee_survey(section,people_section,target,sources,indexed_ids)
            blocks.extend(previous_survey)
            section,previous_warnings=reference_governance_warnings(
                section,case_section,target,sources,indexed_ids,as_of=as_of)
            blocks.extend(previous_warnings)
            before=set(_SOURCE_IDS.findall(section))
            section,previous_holders=align_control_holder_snapshot(section,target,sources,indexed_ids,as_of=as_of)
            blocks.extend(previous_holders)
            projected_sources[7].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number==8 and target and sources:
            from .company_historical_training import project_reported_training_approach, retain_disclosed_training_method
            from .company_people import (align_people_source_scope, consolidate_young_manager_training, highlight_annual_turnover,
                                         project_staff_pipeline_scope,
                                         distinguish_annual_training_amounts, note_leadership_training_overlap,
                                         add_prior_recruitment, cite_workforce_education, project_training_indicators,
                                         project_sales_role_scope,
                                         qualify_employee_feedback, qualify_succession_target,
                                         remove_duplicate_leadership_recap,
                                         supplement_annual_turnover,
                                         supplement_historical_workforce, supplement_people_esg_scope)
            before=set(_SOURCE_IDS.findall(section))
            section,previous_scope=align_people_source_scope(section,target,sources)
            section=project_staff_pipeline_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section,previous_training=project_training_indicators(section,target,sources)
            section=project_reported_training_approach(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=retain_disclosed_training_method(section,target,sources,indexed_ids=indexed_ids)
            section=supplement_annual_turnover(section,target,sources,indexed_ids)
            section=add_prior_recruitment(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=note_leadership_training_overlap(section,target,sources,indexed_ids)
            section, leadership_recaps=remove_duplicate_leadership_recap(section,target,sources,indexed_ids)
            blocks.extend(leadership_recaps)
            section=qualify_succession_target(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=supplement_people_esg_scope(section,target,sources,indexed_ids)
            section=qualify_employee_feedback(section,target,sources,indexed_ids,as_of)
            section=cite_workforce_education(section,target,sources,indexed_ids,as_of)
            section=project_sales_role_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_quarterly_people import (
                cite_first_quarter_workforce_action, consolidate_job_turnover_limit, deduplicate_workforce_summary_gap,
                refer_to_verified_interim_fees, refer_to_workforce_limits,
                project_historical_headcount, remove_redundant_training_workforce)
            section=cite_first_quarter_workforce_action(section,target,sources,as_of)
            section=remove_redundant_training_workforce(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=refer_to_workforce_limits(section,target,sources,indexed_ids,as_of)
            section=refer_to_verified_interim_fees(section,target,sources,indexed_ids)
            section=consolidate_job_turnover_limit(section,target,sources,indexed_ids,as_of)
            section=project_historical_headcount(section,target,sources,indexed_ids,as_of)
            section,previous_camp=consolidate_young_manager_training(section,target,sources,indexed_ids)
            blocks.extend(previous_camp)
            section=highlight_annual_turnover(section,target,sources,indexed_ids)
            section,summary_gaps=deduplicate_workforce_summary_gap(section)
            blocks.extend(summary_gaps)
            section=supplement_historical_workforce(section,target,sources,indexed_ids)
            section=distinguish_annual_training_amounts(section,target,sources,indexed_ids)
            projected_sources[8].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
            blocks.extend(previous_training)
            blocks.extend(previous_scope)
        if number==8 and target and sources and records and findings:
            section,previous=preview_share_payment_corrections(section,target,sources,records,findings)
            blocks.extend(previous)
        if number==8:
            from .company_people import (align_research_headcount_period, consolidate_annual_share_payment_expense,
                                         consolidate_turnover_disclosures, label_annual_share_payment_expense,
                                         qualify_workforce_fee_inferences)
            from .company_share_payments import bind_interim_fee_table_sources, checked_share_payment_grids, merge_interim_fee_tables
            section,duplicate_tables=merge_interim_fee_tables(section)
            blocks.extend(duplicate_tables)
            if target and sources and indexed_ids:
                before=set(_SOURCE_IDS.findall(section))
                section,previous_fee_tables=bind_interim_fee_table_sources(section,sources,target,indexed_ids)
                blocks.extend(previous_fee_tables)
                projected_sources[8].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
            if target and sources and SHARE_PAYMENT_REVIEW_PENDING in section:
                before=set(_SOURCE_IDS.findall(section))
                section,checks=checked_share_payment_grids(section,sources,target,indexed_ids,place_locators=True)
                projected_sources[8].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
                if checks and all(check['status']=='passed' for check in checks):
                    section=section.replace('> '+SHARE_PAYMENT_REVIEW_PENDING+'\n\n','')
            section,previous_fees=qualify_workforce_fee_inferences(section)
            blocks.extend(previous_fees)
            if target and sources:
                before=set(_SOURCE_IDS.findall(section))
                section,previous_expense=consolidate_annual_share_payment_expense(section,target,sources,indexed_ids)
                blocks.extend(previous_expense)
                section,previous_fee_period=label_annual_share_payment_expense(section,target,sources,indexed_ids)
                blocks.extend(previous_fee_period)
                projected_sources[8].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
                section,previous_disclosures=consolidate_turnover_disclosures(section,target,sources,indexed_ids)
                blocks.extend(previous_disclosures)
                before=set(_SOURCE_IDS.findall(section))
                section,previous_headcount=align_research_headcount_period(section,target,sources,indexed_ids)
                blocks.extend(previous_headcount)
                projected_sources[8].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
            if target and findings:
                section,duplicate_practices=merge_repeated_people_practices(section,target,findings)
                blocks.extend(duplicate_practices)
        if number==9:
            from .company_case_table import consolidate_regulatory_warnings, scope_regulatory_lookback, separate_platform_case_amounts
            section,previous_scope=scope_regulatory_lookback(section)
            blocks.extend(previous_scope)
            if target and sources:
                section,previous_amounts=separate_platform_case_amounts(section,sources,target)
                blocks.extend(previous_amounts)
                section,previous_warnings=consolidate_regulatory_warnings(section,target,sources,source_section,as_of=as_of)
                blocks.extend(previous_warnings)
                from .company_judicial import (
                    project_charter_case_scope, project_labor_judgment_terms, project_major_litigation_periods,
                    project_oral_warning_notice, project_other_regulatory_disclosures, project_rent_receivable_observation,
                )
                before=set(_SOURCE_IDS.findall(section))
                section=project_major_litigation_periods(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_labor_judgment_terms(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_rent_receivable_observation(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_other_regulatory_disclosures(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_oral_warning_notice(section,target,sources,as_of,indexed_ids=indexed_ids)
                section=project_charter_case_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
                projected_sources.setdefault(number,set()).update(
                    token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number==10 and target and sources and indexed_ids:
            from .company_financial_review import (align_audit_opinion_scope, align_audited_key_matters, align_bond_issuance_timeline, align_distribution_cash_flow_scope, align_equity_fund_replacement,
                                                   align_operating_cash_drivers,
                                                   align_equity_receipt_and_project_accounts,
                                                   align_financing_close_summary, align_financing_evidence_gap, qualify_bond_prospectus_amounts,
                                                   align_fund_assurance_scope, align_fund_project_progress,
                                                   align_occupation_scope,
                                                   align_registration_procedure, align_registration_vote, align_related_deposit_approval,
                                                   align_temporary_fund_dates, align_transaction_evidence_scope,
                                                   bind_equity_receipt_table, project_independent_director_fund_oversight,
                                                   project_approval_and_giving_scope, project_audit_assurance_scopes,
                                                   project_cash_management_scope, project_construction_funding_scope,
                                                   project_fund_balance_movement, project_historical_credit_scope,
                                                   project_listing_board_terms_scope, project_related_deposit_evidence_scope,
                                                   project_issuer_finance_history, project_issuer_strategy_actions,
                                                   project_overseas_business_assets, registration_capital_approval)
            citation=re.compile(r'\[(E-[0-9A-F]{12})\]',re.I)
            prior_sources=set(citation.findall(section))
            original_lines=set(section.splitlines())
            section,table_previous=bind_equity_receipt_table(section,sources,target,indexed_ids)
            blocks.extend(table_previous)
            section,distribution_previous=align_distribution_cash_flow_scope(section,sources,target,indexed_ids)
            from .company_distribution_history import project_distribution_approval
            section=project_distribution_approval(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_issuer_strategy_actions(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_independent_director_fund_oversight(section,target,sources,as_of,indexed_ids=indexed_ids)
            blocks.extend(distribution_previous)
            section,previous=align_financing_close_summary(section,sources,target,indexed_ids)
            section,registration_previous=align_registration_procedure(section,sources,target,indexed_ids)
            if '公告发布时尚待股东大会审议' in section:
                section,vote_previous=align_registration_vote(
                    section,10,registration_capital_approval(sources,target,indexed_ids,as_of))
                blocks.extend(vote_previous)
            section,audited_previous=align_audited_key_matters(section,sources,target,indexed_ids)
            blocks.extend(audited_previous)
            section,audit_previous=align_audit_opinion_scope(section,sources,target,indexed_ids)
            section=project_audit_assurance_scopes(section,target,sources,indexed_ids,as_of)
            section=project_historical_credit_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_issuer_finance_history(section,target,sources,as_of,indexed_ids=indexed_ids)
            blocks.extend(previous)
            blocks.extend(registration_previous)
            blocks.extend(line for line in audit_previous if line in original_lines and line not in previous)
            section,progress_previous=align_fund_project_progress(section,sources,indexed_ids)
            section=project_cash_management_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_construction_funding_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_approval_and_giving_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            from .company_interim_governance import project_financial_assistance_exemption
            section,assistance_previous=project_financial_assistance_exemption(section,target,sources,as_of,indexed_ids=indexed_ids)
            blocks.extend(assistance_previous)
            section=project_fund_balance_movement(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_related_deposit_evidence_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_listing_board_terms_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            blocks.extend(progress_previous)
            section,fund_previous=align_temporary_fund_dates(section,sources,target,indexed_ids)
            blocks.extend(fund_previous)
            section,transaction_previous=align_transaction_evidence_scope(section,sources,indexed_ids)
            blocks.extend(transaction_previous)
            updated=project_overseas_business_assets(section,target,sources,as_of,indexed_ids=indexed_ids)
            if updated!=section:
                blocks.extend(block for block in section.split('\n\n') if block and block not in updated)
                section=updated
            from .company_governance_resolution import project_information_disclosure_vote, project_related_trade_execution
            section=project_related_trade_execution(section,10,target,sources,as_of,indexed_ids=indexed_ids)
            section=project_information_disclosure_vote(section,target,sources,as_of,indexed_ids=indexed_ids)
            section,receipt_previous=align_equity_receipt_and_project_accounts(section,sources,target,indexed_ids)
            blocks.extend(receipt_previous)
            section,previous_gap=align_financing_evidence_gap(section,sources,target,indexed_ids)
            blocks.extend(previous_gap)
            section,previous_bond=align_bond_issuance_timeline(section,sources,target,indexed_ids,as_of=as_of)
            section,previous_prospectus=qualify_bond_prospectus_amounts(section,sources,target,indexed_ids)
            previous_bond.extend(previous_prospectus)
            blocks.extend(previous_bond)
            section,replacement_previous=align_equity_fund_replacement(section,sources,target,indexed_ids)
            blocks.extend(replacement_previous)
            section,assurance_previous=align_fund_assurance_scope(section,sources,target,indexed_ids)
            blocks.extend(assurance_previous)
            section, occupation_previous = align_occupation_scope(section, sources, target, indexed_ids)
            blocks.extend(occupation_previous)
            from .company_revenue_deduction import align_revenue_deduction
            section, revenue_previous = align_revenue_deduction(section, sources, target, indexed_ids)
            blocks.extend(revenue_previous)
            from .company_audit_disclosures import project_issuer_impairment
            updated=project_issuer_impairment(section,target,sources,as_of,indexed_ids=indexed_ids)
            if updated!=section:
                blocks.extend(block for block in section.split('\n\n') if block and block not in updated)
                section=updated
            section,deposit_previous=align_related_deposit_approval(section,sources,target,indexed_ids,as_of)
            blocks.extend(deposit_previous)
            section,cash_previous=align_operating_cash_drivers(section,10,sources,target,indexed_ids)
            blocks.extend(cash_previous)
            projected_sources[10]=set(citation.findall(section))-prior_sources
        if number in {2,4,10} and target and sources and indexed_ids:
            from .company_interim_governance import project_related_transaction_approval
            prior_approval_sources=set(_SOURCE_IDS.findall(section))
            section,old_approvals=project_related_transaction_approval(
                section,number,target,sources,as_of,indexed_ids=indexed_ids)
            blocks.extend(old_approvals)
            projected_sources.setdefault(number,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-prior_approval_sources)
        if number==12 and target and sources:
            from .company_reputation import align_quoted_market_locator, project_assessment_market_scope
            before=set(_SOURCE_IDS.findall(section))
            section,previous_market=project_assessment_market_scope(section,target,sources,as_of,indexed_ids=indexed_ids)
            blocks.extend(previous_market)
            projected_sources.setdefault(12,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
            if not previous_market:
                section,previous_locator=align_quoted_market_locator(section,target,sources)
                blocks.extend(previous_locator)
        if number==14:
            from .company_closing_evidence import project_people_followup_phase
            section=project_people_followup_phase(section,people_section)
        if number in {1,12} and target and sources and indexed_ids:
            from .company_financial_review import add_current_liquidity_to_assessment,supplement_quarterly_cash_flow
            before=set(_SOURCE_IDS.findall(section))
            section=supplement_quarterly_cash_flow(section,sources,target,indexed_ids,condensed=True)
            if number==12:
                section=add_current_liquidity_to_assessment(section,sources,target,indexed_ids,as_of)
            projected_sources.setdefault(number,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number in {3,6,7,10} and target and sources and indexed_ids:
            from .company_financial_review import align_related_funds_across_chapters, reconcile_parent_cash_flow_with_fund_table
            before=set(_SOURCE_IDS.findall(section))
            section,related_previous=align_related_funds_across_chapters(section,number,sources,target,indexed_ids)
            if number==10:
                section=reconcile_parent_cash_flow_with_fund_table(section,sources,target,indexed_ids)
            projected_sources[number].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
            blocks.extend(related_previous)
        if number in {4,5,7} and vesting_reference:
            from .company_management import project_first_vesting
            before=set(_SOURCE_IDS.findall(section))
            section,prior_vesting=project_first_vesting(section,number,vesting_reference)
            blocks.extend(prior_vesting)
            projected_sources[number].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number == 5 and target and sources and indexed_ids:
            from .company_reputation_incentives import project_employee_incentives
            section=project_employee_incentives(section,target,sources,as_of,indexed_ids=indexed_ids,
                                                governance=governance_section)
        if number in {4,5} and target and sources and indexed_ids:
            from .company_distribution_history import project_annual_distribution_history
            before=set(_SOURCE_IDS.findall(section))
            section=project_annual_distribution_history(section,number,target,sources,as_of,indexed_ids=indexed_ids)
            projected_sources.setdefault(number,set()).update(
                token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        if number == 4:
            delivered_governance = section
        if number == 8 and delivered_governance:
            from .company_employee_plan import reference_repeated_restricted_grant
            before=set(_SOURCE_IDS.findall(section))
            section, repeated_grant = reference_repeated_restricted_grant(
                section, delivered_governance, target, sources, as_of, indexed_ids=indexed_ids)
            blocks.extend(repeated_grant)
            projected_sources[8].update(token[1:-1] for token in set(_SOURCE_IDS.findall(section))-before)
        for found in _EXCERPT.finditer(section):
            end=found.end()
            citation=_SOURCE_LINE.match(section,end) if not found['inline'].strip() else None
            if citation:
                end=citation.end()
            removed.append((found.start(),end))
            blocks.append(section[found.start():end])
        for found in _DIAGRAM.finditer(section):
            removed.append(found.span())
            blocks.append(found[0])
        if sources and findings and indexed_ids:
            blocks.extend(retain_verified_excerpts(blocks,number,findings,sources,indexed_ids))
        if not removed and not blocks and number!=6:
            chapters.append(section)
            continue
        cursor=0; retained=[]
        for start,end in sorted(removed):
            if start<cursor:
                continue
            retained.append(section[cursor:start]);cursor=end
        retained.append(section[cursor:])
        readable=''.join(retained)
        if number!=12 or removed:
            readable=re.sub(r'\n{3,}', '\n\n',readable)
        if number==6:
            readable,comparison=merge_annual_operating_comparison(readable)
            if comparison:
                blocks.append(comparison)
            readable,previous_cash_tables=merge_bond_cash_flow_tables(readable)
            blocks.extend(previous_cash_tables)
            readable,previous_operating_tables=shorten_bond_operating_comparison(readable)
            blocks.extend(previous_operating_tables)
            readable,previous_prose=merge_annual_operating_prose(readable)
            blocks.extend(previous_prose)
            if target and sources:
                from .company_financial_review import (clarify_contract_revenue_scope, consolidate_annual_accounting_policy,
                                                       lead_latest_quarter_in_operations, project_contract_breakdown_table,
                                                       project_annual_financing_cash_attribution,
                                                       project_annual_operating_metric_basis, project_bond_operating_margin,
                                                       project_annual_deducted_profit,
                                                       project_construction_cost_scope, project_interim_rd_spending,
                                                       project_interim_cash_basis, project_liquidity_stock_scope, project_operating_cost_scope,
                                                       project_segment_disclosure_scope,
                                                       project_annual_quarter_summary, project_unstated_occupation_balance,
                                                       supplement_quarterly_cash_flow)
                readable,previous_expenses=restore_annual_expense_amounts(readable,target,sources)
                blocks.extend(previous_expenses)
                prior_scope_ids=set(_SOURCE_IDS.findall(readable))
                readable,previous_policy=consolidate_annual_accounting_policy(readable,sources,target,indexed_ids)
                blocks.extend(previous_policy)
                readable,previous_scope=clarify_contract_revenue_scope(readable,sources,target,indexed_ids)
                readable=project_contract_breakdown_table(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_annual_financing_cash_attribution(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_annual_operating_metric_basis(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_bond_operating_margin(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_annual_deducted_profit(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_interim_rd_spending(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_segment_disclosure_scope(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_construction_cost_scope(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_liquidity_stock_scope(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_operating_cost_scope(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_interim_cash_basis(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_unstated_occupation_balance(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=project_annual_quarter_summary(readable,target,sources,as_of,indexed_ids=indexed_ids)
                readable=supplement_quarterly_cash_flow(readable,sources,target,indexed_ids)
                readable=lead_latest_quarter_in_operations(readable,sources,target,indexed_ids)
                projected_sources[6].update(token[1:-1] for token in set(_SOURCE_IDS.findall(readable))-prior_scope_ids)
                blocks.extend(previous_scope)
                if records:
                    readable,previous_cash_flows=preview_interim_cash_flows(readable,target,sources,records)
                    blocks.extend(previous_cash_flows)
                if INTERIM_CASH_FLOW_REVIEW_PENDING in readable:
                    from .company_financial_review import verify_interim_cash_flow_tables
                    checks=verify_interim_cash_flow_tables(readable,sources,target)
                    if checks and all(check['status']=='passed' for check in checks):
                        readable=readable.replace('> '+INTERIM_CASH_FLOW_REVIEW_PENDING+'\n\n','',1)
            readable=separate_interim_cash_flow_heading(readable)
        if blocks:
            archive[number]=blocks
        chapters.append(readable)
    readable=''.join(chapters)
    if any(projected_sources.values()):
        start=re.search(r'(?m)^##\s*13[.、．][^\n]*\n',readable)
        if start:
            boundary=_CHAPTER.search(readable,start.end())
            end=boundary.start() if boundary else len(readable)
            index=readable[start.end():end]
            def add_source_chapter(match):
                added={chapter for chapter,ids in projected_sources.items() if match[1] in ids}
                numbers={int(number) for number in re.findall(r'\d+',match[2])}
                if not added or not numbers or any(n not in range(1,15) for n in numbers):
                    return match[0]
                nums='、'.join(map(str,sorted(numbers|added)))
                return f'| {match[1]} | {nums} |'
            index=re.sub(r'(?m)^\|\s*(E-[0-9A-F]{12})\s*\|([^|\n]*)\|',add_source_chapter,index)
            readable=readable[:start.end()]+index+readable[end:]
    if archive:
        has_comparisons=any(not block.startswith('据原文披露') and not _DIAGRAM.fullmatch(block)
                            for blocks in archive.values() for block in blocks)
        label='原件摘录和归并前的经营数据说明' if has_comparisons else '原件逐字摘录'
        notice=r'(?:\n(?:原件逐字摘录|原件摘录和归并前的经营数据说明)见随附的《章节证据附件》，按章节和来源编号查阅。\n)?'
        index=re.search(r'(?ms)^##\s*13[.、．][^\n]*\n.*?(?=^##\s*\d{1,2}[.、．]|\Z)',readable)
        if index and '](evidence-annex.html)' not in index[0]:
            revised=re.sub(r'^(##\s*13[.、．][^\n]*\n)'+notice,
                           r'\1\n'+label+'见随附的《章节证据附件》，按章节和来源编号查阅。\n',index[0],count=1)
            readable=readable[:index.start()]+revised+readable[index.end():]
    return readable,archive


def verified_funding_control_rewrite(section, source_index, finding, target, sources, indexed_ids, as_of=''):
    """Reproduce the audited funding-control subsection in its chapter context."""
    if finding.get('aspect') != '资金使用合规性':
        return False
    old = finding.get('text', '').strip()
    if not all(marker in old for marker in ('闲置募集资金现金管理', '**监管评价**', '**财务资助控制**')):
        return False
    heading = '### 资金使用合规性\n'
    following = '### 战略布局\n'
    before, _, remainder = section.partition(heading)
    actual, separator, after = remainder.partition(following)
    if not separator or section.count(heading) != 1:
        return False
    if not {ref[1:-1] for ref in _SOURCE_IDS.findall(actual)} <= indexed_ids:
        return False
    details = [line for line in old.splitlines() if line.lstrip().startswith(('*', '-'))
               and '**实际执行**' in line and '归还日期为' in line]
    if len(details) != 1:
        return False
    refs = ''.join(f'[{eid}]' for eid in dict.fromkeys(finding.get('evidence_ids', ())) if eid in indexed_ids)
    if not refs:
        return False
    seed = (before + heading + '\n' + old + '\n\n' + refs
            + '\n\n' + following + after + '\n\n' + source_index)
    replay, archive = reading_projection(seed, target=target, sources=sources, as_of=as_of)
    reproduced = replay.partition(heading)[2].partition(following)[0].strip()
    return bool(details[0] in archive.get(10, ()) and reproduced == actual.strip() and reproduced != old)


def verified_staff_plan_recap(section, source_index, finding, target, sources, indexed_ids, as_of='', *,
                              governance='', archived=()):
    """Recheck the replacement of an overlapping stock plan and workforce discussion."""
    if finding.get('aspect') != '人才储备、培养与梯队建设':
        return False
    old = finding.get('text', '').strip()
    if not all(marker in old for marker in ('**3. 激励覆盖范围与费用确认**', '**多维考核体系**', '**资料局限说明**')):
        return False
    start = re.compile(r'(?m)^20\d{2}年限制性股票计划的两个解除限售期[^\n]+')
    current = list(start.finditer(section))
    if len(current) != 1:
        return False
    following = '\n\n### 销售/研发/技术等核心岗位人员流失情况'
    before = section[:current[0].start()]
    actual, marker, after = section[current[0].start():].partition(following)
    if not {ref[1:-1] for ref in _SOURCE_IDS.findall(actual)} <= indexed_ids:
        return False
    refs = ''.join(f'[{eid}]' for eid in dict.fromkeys(finding.get('evidence_ids', ())) if eid in indexed_ids)
    if not marker or not refs:
        return False
    if governance:
        from .company_employee_plan import reference_repeated_restricted_grant
        for block in archived:
            if '年限制性股票激励计划的授予日为' not in block:
                continue
            reference, removed = reference_repeated_restricted_grant(
                block, governance, target, sources, as_of, indexed_ids=indexed_ids)
            if removed == [block] and before.count(reference) == 1:
                before = before.replace(reference, block, 1)
                break
    seed = before + old + '\n\n' + refs + following + after + '\n\n' + source_index
    replay, archive = reading_projection(seed, target=target, sources=sources, as_of=as_of)
    reproduced = start.search(replay)
    return bool(reproduced and any(block.startswith(old.splitlines()[0]) for block in archive.get(8, ()))
                and replay[reproduced.start():].partition(following)[0].strip() == actual.strip())


def verified_staff_grant_fee_rewrite(section, source_index, finding, target, sources, indexed_ids, as_of='', *, governance=''):
    """Reproduce the share award dates and the separately sourced annual and interim expenses."""
    old = finding.get('text', '').strip()
    if (finding.get('aspect') != '团队激励与人才结构现状' or not old.startswith('在长期激励执行方面，')
            or '具体半年度数据如下表所示' not in old):
        return False
    start = re.compile(r'(?m)^20\d{2}年\d{1,2}月\d{1,2}日，股东会通过20\d{2}年员工持股计划。')
    end = re.compile(r'(?m)^(?:\[E-[0-9A-F]{12}\])+$')
    anchor = start.search(section)
    boundary = end.search(section, anchor.end()) if anchor else None
    refs = ''.join(f'[{eid}]' for eid in dict.fromkeys(finding.get('evidence_ids', ())) if eid in indexed_ids)
    if not boundary or not refs:
        return False
    actual = section[anchor.start():boundary.start()].strip()
    seed = section[:anchor.start()] + old + '\n\n' + refs + '\n\n' + section[boundary.end():].lstrip()
    replay, archive = reading_projection(seed + '\n\n' + source_index, target=target, sources=sources, as_of=as_of)
    if governance:
        from .company_employee_plan import reference_repeated_restricted_grant
        replay, _ = reference_repeated_restricted_grant(replay, governance, target, sources, as_of, indexed_ids=indexed_ids)
    anchor = start.search(replay)
    boundary = end.search(replay, anchor.end()) if anchor else None
    return bool(boundary and old.split('\n\n', 1)[0] in archive.get(8, ())
                and replay[anchor.start():boundary.start()].strip() == actual)


def verified_operating_history_rewrite(section, source_index, finding, target, sources, indexed_ids, as_of=''):
    """Trace the retained milestones and reconciled commitment comparison."""
    from .company_commitments import _commitment_report_table, _disclosed_commitments
    from .company_text import match_compact

    old = finding.get('text', '').strip()
    if (finding.get('aspect') != '业务发展历程与关键节点'
            or not old.startswith('公司在业务与技术发展方面') or '资本承诺为' not in old
            or '公司业务演进呈现' not in old):
        return False
    tables = {_commitment_report_table(row) for row in _disclosed_commitments(target, sources, indexed_ids, as_of)
              if _commitment_report_table(row) in section}
    refs = ''.join(f'[{eid}]' for eid in dict.fromkeys(finding.get('evidence_ids', ())) if eid in indexed_ids)
    if len(tables) != 1 or not refs:
        return False
    table = tables.pop()
    heading = '### 业务与技术演进\n\n'
    seed = '## 3. 历史沿革与成长质量\n\n' + heading + old + '\n\n' + table + '\n\n' + refs + '\n\n' + source_index
    rendered, _ = reading_projection(seed, target=target, sources=sources, as_of=as_of)
    history, marker, _ = rendered.partition(heading)[2].partition(table)
    if not marker or '该公告列明后续所需监管批准、核准或备案' not in history or '公司资本承诺为' in history:
        return False
    body = match_compact(section)
    cursor = 0
    for text in history.strip().split('\n\n'):
        paragraph = match_compact(text)
        offset = body.find(paragraph, cursor)
        if offset < 0:
            return False
        cursor = offset + len(paragraph)
    return True


def verified_operating_risk_rewrite(section, source_index, finding, target, sources, indexed_ids, as_of=''):
    """Compare the retained financial and operational risk discussion after native-source projection."""
    from .company_business import project_operating_disclosures
    from .company_text import match_compact

    old = finding.get('text', '').strip()
    if finding.get('aspect') != '关键经营事实与风险研判' or not all(
            label in old for label in ('**1. 营收波动', '**4. 会计口径与结构性风险**', '**5. 资料局限性说明**')):
        return False
    refs = ''.join(f'[{eid}]' for eid in dict.fromkeys(finding.get('evidence_ids', ())) if eid in indexed_ids)
    if not refs:
        return False
    heading = '### 关键经营事实与风险研判\n\n'
    base = '## 6. 主营业务\n\n' + heading
    seed = base + old + '\n\n' + refs
    disclosed = project_operating_disclosures(seed, target, sources, as_of)
    if disclosed == seed:
        return False
    replay, _ = reading_projection(disclosed + '\n\n' + source_index, target=target, sources=sources, as_of=as_of)
    result = replay.partition(heading)[2].partition(refs)[0].strip()
    if not result or '**母公司关联资金往来**' not in result or '实际回款核对' not in result:
        return False
    return match_compact(result) in match_compact(section)


def verified_shareholder_table_rewrite(section, source_index, finding, project, indexed_ids, aliases):
    """Rebuild the shareholder table with the actual filed control diagram."""
    from .company_governance_resolution import project_shareholder_governance_disclosures
    from .company_research_completeness import graph_block, native_control_delivered, reconcile_native_control_prose
    from .company_text import match_compact

    old = finding.get('text', '').strip()
    aspect = finding.get('aspect')
    table_scope = aspect == '股权与治理信息表' and old.startswith('| 项目 | 内容/状态 |')
    network_scope = aspect == '股东/实控人/关联方关系网图' and '**图示说明：**' in old
    committee_scope = aspect == '治理底盘判断' and '董事会专门委员会设置与制度安排' in old
    risk_scope = aspect == '治理底盘判断' and '控制权稳定性与质押风险' in old and '关联交易治理机制' in old
    if not any((table_scope,network_scope,committee_scope,risk_scope)):
        return False
    control = getattr(project, 'company_control_chart', {}) or {}
    assets = (getattr(project, 'company_relationship_package', {}) or {}).get('assets', [])
    if control.get('status') != 'passed' or not native_control_delivered(section, control, assets):
        return False
    intake = getattr(project, 'company_research_intake', {}) or {}
    as_of = intake.get('as_of_date', '')
    sources = getattr(project, 'sources', []) or []
    target = str(project.target_name)
    refs = ''.join(f'[{eid}]' for eid in dict.fromkeys(finding.get('evidence_ids', ())) if eid in indexed_ids)
    if not refs:
        return False
    if risk_scope:
        introduction = re.compile(r'(?m)^[^。\n]+的控制链详见股权图。下文按原件和披露时点列示质押状态、关联关系及治理条款。')
        boundary = re.compile(r'(?m)^(?:\[E-[0-9A-F]{12}\])+$')
        start = introduction.search(section)
        end = boundary.search(section,start.end()) if start else None
        if not end:
            return False
        actual = section[start.start():end.start()].strip()
        seed = section[:start.start()] + old + '\n\n' + refs + section[end.end():]
        aligned, _, _ = project_shareholder_governance_disclosures(seed,target,sources,as_of,aliases,intake.get('official_identifier'))
        revised = reconcile_native_control_prose(aligned,control)
        rendered, _ = reading_projection(revised+'\n\n'+source_index,target=target,sources=sources,as_of=as_of)
        start = introduction.search(rendered)
        end = boundary.search(rendered,start.end()) if start else None
        return bool(end and rendered[start.start():end.start()].strip()==actual)
    heading = f'### {aspect}\n\n'
    seed = '## 2. 主体工商及股权治理\n\n' + heading + old + '\n\n' + refs
    aligned, _, _ = project_shareholder_governance_disclosures(seed, target, sources, as_of, aliases,
                                                               intake.get('official_identifier'))
    graph = graph_block(section)
    revised = reconcile_native_control_prose(strip_legacy_diagrams(aligned) + '\n\n' + graph, control)
    rendered, _ = reading_projection(revised + '\n\n' + source_index, target=target, sources=sources, as_of=as_of)
    replacement = rendered.partition(heading)[2].partition(refs)[0].strip()
    if network_scope:
        replacement = re.sub(r'(?m)^#{2,6} ([^\n]+)$', r'**\1**', replacement)
        return ('上图列示年报披露的主要产权链和交叉任职关联。' in replacement
                and match_compact(replacement) in match_compact(section))
    if committee_scope:
        from .company_evidence import document_pages, get
        from .company_source_review import evidence_id

        vote = re.compile(r'(?P<text>20\d{2}年\d{1,2}月\d{1,2}日，董事会决议取消关联交易控制委员会，'
                          r'相关工作及职责纳入独立董事专门会议。)\[(?P<id>E-[0-9A-F]{12})\]')
        approved = vote.search(replacement)
        if not approved:
            return False
        actual = next((v for v in vote.finditer(section) if v['text']==approved['text']), None)
        if not actual:
            return False
        if actual['id'] != approved['id']:
            ids = {actual['id'], approved['id']}
            if not ids <= indexed_ids:
                return False
            witnesses = [s for s in sources if evidence_id(s) in ids]
            originals = {(str(get(s,'url')), tuple((p['page'],match_compact(p['text'])) for p in document_pages(s)))
                         for s in witnesses}
            if {evidence_id(s) for s in witnesses} != ids or len(originals) != 1 or not originals.pop()[1]:
                return False
            replacement = replacement[:approved.start()] + actual[0] + replacement[approved.end():]
        replacement = re.sub(r'(?m)^#{2,6} ([^\n]+)$', r'**\1**', replacement)
        return match_compact(replacement) in match_compact(section)
    return ('年报原图列示，' in replacement and match_compact(replacement) in match_compact(section))


def unbound_archive_excerpts(archive, report, sources):
    """Keep purported quotes out of the originals list unless the text is locatable."""
    from .company_delivery_contract import split_sections
    from .company_editorial import compact
    from .company_evidence import document_pages, source_body
    from .company_governance import cited_evidence_ids, get
    from .company_source_review import evidence_id

    source_index=split_sections(report).get(13,'')
    indexed=set(re.findall(r'(?mi)^\|\s*(E-[0-9A-F]{12})\s*\|',source_index))
    quotes=[]
    needed=set()
    for blocks in archive.values():
        for block in blocks:
            quote=_EXCERPT.match(block)
            if quote:
                references=set(cited_evidence_ids(block[quote.start('inline'):]))
                needed.update(references & indexed)
                literal = quote['quoted']
                unstyled = re.sub(r'\*\*([^*\n]+)\*\*',r'\1',literal)
                quotes.append((block,{compact(literal),compact(unstyled)}-{''},references))
    originals={}
    for source in sources:
        sid=evidence_id(source)
        if sid not in needed:
            continue
        meta=get(source,'source_metadata') or {}
        if meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:
            continue
        raw,origin=source_body(source)
        if raw and origin!='discovery_summary':
            pages=document_pages(source)
            originals.setdefault(sid,[]).extend(compact(page['text']) for page in pages or [{'text':raw}])
    return {block for block,variants,refs in quotes if not variants or not refs or
            any(not any(quote in page for quote in variants for page in originals.get(sid,())) for sid in refs)}


_EXCERPT_SECTION = re.compile(
    r'(<section id="excerpts-(\d+)"><h2>第\2章</h2>)([\s\S]*?)</section>',
)
_EXCERPT_NAV = re.compile(
    r'(?:<h1>章节原件摘录及对照表</h1>)?<nav>(?:\s*<a href="#excerpts-\d+">第\d+章</a>\s*)+</nav>',
)


def merge_chapter_excerpts(appendix):
    """Keep one reachable section per chapter across generated appendices."""
    groups = {}
    for match in _EXCERPT_SECTION.finditer(appendix):
        groups.setdefault(int(match[2]), []).append(match[3])
    if not groups:
        return appendix
    placed = set()

    def merge_section(match):
        number = int(match[2])
        if number in placed:
            return ''
        placed.add(number)
        return match[1] + ''.join(groups[number]) + '</section>'

    merged = _EXCERPT_SECTION.sub(merge_section, appendix)
    menus = list(_EXCERPT_NAV.finditer(merged))
    if len(menus)<=1:
        return merged
    nav = '<nav>' + ' '.join(f'<a href="#excerpts-{number}">第{number}章</a>' for number in sorted(groups)) + '</nav>'
    first = menus[0]
    heading = '<h1>章节原件摘录及对照表</h1>' if first[0].startswith('<h1>') else ''
    return merged[:first.start()] + heading + nav + _EXCERPT_NAV.sub('', merged[first.end():])


def excerpt_appendix(archive, existing='', *, unbound=()):
    from .company_share_payments import share_payment_table_errors

    indexes=[]; sections=[]
    for number,blocks in sorted(archive.items()):
        indexes.append(f'<a href="#excerpts-{number}">第{number}章</a>')
        unresolved=[block for block in blocks if block in unbound]
        original=[block for block in blocks if block.startswith('据原文披露') and block not in unbound]
        diagrams=[block for block in blocks if _DIAGRAM.fullmatch(block)]
        corrected=[block for block in blocks if number==8 and share_payment_table_errors(block)]
        comparisons=[block for block in blocks if not block.startswith('据原文披露')
                     and not _DIAGRAM.fullmatch(block) and block not in corrected]
        section=(f'<section id="excerpts-{number}"><h2>第{number}章</h2>'
                 +''.join('<pre>'+html.escape(block)+'</pre>' for block in original))
        if unresolved:
            section+=('<details class="unbound-archive"><summary>待核对原文的旧稿记录</summary>'
                      '<p>以下旧稿缺少可逐字对照的原文，仅供追溯。核验结论请查正文和对应资料。</p>'
                      +''.join('<pre>'+html.escape(block)+'</pre>' for block in unresolved)+'</details>')
        if diagrams:
            section+='<details><summary>旧图代码（供追溯）</summary>'+''.join('<pre>'+html.escape(b)+'</pre>' for b in diagrams)+'</details>'
        if comparisons:
            title='归并前的经营对照表及说明' if number==6 else '归并前的对照表及说明'
            section+=f'<details><summary>{title}</summary>'+''.join('<pre>'+html.escape(b)+'</pre>' for b in comparisons)+'</details>'
        if corrected:
            section+='<details><summary>股份支付表校正前的正文</summary><p>数字请对照原件和正文校正表。</p>'+''.join(
                '<pre>'+html.escape(b)+'</pre>' for b in corrected)+'</details>'
        sections.append(section+'</section>')
    content='<h1>章节原件摘录及对照表</h1><nav>'+' '.join(indexes)+'</nav>'+''.join(sections)
    if existing:
        verified = {
            number: {html.escape(block) for block in blocks if block.startswith('据原文披露') and block not in unbound}
            for number, blocks in archive.items()
        }

        def remove_revalidated_duplicates(chapter):
            promoted = verified.get(int(chapter[2]),set())
            if not promoted:
                return chapter[0]

            def retain_unverified(details):
                kept = re.sub(r'<pre>(.*?)</pre>',
                    lambda pre: '' if pre[1] in promoted else pre[0],details[2],flags=re.S)
                return details[1]+kept+'</details>' if '<pre>' in kept else ''

            body = re.sub(r'(<details class="unbound-archive"><summary>[^<]*</summary><p>[^<]*</p>)(.*?)</details>',
                          retain_unverified,chapter[3],flags=re.S)
            return chapter[1]+body+'</section>'

        existing = _EXCERPT_SECTION.sub(remove_revalidated_duplicates,existing)
        return merge_chapter_excerpts(existing.removesuffix('</html>')+content+'</html>')
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>章节原件摘录</title>'
            '<style>body{max-width:960px;margin:32px auto;padding:0 18px;font:16px/1.7 sans-serif}'
            'nav a{margin-right:16px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f6f9;padding:12px}</style>'
            +content+'</html>')


def reader_text(text):
    # Only internal bracketed citation/placeholder tokens; retain real E- refs.
    return re.sub(r'\[(?:I-[0-9a-f]{8,64}|Evidence\s+Gap)\]', '', text, flags=re.I)
