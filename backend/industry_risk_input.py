"""Budget industry scoring input by applicable dimension, never by a page prefix."""
import json


def model_evidence(payload):
    """Expose observations and licensed numbers, never validator success flags.

    The bounded audit package remains unchanged for selection diagnostics and
    backend validation against the original retained facts.
    """
    visible = {k:v for k,v in payload.items() if k not in {'input_selection', 'facts'}}
    visible['facts'] = []
    for original in payload.get('facts', []):
        row = {k:v for k,v in original.items() if k in {
            'evidence_id','fact','module','claim_type','evidence_scope','source_url','source_title',
            'source_document_key','publisher','numeric_context','allowed_numbers'}}
        if original.get('fact_contract'):
            row['source_boundaries'] = {k:v for k,v in original['fact_contract'].items()
                                        if k in {'source_role','sample_boundary','quantity_type'}}
        visible['facts'].append(row)
    return json.dumps(visible, ensure_ascii=False)


def scoring_reason_instructions():
    return (
        'reason 写证据实际支持、足以匹配该级评分锚点的风险机制，保留对象、触发条件、后果或统计口径。'
        '级别已由 score 和 level 表达，理由勿另加无证据的显著、普遍、恶化或可控判断。'
        '将 reason 写为一至两句可复核的正向依据，每个分句都须有来源。'
        '每个评分只保留一至三张直接支持完整理由的卡，不列背景或被舍弃的依据。若超限，先缩小理由，再选证据。把未核实的影响、留存和是否已发生系统性事件写入unknowns，勿混入已评分理由。'
        '政策可用单一有效条款明确的平台义务、违规触发及规定的整改、下架后果。'
        '当评分取决于这条明确的后果时，无需加其他政策或执法样本，也无需猜测实际发生率。'
        '分发规则写明符合所列触发条件的产品面临整改或下架，可以判断这类产品在该分发环节面临的实质约束。全国触发率、影响数量和执法力度另列待核。'
        '若两条材料分属不同规定或行动，各自保持对象和后果，不能写成一条材料实施了另一条材料。'
        '当条款限定预置智能体终端或未完成适配验证的在架智能体时，理由逐一保留限定词与负责的主体。'
        '可直接用适用条件和处置结果表达依据，无需再声称形成实质性压力或影响所有终端。'
        '若实际处置已使受影响服务停止在所述渠道分发，理由可以只写该次已发生的后果，注明地域、对象和行动阶段。'
        '从单次处置本身无法核实的处罚趋势、其他法规的因果关系或合规成本，留在unknowns。'
        '多阶段材料分别保留原地域、平台和行动范围，不合计处置量。'
        '全国行动的违规网站、应用程序、智能体等产品合计，不等于全国智能体下架数量；'
        '上海下架数量只适用于该阶段的上海平台。'
        '平台自行执行的下架照实写明执行主体，不能称为行政处罚或监管部门直接下架。'
        '集中度按原文年份、地域和细分市场收入解释，首位和前五份额只反映该口径的市场结构。'
        '来源把开发者入口、模型服务和工具生态与公有云子市场头部集中的关系写明时，按原文说明具体竞争条件。保留所引报告、市场和原有比较方向。'
        '竞争理由只写目标市场的结构和直接成因。私有化、产业级应用市场的结构以及准入壁垒若未核实，只填unknowns。'
        '商业化可用实际获客与实际收入来源之间的差异说明依赖，肯定句保留所引期间和细分市场。盈利闭环、续费和当下情况若未核实，只填unknowns。'
        '企业持续运行智能体发生的成本以及来源明确记录的用量控制困难，可作为使用方运营成本风险。理由保留发布方直接观察。若成本原件和用量失控是不同陈述，引用各自原句，不把失控写成原件确认的成本成因。'
        '使用方持续运行成本与平台收费机制属于不同对象，分别评估；单一已证实的风险机制符合分级锚点时，可以只评该机制并标明范围。供应商毛利、现金流、续费及盈利闭环无直接证据时填入unknowns。'
        '同口径的份额只说明结构，若无法说明相应的竞争压力则保留待核；市场规模历史与不同定义的预测不可拼成走势。'
        '比较不同统计定义时，分别写出每份资料的市场范围，将数值及事实编号与该范围配对。不要用一个市场名称概括两组数值。理由只说明各自口径及直接比较的局限，补证建议另列。'
        '单条定性行业观察可评估其描述的实质障碍，理由写明研究机构及范围，直接写原文所述机制与结果。'
        '例如来源已说需求零散使快速规模化困难，理由到此为止。短期增长走势、订单兑现、实际下滑或需求减弱另需对应指标。'
        '工控技术的工程执行闭环、独立行为验证和异常与回归测试可按所引评估写为能力短板。'
        '技术评估若并列报告商业形态和可量化回报也有短板，不能称工程短板导致商业形态或回报不佳。工程风险理由无需列商业指标。'
        '数据口径维度须有直接的口径冲突、可比性或可追溯性证据，不从某篇材料可信或只写了定性内容推导数据风险高低。'
        '口径不同不证明来源失实。技术评测适用性限制不证明企业已经更换技术。'
        '平台官方迁移规则可说明具名迁移路径中必须重新切换或核验的具体工作，'
        '只将影响归于使用相应路径的部署，不推断中断已实际发生、行业成本上升或同业均使用该路径。'
        '融资事件数量只能支撑资本活跃度；没有同口径估值、兑现、融资困难或流动性证据时，保留该维度待核。'
        '评价港股主板一般性授权现金配售或公开发售的定价约束时，区分条文明定的基准折让限制与个别发行的实际折让。'
        '理由写明交易范围、适用条件、不得按该授权发行的后果以及救助等例外。保留其他融资路径及实际交易影响的不确定性。'
        '风险维度的因素是核验方向。若一项机制有明确的对象、后果及影响期限，可依对应等级评估这一风险，其他因素仍逐项待核。不可把一个机制外推为整个行业的严重程度。'
        '港股特专科技公司上市规则明确的禁售期是指引列明持有人及相应股份的退出限制。评分理由只写该上市路径、列明持有人、处置限制和有证据的期间。行业整体流动性及估值的证据缺口只写入unknowns，勿写入评分理由，也不得因缺少全行业数据给低分。'
        '若使用世达律师事务所的实际披露统计，明确是特专科技上市样本，剔除文远知行和星环科技，口径为上市时实际受限股本。多种限制同时适用，不能把统计全归因于单一条款。该样本无智能体行业总体占比或成交量。'
        '若现有资料只覆盖一个真实退出路径，可以就该路径上已观察到的退出限制评估，说明受限持有人、期限或实际受限股本；请先判断所引范围本身能否支持严重度。估值或其他路径证据缺失应记录，不能把已观察的退出约束抹去。'
        '若有上市后相对发行价的实际观测，可评估所列退出路径的价格风险；理由保留上市批次、观察日、发行价基准和实际结果。禁止将股价变化归因于禁售安排，禁止推导估值高低、卖出成交或整个智能体行业的表现。'
        '本报告复算的固定名单以港交所三月底第18C章全体上市公司为分母，比较所列日期收市价和按已核实拆股调整的发行价。'
        '六个周五均低于该基准的公司数是同一批发行人的重复观察，保留起止日、六个周五和拆股口径。反复出现的折价可用于评估这一上市路径的价格压力。'
        '在每个周五都低于基准的公司数与单日低于基准的公司数口径不同。可并列列出，不写成由前者增至或降至后者。'
        '仅按已证后果匹配锚点，不把周五观察写成每日下跌或实现亏损。未核实的成交流动性、其他退出渠道和总体严重度填入unknowns。'
        '不作连续破发判断、不得换成未复权发行价，不把破发比例当风险分或将价格变化写成成交损失。'
        '期限有证据时，每个分句只写一种公司类型及其期限。限制从披露持股的参考日开始，结束日期以开始买卖日起计。不能把起计日期写成禁售的开始日期。'
        '评分理由字数不足以保留每项材料范围时，只引用能直接说明该影响的一组证据。禁售股本比例所列排除对象必须随比例保留，禁止把两类期限压缩为一个未经绑定的并列数值。'
        '如果已观察现象不足以匹配评分锚点，保留待核验并返回 unknown。'
    )


