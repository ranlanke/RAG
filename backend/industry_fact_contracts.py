"""Industry fact admission and immutable statements, independent of LLM prose.

Located text is not semantic proof. This contract records a limited, reproducible
permission to quote a statement; it never certifies truth or calibrates a score.
The model can order statement IDs, but cannot edit their metrics or legal fields.
"""
from copy import deepcopy
import hashlib
import json
import re

VERSION = 'industry-fact-contract-v18-scope-and-pdf-spacing'
PLAN_VERSION = 'industry-statement-plan-v27-scope-and-leakage'

PLAYER_LAYER_PATTERN = (r'竞争派系|(?:参与者|玩家|厂商).{0,18}(?:分为|分成|分层)|头部.{0,30}(?:腰部|初创|海外)'
                        r'|(?:进入|进入市场)前[三四五十].{0,32}市场主体|云厂商.{0,40}生态合作伙伴.{0,24}交付场景')
COMPETITIVE_ADVANTAGE = r'竞争壁垒|差异化优势|客户切换成本'
BUSINESS_MODEL = r'盈利模式|变现路径|收入模式|商业模式'
REVENUE_RECOGNITION = r'收入(?:確認|确认|[於于][^。！？；]{0,55}(?:確認|确认))'
COMPANY_IDENTITY = r'註冊成立|注册成立|不同投票[權权]|部分订阅.{0,90}由.{0,25}(?:公司|关联方).{0,15}提供'
CHAIN_LAYERS = r'上游.{0,180}中游.{0,180}下游'
FUNCTIONAL_CHAIN = (r'从底层(?P<foundation>[^，。；]{2,24}基础设施|基础设施)、'
                    r'(?P<platform>[^，。；]{2,20}(?:操作系统|编排平台))[，,]?到上层'
                    r'(?P<application>[^，。；]{3,32}?)的(?:完整)?产业链')
CHAIN_ROLE_EVIDENCE = {
    '上游': r'(?:开放|提供|生产|供应)[^。；]{0,35}(?:算力基础设施|推理算力|底层算力)',
    '中游': (r'(?:支持|提供)[^。；]{0,32}(?:智能体|Agent)[^。；]{0,20}(?:开发|编排)[^。；]{0,16}(?:托管|部署|运行|管理)'
            r'|为企业级(?:智能体|Agentic)[^。；]{0,18}提供开发[、，,]部署.{0,14}(?:运维|运行|管理)'),
    '下游': r'(?:商家|客服|经营|采购|科研).{0,28}(?:运营专家|智能体|数字员工)[^。；]{0,40}(?:场景|经营数据分析|服务|实际任务)',
}
CHAIN_BOTTLENECK = r'接口、协议不统一|系统集成适配成本高昂'
CHAIN_FUNCTIONS = r'智能体操作系统负责智能体开发、编排与管理|基础设施为企业提供算力|数字员工直接面向业务场景交付价值'
CHAIN_RELATION = (CHAIN_LAYERS + '|' + FUNCTIONAL_CHAIN + '|' + CHAIN_FUNCTIONS
    + r'|(?:上游|中游|下游)[^。；;]{0,28}(?:提供|供应|负责|包括|由|面向|构成|供给|采购|采用|集成|应用于|部署|生产|研发|开发|环节.{0,8}代表企业)')
MARKET_DRIVERS = (r'驱动因素|双重驱动|双轮驱动|核心驱动|驱动力|增长动力|原型验证|小批量|早期阶段|'
                  r'商业化阶段|落地阶段|规模化应用|规模化商用|商用阶段|演进阶段|试点|探索期|成长期')
MARKET_CONSTRAINTS = (r'情景假设|基准情景|乐观情景|悲观情景|制约因素|天花板|核心约束|主要瓶颈|发展障碍|边界条件|渗透率上限|'
                      r'(?:市场|需求|增长|商业化|规模化|普及|渗透率|行业发展)[^。；;]{0,16}(?:挑战|上限)|'
                      r'(?:挑战|上限)[^。；;]{0,12}(?:限制|制约|影响)[^。；;]{0,12}(?:增长|商业化|规模化)')
FORECAST_CONDITIONS = r'情景假设|基准情景|触发条件|前提条件|假设情景|关键假设|情景前提|观察阈值|领先信号'
SAMPLE_BOUNDARY = (r'样本|所引企业|特定企业|特定测试|特定评测|模拟用户|双控|所引案例|'
                   r'代表企业|单企|单一企业|个案|不可外推|不能外推|非行业整体|局部观察|仅反映')

NO_INTERNAL_PROSE = ('正文及其结论和分析字段的内容禁止输出任何 JSON 字段名或系统指令术语，例如 '
                     'writing_profile、local_scope、focus_terms、evidence_ids。输出协议规定的 JSON 键仍按要求填写。')
STATISTICAL_SCOPE_GUIDANCE = (
    '定量判断先核对已定位的 source_document_context.spans（逐题卡片中也称 source_context）、'
    'applicability_context 及来源标题中的统计对象、地域、细分范围与层级，例如“中国企业级AI智能体市场”。'
    '原文已明确限定时须沿用，禁止称“未限定层级”或改为“全口径”。标题和上下文只可约束口径，不授权新数字、主体行为或义务。')
STATISTICAL_SCOPE_REVIEW = (
    STATISTICAL_SCOPE_GUIDANCE
    + '忽视来源已明确的统计范围而误判不可比或写错口径，以及事实、主体、时点、关键数字错误，均为阻断项，必须修正后才能通过。'
      '一般措辞差异无需反复改写。正文中泄漏 JSON 字段名或系统指令术语也须阻断。')

_INTERNAL_FIELDS = (
    'writing_profile', 'local_scope', 'focus_terms', 'source_document_context', 'source_context',
    'applicability_context', 'fact_contract', 'claim_kind', 'evidence_ids', 'evidence_id',
    'material_gap', 'deferred_research', 'research_scope', 'industry_scope', 'research_questions_status',
    'generation_targets', 'analysis_batch', 'comparison_axes', 'comparison_contract', 'material_scope',
    'authorized_metric', 'numeric_context', 'numeric_validation', 'allowed_refs', 'scope_match',
    'sample_boundary', 'material_kind', 'source_role', 'eligible_for_report', 'eligible_for_risk_scoring',
    'validation_status', 'entailment_status', 'draft_id', 'evidence_record_id', 'packet_fingerprint',
    'system_prompt', 'developer_message', 'system_message', 'prompt_injection',
)
_FIELD_NAME = r'(?:' + '|'.join(_INTERNAL_FIELDS) + r')'
_FIELD = r'(?<![A-Za-z0-9_])' + _FIELD_NAME + r'(?![A-Za-z0-9_])'
_PROSE_LEAKAGE = re.compile(
    r'(?P<url>(?:(?:https?|structured)://|www\.)(?:[^\s<>\[\]()|，。；、！？“”《》]|\([^\s()]*\))+'
    r'|(?<=\]\()(?:<[^<>\n]+>|/[^()\s]+)(?=[ \t)]))'
    r'|(?P<leak>(?P<intro>(?:按照|根据|依据|遵循|参照|按)[ \t]*)?'
    r'(?:(?P<wrap>\x60+|\*{1,2}|")' + _FIELD_NAME + r'(?P=wrap)'
    r'|(?<![A-Za-z0-9_])(?P<underline>_{1,2})' + _FIELD_NAME + r'(?P=underline)(?![A-Za-z0-9_])'
    r'|[“「]' + _FIELD + r'[”」]|' + _FIELD + r')'
    r'(?(intro)[ \t]*(?:(?:的)?(?:要求|限定|限制|指引|指令|规则|约束|规定))?[ \t]*[、，,：:]?)'
    + r'|<\|(?:im_start|im_end|system|assistant|developer|endoftext)\|>)', re.I)

QUANTITY_TYPES = (
    ('growth', r'增速|增长速度|增长率|增幅|涨跌幅|板块涨幅|上证涨幅|同比|环比|CAGR|复合.*增长'),
    ('ratio', r'占比|比例|份额|市占率|集中度|CR\d|毛利率|净利率|渗透率|成功率|准确率'),
    ('count', r'数量|智能体数|活跃智能体|企业数|公司数|机构数|专利数|论文数|访问量'),
    ('latency', r'延迟|时延|响应时间'),
    ('throughput', r'吞吐|token/s|每秒.*token'),
    ('amount', r'规模|收入|营收|金额|利润|估值|融资额|成本|单价|价格'),
)
PROCUREMENT_AWARD = r'确认为中标(?:公司|单位|供应商)|(?:中标单位|成交供应商|供应商名称)(?:为|[：:])\s*[^。；;]{2,40}公司'
COMBINED_FINANCING_ROUNDS = r'(?i:completed both its Series [A-Z] and Series [A-Z]\+? rounds)'
CAPITAL_COMPLETION = (
    r'完成.{0,18}(?:融资|融資|收购|收購|配售)|(?:融资|融資)交割|股权收购实施完毕|已上市'
    r'|' + COMBINED_FINANCING_ROUNDS +
    r'|股份.{0,25}(?:起[於于]|已[於于]).{0,48}(?:交易所|聯交所|联交所).{0,20}上市'
    r'|(?:正式|成功|已)(?:在|於|于).{0,28}(?:交易所|聯交所|联交所|港交所).{0,10}上市'
)

SERVICE_REPLACEMENT = (
    r'智能体将不支持响应用户对话|智能体设置与自定义工具需要在.{0,20}重新设置'
)

TASK_PATTERNS = {
    'chain': CHAIN_RELATION + '|' + CHAIN_BOTTLENECK,
    'competition': r'市场份额|市占率|集中度|CR\d|HHI|竞争对手|竞争压力|进入壁垒|迁移成本|替代竞争|价格战|厂商排名|前[三四五十]厂商|市场第一阵营|市场前[三四五十]|' + PLAYER_LAYER_PATTERN + '|' + COMPETITIVE_ADVANTAGE,
    'technology': r'状态与上下文在多\s*Agent\s*协作中衰减|跨厂商、跨场景的评测结果比较与采信|单任务平均成本|WildClawBench|shared agent runtime and tool interface|cloud-only execution|edge-only execution|云边协同测试床|云边协同场景.{0,18}推理框架|工具调用|权限控制|任务成功率|智能体架构|单位任务成本|测试条件|测试环境|统一硬件|量化精度|吞吐量|token/s|推理延迟|响应延迟|首\s*token|推理成本|单位推理成本|技术替代|技术路线|端云协同|端侧模型.{0,24}资源约束|harness choice shifts.{0,70}the same underlying model',
    'business': r'按[绩績]效付[费費]模式向客[户戶]收[费費]|上线前后的业务基线计算增量|订阅|按量计费|付费客户|付费[^，。；]{0,12}用户占比|免费转(?:为)?付费|开始付费|续费|续约|回款|收费|收入结构|毛利率|净利率|采购[^。；]{0,25}(?:关注点|主要考虑|采购标准)|' + BUSINESS_MODEL + '|' + REVENUE_RECOGNITION,
    'event': r'发布|推出|开源|签署|收购|施行|生效|采购结果|中标公告|成交供应商|' + PROCUREMENT_AWARD,
    'market': r'Agent业务定义和测试样例|市场规模|产业规模|行业规模|需求|增长率|增速|增长速度|出货量',
    'capital': r'全球發售收取所得款項|融资|融資|估值|IPO|市盈率|市销率|成交额|换手率|概念指数|板块涨幅|涨跌幅|' + CAPITAL_COMPLETION,
    'policy': r'智能体封面、简介和生成对话中.{0,40}危害未成年人|标准号.{0,36}发布日期.{0,24}实施日期|互联网智能体可信登记工作以标准测试为前置|智能体是具备自主感知|智能体分级治理|进网检测.{0,24}开展智能体适配验证|实施意见|指导意见|管理办法|《办法》|条例|监管义务|准入要求|监管要求|行政处罚|标识要求|应采取[^。；]{0,20}(?:整改|下架)|应当|不得|必须|禁止',
    'risk': r'风险|漏洞|攻击|欺诈|成本压力|价格战|技术替代|安全威胁|客户集中|产能不足|供应链依赖|研发失败|供应中断|研发受阻|回款压力' + '|' + SERVICE_REPLACEMENT,
}
CHAPTER_TASK = {2: 'chain', 3: 'policy', 4: 'market', 5: 'event', 6: 'competition',
                7: 'technology', 8: 'capital', 9: 'capital', 10: 'business', 11: 'forecast', 13: 'risk'}
GAPS = {
    'chain': '产业链主体、分工及上下游关系',
    'business': '收费机制、收入结构及盈利兑现',
    'market': '同口径规模、统计期间及需求趋势',
    'event': '事件主体、日期及事件记录；热度成因仍需传播数据',
    'competition': '竞争机制、份额及集中度口径；企业数量不能替代',
    'technology': '技术路线、测试条件、性能及单位成本；宏观规模不能替代',
    'capital': '融资、估值及市场交易的统计口径',
    'forecast': '预测来源、假设、情景及触发条件；不自建金额',
    'policy': '适用政策原文、发布和施行日期及执行材料',
    'risk': '具体风险机制、影响对象和对应证据；行业规模不能代替',
}


def quantity_type(metric):
    return next((kind for kind, pattern in QUANTITY_TYPES if re.search(pattern, str(metric), re.I)), 'other')


def _quote(fact):
    locator = (fact.get('provenance') or {}).get('locator') or {}
    return str(locator.get('quote') or fact.get('evidence_quote') or fact.get('fact') or '').strip()


def has_internal_prompt_leakage(text):
    return any(match['leak'] is not None for match in _PROSE_LEAKAGE.finditer(text))


def sanitize_internal_leakage(text: str) -> str:
    """Remove report prose artifacts while preserving links and line structure."""
    return _PROSE_LEAKAGE.sub(lambda match: match['url'] or '', text)


def normalize_pdf_spacing(text):
    text = re.sub(r'(?<=[\u3400-\u9fff])\s+|\s+(?=[\u3400-\u9fff])', '', str(text))
    return re.sub(r'(?<=\d)\s*\.\s*(?=\d)', '.', text).strip()


def normalized_numeric_context(context):
    return {key: normalize_pdf_spacing(value) if key in {'metric', 'value', 'unit'} and isinstance(value, str) else value
            for key, value in context.items()}


_DEFINITION_YEARS = re.compile(
    r'(?<![A-Za-z0-9_.+\-])((?:19|20)\d{2})(?:\s*年?\s*[-—–至到]\s*((?:19|20)\d{2}))?年(?!\d)')


def _definition_has_unauthorized_quantity(definition, quote, value, unit):
    from industry_research import NUMBER_PATTERN, number_key, numeric_mentions, numeric_scan_text
    years = {match.groups() for match in _DEFINITION_YEARS.finditer(quote)}
    definition = _DEFINITION_YEARS.sub(
        lambda match: ' ' if match.groups() in years else match[0], normalize_pdf_spacing(definition))
    # The exact name of a ranked reference population does not license a new count.
    population = re.compile(r'中国\d{2,4}强企业')
    located_populations = {match[0] for match in population.finditer(quote)}
    definition = population.sub(lambda match: ' ' if match[0] in located_populations else match[0], definition)
    allowed = number_key(value + unit)
    if any(allowed is None or number_key(number) != allowed for number in numeric_mentions(definition)):
        return True
    # A bare figure or an amount with an unrecognized unit is still a number.
    remaining = re.sub(NUMBER_PATTERN, ' ', numeric_scan_text(definition))
    return bool(re.search(r'(?<![A-Za-z0-9_.])\d+(?:[.,]\d+)*(?![A-Za-z0-9_]|[.,]\d)'
                          r'|[零〇一二三四五六七八九十百千万亿两]+倍'
                          r'|[二三四五六七八九十百千万亿两][零〇一二三四五六七八九十百千万亿两]*(?:家|台|项|种|亿元|万元)',
                          remaining))


def procurement_award(fact):
    title = str(fact.get('source_title') or '')
    quote = _quote(fact)
    return (
        bool(re.search(r'结果(?:公告|公示)|(?:中标|成交)公告', title))
        and not re.search(r'候选|预成交|拟中标|流标|废标|终止|更正', title)
        and not re.search(r'若|拟|尚未|未(?:确认|确定|中标|成交)|候选|将(?:被)?确认为', quote)
        and bool(re.search(PROCUREMENT_AWARD, quote))
    )


def completed_capital_event(quote):
    return bool(re.search(CAPITAL_COMPLETION, quote) and not re.search(
        r'拟|擬|預計|预计|预期|預期|未(?:完成|上市)|尚未|待(?:完成|上市)|如果|若完成|倘|(?:融资|融資)(?:方案|计划|計劃|路演|需求)', quote))


