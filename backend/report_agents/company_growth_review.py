"""Resolve historical income, cash flow and research comparisons to their original pages."""

import re
from decimal import Decimal
from urllib.parse import urlsplit

from .company_diligence import exchange
from .company_evidence import document_pages,get,source_body
from .company_source_review import evidence_id
from .company_text import match_compact


_AMOUNT = r'-?[\d,]+'
_FISCAL_HISTORY = re.compile(
    r'(?m)^按可比年度口径，(?P<first>20\d{2})年至(?P<year>20\d{2})年营业收入分别为[^。\n]+。'
    r'(?P=year)年营业成本为(?P<cost>[\d.]+)亿元，同比下降(?P<cost_yoy>[\d.]+)%，'
    r'管理费用和财务费用分别增长(?P<mgmt>[\d.]+)%和(?P<finance>[\d.]+)%。'
    r'研发投入为(?P<research>[\d.]+)亿元，占营业收入的(?P<ratio>[\d.]+)%，'
    r'其中资本化比例为(?P<capital>[\d.]+)%。(?P<refs>(?:\[E-[0-9A-F]{12}\])+)$'
)
_PLAN_RECAP = re.compile(
    r'(?P<plan>20\d{2})年员工持股计划对(?P<year>20\d{2})年度公司营收的考核门槛为'
    r'(?P<gate>[\d.]+)亿元，实际营收低于该门槛。\[E-[0-9A-F]{12}\]'
)
_ANNUAL_RECOVERY = re.compile(
    r'(?m)^(?P<year>20\d{2})年全年营业收入为(?P<sales>[\d.]+)亿元，较20\d{2}年略有回升。'
    r'归母净亏损(?P<net>[\d.]+)亿元，经营活动现金流量净额由负转正，达到(?P<cash>[\d.]+)亿元。'
    r'\[(?P<sid>E-[0-9A-F]{12})\]'
)
_LEGACY_GROWTH_LEAD = re.compile(
    r'(?m)^基于(?P<year>20\d{2})年年度报告数据，公司营业收入为[\d.]+亿元，同比下降[\d.]+%；'
    r'营业成本为(?P<cost>[\d.]+)亿元，同比下降(?P<cost_yoy>[\d.]+)%。'
    r'收入下降主要系外部宏观环境影响导致部分客户需求阶段性延后。管理费用同比增长(?P<mgmt>[\d.]+)%，'
    r'财务费用同比增长(?P<finance>[\d.]+)%。经营活动产生的现金流量净额为-[\d.]+亿元，较上年同期净流出扩大[\d.]+%。'
    r'研发投入合计(?P<research_amount>[\d,]+)元，占营业收入比例为(?P<ratio>[\d.]+)%，其中资本化比重为(?P<capital>[\d.]+)%。'
    r'对比(?P<plan>20\d{2})年员工持股计划设定的业绩考核目标，第三个解除限售期要求(?P<next>20\d{2})年度营业收入不低于(?P<gate>[\d.]+)亿元。'
    r'然而，(?P=next)年半年度报告显示，公司(?P=next)年1-6月营业收入为[\d.]+亿元，同比下降[\d.]+%；'
    r'归属于上市公司股东的净利润为-[\d.]+亿元，亏损同比扩大。'
    r'当前营收规模远低于全年考核门槛，且净利润持续为负，表明公司当期经营表现未能支撑既定的高增长预期，成长质量面临挑战。$'
)
_AUDIT_COMPARABILITY = re.compile(
    r'(?P<first>20\d{2})-(?P<last>20\d{2})年财务报表均出具标准无保留审计意见，'
    r'且期间未发生会计政策或重要会计估计变更，保证了数据口径的一致性。'
)
_AUDIT_CORRECTIONS = re.compile(
    r'安永华明会计师事务所连续三年出具标准无保留意见审计报告，确认'
    r'20\d{2}-(?P<year>20\d{2})年无会计政策重大变更或差错更正。'
)
_CASH_CAUSES = re.compile(
    r'(?m)^(?P<number>\d+\. )\*\*现金流恶化\*\*：经营活动现金流量净额由'
    r'(?P<first>20\d{2})年的(?P<a>[\d.]+)亿元转为(?P<second>20\d{2})年的(?P<b>-[\d.]+)亿元'
    r'及(?P<last>20\d{2})年的(?P<c>-[\d.]+)亿元，主要系交付成本增加及销售收现下降所致。$'
)
_OVERSEAS_NETWORK = re.compile(r'目前已有(?P<count>[1-9]\d*)家境外经营组织形成紧密协作的服务网络。')
_CAPITAL_TRANSFER = re.compile(r'(?P<year>20\d{2})年转增后增至(?P<later>[\d,]+)元')
_STAFFING_ATTRIBUTION = re.compile(
    r'(?P<first>20\d{2})年至(?P<last>20\d{2})年末，公司员工数量分别为'
    rf'(?P<a>{_AMOUNT})人、(?P<b>{_AMOUNT})人和(?P<c>{_AMOUNT})人，呈现缩减趋势，'
    r'其中(?P=last)年离职人员较多主要系业务调整所致。'
)


