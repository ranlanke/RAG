"""Chapter 9: observations, individual proceedings and scoped opinions stay separate."""
import json
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from urllib.parse import urlparse

from .company_evidence import source_body, document_pages, pending_ocr_notice
from .company_governance import cited_evidence_ids
from .company_governance import EID, get, refs, _table, compact
from .company_history import _issuer_hosts
from .company_management import issuer
from .company_regulatory import regulatory_records
from .company_source_review import evidence_id
from .company_text import match_compact

VERSION='company-judicial-v2-regulatory-originals'
TITLE='企业司法负面核查'
DETAILS={'get_judicial_documents':'裁判文书','get_service_announcement':'劳动仲裁公告',
         'get_guarantee_info':'担保明细','get_stock_pledge_info':'股权质押明细'}
CASE=re.compile(r'[（(]\d{4}[）)][\w\u4e00-\u9fff]+?\d+号(?:之[一二三四五六七八九十\d]+)?')


_PERIOD_CLAIM = re.compile(
    r'(?m)^根据(?P<target>[^\n，]{4,70})(?P<year>20\d{2})年年度报告，公司在“重大诉讼、仲裁事项”中明确披露本年度无重大诉讼、仲裁事项。'
    r'同时，在“上市公司及其董事、监事、高级管理人员、控股股东、实际控制人涉嫌违法违规、受到处罚及整改情况”中，公司亦披露无相关情形。$'
)
_NO_MAJOR = re.compile(
    r'重大诉讼、仲裁事项[□☐]本(?P<term>年度|报告期)公司有重大诉讼、仲裁事项[√✓☑]本(?P=term)公司无重大诉讼、仲裁事项'
)
_PENALTY_DISCLOSURE = re.compile(
    r'涉嫌违法违规、受到处罚及整改情况'
    r'(?P<applicable>[√✓☑]适用[□☐]不适用|[□☐]适用[√✓☑]不适用)'
)
_PERIOD_TABLE_INTRO = '公司定期报告中的重大诉讼、仲裁事项按各自披露期间列示。'
_PERIOD_TABLE_OUTRO = '案件表另列公开文书与平台收录的个案。裁判和履行状态以各案文书及后续公开记录为准。'
_OLD_PERIOD_TABLE = re.compile(
    rf'(?m)^{re.escape(_PERIOD_TABLE_INTRO)}\n\n'
    r'\| 披露期间 \| 公司披露 \| 原件 \|\n\| --- \| --- \| --- \|\n'
    r'\| (?P<year>20\d{2})年全年度 \| (?:(?!\n\n)[\s\S])+\n\n'
    +re.escape(_PERIOD_TABLE_OUTRO)
)
_LABOR_ROW = re.compile(
    r'(?m)^\| 劳动争议（(?P<first_case>[（(]20\d{2}[）)][^|\n]{2,32}号)） \| [^|\n]+ \| '
    r'判决公司继续履行劳动合同并支付病假工资(?P<amount>[\d,.]+)元 \| '
    r'(?P<final_case>[（(]20\d{2}[）)][^|\n]{2,32}号)驳回上诉、维持原判 \| '
    r'(?P<execution>[^|\n]+?) \| (?P<refs>(?:\[E-[0-9A-F]{12}\])+) \|$'
)
_CONTRACT_END = r'(?P<end>20\d{2}年\d{1,2}月\d{1,2}日)'
_WAGE_PERIOD = r'(?P<first>20\d{2}年\d{1,2}月\d{1,2}日)至(?P<last>20\d{2}年\d{1,2}月\d{1,2}日)'
_JUDGMENT_DATE = re.compile(r'本判决为终审判决。[^。]{0,130}?([二0〇○零一三四五六七八九\d]{4})年'
                            r'([一二三四五六七八九十\d]{1,2})月([一二三四五六七八九十\d]{1,3})日')
_CN_DIGITS = str.maketrans('〇○零一二三四五六七八九','000123456789')