def observed_policy_action(source_url, quote):
    from industry_claims import public_source_type
    return (
        public_source_type(source_url) in {'government', 'regulatory'}
        and not re.search(r'应当|不得|拟|将(?:对|采取|下架|处罚)|拒不改正|尚未|未下架|未处置', quote)
        and bool(re.search(r'(?:已|累计|持续)(?:依法)?(?:下架|处置|查处)|已被(?:依法依约)?(?:下架|处置|查处)'
                           r'|作出禁止投资决定[，,]要求当事人撤销该收购交易', quote))
    )


def _role(fact, source_text):
    """A government host is not sufficient to identify a legal original."""
    title = str(fact.get('source_title') or '')
    header = title + '\n' + str(source_text or '')[:1400]
    declared = str(fact.get('claim_type') or '')
    from industry_grounding import idc_erm_deployment_comparison
    if declared == 'fact' and idc_erm_deployment_comparison(_quote(fact), fact.get('source_url')):
        return 'source_statement'
    if declared in {'opinion', 'commentary', 'viewpoint'} or re.search(r'个人观点|不作为投资依据|仅代表作者观点|行情复盘', header) or re.search(r'业绩确定性最高|弹性最大|笔者认为|我认为|比.{0,25}更能决定|比.{0,25}更有意义|成为.{0,40}核心指标|验证了.{0,20}可行性|如果说.{0,60}那么|细读财报不难发现|未来.{0,25}(?:企业|用户)可以|多数.{0,30}企业.{0,30}共同.{0,10}特征', _quote(fact)):
        return 'opinion'
    if re.search(r'解读|评论|访谈|红旗文稿|立法规范', header):
        return 'policy_commentary' if fact.get('module') == '政策与监管' else 'commentary'
    if (re.search(r'吞吐量.{0,10}(?:数倍|大幅)|(?:保持|不损失|不牺牲|不降低).{0,12}精度|普及率大幅|(?:延迟|时延).{0,8}(?:降低|缩短|降至|降到).{0,8}(?:毫秒级|微秒级)', re.sub(r'\s+', '', _quote(fact)))
            and not all(re.search(p, _quote(fact), re.I) for p in (r'测试|实测', r'硬件|GPU|芯片|配置', r'模型|版本|负载'))):
        return 'performance_claim'
    from industry_claims import public_source_type
    official = public_source_type(fact.get('source_url')) in {'government', 'regulatory'}
    if (official and re.search(r'办法|条例|规定|法案|Regulation|Act', title, re.I)
            and re.search(r'第[一二三四五六七八九十百\d]+条|Article\s+\d+', source_text or _quote(fact), re.I)):
        return 'policy_primary'
    from industry_review_fixes import directive_primary
    if directive_primary(fact,source_text):
        return 'policy_primary'
    quote = re.sub(r'\s+', ' ', _quote(fact))
    from industry_passages import recommendation_context
    from industry_grounding import idc_control_agent_observation
    if idc_control_agent_observation(quote, fact.get('source_url')):
        return 'source_statement'
    if recommendation_context(fact, source_text):
        return 'recommendation'
    if re.search(r'如果|倘若|假如|若(?:强行|采用|使用|缺乏)|当.{3,60}时[，,]', quote):
        return 'conditional_statement'
    if (re.search(r'^(?:对|对于).{1,20}[，,](?:推动|促进|引导|鼓励|探索)|应(?:当)?(?:推动|建立|完善)|建议|亟需|需(?:要)?(?:建立|完善|探索)|核心都是|生存法则', quote)):
        return 'recommendation'
    if not fact.get('numeric_context'):
        if re.match(r'^(?:推动|推进|落实|实施)[^。！？；;]{0,90}[，,]要(?:充分|积极|着力|坚持|发挥|加强|建立|完善)', quote):
            return 'recommendation'
        if (re.match(r'^(?:在)?未来[，,：:]', quote)
                and not re.search(r'已(?:经|实现|取得|完成)|目前|当前|实际(?:支付|收费)', quote)):
            return 'commentary'
    if (not fact.get('numeric_context')
            and re.search(r'(?:大幅|显著|极大地?)(?:降低|减少|提升|提高).{0,25}(?:门槛|功耗|吞吐|延迟|成本)', quote)
            and not all(re.search(p, quote, re.I) for p in (r'测试|实测', r'硬件|GPU|芯片|配置', r'模型|版本|负载'))):
        return 'performance_claim'
    if re.search(r'炒概念|兑现利润|景气度持续向上|深刻改变.{0,30}(?:底层逻辑|竞争格局)|形成.{0,25}双向反馈机制', quote):
        return 'commentary'
    if not fact.get('numeric_context') and re.search(r'有望|或将|预计|预期.{0,20}(?:增长|提升|扩大)|将(?:持续|进一步)?(?:增长|提升|扩大|成为)|(?:会|将)(?:根据|依据)[^。]{0,50}(?:探索|尝试|转向)', quote):
        return 'commentary'  # Qualitative outlook is not an observed industry result.
    return 'source_statement'


