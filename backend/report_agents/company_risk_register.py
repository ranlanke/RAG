"""Company chapter 11: source-bound events, assessments and checklist coverage.

The template is a set of questions. A source ID, a model's score and a
search result are deliberately insufficient to answer any of those questions.
"""
import hashlib
import json
import re
from copy import deepcopy
from urllib.parse import urlsplit
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .company_diligence import (
    LEGAL, build_diligence_package, exchange, folded, host_of, issuer_heading,
    period_of,
)
from .company_evidence import document_pages, source_body
from .company_governance import EID, get, refs, _table, cited_evidence_ids, combined_refs
from .company_judicial import build_judicial_package, displayed_case_key
from .company_people import annual_turnover_disclosure, build_people_package
from .company_financial_statements import fiscal_report_period

VERSION = 'company-risk-register-v8-original-governance-context'
TITLE = '风险核查'
CATEGORIES = ('组织与管理风险', '业务与运营风险', '行业特殊风险')
BAD_FETCH = {'failed', 'fetch_timeout', 'invalid_pdf_response', 'blocked_or_challenge',
             'wrong_page_or_homepage', 'empty', 'wrong_page'}
SECTOR_TERMS = {
    '消费行业': r'消费|食品|饮料|零售|服装|家电',
    '医药/医疗器械行业': r'医药|医疗|制药|生物医',
    '硬科技行业': r'硬科技|半导体|芯片|机器人|集成电路',
    '新能源行业': r'新能源|光伏|锂电|储能|风电',
}
INDUSTRY_REVIEWS=(
    ('PLATFORM','互联网平台',r'互联网平台|电商|电子商务|网络零售',(
        ('平台竞争及商家规则','对应经营主体、具体商家规则、监管决定、申诉与整改记录；市场份额或平台规模不直接证明违法。'),
        ('推荐、内容与消费者治理','具体产品和地区的规则、投诉、处置和复核记录；制度存在不等于执行有效。'))),
    ('CLOUD','云服务与数据基础设施',r'云计算|云服务|云基础设施',(
        ('服务可用性、访问控制及租户隔离','服务范围、SLA、故障及复盘、权限测试和独立鉴证；技术宣传不证明安全或可用性结果。'),
        ('算力投入、供应与成本兑现','设备/算力采购、交付、利用率、付款义务和同口径业务回报；预算与订单不当已支出或已实现收益。'))),
    ('AI','人工智能与模型服务',r'人工智能|大模型|模型服务|(?:^|[^A-Za-z])AI(?:[^A-Za-z]|$)',(
        ('训练数据、知识产权及模型许可','数据和模型的取得及授权范围、训练/部署主体、具体争议和后续处理；开源标签不替代逐项许可核对。'),
        ('模型测评、安全与业务兑现','版本、任务、样本与测评方法、部署安全记录和同口径成本/收入；榜单、发布或调用量不直接证明公司盈利及全部场景可靠。'))),
)
DATE = r'(20\d{2})\s*[年/-]\s*(\d{1,2})\s*[月/-]\s*(\d{1,2})\s*日?'


def dictionary():
    return json.loads(Path(__file__).with_name('company_risk_dictionary.json').read_text(encoding='utf-8'))


def iso_date(value):
    m = re.search(DATE, str(value or ''))
    if not m:
        return None
    try:
        return date(*(int(x) for x in m.groups())).isoformat()
    except ValueError:
        return None


def usable(source):
    meta = get(source, 'source_metadata', {}) or {}
    raw, origin = source_body(source)
    status = str(meta.get('fetch_status') or meta.get('acquisition_status') or '').lower()
    return (origin != 'discovery_summary' and status not in BAD_FETCH
            and meta.get('target_article_matched') is not False
            and not re.search(r'访问验证|安全验证|Access Denied|captcha|网站防火墙', raw, re.I))


def publication_date(source, raw):
    # The publication label in the actual article wins over the index/URL year.
    m = re.search(r'(?:发布时间|发布日期|发布日)\s*[:：]?\s*(' + DATE + ')', raw)
    if m:
        return iso_date(m[1])
    meta = get(source, 'source_metadata', {}) or {}
    return iso_date(meta.get('publication_date') or get(source, 'published_date') or '')


def source_anchor(source, cards):
    url = str(get(source, 'url') or '')
    matches = [c for c in cards.get(url, []) if EID.fullmatch(str(c.get('evidence_id') or ''))]
    # One source may support many atomic facts; none of their model prose is
    # imported here. The card supplies only the archive locator.
    if matches:
        eid = str(matches[0]['evidence_id'])
    elif url and usable(source):
        # The cleaner may omit the entire notice. Recovered original fields
        # still get a deterministic source locator, independent of model prose.
        seed = '\n'.join(re.sub(r'\s+', ' ', str(v or '').strip()) for v in (url, get(source, 'title'), ''))
        eid = 'E-' + hashlib.sha256(seed.encode()).hexdigest()[:12].upper()
    else:
        return None
    return {'source_url': url, 'source_title': str(get(source, 'title') or ''),
            'evidence_id': eid, 'evidence_ids': [eid]}


def filing_cutoff(pages):
    """Use the issuer's actual consolidated balance-sheet date, not FY=Dec31."""
    from .company_financial_statements import quarter_report_period
    quarter=quarter_report_period('\n'.join(p['text'] for p in pages[:4]))
    if quarter:return quarter['cutoff']
    for page in pages:
        text = page['text']
        heading = re.search(r'合并(?:及(?:母)?公司)?资产负债表|CONSOLIDATED\s+STATEMENT\s+OF\s+FINANCIAL\s+POSITION|CONSOLIDATED(?:\s+AND\s+COMPANY)?\s+BALANCE\s+SHEETS?', text, re.I)
        if not heading:
            continue
        area = text[heading.end():heading.end() + 900]
        if not re.search(r'单位|人民币|流动资产|流動資產|RMB|HK\$|USD|Assets|ASSETS', area):
            continue  # a contents page is not a balance-sheet heading
        # Some issuers put the date before "consolidated and company balance
        # sheets". The nearby native date still binds the statement itself.
        preceding = text[max(0, heading.start() - 100):heading.start()]
        before_dates = list(re.finditer(DATE, preceding))
        chinese = before_dates[-1] if before_dates else re.search(DATE, area)
        if chinese:
            return iso_date(chinese[0])
        english = re.search(r'\b\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d{2}\b', area, re.I)
        if english:
            return datetime.strptime(english[0], '%d %B %Y').date().isoformat()
    fiscal = fiscal_report_period('\n'.join(p['text'] for p in pages[:4]))
    return fiscal['cutoff'] if fiscal else None


def later_than_research_cutoff(source, as_of):
    if not as_of:
        return False
    # Publication is metadata, not a document admission boundary. Individual
    # event/accounting cutoffs below still constrain historical conclusions.
    return False


def subsidiary_relations(target, sources, cards, as_of=None):
    """Read dated issuer subsidiary tables, not a name prefix or co-mention."""
    rows = []
    for source in sources:
        if not usable(source) or not exchange(source) or later_than_research_cutoff(source, as_of):
            continue
        pages = document_pages(source)
        base = source_anchor(source, cards)
        if not base or not issuer_heading(pages, target):
            continue
        period = period_of(source, pages)
        cutoff = filing_cutoff(pages)
        if not cutoff:
            continue
        if as_of and cutoff > as_of:
            continue
        for p in pages:
            t = p['text']
            if not all(x in folded(t) for x in ('在子公司中的权益', '企业集团的构成', '持股比例', '直接', '间接')):
                continue
            for line in t.splitlines():
                m = re.match(r'\s*(' + LEGAL + r')\s*[*＊]?\s+(.+)', line)
                if not m:
                    continue
                tail = re.sub(r'\s+注\s*\d+.*$', '', m[2]).strip()
                pct = re.search(r'\s+(\d{1,3}(?:\.\d+)?|[-—])\s+(\d{1,3}(?:\.\d+)?|[-—])\s*$', tail)
                if not pct:
                    continue
                direct, indirect = pct.groups()
                nature = re.search(r'\s(制造|生产|加工|投资控股|manufacturing|investment holding)\s', ' ' + m[2], re.I)
                values = [float(x) for x in (direct, indirect) if x not in {'-', '—'}]
                if not values or any(x > 100 for x in values) or sum(values) > 100.01:
                    continue
                rows.append({**base, 'kind': 'relationship', 'parent': target,
                             'entity': m[1], 'page': p['page'], 'as_of': cutoff,
                             'direct_pct': direct, 'indirect_pct': indirect,
                             'business_nature': nature[1] if nature else '',
                             'fact': re.sub(r'\s+', ' ', line).strip(),
                             'boundary': '报告截至日的子公司关系；空栏不自动补零，不能证明之后股权未变化。'})
    from .company_time_context import publication_context
    source_map={str(get(s,'url')):s for s in sources}
    for record in rows:
        if record.get('source_url') in source_map:record['time_context']=publication_context(source_map[record['source_url']],as_of)
    return rows


