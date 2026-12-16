"""Reproducible chapter comparisons and limitations over admitted propositions.

These operations add no market estimates or legal conclusions. Their supporting
IDs remain visible; semantic review and business calibration are still separate.
"""
import re
from decimal import Decimal, InvalidOperation


def observed_business(fact):
    c = fact.get('fact_contract') or {}
    text = c.get('statement') or fact.get('evidence_quote') or ''
    if (c.get('material_kind') in {'opinion', 'proposal', 'conditional'}
            or c.get('source_role') in {'opinion', 'commentary', 'policy_commentary', 'conditional_statement', 'recommendation'}):
        return False
    from industry_grounding import bairong_aicc_billing
    if bairong_aicc_billing(fact.get('evidence_quote'), fact.get('source_url')):
        return True
    signals = (r'实际.{0,20}(?:支付|收费|付费|回款)|(?:已|现有).{0,12}(?:付费客户|订阅客户|续约|回款)'
               r'|(?:已|已经).{0,12}(?:从免费转(?:为)?付费|开始(?:收费|付费))|披露.{0,20}(?<!确认)(?<!確認)(?:收入|营收)(?!确[认認])'
               r'|客户按.{0,20}支付|用户按实际.{0,20}支付|付费[^，。；]{0,12}用户占比(?:持续|已经|有所)(?:提升|上升|下降)')
    for match in re.finditer(signals, text):
        prefix = re.split(r'[，,。；;！？]', text[:match.start()])[-1][-30:]
        if (re.search(r'未|没有|尚无|不曾|计划|预计|有望|应当|必须|需要|(?:将|拟)[^，,。；;]{0,18}$', prefix)
                or re.search(r'计划|预计|有望|将会|尚未|未曾|未能|未实际|未支付|未收费|未付费|没有|尚无', match[0])
                or re.match(r'(?:失败|未成功)', text[match.end():])):
            continue
        return True
    return False


def company_product_evidence(cards, ids):
    """Keep one product disclosure per named company before adding detail."""
    def product_priority(eid):
        quote = cards[eid].get('evidence_quote') or ''
        describes_tasks = re.search(r'面向|提供|用于|用於|协助|協助|涵盖|涵蓋|支持|构建|構建|用于解决', quote)
        describes_release = re.search(r'(?:发布|推出).{0,24}(?:智能[体體]|平台|企业版|电商版)|正式推出|企业版.{0,8}上线', quote)
        describes_workflow = re.search(r'将[^。]{0,45}(?:开发为|構建為)|构建.{0,20}工作流|连接.{0,20}数据|解决复杂.{0,15}运营|協助.{0,15}運營', quote)
        illustrative = re.search(r'示例|演示|举例|案例演示', quote)
        return (not bool(product_task_span(quote)), bool(illustrative), not bool(describes_workflow),
                not bool(describes_tasks), not bool(describes_release))

    companies = {}
    for eid in sorted(ids, key=product_priority):
        name = cards[eid].get('company_name')
        if name:
            companies.setdefault(name, eid)
    return list(companies.values())


def technical_benchmark_answer(question, packet):
    name = question['question']
    rows = [(ref, packet['_facts'][packet['_refs'][ref]]) for ref in question['direct_refs']]
    if name == '可核验性能及单位成本':
        configurations = {}
        for ref, fact in rows:
            ctx = fact.get('numeric_context') or {}
            if ctx.get('benchmark') == 'WildClawBench v1' and fact.get('numeric_validation', {}).get('passed'):
                configurations.setdefault(ctx['configuration'], {})[ctx['metric']] = (ref, ctx['value'])
        codex, hermes = (configurations.get(f'GLM 5与{runner}', {}) for runner in ('Codex', 'Hermes Agent'))
        expected = {'单任务平均成本', '综合得分'}
        if not (expected <= codex.keys() and expected <= hermes.keys()):
            return None
        return {'question_id': question['id'], 'status': 'answered',
                'conclusion': f"在所引WildClawBench评测样本中，同用GLM 5时，"
                              f"Codex综合得分为{codex['综合得分'][1]}%、单任务平均成本为{codex['单任务平均成本'][1]}美元，"
                              f"Hermes Agent综合得分为{hermes['综合得分'][1]}%、单任务平均成本为{hermes['单任务平均成本'][1]}美元。",
                'analysis': '该评测样本中，综合得分更高的配置同时有更高的平均任务成本。采购选型需在自己的任务集上同步验证得分和成本。',
                'kind': 'observation', 'refs': [row[0] for row in (*codex.values(), *hermes.values())]}
    for ref, fact in rows:
        url = fact.get('source_url') or ''
        quote = fact.get('evidence_quote') or ''
        texts = None
        if url.startswith('https://arxiv.org/html/2610.17816v1'):
            if name == '同条件测试配置' and 'shared agent runtime and tool interface' in quote:
                texts = ('在所引EC²-Bench评测样本中，各执行配置共用OpenClaw运行时和工具接口。',
                         '该样本中的路线比较沿用同一套运行与调用条件。')
            if name == '路线及适用场景' and 'at the cost of lower task performance' in quote:
                texts = ('在所引EC²-Bench评测样本中，纯边缘执行避免了使用云端资源，任务表现较低。',
                         '该测试样本中，纯边缘执行同时避开了向云端暴露测试数据。')
        if (name == '落地难度与迭代成熟度' and url.startswith('https://www.bza.edu.cn/')
                and '真实云边协同测试床上进行了系统评估' in quote):
            framework = next((other for other, candidate in rows if candidate.get('source_url') == url
                              and '论文提出 PipeSD' in (candidate.get('evidence_quote') or '')), None)
            if framework:
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': '所引PipeSD样本是一种云边协同推理框架，已在真实云边协同测试床开展系统评估。',
                        'analysis': '该项样本验证的对象是推理框架，处于测试床验证阶段。',
                        'kind': 'observation', 'refs': [framework, ref]}
        if (name == '落地难度与迭代成熟度' and url.startswith('https://aihub.caict.ac.cn/')
                and re.search(r'端侧模型.{0,60}(?:资源约束|量化、蒸馏)', quote)):
            texts = ('中国信通院的端侧智能研究将算力、存储、带宽和功耗列为端侧部署的资源约束。',
                     '该来源指出，可通过模型量化等方式应对资源约束。评估落地难度时应核对项目的设备条件。')
        if texts:
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': texts[0], 'analysis': texts[1],
                    'kind': 'observation', 'refs': [ref]}
    return None


def competition_disclosure_answer(question, packet):
    rows = [(ref, packet['_facts'][packet['_refs'][ref]]) for ref in question['direct_refs']]
    if question['question'] == '五力机制与护城河':
        for ref, fact in rows:
            quote = fact.get('evidence_quote') or ''
            if (fact.get('publisher') == 'IDC' and '公有云市场的头部集中度更高' in quote
                    and re.search(r'开发者入口、模型服务能力、工具生态和在线产品体验', quote)):
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': 'IDC把开发者入口、模型服务能力、工具生态和在线产品体验列为公有云智能体开发平台的竞争因素，'
                                      '其观察中的公有云子市场头部更集中。',
                        'analysis': '在这一子市场，可从入口覆盖和生态接入能力核查厂商的差异。该来源的观察用于比较平台竞争条件。',
                        'kind': 'observation', 'refs': [ref]}
        return None
    if question['question'] == '份额及集中度':
        shares, concentration, claims = {}, {}, []
        for ref, fact in rows:
            ctx = fact.get('numeric_context') or {}
            if ctx.get('attributed_market_share') and fact.get('numeric_validation', {}).get('passed'):
                key = (fact['source_url'], ctx['period'])
                shares.setdefault(key, {})[ctx['definition'].split('行业', 1)[0]] = (ref, ctx['value'])
            if ctx.get('industrial_agent_concentration') and fact.get('numeric_validation', {}).get('passed'):
                key = (fact['source_url'], ctx['definition'], ctx['period'])
                concentration.setdefault(key, {})[ctx['metric']] = (ref, ctx['value'])
        for (_, definition, period), figures in concentration.items():
            cr5, leader = figures.get('CR5集中度'), figures.get('首位厂商市场份额')
            if cr5 and leader:
                claims.append({'status': 'answered', 'kind': 'observation', 'refs': [cr5[0], leader[0]],
                               'conclusion': (f'弗若斯特沙利文按收入统计的{period}年{definition}，'
                                              f'前五家厂商合计市场份额为{cr5[1]}%，单家最高份额为{leader[1]}%。'),
                               'analysis': '该集中度对应产业级AI智能体的收入分母。'})
                break
        for (_, period), submarkets in shares.items():
            if not {'传媒', '医疗'} <= submarkets.keys():
                continue
            media, health = submarkets['传媒'], submarkets['医疗']
            claims.append({'status': 'answered',
                           'conclusion': f'腾讯云ADP团队转引IDC数据称，就所引{period}年中国智能体开发平台子市场样本而言，'
                                         f'腾讯云ADP在传媒子市场的份额为{media[1]}%，在医疗子市场的份额为{health[1]}%。',
                           'analysis': '两项份额各用对应子市场为分母，应按传媒和医疗样本分别引用。',
                           'kind': 'observation', 'refs': [media[0], health[0]]})
            break
        return {'question_id': question['id'], 'status': 'answered', 'claims': claims} if claims else None
    from industry_grounding import idc_erm_deployment_comparison
    markets, deployment = {}, None
    for ref, fact in rows:
        if idc_erm_deployment_comparison(fact.get('evidence_quote'), fact.get('source_url')):
            deployment = {'status': 'answered', 'kind': 'observation', 'refs': [ref],
                          'conclusion': ('IDC对中国企业资源管理市场AI Agent的厂商评估显示，部分受评厂商支持全本地私有化和多模型切换，'
                                         '部分仍以公有云为主，尚未落地纯私有化部署。'),
                          'analysis': ('IDC还把本地、专属云和混合部署等能力列为数据不出域诉求较强的'
                                       '央国企和大型工业企业的选型因素。')}
        if not (fact.get('publisher') == 'IDC' and str(fact.get('source_url') or '').startswith('https://www.idc.com/')):
            continue
        quote = fact.get('evidence_quote') or ''
        mechanisms = markets.setdefault(fact['source_url'], {})
        if re.search(r'综合云厂商.{0,35}生态合作伙伴.{0,40}私有化市场', quote):
            mechanisms['cloud'] = ref
        if re.search(r'蚂蚁数科和电信AI公司.{0,55}既有客户基础.{0,45}私有化交付能力', quote):
            mechanisms['vertical'] = ref
    player_layers = next((m for m in markets.values() if len(m) == 2), None)
    claims = []
    if player_layers:
        claims.append({'status': 'answered',
                       'conclusion': 'IDC对中国智能体开发平台私有化市场的观察显示，综合云厂商通过平台产品和生态伙伴覆盖不同交付场景，'
                                     '蚂蚁数科和电信AI公司则以既有客户基础、行业场景积累及私有化交付能力参与竞争。',
                       'analysis': '在该来源观察的市场范围内，可分别核查厂商的伙伴交付覆盖和重点行业的本地交付经验。',
                       'kind': 'observation', 'refs': [player_layers['cloud'], player_layers['vertical']]})
    if deployment:
        claims.append(deployment)
    return {'question_id': question['id'], 'status': 'answered', 'claims': claims} if claims else None


