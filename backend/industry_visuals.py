"""Optional chapter visuals derived only from admitted industry evidence."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re

from industry_analysis import market_table, observed_business
from industry_briefing import route_comparison
from industry_chart_renderer import (
    render_horizontal_bar_chart,
    render_industry_chain_diagram,
    render_market_trend_chart,
    render_timeline_diagram,
)
from industry_fact_contracts import (
    chapter_admitted,
    company_revenue_recognition,
    has_internal_prompt_leakage,
    normalize_pdf_spacing,
    sanitize_internal_leakage,
    statement_markdown,
)

MARKER = '<!-- optional-visual -->'
YEAR = r'(?:19|20)\d{2}'
MONTH = rf'(?<!\d)({YEAR})\s*年\s*(0?[1-9]|1[0-2])\s*月'
DATE = rf'(?<!\d){YEAR}\s*年(?:\s*(?:0?[1-9]|1[0-2])\s*月(?:\s*\d{{1,2}}\s*日)?)?'
MARKET_HEADERS = ('期间与数值性质', '来源列示值')
OBSERVATION_ROLES = {'opinion', 'commentary', 'policy_commentary', 'performance_claim',
                     'conditional_statement', 'recommendation'}
LAYERS = ('上游', '中游', '下游')
PLAYER = r'头部|腰部|初创|海外|本土|中小'
ROUTE_DETAIL = r'优势|劣势|成本|成熟度|特征|特点|侧重|适用|依赖|采用|需要|受限|部署|延迟|能耗|性能|精度'
CAPITAL = r'融资金额|融资规模|融资额|融资总额|融资事件(?:数量|数)|融资笔数|融资次数|融资数量'
MARKET = r'市场规模|产业规模|市场容量|市场收入|市场销售额'
GROWTH = r'增速|增长率|同比|环比|CAGR|复合增长率'
RISK = r'监管|合规|技术|供应链|竞争|需求|市场|盈利|现金流|融资|数据安全|知识产权|政策|人才|估值'


def _clean(value):
    return sanitize_internal_leakage(re.sub(r'\s+', ' ', str(value or ''))).strip()


def _compact(value):
    return re.sub(r'\s+', '', _clean(value)).lower()


def _statement(fact):
    return _clean(fact['fact_contract']['statement'])


def _refs(facts):
    return list(dict.fromkeys(f['evidence_id'] for f in facts))


def _has_table(body, headings=(), header_sets=()):
    if any(re.search(r'(?m)^###\s*' + re.escape(title), body) for title in headings):
        return True
    for row in re.finditer(r'(?m)^[ \t]*(\|[^\r\n]+)\r?\n[ \t]*\|[ :|\-]+\r?$', body):
        if any(all(word in row[1] for word in header) for header in header_sets):
            return True
    return False


def _metric(fact):
    ctx = fact.get('numeric_context') or {}
    if (fact.get('numeric_validation') or {}).get('passed') is True:
        return ctx
    return {}


def _group(fact, ctx, metric, *, specific_metric=None):
    geography = _compact(ctx.get('geography'))
    geography = {'我国': '中国', '中国内地': '中国大陆'}.get(geography, geography)
    unit = _compact(ctx.get('unit')).replace('％', '%')
    definition = _compact(ctx.get('definition'))
    # Strip only the observation period, never a base-year or methodology qualifier.
    period = re.fullmatch(rf'({YEAR})(?:年(?:度)?)?', _compact(ctx.get('period')))
    if period:
        if ctx.get('is_forecast') is True or fact['fact_contract'].get('value_nature') == 'forecast':
            definition = definition.removeprefix('预计')
        definition = re.sub(r'^' + period[1] + r'年(?:度)?(?:的)?'
                            r'(?!基期|基年|不变价|价格|固定价|基准)', '', definition)
    definition = definition.replace('我国', '中国')
    if specific_metric and definition.endswith(specific_metric):
        definition = definition[:-len(specific_metric)]
    boundary = fact['fact_contract'].get('sample_boundary')
    if not geography or not unit or not definition or boundary:
        return None
    # Keep the source definition alongside the normalized layer so finer
    # boundaries (for example service revenue versus sales) also stay separate.
    layers = re.findall(r'企业级|全口径|行业级|消费级|核心产业|相关产业',
                        definition + metric + _compact(_statement(fact)))
    return geography, ('、'.join(sorted(set(layers))), definition, metric), unit


def _number(fact, ctx):
    contract = fact['fact_contract']
    if (contract.get('comparator', ctx.get('comparator', '=')) not in {'=', None}
            or contract.get('source_role') in OBSERVATION_ROLES
            or contract.get('value_nature') == 'estimate'):
        return None
    value = re.sub(r'\s+', '', normalize_pdf_spacing(ctx.get('value', '')))
    if not re.fullmatch(r'\+?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?', value):
        return None
    try:
        amount = Decimal(value.replace(',', ''))
        if amount < 0 or amount >= Decimal('1e100'):
            return None
    except InvalidOperation:
        return None
    return amount, value


def _series(cards, metric_pattern, *, annual, pattern_for_label=None):
    groups = defaultdict(lambda: defaultdict(list))
    for fact in cards:
        ctx = _metric(fact)
        metric = _compact(ctx.get('metric'))
        if not re.search(metric_pattern, metric, re.I) or re.search(GROWTH, metric, re.I):
            continue
        period = _compact(ctx.get('period'))
        forecast = ctx.get('is_forecast') is True or fact['fact_contract'].get('value_nature') == 'forecast'
        if annual:
            match = re.fullmatch(rf'({YEAR})(?:年(?:度)?)?', period)
            if not match or re.search(r'上半年|下半年|季度|月度|年初至今|(?:19|20)\d{2}年\d{1,2}月',
                                      _compact(ctx.get('definition'))):
                continue
            label = match[1]
            key = _group(fact, ctx, metric)
        else:
            match = re.search(pattern_for_label, metric, re.I)
            if not match or not period or forecast:
                continue
            label = match[0].upper() if match[0].lower().startswith('cr') else match[0]
            family = '集中度' if label.startswith('CR') else '厂商份额'
            key = _group(fact, ctx, family, specific_metric=metric)
            if key:
                key += (period,)
        number = _number(fact, ctx)
        if key and number is not None and (annual or key[2] == '%' and number[0] <= 100):
            # Identical metric labels do not establish a common time series.
            meta = fact.get('source_metadata') or {}
            origin = ((meta.get('original_source_url') or fact.get('original_source_url') or fact.get('source_url'))
                      if annual else None)
            if annual and not origin:
                continue
            groups[key, origin][label].append((number, forecast, fact))

    # Disagreeing values for a year/label are unsuitable as a single plotted point.
    choices = []
    for (key, _origin), labels in groups.items():
        points = []
        for label, rows in sorted(labels.items()):
            if len({(number[0], forecast) for number, forecast, _ in rows}) == 1:
                number, forecast, fact = rows[0]
                points.append((label, number[1], forecast, fact))
        if len(points) >= (3 if annual else 2):
            choices.append((key, points))
    return max(choices, key=lambda choice: len(choice[1]), default=(None, []))


def _subtitle(key, scope, facts):
    geography, (layer, definition, _), unit, *period = key
    if layer and any(part not in definition for part in layer.split('、')):
        definition = f'{layer} · {definition}'
    fields = [f'地域：{geography}', f'统计口径：{definition}', f'单位：{unit}']
    if period:
        fields.append(f'期间：{period[0]}')
    if scope.get('as_of_date'):
        fields.append(f'资料截止日：{_clean(scope["as_of_date"])}')
    return '｜'.join(fields), '来源：' + ' '.join(_refs(facts))


def _chart(selection, kind, title, scope, field, label_key, renderer):
    key, points = selection
    if not points:
        return None
    points = points[:12 if field == 'bars' else 24]
    facts = [fact for _, _, _, fact in points]
    subtitle, sources = _subtitle(key, scope, facts)
    spec = {'title': title, 'subtitle': subtitle, 'sources': sources, field: [
        {label_key: label, 'value': value.replace(',', ''), 'display': value + key[2],
         'is_forecast': forecast, 'highlight': forecast} for label, value, forecast, _ in points
    ]}
    return kind, spec, facts, renderer


def _chain(cards, excluded_segments=()):
    from industry_fact_contracts import FUNCTIONAL_CHAIN
    from industry_rolling_engine import _chain_stage_detail

    # Prefer one complete functional taxonomy. Combining separate authors'
    # layer names can put the same activity in two different positions.
    for fact in cards:
        match = re.search(FUNCTIONAL_CHAIN, _statement(fact))
        if match and not any(str(term).casefold() in match[0].casefold() for term in excluded_segments if term):
            details = [match['foundation'], match['platform'], match['application']]
            return {layer: [(detail, fact)] for layer, detail in zip(LAYERS, details)}, [], dict.fromkeys(LAYERS, fact)

    stages = defaultdict(list)
    recognized = {}
    table = []
    for fact in cards:
        text = _statement(fact)
        for match in re.finditer(r'(上游|中游|下游)[\s：:]*([^。；;！？]{0,170}?)(?=上游|中游|下游|[。；;！？]|$)', text):
            label = match[1]
            recognized.setdefault(label, fact)
            detail = _chain_stage_detail(match[0], label).strip(' ，,、和及：:')
            if any(str(term).casefold() in detail.casefold() for term in excluded_segments if term):
                continue
            detail = re.split(r'[”」]的(?:三|四|多)级(?:架构|结构)|[，,](?=区别于|行业核心壁垒|整体具备)', detail, 1)[0]
            detail = re.sub(r'(?:高度集中|流量分化|极度分散)(?:的分层结构)?$', '', detail).strip(' ，,')
            if not detail or re.fullmatch(r'产业链|环节|企业|厂商', detail):
                continue
            if (re.match(r'^(?:及|和|与|到|至)?(?:的)?(?:问题|瓶颈|情况)', detail)
                    or re.search(r'尚不明确|未披露|待核验|未知|不详', detail)):
                continue
            if not any(part == detail for part, _ in stages[label]):
                stages[label].append((detail, fact))
            if re.search(r'价值分配|价值份额|毛利率|利润分配|价值量占比|代表(?:企业|厂商|公司|主体)|典型(?:企业|厂商|公司)', detail):
                table.append((label, text, fact))
    return stages, table, recognized


def _policies(cards):
    for fact in cards:
        text = _statement(fact)
        title = re.search(r'《([^》\n]+)》', text)
        if not title and fact['fact_contract'].get('source_role') == 'policy_primary':
            title = re.search(r'《([^》\n]+)》', _clean(fact.get('source_title')))
        date = re.search(DATE, text)
        issuer = re.search(r'[\u3400-\u9fff]{2,24}(?:部|委员会|办公厅|国务院|政府|管理局|办公室)(?=(?:联合)?(?:印发|发布|公布|制定))', text)
        if title and (date or issuer):
            # Only use publication/effective dates when the source assigns that role.
            dates = []
            for verb, label in (('发布|公布|印发', '发布'), ('施行|生效|实施', '施行')):
                match = re.search(rf'({DATE})(?:起|正式)?(?:{verb})|(?:{verb})(?:时间)?[：:\s]*({DATE})', text)
                if match:
                    dates.append(label + '：' + (match[1] or match[2]))
            yield title[1], '；'.join(dates) or '待核验', text, fact


def _policy_timeline(cards):
    """Use the publication dates of admitted primary policy documents."""
    from industry_claims import public_source_type
    events = {}
    for fact in cards:
        if fact['fact_contract'].get('source_role') != 'policy_primary' or public_source_type(
                fact.get('source_url')) not in {'government', 'regulatory'}:
            continue
        metadata = fact.get('source_metadata') or {}
        date = str(fact.get('published_date') or metadata.get('published_date') or '')
        title = _clean(fact.get('source_title')).split('_', 1)[0]
        if date and re.fullmatch(r'(?:19|20)\d{2}-\d{2}-\d{2}', date) and title:
            events.setdefault((date, title), fact)
    return [(date, title, events[date, title]) for date, title in sorted(events)]


def _events(cards):
    events = {}
    for fact in cards:
        text = _statement(fact)
        dates = {(int(m[1]), int(m[2])) for m in re.finditer(MONTH, text)}
        if (len(dates) != 1 or len(text) < 12
                or not re.search(r'发布|公布|推出|成立|上线|投产|落地|部署|启动|签署|获批|开工|通过|实施|施行|披露|完成|突破|融资|交付|上市|开放|举行', text)):
            continue
        year, month = next(iter(dates))
        excerpt = re.sub(MONTH + r'(?:\s*\d{1,2}\s*日)?', '', text, count=1).strip(' ，,：:')
        name = re.search(r'《([^》]+)》', excerpt)
        action = '施行' if re.search(r'施行|生效|实施', excerpt) else '发布'
        key = (year, month, (name[1], action) if name else (_compact(excerpt).strip('。'), ''))
        events.setdefault(key, (f'{year}年{month:02d}月', text, fact))
    return [events[key] for key in sorted(events)]


def _matrix(cards, pattern, *, distinct=False):
    seen = set()
    for fact in cards:
        text = _statement(fact)
        match = re.search(pattern, text)
        if not match:
            continue
        key = match[1] if distinct else (match[1], text.rstrip('。'))
        if key not in seen:
            seen.add(key)
            yield match[1], text, fact


def _opportunity_rows(cards):
    from industry_grounding import (
        bairong_aicc_billing, zhipu_interim_agent_delivery_cost,
    )
    for fact in cards:
        text = _statement(fact)
        if bairong_aicc_billing(fact.get('evidence_quote'), fact.get('source_url')):
            yield '百融智能按效果计费', text, fact
        elif observed_business(fact):
            label = '付费用户构成' if re.search(r'付费[^，。；]{0,12}用户占比', text) else '实际付费或回款信号'
            yield label, text, fact
        elif company_revenue_recognition(fact):
            yield '收入确认条件', text, fact
        elif (metric := _metric(fact)) and re.search(r'毛利率|净利率|单位(?:任务|服务)成本', metric['metric']):
            issuer = fact.get('company_name')
            period = metric.get('period')
            label = metric['metric']
            if issuer and period and metric.get('issuer_product_margin'):
                period_label = f'{period}全年' if re.fullmatch(r'20\d{2}', period) else period
                label = f'{issuer}{label}（{period_label}）'
            yield label, text, fact
        elif zhipu_interim_agent_delivery_cost(fact.get('evidence_quote') or '', fact.get('source_url')):
            yield '智谱开发与交付投入', text, fact


def _link_opportunity_sources(table, after, cards, selected_ids):
    linked_bullets = set()
    for fact in cards:
        eid, url = fact['evidence_id'], fact.get('source_url')
        cell = f'| [{eid}] |'
        if eid not in selected_ids or not url or cell not in table:
            continue
        table = table.replace(cell, f'| [{eid}]({url.replace("|", "%7C")}) |', 1)
        statement = fact['fact_contract']['statement']
        markup = statement_markdown(statement)
        if '|' not in statement and markup == statement_markdown(_statement(fact)):
            linked_bullets.add(f'- {markup} [{eid}]({url})')
    section = re.match(r'(?ms)^### 关键依据\n\n(.*?)(?=^### |\Z)', after)
    if not section:
        return table, after
    paragraphs = section[1].strip().split('\n\n')
    remaining = [paragraph for paragraph in paragraphs if paragraph not in linked_bullets]
    if len(remaining) == len(paragraphs):
        return table, after
    heading = '### 关键依据\n\n' + '\n\n'.join(remaining) + '\n\n' if any(remaining) else ''
    return table, heading + after[section.end():]


def _routes(cards):
    route = (r'端侧|边缘侧|云端|混合部署|本地部署|端到端|模块化|自研|开源|闭源'
             r'|[\w-]{2,18}(?:技术路线|路线|架构|方案)')
    for fact in cards:
        for clause in re.split(r'[；;。]|[，,](?=(?:端侧|边缘侧|云端|混合部署|本地部署))', _statement(fact)):
            match = re.search(route, clause)
            if match and re.search(ROUTE_DETAIL, clause[match.end():]):
                yield match[0], clause, fact


def _capital_rows(cards, chapter, body=''):
    from industry_fact_contracts import completed_capital_event

    visible_text = re.sub(r'\s+', '', body)
    for fact in cards:
        text = _statement(fact)
        ctx = _metric(fact)
        metric = ctx.get('metric') or ''
        indicators = r'融资|募资|募投|估值' if chapter == 8 else r'市盈率|市销率|市值|换手率|成交额'
        if re.search(indicators, metric):
            yield _clean(ctx['metric']), text, fact
        elif (chapter == 8 and fact.get('claim_type') != 'source_excerpt'
              and re.sub(r'\s+', '', text.rstrip('。')) not in visible_text):
            quote = fact.get('evidence_quote') or text
            received = re.search(
                r'(?:近日|20\d{2}年(?:\d{1,2}月)?|已(?:经)?)\s*获得[^。；，]{0,18}(?:融资|融資)', quote)
            financing = re.search(r'(?:融资|融資|募资|募資)', quote)
            if financing and (completed_capital_event(quote) or received) and re.search(
                    DATE + r'|\d+(?:\.\d+)?\s*(?:万|亿)|(?:天使|种子|Pre-[A-Z]|[A-D])轮', text, re.I):
                yield '融资事件', text, fact


def enrich_chapter_visuals(chapter_index: int, body: str, package: dict, save_asset=None,
                           scope: dict | None = None) -> tuple[str, dict]:
    """Append optional visuals without rewriting the reader's audited prose."""
    index = chapter_index
    receipt = {'chapter': index, 'status': 'skipped', 'visuals': []}

    def record(kind, status, reason, facts=(), asset_key=None):
        receipt['visuals'].append({'type': kind, 'status': status, 'reason': reason,
                                   'asset_key': asset_key, 'evidence_ids': _refs(facts)})

    scope = {**(package.get('industry_scope') or {}), **(scope or {})}
    if not 2 <= index <= 13 or MARKER in body or not body.strip():
        record('chapter', 'skipped', 'already_present' if MARKER in body else 'out_of_scope')
        return body, receipt
    if (index in {8, 9} and scope.get('capital_market') == 'none'
            or index == 12 and not scope.get('named_companies')):
        record('chapter', 'skipped', 'out_of_scope')
        return body, receipt

    cards = [f for f in package.get('facts', [])
             if f.get('fact_contract', {}).get('statement') and chapter_admitted(f, index)
             and re.fullmatch(r'E-[A-Z0-9-]{6,}', str(f.get('evidence_id') or ''), re.I)]
    blocks = []

    def table(title, headers, rows, *, duplicate=False, distinct=False):
        if duplicate:
            record('table', 'skipped', 'equivalent_table_present')
            return
        unique = {}
        for *values, fact in rows:
            key = values[0] if distinct else tuple(values)
            unique.setdefault(key, (values, fact))
        selected = list(unique.values())[:10]
        if len(selected) < 2:
            record('table', 'fallback_to_text', 'insufficient_evidence')
            return
        lines = [f'### {title}', '', '| ' + ' | '.join((*headers, '来源编号')) + ' |',
                 '| ' + ' | '.join(['---'] * (len(headers) + 1)) + ' |']
        for values, fact in selected:
            # Unescaped pipes in source text would create new Markdown cells.
            cells = [statement_markdown(_clean(value).replace('|', '｜')) for value in values]
            lines.append('| ' + ' | '.join([*cells, f'[{fact["evidence_id"]}]']) + ' |')
        blocks.append('\n'.join(lines))
        record('table', 'rendered', 'admitted_evidence', [fact for _, fact in selected])

    def image(plan):
        if not plan:
            return False
        kind, spec, facts, render = plan
        if save_asset is None:
            record(kind, 'fallback_to_text', 'asset_store_unavailable', facts)
            return False
        try:
            data = render(spec)
            if not data or not data.startswith(b'\x89PNG\r\n\x1a\n'):
                record(kind, 'fallback_to_text', 'render_failed', facts)
                return False
            key = save_asset(kind, data)
            if not isinstance(key, str) or not key or re.search(r'[\s\[\]()<>\\]', key) or has_internal_prompt_leakage(key):
                raise ValueError('Unusable asset key')
        except Exception:
            record(kind, 'fallback_to_text', 'render_or_asset_save_failed', facts)
            return False
        caption = spec['title']
        if spec.get('subtitle'):
            caption += '（' + spec['subtitle'] + '）'
        caption = caption.translate(str.maketrans({'[': '［', ']': '］', '#': '＃'}))
        refs = ' '.join(f'[{eid}]' for eid in _refs(facts))
        blocks.append(f'![{caption}]({key})\n\n图表来源：{refs}')
        record(kind, 'rendered', 'admitted_evidence', facts, key)
        return True

    if index == 2:
        excluded_segments = scope.get('excluded_segments') or ()
        stages, rows, recognized = _chain(cards, excluded_segments)
        if all(layer in recognized for layer in LAYERS) and sum(bool(stages[layer]) for layer in LAYERS) >= 2:
            from industry_corpus import company_mentions
            from industry_rolling_engine import _chain_samples

            shown = {layer: stages[layer][:2] for layer in LAYERS}
            facts = [fact for layer in LAYERS for _, fact in shown[layer]]
            # A stage explicitly named without details still needs its own source.
            facts += [recognized[layer] for layer in LAYERS if not shown[layer]]
            sample_rows = []
            for fact in cards:
                quote = _statement(fact)
                if any(str(term).casefold() in quote.casefold() for term in excluded_segments if term):
                    continue
                names, _ = company_mentions(quote, scope.get('named_companies') or ())
                if names:
                    sample_rows.append({**fact, 'quote': quote, 'companies': names})
            examples, used_names = {}, []
            all_facts = {f['evidence_id']: f for f in cards}
            from industry_fact_contracts import company_chain_role
            for layer in ('中游', '上游', '下游'):
                layer_details = [text for text, _ in shown[layer]]
                anchored_samples = [f for f in cards if company_chain_role(f) == layer and f['company_name'] not in used_names]
                names, sample_ids = _chain_samples(layer, layer_details, {}, sample_rows, used_names)
                if anchored_samples and not names:
                    company = anchored_samples[0]
                    names, sample_ids = [company['company_name']], [company['evidence_id']]
                examples[layer] = names
                used_names.extend(names)
                facts.extend(all_facts[eid] for eid in sample_ids)
            subtitle = '含代表企业样本，适用范围见来源' if used_names else '环节按来源列示'
            spec = {'title': '产业链分工图', 'subtitle': subtitle,
                    'stages': [{'label': layer, 'detail': '；'.join(text for text, _ in shown[layer]),
                                **({'samples': examples[layer]} if used_names else {})}
                               for layer in LAYERS]}
            if image(('industry_chain', spec, facts, render_industry_chain_diagram)):
                # The fallback table is redundant when the same original
                # taxonomy already appears in the generated figure.
                equivalent = (r'(?m)^### 产业分工示意\n\n\| 上游 \| 中游 \| 下游 \|\n'
                              r'\| --- \| --- \| --- \|\n[^\n]+\n\n分层口径见原始研究。 \[('
                              + '|'.join(re.escape(eid) for eid in _refs(facts)) + r')\]\([^\n]+\)\n*')
                body = re.sub(equivalent, '', body, count=1)
        else:
            record('industry_chain', 'fallback_to_text', 'insufficient_chain_layers')
        table('产业链环节对照表', ('产业环节', '价值分配与代表主体'), rows, distinct=True, duplicate=_has_table(
            body, ('产业分工示意', '产业链环节对照'), (LAYERS, ('环节', '毛利率'), ('环节', '代表企业'),
                                                               ('环节', '价值分配'), ('环节', '代表主体'))))
    elif index == 3:
        events = _policy_timeline(cards)[:8]
        if len({title for _, title, _ in events}) >= 2:
            spec = {'title': '重点政策发布时间线', 'events': [{'date': f'{date[:4]}年{date[5:7]}月',
                    'event': f'{date[8:10]}日发布 {title}'}
                    for date, title, _ in events]}
            image(('policy_timeline', spec, [fact for _, _, fact in events], render_timeline_diagram))
        else:
            record('policy_timeline', 'fallback_to_text', 'insufficient_primary_policy_dates')
        table('近期核心政策摘录表', ('政策名称', '发布或施行时间', '核心导向或要求'),
              _policies(cards), distinct=True,
              duplicate=_has_table(body, ('近期核心政策摘录',), (('政策名称', '时间'),)))
    elif index == 4:
        plotted = image(_chart(_series(cards, MARKET, annual=True), 'market_trend', '年度市场规模趋势',
                               scope, 'points', 'year', render_market_trend_chart))
        if not plotted:
            if not receipt['visuals']:
                record('market_trend', 'fallback_to_text', 'insufficient_comparable_annual_points')
            if _has_table(body, ('市场规模与口径对照',), (MARKET_HEADERS,)):
                record('table', 'skipped', 'equivalent_table_present')
            else:
                selected = {}
                for fact in cards:
                    ctx = _metric(fact)
                    if ctx and re.search(MARKET + '|' + GROWTH, _compact(ctx.get('metric')), re.I):
                        key = tuple(_compact(ctx.get(name)) for name in
                                    ('metric', 'period', 'value', 'unit', 'geography', 'definition'))
                        selected.setdefault(key, fact)
                facts = list(selected.values())[:10]
                if len(facts) >= 2:
                    comparison, refs = market_table(facts, scope.get('as_of_date'))
                    blocks.append('### 市场规模与口径对照表\n\n' + comparison)
                    record('table', 'rendered', 'admitted_evidence', [f for f in facts if f['evidence_id'] in refs])
                else:
                    record('table', 'fallback_to_text', 'insufficient_evidence')
    elif index == 5:
        events = _events(cards)[:10]
        if len(events) < 3:
            record('timeline', 'fallback_to_text', 'insufficient_dated_events')
        else:
            spec = {'title': '行业关键里程碑', 'events': [{'date': date, 'event': text}
                    for date, text, _ in events]}
            if not image(('timeline', spec, [f for _, _, f in events], render_timeline_diagram)):
                table('行业里程碑时间轴表', ('时间', '里程碑事件'), events,
                      duplicate=_has_table(body, ('行业里程碑时间轴',), (('时间', '事件'),)))
    elif index == 6:
        selection = _series(cards, r'cr[1-9]\d*|市场份额|市场占有率|市占率', annual=False,
                            pattern_for_label=r'cr[1-9]\d*|[\w·-]{2,30}(?=(?:市场份额|市场占有率|市占率)$)')
        if not selection[1]:
            record('competition_bar', 'fallback_to_text', 'insufficient_comparable_share_metrics')
        image(_chart(selection, 'competition_bar', '竞争格局指标对比', scope, 'bars', 'label', render_horizontal_bar_chart))
        table('玩家分层表', ('玩家分层', '竞争观察'),
              _matrix(cards, rf'({PLAYER})(?=企业|玩家|厂商|公司|梯队|团队|品牌|机构|：|:)'),
              distinct=True, duplicate=_has_table(body, ('玩家分层', '竞争玩家分层'),
                                                 (('玩家分层',), ('梯队', '玩家'), ('层级', '企业'))))
    elif index == 7:
        existing = _has_table(body, ('部署路线与优化目标', '技术路线对照表', '技术对照速览'),
                              (('部署位置', '侧重点'), ('路线', '特征'), ('路线', '优势'),
                               ('路线', '成熟度'), ('路线', '成本')))
        comparison, refs = route_comparison(cards)
        if comparison and not existing:
            blocks.append(comparison)
            record('table', 'rendered', 'admitted_evidence', [f for f in cards if f['evidence_id'] in refs])
        else:
            table('技术路线对照表', ('技术路线', '特征与条件'), _routes(cards), distinct=True, duplicate=existing)
    elif index == 8:
        selection = _series(cards, CAPITAL, annual=True)
        if not image(_chart(selection, 'financing_bar', '年度融资指标对比', scope, 'bars', 'label',
                            render_horizontal_bar_chart)):
            if not selection[1]:
                record('financing_bar', 'fallback_to_text', 'insufficient_comparable_annual_points')
            table('融资与估值观察表', ('事件或指标', '材料列示'), _capital_rows(cards, index, body),
                  duplicate=_has_table(body, ('融资与估值观察',), (('融资', '来源'), ('估值', '来源'))))
    elif index == 9:
        table('二级市场估值与交易指标', ('市场指标', '材料列示'), _capital_rows(cards, index),
              duplicate=_has_table(body, ('二级市场估值与交易指标',), (('估值', '来源'),)))
    elif index == 10:
        table('机会筛选矩阵', ('筛选维度', '已披露的业务信号'), _opportunity_rows(cards),
              distinct=True, duplicate=_has_table(body, ('机会筛选矩阵',), (('筛选维度', '业务信号'),)))
    elif index == 11:
        table('情景与触发条件对照表', ('情景或条件', '来源陈述'),
              _matrix(cards, r'(基准情景|乐观情景|悲观情景|保守情景|加速情景|触发条件|情景假设|前提条件|只有|一旦|若|如果)'),
              duplicate=_has_table(body, ('情景与触发条件对照',), (MARKET_HEADERS, ('情景', '触发条件'))))
    elif index == 12:
        groups = defaultdict(dict)
        for fact in cards:
            ctx = _metric(fact)
            names = [name for name in scope['named_companies'] if name and name in _statement(fact)]
            comparison_scope = tuple(_compact(ctx.get(field)) for field in
                                     ('metric', 'period', 'unit', 'geography', 'definition'))
            if len(names) != 1 or not all(comparison_scope) or ctx.get('is_forecast') is not False:
                continue
            groups[comparison_scope].setdefault(names[0], (names[0], _statement(fact), fact))
        selected = max(groups.values(), key=len, default={})
        table('指定企业指标对照表', ('企业', '同期间指标与来源陈述'), selected.values(),
              duplicate=_has_table(body, ('指定企业指标对照', '可比企业'), (('企业', '指标'),)))
    elif index == 13:
        table('风险分类矩阵', ('风险维度', '来源陈述'),
              _matrix(cards, rf'({RISK})(?=(?:与[^，。；]{{1,8}})?风险|不确定性|约束|压力|短缺|监管|瓶颈)'),
              distinct=True, duplicate=_has_table(body, ('风险分类矩阵',), (('风险', '来源'), ('风险', '说明'))))

    if not blocks:
        if any(item['status'] == 'fallback_to_text' for item in receipt['visuals']):
            receipt['status'] = 'fallback_to_text'
        return body, receipt
    boundary = re.search(r'(?m)^###\s*(?:关键依据|材料覆盖与研究缺口)\s*$', body)
    position = boundary.start() if boundary else len(body)
    before, after = body[:position].rstrip(), body[position:].lstrip('\r\n')
    if index == 10:
        blocks[-1], after = _link_opportunity_sources(blocks[-1], after, cards, receipt['visuals'][-1]['evidence_ids'])
    block = MARKER + '\n\n' + '\n\n'.join(blocks)
    if has_internal_prompt_leakage(block):
        receipt['visuals'].clear()
        record('chapter', 'fallback_to_text', 'unsafe_visual_content')
        receipt['status'] = 'fallback_to_text'
        return body, receipt
    receipt['status'] = 'rendered'
    return before + '\n\n' + block + ('\n\n' + after if after else ''), receipt