def recall_events(source, base):
    """Parse manufacturer / campaign / model groups from the original notice.

    Shared defects after the final manufacturer apply only when the remedy
    explicitly names all manufacturers. Distinct campaign descriptions stay
    local. A plan is never represented as an accident, fine or completed repair.
    """
    raw, _ = source_body(source)
    host = host_of(source)
    if not usable(source) or not (host == 'gov.cn' or host.endswith('.gov.cn')):
        return [], 'not_usable_primary_notice'
    if not re.search(r'备案.{0,12}召回计划|发布.{0,12}召回公告', raw):
        return [], 'no_recall_plan_body'
    publication = publication_date(source, raw)
    if not publication:
        return [], 'publication_date_unbound'
    # Local portals can concatenate several independent notices. A heading
    # manufacturer cannot bind every later campaign, defect and remedy on the
    # page. Indexed defect/remedy blocks also need an explicit scope join.
    if len(re.findall(r'向国家市场监督管理总局备案了召回计划', raw)) > 1:
        return [], 'multiple_notices_require_manual_scope_review'
    if re.search(r'本次召回范围\s*[（(][一二三四五六七八九十\d]+[）)]', raw):
        return [], 'indexed_recall_scopes_require_manual_scope_review'
    # Manufacturers must appear in the heading before the legal preamble.
    lead = re.split(r'根据|依据|\n\s*[一二三四五六七八九十]+[、．.]', raw)[0]
    names = re.findall(LEGAL, lead)
    manufacturers = list(dict.fromkeys(n.strip('* •\n ') for n in names))
    if not manufacturers:
        return [], 'manufacturer_unbound'
    sections = re.split(r'(?m)^\s*[一二三四五六七八九十]+[、．.]\s*', raw)
    if len(sections) == 1:
        sections = [raw]
    else:
        sections = sections[1:]
    parsed = []
    shared = re.search(r'(本次召回范围内[^\n]+)', raw)
    for section in sections:
        head = section.splitlines()[0] if section.splitlines() else ''
        owner = next((n for n in manufacturers if folded(head) == folded(n)), None)
        if not owner and len(manufacturers) == 1:
            owner = manufacturers[0]
        if not owner:
            continue
        number = re.search(r'召回编号\s*([A-Za-z]\d{4}[A-Za-z]\d{4}[A-Za-z]?)', section)
        scopes = []
        # DATE contains capture groups; named fields avoid positional guessing.
        pattern = (r'(?P<start>20\d{2}年\s*\d{1,2}月\s*\d{1,2}日)\s*(?:至|到)\s*'
                   r'(?P<end>20\d{2}年\s*\d{1,2}月\s*\d{1,2}日)\s*(?:期间)?生产的\s*'
                   r'(?P<model>[^。；\n]{1,150}?)\s*[，,]\s*共计\s*(?P<quantity>[\d,]+)\s*(?P<unit>辆|台|件)')
        for m in re.finditer(pattern, section):
            start, end = iso_date(m['start']), iso_date(m['end'])
            if re.search(r'20\d{2}年\s*\d{1,2}月', m['model']):
                # Two production periods sharing one total need a different
                # table shape; do not quietly attach their total to one period.
                return [], 'recall_body_requires_manual_scope_review'
            if not start or not end or start > end or end > publication:
                continue
            scopes.append({'production_from': start, 'production_to': end,
                           'product_scope': m['model'].strip(),
                           'reported_quantity': int(m['quantity'].replace(',', '')),
                           'unit': m['unit'], 'evidence_quote': m[0]})
        if not scopes:
            continue
        defect = re.search(r'(本次召回范围内[^\n]+)', section)
        remedy = re.search(re.escape(owner) + r'[^\n]{0,160}?(?:免费|无偿)[^\n]+', section)
        # Shared description follows the last manufacturer's batch. Its
        # free-remedy sentence must explicitly include all named manufacturers.
        shared_remedy = (next((line for line in raw.splitlines()
                              if '免费' in line and all(n in line for n in manufacturers)), '')
                         if len(manufacturers) > 1 else '')
        if not defect and shared and shared_remedy:
            defect_text = shared[1].strip()
        else:
            defect_text = defect[1].strip() if defect else ''
        remedy_text = shared_remedy or (remedy[0].strip() if remedy else '')
        if not defect_text or not remedy_text:
            continue
        effective = re.search(r'自\s*(' + DATE + r')\s*起', section)
        if not effective:
            effective = re.search(r'自\s*(' + DATE + r')\s*起', raw[:raw.find('一、')] if '一、' in raw else raw)
        effective_date = iso_date(effective[1]) if effective else publication if '自即日起' in section else None
        investigation = '在国家市场监督管理总局启动缺陷调查情况下开展' in section
        meta = get(source, 'source_metadata', {}) or {}
        parsed.append({**base, 'kind': 'recall', 'entity': owner,
                       'publication_date': publication, 'effective_date': effective_date,
                       'recall_number': number[1] if number else None, 'scope_parts': scopes,
                       'defect_quote': defect_text, 'remedy_quote': remedy_text,
                       'under_defect_investigation': investigation,
                       'acquisition_method': meta.get('acquisition_method') or 'retrieved_primary_page',
                       'fact': owner + '；' + '；'.join(s['evidence_quote'] for s in scopes) + '；' + defect_text,
                       'closure': '未取得本批次召回完成率、实际事故数及损失核验',
                       'boundary': '召回计划及潜在后果，不等于已发生事故、行政处罚或整改全部完成；跨批次可能重叠，不合计为独立车辆。'})
    return parsed, 'parsed' if parsed else 'recall_body_requires_manual_scope_review'


def _entry(kind, label, record, assessment, followup, *, state='observed_event', priority='专项核查', category=None):
    key = '|'.join(str(record.get(k) or '') for k in ('source_url', 'entity', 'case_description', 'recall_number', 'fact'))
    return {'id': 'R-' + hashlib.sha256((kind + key).encode()).hexdigest()[:12].upper(),
            'kind': kind, 'label': label, 'origin': 'extension',
            'category': category or CATEGORIES[1], 'state': state,
            'fact_record': record, 'assessment': assessment,
            'priority': priority, 'company_severity': '尚待核实集团重大性',
            'score': None, 'followup': followup,
            'evidence_ids': list(record.get('evidence_ids') or [record['evidence_id']])}


def recall_discovery_queries(sources, target, seen=None):
    """Bounded manufacturer searches, derived only from issuer-owned tables.

    A parent's legal name alone misses notices issued to its manufacturers.
    A co-mentioned counterparty or a matching brand prefix is insufficient.
    """
    seen = seen if seen is not None else set()
    if len(seen) >= 4:
        return []
    relations = subsidiary_relations(target, list(sources), defaultdict(list))
    # Names already in retrieved notice headings are relevant candidates, but
    # become searchable subsidiaries only with an independent issuer-table link.
    notice_names = set()
    for source in sources:
        base = source_anchor(source, defaultdict(list))
        if base and usable(source) and '召回' in str(get(source, 'title')):
            events, _ = recall_events(source, base)
            notice_names.update(folded(r['entity']) for r in events)
    ordered = sorted(relations, key=lambda r: (folded(r['entity']) not in notice_names, -int(r['as_of'][:4])))
    candidates = [{'entity': target, 'source_url': '', 'fact': '目标法人'}] + ordered
    queries = []
    for r in candidates:
        key = folded(r['entity'])
        if key in seen:
            continue
        # Non-manufacturing investment vehicles are not selected merely
        # because they occur in the same subsidiary table.
        if (r['entity'] != target and key not in notice_names
                and not re.search(r'制造|生产|加工|manufactur', r.get('business_nature', ''), re.I)):
            continue
        seen.add(key)
        queries.append({'module': TITLE, 'query': '"' + r['entity'] + '" 召回 缺陷调查 整改 召回编号',
                        'search_tier': 'authority_first', 'include_domains': ['samr.gov.cn', 'samrdprc.org.cn'],
                        'evidence_scope': 'target_direct' if r['entity'] == target else 'related_entity_context',
                        'recall_entity': r['entity'], 'recall_relationship_source': r['source_url']})
        if len(seen) >= 4:
            break
    return queries


def _fold_remediation_versions(records):
    """Fold a literal short version only at the same dated publication URL.

    Scheme/port aliases do not make independent notices. Shortened text never
    becomes corroboration for sentences that appear only in the complete copy.
    """
    rows=deepcopy(list(records));removed=set()
    def publications(row):
        result=set()
        for publication in [row]+row.get('corroborating_publications',[]):
            url=urlsplit(str(publication.get('source_url') or ''))
            day=publication.get('publication_date')
            if url.hostname and day:result.add((url.hostname.lower(),url.path,url.query,day))
        return result
    def literal(row):
        text=folded(row.get('fact'));title=folded(row.get('source_title'))
        if title and text.endswith(title):text=text[:-len(title)].rstrip()
        return text
    for i,short in enumerate(rows):
        if short.get('kind')!='regulatory_remediation' or not short.get('authority'):continue
        text=literal(short)
        if len(text)<40:continue
        for j,complete in enumerate(rows):
            if i==j or j in removed:continue
            if any(short.get(k)!=complete.get(k) for k in ('kind','entity','authority')):continue
            longer=literal(complete)
            if len(longer)<=len(text) or not longer.startswith(text):continue
            if not publications(short)&publications(complete):continue
            complete.setdefault('same_publication_variants',[]).append({k:deepcopy(short.get(k)) for k in
                ('source_url','source_title','publication_date','evidence_id','evidence_ids','fact','evidence_quote')})
            complete['same_publication_variants']+=short.get('same_publication_variants',[])
            removed.add(i);break
    return [row for i,row in enumerate(rows) if i not in removed]