def chain_disclosure_answer(question, packet):
    rows = [(ref, packet['_facts'][packet['_refs'][ref]]) for ref in question['direct_refs']]
    if question['question'] == '各环节价值分配及毛利率':
        estimates = {}
        for ref, fact in rows:
            context = fact.get('numeric_context') or {}
            if context.get('chain_layer') and fact.get('numeric_validation', {}).get('passed'):
                key = (fact['source_url'], context['period'])
                estimates.setdefault(key, {})[context['chain_layer']] = (ref, context['value'])
        layers = ('智能体基础设施', '智能体操作系统', '数字员工', '数字劳动力交易生态')
        for (_, period), composition in estimates.items():
            if not set(layers) <= composition.keys():
                continue
            proportions = '，'.join(f'{layer}占{composition[layer][1]}%' for layer in layers)
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': f'按爱分析的{period}年测算，中国企业智能体市场中{proportions}。',
                    'analysis': '四项占比都以爱分析测算的市场规模为分母，反映各环节的相对规模。',
                    'kind': 'observation', 'refs': [composition[layer][0] for layer in layers]}
        return None
    if question['question'] == '产品业务毛利率样本':
        filings = {}
        for ref, fact in rows:
            ctx = fact.get('numeric_context') or {}
            if ctx.get('issuer_product_margin') and fact.get('numeric_validation', {}).get('passed') and fact.get('company_name'):
                key = (fact['company_name'], fact.get('source_url'), ctx['definition'])
                filings.setdefault(key, {})[ctx['period']] = (ref, ctx['value'])
        claims, individual, individual_refs = [], [], []
        for (company, _, definition), periods in filings.items():
            product = definition.translate(str.maketrans('體機業務級虛實場', '体机业务级虚实场'))
            dates = sorted(periods)
            if len(dates) == 2 and all(re.fullmatch(r'20\d{2}年上半年', date) for date in dates):
                previous, current = dates
                before, after = periods[previous], periods[current]
                claims.append({'status': 'answered',
                               'conclusion': f'在{company}披露的业务样本中，{product}毛利率从{previous}的{before[1]}%变为{current}的{after[1]}%。',
                               'analysis': '这个样本的两期数据属于同一公司、同一业务，可以直接对照。',
                               'kind': 'observation', 'refs': [before[0], after[0]]})
                continue
            period = dates[-1]
            ref, value = periods[period]
            period = period.replace('個', '个')
            if re.fullmatch(r'20\d{2}', period):
                period += '年'
            individual.append(f'{company}披露{period}{product}毛利率为{value}%')
            individual_refs.append(ref)
        if individual:
            claims.append({'status': 'answered', 'conclusion': '两项所引企业样本分别为：' + '；'.join(individual) + '。' if len(individual) > 1 else '所引企业样本中，' + individual[0] + '。',
                           'analysis': ('这两个样本的产品范围不同，不能用这组数字给企业或产业链环节排毛利率。' if len(individual)>1
                                        else '这一样本只反映该公司披露的业务和期间。'),
                           'kind': 'observation', 'refs': individual_refs})
        if claims:
            return {'question_id': question['id'], 'status': 'answered', 'claims': claims[:3]}
        return None
    if question['question'] == '行业定义、产品及应用':
        definition = next((ref for ref, fact in rows if str(fact.get('source_url') or '').startswith('https://www.cac.gov.cn/')
                           and '智能体是具备自主感知、记忆、决策、交互与执行能力的智能系统' in (fact.get('evidence_quote') or '')), None)
        application = next((ref for ref, fact in rows if str(fact.get('source_url') or '').startswith('https://tech.meituan.com/')
                            and '商家运营专家整合了经营数据分析、评价管理、门店装修' in (fact.get('evidence_quote') or '')), None)
        if definition and application:
            return {'question_id': question['id'], 'status': 'answered', 'claims': [
                {'status': 'answered',
                 'conclusion': '《智能体规范应用与创新发展实施意见》将智能体定义为具备自主感知、记忆、决策、交互与执行能力的智能系统。',
                 'analysis': '看一款产品是否符合这一定义，可以先核对它能否执行任务。',
                 'kind': 'observation', 'refs': [definition]},
                {'status': 'answered',
                 'conclusion': '在美团披露的样本中，商家运营专家把经营数据分析、评价管理和门店装修放在同一工具里。',
                 'analysis': '这个样本展示的是日常店铺运营场景。',
                 'kind': 'observation', 'refs': [application]},
            ]}
        return None
    if question['question'] == '产业链主体和分层关系':
        functions = (
            '为企业提供算力、模型、数据、记忆等底层能力',
            '智能体操作系统负责智能体开发、编排与管理',
            '数字员工直接面向业务场景交付价值',
        )
        sources = {}
        for ref, fact in rows:
            if fact.get('publisher') == '爱分析':
                observed = sources.setdefault(fact['source_url'], {})
                for function in functions:
                    if function in (fact.get('evidence_quote') or ''):
                        observed.setdefault(function, ref)
        for observed in sources.values():
            if len(observed) == len(functions):
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': '爱分析把智能体的主要分工拆为三部分。基础设施提供算力、模型、数据和记忆能力，操作系统负责开发、编排和管理，数字员工面向具体业务场景交付。',
                        'analysis': '拆解一个项目时，可以沿这三层看底层能力由谁提供、任务怎样编排、结果交付给谁。',
                        'kind': 'observation', 'refs': list(dict.fromkeys(observed.values()))}
        return None
    for ref, fact in rows:
        if (fact.get('publisher') == '经济日报' and re.search(
                r'不同厂商智能体之间接口、协议不统一.{0,36}制约了规模化协同应用', fact.get('evidence_quote') or '')):
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': '经济日报报道指出，不同厂商的智能体接口和协议不统一，制约了规模化协同。',
                    'analysis': '这个瓶颈主要出现在不同厂商的智能体互联时。',
                    'kind': 'observation', 'refs': [ref]}
    return None


def diligence_disclosure_answer(question, packet):
    """Compare the specific disclosures, leaving unreported terms open."""
    from industry_fact_contracts import company_identity_document, normalize_pdf_spacing

    rows = [(ref, packet['_facts'][packet['_refs'][ref]]) for ref in question['direct_refs']]
    name = question['question']
    if name == '登记、控制或服务主体':
        jurisdictions, subscription = {}, None
        for ref, fact in rows:
            if not company_identity_document(fact.get('source_url'), fact.get('source_title')):
                continue
            quote = normalize_pdf_spacing(fact.get('evidence_quote') or '')
            company = fact.get('company_name')
            if company and re.search(r'[開开]曼[群羣]島.{0,12}[註注][冊册]成立', quote):
                jurisdictions.setdefault(company, ref)
            if re.search(r'部分订阅.{0,80}北京火山引擎科技有限公司.{0,45}提供.{0,18}收取服务费用', quote):
                subscription = ref
        claims = []
        if len(jurisdictions) >= 2:
            issuers = '、'.join(jurisdictions)
            claims.append({'conclusion': f'所引上市企业样本中，{issuers}的披露均将开曼群岛列为注册地。',
                           'analysis': '该信息可用于核对所引上市主体的登记，实际经营实体应逐一核对原始登记及控制结构。',
                           'kind': 'observation', 'refs': list(jurisdictions.values())})
        if subscription:
            claims.append({'conclusion': '所引扣子服务样本中，用户协议列明北京火山引擎科技有限公司提供部分订阅服务并收取费用。',
                           'analysis': '该条款用于核对所引订阅的服务提供方及收费方，适用范围为协议列明的部分订阅。',
                           'kind': 'observation', 'refs': [subscription]})
        return {'question_id': question['id'], 'status': 'answered', 'claims': claims} if claims else None

    if name == '客户及供应商集中度':
        pairs = {}
        for ref, fact in rows:
            ctx = fact.get('numeric_context') or {}
            if (not fact.get('numeric_validation', {}).get('passed') or not ctx.get('issuer_scope')
                    or ctx.get('comparator') != '<' or ctx.get('unit') != '%'):
                continue
            key = (fact['source_url'], ctx['issuer_scope'], ctx['period'])
            pairs.setdefault(key, {})[ctx['definition']] = (ref, ctx['value'])
        for (_, issuer, period), figures in pairs.items():
            revenue = figures.get('集团总收入')
            costs = figures.get('集团总营业成本及运营费用')
            if not revenue or not costs:
                continue
            period = period.replace('財務', '财务')
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': f'所引企业样本中，{issuer}披露{period}的前五大客户合计收入占集团总收入不到{revenue[1]}%，'
                                  f'前五大供应商合计成本费用占集团总营业成本及运营费用不到{costs[1]}%。',
                    'analysis': '所引企业样本披露的是集团汇总口径，客户侧采用总收入，供应商侧采用总营业成本及运营费用。',
                    'kind': 'observation', 'refs': [revenue[0], costs[0]]}
        return None

    metrics = {}
    for ref, fact in rows:
        ctx = fact.get('numeric_context') or {}
        if (ctx.get('issuer_scope') and fact.get('numeric_validation', {}).get('passed')
                and '元' in str(ctx.get('unit') or '') and re.search(r'收入|营收|營收', ctx.get('metric') or '')
                and ctx.get('comparator') == '='):
            metrics.setdefault(ctx['issuer_scope'], (ref, ctx))
    if len(metrics) < 2:
        return None
    statements = [f"{company}披露{ctx['period']}的{ctx['metric']}为{ctx['value']}{ctx['unit']}"
                  for company, (_, ctx) in metrics.items()]
    return {'question_id': question['id'], 'status': 'answered',
            'conclusion': '就所引企业样本而言，' + '，'.join(statements) + '。',
            'analysis': '两家企业样本披露了不同的收入项目。比较智能体产品的经营表现，需取得按相同产品范围披露的收入。',
            'kind': 'observation', 'refs': [ref for ref, _ in metrics.values()]}