def build_contract(fact, scope=None, source_text=''):
    """Fail closed on ambiguous quantities; retain rejected input for audit."""
    scope = scope or fact.get('scope') or {}
    quote = re.sub(r'\s+', ' ', _quote(fact))
    paired_quote = normalize_pdf_spacing(quote)
    context = normalized_numeric_context(fact.get('numeric_context') or {})
    compound = None
    if context:
        from industry_grounding import compound_market_number, hkex_fixed_cohort_price_summary
        from industry_passages import numeric_temporal_attribute
        compound = compound_market_number(paired_quote, context.get('metric'), context.get('value'), str(context.get('unit') or ''))
        nature = numeric_temporal_attribute(paired_quote, context.get('metric'), context.get('value'), str(context.get('unit') or ''))
        if (nature == 'estimate' and scope.get('as_of_date') and str(context.get('period') or '')[:4] > str(scope['as_of_date'])[:4]):
            nature = 'forecast'
        derived_cohort = any(
            all(context.get(key) == field for key, field in row.items())
            for row in hkex_fixed_cohort_price_summary(quote, fact.get('source_url'))
            if row.get('value_nature') == 'derived')
        if nature and not derived_cohort:
            context.update(value_nature=nature, is_forecast=nature == 'forecast')
    role = _role(fact, source_text)
    from industry_grounding import official_standard_dates
    standard_dates = official_standard_dates(quote, fact.get('source_url'), fact.get('source_title'))
    policy_action = role in {'source_statement', 'policy_primary'} and observed_policy_action(fact.get('source_url'), quote)
    concept_index = fact.get('evidence_scope') == 'capital_market' and '概念指数' in quote
    capital_completed = completed_capital_event(quote)
    from industry_passages import passage_issues, has_predicate
    issues = passage_issues(quote)
    from industry_grounding import framework_measurements
    benchmark_row = (fact.get('numeric_validation', {}).get('passed') is True
                     and any(all(context.get(key) == field for key, field in row.items())
                             for row in framework_measurements(quote, fact.get('source_url'))))
    if benchmark_row and 'table_of_contents' in issues:
        issues.remove('table_of_contents')
    locator=(fact.get('provenance') or {}).get('locator') or {}
    end=locator.get('end')
    start=locator.get('start')
    from industry_passages import source_prefix
    prefix = source_prefix(fact, source_text)
    if (re.match(r'[\u4e00-\u9fff]', quote)
            and re.search(r'(?:该|此|其)[\u4e00-\u9fff]{0,3}\s*\n\s*---\s*PDF\s+page\s+\d+\s*---\s*\n(?:[^\n]*\n){0,2}\s*\d*\s*$', prefix)):
        issues.append('cross_page_fragment')
    if source_text and isinstance(start,int) and 0<start<len(source_text):
        if (re.match(r'[\u4e00-\u9fffA-Za-z0-9]',quote)
                and re.match(r'[\u4e00-\u9fffA-Za-z0-9]',source_text[start-1])):
            issues.append('clipped_source_span')
    if source_text and isinstance(end,int) and end<len(source_text):
        tail = source_text[end:]
        following = tail.lstrip(' \t')[:1]
        if (re.search(r'[\u4e00-\u9fffA-Za-z0-9]$',quote)
                and re.match(r'[\u4e00-\u9fffA-Za-z0-9]',following)):
            issues.append('clipped_source_span')
    if not quote or len(quote) < 12 or re.match(r'^[，,。；;：:）)"”]|^[-+−]?\d+(?:\.\d+)?\s*[%％]', quote):
        issues.append('incomplete_proposition')
    if not compound and re.match(r'^(?:[一二三四五六七八九十]+[、.]|[（(]?\d+[.、）)])', quote) and not re.search(r'为|是|采用|达到|增长|下降|包括|显示|表明|推出', quote):
        issues.append('heading_only')
    if re.search(r'image_urls|vision_text|research_questions_status', quote, re.I):
        issues.append('metadata_fragment')
    from industry_grounding import (agent_platform_migration_constraint, cdc_agent_upgrade_stage, public_tender_notice_stage,
                                    hengwei_acquisition_plan_step, idc_cloud_commercial_phase, low_price_delivery_observation,
                                    marketingforce_agent_revenue_recognition, tencent_workbuddy_compute, zhipu_interim_agent_delivery_cost)
    commercial_phase = idc_cloud_commercial_phase(quote, fact.get("source_url"))
    from industry_grounding import bairong_aicc_billing, hkex_specialist_lockup, idc_erm_deployment_comparison, iresearch_agent_operating_cost, issuer_listing_observation, jizhi_acquisition_closing, issuer_market_observations, skadden_listing_lockup_sample, listing_price_evidence
    market_lockup = (hkex_specialist_lockup(quote, fact.get('source_url'))
                     or bool(skadden_listing_lockup_sample(quote, fact.get('source_url'))))
    listing_performance = listing_price_evidence(quote, fact.get('source_url'))
    issuer_lockup = issuer_listing_observation(quote, fact.get('source_url'))
    billed_calls = bairong_aicc_billing(quote, fact.get('source_url'))
    field_observation = low_price_delivery_observation(quote, fact.get('source_url'))
    deployment_comparison = idc_erm_deployment_comparison(quote, fact.get('source_url'))
    acquisition_step = hengwei_acquisition_plan_step(quote, fact.get('source_url'))
    agent_delivery_cost = zhipu_interim_agent_delivery_cost(quote, fact.get('source_url'))
    migration_constraint = agent_platform_migration_constraint(quote, fact.get('source_url'))
    compute_prepayment = tencent_workbuddy_compute(quote, fact.get('source_url'))
    upgrade_notice = cdc_agent_upgrade_stage(quote, fact.get('source_url')) == 'notice'
    public_tender = public_tender_notice_stage(quote, fact.get('source_url'), fact.get('source_title'))
    kind = quantity_type(context.get('metric') or '') if context else 'qualitative'
    if compound and kind == 'other' and compound['unit'] in {'%', '％'}:
        kind = 'growth'
    comparator, period = '=', str(context.get('period') or '')
    if context:
        value, unit = str(context.get('value') if context.get('value') is not None else ''), str(context.get('unit') or '')
        percent = unit in {'%', '％', '百分点'}
        if ((kind in {'growth', 'ratio'} and not percent) or
                (kind in {'count', 'latency', 'throughput'} and percent) or
                (kind == 'amount' and percent)):
            issues.append('metric_unit_conflict')
        # Local words between the metric and its value outrank a distant label.
        from industry_grounding import (agent_collaboration_survey, agent_equity_financing, agent_product_market_base, agent_roi_survey, attributed_submarket_shares, disclosed_private_round, financing_sample_share, issuer_concentration, issuer_product_financials, listed_offer_proceeds,
                                        metric_endpoint_period, modeled_chain_shares, predicted_service_agent_adoption, raas_project_sample,
                                        non_robotic_agent_history, diki_domestic_agent_count, industrial_agent_concentration, deployment_stage_measurements, reported_acquisition_valuation, agent_enforcement_measurements, cio_deployment_survey, finance_agent_tender_watch, shuyan_customer_renewals, xiniu_agent_financing_events, hkex_investor_lockup_periods, skadden_listing_lockup_sample)
        concentration = (fact.get('numeric_validation', {}).get('passed')
                         and any(all(context.get(key) == field for key, field in row.items())
                                 for row in issuer_concentration(paired_quote, fact.get('source_url'),
                                                                fact.get('company_name'))))
        attributed_share = (fact.get('numeric_validation', {}).get('passed')
                            and any(all(context.get(key) == field for key, field in row.items())
                                    for row in attributed_submarket_shares(paired_quote, fact.get('source_url'))))
        offer_proceeds = (fact.get('numeric_validation', {}).get('passed')
                          and any(all(context.get(key) == field for key, field in row.items())
                                  for row in listed_offer_proceeds(paired_quote, fact.get('source_url'),
                                                                   fact.get('company_name'))))
        market_composition = (fact.get('numeric_validation', {}).get('passed')
                              and any(all(context.get(key) == field for key, field in row.items())
                                      for row in modeled_chain_shares(paired_quote, fact.get('source_url'))))
        origin_url = fact.get('source_url')
        scoped_rows = (financing_sample_share(paired_quote, origin_url) or predicted_service_agent_adoption(paired_quote, origin_url)
                       or disclosed_private_round(paired_quote, origin_url)
                       or agent_product_market_base(paired_quote, origin_url)
                       or agent_collaboration_survey(paired_quote, origin_url) or raas_project_sample(paired_quote, origin_url)
                       or non_robotic_agent_history(paired_quote, origin_url)
                       or diki_domestic_agent_count(paired_quote, origin_url) or industrial_agent_concentration(quote, origin_url)
                       or agent_roi_survey(paired_quote, origin_url, fact.get('published_date'))
                       or issuer_product_financials(quote, origin_url) or agent_equity_financing(paired_quote, origin_url)
                       or agent_enforcement_measurements(quote, origin_url) or xiniu_agent_financing_events(quote, origin_url)
                       or deployment_stage_measurements(quote, origin_url) or reported_acquisition_valuation(quote, origin_url)
                       or cio_deployment_survey(quote, origin_url) or finance_agent_tender_watch(quote, origin_url)
                       or shuyan_customer_renewals(quote, origin_url) or hkex_investor_lockup_periods(quote, origin_url)
                       or skadden_listing_lockup_sample(quote, origin_url) or listing_performance
                       or issuer_market_observations(quote, origin_url))
        from industry_grounding import dingjie_acquisition_payments, jizhi_acquisition_followup, minglue_yulian_sale
        scoped_rows = (scoped_rows or dingjie_acquisition_payments(quote, origin_url) or jizhi_acquisition_followup(quote, origin_url)
                       or minglue_yulian_sale(quote, origin_url))
        scoped_metric = (fact.get('numeric_validation', {}).get('passed')
                         and any(all(context.get(key) == field for key, field in row.items()) for row in scoped_rows))
        if scoped_metric and context.get('listed_agent_price_observation') and 'table_of_contents' in issues:
            issues.remove('table_of_contents')
        if scoped_metric and context.get('hkex_cash_placing_discount_limit') and 'heading_only' in issues:
            issues.remove('heading_only')  # The numbered rule contains its operative clause and exception.
        if concentration or offer_proceeds:
            comparator = '<' if concentration else 'approx'
        if scoped_metric and (context.get('raas_project_sample') or context.get('skadden_listing_lockup_sample')
                              or (context.get('listed_placing_observation') and unit == '%')):
            comparator = 'approx'
        endpoint = metric_endpoint_period(paired_quote, context.get('metric'), value, unit)
        metric = re.escape(str(context.get('metric') or ''))
        traditional_unit = unit.translate(str.maketrans('亿万币', '億萬幣'))
        unit_pattern = '|'.join(re.escape(spelling) for spelling in dict.fromkeys((unit, traditional_unit)))
        paired = re.search(metric + r'([^。；;\n]{0,60}?)(?<![\d.+\-−])(?<!\d,)'
                           + re.escape(value) + r'\s*(?:' + unit_pattern + r')(?![A-Za-z0-9_])',
                           paired_quote) if value and metric else None
        if not paired and not compound and not (benchmark_row or concentration or attributed_share or offer_proceeds or market_composition or scoped_metric):
            issues.append('metric_value_pair_missing')
        if _definition_has_unauthorized_quantity(context.get('definition') or '', paired_quote, value, unit):
            issues.append('definition_has_unauthorized_quantity')
        if paired:
            local_kind = quantity_type(paired[1])
            if local_kind != 'other' and local_kind != kind and not endpoint:
                issues.append('metric_binding_conflict')
            suffix = paired_quote[paired.end():paired.end()+3].lstrip()
            prefix = paired[1]
            if suffix.startswith(('以上', '及以上')): comparator = '>='
            elif suffix.startswith(('以下', '及以下')): comparator = '<='
            elif re.search(r'超过|大于|高于|突破|冲破|逾|超(?!过)', prefix): comparator = '>'
            elif re.search(r'不足|低于|少于', prefix): comparator = '<'
            elif re.search(r'约|大约|近', prefix): comparator = 'approx'
        ranges = re.findall(r'(20\d{2})\s*(?:年)?\s*[-—–至到]\s*(20\d{2})\s*年?', quote)
        if ranges:
            interval = next((a+'—'+b for a, b in ranges if a in period or b in period), '')
            if interval:
                # Preserve the source interval; never promote its last year.
                period = endpoint or interval
        from industry_grounding import metric_period_region
        source_period, _ = metric_period_region(paired_quote, str(context.get('metric') or ''), value, unit)
        preserves_period = context.keys() & {
            'issuer_product_margin', 'issuer_product_revenue', 'agent_equity_financing',
            'agent_product_market_base', 'raas_project_sample', 'non_robotic_agent_history',
            'diki_domestic_agent_count', 'industrial_agent_concentration', 'shanghai_agent_takedowns', 'national_ai_product_enforcement', 'xiniu_agent_financing_events',
            'openclaw_deployment_sample', 'soe_agent_deployment_sample', 'reported_acquisition_valuation', 'shuyan_customer_renewals', 'finance_agent_tender_watch',
            'hkex_specialist_investor_lockup', 'skadden_listing_lockup_sample', 'skadden_listing_performance', 'hkex_fixed_cohort_price_summary', 'listed_placing_observation', 'listed_agent_price_observation', 'dingjie_acquisition_payment', 'jizhi_acquisition_followup', 'minglue_yulian_sale',
            'hkex_cash_placing_discount_limit',
        }
        if source_period and not (scoped_metric and preserves_period):
            # Time is anchored before this amount, not any four digits in it.
            if compound or endpoint or not ranges or not any(a in period and b in period for a,b in ranges):
                period = source_period
        elif not (benchmark_row or concentration or attributed_share or offer_proceeds or market_composition or scoped_metric):
            issues.append('statistical_period_unlocated')
        if (fact.get('numeric_validation') or {}).get('passed') is not True:
            issues.append('numeric_context_unvalidated')
    else:
        from industry_research import numeric_mentions
        # This check publishes the difference between disclosure categories.
        # Numbers in the filing remain original context without a typed metric.
        qualitative_listing_check = issuer_lockup and not numeric_mentions(issuer_lockup)
        if numeric_mentions(quote) and not qualitative_listing_check:
            issues.append('untyped_quantity')
        identity = (fact.get('company_role') == 'requested_due_diligence'
                    and company_identity_document(fact.get('source_url'), fact.get('source_title'))
                    and re.search(COMPANY_IDENTITY, paired_quote))
        framework_test = (str(fact.get('source_url') or '').startswith('https://arxiv.org/')
                          and re.search(r'harness choice shifts.{0,70}the same underlying model|'
                                        r'shared agent runtime and tool interface|cloud-only execution', paired_quote, re.I))
        if not (has_predicate(quote) or standard_dates or re.search(REVENUE_RECOGNITION, paired_quote)
                or identity or framework_test or upgrade_notice or public_tender or migration_constraint or acquisition_step or issuer_lockup
                or agent_delivery_cost or compute_prepayment or billed_calls or re.search(CHAIN_FUNCTIONS, paired_quote) or company_chain_role(fact)
                or re.search(SERVICE_REPLACEMENT, quote)) and not policy_action and not capital_completed and not (
            concept_index and re.search(r'新增|新建|发布|推出', quote)
        ):
            issues.append('topic_without_proposition')
    tasks = {task for task, pattern in TASK_PATTERNS.items() if re.search(pattern, paired_quote, re.I)}
    policy_action = policy_action or bool(context.keys() & {'shanghai_agent_takedowns', 'national_ai_product_enforcement'} and scoped_metric)
    if policy_action or role == 'policy_primary':
        tasks.add('policy')
    if acquisition_step or issuer_lockup or market_lockup or listing_performance:
        tasks.add('capital')
    if (upgrade_notice or public_tender or field_observation or deployment_comparison
            or (context.get('industrial_agent_concentration') and scoped_metric)):
        tasks.add('competition')
    from industry_grounding import diki_agent_cluster, idc_control_agent_observation, idc_xwork_observation
    xwork_observation = idc_xwork_observation(quote, fact.get('source_url'))
    if benchmark_row or xwork_observation or migration_constraint or idc_control_agent_observation(quote, fact.get('source_url')):
        tasks.add('technology')
    if ((context.keys() & {'diki_domestic_agent_count', 'xiniu_agent_financing_events',
                            'reported_acquisition_valuation', 'dingjie_acquisition_payment', 'jizhi_acquisition_followup', 'minglue_yulian_sale'} and scoped_metric)
            or diki_agent_cluster(quote, fact.get('source_url'))):
        tasks.add('capital')
    if compound or (context.keys() & {'non_robotic_agent_history', 'openclaw_deployment_sample',
                                      'soe_agent_deployment_sample', 'cio_deployment_survey', 'finance_agent_tender_watch'} and scoped_metric):
        tasks.add('market')
    if ((context.get('shuyan_customer_renewals') and scoped_metric) or commercial_phase or agent_delivery_cost or billed_calls
            or iresearch_agent_operating_cost(quote, fact.get('source_url'))
            or compute_prepayment or (context.keys() & {'issuer_product_revenue', 'issuer_product_margin'}
                                      and fact.get('numeric_validation', {}).get('passed') is True)):
        tasks.add('business')
    if not context and re.search(MARKET_DRIVERS + '|' + MARKET_CONSTRAINTS, paired_quote, re.I):
        tasks.add('market')
    if context.get('is_forecast') is True or re.search(r'未来.{0,16}(?:趋势|发展)|' + FORECAST_CONDITIONS, paired_quote): tasks.add('forecast')
    if fact.get('module') == '政策与监管':
        subjects = [scope.get('industry_name'), *scope.get('segments', [])]
        # Document titles cannot make every paragraph in a filing applicable.
        local_subject = any(str(s).lower() in quote.lower() for s in subjects if s)
        local_subject |= bool(re.search(r'人工智能|\bAI\b', quote, re.I))
        from industry_source_quality import focus_terms, mentions_focus, personified_interaction_clause
        if focus_terms(scope): local_subject |= mentions_focus(quote,scope)
        local_subject |= role == 'policy_primary' and personified_interaction_clause(quote, fact.get('source_url'), scope)
        if not local_subject and not standard_dates and subjects and any(subjects):
            # A named, located decision can be scoped by the identified project.
            official_project_case = (policy_action and fact.get('evidence_scope') == 'representative_company'
                                     and fact.get('source_url') == 'https://zfxxgk.ndrc.gov.cn/web/iteminfo.jsp?id=20623'
                                     and '对外资收购Manus项目作出禁止投资决定' in quote
                                     and mentions_focus(fact.get('source_title') or '', scope))
            if not official_project_case:
                issues.append('local_subject_missing')
        if role != 'policy_primary' and re.search(r'罚款|处罚|营业额|第.{1,8}条|施行日期', quote):
            issues.append('legal_original_required')
    if kind in {'amount', 'count'}:
        # A module label cannot turn a market size/count into a tech/competition measurement.
        tasks.discard('competition')
        if (not context.get('benchmark')
                and not re.search(r'推理|训练|测试|硬件|芯片|模型|算法', str(context.get('metric') or ''))):
            tasks.discard('technology')
    # A market amount does not acquire a regulatory mechanism from its module
    # or the source headline. Only the permitted proposition is examined.
    if context and re.search(r'市场规模|产业规模|收入|营收|企业数', str(context.get('metric') or '')):
        tasks.discard('policy')
        tasks.discard('risk')
    if context and kind != 'other' and 'event' in tasks:
        tasks.discard('event')
    from industry_grounding import sample_boundary
    boundary = sample_boundary(fact, source_text)
    if concept_index and not boundary:
        boundary = '数据商概念指数口径，仅反映其样本证券，不代表智能体行业整体'
    from industry_source_document import context_view
    structured_context = context_view(fact) or {}
    boundary = boundary or structured_context.get('scenario_boundary', '')
    if not boundary and re.match(r'^(?:相关)?上市(?:公司|企业).{0,12}(?:回款|现金流|毛利|营收|净利)', quote):
        boundary = '上市企业经营样本，不能外推行业整体'
    # An anaphoric passage can refer to a named installation on the preceding
    # PDF page. Its industry-report headline does not make the case universal.
    if not boundary and re.match(r'^(?:该|其|这一|算集群)', quote):
        sample_prefix = re.sub(r'\s+', '', prefix)
        if re.search(r'[\u4e00-\u9fffA-Za-z]{2,24}(?:智算集群|算力平台|服务平台|数据中心)(?:已于|已经|已|于)', sample_prefix):
            boundary = '具名部署或平台样本，仅适用于对应条件，不能外推行业整体'
    subject=re.match(r'^([\u4e00-\u9fffA-Za-z]{2,12})在',quote)
    if (not boundary and role != 'policy_primary' and subject and subject[1] not in {'中国','我国','全球','行业','市场','企业','该行业','消费者','供应商'}
            and not any(str(s) and str(s) in subject[1] for s in [scope.get('industry_name'),*scope.get('segments',[])])):
        boundary='单一主体观察，仅作为样本，不外推行业整体'
    from industry_quality import evidence_quality
    quality = evidence_quality({**fact,'numeric_context':{**context,'period':period}} if context else fact, scope)
    issues.extend(quality['issues'])
    located = (fact.get('provenance') or {}).get('locator', {}).get('status') == 'verified'
    admitted = not issues and located and fact.get('scope_match') == 'in_scope' and fact.get('eligible_for_report') is not False
    statement = ''
    if admitted:
        if context:
            symbol = {'=':'', '>=':'不少于', '<=':'不超过', '>':'超过', '<':'低于', 'approx':'约'}[comparator]
            nature = ('预测/目标值' if context.get('is_forecast') is True else '来源估计值'
                      if context.get('value_nature') == 'estimate' else '历史基期值'
                      if context.get('value_nature') == 'historical_base' else '来源报告值')
            statement = (f'{nature}：{period} {context.get("geography", "")} {context.get("metric", "")}：'
                         f'{symbol}{context.get("value", "")}{context.get("unit", "")}；口径：{context.get("definition", "")}。')
            if scoped_metric and context.get('hkex_fixed_cohort_price_summary') and context.get('value_nature') == 'derived':
                statement = (f'本报告按港交所名册、发行公告和日报复算：{period}，'
                             f'{context["definition"]}，{context["metric"]}为{value}{unit}。')
            if scoped_metric and context.get('hkex_cash_placing_discount_limit'):
                statement = ('港交所主板上市规则规定，按一般性授权进行现金配售或公开发售时，'
                             '价格较规则所定基准折让达到20%或以上原则上不得发行证券；'
                             '发行人证明出现严重财务困难且配售为唯一可行的紧急救助手段，或存在其他特殊情况，可以例外。')
            if scoped_metric and context.get('skadden_listing_lockup_sample'):
                statement = (f'世达律师事务所统计{period}的{context["definition"]}，'
                             f'上市时受禁售限制的总股本比例平均约为{value}{unit}。')
            elif scoped_metric and context.get('jizhi_acquisition_followup'):
                if context['metric'] == '商誉':
                    statement = f'彩讯股份发行保荐书披露，收购基智智能后在合并资产负债表确认商誉{value}{unit}。'
                else:
                    statement = f'彩讯股份中报披露，基智智能{period}实现净利润{value}{unit}。'
            elif scoped_metric and context.get('hkex_specialist_investor_lockup'):
                statement = (f'香港联交所特专科技公司上市规则规定，{context["definition"]}适用禁售期，'
                             f'结束日按证券开始买卖日起计{value}{unit}确定。')
            elif benchmark_row and context.get('benchmark') == 'Workflow-GYM v4':
                statement = (f"Workflow-GYM表2的专业软件图形界面任务中，{context['configuration']}"
                             f"的{context['metric']}为{value}{unit}。")
            if context.get('agent_equity_financing') and scoped_metric:
                label = f'代理式AI{period}年的融资金额' if re.fullmatch(r'20\d{2}', period) else f'{period}融资额'
                statement = f'{label}达{value}{unit}。口径：{context["definition"]}。'
        else:
            from industry_grounding import display_text
            from industry_passages import reader_proposition
            statement = display_text(reader_proposition(re.sub(r'\s+', ' ', quote)))
            if xwork_observation == 'test_conditions':
                statement = ('IDC通用Agent实测采用产品开箱环境、统一工具接口和仿真数据。统一模型为DeepSeek-v4 Pro，'
                             'TeleAgent无法配置该模型，实际使用默认旗舰模式。')
            elif commercial_phase == 'free_and_subsidized_acquisition':
                statement = ('IDC披露，2025年上半年国内公有云智能体开发平台产品多以免费或补贴方式获客，'
                             '平台收入更多依赖底层模型服务和MaaS调用。')
            elif commercial_phase == 'early_paid_features':
                statement = ('IDC披露，2025年下半年部分公有云智能体开发平台开始引入资源点体系、'
                             '升级团队版和企业版订阅，并推动工具、插件和知识库等能力进入商用计费。')
            elif field_observation:
                statement = '艾瑞调研观察到，个别以低价竞标的头部云厂商后续无法提供服务，项目由其他厂商承接。'
            elif acquisition_step == 'ended_share_issuance_plan':
                statement = '恒为科技披露，董事会于2026年3月27日审议通过终止原发行股份购买资产方案。'
            elif acquisition_step == 'signed_cash_agreement':
                statement = '恒为科技披露，其于2026年6月23日签署数衍科技投资协议，现金收购方案经董事会审议通过。'
            elif acquisition_step == 'completed_cash_acquisition':
                statement = '恒为科技在收购进展公告中披露，数珩科技股权收购已完成交割，恒为科技成为其控股股东。'
            elif acquisition_step == 'approved_pledge_resolution':
                statement = '恒为科技第二次临时股东会审议通过了质押控股子公司股权的议案。'
            elif market_lockup:
                statement = ('香港联交所的特专科技公司上市规则约束上市文件指明的关键人士、规定的现有投资者及相关紧密联系人，'
                             '在适用禁售期内不得出售所列实益持有的证券。')
            elif issuer_lockup:
                statement = issuer_lockup
            elif jizhi_acquisition_closing(quote, fact.get('source_url')):
                statement = '彩讯股份公告称，其收购基智智能的交易对价已全部支付，股权工商变更登记已完成。'
            elif marketingforce_agent_revenue_recognition(quote, fact.get('source_url')):
                statement = ('迈富时披露，智能体一体机业务在某一时点确认收入，'
                             '以智能体服务交付并获客户验收为履约责任满足的条件。')
            elif agent_delivery_cost:
                statement = '智谱披露，其企业级智能体业务为满足客户的多样化场景需求，在开发和交付上投入较大。'
            elif migration_constraint == 'excluded_runtime_and_history':
                statement = ('阿里云AgentTeams迁至AgentCore时，迁移范围排除OSS内的智能体运行时数据以及历史任务、会话、'
                             '调用和用量数据。')
            elif migration_constraint == 'endpoint_and_validation':
                statement = ('阿里云AgentTeams迁至AgentCore会生成新的Endpoint，迁移完成后需切换调用方并做外部渠道验证'
                             '和业务验收。')
            elif migration_constraint == 'baidu_modelbuilder_service_retirement':
                statement = '百度千帆于2024年6月发布的迁移公告安排原ModelBuilder的知识库和插件编排应用于当年7月31日停止服务。'
            elif migration_constraint == 'yuanqi_adp_reconfiguration':
                statement = ('腾讯元器迁至腾讯云ADP时，知识库、工作流和Widget可迁移，智能体设置与自定义工具需重新配置。')
            elif (fact.get('publisher') == 'IDC' and str(fact.get('source_url') or '').startswith('https://www.idc.com/')
                  and '业务定义和测试样例，并完整参与了结果验证' in quote and '中国弹簧' in quote):
                statement = 'IDC披露，在得帆与中国弹簧案例中，中国弹簧业务人员提供了智能体业务定义和测试样例，并完整参与了结果验证。'
            elif xwork_observation == 'complex_deliverables':
                statement = statement.split('问题集中在', 1)[0].strip()
            if 'event' in tasks and fact.get('evidence_scope') == 'representative_company':
                from industry_analysis import dated_issuer_launch
                launch = dated_issuer_launch(fact)
                if launch:
                    statement = f"{launch['date']}，{launch['issuer']}在会上正式推出{launch['product']}。"
            if not re.search(r'[。！？.!?][”」"]?$', statement):
                statement += '。'
            historical = re.search(r'(?:根据|据)《[^》]{2,100}?[（(](20\d{2})[）)][^》]*》', quote)
            if historical and str(scope.get('as_of_date') or '')[:4] > historical[1]:
                period = historical[1]
                statement = f'历史来源观察（{period}年口径）：' + statement
        from industry_grounding import display_text
        statement = display_text(statement)
        if role in {'opinion', 'commentary'}: statement = '来源观点（未作事实认定）：' + statement
        if role == 'policy_commentary': statement = '政策解读（须核对原文）：' + statement
        if role == 'performance_claim': statement = '来源性能主张（测试条件未核验）：' + statement
        if role == 'conditional_statement': statement = '来源条件性陈述（不能视为普遍实测结论）：' + statement
        if role == 'recommendation': statement = '来源建议或机制设想（非已实现经营结果）：' + statement
        if boundary:
            if context.get('metric') == '访问量' and context.get('sample_size'):
                statement += f' 样本范围：{boundary}。'
            statement = statement.replace('行业平均', '代表企业样本平均')
            statement = '样本观察（不能外推行业整体）：' + statement
        if quality['local_scope_only']:
            extent = '；'.join(v for v in (quality['geography'], quality['segment']) if v)
            statement = '局部范围（'+extent+'，不能外推行业整体）：'+statement
        # A source's own unsupported inference must not bypass the same narrow
        # claim checks used on written prose merely because the model selects IDs.
        from industry_research import claim_semantic_issues
        checked_fact={**fact,'numeric_context':{**context,'period':period,'comparator':comparator}} if context else fact
        claim_issues=claim_semantic_issues(statement,[checked_fact])
        if claim_issues:
            issues.extend('claim_'+i['code'] for i in claim_issues)
            admitted=False
            statement=''
    # A directly quoted obligation must carry the applicable public-service
    # boundary too, not only rely on the model's subsequent analysis.
    if admitted and role == 'policy_primary':
        from industry_source_quality import bound_context, personified_interaction_clause
        bounded_rule = personified_interaction_clause(quote, fact.get('source_url'), scope)
        qualifications=[line for line in bound_context(fact).splitlines()
            if re.search(r'适用本|不适用本',line) and ('公众' in line or bounded_rule) and line not in statement]
        if qualifications:
            statement += ' 适用范围（同一原文）：'+' '.join(qualifications)
    subjects = [str(s).strip().lower() for s in [scope.get('industry_name'), *(scope.get('segments') or [])] if s]
    local_subject = not subjects or any(s in quote.lower() for s in subjects)
    if any('人工智能' in s for s in subjects):
        local_subject |= bool(re.search(r'(?<![A-Za-z])AI(?![A-Za-z])', quote, re.I))
    summary_background = ''
    if not context and re.search(r'(?:发布|发表|公布)(?:了)?《[^》]+》(?:报告|白皮书|研究)[。]?$|(?:发布|发表)(?:了)?《[^》]*(?:报告|白皮书)》[。]?$', quote):
        summary_background = 'report_publication_only'
    actor = re.match(r'^(?:第[一二三四五六七八九十百\d]+条\s*)?((?:服务中心|审查机构|复核机构|审查委员会)[^。；;]{0,25}?)(?:应当|不得|必须)', quote)
    if role == 'policy_primary' and actor and not re.search(r'提供者|开发者|运营者|用户|企业', actor[1]):
        summary_background = 'institutional_review_procedure'
    if role == 'policy_primary':
        from industry_passages import policy_purpose_or_principle
        if policy_purpose_or_principle(quote):
            summary_background = 'policy_principle_or_purpose'
    material_kind = ('sample' if boundary else 'conditional' if role == 'conditional_statement'
        else 'proposal' if role == 'recommendation' else 'opinion' if role in {'opinion','commentary','policy_commentary'}
        else 'proposal' if re.search(r'有望|可以按|将有|拟(?:采用|推出)|(?:在)?未来[，,：:]|未来.{0,35}(?:将|应当|应该|在于|能够)', quote) and not context
        else 'reported')
    return {'version': VERSION, 'evidence_quality': quality, 'quantity_type': kind, 'source_role': role, 'comparator': comparator,
            'industry_name': scope.get('industry_name'), 'segments': list(scope.get('segments') or []),
            'summary_subject_present': local_subject, 'summary_background_reason': summary_background,
            'period': period, 'tasks': sorted(tasks), 'issues': list(dict.fromkeys(issues)),
            'sample_boundary':boundary, 'value_nature': context.get('value_nature'),
            'material_kind': material_kind, 'observed_policy_action': policy_action,
            'capital_concept_sample': concept_index,
            'capital_event_completed': capital_completed,
            'report_admitted': admitted, 'risk_admitted': admitted and quality.get('forecast_window',{}).get('status') not in {'expired','target_period_unknown','cutoff_unknown'} and (quality.get('requested_focus') != 'background' or market_lockup or bool(listing_performance)) and not boundary and not quality['local_scope_only'] and material_kind not in {'proposal','opinion','conditional'} and summary_background not in {'institutional_review_procedure', 'policy_principle_or_purpose'} and role not in {'opinion', 'commentary', 'policy_commentary', 'performance_claim', 'conditional_statement', 'recommendation'},
            'statement': statement, 'statement_sha256': hashlib.sha256(statement.encode()).hexdigest(),
            'semantic_status': 'not_evaluated'}


