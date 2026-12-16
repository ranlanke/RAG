"""Resolve operational and financial claims to the issuer's interim disclosure."""

import re
from urllib.parse import urlsplit

from .company_growth_review import _exchange_pages
from .company_evidence import get, source_body
from .company_management import DATE, iso
from .company_source_review import evidence_id
from .company_text import match_compact


_ECOSYSTEM = (
    r'在业务拓展与生态合作领域，公司展示了具体的执行进展数据。报告期内，'
    r'公司深化“立足亚太，服务全球”的全球化战略，海外业务收入达到(?P<overseas>[\d,]+)万元，'
    r'同比增长(?P<overseas_yoy>[\d.]+)%，合同签约金额同比增长(?P<contracts>[\d.]+)%。'
    r'在生态建设方面，公司携手伙伴成立“(?P<alliance>[^”\n]+)”，并与全国超(?P<partners>[\d,]+)所院校及社会机构开展合作，'
    r'体现了外部资源整合的执行落地情况。'
)
_ECOSYSTEM_PRIOR = (
    r'此外，公司在组织优化方面推进AI提效，截至报告期末员工数量为(?P<employees>[\d,]+)人，'
    r'较(?P<year>20\d{2})年初减少(?P<decrease>[\d,]+)人，反映了人才结构优化的执行结果。'
)
_ECOSYSTEM_NOW = r'同一报告披露，公司同时推进AI提效与人才结构调整。'
_NETWORK = (
    r'根据(?P<company>[^。\n]{4,44})(?P<year>20\d{2})年半年度报告披露，'
    r'公司在面对市场变化时展现了全球化布局的扩展能力。报告期内，公司深化“立足亚太，服务全球”的全球化2.0战略，'
    r'形成覆盖(?P<covered>\d+)余个国家和地区、辐射(?P<reached>\d+)多个国家和地区的全球服务网络'
)
_EARNINGS = (
    r'(?P<amount>[\d,]+)元，(?:较)?上年同期(?:为)?(?P<previous>[\d,]+)元(?:，)?增长(?P<growth>[\d.]+)%'
)
_NETWORK_NOW = (
    _NETWORK + r'。公司同期在多个地区新增和扩建本地服务机构，以支持海外及出海企业。'
    r'\[(?P<source>E-[0-9A-F]{12})\]\n\n(?P=year)年上半年营业收入为' + _EARNINGS.replace('增长','同比增长')
    + r'。同一份半年报披露了AI提效和人员结构调整。'
    r'现有披露未量化这些措施对成本或营收的单独影响，也不足以评价重大亏损情境下的治理决策机制。'
    r'\[(?P=source)\]'
)
_NETWORK_PRIOR = (
    _NETWORK + r'\[1\]。这一布局旨在通过本地化服务机构的新增及扩建，提升对海外及出海企业的数智化服务能力，'
    r'以应对国内市场竞争及寻求新的增长空间。\n\n在经营业绩层面，报告显示公司营业收入呈现温和增长态势。'
    r'本期（(?P=year)年上半年）营业收入为' + _EARNINGS + r'\[2\]。'
    r'尽管营收实现正增长，但结合报告中提及的员工数量减少（比(?P=year)年初减少(?P<decrease>[\d,]+)人）及AI提效措施，'
    r'反映出公司在控制成本与优化结构方面的应变举措。'
    r'然而，仅凭现有片段无法全面评估其在技术迭代或重大亏损情境下的具体治理决策机制，'
    r'上述数据主要体现其业务规模扩张与财务表现的直接结果。'
    r'据原文披露：“形成覆盖 (?P=covered) 余个国家和地区、辐射 (?P=reached) 多个国家和地区的全球服务网络。”'
    r'及“营业收入 (?P=amount) (?P=previous) (?P=growth)”。'
)
_BODY_ECOSYSTEM = re.compile(r'(?m)^'+_ECOSYSTEM+_ECOSYSTEM_NOW+r'\[(?P<source>E-[0-9A-F]{12})\]$')
_BODY_NETWORK = re.compile(r'(?m)^'+_NETWORK_NOW+r'$')
_OLD_ECOSYSTEM = re.compile(_ECOSYSTEM+_ECOSYSTEM_PRIOR)
_OLD_NETWORK = re.compile(_NETWORK_PRIOR)
_LINE_AMOUNT = r'(-?[\d,]+)'


_AUDIT_AUTHORITY = re.compile(
    r'(?m)^在会计师事务所聘任这一关键审计监督事项上，章程第[一二三四五六七八九十百]+条明确规定：'
    r'“公司聘用会计师事务所必须由股东会决定，董事会不得在股东会决定前委任会计师事务所。”[^\n]+$'
)
_AUDIT_RECAP = re.compile(
    r'(?ms)(^\*\*1\. 外部审计机构聘任的决策权限划分\*\*\n)根据《[^\n]+章程》'
    rf'（{DATE}披露版本），公司在财务监督相关的核心权力分配上.*?(?=\n\n\*\*2\. 控制权与高管职责的稳定性\*\*)'
)


def _approved_charters(target,sources,cutoff,indexed_ids):
    name = match_compact(target)
    originals = {sid:pages for sid,pages in _exchange_pages(sources,cutoff)
                 if indexed_ids is None or sid in indexed_ids}
    charter_url_date = {evidence_id(source):match[1] for source in sources
                        if (match:=re.search(r'/(20\d{2}-\d{2}-\d{2})/',str(get(source,'url') or '')))}
    agenda = []
    adopted = []
    for sid,pages in originals.items():
        title = match_compact(pages[1])
        for page,raw in pages.items():
            body = match_compact(raw)
            agenda_year = re.search(re.escape(name)+r'(20\d{2})年年度股东会会议资料',title)
            result_year = re.search(re.escape(name)+r'(20\d{2})年年度股东会决议公告',title)
            if agenda_year and (named:=re.search(rf'修订后的《公司章程》详见公司于(?P<day>{DATE})在[^。]+'
                                                    +re.escape(name)+r'章程（[^）]+修订版）',body)):
                agenda.append((agenda_year[1],iso(named['day']),sid,page))
            if result_year and '议案名称：《公司关于修订〈公司章程〉的议案》审议结果：通过' in body:
                if meeting:=re.search(rf'股东会召开的时间：(?P<day>{DATE})',title):
                    adopted.append((result_year[1],meeting['day'],sid,page))
    for year,posted,agenda_id,agenda_page in agenda:
        for approved_year,meeting,result_id,result_page in adopted:
            if year!=approved_year or posted>iso(meeting):
                continue
            for sid,pages in originals.items():
                if charter_url_date.get(sid)!=posted or not match_compact(pages[1]).startswith(name+'章程'):
                    continue
                effective = [page for page,raw in pages.items()
                             if '本章程自股东会审议通过之日起生效' in match_compact(raw)]
                if len(effective)!=1:
                    continue
                yield sid,pages,effective[0],agenda_id,agenda_page,result_id,result_page,meeting


_RELATED_VOTE_ROW = re.compile(
    r'(?m)^\| \*\*关联交易\*\* \| 金额 > (?P<amount>[\d,]+)万元 且 > 净资产(?P<ratio>[\d.]+)% '
    r'\(排除担保/资助等\) \| - \|$'
)


def project_related_vote_threshold(section, target, sources, cutoff='', *, indexed_ids=None):
    """Preserve the inclusive boundary and exact exclusions in a charter comparison row."""
    row = _RELATED_VOTE_ROW.search(section)
    if not row:
        return section
    amount = row['amount'].replace(',', '')
    ratio = row['ratio']
    rules = re.compile(
        r'(第[一二三四五六七八九十百]+条)关联交易（提供担保、财务资助、受赠现金资产、单纯减免公司义务的债务除外）'
        rf'金额在人民币{amount}万元以上，且占公司最近一期经审计净资产（合并报表口径）绝对值{re.escape(ratio)}%以上的关联交易，'
        r'应当将该交易提交股东会审议决定。'
    )
    verified = set()
    for sid, pages, effective_page, _, _, vote, vote_page, meeting in _approved_charters(
            target, sources, cutoff, indexed_ids):
        if '“以上”、“以内”、“以下”，都含本数' not in match_compact(pages[effective_page]):
            continue
        for n, raw in pages.items():
            text = match_compact(raw)
            if clause := rules.search(text):
                verified.add((meeting, vote, vote_page, sid, n, clause[1]))
    if not verified:
        return section
    latest = max(iso(entry[0]) for entry in verified)
    current = [entry for entry in verified if iso(entry[0]) == latest]
    if len(current) != 1:
        return section
    meeting, vote, vote_page, sid, page, clause = current[0]
    replacement = (
        f'| **关联交易** | 金额≥{amount}万元，且占最近一期经审计合并净资产绝对值≥{ratio}%。'
        f'排除担保、财务资助、受赠现金资产和单纯减免公司义务的债务（{clause}，章程 PDF 第 {page} 页）[{sid}]。'
        f'{meeting}股东会通过该版章程（决议 PDF 第 {vote_page} 页）[{vote}] | - |'
    )
    tail = re.sub(r'\A(\s*)\*资料来源：([^\n]+公司章程（[^\n]+披露）)\*',
                  r'\1*担保和财务资助两行资料来源：\2*', section[row.end():], count=1)
    return section[:row.start()] + replacement + tail


_ASSISTANCE_PROSE = re.compile(
    r'(?m)^\* +\*\*财务资助控制\*\*：特定情形下的财务资助需在董事会审议通过后提交股东会审议，'
    r'触发条件包括单笔超净资产(?P<ratio>[\d.]+)%、被资助方资产负债率超(?P<leverage>[\d.]+)%或'
    r'12个月累计超净资产(?P=ratio)%。合并报表内非关联控股子公司可豁免上述股东会审议规定。$'
)

_APPROVAL_THRESHOLD = re.compile(
    r'(?:与关联方发生的交易)?(?:金额)?(?:在|≥)?(?P<amount>[\d,]+)万元(?:人民币)?(?:以上)?且'
    r'占(?:公司)?(?:最近一期经审计)?净资产(?:绝对值)?(?:≥)?(?P<ratio>[\d.]+)%(?:以上)?'
    r'(?:的关联交易|的)?[：:]?(?:由|需)?董事会(?:审议)?决定'
)
_ISSUER_APPROVAL_RULE = re.compile(
    r'公司拟与关联法人发生的交易金额超过(?P<amount>[\d,]+)万元且占公司最近一期经审计净资产绝对值'
    r'(?P<ratio>[\d.]+)[%％]以上的关联交易，由董事会审议决定'
)
_LISTING_APPROVAL_RULE = re.compile(
    r'6\.3\.6除本规则第6\.3\.11条的规定外，上市公司与关联人发生的交易达到下列标准之一的，'
    r'应当经全体独立董事过半数同意后履行董事会审议程序，并及时披露：[^。]+'
    r'（二）与关联法人（或者其他组织）发生的交易金额（包括承担的债务和费用）在(?P<amount>[\d,]+)万元以上，'
    r'且占上市公司最近一期经审计净资产绝对值(?P<ratio>[\d.]+)%以上的交易。'
)


def project_related_transaction_approval(section, number, target, sources, cutoff='', *, indexed_ids):
    """Keep the issuer's internal trigger and the exchange requirement distinct."""
    if not _APPROVAL_THRESHOLD.search(section):
        return section, []
    owner = match_compact(target)
    published = {evidence_id(source): m[1] for source in sources
                 if (m:=re.search(r'/(20\d{2}-\d{2}-\d{2})/',str(get(source,'url') or '')))}
    signed, adopted = [], []
    for sid, pages in _exchange_pages(sources, cutoff):
        if sid not in indexed_ids:
            continue
        cover = match_compact(pages[1])
        if cover.startswith(owner+'关联交易管理制度') and '股东会审议通过' in match_compact(pages[max(pages)]):
            for page, raw in pages.items():
                if rule := _ISSUER_APPROVAL_RULE.search(match_compact(raw)):
                    signed.append((sid, page, published[sid], rule['amount'].replace(',', ''), rule['ratio']))
        if owner not in cover or '股东大会决议公告' not in cover:
            continue
        date = re.search(rf'股东大会召开的时间：(?P<day>{DATE})', cover)
        if date:
            for page, raw in pages.items():
                if '关于修订〈'+owner+'关联交易管理制度〉的议案》审议结果：通过' in match_compact(raw):
                    adopted.append((date['day'],sid,page))
    if len(set(signed)) != 1 or len({row[0] for row in adopted}) != 1:
        return section, []
    sid, page, policy_date, amount, ratio = signed[0]
    vote_date,vote_id,vote_page = min(adopted)
    if iso(vote_date)<policy_date:
        return section, []
    exchange_ids = set()
    for source in sources:
        eid = evidence_id(source)
        url = urlsplit(str(get(source,'url') or ''))
        metadata = get(source,'source_metadata') or {}
        exchange_date = metadata.get('published_date', '')
        if (eid not in indexed_ids or url.scheme!='https' or url.hostname!='www.sse.com.cn'
                or not url.path.startswith('/lawandrules/') or not re.fullmatch(r'20\d{2}-\d{2}-\d{2}',exchange_date)
                or (cutoff and exchange_date>cutoff)):
            continue
        body, kind = source_body(source)
        rule = _LISTING_APPROVAL_RULE.search(match_compact(body))
        if rule and kind!='discovery_summary' and (rule['amount'],rule['ratio'])==(amount,ratio):
            exchange_ids.add(eid)
    if len(exchange_ids)!=1:
        return section, []
    exchange_id = exchange_ids.pop()
    versions = []
    rendered = []
    explained = False
    anchor = (f'{vote_date}股东大会通过该制度修订（决议 PDF 第 {vote_page} 页）。[{vote_id}]'
              '上交所《股票上市规则》第6.3.6条规定，与关联法人或其他组织的交易金额'
              f'达到{amount}万元，且占最近一期经审计净资产绝对值至少{ratio}%时，'
              f'应先经全体独立董事过半数同意，再履行董事会审议并及时披露。第6.3.11条另列例外。[{exchange_id}]')

    def replace(match):
        if (match['amount'].replace(',', ''), match['ratio']) != (amount, ratio):
            return match[0]
        return (f'与关联法人发生的交易金额超过{amount}万元且占最近一期经审计净资产绝对值至少{ratio}%时，'
                f'按公司制度由董事会审议（关联交易管理制度第七条，PDF 第 {page} 页）[{sid}]')

    for line in section.splitlines(keepends=True):
        updated = line if line.lstrip().startswith('>') else _APPROVAL_THRESHOLD.sub(replace,line)
        if updated!=line:
            versions.append(line.rstrip('\r\n'))
            if number==10 and not explained and not line.startswith('|'):
                line_break = '\n' if line.endswith('\n') else ''
                updated = updated.rstrip('\r\n') + line_break + '\n'+anchor+line_break
                explained = True
        rendered.append(updated)
    return ''.join(rendered), versions