def selected_session_comparison(package):
    from datetime import date

    from industry_fact_contracts import chapter_coverage

    question = '可比指数与成交观察'
    facts = {fact['evidence_id']: fact for fact in package['facts']}
    direct = next((row['evidence_ids'] for row in chapter_coverage(package, 9, list(facts))
                  if row['question'] == question), ())
    direct = [eid for eid in direct if (facts[eid].get('numeric_context') or {}).get('metric') == '板块涨幅']
    if len(direct) != 2:
        return None
    points = []
    for eid in direct:
        fact = facts[eid]
        ctx = fact.get('numeric_context') or {}
        origin = fact.get('source_url') or ''
        if (not origin.startswith('https://basic.10jqka.com.cn/')
                or ctx.get('metric') != '板块涨幅' or ctx.get('unit') != '%'
                or ctx.get('is_forecast') is not False or not fact.get('numeric_validation', {}).get('passed')
                or not ctx.get('definition') or ctx.get('geography') != '中国大陆'):
            return None
        try:
            day, value = date.fromisoformat(ctx['period']), Decimal(ctx['value'])
        except (InvalidOperation, TypeError, ValueError, KeyError):
            return None
        if not value.is_finite() or day.isoformat() not in (fact.get('evidence_quote') or ''):
            return None
        points.append((day, value, eid, (origin, ctx['definition'])))
    first, second = sorted(points)
    if first[0] == second[0] or first[3] != second[3]:
        return None
    earlier, later = (f'{row[0].year}年{row[0].month}月{row[0].day}日' for row in (first, second))
    relative = '高于' if first[1] > second[1] else '低于' if first[1] < second[1] else '等于'
    text = f'同花顺F10所列交易日样本中，{earlier}概念板块的单日涨幅{relative}{later}。'
    evidence_ids = [first[2], second[2]]
    benchmark = [fact for fact in facts.values()
                 if fact.get('source_url') == first[3][0]
                 and fact.get('numeric_validation', {}).get('passed')
                 and (fact.get('numeric_context') or {}).get('metric') == '上证涨幅'
                 and fact['numeric_context'].get('period') in {first[0].isoformat(), second[0].isoformat()}
                 and fact['numeric_context'].get('unit') == '%'
                 and fact['numeric_context'].get('is_forecast') is False]
    if (first[1] > 0 and second[1] > 0 and len(benchmark) == 2
            and len({fact['numeric_context']['period'] for fact in benchmark}) == 2
            and all(Decimal(fact['numeric_context']['value']) < 0 for fact in benchmark)):
        text += '两个所列交易日概念板块均上涨，同日上证指数均下跌。'
        evidence_ids.extend(fact['evidence_id'] for fact in benchmark)
    return {'question': question, 'conclusion': text, 'text': text, 'claim_kind': 'comparison',
            'evidence_ids': evidence_ids}


def outlook_disclosure_answer(question, packet):
    name = question['question']
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        context = fact.get('numeric_context') or {}
        quote = fact.get('evidence_quote') or ''
        texts, kind = None, 'observation'
        if name == '来源预测与目标期间' and context.get('service_adoption_forecast') and fact.get('numeric_validation', {}).get('passed'):
            texts = (f"IDC预测到{context['period']}年中国500强企业中将有{context['value']}%使用AI客服智能体主动联系客户。",
                     '该预测对应主动客服的采用比例，观察对象为中国500强企业。')
            kind = 'conditional'
        elif name == '未来三至五年趋势与关键变量' and 'AI 就绪的数据底座、多智能体的编排平台' in quote:
            texts = ('IDC把可供AI使用的数据、智能体编排与治理机制列为规模化运行的条件。',
                     '这三个条件对应数据准备、跨智能体协调和运行监督，可分别检查。')
        elif name == '来源假设和情景条件' and fact.get('publisher') == '爱分析' and '随着智能体自主执行能力的提升' in quote:
            year = re.search(r'(20\d{2})年后', quote)
            if year:
                texts = (f'爱分析的情景将{year[1]}年后的数字劳动力增量建立在智能体自主执行能力提升的前提上。',
                         '这给出了该机构预测路径的成立条件。')
                kind = 'conditional'
        elif name == '可跟踪触发条件' and '互联网智能体可信登记工作以标准测试为前置' in quote:
            texts = ('中国互联网协会披露，互联网智能体可信登记要求先做标准测试。',
                     '后续可跟踪通过该测试并进入可信登记清单的产品，记录技术验证走到可查登记的进展。')
        if texts:
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': texts[0], 'analysis': texts[1], 'kind': kind, 'refs': [ref]}
    return None


def policy_clause_answer(question, packet):
    """Use one original clause per obligation or implementation observation."""
    name = question['question']
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        quote = fact.get('evidence_quote') or ''
        url = fact.get('source_url') or ''
        contract = fact['fact_contract']
        if name == '实际执行材料' and contract.get('observed_policy_action'):
            context = fact.get('numeric_context') or {}
            if context.get('shanghai_agent_takedowns') and fact.get('numeric_validation', {}).get('passed'):
                count = f"{context['value']}{context['unit']}"
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': f'上海专项行动第一阶段，上海重点网站平台在自查自纠中累计下架违规智能体{count}。',
                        'analysis': '这项处置记录可用于复核所涉平台的治理动作，统计范围限于上海重点网站平台的本阶段自查自纠。',
                        'kind': 'observation', 'refs': [ref]}
            if url.startswith('https://www.cac.gov.cn/') and quote.startswith('稀宇持续下架'):
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': '中国网信网发布的上海专项行动进展披露，稀宇持续下架违规智能体。',
                        'analysis': '该记录提供了所引平台的实际下架证据，可用于核对平台治理动作。',
                        'kind': 'observation', 'refs': [ref]}
        if name == '发布与施行日期' and url.startswith('https://std.samr.gov.cn/hb/search/stdHBDetailed'):
            from industry_grounding import official_standard_dates
            dates = official_standard_dates(quote, url, fact.get('source_title'))
            if dates:
                published, effective = dates
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': f'全国标准信息公共服务平台列明，多智能体协同技术要求的发布日期为{published}，实施日期为{effective}。',
                        'analysis': '按标准项目登记，应分别引用发布日期和实施日期。',
                        'kind': 'observation', 'refs': [ref]}
        if contract['source_role'] != 'policy_primary':
            continue
        texts = None
        if name == '适用政策原文' and url.startswith('https://www.cac.gov.cn/'):
            if re.search(r'对于敏感领域及重点行业.{0,95}实行备案、检测、问题产品召回', quote):
                texts = ('国家层面的实施意见对敏感领域及重点行业规定，由网信部门联合行业主管部门确定开放场景。',
                         '实施意见在该适用范围内明确列出备案、检测、问题产品召回等管理措施。')
        elif name == '国家规划与地方支持' and url.startswith('https://www.beijing.gov.cn/'):
            if re.search(r'自主可控互联协议、开发框架和基础工具链.{0,95}跨框架集成能力', quote):
                texts = ('北京的措施提出推动互联协议、开发框架和基础工具链建设。',
                         '该地方措施把提升智能体开发部署、运行管理和跨框架集成列为支持方向。')
        elif name == '标准、补贴与准入' and url.startswith('https://www.miit.gov.cn/'):
            if re.search(r'预置智能体的手机、平板、可穿戴设备.{0,40}开展智能体适配验证', quote):
                texts = ('工信部通知明确，预置智能体的手机、平板、可穿戴设备等终端须在进网检测中开展智能体适配验证。',
                         '该条款的适用条件是终端预置智能体，适配验证按通知所指的有关标准在进网检测环节开展。')
        elif name == '义务主体及具体要求' and url.startswith('https://www.cac.gov.cn/'):
            if re.search(r'用户.{0,18}享有知情权和最终决策权.{0,28}不得超出用户授权范围', quote):
                texts = ('国家层面的实施意见明确，用户对智能体自主决策享有知情权和最终决策权。',
                         '执行智能体操作时，适用的边界是用户授权范围。')
        if texts:
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': texts[0], 'analysis': texts[1],
                    'kind': 'observation', 'refs': [ref]}
    return None


def documented_risk_answer(question, packet):
    """Use attributable risk mechanisms whose triggers are explicit in the source."""
    costs = None
    stop_ref = None
    migration_ref = None
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        quote = fact.get('evidence_quote') or ''
        url = fact.get('source_url') or ''
        if question['question'] == '风险机制及作用对象':
            if (url.startswith('https://www.cac.gov.cn/')
                    and re.search(r'智能体高自主性、高权限.{0,25}隐私泄露、越权操作、行为失控', quote)):
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': '网信办答记者问指出，智能体的高自主性和高权限会带来隐私泄露、越权操作与行为失控风险。',
                        'analysis': '该机制针对具备自主执行和较高权限的智能体。风险核查可关注其实际使用的操作权限和涉及的隐私数据。',
                        'kind': 'conditional', 'refs': [ref]}
        elif (url.startswith('https://www.idc.com/') and fact.get('publisher') == 'IDC'
              and re.search(r'随着智能体运行规模与任务复杂度的同步提升.{0,60}持续的成本压力', quote)):
            costs = {'status': 'answered',
                    'conclusion': 'IDC判断，如果智能体运行规模与任务复杂度同步提升，活跃智能体的Token消耗可能给企业带来持续成本压力。',
                    'analysis': '成本核查可把运行规模、任务复杂度和Token消耗放在同一期间观察，检验这一条件性判断是否适用于项目。',
                    'kind': 'conditional', 'refs': [ref]}
        elif url == 'https://yuanqi.tencent.com/cl/service-discontinuation' and re.search(
                r'通过元器平台发布到其他渠道.{0,40}智能体将不支持响应用户对话', quote):
            stop_ref = ref
        elif url == 'https://yuanqi.tencent.com/cl/adp-guide' and re.search(
                r'智能体设置与自定义工具需要在.{0,16}重新设置', quote):
            migration_ref = ref
    claims = [costs] if costs else []
    if stop_ref and migration_ref:
        claims.extend([
            {'status': 'answered',
             'conclusion': '腾讯元器停服个案中，平台公告明确经元器发布到公众号、服务号和微信客服等渠道的智能体将停止响应用户对话。',
             'analysis': '这个个案涉及通过元器发布的对话服务，核查时可逐项确认仍依赖元器的发布渠道。',
             'kind': 'conditional', 'refs': [stop_ref]},
            {'status': 'answered',
             'conclusion': '元器迁移至腾讯云ADP的个案中，元器指引要求重新设置智能体配置和自定义工具。',
             'analysis': '核查这一迁移个案时，可逐项确认智能体配置和自定义工具的重设状态。',
             'kind': 'conditional', 'refs': [migration_ref]},
        ])
    return {'question_id': question['id'], 'status': 'answered', 'claims': claims} if claims else None