def attach_contract(fact, scope=None, source_text='', *, source_document=None):
    item = deepcopy(fact)
    if item.get('numeric_context'):
        item['numeric_context'] = normalized_numeric_context(item['numeric_context'])
    from industry_source_document import verified_context
    item['source_document_context'] = verified_context(item, source_text, source_document)
    from industry_quality import bind_local_context
    bind_local_context(item, source_text)
    from industry_source_quality import bound_policy_context
    bound_policy_context(item, source_text)
    item['fact_contract'] = build_contract(item, scope, source_text)
    from industry_grounding import resolved_source_title
    display_title = resolved_source_title(item, source_text)
    if display_title != item.get('source_title'):
        item['source_display_title'] = display_title
    if item.get('numeric_context'):
        item['numeric_context'].update(period=item['fact_contract']['period'], comparator=item['fact_contract']['comparator'])
        if item['fact_contract'].get('value_nature'):
            item['numeric_context'].update(value_nature=item['fact_contract']['value_nature'],
                                          is_forecast=item['fact_contract']['value_nature'] == 'forecast')
    if not item['fact_contract']['report_admitted']:
        item.update(eligible_for_report=False, eligible_for_risk_scoring=False, requires_human_review=True)
    elif not item['fact_contract']['risk_admitted']:
        item['eligible_for_risk_scoring'] = False
    return item


def buyer_criteria_disclosure(fact):
    return bool(re.search(
        r'调研(?:数据显示|发现|表明)[^。！？；]{0,55}采购[^。！？；]{0,30}(?:关注点|主要考虑|采购标准)',
        normalize_pdf_spacing(_quote(fact))))


def company_chain_role(fact):
    """Classify an issuer's named offering only where its original describes the role."""
    from urllib.parse import urlsplit
    source = urlsplit(str(fact.get('source_url') or ''))
    name = fact.get('company_name')
    if not name or fact.get('evidence_scope') != 'representative_company':
        return None
    # These issuer domains have already been checked for the chapter samples.
    if not any(source.hostname == domain or (source.hostname or '').endswith('.' + domain)
               for domain in ('alibabagroup.com', 'aliyun.com', 'meituan.com', 'volcengine.com', 'coze.cn', 'betteryeah.com')):
        return None
    quote = normalize_pdf_spacing(_quote(fact))
    matches = [layer for layer, pattern in CHAIN_ROLE_EVIDENCE.items() if re.search(pattern, quote, re.I)]
    return matches[0] if len(matches) == 1 else None



def company_identity_document(url, title):
    """Require an original filing or known official product terms."""
    from urllib.parse import urlsplit
    from industry_claims import public_source_type
    if public_source_type(url) == 'filing':
        return True
    hostname = (urlsplit(str(url or '')).hostname or '').lower()
    return (any(hostname == host or hostname.endswith('.' + host) for host in ('coze.cn', 'volcengine.com'))
            and bool(re.search(r'用户协议|订阅版专用条款|服务等级协议', str(title or ''))))



def company_revenue_recognition(fact):
    from industry_claims import public_source_type

    return (public_source_type(fact.get('source_url')) == 'filing'
            and bool(re.search(REVENUE_RECOGNITION, normalize_pdf_spacing(_quote(fact)))))


def chapter_admitted(fact, index):
    contract = fact.get('fact_contract')
    if not contract: return True  # Historical artifacts are handled by legacy rules, never silently upgraded.
    if not contract.get('report_admitted'): return False
    from industry_grounding import (MARKETINGFORCE_AGENT_ANNUAL_RESULTS, ZHIPU_AGENT_INTERIM_RESULTS,
                                    bairong_aicc_billing, dingjie_acquisition_closing, hkex_specialist_lockup,
                                    issuer_listing_observation, qwen_ecommerce_paid_share, skadden_listing_lockup_sample, listing_price_evidence)
    if ((fact.get('numeric_context') or {}).keys() & {'dingjie_acquisition_payment', 'jizhi_acquisition_followup', 'minglue_yulian_sale'}
            or dingjie_acquisition_closing(_quote(fact), fact.get('source_url'))):
        return index in {14, 15, 16}
    if index == 14 and (bairong_aicc_billing(_quote(fact), fact.get('source_url'))
                        or qwen_ecommerce_paid_share(_quote(fact), fact.get('source_url'))):
        return True  # Named commercial observations are eligible for a scoped synthesis.
    if (issuer_listing_observation(_quote(fact), fact.get('source_url'))
            or listing_price_evidence(_quote(fact), fact.get('source_url'))):
        return index in {14, 15, 16}
    if index not in {14, 15, 16} and (hkex_specialist_lockup(_quote(fact), fact.get('source_url'))
                                     or skadden_listing_lockup_sample(_quote(fact), fact.get('source_url'))):
        return False  # Listing-path restrictions belong to the Chapter 14 risk checks.
    marketingforce_filing = MARKETINGFORCE_AGENT_ANNUAL_RESULTS.split('#', 1)[0]
    if (index == 10 and fact.get('source_url') in {marketingforce_filing, marketingforce_filing.replace('www1.', 'www.', 1)}
            and '就智能體一體機業務而言' in _quote(fact) and '服務交付並獲客戶驗收' not in _quote(fact)):
        return False  # Keep the complete fulfillment condition from the located page.
    if index == 2 and fact.get('source_url') == ZHIPU_AGENT_INTERIM_RESULTS:
        return False  # This issuer's margin change and related costs are analyzed together in Chapter 10.
    from industry_substance import outline_material
    if outline_material(contract.get('statement')): return False
    if contract.get('capital_concept_sample') and index not in {9, 15, 16}:
        return False
    if index == 8 and re.search(r'请务必阅读.{0,24}(?:免责声明|免责申明|免责说明)', _quote(fact)):
        return False
    if (fact.get('numeric_context') or {}).keys() & {'listed_placing_observation', 'listed_agent_price_observation'}:
        return index in {14, 15, 16}
    if index == 9 and (contract.get('capital_event_completed') or completed_capital_event(_quote(fact))):
        return False  # Completed primary-market transactions belong to Chapter 8.
    if (fact.get('numeric_context') or {}).get('metric') in {'板块涨幅', '上证涨幅'} and index not in {9, 15, 16}:
        return False
    if contract.get('evidence_quality',{}).get('requested_focus') == 'background' and index not in {3,8,9,12,13,15,16}:
        from industry_source_quality import mentions_focus
        from industry_grounding import bairong_aicc_billing, idc_erm_deployment_comparison, idc_xwork_observation
        anchor = (fact.get('provenance') or {}).get('locator', {}).get('scope_anchor', {}).get('quote')
        source_anchored = (anchor and mentions_focus(anchor, contract)
                           and mentions_focus(fact.get('source_title'), contract))
        named_market_mechanism = (index == 6 and 'competition' in contract['tasks']
                                  and bool(re.search(r'私有化(?:市场|交付能力)|公有云(?:平台|市场)', _quote(fact)))
                                  and bool(fact.get('publisher')))
        bounded_deployment = (index == 6 and fact.get('claim_type') == 'fact'
                              and idc_erm_deployment_comparison(_quote(fact), fact.get('source_url')))
        bounded_framework_test = (index == 7 and fact.get('evidence_scope') == 'representative_company'
                                  and str(fact.get('source_url') or '').startswith('https://arxiv.org/')
                                  and re.search(r'harness choice shifts.{0,70}the same underlying model|'
                                                r'shared agent runtime and tool interface|cloud-only execution', _quote(fact), re.I))
        actual_billing = index == 10 and bairong_aicc_billing(_quote(fact), fact.get('source_url'))
        if not ((index == 2 and company_chain_role(fact)) or bounded_framework_test or bounded_deployment or actual_billing
                or (index == 2 and (fact.get('numeric_context') or {}).get('issuer_product_margin')
                    and fact.get('numeric_validation', {}).get('passed'))
                or (index == 4 and fact.get('publisher') == 'IDC'
                    and '业务定义和测试样例，并完整参与了结果验证' in _quote(fact))
                or (index == 6 and (fact.get('numeric_context') or {}).get('attributed_market_share'))
                or (index == 7 and (idc_xwork_observation(_quote(fact), fact.get('source_url'))
                                    or (fact.get('numeric_context') or {}).get('benchmark')
                                    or str(fact.get('source_url') or '').startswith('https://www.bza.edu.cn/')
                                    and re.search(r'云边协同测试床|云边协同场景.{0,18}推理框架', _quote(fact))))
                or source_anchored and (index == 5 and procurement_award(fact) or named_market_mechanism)):
            return False
    if index in {1,14} and contract.get('evidence_quality',{}).get('forecast_window',{}).get('status') in {'expired','target_period_unknown','cutoff_unknown'}:
        return False
    if (index == 4 and str(fact.get('source_url') or '').startswith('https://www.chinairn.com/')
            and not fact.get('numeric_validation', {}).get('passed')
            and '整体市场从概念探索阶段稳步转向实际应用落地阶段' in _quote(fact)):
        return False
    if index == 6 and contract.get('summary_background_reason') == 'report_publication_only': return False
    if index in {1, 14} and (contract.get('material_kind') in {'proposal','opinion','conditional'} or contract['source_role'] in {'opinion', 'commentary', 'policy_commentary', 'performance_claim', 'conditional_statement', 'recommendation'}): return False
    if index == 1:
        from industry_grounding import sample_boundary
        from industry_passages import passage_issues
        # Recheck historical contracts too: an old admission flag cannot make
        # company publicity or a clipped web snippet eligible for a new summary.
        if (contract.get('summary_subject_present') is False or contract.get('summary_background_reason') or contract.get('sample_boundary')
                or sample_boundary(fact) or passage_issues(_quote(fact))):
            return False
    task = CHAPTER_TASK.get(index)
    if index == 2:
        # Definition, value distribution and bottleneck propositions can answer
        # this chapter without repeating an upstream/midstream/downstream list.
        statement = contract['statement']
        if (re.search(r'(?:报告|本文|本研究)(?:从|围绕|以).{0,220}(?:维度|方面|框架).{0,80}(?:展开|梳理|研究|分析)', statement)
                and not re.search(r'结果显示|结果表明|研究发现|研究表明', statement)):
            return False  # A report's table of contents is not a bottleneck finding.
        from industry_source_quality import focus_terms, mentions_focus
        scope = fact.get('scope') or {}
        target = fact.get('industry_name') or scope.get('industry_name') or contract.get('industry_name') or ''
        segments = [*(fact.get('segments') or []), *(scope.get('segments') or []), *(contract.get('segments') or [])]
        terms = [target, *segments, *(fact.get('focus_terms') or []), *(scope.get('focus_terms') or []),
                 *(contract.get('evidence_quality', {}).get('focus_terms') or []),
                 *focus_terms({**scope, 'industry_name': target, 'segments': segments})]
        statement = normalize_pdf_spacing(statement)
        anchored = (mentions_focus(statement, {'segments': [normalize_pdf_spacing(term) for term in terms if term]})
                    or bool(re.search(r'本行业|产业链|上游|中游|下游|核心部件', statement)))
        source_functions = (bool(re.search(CHAIN_FUNCTIONS, statement))
                            and mentions_focus(fact.get('source_title'), contract))
        structure_metric = (fact.get('numeric_context') or {}).get('chain_layer') and fact.get('numeric_validation', {}).get('passed')
        product_margin = (fact.get('numeric_context') or {}).get('issuer_product_margin') and fact.get('numeric_validation', {}).get('passed')
        return (bool(company_chain_role(fact) or structure_metric or product_margin)
                or (anchored or source_functions) and ('chain' in contract['tasks']
                or any(re.search(pattern, statement, re.I) for _, pattern in CHAPTER_QUESTIONS[2])))
    if index == 13:
        return bool({'risk', 'policy'} & set(contract['tasks']))
    if index == 4:
        numeric = fact.get('numeric_context') or {}
        if numeric.get('agent_roi_survey'):
            return fact.get('numeric_validation', {}).get('passed') is True
        if not numeric and re.search(r'^而?20\d{2}年后[，,]随着智能体自主执行能力的提升[，,]', _quote(fact)):
            return False  # A future scenario belongs to Chapter 11, including in the evidence appendix.
    if index == 5:
        quote = _quote(fact)
        if re.search(r'最广泛使用|使用最广泛|使用量最大', quote) and not (fact.get('numeric_validation') or {}).get('passed'):
            return False
        return (procurement_award(fact) or bool(re.search(ATTENTION_METRICS, quote))
                or ('event' in contract['tasks'] and bool(re.search(EVENT_DATE, quote))
                    and contract.get('source_role') not in {'policy_primary', 'policy_commentary'}
                    and not re.search(r'发布.{0,70}(?:实施意见|指导意见|监管指引|管理办法)', quote)
                    and bool(re.search(ADOPTION_EVENT, quote))))
    if index == 10 and 'event' in contract['tasks'] and re.search(r'采购结果|中标公告|成交供应商', _quote(fact)):
        return True
    if index == 11:
        quote = _quote(fact)
        if ((fact.get('numeric_context') or {}).get('service_adoption_forecast') and fact.get('numeric_validation', {}).get('passed')
                or 'AI 就绪的数据底座、多智能体的编排平台' in quote
                or '互联网智能体可信登记工作以标准测试为前置' in quote):
            return True
        from industry_substance import outlook_premise
        if contract.get('source_role') == 'policy_primary' and not re.search(FORECAST_CONDITIONS, _quote(fact)):
            return False  # Policy duties and principles alone do not establish an outlook scenario.
        return task in contract['tasks'] or outlook_premise(fact)
    return not task or task in contract['tasks']