def related_approval_receipt_basis(section, archived, number, target, sources, cutoff='', *, indexed_ids):
    """Rebuild the earlier review text only when the entire correction replays exactly."""
    if '关联交易管理制度第七条' not in section:
        return section
    revised = section
    for original in dict.fromkeys(archived):
        if '\n' in original or not _APPROVAL_THRESHOLD.search(original):
            continue
        projected, replaced = project_related_transaction_approval(
            original+'\n', number, target, sources, cutoff, indexed_ids=indexed_ids)
        if replaced != [original]:
            continue
        projected = projected.rstrip('\n')
        # Chapter 10 explains the exchange rule once. Later corrected lines
        # carry the issuer's rule without repeating that explanation.
        for current in dict.fromkeys((projected, projected.replace('\n\n','\n',1), projected.splitlines()[0])):
            line = re.compile(r'(?m)^'+re.escape(current)+r'$')
            if len(list(line.finditer(revised))) == 1:
                revised = line.sub(lambda _: original, revised, count=1)
                break
    if revised != section:
        replay, _ = project_related_transaction_approval(
            revised, number, target, sources, cutoff, indexed_ids=indexed_ids)
        if replay == section:
            return revised
    return section


_ASSISTANCE_TABLE = re.compile(
    r'(?m)^\| \*\*财务资助\*\* \| 1\. 单笔超净资产(?P<ratio>[\d.]+)%<br>'
    r'2\. 被资助方资产负债率超(?P<leverage>[\d.]+)%<br>3\. 12个月累计超净资产(?P=ratio)%<br>'
    r'\*注：合并报表内非关联控股子公司可豁免\* \| I-[\da-fA-F]{16} \|$'
)


def project_financial_assistance_exemption(section, target, sources, cutoff='', *, indexed_ids=None):
    """State the charter's actual ownership test for financial assistance."""
    prose = _ASSISTANCE_PROSE.search(section)
    if not prose:
        return section, []
    ratio, leverage = prose['ratio'], prose['leverage']
    clause = re.compile(
        r'(?P<article>第[一二三四五六七八九十百]+条)公司发生的财务资助事项属于下列情形之一的，'
        r'还应当在董事会审议通过后提交股东会审议：'
        rf'（一）单笔财务资助金额超过公司最近一期经审计净资产的{re.escape(ratio)}%；'
        rf'（二）被资助对象最近一期财务报表数据显示资产负债率超过{re.escape(leverage)}%；'
        rf'（三）最近12个月内财务资助金额累计计算超过公司最近一期经审计净资产的{re.escape(ratio)}%；'
        r'（四）法律法规、证监会、证券交易所或公司章程规定的其他情形。'
        r'资助对象为公司合并报表范围内的控股子公司，且该控股子公司其他股东中不包含上市公司的'
        r'控股股东、实际控制人及其关联人的，可以免于适用前款规定。'
    )
    verified = set()
    for sid, pages, _, _, _, vote, vote_page, meeting in _approved_charters(target, sources, cutoff, indexed_ids):
        for page, raw in pages.items():
            if rule := clause.search(match_compact(raw)):
                verified.add((meeting, vote, vote_page, sid, page, rule['article']))
    if not verified:
        return section, []
    latest = max(iso(entry[0]) for entry in verified)
    choices = [entry for entry in verified if iso(entry[0]) == latest]
    if len(choices) != 1:
        return section, []
    meeting, vote, vote_page, sid, page, article = choices[0]
    replacement = (
        f'* **财务资助控制**：根据{meeting}股东会通过的章程（决议 PDF 第 {vote_page} 页）[{vote}]，'
        f'单笔或最近12个月累计资助超过公司最近一期经审计净资产的{ratio}%，或受助方最近一期财务报表的'
        f'资产负债率超过{leverage}%时，董事会通过后还需提交股东会。其他法定或章程规定的情形也适用。'
        '受助方须为合并范围内的控股子公司，且该子公司的其他股东中没有上市公司的控股股东、实际控制人及其关联人，'
        f'方可免用该款（章程{article}，PDF 第 {page} 页）。[{sid}]'
    )
    def table_reference(match):
        if (match['ratio'], match['leverage']) != (ratio, leverage):
            return match[0]
        archived.append(match[0])
        return f'| **财务资助** | 触发条件及豁免范围见本节财务资助控制项 | 章程 PDF 第 {page} 页 [{sid}] |'

    archived = [prose[0]]
    tail = _ASSISTANCE_TABLE.sub(table_reference, section[prose.end():], count=1)
    return section[:prose.start()] + replacement + tail, archived


def project_audit_charter_vote(section, target, sources, cutoff='', *, indexed_ids=None):
    """Bind auditor appointment clauses to the charter version the shareholders adopted."""
    authority = _AUDIT_AUTHORITY.search(section)
    recap = _AUDIT_RECAP.search(section)
    if not authority and not recap:
        return section
    clauses = [r'聘期一年，可以续聘。',r'公司聘用会计师事务所必须由股东会决定',
               r'公司解聘或者不再续聘会计师事务所由股东会作出决定',
               r'公司解聘或者不再续聘会计师事务所时，提前三十天事先通知会计师事务所，会计师事务所有权向股东会陈述意见']
    proofs = set()
    for sid,pages,effective,agenda_id,agenda_page,result_id,result_page,meeting in _approved_charters(
            target,sources,cutoff,indexed_ids):
        for page,raw in pages.items():
            body=match_compact(raw)
            numbers=[re.search(r'(第[一二三四五六七八九十百]+条)(?:(?!条公司解聘|条公司聘用|第[一二三四五六七八九十百]+条).){0,96}?'+clause,body)
                     for clause in clauses]
            if all(numbers):
                proofs.add((sid,page,effective,agenda_id,agenda_page,result_id,result_page,meeting,
                            tuple(match[1] for match in numbers)))
    if len(proofs)!=1:
        return section
    sid,page,effective_page,agenda_id,agenda_page,result_id,result_page,meeting,(term,hire,end,notice)=proofs.pop()
    revised = (f'{meeting}，股东会通过章程修订议案（股东会决议 PDF 第 {result_page} 页）。[{result_id}]'
               f'会议材料指向同次修订章程（会议材料 PDF 第 {agenda_page} 页）。[{agenda_id}]'
               f'章程规定自股东会通过之日起生效（章程 PDF 第 {effective_page} 页）。[{sid}]'
               f'该版章程{hire}规定，聘任会计师事务所由股东会决定，董事会在此前不得委任。'
               f'{term}规定聘期为一年，可续聘。{end}和{notice}规定，解聘或不再续聘由股东会决定，'
               f'应提前三十日通知事务所，事务所可向股东会陈述意见（章程 PDF 第 {page} 页）。[{sid}]')
    replacements = []
    if authority:
        replacements.append((authority,revised))
    if recap:
        content = '聘任、续聘和解聘程序见本节前述经股东会批准的章程。' if authority else revised
        replacements.append((recap,recap[1]+content))
    for match,text in sorted(replacements,key=lambda item:item[0].start(),reverse=True):
        section=section[:match.start()]+text+section[match.end():]
    return section


def verified_audit_charter_vote(section, finding, target, sources, indexed_ids, cutoff=''):
    old = finding['text'].strip()
    if not set(finding.get('evidence_ids',())) <= indexed_ids:
        return False
    revised = project_audit_charter_vote(old,target,sources,cutoff,indexed_ids=indexed_ids)
    if revised==old:
        return False
    if _AUDIT_AUTHORITY.search(old):
        return revised in section
    if not (earlier:=_AUDIT_RECAP.search(old)):
        return False
    if not (control:=_CONTROL_RECAP.search(revised)):
        return False
    current_charter=control[0].split(earlier[1],1)[1].split('\n\n',1)[0]
    projected=_control_recapped_scope(control,target,sources,cutoff,indexed_ids)
    return bool(projected and current_charter in section and projected in section)


_DIRECTOR_RULES = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+股份有限公司)章程（20\d{2}年\d{1,2}月\d{1,2}日披露版本）'
    r'及20\d{2}年年度股东会会议资料，公司在董事任职资格、行为准则及治理架构方面[^\n]+\n\n'
    r'在董事任职资格方面，章程第[^\n]+\n\n在董事行为规范方面，章程第[^\n]+\n\n'
    r'此外，章程第[^\n]+\n\n在治理架构调整方面，[^\n]+取消[^\n]+关联交易控制委员会[^\n]*\n\n'
    r'本次核验仅基于公司章程的制度文本及股东会提案，[^\n]+实际治理隐患做出事实性判断。$')
_DIRECTOR_LIABILITY = re.compile(
    r'(?m)^在治理制度层面，公司章程通过明确禁止性条款防范利益输送及董事不当行为。'
    r'章程规定公司不得直接或通过子公司向董事提供借款，且不以任何形式为董事纳税（薪酬个税除外），'
    r'旨在切断资金占用通道并规范税务合规(?:\[1\]|。\[E-[0-9A-F]{12}\])。?'
    r'针对潜在的人事动荡风险，章程设定了离职责任约束，规定任职尚未结束的董事若因擅自离职给公司造成损失，'
    r'应当承担赔偿责任，以此提高核心管理层非正常变动的违约成本(?:\[2\]|。\[E-[0-9A-F]{12}\])。?$')
_DIRECTOR_ARTICLE=r'(第[〇一二三四五六七八九十百]+条)'
_COMMITTEE_TRANSFER='取消关联交易控制委员会，将关联交易控制委员会相关工作及职责纳入独立董事专门会议'


def project_adopted_director_rules(section,target,sources,cutoff='',*,indexed_ids=None):
    """Resolve director safeguards and committee changes to the adopted charter."""
    rules=_DIRECTOR_RULES.search(section)
    liability=_DIRECTOR_LIABILITY.search(section)
    if not (rules or liability) or (rules and rules['issuer']!=target):
        return section
    originals=dict(_exchange_pages(sources,cutoff))
    accepted=set()
    for sid,pages,_,agenda,_,vote,vote_page,day in _approved_charters(target,sources,cutoff,indexed_ids):
        texts={n:match_compact(raw) for n,raw in pages.items()}
        def clause(anchor):
            candidates={(m[1],n) for n,raw in texts.items()
                        if (m:=re.search(_DIRECTOR_ARTICLE+anchor,raw))}
            return candidates.pop() if len(candidates)==1 else None
        departure=clause(r'任职尚未结束的董事，对因其擅自离职给公司造成的损失，应当承担赔偿责任。')
        borrowing=clause(r'公司不以任何形式为董事纳税[（(]董事在公司领取薪酬涉及的个人所得税除外[）)]。'
                         r'公司不得直接或通过子公司向董事提供借款。')
        eligibility=clause('公司董事为自然人，有下列情形之一的，不能担任公司的董事')
        loyalty=clause('董事应当遵守法律、法规和公司章程的规定，对公司负有忠实义务')
        related=clause('公司的董事不得利用其关联关系损害公司利益')
        agenda_pages=[n for n,raw in originals.get(agenda,{}).items() if _COMMITTEE_TRANSFER in match_compact(raw)]
        if liability and not (departure and borrowing):
            continue
        if rules:
            if not (eligibility and loyalty and related and len(agenda_pages)==1):
                continue
            e,l,r=(row[1] for row in (eligibility,loyalty,related))
            eligibility_text=texts[e]+texts.get(e+1,'')
            if not (all(key in eligibility_text for key in
                        ('因贪污、贿赂、侵占财产、挪用财产','执行期满未逾五年',
                         '缓刑考验期满之日起未逾二年','未清偿被人民法院列为失信被执行人'))
                    and all(key in texts[l] for key in ('不得利用内幕信息','不得利用职权收受贿赂','挪用公司资金'))
                    and all(key in texts[r] for key in
                            ('披露其关联关系的性质和程度','宣布关联董事回避','由非关联董事对关联交易事项进行审议表决'))
                    and any('独立董事专门会议审议' in raw for raw in texts.values())):
                continue
        accepted.add((day,sid,agenda,agenda_pages[0] if agenda_pages else None,vote,vote_page,
                      departure,borrowing,eligibility,loyalty,related))
    if not accepted:
        return section
    latest=max(iso(row[0]) for row in accepted)
    choices={row for row in accepted if iso(row[0])==latest}
    if len(choices)!=1:
        return section
    day,sid,agenda,agenda_page,vote,vote_page,departure,borrowing,eligibility,loyalty,related=choices.pop()
    revisions=[]
    if liability:
        d,dpage=departure
        b,bpage=borrowing
        revisions.append((liability,
            f'{day}股东会通过修订的章程（股东会决议 PDF 第 {vote_page} 页）。[{vote}]'
            f'该版{d}规定，任期未满的董事擅自离职给公司造成损失的，应承担赔偿责任。{b}禁止公司直接或通过子公司向董事提供借款，'
            f'并规定董事税款承担的限制和薪酬个税例外（章程 PDF 第 {bpage} 页）。[{sid}]'
            if dpage==bpage else
            f'{day}股东会通过修订的章程（股东会决议 PDF 第 {vote_page} 页）。[{vote}]'
            f'{d}规定任期未满的董事擅自离职给公司造成损失时的赔偿责任（章程 PDF 第 {dpage} 页）。[{sid}]'
            f'{b}禁止公司直接或通过子公司向董事提供借款，并规定董事税款承担的限制和薪酬个税例外（章程 PDF 第 {bpage} 页）。[{sid}]'))
    if rules:
        e,epage=eligibility
        l,lpage=loyalty
        r,rpage=related
        revisions.append((rules,
            f'{day}，股东会审议通过章程修订（决议公告 PDF 第 {vote_page} 页）。[{vote}]\n\n'
            f'- 董事任职资格。{e}列有刑罚、政治权利及失信被执行人的限制。执行期满未逾五年、缓刑考验期满未逾二年'
            f'等期限按条文适用（章程 PDF 第 {epage}、{epage+1} 页）。[{sid}]\n'
            f'- 董事忠实义务。{l}禁止收受贿赂、挪用公司资金和利用内幕信息牟利（章程 PDF 第 {lpage} 页）。[{sid}]\n'
            f'- 关联交易。{r}要求有关联关系的董事向董事会披露，并由非关联董事审议表决'
            f'（章程 PDF 第 {rpage} 页）。[{sid}]\n\n'
            f'提交股东会的修订说明列明，原关联交易控制委员会的职责纳入独立董事专门会议'
            f'（会议资料 PDF 第 {agenda_page} 页）。[{agenda}]独立董事会议对关联交易的具体执行情况仍需核对会议记录。'))
    for match,revised in sorted(revisions,key=lambda item:item[0].start(),reverse=True):
        section=section[:match.start()]+revised+section[match.end():]
    return section