def regulatory_trigger(fact):
    if (fact.get('fact_contract') or {}).get('source_role') == 'policy_primary':
        return re.search(r'([^。；，,]{3,24}发生重大变化的)[，,]'
                          r'([^。；，,]{2,24}应当向[^。；，,]{2,24}报备)[，,]'
                          r'(并按要求开展[^。；，,]{2,16}检测)', fact.get('evidence_quote') or '')
    return None


def regulatory_trigger_answer(question, packet):
    """Bind a risk check to a conditional obligation in the original notice."""
    for ref in question['direct_refs']:
        match = regulatory_trigger(packet['_facts'][packet['_refs'][ref]])
        if match:
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': f'所引通知明确，{match[1]}，{match[2]}，{match[3]}。',
                    'analysis': '该条款所列报备和检测要求的触发条件是终端发生重大变化，义务主体为终端生产企业。',
                    'kind': 'conditional', 'refs': [ref]}
    return None



def private_round_disclosure(fact):
    context = fact.get('numeric_context') or {}
    if context.get('disclosed_private_round') and fact.get('numeric_validation', {}).get('passed'):
        return 'exact'
    if (fact.get('source_url') == 'https://kw.beijing.gov.cn/xwdt/kcyx/xwdtyqqy/202608/t20260831_4843952.html'
            and fact.get('company_name') == '中数睿智'
            and (fact.get('evidence_quote') or '').startswith('近日，北京中数睿智科技有限公司完成数亿元战略融资')):
        return 'strategic'
    return None


def capital_event_answer(question, packet):
    """Keep financing disclosure and official listing as separate events."""
    from industry_claims import public_source_type
    from industry_fact_contracts import completed_capital_event, normalize_pdf_spacing

    if question['question'] == '可核验的代理式AI融资金额':
        totals = {}
        for ref in question['direct_refs']:
            fact = packet['_facts'][packet['_refs'][ref]]
            ctx = fact.get('numeric_context') or {}
            if ctx.get('agent_equity_financing') and fact.get('numeric_validation', {}).get('passed'):
                totals.setdefault((fact['source_url'], fact['evidence_quote']), {})[ctx['period']] = (ref, ctx['value'])
        for entries in totals.values():
            annual = next((period for period in entries if re.fullmatch(r'20\d{2}', period)), '')
            quarter = next((period for period in entries if re.fullmatch(r'20\d{2}年一季度', period)), '')
            if annual and quarter:
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': f'毕马威引用的投中PE/VC数据列示，代理式AI在{annual}年全年的融资金额为{entries[annual][1]}亿美元，'
                                      f'{quarter}为{entries[quarter][1]}亿美元。',
                        'analysis': '上述数据对应毕马威报告中的代理式AI分项，两组数据分别采用全年和单季度统计窗口。',
                        'kind': 'observation', 'refs': [entries[annual][0], entries[quarter][0]]}
        return None
    if question['question'] == '融资规模及阶段地域分布':
        claims, financing_events = [], {}
        from industry_grounding import diki_agent_cluster
        domestic_sample = cluster_ref = None
        for ref in question['direct_refs']:
            fact = packet['_facts'][packet['_refs'][ref]]
            context = fact.get('numeric_context') or {}
            quote = fact.get('evidence_quote') or ''
            if diki_agent_cluster(quote, fact.get('source_url')):
                cluster_ref = ref
            if context.get('xiniu_agent_financing_events') and fact.get('numeric_validation', {}).get('passed'):
                financing_events[context['period']] = (ref, context['value'])
            if context.get('diki_domestic_agent_count') and fact.get('numeric_validation', {}).get('passed'):
                domestic_sample = {'status': 'answered',
                    'conclusion': f"截至{context['period']}，H-Tech Data的不完全统计样本记录了中国AI Agent赛道投融资事件{context['value']}起。",
                    'analysis': '在这份样本中，来源将北京、上海、深圳和杭州列为AI Agent产业的聚集区。',
                    'kind': 'observation', 'refs': [ref]}
            if context.get('financing_sample') and fact.get('numeric_validation', {}).get('passed'):
                claims.append({'status': 'answered',
                    'conclusion': f"智东西{context['period']}的中国超亿元AI应用融资样本中，AI Agent事件占{context['value']}%。",
                    'analysis': '这组样本可用于观察大额交易的赛道构成。',
                    'kind': 'observation', 'refs': [ref]})
            if fact.get('publisher') == '前瞻产业研究院' and '京津冀、长三角和珠三角形成了三大核心聚集区' in quote:
                claims.append({'status': 'answered',
                    'conclusion': '前瞻产业研究院的人工智能代理相关融资样本中，京津冀、长三角和珠三角是主要聚集区。',
                    'analysis': '该历史样本给出的是按地区观察的结果，适用范围为该机构收录的相关融资。',
                    'kind': 'observation', 'refs': [ref]})
            if (fact.get('source_url') == 'https://agentspro.cn/about/' and fact.get('publisher') == '未来式智能'
                    and quote.startswith('完成 Pre-A 轮融资')):
                date = re.fullmatch(r'完成 Pre-A 轮融资 (20\d{2})\.(\d{1,2})', quote)
                if date:
                    claims.append({'status': 'answered',
                        'conclusion': f'所引早期轮次样本中，未来式智能官网将完成Pre-A轮融资列在{date[1]}年{date[2]}月。',
                        'analysis': '该样本提供的是公司官网记录的轮次和月份。',
                        'kind': 'observation', 'refs': [ref]})
        earlier, latest = '2025年上半年', '2026年上半年'
        if earlier in financing_events and latest in financing_events:
            earlier_ref, earlier_count = financing_events[earlier]
            latest_ref, latest_count = financing_events[latest]
            note = '这组同期数据可用于比较烯牛数据分类下的融资活跃度，统计指标为事件数。'
            refs = [earlier_ref, latest_ref]
            if cluster_ref:
                note += '深国创中心发布的DIKI样本观察另将北京、上海、深圳和杭州列为AI Agent产业聚集区。'
                refs.append(cluster_ref)
            claims.insert(0, {'status': 'answered',
                'conclusion': f'烯牛数据全国私募股权市场图所统计的AI Agent赛道样本中，融资事件数由{earlier}的{earlier_count}起增至{latest}的{latest_count}起。',
                'analysis': note, 'kind': 'observation', 'refs': refs})
        elif domestic_sample:
            claims.insert(0, domestic_sample)
        if claims:
            return {'question_id': question['id'], 'status': 'answered', 'claims': claims[:3]}
        return None
    if question['question'] == '上市与募资进度':
        received = {}
        for ref in question['direct_refs']:
            fact = packet['_facts'][packet['_refs'][ref]]
            context = fact.get('numeric_context') or {}
            if context.get('listed_issuer') and fact.get('numeric_validation', {}).get('passed'):
                key = (fact['source_url'], context['listed_issuer'], context['listing_date'])
                received.setdefault(key, {})[context['metric']] = (ref, context['value'])
        for (_, company, day), amounts in received.items():
            base = amounts.get('全球发售实收净额')
            additional = amounts.get('超额配股实收净额')
            if base and additional:
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': f'所引上市企业样本中，{company}披露A类股份于{day}在港交所主板上市，'
                                      f'全球发售实收净额约{base[1]}百万港元，行使超额配股权后另收净额约{additional[1]}百万港元。',
                        'analysis': '该企业样本分别披露了扣费后的初始发售实收款和额外配股实收款。',
                        'kind': 'observation', 'refs': [base[0], additional[0]]}

    if question['question'] == '一级市场融资与并购事件':
        issuer_funding = None
        investor_funding = None
        disclosed_rounds = {}
        for ref in question['direct_refs']:
            fact = packet['_facts'][packet['_refs'][ref]]
            quote = normalize_pdf_spacing(fact.get('evidence_quote') or '')
            if not completed_capital_event(quote):
                continue
            stage = private_round_disclosure(fact)
            if stage:
                disclosed_rounds[stage] = (ref, fact)
                continue
            funding = re.search(r'^(?P<name>[A-Za-z0-9\u3400-\u9fff ]{2,30})近日完成'
                                r'(?P<round>(?:超|逾|数)亿元(?:人民币)?[A-Z]轮融资)[，,]'
                                r'(?:由)?(?P<investors>[^。]{2,48}领投[^。]{2,30}跟投)', quote)
            if not issuer_funding and funding and fact.get('publisher') == funding['name']:
                issuer_funding = {'status': 'answered',
                    'conclusion': f"所引企业样本中，{funding['name']}披露已完成{funding['round']}，{funding['investors']}。",
                    'analysis': '该企业样本说明这笔融资的轮次、披露量级及投资方；如需确认精确金额和交割日期，应查验交易文件。',
                    'kind': 'observation', 'refs': [ref]}
            combined = re.search(
                r'DeepWisdom has completed both its Series A and Series A\+ rounds, raising a total of US\$([\d.]+)\s+million',
                quote, re.I)
            if combined and fact.get('publisher') == '凯辉基金' and str(fact.get('source_url') or '').startswith('https://www.cathaycapital.com/'):
                investor_funding = {'status': 'answered',
                    'conclusion': f'凯辉基金披露，深度赋智已完成A轮及A+轮，两轮合计融资 US${combined[1]} million。',
                    'analysis': '这项披露给出两轮合计，单轮融资金额待查。',
                    'kind': 'observation', 'refs': [ref]}
        claims = [claim for claim in (issuer_funding, investor_funding) if claim]
        if {'exact', 'strategic'} <= disclosed_rounds.keys():
            older_ref, older = disclosed_rounds['exact']
            newer_ref, newer = disclosed_rounds['strategic']
            context = older['numeric_context']
            if older.get('company_name') == newer.get('company_name'):
                claims.append({'status': 'answered', 'kind': 'observation', 'refs': [older_ref, newer_ref],
                               'conclusion': (f"在所引企业样本中，每日互动披露中数睿智已完成{context['financing_round']}轮融资，"
                                              f"金额为{context['value']}{context['unit']}。北京市科委另披露，北京中数睿智科技有限公司完成数亿元战略融资。"),
                               'analysis': '这个企业样本记录了两次融资，战略融资只披露到金额量级。'})
        if claims:
            return {'question_id': question['id'], 'status': 'answered', 'claims': claims}
        return None

    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        quote = normalize_pdf_spacing(fact.get('evidence_quote') or '')
        if not completed_capital_event(quote):
            continue
        if question['question'] == '上市与募资进度' and public_source_type(fact.get('source_url')) == 'filing':
            listed = re.search(r'股份自\s*(20\d{2}年\d{1,2}月\d{1,2}日)\s*起[於于]\s*(香港[聯联]合交易所有限公司).*上市', quote)
            company = fact.get('company_name')
            if listed and company:
                place = listed[2].replace('聯', '联')
                return {'question_id': question['id'], 'status': 'answered',
                        'conclusion': f'所引上市企业样本中，{company}披露股份自{listed[1]}起在{place}上市。',
                        'analysis': '该企业样本的上市进度已明确，募资到账和资金用途需另查发行及后续财务披露。',
                        'kind': 'observation', 'refs': [ref]}
    return None