def _judicial_entries(records):
    selected = {}
    # Prefer the more recent original report for the same exact description;
    # parallel claims/subjects are not merged merely because they share an EID.
    for r in records:
        if r.get('kind') not in {'disclosed_case', 'labour'}:
            continue
        description = re.sub(r'^\s*\d+[.、．]\s*', '', str(r.get('case_description') or ''))
        key = (r['kind'], folded(r.get('case_number') or description), str(r.get('amount') or ''))
        if key not in selected or record_rank(r) > record_rank(selected[key]):
            selected[key] = r
    entries = []
    for r in selected.values():
        if r['kind'] == 'labour':
            entries.append(_entry('labour_procedure', '用工争议程序', r,
                '当事人角色及开庭/送达公告已披露；存在应诉核查事项，尚不能据公告认定违法用工、败诉或赔偿责任。',
                '按案号核对请求金额、实际用工主体、送达和后续裁决/履行。', state='procedure_pending'))
            continue
        text = str(r.get('result') or '') + str(r.get('execution') or '')
        if re.search(r'暂无财产可供执行|无可供执行财产|未发现可供执行财产', text):
            entries.append(_entry('recovery_obstacle', '案件执行与回收障碍', r,
                '原件披露具体案件存在财产执行障碍，相关判决回收具有不确定性；追偿方不据此变成失信被执行人。需核对障碍所指主体、可回收金额及最新进度。',
                '核对执行案卷、对方资产及回款、坏账准备和后续恢复执行；依涉案主体与金额评估集团重要性。', priority='优先核对回收'))
        elif re.search(r'执行中|审理|仲裁|状书往来', str(r.get('stage')) + text):
            entries.append(_entry('case_pending', '未结案件与程序进展', r,
                '原件列明该案尚处程序或执行阶段；诉讼请求、判决金额和执行回款应分开，不能直接当作损失或集团整体风险等级。',
                '核对最新程序/回款、金额币种与当事人责任；不与其他时期同案重复累计。', state='procedure_pending'))
    regulatory={}
    for r in sorted(records,key=lambda row:row.get('publication_date') or ''):
        if r.get('kind') not in {'administrative_penalty','regulatory_remediation'}:continue
        # Republishing an identical assessment on the regulator's subsite is
        # additional provenance, not another sanction or independent review.
        key=(r['kind'],folded(r['entity']),folded(r['fact']))
        if key in regulatory:
            earlier=regulatory[key]
            earlier['evidence_ids']=list(dict.fromkeys(earlier['evidence_ids']+r['evidence_ids']))
            earlier.setdefault('corroborating_publications',[]).append({k:r.get(k) for k in ('source_url','publication_date','evidence_id')})
        else:regulatory[key]=dict(r,evidence_ids=list(r['evidence_ids']))
    for r in _fold_remediation_versions(regulatory.values()):
        if r.get('kind')=='administrative_penalty':
            entries.append(_entry('administrative_penalty','历史行政处罚及当前整改核查',r,
                '监管原公告记载已作出的行政处罚，应连同后续整改核查；行政决定与法院判决分别看待。'
                '历史罚款不直接计为当前应付、违约或集团本期损失，不能据旧决定认定当前仍在持续违法。',
                '核对原处罚决定、支付凭证、整改要求及后续监管评估；确认现行业务适用范围与剩余义务。',
                state='historical_regulatory_decision',category=CATEGORIES[2]))
        elif r.get('kind')=='regulatory_remediation':
            entries.append(_entry('regulatory_remediation','监管整改后续评估',r,
                '监管机关发布了对应整改核查和评估结果，评价范围与时点按原公告保留。'
                '这是后续处理证据，不能消除历史处罚或证明其他业务及未来期间无风险。',
                '逐项核对整改措施、复查范围、持续义务及后续执法；与原决定和资金履行分别绑定。',
                state='regulator_followup_disclosed',category=CATEGORIES[2]))
    return entries


def record_rank(record):
    explicit = iso_date(record.get('as_of'))
    if explicit:
        return explicit
    year = re.search(r'20\d{2}', str(record.get('period') or ''))
    if year:
        return year[0] + ('-06-30' if re.search(r'中期|半年度', str(record.get('period'))) else '-12-31')
    return ''


def checklist_requirements(item):
    """Minimum corroboration; template labels are not matching keywords."""
    ident = item['id']
    if ident in {'ORG-08', 'ORG-09'}:
        return '具体岗位胜任、任用程序及关联人干预证据；年龄/亲属关系本身不足以认定能力或任人唯亲。'
    if ident in {'ORG-11', 'ORG-15', 'ORG-16', 'ORG-18', 'ORG-20'}:
        return '员工/离职口径、主动被动及岗位分层、原因调查和同口径基准；净减员、口号或自报满意度不能替代。'
    if ident in {'OPS-03', 'OPS-04', 'OPS-05', 'OPS-06', 'OPS-11'}:
        return '同期间渠道库存、终端销售/退货、回款、客户或用户去重明细及收入确认；目标/批发量不能证明压货或刷单。'
    if ident in {'OPS-01', 'OPS-02', 'OPS-08', 'CON-01'}:
        return '可定位的审计/监管认定或交易凭证矛盾及主体、期间、金额；媒体币种错字和资料缺失不能证明企业造假。'
    if ident in {'OPS-07', 'OPS-09', 'OPS-10', 'OPS-12', 'OPS-19', 'TEC-02', 'TEC-03'}:
        return '具体型号/技术里程碑、量产或第三方测试与承诺对照；宣传图、研发金额、渗透空间不能证明参数造假或壁垒高低。'
    if ident == 'OPS-22':
        return '实际用工主体、请求/裁决、履行情况及覆盖期；劳动仲裁开庭送达不等于违法或败诉。'
    if ident == 'OPS-24':
        return '同主体同期间现金流、受限现金、债务到期及授信可用性；大额支出、未付账项或融资史不足以单独判违约。'
    if item['sector']:
        return '已核实的相应业务范围、具体事件及对应经营/技术/合规原件；行业标签不能证明该词条已经发生。'
    if ident.startswith('ORG-'):
        return '具体决策/授权、执行结果、岗位职责、制度实际运行及多方核验；创始人主导、业务数量或制度存在不能单独证明。'
    return '对应主体、期间和具体事件的原始经营/监管/司法材料及后续处理；不能仅凭关键词或信息缺口认定发生。'


def industry_review_questions(industry,entries):
    rows=[]
    for code,label,pattern,questions in INDUSTRY_REVIEWS:
        if not re.search(pattern,str(industry or ''),re.I):continue
        for i,(question,materials) in enumerate(questions,1):
            linked=[]
            if code=='PLATFORM' and i==1:
                linked=[e['id'] for e in entries if e['kind']=='administrative_penalty'
                        and re.search(r'垄断|竞争',e['fact_record']['fact'])]
            rows.append({'id':f'EXT-{code}-{i:02d}','sector':label,'label':question,
                'state':'linked_event_requires_specific_judgment' if linked else 'requires_event_evidence',
                'entry_ids':linked,'required_evidence':materials,'score':None,
                'scope_basis':'仅按项目声明行业设定补充核查任务；实际业务、法人与地区适用范围仍须逐项核实。'})
    return rows