_DIVIDEND_POLICY = re.compile(
    r'(?m)^(?:(?P<entity>[^。\n]{2,80})在治理层面建立了基于发展阶段和资金状况的差异化财务应对机制。'
    r'根据公司章程|\*[ \t]+\*\*章程规定：\*\* 公司章程)第[一二三四五六七八九十百]+条'
    r'(?=[^\n]*差异化[^\n]*现金分红)[^\n]*?80%[^\n]*?40%[^\n]*?20%。(?P<exception>[^\n]+)?$'
)


def project_dividend_charter_vote(section,target,sources,cutoff='',*,indexed_ids=None):
    """Use the latest supported vote and the charter's actual distribution denominator."""
    claim=_DIVIDEND_POLICY.search(section)
    if not claim or (claim['entity'] and match_compact(claim['entity'])!=match_compact(target)):
        return section
    matches=set()
    for sid,pages,_,_,_,vote,vote_page,meeting in _approved_charters(target,sources,cutoff,indexed_ids):
        for n,raw in pages.items():
            text=match_compact(raw)
            clause=re.search(r'(第[一二三四五六七八九十百]+条)公司董事会应当综合考虑[^。]{1,150}差异化的现金分红政策',text)
            ordered=('成熟期且无重大资金支出安排','80%','成熟期且有重大资金支出安排','40%','成长期且有重大资金支出安排','20%')
            if not clause or not re.search('.*?'.join(map(re.escape,ordered)),text[clause.end():]):
                continue
            exception=next((p for p,value in pages.items() if
                '可以不进行利润分配' in match_compact(value)
                and '资产负债率高于70%或经营性现金流为负' in match_compact(value)
                and '重大不确定性段落的无保留意见' in match_compact(value)),None)
            if claim['exception'] and exception is None:
                continue
            matches.add((meeting,vote,vote_page,sid,n,clause[1],exception))
    if not matches:
        return section
    newest=max(iso(row[0]) for row in matches)
    current={row for row in matches if iso(row[0])==newest}
    if len(current)!=1:
        return section
    meeting,vote,vote_page,sid,page,clause,exception=current.pop()
    prefix='* **章程规定**：' if claim[0].startswith('*') else ''
    revised=(f'{prefix}{meeting}股东会通过的章程（股东会决议 PDF 第 {vote_page} 页）。[{vote}]'
             f'该版{clause}规定，在进行利润分配时，现金分红占本次利润分配的最低比例为'
             '成熟期且无重大资金支出安排80%、成熟期且有重大资金支出安排40%、成长期且有重大资金支出安排20%'
             f'（章程 PDF 第 {page} 页）。[{sid}]')
    if claim['exception']:
        revised+=(f'该版另规定，最近一年审计意见为非无保留意见、无保留意见带持续经营重大不确定性段落、'
                 f'资产负债率高于70%或经营性现金流为负时，公司可以不进行利润分配（章程 PDF 第 {exception} 页）。[{sid}]')
    return section[:claim.start()]+revised+section[claim.end():]


def _number(value):
    return int(value.replace(',',''))


def _interim_results(target, sources, cutoff, allowed):
    """Recognize complete, period-bound facts in three native issuer pages."""
    cover=re.compile(re.escape(match_compact(target))+r'(20\d{2})年半年度报告')
    for sid,pages in _exchange_pages(sources,cutoff):
        if allowed is not None and sid not in allowed:
            continue
        company=cover.search(match_compact(pages[1]))
        if not company:
            continue
        year=company[1]
        overseas={}
        finance={}
        local=[]
        for number,page in pages.items():
            text=match_compact(page)
            operations=re.search(
                r'海外业务收入([\d,]+)万元，同比增长([\d.]+)%，合同签约金额同比增长([\d.]+)%，'
                r'海外客户数量突破[\d,]+家。[^。]*形成覆盖(\d+)余个国家和地区、辐射(\d+)多个国家和地区的全球服务网络',text)
            partners=re.search(r'与全国超([\d,]+)所院校及社会机构开展合作；携手伙伴成立“([^”]+)”',text)
            staff=re.search(r'推进ai提效，优化人才结构，完善人才梯队建设。'
                            rf'截至报告期末，公司员工数量为([\d,]+)人，比{year}年初减少([\d,]+)人',text)
            if operations and partners and staff and '海外业务进展情况' in text and '生态业务进展情况' in text:
                overseas[number]=(*operations.groups(),*partners.groups(),*staff.groups())
            rows=re.search(r'(?m)^营业收入[ \t]+'+_LINE_AMOUNT+r'[ \t]+'+_LINE_AMOUNT+r'[ \t]+([\d.]+)[ \t]*$',page)
            loss=re.search(r'(?m)^归属于上市公司股东的净利润[ \t]+'+_LINE_AMOUNT+r'[ \t]+'+_LINE_AMOUNT+r'[ \t]*$',page)
            cash=re.search(r'(?m)^经营活动产生的现金流量净额[ \t]+'+_LINE_AMOUNT+r'[ \t]+'+_LINE_AMOUNT+r'[ \t]*$',page)
            if (rows and loss and cash and '主要会计数据本报告期（1－6月）上年同期' in text
                    and _number(loss[2])<_number(loss[1])<0 and _number(cash[1])<_number(cash[2])<0):
                finance[number]=(*rows.groups(),*loss.groups(),*cash.groups())
            if '于欧洲、北美、中东非等地区新增及扩建本地化服务机构' in text:
                local.append(number)
        if len(overseas)==len(finance)==len(local)==1:
            op_page,op_values=overseas.popitem()
            fin_page,fin_values=finance.popitem()
            op_fields=('overseas','overseas_yoy','contracts','covered','reached','partners','alliance','employees','decrease')
            fin_fields=('amount','previous','growth','net','net_prev','cash','cash_prev')
            yield {'sid':sid,'company':target,'year':year,'op_page':op_page,'fin_page':fin_page,'local_page':local[0],
                   **dict(zip(op_fields,op_values)),**dict(zip(fin_fields,fin_values))}


def _matched_result(match, proofs):
    values=match.groupdict()
    choice=[]
    for proof in proofs:
        if all(match_compact(proof[k])==match_compact(v)
               for k,v in values.items() if k in proof and v is not None):
            choice.append(proof)
    # Year, figures and physical pages must agree across duplicate issuer filings.
    alternatives={tuple((key,value) for key,value in row.items() if key!='sid') for row in choice}
    return min(choice,key=lambda row:row['sid']) if len(alternatives)==1 else None


def _operating_paragraph(r, alliance, people_section):
    year,employees,decrease,sid,page=(r[key] for key in ('year','employees','decrease','sid','op_page'))
    cite=f'（半年报 PDF 第 {page} 页）。[{sid}]'
    people=(f'{year}年6月末，公司员工{employees}人，比年初减少{decrease}人'+cite)
    row=rf'(?m)^\| {year}年6月30日 \| {re.escape(employees)}人 \| -{re.escape(decrease)}人 \| 半年报 PDF 第 {page} 页 \[E-[0-9A-F]{{12}}\] \|$'
    if re.search(row,people_section):
        people='同期员工期末人数及较年初净变动见第8章。'
    return (f'{year}年上半年，海外业务收入为{r["overseas"]}万元，同比增长{r["overseas_yoy"]}%，'
            f'海外合同签约金额同比增长{r["contracts"]}%'+cite+
            f'生态合作方面，公司披露与伙伴成立“{alliance}”，并与全国超{r["partners"]}所院校及社会机构开展合作'+cite+people)


def _resilience_paragraph(r):
    def amount(key):
        return abs(_number(r[key]))
    return (f'{r["year"]}年上半年，公司披露其服务网络覆盖{r["covered"]}余个国家和地区、'
            f'辐射{r["reached"]}多个国家和地区（半年报 PDF 第 {r["op_page"]} 页）。[{r["sid"]}]'
            f'公司在欧洲、北美、中东非等地区新增或扩建本地化服务机构（半年报 PDF 第 {r["local_page"]} 页）。[{r["sid"]}]\n\n'
            f'同期合并营业收入{r["amount"]}元，上年同期为{r["previous"]}元，同比增长{r["growth"]}%。'
            f'归母净亏损{amount("net"):,}元，较上年同期的{amount("net_prev"):,}元收窄。'
            f'经营活动现金净流出{amount("cash"):,}元，高于上年同期的{amount("cash_prev"):,}元'
            f'（半年报 PDF 第 {r["fin_page"]} 页）。[{r["sid"]}]'
            '海外布局已有具体动作，合并口径的盈利和现金流仍承压。公开披露未量化组织调整对成本或营收的单独影响。')