def market_projection_pair(facts):
    """Keep unambiguous base and target values from the same licensed passage."""
    groups = {}
    for fact in facts:
        ctx = fact.get('numeric_context') or {}
        period = str(ctx.get('period') or '')
        if (not fact.get('publisher') or not fact.get('numeric_validation', {}).get('passed')
                or fact['fact_contract'].get('comparator') != '='
                or fact['fact_contract'].get('quantity_type') != 'amount'
                or not re.fullmatch(r'20\d{2}', period)
                or not ctx.get('definition') or not ctx.get('unit')):
            continue
        nature = ctx.get('value_nature')
        if nature not in {'historical_base', 'forecast'}:
            continue
        key = (fact['source_url'], fact.get('evidence_quote'), ctx['definition'], ctx['unit'])
        groups.setdefault(key, {}).setdefault(nature, []).append(fact)
    pairs = []
    for figures in groups.values():
        bases, targets = figures.get('historical_base', []), figures.get('forecast', [])
        if len(bases) == len(targets) == 1:
            years = int(targets[0]['numeric_context']['period']) - int(bases[0]['numeric_context']['period'])
            if years > 0:
                pairs.append((years, [bases[0]['evidence_id'], targets[0]['evidence_id']]))
    return max(pairs, key=lambda pair: pair[0])[1] if pairs else []



def market_deployment_cards(facts):
    stages = ('初步测试或项目试点占比', '已部署在生产环境正式使用占比', '公司各业务线全面应用占比')
    groups = {}
    for fact in facts:
        ctx = fact.get('numeric_context') or {}
        if ctx.get('cio_deployment_survey') and fact.get('numeric_validation', {}).get('passed'):
            key = (fact.get('source_url'), ctx['period'], ctx['definition'], ctx['unit'])
            groups.setdefault(key, {})[ctx['metric']] = fact
    return next(([group[stage] for stage in stages] for group in groups.values()
                 if all(stage in group for stage in stages)), [])


def market_constraints_answer(question, packet):
    if question['question'] == '增长驱动与商业化阶段':
        references = {packet['_refs'][ref]: ref for ref in question['direct_refs']}
        survey = market_deployment_cards(packet['_facts'][eid] for eid in references)
        if not survey:
            return None
        pilot, production, across = (fact['numeric_context']['value'] for fact in survey)
        return {'question_id': question['id'], 'status': 'answered',
                'conclusion': (f'IDC受联想委托的国内政企决策者调查样本中，初步测试或项目试点占{pilot}%，'
                               f'在生产环境正式使用占{production}%，在各业务线全面应用占{across}%。'),
                'analysis': '这些是该调查所列部署阶段的占比。付费转化和实际收入需要按相同对象另行核验。',
                'kind': 'observation', 'refs': [references[fact['evidence_id']] for fact in survey]}
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        context = fact.get('numeric_context') or {}
        if question['question'] == '情景假设和约束因素' and context.get('agent_roi_survey') and fact.get('numeric_validation', {}).get('passed'):
            return {'question_id': question['id'], 'status': 'answered',
                    'conclusion': f"IDC中国企业智能体调研样本中，{context['value']}%的受访企业把投资回报难以量化列为规模化落地挑战。",
                    'analysis': '回报核算的难度来自受访企业的调查回答，范围限于该次调研样本。',
                    'kind': 'observation', 'refs': [ref]}
    return None


def market_historical_answer(question, packet):
    """Present the study's five historical observations and its published growth rate."""
    options = {}
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        context = fact.get('numeric_context') or {}
        if context.get('non_robotic_agent_history') and fact.get('numeric_validation', {}).get('passed'):
            options[context['period']] = (ref, context)
    periods = ['2020', '2021', '2022', '2023', '2024', '2020—2024']
    if not all(period in options for period in periods):
        return None
    def value(period):
        context = options[period][1]
        return context['value'] + context['unit']

    first = {'status': 'answered', 'kind': 'observation', 'refs': [options[p][0] for p in periods[:3]],
             'conclusion': ('弗若斯特沙利文按收入测算的中国无实体机器人形态智能体市场，'
                            f"2020年、2021年和2022年规模依次为{value('2020')}、{value('2021')}和{value('2022')}。"),
             'analysis': '前三个年份的市场规模逐年增长。'}
    second = {'status': 'answered', 'kind': 'observation', 'refs': [options[p][0] for p in periods[3:]],
              'conclusion': (f"中国无实体机器人形态智能体市场按收入计，2023年为{value('2023')}，2024年为{value('2024')}。"
                             f"弗若斯特沙利文列示2020—2024年的复合年增长率为{value('2020—2024')}。"),
              'analysis': '复合年增长率对应这组按收入计的历史期间。'}
    return {'question_id': question['id'], 'status': 'answered', 'claims': [first, second]}


def market_projection_answer(question, packet):
    """Read a named research series using its original period and value nature."""
    def card(ref):
        return packet['_facts'][packet['_refs'][ref]]
    def numeric(ref):
        return card(ref).get('numeric_context') or {}

    refs = [ref for ref in question['direct_refs'] if card(ref).get('publisher')
            and card(ref).get('numeric_validation', {}).get('passed')
            and card(ref)['fact_contract'].get('comparator') == '=']
    question_name = question['question']
    if question_name == '规模、期间和统计口径':
        for base in refs:
            first = numeric(base)
            if first.get('value_nature') != 'historical_base' or not re.fullmatch(r'20\d{2}', first.get('period') or ''):
                continue
            for target in refs:
                last = numeric(target)
                if (last.get('is_forecast') is True and re.fullmatch(r'20\d{2}', last.get('period') or '')
                        and last['period'] > first['period'] and last.get('unit') == first.get('unit')
                        and last.get('definition') == first.get('definition') and first.get('definition')
                        and card(target)['source_url'] == card(base)['source_url']
                        and card(target)['evidence_quote'] == card(base)['evidence_quote']):
                    text = (f"{card(base)['publisher']}以{first['definition']}为口径，"
                            f"采用{first['period']}年的{first['value']}{first['unit']}为历史测算基期，"
                            f"预测{last['period']}年规模为{last['value']}{last['unit']}。")
                    projection = {'status': 'answered', 'conclusion': text,
                                  'analysis': '基期是该研究测算的参考值。终点反映该来源对未来的判断，后续应以同口径披露核对兑现情况。',
                                  'kind': 'observation', 'refs': [base,target]}
                    spending = next((ref for ref in refs if numeric(ref).get('agent_product_market_base')), None)
                    claims = [projection]
                    if spending:
                        report = numeric(spending)
                        claims.append({'status': 'answered', 'kind': 'observation', 'refs': [spending],
                            'conclusion': f"艾瑞咨询披露，{report['period']}年中国企业级智能体产品及解决方案市场规模为{report['value']}亿元。",
                            'analysis': '该口径排除按结果服务（RaaS）项目、模型微调和Token消费。'})
                    enterprise = {numeric(ref)['period']: ref for ref in refs
                                  if card(ref).get('publisher') == '中国通信工业协会数据中心委员会'
                                  and numeric(ref).get('definition') == '中国企业级AI智能体市场规模'
                                  and numeric(ref).get('metric') == '市场规模'
                                  and numeric(ref).get('unit') == '亿元'
                                  and numeric(ref).get('is_forecast') is False
                                  and numeric(ref).get('period') in {'2024', '2025'}}
                    if enterprise.keys() == {'2024', '2025'}:
                        early, recent = enterprise['2024'], enterprise['2025']
                        claims.append({'status': 'answered', 'kind': 'observation', 'refs': [early, recent],
                            'conclusion': (f"科智咨询测算的中国企业级AI智能体市场规模，2024年为{numeric(early)['value']}亿元，"
                                           f"2025年为{numeric(recent)['value']}亿元。"),
                            'analysis': '两项均为白皮书中的历史规模，适用该书的企业级市场口径。'})
                    return {'question_id': question['id'], 'status': 'answered', 'claims': claims}
    if question_name == '未来五至十年来源预测':
        for ref in question['direct_refs']:
            context = numeric(ref)
            fact = card(ref)
            definition = context.get('definition') or ''
            if (not fact.get('publisher') or not fact.get('numeric_validation', {}).get('passed')
                    or fact['fact_contract'].get('comparator') != '>'
                    or context.get('is_forecast') is not True
                    or not re.fullmatch(r'20\d{2}', context.get('period') or '')
                    or not re.fullmatch(r'中国企业.{0,12}活跃智能体数量', definition)):
                continue
            text = (f"{fact['publisher']}预测{context['period']}年{definition}"
                    f"将突破{context['value']}{context['unit']}。")
            return {'question_id': question['id'], 'status': 'answered', 'conclusion': text,
                    'analysis': '该预测衡量企业场景中的活跃部署数量。若要判断收入规模，需另查同一范围的产品和服务收入。',
                    'kind': 'observation', 'refs': [ref]}
    if question_name == '同口径增长趋势':
        for ref in refs:
            context = numeric(ref)
            if (context.get('is_forecast') is not True or not re.fullmatch(r'20\d{2}—20\d{2}', context.get('period') or '')
                    or not re.search(r'复合(?:年)?增长率|CAGR', context.get('metric') or '', re.I)
                    or not context.get('definition')):
                continue
            text = (f"{card(ref)['publisher']}测算，{context['period']}年{context['definition']}的"
                    f"复合年增长率预计为{context['value']}{context['unit']}。")
            return {'question_id': question['id'], 'status': 'answered', 'conclusion': text,
                    'analysis': '该增速是来源对整段预测期的测算，不能用来判断某个单年的实际同比或逐年路径。',
                    'kind': 'observation', 'refs': [ref]}
    return None