def platform_receivable_case(target, sources, cutoff, existing):
    """Keep payment orders and the respondent's actual performance separate."""
    from decimal import Decimal
    from .company_case_table import _YUAN, verified_platform_payment_cases

    by_case=defaultdict(dict)
    for eid,source,case,number,_,items in verified_platform_payment_cases(sources,target):
        if not items or number in existing:
            continue
        parties=case.get('当事人')
        plaintiff=parties.get('原告') if isinstance(parties,dict) else None
        if not isinstance(plaintiff,list) or folded(target) not in {folded(name) for name in plaintiff}:
            continue
        decided=iso_date(case.get('裁判日期')) if case.get('裁判日期') else ''
        published=iso_date(case.get('发布日期')) if case.get('发布日期') else ''
        if not decided or (cutoff and (decided>cutoff or published and published>cutoff)):
            continue
        reason=str(case.get('案由') or '民事诉讼').strip()
        if not re.fullmatch(r'[\u3400-\u9fff（）()、]{2,35}',reason):
            reason='民事诉讼'
        signature=(decided,reason,tuple(items))
        by_case[number].setdefault(signature,(eid,source))
    candidates=[]
    for number,variants in by_case.items():
        if len(variants)!=1:
            continue
        (decided,reason,items),(eid,source)=next(iter(variants.items()))
        first_amount=_YUAN.search(items[0])
        if first_amount:
            candidates.append((Decimal(first_amount[0].replace(',','')),number,decided,reason,items,eid,source))
    if not candidates:
        return None
    _,number,decided,reason,items,eid,source=max(candidates,key=lambda value:value[:3])
    record={'kind':'platform_receivable_case','source_url':str(get(source,'url')),'source_title':str(get(source,'title')),
            'evidence_ids':[eid],'entity':target,'evidence_scope':'target_direct','case_number':number,'date':decided,
            'period':decided+'（平台列示裁判日期）','payment_orders':list(items),
            'fact':f'{reason}（案号{number}）；平台列目标公司为原告。所载判项：'+'；'.join(items)+'。'}
    return _entry('platform_receivable_case','判决获偿与实际回收',record,
        '所引平台裁判摘要列示应支付给公司的判项。主款、违约金及计算基数均按原项列示，实际回款与现行执行状态待核。',
        '按案号调取完整裁判和后续执行文书，核对实际收款、未履行余额、后续利息及可回收性。',
        state='platform_award_recovery_unverified')


def annual_liquidity_entry(target, sources, cards):
    from .company_financial_statements import annual_liquidity_snapshot

    annual_title=re.compile(re.escape(folded(target))+r'(20\d{2})年年度报告')
    candidates=[]
    for source in sources:
        dated=annual_title.fullmatch(folded(get(source,'title')))
        if not dated or not exchange(source):
            continue
        pages=document_pages(source)
        if not issuer_heading(pages,target):
            continue
        period=int(dated[1])
        snapshot=annual_liquidity_snapshot(pages,target,period)
        anchor=source_anchor(source,cards)
        if snapshot and anchor:
            candidates.append((period,snapshot,anchor,pages))
    if not candidates:
        return None
    year=max(period for period,_,_,_ in candidates)
    latest=[(snapshot,anchor,pages) for period,snapshot,anchor,pages in candidates if period==year]
    asset='流动资产合计'
    liability='流动负债合计'
    cash='经营活动产生的现金流量净额'
    if len({(record[asset][:2],record[liability][:2]) for record,_,_ in latest})!=1:
        return None
    snapshot,anchor,pages=max(latest,key=lambda item:len(item[0]))
    assets,prior_assets,asset_page,_=snapshot[asset]
    liabilities,prior_liabilities,liability_page,_=snapshot[liability]
    gap=liabilities-assets
    if gap<=0 or min(assets,liabilities,prior_assets,prior_liabilities)<0:
        return None
    fact=(f'截至{year}年12月31日，合并流动资产{assets:,f}元，流动负债{liabilities:,f}元，'
          f'流动负债超过流动资产{gap:,f}元（人民币，按合并资产负债表相减；'
          f'原件 PDF 第 {asset_page}、{liability_page} 页）。')
    confirmed_cash={record[cash][:2] for record,_,_ in latest if cash in record}
    if len(confirmed_cash)==1 and cash in snapshot:
        current,prior,cash_page,_=snapshot[cash]
        fact+=(f'{year}年度经营活动现金流量净额为{current:,f}元，'
               f'{year-1}年度为{prior:,f}元（同一份合并现金流量表，PDF 第 {cash_page} 页）。')
    for page in pages:
        raw=folded(page['text'])
        outlook=re.search(r'本集团货币资金及不低于([\d,.]+亿元)的可使用的授信额度,能确保未来12个月内全面履行到期负债',raw)
        if outlook and f'{gap:,f}' in raw and '持续经营为基础列报' in raw:
            fact+=(f'管理层的持续经营评估考虑货币资金及不低于{outlook[1]}的可用授信'
                   f'（PDF 第 {page["page"]} 页）。')
            break
    record={**anchor,'kind':'annual_liquidity_gap','entity':target,'evidence_scope':'target_direct',
            'period':f'{year}年年度报告，合并人民币','cutoff':f'{year}-12-31','page':asset_page,
            'fact':fact,'native_rows':{key:{'current':str(value[0]),'prior':str(value[1]),
                                           'page':value[2],'quote':value[3]}
                                       for key,value in snapshot.items() if key!=cash or len(confirmed_cash)==1}}
    return _entry('annual_liquidity_gap','营运资金与到期偿付',record,
        '期末营运资金为负，需核对同一时点的短期偿付安排。年度经营现金流与期末余额的期间不同，集团重大性仍需核实。',
        '取得到期债务明细、受限与可支配资金、授信余额及提款限制，按到期日核对偿付覆盖。',
        state='disclosed_financial_indicator')


def interim_liquidity_entry(target, sources, cards, annual, as_of=''):
    from .company_financial_statements import interim_liquidity_snapshot, interim_operating_cash_flow

    periods={'第一季度': '03-31', '半年度': '06-30', '第三季度': '09-30'}
    title=re.compile(re.escape(folded(target))+r'(?::(?:公司)?)?(20\d{2})年(第一季度|半年度|第三季度)报告')
    annual_record=annual['fact_record']
    labels=('流动资产合计','流动负债合计')
    candidates=[]
    for source in sources:
        dated=title.fullmatch(folded(get(source,'title')))
        if not dated or not exchange(source):
            continue
        cutoff=dated[1]+'-'+periods[dated[2]]
        publication=iso_date(urlsplit(str(get(source,'url') or '')).path)
        if (annual_record['cutoff']!=f'{int(dated[1])-1}-12-31' or
                (as_of and (cutoff>as_of or publication and publication>as_of))):
            continue
        pages=document_pages(source)
        if not issuer_heading(pages,target):
            continue
        balances=interim_liquidity_snapshot(pages,target,cutoff)
        anchor=source_anchor(source,cards)
        if not balances or not anchor:
            continue
        unaudited=any('审计类型:未经审计' in folded(p['text']) for p in pages)
        cash=interim_operating_cash_flow(pages,target,int(dated[1]),int(cutoff[5:7])) if unaudited else None
        candidates.append((cutoff, balances, anchor, unaudited, cash))
    if not candidates:
        return None
    latest=max(c[0] for c in candidates)
    same_date=[row for row in candidates if row[0]==latest]
    if len({tuple(balance[label][:2] for label in labels) for _,balance,_,_,_ in same_date})!=1:
        return None
    confirmed_cash={cash[:2] for _,_,_,_,cash in same_date if cash}
    agree_cash=len(confirmed_cash)==1
    _,balance,anchor,unaudited,cash=max(same_date,key=lambda row:(bool(agree_cash and row[4]),row[3]))
    if any(Decimal(annual_record['native_rows'][label]['current'])!=balance[label][1] for label in labels):
        return None
    assets, prior_assets, asset_page,_=balance[labels[0]]
    liabilities, prior_liabilities, liability_page,_=balance[labels[1]]
    if min(assets,prior_assets,liabilities,prior_liabilities)<0 or liabilities<=assets:
        return None
    gap, prior_gap=liabilities-assets,prior_liabilities-prior_assets
    scope='，未经审计' if unaudited else ''
    page_range=str(asset_page) if asset_page==liability_page else f'{asset_page}、{liability_page}'
    fact=(f'截至{latest}，合并流动资产{assets:,f}元，流动负债{liabilities:,f}元，'
          f'流动负债高于流动资产{gap:,f}元（人民币{scope}；PDF 第 {page_range} 页）。'
          f'同表上年末比较列相差{prior_gap:,f}元。')
    if agree_cash and cash:
        year,month,_=map(int,latest.split('-'))
        current,prior,cash_page,_=cash
        fact+=(f'{year}年1至{month}月合并经营活动现金流量净额为{current:,f}元，'
               f'上年同期为{prior:,f}元（人民币，未经审计；PDF 第 {cash_page} 页）。')
        balance={**balance,'经营活动产生的现金流量净额':cash}
    record={**anchor,'kind':'interim_liquidity_gap','entity':target,'evidence_scope':'target_direct',
            'period':latest+'合并资产负债表'+scope,'cutoff':latest,'page':asset_page,'fact':fact,
            'native_rows':{label:{'current':str(v[0]),'prior':str(v[1]),'page':v[2],'quote':v[3]} for label,v in balance.items()}}
    return _entry('interim_liquidity_gap','最新期间营运资金',record,
        '更新同口径期末差额。短期偿付仍需结合债务到期日、授信条件和可支配资金核对。',
        '按新一期报告期末重新核对可用授信和未来到期债务。',state='disclosed_financial_indicator')