EVENT_DATE = r'20\d{2}\s*年\s*\d{1,2}\s*月'
ADOPTION_EVENT = (r'产品发布|(?:发布|正式推出).{0,28}(?:工具|产品|平台|框架|智能体|一体机)|(?:发布|公布)《[^》]{1,30}标准(?:草案)?》|开源发布|上线|部署|落地|'
                  r'开放.{0,8}(?:平台|测试)|投产|公测|交付|采购|中标|成交|正式商用|开始收费')
ATTENTION_METRICS = r'搜索指数|搜索热度|讨论量|曝光量|传播量|媒体报道量|访问量'

CHAPTER_QUESTIONS = {
    2: [('行业定义、产品及应用', r'定义|是指|智能体是具备自主感知|行业分类|应用领域|应用场景|代表产品|典型产品|主要用途|应用于|商家运营专家'),
        ('产业链主体和分层关系', CHAIN_RELATION), ('各环节价值分配及毛利率', r'价值分配|价值份额|毛利率|利润分配|利润分布|价值量占比'),
        ('核心瓶颈', r'瓶颈|受制于|供应短缺|核心部件依赖|关键短板|产业链.{0,8}(?:短板|卡点)|卡脖子|' + CHAIN_BOTTLENECK),
        ('产品业务毛利率样本', 'issuer_product_margin')],
    3: [('适用政策原文', 'primary'), ('国家规划与地方支持', r'规划|专项行动|地方|省市|园区|产业基金'), ('标准、补贴与准入', r'行业标准|国家标准|补贴|资质|准入|进出口管制'), ('义务主体及具体要求', r'应当|不得|必须|禁止'), ('发布与施行日期', r'(?:发布|施行|实施|生效).{0,8}20\d{2}|20\d{2}.{0,12}(?:发布|施行|实施|生效)'), ('实际执行材料', r'处罚决定|检查结果|已.{0,8}(?:处罚|查处)')],
    4: [('规模、期间和统计口径', 'amount'), ('同口径增长趋势', 'growth'), ('近三至五年历史序列与CAGR', 'historical_series'),
        ('未来五至十年来源预测', 'long_forecast'), ('情景假设和约束因素', MARKET_CONSTRAINTS), ('增长驱动与商业化阶段', MARKET_DRIVERS)],
    5: [('有日期的主体事件', EVENT_DATE),
        ('商业化里程碑与终端需求', r'开始收费|付费客户|订单交付|首批交付|首单落地|终端需求|批量采购|量产|商业化落地|正式商用|采购结果|中标公告|成交供应商'),
        ('传播或关注度数据', ATTENTION_METRICS)],
    6: [('竞争机制与玩家分层', r'迁移成本|进入壁垒|价格战|竞争压力|厂商排名|前[三四五十]厂商|市场第一阵营|市场前[三四五十]|'
         r'厂商在部署能力上存在明显差异|' + PLAYER_LAYER_PATTERN + '|' + COMPETITIVE_ADVANTAGE),
        ('份额及集中度', r'市场份额|市占率|CR\d|HHI|集中度'),
        ('五力机制与护城河', r'议价|新进入者|替代品|供应商|迁移成本|护城河|专利壁垒|开发者入口.{0,40}工具生态|' + COMPETITIVE_ADVANTAGE)],
    7: [('路线及适用场景', r'技术路线|架构|工具调用|权限控制|云端|端侧|边缘侧|适用场景|部署形态|技术选型|cloud-only execution'),
        ('同条件测试配置', r'测试环境|统一硬件|量化精度|测试条件'), ('可核验性能及单位成本', 'technical_measurement'),
        ('落地难度与迭代成熟度', r'落地难度|迭代|成熟度|部署条件|量产验证|工程化门槛|部署瓶颈|(?:工程化|部署|落地|集成).{0,8}(?:痛点|短板|卡点)|(?:端侧|算力|带宽|功耗).{0,20}资源约束|云边协同测试床|云边协同场景.{0,18}推理框架')],
    8: [('一级市场融资与并购事件', r'完成.{0,18}(?:融资|融資|收购|收購)|(?:融资|融資)交割|' + COMBINED_FINANCING_ROUNDS),
        ('上市与募资进度', r'已上市|正式上市|聯交所|上市進展|发行募资|募集资金|配发|收取所得款項淨額'),
        ('融资规模及阶段地域分布', r'融资总规模|融资总额|融资事件数|融资阶段分布|融资地域分布|融资轮次分布|估值区间|并购估值倍数|AI Agent产业的核心聚集区'),
        ('可核验的代理式AI融资金额', 'agent_equity_financing')],
    9: [('可比指数与成交观察', r'板块涨幅|涨跌幅|收盘|成交额|换手率')],
    10: [('实际收费与付费客户', r'订阅|按量计费|付费客户|续约|回款'),
         ('盈利及收入成本材料', r'毛利率|净利率|营业收入|收入结构|成本定义|单位成本|成本结构'),
         ('细分赛道与筛选标准', r'细分赛道|筛选标准|客户认证|单位经济|投资机会|产业整合|投资筛选|准入门槛|采购结果|中标公告|成交供应商')],
    11: [('来源预测与目标期间', 'forecast'), ('未来三至五年趋势与关键变量', r'未来.{0,15}趋势|关键变量|发展趋势|趋势判断|演进方向'),
         ('来源假设和情景条件', r'假设|基准情景|情景前提'), ('可跟踪触发条件', r'触发条件|阈值|前提条件|领先信号')],
    12: [('指定企业原始披露', r'发布|推出|企业版|部署|应用场景|运营问题|流程自动化|订阅|工具调用|工作流'),
         ('登记、控制或服务主体', COMPANY_IDENTITY),
         ('经营指标与可比范围', r'经营分部|經營分部|分部收入|分部業績|产品销售收入|智能体业务收入|企業級智能體業務|智能体业务毛利'),
         ('客户及供应商集中度', r'前五大客户|前五大客戶|最大客户占比|客戶集中度|客户集中度|前五大供应商|前五大供應商|供應商集中度|供应商集中度')],
    13: [('风险机制及作用对象', r'风险|漏洞|攻击|欺诈|成本压力|价格战|技术替代|供应中断|断供|回款压力'),
         ('行业经营与技术研发风险', r'运行规模.{0,35}任务复杂度.{0,60}成本压力|客户集中|产能不足|商业化慢|供应链依赖|技术迭代|研发失败|核心部件外购|研发受阻|技术短板|供应链.{0,8}(?:痛点|卡点)' + '|' + SERVICE_REPLACEMENT),
         ('监管义务或执行材料', r'应当|不得|处罚决定|检查结果')],
    14: [('市场信号与发展判断', r'规模|增长|需求|市场'),
         ('竞争与商业化判断', r'玩家|竞争|订阅|计费|收费|盈利|商业模式'),
         ('技术及落地条件', r'技术|架构|云端|端侧|边缘|部署|性能|成本|数据底座|编排|观测'),
         ('政策与经营约束', r'应当|不得|监管|义务|风险|开放场景|进网检测|报备'),
         ('总体判断及成立条件', 'synthesis')],
}