def project_labor_judgment_terms(section, target, sources, cutoff='', *, indexed_ids=None):
    """Read the operative terms from a full judgment, not a case index or abstract."""
    row = _LABOR_ROW.search(section)
    if not row:
        return section
    def case_key(value):
        return match_compact(value).replace('（','(').replace('）',')')

    def number(token):
        token = token.translate(_CN_DIGITS)
        if '十' not in token:
            return int(token)
        tens,ones = token.split('十',1)
        return 10*int(tens or '1')+int(ones or '0')

    first_case, final_case = map(case_key, (row['first_case'],row['final_case']))
    company = re.escape(case_key(target))
    signatures = defaultdict(list)
    for source in sources:
        raw,kind = source_body(source)
        metadata = get(source,'source_metadata') or {}
        if (kind != 'retrieved_content' or not str(get(source,'url') or '').startswith('https://')
                or metadata.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        body = case_key(raw)
        header = re.search(r'民事判决书'+re.escape(final_case)+r'上诉人',body)
        role = re.search(r'(?:被上诉人|被上诉人\(原审被告、原告\))[:：]'+company, body)
        if not header or not role or first_case not in body or '驳回上诉，维持原判。' not in body or '本判决为终审判决。' not in body:
            continue
        signed = _JUDGMENT_DATE.search(body)
        if not signed:
            continue
        try:
            judgment_day = date(*(number(value) for value in signed.groups())).isoformat()
        except ValueError:
            continue
        if cutoff and judgment_day > cutoff:
            continue
        order = re.search(r'判决[:：]一、'+company+r'与[^；。]{1,40}?继续履行劳动合同至'+_CONTRACT_END
                          +r'[；;]二、'+company+r'于判决生效之日起十日内支付[^；。]{1,40}?'+_WAGE_PERIOD
                          +r'的病假工资(?P<amount>[\d,.]+)元',body)
        if not order or order['amount'].replace(',','') != row['amount'].replace(',',''):
            continue
        sid = evidence_id(source)
        if indexed_ids is None or sid in indexed_ids:
            signatures[judgment_day,order['end'],order['first'],order['last'],order['amount']].append(sid)
    if len(signatures) != 1:
        return section
    (day,end,first,last,amount), ids = next(iter(signatures.items()))
    replacement = (f'| 劳动争议（{row["first_case"]}） | 公司与员工一审互为原、被告，二审公司为被上诉人 | '
                   f'一审判令劳动合同履行至{end}，并支付{first}至{last}的病假工资{amount}元 | '
                   f'{row["final_case"]}于{day}终审驳回上诉、维持原判 | {row["execution"]} | '
                   f'{row["refs"]}{refs({"evidence_ids":sorted(set(ids))})} |')
    return section[:row.start()]+replacement+section[row.end():]


def project_major_litigation_periods(section, target, sources, cutoff='', *, indexed_ids=None):
    """Tie each issuer statement to its checked box, original page and period."""
    claim = _PERIOD_CLAIM.search(section)
    previous=claim or _OLD_PERIOD_TABLE.search(section)
    if not previous or (claim and claim['target'] != target):
        return section
    from .company_growth_review import _exchange_pages

    periods = defaultdict(set)
    issuer_title = re.escape(match_compact(target))
    terms = {'年度': '年度', '半年度': '报告期'}
    for sid, pages in _exchange_pages(sources, cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = re.search(issuer_title+r'(20\d{2})年(年度|半年度)报告', match_compact(pages[1]))
        if not cover or cover[1] < previous['year']:
            continue
        for page, raw in pages.items():
            original = match_compact(raw)
            checked = _NO_MAJOR.search(original)
            if checked and checked['term'] == terms[cover[2]]:
                penalty=_PENALTY_DISCLOSURE.search(original,checked.end())
                status=('列为不适用' if penalty['applicable'][0] in '□☐' else '列为适用') if penalty else ''
                periods[cover[1],cover[2]].add((sid,page,status))
    if len(periods.get((previous['year'],'年度'), ())) != 1:
        return section
    disclosures = [_PERIOD_TABLE_INTRO, '',
                   '| 披露期间 | 重大诉讼、仲裁事项 | 涉嫌违规、处罚及整改栏 | 原件 |', '| --- | --- | --- | --- |']
    # Within one reporting year the interim period precedes the annual period.
    for (year, period), locators in sorted(periods.items()):
        if len(locators) == 1:
            sid,page,status = next(iter(locators))
            label = f'{year}年全年度' if period == '年度' else f'{year}年1—6月'
            disclosures.append(f'| {label} | 公司披露本期无重大诉讼、仲裁事项 | {status or "该页未核到"} | PDF 第 {page} 页 [{sid}] |')
    disclosures += ['', _PERIOD_TABLE_OUTRO]
    return section[:previous.start()]+'\n'.join(disclosures)+section[previous.end():]


_CASE_CATALOG_OVERVIEW = re.compile(
    r'(?m)^此外，第三方平台建设通数据显示，截至研究时点，(?P<name>[^\n，]+)名下存在若干司法案件记录，'
    r'包括裁判文书(?P<judgments>\d+)份、开庭公告(?P<hearings>\d+)条等，主要涉及[^。\n]+。'
    r'具体案例如(?P<examples>[^。\n]+)。尽管存在上述公开可查的诉讼记录，[^。\n]+。$'
)


_CATALOGUE_REVIEW_LOCATION = '已核案例及其审理、履行状态见本章下文。'
_CATALOGUE_TABLE_REFERENCE = re.compile(
    r'(?m)^(建设通收录页面列示[^。\n]+。[^。\n]+。收录数量用于定位文书，'
    r'同一纠纷的不同程序可能分别列示。)各案的审理及履行情况见案件表。(\[E-[A-F0-9]{12}\])$'
)


def project_case_catalog_scope(section,target,sources,*,indexed_ids=None):
    """Present directory totals as coverage of the cited catalogue."""
    section = _CATALOGUE_TABLE_REFERENCE.sub(
        lambda match: match[1] + _CATALOGUE_REVIEW_LOCATION + match[2], section)
    overview=_CASE_CATALOG_OVERVIEW.search(section)
    if not overview or match_compact(target)!=match_compact(overview['name']):
        return section
    cases=list(dict.fromkeys(CASE.findall(overview['examples'])))
    if len(cases)<2:
        return section
    listings=[]
    for source in sources:
        url=urlparse(str(get(source,'url') or ''))
        sid=evidence_id(source)
        if ((indexed_ids is not None and sid not in indexed_ids)
                or url.scheme!='https' or url.hostname not in {'cbi360.net','www.cbi360.net'}
                or not re.fullmatch(r'/hhb/sg_\d+/fy/?',url.path)):
            continue
        raw,kind=source_body(source)
        if kind!='retrieved_content' or match_compact(target+'诉讼案件') not in match_compact(raw):
            continue
        if not (re.search(r'裁判文书\s*'+overview['judgments']+r'\b',raw)
                and re.search(r'开庭公告\s*'+overview['hearings']+r'\b',raw)):
            continue
        if not all(re.search(r'(?m)^\|[^\n]*'+re.escape(case)+r'[^\n]*\|\s*20\d{2}-\d{2}-\d{2}\s*\|',raw)
                   for case in cases):
            continue
        listings.append(sid)
    if len(set(listings))!=1:
        return section
    sid=listings[0]
    revised=(f'建设通收录页面列示{target}裁判文书{overview["judgments"]}份、开庭公告{overview["hearings"]}条。'
             f'页面可查{cases[0]}一审判决和{cases[1]}劳动争议二审判决。'
             f'收录数量用于定位文书，同一纠纷的不同程序可能分别列示。{_CATALOGUE_REVIEW_LOCATION}[{sid}]')
    return section[:overview.start()]+revised+section[overview.end():]


def verified_case_catalog_rewrite(current,prior,target,sources,indexed_ids,cutoff):
    parts=prior.strip().split('\n\n')
    if len(parts)!=2 or not _PERIOD_CLAIM.fullmatch(parts[0]):
        return False
    periods=project_major_litigation_periods(parts[0],target,sources,cutoff,indexed_ids=indexed_ids)
    catalogue=project_case_catalog_scope(parts[1],target,sources,indexed_ids=indexed_ids)
    return periods!=parts[0] and catalogue!=parts[1] and periods in current and catalogue in current


_CASE_CATALOG_ROLLUP = re.compile(
    r'(?m)^(?P<prose>(?:根据|据)?[^。\n]{0,32}平台[^\n]+?)'
    r'(?:上述|以上|前述)案件(?:多|均|大多)?已结案(?:或处于程序终结状态)?[，,]'
    r'(?:现有记录)?未显示[^。\n]{0,60}(?:败诉责任|执行义务|赔偿责任)[^。\n]*。'
    r'(?P<citations>(?:\[E-[A-F0-9]{12}\])+)[ \t]*$'
)


def case_catalog_rollups(section):
    return [m for m in _CASE_CATALOG_ROLLUP.finditer(section) if len(set(CASE.findall(m['prose']))) >= 2]


def project_case_catalog_outcomes(section, target, sources, cutoff=''):
    """Keep platform examples at their stated stage and attach an available first-instance ruling."""
    claims = case_catalog_rollups(section)
    if not claims:
        return section
    for claim in reversed(claims):
        cases = {match_compact(number) for number in CASE.findall(claim['prose'])}
        decisions = defaultdict(set)
        for source in sources:
            url = urlparse(str(get(source, 'url') or ''))
            if (url.scheme != 'https' or url.hostname not in {'cbi360.net', 'www.cbi360.net'}
                    or not re.fullmatch(r'/hhb/sg_\d+/fy_\d+\.html', url.path)):
                continue
            raw, kind = source_body(source)
            if kind != 'retrieved_content':
                continue
            body = match_compact(raw).split(match_compact(target + '其他裁判文书'), 1)[0]
            header = re.search(r'民事判决书(' + CASE.pattern + r')', body[:400])
            if not header or header[1] not in cases or '民初' not in header[1]:
                continue
            company = re.escape(match_compact(target))
            if not re.search(r'被告[（(]反诉原告[）)][:：]' + company, body[:1300]):
                continue
            dispositions = list(re.finditer(r'判决如下[:：]', body))
            if not dispositions:
                continue
            closing = body[dispositions[-1].end():]
            ruling = re.match(
                r'(?:一、)?驳回(?P<claimant>[^。；;]{2,100})的本诉诉讼请求[；;。]'
                r'(?:二、)?驳回' + company + r'的反诉诉讼请求。', closing
            )
            if not ruling or not re.search(r'原告[（(]反诉被告[）)][:：]' + re.escape(ruling['claimant']), body[:1300]):
                continue
            closing = closing[ruling.end():]
            if cutoff:
                signed = re.search(r'审判员.{0,40}?([二0〇○零一三四五六七八九\d]{4})年'
                                   r'([一二三四五六七八九十\d]{1,2})月([一二三四五六七八九十\d]{1,3})日', closing)
                if not signed:
                    continue
                try:
                    def number(token):
                        left, sep, right = token.translate(_CN_DIGITS).partition('十')
                        return 10 * int(left or '1') + int(right or '0') if sep else int(left)
                    signed_day = date(*map(number, signed.groups())).isoformat()
                except ValueError:
                    continue
                if signed_day > cutoff:
                    continue
            fee_terms = closing.partition('如不服本判决')[0]
            fee_parties = (('本诉', ruling['claimant']), ('反诉', match_compact(target)))
            fees = all(re.search(label + r'案件受理费[^，,。；;]{1,35}[，,]由'
                                 + re.escape(party) + r'负担', fee_terms) for label, party in fee_parties)
            tail = '双方各自承担对应案件受理费。' if fees else ''
            decisions[header[1]].add((tail, evidence_id(source)))
        rendered = []
        for number, versions in decisions.items():
            fee_text, source_id = max(versions)
            rendered.append(f'{number}一审驳回本诉和反诉。{fee_text}[{source_id}]')
        addition = ''.join(rendered)
        replacement = (claim['prose'] + claim['citations'] + addition
                       + '后续审理、生效及履行情况按各案文书核对。')
        section = section[:claim.start()] + replacement + section[claim.end():]
    return section


_RENT_CASE_DEBTOR = re.compile(
    r'(?m)^\|\s*房屋租赁合同纠纷\s*\|\s*公司作为原告起诉[^|、及\n]{2,24}及'
    r'(?P<debtor>[^|\n]{4,56}公司)\s*\|\s*平台所载判项（案号[^|\n]+'
)
_RENT_RECEIVABLE_HEADER = re.compile(
    r'按欠款方归集的期末余额前五名的其他应收款情况.{0,300}?单位[：:]元币种[：:]人民币'
    r'.{0,300}?期末余额.{0,120}?坏账准备期末余额'
)


def project_rent_receivable_observation(section,target,sources,cutoff='',*,indexed_ids=None):
    """Compare dated book balances with provisions separately from a court award."""
    from .company_growth_review import _exchange_pages

    case=_RENT_CASE_DEBTOR.search(section)
    if not case:
        return section
    debtor=match_compact(case['debtor'])
    if f'{debtor}的房租及押金其他应收款' in section:
        return section
    issuer_title=re.escape(match_compact(target))
    amount=r'\d{1,3}(?:,\d{3})+'
    row_pattern=re.compile(
        re.escape(debtor)+rf'(?P<balance>{amount})(?:\d{{1,3}}(?:\.\d+)?%?)'
        rf'房租及押金(?P<age>\d+年以上)(?P<provision>{amount})(?![\d,])')
    observations=defaultdict(dict)
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=re.search(issuer_title+r'(20\d{2})年(年度|半年度)报告(?!摘要)',match_compact(pages[1]))
        if not cover:
            continue
        consolidated=None
        for page,raw in sorted(pages.items()):
            body=match_compact(raw)
            if re.search(r'[一二三四五六七八九十]+、合并财务报表(?:主要)?项目注释',body):
                consolidated=page
            if re.search(r'[一二三四五六七八九十]+、母公司财务报表(?:主要)?项目注释',body):
                consolidated=None
            if consolidated is None or not all(n in pages for n in range(consolidated,page+1)):
                continue
            anchor=_RENT_RECEIVABLE_HEADER.search(body)
            row=row_pattern.search(body,anchor.end()) if anchor else None
            if row and row.start()-anchor.end()<1300:
                as_of=cover[1]+('年末' if cover[2]=='年度' else '年6月末')
                observations[(cover[1],cover[2]=='年度')].setdefault(
                    (as_of,row['balance'],row['age'],row['provision']),set()).add((sid,page))
    confirmed=[(values,min(locators)) for _,rows in sorted(observations.items()) if len(rows)==1
               for values,locators in rows.items()]
    if not confirmed:
        return section
    observations=''.join(f'{as_of}余额{balance}元，账龄{age}，坏账准备{provision}元'
                         f'（定期报告 PDF 第 {page} 页）。[{sid}]'
                         for (as_of,balance,age,provision),(sid,page) in confirmed[-2:])
    paragraph=(f'合并财务报表列示{debtor}的房租及押金其他应收款。'
               +observations+'报表未披露该款项与表中判项的逐笔对应关系。案件实际回款与执行状态仍需核对。')
    table_end=section.find('\n\n',case.end())
    if table_end<0:
        return section
    return section[:table_end]+'\n\n'+paragraph+section[table_end:]


_RENT_APPEAL_ROW = re.compile(
    r'(?m)^\| 房屋租赁合同纠纷 \| (?P<role>公司作为原告起诉[^|\n]+) \| '
    r'平台所载判项（案号(?P<first>[（(]20\d{2}[）)][^|\n]{2,25}号)）'
    r'<br>平台列示案件金额[\d,.]+元（统计口径待核）(?P<orders><br>判付[^|\n]+) \| '
    r'平台列示二审(?P<final>[（(]20\d{2}[）)][^|\n]{2,25}号)，(?P<date>20\d{2}-\d{2}-\d{2})'
    r'驳回上诉、维持原判 \| (?P<execution>[^|\n]+) \| (?P<refs>(?:\[E-[0-9A-F]{12}\])+) \|$'
)


def project_rent_appeal_full_text(section,target,sources,cutoff='',*,indexed_ids=None):
    """Attribute the operative award to the full appellate judgment and keep collection pending."""
    row=_RENT_APPEAL_ROW.search(section)
    if not row or (cutoff and row['date']>cutoff):
        return section
    def normalized(value):
        return match_compact(value).replace('（','(').replace('）',')')
    def amounts(value):
        return [token.replace(',','') for token in re.findall(r'[\d,]+(?:\.\d+)?(?=元)',value)]

    first,appeal=map(normalized,(row['first'],row['final']))
    expected=amounts(row['orders'])
    matches={}
    for source in sources:
        raw,kind=source_body(source)
        url=urlparse(str(get(source,'url') or ''))
        sid=evidence_id(source)
        if ((indexed_ids is not None and sid not in indexed_ids) or kind!='retrieved_content'
                or url.scheme!='https'
                or (get(source,'source_metadata') or {}).get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        body=normalized(raw).split(normalized(target)+'其他裁判文书',1)[0]
        header=re.search(r'法院民事判决书'+re.escape(appeal)+r'上诉人',body)
        if not header or first not in body or '驳回上诉，维持原判。' not in body or '本判决为终审判决。' not in body:
            continue
        if not re.search(r'被上诉人\(原审原告\)[:：]'+re.escape(normalized(target)),body):
            continue
        awards=re.search(r'判决[:：]一、(?P<orders>[^。]{15,1400})。',body)
        claims=re.search(r'向一审法院起诉请求[:：].{20,1800}?\(上述费用暂计人民币([\d,.]+)元\)',body)
        signed=_JUDGMENT_DATE.search(body)
        if not awards or amounts(awards['orders'])!=expected or not claims or not signed:
            continue
        token=signed[1].translate(_CN_DIGITS)
        if token!=row['date'][:4]:
            continue
        month_day=[]
        for value in signed.groups()[1:]:
            tens,sep,units=value.translate(_CN_DIGITS).partition('十')
            month_day.append((int(tens or '1')*10+int(units or '0')) if sep else int(tens))
        if '-'.join(f'{part:02}' for part in month_day)!=row['date'][5:]:
            continue
        matches.setdefault(claims[1],set()).add(sid)
    if len(matches)!=1:
        return section
    amount,ids=next(iter(matches.items()))
    citation=''.join(f'[{sid}]' for sid in sorted(ids))
    claim=f'{Decimal(amount.replace(",","")):,.2f}元'
    revised=(f'| 房屋租赁合同纠纷 | 用友为原审原告和二审被上诉人 | 一审案号{row["first"]}'
             f'<br>原告诉请于一审暂计{claim}<br>一审判项{row["orders"]} | {row["final"]}于{row["date"]}'
             f'终审驳回上诉、维持原判 | {row["execution"]} | {citation} |')
    section=section[:row.start()]+revised+section[row.end():]
    section=section.replace('海北绿园等案的两审记录均载于留存的平台摘要中，后续应按案号核实实际回款。',
                            f'海北绿园等案的二审公开全文列示一审判项和终审结果，实际回款仍待执行材料核对。{citation}')
    conclusion=re.compile(r'该房屋租赁纠纷在平台上列示的案件金额约[\d,]+万元（统计口径待核）。二审维持原判。'
                          r'判项包括房屋租金（含物业费）及占有使用费[\d,.]+元，另列[^。]+违约金[\d,.]+元等费用。'
                          r'用友在该案是原告，实际收款金额和执行状态仍待取得原件核对。')
    return conclusion.sub(f'租赁案的原告诉请、一审判项和终审结果见案件表。'
                          f'实际收款和执行状态仍待核对。{citation}',section,count=1)


_FILING_WARNING = re.compile(
    r'公司(?P<role>监事|董事|高级管理人员)(?P<person>[\u4e00-\u9fff]{2,4})先生'
    r'[^。]{20,200}?构成短线交易[，,][^。]{0,36}?中国证券监督管理委员会(?P<region>[\u4e00-\u9fff]{2,6})监管局'
    r'出具的《关于对(?P=person)采取出具警示函措施的决定》'
)


def project_other_regulatory_disclosures(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep a filed personal warning and an exchange inquiry distinct from company sanctions."""
    from .company_growth_review import _exchange_pages

    marker='**其他公开监管记录**'
    anchor=re.search(r'(?m)^### 风险事项分类核查表\s*$',section)
    if not anchor or marker in section:
        return section
    issuer_title=re.escape(match_compact(target))
    authority=r'上证公函[〔【(\[](?P<year>20\d{2})[〕】)\]](?P<number>\d+)号'
    warnings=defaultdict(set)
    replies=defaultdict(set)
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=match_compact(pages[1])
        date_match=re.search(issuer_title+r'(20\d{2})年年度报告(?!摘要)',cover)
        if date_match:
            for number,text in pages.items():
                body=match_compact(text)
                if '涉嫌违法违规、受到处罚及整改情况' not in body:
                    continue
                action=_FILING_WARNING.search(body)
                if action:
                    warnings[date_match[1],action['role'],action['person'],action['region']].add((sid,number))
        if '年度报告的信息披露监管工作函的回复公告' in cover and re.search(issuer_title,cover):
            received=re.search(issuer_title+r'[^\n。]{1,140}?近日收到上海证券交易所发来的[^\n。]{1,120}?'+authority,cover)
            announcement=re.search(r'临(20\d{2})[-－—]\d+号?',cover)
            if received and announcement and received['year']==announcement[1]:
                topics=[topic for topic,phrase in (('经营成本','营业成本'),('外包','外包涉及的具体业务'),
                                                   ('收入确认','收入确认时点')) if phrase in cover]
                if topics:
                    replies[received['year'],received['number'],tuple(topics)].add((sid,1))
    statements=[]
    for (year,role,name,region),locators in sorted(warnings.items()):
        sid,page=min(locators)
        statements.append(f'- {year}年年报披露，公司{role}{name}的亲属发生短线交易，'
                          f'{region}证监局向{name}出具警示函（年报 PDF 第 {page} 页）。[{sid}]')
    for (year,number,topics),locators in sorted(replies.items()):
        sid,page=min(locators)
        statements.append(f'- {year}年，公司公开回复上海证券交易所信息披露监管工作函'
                          f'（上证公函〔{year}〕{number}号），涉及{"、".join(topics)}等事项（公告 PDF 第 {page} 页）。[{sid}]')
    if not statements:
        return section
    return section[:anchor.start()]+marker+'\n\n'+'\n'.join(statements)+'\n\n'+section[anchor.start():]


_CHARTER_ONLY_FINDING = re.compile(
    r'本次提供的资料仅包含《(?P<target>[^》\n]+?)章程》中关于董事任职资格的一般性制度条款'
    r'（如(?P<article>第[〇零一二三四五六七八九十百]+条)规定的不得担任董事的情形，包括被列为失信被执行人、被判处刑罚等），'
    r'未包含任何针对具体已发生案件的记录。因此，无法从现有材料中提取具体的案号、当事人角色、请求/判赔/执行金额及单位、'
    r'义务主体或当前程序状态。现有证据不足以构建涉及具体司法负面事件的风险事项分类核查表。'
)
_CHARTER_CASE_READER = re.compile(
    r'(?m)^《(?P<target>[^》\n]+?)章程》中关于董事任职资格的一般性制度条款'
    r'（如(?P<article>第[〇零一二三四五六七八九十百]+条)规定的不得担任董事的情形，包括被列为失信被执行人、被判处刑罚等）'
    r'为一般性规定。该章程未记载具体案件。\[E-[0-9A-F]{12}\]$'
)


def _director_qualification_reference(target,article,sources,cutoff,indexed_ids):
    from .company_interim_governance import _approved_charters

    candidates=set()
    for sid,pages,_,_,_,_,_,meeting in _approved_charters(target,sources,cutoff,indexed_ids):
        for no,raw in pages.items():
            body=match_compact(raw)
            marker=article+'公司董事为自然人，有下列情形之一的，不能担任公司的董事'
            start=body.find(marker)
            if start<0:
                continue
            clause=body[start:]+match_compact(pages.get(no+1,''))
            next_article=re.search(r'第[〇零一二三四五六七八九十百]+条',clause[len(article):])
            if next_article:
                clause=clause[:len(article)+next_article.start()]
            if '被判处刑罚' in clause and '被人民法院列为失信被执行人' in clause:
                end=no if '被人民法院列为失信被执行人' in body[start:] else no+1
                candidates.add((meeting,sid,no,end))
    if len(candidates)!=1:
        return ''
    _,sid,first,last=candidates.pop()
    locator=str(first) if last==first else f'{first}、{last}'
    return (f'现行章程{article}列出董事任职资格限制，包括条文规定的刑罚情形及被法院列为失信被执行人的情形'
            f'（章程 PDF 第 {locator} 页）。[{sid}]具体涉诉事项及程序进展见本章案件表。')


def project_charter_case_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    claim=_CHARTER_CASE_READER.search(section)
    if not claim or claim['target']!=target:
        return section
    reference=_director_qualification_reference(target,claim['article'],sources,cutoff,indexed_ids)
    return section[:claim.start()]+reference+section[claim.end():] if reference else section


def verified_charter_case_scope(section,old,target,sources,indexed_ids,cutoff=''):
    from .company_case_table import _has_cited_case

    old_claim=_CHARTER_ONLY_FINDING.fullmatch(old)
    if not old_claim or old_claim['target']!=target or not _has_cited_case(section):
        return False
    reference=_director_qualification_reference(target,old_claim['article'],sources,cutoff,indexed_ids)
    return bool(reference and reference in section)


_PROSPECTUS_RISK_TABLE = re.compile(
    r'(?m)^\| 风险类别 \| 具体事项/描述 \| 涉及金额及单位 \| 义务主体/角色 \| 程序状态/当前情况 \| 事件日期及含义 \| 相反信息/备注 \|\n'
    r'(?:\|[^\n]+\|\n){5}\| \*\*潜在司法风险因素\*\*[^\n]+\|\n\n'
    r'\*\*说明：\*\*\n1\. 本表基于《[^》]+募集说明书》中关于[^\n]+\n'
    r'2\. [^\n]+\n3\. 关于实际控制人的司法风险[^\n]+\n\n\[(?P<eid>E-[0-9A-F]{12})\]'
)
_PROSPECTUS_CONFIRMED_DATA = re.compile(
    r'截至(?P<year>20\d{2})年末，发行人不存在对外担保事项。'
    r'（二）未决诉讼、仲裁事项截至(?P=year)年末，发行人无重大未决诉讼或重大未决仲裁。'
    r'（三）承诺事项截至(?P=year)年末，发行人重要承诺事项情况如下：'
    r'单位：万元项目金额资本承诺(?P<capital>[\d,]+\.\d{2})投资承诺(?P<investment>[\d,]+\.\d{2})'
    r'合计(?P<total>[\d,]+\.\d{2})九、资产抵押、质押、其他被限制处置事项截至(?P=year)年末，公司受限资产合计'
    r'(?P<restricted>[\d,]+\.\d{2})万元，占期末净资产的比例为(?P<net>\d+\.\d+%)，'
    r'占总资产比例为(?P<assets>\d+\.\d+%)，受限资产主要为货币资金。'
)


def project_prospectus_contingencies(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep the issuer's contingency disclosures separate from court enforcement."""
    from .company_growth_review import _issuer_prospectus_pages

    claim=_PROSPECTUS_RISK_TABLE.search(section)
    if not claim:
        return section
    sid=claim['eid']
    allowed={sid} if indexed_ids is None else {sid} & indexed_ids
    for _,pages in _issuer_prospectus_pages(sources,target,cutoff,allowed):
        checks=[(n,m) for n,t in pages.items() if (m:=_PROSPECTUS_CONFIRMED_DATA.search(t))]
        freeze=[(n,m) for n,t in pages.items() if (m:=re.search(r'(?P<year>20\d{2})年发行人受限货币资金增长较多，主要系'
                r'浦发银行还款账户临时冻结资金(?P<amount>\d+(?:\.\d+)?)亿元所致。',t))]
        risks=[n for n,t in pages.items() if '实际控制人等对公司经营决策具有重大影响的个人涉嫌重大违规、违法行为，或已被执行司法程序' in t]
        if len(checks)!=1 or len(freeze)!=1 or len(risks)!=1:
            continue
        n,data=checks[0]
        freeze_page,account=freeze[0]
        if account['year']!=data['year'] or any(data[k] not in claim[0] for k in data.groupdict()):
            continue
        capital,investment,total=(Decimal(data[k].replace(',','')) for k in ('capital','investment','total'))
        if capital+investment!=total:
            continue
        original=f'PDF 第 {n} 页 [{sid}]'
        year=data['year']
        replacement=(
            '**募集说明书所列或有事项、承诺和受限资产**\n\n'
            '| 事项 | 期间及披露内容 | 原件 |\n| --- | --- | --- |\n'
            f'| 重大未决诉讼及仲裁 | 截至{year}年末，发行人披露无重大未决诉讼或仲裁 | {original} |\n'
            f'| 对外担保 | 截至{year}年末，发行人在本节列示无对外担保 | {original} |\n'
            f'| 商业承诺 | {year}年末资本承诺{data["capital"]}万元，投资承诺{data["investment"]}万元，合计{data["total"]}万元 | {original} |\n'
            f'| 受限资产 | {year}年末受限资产{data["restricted"]}万元，占期末净资产{data["net"]}、总资产{data["assets"]}。表内列为受限货币资金 | {original} |\n'
            f'| 潜在风险 | 募集说明书将实际控制人等关键人员可能涉及的违法或司法程序列为偿债风险情形 | PDF 第 {risks[0]} 页 [{sid}] |\n\n'
            f'发行人将{year}年受限货币资金的增长主要归因于浦发银行还款账户临时冻结{account["amount"]}亿元'
            f'（募集说明书 PDF 第 {freeze_page} 页）。[{sid}]该处未说明冻结依据或实际划扣金额。'
            '实际案件的裁判和执行进展见本章案件表。')
        return section[:claim.start()]+replacement+section[claim.end():]
    return section


_WARNING_LOOKBACK = re.compile(
    r'(?m)^根据(?P<issuer>[^\n]{4,65})发布的《关于最近五年被证券监管部门和(?P<exchange>[^》]{4,9})'
    r'处罚或采取监管措施及整改情况的公告》（编号：(?:临)?(?P<number>20\d{2}-\d+)，披露日期：'
    r'(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)），公司在20\d{2}年至20\d{2}年期间未受到证券监管部门'
    r'或(?P=exchange)的正式行政处罚，但收到过[^。\n]+口头警示。具体事件、角色、原因及状态如下表所示：$'
)
_WARNING_FIRST_ACTION = re.compile(
    r'(?m)^\| (?P<day>20\d{2}-\d{2}-\d{2}) \| [^\n]+? \| 已收到口头警示；公司已整改，加强规程学习'
    r'(?= \| \[(?P<sid>E-[0-9A-F]{12})\])'
)


def project_oral_warning_notice(section,target,sources,cutoff='',*,indexed_ids=None):
    """Bind a self-check and its remediation description to the signed issuer notice."""
    from .company_risk_register import usable

    intro=_WARNING_LOOKBACK.search(section)
    row=_WARNING_FIRST_ACTION.search(section)
    if not (intro or row):
        return section
    ids=set(cited_evidence_ids(section))
    matched=[]
    for source in sources:
        sid=evidence_id(source)
        meta=get(source,'source_metadata') or {}
        if ((indexed_ids is not None and sid not in indexed_ids) or sid not in ids
                or (row and sid!=row['sid']) or not usable(source)
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}
                or '处罚或采取监管措施及整改情况' not in match_compact(get(source,'title'))):
            continue
        pages={p['page']:match_compact(p['text']) for p in document_pages(source) if not p.get('native_text_issue')}
        first=pages.get(1,'')
        if match_compact(target)+'关于最近五年被证券监管部门和' not in first:
            continue
        scope=re.search(r'编号[：:](?:临)?(?P<number>20\d{2}-\d+)'
                        r'.+?经自查，公司最近五年不存在被证券监管部门和'
                        r'(?P<exchange>[^。]{4,9})处罚的情况。',first)
        signatures=[(p,m) for p,body in pages.items() if (m:=re.search(
            re.escape(match_compact(target))+r'董事会([二〇零一三四五六七八九]{4})年'
            r'(十[一二]?|[一二三四五六七八九])月'
            r'([二三]?十[一二三四五六七八九]?|[一二三四五六七八九])日$',body))]
        if not scope or len(signatures)!=1:
            continue
        signature_page,signed=signatures[0]
        digits='零一二三四五六七八九'
        year=int(signed[1].replace('〇','零').translate(str.maketrans(digits,'0123456789')))
        def number(text):
            tens,sep,units=text.partition('十')
            return (digits.index(tens or '一')*10+digits.index(units or '零')) if sep else digits.index(tens)
        try:
            day=date(year,number(signed[2]),number(signed[3]))
        except ValueError:
            continue
        date_label=f'{day.year}年{day.month}月{day.day}日'
        if cutoff and day.isoformat()>cutoff:
            continue
        actions={p:re.findall(r'(20\d{2}年\d{1,2}月\d{1,2}日)，'+re.escape(scope['exchange'])
                              +r'对[^。]{2,30}予以口头警示。',body) for p,body in pages.items()}
        actions={p:dates for p,dates in actions.items() if dates}
        if not actions:
            continue
        prologue=''
        if intro:
            if (match_compact(intro['issuer'])!=match_compact(target)
                    or (intro['number'],intro['exchange'],intro['date'])!=(scope['number'],scope['exchange'],date_label)):
                continue
            dates_source='、'.join(map(str,sorted(actions)))
            prologue=(f'{target}在{date_label}署名的自查公告中称，公告所述的最近五年内'
                      f'未受到证券监管部门或{scope["exchange"]}处罚（公告 PDF 第 1 页）。[{sid}]'
                      f'同期披露{sum(map(len,actions.values()))}次交易所口头警示（公告 PDF 第 {dates_source} 页）。[{sid}]'
                      f'公告署名见 PDF 第 {signature_page} 页。[{sid}]')
        repaired=''
        if row and '认真学习和熟悉相关操作规程' in first:
            y,m,d=map(int,row['day'].split('-'))
            if f'{y}年{m}月{d}日' in actions.get(1,[]):
                repaired=(row[0].removesuffix('已收到口头警示；公司已整改，加强规程学习')
                          +'公司称相关人员学习并熟悉操作规程（公告 PDF 第 1 页）')
        matched.append((prologue,repaired))
    if len(matched)!=1:
        return section
    prologue,repaired=matched[0]
    if repaired:
        section=section.replace(row[0],repaired,1)
    return section.replace(intro[0],prologue,1) if prologue else section


_HK_CASE_SCOPE='债券募集说明书中的通用风险提示及H股发行相关制度修订分别按原披露性质理解。'


def project_hk_governance_case_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Separate prospective listing governance from the adjudicated proceedings."""
    from .company_growth_review import _exchange_pages

    if _HK_CASE_SCOPE not in section:
        return section
    issuer_name=match_compact(target)
    verified=defaultdict(set)
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        head=match_compact(pages[1])
        title=re.search(re.escape(issuer_name)+r'(第[一二三四五六七八九十百0-9]+届董事会'
                        r'第[一二三四五六七八九十百0-9]+次会议)决议公告',head)
        if not title:
            continue
        day=re.search(r'于(20\d{2}年\d{1,2}月\d{1,2}日)以[^。]{1,16}形式召开了'+re.escape(title[1]),head)
        if not day:
            continue
        for n,body in pages.items():
            text=match_compact(body)
            next_page=match_compact(pages.get(n+1,''))
            if not ('发行上市后适用的内部治理制度' in text
                    and '关联(连)交易管理制度（草案）' in text
                    and '对外担保管理制度（草案）' in text
                    and '上市之日起生效并实施' in next_page
                    and '原有制度将继续适用' in next_page):
                continue
            verified[n,day[1]].add(sid)
    if len(verified)!=1:
        return section
    (page,meeting),ids=verified.popitem()
    sid=min(ids)
    clause=(f'{meeting}董事会审议了H股上市后适用的关联交易管理、对外担保管理等制度草案。'
            f'公告所列实施条件包括审议通过及H股上市（董事会决议 PDF 第 1、{page}、{page+1} 页）。[{sid}]'
            '募集说明书的关键人员偿债风险情形及实际案件分别见本章前表。')
    return section.replace(_HK_CASE_SCOPE,clause,1)


def verified_hk_governance_case_rewrite(current,finding,target,sources,indexed_ids,cutoff):
    """Require the original risk clause, the board voting scope, and a real case."""
    from .company_growth_review import _issuer_prospectus_pages

    prior=str(finding.get('text') or '')
    prefix=f'基于现有证据，本次核查未获取到{target}涉及具体司法案件、执行金额或监管处罚的事实性记录。'
    if not prior.startswith(prefix) or not all(phrase in prior for phrase in (
            '债券募集说明书》中披露了通用性风险提示','正在修订包括关联交易管理、对外担保管理在内',
            '后续需通过中国裁判文书网、执行信息公开网')):
        return False
    governance=project_hk_governance_case_scope(_HK_CASE_SCOPE,target,sources,cutoff,indexed_ids=indexed_ids)
    if governance==_HK_CASE_SCOPE or governance not in current:
        return False
    cited=set(finding.get('evidence_ids') or []) & indexed_ids
    risk_term='实际控制人等对公司经营决策具有重大影响的个人涉嫌重大违规、违法行为，或已被执行司法程序'
    prospectus=any(
        risk_term in text and f'PDF 第 {page} 页 [{sid}]' in current
        for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,cited)
        for page,text in pages.items())
    if not prospectus or '优先调取裁判文书、执行回执及监管决定' not in current:
        return False
    rows=[line for line in current.splitlines() if line.startswith('| 房屋租赁合同纠纷 |')
          and '终审驳回上诉、维持原判' in line and '实际回款及执行待核' in line]
    if len(rows)!=1:
        return False
    row=rows[0]
    appeal=CASE.findall(row)
    if len(appeal)!=2:
        return False
    for source in sources:
        sid=evidence_id(source)
        raw,kind=source_body(source)
        if (sid in indexed_ids and f'[{sid}]' in row and kind=='retrieved_content'
                and str(get(source,'url') or '').startswith('https://')
                and match_compact('民事判决书'+appeal[-1]) in match_compact(raw)
                and '本判决为终审判决' in raw and '驳回上诉，维持原判' in raw):
            return True
    return False


_PROCEDURAL_DISMISSAL = re.compile(
    r'在(?P<case>'+CASE.pattern+r')劳动争议案中，原告[^，。\n]+起诉公司，'
    r'法院于(?P<day>20\d{2}年\d{1,2}月\d{1,2}日)裁定驳回起诉；'
)


def project_labor_dismissal_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep a procedural ruling distinct from a decision on the merits."""
    claim=_PROCEDURAL_DISMISSAL.search(section)
    if not claim:
        return section
    match=re.fullmatch(r'(20\d{2})年(\d{1,2})月(\d{1,2})日',claim['day'])
    if not match:
        return section
    try:
        day=date(*map(int,match.groups()))
    except ValueError:
        return section
    if cutoff and day.isoformat()>cutoff:
        return section
    def key(value):
        return match_compact(value).replace('（','(').replace('）',')')
    links=set()
    for source in sources:
        sid=evidence_id(source)
        raw,kind=source_body(source)
        meta=get(source,'source_metadata') or {}
        if ((indexed_ids is not None and sid not in indexed_ids) or kind!='retrieved_content'
                or not str(get(source,'url') or '').startswith('https://')
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        body=key(raw).split(key(target)+'其他裁判文书',1)[0]
        if not all(value in body for value in ('民事裁定书'+key(claim['case']), '被告：'+key(target),
                '恢复其原有职级', '不属于劳动争议受案范围','未经过仲裁前置程序')):
            continue
        if not re.search(r'裁定如下[:：]驳回[^。]{1,20}的起诉。',body):
            continue
        signed=re.findall(r'([二零〇一三四五六七八九]{4})年([一二三四五六七八九十]{1,2})月'
                          r'([一二三四五六七八九十]{1,3})日书记员',body)
        try:
            def number(token):
                left,sep,right=token.translate(_CN_DIGITS).partition('十')
                return 10*int(left or '1')+int(right or '0') if sep else int(left)
            dates={date(number(y),number(m),number(d)) for y,m,d in signed}
        except ValueError:
            continue
        if dates=={day}:
            links.add(sid)
    if not links:
        return section
    citation=''.join(f'[{sid}]' for sid in sorted(links))
    new=(f'在{claim["case"]}劳动争议案中，法院于{claim["day"]}裁定驳回起诉。'
         '恢复职级请求超出劳动争议受案范围，误工费和交通费请求未履行仲裁前置程序。'
         f'{citation}同一批记录还列示')
    section=section[:claim.start()]+new+section[claim.end():]
    section=section.replace('同一批记录还列示在','同一批记录还列示，')
    return section.replace('上述案件均未显示公司承担大额赔偿责任或存在未决重大风险。',
                           '各案裁判结果限于对应文书，后续程序及履行状态按案核对。',1)


def project_judicial_chapter_summary(section):
    """Summarize the compared scope and follow-up from the reviewed case and disclosure tables."""
    from .company_case_table import MARKER

    marker='### 本章小结'
    old=re.search(r'(?m)^'+re.escape(marker)+r'\n\n已定位具体民事案件及历史监管记录[^\n]+$',section)
    if not old:
        return section
    table=section.partition(MARKER)[2].lstrip().partition('\n\n')[0]
    rent=re.search(r'(?m)^\| 房屋租赁合同纠纷 \| 用友为原审原告和二审被上诉人 \| '
                   r'[^\n]+终审驳回上诉、维持原判 \| 实际回款及执行待核 \| (?P<refs>(?:\[E-[0-9A-F]{12}\])+) \|$',table)
    labor=re.search(r'(?m)^\| 劳动争议[^\n]+病假工资(?P<amount>[\d,]+)元 \| '
                    r'[^\n]+终审驳回上诉、维持原判 \| 病假工资支付情况待核 \| (?P<refs>(?:\[E-[0-9A-F]{12}\])+) \|$',table)
    year=re.search(r'(?m)^\| (?P<year>20\d{2})年全年度 \| 公司披露本期无重大诉讼、仲裁事项 \| '
                   r'列为不适用 \| PDF 第 \d+ 页 (?P<ref>\[E-[0-9A-F]{12}\]) \|$',section)
    warning=re.search(r'同期披露(?P<count>\d+)次交易所口头警示（公告 PDF 第 [\d、]+ 页）。(?P<ref>\[E-[0-9A-F]{12}\])',section)
    if not all((rent,labor,year,warning)):
        return section
    new=(f'{marker}\n\n{year["year"]}年报对重大诉讼仲裁及处罚的披露限于该报告期。{year["ref"]}'
         f'历史自查公告另列{warning["count"]}次交易所口头警示。{warning["ref"]}'
         f'租赁案终审维持给付判项，用友是原审原告，回款及执行仍待核对。{rent["refs"]}'
         f'劳动争议另有病假工资{labor["amount"]}元判项，支付情况待核。{labor["refs"]}'
         '后续应分别取得执行和实际支付凭证，判断债权回收和履约影响。')
    return section[:old.start()]+new+section[old.end():]


def verified_case_observation_rewrite(current,finding,target,sources,indexed_ids,cutoff):
    """Compare legacy aggregate claims with the individual and scoped entries now shown."""
    from .company_case_table import MARKER, separate_platform_case_amounts, verified_platform_payment_cases

    prior=str(finding.get('text') or '').strip()
    if not prior.startswith(('在房屋租赁合同纠纷中','根据专业平台记录，')) or '病假工资' not in prior:
        return False
    expected=set(CASE.findall(prior))
    if len(expected) not in {3,5}:
        return False
    cited=set(finding.get('evidence_ids') or []) & indexed_ids
    records=defaultdict(list)
    for sid,_,case,number,_,items in verified_platform_payment_cases(sources,target,cited):
        records[number].append((sid,case,items))
    if any(len(records[key])!=1 for key in expected):
        return False

    table=current.partition(MARKER)[2].lstrip().partition('\n\n')[0]
    cited_prose=prior+''.join(f'[{sid}]' for sid in sorted(cited))
    probe=MARKER+'\n'+table+'\n\n'+cited_prose
    projected,archive=separate_platform_case_amounts(probe,sources,target)
    narrowed=projected.partition(MARKER)[2].lstrip().partition('\n\n')[2]
    if not archive or narrowed.count('平台金额和各项判付见本章案件表')!=prior.count('等合计约'):
        return False

    for number in expected:
        sid,case,items=records[number][0]
        matches=[row for row in table.splitlines() if number in row]
        if items and len(matches)==1 and '原告诉请于一审暂计' in matches[0]:
            if (len(matches)!=1 or not all(item in matches[0] for item in items)
                    or '终审驳回上诉、维持原判' not in matches[0] or '实际回款及执行待核' not in matches[0]
                    or '原告诉请于一审暂计' not in matches[0]):
                return False
        elif items:
            if (len(matches)!=1 or not all(item in matches[0] for item in items)
                    or f'[{sid}]' not in matches[0] or '后续程序待核' not in matches[0]):
                return False
        elif '驳回上诉，维持原判' in case['裁判结果']:
            if len(matches)!=1 or '终审驳回上诉、维持原判' not in matches[0]:
                return False
        elif '病假工资' in case['裁判结果']:
            wage=re.search(r'病假工资([\d,]+)元',case['裁判结果'])
            if (len(matches)!=1 or not wage or wage[0] not in matches[0]
                    or '继续履行' not in case['裁判结果'] or '合同履行' not in matches[0]
                    or '支付情况待核' not in matches[0]):
                return False
        elif '的起诉' in case['裁判结果']:
            try:
                day=date.fromisoformat(case['裁判日期'])
            except (KeyError,TypeError,ValueError):
                return False
            body=project_labor_dismissal_scope(
                f'在{number}劳动争议案中，原告当事人起诉公司，法院于'
                +f'{day.year}年{day.month}月{day.day}日裁定驳回起诉；',
                target,sources,cutoff,indexed_ids=indexed_ids)
            checked=body.partition('同一批记录')[0].removeprefix(
                f'在{number}劳动争议案中，法院于{day.year}年{day.month}月{day.day}日裁定驳回起诉。')
            if '仲裁前置程序' not in checked or checked not in current:
                return False
        else:
            return False
    return True


def verified_judicial_summary_rewrite(current,finding,indexed_ids):
    prior=str(finding.get('text') or '')
    if (finding.get('content_role')!='chapter_summary' or '本年度无重大诉讼、仲裁事项' not in prior
            or '未显示公司承担大额赔偿责任或存在未决重大风险' not in prior or '四次口头警示' not in prior):
        return False
    heading='### 本章小结\n\n'
    prefix,marker,tail=current.partition(heading)
    if not marker:
        return False
    actual,separator,suffix=tail.partition('\n\n')
    seed=prefix+marker+'已定位具体民事案件及历史监管记录。'+separator+suffix
    generated=project_judicial_chapter_summary(seed)
    return (generated!=seed and current==generated and bool(set(cited_evidence_ids(actual)))
            and set(cited_evidence_ids(actual))<=indexed_ids)


def displayed_case_key(record):
    """Exact case/version anchor for a cross-chapter display reference."""
    return tuple(compact(record.get(k)) for k in ('source_url','case_description','period','page',
                 'amount','stage','execution','result'))


def markdown_tables(text):
    header=None
    for line in text.splitlines():
        if not line.strip().startswith('|'):
            header=None
            continue
        cells=[c.strip() for c in line.strip().strip('|').split('|')]
        if all(re.fullmatch(r':?-+:?',c.replace(' ','')) for c in cells):continue
        if header is None:header=cells
        elif len(cells)==len(header):yield dict(zip(header,cells))


def names(value):
    try:
        parsed=json.loads(value)
        if isinstance(parsed,list):return [str(v) for v in parsed]
        if isinstance(parsed,dict):return [str(n) for v in parsed.values() for n in (v if isinstance(v,list) else [v])]
    except (ValueError,TypeError):pass
    return [v.strip() for v in re.split(r'[、;；]',str(value)) if v.strip()]


def row_quote(raw,row):
    wanted=list(row.values())
    return next((line for line in raw.splitlines() if line.strip().startswith('|') and
                 [v.strip() for v in line.strip().strip('|').split('|')]==wanted),'')


def stage(result):
    # A procedural decision does not establish substantive liability or collection.
    if re.search(r'冻结[^。；]{0,80}(?:银行存款|账户|资金|财产)|(?:查封|扣押)[^。；]{0,80}财产',result):
        return '财产保全裁定（实际保全和履行待核）'
    if re.search(r'驳回上诉[，,、\s]*维持原判',result):
        return '二审维持原判（履行待核）'
    for label,pattern in [('撤诉/按撤诉处理（非实体胜败）','撤回起诉|撤诉'),
                          ('移送/管辖程序（非实体胜败）','移送|管辖'),
                          ('中止程序（非结案）','中止'),('调解记录（履行待核）','调解'),
                          ('驳回起诉（非实体请求裁判）','驳回.*起诉'),
                          ('实体请求被驳回（未证明履行）','驳回.*诉讼请求'),
                          ('执行程序（未证明执行完毕）','执行'),('裁判结果，终局及履行待核','判令|撤销|赔偿|支付')]:
        if re.search(pattern,result):return label
    return '程序/结果待核'


def _base(card,source,kind):
    eid=card['evidence_id']
    metadata=get(source,'source_metadata',{}) or {}
    queried=metadata.get('retrieved_at')
    created=get(source,'created_at')
    return {'kind':kind,'source_url':str(get(source,'url')),'source_title':str(get(source,'title')),
            'evidence_id':eid,'evidence_ids':[eid],'retrieved_at':str(queried or created or '查询时间未留存'),
            'retrieved_at_basis':'query_metadata' if queried else ('source_created_at' if created else 'unknown')}


def _structured(raw,tool,target,base,counts):
    rows=list(markdown_tables(raw));records=[]
    entity=next((r.get('值') for r in rows if r.get('字段')=='企业名称'),None)
    if compact(entity)!=compact(target):counts['structured_subject_unbound']+=1;return []
    if tool=='get_company_risk_scan':
        for r in rows:
            if not str(r.get('条目数','')).isdigit():continue
            n=int(r['条目数']);factor=r.get('风险因子','')
            records.append({**base,'kind':'scan','factor':factor,'count':n,'detail_tool':r.get('明细工具',''),
                            'fact':factor+'：接口计数'+str(n)+'条','evidence_quote':row_quote(raw,r),'coverage':'当前接口返回；非全历史、非去重案件数'})
        return records
    if tool=='get_administrative_penalty':
        # Provider prose contains unjustified assurances. Keep only the lookup observation.
        nohit=any(r.get('字段')=='摘要' and re.search(r'未(?:发现|查询到)|无相关记录',r.get('值','')) for r in rows)
        if nohit:return [{**base,'kind':'lookup','evidence_quote':next((row_quote(raw,r) for r in rows if r.get('字段')=='摘要'),''),
                          'fact':'行政处罚接口本次返回未发现相关记录；默认查询为当前在册有效记录，不能据此证明无历史处罚或经营良好。'}]
        return [{**base,'kind':'lookup','fact':'行政处罚接口已返回内容，尚需逐条绑定处罚决定书、受罚主体、日期和处罚内容。'}]
    if tool=='get_judicial_document_detail':
        fields={r['字段']:r.get('值','') for r in rows if '字段' in r}
        # A multiline reasoning field can interrupt a Markdown table. Recover
        # these explicitly labelled native rows without carrying a stale header
        # into the decision or inventing an absent result.
        detail_rows={m[1]:m[0] for m in re.finditer(r'(?m)^\|\s*(案号|法院|审理程序|裁判日期|判决结果|当事人原文)\s*\|\s*(.*?)\s*\|\s*$',raw)}
        for key,line in detail_rows.items():fields[key]=line.split('|',2)[2].rsplit('|',1)[0].strip()
        case=fields.get('案号','');parties=fields.get('当事人原文','')
        # The queried entity field alone never establishes who is a party.
        mapped=any(target in line and line.lstrip().startswith('- ') for line in raw.splitlines())
        if not case or not (target in parties or mapped):counts['unmatched_parties']+=1;return []
        result=fields.get('判决结果','待核')
        return [{**base,'kind':'case_detail','case_number':case,'fact':case+'；法院：'+fields.get('法院','待核')+
                 '；程序：'+fields.get('审理程序','待核')+'；裁判日期：'+fields.get('裁判日期','待核')+'；结果：'+result,
                 'evidence_quote':'\n'.join(detail_rows.get(k) or next((row_quote(raw,r) for r in rows if r.get('字段')==k),'') for k in ('案号','法院','审理程序','裁判日期','判决结果')),
                 'mode':'数据库所载文书原文含完整主体名，仍待法院原件复核' if target in parties else '原文当事人匿名，仅由数据库映射到目标主体；法院原件身份仍待复核'}]
    for r in rows:
        row_base={**base,'evidence_quote':row_quote(raw,r)}
        if tool=='get_judicial_documents' and r.get('案号'):
            try:parties=json.loads(r.get('当事人','{}'))
            except (ValueError,TypeError):parties={}
            roles=[role for role,people in parties.items() if compact(target) in {compact(n) for n in names(json.dumps(people,ensure_ascii=False))}] if isinstance(parties,dict) else []
            if not roles:counts['unmatched_parties']+=1;continue
            result=r.get('裁判结果','待核')
            records.append({**row_base,'kind':'case','case_number':r['案号'],'role':'、'.join(roles),
                            'parties':r.get('当事人'),'date':r.get('裁判日期','待核'),
                            'stage':stage(result),'amount':r.get('案件金额') or '待核',
                            'document_id':r.get('文书ID',''),'result':result,
                            'fact':r['案号']+'；'+r.get('案由','')+'；'+result,
                            'mode':'数据库当事人映射；匿名原文需复核，非独立法院全文确认'})
        elif tool=='get_service_announcement' and r.get('案号'):
            roles=[role for role in ('申请人','被申请人') if target in names(r.get(role,''))]
            if not roles:counts['unmatched_parties']+=1;continue
            records.append({**row_base,'kind':'labour','case_number':r['案号'],'role':'、'.join(roles),
                            'date':r.get('发布日期','待核'),'parties':r,'stage':'劳动仲裁公告；结果/履行待核',
                            'fact':r['案号']+'；'+str(r),'amount':'未取得裁决金额'})
        elif tool in {'get_guarantee_info','get_stock_pledge_info'}:
            pledge=tool=='get_stock_pledge_info';left='质押人' if pledge else '担保方';right='质押人参股企业' if pledge else '被担保方'
            if left not in r:continue
            if target not in names(r.get(left,''))+names(r.get(right,'')):counts['unmatched_parties']+=1;continue
            records.append({**row_base,'kind':'pledge' if pledge else 'guarantee','date':r.get('公告日期','待核'),
                            'fields':r,'fact':'；'.join(k+'='+v for k,v in r.items()),
                            'mode':'数据库明细；数量/市值/担保金额分别保留，不合计为当前敞口'})
    return records


def litigation_rows(pages,base,period,counts):
    records=[];active=False;last_page=0;unit=''
    for p in pages:
        if p['page']>last_page+1:active=False
        for table in p.get('tables') or []:
            head=''.join(compact(c) for row in table[:3] for c in row if c)
            if all(s in head for s in ('涉案金额','预计负债','进展')):
                active=True
                units=set(re.findall(r'[（(](万元|千元|元)[）)]',head))
                unit=next(iter(units)) if len(units)==1 else ''
            if not active:continue
            for row in table:
                # PDF vector grids sometimes introduce entirely empty split cells.
                # Require all six semantic fields rather than infer absent columns.
                cells=[re.sub(r'\s+','',c or '') for c in row if compact(c)]
                if (len(cells)>=6 and re.fullmatch(r'\d[\d,]*(?:\.\d+)?',cells[1])
                        and cells[2] in {'是','否'} and unit
                        and re.search(r'诉讼|纠纷|仲裁|有限公司|有限责任公司',cells[0])
                        and re.search(r'执行|审理|状书|一审|二审|再审|调解|仲裁|诉讼|结案|撤诉|裁决|裁定|立案|开庭',cells[3])):
                    cutoffs=re.findall(r'截至\s*20\d{2}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日|\s*末)?',p['text'])
                    records.append({**base,'kind':'disclosed_case','period':period,'as_of':re.sub(r'\s+','',cutoffs[-1]) if cutoffs else '按文件报告期，具体事项时点见原文',
                                    'page':p['page'],'pages':[p['page']],
                                    'case_description':cells[0],'amount':cells[1]+unit,'provision':cells[2],
                                    'stage':cells[3],'result':cells[4],'execution':cells[5],
                                    'fact':'；'.join(cells[:6]),'mode':'发行人/律师专项文件列示，集团涉及方不等同母公司责任'})
                elif len(cells)==2 and records and p['page']==records[-1]['page']+1 and re.match(r'^["”）)]',cells[0]):
                    records[-1]['case_description']+=cells[0];records[-1]['result']+=cells[1]
                    records[-1]['fact']+='；跨页续文：'+'；'.join(cells);records[-1]['pages'].append(p['page'])
        last_page=p['page']
    if not records and any('涉案金额' in compact(p['text']) for p in pages):counts['unparsed_case_table']+=1
    return records


def court_record(raw,source,target,base):
    host=(urlparse(str(get(source,'url'))).hostname or '').lower()
    if not (host=='court.gov.cn' or host.endswith('.court.gov.cn')):return []
    roles=re.findall(r'(上诉人|被上诉人|原告|被告|申请执行人|被执行人)(?:[（(][^）)\n]{1,25}[）)])?[:：]\s*'+re.escape(target)+r'(?=[。；\s（(])',raw)
    if not roles:return []
    title_cases=CASE.findall(str(get(source,'title')));all_cases=set(CASE.findall(raw))
    if title_cases:case=title_cases[0]
    elif len(all_cases)==1:case=next(iter(all_cases))
    else:return []
    return [{**base,'kind':'court_identity','case_number':case,'role':'、'.join(dict.fromkeys(roles)),
             'fact':case+'；法院原页当事人字段：'+target+'，角色：'+'、'.join(dict.fromkeys(roles))+
             '；诉请、法院认定、裁判主文及后续程序尚需分段绑定，不从提及金额推定判赔或履行。'}]


def build_judicial_package(cleaned,target,sources=None,*,limit=240000,query_attempts=None):
    cards=defaultdict(list);counts=Counter();records=[];notes=[];coverage=[]
    for c in cleaned.get('facts') or []:
        if isinstance(c,dict) and EID.fullmatch(str(c.get('evidence_id') or '')):cards[str(c.get('source_url') or '')].append(c)
    hosts=_issuer_hosts(sources,target)
    for s in sources or []:
        raw,origin=source_body(s);meta=get(s,'source_metadata',{}) or {};url=str(get(s,'url'))
        usable=[c for c in cards[url] if c.get('eligible_for_report') is not False and c.get('entity_match') not in {'mismatch','ambiguous','out_of_scope'}]
        if not usable:continue
        base=_base(usable[0],s,'judicial');tool=str(meta.get('tool') or '')
        if meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:counts['subject_rejected']+=1;continue
        if origin=='discovery_summary':counts['summary_excluded']+=1;continue
        failed=meta.get('query_status') in {'failed','error','blocked','unauthorized','quota_exceeded'} or meta.get('error') or meta.get('fetch_status') in {'failed','invalid_pdf_response'}
        if failed:
            if tool:coverage.append({**base,'fact':tool+'调用未成功；无记录与失败分开。'})
            continue
        if tool in DETAILS or tool in {'get_company_risk_scan','get_administrative_penalty','get_judicial_document_detail'}:
            records+=_structured(raw,tool,target,base,counts)
            if re.search(r'已截取前|格式化存在字段截断',raw):counts['formatter_truncation']+=1
            tips=[r.get('值') for r in markdown_tables(raw) if r.get('字段') in {'摘要','提示'}]
            # Preserve coverage facts but never copy the provider's business assurances.
            safe=[t for t in tips if t and re.search(r'前\d+条|包含\d+条|累计共有\d+条|共有\d+条',t)]
            coverage.append({**base,'fact':tool+'：'+('；'.join(safe) if safe else '查询已返回，覆盖期及历史完整性未确认')})
            continue
        records+=regulatory_records(s,target,base)
        records+=court_record(raw,s,target,base)
        pages=document_pages(s)
        legal=('法律意见书' in compact(raw[:7000]) and compact(target) in compact(raw[:1600])
               and '律师事务所' in compact(raw[:1000]) and meta.get('entity_validation')!='rejected')
        if not (issuer(s,target,hosts) or legal):continue
        if not pages:continue
        period_match=re.search(r'20\d{2}\s*年[^\n]{0,10}(?:年度报告|半年度报告|超短期融资券)',raw[:4000])
        period=re.sub(r'\s+','',period_match[0]) if period_match else '文件时期待核'
        if legal:
            for review in meta.get('visual_reviews') or []:
                if (review.get('status')=='reviewed' and review.get('kind')=='document_signature_date'
                        and isinstance(review.get('page'),int) and re.fullmatch(r'20\d{2}-\d{2}-\d{2}',str(review.get('value') or ''))):
                    attempted=((meta.get('document_extraction') or {}).get('ocr') or {}).get('attempted_pages') or []
                    mode='原页图片人工核对' if review['page'] in attempted else '原页图片人工核对，未执行OCR'
                    notes.append({**base,'kind':'source_note','page':review['page'],'fact':'签章日期：'+review['value']+'（'+mode+'）'})
            definition=next((p for p in pages if re.search(r'报告期\s*指',p['text'])),None)
            if definition:
                m=re.search(r'报告期\s*指\s*([^\n]+)',definition['text'])
                if m:notes.append({**base,'kind':'source_note','page':definition['page'],'fact':'法律意见报告期定义：'+re.sub(r'\s+',' ',m[0])})
        records+=litigation_rows(pages,base,period,counts)
        for p in pages:
            text=re.sub(r'\s+','',p['text'])
            for m in re.finditer(r'截至20\d{2}年\d{1,2}月(?:末|\d{1,2}日)?[^。]{0,120}对外担保[^。]{0,150}余额合计[^。]{0,120}。',text):
                records.append({**base,'kind':'disclosed_exposure','page':p['page'],'period':period,'fact':m[0],
                                'mode':'原文件截至该日余额及合并范围，不代替当前敞口，不与平台条目加总'})
            # Only explicit issuer declarations. Eligibility lists, questions,
            # hypothetical risk clauses and unrelated parties are not violations.
            patterns=[r'(?:本报告期|公司报告期)[^。；]{0,35}(?:无重大诉讼、仲裁事项|不存在(?:重大)?处罚及整改情况|未发生破产重整相关事项)[。；]',
                      r'根据发行人的确认，并经本所律师适当核查，上述未决诉讼、仲裁对本次发行不构成实质性不利影响[。；]',
                      r'(?:发行人|上述境内主要子公司)近三年来无重大违法和重大违规行为，也未受到[^。]{0,120}重大行政处罚。',
                      r'报告期内，公司及公司的控股股东、实际控制人、董事、高级管理人员不存在被中国证监会采取行政监管措施和被证券交易所采取纪律处分的情况。',
                      r'经查询[^。]{0,400}不存在违法失信的情况。',
                      r'本案涉及的诉讼标的金额较小，该诉讼对本公司经营成果与财务状况不会产生重大不利影响。']
            for pattern in patterns:
                for m in re.finditer(pattern,text):records.append({**base,'kind':'declaration','page':p['page'],'period':period,'fact':m[0],
                                                                  'mode':'专项法律意见，按本次发行、列示主体、原报告期及重大性标准适用' if legal else '发行人本报告期披露，非独立全量核查'})
        extraction=meta.get('document_extraction') or {}
        for key in ('omitted_pages','needs_ocr_pages'):
            counts[key]+=len(extraction[key]) if isinstance(extraction.get(key),list) else int(extraction.get(key) or 0)
    # Keep separate decisions on the same case, including conflicting stages.
    unique=[];seen={}
    for r in records:
        key=(r['source_url'],r['kind'],r.get('fact'),r.get('date'),r.get('page'),r.get('document_id'))
        if key not in seen:
            r['row_occurrences']=1;unique.append(r);seen[key]=r
        else:
            seen[key]['row_occurrences']+=1;counts['identical_rows_folded']+=1
    selected=[];used=0
    for r in sorted(unique,key=lambda r:3 if r['kind'] in {'guarantee','pledge'} else 0):
        size=len(json.dumps(r,ensure_ascii=False))
        if used+size<=limit:selected.append(r);used+=size
        else:counts['budget_excluded']+=1
    gaps=['接口计数分别表示文书、立案、开庭等条目，不能相加为案件数；没有案号和程序衔接，不推定这些记录相互重复或均已结案。',
          '数据库默认查询与当前在册覆盖不能证明全历史无处罚、无失信或无重大风险；接口失败、权限/额度限制和零命中分别披露。',
          '撤诉、移送、调解、实体判决、执行及终结本次执行分开；未取得后续程序不能证明履行完毕，金额不明不等于零。',
          '涉案/诉请金额、判令支付、预计负债、已支付及执行回款分别核对；美元与人民币、万元与元不直接加总，未形成预计负债不等于没有风险。',
          '公司、子公司、股东和管理人员责任分别绑定；担保与质押是需要核对敞口的事项，不能仅凭条目数判断违法或正常融资。',
          '司法记录以外的产品召回、行政监管措施、纪律处分、负面报道与供应链争议需按各自原件核查，问询或注册终止不自动等同处罚。']
    if counts['needs_ocr_pages']:gaps.append(pending_ocr_notice(sources,'存在低文字页尚未执行OCR；不将文字提取当扫描识别，不以未识别到内容证明无风险。'))
    if counts['omitted_pages']:gaps.append('部分原件尚未提取全文，未检出不等于未披露。')
    if counts['budget_excluded']:gaps.append('部分明细超出本章证据预算，不能据此概括全量结果。')
    if counts['formatter_truncation']:gaps.append('专业平台内容存在格式化行/字段截断，需回已保存的原始返回核对，不能声称已核完全部明细。')
    if any(r['kind']=='pledge' and '解除' in r['fields'].get('状态','') for r in selected):gaps.append('质押工具虽以当前生效为默认语义，返回明细包含已解除状态；需按原公告核对各笔最新状态，不能把全部计数视为仍在押。')
    if any(r['kind']=='guarantee' and r['fields'].get('履行状态')=='待查' for r in selected):gaps.append('已得担保明细仍有履行状态待查，未形成可核对的当前担保余额、到期、代偿及反担保有效性，不据此判为持续存续或无实质风险。')
    if not any(r['kind']=='case' for r in selected):gaps.append('尚无绑定完整当事人和案号的母公司具体裁判记录；风险扫描不能替代案件明细。')
    from .company_selection_audit import selection_audit
    return {'version':VERSION,'target_name':target,'facts':selected,'source_notes':notes,'coverage':coverage,'query_attempts':query_attempts or [],
            'selection_audit':selection_audit(unique,selected),
            'information_gaps':gaps,'diagnostic':{'candidate_claims':len(unique),'delivered_claims':len(selected),
            'by_kind':dict(Counter(r['kind'] for r in selected)),'filters':dict(counts)}}


def render_judicial(p):
    f=p['facts'];lines=['## 9. '+TITLE,'','### 核心事实汇总','']
    for attempt in p.get('query_attempts') or []:
        if attempt.get('status')=='failed':lines+=['- 专业平台调用未成功：'+attempt.get('tool','风险接口')+'；不计为无记录，需补齐查询。']
        if attempt.get('status')=='not_queried':
            reason={'quota_exceeded':'账户额度不足','unauthorized':'鉴权失败','rate_limited':'平台限流',
                    'not_configured':'未配置接入','initialization_failed':'连接初始化失败',
                    'transport_failed':'网络调用异常'}.get(attempt.get('reason'),'平台暂不可用')
            lines+=['- 专业平台尚未查询：'+attempt.get('tool','风险接口')+'（'+reason+'）；不计为无记录，需补齐查询。']
    for c in p['coverage']:
        date=c['retrieved_at']
        if c.get('retrieved_at_basis')=='source_created_at':date='入库时间'+date+'（原查询时间未单列）'
        lines+=['- '+c['fact']+'；'+date+' '+refs(c)]
    scans=[r for r in f if r['kind']=='scan']
    if scans:lines+=_table(['扫描因子','接口条目数','明细工具与证据'],[[r['factor'],str(r['count']),r['detail_tool']+'；'+refs(r)] for r in scans])
    for r in f:
        if r['kind']=='lookup':lines+=['- '+r['fact']+' '+refs(r)]
    lines+=['','计数是查询线索；本章不将零命中扩写为历史清白，也不从有记录推定违法或重大业务影响。',
            '','### 风险事项分类核查表','','**具体司法与劳动仲裁记录**','']
    cases=[r for r in f if r['kind'] in {'case','labour'}]
    judgments=[r for r in cases if r['kind']=='case']
    if judgments:lines+=['本章保留'+str(len(judgments))+'条裁判列表记录，涉及'+str(len({r['case_number'] for r in judgments}))+'个完整案号编号；同案不同文书/日期/程序分别保留，“之一”等补充文书未擅自并案，这不是全量独立案件数。','']
    if cases:lines+=_table(['案号/文书日期','主体角色与数据性质','程序/结果','金额与出处'],[
        [r['case_number']+'；'+r['date'],r['role']+'；'+r.get('mode','仲裁公告，非裁决'),r['stage']+'；'+r.get('result','公告未提供裁决结果'),r['amount']+'；'+refs(r)] for r in cases])
    else:lines+=['尚未形成可绑定案号与当事人角色的具体记录，不能由风险汇总推定胜败、结案和责任。']
    for r in f:
        if r['kind']=='case_detail':lines+=['- 文书分段核验：'+r['fact']+'（'+r['mode']+'） '+refs(r)]
        if r['kind']=='court_identity':lines+=['- '+r['fact']+' '+refs(r)]
    regulators=[r for r in f if r['kind'] in {'administrative_penalty','regulatory_remediation'}]
    if regulators:
        lines+=['','**行政监管决定与后续整改**','',
                '行政处罚及监管整改与法院裁判分列；后续评估不抹去历史决定，决定金额不当作当前未付余额。','']
        lines+=_table(['原件日期及机关','具体记载','性质及核验边界','来源'],[
            [r['date']+'；'+r['authority'],r['fact'],r['mode']+'；'+r['boundary'],refs(r)]
            for r in sorted(regulators,key=lambda r:r['date'])])
    lines+=['','**发行人及专项法律文件列示事项**','']
    disclosed=[r for r in f if r['kind']=='disclosed_case']
    if disclosed:lines+=_table(['文件期/集团涉及方','涉案金额/预计负债','程序与裁判结果','执行情况/原页'],[
        [r['period']+'；'+r['as_of']+'；'+r['case_description'],r['amount']+'；预计负债：'+r['provision'],r['stage']+'；'+r['result'],r['execution']+'；'+refs(r)+'（物理页'+','.join(map(str,r['pages']))+'）'] for r in disclosed])
    for r in disclosed:
        if '暂无财产可供执行' in r['execution']:
            lines+=['- 回款核验重点：'+r['execution']+'；需按该案的受偿方与付款方核对后续资产线索、实际回款及债权减值，不能将追偿方归作为被执行失信主体。 '+refs(r)+f"（物理页{r['page']}）"]
    for r in f:
        if r['kind']=='declaration':lines+=['- '+r['period']+'原文声明：'+r['fact']+'（'+r['mode']+'） '+refs(r)+f"（物理页{r['page']}）"]
    for r in p['source_notes']:lines+=['- '+r['fact']+' '+refs(r)+f"（物理页{r['page']}）"]
    lines+=['','不同文件时期、重大性标准和集团范围分别保留。旧期律师对某次融资的意见不覆盖全部接口记录；本期无重大诉讼的自报也不抹去其他诉讼及执行事项。',
            '','**担保、质押与业务敞口**','']
    for r in f:
        if r['kind']=='disclosed_exposure':lines+=['- '+r['period']+'原文余额：'+r['fact']+'（'+r['mode']+'） '+refs(r)+f"（物理页{r['page']}）"]
    for kind,title in [('guarantee','担保'),('pledge','股权质押')]:
        group=[r for r in f if r['kind']==kind];shown=sorted(group,key=lambda r:r['date'],reverse=True)[:8]
        if shown:
            lines+=['- '+title+'：本章证据包保留'+str(sum(r['row_occurrences'] for r in group))+'行明细，下表按公告日期展示前'+str(len(shown))+'组字段；相同字段行折叠展示，不证明属于同一笔义务，未将公示笔数或历史解除记录合计为当前余额。']
            lines+=_table(['公告日期','原始字段与状态','相同字段行数/证据'],[[r['date'],r['fact'],str(r['row_occurrences'])+'；'+refs(r)] for r in shown])
        else:lines+=['- '+title+'具体方向、对手方、当前状态和金额尚未绑定明细，不能直接判为正常或异常。']
    lines+=['','### 结论与行动建议','']+['- '+g for g in p['information_gaps']]
    return '\n'.join(lines)


def judicial_errors(text,p):
    errors=[]
    if text.strip()!=render_judicial(p).strip():errors.append('第九章存在未受原始司法证据支持的改写')
    if not p['facts']:errors.append('第九章尚无可核对记录')
    allowed={r['evidence_id'] for key in ('facts','source_notes','coverage') for r in p[key]}
    if set(cited_evidence_ids(text))-allowed:errors.append('第九章存在未知证据编号')
    return errors