def issuer_impairment_entries(target, sources, cards, as_of):
    amount = r'(\d{1,3}(?:,\d{3})+|\d+)(?:元)'
    impact = re.compile(
        r'(?P<year>20\d{2})年度,公司信用减值损失和资产减值损失金额合计(?P<total>'+amount+r'),'
        r'计入公司(?P=year)年度利润表,导致公司(?P=year)年度合并报表归属于母公司所有者的净利润'
        r'(?:降低|减少)(?P<profit>'+amount+r')')
    by_year = defaultdict(dict)
    for source in sources:
        if not exchange(source) or not usable(source):
            continue
        url = str(get(source, 'url') or '')
        raw, _ = source_body(source)
        published = publication_date(source, raw) or iso_date(urlsplit(url).path)
        if as_of and (not published or published > as_of):
            continue
        pages = document_pages(source)
        if (not pages or '关于计提资产减值准备的公告' not in folded(pages[0]['text'])
                or not issuer_heading(pages[:1], target)):
            continue
        anchor = source_anchor(source, cards)
        if not anchor:
            continue
        for page in pages:
            match = impact.search(folded(page['text']))
            if not match:
                continue
            year = match['year']
            cutoff = f'{year}-12-31'
            if as_of and cutoff > as_of:
                continue
            total, profit = (int(match[field][:-1].replace(',', '')) for field in ('total', 'profit'))
            if min(total, profit) <= 0:
                continue
            record = {**anchor, 'kind': 'issuer_impairment_notice', 'entity': target,
                      'evidence_scope': 'target_direct', 'period': f'{year}年度，合并人民币',
                      'cutoff': cutoff, 'page': page['page'], 'publication_date': published,
                      'loss_amount': total, 'parent_profit_decrease': profit, 'normalized_quote': match[0],
                      'fact': f'公司公告披露，{year}年度信用减值损失和资产减值损失合计{total:,}元，'
                              f'使当年合并报表归母净利润减少{profit:,}元（PDF 第 {page["page"]} 页）。'}
            by_year[year].setdefault((total, profit), record)
    return [_entry('issuer_impairment_notice', '信用及资产减值', next(iter(records.values())),
                   '合计减值与归母净利润影响分别列示。', '跟进主要减值项目的后续回收及变化。')
            for _, records in sorted(by_year.items(), reverse=True) if len(records) == 1]


def subsequent_debt_funding_entries(target, sources, cards, interim, as_of):
    from .company_listing_funding import debt_funding_events

    cutoff=interim['fact_record']['cutoff']
    records=defaultdict(dict)
    for source in sources:
        anchor=source_anchor(source,cards)
        if not anchor:
            continue
        for event in debt_funding_events(source,target,anchor,as_of):
            if event['period']<=cutoff:
                continue
            page=next((p for p in document_pages(source) if p['page']==event['page']),None)
            terms=''
            if page:
                text=folded(page['text'])
                tenor=re.search(r'债券期限(\d+)年',text)
                coupon=re.search(r'票面利率(\d+(?:\.\d+)?%)',text)
                if tenor and coupon:
                    terms=f'公告披露债券期限{tenor[1]}年、票面利率{coupon[1]}。'
            fact=(f'发行人披露，{event["instrument"]}实际发行{event["currency"]}{event["value"]}{event["unit"]}，'
                  f'募集资金于{event["period"]}到账（公告 PDF 第 {event["page"]} 页）。'+terms)
            record={**event,'evidence_scope':'target_direct','fact':fact}
            records[event['instrument']][(event['period'],event['value'],event['unit'],terms)]=record
    for candidates in records.values():
        if len(candidates)==1:
            yield _entry('subsequent_debt_funding','报告期后融资',next(iter(candidates.values())),
                '到账发生在上述资产负债表日之后，期末余额按原报告列示。',
                '核对募集资金用途、资金限制和到期偿付安排。')


def issuer_governance_entries(target, sources, as_of):
    from .company_management import disclosed_president_handover
    from .company_source_review import evidence_id

    originals = {evidence_id(source):source for source in sources}
    handover = disclosed_president_handover(sources,target,originals)
    if handover and (not as_of or handover[6] <= as_of):
        first,second,third,left,appointed,decision,effective,eid,page = handover
        record = {'kind':'president_handover','entity':target,'evidence_scope':'target_direct',
                  'source_url':str(get(originals[eid],'url') or ''),'evidence_ids':[eid],
                  'period':f'{left}至{effective}','page':page,
                  'fact':f'{left}，{first}辞去总裁。{appointed}，董事会决定聘任{second}担任总裁。'
                         f'{decision}，董事会决定由{third}兼任总裁，{effective}生效。详见第7章。'}
        yield _entry('president_handover','总裁交接',record,'年报确认决议及生效日期。交接后的权责安排和执行情况仍需核对。',
                     '核对交接记录、授权文件和后续实际任职。',category=CATEGORIES[0])

        for prior_id,source in originals.items():
            title=folded(get(source,'title'))
            prior_year=int(left[:4])-1
            if title!=folded(target)+f'{prior_year}年年度报告' or not exchange(source):
                continue
            pages=document_pages(source)
            if not issuer_heading(pages,target):
                continue
            published=iso_date(urlsplit(str(get(source,'url') or '')).path)
            if as_of and published and published>as_of:
                continue
            for original in pages:
                text='\n'.join(folded(line) for line in original['text'].splitlines())
                change=re.search(r'(?m)^([\u4e00-\u9fff]{2,4})总裁离任解任\n'
                                 +re.escape(first)+r'董事[、,]总裁聘任新聘任$',text)
                if not change:
                    continue
                previous={'kind':'president_handover_previous','entity':target,'evidence_scope':'target_direct',
                          'source_url':str(get(source,'url') or ''),'evidence_ids':[prior_id],
                          'period':f'{prior_year}年年度报告','page':original['page'],
                          'fact':f'{prior_year}年年报列示{change[1]}离任总裁，{first}新聘任董事、总裁。详见第7章。'}
                yield _entry('president_handover_previous','上一年度总裁交接',previous,
                             '年度任职变动与后续决议按各自披露期间列示。',
                             '核对原始任免决议及交接执行。',category=CATEGORIES[0])
                break

    warning = re.compile(r'(?P<date>'+DATE+r'),(?P<exchange>(?:上海|深圳|北京)证券交易所)对(?:本公司|公司)'
                         r'(?:及[^。]{1,35}?)?予以口头警示。')
    reports = {}
    for eid,source in originals.items():
        title = folded(get(source,'title'))
        if folded(target) not in title or not ('监管措施' in title and '整改情况' in title):
            continue
        pages = document_pages(source)
        if not pages or not issuer_heading(pages[:1],target):
            continue
        raw, _ = source_body(source)
        published = publication_date(source, raw) or iso_date(urlsplit(str(get(source,'url') or '')).path)
        if as_of and published and published > as_of:
            continue
        events = sorted({(day,m['exchange']) for page in pages for m in warning.finditer(folded(page['text']))
                         if (day:=iso_date(m['date'])) and (not as_of or day <= as_of)})
        if events:
            reports.setdefault(tuple(events),(eid,source))
    for events,(eid,source) in reports.items():
        start,end = events[0][0],events[-1][0]
        dates = '、'.join(day for day,_ in events)
        regulator = '、'.join(sorted({name for _,name in events}))
        record = {'kind':'issuer_oral_warning','entity':target,'evidence_scope':'target_direct',
                  'source_url':str(get(source,'url') or ''),'evidence_ids':[eid],
                  'period':f'{start}至{end}','fact':f'公司公告列示{regulator}向公司发出的{len(events)}次口头警示，'
                                                   f'日期为{dates}。具体事由及公司所述整改见第9章。'}
        yield _entry('issuer_oral_warning','历史交易所口头警示',record,
                     '公司公告记载了历史监管措施和其所述整改。整改是否经监管核验仍需查证。',
                     '按警示日期核对对应监管记录及整改验收文件。',category=CATEGORIES[2])