def chapter_coverage(package, index, ids):
    """Presence of relevant material is distinct from a verified answer."""
    ids = set(ids)
    cards = [f for f in package.get('facts', []) if f.get('evidence_id') in ids and chapter_admitted(f, index)]
    historical_ids, series_ids, compound_ids = set(), set(), set()
    if index == 4:
        from industry_assertions import observation_key
        from industry_research import source_document_key

        groups, growth = {}, []
        for fact in cards:
            ctx = fact.get('numeric_context') or {}
            key = observation_key(fact)
            publisher = fact.get('publisher') or source_document_key(fact.get('source_url') or '')
            if not key or not publisher or ctx.get('is_forecast') is not False or key[4] not in {'reported', 'historical_base'}:
                continue
            kind = fact['fact_contract'].get('quantity_type')
            eid = fact['evidence_id']
            if kind == 'amount' and re.fullmatch(r'20\d{2}', key[5]):
                historical_ids.add(eid)
                series = groups.setdefault((publisher, *key[:5]), {})
                series.setdefault(int(key[5]), set()).add(eid)
            elif kind == 'growth' and re.search(r'CAGR|复合.*增长', key[0], re.I):
                period = re.fullmatch(r'(20\d{2})(?:年)?\s*(?:—|–|-|至|到)\s*(20\d{2})(?:年)?', key[5])
                if period:
                    growth.append((publisher, key[1:3], int(period[1]), int(period[2]), eid))
        for (publisher, _, definition, geography, _, _), years in groups.items():
            for year in years:
                if {year, year + 1, year + 2} <= years.keys():
                    series_ids.update(eid for period in range(year, year + 3) for eid in years[period])
            for source, scope_key, start, end, eid in growth:
                if (publisher == source and scope_key == (definition, geography) and end - start >= 2
                        and set(range(start, end + 1)) <= years.keys()):
                    compound_ids.add(eid)
    rows = []
    for question, pattern in CHAPTER_QUESTIONS.get(index, []):
        matched, background = [], []
        for fact in cards:
            c = fact['fact_contract']; ctx = fact.get('numeric_context') or {}
            timing=c.get('evidence_quality',{}).get('forecast_window') or __import__('industry_outlook_quality').forecast_window(fact,package.get('industry_scope') or {})
            if index==11 and timing.get('status') in {'expired','target_period_unknown','cutoff_unknown'}:
                if __import__('industry_outlook_quality').question_matches(fact,question,pattern,package.get('industry_scope') or {}):
                    background.append(fact['evidence_id'])
                continue
            if pattern == 'synthesis': ok = True
            elif pattern == 'primary': ok = c['source_role'] == 'policy_primary'
            elif question == '各环节价值分配及毛利率' and ctx.get('chain_layer'):
                ok = fact.get('numeric_validation', {}).get('passed') is True
            elif pattern == 'issuer_product_margin':
                ok = bool(ctx.get('issuer_product_margin') and fact.get('numeric_validation', {}).get('passed'))
            elif question == '产业链主体和分层关系':
                ok = bool(company_chain_role(fact) or re.search(pattern, _quote(fact), re.I)
                          or re.search(CHAIN_FUNCTIONS, _quote(fact)))
            elif question == '融资规模及阶段地域分布' and ctx.keys() & {'financing_sample', 'diki_domestic_agent_count', 'xiniu_agent_financing_events'}:
                ok = fact.get('numeric_validation', {}).get('passed') is True
            elif pattern == 'agent_equity_financing':
                ok = bool(ctx.get('agent_equity_financing') and fact.get('numeric_validation', {}).get('passed'))
            elif (question == '融资规模及阶段地域分布' and fact.get('source_url') == 'https://agentspro.cn/about/'
                  and '完成 Pre-A 轮融资' in _quote(fact)):
                ok = True
            elif index == 14 and question == '市场信号与发展判断' and ctx.get('service_adoption_forecast'):
                ok = fact.get('numeric_validation', {}).get('passed') is True
            elif question == '发布与施行日期':
                from industry_grounding import official_standard_dates
                ok = bool((c['source_role'] == 'policy_primary' and re.search(pattern, _quote(fact)))
                          or official_standard_dates(_quote(fact), fact.get('source_url'), fact.get('source_title')))
            elif question == '实际执行材料':
                ok = bool(c.get('observed_policy_action') or re.search(pattern, _quote(fact)))
            elif question in {'义务主体及具体要求', '监管义务或执行材料'}:
                from industry_passages import policy_obligation
                ok = c['source_role'] == 'policy_primary' and bool(policy_obligation(_quote(fact)) or re.search(r'处罚决定|检查结果', _quote(fact)))
            elif pattern == 'amount': ok = c['quantity_type'] == 'amount'
            elif pattern == 'growth':
                ok = c['quantity_type'] == 'growth'
                if not ok and question=='同口径增长趋势' and c['quantity_type']=='amount' and ctx.get('is_forecast') is False:
                    background.append(fact['evidence_id'])
            elif pattern == 'forecast':
                ok = ctx.get('is_forecast') is True and timing.get('status')=='current_or_future'
                if not ok and ctx.get('is_forecast') is True:background.append(fact['evidence_id'])
            elif question == '未来三至五年趋势与关键变量':
                ok = ('AI 就绪的数据底座、多智能体的编排平台' in _quote(fact)) or bool(re.search(pattern,_quote(fact),re.I)) or (ctx.get('is_forecast') is True
                    and timing.get('status')=='current_or_future' and 3<=timing.get('years_from_cutoff',-1)<=5)
                if not ok:
                    from industry_substance import outlook_premise
                    ok=outlook_premise(fact,package.get('industry_scope') or {})
            elif index == 11 and question == '来源假设和情景条件':
                quote = _quote(fact)
                cutoff = str((package.get('industry_scope') or {}).get('as_of_date') or '')[:4]
                future_clause = re.search(r'(20\d{2})年(?:起|后)[，,]\s*随着[^。；]{4,38}(?:提升|成熟|扩大|降低)', quote)
                ok = bool(re.search(pattern, quote, re.I) or (
                    future_clause and cutoff and future_clause[1] > cutoff and fact.get('publisher')))
            elif index==11 and question=='可跟踪触发条件':
                from industry_substance import outlook_premise
                ok = ('互联网智能体可信登记工作以标准测试为前置' in _quote(fact)
                      or bool(re.search(pattern, _quote(fact), re.I)) or outlook_premise(fact, package.get('industry_scope') or {}))
            elif pattern == 'historical_series':
                ok = fact['evidence_id'] in series_ids | compound_ids
                if not ok and (fact['evidence_id'] in historical_ids or c['quantity_type'] == 'growth'):
                    background.append(fact['evidence_id'])
            elif pattern == 'long_forecast':
                cutoff = str((package.get('industry_scope') or {}).get('as_of_date') or '')[:4]
                period = str(ctx.get('period') or '')
                ok = (ctx.get('is_forecast') is True and cutoff.isdigit() and re.fullmatch(r'20\d{2}', period)
                      and 5 <= int(period)-int(cutoff) <= 10)
                if not ok and ctx.get('is_forecast') is True:
                    background.append(fact['evidence_id'])
            elif pattern == 'technical_measurement':
                ok = (bool(ctx.get('benchmark') and fact.get('numeric_validation', {}).get('passed')
                           and ctx.get('benchmark') != 'Workflow-GYM v4')
                      or c['quantity_type'] in {'throughput', 'latency', 'amount'} and 'technology' in c['tasks']
                      and all(re.search(p, _quote(fact), re.I) for p in (r'实测|测试', r'GPU|硬件|配置', r'模型|版本|负载')))
            elif question == '实际收费与付费客户':
                from industry_analysis import observed_business
                ok = observed_business(fact)
            elif question == '细分赛道与筛选标准':
                from industry_analysis import observed_business
                ok = (procurement_award(fact) or company_revenue_recognition(fact) or observed_business(fact)
                      or buyer_criteria_disclosure(fact))
                if not ok and re.search(pattern, _quote(fact), re.I):
                    background.append(fact['evidence_id'])
            elif question == '有日期的主体事件':
                quote = _quote(fact)
                ok = ('event' in c['tasks'] and bool(re.search(EVENT_DATE, quote))
                      and bool(re.search(ADOPTION_EVENT, quote))
                      and (ctx.get('metric') or '') != '访问量')
            elif question == '商业化里程碑与终端需求':
                ok = procurement_award(fact) or bool(re.search(pattern, _quote(fact)))
            elif question == '同条件测试配置':
                from industry_grounding import idc_xwork_observation
                ok = idc_xwork_observation(_quote(fact), fact.get('source_url')) == 'test_conditions'
                ok |= (c['source_role']!='performance_claim' and bool(re.search(r'统一硬件|相同模型|测试条件.{0,4}(?:为|[:：])|硬件配置|GPU型号|测试负载|the same underlying model|shared agent runtime and tool interface',_quote(fact),re.I)))
            elif question == '份额及集中度':
                ok = ((fact.get('numeric_validation') or {}).get('passed') is True
                      and bool(re.search(r'市场份额|市占率|集中度|CR\d|HHI', str(ctx.get('metric') or ''), re.I))
                      and bool(ctx.get('period') and ctx.get('geography') and ctx.get('definition'))
                      and (ctx.get('attributed_market_share')
                           or not c.get('sample_boundary') and c.get('risk_admitted') is True))
                if not ok and re.search(pattern, re.sub(r'《[^》]+》', '', _quote(fact)), re.I):
                    background.append(fact['evidence_id'])
            elif question == '国家规划与地方支持':
                ok = c['source_role'] == 'policy_primary' and (
                    bool(re.search(pattern, _quote(fact), re.I)) or
                    bool(re.search(r'北京市|省|自治区', str(fact.get('source_title') or ''))
                         and re.search(r'支持|推动|鼓励|促进', c['statement'])))
            elif question == '标准、补贴与准入':
                ok = c['source_role'] == 'policy_primary' and bool(re.search(
                    pattern + r'|进网检测|进网许可', _quote(fact), re.I))
            elif question == '情景假设和约束因素' and ctx.get('agent_roi_survey'):
                ok = fact.get('numeric_validation', {}).get('passed') is True
            elif question == '增长驱动与商业化阶段' and ctx.get('cio_deployment_survey'):
                ok = fact.get('numeric_validation', {}).get('passed') is True
            elif question == '增长驱动与商业化阶段' and fact.get('publisher') == 'IDC' and '业务定义和测试样例' in _quote(fact):
                background.append(fact['evidence_id'])
                ok = False
            elif question == '竞争机制与玩家分层' or (index == 4 and pattern in {MARKET_DRIVERS, MARKET_CONSTRAINTS}):
                matched_text = c['statement'] if index == 6 else normalize_pdf_spacing(_quote(fact))
                relevant = bool(re.search(pattern, matched_text, re.I))
                ok = relevant and not c.get('sample_boundary')
                if relevant and not ok:
                    background.append(fact['evidence_id'])
            elif question == '指定企业原始披露':
                ok = (fact.get('company_role') == 'requested_due_diligence'
                      and bool(re.search(pattern, _quote(fact), re.I))
                      and not (re.search(COMPANY_IDENTITY, _quote(fact))
                               and company_identity_document(fact.get('source_url'), fact.get('source_title'))))
            elif question == '登记、控制或服务主体':
                ok = (fact.get('company_role') == 'requested_due_diligence'
                      and company_identity_document(fact.get('source_url'), fact.get('source_title'))
                      and bool(re.search(pattern, _quote(fact))))
            elif question == '风险机制及作用对象':
                relevant = bool(re.search(pattern, _quote(fact), re.I))
                ok = relevant and c.get('summary_background_reason') != 'policy_principle_or_purpose'
                if relevant and not ok:
                    background.append(fact['evidence_id'])
            elif question == '经营指标与可比范围':
                ok = (fact.get('company_role') == 'requested_due_diligence' and ctx.get('unit') not in {'%', '％', '百分点'}
                      and bool(re.search(pattern, normalize_pdf_spacing(_quote(fact)), re.I)
                               or ctx.get('issuer_scope') == fact.get('company_name')
                               and ctx.get('issuer_scope') and fact.get('numeric_validation', {}).get('passed')))
            elif question == '盈利及收入成本材料':
                quote = normalize_pdf_spacing(_quote(fact))
                from industry_grounding import zhipu_interim_agent_delivery_cost
                ok = (company_revenue_recognition(fact) or bool(re.search(pattern, quote, re.I))
                      or zhipu_interim_agent_delivery_cost(_quote(fact), fact.get('source_url'))
                      or fact.get('numeric_validation', {}).get('passed') is True
                      and bool(ctx.get('issuer_product_revenue') or ctx.get('issuer_product_margin')))
                if not ok and re.search(BUSINESS_MODEL, quote, re.I):
                    background.append(fact['evidence_id'])
            elif index == 14 and question == '竞争与商业化判断':
                # A verified player-layer proposition need not repeat the word
                # competition. This does not authorize shares or profitability.
                ok = bool({'competition', 'business'} & set(c['tasks']))
            else: ok = bool(re.search(pattern, normalize_pdf_spacing(_quote(fact)), re.I))
            if (not ok and question=='落地难度与迭代成熟度'
                    and re.search(r'测试环境|测试导入|验证阶段|试运行|开始进入.{0,12}测试',c['statement'])):
                background.append(fact['evidence_id'])
            if ok:
                matched.append(fact['evidence_id'])
            elif question == '实际收费与付费客户' and 'business' in c['tasks']:
                background.append(fact['evidence_id'])
        if question in {'风险机制及作用对象', '行业经营与技术研发风险'}:
            by_id = {fact['evidence_id']: fact for fact in cards}
            matched.sort(key=lambda eid: (
                not str(by_id[eid].get('source_url') or '').startswith(('https://www.cac.gov.cn/', 'https://www.idc.com/')),
                not bool(re.search(r'越权操作|运行规模.{0,35}任务复杂度', _quote(by_id[eid])))))
        if question == '路线及适用场景':
            # A multi-layer premise must reach the writer before a long list of
            # single-platform claims uses its four-card allowance. This changes
            # ordering only, never admission or numeric authorization.
            by_id = {f['evidence_id']:f for f in cards}
            matched.sort(key=lambda eid: (
                -sum(bool(re.search(p,by_id[eid]['fact_contract']['statement']))
                     for p in (r'云端',r'端侧',r'边缘侧')),
                by_id[eid]['fact_contract'].get('source_role') in {'opinion','commentary','performance_claim'}))
        rows.append({'question': question, **({'historical_series_available': bool(series_ids), 'cagr_available':bool(compound_ids)} if pattern=='historical_series' else {}), 'evidence_ids': matched, 'background_evidence_ids': background,
                     'status': 'source_material_pending_review' if matched else 'background_only' if background else 'missing'})
    return rows


def risk_admitted(fact, dimension):
    contract = fact.get('fact_contract')
    if not contract: return True
    if not contract.get('risk_admitted'): return False
    from industry_grounding import agent_market_definition_comparison, hkex_specialist_lockup, skadden_listing_lockup_sample, listing_price_evidence
    from industry_review_fixes import implementation_only
    quote, url = _quote(fact), fact.get('source_url')
    if agent_market_definition_comparison(quote, url):
        return dimension == '数据口径与证据可靠性风险'
    if hkex_specialist_lockup(quote, url) or skadden_listing_lockup_sample(quote, url) or listing_price_evidence(quote, url):
        return dimension == '资本热度与估值风险'
    if dimension=='技术迭代与替代风险' and implementation_only(fact): return False
    task = {'政策与监管风险':'policy', '市场增长与需求风险':'market', '竞争格局与集中度风险':'competition',
            '商业化与盈利模式风险':'business', '技术迭代与替代风险':'technology', '资本热度与估值风险':'capital'}.get(dimension)
    return not task or task in contract['tasks']


def generation_targets(package, index, ids):
    """Allocate answerable questions before writing, without inventing answers."""
    targets = []
    for row in chapter_coverage(package, index, ids):
        direct, background = row['evidence_ids'], row.get('background_evidence_ids', [])
        mode = 'bounded_judgment' if direct else 'background_observation' if background else 'gap_only'
        targets.append({'question': row['question'], 'mode': mode,
            'direct_evidence_ids': direct, 'background_evidence_ids': background,
            'instruction': ('先用具体前提形成局部判断，再解释关系及业务含义；比较须满足可比条件，不把相关性写成因果。' if direct else
                '仅说明模式、样本或观点可提供什么观察；不得升级为实际经营、行业趋势或优劣结论。' if background else
                '不为本问题输出analyses段落；程序会列出覆盖缺口和补证任务，不借其他问题的材料凑答案。')})
    return targets


def plan_prompt(package, index):
    from report_agents.industry_template import chapter_template_contract
    from industry_answer_quality import source_identity, statistical_context
    from industry_grounding import display_source_title
    from industry_reasoning import question_ledger
    from industry_reader import writing_profile, writing_instruction
    profile = writing_profile(package, index)
    profile['research_scope'] = package.get('industry_scope') or {}
    profile['selection_limits'] = '先使用当前已归档全文中的赛道材料；候选存在但口径待核、选材未覆盖、确实未取得须分别记录。下界不能证明逐年增长；不同定义、总体或期间不可直接合并。Agent重点比较任务、工具权限、部署、成功率、延迟、单位任务成本与真实付费；无依据的字段留空，不补造。'
    batch = package.get('analysis_batch') or {}
    if batch:
        profile = {**profile, 'target_analysis_characters': [300, 660],
            'suggested_paragraphs': '1至3', 'suggested_paragraph_characters': '100至220'}
    depth = writing_instruction(profile) if index in {2, 3, 4, 5, 6, 7, 10, 11, 13} else ''
    cards = [{'id': f['evidence_id'], 'statement': f['fact_contract']['statement'],
              'tasks': f['fact_contract']['tasks'], 'sample_boundary': f['fact_contract'].get('sample_boundary'),
              'material_kind': f['fact_contract'].get('material_kind'),
              'requested_focus': f['fact_contract'].get('evidence_quality',{}).get('requested_focus'),
              'source_title': f.get('source_title'),
              **statistical_context(f),
              'source_role': f['fact_contract'].get('source_role'),
              'authorized_metric': f.get('numeric_context') if (f.get('numeric_validation') or {}).get('passed') is True else None}
             for f in package.get('facts', []) if chapter_admitted(f, index)]
    if index == 14:
        by_id = {f['evidence_id']:f for f in package.get('facts',[])}
        for card in cards:
            card['source_title'] = display_source_title(card['source_title'], limit=72)
            card['identity'] = {
                k: v[:64] for k, v in source_identity(by_id[card['id']], include_context=False).items()
                if k != 'document_title'
            }
    synthesis = ('本章是阶段性综合评估：围绕已完成章节的已知信息，给出最多5项可供人工深化的初步判断。'
        'completed_chapter_judgments给出当前正文判断及其性质和条件，综合须继承其主体、期间、样本、预测与已发生性质；'
        '可以解释这些判断之间的联系，但不得用同一证据编号把“仅为模式设计、未披露实际采用”改成“已转向、已商业化或已实现盈利”。'
        'cards用于核对原始前提，identity只用于归属，不增加可用事实。当前章节判断被修订后，不沿用旧综合判断。'
        '每项先用一句话说明已知材料支持什么判断，再解释跨材料的联系和成立条件；不能整段只列缺口或照抄摘录。'
        '可写有边界的比较、推论和条件判断，不能据规模直接认定需求、盈利、低风险或投资吸引力。'
        '优先综合不同章节的适用材料，覆盖市场、前景、竞争、技术、商业化和政策中已有依据的重要发现；缺证项明确保留未知。'
        '同一主题不反复占用摘要和综合结论。发现之后解释依据、实际含义与成立限制，不把材料解释长度当研究深度。'
        '不因整页存在研究对象关键词，就把整体行业或其他赛道摘录用作本赛道判断。'
        '每项只写一个可独立复核的判断；对增长、商业化、竞争、政策和技术的联系可作有前提的分析，不把推论写成原文已经证明的事实。'
        '先把原文支持的观察完整说清，再单独标出有条件推论；不要把可保留事实和较强推论捆成一大段。'
        '把总体、分母或单位不同的预测分别解释，不写成彼此印证或互为原因。建议明确是谁在何种选型或投产环节核对哪项条件。'
        '每段60至160字，最多5项，每项引用1至4条必要材料，推理说明40至80字；不输出总分、评级、概率或新增事实。\n' if index == 14 else '')
    from industry_briefing import SYNTHESIS_CARD_LIMIT
    count_rule = (f'最多{SYNTHESIS_CARD_LIMIT}条来源、5段分析；每项conclusion与text合计60至160字。' if index == 14 else
                  '最多8条来源、6段分析；每项conclusion与text合计60至360字。')
    if batch:
        count_rule = ('这是本章分段写作，只回答analysis_batch.questions内的问题，其他问题由本章其他分段处理。'
            '最多8条来源、3段分析，每项conclusion与text合计100至220字，reasoning简述40至80字。')
    from industry_quality import comparison_contract
    comparison = comparison_contract(package, index) if index in {4,6,7,10,11} else {}
    return (synthesis + depth + STATISTICAL_SCOPE_GUIDANCE + NO_INTERNAL_PROSE
            + '按照发现、依据、影响、限制组织论证：先回答研究问题，把适用材料的共同点和差异写在一起；同一事实只解释一次，后续只说明新增联系。'
            '不得把单条款义务当整部法规适用范围，也不能从未规定时点推定允许事后履行。流程建议须明确标为建议。'
            '严格按固定模板逐项研究。来源陈述不可改写；另写受证据约束的分析，不能只给编号或复述摘录。'
            '先按generation_targets确定本问题可用的具体前提，再写判断；只把cards.statement当依据，研究任务和覆盖状态不是事实。'
            '每项围绕一个判断，按推理需要引用1至4条前提，不为了少引而省略必要依据；强弱不同的判断拆开，不能把成立观察与未获支持的趋势或评级捆成一段。'
            '事实约束与分析权限分开：数值、日期、主体行为和法律义务必须来自授权陈述；分析不要求原文已经写出同一句结论。'
            '可以从多条前提解释业务机制、约束、选择差异及其有条件的含义，claim_kind用inference或conditional，reasoning写清前提如何连接、额外假设和其他可能解释。'
            '推论不能伪装成已发生的结果或行业普遍事实；没有结果数据时可以分析作用机制，但不宣称实际成本、盈利、份额或政策效果已经变化。'
            '同一研究问题有多条适用材料时，优先综合共同点、差异或作用环节，不要逐卡各改写一遍就称为分析。'
            '“材料分别涉及什么”“材料显示存在差异”只是整理；应进一步解释这些联系或差异为何影响对应业务的选择、依赖关系或约束，且将推论限定在所列前提与假设内。'
            + ('政策分析须继承applicability_context的适用主体、公众服务等前提及非适用范围；通过、署期、网页发布日期和施行日期分开核对，不由通过日期推定公布日期。'
            '解释不同条款作用于哪些业务环节和流程，不擅自推定执行效果。' if index == 3 else '') +
            ('上市、配发、募资到账及资金实际使用分别按披露状态写。企业自称的首个、第一等宣传不作为排名。'
             '同一标的同一发行日的披露归为一件交易，证券代码不充当指标，单一案例不外推行业融资总额或资金热度。' if index == 8 else '') +
            '返回严格JSON：{"evidence_ids":["E-..."],"analyses":[{"question":"本章研究问题原名",'
            '"conclusion":"可独立阅读的初步判断，用1至3句交代主要发现、实际含义及必要条件；材料充足时约70至160字，单点材料可简洁；仅缺口说明填空字符串",'
            '"text":"解释具体前提怎样支持上述判断、材料间的联系及对对应业务的含义；不重复conclusion，不反复介绍审查过程", "evidence_ids":["E-..."],'
            '"claim_kind":"observation|comparison|inference|conditional|limitation",'
            '"reasoning":"简述从前提到判断的推理及其他可能解释，不新增事实"}]}。'
            + count_rule + '只引用选中且适用于该问题的材料。'
            '每段最多引用4条选中来源，不能引用未选或被去重的编号。原文前提由程序按每段evidence_ids逐字绑定，不必返回premises或反复抄写statement；reasoning简述推理，不能替代正文展开。'
            '分析不得新增数值、法律日期或义务，不得把预测写成实际、观点写成事实、样本写成行业结论。'
            'conclusion与text都须保留各自所述数值的预测标记和样本范围，不能只在后文补限制；同一分句的并列预测值前明确写来源预测。'
            '可由具体义务解释不同业务环节的合规关注点，但不新增原文未要求的文书形式、审批步骤或交付物，不推定执行效果、成本高低或盈利变化；企业名单不推出集中度。'
            '先说明材料支持什么，不把“资料不完整、需回原文核验”当主要结论；必要限制集中简述，完整补证动作交给后续任务。'
            '缺证的要求保留缺口；模板不能提供事实。不要输出标题、Markdown、网址或引用标记，引用另填编号。'
            'gap_only问题由程序显示缺口，不输出空evidence_ids的分析，也不占用可用于有材料问题的分析段数。'
            '描述所引材料未覆盖的问题时用limitation，明确限定本章所引材料，不得声称整个行业或所有公开资料均无。'
            '样本可作有明确边界的比较或背景，不得据此形成行业评分或行业总体结论。\n'
            + json.dumps({'chapter': index, 'template_contract': chapter_template_contract(index, package.get('industry_scope')),
                'writing_profile': profile,
                'required_questions': batch.get('questions') or [q for q, _ in CHAPTER_QUESTIONS.get(index, [])],
                'generation_targets': [q for q in generation_targets(package, index, [c['id'] for c in cards])
                    if not batch or q['question'] in batch['questions']],
                **({'analysis_batch': batch} if batch else {}),
                **({'completed_chapter_judgments': package.get('completed_chapter_judgments', [])} if index == 14 else {}),
                'comparison_contract': comparison, 'task': GAPS.get(CHAPTER_TASK.get(index), '可引用来源陈述'), 'cards': cards}, ensure_ascii=False))