def _exchange_pages(sources, cutoff, *, require_cover=True):
    for source in sources:
        url = str(get(source,'url') or '')
        day = re.search(r'/(20\d{2}-\d{2}-\d{2})/',url)
        meta = get(source,'source_metadata') or {}
        if (not url.startswith('https://') or not exchange(source) or not day
                or (cutoff and day[1]>cutoff) or source_body(source)[1]=='discovery_summary'
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        pages = {p['page']:p['text'] for p in document_pages(source) if not p.get('native_text_issue')}
        if pages and (not require_cover or 1 in pages):
            yield evidence_id(source),pages


_HISTORY_TECH = (
    '公司在业务与技术发展方面持续推进平台化转型与全球化布局。'
    '核心产品YonBIP（用友商业创新平台）已进化为“数智平台+十大领域场景服务+大规模生态”的融合服务群，涵盖财务、人力、供应链等十大领域。'
    '公司拥有国家发改委批复的“企业智能云开发与应用国家地方联合工程研究中心”以及“企业云平台关键技术北京市工程实验室”。'
)
_OVERSEAS_ORIGIN=re.compile(r'在国际化方面，(?P<name>[^，]+?有限公司)于(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)'
                            r'成立，定位为(?P<business>企业管理软件及SaaS服务提供商)；')
_DOMESTIC_ORIGINS=re.compile(
    r'在国内区域及多元化业务布局上，(?P<records>[^。]+)。这些子公司的设立标志着公司在教育科技、区域软件服务及移动通信技术服务等领域的延伸。')
_INCORPORATION_DATE=re.compile(r'(?P<name>[^，]+?公司)成立于(?P<year>20\d{2})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日')


def project_operating_history_originals(section,target,sources,cutoff='',*,indexed_ids=None):
    """Date the technology milestones and bind incorporation claims to named entities."""
    from .company_governance_resolution import _related_trade_originals

    if indexed_ids is not None:
        sources=[source for source in sources if evidence_id(source) in indexed_ids]
    if _HISTORY_TECH in section:
        platform=[]; institutions=[]
        owner=match_compact(target)
        for sid,pages in _exchange_pages(sources,cutoff):
            cover=match_compact(pages[1])
            for page,text in pages.items():
                full=match_compact(text)
                year=re.search(re.escape(owner)+r'(20\d{2})年半年度报告',cover)
                if year and '用友bip3已进化成一个以数智平台+十大领域的场景服务+大规模生态为基本产品形态' in full:
                    platform.append((year[1],sid,page))
                year=re.search(re.escape(owner)+r'(20\d{2})年年度报告(?!摘要)',cover)
                if year and '国家发改委批复的企业智能云开发与应用国家地方联合工程研究中心、企业云平台关键技术北京市工程实验室' in full:
                    institutions.append((year[1],sid,page))
        overlap={year for year,_,_ in platform}&{year for year,_,_ in institutions}
        if len(overlap)==1:
            year=overlap.pop()
            _,interim,ip=min(row for row in platform if row[0]==year)
            _,annual,ap=min(row for row in institutions if row[0]==year)
            text=(f'{year}年半年报将用友BIP 3描述为由数智平台、十大领域场景服务和生态产品组成的服务群，'
                  f'覆盖财务、人力和供应链等领域（半年报 PDF 第 {ip} 页）。[{interim}]'
                  f'{year}年年报披露公司拥有国家发改委批复的企业智能云开发与应用国家地方联合工程研究中心，'
                  f'并列有企业云平台关键技术北京市工程实验室（年报 PDF 第 {ap} 页）。[{annual}]\n\n')
            section=section.replace(_HISTORY_TECH,text,1)
    foreign=_OVERSEAS_ORIGIN.search(section); domestic=_DOMESTIC_ORIGINS.search(section)
    if not foreign or not domestic:
        return section
    entities=list(_INCORPORATION_DATE.finditer(domestic['records']))
    if '，'.join(m[0] for m in entities)!=domestic['records']:
        return section
    expected={m['name']:f'{m["year"]}-{int(m["month"]):02}-{int(m["day"]):02}' for m in entities}
    expected[foreign['name']]=foreign['date']
    notices={row[1]:row[3] for row in _related_trade_originals(target,sources,cutoff,None) if row[0]=='notice'}
    matches=set()
    for source in sources:
        sid=evidence_id(source)
        if sid not in notices:
            continue
        located={}
        for page in document_pages(source):
            if page.get('native_text_issue'):
                continue
            text=match_compact(page['text'])
            for entity,when in expected.items():
                entry=re.search(r'公司名称'+re.escape(match_compact(entity))+r'[^。]{0,110}?成立时间'+
                                re.escape(when)+r'类型',text)
                if entry and (entity!=foreign['name'] or match_compact('业务性质'+foreign['business']) in text):
                    located.setdefault(entity,set()).add(page['page'])
        if all(len(located.get(name,()))==1 for name in expected):
            matches.add((sid,tuple((name,next(iter(located[name]))) for name in expected)))
    if len(matches)!=1:
        return section
    sid,pages=matches.pop()
    located=dict(pages)
    foreign_text=(f'{notices[sid]}的关联方资料列示，{foreign["name"]}于{foreign["date"]}成立，从事企业管理软件及SaaS服务'
                  f'（公告 PDF 第 {located[foreign["name"]]} 页）。[{sid}]')
    domestic_text='\n\n友车科技公告还列示了境内关联实体的成立日期。'+''.join(
        f'{m["name"]}成立于{m["year"]}年{m["month"]}月{m["day"]}日（公告 PDF 第 {located[m["name"]]} 页）。[{sid}]'
        for m in entities)+'\n\n'
    return section.replace(domestic[0],domestic_text,1).replace(foreign[0],foreign_text,1)


def _history_replacement(claim, target, originals):
    refs = set(re.findall(r'E-[0-9A-F]{12}',claim['refs']))
    financial_heading = re.compile(r'(?m)^\s*科目\s+本期数\s+上年同期数\s+变动比例[（(]%[）)]\s*$')
    rows = {}
    for sid,pages in originals:
        if sid not in refs or match_compact(target+claim['year']+'年年度报告') not in match_compact(pages[1]):
            continue
        for page,text in pages.items():
            if not financial_heading.search(text):
                continue
            matches = {}
            for field in ('营业收入','营业成本','管理费用','财务费用','研发费用','经营活动产生的现金流量净额'):
                row = re.search(rf'(?m)^\s*{field}\s+({_AMOUNT})\s+({_AMOUNT})\s+(-?[\d.]+)\s*$',text)
                if row:
                    matches[field]=tuple(Decimal(x.replace(',','')) for x in row.groups())
            if len(matches)==6:
                rows[(sid,page)]=(matches,pages)
    if len(rows)!=1:
        return None
    (sid,financial_page),(ledger,pages) = rows.popitem()
    cost, _, cost_yoy = ledger['营业成本']
    revenue, _, revenue_yoy = ledger['营业收入']
    cash, old_cash, _ = ledger['经营活动产生的现金流量净额']
    hundred_million = Decimal('100000000')
    if (f'{cost/hundred_million:.2f}'!=claim['cost'] or cost_yoy!=-Decimal(claim['cost_yoy'])
            or ledger['管理费用'][2]!=Decimal(claim['mgmt']) or ledger['财务费用'][2]!=Decimal(claim['finance'])
            or not cash<old_cash<0 or revenue_yoy>=0):
        return None
    expensed_and_capitalized = re.compile(
        rf'本期费用化研发投入(?P<expense>{_AMOUNT})本期资本化研发投入(?P<cap>{_AMOUNT})'
        rf'研发投入合计(?P<total>{_AMOUNT})研发投入总额占营业收入比例[（(]%[）)]{re.escape(claim["ratio"])}'
        rf'研发投入资本化的比重[（(]%[）)]{re.escape(claim["capital"])}')
    research = {}
    explanation = set()
    for page,text in pages.items():
        body = match_compact(text)
        amounts = expensed_and_capitalized.search(body)
        if amounts:
            total,expense,cap = (Decimal(amounts[key].replace(',','')) for key in ('total','expense','cap'))
            if total==expense+cap and f'{total/hundred_million:.2f}'==claim['research']:
                research[page]=(total,expense,cap)
        if all(phrase in body for phrase in (
                '营业收入变动原因说明：主要系受外部宏观环境影响，公司部分客户需求阶段性延后',
                '经营活动产生的现金流量净额变动原因说明：主要系销售商品提供劳务收到的现金同比下降所致')):
            explanation.add(page)
    if len(research)!=1 or len(explanation)!=1:
        return None
    research_page,(total,expense,cap)=research.popitem()
    explanation_page=explanation.pop()
    year=claim['year']
    return (
        f'{year}年营业收入{revenue/hundred_million:.2f}亿元，同比下降{abs(revenue_yoy):f}%，'
        f'营业成本{claim["cost"]}亿元，同比下降{claim["cost_yoy"]}%。'
        f'管理费用和财务费用分别增长{claim["mgmt"]}%和{claim["finance"]}%（年报 PDF 第 {financial_page} 页）。[{sid}]'
        f'公司将营收下降主要归因于部分客户需求延后，将当年经营现金净流出扩大主要归因于销售收现减少'
        f'（年报 PDF 第 {explanation_page} 页）。[{sid}]\n\n'
        f'年报另列{year}年研发投入{total:,f}元，其中费用化投入{expense:,f}元、资本化投入{cap:,f}元。'
        f'研发投入占营业收入{claim["ratio"]}%，资本化比例{claim["capital"]}%（年报 PDF 第 {research_page} 页）。[{sid}]'
        f'同年度利润表研发费用为{ledger["研发费用"][0]:,f}元（年报 PDF 第 {financial_page} 页）。[{sid}]'
    )


def _plan_replacement(claim,target,originals):
    plan,year,gate=(claim[k] for k in ('plan','year','gate'))
    matches=set()
    for sid,pages in originals:
        cover=match_compact(pages[1])
        if not all(x in cover for x in (match_compact(target),plan+'年度员工持股计划','第三个锁定期届满')):
            continue
        for n,text in pages.items():
            body=match_compact(text)
            if not (f'第三个考核期{year}年{year}年度公司营业收入不低于{gate}亿元' in body):
                continue
            result=re.search(rf'{year}年度公司营业收入([\d.]+)亿元，未达成第三个考核期公司层面业绩考核目标',
                             match_compact(pages.get(n+1,'')))
            if result and Decimal(result[1])<Decimal(gate):
                matches.add((sid,n,result[1]))
    if len(matches)!=1:
        return None
    sid,n,actual=matches.pop()
    return (
        f'{plan}年员工持股计划第三个考核期的公司层面门槛为{year}年度营收{gate}亿元'
        f'（届满公告 PDF 第 {n} 页）。[{sid}]公告列示全年营收{actual}亿元，公司层面目标未达成'
        f'（PDF 第 {n+1} 页）。[{sid}]'
    )


def _annual_recovery_text(target,year,originals,*,expected=None):
    results=set()
    for sid,pages in originals:
        if expected and sid!=expected['sid']:
            continue
        if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        for number,text in pages.items():
            if '主要会计数据' not in text and '经营活动产生的现金流量净额' not in text:
                continue
            values=[]
            for concept in ('营业收入','归属于上市公司股东的净利润','经营活动产生的现金流量净额'):
                found=re.search(rf'(?m)^\s*{concept}[ \t]+({_AMOUNT})[ \t]+({_AMOUNT})',text)
                if not found:
                    break
                values.append(tuple(Decimal(raw.replace(',','')) for raw in found.groups()))
            if len(values)==3:
                (sales,past_sales),(income,_),(cash,past_cash)=values
                if sales>past_sales>0 and income<0 and cash>0>past_cash:
                    growth=f'{(sales/past_sales-1)*100:.2f}'
                    results.add((sid,number,*[f'{value/100000000:.2f}' for value in (sales,abs(income),cash)],growth))
    if len(results)!=1:
        return None
    sid,page,sales,net,cash,growth=results.pop()
    if expected and (sales,net,cash)!=(expected['sales'],expected['net'],expected['cash']):
        return None
    return (f'{year}年全年营业收入为{sales}亿元，同比增长{growth}%。'
            f'归母净亏损{net}亿元，经营活动现金流量净额由负转正，达到{cash}亿元（年报 PDF 第 {page} 页）。[{sid}]')


def _legacy_growth_lead_text(claim,target,originals):
    annual={**claim.groupdict(),
            'research':f'{Decimal(claim["research_amount"].replace(",",""))/100000000:.2f}',
            'refs':''.join(f'[{sid}]' for sid,_ in originals)}
    prior=_history_replacement(annual,target,originals)
    newest=_annual_recovery_text(target,claim['next'],originals)
    plan=_plan_replacement({'plan':claim['plan'],'year':claim['next'],'gate':claim['gate']},target,originals)
    if not (prior and newest and plan):
        return None
    return prior+'\n\n'+newest+' '+plan


def _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
    owner=match_compact(target)
    months=('一','二','三','四','五','六','七','八','九','十','十一','十二')
    for source in sources:
        sid=evidence_id(source)
        meta=get(source,'source_metadata') or {}
        if ((indexed_ids is not None and sid not in indexed_ids) or '募集说明书' not in str(get(source,'title') or '')
                or source_body(source)[1]=='discovery_summary'
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        cover=pages.get(1,'')
        signed=re.search(r'([二〇零一三四五六七八九]{4})年(十[一二]?|[一二三四五六七八九])月$',cover)
        if '发行人'+owner not in cover or not signed:
            continue
        year=signed[1].translate(str.maketrans('〇零一二三四五六七八九','00123456789'))
        if cutoff and cutoff[:7]<=f'{year}-{months.index(signed[2])+1:02}':
            continue
        yield sid,pages


def _prospectus_audit_scope(claim,target,originals):
    years=range(int(claim['first']),int(claim['last'])+1)
    if len(years)!=3:
        return None
    owner=match_compact(target)
    matches=set()
    for sid,pages in originals:
        for n,text in pages.items():
            if '近三年财务报告审计情况' not in text:
                continue
            following=pages.get(n+1,'')
            corporate_changes=following+pages.get(n+2,'')
            header=rf'^{re.escape(owner)}20\d{{2}}年度[^。]{{0,48}}?募集说明书{n+1}'
            audited=text+re.sub(header,'',following,count=1)
            years_confirmed=all(
                re.search(rf'安永华明会计师事务所[^。]{{0,120}}?发行人{year}年的资产负债表、利润表及现金流量表'
                          r'进行了审计，并出具了标准无保留的审计意见',audited)
                and f'{year}年度，公司未发生会计政策变更' in following
                and f'{year}年度，公司未发生会计估计变更' in following
                for year in years
            )
            if years_confirmed and '财务报表合并范围及变动情况' in following and '处置子公司' in corporate_changes:
                matches.add((sid,n))
    if len(matches)!=1:
        return None
    sid,n=matches.pop()
    return (
        f'{claim[0].split("，且",1)[0]}（募集说明书 PDF 第 {n}、{n+1} 页）。[{sid}]'
        f'发行人分年披露会计政策及会计估计未发生变更，并单列合并范围内新增及处置子公司的变化'
        f'（募集说明书 PDF 第 {n+1}、{n+2} 页）。[{sid}]跨年比较还需考虑合并范围变动及其影响。'
    )


def _prospectus_cash_causes(claim,originals):
    first,second,last=(claim[key] for key in ('first','second','last'))
    if int(last)!=int(second)+1 or int(second)!=int(first)+1:
        return None
    amount=r'(-?[\d,]+\.\d{2})'
    row=re.compile(rf'{first}-{last}年度，发行人经营活动产生的现金流量净额分别为{amount}万元、'
                   rf'{amount}万元和{amount}万元')
    expected=(claim['a'],claim['b'],claim['c'])
    matches=set()
    for sid,pages in originals:
        for n,text in pages.items():
            figures=row.search(text)
            if not figures or tuple(f'{Decimal(v.replace(",",""))/10000:.2f}' for v in figures.groups())!=expected:
                continue
            if all(phrase in text for phrase in (
                f'{second}年度经营活动产生的现金流量净额由正转负，主要系公司交付实施成本增加',
                f'{last}年度，公司营收下滑，销售商品、提供劳务收到的现金规模下降，但交付成本未显著下降',
            )):
                matches.add((sid,n))
    if len(matches)!=1:
        return None
    sid,n=matches.pop()
    return (
        f'{claim["number"]}**经营现金流**：发行人将{second}年经营现金流转负主要归因于交付实施支出上升。'
        f'{last}年销售收现下降，交付成本未明显下降，净流出进一步扩大（募集说明书 PDF 第 {n} 页）。[{sid}]'
    )


def _prospectus_capital_events(claim,originals):
    year=claim['year']
    later=re.escape(claim['later'])
    transfer=re.compile(
        rf'{year}年(?P<month>\d{{1,2}})月，发行人召开股东大会决定[^。]{{1,240}}?转增股本[^。]*。'
        r'转增完成后，发行人的注册资本变更为(?P<shares>[\d,]+)元，股本总额变更为(?P=shares)股。'
    )
    cancellation=re.compile(
        rf'(?P<date>{int(year)+1}年\d{{1,2}}月)，发行人[^。]{{1,100}}?'
        rf'(?P<cancelled>[\d,]+)股限制性股票实施回购注销。注销完成后，发行人的注册资本变更为{later}元，股本总额变更为{later}股。'
    )
    matches=set()
    for sid,pages in originals:
        for n,text in pages.items():
            first,last=transfer.search(text),cancellation.search(text)
            if first and last and first.end()<last.start() and first['shares']!=claim['later']:
                matches.add((sid,n,first['month'],first['shares'],last['date'],last['cancelled']))
    if len(matches)!=1:
        return None
    sid,n,month,shares,date,cancelled=matches.pop()
    return (f'{year}年{month}月通过转增股本安排，完成后股本为{shares}股。'
            f'{date}回购注销{cancelled}股限制性股票后，股本为{claim["later"]}股'
            f'（募集说明书 PDF 第 {n} 页）[{sid}]')


def align_historical_staffing(section,target,sources,cutoff='',*,indexed_ids=None):
    claim=_STAFFING_ATTRIBUTION.search(section)
    if not claim or int(claim['last'])-int(claim['first'])!=2:
        return section
    first,last=claim['first'],claim['last']
    a,b,c=(claim[key] for key in ('a','b','c'))
    matches=set()
    for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        for n,text in pages.items():
            if (f'{first}-{last}年末，发行人人员数量分别为{a}、{b}和{c}' in text
                    and f'{last}年离职人员较多，主要系发行人根据目前业务发展情况对团队进行的调整' in text):
                matches.add((sid,n))
    if len(matches)!=1:
        return section
    sid,n=matches.pop()
    prior,latest=(int(x.replace(',','')) for x in (b,c))
    if latest>=prior:
        return section
    revised=(f'发行人披露，{first}年至{last}年末员工人数分别为{a}人、{b}人和{c}人，'
             f'{last}年末比上年末净减{prior-latest:,}人。发行人在风险说明中将当年离职较多归因于团队调整'
             f'（募集说明书 PDF 第 {n} 页）。[{sid}]人员数量为各期末存量，'
             '核对离职人数及岗位影响还需同期离职统计。')
    return section[:claim.start()]+revised+section[claim.end():]


def _annual_correction_scope(claim,target,originals):
    matches=set()
    for sid,pages in originals:
        if match_compact(target+claim['year']+'年年度报告') not in match_compact(pages[1]):
            continue
        for n,text in pages.items():
            flat=match_compact(text)
            if all(re.search(label+r'[□☐]适用[√☑]不适用',flat) for label in (
                    '公司对会计政策[、及]会计估计变更原因及影响的分析说明',
                    '公司对重大会计差错更正原因及影响的分析说明')):
                matches.add((sid,n))
    if len(matches)!=1:
        return None
    sid,n=matches.pop()
    return (f'{claim["year"]}年年报的会计政策或估计变更、重大会计差错更正分析均列为不适用'
            f'（年报 PDF 第 {n} 页）。[{sid}]')


def _overseas_network_snapshot(claim,target,originals):
    matches=set()
    for sid,pages in originals:
        cover=match_compact(pages[1])
        year=re.search(r'20\d{2}(?=年年度股东大会会议资料)',cover)
        if not year or match_compact(target)+year[0]+'年年度股东大会会议资料' not in cover:
            continue
        for n,page in pages.items():
            text=match_compact(page)
            if re.search(rf'目前{claim["count"]}家境外经营组织形成了?紧密协作的服务网络',text):
                matches.add((sid,n,year[0]))
    if len(matches)!=1:
        return None
    sid,n,year=matches.pop()
    return (f'公司在{year}年年度股东大会会议资料中披露，当时已有{claim["count"]}家境外经营组织'
            f'（会议资料 PDF 第 {n} 页）。[{sid}]')


_SHAREHOLDER_PROFIT_RECAP = re.compile(
    r'(?m)^此外，(?:控股股东(?P<older>[^。\n]+?)(?P<year1>20\d{2})年净利润为(?P<profit1>-[\d.]+)亿元，提示集团层面盈利压力。|'
    r'(?P<current>[^。\n]+?)(?P<year2>20\d{2})年度净利润为(?P<profit2>-[\d.]+)亿元。'
    r'该数来自控股股东自身财务资料（募集说明书 PDF 第 \d+ 页）。\[E-[0-9A-F]{12}\])'
    r'尽管[^\n。]+（子公司）和[^\n。]+（参股）20\d{2}年均有正向净利润贡献，但母公司整体尚未体现稳定高增长态势。$'
)
_RECENT_GROWTH_RECAP = re.compile(
    r'基于现有证据，公司成长质量表现为“规模温和增长、结构优化、盈利承压”。'
    r'(?P<year>20\d{2})年前三季度营业收入(?P<sales>[\d.]+)亿元，同比增长(?P<growth>[\d.]+)%，'
    r'其中云服务收入增速（(?P<cloud>[\d.]+)%）略高于整体，订阅收入同比增长(?P<subscription>[\d.]+)%，'
    r'毛利率提升至(?P<margin>[\d.]+)%（同比增(?P<improvement>[\d.]+)个百分点）'
    r'(?:，反映高毛利业务占比提升)?。然而，归属于上市公司股东的净亏损额为(?P<loss>[\d.]+)亿元，'
    r'(?:虽)?同比减亏(?P<improvement_net>[\d.]+)亿元，(?:但尚未实现盈利拐点|公司仍为亏损)。'
    r'(?:\[(?P<sid>E-[0-9A-F]{12})\])?'
)
_LEGACY_COMMITMENT_AND_GROWTH = re.compile(
    r'资本承诺方面，截至(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)，资本承诺为(?P<capital>[\d,.]+)万元，'
    r'投资承诺为(?P<investment>[\d,.]+)万元，显示大规模新增投资或对外股权投资活动趋于平静。'
    r'由于缺乏(?P<old>20\d{2})年完整审计财务数据对比，且部分期间数据缺失，'
    r'无法完全量化评估长期内生成长趋势，但近期数据显示公司正处于由规模扩张向质量效益转型的关键阶段。'
)


def verified_growth_quality_rewrite(section,finding,target,sources,indexed_ids,cutoff=''):
    """Reconcile the full archived growth discussion against its public originals."""
    from .company_commitments import _commitment_report_table, _disclosed_commitments
    from .company_history import project_growth_cost_comparison, project_history_subsidy
    from .company_management import iso

    old=finding['text'].strip()
    lead=_LEGACY_GROWTH_LEAD.search(old)
    commitment=_LEGACY_COMMITMENT_AND_GROWTH.search(old)
    if not (lead and commitment):
        return False
    originals=[(sid,pages) for sid,pages in _exchange_pages(sources,cutoff) if sid in indexed_ids]
    annual_year=lead['next']
    annual_lead=_annual_recovery_text(target,annual_year,originals)
    if not annual_lead or annual_lead not in section:
        return False
    annual_ref=re.search(r'\[(E-[0-9A-F]{12})\]$',annual_lead)
    number=re.search(r'年报 PDF 第 (\d+) 页',annual_lead)
    overview=next((pages[int(number[1])] for sid,pages in originals if sid==annual_ref[1]),'')
    if not all(f'{year}年' in overview for year in (commitment['old'],lead['year'],annual_year)):
        return False
    evidence=[row for row in _disclosed_commitments(target,sources,indexed_ids,cutoff)
              if iso(row[2])==iso(commitment['date'])
              and f'{row[4]/10000:.2f}'==f'{Decimal(commitment["capital"].replace(",","")):.2f}'
              and Decimal(commitment['investment'].replace(',',''))*10000==row[6]
              and _commitment_report_table(row) in section]
    if len(evidence)!=1:
        return False
    reviewed=align_growth_disclosures(old,target,sources,cutoff,indexed_ids=indexed_ids)
    reviewed=project_growth_cost_comparison(reviewed,target,sources,cutoff,indexed_ids=indexed_ids)
    reviewed=project_history_subsidy(reviewed,target,sources,cutoff,indexed_ids=indexed_ids)
    revised=reviewed.replace(commitment[0],
        f'两期承诺事项及未列示项目见前表。{annual_year}年报已列示{commitment["old"]}—{annual_year}年主要财务指标。'
        f'判断长期成长质量仍需结合业务构成和经营现金流。[{annual_ref[1]}]',1)
    return revised!=old and revised in section


def _recent_growth_scope(claim,target,originals):
    year=claim['year']
    matches={}
    required=(
        f'同比增长{claim["growth"]}%，其中，云服务业务实现收入',
        f'同比增长{claim["cloud"]}%，订阅收入同比增长{claim["subscription"]}%',
        f'公司前三季度毛利率为{claim["margin"]}%，同比提升{claim["improvement"]}个百分点',
    )
    for sid,pages in originals:
        if not re.search(re.escape(match_compact(target+year+'年第三季度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        for page,text in pages.items():
            body=match_compact(text)
            sales=re.search(r'前三季度实现营业收入([\d,]+)万元',body)
            loss=re.search(r'前三季度归属于上市公司股东的净亏损额为([\d,]+)万元，同比减亏([\d,]+)万元',body)
            if not sales or not loss or not all(term in body for term in required):
                continue
            reported=tuple(f'{Decimal(number.replace(",",""))/10000:.2f}' for number in (sales[1],*loss.groups()))
            if reported==(claim['sales'],claim['loss'],claim['improvement_net']):
                matches.setdefault((page,body),set()).add(sid)
    if len(matches)!=1:
        return None
    (page,_),aliases=next(iter(matches.items()))
    sid=claim['sid'] if claim['sid'] in aliases else min(aliases)
    return (f'{year}年前三季度营业收入{claim["sales"]}亿元，同比增长{claim["growth"]}%。'
            f'云服务收入同比增长{claim["cloud"]}%，订阅收入同比增长{claim["subscription"]}%。'
            f'毛利率为{claim["margin"]}%，同比增加{claim["improvement"]}个百分点。'
            f'归母净亏损{claim["loss"]}亿元，同比收窄{claim["improvement_net"]}亿元'
            f'（三季报 PDF 第 {page} 页）。[{sid}]订阅收入增速快于整体营收，同期公司仍为亏损。')


def _shareholder_profit_scope(claim,prospectuses):
    shareholder=claim['older'] or claim['current']
    year=claim['year1'] or claim['year2']
    profit=claim['profit1'] or claim['profit2']
    matches={(sid,page) for sid,pages in prospectuses for page,body in pages.items()
             if all(term in body for term in ('控股股东及实际控制人情况','名称：'+match_compact(shareholder),
                 year+'年度营业收入',f'净利润为{profit}亿元'))}
    if len(matches)!=1:
        return None
    sid,page=matches.pop()
    return (f'根据募集说明书，控股股东{shareholder}{year}年度净利润为{profit}亿元'
            f'（募集说明书 PDF 第 {page} 页）。[{sid}]本章的上市公司成长指标取合并报表。'
            '上市公司单体业绩及参控股企业对合并结果的影响，需结合各自报表及合并抵销明细核对。')


def align_growth_disclosures(section,target,sources,cutoff='',*,indexed_ids=None):
    """Give each metric and full-year incentive outcome a direct original locator."""
    historical,plan=_FISCAL_HISTORY.search(section),_PLAN_RECAP.search(section)
    scope,corrections=_AUDIT_COMPARABILITY.search(section),_AUDIT_CORRECTIONS.search(section)
    cash,capital=_CASH_CAUSES.search(section),_CAPITAL_TRANSFER.search(section)
    overseas=_OVERSEAS_NETWORK.search(section)
    shareholder=_SHAREHOLDER_PROFIT_RECAP.search(section)
    recovery=_ANNUAL_RECOVERY.search(section)
    legacy=_LEGACY_GROWTH_LEAD.search(section)
    recent=_RECENT_GROWTH_RECAP.search(section)
    if not any((historical,plan,scope,corrections,cash,capital,overseas,shareholder,recovery,legacy,recent)):
        return section
    originals = [row for row in _exchange_pages(sources,cutoff) if indexed_ids is None or row[0] in indexed_ids]
    revisions=[]
    if recovery and (updated:=_annual_recovery_text(target,recovery['year'],originals,expected=recovery)):
        revisions.append((recovery.start(),recovery.end(),updated))
    if legacy and (updated:=_legacy_growth_lead_text(legacy,target,originals)):
        revisions.append((legacy.start(),legacy.end(),updated))
    if recent and (updated:=_recent_growth_scope(recent,target,originals)):
        revisions.append((recent.start(),recent.end(),updated))
    for match,get_text in ((plan,_plan_replacement),(historical,_history_replacement),
                           (corrections,_annual_correction_scope),(overseas,_overseas_network_snapshot)):
        if match and (updated:=get_text(match,target,originals)):
            revisions.append((match.start(),match.end(),updated))
    if scope or cash or capital or shareholder:
        prospectuses=list(_issuer_prospectus_pages(sources,target,cutoff,indexed_ids))
        if scope and (updated:=_prospectus_audit_scope(scope,target,prospectuses)):
            revisions.append((scope.start(),scope.end(),updated))
        if cash and (updated:=_prospectus_cash_causes(cash,prospectuses)):
            revisions.append((cash.start(),cash.end(),updated))
        if capital and (updated:=_prospectus_capital_events(capital,prospectuses)):
            revisions.append((capital.start(),capital.end(),updated))
        if shareholder and (updated:=_shareholder_profit_scope(shareholder,prospectuses)):
            revisions.append((shareholder.start(),shareholder.end(),updated))
    for start,end,text in sorted(revisions,reverse=True):
        section=section[:start]+text+section[end:]
    return section



_HISTORY_BUYBACKS = re.compile(
    r'在股份回购方面，(?P<first>20\d{2}年\d{1,2}月)披露方案拟回购(?P<low>\d+)亿至(?P<high>\d+)亿元，'
    r'已回购(?P<older>[\d,]+)股；(?P<last>20\d{2}年\d{1,2}月)披露方案拟回购(?P<recent_low>[\d,]+)万至'
    r'(?P<recent_high>[\d,]+)万元，报告期内已回购(?P<recent>[\d,]+)股。'
)
_HISTORY_PROJECT_PAYMENT = re.compile(
    r'重大产业项目方面，(?P<project>[^。\n]+?)工程设计等相关合同总金额共计(?P<amount>[\d,]+)元，'
    r'截至(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)已支付(?P<paid>[\d,]+)元。'
)
_HISTORY_AI_OUTCOMES = re.compile(
    r'(?P<year>20\d{2})年前三季度，公司深化“AI至上”战略，发布用友BIP (?P<release>\d+)，'
    r'AI相关合同签约金额达(?P<contracts>[\d.]+)亿元（同比增(?P<contract_growth>[\d.]+)%），'
    r'云服务ARR为(?P<arr>[\d.]+)亿元，海外业务收入同比增长(?P<overseas_growth>[\d.]+)%，'
    r'显示业务重心向智能化与国际化迁移。'
)
_HISTORY_ACQUISITIONS = re.compile(
    r'(?m)^(?P<order>\d+\. \*\*(?P<year1>20\d{2})年\*\*：)通过非同一控制下企业合并取得'
    r'(?P<target>[^。\n]+?)(?P<interest>[\d.]+)%股权（对价(?P<combined>[\d,]+)万元）、'
    r'(?P<second>[^。\n]+?)100%股权（对价(?P<price2>[\d,]+)万元）；(?P<rest1>子公司受让[^\n]+)\n'
    r'(?P<order2>\d+\. \*\*(?P<year2>20\d{2})年\*\*：)(?P<rest2>取得[^\n]+)\n'
    r'(?P<order3>\d+\. \*\*(?P<year3>20\d{2})年\*\*：)无重大合并范围变动。$'
)
_HISTORICAL_BOND_REGISTRATION = re.compile(
    r'(?m)^(?P<label>\d+\. \*\*(?P<year>20\d{2})年\*\*：)募集说明书列示科技创新债券注册额度'
    r'(?P<amount>[\d.]+)亿元，(?=该期拟发行[\d.]+亿元（PDF 第 1 页）。\[E-[0-9A-F]{12}\])'
)
_HISTORICAL_SUBSIDIARY_CAPITAL = re.compile(
    r'此外，公司通过设立或投资等方式完成了部分境内外子公司的架构搭建，如(?P<overseas>[^（。\n]+)'
    r'（(?P<place>[^，\n]+)，注册资本(?P<overseas_capital>[\d,]+)美元，用友网络直接持股100%）'
    r'和(?P<domestic>[^（。\n]+)（注册资本(?P<domestic_capital>[\d,]+)元，用友网络合计持股100%）。'
)


def _subsidiary_capital_periods(section,target,sources,cutoff,indexed_ids):
    claim=_HISTORICAL_SUBSIDIARY_CAPITAL.search(section)
    if not claim:
        return section
    overseas,place,domestic=(match_compact(claim[key]) for key in ('overseas','place','domestic'))
    overseas_row=re.compile(re.escape(overseas)+r'[^。]{0,80}?'+re.escape(place)+r'美元([\d,]+)[^。]{0,60}?100通过设立或投资')
    domestic_row=re.compile(re.escape(domestic)+r'[^。]{0,60}?'+re.escape(claim['domestic_capital'])
                          +r'[^。]{0,64}?(\d{2})(\d{2})通过设立或投资')
    periods={}
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        period=re.search(re.escape(match_compact(target))+r'(20\d{2})年(半年度|年度)报告(?!摘要)',match_compact(pages[1]))
        if not period:
            continue
        for page,text in pages.items():
            body=match_compact(text)
            foreign,local=overseas_row.search(body),domestic_row.search(body)
            if foreign and local and sum(map(int,local.groups()))==100 and '企业集团的构成' in body:
                periods.setdefault(period.groups(),set()).add((sid,page,foreign[1],*local.groups()))
    results=[]
    for (year,kind),half in periods.items():
        annual=periods.get((year,'年度'),set())
        if kind!='半年度' or len(half)!=1 or len(annual)!=1:
            continue
        first,latest=next(iter(half)),next(iter(annual))
        if first[2]==claim['overseas_capital'] and first[2]!=latest[2] and first[3:]==latest[3:]:
            results.append((year,first,latest))
    if len(results)!=1:
        return section
    year,(half,half_page,original,_,_),(annual,annual_page,latest,direct,indirect)=results[0]
    new=(f'{year}年半年报列{claim["overseas"]}注册资本为{original}美元'
         f'（半年报 PDF 第 {half_page} 页）。[{half}]同年度年报列其期末注册资本为{latest}美元，'
         f'上市公司直接持股100%。同一张年报附表列{claim["domestic"]}注册资本为{claim["domestic_capital"]}元，'
         f'直接持股{direct}%、间接持股{indirect}%（年报 PDF 第 {annual_page} 页）。[{annual}]')
    return section[:claim.start()]+new+section[claim.end():]


def _bond_registration_scope(section,target,sources,cutoff,indexed_ids):
    claim=_HISTORICAL_BOND_REGISTRATION.search(section)
    if not claim:
        return section
    year=claim['year']
    approvals=set()
    for source in sources:
        sid=evidence_id(source)
        if (indexed_ids is not None and sid not in indexed_ids) or source_body(source)[1]=='discovery_summary':
            continue
        try:
            href=urlsplit(str(get(source,'url') or ''))
        except ValueError:
            continue
        if href.scheme!='https' or href.username or href.hostname not in {'www.nafmii.org.cn','nafmii.org.cn'}:
            continue
        archive=re.search(r'/(20\d{2})(0[1-9]|1[0-2])/',href.path)
        if cutoff and (not archive or cutoff[:7]<=f'{archive[1]}-{archive[2]}'):
            continue
        pages={row['page']:match_compact(row['text']) for row in document_pages(source) if not row.get('native_text_issue')}
        lead=pages.get(1,'')
        docket=re.search(rf'中市协注〔{year}〕mtn(\d+)号接受注册通知书'+re.escape(match_compact(target))+'：',lead)
        amount=re.search(r'本次注册基础品种为中期票据，注册金额为([\d.]+)亿元',lead)
        if not docket or not amount or Decimal(amount[1])!=Decimal(claim['amount']):
            continue
        for page,raw in pages.items():
            signed=re.search(rf'中国银行间市场交易商协会({year}年\d{{1,2}}月\d{{1,2}}日)$',raw)
            if signed:
                approvals.add((sid,page,signed[1],docket[1]))
    if len(approvals)!=1:
        return section
    sid,page,date,number=approvals.pop()
    pages='1' if page==1 else f'1、{page}'
    new=(f'{claim["label"]}{date}，中国银行间市场交易商协会出具接受注册通知书'
         f'（中市协注〔{year}〕MTN{number}号），注册金额为{claim["amount"]}亿元'
         f'（接受注册通知书 PDF 第 {pages} 页）。[{sid}]募集说明书列示')
    return section[:claim.start()]+new+section[claim.end():]


def _history_acquisitions(claim,target,sources,cutoff,indexed_ids):
    proposals=set()
    entity=match_compact(claim['target'])
    combined=claim['combined']
    events=re.fullmatch(r'子公司受让([^（]+)（对价([\d,]+)万元）。同年\d{1,2}月，处置([^。]+?)([\d.]+)%股权，不再纳入合并范围。',claim['rest1'])
    additions=re.fullmatch(
        r'取得([^。\n]+?)100%股权（对价([\d,.]+)万元）、([^。\n]+?)100%股权（对价([\d,.]+)万元）。'
        r'新设([^、]+)、([^及]+)及([^；]+)；同时注销([^和]+)和([^。]+)。',claim['rest2'])
    if not (events and additions):
        return None
    for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        for page,body in pages.items():
            amounts=re.search(rf'取得了{re.escape(entity)}[^。]{{0,75}}?共支付对价人民币{re.escape(combined)}万元，'
                              r'其中(?P<direct>[^，。]+?股权收购款人民币[\d,]+万元)，'
                              r'(?P<related>[^，。]+?购买[^，。]+?股权人民币[\d,]+万元)，'
                              r'(?P<increase>发行人向[^，。]+?增资人民币[\d,]+万元)',body)
            other=pages.get(page+1,'')
            continued=pages.get(page+2,'')
            if (not amounts or not all(match_compact(term) in other for term in (
                    claim['second'],claim['price2'],'非同一控制下企业合并','处置子公司',*events.groups(),
                    additions[1],additions[2],additions[3].removesuffix('有限公司'),additions[4]))
                    or not all(match_compact(term) in continued for term in additions.groups()[4:])
                    or '注销子公司' not in continued):
                continue
            amounts_sum=sum(int(num.replace(',','')) for num in re.findall(r'人民币([\d,]+)万元',amounts[0].split('其中',1)[1]))
            if amounts_sum==int(combined.replace(',','')):
                proposals.add((sid,page,*amounts.groups()))
    if len(proposals)!=1:
        return None
    year=claim['year3']
    filings=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        checked={n:match_compact(raw) for n,raw in pages.items()}
        for n,body in checked.items():
            if (all(term+'□适用√不适用' in body for term in ('非同一控制下企业合并','同一控制下企业合并'))
                    and '反向购买□适用√不适用' in checked.get(n+1,'')
                    and '本期是否存在丧失子公司控制权的交易或事项□适用√不适用' in checked.get(n+2,'')
                    and re.search(r'其他原因导致的合并范围变动[^：]+：□适用√不适用',checked.get(n+2,''))):
                filings.add((sid,n))
    if len(filings)!=1:
        return None
    sid,page,direct,related,increase=proposals.pop()
    annual,annual_page=filings.pop()
    return (
        f'{claim["order"]}取得{claim["target"]}{claim["interest"]}%股权。募集说明书披露合计支付{combined}万元，'
        f'分别为{direct}、{related}和{increase}（募集说明书 PDF 第 {page} 页）。[{sid}]'
        f'另取得{claim["second"]}100%股权，对价{claim["price2"]}万元。{claim["rest1"].removesuffix("。")}'
        f'（募集说明书 PDF 第 {page+1} 页）。[{sid}]\n'
        f'{claim["order2"]}{claim["rest2"].removesuffix("。")}（募集说明书 PDF 第 {page+1}、{page+2} 页）。[{sid}]\n'
        f'{claim["order3"]}企业合并、反向购买、处置丧失控制权及其他合并范围变动在年报附注列为不适用'
        f'（年报 PDF 第 {annual_page}、{annual_page+1}、{annual_page+2} 页）。[{annual}]'
    )


def _history_buybacks(claim,target,pages):
    year=int(claim['last'][:4])
    if match_compact(target+str(year)+'年年度报告') not in match_compact(pages[1]):
        return ''
    entries=[]
    for key,amount,lo,hi in (
        ('first','older',f'{int(claim["low"])*10_000:,}',f'{int(claim["high"])*10_000:,}'),
        ('last','recent',claim['recent_low'],claim['recent_high'])
    ):
        y,m=claim[key].replace('月','').split('年')
        pattern=re.compile(rf'回购股份方案披露时间({y}/{int(m)}/\d{{1,2}})'
                           r'[^。]{0,160}?拟回购金额'+re.escape(lo)+r'万元[~～]'+re.escape(hi)
                           +r'万元[^。]{0,160}?已回购数量\(股\)'+re.escape(claim[amount]))
        matches={(n,match[1]) for n,text in pages.items() if (match:=pattern.search(match_compact(text)))}
        if len(matches)!=1:
            return ''
        entries.append((*matches.pop(),lo,hi,claim[amount]))
    parts=[]
    for page,day,lo,hi,shares in entries:
        parts.append(f'{day}披露的方案拟回购{lo}万至{hi}万元，已回购{shares}股')
    return year,tuple(sorted({row[0] for row in entries})), '；'.join(parts)


def project_historical_business_disclosures(section,target,sources,as_of='',*,indexed_ids=None):
    """Reproduce financing and operating measures at their disclosed dates."""
    acquisition=_HISTORY_ACQUISITIONS.search(section)
    if acquisition and (updated:=_history_acquisitions(acquisition,target,sources,as_of,indexed_ids)):
        section=section.replace(acquisition[0],updated,1)
    section=_bond_registration_scope(section,target,sources,as_of,indexed_ids)
    section=_subsidiary_capital_periods(section,target,sources,as_of,indexed_ids)
    buyback,project,operating=(_HISTORY_BUYBACKS.search(section),_HISTORY_PROJECT_PAYMENT.search(section),
                               _HISTORY_AI_OUTCOMES.search(section))
    if not any((buyback,project,operating)):
        return section
    witnesses=[set(),set(),set()]
    for sid,pages in _exchange_pages(sources,as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if buyback and (data:=_history_buybacks(buyback,target,pages)):
            year,indices,parts=data
            location='、'.join(map(str,indices))
            witnesses[0].add(f'{year}年报列示两项回购进度：{parts}（年报 PDF 第 {location} 页）。[{sid}]')
        cover=match_compact(pages[1])
        if project and match_compact(target+project['date'][:4]+'年半年度报告') in cover:
            for n,text in pages.items():
                body=match_compact(text)
                if all(phrase in body for phrase in (
                    '资产负债表日存在的对外重要承诺',match_compact(project['project'])+'工程设计',
                    f'相关合同，共计{project["amount"]}元，已支付{project["paid"]}元'
                )) and project['date']==project['date'][:4]+'年6月30日':
                    witnesses[1].add(f'截至{project["date"]}，{project["project"]}工程设计等合同总额'
                        f'{project["amount"]}元，已支付{project["paid"]}元（半年报 PDF 第 {n} 页）。[{sid}]')
        if operating and match_compact(target+operating['year']+'年第三季度报告') in cover:
            q=operating
            lookup=lambda terms:{n for n,text in pages.items() if all(match_compact(term) in match_compact(text) for term in terms)}
            declared=lookup((f'AI相关合同签约金额{q["contracts"]}亿元，同比增长{q["contract_growth"]}%',
                             f'云服务业务ARR为{q["arr"]}亿元','截至报告期末'))
            overseas=lookup(('前三季度海外业务收入',f'同比增长{q["overseas_growth"]}%'))
            release=lookup((f'用友BIP {q["release"]}', '发布'))
            if len(declared)==len(overseas)==len(release)==1:
                qpage,overpage,release_page=declared.pop(),overseas.pop(),release.pop()
                production=('' if release_page==qpage else f'发布信息见 PDF 第 {release_page} 页。[{sid}]')
                income=re.search(r'实现ai相关收入([\d.]+)亿元，同比增长([\d.]+)%',match_compact(pages[qpage]))
                revenue=f'同期AI相关收入{income[1]}亿元，同比增长{income[2]}%；' if income else ''
                witnesses[2].add(f'{q["year"]}年前三季度，公司披露发布用友BIP {q["release"]}。'
                    f'该期AI相关合同签约金额为{q["contracts"]}亿元，同比增长{q["contract_growth"]}%；'
                    f'{revenue}期末云服务ARR为{q["arr"]}亿元（三季报 PDF 第 {qpage} 页）。[{sid}]'
                    f'海外业务收入同比增长{q["overseas_growth"]}%（PDF 第 {overpage} 页）。[{sid}]'+production
                    +'签约额与当期收入采用不同口径。')
    for claim,results in reversed(tuple(zip((buyback,project,operating),witnesses))):
        if claim and len(results)==1:
            section=section[:claim.start()]+results.pop()+section[claim.end():]
    return section