def project_budget_governance_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep budget decision authority within the scope stated by the issuer."""
    from .company_growth_review import _issuer_prospectus_pages

    claim=re.search(r'(?m)^根据《[^》\n]+债券募集说明书》，公司建立了以董事会为最高决策机构、'
                    r'各职能部门分工明确的内部治理架构。',section)
    if not claim:
        return section
    matches=set()
    for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        governance=[n for n,text in pages.items()
                    if '股东会是公司的权力机构' in text and '审议批准董事会的报告' in text
                    and '执行股东会的决议' in pages.get(n+1,'') and '决定公司的经营计划和投资方案' in pages.get(n+1,'')]
        budget=[n for n,text in pages.items() if '董事会为计划预算工作的最高决策机构' in text
                and '企业管理部是集团计划预算工作的组织推动机构' in text]
        if len(governance)==len(budget)==1:
            matches.add((sid,governance[0],budget[0]))
    if len(matches)!=1:
        return section
    sid,n,budget=matches.pop()
    revised=('募集说明书将股东会列为公司权力机构，董事会执行股东会决议并决定经营计划和投资方案'
             f'（募集说明书 PDF 第 {n}、{n+1} 页）。[{sid}]'
             '在计划预算工作中，董事会承担最高决策职责，企业管理部负责组织推动'
             f'（募集说明书 PDF 第 {budget} 页）。[{sid}]')
    return section[:claim.start()]+revised+section[claim.end():]



_ENTERPRISE_ORGANIZATION_RECAP = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)(?P<year>20\d{2})年年度报告，'
    r'公司在报告期内对大型企业客户业务板块进行了组织架构优化。具体而言，公司调整了行业客户事业部的组织方式与资源部署，'
    r'旨在提升该事业部的客户覆盖能力及整体组织能力。'
    r'这一调整被视为公司应对市场变化、强化核心业务竞争力的内部管理举措。$'
)
_ORGANIZATION_STAFFING_RECAP = re.compile(
    r'(?m)^(?:此外，公开披露的工商登记信息显示，(?P<historical_issuer>[^，\n]+)'
    r'成立于\d{4}年\d{1,2}月\d{1,2}日，法定代表人为[^，\n]{2,25}，注册资本为[\d,.]+万元人民币。|'
    r'20\d{2}年\d{1,2}月披露的[^\n。]+关联交易核查意见载有(?P<current_issuer>[^\n。]+?)'
    r'注册资本[\d,.]+万元（PDF 第 \d+ 页）。\[E-[0-9A-F]{12}\]后续披露的登记金额及来源差异见第2章。)'
    r'结合年报中关于“进一步优化业务组织，继续控制人员规模、优化人员结构”的描述'
    r'（报告期末员工数量为(?P<total>[\d,]+)人，较(?P<base>20\d{2})年末减少(?P<decrease>[\d,]+)人），'
    r'可以看出公司在保持法定架构稳定的同时，正在通过动态调整内部事业部结构和人员配置来适应业务发展需求。$'
)
_INCENTIVE_AUTHORITY_RECAP = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)章程，公司内部激励机制的制度设计明确了股东会与总裁在薪酬、福利及股权激励方面的职权划分。'
    r'在决策层面，股东会作为权力机构，依法行使审议股权激励计划和员工持股计划的职权，'
    r'确立了长期激励方案的最高审批权限。在执行与管理层面，总裁对董事会负责，'
    r'拥有拟定公司职工的工资、福利、奖惩事项的职权，并决定公司职工的聘用和解聘。'
    r'上述规定构成了公司从短期薪酬福利到长期股权激励的制度框架。$'
)
_INCENTIVE_EXECUTION_RECAP = re.compile(
    r'(?m)^(?:人员规模和变动口径详见第8章。股权激励方面，|'
    r'在组织与人员变动方面，据20\d{2}年半年度报告披露，截至报告期末，公司员工数量为[\d,]+人，'
    r'比20\d{2}年初减少[\d,]+人。公司在报告中指出，报告期内推进AI提效，优化人才结构，完善人才梯队建设。此外，)'
    r'(?P<year>20\d{2})年年报披露了(?:具体的股权激励执行结果|以下执行结果)：(?P=year)年(?P<cancel_month>\d{1,2})月回购注销限制性股票(?P<shares>[\d,]+)股；'
    r'(?P=year)年(?P<option_month>\d{1,2})月作废股票期权(?P<options>[\d,]+)份；'
    r'(?P<plan>20\d{2})年员工持股计划第一个考核期(?:归属股份|公告确认可归属)(?P<vesting>[\d,]+)股'
    r'(?:（届满公告 PDF 第 \d+ 页）。\[E-[0-9A-F]{12}\]|。)'
    r'上述数据反映了公司在人力资源配置及激励制度上的具体落地动作。'
    r'需注意的是，仅凭章程条款、员工总数变动及部分激励执行数据，尚不足以全面评估具体激励方案的实际落地效果及对个体员工的激励强度。$'
)
_SEGMENT_RECAP = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)(?P<interim>20\d{2})年半年度报告及(?P<annual>20\d{2})年年度报告摘要，'
    r'公司构建了以“全球化2\.0”战略为导向[^\n]+?'
    r'公司设立(?P<locations>[^。\n]+?)三大产品研发中心，形成覆盖(?P<coverage>\d+余个国家和地区)、'
    r'辐射(?P<reach>\d+多个国家和地区)的全球服务网络[^\n]*\n\n'
    r'在业务板块与客户经营组织模式方面，[^\n]+\n(?:[1-5]\. \*\*[^\n]+\n){5}\n'
    r'这种架构体现了[^\n]+。\n\n'
    r'\| 组织维度 \| 具体架构/布局特征 \| 依据来源 \|\n\| :--- \| :--- \| :--- \|\n'
    r'(?:\| \*\*[^\n]+\n){6}\n'
    r'\*注：上述信息源自公司公开披露文件，[^\n]+?回购注销限制性股票[\d,]+股、'
    r'作废股票期权[\d,]+份、员工持股计划(?:确认可|)归属[\d,]+股等。\*'
    r'(?:\n\n(?:\[E-[0-9A-F]{12}\])+)?$'
)
_CONTROL_RECAP = re.compile(
    r'(?m)^(?P<issuer>[^。\n]+?)在治理结构与财务合规方面的权责边界有明确的制度界定，'
    r'主要体现在公司章程对会计师事务所聘任权的严格划分以及年度报告披露的控制权稳定性上。\n\n'
    r'\*\*1\. 外部审计机构聘任的决策权限划分\*\*\n[^\n]+\n\n'
    r'\*\*2\. 控制权与高管职责的稳定性\*\*\n根据《(?P=issuer)(?P<year>20\d{2})年年度报告》，[^\n]+\n'
    r'\*[ \t]+\*\*控股股东情况\*\*：(?P<controller>[^。\n]+?)为公司控股股东，报告期内不存在控股股东变更情况。\n'
    r'\*[ \t]+\*\*实际控制人履职记录\*\*：(?P<person>[^。\n]{2,10})先生[^\n]+'
    r'还?延伸至(?P<first>[^、，\n]+)、(?P<second>[^、，\n]+)等关联企业的董事长职位。\n'
    r'\*[ \t]+\*\*权责一致性\*\*：[^\n]+核心决策层的权责归属未因股权变动而重构。\n\n'
    r'\*\*资料局限说明\*\*：\n本次核验主要依据公司章程中关于会计师事务所聘任的条款及年报中的控制权披露信息。'
    r'[^\n]+因此无法全面评估内部运营层面的微观权责执行情况。'
    r'(?:\n\n(?:\[E-[0-9A-F]{12}\])+)?$'
)


def _control_recapped_scope(claim,target,sources,cutoff,indexed_ids):
    if claim['issuer']!=target:
        return None
    year,company,name,first,second=(claim[k] for k in ('year','controller','person','first','second'))
    witnesses=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        checked={n:match_compact(text) for n,text in pages.items()}
        controller=[n for n,text in checked.items() if '控股股东情况1、法人' in text and '名称'+match_compact(company) in text]
        personal=[n for n,text in checked.items() if all(term in text for term in (
            '姓名'+name,'报告期内控股股东变更情况的说明□适用√不适用','报告期内公司控制权发生变更的情况说明□适用√不适用',
            match_compact(first),match_compact(second)))]
        succession=[n for n,text in checked.items() if re.search(
            rf'{re.escape(name)}先生兼任公司总裁。[^。]{{0,20}}自({year}年\d{{1,2}}月\d{{1,2}}日)起不再担任公司总裁职务',text)]
        if len(controller)==len(personal)==len(succession)==1:
            witnesses.add((sid,controller[0],personal[0],succession[0]))
    if len(witnesses)!=1:
        return None
    sid,owner,individual,appointment=witnesses.pop()
    return (f'{year}年报列{company}为控股股东（年报 PDF 第 {owner} 页）。[{sid}]'
            f'{name}为实际控制人。报告期内控股股东及控制权均无变更（年报 PDF 第 {individual} 页）。[{sid}]'
            f'董事长及总裁交接见第7章（年报 PDF 第 {appointment} 页）。[{sid}]'
            f'{name}在{first}和{second}的任职按年报披露时点理解（年报 PDF 第 {individual} 页）。[{sid}]'
            '跨部门审批、预算权限与问责仍需结合公开制度及具体执行记录。会计师事务所的聘任程序见本节章程说明。')


def _segment_organization_table(claim,target,sources,cutoff,indexed_ids):
    if claim['issuer']!=target:
        return None
    interim,annual=claim['interim'],claim['annual']
    locations,coverage,reach=(claim[key] for key in ('locations','coverage','reach'))
    anchors=(
        ('全球服务网络', (f'覆盖{coverage}、辐射{reach}',locations+'三大产品研发中心'),
         f'以{locations}的三个产品研发中心支持本地化。服务网络覆盖{coverage}，可辐射{reach}。'),
        ('大型企业', ('区域深耕、行业纵深的双轮驱动','属地快速响应机制'),
         '按区域组织属地服务，按行业建设解决方案和客户运营体系。'),
        ('中型企业', ('区域运营中心','总部赋能、区域主战、伙伴共赢'),
         '区域运营中心调配资源，总部、区域和合作伙伴协同服务客户。'),
        ('小微企业', ('控股子公司畅捷通','经销、直销、合销'),
         '控股子公司畅捷通面向小微客户，通过经销、直销及联合销售覆盖市场。'),
        ('政府及公共组织', ('控股子公司用友政务','财政预算管理一体化','行政事业单位财务及内控一体化'),
         '用友政务提供财政预算管理和行政事业单位财务内控等服务。'),
        ('教育', ('控股子公司新道科技','数智化人才培养','深化产教融合'),
         '新道科技面向院校提供数智化人才培养服务。'),
    )
    matches={label:set() for label,_,_ in anchors}
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover=match_compact(pages[1])
        native={page:match_compact(text) for page,text in pages.items()}
        for index,(label,required,_) in enumerate(anchors):
            period,title=(interim,'半年度报告') if index<4 else (annual,'年度报告')
            if not re.search(re.escape(match_compact(target+period+'年'+title))+r'(?!摘要)',cover):
                continue
            for page,text in native.items():
                if all(match_compact(term) in text for term in required):
                    matches[label].add((sid,page,text))
    if any(len({(page,text) for _,page,text in options})!=1 for options in matches.values()):
        return None
    table=['| 业务范围 | 披露的组织与服务安排 | 期间及原件 |','| --- | --- | --- |']
    for index,(label,_,description) in enumerate(anchors):
        sid,page,_=min(matches[label])
        period,title=(interim+'年上半年','半年报') if index<4 else (annual+'年度','年报')
        table.append(f'| {label} | {description} | {period}（{title} PDF 第 {page} 页）。[{sid}] |')
    return ('\n'.join(table)+'\n\n公开披露支持上述客户分工和服务布局。跨部门审批、预算调配和问责按本章治理权限及执行记录核对。'
            '股权激励执行见本章“内部激励”。')


def _incentive_execution_rewrite(claim,target,sources,cutoff,indexed_ids):
    year,plan,shares,options,vesting=(claim[key] for key in ('year','plan','shares','options','vesting'))
    witnesses=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        for number,raw in pages.items():
            body=match_compact(raw)
            option=re.search(rf"{year}年{claim['option_month']}月(\d{{1,2}})日[\s\S]{{0,65}}?审议通过作废股票期权共计{re.escape(options)}份",body)
            if not option or f'{plan}年员工持股计划第一个考核期可以归属的股份数量为{vesting}股' not in body:
                continue
            for page,text in pages.items():
                change=match_compact(text)
                if '限售股份变动情况' not in change:
                    continue
                cancel=re.search(rf"{year}年{claim['cancel_month']}月(\d{{1,2}})日合计注销了{re.escape(shares)}股限制性股票。",change)
                if cancel:
                    witnesses.add((sid,number,page,option[1],cancel[1]))
    if len(witnesses)!=1:
        return None
    sid,options_page,cancel_page,option_day,cancel_day=witnesses.pop()
    return (f'人员规模和变动口径见第8章。{year}年{claim["cancel_month"]}月{cancel_day}日，公司注销限制性股票{shares}股'
            f'（年报 PDF 第 {cancel_page} 页）。[{sid}]{year}年{claim["option_month"]}月{option_day}日，'
            f'董事会审议通过作废股票期权{options}份。{plan}年员工持股计划首期确认可归属{vesting}股'
            f'（年报 PDF 第 {options_page} 页）。[{sid}]首期实际处置见本节前文。激励对员工留任的效果仍需参与者及留任数据。')


def project_organization_authorities(section,target,sources,cutoff='',*,indexed_ids=None):
    """Separate disclosed operating changes from the authorities granted by the constitution."""
    restructure=_ENTERPRISE_ORGANIZATION_RECAP.search(section)
    staffing=_ORGANIZATION_STAFFING_RECAP.search(section)
    authority=_INCENTIVE_AUTHORITY_RECAP.search(section)
    execution=_INCENTIVE_EXECUTION_RECAP.search(section)
    segment=_SEGMENT_RECAP.search(section)
    control=_CONTROL_RECAP.search(section)
    revisions=[]
    if staffing and target.startswith(staffing['current_issuer'] or staffing['historical_issuer']):
        total,base,decrease=(staffing['total'],staffing['base'],staffing['decrease'])
        year=str(int(base)+1)
        witnesses=set()
        for sid,pages in _exchange_pages(sources,cutoff):
            if indexed_ids is not None and sid not in indexed_ids:
                continue
            if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
                continue
            for number,raw in pages.items():
                if f'报告期末，公司员工数量为{total}人，较{base}年末减少{decrease}人' in match_compact(raw):
                    witnesses.add((sid,number))
        if len(witnesses)==1:
            sid,number=witnesses.pop()
            revisions.append((staffing,f'{year}年年报披露，公司调整业务组织及人员配置，年末员工为{total}人，'
                f'较{base}年末净减少{decrease}人（年报 PDF 第 {number} 页）。[{sid}]'
                '人员规模的后续变化见第8章，注册资本及法定登记沿革见第2、3章。'))
    if restructure and restructure['issuer']==target:
        year=restructure['year']
        verified=set()
        for sid,pages in _exchange_pages(sources,cutoff):
            if indexed_ids is not None and sid not in indexed_ids:
                continue
            if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
                continue
            for n,raw in pages.items():
                body=match_compact(raw)
                revenue=re.search(r'大型企业客户业务实现收入([\d,.]+)万元，同比下降([\d.]+)%，核心产品yonbip续费率达([\d.]+)%',body)
                if revenue and '大型企业客户业务优化了行业客户事业部组织方式与资源部署' in body:
                    verified.add((sid,n,*revenue.groups()))
        if len(verified)==1:
            sid,n,sales,decline,renewal=verified.pop()
            revisions.append((restructure,f'{year}年报披露，大型企业客户业务调整了行业客户事业部的组织方式和资源配置。'
                f'同年该业务收入为{sales}万元，同比下降{decline}%，核心产品YonBIP续费率为{renewal}%'
                f'（年报 PDF 第 {n} 页）。[{sid}]这些指标反映同期业务表现，组织调整效果需结合调整前后的客户覆盖和项目交付数据。'))
    if authority and authority['issuer']==target:
        approved=set()
        for sid,pages,_,_,_,vote,vote_page,day in _approved_charters(target,sources,cutoff,indexed_ids):
            shareholder=[n for n,t in pages.items() if all(m in match_compact(t) for m in (
                '股东会','审议股权激励计划和员工持股计划'))]
            executive=[n for n,t in pages.items() if all(m in match_compact(t) for m in (
                '总裁对董事会负责','拟定公司职工的工资、福利、奖惩事项','决定公司职工的聘用和解聘'))]
            if len(shareholder)==len(executive)==1:
                approved.add((sid,shareholder[0],executive[0],vote,vote_page,day))
        if len(approved)==1:
            sid,owner,manager,vote,vote_page,day=approved.pop()
            revisions.append((authority,f'{day}股东会通过的章程列明两级权限（股东会决议 PDF 第 {vote_page} 页）。[{vote}]'
                f'股东会审议股权激励计划及员工持股计划（章程 PDF 第 {owner} 页）。[{sid}]'
                f'总裁对董事会负责，拟定职工薪酬、福利和奖惩事项，并决定员工聘用与解聘（章程 PDF 第 {manager} 页）。[{sid}]'))
    if execution and (revised:=_incentive_execution_rewrite(execution,target,sources,cutoff,indexed_ids)):
        revisions.append((execution,revised))
    if segment and (revised:=_segment_organization_table(segment,target,sources,cutoff,indexed_ids)):
        revisions.append((segment,revised))
    if control and (revised:=_control_recapped_scope(control,target,sources,cutoff,indexed_ids)):
        revisions.append((control,revised))
    for claim,revised in sorted(revisions,key=lambda row:row[0].start(),reverse=True):
        section=section[:claim.start()]+revised+section[claim.end():]
    return section


def project_interim_governance(section,target,sources,cutoff='',*,indexed_ids=None,people_section=''):
    section=project_organization_authorities(section,target,sources,cutoff,indexed_ids=indexed_ids)
    operations=_BODY_ECOSYSTEM.search(section)
    network=_BODY_NETWORK.search(section)
    if not (operations or network):
        return section
    proofs=list(_interim_results(target,sources,cutoff,indexed_ids))
    replacements=[]
    if operations and network and (r:=_matched_result(network,proofs)) and (op:=_matched_result(operations,[r])):
        replacements.extend(((operations,_operating_paragraph(op,operations['alliance'],people_section)),(network,_resilience_paragraph(r))))
    for match,replacement in sorted(replacements,key=lambda item:item[0].start(),reverse=True):
        section=section[:match.start()]+replacement+section[match.end():]
    return section


def verified_interim_scope_rewrite(section,finding,target,sources,indexed_ids,cutoff='',*,people_section=''):
    raw=finding['text'].strip()
    operation=_OLD_ECOSYSTEM.fullmatch(raw)
    network=_OLD_NETWORK.fullmatch(raw)
    match=operation or network
    if not match or not (set(finding.get('evidence_ids',())) & indexed_ids):
        return False
    r=_matched_result(match,list(_interim_results(target,sources,cutoff,indexed_ids)))
    return bool(r and (_operating_paragraph(r,operation['alliance'],people_section) if operation else _resilience_paragraph(r)) in section)


_MANAGEMENT_ESG = re.compile(
    r'(?m)^据(?P<year>20\d{2})年可持续发展（ESG）报告披露，公司在人才建设与组织沟通方面实施多项举措。'
    r'领导力培养上，通过“优才专项”、“启航计划”等赋能中高层及基层共(?P<leaders>\d+)余位人员，'
    r'其中“启航计划”覆盖(?P<new>\d+)位新任基层干部；关键岗位继任能力标记为“已完成”。'
    r'组织沟通上，举办(?P<meetings>\d+)期“CEO友约”（参与超(?P<participation>\d+)万人次）'
    r'及(?P<forums>\d+)场“总经理面对面”活动；(?P=year)年员工满意度调查'
    r'(?:得分为(?P<score>\d+)分（(?P<respondents>[\d,]+)人参与）|结果见第8章)。'
    r'激励机制方面，实施员工持股计划，截至(?P=year)年末参与人数超(?P<holders>[\d,]+)人，'
    r'(?:并完成第2期归属|ESG报告称(?P=year)年完成了“2期归属工作”)。'
    r'上述数据反映管理层在制度执行与内部凝聚力构建上的投入，但多为自我披露，'
    r'缺乏第三方独立验证其对复杂治理隐患的实际化解效果。(?:\[E-[0-9A-F]{12}\])*$'
)


def project_management_esg_scope(section, target, sources, cutoff='', *, indexed_ids=None, people_section=''):
    """Distinguish issuer program participation, reported completion and observed outcomes."""
    claim = _MANAGEMENT_ESG.search(section)
    if not claim or claim['meetings'] != '2':
        return section
    year, leaders, new, participation, forums, holders = (
        claim[key] for key in ('year', 'leaders', 'new', 'participation', 'forums', 'holders'))
    witnesses = set()
    for sid, original in _exchange_pages(sources, cutoff, require_cover=False):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        pages = {n: match_compact(text) for n, text in original.items()}
        scope = pages.get(2, '')
        if (f'本报告以{match_compact(target)}为主体' not in scope
                or f'报告时间范围：{year}年1月1日至{year}年12月31日' not in scope):
            continue
        patterns = (
            re.escape(f'截至{year}年末，参与持股计划的员工人数超{holders}人。{year}年，')
            + r'.{0,30}完成员工持股计划的2期归属工作',
            rf'赋能{new}位新任基层干部.+中高层、基层{leaders}余位人员实现领导力提升',
            rf'举办两期“ceo友约”活动，线上线下累计参与超{participation}万人次.+组织{forums}场“总经理面对面”活动',
            r'关键岗位的人才储备与继任能力。已完成',
        )
        locations = [[n for n, body in pages.items() if re.search(pattern, body)]
                     for pattern in patterns]
        if all(len(loc) == 1 for loc in locations):
            stock, training, dialogue, succession = (loc[0] for loc in locations)
            if claim['score'] and not re.search(
                rf'员工满意度调查得分为{claim["score"]}分[^。]{{0,25}}{claim["respondents"]}名员工',
                pages[training],
            ):
                continue
            witnesses.add((sid, stock, training, dialogue, succession))
    if len(witnesses) != 1:
        return section
    sid, stock, training, dialogue, succession = witnesses.pop()
    def cite(page):
        return f'（可持续发展报告 PDF 第 {page} 页）。[{sid}]'
    survey = ''
    if re.search(rf'{year}年，公司员工满意度调查得分为\d+分（满分\d+分），共计[\d,]+名员工', people_section):
        survey = '同期满意度调查的得分、参与人数和调查维度见第8章。'
    elif claim['score']:
        survey = f'{year}年员工满意度调查得分{claim["score"]}分，{claim["respondents"]}名员工参与'+cite(training)
    else:
        return section
    revised = (
        f'{year}年，公司披露领导力项目覆盖中高层与基层{leaders}余人，“启航计划”覆盖{new}位新任基层干部。'
        '报告没有交代两项覆盖人数能否相加'+cite(training)
        +'公司将经营机构负责人和海外等关键岗位的人才储备与继任目标标为已完成'+cite(succession)
        +f'公司举办2期“CEO友约”，线上线下累计参与超{participation}万人次，另办{forums}场“总经理面对面”'+cite(dialogue)
        +survey
        +f'截至{year}年末，员工持股计划参与人数超过{holders}人，公司披露当年已办理该计划的归属工作'+cite(stock)
        +'这些披露可核对培训、沟通和激励机制的执行记录。继任人员实际到岗、反馈改善和激励留任效果仍待核实。'
    )
    return section[:claim.start()]+revised+section[claim.end():]


_DAY_TEXT = r'20\d{2}年\d{1,2}月\d{1,2}日'
_CONTROL_RISK = re.compile(
    r'(?m)^(?:根据[^\n]+?(?P<old_year>20\d{2})年年度报告，公司在内部控制及治理合规方面未披露重大负面信号。'
    r'[^\n]*?(?:标准的无保留意见).*?不存在自查问题整改情况[^\n]*|'
    r'(?P<year>20\d{2})年年报列示当年内控审计意见为标准无保留意见，并称不存在治理专项行动自查问题整改情况。[^\n]+)\n\n'
    r'(?:在人事变动方面，(?P<old_period>20\d{2})年半年度报告[^\n]+?包括董事兼总裁|'
    r'据(?P<period>20\d{2})年半年报，董事兼总裁)(?P<president>[\u4e00-\u9fff]{2,4})(?:[，、]?以及|[，、及])高级副总裁'
    r'(?P<executives>[\u4e00-\u9fff、]+?)(?:等\d+人|在报告期内离任)[^\n]*\n\n'
    r'(?:关于股权质押带来的潜在治理风险，截至(?P<as_of>20\d{2}年\d+月\d+日)，控股股东'
    r'(?P<old_holder>[^\n]+?)持有公司股份(?P<holding>[\d,]+)股（占总股本|'
    r'(?P<month>20\d{2}年\d+月)公告披露，(?P<holder>[^\n]+?)直接持股)'
    r'(?P<ownership>[\d.]+)%[^\n]*?累计质押(?:数量为)?(?P<pledged>[\d,]+)股，'
    r'占其(?:直接)?持股(?:数量)?的(?P<share>[\d.]+)%，占公司总股本的(?P<capital>[\d.]+)%[^\n]*$'
)


def _one_disclosure_page(pages, *anchors):
    matches = [page for page, text in pages.items() if all(anchor in text for anchor in anchors)]
    return matches[0] if len(matches) == 1 else None


def project_control_risk_sources(section, target, sources, cutoff='', *, indexed_ids=None):
    """Keep control status and pledge risk within their distinct reporting periods."""
    claim = _CONTROL_RISK.search(section)
    if not claim:
        return section
    year, period, holder = (claim[key] or claim['old_'+key] for key in ('year','period','holder'))
    president, executives = claim['president'], claim['executives'].split('、')
    annual, interim, pledge = set(), set(), set()
    for sid, original in _exchange_pages(sources, cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        pages = {n: match_compact(text) for n,text in original.items()}
        cover = pages[1]
        if match_compact(target) not in cover:
            continue
        if f'{year}年年度报告' in cover:
            n = _one_disclosure_page(pages, '内部控制审计报告意见类型：标准的无保留意见',
                                    '上市公司治理专项行动自查问题整改情况不存在自查问题整改情况')
            if n:
                annual.add((sid,n))
        elif f'{period}年半年度报告' in cover:
            roster = _one_disclosure_page(pages, '姓名担任的职务变动情形', f'{president}总裁离任',
                                           f'{president}董事离任', *(f'{name}高级副总裁离任' for name in executives))
            control = _one_disclosure_page(pages, '控股股东或实际控制人变更情况□适用√不适用')
            if roster and control:
                roles = re.search(
                    r'。([\u4e00-\u9fff]{2,4}(?:、[\u4e00-\u9fff]{2,4})+)不再担任公司高级管理人员，'
                    r'其公司内部职务保持不变。', pages[roster])
                if roles and set(roles[1].split('、')) == set(executives):
                    interim.add((sid,roster,control))
        elif '关于控股股东部分股份解除质押的公告' in cover:
            holding = re.search(r'持有公司股份([\d,]+)股，占公司总股本'+re.escape(claim['ownership'])+r'%', cover)
            dates = re.search(r'公司于('+_DAY_TEXT+r')接到'+re.escape(holder)+r'通知', cover)
            release = re.search(r'解质时间('+_DAY_TEXT+r')', cover)
            shares = _one_disclosure_page(
                {n:text for n,text in pages.items() if n!=1},
                f'剩余被质押股份数量（股）{claim["pledged"]}',
                f'剩余被质押股份数量占其所持股份比例（%）{claim["share"]}',
                f'剩余被质押股份数量占公司总股本比例（%）{claim["capital"]}',
                '目前不存在平仓风险，也不会导致公司实际控股权发生变更')
            if not (holding and dates and release and shares and iso(release[1]) <= iso(dates[1])):
                continue
            if (claim['as_of'] and (dates[1] != claim['as_of'] or holding[1] != claim['holding'])
                    or claim['month'] and not dates[1].startswith(claim['month'])):
                continue
            pledge.add((sid,release[1],dates[1],holding[1],shares))
    if (len(annual),len(interim),len(pledge)) != (1,1,1):
        return section
    a,n = annual.pop()
    i,roster,control = interim.pop()
    p,released,received,holding,shares = pledge.pop()
    revised = (
        f'{year}年年报列示当年内控审计意见为标准无保留意见，并称上市公司治理专项行动不存在自查问题整改情况'
        f'（年报 PDF 第 {n} 页）。[{a}]据此可以确认当期披露的审计意见和专项自查状态。\n\n'
        f'{period}年半年报列示{president}离任董事、总裁，'
        f'另有{len(executives)}名高级副总裁退出高管名单，公司称{claim["executives"]}的内部职务保持不变'
        f'（半年报 PDF 第 {roster} 页）。[{i}]'
        f'同一报告的控股股东或实际控制人变更项列为不适用（半年报 PDF 第 {control} 页）。[{i}]'
        '后续可核对总裁交接与实际职责变化。\n\n'
        f'控股股东{holder}于{released}解除部分股份质押，公司于{received}接到通知（公告 PDF 第 1 页）。[{p}]'
        f'该股东持有{holding}股，占总股本{claim["ownership"]}%。解除后累计质押{claim["pledged"]}股，'
        f'占其直接持股{claim["share"]}%、占总股本{claim["capital"]}%。公司公告称当时不存在平仓风险'
        f'（公告 PDF 第 {shares} 页）。[{p}]后续跟踪质押到期、续质押及履约情况。'
    )
    return section[:claim.start()]+revised+section[claim.end():]


_EMPLOYEE_GOVERNANCE = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)(?P<year>20\d{2})年可持续发展（ESG）报告披露，公司在内部治理与员工关系管理方面建立了'
    r'相应的机制以应对潜在的职场争议及合规风险。[^\n]+?保护举报人隐私与合法权益[^\n]+\n\n'
    r'在核心团队稳定性与利益绑定方面，公司于(?P<plan>20\d{2})年开始实施《[^》]+员工持股计划》，'
    r'设置绩效考核指标和分期归属机制[^\n]+?截至(?P=year)年末，参与该持股计划的员工人数超过(?P<holders>[\d,]+)人，'
    r'[^\n]+?(?:第2期归属工作|2期归属工作)[^\n]+\n\n'
    r'关于组织凝聚力与沟通机制，公司定期开展员工满意度调查，'
    r'(?:(?P=year)年得分为(?P<score>\d+)分（满分(?P<scale>\d+)分），共有(?P<respondents>[\d,]+)名员工参与|结果见第8章)'
    r'[^\n]+?公司还建立了“CEO友约”、“总经理面对面”等沟通活动，[^\n]+$'
)
_EMPLOYEE_SURVEY = re.compile(
    r'(?P<year>20\d{2})年，公司员工满意度调查得分为(?P<score>\d+)分（满分(?P<scale>\d+)分），'
    r'共计(?P<respondents>[\d,]+)名员工'
)


def project_employee_governance_scope(section,target,sources,cutoff='',*,indexed_ids=None,people_section=''):
    """Link employee-facing governance claims to the ESG report and lockup notice."""
    from .company_employee_plan import _notices

    claim = _EMPLOYEE_GOVERNANCE.search(section)
    if not claim or match_compact(claim['issuer'])!=match_compact(target):
        return section
    year, plan, holders = (claim[k] for k in ('year','plan','holders'))
    survey = _EMPLOYEE_SURVEY.search(people_section)
    if not survey or survey['year']!=year:
        return section
    scores = tuple(survey[k] for k in ('score','scale','respondents'))
    if claim['score'] and scores!=tuple(claim[k] for k in ('score','scale','respondents')):
        return section
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff,require_cover=False)
                 if indexed_ids is None or sid in indexed_ids]
    esg = set()
    results = set()
    for sid, original in originals:
        pages = {n:match_compact(text) for n,text in original.items()}
        scope = pages.get(2,'')
        if (f'本报告以{match_compact(target)}为主体' not in scope
                or f'报告时间范围：{year}年1月1日至{year}年12月31日' not in scope):
            continue
        first = _one_disclosure_page(pages,
            f'公司于{plan}年开始实施',f'参与持股计划的员工人数超{holders}人',
            '完成员工持股计划的2期归属工作','对下属子公司均实施了股权激励计划或中长期奖励计划')
        second = _one_disclosure_page(pages,
            '如发生歧视、骚扰等职场争议事件','人力资源部门、公司总经理或集团审计监察部',
            '受理、调查与处置机制','保护举报人隐私与合法权益',
            f'员工满意度调查得分为{scores[0]}分（{scores[1]}分），共计{scores[2]}名员工')
        third = _one_disclosure_page(pages,'依托“友空间”、内部sns社区等数字化平台',
                                     '“ceo友约”活动','“总经理面对面”活动')
        if first and second and third:
            esg.add((sid,first,second,third))
    for sid,pages,_,ordinal in _notices(((sid,pages) for sid,pages in originals if 1 in pages),target,plan):
        if ordinal!='二':
            continue
        for n,raw in pages.items():
            body = match_compact(raw)
            lock = re.search(rf'第{ordinal}个锁定期(?:已)?于({year}年\d+月\d+日)届满',body)
            allocation = re.search(r'本次实际可归属人数为([\d,]+)人，可归属股份数量为([\d,]+)股',body)
            if lock and allocation:
                results.add((sid,n,lock[1],*allocation.groups()))
    if len(esg)!=1 or len(results)!=1:
        return section
    sid,plan_page,grievance,feedback = esg.pop()
    notice,notice_page,deadline,employees,shares = results.pop()
    revised = (
        f'{year}年可持续发展报告列示职场争议申诉渠道，包括人力资源部门、公司总经理和集团审计监察部。'
        '公司披露有受理、调查、处置和举报人隐私保护机制'
        f'（可持续发展报告 PDF 第 {grievance} 页）。[{sid}]公开披露未列具体申诉数量及处置结果。\n\n'
        f'截至{year}年末，公司披露参与员工持股计划的人数超过{holders}人。子公司另设股权激励或中长期奖励计划'
        f'（可持续发展报告 PDF 第 {plan_page} 页）。[{sid}]'
        f'{plan}年度员工持股计划的第二个锁定期于{deadline}届满，公告列示{employees}人可归属{shares}股'
        f'（届满公告 PDF 第 {notice_page} 页）。[{notice}]实际分配和留任效果仍需核实。\n\n'
        '公司披露通过“CEO友约”“总经理面对面”和数字平台收集意见'
        f'（可持续发展报告 PDF 第 {feedback} 页）。[{sid}]同年度员工满意度及样本量见第8章。'
        '调查可反映参与者的总体反馈。评价满意度变化、团队稳定性或廉洁风险仍需同口径比较及具体事件材料。'
    )
    return section[:claim.start()]+revised+section[claim.end():]


_INDEPENDENCE_RECAP = re.compile(
    r'(?m)^在治理层面，公司章程第一百一十九条建立了严格的独立董事独立性认定标准，'
    r'禁止在公司或其附属企业任职人员及其直系亲属、持有1%以上股份的前十大自然人股东及其直系亲属、'
    r'在5%以上股东单位任职人员等担任独立董事。董事会审议关联交易时实行回避表决制度。[^\n]+$'
)
_RELATED_APPOINTMENTS = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)（以下简称“公司”）(?P<prior>20\d{2})年、(?P<year>20\d{2})年年度报告及'
    r'20\d{2}年半年度报告等公开披露文件，公司核心管理团队特别是创始人兼实际控制人'
    r'(?P<chair>[^\n]{2,4})拥有深厚的政商背景[^\n]+\n\n'
    r'\*\*一、 核心管理层个人产业资源与背景\*\*\n'
    r'实际控制人(?P=chair)具备显著的政府体系履历与社会影响力。[^\n]+?'
    r'还兼任(?P<companies>[^。\n]+?)等多家核心子公司的董事长职务。[^\n]+?'
    r'高管(?P<officer>[^\n]{2,4})亦在(?P<positions>[^。\n]+?)等多家关联企业任职，[^\n]+$'
)
_SHAREHOLDER_LINKS = re.compile(
    r'(?m)^除上述同源控制关系外，(?P<a>[^。\n]+?)（持股(?P<x>[\d.]+)%）的执行董事与'
    r'(?P<b>[^%\n]+?)（持股(?P<y>[\d.]+)%）的执行事务合伙人，因同时担任用友研究所董事而与用友研究所形成关联关系。'
    r'年报明确指出，上海益倍与共青城优富之间、以及它们与北京用友科技之间，因受不同控股股东控制而不存在关联关系。'
    r'上述五家主要关联方股东与其他股东之间不存在已知关联关系，但公司声明不了解其他股东间是否存在一致行动情况。$'
)
_RELATED_FUND_SCOPE = re.compile(
    r'(?m)^(?P<year>20\d{2})年末母公司资金集中管理形成的其他应收款为(?P<amount>[\d,]+)元'
    r'（约[\d.]+亿元），明细见第10章（年报 PDF 第 (?P<page>\d+) 页）。\[(?P<id>E-[0-9A-F]{12})\]'
)


def _independent_director_eligibility(target,sources,cutoff,indexed_ids):
    matches = set()
    for sid,pages,_,_,_,vote,vote_page,meeting in _approved_charters(target,sources,cutoff,indexed_ids):
        for n,raw in pages.items():
            body = match_compact(raw)
            if all(text in body for text in (
                '第一百一十九条','下列人员不得担任独立董事',
                '直接或间接持有公司已发行股份1%以上或者是公司前10名股东中的自然人股东及其直系亲属',
                '在直接或间接持有公司已发行股份5%以上的股东单位或者在公司前5名股东单位任职的人员及其直系亲属',
                '在公司或者其附属企业任职的人员及其直系亲属、主要社会关系',
            )):
                matches.add((sid,n,vote,vote_page,meeting))
    if len(matches)!=1:
        return ''
    sid,n,vote,vote_page,meeting = matches.pop()
    return (
        f'{meeting}股东会通过章程修订（股东会决议 PDF 第 {vote_page} 页）。[{vote}]'
        '第一百一十九条规定，直接或间接持有公司已发行股份1%以上的自然人股东，'
        '或属于公司前10名股东中的自然人股东，以及上述人员的直系亲属，不得担任独立董事。'
        '在直接或间接持有公司已发行股份5%以上的股东单位任职，或在公司前5名股东单位任职的人员及其直系亲属，'
        '同样受限。公司及其附属企业的任职人员、其直系亲属和主要社会关系也是限制对象'
        f'（章程 PDF 第 {n} 页）。[{sid}]关联董事的披露和回避义务见本章章程条款。'
    )


def _annual_appointment_text(claim, target, originals):
    chair,officer = claim['chair'],claim['officer']
    businesses = re.split('[、，]',claim['companies'])
    roles = re.split('[、，]',claim['positions'])
    witnesses = set()
    for sid,raw in originals:
        if match_compact(target+claim['year']+'年年度报告') not in match_compact(raw[1]):
            continue
        pages = {p:match_compact(text) for p,text in raw.items()}
        appointments = []
        for person,entities,allowed in ((chair,businesses,'董事长'),(officer,roles,'执行董事|董事')):
            for name in entities:
                proofs = [(n,m[1]) for n,body in pages.items()
                          if (m:=re.search(re.escape(person+name)+r'('+allowed+r')(?=20|无)',body))]
                if len({role for _,role in proofs})==1:
                    appointments.append((person,name,*min(proofs)))
        if len(appointments)==len(businesses)+len(roles):
            witnesses.add((sid,tuple(appointments)))
    if len(witnesses)!=1:
        return ''
    sid,appointments = witnesses.pop()
    describes = []
    for person in (chair,officer):
        records = [(name,n,role) for who,name,n,role in appointments if who==person]
        display = '、'.join(f'{name}的{role}' for name,_,role in records)
        pages = '、'.join(str(n) for n in sorted({n for _,n,_ in records}))
        describes.append(f'{person}的披露任职包括{display}（年报 PDF 第 {pages} 页）。[{sid}]')
    return ('本节按公开披露列示任职、持股、资金往来和治理要求。\n\n'
            '**一、 核心管理层在关联单位的任职**\n'+''.join(describes)
            +'任职关系可反映职责分布，实际决策权限和业务协同仍需执行材料佐证。')


def _shareholder_link_text(claim, target, originals):
    from .company_text import match_compact
    names = tuple(match_compact(claim[k]) for k in ('a','b'))
    stakes = tuple(claim[k] for k in ('x','y'))
    witnesses=set()
    for sid,raw in originals:
        title = match_compact(raw[1])
        year = re.search(re.escape(match_compact(target))+r'(20\d{2})年年度报告',title)
        if not year:
            continue
        pages={n:match_compact(body) for n,body in raw.items()}
        relation = _one_disclosure_page(pages,names[0],names[1],
            '因同时担任用友研究所的董事而与用友研究所形成关联关系',
            '上海益倍与共青城优富因受不同控股股东控制而不存在关联关系',
            '与用友科技因受不同控股股东控制也不存在关联关系',
            '本公司不了解其他股东之间是否',
        )
        holdings = [n for n,body in pages.items() if '前十名股东' in body and all(
            re.search(re.escape(name)+r'[\d,\-]{1,60}'+re.escape(pct)+r'(?:质押|无|冻结|标记)',body)
            for name,pct in zip(names,stakes))]
        if relation and len(holdings)==1:
            witnesses.add((sid,holdings[0],relation,year[1]))
    if len(witnesses)!=1:
        return ''
    sid,holdings,relation,year=witnesses.pop()
    return (
        f'{year}年末前十名股东表列示，{names[0]}持股{stakes[0]}%，'
        f'{names[1]}持股{stakes[1]}%（年报 PDF 第 {holdings} 页）。[{sid}]'
        '年报称，两家主体的执行董事或执行事务合伙人因兼任用友研究所董事，分别与用友研究所形成关联关系。'
        '按年报披露，两家主体之间及其分别与北京用友科技之间受不同控股股东控制。'
        f'其他股东之间是否构成一致行动关系，公司称未知（年报 PDF 第 {relation} 页）。[{sid}]'
    )


def _fund_units_text(claim,target,originals):
    annual = next((pages for sid,pages in originals if sid==claim['id']),{})
    expected = f'因资金集中管理而列报于其他应收款的金额{claim["amount"]}'
    page = int(claim['page'])
    if (match_compact(target+claim['year']+'年年度报告') not in match_compact(annual.get(1,''))
            or expected not in match_compact(annual.get(page,''))
            or '单位：元币种：人民币' not in match_compact(annual.get(page,''))):
        return ''
    matches=set()
    annual_year=claim['year']
    for sid,pages in originals:
        cover=match_compact(pages[1])
        if ('关于'+match_compact(target)+'非经营性资金占用及其他关联资金往来情况汇总表的专项审计报告') not in cover:
            continue
        headers = {n for n,raw in pages.items() if all(piece in match_compact(raw) for piece in (
            f'{annual_year}年度非经营性资金占用及其他关联资金往来情况表',
            '单位：万元',f'{annual_year}年度往来累计发生金额（不含'))}
        for n,raw in pages.items():
            item = re.search(
                r'其他应\s*收款\s+[\d,]+\s+(?P<activity>[\d,]+)\s+[\d,]+\s+[\d,]+\s+'
                +re.escape(claim['amount'])+r'\s+借款\s+非经营',raw)
            if item and n-1 in headers:
                matches.add((sid,n-1,n,item['activity']))
    if len(matches)!=1:
        return ''
    sid,header,n,activity=matches.pop()
    return (
        f'{annual_year}年末，母公司年报列示因资金集中管理计入其他应收款的金额为{claim["amount"]}元'
        f'（年报 PDF 第 {page} 页）。[{claim["id"]}]'
        f'专项审计附表“本公司之子公司”一行列示全年往来累计发生额（不含利息）为{activity}，'
        f'其期末余额栏数字与年报相同，附表表头印为“万元”'
        f'（专项审计报告 PDF 第 {header}、{n} 页）。[{sid}]发生额单位仍待发行人核实。'
        '资金往来明细见第10章。'
    )



_EXPANDED_APPOINTMENT_RECAP = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)(?P<year>20\d{2})年年度报告披露，'
    r'创始人兼董事长(?P<chair>[\u4e00-\u9fff]{2,4})在集团内多家核心子公司及关联实体担任关键职务，'
    r'显示出对产业资源的深度掌控。具体包括：(?P<chair_holdings>[^\n]+?)。此外，[^\n]+\n\n'
    r'联合创始人(?P<deputy>[\u4e00-\u9fff]{2,4})与(?P<officer>[\u4e00-\u9fff]{2,4})同样在股东单位及下属企业保持紧密的治理参与，'
    r'形成稳固的管理团队架构。[^\n]+这种三位创始人在投资平台、研发机构及业务子公司间的广泛任职，[^\n]+$'
)
_APPOINTMENT_HOLDER_CLAIM = re.compile(
    r'在(?P<entity>[^；（）]+?)任(?P<role>执行董事|董事长)（(?:表列任期 (?P<start>20\d{2}-\d{2}-\d{2}) 至 '
    rf'(?P<end>20\d{{2}}-\d{{2}}-\d{{2}})|任期至(?P<earlier>{DATE}))）'
)


def _confirmed_appointment_recap(claim,target,originals):
    chair,deputy,officer = (claim[n] for n in ('chair','deputy','officer'))
    main = [row.groupdict() for row in _APPOINTMENT_HOLDER_CLAIM.finditer(claim['chair_holdings'])]
    if len(main) < 2 or claim['issuer'] != target:
        return ''
    witnesses = []
    for sid,raw in originals:
        if match_compact(target+claim['year']+'年年度报告') not in match_compact(raw[1]):
            continue
        for page,source in raw.items():
            text = match_compact(source)
            if '在股东单位任职情况' not in text:
                continue
            def position(person,entity,role):
                match = re.search(re.escape(person+entity)+r'(?:法定代表人、)?'+role+rf'({DATE})({DATE})',text)
                return (iso(match[1]),iso(match[2])) if match else None
            terms = [position(chair,row['entity'],re.escape(row['role'])) for row in main]
            if any(
                term is None or (term != (row['start'],row['end']) if row['start'] else term[0]!=iso(row['earlier']))
                for row,term in zip(main,terms)
            ) or len(set(terms))!=1:
                continue
            research = next((row['entity'] for row in main if row['role']=='董事长'), '')
            if not research or not position(deputy,research,'董事') or not position(officer,research,'董事、经理'):
                continue
            portfolio = []
            for person,role in ((deputy,'执行董事'),(officer,'执行事务合伙人')):
                linked = re.search(re.escape(person)+r'(?P<entity>[^0-9]{6,40}?)(?:法定代表人、)?'
                                   +role+rf'(?P<start>{DATE})(?P<end>{DATE})',text)
                if not linked or linked['entity'] not in claim[0]:
                    break
                portfolio.append(f'{person}任{linked["entity"]}{role}')
            if len(portfolio)==2:
                witnesses.append((sid,page,research,'，'.join(portfolio),terms[0]))
    if len(witnesses)!=1:
        return ''
    sid,page,research,linked,(start,end)=witnesses[0]
    entities='、'.join(f'{row["entity"]}{row["role"]}' for row in main)
    return (
        f'{claim["year"]}年报的股东单位任职表列示，{chair}任{entities}，'
        f'表列任期为{start}至{end}。{deputy}任{research}董事，{officer}任该公司董事、经理。'
        f'{linked}（年报 PDF 第 {page} 页）。[{sid}]'
        '股东单位的交叉任职说明管理人员同时承担不同主体的治理职责。'
        '资金调配与业务协同还需结合资金往来、交易及经营记录核对。'
    )


def verified_appointment_recap_relocation(section,finding,chapter_findings,target,sources,ids,cutoff=''):
    old = str(finding.get('text') or '').strip()
    first = '显示出对产业资源的深度掌控。具体包括：'
    second = '这种三位创始人在投资平台、研发机构及业务子公司间的广泛任职，'
    if old in section or not (first in old or second in old):
        return False
    left = [row['text'].strip() for row in chapter_findings if first in row.get('text','')]
    right = [row['text'].strip() for row in chapter_findings if second in row.get('text','')]
    if len(left)!=1 or len(right)!=1:
        return False
    match = _EXPANDED_APPOINTMENT_RECAP.fullmatch(left[0]+'\n\n'+right[0])
    if not match:
        return False
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff) if sid in ids]
    revised = _confirmed_appointment_recap(match,target,originals)
    return bool(revised and revised in section)


def project_associated_governance_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Source each governance assertion within the dated scope of its disclosure."""
    from .company_pledge_disclosure import project_historical_pledge_snapshot

    section = project_historical_pledge_snapshot(section,target,sources,cutoff,index=indexed_ids)
    appointments = _RELATED_APPOINTMENTS.search(section)
    recap = _EXPANDED_APPOINTMENT_RECAP.search(section)
    links = _SHAREHOLDER_LINKS.search(section)
    eligibility = _INDEPENDENCE_RECAP.search(section)
    funds = _RELATED_FUND_SCOPE.search(section)
    if not any((appointments,recap,links,eligibility,funds)):
        return section
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff)
                 if indexed_ids is None or sid in indexed_ids]
    replacements = []
    if appointments and appointments['issuer']==target:
        replacements.append((appointments,_annual_appointment_text(appointments,target,originals)))
    if recap:
        replacements.append((recap,_confirmed_appointment_recap(recap,target,originals)))
    if links:
        replacements.append((links,_shareholder_link_text(links,target,originals)))
    if eligibility:
        replacements.append((eligibility,_independent_director_eligibility(target,sources,cutoff,indexed_ids)))
    if funds:
        replacements.append((funds,_fund_units_text(funds,target,originals)))
    for match,revised in sorted(replacements,key=lambda item:item[0].start(),reverse=True):
        if revised:
            section = section[:match.start()]+revised+section[match.end():]
    return section