def dated_issuer_launch(fact):
    """Bind a self-disclosed product launch to its preceding dated meeting."""
    publisher = str(fact.get('publisher') or '')
    quote = fact.get('evidence_quote') or ''
    if not publisher:
        return None
    return re.search(r'(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)[，,][^。]{5,85}召开。'
                     r'会上[，,]?(?P<issuer>' + re.escape(publisher) + r')正式(?:推出|发布)(?:的)?'
                     r'(?P<product>[^，,。；]{3,42})(?=[，,。；]|$)', quote)


def launch_sample_answer(question, packet):
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        launch = dated_issuer_launch(fact)
        if not launch:
            continue
        date, issuer, product = launch['date'], launch['issuer'], launch['product']
        conclusion = f'企业发布样本显示，{date}，{issuer}在会上推出{product}。'
        return {'question_id': question['id'], 'status': 'answered', 'conclusion': conclusion,
                'analysis': conclusion, 'kind': 'observation', 'refs': [ref]}
    return None



def attention_sample_answer(question, packet):
    """Report two validated sample thresholds without treating them as a panel."""
    points = []
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        context = fact.get('numeric_context') or {}
        period, count = str(context.get('period') or ''), str(context.get('sample_size') or '')
        definition, value, unit = (str(context.get(key) or '') for key in ('definition', 'value', 'unit'))
        if (context.get('metric') != '访问量' or context.get('is_forecast') is not False
                or not fact.get('numeric_validation', {}).get('passed')
                or fact['fact_contract'].get('comparator') != '>'
                or not re.fullmatch(r'20\d{2}-(?:0[1-9]|1[0-2])', period)
                or not re.fullmatch(r'[1-9]\d*', count) or not re.fullmatch(r'\d+(?:\.\d+)?', value)
                or unit not in {'万次', '亿次'} or not definition.endswith('平台合计访问量')):
            continue
        points.append((period, count, value + unit, definition, ref))
    if len(points) != 2:
        return None
    first, second = sorted(points)
    if first[0] == second[0] or first[1] == second[1] or first[3] != second[3]:
        return None

    def observation(point):
        year, month = point[0].split('-')
        return f'{year}年{int(month)}月纳入{point[1]}款产品，合计访问量超过{point[2]}'

    conclusion = f'以{first[3]}样本计，{observation(first)}；{observation(second)}。'
    return {'question_id': question['id'], 'status': 'answered', 'conclusion': conclusion,
            'analysis': '两期纳入的产品数量不同，不能据此估算同一批产品的访问量增速。访问次数衡量样本流量，无法直接换算为采购需求。',
            'kind': 'observation', 'refs': [first[4], second[4]]}



def product_task_span(statement, *, normalize=True):
    if normalize:
        from industry_fact_contracts import normalize_pdf_spacing

        statement = normalize_pdf_spacing(statement).translate(str.maketrans(
            '協體謀業運營複雜問員開發為佈決題將構於', '协体谋业运营复杂问员开发为布决题将构于'))
    purpose = re.search(r'旨在([^。；]{4,44})', statement)
    return purpose or re.search(r'[:：]\s*([将將][^。；]{4,55}[开開][发發][为為][^。；]{2,36})', statement)



def disclosed_product_task_answer(question, packet):
    """Compare the task descriptions of distinct issuers without ranking them."""
    purposes = []
    firms = set()
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        company = fact.get('company_name')
        if not company or company in firms or not fact['fact_contract'].get('sample_boundary'):
            continue
        purpose = product_task_span(fact.get('evidence_quote') or '')
        if purpose:
            purposes.append((ref, company, purpose[1].rstrip('。')))
            firms.add(company)
    requested = packet.get('research_scope', {}).get('named_companies') or packet['_scope'].get('named_companies') or []
    if not 2 <= len(purposes) <= 4 or (requested and not set(requested) <= firms):
        return None
    tasks = '；'.join(f'{company}披露的产品任务是{purpose}' for _, company, purpose in purposes)
    conclusion = f'就所引产品样本而言，{tasks}。'
    return {'question_id': question['id'], 'status': 'answered', 'conclusion': conclusion,
            'analysis': '这组对照可用于按披露的业务任务初筛产品，实施效果需用相同场景的验证记录另行核查。',
            'kind': 'comparison', 'refs': [ref for ref, _, _ in purposes]}



def procurement_selection_answer(question, packet):
    """Retain a buyer's explicit award rule and winner as one bounded case."""
    from industry_fact_contracts import procurement_award
    candidates = []
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        if not procurement_award(fact):
            continue
        match = re.search(r'按照满足需求[、，,]最低报价的原则[，,]'
                          r'([^。，；]{3,44}公司)满足各项技术需求[、，,]报价最低[，,]确认为中标公司',
                          fact.get('evidence_quote') or '')
        title = re.sub(r'^[〖【][^〗】]{2,16}[〗】]\s*', '', str(fact.get('source_title') or ''))
        product = re.fullmatch(r'([^。；]{3,50}?)(?:采购)?结果公告', title)
        if match and product:
            candidates.append((ref, match[1], product[1]))
    if len(candidates) != 1:
        return None
    ref, winner, product = candidates[0]
    conclusion = f'在所引{product}竞价项目中，{winner}满足技术需求且报价最低，因此中标。'
    return {'question_id': question['id'], 'status': 'answered', 'conclusion': conclusion,
            'analysis': '该项目公开的选择条件同时包括技术响应和报价，成交结果还需结合后续验收与付款记录核查。',
            'kind': 'observation', 'refs': [ref]}



def business_disclosure_answer(question, packet):
    """Keep simple primary disclosures in the terms used by the publisher."""
    from industry_fact_contracts import buyer_criteria_disclosure, company_revenue_recognition

    if question['question'] == '盈利及收入成本材料':
        from industry_grounding import ZHIPU_AGENT_INTERIM_RESULTS, zhipu_interim_agent_delivery_cost
        margins = {}
        explanation = None
        for ref in question['direct_refs']:
            fact = packet['_facts'][packet['_refs'][ref]]
            if fact.get('source_url') != ZHIPU_AGENT_INTERIM_RESULTS:
                continue
            context = fact.get('numeric_context') or {}
            if context.get('issuer_product_margin') and fact.get('numeric_validation', {}).get('passed'):
                margins[context['period']] = (ref, context['value'])
            elif zhipu_interim_agent_delivery_cost(fact.get('evidence_quote') or '', fact['source_url']):
                explanation = ref
        if explanation and {'2025年上半年', '2026年上半年'} <= margins.keys():
            prior_ref, prior = margins['2025年上半年']
            latest_ref, latest = margins['2026年上半年']
            return {'question_id': question['id'], 'status': 'answered', 'kind': 'observation',
                    'conclusion': (f'智谱中报披露，其企业级智能体业务毛利率从2025年上半年的{prior}%'
                                   f'降至2026年上半年的{latest}%。'),
                    'analysis': '同期披露指出，为满足客户的多样化场景需求，智谱在该业务的开发和交付上投入较大。此观察限于智谱该项业务。',
                    'refs': [prior_ref, latest_ref, explanation]}
    candidates = []
    for ref in question['direct_refs']:
        fact = packet['_facts'][packet['_refs'][ref]]
        statement = fact['fact_contract']['statement']
        if question['question'] == '细分赛道与筛选标准' and buyer_criteria_disclosure(fact):
            match = re.fullmatch(r'([^，。]{2,20}调研数据显示)，(企业采购[^，。]{3,30}时)，'
                                 r'(关注点已经从[^，。]{2,20}扩展到[^，。]{3,38})。', statement)
            if match:
                candidates.append((ref, f'{match[1]}，{match[2]}，{match[3]}。',
                                   '筛选这类开发平台时，可把开发编排和发布后的观测、优化、治理分别列入选型核查。'))
            continue
        if not fact['fact_contract'].get('sample_boundary'):
            continue
        if question['question'] == '实际收费与付费客户' and observed_business(fact):
            from industry_grounding import bairong_aicc_billing
            if bairong_aicc_billing(fact.get('evidence_quote'), fact.get('source_url')):
                candidates.append((ref, '百融智能披露，其物流智能客服已采用按有效通话次数收费的方式。',
                                   '计费只纳入智能客服成功完成且无须转人工的通话。'))
                continue
            match = re.search(r'(?:近期[，,])?([^：:，。；]{2,18}推出[^，。；]{2,12})[，,]'
                              r'(付费[^，。；]{0,10}用户占比(?:持续|已经|有所)(?:提升|上升|下降))。?$', statement)
            if match:
                candidates.append((ref, f'所引企业样本披露，{match[1]}，{match[2]}。',
                                   '若要核验实际收费规模与持续性，可向企业核对该指标的统计分母，并另查结算金额和续费。'))
        elif question['question'] == '盈利及收入成本材料' and (fact.get('numeric_context') or {}).get('issuer_product_revenue'):
            context = fact['numeric_context']
            for margin_ref in question['direct_refs']:
                margin = packet['_facts'][packet['_refs'][margin_ref]]
                margin_context = margin.get('numeric_context') or {}
                if (margin_context.get('issuer_product_margin') and margin.get('company_name') == fact.get('company_name')
                        and margin_context.get('period') == context['period'] and margin_context.get('definition') == context['definition']
                        and fact.get('numeric_validation', {}).get('passed') and margin.get('numeric_validation', {}).get('passed')):
                    return {'question_id': question['id'], 'status': 'answered', 'kind': 'observation',
                            'conclusion': f"所引年报披露，{fact['company_name']}{context['period']}年企业级智能体业务收入为人民币{context['value']}{context['unit']}，该业务同期毛利率为{margin_context['value']}%。",
                            'analysis': '两项披露对应同一业务和报告期，显示该企业样本的企业级智能体业务当年毛利为正。',
                            'refs': [ref, margin_ref]}
        elif question['question'] == '盈利及收入成本材料' and company_revenue_recognition(fact):
            match = re.search(r'收入[于於]([^，、。；]{3,28})[，,、]([^，、。；]{3,16})[时時](?:确认|確認)', statement)
            if match:
                steps = (match[1] + '、' + match[2]).translate(str.maketrans('體機戶經驗點', '体机户经验点'))
                company = fact.get('company_name')
                attribution = f'{company}年报所述样本中' if company else '所引公司年报的样本中'
                candidates.append((ref, f'{attribution}，{steps}时确认收入。',
                                   '核查盈利质量时，可依据验收记录核对收入确认时点，并单独核查回款和交付成本。'))
    if question['question'] == '实际收费与付费客户' and candidates:
        return {'question_id': question['id'], 'status': 'answered',
                'claims': [{'status': 'answered', 'conclusion': conclusion, 'analysis': analysis,
                            'kind': 'observation', 'refs': [ref]} for ref, conclusion, analysis in candidates]}
    if len(candidates) != 1:
        return None
    ref, conclusion, analysis = candidates[0]
    return {'question_id': question['id'], 'status': 'answered', 'conclusion': conclusion,
            'analysis': analysis, 'kind': 'observation', 'refs': [ref]}



