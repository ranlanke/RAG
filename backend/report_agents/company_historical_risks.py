"""Tie historical governance and receivable claims to the applicable issuer originals."""

import re
from decimal import Decimal, ROUND_HALF_UP

from .company_audit_disclosures import standalone_control_rows
from .company_diligence import exchange
from .company_evidence import document_pages,get,source_body
from .company_source_review import evidence_id
from .company_text import match_compact


_ANNUAL_RECAP = re.compile(
    r'关于监管合规性，(?P<year>20\d{2})年年度报告明确说明近三年受证券监管机构处罚的情况为“不适用”。'
    r'公司已披露《(?P=year)年度内部控制审计报告》，意见类型为“标准的无保留意见”，且不存在上市公司治理专项行动自查问题整改情况。'
    r'在财务风险方面，截至(?P=year)年12月31日，合并报表商誉账面价值为人民币(?P<goodwill>[\d,]+)元，'
    r'该商誉减值测试依赖于管理层的重大估计和判断，属于需要持续关注的潜在历史遗留财务事项。'
)
_CONTROL_OVERREACH = re.compile(
    r'(?m)^在公司整体内部控制执行流程的合规性与有效性验证方面，公司建立了定期审计与披露机制。'
    r'(?P<company>[^。]{4,44})聘请会计师事务所对(?P<year>20\d{2})年度内部控制进行了审计，'
    r'并于(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)在上交所网站披露了《[^。]{5,80}内部控制审计报告》。'
    r'审计意见类型为“标准的无保留意见”，这表明公司在报告期内的内部控制制度设计及执行流程符合相关规范，'
    r'未发现重大缺陷，为各项业务及管理活动的标准化执行提供了合规性背景支持。\[E-[0-9A-F]{12}\]$'
)
_TAX_RETURN = re.compile(r'此外，其他应收款中包含应收政府补助款(?P<rounded>[\d.]+)万元，回收进度需关注。')
_GOODWILL_RECAP = re.compile(
    r'主要潜在风险点在于商誉减值：截至(?P<year>20\d{2})年末商誉账面价值(?P<rounded>[\d.]+)亿元，'
    r'高度依赖管理层对未来现金流预测的主观判断，若过往并购标的业绩不及预期可能引发大额减值。'
)