def risk_input(facts, scope, limit=28000):
    from industry_research import active_risk_dimensions, risk_fact_applicable, risk_fact_text, source_document_key
    from industry_evidence import evidence_requirements, fact_requirement_ids
    from industry_grounding import (IDC_AGENT_PLATFORM_SHARE, ISC_AGENT_DEVELOPMENT_REPORT, agent_market_definition_comparison,
                                    agent_platform_migration_constraint, hkex_specialist_lockup,
                                    idc_cloud_commercial_phase, idc_control_agent_observation,
                                    iresearch_agent_operating_cost, skadden_listing_lockup_sample, skadden_listing_performance)

    dimensions = active_risk_dimensions(scope)
    unique = {f['evidence_id']: f for f in facts if isinstance(f, dict) and f.get('evidence_id')}
    unique = {eid: f for eid, f in unique.items() if f.get('module') != '竞争格局与代表企业'
              or risk_fact_applicable(f, '竞争格局与集中度风险')}
    # Use the located comparative-assessment sentence for scoring, while
    # keeping the full survey introduction in the evidence inventory.
    evaluation = {eid: f for eid, f in unique.items() if f.get('publisher') == '中国互联网协会'
                  and '跨厂商、跨场景的评测结果比较与采信' in risk_fact_text(f)
                  and risk_fact_applicable(f, '技术迭代与替代风险')}
    for eid, fact in evaluation.items():
        statement = risk_fact_text(fact)
        if len(statement) > 120 and any(other.get('source_url') == fact.get('source_url')
                                       and len(short := risk_fact_text(other)) <= 120 and short in statement
                                       for other in evaluation.values()):
            unique.pop(eid)
    # Facts and dimensions are immutable during this selection. Reuse their
    # applicability while trying budget combinations, not across runs/users.
    applicable = {eid: {name for name in dimensions if risk_fact_applicable(f, name)}
                  for eid, f in unique.items()}
    document_keys = {eid: source_document_key(f.get('source_url', '')) for eid, f in unique.items()}
    pools = {name: [f for eid, f in unique.items() if name in applicable[eid]] for name in dimensions}
    requirements = evidence_requirements(sorted({f.get('module', '') for f in unique.values()}))
    metrics = {eid: set(fact_requirement_ids(f, requirements, True)) for eid, f in unique.items()}
    selected, rows, covered, documents = {}, [], set(), set()

    def package():
        ids = {name: [eid for eid in selected if name in applicable[eid]] for name in dimensions}
        return {'facts': rows, 'dimension_evidence_ids': ids,
                'input_selection': {name: {'available_applicable_count': len(pools[name]),
                    'retained_applicable_count': len(ids[name]),
                    'selection_status': 'retained' if ids[name] else 'budget_excluded' if pools[name] else 'no_applicable_evidence'}
                    for name in dimensions},
                'gap_interpretation': '全库候选、包内适用材料与足以评分分别判断；预算遗漏不等于资料不存在。'}

    def rank(f):
        c = f.get('fact_contract') or {}
        return (bool(c.get('observed_policy_action') or (c.get('source_role') == 'policy_primary'
                and '未完成适配验证的智能体应采取限期整改、下架处置' in (c.get('statement') or ''))),
                bool(agent_platform_migration_constraint(f.get('evidence_quote') or '', f.get('source_url'))),
                f.get('module') == '技术演进与平台生态' and f.get('publisher') == '中国互联网协会'
                and '跨厂商、跨场景的评测结果比较与采信' in (c.get('statement') or ''),
                f.get('claim_type') != 'source_excerpt', bool(metrics[f['evidence_id']] - covered),
                document_keys[f['evidence_id']] not in documents,
                c.get('source_role') == 'policy_primary', (f.get('numeric_validation') or {}).get('passed') is True,
                float(f.get('quality_score') or 0))

    primary_market_releases = {('赛迪顾问', '中国智能体市场规模'),
                               ('中国通信工业协会数据中心委员会', '中国企业级AI智能体市场规模')}
    def original_market_measurement(f):
        context = f.get('numeric_context') or {}
        return (f.get('publisher'), context.get('definition')) in primary_market_releases and (
            context.get('metric') == '市场规模' and context.get('is_forecast') is False
            and f.get('numeric_validation', {}).get('passed') is True)

    def market_history_priority(f):
        context = f.get('numeric_context') or {}
        period = str(context.get('period') or '')
        cidc_history = (f.get('publisher') == '中国通信工业协会数据中心委员会'
                        and context.get('definition') == '中国企业级AI智能体市场规模')
        if ((context.get('non_robotic_agent_history') or cidc_history) and context.get('metric') == '市场规模'
                and context.get('is_forecast') is False and f.get('numeric_validation', {}).get('passed')
                and len(period) == 4 and period.isdecimal()):
            return period
        return ''

    # Keep repeated observations and both measures from the most recent
    # closing together while the round-robin still has room for this dimension.
    from industry_grounding import HKEX_18C_FIXED_COHORT_SESSIONS
    available = {f.get('source_url') for f in pools.get('资本热度与估值风险', [])
                 if (f.get('numeric_context') or {}).get('hkex_fixed_cohort_price_summary')}
    # These daily quote URLs share a prefix and end in the YYMMDD session date.
    latest_url = max(available & HKEX_18C_FIXED_COHORT_SESSIONS.keys(), default='')

    def capital_price_priority(f):
        ctx = f.get('numeric_context') or {}
        if ctx.get('hkex_cash_placing_discount_limit'):
            return 6
        if not ctx.get('hkex_fixed_cohort_price_summary'):
            return 0
        if ctx.get('hkex_cohort_weekly_observation'):
            return 5
        if f.get('source_url') == latest_url:
            return 4 if ctx['unit'] == '%' else 3
        if ctx['metric'] == '第18C章上市公司数':
            return 2
        return 1

    # The broad reliability dimension runs last; it must not consume the slots
    # reserved for policy, business or technical propositions.
    while len(rows) < 60:
        added = False
        for name in dimensions:
            candidates = sorted((f for f in pools[name] if f['evidence_id'] not in selected),
                                key=lambda f: (name == '市场增长与需求风险'
                                               and str(f.get('source_url') or '').split('#', 1)[0] == ISC_AGENT_DEVELOPMENT_REPORT
                                               and '难以快速实现规模化应用推广' in risk_fact_text(f),
                                               name == '竞争格局与集中度风险'
                                               and f.get('source_url') == IDC_AGENT_PLATFORM_SHARE
                                               and '公有云市场的头部集中度更高' in risk_fact_text(f),
                                               market_history_priority(f) if name == '市场增长与需求风险' else '',
                                               name == '数据口径与证据可靠性风险' and original_market_measurement(f),
                                               name == '数据口径与证据可靠性风险'
                                               and agent_market_definition_comparison(f.get('evidence_quote'), f.get('source_url')),
                                               name == '竞争格局与集中度风险'
                                               and (f.get('numeric_context') or {}).get('industrial_agent_concentration') is True
                                               and (f.get('numeric_validation') or {}).get('passed') is True,
                                               name == '技术迭代与替代风险'
                                               and idc_control_agent_observation(f.get('evidence_quote') or '', f.get('source_url')),
                                               name == '商业化与盈利模式风险'
                                               and iresearch_agent_operating_cost(f.get('evidence_quote') or '', f.get('source_url')),
                                               capital_price_priority(f) if name == '资本热度与估值风险' else 0,
                                               name == '资本热度与估值风险'
                                               and bool(skadden_listing_lockup_sample(f.get('evidence_quote') or '', f.get('source_url'))),
                                               name == '资本热度与估值风险'
                                               and bool(skadden_listing_performance(f.get('evidence_quote') or '', f.get('source_url'))),
                                               name == '资本热度与估值风险'
                                               and hkex_specialist_lockup(f.get('evidence_quote') or '', f.get('source_url')),
                                               name == '商业化与盈利模式风险'
                                               and bool(idc_cloud_commercial_phase(f.get('evidence_quote') or '', f.get('source_url'))),
                                               rank(f)),
                                reverse=True)
            for f in candidates:
                eid = f['evidence_id']
                c = f.get('fact_contract') or {}
                ctx = {k: v for k, v in (f.get('numeric_context') or {}).items() if k in {
                    'metric', 'value', 'unit', 'period', 'geography', 'definition', 'is_forecast', 'value_nature', 'comparator'}}
                row = {k: f.get(k) for k in ('evidence_id', 'module', 'claim_type', 'evidence_scope', 'source_url')}
                row.update(fact=risk_fact_text(f), source_title=str(f.get('source_title') or '')[:120],
                           publisher=str(f.get('publisher') or '')[:100],
                           source_document_key=document_keys[eid],
                           fact_contract={k: c[k] for k in ('version', 'tasks', 'source_role', 'quantity_type', 'sample_boundary', 'risk_admitted') if k in c},
                           numeric_context=ctx, numeric_validation={'passed': (f.get('numeric_validation') or {}).get('passed') is True},
                           allowed_numbers=[str(ctx.get('value')) + str(ctx.get('unit'))] if (f.get('numeric_validation') or {}).get('passed') is True else [])
                selected[eid] = f
                rows.append(row)
                if len(json.dumps(package(), ensure_ascii=False)) <= limit:
                    covered.update(metrics[eid])
                    documents.add(document_keys[eid])
                    added = True
                    break
                rows.pop()
                del selected[eid]
            if len(rows) >= 60:
                break
        if not added:
            break
    result = package()
    if len(json.dumps(result, ensure_ascii=False)) > limit:
        raise ValueError('risk_input_budget_too_small_for_dimension_inventory')
    return result


def attach_selection(risk, selection):
    """Explain missing input separately from genuine absence and model abstention."""
    risk.setdefault('validation_diagnostics', {})['input_selection'] = selection
    for row in risk.get('dimensions', []):
        counts = selection.get(row.get('name'), {})
        row['input_selection'] = counts
        if row.get('score') is None and counts.get('selection_status') == 'budget_excluded':
            old = row.get('reason', '')
            row.update(unknown_cause='evidence_budget_excluded', reason='全库有适用候选，但评分预算未保留；先复核选材，暂不评分。')
            risk['unknowns'] = [note for note in risk.get('unknowns', []) if note != row['name'] + '：' + old]
            risk.setdefault('unknowns', []).append(row['name'] + '：' + row['reason'])
    return risk