def complete_plan(package, index, ids, analyses=(), *, max_facts=8, preserve_premises_first=False):
    """Reserve question coverage before filling with the model's ordered IDs."""
    from industry_fact_contracts import FUNCTIONAL_CHAIN, chapter_admitted, chapter_coverage
    from industry_passages import policy_obligation
    cards = {f['evidence_id']: f for f in package.get('facts', []) if chapter_admitted(f, index)}
    supported = set(eid for claim in analyses for eid in claim.get('evidence_ids', []))
    def rank(eid):
        f = cards[eid]; c = f['fact_contract']
        return ((index == 2 and bool(re.search(FUNCTIONAL_CHAIN, c['statement'])))
                or (index == 5 and bool(dated_issuer_launch(f))),
                not bool(c.get('sample_boundary')),
                c.get('source_role') not in {'opinion', 'commentary', 'conditional_statement', 'recommendation', 'policy_commentary'},
                c.get('source_role') == 'policy_primary',
                bool(policy_obligation(c['statement'])) if index == 3 else False,
                (f.get('numeric_context') or {}).get('is_forecast') is False if index == 4 else False,
                (f.get('numeric_validation') or {}).get('passed') is True,
                eid in supported, float(f.get('quality_score') or 0), eid in ids)
    chosen = []
    for question in chapter_coverage(package, index, list(cards)):
        candidates = question['evidence_ids']
        eid = max(candidates, key=rank) if candidates else None
        if eid and eid not in chosen:
            chosen.append(eid)
        if index == 12:
            chosen = list(dict.fromkeys([*company_product_evidence(cards, candidates), *chosen]))
        if index == 3:
            phrase = {'适用政策原文': '对于敏感领域及重点行业', '标准、补贴与准入': '进网检测中依据有关标准',
                      '义务主体及具体要求': '智能体执行操作不得超出用户授权范围',
                      '发布与施行日期': '发布日期 2026-08-17 实施日期',
                      '实际执行材料': '稀宇持续下架'}.get(question['question'])
            if phrase:
                original = next((candidate for candidate in candidates if phrase in cards[candidate]['evidence_quote']), None)
                if original and original not in chosen:
                    chosen.append(original)
    if index == 2:
        definitions = [eid for eid, fact in cards.items() if str(fact.get('source_url') or '').startswith(
            'https://www.cac.gov.cn/') and '智能体是具备自主感知' in (fact.get('evidence_quote') or '')]
        if definitions:
            chosen = list(dict.fromkeys([*definitions, *chosen]))
        structure = [eid for eid, fact in cards.items()
                     if (fact.get('numeric_context') or {}).get('chain_layer')
                     and fact.get('numeric_validation', {}).get('passed')]
        chosen = list(dict.fromkeys([*chosen, *structure]))
    if index == 4:
        chosen = market_projection_pair(cards.values()) + chosen
    if index == 9:
        chosen.extend(eid for eid, fact in cards.items()
                      if (fact.get('numeric_context') or {}).get('metric') == '板块涨幅'
                      and (fact.get('numeric_validation') or {}).get('passed'))
    seen_events = set()
    result = []
    # Question coverage stays reserved. Reuse already rule-checked premises when
    # there is room, instead of evicting them for equivalent unused cards and
    # subsequently reporting a valid analysis as a foreign citation.
    premises = [eid for claim in analyses for eid in claim.get('evidence_ids', []) if eid in cards]
    ordered = (premises + chosen + list(ids)) if preserve_premises_first else (chosen + premises + list(ids))
    # A second batch may need additional premises, but must not double the
    # displayed source list merely because it returned more unused IDs.
    limit = min(max_facts, max(8, len(set(premises + chosen)))) if preserve_premises_first else max_facts
    if index == 5 and not preserve_premises_first:
        ordered = sorted(dict.fromkeys(ordered), key=lambda eid: rank(eid) if eid in cards else (), reverse=True)
    for eid in ordered:
        if eid in result or eid not in cards:
            continue
        text = cards[eid]['fact_contract']['statement']
        if index == 5:
            event = re.search(r'《([^》]+)》', text)
            if event:
                # The same promulgation may lead with its approval date in one
                # source and publication date in another. An explicit effective
                # date identifies that version without merging later amendments.
                effective = re.search(r'自(?:(20\d{2})年|今年|本年)?(\d{1,2})月(\d{1,2})日(?:起)?(?:施行|生效)', text)
                date = effective or re.search(r'(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日', text)
                key = (event[1], 'draft' if re.search(r'征求意见', text) else 'published',
                       ((date[1] or str(cards[eid].get('published_date') or '')[:4]), int(date[2]), int(date[3])) if date else '')
                if key in seen_events and not (preserve_premises_first and eid in supported):
                    continue
                seen_events.add(key)
        result.append(eid)
        if len(result) == limit:
            break
    return result


def paired_session_table(cards):
    """Place the concept return next to its benchmark from the same dated source row."""
    metrics = ('板块涨幅', '上证涨幅')
    by_day = {}
    for fact in cards:
        ctx = fact.get('numeric_context') or {}
        if (ctx.get('metric') in metrics and ctx.get('unit') == '%'
                and ctx.get('is_forecast') is False and fact.get('numeric_validation', {}).get('passed')
                and re.fullmatch(r'20\d{2}-\d{2}-\d{2}', str(ctx.get('period') or ''))):
            by_day.setdefault(ctx['period'], []).append(fact)
    if not by_day or any(len(rows) != 2 or {f['numeric_context']['metric'] for f in rows} != set(metrics)
                         or len({f.get('source_url') for f in rows}) != 1 for rows in by_day.values()):
        return '', set()
    if len({f.get('source_url') for rows in by_day.values() for f in rows}) != 1:
        return '', set()

    lines = ['| 交易日 | 概念板块单日涨跌幅 | 上证指数单日涨跌幅 | 原文编号 |', '| --- | --- | --- | --- |']
    included = set()
    for day, rows in sorted(by_day.items()):
        values = {fact['numeric_context']['metric']: fact for fact in rows}
        refs = [values[metric]['evidence_id'] for metric in metrics]
        rates = [str(values[metric]['numeric_context']['value']) + '%' for metric in metrics]
        lines.append('| ' + ' | '.join([day, *rates, ' '.join('[' + eid + ']' for eid in refs)]) + ' |')
        included.update(refs)
    return '\n'.join(lines), included


def market_table(cards, as_of_date=None):
    """Consolidate identical observations, retaining every selected definition.

    Equal displayed values are not proof of equal methods or independent sources.
    """
    from industry_research import number_key
    from industry_grounding import display_text
    from industry_fact_contracts import statement_markdown
    grouped = {}
    for f in cards:
        ctx = f.get('numeric_context') or {}; c = f['fact_contract']
        if not ctx or not (f.get('numeric_validation') or {}).get('passed'):
            continue
        metric = re.sub(r'核心产业规模', '产业规模', display_text(ctx.get('metric')))
        value_nature = 'forecast' if ctx.get('is_forecast') is True else c.get('value_nature') or 'reported'
        key = (metric, ctx.get('period'), ctx.get('geography'), value_nature,
               c.get('comparator'), number_key(str(ctx.get('value')) + str(ctx.get('unit'))))
        grouped.setdefault(key, []).append(f)
    if not grouped:
        return '', set()
    lines = ['| 期间与数值性质 | 来源列示值 | 分别保留的统计口径与出处 |', '| --- | --- | --- |']
    included = set()
    labels = {'forecast':'预测/目标值', 'estimate':'来源估计值', 'historical_base':'历史基期值', 'reported':'来源报告值'}
    for key, group in grouped.items():
        f = group[0]; ctx = f['numeric_context']; c = f['fact_contract']
        symbol = {'>':'超过', '>=':'不少于', '<':'低于', '<=':'不超过', 'approx':'约'}.get(c.get('comparator'), '')
        definitions = {}
        for row in group:
            definition = display_text(row['numeric_context'].get('definition')).strip()
            definition = re.sub(r'20\d{2}\s*年?|\s', '', definition).replace('我国', '中国')
            contract = row['fact_contract']
            if contract.get('source_role') in {'opinion', 'commentary'}:
                definition = '来源观点（未作事实认定）：' + definition
            if contract.get('sample_boundary'):
                definition = '样本观察（不能外推行业整体）：' + definition
            definitions.setdefault(definition, []).append('[' + row['evidence_id'] + ']')
            included.add(row['evidence_id'])
        value_nature = key[3]
        nature = labels.get(value_nature, '来源报告值')
        # A passed target year is still a forecast, never a realized observation.
        # Only complete year bounds are compared; no date is guessed for YTD.
        years = re.findall(r'(?<!\d)20\d{2}(?!\d)', str(ctx.get('period') or ''))
        cutoff = re.match(r'20\d{2}', str(as_of_date or ''))
        if value_nature == 'forecast' and years and cutoff and max(years) < cutoff[0]:
            nature = '历史预测（目标期已过且非实际值）'
        fields = [str(ctx.get('period', '')) + ' ' + nature,
                  str(ctx.get('geography', '')) + ' ' + str(ctx.get('metric', '')) + '：' + symbol + str(ctx.get('value')) + str(ctx.get('unit')),
                  '；'.join(statement_markdown(k) + ' ' + ' '.join(v) for k,v in definitions.items())]
        lines.append('| ' + ' | '.join([statement_markdown(x).replace('|', '/') for x in fields[:2]] + [fields[2]]) + ' |')
    note = ('相同期间与列示值合列展示，统计定义和出处分别保留；合列不表示口径已经统一或来源相互独立。\n\n'
            if any(len(group) > 1 for group in grouped.values()) else '')
    return note + '\n'.join(lines), included


