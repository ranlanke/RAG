"""Full-text evidence windows with source-granular replacement and reuse."""
import hashlib
import inspect
import json
import re
from copy import deepcopy
from urllib.parse import urlsplit

try:
    from .industry_chapter_specs import INDUSTRY_CHAPTER_SPECS
    from .json_utils import parse_json_output
except ImportError:
    from industry_chapter_specs import INDUSTRY_CHAPTER_SPECS
    from json_utils import parse_json_output


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _hash(value):
    return hashlib.sha256(value.encode('utf-8', 'ignore')).hexdigest()


def model_json(invoke, role, instruction, payload, emit=None):
    return _json_reply(model_reply(invoke, role, instruction, payload, emit))


def _json_reply(result):
    result = result if isinstance(result, dict) else parse_json_output(result)
    return result if isinstance(result, dict) else {}


def model_reply(invoke, role, instruction, payload, emit=None):
    if not invoke:
        return {}
    prompt = instruction + '\n' + json.dumps(payload, ensure_ascii=False)
    limit = {'industry_section_draft': 22000, 'industry_targeted_rewrite': 22000,
             'industry_gap_diagnosis': 15000, 'industry_independent_verify': 18000,
             'industry_local_repair': 10000, 'industry_paragraph_repair': 14000,
             'industry_table_synthesize': 22000, 'industry_tech_anchors': 14000,
             'industry_report_summary': 26000 if payload.get('chapter') == 14 else 20000}.get(role)
    if limit and len(prompt) > limit:
        payload = deepcopy(payload)
        # Preserve JSON structure and the highest-ranked evidence. Measure the actual
        # serialized request, including escaped quotes, instructions and metadata.
        while len(prompt) > limit:
            candidates = []
            def visit(obj):
                for key, value in (obj.items() if isinstance(obj, dict) else enumerate(obj)):
                    if isinstance(value, str) and len(value) > 64:
                        candidates.append((len(value), obj, key, value[:max(64, len(value)//2)]))
                    elif isinstance(value, (list, dict)) and value:
                        if len(value) > 1:
                            keys = list(value)[:(len(value)+1)//2]
                            reduced = keys if isinstance(value, list) else {k: value[k] for k in keys}
                            candidates.append((len(json.dumps(value, ensure_ascii=False))//2, obj, key, reduced))
                        visit(value)
            visit(payload)
            if not candidates:
                return {}
            _, parent, key, shorter = max(candidates, key=lambda c: c[0])
            parent[key] = shorter
            prompt = instruction + '\n' + json.dumps(payload, ensure_ascii=False)
    return call_model(invoke, role, prompt, emit)


def call_model(invoke, role, prompt, emit):
    try:
        inspect.signature(invoke).bind(role, prompt, emit)
    except (TypeError, ValueError):
        args = (role, prompt)
    else:
        args = (role, prompt, emit)
    return invoke(*args)


_PDF_NOISE = re.compile(
    r'诚信[、，, ]+专业[、，, ]+稳健[、，, ]+高效[。！]?|'
    r'(?:请|敬请)(?:务必)?(?:仔细|认真)?(?:阅读|参阅|参见)(?:正文之后的?|报告)?'
    r'(?:最后一页|末页|文末)?(?:的)?(?:重要)?(?:免责声明(?:部分)?|免责条款|信息披露[和与及]法律声明|'
    r'法律声明|声明)[。！]?|'
    r'(?im:^[ \t]*(?:---[ \t]*)?(?:PDF[ \t]+page[ \t]*\d+|第[ \t]*\d+[ \t]*页'
    r'(?:[ \t]*[/／]?[ \t]*共?[ \t]*\d+[ \t]*页?)?|\d+[ \t]*[/／][ \t]*\d+|'
    r'免责声明|重要声明|法律声明)(?:[ \t]*---)?[ \t]*(?=\r?$))'
)


def strip_pdf_noise(text):
    return _PDF_NOISE.sub('', text)


def source_text(source):
    content = source.get('content') or source.get('raw_text') or ''
    summary = (source.get('summary') or '').strip()
    if summary and summary not in content:
        content = content + '\n\n' + summary if content else summary
    return strip_pdf_noise(re.sub(r'[\ud800-\udfff]', '', content))


def source_input_fingerprint(source):
    metadata = {k: v for k, v in source.items() if k not in ('content', 'raw_text', 'summary')}
    return _hash(_json([metadata, _hash(source_text(source))]))


def source_id(source):
    return str(source.get('source_id') or source.get('id') or
               _hash(source.get('url') or source.get('source_url') or source.get('title') or source_text(source))[:24])


_TOC = re.compile(r'第[一二三四五六七八九十百\d]+[章节]|目录|买报告|购买报告|咨询电话|水滴研报|道客巴巴|经济管理文库')
_UI = re.compile(r'上传文档|下载|视图设置|缩略图|幻灯片|开通会员|字体设置|微软雅黑|购买报告|咨询电话|首页')
_TIER_VERSION = 2


def _substantive(line):
    return bool(re.search(r'。|；|[，,].{8}|(?:同比|达到|增长|应用于|已交付|占比|毛利率).{2,}', line))


def is_aggregator_url(url):
    parts = urlsplit(url or '')
    host = (parts.hostname or '').rstrip('.').lower()
    domains = ('baike.baidu.com', '360doc.com', 'toutiao.com', 'weibo.com', 'sohu.com', 'baijiahao.baidu.com')
    return (any(host == d or host.endswith('.' + d) for d in domains)
            or ((host == '163.com' or host.endswith('.163.com')) and parts.path.split('/')[1:2] == ['dy']))


def classify_source_tier(source):
    title = str(source.get('title') or source.get('source_title') or '')
    body = source_text(source)
    label = ' '.join(str(source.get(k, '')) for k in ('publisher', 'source_type', 'source', 'institution', 'metadata', 'source_tier'))
    host = urlsplit(source.get('url') or source.get('source_url') or '').hostname or ''
    markers = _TOC.findall(title + '\n' + body)
    prose = [line.strip() for line in re.split(r'(?<=[。！？；])|\r?\n', body)
             if len(line.strip()) >= 10 and _substantive(line)
             and not _TOC.match(line.strip()) and not _UI.match(line.strip())]
    doc_host = any(host == domain or host.endswith('.' + domain) for domain in ('doc88.com', 'docin.com', 'book118.com'))
    navigational = doc_host or len(_UI.findall(body)) >= 3
    if (markers and not prose) or (navigational and (len(prose) < 3 or
            sum(len(line) for line in prose) < .3 * len(re.sub(r'\s+', '', body)))):
        tier, weight, reason = 'toc_shell_low_value', 0, '目录或销售页面缺少连续分析正文'
    elif is_aggregator_url(source.get('url') or source.get('source_url')):
        tier, weight, reason = 'aggregator_media', .35, '百科、聚合或自媒体平台'
    elif host == 'gov.cn' or host.endswith('.gov.cn') or re.search(r'国务院|发改委|工信部|政策原文|政府公报|primary_policy', title + label):
        tier, weight, reason = 'primary_policy', 1, '政府或政策文件'
    elif ((host == 'hkexnews.hk' or host.endswith('.hkexnews.hk'))
          and '/listedco/listconews/' in urlsplit(source.get('url') or source.get('source_url') or '').path
          or re.search(r'年报|季报|财报|年度报告|季度报告|财务报告|官网|官方|招股|公告|company_official', title + label)):
        tier, weight, reason = 'company_official', .98, '企业披露材料'
    elif re.search(r'IDC|Gartner|Forrester|信通院|沙利文|券商|证券|研报|authoritative_research', title + ' ' + label, re.I):
        tier, weight, reason = 'authoritative_research', 1.0, '权威研报或券商研究'
    elif re.search(r'艾瑞|爱分析|头豹|亿欧|甲子光年|量子位|九思行研|麦肯锡|研究院|研究所|协会|科学院|白皮书|大学', title + ' ' + label, re.I):
        tier, weight, reason = 'authoritative_research', .9, '研究机构或专题研究'
    else:
        tier, weight, reason = 'industry_media', .6, '行业资讯或其他来源'
    return dict(tier=tier, weight=weight, is_shell=not weight, reason=reason)


def iter_document_windows(raw_text, max_chars=1100):
    if max_chars < 1:
        raise ValueError('max_chars must be positive')
    windows, heading = [], ''
    for match in re.finditer(r'[^\r\n]+', raw_text):
        line = match[0].strip()
        if not line:
            continue
        if len(line) <= 80 and re.match(r'#+\s|第.{1,8}[章节]|[一二三四五六七八九十]+、', line):
            heading = line
        start = match.start() + len(match[0]) - len(match[0].lstrip())
        stop = start + len(line)
        while start < stop:
            end = min(start + max_chars, stop)
            if end < stop:
                cuts = list(re.finditer(r'[。！？；.!?]\s*', raw_text[start:end]))
                if cuts and cuts[-1].end() >= max_chars // 2:
                    end = start + cuts[-1].end()
            quote = raw_text[start:end]
            windows.append(dict(original_offset=start, end_offset=end, section_heading=heading,
                                quote=quote, window_sha256=_hash(quote)))
            start = end
    return windows


class IndustryCorpusStore:
    def __init__(self):
        self.sources = {}

    @property
    def records(self):
        return [record for entry in self.sources.values() for record in entry['records']]

    def to_dict(self):
        return {'sources': deepcopy(self.sources)}

    @classmethod
    def from_dict(cls, value):
        store = cls()
        store.sources = deepcopy(value['sources'])
        return store


def _topics(text):
    hits = {}
    for ch, spec in INDUSTRY_CHAPTER_SPECS.items():
        headings = [h for h, pattern in spec['patterns'].items() if re.search(pattern, text, re.I)]
        if not spec['patterns'] and any(term in text for term in re.findall(
                r'政策|市场规模|增长|融资|估值|技术路线|风险|投资|热度|前景|尽调|评估|信息来源|后续研究', spec['title'])):
            headings.append(spec['title'])
        if headings:
            hits[ch] = headings
    return hits


_QUANTITY = re.compile(r'(\d+(?:\.\d+)?)\s*(万亿元|亿元|万元|元|万吨|吨|万台|台|万家|家|年|%|％|倍|件|套)')
_COMPANY = re.compile(r'[\u4e00-\u9fffA-Za-z0-9]{2,20}?(?:股份有限公司|有限公司|公司|集团|研究院|研究所|大学)')
_BRANDS = re.compile(r'阿里云|腾讯云|华为|字节跳动|百度|智谱AI|月之暗面|科大讯飞|第四范式|云迹科技|实在智能|来也科技|氦川科技|金山办公|用友|金蝶|商汤|迈富时|久远银海|帆软|恒生电子|致远互联|羚数智能|熵简智能|找钢网|海致科技|硅基流动|派欧云|蚂蚁数科|扣子|钉钉|飞书|(?<![A-Za-z0-9])(?:DeepSeek|MiniMax|Manus|OpenAI|Anthropic|Dify|Coze)(?![A-Za-z0-9])', re.I)
_DESCRIPTIVE_COMPANY = re.compile(
    r'国家科技|金融科技|^(?:有限|股份有限|责任)?公司$|^一家公司$|^一人公司$|^(?:就是|也是|作为|例如|在|对|该|本公司|多家|数家|'
    r'一家|头部|领先|国内|海外|部分|各类|上海市杨浦区|团队通过|报告核心数据)|成为|'
    r'^某?(?:(?:[AH]股|港股|美股)?上市公司|咨询集团|咨询公司|城投集团|SaaS公司|软件公司|互联网公司|科技公司)$|'
    r'(?:多家|数家|一家|各家|大批|众多)公司$|'
    r'(?:量级|美元|基础模型公司|智能体公司|创业公司|SaaS公司|的公司|上市公司|咨询集团|咨询公司|城投集团)$'
)


def is_company_name(value):
    return (isinstance(value, str) and value == value.strip()
            and bool(re.fullmatch(r'[\w·&（）() .-]{2,40}', value))
            and not _DESCRIPTIVE_COMPANY.search(value))


def _strings(value):
    return [v for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def product_names(quote):
    return re.findall(r'(?:产品名为|产品名称为|推出了?)[“「《]([^”」》\n]{2,36})[”」》]', quote)


def company_mentions(quote, named_companies=(), declared_companies=()):
    """Identify companies and institutions actually named in a source passage."""
    companies = [n for n in named_companies if n in quote and is_company_name(n)]
    companies.extend(_BRANDS.findall(quote))
    institutions = []
    for match in _COMPANY.finditer(quote):
        n = re.split(r'包括|代表企业为|代表企业|由|上游|中游|下游|厂商|其中|以及|与', match[0])[-1]
        if n.endswith(('大学', '研究院', '研究所')):
            institutions.append(n)
        elif is_company_name(n) and not any(n in old or old in n for old in companies):
            companies.append(n)
    companies.extend(n for n in declared_companies if n in quote and is_company_name(n))
    return list(dict.fromkeys(companies)), institutions


def _record(source, scope, tier, window, fact):
    quote = fact.get('quote')
    if not isinstance(quote, str) or not quote.strip() or quote not in window['quote']:
        quote, fact = window['quote'], {}
    offset = window['original_offset'] + window['quote'].index(quote)
    digest = _hash(_json([source_id(source), offset, quote]))[:20].upper()
    topics = _topics(window['section_heading'] + quote)
    chapters = [c for c in fact.get('chapters', []) if type(c) is int and c in INDUSTRY_CHAPTER_SPECS] if isinstance(fact.get('chapters'), list) else []
    companies, institutions = company_mentions(quote, _strings(scope.get('named_companies')), _strings(fact.get('companies')))
    products = [n for n in _strings(scope.get('segments')) if n in quote]
    products.extend(product_names(quote))
    entities = list(dict.fromkeys(companies + institutions + products +
                                  [n for n in _strings(fact.get('entities')) if n in quote and not _DESCRIPTIVE_COMPANY.search(n)]))
    periods = re.findall(r'(?:19|20)\d{2}年(?:第?[一二三四1-4]季度|上半年|下半年)?', quote)
    metrics = []
    for clause in re.split(r'[。；\n]', quote):
        for m in _QUANTITY.finditer(clause):
            if m[2] != '年':
                metrics.append(dict(value=m[1], unit=m[2], period=next(iter(re.findall(r'20\d{2}年', clause)), periods[0] if len(periods)==1 else ''),
                                    is_forecast=bool(re.search('预计|预测|有望', clause))))
    return dict(statement_id='S-' + digest, evidence_id='E-' + digest, source_id=source_id(source),
                source_title=source.get('title') or source.get('source_title') or '',
                source_url=source.get('url') or source.get('source_url') or '', source_tier=tier['tier'],
                weight=tier['weight'], chapters=sorted(set(chapters) | topics.keys()),
                subtopics=list(dict.fromkeys([h for hs in topics.values() for h in hs] + _strings(fact.get('subtopics')))),
                entities=entities, companies=list(dict.fromkeys(companies)),
                metrics=metrics, quote=quote, context_quote=window['quote'], original_offset=offset,
                section_heading=window['section_heading'],
                industry_name=scope.get('industry_name', ''), segments=_strings(scope.get('segments')),
                is_shell_noise=False)


def review_sources_incremental(sources, *, scope, store=None, invoke=None, emit=None,
                               max_windows_per_source=24, target_chapters=None, llm_review=True,
                               max_llm_batches_per_source=3):
    store = store if store is not None else IndustryCorpusStore()
    counts = dict(total_sources=0, reused_sources=0, reviewed_new_sources=0, skipped_shell_sources=0, new_records=0)
    for sid, source in {source_id(s): s for s in sources}.items():
        counts['total_sources'] += 1
        fingerprint = source_input_fingerprint(source)
        entry = store.sources.get(sid, {})
        same = entry.get('fingerprint') == fingerprint
        if same and entry.get('tier_version') != _TIER_VERSION:
            entry['tier'] = classify_source_tier(source)
            entry['tier_version'] = _TIER_VERSION
            for row in entry['records']:
                row.update(source_tier=entry['tier']['tier'], weight=entry['tier']['weight'])
        covered = entry.get('target_chapters')
        requested = set(target_chapters or [])
        expand = same and covered and entry.get('remaining_windows') and (
            not requested or not requested.issubset(covered))
        if same and not expand:
            counts['reused_sources'] += 1
            continue
        tier = entry['tier'] if expand else classify_source_tier(source)
        records = {r['evidence_id']: r for r in entry['records']} if expand else {}
        prior_count = len(records)
        remaining = []
        if tier['is_shell']:
            counts['skipped_shell_sources'] += 1
        else:
            counts['reviewed_new_sources'] += 1
            windows = list(entry['remaining_windows']) if expand else [w for w in iter_document_windows(source_text(source))
                       if not (_TOC.search(w['quote']) and not _substantive(w['quote']))]
            ranking_chapters = requested.difference(covered or []) if expand else requested
            def priority(w, chapters):
                q = w['quote']
                topics = _topics(q)
                return (sum(len(hs) for ch, hs in topics.items() if not chapters or ch in chapters),
                        len(_QUANTITY.findall(q)) + len(_COMPANY.findall(q))
                        + sum(t in q for t in _strings(scope.get('named_companies'))))
            if len(windows) > max_windows_per_source:
                limit = max(0, max_windows_per_source)
                rankings = [iter(sorted(windows, key=lambda w: priority(w, chapters), reverse=True))
                            for chapters in ([{ch} for ch in sorted(ranking_chapters)] or [set()])]
                selected = {}
                while len(selected) < limit:
                    for ranking in rankings:
                        candidate = next((w for w in ranking if w['original_offset'] not in selected), None)
                        if candidate is not None:
                            selected[candidate['original_offset']] = candidate
                        if len(selected) == limit:
                            break
                if requested:
                    remaining = [w for w in windows if w['original_offset'] not in selected]
                windows = sorted(selected.values(), key=lambda w: w['original_offset'])
            model_windows = windows if llm_review and invoke else []
            if requested and model_windows:
                focus = [scope.get('industry_name'), *_strings(scope.get('segments')), *_strings(scope.get('named_companies'))]
                terms = [term.casefold() for term in focus if term]
                model_windows = [w for w in model_windows if requested.intersection(_topics(w['section_heading'] + w['quote']))
                                 or any(term in w['quote'].casefold() for term in terms)
                                 or (any('智能体' in term for term in terms)
                                     and re.search(r'(?<![A-Za-z])agent(?:s|ic)?(?![A-Za-z])', w['quote'], re.I))]
                model_windows = model_windows[:6 * max(0, max_llm_batches_per_source)]
            extracted = {}
            for i in range(0, len(model_windows), 6):
                batch = model_windows[i:i+6]
                result = model_json(invoke, 'industry_corpus_review',
                    '逐窗抽取可独立阅读的富段落。返回 JSON {records:[{window_index,quote,chapters,subtopics,entities,companies}]}。'
                    'quote须连续逐字摘录，保留期间与限定条件。章节按所附目录。', dict(
                        windows=[w['quote'] for w in batch], scope=scope,
                        outline={ch: s['title'] for ch, s in INDUSTRY_CHAPTER_SPECS.items()}), emit)
                facts = result.get('records', [])
                for j, window in enumerate(batch):
                    matched = [f for f in facts if isinstance(f, dict) and f.get('window_index') == j
                               and isinstance(f.get('quote'), str) and f['quote'].strip() and f['quote'] in window['quote']] if isinstance(facts, list) else []
                    if matched:
                        extracted[window['original_offset']] = matched
            for window in windows:
                for fact in extracted.get(window['original_offset'], [{}]):
                    row = _record(source, scope, tier, window, fact)
                    records[row['evidence_id']] = row
        store.sources[sid] = dict(fingerprint=fingerprint, tier=tier, tier_version=_TIER_VERSION, records=list(records.values()),
                                  target_chapters=sorted(requested.union(covered or []) if expand else requested),
                                  remaining_windows=remaining)
        counts['new_records'] += len(records) - prior_count
    counts['total_records'] = len(store.records)
    return dict(store=store, stats=counts, **counts)
