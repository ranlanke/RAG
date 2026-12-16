"""Industry source boundaries and reader-safe passages; no external requests."""
import re
from urllib.parse import quote as quote_url_text
from datetime import date


def sample_boundary(fact, source_text=''):
    text = ' '.join(str(fact.get(k) or '') for k in ('source_title', 'evidence_quote', 'fact'))
    context = fact.get('numeric_context') or {}
    if listed_agent_price_observation(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '具名港股证券价格样本，限指定交易日、原发售价和对应证券'
    if listed_placing_observation(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '具名发行人的配售样本，限公告所列配售交易及比较基准'
    if deepzero_listing_float(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '深演智能的上市配发样本，限公告所列H股和发售状态'
    if issuer_lockup_terms(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '具名发行人的上市禁售安排，限具体持有人和股份'
    if low_price_delivery_observation(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '艾瑞未列企业和项目名称的调研观察，不能外推发生率'
    if cdc_agent_upgrade_stage(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '贵州疾控便民服务智能体升级的单个采购案例'
    if public_tender_notice_stage(fact.get('evidence_quote') or '', fact.get('source_url'), fact.get('source_title')):
        return '项目级公开招标公告，仅覆盖所列项目及公告阶段'
    if context.get('agent_collaboration_survey') and agent_collaboration_survey(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '阿里云开发者沙龙问卷样本，自报问题，不代表实测故障率或行业整体'
    if tencent_workbuddy_compute(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '腾讯集团合并经营现金流披露，列有多种预付款用途，未拆分WorkBuddy金额'
    if finance_agent_tender_watch(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '金融智能体公开招标公告不完全统计，未计入非公开采购'
    if cio_deployment_survey(fact.get('evidence_quote') or '', fact.get('source_url')):
        return 'IDC受联想委托的国内政企决策者调查；公开节选未列该题有效答题人数'
    if shuyan_customer_renewals(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '数衍科技的公司续约口径；未披露各期纳入计算的客户数量'
    if reported_acquisition_valuation(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '具名收购案例的基准日评估值，仅适用于所列标的与评估口径'
    if openclaw_deployment_sample(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '增长黑盒与网易智企的100家B端受访企业，指标为OpenClaw采用阶段自报值'
    if context.get('raas_project_sample') and raas_project_sample(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '艾瑞咨询项目样本，后图未披露项目样本量'
    if context.get('diki_domestic_agent_count') and diki_domestic_agent_count(fact.get('evidence_quote') or '', fact.get('source_url')):
        return 'H-Tech Data标为中国的AI Agent投融资事件不完全统计，赛道含硬件等类型'
    if diki_agent_cluster(fact.get('evidence_quote') or '', fact.get('source_url')):
        return 'DIKI列示的国内产业聚集地，仅为来源样本观察'
    if context.get('financing_sample') and financing_sample_share(fact.get('evidence_quote') or '', fact.get('source_url')):
        return '来源采用中国上半年超亿元AI应用融资事件样本'
    if context.get('metric') == '访问量' and (size := str(context.get('sample_size') or '')).isdigit():
        if re.search(rf'(?<!\d){size}款[^，。；]{{2,45}}(?:平台|产品)纳入统计', text):
            return f'来源纳入{size}款产品的访问样本'
    quote = str(fact.get('evidence_quote') or fact.get('fact') or '')
    if re.match(r'^(?:近日[，,])?[^，。；\n]{2,60}(?:有限公司|股份公司|有限责任公司)'
                r'[^，。；\n]{0,12}完成[^。；\n]{0,30}(?:融资|融資)', quote.strip()):
        return '单一企业融资披露，仅适用于所列交易'
    if fact.get('evidence_scope') == 'representative_company':
        return str(fact.get('sample_boundary_reason') or '企业样本')
    if re.search(r'代表性(?:上市)?(?:企业|公司)|(?:上市企业|上市公司|企业)样本|样本(?:企业|公司)|部分上市(?:企业|公司)|selected companies', text, re.I):
        return '代表企业样本，来源所称平均值仅限该样本，不能外推行业整体'
    if re.search(r'受访.{0,12}(?:企业|公司)|企业.{0,8}调查样本', text):
        return '受访企业调查样本，不能当作行业总体或已实现营收统计'
    if fact.get('source_type') == 'filing' or re.search(r'(?:公司|股份|集团).{0,30}(?:年度报告|年报|招股书)', str(fact.get('source_title') or '')):
        return '企业披露样本'
    if fact.get('claim_type') == 'vendor_benchmark':
        return '供应商自述测试样本，测试方法及独立性待核验'
    if idc_xwork_observation(quote, fact.get('source_url')):
        return 'IDC通用Agent仿真测试样本，仅适用于受测产品与任务'
    if fact.get('claim_type') == 'benchmark_sample':
        return '技术测试样本，仅适用于对应测试条件，不能外推行业整体'
    if (fact.get('fact_contract') or {}).get('sample_boundary'):
        return fact['fact_contract']['sample_boundary']
    # A sentence can omit a population declared earlier in its document. Only
    # inherit context from the exact located body, never from an unbound page.
    from industry_passages import source_prefix
    prefix = source_prefix(fact, source_text)
    locator = (fact.get('provenance') or {}).get('locator') or {}
    bound = bool(prefix)
    if not bound and source_text and locator.get('status') == 'verified' and locator.get('start') == 0:
        import hashlib
        bound = (source_text[:locator.get('end', 0)] == locator.get('quote')
                 and hashlib.sha256(source_text.encode()).hexdigest() == locator.get('body_sha256'))
    if bound:
        header = re.sub(r'\s+', '', source_text[:2400])
        local = re.sub(r'\s+', '', prefix)
        sample = r'(?:本文|本报告|本研究|本次分析)[^。！？]{0,220}(?:作为分析样本|作为研究样本|选取[^。！？]{0,60}(?:企业|公司)[^。！？]{0,40}样本|分析样本[^。！？]{0,30}家(?:企业|公司))'
        if re.search(sample, header) or re.search(sample, local):
            return '研究选定企业样本，财务与经营比较仅适用于该样本，不能外推行业整体'
    title = str(fact.get('source_title') or '')
    # A named-company comparison remains a sample even when its individual
    # sentence is written as generic methodological advice.
    pair = re.search(r'^([^，,：:？?]{2,24}?)(?:和|与|\s+vs\.?\s+)([^，,：:？?]{2,24})[，,：:].{0,12}(?:谁|哪家|对比|比较)', title, re.I)
    if pair and not any(re.search(r'行业|产业|市场|技术|路线|算法|架构|政策|成本|云端|端侧|边缘|开源|闭源|硬件|软件|订阅', part) for part in pair.groups()):
        return '具名企业比较样本，不能作为行业整体评分依据'
    # The subject of this passage matters more than an industry collection's
    # title. Keep generic statements about firms and aggregate statistics usable.
    quote = re.sub(r'\s+', ' ', str(fact.get('evidence_quote') or fact.get('fact') or ''))
    # Rankings in a report/industry collection can still describe one company.
    # Resolve the subject in the passage, including after a cited report title.
    if (re.search(r'(?:彰显|展现|凸显).{0,8}(?:其|公司|企业).{0,30}(?:实力|领先|优势|地位)', quote)
            or re.search(r'(?:唯一上榜的|唯一入选的).{0,12}(?:央企|企业|公司|厂商)', quote)
            or re.search(r'(?:^|[，,。；;])\s*(?!行业|产业|市场|研究|报告)[\u4e00-\u9fffA-Za-z0-9]{2,30}'
                         r'在(?:此|该|上述|这)[^。；;]{0,30}(?:位列|排名|上榜)', quote)):
        return '企业排名或宣传样本，不能外推行业整体'
    if (re.search(r'[\u4e00-\u9fffA-Za-z]{2,40}(?:股份有限公司|有限责任公司|有限公司|股份公司|集团)(?:则|在|已|将|拥有|提供|推出|位居|收入|业务|产品|面临|采用|实现)', quote)
            or re.search(r'旗下|本公司|我司|自家|成立以来.{0,40}(?:公司|科技创新|品牌|发展)', quote)):
        return '企业经营或产品宣传样本，不能外推行业整体'
    if re.search(r'(?:^|[，,。；;：:])\s*(?:本公司|该公司|公司|两家公司|两家企业|某公司|某企业)(?:的|在|已|将|拥有|体量|收入|业务|产品|面临|采用|提供|实现)', quote):
        return '特定企业经营观察，仅作为样本，不外推行业整体'
    named = re.match(r'^([A-Za-z][A-Za-z0-9.+-]{1,30})(?:因|已|在|宣布|推出|暂停|计划|发布)', quote)
    if named and named[1].upper() not in {'AI', 'GPU', 'CPU', 'API', 'SAAS', 'MOE', 'FDE'}:
        return '具名产品或企业个案，仅作为样本，不外推行业整体'
    actor = re.search(r'(?:^|[，,。；;：:])\s*([\u4e00-\u9fffA-Za-z0-9]{2,24})(?:宣布|推出|暂停|入选|荣获)', quote)
    if actor and not re.search(r'行业|产业|市场|人工智能|机器人|国家|国务院|政府|委员会|部门|研究院|报告|办法|条例|指南', actor[1]):
        return '具名主体行为样本，不能外推行业整体'
    if re.search(r'^(?:[一二三四五]是)?其(?:过往|自研|产品|营收|利润|年报|模型|业务)|(?:一家|某家|该家).{0,15}(?:企业|公司|厂商)', quote):
        return '特定主体或匿名企业观察，仅作为样本，不外推行业整体'
    return ''


def growth_definition(quote, metric, value, unit):
    """Resolve a growth referent only from an adjacent, explicit measured noun.

    This does not attach a total's rate to a later sub-metric, cross a sentence,
    or supply an industry/geography/year absent from the original passage.
    """
    if not re.search(r'同比|环比|增速|增长率|增幅', str(metric)) or unit not in {'%', '％'}:
        return ''
    from industry_research import NUMBER_PATTERN, number_key
    text = re.sub(r'\s+', '', str(quote))
    anchor = re.sub(r'\s+', '', str(metric))
    expected = number_key(str(value) + unit)
    for match in re.finditer(re.escape(anchor), text):
        number = re.search(NUMBER_PATTERN, text[match.end():])
        if not number or number.start() > 12 or number_key(number[0]) != expected:
            continue
        prefix = re.split(r'[。！？；;]', text[:match.start()])[-1]
        amounts = list(re.finditer(NUMBER_PATTERN, prefix))
        if not amounts:
            continue
        previous = amounts[-1]
        if not re.fullmatch(r'[，,]?', prefix[previous.end():]):
            continue
        subject = re.search(r'([^，,：:]{2,100}?(?:核心产业规模|产业规模|市场规模|行业规模|营业收入|营收|收入|利润|总量|推理量|训练量|出货量|销量|产量|产值|企业数量|企业数))'
                            r'(?:已|为|达到|达|突破|超过|超|逾|累计|实现|约)*$', prefix[:previous.start()])
        if subject:
            # A definition names the measure, not the adjacent amount or year.
            return re.sub(r'20\d{2}年?', '', subject[1]) + anchor
    return ''


def display_text(text):
    """Reader normalization only; stored quotes, SHA256 and offsets stay intact."""
    return re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])', '', str(text or ''))


def display_source_title(title, limit=80):
    import html
    # Strip page markup before it is escaped into a Markdown link label.
    # Keep the stored title unchanged for audit and source matching.
    title = re.sub(r'<[^>]+>', ' ', html.unescape(str(title or '')))
    title = re.sub(r'\s+', ' ', display_text(title)).strip()
    if re.search(r'全产业链梳理\s*[:：]', title) and len(re.findall(r'[、,，]', title)) >= 4:
        title = re.split(r'[:：]', title, maxsplit=1)[0].strip()
    if len(title) > limit:
        prefix = title[:limit-1]
        cut = max(prefix.rfind('；'), prefix.rfind('。'), prefix.rfind(' - '))
        title = (prefix[:cut] if cut >= limit//2 else prefix).rstrip(' ，、:：（([') + '…'
    return title or '保存来源'


def resolved_source_title(fact, body=''):
    """Repair a broken display label from a bound first-page title, not a citation."""
    title = str(fact.get('source_title') or '')
    if not re.match(r'^\s*\d+[.、]\s*[^《]{0,8}[》」]', title):
        return title
    from industry_passages import source_prefix
    if not source_prefix(fact, body):
        return title
    header = body[:1800].split('相关研究报告', 1)[0]
    match = re.search(r'作\s*者[：:]\s*\S+\s+([^\n]{4,80}?)\s+邮\s*箱[：:]', header)
    if match:
        return display_text(match[1]).strip()
    for line in header.splitlines():
        candidate = re.sub(r'^#+\s*', '', line).strip()
        if (4 <= len(candidate) <= 70 and re.search(r'(?:研究报告|状况分析|发展白皮书)$', candidate)
                and not re.search(r'作者|邮箱|来源|https?://|相关研究', candidate)):
            return display_text(candidate)
    return title


def source_markdown_link(title, url):
    import html
    label = html.escape(display_source_title(title), quote=False).replace('[', '［').replace(']', '］').replace('|', '/')
    url = str(url or '')
    if re.fullmatch(r'https?://[^\s<>]+', url):
        return '[' + label + '](' + url.replace('(', '%28').replace(')', '%29') + ')'
    return label


def complete_excerpt(text, limit=360):
    """Choose complete sentences; never turn a clipped tail into a new quotation."""
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', str(text or ''))
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if (not line or line.startswith(('#', 'http', '|', 'Posted by', '作者', '来源：', '责任编辑', 'Image:', '[Image'))
                or re.search(r'avatar|image_urls|research_questions_status|information_gaps|named_companies', line, re.I)):
            continue
        lines.append(line)
    sentences = re.findall(r'[^。！？；;\n]+[。！？；;]', '\n'.join(lines))
    result = ''
    for sentence in sentences:
        sentence = sentence.strip()
        if len(sentence) < 12 or len(sentence) > limit:
            continue
        if len(result + sentence) > limit:
            break
        result += sentence
    return result


ISC_AGENT_DEVELOPMENT_REPORT = 'https://13115299.s21i.faiusr.com/61/1/ABUIABA9GAAgqdGmzAYonLbRkQQ.pdf'


def verified_publisher(url, fallback):
    if str(url or '').split('#', 1)[0] == ISC_AGENT_DEVELOPMENT_REPORT:
        return '中国互联网协会'  # Printed PDF cover identifies the report's publisher.
    return fallback


def source_metadata(source):
    """Keep publication distinct from statistical period; no current-year default."""
    meta = source.source_metadata or {}
    published = str(meta.get('published_date') or meta.get('published_at') or meta.get('publication_date') or meta.get('date') or '')
    match = re.match(r'(20\d{2})[年/-](\d{1,2})[月/-](\d{1,2})', published)
    if not match:
        # Only an explicitly labelled publication date near the page header.
        match = re.search(r'(?:发布时间|发布日期|发布于|Posted by[^\n]*?)\s*[：:]?\s*(20\d{2})[年/-](\d{1,2})[月/-](\d{1,2})', str(source.content or '')[:900])
    if not match:
        # A timestamp joined to a source/byline is page metadata, unlike a
        # year embedded in a statistical sentence. Keep this header-only.
        match = re.search(r'(?m)^\s*(20\d{2})[年/-](\d{1,2})[月/-](\d{1,2})日?\s+\d{1,2}:\d{2}[^\n]{0,40}(?:来源|作者)', str(source.content or '')[:900])
    if not match:
        header = str(source.content or '')[:900]
        match = re.search(r'(?:来源|作者|Source|By)\s*[：:]\s*[^\n]{1,80}\n\s*(20\d{2})[年/-](\d{1,2})[月/-](\d{1,2})日?\s*(?:\n|$)', header, re.I)
    published = ''
    if match:
        try:
            published = date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    from urllib.parse import urlsplit
    publisher = verified_publisher(source.url, meta.get('publisher') or meta.get('author') or '')
    return {'source_type': source.source_type, 'provider': meta.get('provider') or meta.get('platform') or urlsplit(str(source.url or '')).hostname or '',
            'publisher': publisher, 'published_date': published,
            'original_source_url': meta.get('original_source_url') or '', 'original_publisher': meta.get('original_publisher') or '',
            'date': published, 'source_object_key': getattr(source, 'object_key', '') or ''}


def compound_market_numbers(quote):
    """Bind explicit base, target and growth figures within a single market projection."""
    from industry_research import NUMBER_PATTERN
    text = re.sub(r'\s+', '', str(quote or ''))
    subject = r'(?P<subject>(?P<region>中国大陆|中国|我国|全国|全球|美国|欧洲|欧盟)[\u4e00-\u9fffA-Za-z0-9·]{1,45}?市场)'
    amount = rf'(?:{NUMBER_PATTERN})(?<=元)'
    percent = rf'(?:{NUMBER_PATTERN})(?<=[%％])'
    base = rf'(?P<base>{amount})'
    target = rf'(?P<target>{amount})'
    start = r'(?P<start>20\d{2})'
    end = r'(?P<end>20\d{2})'
    rate = rf'(?P<rate_metric>复合(?:年)?增长率|CAGR)(?:[（(]CAGR[）)])?(?:高达|达到|达|为)(?P<rate>{percent})'
    rise = r'(?:增长|增加|上升|提高)(?:至|到)'
    interval = rf'{start}年?[-—–至到]{end}年'
    series = [
        (rf'{interval}(?:间|期间)[，,]{subject}(?:总)?规模(?:将|预计)[^。；;]{{1,24}}。'
         rf'[^，,。；;]{{1,24}}测算[，,]市场规模将从(?P=start)年的?{base}(?:大幅)?'
         rf'(?:跃升至|{rise})(?P=end)年的?{target}[，,](?:[一二三四五六七八九十\d]+年间?)?'
         rf'(?:将)?实现(?:高达|达到)?(?P<rate>{percent})的(?P<rate_metric>复合(?:年)?增长率|CAGR)'),
        rf'{subject}规模(?:将|预计|预期)从{start}年的?{base}{rise}{end}年的?{target}[，,]{rate}',
        rf'{start}年{subject}规模(?:达到|达|为){base}[，,](?:预计|预测|预估){end}年(?:将)?{rise}{target}[，,](?:[一二三四五六七八九十\d]+年)?{rate}',
        rf'{subject}{start}年?[-—–至到]{end}年{rate}[，,]规模(?:将达|预计达到){target}',
        (rf'{subject}(?:正|已)?呈现[^。]{{1,20}}。{start}年[，,]该市场规模(?:已)?(?:达到|达){base}'
         rf'[，,]预计到{end}年(?:将)?(?:增至|达到){target}[，,]而?到(?P<horizon>20\d{{2}})年[，,]'
         rf'(?:这一数字|市场规模)有望突破(?P<far>{amount})'),
        rf'{subject}规模将在{end}年(?:冲破|突破|超过|达到){target}',
    ]
    cards = {}
    for pattern in series:
        for match in re.finditer(pattern, text, re.I):
            groups = match.groupdict()
            market = groups['subject']
            region = groups['region']
            if region in {'中国', '我国', '全国'}:
                region = '中国大陆'
            initial, final = groups.get('start'), groups['end']
            size = '市场规模' if '市场规模' in match[0] else '规模'
            window = f'{initial}—{final}' if initial else ''
            for key, metric, period, definition, forecast in (
                ('base', size, initial, market + '规模', False),
                ('target', size, final, market + '规模', True),
                ('far', '市场规模', groups.get('horizon'), market + '规模', True),
                ('rate', groups.get('rate_metric'), window, market + '规模', True),
            ):
                if groups.get(key):
                    value, unit = re.fullmatch(r'([+-]?[\d,.]+)(.*)', groups[key]).groups()
                    cards[match.start(key)] = {'metric': metric, 'value': value, 'unit': unit,
                        'period': period, 'definition': definition, 'geography': region, 'is_forecast': forecast}
                    if key == 'far':
                        cards[match.start(key)]['comparator'] = '>'
    return cards


def compound_market_number(quote, metric, value, unit):
    from industry_research import number_key
    key = number_key(str(value) + unit)
    anchor = re.sub(r'\s+', '', str(metric or '')).casefold()
    if key is None:
        return None
    matches = [row for row in compound_market_numbers(quote).values()
               if anchor == row['metric'].casefold() and key == number_key(row['value'] + row['unit'])]
    return matches[0] if len(matches) == 1 else None


def metric_endpoint_period(quote, metric, value, unit):
    """Align two explicit years with two amounts of the same named metric.

    An interval attached to a rate remains an interval. No endpoint is inferred
    when the values, units or transition are not both explicit in this clause.
    """
    from industry_research import NUMBER_PATTERN, number_key
    text = re.sub(r'\s+', '', str(quote or ''))
    anchor = re.escape(re.sub(r'\s+', '', str(metric or '')))
    if not anchor or not unit:
        return ''
    compound = compound_market_number(quote, metric, value, unit)
    if compound and compound['metric'] in {'市场规模', '规模'}:
        return compound['period']
    pattern = (r'(20\d{2})年?(?:至|到|—|–|-)(20\d{2})年?[^。；;]{0,65}?' + anchor
               + r'(?:预计|预测|将|会|为|由|从){1,5}(' + NUMBER_PATTERN + r')'
               + r'(?:增长|增加|上升|提高|下降|减少|降|升)(?:至|到)(' + NUMBER_PATTERN + r')')
    for match in re.finditer(pattern, text):
        first, last = match[3], match[4]
        expected = number_key(str(value)+unit)
        years = {year for year, amount in ((match[1],first),(match[2],last))
                 if number_key(amount) == expected and amount.endswith(unit)}
        if len(years) == 1:
            return years.pop()
    return ''


def issuer_revenue(quote, url, named_company):
    """Read a quarterly revenue line on the issuer's reporting perimeter."""
    from urllib.parse import urlsplit
    from industry_claims import public_source_type

    hostname = (urlsplit(str(url or '')).hostname or '').lower()
    if not named_company or (public_source_type(url) != 'filing'
            and not hostname.endswith('.alibabagroup.com')):
        return None
    text = re.sub(r'\s+', '', quote)
    match = re.match(r'(截至20\d{2}年\d{1,2}月\d{1,2}日止季度|20\d{2}年第[一二三四]季度)[，,]'
                     r'((?:AI[雲云][與与]算力服務|智能[雲云]基[礎础][設设]施)收入)[為为]人民[幣币]'
                     r'(\d+(?:\.\d+)?)億元', text)
    if not match:
        return None
    period, item, value = match.groups()
    return {'metric': item, 'period': period, 'value': value, 'unit': '亿元',
            'definition': item, 'issuer_scope': named_company, 'is_forecast': False}


def issuer_concentration(quote, url, named_company):
    """Recognize independently bounded customer and supplier ratios in one filing."""
    from industry_claims import public_source_type

    if not named_company or public_source_type(url) != 'filing':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.match(
        r'(截至20\d{2}年\d{1,2}月\d{1,2}日止財務年度)[，,]我們不到(\d+(?:\.\d+)?)%'
        r'的總收入來自我們的前五大客戶的總和[，,]及不到(\d+(?:\.\d+)?)%'
        r'的總營業成本及運營費用來自前五大供應商的總和', text)
    if not match:
        return []
    definitions = (
        ('前五大客戶收入占比', '集团总收入', match[2]),
        ('前五大供應商成本费用占比', '集团总营业成本及运营费用', match[3]),
    )
    return [{'metric': metric, 'period': match[1], 'value': value, 'unit': '%',
             'definition': denominator, 'issuer_scope': named_company,
             'is_forecast': False, 'comparator': '<'} for metric, denominator, value in definitions]


def attributed_submarket_shares(quote, url):
    """Bind separately attributed vendor shares to the two named submarkets."""
    from urllib.parse import urlsplit

    if urlsplit(str(url or '')).hostname != 'adp.tencent.com':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.search(r'IDC发布《中国智能体开发平台市场份额[，,](20\d{2})》。这是国内智能体开发平台领域的首份市场份额报告。'
                      r'报告首次纳入(传媒)与(医疗)两大行业子市场，(腾讯云智能体开发平台ADP)分别以'
                      r'(\d+(?:\.\d+)?)%和(\d+(?:\.\d+)?)%的市场份额', text)
    if not match:
        return []
    return [{'metric': '市场份额', 'value': value, 'unit': '%', 'period': match[1],
             'definition': f'{sector}行业智能体开发平台子市场中的{match[4]}份额',
             'geography': '中国大陆', 'is_forecast': False, 'comparator': '=',
             'attributed_market_share': 'IDC，腾讯云团队转引'}
            for sector, value in ((match[2], match[5]), (match[3], match[6]))]


WORKFLOW_GYM_RESULTS = 'https://arxiv.org/pdf/2606.11042v4#page=8'


def framework_measurements(quote, url):
    if url == WORKFLOW_GYM_RESULTS:
        table_row = re.fullmatch(
            r'Model Avg\s*Pass\s*\(\%\) Pass@3 Easy Medium Hard '
            r'(Gemini-3\.1-pro) (\d+\.\d+) (\d+\.\d+) (?:\d+\.\d+ ){2}\d+\.\d+ '
            r'(Kimi-k2\.6) (\d+\.\d+) (\d+\.\d+) (?:\d+\.\d+ ){2}\d+\.\d+', quote)
        if not table_row:
            return []
        return [{'metric': metric, 'value': value, 'unit': '%', 'period': '2026',
                 'definition': f'Workflow-GYM专业软件图形界面任务的{metric}',
                 'configuration': model, 'benchmark': 'Workflow-GYM v4', 'is_forecast': False}
                for model, avg, three in (table_row.groups()[:3], table_row.groups()[3:])
                for metric, value in (('平均任务通过率', avg), ('三次尝试至少通过一次的任务占比', three))]
    if url != 'https://arxiv.org/html/2605.10912v1#S4.T3':
        return []
    match = re.fullmatch(r'(20\d{2})年WildClawBench v1测试表3中，(GLM 5与(?:Codex|Hermes Agent))配置的'
                         r'单任务平均成本为(\d+(?:\.\d+)?)美元，综合得分为(\d+(?:\.\d+)?)%。?', quote)
    if not match:
        return []
    return [{'metric': metric, 'value': value, 'unit': unit, 'period': match[1],
             'definition': match[2].split('与', 1)[1] + '，WildClawBench测试', 'benchmark': 'WildClawBench v1',
             'configuration': match[2], 'is_forecast': False}
            for metric, value, unit in (('单任务平均成本', match[3], '美元'), ('综合得分', match[4], '%'))]


def official_standard_dates(quote, url, title):
    """Validate explicit register fields, distinct from the release of a batch announcement."""
    from urllib.parse import urlsplit

    origin = urlsplit(str(url or ''))
    if origin.hostname != 'std.samr.gov.cn' or origin.path != '/hb/search/stdHBDetailed' or '智能体' not in (title or ''):
        return None
    fields = re.fullmatch(r'标准号\s+[A-Z]+/T\s+\d+[—-]20\d{2}\s+发布日期\s+(20\d{2}-\d{2}-\d{2})'
                          r'\s+实施日期\s+(20\d{2}-\d{2}-\d{2})', quote)
    if not fields:
        return None
    try:
        if date.fromisoformat(fields[1]) <= date.fromisoformat(fields[2]):
            return fields.groups()
    except ValueError:
        pass
    return None


TENCENT_WORKBUDDY_COMPUTE = (
    'https://www.tencent.com/wp-content/uploads/2026/11/'
    'Tencent-Announces-2026-Third-Quarter-Results.pdf#page=2'
)


def tencent_workbuddy_compute(quote, url):
    return (url == TENCENT_WORKBUDDY_COMPUTE
            and 'significant prepayments for compute procurement' in quote
            and 'WorkBuddy inference needs' in quote
            and 'external demand for our cloud services' in quote)


IDC_CONTROL_AGENT_EVALUATION = 'https://www.idc.com/resource-center/blog/%E4%BB%8Eot%E4%BB%A3%E7%A0%81%E8%BE%85%E5%8A%A9%E8%B5%B0%E5%90%91%E5%B7%A5%E7%A8%8B%E9%97%AD%E7%8E%AF%EF%BC%8C5%E5%AE%B6%E5%85%A5%E9%80%89idc-%E9%A6%96%E5%8F%91%E3%80%8A%E4%B8%AD%E5%9B%BD%E5%B7%A5/'


def idc_control_agent_observation(quote, url):
    return (url == IDC_CONTROL_AGENT_EVALUATION
            and '当前中国工控智能体整体仍处于发展早期' in quote
            and '工程执行闭环、独立行为验证、异常与回归测试' in quote)


FINANCE_AGENT_TENDER_WATCH = 'https://www.01caijing.com/article/344439.htm'


def finance_agent_tender_watch(quote, url):
    """Use the study's notice counts and preserve the three distinct months."""
    if url != FINANCE_AGENT_TENDER_WATCH or '金融智能体招标公告数量' not in quote:
        return []
    match = re.search(r'(20\d{2})年7[—–-]9月金融智能体招标公告数量\s*'
                      r'从招标数量来看[，,]7月(\d+)条[，,]8月(\d+)条[，,]9月(\d+)条',
                      quote)
    if not match:
        return []
    return [
        {'metric': '金融智能体招标公告数量', 'value': value, 'unit': '条', 'period': f'{match[1]}年{month}月',
         'definition': '零壹智库基于企业预警通整理的金融智能体公开招标公告',
         'geography': '中国大陆', 'is_forecast': False, 'finance_agent_tender_watch': True}
        for month, value in zip((7, 8, 9), match.groups()[1:])
    ]


CIO_DEPLOYMENT_SURVEY = (
    'https://hulianhutongshequ.cn/upload/tank/report/2026/202604/3/'
    '2677c7ef0ff9430c8ef80d4bc752ba03.pdf#page=6'
)


def cio_deployment_survey(quote, url):
    """Bind chart percentages to distinct reported stages of one survey."""
    if url != CIO_DEPLOYMENT_SURVEY:
        return []
    match = re.search(
        r'第6页企业智能体采纳率图将本次调查的企业智能体采纳阶段分为：没有应用(\d+)%[，,]'
        r'初步测试或项目试点(\d+)%[，,]已部署在生产环境正式使用(\d+)%[，,]'
        r'公司各业务线全面应用(\d+)%(?![\d%])',
        quote,
    )
    if not match or sum(map(int, match.groups())) != 100:
        return []
    stages = ('没有应用', '初步测试或项目试点', '已部署在生产环境正式使用', '公司各业务线全面应用')
    return [
        {'metric': f'{stage}占比', 'value': value, 'unit': '%', 'period': '本次调查',
         'definition': 'IDC受联想委托的国内政企决策者调查', 'geography': '中国大陆',
         'is_forecast': False, 'cio_deployment_survey': True}
        for stage, value in zip(stages, match.groups())
    ]


def agent_roi_survey(quote, url, published_date):
    """Treat the finding as a response share, bounded to the published survey."""
    from urllib.parse import urlsplit

    origin = urlsplit(str(url or ''))
    if origin.hostname != 'www.idc.com' or not origin.path.endswith('/f4c38d25cca92b776ebd3c52ecdcace1.png'):
        return []
    match = re.fullmatch(r'企业规模化落地的核心挑战\s*TOP5\s+ROI难以量化\s*(\d+(?:\.\d+)?)%\s*'
                         r'来源：IDC Syndicated Survey (20\d{2}): China AI Agents Market, N=(\d+)。?',
                         quote)
    if not match or str(published_date or '')[:4] != match[2]:
        return []
    return [{'metric': '将ROI难量化列为规模化挑战的受访企业占比',
             'value': match[1], 'unit': '%', 'period': match[2], 'definition': 'IDC中国企业智能体调研受访企业',
             'geography': '中国大陆', 'sample_size': match[3], 'is_forecast': False, 'agent_roi_survey': True}]


def agent_product_market_base(quote, url):
    """Keep the expenditure figure separate from broader industry measurements."""
    if url != 'https://img.jiemian.com/101/original/20260814/178667987998280200.png':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.fullmatch(
        r'中国企业级智能体市场规模（产品及解决方案市场）2025\|(\d+(?:\.\d+)?)亿元\|'
        r'RaaS模式项目不纳入本次统计范畴。模型微调/Token消费，不纳入统计范畴。?', text)
    if not match:
        return []
    return [{'metric': '市场规模', 'value': match[1], 'unit': '亿元', 'period': '2025',
             'definition': '中国企业级智能体产品及解决方案市场，不含RaaS模式项目、模型微调及Token消费',
             'geography': '中国大陆', 'is_forecast': False, 'value_nature': 'historical_base',
             'agent_product_market_base': True}]


FROST_NON_ROBOTIC_CHART = 'https://www1.hkexnews.hk/listedco/listconews/sehk/2025/1008/2025100800004_c.pdf#page=135'
FROST_NON_ROBOTIC_ROW = '按實體機器人形態劃分的中國智能體市場的市場規模（以收入計） | 無實體機器人形態的智能體'


FROST_INDUSTRIAL_AGENT_SHARE = 'https://www.hkexnews.hk/listedco/listconews/sehk/2026/0205/2026020500038_c.pdf#page=142'


AGENTTEAMS_MIGRATION_GUIDE = 'https://help.aliyun.com/zh/agentteams/agentteams-has-been-migrated-to-agentcore'


YUANQI_ADP_MIGRATION_GUIDE = 'https://adp.tencent.com/zh/blog/yuanqi-users-adp-agent-tutorial'


IDC_AGENT_PLATFORM_SHARE = 'https://www.idc.com/resource-center/press-releases/idc%E9%A6%96%E5%8F%91%E6%99%BA%E8%83%BD%E4%BD%93%E5%BC%80%E5%8F%91%E5%B9%B3%E5%8F%B0%E5%B8%82%E5%9C%BA%E4%BB%BD%E9%A2%9D%E6%8A%A5%E5%91%8A-%E7%A7%81%E6%9C%89%E5%8C%96%E5%88%9D/'


def idc_cloud_commercial_phase(quote, url):
    if url != IDC_AGENT_PLATFORM_SHARE:
        return ''
    if (quote.startswith('2025上半年，国内智能体开发平台公有云产品多以免费或补贴方式获客')
            and '平台收入更多依赖底层模型服务和MaaS调用' in quote):
        return 'free_and_subsidized_acquisition'
    if (quote.startswith('到2025下半年，部分平台开始引入资源点体系')
            and '升级团队版、企业版订阅方案' in quote and '公有云智能体开发平台的商业化也开始起步' in quote):
        return 'early_paid_features'
    return ''


IRESEARCH_AGENT_AUTHOR_SUMMARY = 'https://www.jiemian.com/article/14922528.html'
IRESEARCH_COST_PASSAGE = '智能体通过与业务环境的交互运行持续产生Token消耗，这是推高企业运营成本的重要因素。'
IRESEARCH_USAGE_PASSAGE = '随着智能体处理任务数量的增长，很多企业开始面临Token用量失控的问题'
IRESEARCH_COST_PASSAGES = {IRESEARCH_AGENT_AUTHOR_SUMMARY + '#:~:text=' + quote_url_text(passage): passage
                           for passage in (IRESEARCH_COST_PASSAGE, IRESEARCH_USAGE_PASSAGE)}


def agent_market_definition_comparison(quote, url):
    if url != 'https://pdf.dfcfw.com/pdf/H3_AP202610171830637675_1.pdf#page=11':
        return False
    text = re.sub(r'\s+', '', quote or '')
    return all(part in text for part in (
        '赛迪顾问统计的是中国智能体整体市场',
        '科智咨询/CIDC统计的是企业级AI智能体市场',
        '两者范围不同、数值不可直接比较',
    ))


def iresearch_agent_operating_cost(text, url):
    passage = IRESEARCH_COST_PASSAGES.get(url)
    return bool(passage and text.rstrip('。') == passage.rstrip('。'))


def low_price_delivery_observation(quote, url):
    return (url == IRESEARCH_AGENT_AUTHOR_SUMMARY and quote.startswith('本次调研发现，个别头部云厂商')
            and quote.endswith('导致客户体验不佳。')
            and all(phrase in quote for phrase in ('以低价方式参与项目竞争', '后续无法提供服务而被其他厂商承接')))


HENGWEI_ACQUISITION_REPLY = 'https://static.cninfo.com.cn/finalpage/2026-08-01/1225451702.PDF#page=7'


HENGWEI_SHUYAN_CUSTOMER_RENEWALS = 'https://static.cninfo.com.cn/finalpage/2026-08-01/1225451702.PDF#page=32'


def shuyan_customer_renewals(quote, url):
    if url != HENGWEI_SHUYAN_CUSTOMER_RENEWALS:
        return []
    values = re.fullmatch(
        r'2024、2025年、2026年上半年的整体续约率分别为(\d+)%、(\d+)%和(\d+)%', quote.strip())
    if not values:
        return []
    return [{'metric': '续约率', 'value': value, 'unit': '%', 'period': period,
             'definition': '数衍科技整体续约率', 'geography': '', 'is_forecast': False,
             'shuyan_customer_renewals': True}
            for period, value in zip(('2024年', '2025年', '2026年上半年'), values.groups())]


HENGWEI_ACQUISITION_CLOSING = 'https://static.cninfo.com.cn/finalpage/2026-09-09/1225553664.PDF#page=1'
HENGWEI_ACQUISITION_PLEDGE_VOTE = 'https://epaper.cs.com.cn/zgzqb/html/2026-11/19/nw.D110000zgzqb_20261119_3-B022.htm'


def hengwei_acquisition_plan_step(quote, url):
    if url == HENGWEI_ACQUISITION_CLOSING and quote == '本次收购的股权交割工作已完成，公司已成为数珩科技的控股股东':
        return 'completed_cash_acquisition'
    if (url == HENGWEI_ACQUISITION_PLEDGE_VOTE
            and re.sub(r'\s+', '', quote or '') == '议案名称：关于质押控股子公司股权的议案审议结果：通过'):
        return 'approved_pledge_resolution'
    if url != HENGWEI_ACQUISITION_REPLY:
        return ''
    if quote.startswith('公司于2026年3月27日召开董事会审议通过终止原发行股份购买资产方案'):
        return 'ended_share_issuance_plan'
    if (quote.startswith('2026年6月23日，公司正式签署《关于上海数珩信息科技股份有限公司之投资协议》')
            and '并经董事会审议通过本次现金收购方案' in quote):
        return 'signed_cash_agreement'
    return ''


HKEX_SPECIALIST_LOCKUP = 'https://cn-rules.hkex.com.hk/%E8%A6%8F%E5%89%87%E6%89%8B%E5%86%8A/18c14'


def hkex_specialist_lockup(text, url):
    return url == HKEX_SPECIALIST_LOCKUP and all(term in text for term in (
        '特專科技公司的上市文件中所指明的以下人士及其各自的緊密聯繫人',
        '由特專科技公司證券開始在本交易所買賣日起計',
        '出售上市文件所列示由其實益擁有的特專科技公司證券',
        '特專科技公司的關鍵人士',
        '指引中列明的特專科技公司現有投資者',
    ))


def hkex_investor_lockup_periods(text, url):
    if not hkex_specialist_lockup(text, url):
        return []
    row = re.search(r'指引中列明的特專科技公司現有投資者 [|] 已商業化公司 ([0-9]+)個月'
                    r' [|] 未商業化公司 ([0-9]+)個月$', text)
    if not row:
        return []
    return [{'metric': '禁售期结束的起计期限', 'value': value, 'unit': '个月',
             'period': '自证券开始买卖日起计算', 'geography': '香港',
             'definition': f'香港联交所指引列明的{company_stage}现有投资者',
             'is_forecast': False, 'hkex_specialist_investor_lockup': True}
            for company_stage, value in zip(('已商业化公司', '未商业化公司'), row.groups())]


SKADDEN_LISTING_LOCKUP = ('https://www.skadden.com/-/media/files/publications/2026/10/2026-report-on-hong-kong-listed/'
                         '2026_hk_report_on_specialist_technology_companies_en.pdf'
                         '?hash=40C9E8FE8B1BE61632DA570708C51D19&rev=f25425dab42846aea52e1827d74c0109#page=28')


def skadden_listing_lockup_sample(text, url):
    if url != SKADDEN_LISTING_LOCKUP:
        return []
    record = re.fullmatch(
        r'Cutoff for listings in the report [|] (20[0-9]{2})-([0-9]{2})-([0-9]{2}) '
        r'Average of total share capital subject to lock-up at listing [|] approximately ([0-9.]+)% '
        r'Excluded issuers [|] WeRide [(]HKEX 0800[)] [|] Transwarp [(]HKEX 6727[)]',
        re.sub(r'\s+', ' ', text.strip()))
    if not record:
        return []
    return [{'metric': '上市时受禁售限制的总股本比例', 'value': record[4], 'unit': '%',
             'period': f'截至{record[1]}年{int(record[2])}月{int(record[3])}日上市',
             'geography': '香港', 'definition': '香港特专科技公司上市样本（剔除文远知行、星环科技）',
             'is_forecast': False, 'skadden_listing_lockup_sample': True}]


SKADDEN_LISTING_PERFORMANCE = SKADDEN_LISTING_LOCKUP.replace('#page=28', '#page=27')


def skadden_listing_performance(quote, url):
    if url != SKADDEN_LISTING_PERFORMANCE:
        return []
    record = re.fullmatch(
        r'统计范围 [|] (20\d{2})年上半年香港联交所第18C章上市的(\d+)家公司 '
        r'比较基准 [|] 各公司的上市发行价 '
        r'观察日 [|] (20\d{2}年\d{1,2}月\d{1,2}日) '
        r'股价低于发行价的公司 [|] (\d+)家 股价高于发行价的公司 [|] (\d+)家 '
        r'相对发行价的股价变动中位数 [|] ([+-][\d.]+)%',
        re.sub(r'\s+', ' ', (quote or '').strip()),
    )
    if not record:
        return []
    year, count, cutoff, below, above, median = record.groups()
    if int(below) + int(above) != int(count):
        return []
    definition = f'{year}年上半年香港联交所第18C章上市公司'
    return [{'metric': metric, 'value': value, 'unit': unit,
             'period': f'截至{cutoff}', 'geography': '香港', 'definition': definition,
             'is_forecast': False, 'value_nature': 'reported', 'skadden_listing_performance': True}
            for metric, value, unit in (('上市样本公司数', count, '家'),
                                        ('股价低于发行价的公司数', below, '家'),
                                        ('相对发行价的股价变动中位数', median, '%'))]



DEEPEXI_PLACING_COMPLETIONS = {
    '0528/2026052800894_c.pdf#page=2': ('2026年5月28日', '7,942,000'),
    '0817/2026081701108_c.pdf#page=2': ('2026年8月17日', '14,286,000'),
}
DEEPEXI_PLACING_DISCOUNTS = {
    '0521/2026052100036_c.pdf#page=2': ('2026年5月20日', r'2026年5月20日（即最後交易日）於聯交所所報收市價每股H股63[.]05港元折讓約(\d+[.]\d+)%'),
    '0813/2026081300011.pdf#page=2': ('2026年8月12日', r'a discount of approximately (\d+[.]\d+)% to the closing price of HK[$]36[.]36 per H Share as quoted on the Stock Exchange on August 12, 2026'),
}


def listed_placing_observation(quote, url):
    """Bind a named placing metric to the deal and the disclosed denominator."""
    base = 'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/'
    terms_denominator = '配售价相对协议前最后交易日的同类股份收市价'
    completion_denominator = '配售完成后、可转债转换前的扩大后全部已发行股本'
    sources = {
        '0913/2026091300026_c.pdf#page=6': ('智谱', '2026年9月11日', '配售折让比例',
            r'H股於2026年9月11日.*?收市價每股H股793[.]00港元折讓約(\d+[.]\d+)%$', terms_denominator),
        '0918/2026091800400_c.pdf#page=2': ('智谱', '2026年9月16日', '新增股份占扩大后股本比例',
            r'已於2026年9月16日完成配售事項.*?21,965,000股新H股.*?擴大後的已發行股份總數的(\d+[.]\d+)%', completion_denominator),
        '0710/2026071000027.pdf#page=5': ('MiniMax', '2026年7月10日披露', '配售折让比例',
            r'a discount of approximately (\d+[.]\d+)% to the closing price of HK[$]297[.]40 per Class A Share.*?on the Last Trading Day$', terms_denominator),
        '0716/2026071601147.pdf#page=2': ('MiniMax', '2026年7月14日', '新增股份占扩大后股本比例',
            r'completion of the Placing took place on July 14, 2026[.].*?35,600,000 new Class A Shares.*?representing approximately (\d+[.]\d+)% of the issued share capital.*?as enlarged.*?before conversion of the Bonds', completion_denominator),
    }
    path = str(url or '').removeprefix(base)
    source_text = re.sub(r'\s+', '', quote or '')
    if path in DEEPEXI_PLACING_COMPLETIONS:
        period, shares = DEEPEXI_PLACING_COMPLETIONS[path]
        match = re.search(rf'{period}交割。合共{shares}股新H股.*?配售價每股H股(\d+[.]\d+)港元成功配售', source_text)
        return [{'metric': '已完成配售每股H股价格', 'value': match[1], 'unit': '港元', 'period': period,
                 'geography': '香港', 'definition': '滴普科技具名配售样本，已完成的新H股配售单价',
                 'is_forecast': False, 'listed_placing_observation': True}] if match else []
    if path in DEEPEXI_PLACING_DISCOUNTS:
        period, pattern = DEEPEXI_PLACING_DISCOUNTS[path]
        text = source_text if path.endswith('_c.pdf#page=2') else ' '.join((quote or '').split())
        match = re.search(pattern, text)
        return [{'metric': '配售折让比例', 'value': match[1], 'unit': '%', 'period': period,
                 'geography': '香港', 'definition': f'滴普科技具名配售样本，{terms_denominator}',
                 'is_forecast': False, 'comparator': 'approx', 'listed_placing_observation': True}] if match else []
    profile = sources.get(path)
    if not profile:
        return []
    issuer, period, metric, pattern, denominator = profile
    text = re.sub(r'\s+', '' if issuer == '智谱' else ' ', (quote or '').strip())
    if not (match := re.search(pattern, text)):
        return []
    return [{'metric': metric, 'value': match[1], 'unit': '%', 'period': period,
             'geography': '香港', 'definition': f'{issuer}具名配售样本，{denominator}',
             'is_forecast': False, 'comparator': 'approx', 'listed_placing_observation': True}]




HKEX_18C_FIXED_COHORT_ROSTER = (
    'https://www.hkexgroup.com/Media-Centre/Insight/Insight/2026/HKEX-Insight/18C-Explained?sc_lang=en'
)
HKEX_18C_FIXED_COHORT_SESSIONS = {
    'https://www.hkex.com.hk/chi/stat/smstat/dayquot/d261027c.htm': '2026年10月27日',
    'https://www.hkex.com.hk/chi/stat/smstat/dayquot/d261130c.htm': '2026年11月30日',
    'https://www.hkex.com.hk/chi/stat/smstat/dayquot/d261204c.htm': '2026年12月4日',
}
HKEX_18C_FRIDAY_SESSIONS = ('2026-10-30', '2026-11-06', '2026-11-13', '2026-11-20', '2026-11-27', '2026-12-04')
HKEX_18C_FRIDAY_SERIES_LINKS = {
    day: f'https://www.hkex.com.hk/chi/stat/smstat/dayquot/d{day[2:].replace("-", "")}c.htm'
    for day in HKEX_18C_FRIDAY_SESSIONS
}
HKEX_18C_FRIDAY_SERIES_SOURCE = HKEX_18C_FRIDAY_SERIES_LINKS[HKEX_18C_FRIDAY_SESSIONS[0]]
HKEX_18C_FRIDAY_SERIES_PERIOD = '2026年10月30日至12月4日'


def hkex_fixed_cohort_price_summary(quote, url):
    """Read the dated, reproducible cohort comparison, distinct from exchange-published metrics."""
    text = re.sub(r'\s+', ' ', (quote or '').strip())
    definition = '截至2026年三月底在香港联交所按第18C章上市的公司'
    if url == HKEX_18C_FIXED_COHORT_ROSTER:
        if text != f'港交所原始名单 | {definition} | 共14家':
            return []
        return [{'metric': '第18C章上市公司数', 'period': '截至2026年三月底', 'value': '14',
                 'unit': '家', 'definition': definition, 'geography': '香港', 'is_forecast': False,
                 'hkex_fixed_cohort_price_summary': True}]
    if url == HKEX_18C_FRIDAY_SERIES_SOURCE:
        match = re.fullmatch(
            rf'本报告复算 \| {definition} \| {HKEX_18C_FRIDAY_SERIES_PERIOD} \| '
            r'六个周五均低于拆股调整后发行价的公司 (\d+)家', text)
        if not match or int(match[1]) > 14:
            return []
        return [{'metric': '六个周五收市价均低于拆股调整后发行价的公司数',
                 'period': HKEX_18C_FRIDAY_SERIES_PERIOD, 'value': match[1], 'unit': '家',
                 'definition': definition + '，按原始配发价、拆股公告及六份周五日报正式收市价复算',
                 'geography': '香港', 'is_forecast': False, 'value_nature': 'derived',
                 'hkex_fixed_cohort_price_summary': True, 'hkex_cohort_weekly_observation': True}]
    day = HKEX_18C_FIXED_COHORT_SESSIONS.get(url)
    if not day:
        return []
    match = re.fullmatch(
        rf'本报告复算 \| {definition} \| 观察日 {day} \| '
        r'低于拆股调整后发行价的公司 (\d+)家 \| 相对拆股调整后发行价的收市价变动中位数 ([+-]\d+[.]\d{2})%', text)
    if not match or int(match[1]) > 14:
        return []
    return [{'metric': metric, 'period': day, 'value': value, 'unit': unit,
             'definition': definition + '，按原始配发价、拆股公告及日报正式收市价复算',
             'geography': '香港', 'is_forecast': False, 'value_nature': 'derived',
             'hkex_fixed_cohort_price_summary': True}
            for metric, value, unit in (('低于拆股调整后发行价的公司数', match[1], '家'),
                                        ('相对拆股调整后发行价的收市价变动中位数', match[2], '%'))]


HKEX_MAIN_BOARD_CASH_PLACING_RULE = 'https://en-rules.hkex.com.hk/rulebook/1336'


def hkex_cash_placing_discount_limit(quote, url):
    if url != HKEX_MAIN_BOARD_CASH_PLACING_RULE:
        return []
    text = ' '.join((quote or '').split())
    if not all(phrase in text for phrase in (
            'placing or open offer of securities for cash consideration',
            'may not issue any securities pursuant to a general mandate given under rule 13.36 (2)(b)',
            'a discount of 20% or more to the benchmarked price',
            'unless the issuer can demonstrate that it is in a serious financial position',
            'the only way it can be saved is by an urgent rescue operation',
            'other exceptional circumstances')):
        return []
    return [{'metric': '一般性授权现金发行的受限折让门槛', 'value': '20', 'unit': '%',
             'period': '适用主板上市规则', 'geography': '香港',
             'definition': '现金配售或公开发售以主板规则所定基准计算的折让；严重财务危机下唯一紧急救助或其他特殊情况可例外',
             'comparator': '>=', 'is_forecast': False, 'hkex_cash_placing_discount_limit': True}]


def listing_price_evidence(quote, url):
    return (skadden_listing_performance(quote, url) or hkex_fixed_cohort_price_summary(quote, url)
            or hkex_cash_placing_discount_limit(quote, url))


HKEX_SESSION_FOR_AGENT_SAMPLES = {
    'https://www.hkex.com.hk/chi/stat/smstat/dayquot/d261027c.htm': '2026年10月27日',
    'https://www.hkex.com.hk/chi/stat/smstat/dayquot/d261130c.htm': '2026年11月30日',
}
HKEX_AGENT_OFFER_SOURCES = {
    'https://www1.hkexnews.hk/listedco/listconews/sehk/2025/1027/2025102701435_c.pdf#page=3':
        ('滴普科技', '1384', '2025年10月28日'),
    'https://www.hkexnews.hk/listedco/listconews/sehk/2025/1031/2025103103043_c.pdf#page=3':
        ('明略科技', '2718', '2025年11月3日'),
    'https://www.hkexnews.hk/listedco/listconews/sehk/2026/0212/2026021201324.pdf#page=3':
        ('海致科技', '2706', '2026年2月13日'),
}
HKEX_AGENT_STOCKS = {'1384': '滴普科技', '2718': '明略科技', '2706': '海致科技'}


def listed_agent_price_observation(quote, url):
    """Bind a named IPO reference price or an exchange-published session close."""
    text = re.sub(r'\s+', ' ', (quote or '').strip())
    if url in HKEX_SESSION_FOR_AGENT_SAMPLES:
        trade_date = HKEX_SESSION_FOR_AGENT_SAMPLES[url]
        if not text.startswith(f'港交所主板证券日报表 | {trade_date} | '):
            return []
        metrics = [(code, price) for code, issuer, price in re.findall(
            r'(?:^| \| )(\d{4}) ([^|]+?) 收市价 (\d+(?:\.\d+)?)港元(?= \| |$)', text)
            if HKEX_AGENT_STOCKS.get(code) == issuer]
        if len(metrics) != len(HKEX_AGENT_STOCKS) or {code for code, _ in metrics} != HKEX_AGENT_STOCKS.keys():
            return []
        metric, basis = '收市价', '港交所主板证券日报表正式收市价'
        prices = [(HKEX_AGENT_STOCKS[code], code, trade_date, price) for code, price in metrics]
    elif url in HKEX_AGENT_OFFER_SOURCES:
        issuer, code, debut_date = HKEX_AGENT_OFFER_SOURCES[url]
        if not (match := re.fullmatch(
                rf'{re.escape(issuer)} \| {code} \| 开始交易 {debut_date} \| 最终发售价 (\d+(?:\.\d+)?)港元', text)):
            return []
        metric, basis = '上市最终发售价', '原始配发结果所列首次发售价格'
        prices = [(issuer, code, debut_date, match[1])]
    else:
        return []
    return [{'metric': metric, 'value': price, 'unit': '港元', 'period': day, 'geography': '香港',
             'definition': f'{issuer}具名样本，{basis}', 'is_forecast': False,
             'listed_agent_price_observation': True, 'issuer_name': issuer, 'security_code': code}
            for issuer, code, day, price in prices]


def issuer_market_observations(quote, url):
    return listed_agent_price_observation(quote, url) or listed_placing_observation(quote, url)


ZHIPU_LISTING_LOCKUP = 'https://www.hkexnews.hk/listedco/listconews/sehk/2026/0107/2026010701799_c.pdf#page=13'
HAIZHI_VOLUNTARY_LOCKUP = 'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1023/2026102301048_c.pdf#page=1'
MINGLUE_CORNERSTONE_LOCKUP = 'https://www.hkexnews.hk/listedco/listconews/sehk/2025/1031/2025103103043_c.pdf#page=11'
MINGLUE_YULIAN_LOCKUP = 'https://www.hkexnews.hk/listedco/listconews/sehk/2025/1031/2025103103043_c.pdf#page=12'
MINGLUE_YULIAN_SALE = 'https://di.hkex.com.hk/di/NSForm2.aspx?fn=CS20260810E00491'


def minglue_yulian_sale(quote, url):
    if url != MINGLUE_YULIAN_SALE:
        return []
    match = re.fullmatch(
        r'Mininglamp Technology - W \| Shanghai Yulian Investment Center \(Limited Partnership\) \| '
        r'(\d{2})/(\d{2})/(20\d{2}) \| 1201 The percentage level of your interest in the shares has reduced because: '
        r'you completed a sale of the shares \| Number of shares bought/sold or involved \| ([\d,]+) \| '
        r'The class of shares concerned is class A ordinary shares of Mininglamp Technology\.',
        re.sub(r'\s+', ' ', quote or '').strip())
    if not match:
        return []
    day, month, year, quantity = match.groups()
    return [{'metric': '已出售股数', 'value': quantity, 'unit': '股',
             'period': f'{year}年{int(month)}月{int(day)}日', 'geography': '香港',
             'definition': '上海予连投资中心出售明略科技A类普通股',
             'is_forecast': False, 'value_nature': 'reported', 'minglue_yulian_sale': True}]


def issuer_lockup_terms(quote, url):
    if url == ZHIPU_LISTING_LOCKUP and all(term in quote for term in (
            '根據上市規則第18C.14(2)條', '規定禁售期', '全體現有股東根據適用中國法律所規定',
            '不得出售所持任何股份')):
        return '智谱配发结果公告同时披露领航资深独立投资者适用的上市规则禁售期，以及适用中国法律对现有股东出售股份的限制。'
    if url == HAIZHI_VOLUNTARY_LOCKUP and all(term in quote for term in (
            '基石投資人將其所持有的全部', 'H股禁售期延長', '延長禁售期間',
            '促使其關聯方不會以任何方式直接或間接處置')):
        return '海致科技公告披露，一名基石投资者自愿延长其所持H股的禁售期，并承诺延长期内自身不处置相关股份，也促使其关联方不作处置。'
    if url == MINGLUE_YULIAN_LOCKUP and all(term in re.sub(r'\s+', '', quote or '') for term in (
            '現有股東', '最後一日', '上海予連投資中心（有限合夥）10,319,1457.15%2026年7月30日')):
        return '明略科技配发公告列明，现有股东上海予连投资中心的股份禁售期最后一日为2026年7月30日。'
    if url == MINGLUE_CORNERSTONE_LOCKUP and all(term in re.sub(r'\s+', '', quote or '') for term in (
            '根據相關基石投資協議，所規定的禁售於2026年7月30日結束',
            '將不再禁止基石投資者出售或轉讓所認購的A類股份')):
        return '明略科技配发公告列明，基石投资协议规定的禁售期结束后，相关协议不再限制基石投资者出售或转让其认购的A类股份。'
    return ''


DEEPZERO_ALLOTMENT_FLOAT = 'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0526/2026052602299_c.pdf#page=11'


def deepzero_listing_float(quote, url):
    if url != DEEPZERO_ALLOTMENT_FLOAT:
        return False
    text = re.sub(r'\s+', '', quote or '')
    return all(term in text for term in (
        '27,674,740股H股', '約30.52%', '將於上市後計入公眾持股量',
        '根據全球發售擬發行的9,068,000股H股預計將由公眾人士持有', '且不受任何出售限制',
    ))


def issuer_listing_observation(quote, url):
    if deepzero_listing_float(quote, url):
        return ('深演智能配发结果公告分别披露了上市后计入公众持股量的H股，'
                '以及全球发售中预计由公众持有且不受出售限制的H股。')
    return issuer_lockup_terms(quote, url)


DINGJIE_ENERAI_INTERIM = (
    'https://disc.static.szse.cn/disc/disk03/finalpage/2026-08-28/'
    'b7e77076-0eba-4997-b886-f496b149947b.PDF'
)


def dingjie_acquisition_payments(quote, url):
    if url != DINGJIE_ENERAI_INTERIM + '#page=141':
        return []
    match = re.fullmatch(
        r'依据协议约定的对价，本集团以自有资金及自筹资金合计人民币([\d,.]+)万元收购能誉科技'
        r'现有股东持有的能誉科技51%股权。于收购日，本集团已支付股权转让款([\d,.]+)万元；'
        r'剩余股权转让款([\d,.]+)万元根据股权转让协议约定，将于(20\d{2})年至(20\d{2})年期间分期支付。?',
        re.sub(r'\s+', '', quote or ''),
    )
    if not match:
        return []
    total, paid, remaining = match.groups()[:3]
    definition = '鼎捷数智收购能誉科技控股权益的交易样本'
    return [
        {'metric': metric, 'value': value, 'unit': '万元', 'period': period, 'definition': definition,
         'geography': '中国大陆', 'is_forecast': False, 'value_nature': nature,
         'dingjie_acquisition_payment': True}
        for metric, value, period, nature in (
            ('协议约定对价', total, '收购协议', 'reported'),
            ('收购日已支付股权转让款', paid, '收购日', 'reported'),
            ('尚未支付的股权转让款', remaining, '收购日', 'reported'),
        )
    ]


def dingjie_acquisition_closing(quote, url):
    return url == DINGJIE_ENERAI_INTERIM + '#page=142' and re.fullmatch(
        r'该项股权收购于20\d{2}年\d{1,2}月\d{1,2}日交割完成，能誉科技成为本集团的控股子公司，'
        r'纳入本集团合并报表范围。?', re.sub(r'\s+', '', quote or ''),
    ) is not None


JIZHI_ACQUISITION_VALUATION = 'https://disc.static.szse.cn/disc/disk03/finalpage/2026-03-30/9b1ea8fb-4a61-4e98-be68-3fec8b0b3bed.PDF#page=13'
JIZHI_ACQUISITION_CLOSING = 'https://static.cninfo.com.cn/finalpage/2026-05-29/1225337790.PDF#page=1'


def jizhi_acquisition_closing(quote, url):
    return url == JIZHI_ACQUISITION_CLOSING and re.fullmatch(
        r'根据《股权转让协议》中价款支付的约定，近日，公司已支付完毕全部的交易对价款，'
        r'同时本次股权转让的相关工商变更登记手续已完成，本次股权收购实施完毕。?', quote or '') is not None


JIZHI_GOODWILL_DISCLOSURE = 'https://static.cninfo.com.cn/finalpage/2026-09-11/1225561443.PDF#page=32'
JIZHI_INTERIM_COMMITMENT = 'https://static.cninfo.com.cn/finalpage/2026-08-28/1225521475.PDF#page=128'


def jizhi_acquisition_followup(quote, url):
    text = re.sub(r'\s+', '', quote or '')
    if url == JIZHI_GOODWILL_DISCLOSURE:
        match = re.fullmatch(
            r'(20\d{2}年\d{1,2}月)，公司完成对基智智能科技（上海）有限公司100%股权的收购。'
            r'本次并购属于非同一控制下企业合并，交易对价超过被收购公司可辨认净'
            r'资产公允价值份额的部分，已在公司合并资产负债表中确认为商誉([\d,.]+)万元。', text)
        definition = '彩讯股份收购基智智能确认的商誉'
        metric = '商誉'
    elif url == JIZHI_INTERIM_COMMITMENT:
        match = re.fullmatch(
            r'(20\d{2})年度基智智能科技（上海）有限公司全年业绩承诺为净利润不少于[\d,.]+万元，'
            r'1-6月实现净利润([\d,.]+)万元，占全年承诺的[\d.]+%。', text)
        definition = '基智智能上半年实际净利润'
        metric = '实际净利润'
    else:
        return []
    if not match:
        return []
    return [{'metric': metric, 'value': match[2], 'unit': '万元',
             'period': match[1] if metric == '商誉' else f'{match[1]}年上半年',
             'geography': '中国大陆', 'definition': definition, 'is_forecast': False,
             'value_nature': 'reported', 'jizhi_acquisition_followup': True}]


SHUYAN_ACQUISITION_VALUATION = 'https://static.cninfo.com.cn/finalpage/2026-08-08/1225463400.PDF#page=13'


def reported_acquisition_valuation(quote, url):
    text = re.sub(r'\s+', '', quote)
    if url == JIZHI_ACQUISITION_VALUATION:
        matched = re.search(
            r'估值基准日(20\d{2}年\d{1,2}月\d{1,2}日).+?基智智能模拟财务报表口径下合并报表股东全部权益'
            r'账面值为[\d,.]+万元，估值为([\d,.]+)万元', text)
        if not matched:
            return []
        definition = '基智智能模拟合并财务报表口径下股东全部权益'
    elif url == SHUYAN_ACQUISITION_VALUATION:
        matched = re.search(r'以(20\d{2}年\d{1,2}月\d{1,2}日)为评估基准日，标的公司股东全部权益'
                            r'按照市场法[^；]+；按照收益法确定的评估值为([\d,.]+)万元', text)
        if not matched or '最终选用收益法作为评估结论' not in text:
            return []
        definition = '数珩科技按收益法选用的股东全部权益评估值'
    else:
        return []
    period, value = matched.groups()
    return [{'metric': '股东全部权益估值', 'value': value, 'unit': '万元', 'period': period,
             'definition': definition, 'geography': '中国大陆', 'is_forecast': False,
             'value_nature': 'estimate', 'reported_acquisition_valuation': True}]


BAIDU_APPBUILDER_MIGRATION_NOTICE = 'https://qianfan.cloud.baidu.com/qianfandev/topic/271014'


def agent_platform_migration_constraint(quote, url):
    if url == BAIDU_APPBUILDER_MIGRATION_NOTICE and re.fullmatch(
            r'请注意，千帆ModelBuilder的知识库和插件编排应用将在\s*7月31日\s*正式停止服务[。]?', quote):
        return 'baidu_modelbuilder_service_retirement'
    if (url == YUANQI_ADP_MIGRATION_GUIDE and quote.startswith('元器上的知识库、工作流、Widget')
            and all(phrase in quote for phrase in ('迁移到 ADP', '智能体设置与自定义工具需要在 ADP 重新配置'))):
        return 'yuanqi_adp_reconfiguration'
    if url != AGENTTEAMS_MIGRATION_GUIDE or not quote.startswith('AgentTeams 迁移至 AgentCore'):
        return ''
    if all(phrase in quote for phrase in (
            '以下内容不在本次迁移范围内', 'OSS 中 Agent 的运行时数据', '历史任务、会话、调用与用量数据')):
        return 'excluded_runtime_and_history'
    if all(phrase in quote for phrase in ('新 Workspace 会生成新的 Endpoint', '调用方切换、外部渠道验证和业务验收')):
        return 'endpoint_and_validation'
    return ''


CDC_AGENT_UPGRADE_NOTICE = 'https://www.gzscdc.org.cn/xxgk/zbcg/content_10225'
CDC_AGENT_UPGRADE_AWARD = 'https://www.gzscdc.org.cn/xxgk/zbcg/content_10249'


def cdc_agent_upgrade_stage(quote, url):
    if (url == CDC_AGENT_UPGRADE_NOTICE and quote.startswith('原厂商具备')
            and all(phrase in quote for phrase in ('智能体嵌入与系统升级', '掌握核心源码与接口', '可确保系统兼容'))):
        return 'notice'
    if (url == CDC_AGENT_UPGRADE_AWARD and quote.startswith('成交供应商名称：')
            and all(phrase in quote for phrase in ('深圳市金卫信信息技术有限公司', 'AI智能体便民服务能力提升',
                                                   '采购方式：单一来源'))):
        return 'award'
    return ''


IDC_ERM_AGENT_EVALUATION = 'https://www.idc.com/resource-center/blog/idc-marketscape%E6%9C%80%E6%96%B0%E8%AF%84%E4%BC%B0%EF%BC%9A%E4%BC%81%E4%B8%9A-ai-agent-%E7%9A%84%E7%AB%9E%E4%BA%89%EF%BC%8C%E6%AD%A3%E4%BB%8E%E5%8A%9F%E8%83%BD%E5%B1%95%E7%A4%BA%E8%BD%AC%E5%90%91/'


def idc_erm_deployment_comparison(quote, url):
    return url == IDC_ERM_AGENT_EVALUATION and all(phrase in (quote or '') for phrase in (
        '报告中的厂商在部署能力上存在明显差异', '部分已支持全本地私有化和多模型切换',
        '部分仍以公有云为主，纯私有化能力尚未落地',
    ))


def public_tender_notice_stage(quote, url, title):
    if not re.fullmatch(r'https://www\.shbid\.com/html/jidian/gonggaogongshi/zhongbiaogonggao/\d+\.html', str(url)):
        return ''
    if not isinstance(title, str) or not re.search(r'智能体|\bAgent\b', title, re.I):
        return ''
    fields = re.sub(r'\s+', ' ', quote or '')
    if (title.endswith('中标候选人公示') and fields.startswith('招标方式：公开招标 ')
            and re.search(r'第一中标候选人名称：\S+ 第二中标候选人名称：\S+', fields)):
        return 'candidates'
    if (title.endswith('结果公告') and fields.startswith('招标方式：公开招标 ')
            and re.search(r'中标人名称：\S+ 中标内容：\S+', fields)):
        return 'award'
    return ''


SOE_AGENT_DEPLOYMENT_SURVEY = 'https://www.eefocus.com/article/1985247.html'


def deployment_stage_measurements(quote, url):
    if url != SOE_AGENT_DEPLOYMENT_SURVEY:
        return openclaw_deployment_sample(quote, url)
    match = re.fullmatch(
        r'央国企Agent应用落地进展 \| (202[56])年 \| 观望学习 (\d+)% \| 探索可研 (\d+)% '
        r'\| 试点速赢 (\d+)% \| 全面推广 (\d+)%', quote or '')
    if not match:
        return []
    values = match.groups()[1:]
    if sum(map(int, values)) != 100:
        return []
    definition = '爱分析央国企智能体应用落地进展图所列该期调研企业'
    return [{'metric': f'{stage}阶段企业占比', 'value': value, 'unit': '%', 'period': match[1],
             'definition': definition, 'geography': '中国大陆', 'is_forecast': False, 'soe_agent_deployment_sample': True}
            for stage, value in zip(('观望学习', '探索可研', '试点速赢', '全面推广'), values)
            if stage in ('试点速赢', '全面推广')]


OPENCLAW_DEPLOYMENT_SURVEY = 'https://pdf.dfcfw.com/pdf/H3_AP202605141822320153_1.pdf#page=41'


def openclaw_deployment_sample(quote, url):
    if url != OPENCLAW_DEPLOYMENT_SURVEY:
        return []
    table = re.fullmatch(
        r'企业OpenClaw采用阶段分布\|公司统一部署/推动，多个部门在用\|([\d.]+)%'
        r'\|公司在试点阶段，少数团队在试用\|([\d.]+)%\|B端全样本n=100',
        re.sub(r'\s+', '', quote), re.I)
    if not table:
        return []
    return [
        {'metric': f'OpenClaw{stage}的受访企业占比', 'value': value, 'unit': '%',
         'period': '2026年报告', 'definition': '增长黑盒与网易智企的B端问卷中OpenClaw采用阶段自报值',
         'geography': '', 'sample_size': '100', 'is_forecast': False, 'openclaw_deployment_sample': True}
        for stage, value in zip(('统一部署或推动且多个部门在用', '处于试点且少数团队试用'), table.groups())
    ]


IDC_XWORK_BENCHMARK = 'https://www.idc.com/resource-center/blog/idc-%E9%A6%96%E5%8F%91xwork%E9%80%9A%E7%94%A8agent-%E5%AE%9E%E6%B5%8B%EF%BC%9A%E5%B8%B8%E8%A7%84%E4%BB%BB%E5%8A%A1%E5%9F%BA%E6%9C%AC%E8%83%BD%E6%89%93%EF%BC%8C%E5%A4%8D%E6%9D%82%E4%BB%BB%E5%8A%A1/'


def idc_xwork_observation(quote, url):
    if url != IDC_XWORK_BENCHMARK:
        return ''
    if (quote.startswith('参评产品在统一模型') and '统一仿真MCP Server' in quote
            and 'TeleAgent因无法配置模型默认使用旗舰模式' in quote):
        return 'test_conditions'
    if quote.startswith('复杂任务') and '大部分产品能花数十分钟至数小时交付，但结果通常不能直接用' in quote:
        return 'complex_deliverables'
    return ''


def xiniu_agent_financing_events(quote, url):
    """Bind the AI Agent bars to the half-years on the published chart."""
    if url != 'https://finance.sina.cn/2026-07-16/detail-inihzmmx8174761.d.html?vt=4':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.fullmatch(r'全国私募股权投资市场热门赛道融资情况（按融资事件数量统计，2025H1VS2026H1，起）'
                         r'\|AIAgent\|(202[56])H1\|(\d+)起', text)
    if not match:
        return []
    return [{'metric': '融资事件数', 'value': match[2], 'unit': '起', 'period': match[1] + '年上半年',
             'definition': '烯牛数据全国私募股权投资市场图中AI Agent赛道融资事件',
             'geography': '中国大陆', 'is_forecast': False, 'xiniu_agent_financing_events': True}]


SHANGHAI_AGENT_TAKEDOWNS_PHASE_TWO = 'https://m.thepaper.cn/newsDetail_forward_33803742'


def shanghai_agent_takedowns(quote, url):
    # Keep each phase tied to the reported platform population.
    if url == SHANGHAI_AGENT_TAKEDOWNS_PHASE_TWO:
        match = re.fullmatch(r'第二阶段专项行动期间，上海属地网站平台共清理违法和不良信息[^。；]{5,70}，下架违规智能体(\d+)个。?', quote)
        if not match:
            return []
        return [{'metric': '下架违规智能体数量', 'value': match[1], 'unit': '个', 'period': '2026年专项行动第二阶段',
                 'definition': '上海属地网站平台下架的违规智能体', 'geography': '上海',
                 'is_forecast': False, 'shanghai_agent_takedowns': True}]
    if url != 'https://www.cac.gov.cn/2026-07/08/c_1785254413025115.htm':
        return []
    scope = '上海市委网信办坚持问题导向，指导17家重点网站平台深入开展自查自纠，累计'
    match = re.search(r'下架违规智能体(\d+(?:\.\d+)?)万余个', quote)
    if not quote.startswith(scope) or not match:
        return []
    return [{'metric': '下架违规智能体数量', 'value': match[1], 'unit': '万余个', 'period': '2026年专项行动第一阶段',
             'definition': '上海重点网站平台自查自纠累计下架的违规智能体', 'geography': '上海',
             'is_forecast': False, 'shanghai_agent_takedowns': True}]


NATIONAL_AI_PRODUCT_ENFORCEMENT = 'https://www.cac.gov.cn/2026-07/06/c_1785081384384987.htm'


def agent_enforcement_measurements(quote, url):
    if url == NATIONAL_AI_PRODUCT_ENFORCEMENT:
        match = re.search(r'第一阶段累计处置违规网站、应用程序、智能体等AI产品(\d+(?:\.\d+)?)万余款，', quote or '')
        if match:
            return [{'metric': '处置的各类违规AI产品数量', 'value': match[1], 'unit': '万余款',
                     'period': '2026年专项行动第一阶段', 'definition': '全国违规网站、应用程序、智能体等AI产品合计',
                     'geography': '中国大陆', 'is_forecast': False, 'national_ai_product_enforcement': True}]
        return []
    return shanghai_agent_takedowns(quote, url)


def industrial_agent_concentration(quote, url):
    """Bind only the leader and top-five share to their original revenue-ranked exhibit."""
    if url != FROST_INDUSTRIAL_AGENT_SHARE:
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.fullmatch(
        r'產業級AI智能體市場排名（按收入計）[，,]中國[，,](20\d{2})年\|市場份額\(%\)\|'
        r'(前五|1\|公司A)\|(\d+(?:\.\d+)?)%', text)
    if not match:
        return []
    metric = 'CR5集中度' if match[2] == '前五' else '首位厂商市场份额'
    return [{'metric': metric, 'value': match[3], 'unit': '%', 'period': match[1],
             'definition': '中国产业级AI智能体市场（按收入计）',
             'geography': '中国', 'is_forecast': False, 'industrial_agent_concentration': True}]


def non_robotic_agent_history(quote, url):
    """Bind observations to the non-robotic row and historical columns of the published chart."""
    if url != FROST_NON_ROBOTIC_CHART:
        return []
    prefix = re.sub(r'\s+', '', FROST_NON_ROBOTIC_ROW) + '|'
    text = re.sub(r'\s+', '', quote)
    if not text.startswith(prefix):
        return []
    cell = text[len(prefix):]
    context = {'definition': '中国无实体机器人形态的智能体市场（以收入计）', 'geography': '中国大陆',
               'is_forecast': False, 'value_nature': 'reported', 'non_robotic_agent_history': True}
    if amount := re.fullmatch(r'(202[0-4])年\s*\|\s*(\d+(?:\.\d+)?)十億元', cell):
        return [{**context, 'metric': '市场规模', 'value': amount[2], 'unit': '十亿元', 'period': amount[1]}]
    if rate := re.fullmatch(r'2020年至2024年\s*\|\s*年複合增長率\s*(\d+(?:\.\d+)?)%', cell):
        return [{**context, 'metric': '复合增长率', 'value': rate[1], 'unit': '%', 'period': '2020—2024'}]
    return []


def raas_project_sample(quote, url):
    if url != 'https://img.jiemian.com/101/original/20260814/178667987997797800.png':
        return []
    match = re.fullmatch(r'RaaS模式项目数占比（2025年\+2026年Q1）\s*\|\s*RaaS项目数占比\s*~(\d+(?:\.\d+)?)%',
                         quote.strip())
    if not match:
        return []
    return [{'metric': 'RaaS项目数占比', 'value': match[1], 'unit': '%', 'period': '2025年及2026年一季度',
             'definition': '艾瑞咨询统计的企业级智能体项目', 'geography': '中国大陆',
             'is_forecast': False, 'comparator': 'approx', 'raas_project_sample': True}]


def agent_collaboration_survey(quote, url):
    """Read the first-half developer survey as self-reported collaboration feedback."""
    if url != 'https://aliyun.github.io/ai-agent-handbook/survey/archive/2026-original.html':
        return []
    match = re.fullmatch(r'受访者反馈的最大痛点是状态与上下文在多\s*Agent\s*协作中衰减，占\s*(\d+(?:\.\d+)?)%[。]?',
                         quote.strip())
    if not match:
        return []
    return [{'metric': '反馈多智能体协作状态与上下文衰减的受访者占比',
             'value': match[1], 'unit': '%', 'period': '2026',
             'definition': '阿里云开发者沙龙调研中该问题的受访者',
             'geography': '中国大陆', 'is_forecast': False,
             'agent_collaboration_survey': True}]


def predicted_service_agent_adoption(quote, url):
    """Keep the named FutureScape population and its proactive customer service use case."""
    from urllib.parse import unquote, urlsplit

    origin = urlsplit(str(url or ''))
    if origin.hostname != 'www.idc.com' or not unquote(origin.path).endswith('idc-futurescape-2026智能体十大预测发布/'):
        return []
    match = re.match(r'到(20\d{2})年[，,](\d+(?:\.\d+)?)%的中国500强企业将运用AI客户服务智能体[，,]主动且个性化地联系客户',
                     re.sub(r'\s+', '', quote))
    if not match:
        return []
    return [{'metric': '采用主动式AI客户服务智能体的企业占比', 'value': match[2], 'unit': '%', 'period': match[1],
             'definition': 'IDC预测范围内的中国500强企业', 'geography': '中国大陆',
             'is_forecast': True, 'service_adoption_forecast': True}]


def diki_agent_cluster(quote, url):
    return (url == 'https://www.10100.com/article/69329981' and quote.strip().removesuffix('。')
            == '从国内格局来看，北京、上海、深圳、杭州是国内AI Agent产业的核心聚集区')


def diki_domestic_agent_count(quote, url):
    """Use the published country subset without inheriting the global totals or stage counts."""
    if url != 'https://www.10100.com/article/69329981':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.search(r'截至(20\d{2}年11月19日)[。；|].{0,120}?中国该赛道.{0,80}?事件数从2024年的\d+起跃升至2025年[（(]1-11月[）)]的(\d+)起', text)
    if not match or 'H-TechData' not in text:
        return []
    return [{'metric': 'AI Agent投融资事件数', 'value': match[2], 'unit': '起',
             'period': f'2025年1至11月（数据截至{match[1]}）',
             'definition': 'H-Tech Data不完全统计中归为中国的AI Agent赛道事件',
             'geography': '中国', 'is_forecast': False, 'diki_domestic_agent_count': True}]


def financing_sample_share(quote, url):
    """Read the agent category only within the publisher's AI application financing sample."""
    from urllib.parse import urlsplit

    if urlsplit(str(url or '')).hostname != 'zhidx.com':
        return []
    text = re.sub(r'\s+', '', quote)
    period = re.search(r'(20\d{2})年上半年中国AI产业链上亿元融资', text)
    application = re.search(r'上半年国内AI产业链上亿元融资中[，,]AI应用方向融资事件最多[，,]共\d+起', text)
    share = re.search(r'在AI应用方向中[^。]{0,105}AIAgent共\d+起[，,]占比(\d+(?:\.\d+)?)%', text)
    if not (period and application and share):
        return []
    return [{'metric': 'AI Agent融资事件占比', 'value': share[1], 'unit': '%', 'period': period[1] + '上半年',
             'definition': '中国超亿元AI应用融资事件样本中划为AI Agent的事件比例',
             'geography': '中国大陆', 'is_forecast': False, 'financing_sample': True}]


def disclosed_private_round(quote, url):
    """Bind the funded entity and the amount of its disclosed completed round."""
    if url != 'https://static.cninfo.com.cn/finalpage/2025-08-20/1224517816.PDF#page=25':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.fullmatch(r'每日互动股份有限公司(20\d{2})年半年度报告全文公司参股的(中数睿智)则完成'
                         r'(\d+(?:\.\d+)?)亿元(A\+)轮融资，此轮融资由鼎晖VGC和北京市人工智能产业投资基金联合领投。?', text)
    if not match:
        return []
    return [{'metric': '融资金额', 'value': match[3], 'unit': '亿元', 'period': match[1],
             'definition': f'{match[2]}{match[4]}轮融资', 'geography': '中国大陆', 'is_forecast': False,
             'financing_round': match[4], 'disclosed_private_round': True}]


def agent_equity_financing(quote, url):
    """Bind disclosed totals to the source's Agentic AI PE/VC series."""
    from urllib.parse import urlsplit

    source = urlsplit(str(url or ''))
    if source.hostname != 'assets.kpmg.com' or not source.path.endswith('/global-tech-report-2026.pdf.coredownload.inline.pdf'):
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.fullmatch(
        r'其中代理式AI(20\d{2})年的融资金额达(\d+(?:\.\d+)?)亿美元，同比增长\d+(?:\.\d+)?%；'
        r'融资数量[\d,]+笔，同比增长\d+(?:\.\d+)?%。'
        r'(20\d{2}年一季度)融资额达(\d+(?:\.\d+)?)亿美元，同比增长\d+(?:\.\d+)?%；'
        r'融资数量[\d,]+笔，同比增长\d+(?:\.\d+)?%。', text)
    if not match:
        return []
    return [{'metric': '融资金额', 'value': value, 'unit': '亿美元', 'period': period,
             'definition': '毕马威所引投中数据的代理式AI PE/VC融资',
             'is_forecast': False, 'agent_equity_financing': True}
            for period, value in ((match[1], match[2]), (match[3], match[4]))]


def modeled_chain_shares(quote, url):
    """Keep each base-period share in the publisher's market composition."""
    from urllib.parse import urlsplit

    if urlsplit(str(url or '')).hostname != 'www.ifenxi.com':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.match(r'爱分析测算结果显示，从市场结构来看，智能体基础设施[^。；]{0,35}份额从(20\d{2})年的'
                     r'(\d+(?:\.\d+)?)%[^；]{0,36}至20\d{2}年的\d+(?:\.\d+)?%；'
                     r'智能体操作系统的占比[^；]{0,40}从(\d+(?:\.\d+)?)%[^；]{0,25}至\d+(?:\.\d+)?%；'
                     r'数字员工和数字劳动力交易生态的占比[^。]{0,35}前者从(\d+(?:\.\d+)?)%[^。]{0,20}至\d+(?:\.\d+)?%，'
                     r'后者从(\d+(?:\.\d+)?)%[^。]{0,20}至\d+(?:\.\d+)?%', text)
    if not match:
        return []
    layers = ('智能体基础设施', '智能体操作系统', '数字员工', '数字劳动力交易生态')
    return [{'metric': layer + '市场规模占比', 'value': value, 'unit': '%', 'period': match[1],
             'definition': '爱分析所列中国企业智能体市场结构测算基期', 'geography': '中国大陆',
             'is_forecast': False, 'comparator': '=', 'value_nature': 'historical_base',
             'chain_layer': layer} for layer, value in zip(layers, match.groups()[1:])]


def listed_offer_proceeds(quote, url, company):
    """Use cash receipt disclosures after listing, not a pre-listing estimate."""
    from industry_claims import public_source_type

    if not company or public_source_type(url) != 'filing':
        return []
    text = re.sub(r'\s+', '', quote)
    match = re.match(r'於(20\d{2}年\d{1,2}月\d{1,2}日)，A類股份已於聯交所主板上市。'
                     r'本公司自全球發售收取所得款項淨額約(\d+(?:\.\d+)?)百萬港元[^。]*。'
                     r'此外，超額配股權獲行使後，[^。]{6,65}收取額外所得款項淨額約(\d+(?:\.\d+)?)百萬港元', text)
    if not match:
        return []
    dimensions = (
        ('全球发售实收净额', '扣除上市开支后的全球发售实收所得', match[2]),
        ('超额配股实收净额', '行使超额配股权后另收的所得款项净额', match[3]),
    )
    return [{'metric': label, 'value': value, 'unit': '百万港元', 'period': match[1][:4],
             'definition': definition, 'listed_issuer': company, 'listing_date': match[1],
             'is_forecast': False, 'comparator': 'approx'} for label, definition, value in dimensions]


MARKETINGFORCE_AGENT_ANNUAL_RESULTS = 'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0430/2026043002573_c.pdf#page=116'


def marketingforce_agent_revenue_recognition(quote, url):
    return (url == MARKETINGFORCE_AGENT_ANNUAL_RESULTS
            and quote.startswith('就智能體一體機業務而言，收入於某一時間點確認。')
            and quote.endswith('履約責任於智能體服務交付並獲客戶驗收後滿足'))


ZHIPU_AGENT_INTERIM_RESULTS = 'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0831/2026083101539.pdf#page=25'


def zhipu_interim_agent_delivery_cost(quote, url):
    return (url == ZHIPU_AGENT_INTERIM_RESULTS and quote.startswith('Enterprise-level Agents | To ensure delivery quality')
            and 'development and delivery costs were made to meet diversified customer needs' in quote)



BAIRONG_AICC_INTERIM = 'https://ir.brgroup.com/media/performance/c_06608ann-20260831%2820260831_2053%29_1788192870199.pdf'
BAIRONG_AICC_BILLING = BAIRONG_AICC_INTERIM + '#page=8'
BAIRONG_AICC_REVENUE = BAIRONG_AICC_INTERIM + '#page=11'


def bairong_aicc_billing(quote, url):
    return (url == BAIRONG_AICC_BILLING
            and (quote or '').removeprefix('样本观察（不能外推行业整体）：').startswith(
                '在物流場景中，本集團按照硅基客服成功完成且無需轉碳基的有效通話次數收費')
            and '實際獲得的服務效果直接掛鈎' in quote)


ALIBABA_2026_SEP_EARNINGS_CALL = (
    'https://data.alibabagroup.com/ecms-files/1508695866/e5b880c7-446b-454b-8371-592fbeeed571/'
    'CN%20Sep%202026%20Q%20-%20Alibaba%20Earnings%20Call.pdf'
)


def qwen_ecommerce_paid_share(quote, url):
    return (str(url or '').split('#', 1)[0] == ALIBABA_2026_SEP_EARNINGS_CALL
            and '千问办公推出电商版，付费电商类用户占比持续提升' in re.sub(r'\s+', '', quote or ''))


def issuer_product_financials(quote, url):
    """Bind filed product revenue and margin to the issuer and period in the passage."""
    from industry_claims import public_source_type

    if url == BAIRONG_AICC_REVENUE:
        match = re.fullmatch(
            r'AICC業務收入由截至(20\d{2})年6月30日止六個月人民幣([\d.]+)百萬元增加\d+(?:\.\d+)?%'
            r'至截至(20\d{2})年6月30日止六個月人民幣([\d.]+)百萬元。?',
            re.sub(r'\s+', '', quote))
        if match:
            return [{'metric': 'AICC业务收入', 'value': value, 'unit': '百万元', 'period': f'{year}年上半年',
                     'definition': '百融智能AICC业务', 'issuer_product_revenue': True, 'is_forecast': False}
                    for year, value in (match.groups()[:2], match.groups()[2:])]
        return []
    if public_source_type(url) != 'filing':
        return []
    row = ' '.join(quote.split())
    if url == ZHIPU_AGENT_INTERIM_RESULTS and row.startswith('Enterprise-level Agents | The gross profit margin'):
        period_value = re.search(
            r'decreased from (\d+\.\d+)% for the six months ended June 30, (20\d{2}) to '
            r'(\d+\.\d+)% for the six months ended June 30, (20\d{2})', row)
        if period_value:
            return [{'metric': '毛利率', 'value': value, 'unit': '%', 'period': f'{year}年上半年',
                     'definition': '企业级智能体业务', 'issuer_product_margin': True, 'is_forecast': False,
                     'comparator': '='} for value, year in (period_value.groups()[:2], period_value.groups()[2:])]
    retail = re.fullmatch(r'青岛酷特智能股份有限公司(20\d{2})年半年度报告全文 营业收入 营业成本 毛利率 '
                          r'(AI智能体产品及服务) [\d,]+\.\d{2} [\d,]+\.\d{2} (\d+\.\d+)%', row)
    education = re.fullmatch(
        r'截至6月30日止六個月 項目 (20\d{2})年毛利 \1年毛利率 (20\d{2})年毛利 \2年毛利率 '
        r'（人民幣千元） \(%\) （人民幣千元） \(%\) '
        r'(AI智能體及虛實場景)註2 [\d,]+ (\d+\.\d+)% [\d,]+ (\d+\.\d+)%', row)
    if retail or education:
        values = ((retail[1], retail[3]),) if retail else ((education[1], education[4]), (education[2], education[5]))
        definition = retail[2] if retail else education[3]
        return [{'metric': '毛利率', 'value': value, 'unit': '%', 'period': f'{year}年上半年',
                 'definition': definition, 'issuer_product_margin': True, 'is_forecast': False,
                 'comparator': '='} for year, value in values]
    text = re.sub(r'\s+', '', quote)
    appliance = re.search(r'(截至20\d{2}年\d{1,2}月\d{1,2}日止六個月)'
                          r'本集團新增的(智能體一體機業務)毛利率為(\d+(?:\.\d+)?)%', text)
    if appliance:
        return [{'metric': '毛利率', 'value': appliance[3], 'unit': '%', 'period': appliance[1],
                 'definition': appliance[2], 'issuer_product_margin': True, 'is_forecast': False,
                 'comparator': '='}]
    amount = r'人民[幣币](\d+(?:\.\d+)?)百[萬万]元'
    revenue = re.match(rf'(企業級智能體)收入由20\d{{2}}年的{amount}增至(20\d{{2}})年的{amount}', text)
    if revenue:
        return [{'metric': '企业级智能体收入', 'value': revenue[4], 'unit': '百万元',
                 'period': revenue[3], 'definition': revenue[1] + '業務',
                 'issuer_product_revenue': True, 'is_forecast': False, 'comparator': '='}]
    margin = re.match(rf'(企業級智能體業務)的毛利潤由20\d{{2}}年的{amount}增至20\d{{2}}年的{amount}[，,]'
                      r'同比增長\d+(?:\.\d+)?%[，,]毛利率由20\d{2}年的\d+(?:\.\d+)?%'
                      r'(?:略微)?上升至(20\d{2})年的(\d+(?:\.\d+)?)%', text)
    if margin:
        return [{'metric': '毛利率', 'value': margin[5], 'unit': '%', 'period': margin[4],
                 'definition': margin[1], 'issuer_product_margin': True, 'is_forecast': False,
                 'comparator': '='}]
    return []


def issuer_metrics(quote, url, named_company):
    revenue = issuer_revenue(quote, url, named_company)
    return [revenue] if revenue else issuer_concentration(quote, url, named_company)


def metric_period_region(quote, metric, value, unit):
    """Use the local metric/value block; a later global ambition is not geography."""
    if metric in {'板块涨幅', '上证涨幅'}:
        day = re.match(r'\s*(20\d{2}-\d{2}-\d{2})\s*板块涨幅[：:]', quote)
        if day:
            region = '中国大陆' if re.search(r'上证(?:指数)?涨幅', quote) else ''
            return day[1], region
    compound = compound_market_number(quote, metric, value, unit)
    if compound:
        return compound['period'], compound['geography']
    text = re.sub(r'\s+', '', quote)
    from industry_research import NUMBER_PATTERN, number_key
    for anchor in re.finditer(re.escape(re.sub(r'\s+', '', metric)), text):
        tail = text[anchor.end():]
        number = next((n for n in re.finditer(NUMBER_PATTERN, tail) if n.start() <= 100
                       and number_key(n[0]) == number_key(str(value) + unit)), None)
        if not number:
            continue
        earlier = list(re.finditer(NUMBER_PATTERN, tail[:number.start()]))
        endpoint = metric_endpoint_period(quote, metric, value, unit)
        if earlier and not endpoint and not re.fullmatch(r'(?:增长|增|升|提高|下降|减少)(?:至|到)20\d{2}年(?:的)?', tail[earlier[-1].end():number.start()]):
            continue
        # A numbered roadmap stage such as "第一步到2020年" is part of this block.
        start = max(text.rfind('。', 0, anchor.start()), text.rfind(';', 0, anchor.start()), text.rfind('；', 0, anchor.start())) + 1
        prefix = text[start:anchor.end() + number.start()]
        from industry_passages import temporal_years
        years = temporal_years(prefix)
        regions = {'我国':'中国大陆', '全国':'中国大陆', '中国大陆':'中国大陆', '中国':'中国大陆', '全球':'全球', '美国':'美国', '欧洲':'欧洲', '欧盟':'欧盟'}
        matches = list(re.finditer('|'.join(regions), prefix))
        region = regions[matches[-1][0]] if matches else ''
        # Reject a region token merely describing companies ("全球领先企业").
        if matches and re.match(r'(?:领先|骨干|头部|一流).{0,8}(?:企业|公司)', prefix[matches[-1].end():]):
            region = ''
        months = re.findall(r'(20\d{2})年(1[0-2]|0?[1-9])月', prefix) if metric == '访问量' else []
        month = f'{months[-1][0]}-{int(months[-1][1]):02d}' if months else ''
        quarter = re.match(r'(截至20\d{2}年\d{1,2}月\d{1,2}日止季度|20\d{2}年第[一二三四]季度)[，,]', prefix)
        half_year = re.search(r'(截至20\d{2}年\d{1,2}月\d{1,2}日止(?:六個月|六个月|半年))', prefix)
        return (endpoint or (quarter[1] if quarter else '') or (half_year[1] if half_year else '')
                or month or (years[-1] if years else ''), region)
    return '', ''


TASK_PATTERNS = {
    '产业链分层': r'上游.{0,180}中游.{0,180}下游',
    '技术测试条件': r'测试环境|统一硬件|统一软件|量化精度|测试模型|测试条件|统一.{0,6}基准',
    '技术性能': r'吞吐量|token/s|响应延迟|首\s*token|推理成功率',
    '技术成本': r'单位.{0,15}成本|计费|单价|每.{0,10}元',
}


def passage_tasks(fact):
    text = str(fact.get('evidence_quote') or fact.get('fact') or '')
    return {name for name, pattern in TASK_PATTERNS.items() if re.search(pattern, text, re.I)}