_LEGACY_FUND_VALUES = re.compile(
    r'截至(?P<year>20\d{2})年末，公司对上述子公司的期末往来资金余额为(?P<amount>[\d,]+)元'
    r'（约[\d.]+亿元），(?P=year)年度累计发生金额为(?P<activity>[\d,]+)元'
)
_PUBLISHED_FUND_CITATION = re.compile(
    r'(?P<year>20\d{2})年末，母公司年报列示因资金集中管理计入其他应收款的金额为(?P<amount>[\d,]+)元'
    r'（年报 PDF 第 (?P<page>\d+) 页）。\[(?P<id>E-[0-9A-F]{12})\]'
)
_BOARD_RESOLUTION_TITLE = re.compile(r'(第[一二三四五六七八九十]+届董事会第[一二三四五六七八九十]+次会议)决议公告')


def _verified_fund_relocation(old,section,target,originals):
    legacy = _LEGACY_FUND_VALUES.search(old)
    current = _PUBLISHED_FUND_CITATION.search(section)
    if not legacy or not current or any(legacy[k]!=current[k] for k in ('year','amount')):
        return False
    revised = _fund_units_text(current,target,originals)
    return bool(revised and f'累计发生额（不含利息）为{legacy["activity"]}，' in revised and revised in section)


def _verified_credit_relocation(old,section,target,sources,cutoff,ids,originals):
    from .company_board_credit import _CREDIT_INFERENCE, project_board_credit

    credit = _CREDIT_INFERENCE.search(old)
    if not credit:
        return False
    titles = {}
    for sid,pages in originals:
        title = _BOARD_RESOLUTION_TITLE.search(match_compact(pages[1]))
        if title and credit['total']+'万元' in match_compact(pages[1]):
            titles[sid] = title[1]
    candidates = set()
    for source in sources:
        sid = evidence_id(source)
        published = re.search(r'/(20\d{2})-(\d{2})-(\d{2})/',str(get(source,'url') or ''))
        if sid not in titles or not published:
            continue
        year,month,day = map(int,published.groups())
        anchor = (f'{titles[sid]}（{year}年{month}月{day}日披露）授权管理层办理不超过'
                  f'{credit["total"]}万元银行授信，期限一年，体现常规授权机制。')
        legacy = credit[0]+'\n\n'+anchor
        revised = project_board_credit(legacy,target,sources,cutoff,indexed_ids=ids)
        if revised != legacy:
            candidates.add(revised.split('\n\n',1)[0])
    return len(candidates)==1 and candidates.pop() in section