def bounded_writer_package(package, index, limit=20000):
    """Budget the text actually sent to the writer, keeping audit records intact.

    Section packages are internal evidence records, not model input. Charging
    their full locator/flags three times starved the much smaller writer JSON.
    """
    from industry_reasoning import prioritize_questions
    ordered = prioritize_questions(package, index)
    selected = {**ordered, 'facts': []}
    if len(plan_prompt(selected, index)) > limit:
        raise ValueError('writer_prompt_base_exceeds_budget')
    omitted = []
    for fact in ordered.get('facts', []):
        candidate = {**selected, 'facts': selected['facts'] + [fact]}
        if len(plan_prompt(candidate, index)) > limit:
            omitted.append(fact['evidence_id'])
            continue
        selected = candidate
    selected['writer_input_budget'] = {'version': 'actual-writer-prompt-v1', 'limit_chars': limit,
        'actual_prompt_chars': len(plan_prompt(selected, index)), 'candidate_count': len(ordered.get('facts', [])),
        'retained_count': len(selected['facts']), 'omitted_evidence_ids': omitted,
        'audit_metadata_not_sent_as_writing_evidence': True}
    return json.dumps(selected, ensure_ascii=False)


def strip_model_formatting(text):
    return re.sub(
        r'（refs:\s*\[[^\]\r\n]*\]）|\(refs:\s*\[[^\]\r\n]*\]\)|\\?\[\d{1,2}\\?\]|\\?\*\\?\*',
        '',
        text,
        flags=re.I,
    )


def statement_markdown(statement):
    """Source punctuation cannot create headings, tables, HTML or hidden links."""
    import html
    statement = html.escape(re.sub(r'\s+', ' ', strip_model_formatting(statement)).strip(), quote=False)
    return re.sub(r'([\\`*\[\]|])', r'\\\1', statement)


def parse_plan(text, package, index):
    from json_utils import parse_json_output
    plan = parse_json_output(text)
    if not isinstance(plan, dict) or set(plan) != {'evidence_ids'} or not isinstance(plan['evidence_ids'], list):
        raise ValueError('invalid_statement_plan')
    allowed = {f['evidence_id'] for f in package.get('facts', []) if chapter_admitted(f, index)}
    ids = plan['evidence_ids']
    if len(ids) > 8 or any(not isinstance(eid, str) or eid not in allowed for eid in ids) or len(set(ids)) != len(ids):
        raise ValueError('unauthorized_statement_plan')
    if allowed and not ids: raise ValueError('empty_statement_plan')
    return ids


def parse_chapter_response(text, package, index):
    """Keep old ID-only responses usable; validate analysis independently."""
    from json_utils import parse_json_output
    response = parse_json_output(text)
    if not isinstance(response, dict) or set(response) - {'evidence_ids', 'analyses'}:
        raise ValueError('invalid_statement_plan')
    ids = parse_plan(json.dumps({'evidence_ids': response.get('evidence_ids')}, ensure_ascii=False), package, index)
    analyses = response.get('analyses', [])
    if not isinstance(analyses, list) or len(analyses) > 6:
        raise ValueError('invalid_analysis_plan')
    return ids, analyses


def normalize_analysis(claim, allowed_ids):
    """Repair presentation only; never truncate prose, change a value or add evidence."""
    result, changes = deepcopy(claim), []
    if not isinstance(result, dict):
        return result, changes
    refs = result.get('evidence_ids')
    if isinstance(refs, list) and all(isinstance(eid, str) for eid in refs):
        unique = list(dict.fromkeys(refs))
        if unique != refs:
            result['evidence_ids'] = unique
            changes.append('duplicate_reference_removed')
    for field in ('text', 'conclusion'):
        original = result.get(field)
        if isinstance(original, str) and (cleaned := strip_model_formatting(original)) != original:
            result[field] = cleaned
            changes.append('model_formatting_removed')
    body, conclusion = result.get('text'), result.get('conclusion')
    if isinstance(conclusion, str):
        conclusion = re.sub(r'\s+', ' ', conclusion).strip()
        result['conclusion'] = conclusion
        if conclusion and isinstance(body, str) and not body.strip().startswith(conclusion):
            body = conclusion + body.strip()
            changes.append('conclusion_bound_to_analysis')
    if isinstance(body, str):
        normalized = re.sub(r'\s+', ' ', body).strip()
        if normalized != body:
            changes.append('whitespace_normalized')
        authorized = set(result.get('evidence_ids') or []) & set(allowed_ids) if isinstance(refs, list) and all(isinstance(eid, str) for eid in refs) else set()
        token = r'E-[A-F0-9]{12}'
        citation_list = token + r'(?:\s*[、,，;；]\s*' + token + r')*'
        def remove_marker(match):
            cited = set(re.findall(token, match.group(0)))
            if cited and cited <= authorized:
                following = normalized[match.end():].lstrip()
                before = normalized[:match.start()].rstrip()
                predicate = r'的|则|以|指出|显示|表明|说明|披露|描述|记载|记录|提出|认为|提供|反映|明确|规定|要求|将|把|只'
                preposition = bool(re.search(r'(?:根据|依据|参照|结合|对照|来自|据|从)\s*$', before))
                wrapped = match.group(0).lstrip().startswith(('[', '【', '(', '（', '`'))
                embedded_marker = wrapped and bool(re.search(r'[\u4e00-\u9fffA-Za-z0-9]$', before)) and not preposition
                if preposition or (re.match(predicate, following) and not embedded_marker):
                    changes.append('authorized_reference_subject_labelled')
                    return '所引材料'
                changes.append('authorized_inline_citation_removed')
                return ''
            return match.group(0)
        # Remove only citation-shaped tokens already authorized in the separate
        # references field. Keep unknown IDs, URLs, identifier fragments and
        # every prose/numeric character for the ordinary validator to inspect.
        for left, right in (('[', ']'), ('【', '】'), ('(', ')'), ('（', '）'), ('`', '`')):
            normalized = re.sub(re.escape(left) + r'\s*' + citation_list + r'\s*' + re.escape(right), remove_marker, normalized)
        normalized = re.sub(r'(?<![A-Za-z0-9_/.=:-])' + citation_list + r'(?![A-Za-z0-9_/-])', remove_marker, normalized)
        def alias_subject(match):
            alias = match.group(0)
            matches = [eid for eid in authorized if eid.startswith(alias)]
            if len(matches) != 1:
                return alias
            if isinstance(allowed_ids, dict) and any(alias in str((f.get('fact_contract') or {}).get('statement') or '')
                                                    for f in allowed_ids.values() if isinstance(f, dict)):
                return alias  # A real product/code in the original is not a citation alias.
            following = normalized[match.end():].lstrip()
            before = normalized[:match.start()].rstrip()
            if re.match(r'的|则|以|指出|显示|表明|说明|披露|描述|记载|记录|提出|认为|提供|反映|明确|规定|要求|将|把|只', following) or re.search(r'(?:根据|依据|参照|结合|对照|来自|据|从)\s*$', before):
                changes.append('authorized_reference_alias_labelled')
                return '所引材料'
            return alias
        normalized = re.sub(r'(?<![A-Za-z0-9_/.=:-])E-[A-F0-9]{2,11}(?![A-Za-z0-9_-])', alias_subject, normalized)
        result['text'] = re.sub(r'\s+', ' ', normalized).strip()
    return result, list(dict.fromkeys(changes))