def build_risk_register(cleaned, target, sources=None, *, industry='', intake=None, query_attempts=None, displayed_judicial=None, event_reviews=None, reviewed_items=()):
    sources = list(sources or [])
    intake = intake or {}
    as_of = iso_date(intake.get('as_of_date'))
    cards = defaultdict(list)
    for c in cleaned.get('facts') or []:
        if isinstance(c, dict):
            cards[str(c.get('source_url') or '')].append(c)
    anchor_cards = []
    for s in sources:
        if not cards[str(get(s, 'url') or '')]:
            anchor = source_anchor(s, cards)
            if anchor:
                anchor_cards.append({**anchor, 'fact': '原件定位，具体主体/事件由原文解析后验证。'})
    cleaned = {**cleaned, 'facts': list(cleaned.get('facts') or []) + anchor_cards}
    relations = subsidiary_relations(target, sources, cards, as_of)
    by_child = defaultdict(list)
    for r in relations:
        by_child[folded(r['entity'])].append(r)
    entries, facts, coverage = [], [], []
    counts = Counter()
    from .company_event_evidence import reviewed_event_records, BOUNDARIES, event_period
    originals = {str(get(s, 'url')): s for s in sources}
    for event in reviewed_event_records(event_reviews, sources, target, as_of):
        base = source_anchor(originals[event['source_url']], cards)
        if not base: continue
        label, boundary = BOUNDARIES[event['kind']]
        record = {**base, 'kind': event['kind'], 'entity': event['subject_scope'],
            'period': event_period(event), 'publication_date': event.get('publication_date'),
            'source_date': event.get('source_date') or event.get('publication_date'),
            'source_date_role': event.get('source_date_role'), 'source_date_quote': event.get('date_quote'),
            'fact': event['summary'], 'evidence_quote': event['quote'],
            'original_offset': event['quote_offset'], 'subject_quote': event['subject_quote'],
            'date_quote': event['date_quote'], 'original_sha256': event['original_sha256'],
            'independent_check': event['independent_check'], 'boundary': boundary}
        direct = re.sub(r'\s+', '', target) in re.sub(r'\s+', '', event['subject_quote'])
        record['evidence_scope'] = ('external_third_party' if event['kind'] == 'external_impersonation' else
                                    'target_direct' if direct else 'service_context_legal_identity_unverified')
        if record['evidence_scope'] == 'service_context_legal_identity_unverified':
            record['boundary'] += '原件英文法人及服务对象按原文保留；与中文目标法人同一性待登记核验，不直接归为目标法人已确认违法或责任。'
            boundary = record['boundary']
        entry = _entry(event['kind'], label, record, boundary,
            '核对该地区截至研究日的后续决定、申诉、整改接受与下载恢复记录及实际业务影响；不把旧措施默认为当前状态。',
            state='primary_recorded_action', category='行业特殊风险', priority='优先核对监管范围与后续处理')
        entries.append(entry)
    for s in sources:
        raw, _ = source_body(s)
        if '召回' not in (str(get(s, 'title') or '') + raw):
            continue
        base = source_anchor(s, cards)
        if not base:
            counts['recall_without_archive_anchor'] += 1
            coverage.append({'source_url': str(get(s, 'url') or ''),
                             'source_title': str(get(s, 'title') or ''),
                             'kind': 'recall_query',
                             'state': 'not_usable_primary_notice' if not usable(s) else 'archive_anchor_missing',
                             'fetch_status': (get(s, 'source_metadata', {}) or {}).get('fetch_status'),
                             'evidence_ids': [],
                             'fact': '来源未取得有效原文/归档定位；不能证明没有召回。'})
            continue
        events, state = recall_events(s, base)
        coverage.append({**base, 'kind': 'recall_query', 'state': state,
                         'fetch_status': (get(s, 'source_metadata', {}) or {}).get('fetch_status'),
                         'fact': '本条是来源获取/解析状态，不代表全部召回记录或无召回。'})
        for r in events:
            if as_of and r['publication_date'] > as_of:
                counts['future_recall_notice'] += 1
                continue
            direct = folded(r['entity']) == folded(target)
            links = by_child[folded(r['entity'])]
            if not direct and not links:
                counts['unproven_manufacturer_relationship'] += 1
                continue
            if links:
                preceding = [x for x in links if x['as_of'] <= r['publication_date']]
                link = max(preceding, key=lambda x: x['as_of']) if preceding else min(links, key=lambda x: x['as_of'])
                r['relationship'] = link
                r['relationship_timing'] = '公告前截至日关系' if preceding else '事后报告截至日关系，事件当日关系未证'
                r['evidence_ids'] = list(dict.fromkeys(r['evidence_ids'] + link['evidence_ids']))
                facts.append(link)
            r['subject_scope'] = '目标法人直接事件' if direct else '有截至日关系证据的制造主体；事件时股权和母公司责任另核'
            facts.append(r)
            entries.append(_entry('recall', '产品质量与安全召回', r,
                '主管部门已公告该生产商召回及潜在安全后果，应优先跟踪整改覆盖和有效性。'
                + ('公告明确在缺陷调查下开展，不能省略监管调查背景。' if r['under_defect_investigation'] else '')
                + '潜在后果按原文保留；公告不能证明已有事故、罚款或集团已发生同额损失。',
                '按召回编号/车型及VIN核验完成率、复发、事故与成本；核对当前制造主体关系和集团实际承担金额。',
                priority='优先核对安全整改'))
    # Rebuild from source documents at the risk stage; do not trust stale
    # project attributes or the first 60 cleaned claims.
    admissible = [s for s in sources if usable(s) and not later_than_research_cutoff(s, as_of)]
    counts['sources_after_research_cutoff'] = sum(later_than_research_cutoff(s, as_of) for s in sources)
    entries.extend(issuer_governance_entries(target, admissible, as_of))
    entries.extend(issuer_impairment_entries(target, admissible, cards, as_of))
    liquidity=annual_liquidity_entry(target,admissible,cards)
    if liquidity:
        entries.append(liquidity)
        current_liquidity=interim_liquidity_entry(target,admissible,cards,liquidity,as_of)
        if current_liquidity:
            entries.append(current_liquidity)
            entries.extend(subsequent_debt_funding_entries(target,admissible,cards,current_liquidity,as_of))
    judicial = build_judicial_package(cleaned, target, admissible, query_attempts=query_attempts)
    diligence = build_diligence_package(cleaned, target, admissible, prior_packages={'judicial': judicial}, intake=intake)
    people = build_people_package(cleaned, target, admissible)
    entries += _judicial_entries(judicial['facts'])
    existing_cases={re.sub(r'\s+','',str(entry['fact_record'].get('case_number') or '')) for entry in entries}
    receivable=platform_receivable_case(target,admissible,as_of,existing_cases)
    if receivable:
        entries.append(receivable)
    for item in reviewed_items:
        record = {'kind': 'reviewed_event', 'fact': item['quote'],
                  'entity': item.get('entity') or '实际涉事主体见已核事实',
                  'period': item.get('period') or '所引段落未明确该程序日期',
                  'unknown': item.get('unknown') or '本次尚未确认后续状态及具体影响。',
                  'evidence_ids': item['evidence_ids']}
        entries.append(_entry('reviewed_event', item['label'], record,
            record['unknown'],
            item['followup'], category=item['category']))
        facts.append(record)

    context = []
    context_seen = {}
    # Keep potential mechanisms and explicitly recorded losses separate.
    # Neither alone establishes default or group-level materiality.
    context_kinds = {'purchase_accounting', 'accounting_consideration', 'payment_pending', 'related_funding', 'pro_forma','goodwill_impairment_loss'}
    for r in diligence['facts']:
        if r['kind'] not in context_kinds:
            continue
        key = (r['source_url'], r.get('entity'), r['kind'], folded(r.get('fact')))
        if key in context_seen:
            old = context_seen[key]
            old['pages'] = sorted(set(old.get('pages', [old.get('page')]) + [r.get('page')]) - {None})
            continue
        clone = dict(r)
        context_seen[key] = clone
        context.append(clone)
    for kind, label, assessment, followup in (
        ('goodwill_impairment_loss','已确认的年度商誉减值损失','审计报告关键事项记载已确认的年度商誉减值损失，需核对相关报告单位、估值假设及后续变化；不把全部商誉账面余额当本期损失，不将已计入原报表的损失再次扣减利润，也不直接推定流动性违约。','接续第十章原年度、币种和单位，核对对应资产组/报告单位、减值测试底稿、后续账面额与经营兑现；年度损失不冒充最新季度新增损失。'),
        ('purchase_accounting', '并购商誉与估值敏感性', '原件列示购买会计/商誉事项，未来回收受现金流和估值假设影响；减值测试、历史确认或商誉比例不等于已经减值。', '按当前现金产生单位、账面值、测试假设和敏感性核对；不得跨主体或拿年度与半年度增速直接定级。'),
        ('payment_pending', '未付款项及流动性核查', '原件存在未付/未使用披露；是否逾期、原因及后续兑付仍须逐项核实，不能仅凭未付字样认定违约。', '核对原文原因、到期义务、后续付款和现金流覆盖；应收未提示付款与发行人无力付款分开。'),
        ('related_funding', '关联资金与偿还安排', '原件披露具体关联融资；借款人、出借人、币种、余额/额度和时期应逐笔核对，关联往来本身不证明挪用或隐性关联。', '核对实际借款主体、用途、资金流水、定价/审批和还款；备考授信不当实际提款。'),
    ):
        rows = [r for r in context if r['kind'] == kind]
        if rows:
            # One bounded assessment per mechanism, all distinct supporting
            # observations retained in the structured packet, no paragraph spam.
            representative = max(rows, key=lambda r: (record_rank(r), '年度报告' in str(r.get('period'))))
            entry = _entry(kind, label, representative, assessment, followup,
                           state='recorded_impairment_loss' if kind=='goodwill_impairment_loss' else 'indicator_to_verify')
            entry['supporting_records'] = rows
            entry['evidence_ids'] = sorted({e for r in rows for e in r.get('evidence_ids', [])})
            entries.append(entry)
    temporal_observations=[];historical_entries=[]
    source_map={str(get(s,'url')):s for s in sources}
    financial_kinds={'purchase_accounting','accounting_consideration','payment_pending','related_funding','pro_forma','goodwill_impairment_loss'}
    from .company_time_context import publication_context
    for entry in entries:
        record=entry['fact_record'];source=source_map.get(record.get('source_url'))
        stamp=iso_date(record.get('date') or record.get('effective_date') or record.get('cutoff') or '')
        if not stamp and record.get('kind') in financial_kinds and source is not None:stamp=filing_cutoff(document_pages(source))
        if source is not None:record['time_context']=publication_context(source,as_of)
        if as_of and stamp and stamp>as_of:
            temporal_observations.append({**record,'event_or_period_cutoff':stamp,'scope_status':'after_historical_event_or_period_cutoff','eligible_for_risk_scoring':False})
            counts['records_after_research_cutoff']+=1
        else:historical_entries.append(entry)
    entries=historical_entries
    for e in entries:
        facts.append(e['fact_record'])
        facts.extend(e.get('supporting_records', []))
    # Workforce evidence supplies context to questions, not a turnover-risk
    # verdict without a comparable denominator and benchmark.
    people_context = [r for r in people['facts'] if r['kind'] in {'turnover', 'training', 'workforce'}]
    from .company_source_review import evidence_id
    workforce_sources = {evidence_id(s):s for s in admissible}
    annual_turnover = annual_turnover_disclosure(target, admissible, workforce_sources)
    if annual_turnover and (not as_of or annual_turnover['period'][:4]+'-12-31' <= as_of):
        original = workforce_sources[annual_turnover['evidence_id']]
        annual_turnover = {**annual_turnover, 'entity':target, 'evidence_scope':'target_direct',
                           'source_url':str(get(original,'url') or ''), 'source_title':str(get(original,'title') or ''),
                           'evidence_ids':[annual_turnover['evidence_id']]}
        people_context.append(annual_turnover)
    else:
        annual_turnover = None
    facts += people_context
    scope = str(industry or intake.get('industry') or '')
    active = {sector for sector, pattern in SECTOR_TERMS.items() if re.search(pattern, scope)}
    template = dictionary()
    checklist = []
    for item in template['items']:
        in_scope = not item['sector'] or item['sector'] in active
        matching = []
        if item['id'] == 'OPS-22':
            matching = [e['id'] for e in entries if e['kind'] == 'labour_procedure']
        if item['id'] == 'CON-07' and in_scope:
            matching = [e['id'] for e in entries if e['kind'] == 'recall']
        state = ('requires_event_evidence' if in_scope else
                 'requires_sector_confirmation' if not active else 'outside_declared_sector_scope')
        if matching:
            state = 'linked_event_requires_specific_judgment'
        checklist.append({**item, 'state': state, 'entry_ids': matching,
                          'required_evidence': checklist_requirements(item),
                          'boundary': '未激活的行业词条不代表集团不存在该业务；已证实的关联主体事件仍单列。' if not in_scope else '尚不足以肯定或排除该模板描述；不默认计分。'})
    unique = {}
    for r in facts:
        key = (r.get('source_url'), r.get('kind'), r.get('page'), r.get('fact'))
        unique.setdefault(key, r)
    facts = list(unique.values())
    entries = list({e['id']: e for e in entries}.values())
    industry_extensions=industry_review_questions(scope,entries)
    attach_case_display_references(entries, displayed_judicial)
    gaps = [
        '召回检索和来源解析并非全量覆盖；403、跳转首页、空结果不能证明没有记录。',
        '已披露的具体风险事项不等于集团重大性已量化；须核对实际敞口、整改、发生概率及当前状态。',
        '管理、渠道及技术等模板问题需相应事件和可比证据；不由创始人主导、资料缺失、销售目标或宣传内容直接定级。',
    ]
    if industry_extensions and not any(e['kind']=='recall' for e in entries):
        gaps[0]='监管、数据安全与服务事件的检索和来源解析并非全量覆盖；抓取失败、权限限制及空结果不能证明没有记录。'
    dimensions = []
    for category in CATEGORIES:
        group = [e for e in entries if e['category'] == category]
        dimensions.append({'name': category, 'score': None, 'level': 'unknown',
                           'reason': '；'.join(dict.fromkeys(e['label'] + '：' + e['assessment'] for e in group)) if group else '对应词条尚缺足以作肯定/排除判断的具体事件证据；需要按核查目录继续验证。',
                           'observed_entry_ids': [e['id'] for e in group],
                           'evidence_ids': sorted({x for e in group for x in e['evidence_ids']})})
    return {'version': VERSION, 'target_name': target, 'as_of_date': as_of,
            'overall_score': None, 'risk_level': 'unknown',
            'scoring_basis': '不对资料缺口、来源数量或模型分取平均；已核事项及其影响单列。集团风险数值须有重大性和概率依据。',
            'dimensions': dimensions, 'key_risks': list(dict.fromkeys(e['label'] + '：' + e['assessment'] for e in entries)),
            'unknowns': gaps, 'recommended_followups': list(dict.fromkeys(e['followup'] for e in entries)),
            'entries': entries, 'facts': facts,'post_cutoff_observations':temporal_observations, 'checklist': checklist, 'coverage': coverage,
            'annual_turnover':annual_turnover,
            'query_attempts': query_attempts or [], 'declared_industry_scope':scope,
            'active_template_sectors': sorted(active),'industry_extensions':industry_extensions,
            'event_review_pending': [r['source_url'] for r in (event_reviews or {}).get('receipts', [])
                                     if r.get('state') == 'requires_review'],
            'template_reference': template['template_reference'], 'template_sha256': template['template_sha256'],
            'information_gaps': gaps,
            'diagnostic': {'template_items': len(checklist), 'category_counts': dict(Counter(i['category'] for i in checklist)),
                           'checklist_states': dict(Counter(i['state'] for i in checklist)),
                           'entries': len(entries), 'by_kind': dict(Counter(e['kind'] for e in entries)),
                           'dated_subsidiary_relations': len(relations), 'filters': dict(counts)}}