def verified_associated_governance_relocation(section,finding,target,sources,ids,cutoff=''):
    """Reproduce every part of the historical governance finding from original disclosures."""
    from .company_governance_resolution import project_related_investee_scopes
    from .company_management import align_control_holder_snapshot
    from .company_pledge_disclosure import project_historical_pledge_snapshot

    old = str(finding.get('text') or '').strip()
    appointments = _RELATED_APPOINTMENTS.search(old)
    links = _SHAREHOLDER_LINKS.search(old)
    charter = _INDEPENDENCE_RECAP.search(old)
    if not (appointments and links and charter and _LEGACY_FUND_VALUES.search(old)):
        return False
    if appointments['issuer']!=target or any(text in section for text in (appointments[0],links[0],charter[0])):
        return False
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff) if sid in ids]
    witnesses = (_annual_appointment_text(appointments,target,originals),_shareholder_link_text(links,target,originals),
                 _independent_director_eligibility(target,sources,cutoff,ids))
    if not all(witness and witness in section for witness in witnesses):
        return False
    projected_related = project_related_investee_scopes(old,target,sources,cutoff,indexed_ids=ids)
    ownership_header = '**三、“用友系”内部产业协同与关联持股**\n'
    related = projected_related.partition(ownership_header)[2].split('\n\n',1)[0]
    if not related or related in old or ownership_header+related not in section:
        return False
    aligned, archived = align_control_holder_snapshot(old,target,sources,ids,as_of=cutoff)
    snapshot = re.search(r'(?ms)^\*\*截至[^\n]+的持股和质押\*\*\n\n\|.+?\n\n数据来自同一份解除质押公告[^\n]+',aligned)
    historical = old.splitlines()[-1]
    revised = project_historical_pledge_snapshot(historical,target,sources,cutoff,index=ids)
    if (len(archived)!=2 or not snapshot or snapshot[0] not in section or revised==historical
            or revised not in section or historical in section):
        return False
    latest = aligned.partition('**六、风险信号：股权质押与控制权稳定性**\n')[2].split('\n\n',1)[0]
    return (bool(latest and latest in section)
            and _verified_fund_relocation(old,section,target,originals)
            and _verified_credit_relocation(old,section,target,sources,cutoff,ids,originals))