def _filings(sources, indexed_ids, cutoff):
    for source in sources:
        sid=evidence_id(source)
        url=str(get(source,'url') or '')
        day=re.search(r'/(20\d{2}-\d{2}-\d{2})/',url)
        meta=get(source,'source_metadata') or {}
        if ((indexed_ids is not None and sid not in indexed_ids) or not url.startswith('https://')
                or not exchange(source) or not day or (cutoff and day[1]>cutoff)
                or source_body(source)[1]=='discovery_summary'
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        pages=[p for p in document_pages(source) if not p.get('native_text_issue')]
        yield sid,day[1],source,pages


def _control_opinion(target, year, filings):
    options=set()
    for sid,published,source,pages in filings:
        if match_compact(get(source,'title'))!=match_compact(target+year+'年度内部控制审计报告'):
            continue
        for row in standalone_control_rows(pages,target,{}):
            if row['cutoff']!=year+'-12-31' or row['state']!='effective':
                continue
            firms=set()
            for p in pages:
                if p['page'] not in (row['page'],row['page']+1):
                    continue
                match=re.search(r'(?m)^[ \t]*([\u4e00-\u9fff]{4,18}会计师事务所)[（(]特殊普通合伙[）)]',p['text'])
                if match:
                    firms.add((match[1],p['page']))
            if len(firms)==1:
                firm,signature=firms.pop()
                options.add((sid,published,firm,row['page'],signature))
    return options.pop() if len(options)==1 else None


def _annual_risk_evidence(target, year, goodwill, tax, filings):
    choices=set()
    for sid,_,source,pages in filings:
        if match_compact(get(source,'title'))!=match_compact(target+year+'年年度报告'):
            continue
        cover=match_compact(''.join(p['text'] for p in pages if p['page']<=2))
        if match_compact(target+year+'年年度报告') not in cover:
            continue
        penalty=set()
        governance=set()
        balance=set()
        refund=set()
        for p in pages:
            body=match_compact(p['text'])
            if re.search(r'近三年受证券监管机构处罚的情况说明□适用√不适用',body):
                penalty.add(p['page'])
            if all(anchor in body for anchor in ('内部控制审计报告意见类型：标准的无保留意见',
                   '上市公司治理专项行动自查问题整改情况不存在自查问题整改情况')):
                governance.add(p['page'])
            if all(anchor in body for anchor in ('商誉减值测试',f'商誉的账面价值为人民币{goodwill}元',
                   '管理层的重大估计和判断','现金流量预测及折现率')):
                balance.add(p['page'])
            if '其他应收款' in body:
                for value in re.findall(r'增值税退税款[ \t]+([\d,]+)[ \t]+[\d,]+',p['text']):
                    amount=Decimal(value.replace(',',''))
                    if (amount/10000).quantize(Decimal(tax),rounding=ROUND_HALF_UP)==Decimal(tax):
                        refund.add((p['page'],amount))
        if all(len(group)==1 for group in (penalty,governance,balance,refund)):
            refund_page,amount=refund.pop()
            choices.add((sid,penalty.pop(),governance.pop(),balance.pop(),refund_page,amount))
    return choices.pop() if len(choices)==1 else None



_FINANCIAL_SCOPE = re.compile(
    r'(?m)^根据(?P<company>[^。\n]{4,44})(?P<year>20\d{2})年度已审财务报表'
    r'（(?P<firm>[^。\n]{4,24}会计师事务所)出具），[^。\n]*验证其设计与运行有效性。\n\n'
    r'(?P<rows>.*?)\n\n上述证据表明，公司在核心财务事项上具备标准化的执行步骤，'
    r'且这些流程在(?P=year)年度审计期间被纳入内控测试范围。\n\n\[(?P<source>E-[0-9A-F]{12})\]$',
    re.S,
)


def _financial_scope_evidence(target, year, firm, filings):
    choices=set()
    for sid,_,source,pages in filings:
        if match_compact(get(source,'title'))!=match_compact(target+year+'年年度报告'):
            continue
        if match_compact(target+year+'年年度报告') not in match_compact(''.join(
                p['text'] for p in pages if p['page']<=2)):
            continue
        opinion, goodwill, valuation, revenue, signing = (set() for _ in range(5))
        for page in pages:
            n=page['page']
            body=match_compact(page['text'])
            dated=year+'年12月31日' in body
            if dated and all(mark in body for mark in (
                    '我们审计了'+target+'的财务报表','公允反映了'+target,'不对这些事项单独发表意见')):
                opinion.add(n)
            if dated and all(mark in body for mark in ('商誉减值测试','穿行测试','现金流量预测及折现率',
                    '基期数据','预测期数据和永续期数据','回顾性复核','敏感性测试','内部估值专家团队')):
                match=re.search(r'合并报表商誉的账面价值为人民币([\d,]+)元',body)
                if match:
                    goodwill.add((n,match[1]))
            if dated and all(mark in body for mark in ('非上市股权公允价值计量','穿行测试','获取投资协议',
                    '金融工具分类的合理性','内部估值专家团队','可比公司')):
                match=re.search(r'计入当期损益的非上市其他非流动金融资产为人民币([\d,]+)元.*?'
                                r'计入其他综合收益的非上市其他权益工具投资为人民币([\d,]+)元',body)
                if match:
                    valuation.add((n,match[1],match[2]))
            if all(mark in body for mark in ('部分实施和开发合同根据履约进度在一段时间内确认收入',
                    '了解并测试','内部控制的设计及运行有效性','抽取样本','实际成本','截止性测试','重新测算收入')):
                revenue.add(n)
            if firm+'（特殊普通合伙）' in body and '中国注册会计师' in body:
                signing.add(n)
        if all(len(group)==1 for group in (opinion,goodwill,valuation,revenue,signing)):
            good_page,good_amount=goodwill.pop()
            value_page,current,other=valuation.pop()
            numbers=(opinion.pop(),good_page,value_page,revenue.pop(),signing.pop())
            if list(numbers)==sorted(set(numbers)) and numbers[-1]-numbers[0]<=8:
                choices.add((sid,*numbers,good_amount,current,other))
    return choices.pop() if len(choices)==1 else None


def _financial_scope_replacement(match,target,filings):
    if match['company']!=target or not all(label in match['rows'] for label in (
            '收入确认执行流程','商誉减值测试执行流程','非上市股权公允价值评估执行流程')):
        return None
    year=match['year']
    proof=_financial_scope_evidence(target,year,match['firm'],filings)
    if proof is None:
        return None
    sid,opinion,goodwill,valuation,revenue,signing,good_amount,current,other=proof
    return (
        f'{match["firm"]}就{year}年度财务报表整体发表审计意见。'
        f'以下是财务报表关键审计事项及对应程序，各事项均无单独审计意见（年报 PDF 第 {opinion} 页）。[{sid}]'
        f'事务所签章见年报 PDF 第 {signing} 页。[{sid}]\n\n'
        '| 关键审计事项 | 管理层判断与合并口径 | 审计师披露的核查 |\n'
        '| --- | --- | --- |\n'
        '| 实施和开发收入 | 部分合同按履约进度在一段时间内确认收入，管理层估计履约进度。 | '
        '了解并测试相关收入内控的设计及运行有效性。检查重大合同条款，抽样复核履约进度、实际成本和截止时点，并重新测算收入'
        f'（年报 PDF 第 {revenue} 页）。[{sid}] |\n'
        f'| 商誉减值 | {year}年末商誉账面价值{good_amount}元。管理层估计相关资产组的现金流量和折现率。 | '
        '通过穿行测试核实对相关流程的理解，检查预测基期数据，复核预测期和永续期计算及历史预测完成情况，'
        f'并与内部估值专家复核减值及敏感性测试计算（年报 PDF 第 {goodwill} 页）。[{sid}] |\n'
        f'| 非上市股权公允价值 | {year}年末，公允价值变动计入当期损益的非上市其他非流动金融资产为{current}元，'
        f'计入其他综合收益的非上市其他权益工具投资为{other}元。管理层选择估值方法、假设和参数。 | '
        '通过穿行测试核实对相关流程的理解。查阅新增投资文件，复核金融工具分类，'
        f'并与内部估值专家评估估值方法、关键财务指标和可比公司（年报 PDF 第 {valuation} 页）。[{sid}] |'
    )

_GOVERNANCE_MEETING = re.compile(
    r'(?m)^根据(?P<company>[^。\n]{4,44})(?P<year>20\d{2})年年度报告披露，公司建立了由股东大会、'
    r'董事会、监事会及经营管理层构成的法人治理结构，并设有董事会专门委员会以辅助决策。'
    r'报告期内，公司共召开(?P<annual>\d+)次年度股东大会和(?P<special>\d+)次临时股东大会；'
    r'召开(?P<board>\d+)次董事会会议及(?P<committees>\d+)次董事会专门委员会会议，'
    r'专门委员会对发展规划、财务审计、关联交易及员工持股计划等事项进行研究；'
    r'召开(?P<supervisory>\d+)次监事会会议，全体监事列席董事会会议以履行监督职责。\n\n'
    r'在权责划分与执行流程方面，年报指出公司股东大会、董事会、监事会和经营管理层“责权分明、协调运营、科学决策”，'
    r'且相关召集、召开程序符合《公司章程》及议事规则规定。此外，公司披露了内部控制审计报告，意见类型为“标准的无保留意见”'
    r'(?:。年报此处列示的是内控审计意见类型。非财务报告内部控制的核查范围和结论应以对应原件为准。'
    r'|，表明其内部控制制度在财务报告及相关非财务报告领域的有效性得到了独立验证，'
    r'佐证了其组织架构与治理机制在实际运行中的规范性与合理性。)\n\n'
    r'\[(?P<source>E-[0-9A-F]{12})\]$'
)


def _meeting_counts(pages):
    counts=set()
    for page in pages:
        text=match_compact(page['text'])
        if '公司治理活动开展情况如下' not in text:
            continue
        shareholders=re.search(r'召开了(\d+)次年度股东大?会和(\d+)次临时股东大?会',text)
        board=re.search(r'召开了(\d+)次董事会和(\d+)次董事会专门委员会会议',text)
        supervisory=re.search(r'召开了(\d+)次监事会会议。[^。]*全体监事全部列席公司的董事会会议',text)
        if shareholders and board:
            values=(*shareholders.groups(),*board.groups(),supervisory[1] if supervisory else '')
            counts.add((page['page'],values))
    return counts.pop() if len(counts)==1 else None


def _governance_meeting_replacement(match,target,filings):
    if match['company']!=target:
        return None
    year=match['year']
    next_year=str(int(year)+1)
    old=set()
    comparison=set()
    for sid,_,source,pages in filings:
        title=match_compact(get(source,'title'))
        cover=match_compact(''.join(p['text'] for p in pages if p['page']<=2))
        if title not in cover:
            continue
        if sid==match['source'] and title==match_compact(target+year+'年年度报告'):
            for page in pages:
                if '内部控制审计报告意见类型：标准的无保留意见' in match_compact(page['text']):
                    if counts:=_meeting_counts(pages):
                        old.add((sid,page['page'],*counts))
        if title==match_compact(target+next_year+'年年度报告') and (counts:=_meeting_counts(pages)):
            comparison.add((sid,*counts))
    opinion=_control_opinion(target,year,filings)
    if len(old)!=1 or not opinion:
        return None
    sid,opinion_summary,n,counts=old.pop()
    if counts!=tuple(match[k] for k in ('annual','special','board','committees','supervisory')):
        return None
    annual,special,board,committees,supervisory=counts
    audit,_,firm,page,_=opinion
    text=(f'{year}年，公司治理由股东大会、董事会、监事会及经营管理层分工。年报披露召开年度股东大会{annual}次、'
          f'临时股东大会{special}次、董事会{board}次、董事会专门委员会会议{committees}次、监事会{supervisory}次。'
          f'全体监事列席董事会会议。专门委员会研究事项包括财务审计、关联交易和员工持股计划（年报 PDF 第 {n} 页）。[{sid}]')
    if len(comparison)==1:
        later,later_page,(annual,special,board,committees,_)=comparison.pop()
        text+=(f'{next_year}年年报披露召开年度股东会{annual}次、临时股东会{special}次、董事会{board}次、'
               f'董事会专门委员会会议{committees}次（年报 PDF 第 {later_page} 页）。[{later}]')
    text+=(f'\n\n{year}年年报列示内部控制审计为标准无保留意见（PDF 第 {opinion_summary} 页）。[{sid}]'
           f'{firm}的独立意见覆盖{year}年12月31日的财务报告内部控制（审计报告 PDF 第 {page} 页）。[{audit}]')
    return text


_GOODWILL_HISTORICAL_BALANCE = re.compile(
    r'(?m)^截至(?P<year>20\d{2})年12月31日，合并报表商誉账面价值为人民币(?P<value>[\d,]+)元。'
    r'年报关键审计事项指出，减值测试涉及管理层对相关资产组未来现金流量和折现率的估计'
    r'（PDF 第 \d+ 页）。\[E-[A-F0-9]{12}\]$'
)
_GOODWILL_AMOUNT = r'\d{1,3}(?:,\d{3})+'
_GOODWILL_COMPARISON_HEADING = '**商誉账面余额对照（合并口径，人民币元）**'


def project_goodwill_comparison(section,target,sources,cutoff='',*,indexed_ids=None):
    """Compare adjacent issuer filings using identical consolidated balances and their note."""
    claim=_GOODWILL_HISTORICAL_BALANCE.search(section)
    if not claim or _GOODWILL_COMPARISON_HEADING in section:
        return section
    base=claim['year']
    annual=str(int(base)+1)
    interim=str(int(base)+2)
    dated_filings={
        annual+'年年度报告': (annual+'年12月31日',base+'年12月31日'),
        interim+'年半年度报告': (interim+'年6月30日',annual+'年12月31日'),
    }
    balance={}
    notes=set()
    for sid,_,document,native in _filings(sources,indexed_ids,cutoff):
        pages={p['page']:p['text'] for p in native}
        cover=match_compact(pages.get(1,''))
        for kind,(period,previous) in dated_filings.items():
            if match_compact(target+kind) not in cover:
                continue
            for n,raw in pages.items():
                body=match_compact(raw)
                if ('合并资产负债表'+period not in body
                        or '单位：元币种：人民币项目附注'+period+previous not in body):
                    continue
                for position in (n,n+1):
                    row=re.search(rf'(?m)^\s*商誉[ \t]+[七八]、\d+[ \t]+(?P<end>{_GOODWILL_AMOUNT})'
                                  rf'[ \t]+(?P<begin>{_GOODWILL_AMOUNT})[ \t]*$',pages.get(position,''))
                    if row:
                        balance.setdefault(kind,set()).add((sid,n,position,*row.groups()))
            if kind.startswith(annual):
                for n,raw in pages.items():
                    body=match_compact(raw)
                    note=re.search(
                        rf'商誉减值准备.{{0,70}}期初余额本期增加本期减少期末余额计提处置'
                        rf'(?P<rows>.*?)合计({_GOODWILL_AMOUNT})({_GOODWILL_AMOUNT})'
                        rf'({_GOODWILL_AMOUNT})({_GOODWILL_AMOUNT})\(3\)',body)
                    if note:
                        notes.add((sid,n,*note.groups()))
    year_rows=balance.get(annual+'年年度报告',set())
    half_rows=balance.get(interim+'年半年度报告',set())
    if len(year_rows)!=1 or len(half_rows)!=1 or len(notes)!=1:
        return section
    sid,head,n,year_end,year_begin=year_rows.pop()
    mid,mid_head,mid_n,half_end,half_begin=half_rows.pop()
    note_sid,note_page,_,begin,charge,disposal,end=notes.pop()
    def amount(value):
        return int(value.replace(',',''))
    if (note_sid!=sid or year_begin!=claim['value'] or half_begin!=year_end or half_end!=year_end
            or amount(begin)+amount(charge)-amount(disposal)!=amount(end)
            or amount(year_begin)-amount(year_end)!=amount(charge)):
        return section
    comparison=(
        f'\n\n{_GOODWILL_COMPARISON_HEADING}\n\n'
        '| 时点 | 商誉账面价值（元） | 原件 |\n'
        '| --- | ---: | --- |\n'
        f'| {base}年末 | {year_begin} | {annual}年报 PDF 第 {head}、{n} 页 [{sid}] |\n'
        f'| {annual}年末 | {year_end} | {annual}年报 PDF 第 {head}、{n} 页 [{sid}] |\n'
        f'| {interim}年6月末 | {half_end} | 半年报 PDF 第 {mid_head}、{mid_n} 页 [{mid}] |\n\n'
        f'{annual}年商誉净额减少{charge}元，与附注当期计提金额一致。附注另列处置转出的减值准备{disposal}元'
        f'（年报 PDF 第 {note_page} 页）。[{sid}]'
        '半年末余额与上年末相同，后续风险仍取决于相关资产组的实际经营表现和减值测试假设。'
    )
    return section[:claim.end()]+comparison+section[claim.end():]


def goodwill_comparison_is_verified(section,target,sources,cutoff='',*,indexed_ids=None):
    if _GOODWILL_COMPARISON_HEADING not in section:
        return True
    claim=_GOODWILL_HISTORICAL_BALANCE.search(section)
    if not claim:
        return False
    # Recreate the table and its interpretation from the same original pages.
    following=section[claim.end():]
    block=re.match(r'\n\n'+re.escape(_GOODWILL_COMPARISON_HEADING)+r'\n\n(?:\|[^\n]+\n){5}\n[^\n]+',following)
    if not block:
        return False
    seed=section[:claim.end()]+following[block.end():]
    return project_goodwill_comparison(seed,target,sources,cutoff,indexed_ids=indexed_ids)==section


def project_historical_risk_evidence(sections,target,sources,cutoff='',*,indexed_ids=None):
    """Attach narrow audit and balance-sheet evidence to the relevant historical claims."""
    if 3 in sections:
        legacy=sections[3]
        if ('### 历史遗留事项与核验边界' in legacy
                and '其后已核的具体案件及状态见第9章。' in legacy
                and '缺乏针对早期IPO前详细沿革、具体工商登记档案、税务清算证明及注销子公司潜在债务承接的详细记录' in legacy):
            scoped=legacy.replace('本次已核对的资料中尚未见到除重组外的其他重大历史遗留瑕疵，'
                                  '核验边界限于公开披露的财务与法律事实。','')
            sections={**sections,3:scoped}
    annual = _ANNUAL_RECAP.search(sections.get(3,''))
    control = _CONTROL_OVERREACH.search(sections.get(4,''))
    financial = _FINANCIAL_SCOPE.search(sections.get(4,''))
    governance = _GOVERNANCE_MEETING.search(sections.get(4,''))
    updated=dict(sections)
    filings=list(_filings(sources,indexed_ids,cutoff)) if annual or control or financial or governance else []
    if annual and (tax:=_TAX_RETURN.search(sections[3])):
        year=annual['year']
        proof=_annual_risk_evidence(target,year,annual['goodwill'],tax['rounded'],filings)
        opinion=_control_opinion(target,year,filings)
        if proof and opinion:
            sid,penalty,governance_page,balance,refund_page,amount=proof
            audit,_,firm,opinion_page,signing=opinion
            text=(
                f'{year}年年报的“近三年受证券监管机构处罚的情况说明”一栏勾选不适用（PDF 第 {penalty} 页）。[{sid}]'
                f'年报披露内控审计为标准无保留意见，专项治理自查未列整改事项（PDF 第 {governance_page} 页）。[{sid}]'
                f'{firm}的审计意见覆盖{year}年12月31日财务报告内部控制（审计报告 PDF 第 {opinion_page} 页）。[{audit}]'
                f'签章见报告 PDF 第 {signing} 页。[{audit}]\n\n'
                f'截至{year}年12月31日，合并报表商誉账面价值为人民币{annual["goodwill"]}元。'
                f'年报关键审计事项指出，减值测试涉及管理层对相关资产组未来现金流量和折现率的估计（PDF 第 {balance} 页）。[{sid}]\n\n'
            )
            body=sections[3][:annual.start()]+text+sections[3][annual.end():]
            body=_TAX_RETURN.sub(f'{year}年末其他应收款中列示增值税退税款{amount:,f}元'
                                 f'（年报 PDF 第 {refund_page} 页）。[{sid}]该款回收进度仍待核对。',body,count=1)
            recap=_GOODWILL_RECAP.search(body)
            goodwill=Decimal(annual['goodwill'].replace(',',''))
            if (recap and recap['year']==year and
                    (goodwill/100000000).quantize(Decimal(recap['rounded']),rounding=ROUND_HALF_UP)==Decimal(recap['rounded'])):
                body=body[:recap.start()]+'商誉减值测试及现金流预测的风险见本节前述年报披露。'+body[recap.end():]
            updated[3]=body
    if control and control['company']==target and (opinion:=_control_opinion(target,control['year'],filings)):
        sid,published,firm,page,signature=opinion
        date='{}年{}月{}日'.format(published[:4],int(published[5:7]),int(published[8:]))
        if date==control['date']:
            body=(
                f'{firm}就{control["year"]}年12月31日的财务报告内部控制出具审计意见。'
                f'该意见认为，公司在所有重大方面保持了有效的财务报告内部控制（报告 PDF 第 {page} 页）。[{sid}]'
                f'审计师对审计中注意到的非财务报告内部控制重大缺陷承担披露责任（同页）。[{sid}]'
                f'事务所签章见 PDF 第 {signature} 页。[{sid}]'
            )
            updated[4]=updated[4][:control.start()]+body+updated[4][control.end():]
    if financial and (replacement:=_financial_scope_replacement(financial,target,filings)):
        revised_match=_FINANCIAL_SCOPE.search(updated[4])
        updated[4]=updated[4][:revised_match.start()]+replacement+updated[4][revised_match.end():]
    if governance and (replacement:=_governance_meeting_replacement(governance,target,filings)):
        revised_match=_GOVERNANCE_MEETING.search(updated[4])
        updated[4]=updated[4][:revised_match.start()]+replacement+updated[4][revised_match.end():]
    if 3 in updated:
        updated[3]=project_goodwill_comparison(updated[3],target,sources,cutoff,indexed_ids=indexed_ids)
    return updated





_PERSONNEL_PENALTY = '近三年受证券监管机构处罚的情况说明'
_PERSONNEL_SECTION = re.compile(r'[一二三四五六七八九十]+、(董事(?:、监事)?和高级管理人员)的情况')


def _personnel_penalty_disclosures(target, sources, cutoff, indexed_ids):
    for sid,_,source,pages in _filings(sources,indexed_ids,cutoff):
        yearly=re.fullmatch(re.escape(match_compact(target))+r'(20\d{2})年年度报告',
                            match_compact(get(source,'title')))
        if not yearly or not any(match_compact(target+yearly[1]+'年年度报告') in match_compact(p['text'])
                                 for p in pages if p['page']<=2):
            continue
        headings=[(p['page'],m[1]) for p in pages if (m:=_PERSONNEL_SECTION.search(match_compact(p['text'])))]
        for p in pages:
            body=match_compact(p['text'])
            if _PERSONNEL_PENALTY+'□适用√不适用' not in body:
                continue
            n=p['page']
            earlier=[(page,group) for page,group in headings if 0<=n-page<=15]
            if not earlier:
                continue
            origin,group=max(earlier)
            year=yearly[1]
            scoped=(f'{year}年年报在“{group}的情况”下，将“{_PERSONNEL_PENALTY}”勾选为不适用'
                    f'（PDF 第 {origin}、{n} 页）。[{sid}]')
            yield year, sid, n, scoped, body


def project_personnel_penalty_scope(section, chapter, target, sources, cutoff='', *, indexed_ids=None):
    """Keep the annual checkbox within the personnel named in its heading."""
    if _PERSONNEL_PENALTY not in section and '近三年受证券监管机构处罚和' not in section:
        return section
    for year,sid,n,scoped,body in _personnel_penalty_disclosures(target,sources,cutoff,indexed_ids):
        if chapter==3:
            old=f'{year}年年报的“{_PERSONNEL_PENALTY}”一栏勾选不适用（PDF 第 {n} 页）。[{sid}]'
            recap=f'此外，{year}年年度报告明确说明近三年受证券监管机构处罚的情况为“不适用”。'
            if old in section:
                section=section.replace(old,scoped).replace(recap,'人员监管披露的适用范围见本章“历史遗留事项与核验边界”。')
        if chapter==7:
            old=f'年报在“{_PERSONNEL_PENALTY}”列示不适用（年报 PDF 第 {n} 页）。[{sid}]'
            section=section.replace(old,scoped)
            if '连续两次未亲自出席董事会会议的说明□适用√不适用' in body:
                old=f'年报将近三年受证券监管机构处罚和连续两次未亲自出席董事会会议的说明均列为“不适用”（年报 PDF 第 {n} 页）。[{sid}]'
                section=section.replace(old,scoped+
                    f'年报在董事履职部分将“连续两次未亲自出席董事会会议的说明”勾选为不适用（PDF 第 {n} 页）。[{sid}]')
    return section


def verified_personnel_penalty_summary(section, finding, target, sources, indexed_ids, cutoff=''):
    old=finding['text'].strip()
    citations=tuple(dict.fromkeys(finding.get('evidence_ids',())))
    cited=set(citations)
    label='人员监管披露的适用范围见本章“历史遗留事项与核验边界”。'
    if label not in section:
        return False
    for year,_,_,scoped,_ in _personnel_penalty_disclosures(target,sources,cutoff,indexed_ids & cited):
        sentence=f'此外，{year}年年度报告明确说明近三年受证券监管机构处罚的情况为“不适用”。'
        updated=old.removesuffix(sentence)+label+''.join(f'[{eid}]' for eid in citations)
        if old.endswith(sentence) and scoped in section and updated in section:
            return True
    return False


def scope_personnel_gap(field, section):
    if re.search(r'年报在“董事(?:、监事)?和高级管理人员的情况”下，将“'+_PERSONNEL_PENALTY+'”勾选为不适用',section):
        return field.replace('现有资料显示近三年无证券监管处罚，内控审计为标准无保留意见，但未排除隐性风险',
                             '年报勾选项限于相应任职人员，具体案件及责任主体仍待核实')
    return field


def verified_audit_scope_rewrite(section, finding, target, sources, indexed_ids, cutoff=''):
    """Replay the dated opinion while dropping an unsupported whole-business inference."""
    text = finding['text'].strip()
    citations = set(finding.get('evidence_ids',())) & indexed_ids
    if len(citations)!=1:
        return False
    source = next(iter(citations))
    governance = _GOVERNANCE_MEETING.fullmatch(text+f'\n\n[{source}]')
    if governance:
        filings=list(_filings(sources,indexed_ids,cutoff))
        revised=_governance_meeting_replacement(governance,target,filings)
        return bool(revised and revised in section)
    financial = _FINANCIAL_SCOPE.fullmatch(text+f'\n\n[{source}]')
    if financial:
        revised=_financial_scope_replacement(financial,target,list(_filings(sources,indexed_ids,cutoff)))
        return bool(revised and revised in section)
    old = text+f'[{source}]'
    match = _CONTROL_OVERREACH.fullmatch(old)
    if not match:
        return False
    annual = [(sid, pages) for sid,_,document,pages in _filings(sources,{source},cutoff)
              if match_compact(get(document,'title'))==match_compact(target+match['year']+'年年度报告')]
    if not any('内部控制审计报告意见类型：标准的无保留意见' in match_compact(p['text'])
               for _,pages in annual for p in pages):
        return False
    revised=project_historical_risk_evidence({4:old},target,sources,cutoff,indexed_ids=indexed_ids)[4]
    return revised!=old and revised in section.split('\n\n')