def _recall_lines(group,display_context=None):
    r = group[0]['fact_record']
    lines = [r['publication_date'] + '公告；实施日：' + (r['effective_date'] or '待核对') + '。' + refs(r), '']
    rows = []
    for e in group:
        record = e['fact_record']
        for s in record['scope_parts']:
            rows.append([record['entity'], record['recall_number'] or '本原公告未列编号',
                         s['production_from'] + '至' + s['production_to'], s['product_scope'],
                         str(s['reported_quantity']) + s['unit']])
    lines += _table(['生产商', '召回编号', '生产起止期', '车型范围', '公告数量'], rows)
    lines += ['', '潜在缺陷及后果（原文）：' + r['defect_quote'], '', '整改安排（原文）：' + r['remedy_quote'], '']
    seen = set()
    for e in group:
        record = e['fact_record']
        link = record.get('relationship')
        if link and (link['entity'], link['as_of']) not in seen:
            seen.add((link['entity'], link['as_of']))
            signature=json.dumps([link,record['relationship_timing']],ensure_ascii=False,sort_keys=True)
            shown=(display_context or {}).get('relationships',set())
            if signature in shown:
                lines+=['归属核对：'+link['entity']+'；'+link['as_of']+'，物理页'+str(link['page'])
                        +'；持股及责任边界同本节前项相同原件。'+refs(link),'']
                continue
            if display_context is not None:display_context.setdefault('relationships',set()).add(signature)
            lines += ['归属依据：' + link['entity'] + '在' + link['as_of'] + '子公司表的直接/间接持股列分别为'
                      + link['direct_pct'] + '/' + link['indirect_pct'] + '；物理页' + str(link['page'])
                      + '。' + refs(link) + record['relationship_timing'] + '；该截至日关系不证明公告日股权未变化，也不直接确认母公司法律责任。', '']
    if display_context is None or r['boundary'] not in display_context.setdefault('boundaries',set()):
        lines += [r['boundary'],'']
        if display_context is not None:display_context['boundaries'].add(r['boundary'])
    return lines