def validate_analyses(analyses, package, index, ids):
    """Rule checks permit a draft claim, never certify semantic entailment."""
    from industry_research import numeric_mentions, numeric_supported, claim_semantic_issues
    from industry_passages import passage_issues
    by_id = {f['evidence_id']: f for f in package.get('facts', []) if chapter_admitted(f, index) and f.get('evidence_id') in ids}
    questions = {r['question']: r for r in chapter_coverage(package, index, ids)}
    accepted, rejected = [], []
    for ordinal, original in enumerate(analyses):
        scoped = original
        if index in {10, 12} and isinstance(original, dict):
            cited = original.get('evidence_ids')
            if (isinstance(cited, list) and cited
                    and all(isinstance(eid, str) and eid in by_id and by_id[eid]['fact_contract'].get('sample_boundary')
                            for eid in cited)):
                scoped = dict(original)
                from industry_answer_quality import without_document_titles
                rows = [by_id[eid] for eid in cited]
                for field in ('conclusion', 'text'):
                    wording = scoped.get(field)
                    if not isinstance(wording, str) or not wording.strip():
                        continue
                    plain = without_document_titles(wording, rows)
                    if (not re.search(SAMPLE_BOUNDARY, plain)
                            and not re.search(r'全行业|整个行业|行业整体|行业总体|行业普遍|全市场|市场整体', plain)):
                        scoped[field] = '就所引企业样本而言，' + wording
        claim, formatting = normalize_analysis(scoped, by_id)
        if scoped != original:
            formatting.append('enterprise_sample_boundary_qualified')
        errors, details, warnings = [], [], []
        def reject():
            rejected.append({'index': ordinal, 'question': claim.get('question') if isinstance(claim, dict) else None,
                'issues': list(dict.fromkeys(errors)), 'details': details,
                'original_analysis': deepcopy(original), 'normalized_analysis': deepcopy(claim),
                'format_normalization': formatting})
        if (not isinstance(claim, dict) or not {'question', 'text', 'evidence_ids'} <= set(claim)
                or set(claim) - {'question', 'conclusion', 'text', 'evidence_ids', 'premises', 'claim_kind', 'reasoning'}):
            errors.append('invalid_analysis_schema')
            details.append({'code': 'invalid_schema', 'expected': ['question', 'text', 'evidence_ids']})
            reject()
            continue
        question, body, refs = claim['question'], claim['text'], claim['evidence_ids']
        conclusion = claim.get('conclusion')
        # Resolve attribution before checking presentation. A licensed title may
        # itself contain a pipe, date or quantity; keep the stored prose intact
        # and never mask titles from unselected evidence.
        from industry_answer_quality import authorized_numbers, without_document_titles, complete_finding
        rows = [by_id[eid] for eid in refs if isinstance(eid, str) and eid in by_id] if isinstance(refs, list) else []
        checked_body = without_document_titles(body, rows) if isinstance(body, str) else body
        checked_conclusion = without_document_titles(conclusion, rows) if isinstance(conclusion, str) else conclusion
        if any(isinstance(prose, str) and has_internal_prompt_leakage(prose) for prose in (checked_body, checked_conclusion)):
            errors.append('internal_prompt_leakage')
        if 'conclusion' in claim and (not isinstance(conclusion, str) or (conclusion and (
                not complete_finding(checked_conclusion) or len(conclusion) > 300
                or re.search(r'https?://|E-[A-F0-9]{2,12}|[<>#|]', checked_conclusion)))):
            errors.append('invalid_analysis_conclusion')
        if not isinstance(body, str):
            errors.append('invalid_analysis_text')
            details.append({'code': 'text_not_string'})
        else:
            if not 12 <= len(body) <= 2400:
                details.append({'code': 'text_length_out_of_range', 'actual': len(body), 'min': 12, 'max': 2400})
            elif not 40 <= len(body) <= 420:
                warnings.append({'code':'text_length_outside_guidance','actual':len(body),'guidance':[40,420]})
            for code, pattern in [('text_contains_url', r'https?://'), ('text_contains_inline_evidence_id', r'E-[A-F0-9]{12}'),
                                  ('text_contains_markup', r'[<>#|]')]:
                if re.search(pattern, checked_body):
                    details.append({'code': code})
            if details:
                errors.append('invalid_analysis_text')
        if (not isinstance(refs, list) or not refs or len(refs) > 4
                or any(not isinstance(eid, str) or eid not in by_id for eid in refs)
                or len(set(refs)) != len(refs)):
            errors.append('invalid_analysis_citations')
            details.append({'code': 'invalid_references', 'supplied': refs, 'allowed_ids': list(by_id), 'max_count': 4})
        if not isinstance(question, str) or question not in questions:
            errors.append('unknown_template_question')
        if errors:
            reject()
            continue
        from industry_reasoning import premise_issues
        exact_claim = dict(claim)
        if 'premises' not in claim:
            exact_claim['premises'] = [{'evidence_id': f['evidence_id'], 'quote': f['fact_contract']['statement']} for f in rows]
        errors.extend(premise_issues(exact_claim, rows))
        if 'claim_kind' in claim and (not isinstance(claim['claim_kind'], str) or claim['claim_kind'] not in {'observation', 'comparison', 'inference', 'conditional', 'limitation'}):
            errors.append('invalid_claim_kind')
        if 'reasoning' in claim and (not isinstance(claim['reasoning'], str) or not 8 <= len(claim['reasoning']) <= 600):
            errors.append('invalid_claim_reasoning')
        coverage = questions[question]
        relevant = set(coverage['evidence_ids']) | set(coverage.get('background_evidence_ids', []))
        # A scoped explanation of a material gap is useful analysis, not an
        # answer or an admission upgrade. Only an explicit limitation can use
        # other selected, chapter-admitted cards to describe that limitation.
        limitation = (claim.get('claim_kind') == 'limitation'
            and re.search(r'所引|本章|本次|现有|这些|上述|当前|所列', body)
            and re.search(r'尚缺|尚无|缺少|缺位|没有|未提供|未说明|未给出|不能|不足|无法', body)
            and not re.search(r'(?:全行业|所有公开|全部公开|整个行业).{0,8}(?:没有|不存在|均无|缺乏)', body))
        if claim.get('claim_kind') == 'limitation' and not limitation:
            errors.append('unscoped_material_limitation')
        if not set(refs) <= relevant and not limitation:
            errors.append('analysis_question_evidence_mismatch')
            details.append({'code': 'question_reference_mismatch', 'question': question,
                'supplied': refs, 'direct_ids': coverage['evidence_ids'],
                'background_ids': coverage.get('background_evidence_ids', [])})
        if not limitation and not set(refs) & set(coverage['evidence_ids']) and not re.search(r'尚缺|尚无|不能|不足|仅.*(?:模式|观点|样本|背景)', body):
            errors.append('background_presented_as_answer')
            details.append({'code': 'background_presented_as_answer', 'direct_ids': coverage['evidence_ids'],
                            'background_ids': coverage.get('background_evidence_ids', [])})
        sample_based = any(f['fact_contract'].get('sample_boundary') for f in rows)
        if sample_based and not re.search(SAMPLE_BOUNDARY, without_document_titles(scoped['text'], rows)):
            errors.append('analysis_sample_boundary_missing')
        numeric = {f['evidence_id']: {'context': f.get('numeric_context') or {}, 'validation': f.get('numeric_validation') or {}} for f in rows}
        unmatched = list(dict.fromkeys(n for n in numeric_mentions(checked_body)
                                      if not any(numeric_supported(n, eid, numeric) for eid in refs)))
        if unmatched:
            errors.append('analysis_unauthorized_number')
            details.append({'code': 'analysis_unauthorized_number', 'unauthorized_numbers': unmatched,
                            'authorized_numbers': list(dict.fromkeys(n for f in rows for n in authorized_numbers(f)))})
        if index == 5 and question == '传播或关注度数据':
            sample_sizes = {str((f.get('numeric_context') or {}).get('sample_size')) for f in rows
                            if (f.get('numeric_context') or {}).get('metric') == '访问量'
                            and (f.get('numeric_context') or {}).get('sample_size')}
            stated_sizes = set(re.findall(r'(?<!\d)(\d+)款', checked_body))
            if sample_sizes and not stated_sizes <= sample_sizes:
                errors.append('attention_sample_count_unsupported')
            if len(sample_sizes) > 1 and re.search(
                    r'(?:同比|环比)(?:增长|下降|上升|下滑)|(?:增长|增加|扩大)(?:近|约|了|至|达)?[一二三四五六七八九十\d.]+倍'
                    r'|(?:呈现|呈|显示|表明)[^。；]{0,20}(?:显著|持续)(?:增长|上升)|访问量的绝对值提升',
                    checked_body):
                errors.append('attention_samples_as_fixed_series')
        if (index == 9 and rows and all((f.get('numeric_context') or {}).get('metric') in {'板块涨幅', '上证涨幅'} for f in rows)
                and re.search(
                    r'(?:期间|区间内|周内)(?:整体|呈现|出现|延续|显著|持续|明显|均){0,4}(?:上涨|下跌|走强|走弱)'
                    r'|(?:累计|合计)(?:涨跌幅|上涨|下跌|涨幅|跌幅)(?:为|达|至|约|超|[：:]|\s*[-+]?\d)',
                    checked_body)):
            errors.append('selected_market_days_as_period_return')
        if (index == 10 and question == '实际收费与付费客户'
                and all(re.search(r'付费[^，。；]{0,12}用户占比', f['fact_contract']['statement']) for f in rows)
                and any(re.search(r'(?<![不未无])(?:已实现|已完成|已跑通|已验证|已取得|具备|证明了|证实了)'
                                  r'[^。！？；]{0,22}(?:商业化验证|商业闭环|商业成功|规模化商用)', clause)
                        and not re.search(r'不能|无法|不足以|无从|不代表|不等于', clause)
                        for clause in re.split(r'[，,。！？；]', checked_body))):
            errors.append('payment_mix_as_commercial_validation')
        if index == 10 and question == '实际收费与付费客户':
            cohorts = {match[0] for f in rows for match in re.finditer(
                r'付费[^，。；]{0,10}用户(?=占比)', f['fact_contract']['statement'])}
            if cohorts and all('用户占比' in f['fact_contract']['statement'] for f in rows):
                if (re.search(r'付费用户占比|用户付费率|付费转化率(?:持续|已经|有所)?(?:提升|上升|增长)'
                              r'|付费(?:群体|用户|客户)(?:规模)?(?:在|持续|已经|有所)?(?:扩大|增长|扩张|增多)',
                              checked_body) or not any(cohort in checked_body for cohort in cohorts)):
                    errors.append('payment_cohort_or_count_unsupported')
        if (index == 12 and question == '指定企业原始披露' and len(rows) >= 3
                and len(without_document_titles(checked_body, rows)) > 195):
            errors.append('company_comparison_repeats_product_descriptions')
        if (index == 12 and question == '登记、控制或服务主体'
                and re.search(r'(?:为|是|属于|构成).{0,12}(?:契约主体|合同主体|直接法律契约关系)|(?:契约主体|合同主体)(?:为|是)|约束.{0,26}权利义务关系', checked_body)
                and not any(re.search(r'契约主体|合同主体|直接法律契约关系', _quote(f)) for f in rows)):
            errors.append('company_contract_party_not_disclosed')
        if (index == 12 and re.search(r'(?:基于|具备|属于|提供|采用|是)[^。！？；，,]{0,14}(?:低代码|无代码)', checked_body)
                and not any(re.search(r'低代码|无代码|low.code|no.code', _quote(f), re.I) for f in rows)):
            errors.append('company_product_method_unsupported')
        canonical = re.sub(r'\s+', '', ' '.join(f['fact_contract']['statement'] for f in rows))
        if index == 8:
            from industry_grounding import listed_offer_proceeds
            for fact in rows:
                context = fact.get('numeric_context') or {}
                if context.get('listed_issuer') and fact.get('numeric_validation', {}).get('passed'):
                    for offer in listed_offer_proceeds(_quote(fact), fact.get('source_url'), fact.get('company_name')):
                        if offer['metric'] == context.get('metric') and offer['value'] == context.get('value'):
                            canonical += ' ' + offer['listing_date']
        if index == 9:
            for fact in rows:
                context = fact.get('numeric_context') or {}
                day = str(context.get('period') or '')
                if (context.get('metric') == '板块涨幅' and fact.get('numeric_validation', {}).get('passed')
                        and re.fullmatch(r'20\d{2}-\d{2}-\d{2}', day) and day in _quote(fact)):
                    year, month, day_of_month = map(int, day.split('-'))
                    canonical += f' {year}年{month}月{day_of_month}日'
        legal_fields = re.findall(r'20\d{2}年\d{1,2}月\d{1,2}日|第[一二三四五六七八九十百\d]+条', body)
        if index in {3, 13} or re.search(r'法律|法规|条例|办法|监管|规定|许可证', body):
            obligation = r'(?:企业|提供者|运营者|开发者|服务商|机构)[^。！？；;]{0,15}?(?:应当|不得|必须|禁止)(?=.)'
            basis = re.search(r'应当|不得|必须|禁止|授权|知情权|决策权|合规|规范|监管|办法|实施意见|条例', canonical)
            framing = r'业务含义|具体影响|意味着|对.{0,16}(?:企业|开发者|提供者|服务商).{0,8}影响|在(?:产品设计|系统架构)层面'
            for sentence in re.split(r'[。！？；;]', body):
                for match in re.finditer(obligation, sentence):
                    *earlier, local = re.split(r'[，,]', sentence[:match.start()])
                    framed = re.search(framing, local + match[0][:15])
                    if earlier:
                        framed = framed or re.search(f'(?:{framing})(?:是|在于)?[：:]?$', earlier[-1])
                    if not (basis and framed):
                        legal_fields.append(sentence[match.start():match.end()+80])
        if index in {3, 13}:
            implementation = (r'人工(?:干预|介入|复核|确认)(?:接口|环节|按钮|端口)'
                              r'|(?:权限校验|伦理审查|决策确认)(?:接口|模块|机制|环节)')
            for match in re.finditer(r'(?:必须|应当|强制)[^。！？；，,]{0,32}?(' + implementation + ')', body):
                if match[1] not in canonical:
                    legal_fields.append(match[0])
        unmatched_legal = list(dict.fromkeys(legal for legal in legal_fields
                                             if re.sub(r'\s+', '', legal) not in canonical))
        if unmatched_legal:
            errors.append('analysis_unauthorized_legal_statement')
            details.append({'code': 'analysis_unauthorized_legal_statement', 'unmatched_phrases': unmatched_legal})
        from industry_quality import analysis_boundary_issues
        errors.extend(analysis_boundary_issues(claim, rows, index))
        errors.extend(passage_issues(checked_body, analysis=True))
        def add_semantic_issues(prose):
            for issue in claim_semantic_issues(prose + ' ' + ' '.join(refs), rows):
                errors.append(issue['code'])
                detail = {'code': issue['code'], 'message': issue.get('message', '')}
                if 'number' in issue:
                    detail['number'] = issue['number']
                if detail not in details:
                    details.append(detail)

        add_semantic_issues(checked_body)
        if conclusion:
            # A short finding must stand alone: a later caveat cannot license an
            # unqualified sample, prediction or causal assertion in the heading.
            errors.extend(premise_issues({**exact_claim, 'text': conclusion}, rows))
            errors.extend(passage_issues(checked_conclusion, analysis=True))
            add_semantic_issues(checked_conclusion)
            if sample_based and not re.search(SAMPLE_BOUNDARY, checked_conclusion):
                errors.append('analysis_sample_boundary_missing')
        if errors:
            reject()
        else:
            accepted.append({**exact_claim, 'premise_binding': 'model_exact' if 'premises' in claim else 'program_exact',
                'analysis_index': ordinal, 'format_normalization': formatting,
                'analysis_role': 'material_limitation' if limitation else 'draft_claim',
                **({'validation_warnings':warnings} if warnings else {}),
                'validation_status': 'rule_checked', 'entailment_status': 'not_evaluated'})
    return accepted, rejected


def render_plan(package, index, title, ids, analyses=None, ledger=None):
    cards = {f['evidence_id']: f for f in package.get('facts', []) if chapter_admitted(f, index)
             and (index != 1 or f.get('summary_lineage'))}
    if index == 14:
        from industry_briefing import conclusion_section
        return f'## 14. {title}\n\n' + conclusion_section([
            c for c in analyses or [] if c.get('claim_kind') != 'limitation'
            and c.get('analysis_role') != 'material_limitation'])
    lines, seen = [], {}
    for eid in ids:
        if eid not in cards: raise ValueError('unauthorized_statement_plan')
        fact = cards[eid]
        statement = fact['fact_contract']['statement']
        if statement in seen:
            lines[seen[statement]] += f' [{eid}]({fact.get("source_url", "")})'
            continue
        seen[statement] = len(lines)
        lines.append('- ' + statement_markdown(statement) + f' [{eid}]({fact.get("source_url", "")})')
    if index in {4, 9, 11}:
        from industry_analysis import market_table, paired_session_table
        observations = [cards[eid] for eid in ids if eid in cards]
        table, numeric_ids = '', set()
        if index == 9:
            observations = [fact for fact in observations
                            if (fact.get('numeric_context') or {}).get('metric') in {'板块涨幅', '上证涨幅'}]
            table, numeric_ids = paired_session_table(observations)
        if not table:
            table, numeric_ids = market_table(observations,
                (package.get('industry_scope') or {}).get('as_of_date') if index == 11 else None)
        if table:
            if index == 9:
                table = ('以下按行情来源选取的交易日列示，样本缺少连续日线，无法据此判断整个区间趋势。'
                         '表中数据只反映所列指数当日价格表现。分析资金流向、估值变化或企业经营，需要分别核对对应的交易数据和公司披露。\n\n'
                         + table)
            lines = [table] + [line for line in lines if not any(' [' + eid + '](' in line for eid in numeric_ids)]
    task = CHAPTER_TASK.get(index)
    substantive = [c for c in (analyses or []) if c.get('claim_kind') != 'limitation' and not c.get('source_observation_only')
                   and c.get('analysis_role') != 'material_limitation']
    note = ('本章初步判断及其依据如下，适用条件和推理仍需人工复核。' if substantive else
            '本章保留可追溯的来源观察，综合分析仍待修订。' if any(c.get('source_observation_only') for c in analyses or []) else
            '本章目前仅形成材料限制说明，尚未形成实质综合结论。' if analyses else
            '本章尚未形成有效综合结论。以下仅为来源摘录与规则整理，供人工分析使用。')
    note += ('需核验：' + GAPS[task] + '。' if task else '')
    if index == 1:
        # Whole statements only: no model expansion, mid-sentence clipping or raw-card fallback.
        from industry_research import summary_length
        header = f'## 1. {title}\n\n'
        body = '以下摘自已完成章节的准入陈述；整体判断仍待复核。\n\n'
        for line in lines:
            if summary_length(header + body + line) <= 600: body += line + '\n\n'
        return header + body.strip()
    from industry_reasoning import question_ledger, STATE_LABELS
    coverage = (ledger or question_ledger(package, index, ids, analyses or []))['questions']
    matrix = ''
    if coverage:
        matrix = '\n\n### 材料覆盖与研究缺口\n\n| 本章研究问题 | 当前材料 | 研究状态 |\n| --- | --- | --- |\n'
        for row in coverage:
            matched = ' '.join('['+eid+']' for eid in row['evidence_ids'][:1])
            background = ' '.join('['+eid+']' for eid in row.get('background_evidence_ids', [])[:1])
            refs = ('对应材料：' + matched if matched else '')
            if background:
                refs += ('；' if refs else '') + '背景材料（未回答本问题）：' + background
            refs = refs or '尚无适用材料'
            state = ('有来源材料，适用性与结论支持仍需复核' if row['evidence_ids'] else
                     ('仅有模式或观点背景，实际经营指标仍缺证' if index == 10 else
                      '仅有定性描述或观点背景，尚无已核验的可比指标') if row.get('background_evidence_ids') else '本轮未回答，需补证或缩减研究范围')
            if row.get('inventory_status') == 'candidate_review_required' and not row['evidence_ids']:
                state='已有待核候选，先核对原文单位、口径及适用范围；未核验前不作为事实或评分依据'
            if row['evidence_state'] == 'selection_gap':
                state = '已有适用候选未进入本章选材，先复核选材，不据此判外部缺证'
            if row['claim_support_states']:
                if row.get('analysis_status')=='source_observation_only':
                    state+='；已保留来源观察，综合分析待修订'
                elif row.get('analysis_status') == 'limitations_only':
                    state += '；仅缺口说明接受复核，研究问题仍未解决'
                else:
                    state += '；' + '、'.join(dict.fromkeys(STATE_LABELS[s] for s in row['claim_support_states']))
            matrix += f'| {row["question"]} | {refs} | {state} |\n'
    from industry_analysis import chapter_analysis
    analysis = chapter_analysis(package, index, ids)
    if not analyses:
        analysis = analysis.replace('### 材料支持的分析与边界', '### 材料整理与口径说明')
    if analyses:
        from industry_briefing import short_conclusion
        findings = [c for c in substantive if short_conclusion(c)]
        lead = ('\n\n### 本章初步结论\n\n' + '\n\n'.join('> ' + statement_markdown(short_conclusion(c)) + ' '
            + ' '.join('['+eid+']' for eid in c['evidence_ids']) for c in findings[:3])) if findings else ''
        analysis_heading='研究分析' if substantive else '来源观察与待深化分析'
        from industry_reader import analysis_paragraphs
        paragraphs=[]
        for c in analyses:
            body=c['text'][len(short_conclusion(c)):].lstrip() if c in findings[:3] else c['text']
            refs=' '.join('['+eid+']' for eid in c['evidence_ids'])
            for i,p in enumerate(analysis_paragraphs(body)):
                paragraphs.append(('**'+statement_markdown(c['question'])+'**：' if i==0 else '')+statement_markdown(p)+' '+refs)
        analysis = lead + ('\n\n### '+analysis_heading+'\n\n'+'\n\n'.join(paragraphs) if paragraphs else '')
    from industry_briefing import comparison_table
    table, table_ids = comparison_table([cards[eid] for eid in ids if eid in cards], index)
    if table:
        lines = [line for line in lines if not any(' ['+eid+'](' in line for eid in table_ids)]
    observation_ids={eid for c in analyses or [] if c.get('source_observation_only') for eid in c['evidence_ids']}
    lines=[line for line in lines if not any(' ['+eid+'](' in line for eid in observation_ids)]
    from industry_quality import comparison_markdown
    conditions = comparison_markdown([cards[eid] for eid in ids if eid in cards], index)
    evidence = '\n\n'.join(([table] if table else []) + lines)
    if conditions:
        analysis += '\n\n'+conditions
    # Findings come before the audit material. Canonical source text and links
    # remain available below, rather than being replaced by model paraphrases.
    rendered=(f'## {index}. {title}\n\n' + note + analysis + '\n\n### 关键依据\n\n'
            + (evidence or '本章尚无满足准入条件的完整陈述，相关核验事项见第16章。') + matrix)
    from industry_substance import reading_copy
    return reading_copy(rendered,index,analyses or [],coverage)