_CURRENT_MANAGEMENT_SUMMARY = re.compile(
    r'(?m)^(?P<prior>20\d{2})年(?P<outgoing>[^。\n]{2,4})接任总裁。(?P<year>20\d{2})年总裁经'
    r'(?P=outgoing)、[^。\n]{2,4}交接，(?P<head>[^。\n]{2,4})自[^\n]+?兼任[^\n]+?'
    r'年报披露(?P=head)为实际控制人。(?P<first>20\d{2}年\d+月\d+日)质押公告列示，'
    r'[^\n]+?与两家一致行动人合计持股(?P<ratio>[\d.]+%)。截至(?P<last>20\d{2}年\d+月)仍有股份质押[^\n]+$'
)
_OLD_MANAGEMENT_SUMMARY = re.compile(
    r'^据公司(?P<prior>20\d{2})年及(?P<year>20\d{2})年披露，创始人(?P<head>[^\n]{2,4})通过兼任多家核心子公司'
    r'董事长及控制控股股东[^\n]+?包括(?P=prior)年(?P<outgoing>[^\n]{2,4})接任总裁及'
    r'(?P=year)年上半年多名高管离任后(?P=head)回归兼任总裁，但控股股东持股比例稳定在(?P<ratio>[\d.]+%)，'
    r'未发生控制权变更。此外，截至(?P<last>20\d{2}年\d+月)，控股股东存在较高比例股权质押[^\n]+$'
)