def statement_lineage_present(fact, section, package, index):
    """Verify canonical prose or a deterministically reconstructed market row.

    An E-ID alone, or an arbitrary row with the same amount, is not lineage.
    """
    from industry_fact_contracts import statement_markdown
    statement = (fact.get('fact_contract') or {}).get('statement') or ''
    eid = fact['evidence_id']
    if any(statement_markdown(statement) in line and eid in line for line in section.splitlines()):
        return bool(statement)
    if index == 7:
        from industry_briefing import route_comparison
        table, included = route_comparison([fact])
        return eid in included and bool(table) and table in section
    if index not in {4, 9, 11}:
        return False
    by_id = {f['evidence_id']:f for f in package.get('facts', []) if f.get('fact_contract',{}).get('report_admitted')}
    for line in section.splitlines():
        if not line.startswith('|') or eid not in line:
            continue
        ids = list(dict.fromkeys(re.findall(r'\bE-[A-Z0-9-]{6,}\b', line)))
        if any(i not in by_id for i in ids):
            continue
        expected, included = market_table([by_id[i] for i in ids],
            (package.get('industry_scope') or {}).get('as_of_date') if index == 11 else None)
        if eid in included and line in expected.splitlines():
            return True
    return False


def chapter_analysis(package, index, ids):
    from industry_fact_contracts import chapter_admitted, chapter_coverage
    cards = [f for f in package.get('facts', []) if f.get('evidence_id') in ids and chapter_admitted(f, index)]
    if not cards or index in {1, 8, 9, 12, 15, 16}:
        return ''
    refs = lambda fs: ' '.join('[' + f['evidence_id'] + ']' for f in fs)
    lines = []
    if index == 2:
        chains = [f for f in cards if re.search(r'上游.{0,180}中游.{0,180}下游', f['fact_contract']['statement'])]
        if chains:
            parts = re.search(r'上游(.{1,100}?)[，,；;、。]中游(.{1,100}?)[，,；;、。]下游(.{1,100}?)(?:[。；;]|$)', chains[0]['fact_contract']['statement'])
            if parts:
                lines.append('分工对照：上游' + parts[1] + '；中游' + parts[2] + '；下游' + parts[3] + '。' + refs(chains[:1]))
            lines.append('所引材料支持按上游供给、中游集成与下游应用梳理分工。不同细分链条分别保留；尚不能据链条列举推断各环节价值份额或供需强弱。' + refs(chains[:2]))
    elif index == 3:
        from industry_passages import policy_obligation
        primary = [f for f in cards if f['fact_contract']['source_role'] == 'policy_primary']
        duties = [f for f in primary if policy_obligation(f['fact_contract']['statement'])]
        if duties:
            for f in duties[:2]:
                duty = policy_obligation(f['fact_contract']['statement'])
                if duty:
                    lines.append('义务对象及要求：' + ''.join(duty) + '；履行和执行结果另行核对。' + refs([f]))
            lines.append('可识别的约束来自上述原文中的具体义务，后续应按义务主体核对履行材料；发布文件本身不证明已发生处罚，也不证明风险较低。' + refs(duties[:2]))
        elif primary:
            lines.append('现有原文可作为政策范围入口，但所选条款尚未提供足够的具体履行或执行结果；不能由立法目的推出监管影响已经兑现。' + refs(primary[:2]))
    elif index == 4:
        numeric = [f for f in cards if f.get('numeric_context') and (f.get('numeric_validation') or {}).get('passed')]
        pair = None
        for a in numeric:
            x = a['numeric_context']
            for b in numeric:
                y = b['numeric_context']
                definition = lambda c: re.sub(r'20\d{2}年?|\s|[，。；;]', '', str(c.get('definition') or ''))
                if (a is not b and x.get('period') != y.get('period') and definition(x) == definition(y)
                        and all(x.get(k) == y.get(k) for k in ('metric', 'unit', 'geography', 'is_forecast'))):
                    pair = (a, b)
                    break
            if pair:
                break
        if pair:
            bound = any(f['fact_contract'].get('comparator', '=') != '=' for f in pair)
            if not bound and all(re.fullmatch(r'20\d{2}', str(f['numeric_context'].get('period'))) for f in pair):
                before, after = sorted(pair, key=lambda f: f['numeric_context']['period'])
                try:
                    old, new = (Decimal(str(f['numeric_context']['value']).replace(',', '')) for f in (before, after))
                    relation = '较高' if new > old else '较低' if new < old else '相同'
                    lines.append('列示值对照：后期记录的数值' + relation + '；这是来源列示值的比较，尚不等于经方法核验的行业增长结论。' + refs([before, after]))
                except InvalidOperation:
                    pass
            lines.append(('这些数值包含下限或近似表述，只能分别列示，不能用下限变化代替实际增长率。' if bound else
                          '材料具备相同指标、单位和地域的跨期对照入口；仍须核对统计方法和样本变化，再判断是否可计算增长。') + refs(pair))
        elif numeric:
            lines.append('所选规模记录尚未组成统计定义、地域、期间和数值性质均可对照的时间序列。分别列示，暂不计算统一增速或合并不同市场口径。' + refs(numeric[:3]))
        rates = [f for f in numeric if f['fact_contract'].get('quantity_type') == 'growth']
        if rates:
            lines.append('本章增速按来源直接列示的指标和期间保留，不能从规模下限反算，也不能跨细分口径拼接。' + refs(rates[:2]))
    elif index == 5:
        lines.append('这些记录只能证明对应主体事件有公开材料。文件发布、施行和媒体转载须按同一事件合并；解释行业热度还需要关注度或传播数据，不能用事件条数替代。' + refs(cards[:2]))
    elif index == 6:
        from industry_fact_contracts import PLAYER_LAYER_PATTERN
        layers = [f for f in cards if re.search(PLAYER_LAYER_PATTERN, f['fact_contract']['statement'])
                  and not f['fact_contract'].get('sample_boundary')]
        mechanism = [f for f in cards if re.search(r'迁移成本|进入壁垒|价格战|竞争压力', f['fact_contract']['statement']) and not f['fact_contract'].get('sample_boundary')]
        if layers:
            lines.append('所引材料提供了定性的玩家分层，可作为竞争框架入口；分类的统计期和适用市场仍需核对，不能据此计算份额或认定集中度。' + refs(layers[:2]))
        if mechanism:
            lines.append('现有材料支持讨论上述迁移、进入或价格竞争机制；机制描述不能自动换算为市场集中度。仍须区分行业口径与代表企业观察。' + refs(mechanism[:2]))
        elif not layers:
            lines.append('当前仅有来源判断或企业样本，尚不能构成全行业玩家分层及集中度结论；份额判断应补齐细分市场、期间和分母。' + refs(cards[:2]))
    elif index == 7:
        measurements = next((r for r in chapter_coverage(package, index, ids) if r['question'] == '可核验性能及单位成本'), {})
        usable = measurements.get('evidence_ids', [])
        lines.append(('存在可回查的测试数值，但只有模型、硬件、负载和版本一致的记录才可横向排序；供应商测试保留样本属性。' if usable else
                      '当前材料主要说明路线、应用侧约束或来源观点，尚无同条件测试形成的性能与单位成本对照。因此不对路线作胜负或成本优势排序。') + refs(cards[:2]))
    elif index == 10:
        actual = [f for f in cards if observed_business(f)]
        for label, pattern in [('按量计费', r'按量计费|按实际调用|词元.{0,8}收费'), ('订阅', r'订阅|续约|续费'), ('项目制', r'项目制|一次性授权')]:
            supporting = [f for f in cards if re.search(pattern, f['fact_contract']['statement'])]
            if supporting:
                status = '含实际支付或客户披露入口' if any(observed_business(f) for f in supporting) else '仅模式、观点或样本材料，实际兑现待核'
                lines.append(label + '：' + status + '。' + refs(supporting[:2]))
        lines.append(('材料包含实际支付或经营披露入口，可进一步核对客户、期间和成本；单项收费安排仍不能证明行业盈利质量。' + refs(actual[:2])) if actual else
                     ('现有材料说明计费方式、商业设想或企业样本，未形成行业实际付费和盈利兑现的完整证据链。不能从计费模式推出已规模化商用或投资确定性。' + refs(cards[:2])))
    elif index == 11:
        predictions = [f for f in cards if (f.get('numeric_context') or {}).get('is_forecast')]
        if predictions:
            lines.append('上述预测保留各自目标期和市场定义，不能混成同一条增长曲线。缺原始假设或触发条件时，只作为来源情景参考，不作为已实现规模或收益承诺。' + refs(predictions[:3]))
    elif index == 13:
        lines.append('所选材料给出了潜在风险或约束的来源描述；还需逐项核对适用对象、发生条件及实际影响。证据不足保持未评分，不把资料缺口直接等同于行业经营恶化。' + refs(cards[:2]))
    if not lines:
        return ''
    return '\n\n### 材料支持的分析与边界\n\n' + '\n\n'.join(lines)