def render_risk_register(p):
    lines = ['## 11. ' + TITLE, '',
             '风险识别按模板的组织与管理、业务与运营、行业特殊风险三类组织。模板词条用于逐项核查，不能直接套作企业事实；产品召回、具体诉讼和并购资金核查作为扩展事项明确列示。', '',
             ('已取得的原件支持以下具体事项及有边界的影响判断。' if p['entries'] else '本章尚未形成可列示的具体风险事件判断，以下保留核查范围与取证条件。')+
             '核查优先级与公司整体风险等级分开：尚未量化的集团重大性保留待核验，不将未取得资料当作低风险，也不按模型评分求平均。', '']
    for category in CATEGORIES:
        lines += ['### ' + category, '']
        group = [e for e in p['entries'] if e['category'] == category]
        if not group:
            conditions={CATEGORIES[0]:'本章尚未形成组织决策、岗位任用或制度执行的具体事件判断。需按目录调取授权、任用程序及执行结果原件，不以制度存在证明控制有效。',
                CATEGORIES[1]:'本章尚未形成具体产品、履约、质量或资金事件判断。需将事件原件与同期间经营、交付及资金记录对应，不能由资料缺失推定造假或违约。',
                CATEGORIES[2]:'行业特定事项先确认目标实际业务与适用监管要求，再核对具体决定、技术或合规原件及后续状态；未确认适用范围的条目保持待确认，不作风险排除。'}
            lines += [conditions[category], '']
            continue
        rendered_recalls = set()
        display_context={};followup_origins={}
        for e in group:
            r = e['fact_record']
            if e['kind'] == 'recall':
                key = (r['source_url'], r['defect_quote'], r['remedy_quote'])
                if key in rendered_recalls:
                    continue
                rendered_recalls.add(key)
            lines += ['#### ' + e['label'] + '（扩展核查事项）', '']
            if e['kind'] == 'recall':
                peers = [x for x in group if x['kind'] == 'recall' and
                         (x['fact_record']['source_url'], x['fact_record']['defect_quote'], x['fact_record']['remedy_quote']) == key]
                lines += _recall_lines(peers,display_context)
            else:
                records = e.get('supporting_records') or [r]
                if e.get('supporting_records'):
                    records = _context_sample(records)
                    lines += ['下表选列不同来源、时期的关键原文；完整记录见风险登记附件，资金及购买会计明细接续第十章，不跨笔、跨币种累计。', '']
                lines.extend(_table(['事项或披露文件主体', '原件时期与定位', '已核披露'],
                    [[str(x.get('entity') or x.get('case_description') or x.get('case_number') or p['target_name']),
                      str(x.get('period') or x.get('date') or '按原件') + ('；物理页' + str(x['page']) if x.get('page') else '') + refs(x),
                      _display_fact(x)] for x in records]))
                lines += ['']
                if r.get('same_publication_variants'):
                    lines += ['同一公告地址的短文本版本保留在结构化附件，不另计为监管事项，也不单独支持本表完整长引文。', '']
            followup=e['followup']
            if e['kind']=='recall':
                signature=(followup,e['priority'],e['company_severity'])
                if signature in followup_origins:
                    followup='核验要求同本节'+followup_origins[signature]+'公告召回项；按本批次编号/车型及VIN分别核对整改与实际成本。'
                else:followup_origins[signature]=r['publication_date']
            heading = '待核' if e['kind'] == 'reviewed_event' else '判断'
            lines += [heading + '：' + e['assessment'], '', '跟进：' + followup + ' 核查顺序：' + e['priority'] + '；' + e['company_severity'] + '。', '']
    turnover = [r for r in p['facts'] if r['kind'] == 'turnover']
    if turnover:
        annual = p.get('annual_turnover')
        disclosed = (f"公司{annual['period']}度可持续发展资料披露整体员工流失率为{annual['value']}{annual['unit']}"
                     f"（PDF 第 {annual['page']} 页）。"+refs(annual)) if annual else '已取得员工流失率披露。'+combined_refs(turnover[:2])
        lines += ['### 人员指标的解释边界', '',
                  disclosed+'分岗位流失、统计范围及同口径基准见第八章。现有资料不足以判断是否异常流失。', '']
    counts = p['diagnostic']['checklist_states']
    state_labels = {'requires_event_evidence': '需要具体事件证据',
                    'requires_sector_confirmation':'行业适用范围待确认',
                    'outside_declared_sector_scope': '不在当前声明行业核查范围',
                    'linked_event_requires_specific_judgment': '已有相关事项，须按该词条进一步核对'}
    lines += ['### 模板核查覆盖与判断缺口', '',
              '75个原始词条逐项列明核查状态和所需材料；项目声明行业：'+(p.get('declared_industry_scope') or '未提供，专属行业条目保持适用范围待确认')+
              '；匹配的既有行业类别：' + ('、'.join(p['active_template_sectors']) or '无已确认匹配类别') + '。', '',
              '75项状态合计：' + '；'.join(state_labels.get(k, k) + ' ' + str(v) + '项' for k, v in counts.items()) +
              '；合计'+str(sum(counts.values()))+'项。范围外仅按项目已声明行业暂列，不代表集团不存在相关业务。此处统计是核查覆盖状态，不是风险发生数或企业质量评分。', '',
              '尚不能仅凭创始人主导、年龄亲属、业务多元、销量目标、研报预测或技术宣传推定治理失效、压货、造假及商誉减值。监管交流案例也不能替代审查结论。具体判断需补足对应原件和同口径对照。', '',
              '当前召回/司法材料的获取范围和平台权限仍有限；未接纳或未检索到的记录不能当作全时段无风险证明。完整75项核查目录及逐项取证要求保留在结构化风险登记附件。']
    if p.get('industry_extensions'):
        lines+=['','### 本项目行业补充核查','',
            '以下按项目声明行业补充核查任务，独立于原模板75项；行业标签和问题清单均不是已发生的风险事实或评分。业务主体、地区与适用范围仍需核实。','']
        lines+=_table(['行业／核查任务','所需材料与判断边界','已接续事项'],[
            [r['sector']+'；'+r['label'],r['required_evidence'],
             '已接续原监管事项，仍需核对实际适用及后续处理' if r['entry_ids'] else '尚缺具体事项证据，不作肯定或排除判断']
            for r in p['industry_extensions']])
    return '\n'.join(lines).strip()


def attach_case_display_references(entries, displayed_judicial):
    shown={displayed_case_key(r) for r in (displayed_judicial or {}).get('facts',[])
           if r.get('kind')=='disclosed_case'}
    for entry in entries:
        r=entry['fact_record']
        if r.get('kind')=='disclosed_case' and displayed_case_key(r) in shown:
            entry['fact_record']={**r,'display_reference':{'chapter':9,'section':'发行人及专项法律文件列示事项'}}


def _display_fact(record):
    if record.get('kind')=='disclosed_case' and (record.get('display_reference') or {}).get('chapter')==9:
        return ('原件案件阶段：'+record.get('stage','待核')+'；执行披露：'+record.get('execution','待核')
                +'；涉案金额字段：'+record.get('amount','待核')+'；判决主文及诉讼费用详见第九章同事项。')
    if record.get('kind') == 'labour':
        return (record.get('case_number', '') + '；目标主体角色：' + record.get('role', '待核')
                + '；' + record.get('stage', '') + '；' + record.get('amount', '金额待核'))
    fact = str(record.get('fact') or '').replace('|', '／').replace('\n', ' ')
    carrying = re.search(r'As at\s+\d{1,2}\s+\w+\s+20\d{2},?\s+the net carrying amount of goodwill[^.]+\.', fact, re.I)
    if carrying:
        return carrying[0] + '（期末账面金额，不能当作当年减值金额。）'
    return fact


def _context_sample(records, limit=3):
    selected, seen = {}, set()
    for r in sorted(records, key=lambda r: (record_rank(r), '年度报告' in str(r.get('period'))), reverse=True):
        key = (r['source_url'], r.get('period'))
        fact_key = (r.get('entity'),r.get('period'),re.sub(r'\s+','',str(r.get('fact') or '')))
        if fact_key in selected:
            prior = selected[fact_key]
            prior['evidence_ids'] = list(dict.fromkeys(prior['evidence_ids']+r['evidence_ids']))
            continue
        if key in seen:
            continue
        seen.add(key)
        if len(selected) < limit:
            selected[fact_key] = dict(r)
    return list(selected.values())


def risk_register_errors(text, p):
    errors = []
    if len(p.get('checklist', [])) != 75 or len({i['id'] for i in p.get('checklist', [])}) != 75:
        errors.append('风险字典75项覆盖不完整')
    if not p.get('entries'):
        errors.append('尚未形成具体可追溯风险事项，需要补充原件核查')
    if p.get('event_review_pending'):
        errors.append('具体监管原件仍有提取或独立核对未通过的记录，不能视为已完成')
    if p.get('reviewed_paragraph_errors'):
        errors.append('前章风险段落仍有复核批次未取得有效结果')
    allowed = {e for r in p.get('facts', []) for e in r.get('evidence_ids', [])}
    if set(cited_evidence_ids(text)) - allowed:
        errors.append('出现未进入风险原件包的证据编号')
    for e in p.get('entries', []):
        if not e['evidence_ids'] or not e.get('assessment') or not e.get('followup'):
            errors.append('风险事项缺少原件引用/判断/后续核查')
    return list(dict.fromkeys(errors))



def has_delivered_target_risk(section, package, target, sources):
    """Verify the synthesis chapter against its rendered, original-backed register."""
    if (package.get('version')!=VERSION or package.get('target_name')!=target
            or not section or risk_register_errors(section,package)):
        return False
    if section.strip()!=render_risk_register(package):
        return False
    originals={str(get(source,'url')) for source in sources if usable(source)}
    displayed=set(cited_evidence_ids(section))
    for entry in package['entries']:
        notes=entry.get('supporting_records') or [entry.get('fact_record') or {}]
        for record in notes:
            if (record.get('source_url') in originals
                    and (record.get('evidence_scope')=='target_direct'
                         or not record.get('evidence_scope') and folded(record.get('entity'))==folded(target))
                    and displayed.intersection(record.get('evidence_ids') or [])):
                return True
    return False