def project_chapter7_management_summary(section,target,sources,cutoff='',*,indexed_ids=None):
    """Use the dated appointments and distinguish group holdings from pledge exposure."""
    from .company_management import disclosed_president_handover
    from .company_pledge_disclosure import _originals as pledge_originals

    claim = _CURRENT_MANAGEMENT_SUMMARY.search(section) or _OLD_MANAGEMENT_SUMMARY.fullmatch(section)
    if not claim:
        return section
    year,prior,head,outgoing = (claim[k] for k in ('year','prior','head','outgoing'))
    filings = {}
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        for period in (year,prior):
            if match_compact(target+period+'年年度报告') in match_compact(pages[1]):
                filings.setdefault(period,[]).append((sid,{n:match_compact(text) for n,text in pages.items()}))
    selected = []
    for sid,pages in filings.get(year,[]):
        control = _one_disclosure_page(pages,'实际控制人情况','姓名'+head,
            '报告期内公司控制权发生变更的情况说明□适用√不适用')
        role = [(n,k[1]) for n,text in pages.items()
                if (k:=re.search(r'公司于('+DATE+r')召开[^。]{0,60}会议[^。]{0,100}不再担任公司高级管理人员，其公司内部职务保持不变',text))]
        if not role:
            role = [(n,k[1]) for n,text in pages.items() if '其公司内部职务保持不变' in text
                    and (k:=re.search(r'公司于('+DATE+r')召开了?第[^。]+次会议，经公司总裁提名',text))]
        handover = disclosed_president_handover(sources,target,{sid})
        if control and len(role)==1 and handover and (handover[0],handover[2])==(outgoing,head):
            selected.append((sid,control,role[0],handover))
    appointments = [(sid,n) for sid,pages in filings.get(prior,[]) for n,text in pages.items()
                    if outgoing+'董事、总裁聘任新聘任' in text]
    last = iso(claim['last']+'1日')[:7]
    prior_rows=[]
    last_rows=[]
    for sid,published,_,group,holding,text in pledge_originals(sources,target,cutoff,indexed_ids):
        if iso(group['day'])[:7]==last and str(group['pledged']).replace(',','').isdigit():
            last_rows.append((sid,group,holding))
        elif ((claim.groupdict().get('first')==group['day'] or ('first' not in claim.groupdict()
                and iso(group['day'])[:4]==last[:4] and int(iso(group['day'])[5:7])==6))
                and claim['ratio'] in match_compact(text)):
            prior_rows.append((sid,group,holding,text))
    if not (len(selected)==len(appointments)==len(prior_rows)==len(last_rows)==1):
        return section
    annual,control,(roles,roles_day),handover=selected[0]
    prior_sid,prior_page=appointments[0]
    first_id,first,holding,first_text=prior_rows[0]
    last_id,latest,last_holding=last_rows[0]
    if (first['holding']!=latest['holding'] or first['parties']!=latest['parties']
            or not re.search(rf'持有公司股份{first["holding"]}股，占公司总股本的?{re.escape(claim["ratio"])}',
                             match_compact(first_text))):
        return section
    effective=handover[6]
    y,month,d=effective.split('-')
    date=f'{y}年{int(month)}月{int(d)}日'
    revised = (
        f'{prior}年，{outgoing}获聘总裁（年报 PDF 第 {prior_page} 页）。[{prior_sid}]'
        f'{year}年总裁经{outgoing}、{handover[1]}交接，{head}于{date}起兼任总裁'
        f'（年报 PDF 第 {handover[8]} 页）。[{annual}]'
        f'{roles_day}调整高管名单，年报称相关人员内部职务保持不变'
        f'（年报 PDF 第 {roles} 页）。[{annual}]'
        f'{year}年报列{head}为实际控制人，报告期内控制权变更项列为不适用（年报 PDF 第 {control} 页）。[{annual}]'
        f'{first["day"]}，北京用友科技及其一致行动人合计持股占总股本{claim["ratio"]}；'
        f'合计质押占该组股东持股{first["pct"]}（质押公告 PDF 第 1 页）。[{first_id}]'
        f'{latest["day"]}，同组股东质押比例为{latest["pct"]}（解除质押公告 PDF 第 1 页）。[{last_id}]'
        '后续跟踪质押到期、补充担保和解除情况。'
    )
    return section[:claim.start()]+revised+section[claim.end():]


_BOARD_DECISION_SCOPE = re.compile(
    r'(?m)^公司治理结构与决策一致性方面，创始人(?P<chair>[^，。\n]{2,4})'
    rf'(?:长期担任董事长兼总裁|担任董事长，并于(?P<tenure>{DATE})起再次兼任总裁\[E-[0-9A-F]{{12}}\])，'
    r'控股股东及其一致行动人合计持股(?P<holding>[\d.]+%)，'
    rf'截至(?P<pledge>{DATE})(?:质押比例占其持股|累计质押股份占该组股东合计持股的)(?P<pledged>[\d.]+%)，'
    rf'公司公告称控制权稳定。(?P<board>第[^（。\n]+次会议)（(?P<board_date>{DATE})）'
    r'全票通过取消监事会、修订多项治理制度及H股上市相关议案[^\n]*?'
    rf'(?:第[^（）\n]+次会议（(?P<published>{DATE})披露）授权管理层办理不超过(?P<credit>[\d,]+)万元银行授信，期限一年，体现常规授权机制。'
    rf'|(?P<credit_date>{DATE})董事会关于授信申请和签约授权的期限见本章“产业资源及明确关联关系”。)'
    r'此外，公司于(?P<buyback_year>20\d{2})年(?P<buyback_month>\d+)月启动股份回购用于股权激励，'
    r'截至报告期末已回购(?P<buyback>[\d,]+)股，旨在强化核心团队利益绑定。'
    r'章程规定兼任高管的董事不得超过总数1/2，并明确忠实勤勉义务，构成制度性制衡。'
    r'根据(?P<meeting_year>20\d{2})年年度股东会会议资料，公司所处企业软件与服务行业市场规模稳步增长，'
    r'中国企业软件与服务市场规模从(?P<first>20\d{2})年的(?P<cn_first>[\d,]+)亿元人民币增长至'
    r'(?P<last>20\d{2})年的(?P<cn_last>[\d,]+)亿元人民币，复合年增长率达(?P<cn_growth>[\d.]+%)；'
    r'全球市场同期从(?P<global_first>[\d,]+)亿美元增长至(?P<global_last>[\d,]+)亿美元，复合年增长率为(?P<global_growth>[\d.]+%)。'
    r'[^\n]+$'
)


def _decision_source_pages(claim,target,originals):
    board,market,buyback,credit=set(),set(),set(),set()
    for sid,raw in originals:
        pages={n:match_compact(text) for n,text in raw.items()}
        cover=pages[1]
        name=match_compact(target)
        if name not in cover:
            continue
        if name+claim['board']+'决议公告' in cover:
            recorded=pages.get(4,'')
            joined=''.join(pages.get(n,'') for n in (1,2,3))
            if (claim['board_date'] in cover and '关于取消公司监事会并修订' in cover
                    and '关于修订及制定公司内部治理制度的议案' in cover
                    and '境外公开发行股票（h股）并在香港联合交易所有限公司主板上市的议案' in joined
                    and '表决结果：7票同意、0票反对、0票弃权。本议案尚需提交股东大会审议。' in recorded[:75]):
                board.add(sid)
        if name+claim['meeting_year']+'年年度股东会会议资料' in cover:
            n = _one_disclosure_page(pages,'根据弗若斯特沙利文的报告','全球企业软件及服务市场规模（按收入计）',
                f'从{claim["first"]}年的{claim["global_first"]}亿美元增长至{claim["last"]}年的{claim["global_last"]}亿美元',
                f'从{claim["first"]}年的{claim["cn_first"]}亿元人民币增长至{claim["last"]}年的{claim["cn_last"]}亿元人民币',
                f'复合年增长率达{claim["cn_growth"]}',f'复合年增长率为{claim["global_growth"]}')
            if n:
                market.add((sid,n))
        if name+claim['meeting_year']+'年年度报告' in cover:
            n = _one_disclosure_page(pages,'关于以集中竞价交易方式回购公司股份方案的议案',
                claim['buyback_year']+'/'+claim['buyback_month']+'/',
                f'回购用途用于员工持股计划或股权激励已回购数量(股){claim["buyback"]}')
            if n:
                buyback.add((sid,n))
        if ('董事会第四次会议决议公告' in cover
                and (claim['credit_date'] is None or claim['credit_date'] in cover)
                and (day:=re.search(rf'于({DATE})在[^。]+召开了第[^。]+届董事会第四次会议',cover))
                and (cap:=re.search(r'拟向银行申请综合授信人民币额度不超过([\d,]+)万元',cover))
                and (not claim['credit'] or cap[1]==claim['credit'])
                and '上述授信额度、授信期限、授信业务品种最终以各银行机构实际审批的为准' in cover
                and '授权期限自董事会审议通过之日起一年' in pages.get(2,'')):
            credit.add((sid,day[1],cap[1]))
    if len(board)==len(market)==len(buyback)==len(credit)==1:
        return board.pop(),market.pop(),buyback.pop(),credit.pop()
    return None


def project_board_decision_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Separate governance events, proposed financing and industry context."""
    from .company_management import disclosed_president_handover
    from .company_pledge_disclosure import _originals as pledge_originals

    claim = _BOARD_DECISION_SCOPE.search(section)
    if not claim:
        return section
    originals = [(sid,pages) for sid,pages in _exchange_pages(sources,cutoff)
                 if indexed_ids is None or sid in indexed_ids]
    evidence = _decision_source_pages(claim,target,originals)
    if not evidence:
        return section
    board,(market,n),(annual,repurchase),(credit,date,total)=evidence
    if claim['published'] and not any(
        evidence_id(source)==credit and f'/{iso(claim["published"])}/' in str(get(source,'url') or '')
        for source in sources
    ):
        return section
    handover=disclosed_president_handover(sources,target,{annual})
    if not handover or handover[2]!=claim['chair'] or (claim['tenure'] and iso(claim['tenure'])!=handover[6]):
        return section
    pledge = [
        sid for sid,_,_,group,_,text in pledge_originals(sources,target,cutoff,indexed_ids)
        if group['day']==claim['pledge'] and group['pct']==claim['pledged']
        and re.search(rf'占公司总股本的?{re.escape(claim["holding"])}',match_compact(text))]
    charters = set()
    for sid,pages,_,_,_,vote,vote_page,meeting in _approved_charters(target,sources,cutoff,indexed_ids):
        page=_one_disclosure_page({n:match_compact(p) for n,p in pages.items()},
            '兼任总裁或者其他高级管理人员职务的董事以及由职工代表担任的董事，总计不得超过公司董事总数的1/2',
            '董事应当遵守法律、法规和公司章程的规定，对公司负有忠实义务')
        if page:
            charters.add((sid,page,vote,vote_page,meeting))
    if len(pledge)!=1 or len(charters)!=1:
        return section
    charter,cpage,vote,vpage,meeting=charters.pop()
    prefix=f'{int(handover[6][5:7])}月{int(handover[6][-2:])}日'
    revised = (
        f'{claim["chair"]}自{handover[6][:4]}年{prefix}兼任总裁（年报 PDF 第 {handover[8]} 页）。[{annual}]'
        f'{claim["pledge"]}公告列示，控股股东及一致行动人合计持股占总股本{claim["holding"]}，'
        f'累计质押占该组股东持股{claim["pledged"]}（质押公告 PDF 第 1 页）。[{pledge[0]}]\n\n'
        f'{claim["board_date"]}，{claim["board"]}审议监事会和章程调整、内部治理制度以及H股上市议案，'
        f'公告逐项列示表决结果及后续审批要求（董事会决议 PDF 第 1—4 页）。[{board}]'
        '持续决策协同仍需结合其他会议与执行记录核对。'
        f'{date}董事会同意申请不超过{total}万元银行授信，授权签约期为一年；'
        f'实际条件以银行审批为准（董事会决议 PDF 第 1、2 页）。[{credit}]\n\n'
        f'{claim["meeting_year"]}年报列示，{claim["buyback_year"]}年{claim["buyback_month"]}月披露的方案累计回购'
        f'{claim["buyback"]}股，用途为员工持股计划或股权激励（年报 PDF 第 {repurchase} 页）。[{annual}]'
        '实际授予及约束效果需核对后续记录。'
        f'{meeting}股东会通过章程修订（股东会决议 PDF 第 {vpage} 页）。[{vote}]'
        '章程规定，兼任总裁或其他高级管理人员的董事与职工代表董事合计不得超过董事总数一半，'
        f'并设董事忠实义务（章程 PDF 第 {cpage} 页）。[{charter}]\n\n'
        f'{claim["meeting_year"]}年度股东会会议资料转引弗若斯特沙利文报告。以收入计，'
        f'{claim["first"]}至{claim["last"]}年，中国市场由{claim["cn_first"]}亿元人民币增至{claim["cn_last"]}亿元，'
        f'复合增速{claim["cn_growth"]}；全球市场由{claim["global_first"]}亿美元增至{claim["global_last"]}亿美元，'
        f'复合增速{claim["global_growth"]}（股东会会议资料 PDF 第 {n} 页）。[{market}]'
        '以上规模为行业背景，管理层执行能力仍需结合公司业绩和项目执行情况评估。'
    )
    return section[:claim.start()]+revised+section[claim.end():]
