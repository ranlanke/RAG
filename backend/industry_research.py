"""Industry-only scope, evidence and scoring contracts shared by its pipeline."""

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from datetime import date
from typing import Any
from urllib.parse import urlsplit, parse_qsl, urlencode

INDUSTRY_POLICY_VERSION = 'industry-scope-v3'
INDUSTRY_RISK_VERSION = 'industry-risk-v37-paired-latest-capital-observations'
INDUSTRY_RISK_DIMENSIONS = (
    '政策与监管风险', '市场增长与需求风险', '竞争格局与集中度风险',
    '商业化与盈利模式风险', '技术迭代与替代风险', '资本热度与估值风险', '数据口径与证据可靠性风险',
)


def split_values(value: Any) -> list[str]:
    values = value if isinstance(value, list) else re.split(r'[、,，;；/\n]+', str(value or ''))
    return list(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))


def normalize_scope(project: Any, normalized: dict, raw: dict) -> dict:
    saved = raw.get('industry_scope') if isinstance(raw.get('industry_scope'), dict) else {}
    assumptions = []
    industry = str(normalized.get('industry') or normalized.get('target_name') or project.target_name).strip()
    if raw.get('industry_segments'):
        segments = split_values(raw['industry_segments'])
    elif 'industry_focus' in raw:
        segments = split_values(raw['industry_focus'])
    else:
        segments = split_values(saved.get('segments'))
    if not segments:
        description = str(normalized.get('special_requirements') or '')
        match = re.search(r'(?:重点看|重点研究|关注赛道)[：:\s]*(.+?)(?:[。；;\n]|$)', description)
        if match:
            segments = split_values(re.sub(r'\s*(?:以及|和|及)\s*', '、', match.group(1)))
            segments = ['AI应用' if item.replace(' ', '').lower() == 'ai应用' else item for item in segments]
    if not segments:
        segments = [industry]
        assumptions.append('未指定细分赛道，按主行业概览；不同赛道的市场规模不直接合计。')
    geography = str(raw.get('geography') or normalized.get('region') or saved.get('geography') or '').strip()
    if not geography:
        geography = '中国大陆'
        assumptions.append('未指定地域，默认中国大陆市场。')
    cutoff = str(raw.get('as_of_date') or saved.get('as_of_date') or '').strip()
    if not cutoff:
        cutoff = date.today().isoformat()
        assumptions.append('未指定数据截止日，以首次规范化时的日期为截点。')
    # Do not accept an invalid or ambiguous month-only reporting date.
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', cutoff):
        raise ValueError('数据截止日必须为 YYYY-MM-DD。')
    date.fromisoformat(cutoff)
    purpose = str(raw.get('research_purpose') or saved.get('purpose') or '').strip()
    if not purpose:
        blob = str(normalized.get('special_requirements') or '') + str(normalized.get('research_type') or '')
        purpose = next((label for words, label in (
            (('投资', '投前', '估值', '融资'), '投资判断'), (('战略', '规划', '布局'), '战略研究'),
            (('尽调', '合规', '风险'), '尽调支持'),
        ) if any(word in blob for word in words)), '日常了解')
        assumptions.append('研究用途由任务描述推断，请在研究边界中核对。')
    include_capital = raw.get('include_capital_markets')
    if include_capital is not None and not isinstance(include_capital, bool):
        raise ValueError('资本市场开关必须为布尔值。')
    capital = ('summary' if include_capital else 'none') if include_capital is not None else saved.get('capital_market')
    if capital == 'full':
        capital = 'summary'  # Preserve capital coverage for reports saved before the two-option intake.
    if capital not in {'none', 'summary'}:
        capital = 'summary' if purpose == '投资判断' else 'none'
        assumptions.append('资本市场范围根据研究用途推断。')
    retained_defaults = {
        '未指定细分赛道': segments == saved.get('segments'),
        '未指定地域': geography == saved.get('geography'),
        '未指定数据截止日': cutoff == saved.get('as_of_date'),
        '研究用途': purpose == saved.get('purpose'),
        '资本市场范围': capital == saved.get('capital_market'),
    }
    assumptions.extend(note for note in saved.get('assumptions', [])
                       if any(note.startswith(prefix) and unchanged for prefix, unchanged in retained_defaults.items()))
    assumptions = list(dict.fromkeys(assumptions))
    return {
        'industry_name': industry, 'segments': segments,
        'excluded_segments': split_values(raw.get('excluded_segments', saved.get('excluded_segments'))),
        'geography': geography, 'as_of_date': cutoff, 'purpose': purpose, 'capital_market': capital,
        'named_companies': split_values(raw['focus_entities']) if 'focus_entities' in raw else split_values(saved.get('named_companies')),
        'scope_confidence': 'medium' if assumptions else 'high', 'assumptions': assumptions,
        'policy_version': INDUSTRY_POLICY_VERSION,
    }


def scope_fingerprint(intake: dict, source_only: bool = False) -> str:
    scope = intake.get('industry_scope') or {}
    payload = {
        'policy_version': INDUSTRY_POLICY_VERSION,
        'target_name': re.sub(r'\s+', '', str(intake.get('target_name') or '')).lower(),
        'scope': {key: scope.get(key) for key in ('industry_name', 'segments', 'excluded_segments', 'geography',
                   'as_of_date', 'purpose', 'capital_market', 'named_companies')},
        'modules': sorted(set(intake.get('focus_modules') or [])),
        'search_queries': sorted(set(intake.get('search_queries') or [])),
        'focus_questions': sorted(set(intake.get('focus_questions') or [])),
        'special_requirements': intake.get('special_requirements') or '',
    }
    for key in ('segments', 'excluded_segments', 'named_companies'):
        payload['scope'][key] = sorted(set(payload['scope'].get(key) or []))
    if not source_only and 'focus_policy_version' in scope:
        payload['focus_policy_version'] = scope['focus_policy_version']
    if source_only:
        payload = {key: payload[key] for key in ('policy_version', 'target_name', 'scope')}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def source_in_current_run(source: Any, fingerprint: str) -> bool:
    meta = source.source_metadata or {}
    # Uploaded and reviewed first-party evidence is rechecked during cleaning.
    if source.source_type in {'upload', 'manual'} or meta.get('stage') in {'initial_upload', 'human_review', 'second_stage'}:
        return True
    return meta.get('industry_scope_fingerprint') == fingerprint


def chapter_scopes(title: str) -> set[str]:
    if '二级市场' in title or '投融资' in title:
        return {'capital_market', 'representative_company', 'industry_level', 'segment_level'}
    if any(word in title for word in ('摘要', '风险', '评估', '投资机会', '竞争', '公司', '企业', '技术路线', '信息来源', '后续')):
        return {'industry_level', 'segment_level', 'representative_company', 'capital_market'}
    return {'industry_level', 'segment_level'}


def active_risk_dimensions(scope: dict | None = None) -> tuple[str, ...]:
    return tuple(name for name in INDUSTRY_RISK_DIMENSIONS
                 if not ((scope or {}).get('capital_market') == 'none' and name == '资本热度与估值风险'))


def unknown_risk(reason: str = '未取得可审计的行业评分，需补充有效证据。', scope: dict | None = None) -> dict:
    from industry_risk import attach_risk_support
    return attach_risk_support({'overall_score': None, 'risk_level': 'unknown',
            'dimensions': [{'name': name, 'score': None, 'level': 'unknown', 'reason': reason,
                            'evidence_ids': [], 'evidence_sources': []} for name in active_risk_dimensions(scope)],
            'key_risks': [], 'unknowns': [reason], 'recommended_followups': ['补充行业统计、监管文件和可比企业披露。']}, [], scope)


def normalize_risk(parsed: Any, facts: list[dict], scope: dict | None = None) -> dict:
    from industry_grounding import agent_platform_migration_constraint, hkex_investor_lockup_periods, hkex_specialist_lockup, idc_cloud_commercial_phase, idc_control_agent_observation, iresearch_agent_operating_cost, skadden_listing_lockup_sample
    result = dict(parsed) if isinstance(parsed, dict) else unknown_risk()
    evidence = {str(f.get('evidence_id')): f for f in facts if f.get('evidence_id')
                and f.get('eligible_for_risk_scoring') is not False and f.get('eligible_for_report') is not False
                and f.get('scope_match') == 'in_scope'}
    supplied_rows = result.get('dimensions')
    supplied = {d.get('name'): d for d in supplied_rows if isinstance(d, dict)} if isinstance(supplied_rows, list) else {}
    dimensions = []
    unknowns = list(result.get('unknowns') or [])
    if (scope or {}).get('capital_market') == 'none':
        capital_words = ('资本热度', '估值', '投融资', '二级市场', '融资数据库')
        unknowns = [note for note in unknowns if not any(word in str(note) for word in capital_words)]
        result['recommended_followups'] = [note for note in result.get('recommended_followups', [])
                                           if not any(word in str(note) for word in capital_words)]
    for name in active_risk_dimensions(scope):
        row = dict(supplied.get(name) or {})
        supplied_ids = row.get('evidence_ids') if isinstance(row.get('evidence_ids'), list) else []
        ids = list(dict.fromkeys(eid for eid in supplied_ids if isinstance(eid, str) and eid in evidence))
        # One company's condition is a sample, never proof of an industry-wide score.
        ids = [eid for eid in ids if evidence[eid].get('evidence_scope') in {'industry_level', 'segment_level', 'capital_market'}]
        score = row.get('score')
        ids = [eid for eid in ids if risk_fact_applicable(evidence[eid], name)]
        reason_ids = set(re.findall(EVIDENCE_ID_PATTERN, str(row.get('reason') or ''), re.I))
        invalid_reason_ids = reason_ids - set(ids)
        numeric_cards = {eid: {'validation': evidence[eid].get('numeric_validation') or {},
                               'context': evidence[eid].get('numeric_context') or {}} for eid in ids}
        unverified_numbers = [n for n in numeric_mentions(str(row.get('reason') or ''))
                              if not any(numeric_supported(n, eid, numeric_cards) for eid in ids)]
        reason = str(row.get('reason') or '')
        cited = [evidence[eid] for eid in ids]
        semantic_issues = claim_semantic_issues(reason, cited)
        clauses = re.split(r'[。；;]', reason)
        if name == '资本热度与估值风险':
            periods = [row for f in cited for row in hkex_investor_lockup_periods(f.get('evidence_quote') or '', f.get('source_url'))
                       if (f.get('numeric_validation') or {}).get('passed') is True
                       and all((f.get('numeric_context') or {}).get(k) == v for k, v in row.items())]
            for clause in clauses:
                for duration in re.finditer(r'(?<![\d.])([0-9]+)\s*[个個]月', clause):
                    stages = re.findall(r'已商业化|未商业化', clause[:duration.start()])
                    if periods and (not stages or not any(row['value'] == duration[1] and stages[-1] in row['definition']
                                                          for row in periods)):
                        unverified_numbers.append(duration[1] + '个月')
        if (name == '政策与监管风险' and re.search(r'未完成适配验证.{0,30}整改|未完成适配验证.{0,30}下架', reason)
                and not re.search(r'在架|已上架|已分发', reason)
                and any('在架智能体适配验证情况巡查' in f.get('fact_contract', {}).get('statement', '')
                        for f in cited)):
            semantic_issues.append({'code': 'app_store_rule_scope_missing',
                'message': '整改和下架条款针对应用分发平台的在架智能体，保留在架与未完成适配验证条件',
                'evidence_ids': ids})
        if (name == '技术迭代与替代风险' and cited
                and all(idc_control_agent_observation(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)
                and re.search(r'(?:导致|制约|限制|阻碍|造成|压低|拖累|推迟|因此|使得|影响)[^。！？]{0,55}(?:商业形态|投资回报|商业(?:化)?落地)', reason)):
            semantic_issues.append({'code': 'engineering_gap_commercial_causality_unsupported',
                'message': 'IDC列出工程与商业能力的并列短板，缺少工程短板导致商业落地、产品形态或投资回报受损的因果证据',
                'evidence_ids': ids})
        if (name == '政策与监管风险' and any(f.get('fact_contract', {}).get('observed_policy_action') for f in cited)
                and any(re.search(r'(?:证实|证明|反映|表明|意味着|导致).{0,20}合规成本', clause)
                        and not re.search(r'无法|不能|不足以|仍需核实|待核实', clause) for clause in clauses)
                and not any('合规成本' in (f.get('fact_contract') or {}).get('statement', '') for f in cited)):
            semantic_issues.append({'code': 'enforcement_count_cost_inference_unsupported',
                'message': '处置数量能说明该行动的实际执行，需成本证据才能据此判断合规成本压力', 'evidence_ids': ids})
        if (name == '资本热度与估值风险' and cited
                and all(hkex_specialist_lockup(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)
                and (not re.search(r'特专科技(?:公司|上市)|18C|十八C', reason)
                     or not re.search(r'列明|特定|指明|指定|所列|关键人士', reason)
                     or re.search(r'全行业|机构普遍|估值承压|二级市场流动性下降', reason))):
            semantic_issues.append({'code': 'listing_lockup_scope_overstated',
                'message': '上市禁售限于特专科技上市路径规定的持有人及股份，不能外推行业流动性或估值',
                'evidence_ids': ids})
        if (name == '资本热度与估值风险' and type(score) in {int, float} and 0 <= score < 40 and cited
                and all(hkex_specialist_lockup(f.get('evidence_quote') or '', f.get('source_url')) or
                        skadden_listing_lockup_sample(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)):
            semantic_issues.append({'code': 'listing_lockup_low_risk_unsubstantiated',
                'message': '禁售条款或受限股本统计只能说明退出约束，缺少影响有限及可采取的应对措施证据',
                'evidence_ids': ids})
        if (name == '资本热度与估值风险'
                and any(skadden_listing_lockup_sample(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)
                and (not all(term in reason for term in ('特专科技', '文远知行', '星环科技'))
                     or not re.search(r'剔除|排除|不含|除外|不包括', reason)
                     or re.search(r'智能体行业平均|全港股市场|全行业流动性|仅由.{0,10}规则', reason))):
            semantic_issues.append({'code': 'listing_lockup_scope_overstated',
                'message': '禁售股本比例只对应报告的港股特专科技上市样本，并剔除文远知行及星环科技',
                'evidence_ids': ids})
        if (name == '资本热度与估值风险'
                and any((f.get('numeric_context') or {}).get('skadden_listing_performance') for f in cited)
                and (not all(term in reason for term in ('18C', '上半年', '发行价'))
                     or not re.search(r'9月30日|09-30', reason)
                     or re.search(r'全行业|智能体行业总体|禁售(?:导致|造成|推高|压低)', reason))):
            semantic_issues.append({'code': 'listing_performance_scope_overstated',
                'message': '发行价变化仅用于所引港股第18C章上市样本，须保留批次及观察日；不能归因于禁售或扩展到全行业',
                'evidence_ids': ids})
        if (name == '资本热度与估值风险' and isinstance(score, (int, float)) and score < 40 and cited
                and all((f.get('numeric_context') or {}).get('skadden_listing_performance') for f in cited)):
            semantic_issues.append({'code': 'listing_performance_low_risk_unsubstantiated',
                'message': '样本股价分化只反映所列观察时点；低风险需另有影响受限和应对机制的证据',
                'evidence_ids': ids})
        cash_rule = [f for f in cited if (f.get('numeric_context') or {}).get('hkex_cash_placing_discount_limit')]
        if name == '资本热度与估值风险' and cash_rule:
            if (not all(term in reason for term in ('一般性授权', '折让', '基准'))
                    or not re.search(r'港交所|香港联交所|港股主板', reason)
                    or not re.search(r'现金配售|现金公开发售|现金发行', reason)
                    or not re.search(r'救助|特殊情况|例外', reason)
                    or re.search(r'全部融资|禁止融资|所有港股融资|普遍融资失败|全行业', reason)):
                semantic_issues.append({'code': 'listing_performance_scope_overstated',
                    'message': '港交所折让限制只约束主板一般性授权现金配售或公开发售，须保留规则基准及例外，不能推断融资失败。',
                    'evidence_ids': ids})
            if type(score) in {int, float} and len(cash_rule) == len(cited) and (score < 40 or score >= 70):
                semantic_issues.append({'code': 'listing_performance_severity_unsubstantiated',
                    'message': '一般性授权现金发行存在可适用的条件性约束，单条规则不能证明实际影响轻微或发生广泛重大融资损害。',
                    'evidence_ids': ids})
        fixed_cohort = [f for f in cited if (f.get('numeric_context') or {}).get('hkex_fixed_cohort_price_summary')]
        if name == '资本热度与估值风险' and fixed_cohort:
            observed_days = {(f.get('numeric_context') or {}).get('period', '') for f in fixed_cohort}
            required_days = {period.partition('年')[2] for period in observed_days if not period.startswith('截至')}
            weekly = any((f.get('numeric_context') or {}).get('hkex_cohort_weekly_observation') for f in fixed_cohort)
            if (not all(term in reason for term in ('18C', '发行价'))
                    or not re.search(r'3月底|三月底', reason)
                    or not all(day in reason for day in required_days)
                    or (weekly and not (re.search(r'(?:六|6)个周五', reason) and '拆股调整' in reason))
                    or re.search(r'全行业|智能体行业总体|(?:持续|连续)(?:破发|低于)|每(?:个)?(?:交易日|工作日)|禁售(?:导致|造成|推高|压低)|已实现亏损', reason)):
                semantic_issues.append({'code': 'listing_performance_scope_overstated',
                    'message': '复算只用于港交所3月底第18C章名册及已列观察日；按周五抽样须标明六个周五和拆股调整口径，不证明期间每日破发、已实现损益或全行业风险',
                    'evidence_ids': ids})
            single_day_counts = [f for f in fixed_cohort
                                 if (f.get('numeric_context') or {}).get('metric') == '低于拆股调整后发行价的公司数']
            if weekly and len(single_day_counts) == 1 and re.search(
                    r'增至|升至|上涨至|减至|降至|回落至|增加了|减少了', reason):
                semantic_issues.append({'code': 'listing_performance_scope_overstated',
                    'message': '六个周五均低于发行价的公司交集数量与单日低于发行价的公司数不是同一统计量，须分开描述，不能写成从前者增至或降至后者。',
                    'evidence_ids': ids})
            if type(score) in {int, float} and len(fixed_cohort) == len(cited) and (score < 40 or score >= 70):
                semantic_issues.append({'code': 'listing_performance_severity_unsubstantiated',
                    'message': '公开收市价可说明所列名册和观察日的价格压力；仅据此不足以证明影响有限且有应对机制，或较广泛或持续的重大损害',
                    'evidence_ids': ids})
        if (name == '竞争格局与集中度风险' and cited
                and all(re.search(r'份额|集中度|CR[1-9]', str((f.get('numeric_context') or {}).get('metric') or ''), re.I)
                        for f in cited)
                and ((re.search(r'仅反映.{0,32}结构', reason)
                      and re.search(r'(?:未体现|无法说明|不能推断|尚无).{0,28}(?:竞争压力|进入壁垒|替代竞争)', reason))
                     or (re.search(r'(?:反映|显示).{0,48}收入结构(?:相对|较为|一定程度上)集中', reason)
                         and not re.search(r'(?:高于|低于|相比|相较|对照)', reason)))):
            semantic_issues.append({'code': 'market_structure_severity_unsubstantiated',
                'message': '理由只说明所列分母内的收入结构，需适用证据解释与竞争风险的对应关系', 'evidence_ids': ids})
        if (name == '商业化与盈利模式风险' and cited
                and all(iresearch_agent_operating_cost(f.get('evidence_quote') or '', f.get('source_url')) or
                        idc_cloud_commercial_phase(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)
                and re.search(r'(?:影响|导致|表明|挤压|压低|存在|形成|缺乏)[^。！？]{0,27}(?:盈利闭环|现金流压力|续费下降|毛利恶化)'
                              r'|(?:未|没有|无法)形成(?:独立|商业|变现)?闭环'
                              r'|(?:盈利|商业|变现)闭环(?:仍|尚)?(?:不稳固|不稳定|未形成)', reason)):
            semantic_issues.append({'code': 'commercial_cost_to_profit_inference_unsupported',
                'message': '使用方运营成本或平台获客方式未直接证实供应商盈利、现金流或续费结果', 'evidence_ids': ids})
        if (name == '商业化与盈利模式风险' and '用量失控' in reason
                and any(iresearch_agent_operating_cost(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)
                and not any('用量失控' in (f.get('evidence_quote') or '') for f in cited)):
            semantic_issues.append({'code': 'commercial_usage_observation_not_cited',
                'message': '使用方持续消耗和用量失控是两项观察，评分理由须引用实际记录用量失控的材料',
                'evidence_ids': ids})
        if (name == '商业化与盈利模式风险' and cited
                and all(idc_cloud_commercial_phase(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)
                and re.search(r'商业模式.{0,8}(?:仍在演进|处于起步|逐步形成)', reason)):
            semantic_issues.append({'code': 'billing_transition_severity_unsubstantiated',
                'message': '历史获客及开始计费只能说明所列细分市场当时的商业阶段，风险评分仍需对应的影响证据',
                'evidence_ids': ids})
        if (name == '技术迭代与替代风险' and cited
                and all(agent_platform_migration_constraint(f.get('evidence_quote') or '', f.get('source_url')) for f in cited)
                and re.search(r'主流云平台|行业普遍|同业普遍'
                              r'|(?:存在|增加|抬升|推高|带来|产生|形成)[^。！？]{0,22}(?:适配|迁移|切换)成本', reason)):
            semantic_issues.append({'code': 'platform_migration_scope_overstated',
                'message': '具名迁移指引支持相应路径的必做工作，未证实实际成本或全行业切换压力',
                'evidence_ids': ids})
        if (not ids or len(ids) > 3 or invalid_reason_ids or unverified_numbers or semantic_issues
                or isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100):
            candidates = [eid for eid, fact in evidence.items() if risk_fact_applicable(fact, name)]
            prior_diagnostic = row.get('validation_diagnostic') if score is None and row.get('unknown_cause') else None
            prior_diagnostic = dict(prior_diagnostic) if isinstance(prior_diagnostic, dict) else None
            cause = ('no_applicable_evidence' if not candidates else 'model_abstained' if score is None and row.get('level') == 'unknown'
                     else 'missing_model_citations' if not supplied_ids
                     else 'invalid_citations' if not ids else 'too_many_risk_citations' if len(ids) > 3
                     else 'invalid_reason_citations' if invalid_reason_ids
                     else 'unverified_reason_numbers' if unverified_numbers
                     else semantic_issues[0]['code'] if semantic_issues else 'invalid_score')
            if candidates and prior_diagnostic:
                # An already rejected score is not a new model abstention.
                # Keep the original attempt for audit, without restoring its
                # score or passing the rejected reason to report writers.
                cause = ('reassessment_required' if row['unknown_cause'] == 'no_applicable_evidence'
                         else row['unknown_cause'])
            audit = prior_diagnostic or {'original_reason': str(supplied.get(name, {}).get('reason') or '')[:3000],
                       'original_score': score, 'rejection_cause': cause, 'supplied_evidence_ids': list(supplied_ids)[:30],
                       'admissible_evidence_ids': ids, 'invalid_reason_evidence_ids': sorted(invalid_reason_ids),
                       'unverified_numbers': list(dict.fromkeys(unverified_numbers)), 'semantic_issues': semantic_issues}
            if prior_diagnostic:
                audit.setdefault('rejection_cause', row['unknown_cause'])
                audit['admissible_evidence_ids'] = [eid for eid in audit.get('supplied_evidence_ids', [])
                    if isinstance(eid, str) and eid in evidence and risk_fact_applicable(evidence[eid], name)]
            explanations = {'no_applicable_evidence':'本次评分证据包没有适用的行业事实',
                'evidence_budget_excluded':'全库有适用候选，但评分预算未保留，需先复核选材',
                'too_many_risk_citations':'评分引用超过三条，需确定直接支持理由的证据',
                'missing_model_citations':'模型未提供评分证据编号', 'invalid_citations':'评分引用没有适用的行业事实',
                'invalid_reason_citations':'评分理由引用了未授权或不适用的编号',
                'unverified_reason_numbers':'评分理由含未通过对应指标校验的数值', 'invalid_score':'模型评分值不符合0至100的风险分格式',
                'model_abstained':'现有证据不足以确定风险程度',
                'claim_support_pending':'评分理由尚待独立复核',
                'claim_support_rejected':'评分理由未通过结论支持复核，需核对适用范围和推理缺口',
                'different_definitions_as_conflict':'统计定义不同，需取得同口径资料才能判断实际增长与需求',
                'reassessment_required':'适用资料发生变化，需重新评估，不能自动恢复原分值',
                'forecast_presented_as_actual':'评分理由未保留对应数值的预测属性',
                'source_corroboration_overstated':'评分引用未满足独立原始来源要求，不能据此认定相互印证'}
            explanation = explanations.get(cause, next((i['message'] for i in semantic_issues if i['code'] == cause), '评分证据不符合适用边界'))
            row = {'name': name, 'score': None, 'level': 'unknown', 'reason': explanation.rstrip('，。；; ') + '，暂不评分。',
                   'evidence_ids': [], 'evidence_sources': [], 'unknown_cause': cause,
                   'candidate_evidence_count': len(candidates),
                   'validation_diagnostic': audit}
            unknowns.append(name + '：' + row['reason'])
        else:
            row.update(name=name, evidence_ids=ids, level=risk_level(score),
                       evidence_sources=[evidence[eid].get('source_url', '') for eid in ids])
        dimensions.append(row)
    result['dimensions'] = dimensions
    scores = [d['score'] for d in dimensions if d['score'] is not None]
    # A partial score must not suggest that missing dimensions were checked.
    result['overall_score'] = round(sum(scores) / len(scores), 1) if len(scores) == len(dimensions) else None
    result['risk_level'] = risk_level(result['overall_score']) if result['overall_score'] is not None else 'unknown'
    result['unknowns'] = list(dict.fromkeys(unknowns))
    result['applicable_dimensions'] = list(active_risk_dimensions(scope))
    result['assessed_dimension_count'] = len(scores)
    from industry_risk import attach_risk_support
    return attach_risk_support(result, facts, scope)


RISK_MODULES = {
    '政策与监管风险': {'政策与监管'}, '市场增长与需求风险': {'市场规模与增长'},
    '竞争格局与集中度风险': {'竞争格局与代表企业'}, '商业化与盈利模式风险': {'商业模式与盈利逻辑'},
    '技术迭代与替代风险': {'技术路线对比', '技术演进与平台生态'},
    '资本热度与估值风险': {'投融资与资本市场'},
}


def risk_fact_applicable(fact: dict, name: str) -> bool:
    from industry_grounding import sample_boundary
    from industry_fact_contracts import risk_admitted
    if not risk_admitted(fact, name):
        return False
    if sample_boundary(fact):
        return False
    if (fact.get('eligible_for_risk_scoring') is False or fact.get('eligible_for_report') is False
            or fact.get('scope_match') != 'in_scope'
            or fact.get('evidence_scope') not in {'industry_level', 'segment_level', 'capital_market'}):
        return False
    if name in RISK_MODULES and fact.get('module') not in RISK_MODULES[name]:
        return False
    if name == '竞争格局与集中度风险':
        return bool(re.search(r'竞争|市场份额|市占率|集中度|CR\d|HHI|垄断|进入壁垒|头部|寡头',
                              str((fact.get('fact_contract') or {}).get('statement') or fact.get('fact') or ''), re.I))
    return True


def risk_fact_text(fact: dict) -> str:
    """A single verified numeric context cannot authorize other numbers in its quote."""
    if contract := fact.get('fact_contract'):
        statement = contract.get('statement') or ''
        if (contract.get('source_role') == 'policy_primary'
                and '在架智能体适配验证情况巡查' in statement
                and '对未完成适配验证的智能体应采取限期整改、下架处置' in statement):
            # Preserve the population carried over from the preceding clause.
            return statement.replace('对未完成适配验证的智能体', '对未完成适配验证的在架智能体', 1)
        return statement or '该信息点未通过陈述准入，保留审计，不用于结论。'
    context = fact.get('numeric_context') or {}
    if (fact.get('numeric_validation') or {}).get('passed') is True:
        return (f'{"预测/目标值：" if context.get("is_forecast") else "来源报告值："}{context.get("period", "")} {context.get("geography", "")} '
                f'{context.get("metric", "")}：{context.get("value", "")}{context.get("unit", "")}；'
                f'口径：{context.get("definition", "")}。')
    from industry_grounding import complete_excerpt
    if fact.get('claim_type') == 'source_excerpt':
        # Only the located quote authorizes writing; the rest is audit material.
        return complete_excerpt(fact.get('evidence_quote') or fact.get('fact')) or '来源摘录未形成完整句子，需核对原文。'
    return str(fact.get('fact') or '')


def risk_repair_package(payload: dict, normalized: dict, limit: int = 18000) -> dict:
    """Repair only rejected scores with retained candidates, using complete JSON."""
    eligible = {'missing_model_citations', 'invalid_citations', 'invalid_reason_citations',
                'unverified_reason_numbers', 'invalid_score', 'forecast_presented_as_actual', 'source_corroboration_overstated',
                'growth_rate_kind_conflict', 'growth_benchmark_missing', 'market_adoption_growth_inference_unsupported',
                'business_screening_rule_unsupported',
                'allocation_inference_unsupported', 'integration_inference_unsupported', 'commercial_certainty_unsupported',
                'statistic_asof_rebased', 'rate_unit_conflict', 'publisher_attribution_unsupported', 'roadmap_as_current_state',
                'absence_as_low_risk', 'numeric_corroboration_not_comparable', 'growth_trend_not_comparable',
                'evidence_gap_as_business_risk', 'internal_diagnostic_as_evidence', 'ranking_source_missing',
                'claim_support_rejected', 'too_many_risk_citations', 'entry_barrier_inference_unsupported',
                'enforcement_count_cost_inference_unsupported', 'mixed_product_enforcement_scope',
                'local_enforcement_generalized', 'market_structure_severity_unsubstantiated',
                'app_store_rule_scope_missing', 'engineering_gap_commercial_causality_unsupported',
                'listing_lockup_scope_overstated', 'listing_lockup_low_risk_unsubstantiated',
                'listing_performance_scope_overstated', 'listing_performance_low_risk_unsubstantiated',
                'listing_performance_severity_unsubstantiated',
                'commercial_cost_to_profit_inference_unsupported', 'commercial_usage_observation_not_cited',
                'billing_transition_severity_unsubstantiated', 'platform_migration_scope_overstated'}
    requests = []
    mapping = dict(payload.get('dimension_evidence_ids') or {})
    for row in normalized.get('dimensions', []):
        diagnostic = row.get('validation_diagnostic') or {}
        # A deliberate model abstention is not an invitation to manufacture a score.
        if (row.get('unknown_cause') not in eligible or diagnostic.get('original_score') is None
                or not mapping.get(row.get('name'))):
            continue
        request = {'name': row['name'], 'previous_score': diagnostic['original_score'],
            'previous_reason': str(diagnostic.get('original_reason') or '')[:500],
            'failure': row['unknown_cause'],
            'semantic_issues': diagnostic.get('semantic_issues', [])[:5],
            'unverified_numbers': [str(n)[:80] for n in diagnostic.get('unverified_numbers', [])[:10]],
            'invalid_reason_evidence_ids': [str(e)[:64] for e in diagnostic.get('invalid_reason_evidence_ids', [])[:12]]}
        if row['unknown_cause'] == 'claim_support_rejected':
            support = diagnostic.get('support_review') or {}
            request['support_review'] = {k:str(support[k])[:500] for k in
                ('status', 'reason', 'answer_quality_reason', 'diagnostic_code') if k in support}
        if (row['name'] == '政策与监管风险' and (
                row['unknown_cause'] == 'mixed_product_enforcement_scope'
                or re.search(r'全国|全行业|行业整体', request.get('support_review', {}).get('reason', '')))):
            # Keep the cited obligation and its stated consequence separate from enforcement totals.
            binding_rules = [f['evidence_id'] for f in payload.get('facts', [])
                             if f.get('evidence_id') in mapping[row['name']]
                             and f.get('evidence_id') in diagnostic.get('admissible_evidence_ids', [])
                             and f.get('module') == '政策与监管'
                             and (f.get('fact_contract') or {}).get('source_role') == 'policy_primary'
                             and re.search(r'未完成适配验证.{0,25}限期整改.{0,8}下架', f.get('fact') or '')]
            if binding_rules:
                mapping[row['name']] = binding_rules
        if (row['name'] == '竞争格局与集中度风险'
                and re.search(r'口径不同|分母不同|不同市场|细分领域|不能直接证明.{0,6}子市场',
                              request.get('support_review', {}).get('reason', ''))):
            from industry_grounding import IDC_AGENT_PLATFORM_SHARE
            platform_factors = [
                f['evidence_id'] for f in payload.get('facts', [])
                if f['evidence_id'] in mapping[row['name']]
                and f['evidence_id'] in diagnostic.get('admissible_evidence_ids', [])
                and f.get('source_url') == IDC_AGENT_PLATFORM_SHARE
                and '公有云市场的头部集中度更高' in (f.get('fact') or '')
            ]
            if platform_factors:
                mapping[row['name']] = platform_factors
        if row['unknown_cause'] == 'commercial_cost_to_profit_inference_unsupported':
            from industry_grounding import iresearch_agent_operating_cost

            operating_costs = [f['evidence_id'] for f in payload.get('facts', [])
                               if f.get('evidence_id') in mapping[row['name']]
                               and iresearch_agent_operating_cost(f.get('fact') or '', f.get('source_url'))]
            if set(operating_costs) & set(diagnostic.get('admissible_evidence_ids', [])):
                mapping[row['name']] = operating_costs
        if row['unknown_cause'] == 'platform_migration_scope_overstated':
            cited = set(diagnostic.get('admissible_evidence_ids', []))
            migration_evidence = [eid for eid in mapping[row['name']] if eid in cited]
            if migration_evidence:
                mapping[row['name']] = migration_evidence
        requests.append(request)
    result = {'dimensions_to_repair': requests, 'facts': [], 'dimension_evidence_ids': {}}
    while len(json.dumps(result, ensure_ascii=False)) > limit and requests:
        requests.pop()
    groups = [[f for f in payload.get('facts', []) if f.get('evidence_id') in mapping.get(r['name'], [])] for r in requests]
    ordered, seen = [], set()
    for index in range(max((len(g) for g in groups), default=0)):
        for group in groups:
            if index < len(group) and group[index]['evidence_id'] not in seen:
                original = group[index]
                seen.add(original['evidence_id'])
                ordered.append({key: original.get(key) for key in ('evidence_id', 'fact', 'module', 'source_url',
                    'numeric_context', 'numeric_validation', 'allowed_numbers', 'source_document_key',
                    'source_title', 'publisher', 'claim_type', 'evidence_scope', 'fact_contract')})
    for fact in ordered:
        result['facts'].append(fact)
        retained = {f['evidence_id'] for f in result['facts']}
        result['dimension_evidence_ids'] = {r['name']: [eid for eid in mapping[r['name']] if eid in retained] for r in requests}
        if len(json.dumps(result, ensure_ascii=False)) > limit:
            result['facts'].pop()
            break
    retained = {f['evidence_id'] for f in result['facts']}
    result['dimension_evidence_ids'] = {r['name']: [eid for eid in mapping[r['name']] if eid in retained] for r in requests}
    result['dimensions_to_repair'] = [r for r in requests if result['dimension_evidence_ids'].get(r['name'])]
    return result


def risk_level(score: float) -> str:
    return 'low' if score < 40 else 'medium' if score < 70 else 'high' if score < 85 else 'critical'


def delivery_review_reasons(scope: dict, risk: dict, degradations: list) -> list[dict]:
    """Writing and assessment completion are separate from citation integrity."""
    disabled = ({8, 9} if scope.get('capital_market') == 'none' else set()) | ({12} if not scope.get('named_companies') else set())
    reasons = []
    for note in degradations:
        if not isinstance(note, dict) or note.get('review_type') == 'accepted_research_limits':
            continue
        chapter = note.get('chapter')
        if isinstance(chapter, str) and chapter.isdigit():
            chapter = int(chapter)
        if chapter in disabled or (chapter is not None and chapter not in range(1, 15)):
            continue
        message = str(note.get('message') or '').strip()
        if message:
            code=('chapter_analysis_pending_review' if note.get('review_type')=='statement_synthesis_review' else
                  'chapter_generation_degraded' if chapter is not None else 'report_generation_degraded')
            reasons.append({'code': code,
                            'chapter': chapter, 'message': message})
    dimensions = {d.get('name'): d for d in (risk.get('dimensions') or []) if isinstance(d, dict)}
    for name in active_risk_dimensions(scope):
        row = dimensions.get(name) or {}
        score = row.get('score')
        assessed = (isinstance(score, (float, int)) and not isinstance(score, bool) and 0 <= score <= 100
                    and row.get('level') in {'low', 'medium', 'high', 'critical'} and bool(row.get('evidence_ids')))
        if not assessed:
            reason = str(row.get('reason') or '未取得有效的评分结果。').strip()
            reasons.append({'code': 'risk_assessment_incomplete', 'chapter': 14, 'dimension': name,
                            'unknown_cause': row.get('unknown_cause') or 'assessment_unavailable',
                            'message': f'{name}尚未完成有效评估：{reason}'})
        elif 'claim_support_review' in row and (row.get('claim_support_review') or {}).get('status') != 'supported':
            reasons.append({'code': 'risk_claim_support_pending', 'chapter': 14, 'dimension': name,
                            'message': f'{name}已有模型初评，但判断支持关系尚未通过复核；保留初评分，不作为已确认结论。'})
    distinct = {}
    for reason in reasons:
        key = (reason['code'], reason.get('chapter'), reason.get('dimension'), reason['message'])
        distinct.setdefault(key, reason)
    return list(distinct.values())


CHAPTER_MODULES = {
    '行业基础定义与产业链全景': ('行业定义与边界', '细分赛道与产业链'),
    '政策环境分析与近期政策摘录': ('政策与监管',),
    '市场规模与增长预测': ('市场规模与增长',),
    '行业热度形成': ('市场规模与增长', '政策与监管', '投融资与资本市场'),
    '竞争格局': ('竞争格局与代表企业', '细分赛道与产业链'),
    '技术路线对比': ('技术路线对比', '技术演进与平台生态'),
    '行业投融资全景': ('投融资与资本市场',),
    '二级市场情绪': ('投融资与资本市场',),
    '投资机会': ('市场规模与增长', '竞争格局与代表企业', '商业模式与盈利逻辑'),
    '前景展望': ('市场规模与增长', '技术演进与平台生态', '政策与监管'),
    '行业核心公司主体全面尽调': ('核心企业尽调',),
    '风险核查': ('行业风险与不确定性', '政策与监管'),
}


def select_chapter_evidence(payload: dict, title: str, requirements: list[str], excluded_urls=None, *, max_facts: int = 12,
                            deduplicate_statements: bool = False) -> dict:
    from industry_analysis import dated_issuer_launch, private_round_disclosure, regulatory_trigger
    from industry_fact_contracts import CHAIN_BOTTLENECK, CHAIN_FUNCTIONS, CHAIN_RELATION, COMBINED_FINANCING_ROUNDS, FUNCTIONAL_CHAIN, chapter_admitted, company_chain_role, procurement_award
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE
    chapter_index = next((i for i, (t, _) in enumerate(INDUSTRY_REPORT_OUTLINE, 1) if t == title), 0)
    scopes = chapter_scopes(title)
    expected = CHAPTER_MODULES.get(title, ())
    candidates = []
    excluded = {str(url).rstrip('/') for url in excluded_urls or []}
    for original in payload.get('facts') or []:
        if not isinstance(original, dict):
            continue
        fact = dict(original)
        if not chapter_admitted(fact, chapter_index):
            continue
        if fact.get('eligible_for_report') is False or fact.get('scope_match') != 'in_scope':
            continue
        contract = fact.get('fact_contract') or {}
        chain_sample = (chapter_index == 2 and fact.get('evidence_scope') == 'representative_company'
                        and bool(contract.get('sample_boundary'))
                        and bool(company_chain_role(fact) or re.search(CHAIN_RELATION, contract.get('statement') or '')
                                 or (fact.get('numeric_context') or {}).get('issuer_product_margin')
                                 and fact.get('numeric_validation', {}).get('passed')))
        attention_sample = (chapter_index == 5 and (fact.get('numeric_context') or {}).get('metric') == '访问量'
                            and bool(contract.get('sample_boundary')) and fact.get('numeric_validation', {}).get('passed'))
        launch_sample = (chapter_index == 5 and fact.get('evidence_scope') == 'representative_company'
                         and bool(contract.get('sample_boundary')) and bool(dated_issuer_launch(fact)))
        market_share_sample = (chapter_index == 6 and (fact.get('numeric_context') or {}).get('attributed_market_share')
                               and fact.get('numeric_validation', {}).get('passed'))
        market_survey = (chapter_index == 4 and any((fact.get('numeric_context') or {}).get(key)
                         for key in ('agent_roi_survey', 'cio_deployment_survey'))
                         and fact.get('numeric_validation', {}).get('passed'))
        implementation_sample = (chapter_index == 4 and fact.get('publisher') == 'IDC'
                                 and '业务定义和测试样例，并完整参与了结果验证' in (fact.get('evidence_quote') or ''))
        if ((fact.get('evidence_scope') not in scopes and not (
                chain_sample or attention_sample or launch_sample or market_share_sample or market_survey or implementation_sample))
                or str(fact.get('source_url') or '').rstrip('/') in excluded):
            continue
        if chain_sample or attention_sample or launch_sample:
            fact['eligible_for_risk_scoring'] = False
        if title == '行业核心公司主体全面尽调' and fact.get('company_role') != 'requested_due_diligence':
            continue
        from industry_grounding import passage_tasks
        tasks = passage_tasks(fact)
        blob = ' '.join(str(fact.get(k) or '') for k in ('fact', 'source_title', 'module'))
        module_match = fact.get('module') in expected
        keywords = [word for item in requirements for word in re.split(r'[/｜、，\s]+', item) if len(word) >= 2]
        hits = sum(word in blob for word in keywords)
        derived = title in {'摘要', '行业判断与综合评估', '综合评估', '信息来源', '后续研究点'}
        task_match = bool(tasks & ({'产业链分层'} if '产业链' in title else
                                  {'技术测试条件', '技术性能', '技术成本'} if title == '技术路线对比' else set()))
        task_match |= (
            chain_sample or attention_sample or launch_sample
            or (chapter_index == 2 and (
                '智能体是具备自主感知' in (fact.get('evidence_quote') or '')
                or bool((fact.get('numeric_context') or {}).get('chain_layer'))))
            or (chapter_index == 2 and bool(re.search(f'{FUNCTIONAL_CHAIN}|{CHAIN_FUNCTIONS}|{CHAIN_BOTTLENECK}', contract.get('statement') or '')))
            or (chapter_index == 3 and (contract.get('source_role') == 'policy_primary' or contract.get('observed_policy_action')))
            or (chapter_index == 5 and procurement_award(fact))
            or (chapter_index == 11 and (
                (fact.get('numeric_context') or {}).get('service_adoption_forecast')
                or '互联网智能体可信登记工作以标准测试为前置' in (fact.get('evidence_quote') or '')))
            or (chapter_index == 13 and 'risk' in contract.get('tasks', ())
                and bool(re.search(r'运行规模.{0,35}任务复杂度.{0,60}成本压力', str(fact.get('evidence_quote') or ''))))
        )
        if not module_match and not hits and not derived and not task_match:
            continue
        # Structured facts must not lose to source excerpts merely because the
        # excerpt inherits a publisher score while the cleaner omits it.
        structured = fact.get('claim_type') != 'source_excerpt'
        verified_numeric = fact.get('numeric_validation', {}).get('passed') is True
        candidates.append((int(task_match), int(module_match), int(structured), int(verified_numeric), hits,
                           float(fact.get('quality_score') or fact.get('confidence') or 0), fact))
    candidates.sort(key=lambda row: row[:-1], reverse=True)
    focused = []
    seen = set()
    # A source may support different facts/chapters. Repeated identical facts may not.
    for *_, fact in candidates:
        key = fact.get('evidence_id') or (fact.get('source_url'), fact.get('fact'))
        if key in seen:
            continue
        seen.add(key)
        focused.append(fact)
    duplicate_groups = {}
    if deduplicate_statements:
        unique, representatives = [], {}
        for fact in focused:
            contract = fact.get('fact_contract') or {}
            if not contract.get('statement'):
                unique.append(fact)
                continue
            key = json.dumps({'statement': re.sub(r'\s+', '', contract['statement']),
                'source_role': contract.get('source_role'), 'material_kind': contract.get('material_kind'),
                'sample_boundary': contract.get('sample_boundary'), 'evidence_scope': fact.get('evidence_scope'),
                'industry_name': fact.get('industry_name'), 'segment_name': fact.get('segment_name'),
                'numeric_context': fact.get('numeric_context'), 'comparator': contract.get('comparator'),
                'policy_document': [source_document_key(fact.get('source_url', '')),
                    ((fact.get('provenance') or {}).get('locator') or {}).get('body_sha256')]
                    if contract.get('source_role') == 'policy_primary' else ''}, sort_keys=True, ensure_ascii=False)
            if key in representatives:
                position = representatives[key]
                first = unique[position]
                first_id, duplicate_id = first['evidence_id'], fact['evidence_id']
                if (chapter_index == 4 and fact.get('publisher') and not first.get('publisher')
                        and fact.get('numeric_validation', {}).get('passed') is True):
                    unique[position] = fact
                    duplicate_groups[duplicate_id] = [first_id, *duplicate_groups.pop(first_id, [])]
                else:
                    duplicate_groups.setdefault(first_id, []).append(duplicate_id)
                continue
            representatives[key] = len(unique)
            unique.append(fact)
        focused = unique
    try:
        from .industry_evidence import diverse_evidence
    except ImportError:
        from industry_evidence import diverse_evidence
    # Reserve a card per chapter task before general diversity; otherwise twelve
    # macro statistics can crowd every test condition or chain definition out.
    task_names = ({'产业链分层'} if '产业链' in title else
                  {'技术测试条件', '技术性能', '技术成本'} if title == '技术路线对比' else set())
    reserved, covered = [], set()
    for fact in focused:
        present = passage_tasks(fact) & task_names
        if present - covered:
            reserved.append(fact); covered |= present
    # Reserve the chapter's actual questions before the generic twelve-card cap.
    # Policy purpose clauses must not displace duties, nor amounts their rates.
    from industry_analysis import complete_plan
    contracted = [f for f in focused if f.get('fact_contract')]
    question_material_candidates = []
    if contracted:
        from industry_fact_contracts import chapter_coverage
        question_material_candidates = [{'question': q['question'], 'evidence_count': len(q['evidence_ids']),
            'evidence_ids': q['evidence_ids'][:4], 'background_count': len(q.get('background_evidence_ids', []))}
            for q in chapter_coverage({'facts': contracted, 'industry_scope': payload.get('industry_scope') or {}}, chapter_index,
                                      [f['evidence_id'] for f in contracted])]
        question_ids = complete_plan({'facts':contracted,'industry_scope':payload.get('industry_scope') or {}}, chapter_index, [])
        question_cards = [next(f for f in contracted if f['evidence_id']==eid) for eid in question_ids]
        reserved = question_cards + [f for f in reserved if f not in question_cards]
    if chapter_index == 2:
        functions = [fact for fact in focused if fact.get('publisher') == '爱分析'
                     and re.search(CHAIN_FUNCTIONS, fact.get('evidence_quote') or '')]
        reserved.extend(fact for fact in functions if fact not in reserved)
        table_margins = [fact for fact in focused if (context := fact.get('numeric_context') or {}).get('issuer_product_margin')
                         and context.get('period', '').endswith('年上半年')
                         and fact.get('numeric_validation', {}).get('passed')]
        reserved.extend(fact for fact in table_margins if fact not in reserved)
    if chapter_index == 4:
        from industry_analysis import market_projection_pair

        projection_ids = set(market_projection_pair(contracted))
        projection_sources = {f['source_url'] for f in contracted if f['evidence_id'] in projection_ids}
        projection = [f for f in contracted if f['evidence_id'] in projection_ids or (
            (f.get('numeric_context') or {}).get('agent_product_market_base')
            and f.get('numeric_validation', {}).get('passed')) or (
            f['source_url'] in projection_sources and f.get('publisher')
            and (number := f.get('numeric_context') or {}).get('is_forecast') is True
            and f.get('numeric_validation', {}).get('passed') and re.search(
                r'复合(?:年)?增长率|CAGR', number.get('metric') or '', re.I))]
        history = [f for f in contracted if (f.get('numeric_context') or {}).get('non_robotic_agent_history')
                   and f.get('numeric_validation', {}).get('passed')]
        adoption = next((f for f in contracted if f.get('publisher') == 'IDC'
                         and '业务定义和测试样例，并完整参与了结果验证' in (f.get('evidence_quote') or '')), None)
        enterprise_history = [
            f for f in contracted
            if f.get('publisher') == '中国通信工业协会数据中心委员会'
            and (n := f.get('numeric_context') or {}).get('definition') == '中国企业级AI智能体市场规模'
            and n.get('is_forecast') is False and f.get('numeric_validation', {}).get('passed')
        ]
        from industry_analysis import market_deployment_cards
        stage_survey = market_deployment_cards(contracted)
        leading = projection + history + enterprise_history + (stage_survey or ([adoption] if adoption else []))
        reserved = leading + [fact for fact in reserved if fact not in leading]
    if chapter_index == 8:
        completed_rounds = [fact for fact in focused
            if (fact.get('fact_contract') or {}).get('capital_event_completed')
            and re.search(COMBINED_FINANCING_ROUNDS, fact.get('evidence_quote') or '')]
        domestic_rounds = [fact for fact in focused if private_round_disclosure(fact)]
        tracked_counts = [fact for fact in focused if (fact.get('numeric_context') or {}).keys() & {'diki_domestic_agent_count', 'xiniu_agent_financing_events'}
                          and fact.get('numeric_validation', {}).get('passed')]
        from industry_grounding import diki_agent_cluster
        clusters = [fact for fact in focused if diki_agent_cluster(fact.get('evidence_quote') or '', fact.get('source_url'))]
        reserved.extend(fact for fact in completed_rounds[:2] + domestic_rounds + tracked_counts + clusters
                        if fact not in reserved)
    if chapter_index == 10:
        from industry_grounding import (ZHIPU_AGENT_INTERIM_RESULTS, bairong_aicc_billing, marketingforce_agent_revenue_recognition,
                                        zhipu_interim_agent_delivery_cost)
        interim = [f for f in contracted if f.get('source_url') == ZHIPU_AGENT_INTERIM_RESULTS
                   and ((f.get('numeric_context') or {}).get('issuer_product_margin')
                        or zhipu_interim_agent_delivery_cost(f.get('evidence_quote') or '', f['source_url']))]
        recognition = [f for f in contracted
                       if marketingforce_agent_revenue_recognition(f.get('evidence_quote') or '', f.get('source_url'))]
        actual_billing = [f for f in contracted if bairong_aicc_billing(f.get('evidence_quote'), f['source_url'])]
        reserved.extend(f for f in interim + recognition + actual_billing if f not in reserved)
    if chapter_index == 13:
        from industry_fact_contracts import SERVICE_REPLACEMENT

        triggers = [fact for fact in focused if regulatory_trigger(fact)][:1]
        service_impacts = [fact for fact in focused if re.search(SERVICE_REPLACEMENT, fact.get('evidence_quote') or '')]
        by_source = {}
        for fact in service_impacts:
            by_source.setdefault(fact['source_url'], fact)
        high_authority = [fact for fact in focused if str(fact.get('source_url') or '').startswith(
            'https://www.cac.gov.cn/') and re.search(r'智能体高自主性、高权限.{0,25}隐私泄露、越权操作、行为失控',
                                                      fact.get('evidence_quote') or '')][:1]
        required = [*triggers, *high_authority, *list(by_source.values())[:2]]
        reserved = required + [fact for fact in reserved if fact not in required]
    if chapter_index == 7:
        comparison = [fact for fact in focused if (fact.get('numeric_context') or {}).get('benchmark')
                      and fact.get('numeric_validation', {}).get('passed')]
        trials = [fact for fact in focused if re.search(r'真实云边协同测试床|论文提出 PipeSD', fact.get('evidence_quote') or '')]
        execution_tradeoffs = [fact for fact in focused if fact.get('source_url') == 'https://arxiv.org/html/2610.17816v1#S6.SS1'
                               and 'at the cost of lower task performance' in (fact.get('evidence_quote') or '')]
        reserved.extend(fact for fact in [*comparison, *trials, *execution_tradeoffs] if fact not in reserved)
    if chapter_index == 6:
        from industry_grounding import idc_erm_deployment_comparison

        concentration = [f for f in contracted if (f.get('numeric_context') or {}).get('industrial_agent_concentration')
                         and f.get('numeric_validation', {}).get('passed')]
        deployment = [f for f in contracted if idc_erm_deployment_comparison(f.get('evidence_quote'), f.get('source_url'))]
        reserved.extend(f for f in concentration + deployment if f not in reserved)
    remaining = [f for f in focused if f not in reserved]
    focused = reserved + diverse_evidence(remaining,payload.get('evidence_requirements') or [],max(0,max_facts-len(reserved)))
    # Put evidence first and omit the full ledger; bounded model prompts must not
    # be consumed by metadata before the actual fact cards are reached.
    coverage=(payload.get('evidence_coverage') or {}).get('requirements',[])
    questions=[{'question':r['question'],'status':r['status'],'verified_fact_count':len(r.get('verified_evidence_ids',[]))}
               for r in coverage if r['module'] in expected or title in {'摘要','综合评估','后续研究点'}]
    return {'facts': focused, 'industry_scope': payload.get('industry_scope') or {},
            'duplicate_statement_groups': [{'representative_id': eid, 'duplicate_ids': duplicates,
                'basis': 'same_statement_and_scope_not_independent_corroboration'} for eid, duplicates in duplicate_groups.items()],
            'selection_coverage': {'candidate_count':len(candidates), 'selected_count':len(focused),
                'task_candidates': {name:sum(name in passage_tasks(row[-1]) for row in candidates) for name in sorted(task_names)},
                'task_selected': {name:sum(name in passage_tasks(f) for f in focused) for name in sorted(task_names)},
                'absence_scope':'仅反映本章保留的证据，不代表全部来源或公开资料不存在该信息'},
            'research_questions_status':questions,
            'question_material_candidates':question_material_candidates,
            'question_candidate_inventory':__import__('industry_outlook_quality').candidate_inventory(payload,chapter_index),
            'information_gaps': (payload.get('information_gaps') or [])[:20]}


def package_risk_evidence(package: dict, payload: dict, risk: dict, include_all: bool = False) -> tuple[dict, dict]:
    """Carry validated risk facts into synthesis chapters; other chapters see only their own risks."""
    facts = list(package.get('facts') or [])
    by_id = {f.get('evidence_id'): f for f in payload.get('facts', []) if isinstance(f, dict)
             and f.get('eligible_for_report') is not False and f.get('scope_match') == 'in_scope'}
    if include_all:
        existing = {f.get('evidence_id') for f in facts}
        for finding in [*(risk.get('dimensions') or []), *(risk.get('verified_risk_checks') or [])]:
            for eid in finding.get('evidence_ids', []):
                if eid in by_id and eid not in existing:
                    facts.append(by_id[eid]); existing.add(eid)
    allowed = {f.get('evidence_id') for f in facts}
    dimensions = [{k:v for k,v in d.items() if k not in {'validation_diagnostic', 'evidence_support', 'assessment_confidence'}} for d in risk.get('dimensions', [])
                  if d.get('evidence_ids') and set(d['evidence_ids']) <= allowed]
    scoped_risk = {'dimensions': dimensions, 'overall_score': risk.get('overall_score') if include_all else None,
                  'risk_level': risk.get('risk_level') if include_all else 'unknown',
                  'unknowns': risk.get('unknowns', []) if include_all else [],
                  'scoring_caveat': (risk.get('risk_transparency') or {}).get('notice', ''),
                  'aggregation_caveat': (risk.get('risk_transparency') or {}).get('aggregation_notice', '') if include_all else ''}
    return {**package, 'facts': facts}, scoped_risk


def bounded_package(package: dict, limit: int = 20000) -> str:
    """Keep JSON intact under a prompt budget, prioritizing concise fact cards."""
    result = {**package, 'facts': []}
    for original in package.get('facts', []):
        fields = {'evidence_id','fact','source_url','source_title','source_display_title','source_type','source_grade','provider','publisher',
            'date','published_date','original_source_url','original_publisher','module','category','claim_type','evidence_scope','scope_match','company_role',
            'industry_name','segment_name','attribution_boundary','sample_boundary_reason','cleaning_method',
            'is_structured_evidence','evidence_quote','evidence_quote_verified','numeric_context','numeric_validation',
            'eligible_for_report','eligible_for_risk_scoring','requires_human_review','allowed_numbers','source_document_key','provenance',
            'fact_contract', 'summary_lineage', 'policy_context', 'source_context', 'source_document_context'}
        fact = {k:v for k,v in original.items() if k in fields}
        # Diagnostic model prose must never re-enter a writer's evidence input.
        fact.pop('original_model_fact', None)
        if isinstance(fact.get('provenance'),dict):
            locator = fact['provenance'].get('locator') or {}
            compact_locator = {k:v for k,v in locator.items() if k!='quote'}
            if locator.get('quote'):
                import hashlib
                compact_locator['quote_sha256'] = hashlib.sha256(locator['quote'].encode()).hexdigest()
            fact['provenance']={**fact['provenance'], 'locator':compact_locator}
        # Keep the original card in the audit library; writers receive the
        # authorized metric or complete located passage, never a raw page tail.
        fact['fact'] = risk_fact_text(fact)
        if len(fact['fact']) > 900:
            from industry_grounding import complete_excerpt
            fact['fact'] = complete_excerpt(fact['fact'],900) or '较长原文待核对，暂不转述。'
        fact['evidence_quote'] = (fact['fact'] if fact.get('fact_contract') else str(fact.get('evidence_quote') or '')[:650])
        result['facts'].append(fact)
        if len(json.dumps(result, ensure_ascii=False)) > limit:
              result['facts'].pop(); continue
    return json.dumps(result, ensure_ascii=False)


def summary_package(packages: dict, sections: dict, scope: dict, limit: int = 14000) -> dict:
    """Reuse accepted chapter statements, not merely a raw card's citation."""
    from industry_fact_contracts import chapter_admitted
    from industry_analysis import statement_lineage_present
    groups = []
    for index in (4, 6, 7, 3, 10, 11, 13, 14, 2, 5, 12):
        raw = packages.get(index, {})
        package = json.loads(raw) if isinstance(raw, str) else raw
        cited = set(re.findall(r'\bE-[A-Z0-9-]{6,}\b', sections.get(index, ''), re.I))
        rows = []
        for fact in package.get('facts', []):
            if fact.get('evidence_id') not in cited:
                continue
            contract = fact.get('fact_contract')
            if contract:
                statement = contract.get('statement') or ''
                if (not chapter_admitted(fact, 1) or not statement
                        or not statement_lineage_present(fact, sections.get(index, ''), package, index)):
                    continue
                fact = {**fact, 'summary_lineage': {'chapter': index, 'statement_sha256': contract['statement_sha256']}}
            rows.append(fact)
        rows.sort(key=lambda f: (f.get('claim_type') != 'source_excerpt',
                                  f.get('numeric_validation', {}).get('passed') is True), reverse=True)
        groups.append(rows)
    facts, seen = [], set()
    for offset in range(max((len(g) for g in groups), default=0)):
        for group in groups:
            if offset >= len(group):
                continue
            original = group[offset]
            key = re.sub(r'\s+', '', str(original.get('fact') or ''))
            if not key or key in seen:
                continue
            seen.add(key)
            # Remove raw page metadata and long image lists from synthesis prompts.
            fields = ('evidence_id', 'fact', 'source_url', 'source_title', 'module', 'claim_type',
                      'evidence_scope', 'scope_match', 'numeric_context', 'numeric_validation',
                      'attribution_boundary', 'eligible_for_risk_scoring', 'fact_contract', 'summary_lineage', 'policy_context', 'source_context','source_document_context')
            facts.append({k: original[k] for k in fields if k in original})
    return json.loads(bounded_package({'facts': facts, 'industry_scope': scope}, limit))


def industry_excerpt(text: str, module: str, limit: int) -> str:
    """Preserve original context near data/business passages instead of only page headers."""
    text = str(text or '')
    if len(text) <= limit:
        return text
    patterns = [r'\d[\d,.]*\s*(?:%|％|亿元|万元|亿美元|万美元|万亿元)',
                r'商业模式|盈利模式|收入结构|订阅|按量计费|毛利率|净利率']
    if module != '商业模式与盈利逻辑':
        patterns = patterns[:1]
    if module in {'技术路线对比','技术演进与平台生态'}:
        patterns.append(r'统一硬件|统一软件|测试环境|测试条件|测试模型|吞吐量|首\s*token|token/s|单位.{0,12}成本')
    if module in {'细分赛道与产业链','行业定义与边界'}:
        patterns.append(r'上游.{0,180}中游.{0,180}下游')
    matches = []
    for priority, pattern in enumerate(reversed(patterns)):
        for match in re.finditer(pattern, text):
            start, end = max(0, match.start()-180), min(len(text), match.end()+230)
            matches.append((priority, start, end))
    # Include the introduction for subject/date anchors; gaps remain explicit.
    ranges = [(0, min(200, limit))]
    marker = '\n[不连续原文片段]\n'
    used = ranges[0][1]
    for _, start, end in sorted(matches):
        if any(start < b and end > a for a, b in ranges):
            continue
        if used + end-start + len(marker) > limit:
            continue
        ranges.append((start, end)); used += end-start + len(marker)
        if len(ranges) >= 4:
            break
    return marker.join(text[a:b] for a, b in sorted(ranges)) if len(ranges) > 1 else text[:limit]


def industry_cleaning_sources(sources: list, per_module: int = 6) -> list:
    """Select extraction candidates by module relevance and usable data, not authority alone."""
    groups = {}
    for source in sources:
        module = (source.source_metadata or {}).get('module', '其他')
        groups.setdefault(module, []).append(source)
    selected = []
    for module, rows in groups.items():
        def score(source):
            content = str(source.content or source.summary or '')
            title = str(source.title or '')
            business = bool(re.search(r'商业模式|盈利模式|收入结构|订阅|按量计费', title + content)) if module == '商业模式与盈利逻辑' else False
            data = bool(re.search(r'\d[\d,.]*\s*(?:%|％|亿元|万元|亿美元|万美元|万亿元)', content))
            return (business, data, float(source.credibility_score or 0))
        rows.sort(key=score, reverse=True)
        selected.extend(rows[:per_module])
    return selected


def company_filing_source(source: Any) -> bool:
    title = str(source.title or '')
    if source.source_type == 'filing' or re.search(r'招股书|招股说明书', title):
        return True
    if not re.search(r'年报|年度报告', title):
        return False
    return bool(re.search(r'公司|股份|集团|有限公司', title) or not re.search(r'行业|产业|市场|技术|监管', title))


FORECAST_MARKERS = r'预测|预计|预估|估计|有望|或将|情景|假设|目标|锚定|力争|争取|第[一二三]步到20\d{2}年|forecast|projected|estimated'


def local_forecast_attribute(quote: str, metric: str, value, unit: str):
    """Bind nature to the metric/value clause, not a later forecast in its quote.

    Returns None for no pairing or contradictory repeated pairs. This is a
    conservative text rule, not a verification of the source's methodology.
    """
    from industry_passages import numeric_temporal_attribute
    nature = numeric_temporal_attribute(quote, metric, value, unit)
    return nature == 'forecast' if nature else None


def extract_industry_source_facts(sources: list, scope: dict) -> list[dict]:
    """Extract small, verbatim cards from stored body text, never search summaries.

    A numeric context is complete only when the same sentence names its subject,
    metric, region, period and value. Missing context remains pending verification.
    This validates attribution/units, not the publisher's underlying methodology.
    """
    facts = []
    from industry_fact_contracts import (MARKET_CONSTRAINTS, MARKET_DRIVERS, completed_capital_event,
                                         normalize_pdf_spacing, observed_policy_action)
    from industry_claims import public_source_type
    from industry_fact_contracts import CHAIN_ROLE_EVIDENCE, COMPANY_IDENTITY, company_identity_document, TASK_PATTERNS as STATEMENT_TASKS
    from industry_source_quality import focus_terms, prioritize_source_cards
    subjects = [scope.get('industry_name'), *scope.get('segments', []), *focus_terms(scope)]
    scope_terms = [normalize_pdf_spacing(n).casefold() for n in subjects if n]
    from industry_grounding import agent_market_definition_comparison, dingjie_acquisition_payments, jizhi_acquisition_followup, minglue_yulian_sale
    metric_pattern = r'市场规模|核心产业规模|产业规模|营业收入|产品收入|营收|收入|毛利率|净利率|渗透率|市场份额|占比|复合增长率|CAGR|同比增长率|同比增长|同比增幅|增长速度|增长率|增速|吞吐量|首\s*token\s*(?:响应)?延迟|推理成功率|任务成功率|活跃智能体(?:数量|数)?|智能体数量|智能体数|访问量|CR[345]|集中度|单位任务成本|每任务成本'
    business_pattern = r'订阅|按量计费|按调用量|商业模式|盈利模式|收入结构|收费模式|服务收费'
    from industry_grounding import (AGENTTEAMS_MIGRATION_GUIDE, BAIDU_APPBUILDER_MIGRATION_NOTICE,
                                    IDC_XWORK_BENCHMARK, IDC_CONTROL_AGENT_EVALUATION, IDC_ERM_AGENT_EVALUATION, bairong_aicc_billing,
                                    HENGWEI_ACQUISITION_REPLY, MARKETINGFORCE_AGENT_ANNUAL_RESULTS, TASK_PATTERNS,
                                    finance_agent_tender_watch, idc_control_agent_observation, idc_erm_deployment_comparison,
                                    hkex_investor_lockup_periods, hkex_specialist_lockup, iresearch_agent_operating_cost, issuer_listing_observation, jizhi_acquisition_closing, issuer_market_observations, public_tender_notice_stage, tencent_workbuddy_compute, skadden_listing_lockup_sample, listing_price_evidence,
                                    hengwei_acquisition_plan_step, marketingforce_agent_revenue_recognition, YUANQI_ADP_MIGRATION_GUIDE, agent_platform_migration_constraint, cdc_agent_upgrade_stage, agent_collaboration_survey, agent_equity_financing, agent_product_market_base, agent_roi_survey, attributed_submarket_shares, compound_market_numbers, disclosed_private_round,
                                    financing_sample_share, framework_measurements, issuer_metrics, issuer_product_financials, listed_offer_proceeds, metric_endpoint_period, metric_period_region, modeled_chain_shares, predicted_service_agent_adoption,
                                    sample_boundary, source_metadata, raas_project_sample, non_robotic_agent_history, diki_domestic_agent_count, industrial_agent_concentration, agent_enforcement_measurements, xiniu_agent_financing_events, diki_agent_cluster, idc_cloud_commercial_phase, idc_xwork_observation, low_price_delivery_observation, deployment_stage_measurements, reported_acquisition_valuation, cio_deployment_survey, shuyan_customer_renewals, zhipu_interim_agent_delivery_cost)
    patterns = (*TASK_PATTERNS.values(), *STATEMENT_TASKS.values(), *CHAIN_ROLE_EVIDENCE.values(),
                MARKET_DRIVERS, MARKET_CONSTRAINTS)
    for source in sources:
        from industry_evidence import stored_body
        body = stored_body(source).replace('\x00', '')
        if not body.strip() or not str(source.url or '').startswith(('https://', 'http://')):
            continue
        meta = source.source_metadata or {}
        seen, selected = set(), []
        # Keep original sentence boundaries; no concatenation across PDF pages or snippets.
        from industry_passages import atomic_passages
        from industry_source_quality import PERSONIFIED_INTERACTION_RULE, personified_interaction_clause
        from industry_grounding import HENGWEI_ACQUISITION_CLOSING, HENGWEI_ACQUISITION_PLEDGE_VOTE
        if source.url in {HENGWEI_ACQUISITION_REPLY, HENGWEI_ACQUISITION_CLOSING, HENGWEI_ACQUISITION_PLEDGE_VOTE}:
            sentences = [block for block in body.split('\n\n') if hengwei_acquisition_plan_step(block, source.url)]
        elif source.url == MARKETINGFORCE_AGENT_ANNUAL_RESULTS and marketingforce_agent_revenue_recognition(body, source.url):
            sentences = [body]
        elif low_price_delivery_observation(body, source.url):
            sentences = [body]
        elif source.url == IDC_CONTROL_AGENT_EVALUATION:
            sentences = [block for block in body.split('\n\n') if idc_control_agent_observation(block, source.url)]
        elif source.url == IDC_ERM_AGENT_EVALUATION:
            sentences = [block.partition('纯私有化能力尚未落地。')[0] + '纯私有化能力尚未落地。'
                         for block in body.split('\n\n') if idc_erm_deployment_comparison(block, source.url)
                         and '纯私有化能力尚未落地。' in block]
        elif source.url == IDC_XWORK_BENCHMARK:
            sentences = [block for block in body.split('\n\n') if idc_xwork_observation(block, source.url)]
        elif source.url in {AGENTTEAMS_MIGRATION_GUIDE, BAIDU_APPBUILDER_MIGRATION_NOTICE, YUANQI_ADP_MIGRATION_GUIDE}:
            sentences = [block for block in body.split('\n\n') if agent_platform_migration_constraint(block, source.url)]
        elif source.url == PERSONIFIED_INTERACTION_RULE:
            sentences = [block for block in body.split('\n\n') if personified_interaction_clause(block, source.url, scope)]
        elif (issuer_listing_observation(body, source.url)
              or jizhi_acquisition_followup(body, source.url) or minglue_yulian_sale(body, source.url)
              or hkex_specialist_lockup(body, source.url)
              or skadden_listing_lockup_sample(body, source.url)
              or listing_price_evidence(body, source.url)
              or issuer_market_observations(body, source.url)
              or public_tender_notice_stage(body, source.url, source.title)
              or framework_measurements(body.strip(), source.url)):
            sentences = [body]
        else:
            sentences = list(atomic_passages(body))
        scope_anchor = next((s.strip() for s in sentences if 12 <= len(s.strip()) <= 650 and
                             any(n in normalize_pdf_spacing(s).casefold() for n in scope_terms)), '')
        source_intro = normalize_pdf_spacing(str(source.title or '') + ' ' + body[:600]).casefold()
        relevant_source = any(n in source_intro for n in scope_terms)
        scoped_filing = (scope_anchor and meta.get('evidence_scope') == 'capital_market'
                         and public_source_type(source.url) == 'filing')
        source_shares = attributed_submarket_shares(body, source.url)
        offer_proceeds = listed_offer_proceeds(body, source.url, meta.get('company_name'))
        chain_shares = modeled_chain_shares(body, source.url)
        product_market_rows = agent_product_market_base(body.strip(), source.url)
        bound_rows = (source_shares or offer_proceeds or chain_shares or financing_sample_share(body, source.url)
                      or product_market_rows or issuer_market_observations(body, source.url) or dingjie_acquisition_payments(body, source.url) or jizhi_acquisition_followup(body, source.url) or minglue_yulian_sale(body, source.url)
                      or disclosed_private_round(body.strip(), source.url)
                      or deployment_stage_measurements(body, source.url) or reported_acquisition_valuation(body, source.url)
                      or cio_deployment_survey(body, source.url) or finance_agent_tender_watch(body, source.url)
                      or shuyan_customer_renewals(body, source.url)
                      or agent_roi_survey(body.strip(), source.url, source_metadata(source)['published_date'])
                      or issuer_product_financials(body, source.url) or agent_equity_financing(body, source.url))
        diki_rows = diki_domestic_agent_count(body.strip(), source.url)
        if product_market_rows or diki_rows:
            bound_rows = diki_rows or bound_rows
            sentences = [body.strip()] + [sentence for sentence in sentences
                                         if diki_agent_cluster(sentence, source.url)]
        elif bound_rows:
            sentences.insert(0, body.strip())
        for sentence in sentences:
            quote = re.sub(r'\s+', ' ', sentence).strip(' -*#\t')
            if not 12 <= len(quote) <= 650 or quote in seen:
                continue
            parsed_quote = normalize_pdf_spacing(quote)
            migration = agent_platform_migration_constraint(quote, source.url)
            lockup = issuer_listing_observation(quote, source.url) and 'agent' in scope_terms
            specialist_listing = ((hkex_specialist_lockup(quote, source.url) or skadden_listing_lockup_sample(quote, source.url)
                                   or listing_price_evidence(quote, source.url))
                             and 'agent' in scope_terms
                             and scope.get('capital_market') in {'full', 'summary'})
            commercial_phase = idc_cloud_commercial_phase(quote, source.url)
            task_match = (any(re.search(p, parsed_quote, re.I) for p in patterns)
                          or observed_policy_action(source.url, parsed_quote)
                          or diki_agent_cluster(quote, source.url)
                          or idc_xwork_observation(quote, source.url)
                          or cdc_agent_upgrade_stage(quote, source.url)
                          or public_tender_notice_stage(quote, source.url, source.title)
                          or idc_erm_deployment_comparison(quote, source.url)
                          or bairong_aicc_billing(quote, source.url)
                          or migration or lockup or specialist_listing or commercial_phase
                          or tencent_workbuddy_compute(quote, source.url)
                          or zhipu_interim_agent_delivery_cost(quote, source.url)
                          or low_price_delivery_observation(quote, source.url)
                          or iresearch_agent_operating_cost(quote, source.url)
                          or agent_market_definition_comparison(quote, source.url)
                          or hengwei_acquisition_plan_step(quote, source.url)
                          or jizhi_acquisition_closing(quote, source.url))
            financing_region_excerpt = (meta.get('publisher') == '前瞻产业研究院'
                                        and str(source.url or '').startswith('https://www.qianzhan.com/')
                                        and '中国人工智能代理的融资地域分布' in quote
                                        and 'agent' in scope_terms)
            company_identity = (meta.get('company_role') == 'requested_due_diligence'
                                and bool(re.search(COMPANY_IDENTITY, parsed_quote))
                                and company_identity_document(source.url, source.title))
            metrics = issuer_metrics(parsed_quote, source.url, meta.get('company_name')) if (
                meta.get('company_role') == 'requested_due_diligence'
                and meta.get('company_name') in scope.get('named_companies', [])) else None
            verified_metrics = (framework_measurements(quote, source.url) or predicted_service_agent_adoption(quote, source.url)
                                or agent_collaboration_survey(quote, source.url) or raas_project_sample(quote, source.url)
                                or deployment_stage_measurements(quote, source.url)
                                or non_robotic_agent_history(quote, source.url) or industrial_agent_concentration(quote, source.url)
                                or agent_enforcement_measurements(quote, source.url) or xiniu_agent_financing_events(quote, source.url))
            completed_financing = (scope_anchor and meta.get('module') == '投融资与资本市场'
                                   and completed_capital_event(parsed_quote))
            if not (any(n in parsed_quote.casefold() for n in scope_terms) or (relevant_source and task_match)
                    or (migration and any(n in scope_terms for n in ("agent", "智能体"))) or completed_financing
                    or personified_interaction_clause(quote, source.url, scope)
                    or (bairong_aicc_billing(quote, source.url) and 'agent' in scope_terms)
                    or lockup or specialist_listing or company_identity or metrics or verified_metrics or bound_rows or financing_region_excerpt
                    or (scoped_filing and completed_capital_event(parsed_quote))):
                continue
            if any(word in quote for word in ('如果需要', '以下是基于', '摘要要点', '免责声明', '不连续原文片段')):
                continue
            seen.add(quote)
            base = {'fact': quote, 'evidence_quote': quote, 'source_title': source.title,
                    'source_url': source.url, 'module': meta.get('module') or '其他',
                    'evidence_scope': meta.get('evidence_scope') or 'industry_level',
                    'industry_name': scope.get('industry_name'), 'category': 'industry',
                    'scope_anchor_quote':scope_anchor,
                    'claim_type': 'fact', 'is_structured_evidence': True,
                    'cleaning_method': 'industry_rule', 'evidence_quote_verified': True,
                    'confidence': min(.9, float(source.credibility_score or 50) / 100), **source_metadata(source)}
            if not (lockup or specialist_listing) and any(re.search(p,quote,re.I) for p in TASK_PATTERNS.values()):
                base['module'] = '细分赛道与产业链' if re.search(TASK_PATTERNS['产业链分层'],quote) else '技术路线对比'
                if base['module'] == '技术路线对比' and re.search(r'实测|横评|测试', str(source.title or '')):
                    self_report = re.search(r'本公司|我司|本平台|自持|旗下|自研|为.{0,20}服务商代表',body[:3500])
                    base['claim_type'] = 'vendor_benchmark' if self_report and source.source_type not in {'government','regulatory'} else 'benchmark_sample'
                    base['requires_human_review'] = True
            if company_filing_source(source) or sample_boundary(base):
                base['evidence_scope'] = 'representative_company'
            if lockup or specialist_listing:
                terms = (hkex_investor_lockup_periods(quote, source.url) or skadden_listing_lockup_sample(quote, source.url)
                         or listing_price_evidence(quote, source.url))
                if terms:
                    selected.extend({**base, 'numeric_context': term} for term in terms)
                else:
                    selected.append(base)
                continue
            if bound_rows and quote == re.sub(r'\s+', ' ', body).strip():
                selected.extend({**base, 'numeric_context': context} for context in bound_rows)
                continue
            if metrics or verified_metrics:
                selected.extend({**base, 'numeric_context': ctx} for ctx in (metrics or verified_metrics))
                continue
            numeric_cards = []
            compound = compound_market_numbers(parsed_quote)
            board_prefix = r'20\d{2}-\d{2}-\d{2}\s*板块涨幅[：:]'
            f10_excerpt = (str(source.url or '').startswith('https://basic.10jqka.com.cn/')
                           and re.fullmatch(board_prefix + r'\s*[+-]?\d+(?:\.\d+)?%', parsed_quote))
            concept_market_row = (base['evidence_scope'] == 'capital_market' and relevant_source
                                  and re.match(board_prefix, parsed_quote)
                                  and (f10_excerpt or re.search(r'上证(?:指数)?涨幅', parsed_quote)))
            metrics_in_source = metric_pattern + ('|板块涨幅' if concept_market_row else '')
            if concept_market_row and str(source.url or '').startswith('https://basic.10jqka.com.cn/'):
                metrics_in_source += '|上证涨幅'
            for number in re.finditer(NUMBER_PATTERN, parsed_quote):
                prefix = parsed_quote[:number.start()]
                bound = compound.get(len(re.sub(r'\s+', '', prefix))) if compound else None
                if bound:
                    numeric_cards.append({**base, 'numeric_context': bound})
                    continue
                metrics = list(re.finditer(metrics_in_source, prefix, re.I))
                if not metrics or number.start() - metrics[-1].end() > 45:
                    continue
                metric = metrics[-1]
                value, unit = re.fullmatch(r'([+-]?[\d,.]+)\s*(.*)', number.group()).groups()
                # Do not associate a second unrelated number with the preceding metric.
                earlier = list(re.finditer(NUMBER_PATTERN, prefix[metric.end():]))
                if earlier:
                    # A dated base-to-target construction authorizes two
                    # independent cards. Other neighbouring quantities do not.
                    bridge = prefix[metric.end()+earlier[-1].end():]
                    if (not re.fullmatch(r'\s*(?:预计|预期|将)?(?:增长|增|升|提高|下降|减少)(?:至|到)\s*20\d{2}年(?:的)?\s*', bridge)
                            and not metric_endpoint_period(parsed_quote, metric.group(), value, unit)):
                        continue
                definition = re.split(r'[，,：:]', prefix[:metric.end()])[-1].strip()
                period, region = metric_period_region(parsed_quote, metric.group(), value, unit)
                context = {'metric': metric.group(), 'value': value, 'unit': unit,
                           'definition': definition if any(n in definition.casefold() for n in scope_terms) else '',
                           'geography': region, 'period': period,
                           'is_forecast': local_forecast_attribute(parsed_quote, metric.group(), value, unit) is True}
                if metric.group() == '访问量':
                    sample = re.search(r'(\d+)款([^，。；]{2,45}(?:平台|产品))(?=纳入统计)', prefix)
                    if sample:
                        context.update(definition=sample[2] + '合计访问量', sample_size=sample[1])
                if not context['definition'] and metric.group() == '产品收入':
                    market = re.search(r'(中国(?:大陆)?[^。；，,]{2,35}市场)(?=已经|已达|呈现|[，,])', prefix)
                    if market:
                        context['definition'] = market[1] + '产品收入'
                if not context['definition']:
                    from industry_grounding import growth_definition
                    context['definition'] = growth_definition(parsed_quote, metric.group(), value, unit)
                if metric.group() == '板块涨幅':
                    context['definition'] = '来源列出的概念板块选取交易日涨幅'
                    if f10_excerpt:
                        context['geography'] = '中国大陆'
                if metric.group() == '上证涨幅':
                    context['definition'] = '同表所列上证指数选取交易日涨幅'
                numeric_cards.append({**base, 'numeric_context': context})
            if numeric_cards:
                selected.extend(numeric_cards[:3])
            elif task_match or company_identity or (meta.get('module') == '商业模式与盈利逻辑' and re.search(business_pattern, quote)):
                # Isolate qualitative business evidence from unrelated page-level numbers.
                selected.append(base)
        # Reserve qualitative conditions/chain passages as well as numeric
        # cards; early market statistics must not consume the entire source.
        from industry_grounding import passage_tasks
        selected = prioritize_source_cards(selected, scope)
        reserved, covered = [], set()
        for card in selected:
            tasks = passage_tasks(card)
            if tasks - covered:
                reserved.append(card); covered |= tasks
        facts.extend((reserved + [c for c in selected if c not in reserved])[:10])
    return facts


def summary_length(section: str) -> int:
    """Count visible summary prose; source IDs and link destinations are not prose."""
    body = '\n'.join(section.splitlines()[1:])
    body = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', body)
    body = re.sub(r'\bE-[A-Z0-9-]{6,}\b', '', body, flags=re.I)
    return len(re.sub(r'[\s#*\[\]［］]', '', body))


def validate_docx_package(payload: bytes) -> dict:
    """Check exported document integrity independently of optional page rendering."""
    import io
    import zipfile
    from xml.etree import ElementTree
    with zipfile.ZipFile(io.BytesIO(payload)) as package:
        if package.testzip() is not None:
            raise ValueError('Word导出文件损坏，ZIP校验失败。')
        for name in ('[Content_Types].xml', '_rels/.rels', 'word/document.xml'):
            ElementTree.fromstring(package.read(name))
        body = ElementTree.fromstring(package.read('word/document.xml'))
        paragraphs = body.findall('.//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')
        if not paragraphs or not ''.join(body.itertext()).strip():
            raise ValueError('Word导出文件缺少正文。')
    return {'docx_integrity_status': 'passed', 'docx_paragraph_count': len(paragraphs)}


def unique_search_queries(rows: list[dict], seen: set) -> list[dict]:
    distinct = []
    for row in rows:
        key = (re.sub(r'\s+', ' ', str(row.get('query') or '')).strip().casefold(),
               tuple(sorted(row.get('include_domains') or [])), tuple(sorted(row.get('exclude_domains') or [])))
        if not key[0] or key in seen:
            continue
        seen.add(key)
        distinct.append(row)
    return distinct


NUMBER_UNITS = r'%|％|亿个|万余个|万余款|万个|亿台|万台|亿次|万次|萬億元|万亿元|萬億美元|万亿美元|十億元|十亿元|億元|亿元|百萬元|百万元|萬元|万元|百萬港元|百万港元|億港元|亿港元|港元|億美元|亿美元|萬美元|万美元|美元|人民幣元|人民币元|元|EB|PB|TB|GB|MB|EFLOPS|PFLOPS|TFLOPS|tokens?/s|ms|毫秒|项|起|家|台|篇|条(?!件|款|文|例|线)|个(?!月)|股(?!份|权|權|東|东|票|本|價|价)|亿'
NUMBER_PATTERN = rf'(?<![A-Za-z0-9_.+\-第])[+-]?\d[\d,.]*\s*(?i:{NUMBER_UNITS})(?![A-Za-z0-9_])'
EVIDENCE_ID_PATTERN = r'(?<![A-Z0-9-])E-[A-Z0-9-]{6,}(?![A-Z0-9-])'


def numeric_scan_text(text: str) -> str:
    """Mask identifiers without joining adjacent words or moving claim positions."""
    mask = lambda m: ' ' * len(m[0])
    from industry_review_fixes import mask_task_counts
    text = mask_task_counts(text)
    text = re.sub(EVIDENCE_ID_PATTERN, mask, text, flags=re.I)
    return re.sub(r'(?:https?|structured)://[^\s<>\[\]()，。；、！？]+', mask, text, flags=re.I)


def numeric_mentions(text: str) -> list[str]:
    """Find claim numbers, never hexadecimal IDs or URL/link destinations."""
    # Written-out ratios are still quantities. Until explicitly normalized and
    # bound to a metric they must not bypass the untyped-number gate.
    written_ratio = r'百分之[零〇一二三四五六七八九十百两点]+|[一二三四五六七八九十两]成(?!不变|不易)(?:[零一二三四五六七八九]?半?)'
    return [m[0] for m in re.finditer('(?:' + NUMBER_PATTERN + ')|(?:' + written_ratio + ')', numeric_scan_text(text))]


def number_key(value: str) -> tuple | None:
    match = re.fullmatch(rf'([+-]?[\d,.]+)\s*({NUMBER_UNITS})', value.strip(), re.I)
    if not match:
        return None
    try:
        amount = Decimal(match[1].replace(',', ''))
    except InvalidOperation:
        return None
    unit = match[2].translate(str.maketrans('％億萬幣', '%亿万币'))
    if unit in ('万亿元', '十亿元', '亿元', '百万元', '万元'):
        amount *= Decimal({'万亿元': '1000000000000', '十亿元': '1000000000', '亿元': '100000000', '百万元': '1000000', '万元': '10000'}[unit]); unit = '人民币元'
    elif unit in ('万亿美元', '亿美元', '万美元'):
        amount *= Decimal({'万亿美元': '1000000000000', '亿美元': '100000000', '万美元': '10000'}[unit]); unit = '美元'
    elif unit in ('百万港元', '亿港元'):
        amount *= (Decimal(1_000_000) if unit == '百万港元' else Decimal(100_000_000))
        unit = '港元'
    elif unit in ('元', '人民币元'):
        unit = '人民币元'
    elif unit.upper() in ('EB', 'PB', 'TB', 'GB', 'MB'):
        amount *= Decimal(1000) ** {'MB':2, 'GB':3, 'TB':4, 'PB':5, 'EB':6}[unit.upper()]; unit = 'bytes_decimal'
    elif unit.upper() in ('EFLOPS', 'PFLOPS', 'TFLOPS'):
        amount *= Decimal(1000) ** {'TFLOPS':4, 'PFLOPS':5, 'EFLOPS':6}[unit.upper()]; unit = 'FLOPS'
    return amount, unit


def numeric_supported(number: str, eid: str, numeric: dict) -> bool:
    card = numeric.get(eid, {})
    if card.get('validation', {}).get('passed') is not True:
        return False
    context = card.get('context') or {}
    # A verified metric validates that metric only, never all numbers on a page.
    value = str(context.get('value', '')) + str(context.get('unit', ''))
    return number_key(number) is not None and number_key(number) == number_key(value)


def source_document_key(url: str) -> str:
    """Collapse transport, fragment and tracking variants, preserving document query IDs."""
    try:
        parts = urlsplit(str(url or '').strip())
        if parts.scheme.lower() not in {'http', 'https'} or not parts.hostname:
            return ''
        host = parts.hostname.lower().removeprefix('www.')
        if parts.port and parts.port not in {80, 443}:
            host += ':' + str(parts.port)
        query = sorted((key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                       if not key.lower().startswith('utm_') and key.lower() not in {'spm', 'from', 'fbclid', 'gclid'})
        return host + (parts.path.rstrip('/') or '/') + ('?' + urlencode(query) if query else '')
    except ValueError:
        return ''


def _forecast_number_only_in_denied_comparison(clause, number):
    """A forecast quoted only as the object of an explicit prohibition is not
    an assertion that the value was realized. A later assertion still fails.
    """
    spans=[m.span('objects') for m in re.finditer(
        r'(?:不能|不可|不应|不得|无法|不宜)(?:把|将)(?P<objects>[^。；;，]{1,140}?)'
        r'(?:当作|作为|视为|等同于|混同为|合并为|直接用于|用于|代替|替代)',clause)]
    hits=[m for m in re.finditer(NUMBER_PATTERN,clause) if number_key(m[0])==number_key(number)]
    return bool(hits) and all(any(a<=m.start() and m.end()<=b for a,b in spans) for m in hits)


def claim_semantic_issues(text: str, facts: list[dict]) -> list[dict]:
    """Conservative claim checks; passing is not proof of all prose semantics."""
    by_id = {f['evidence_id']: f for f in facts if f.get('evidence_id')}
    issues = []
    for line in text.splitlines():
        cited = set(re.findall(EVIDENCE_ID_PATTERN, line, re.I))
        rows = [f for eid, f in by_id.items() if not cited or eid in cited]
        numeric = {f['evidence_id']: {'context': f.get('numeric_context') or {},
                                    'validation': f.get('numeric_validation') or {}} for f in rows}
        if any(card['context'].keys() & {'national_ai_product_enforcement', 'shanghai_agent_takedowns'}
               for card in numeric.values()):
            for sentence in re.split(r'[。！？\n]', line):
                for number in numeric_mentions(sentence):
                    supporting = [f for f in rows if numeric_supported(number, f['evidence_id'], numeric)]
                    contexts = [f.get('numeric_context') or {} for f in supporting]
                    if (contexts and all(ctx.get('national_ai_product_enforcement') for ctx in contexts)
                            and not (re.search(r'(?:各|多)类(?:违规)?AI产品', sentence)
                                 or ('违规AI产品' in sentence and re.search(r'[（(]含智能体[）)]', sentence))
                                 or all(k in sentence for k in ('网站', '应用程序', '智能体')))):
                        issues.append({'code': 'mixed_product_enforcement_scope', 'number': number,
                            'evidence_ids': [f['evidence_id'] for f in supporting],
                            'message': '中央网信办公布的是多类违规AI产品合计，必须保留该分母。'})
                    if (contexts and all(ctx.get('shanghai_agent_takedowns') for ctx in contexts)
                            and re.search(r'全国|全行业', sentence) and '上海' not in sentence):
                        issues.append({'code': 'local_enforcement_generalized', 'number': number,
                            'evidence_ids': [f['evidence_id'] for f in supporting],
                            'message': '上海下架数量须保留属地和平台范围。'})
        if (any(card['context'].get('soe_agent_deployment_sample') for card in numeric.values())
                and not re.search(r'不能|并非|无法|未披露', line)
                and re.search(r'(?:试点(?:项目|企业|组).{0,25}转(?:化|入|为)|转化率|同一批企业|跟踪转化)', line)):
            issues.append({'code': 'survey_stage_share_as_conversion',
                'evidence_ids': [eid for eid, card in numeric.items() if card['context'].get('soe_agent_deployment_sample')],
                'message': '两张图分别为各期阶段占比，不能据此计算同组企业转化率。'})
        # Labels must travel with the number, not an unrelated prediction later in the line.
        for clause in re.split(r'[，；;。！？\n]|(?<!\d),|,(?!\d)', numeric_scan_text(line)):
            for number in numeric_mentions(clause):
                supporting = [f for f in rows if numeric_supported(number, f['evidence_id'], numeric)]
                if (supporting and all((f.get('numeric_context') or {}).get('comparator') == '<' for f in supporting)
                        and not re.search(r'(?:不到|少[于於]|低[于於]|不足|小[于於]|未达到|<)\s*' + re.escape(number),
                                          clause, re.I)):
                    issues.append({'code': 'upper_bound_presented_as_equality', 'number': number,
                        'evidence_ids': [f['evidence_id'] for f in supporting],
                        'message': f'原文对{number}给出严格上界，表述须保留低于或不到。'})
                if (supporting and all((f.get('numeric_context') or {}).get('is_forecast') is True for f in supporting)
                        and not re.search(r'预测|预计|预估|估计|有望|或将|情景|假设|目标|锚定|力争|争取|forecast|projected|estimated', clause, re.I)
                        and not _forecast_number_only_in_denied_comparison(clause,number)):
                    issues.append({'code':'forecast_presented_as_actual', 'number':number,
                        'evidence_ids':[f['evidence_id'] for f in supporting],
                        'message':f'预测值{number}未在同一分句保留预测、预估或目标标记。'})
        claims = list(re.finditer(r'多源(?:预测|数据|信息|证据)?(?:一致|印证|验证)|多(?:家机构|个来源|个独立来源|方)(?:预测|数据|信息)?(?:一致|印证|验证)|\d+\s*(?:源|家机构|个独立来源)(?:数据|预测)?一致|交叉(?:验证|印证)|相互印证', line))
        claims = [m for m in claims if not re.search(r'未|无|不能|尚不|缺少|缺乏|不足|待|不构成|不代表|不等于|并非',
            re.split(r'[。！？；;|]', line[:m.start()])[-1][-10:])]
        claims = [m for m in claims if not re.match(r'性?(?:尚待|待|需)(?:核验|验证|确认)', line[m.end():])]
        # A rejected-claim diagnosis is not a fresh corroboration assertion.
        # Scope this to the reported mention so a later positive claim is still checked.
        claims = [m for m in claims if not (
            re.search(r'评分理由(?:声称|使用|含有?)$', line[max(0,m.start()-14):m.start()])
            and re.match(r'[^。；;]{0,90}(?:但引用来源不足|但.{0,20}同一发布方|未通过|暂不评分)', line[m.end():]))]
        if claims:
            keys = {source_document_key(f.get('source_url', '')) for f in rows} - {''}
            # Conservative publisher grouping, including portal/mobile subdomains.
            # This is not a full public-suffix or original-research identity resolver.
            from industry_assertions import independent_origin_keys, publisher_keys, required_source_count
            publishers = publisher_keys(rows)
            origins = independent_origin_keys(rows)
            required = required_source_count(line)
            if len(publishers) < required or len(origins) < required:
                issues.append({'code':'source_corroboration_overstated', 'document_count':len(keys),
                    'publisher_count':len(publishers), 'origin_count':len(origins), 'required_count':required,
                    'evidence_ids':[f['evidence_id'] for f in rows],
                    'message':'多源印证声明未满足所称数量的不同发布方及原始出处；同文转载、多卡片或同站不同网页不足以证明来源独立。'})
            else:
                from industry_assertions import comparable_corroboration
                if not comparable_corroboration(rows, required, line):
                    issues.append({'code':'numeric_corroboration_not_comparable',
                        'evidence_ids':[f['evidence_id'] for f in rows],
                        'message':'不同发布方并不足以证明数值相互印证；所引指标须对应相同定义、地域、期间、单位、数值性质及列示值。'})
    from industry_claims import claim_contract_issues
    issues.extend(claim_contract_issues(text, facts))
    return list({json.dumps(issue, sort_keys=True, ensure_ascii=False): issue for issue in issues}.values())


def mark_unverified_numbers(section: str, facts: list[dict]) -> str:
    numeric = {f.get('evidence_id'): {'validation': f.get('numeric_validation') or {},
                                    'context': f.get('numeric_context') or {}} for f in facts}
    lines = []
    for line in section.splitlines():
        numbers = numeric_mentions(line)
        ids = re.findall(r'\bE-[A-Z0-9-]{6,}\b', line, flags=re.I)
        if numbers and '待核验' not in line and any(not any(numeric_supported(n, eid, numeric) for eid in ids) for n in numbers):
            line = re.sub(r'已验证|已核验', '待核验', line)
            note = '（数值口径待核验，不用于行业合计或评分）'
            if line.strip().startswith('|') and line.rstrip().endswith('|'):
                # Keep the annotation inside the last cell, never add a column.
                line = line.rstrip()[:-1].rstrip() + ' ' + note + ' |'
            else:
                line += ' ' + note
        lines.append(line)
    return '\n'.join(lines)


def annotate_fact(fact: dict, scope: dict) -> dict:
    item = dict(fact)
    from industry_fact_contracts import COMPANY_IDENTITY, company_identity_document, normalize_pdf_spacing, normalized_numeric_context
    from industry_grounding import agent_platform_migration_constraint, bairong_aicc_billing, diki_agent_cluster, idc_cloud_commercial_phase, idc_xwork_observation, idc_erm_deployment_comparison, jizhi_acquisition_closing, jizhi_acquisition_followup, issuer_market_observations, low_price_delivery_observation, minglue_yulian_sale, deployment_stage_measurements, reported_acquisition_valuation, sample_boundary, metric_endpoint_period, metric_period_region, shuyan_customer_renewals, zhipu_interim_agent_delivery_cost
    if (item.get('evidence_quote_verified') is True
            and idc_cloud_commercial_phase(item.get('evidence_quote') or '', item.get('source_url'))):
        item.update(module='商业模式与盈利逻辑', evidence_scope='segment_level')
    boundary = sample_boundary(item)
    if boundary:
        item.update(evidence_scope='representative_company', eligible_for_risk_scoring=False,
                    attribution_boundary=boundary, sample_boundary_reason=boundary)
    from industry_claims import public_source_type
    origin = public_source_type(item.get('source_url'))
    if origin == 'web_search' and str(item.get('source_url') or '').startswith(('http://', 'https://')) and (
            item.get('source_type') in {'government', 'regulatory', 'court', 'filing'} or item.get('source_grade') == 'A'):
        item['source_type'] = origin
        item['source_grade'] = 'C'
        item['source_classification_warning'] = '标题或正文不能证明官方来源，按实际域名降级。'
    if (item.get('cleaning_method') == 'llm' and item.get('evidence_quote_verified') is True
            and item.get('evidence_quote') and (item.get('numeric_context') or numeric_mentions(str(item.get('fact') or '')))):
        quote = str(item['evidence_quote']).strip()
        if quote != str(item.get('fact') or '').strip():
            item['original_model_fact'] = item.get('original_model_fact') or item.get('fact')
            item['fact'] = quote
            item['grounding_status'] = 'numeric_source_quote'
    blob = ' '.join(str(item.get(key) or '') for key in ('fact', 'evidence_quote', 'source_title'))
    if item.get('cleaning_method')=='industry_rule' and item.get('evidence_quote_verified') is True:
        blob += ' '+str(item.get('scope_anchor_quote') or '')
    declared = str(item.get('scope_match') or '')
    from industry_source_quality import focus_terms, mentions_focus, personified_interaction_clause
    names = [scope.get('industry_name'), *scope.get('segments', []), *scope.get('named_companies', []),
             *(term for term in focus_terms(scope) if not term.isascii())]
    actual_match = any(str(name).lower().replace(' ', '') in blob.lower().replace(' ', '') for name in names if name)
    if item.get('evidence_quote_verified') is True:
        actual_match |= personified_interaction_clause(item.get('evidence_quote'), item.get('source_url'), scope)
    if (item.get('company_role') == 'requested_due_diligence' and item.get('company_name') in scope.get('named_companies', [])
            and item.get('evidence_quote_verified') is True and item.get('evidence_scope') == 'representative_company'
            and company_identity_document(item.get('source_url'), item.get('source_title'))
            and re.search(COMPANY_IDENTITY, str(item.get('evidence_quote') or ''))):
        actual_match = True
    if (item.get('evidence_quote_verified') is True and item.get('module') == '投融资与资本市场'
            and (item.get('numeric_context') or {}).get('listed_issuer')):
        from industry_grounding import listed_offer_proceeds
        actual_match |= bool(listed_offer_proceeds(str(item.get('evidence_quote') or ''), item.get('source_url'),
                                                   item.get('company_name')))
    if (item.get('evidence_quote_verified') is True and 'agent' in focus_terms(scope)
            and item.get('source_url') == 'https://agentspro.cn/about/' and item.get('publisher') == '未来式智能'
            and str(item.get('evidence_quote') or '').startswith('完成 Pre-A 轮融资')):
        actual_match = True
    if (item.get('evidence_quote_verified') is True and 'agent' in focus_terms(scope)
            and item.get('publisher') == '前瞻产业研究院' and str(item.get('source_url') or '').startswith('https://www.qianzhan.com/')
            and '中国人工智能代理的融资地域分布' in (item.get('evidence_quote') or '')):
        actual_match = True
    if (item.get('evidence_quote_verified') is True and 'agent' in focus_terms(scope)
            and item.get('publisher') == 'IDC' and str(item.get('source_url') or '').startswith('https://www.idc.com/')
            and '业务定义和测试样例，并完整参与了结果验证' in (item.get('evidence_quote') or '')):
        actual_match = True
    if (item.get('evidence_quote_verified') is True and (item.get('numeric_context') or {}).keys() & {'issuer_product_margin', 'issuer_product_revenue'}
            and (not focus_terms(scope) and re.search(r'智能[体體]|\bagents?\b', str(scope.get('industry_name') or ''), re.I)
                 or 'agent' in focus_terms(scope))):
        from industry_grounding import issuer_product_financials
        actual_match |= bool(issuer_product_financials(item.get('evidence_quote') or '', item.get('source_url')))
    if (item.get('evidence_quote_verified') is True and 'agent' in focus_terms(scope)
            and (item.get('numeric_context') or {}).get('agent_equity_financing')):
        from industry_grounding import agent_equity_financing
        actual_match |= bool(agent_equity_financing(item.get('evidence_quote') or '', item.get('source_url')))
    from industry_fact_contracts import completed_capital_event
    if (item.get('cleaning_method') == 'industry_rule' and item.get('evidence_quote_verified') is True
            and item.get('module') == '投融资与资本市场'):
        quote = str(item.get('evidence_quote') or '')
        anchor = str(item.get('scope_anchor_quote') or '')
        event_subject = re.search(r'^To date, ([\w -]+) has completed both its Series', quote)
        if completed_capital_event(quote) and event_subject and anchor.startswith(event_subject[1] + ' is '):
            actual_match |= mentions_focus(anchor, scope)
    if (item.get('evidence_quote_verified') is True and (item.get('numeric_context') or {}).get('disclosed_private_round')
            and mentions_focus('企业级智能体', scope)):
        from industry_grounding import disclosed_private_round
        actual_match |= bool(disclosed_private_round(item.get('evidence_quote') or '', item.get('source_url')))
    if (item.get('evidence_quote_verified') is True and (item.get('numeric_context') or {}).keys() & {'financing_sample', 'diki_domestic_agent_count', 'xiniu_agent_financing_events'}
            and mentions_focus('AI Agent', scope)):
        from industry_grounding import diki_domestic_agent_count, financing_sample_share, xiniu_agent_financing_events
        quote, url = item.get('evidence_quote') or '', item.get('source_url')
        actual_match |= bool(financing_sample_share(quote, url) or diki_domestic_agent_count(quote, url)
                             or xiniu_agent_financing_events(quote, url))
    if item.get('evidence_quote_verified') is True and mentions_focus('AI Agent', scope):
        from industry_grounding import framework_measurements, hkex_specialist_lockup, issuer_listing_observation, skadden_listing_lockup_sample, listing_price_evidence
        quote, url = item.get('evidence_quote') or '', item.get('source_url')
        actual_match |= bool(scope.get('capital_market') in {'full', 'summary'}
                             and (hkex_specialist_lockup(quote, url) or skadden_listing_lockup_sample(quote, url)
                                  or listing_price_evidence(quote, url) or issuer_market_observations(quote, url)))
        actual_match |= bool(framework_measurements(quote, url) or jizhi_acquisition_closing(quote, url) or diki_agent_cluster(quote, url) or idc_xwork_observation(quote, url)
                             or deployment_stage_measurements(quote, url) or agent_platform_migration_constraint(quote, url)
                             or zhipu_interim_agent_delivery_cost(quote, url) or reported_acquisition_valuation(quote, url) or jizhi_acquisition_followup(quote, url) or minglue_yulian_sale(quote, url)
                             or issuer_listing_observation(quote, url) or low_price_delivery_observation(quote, url) or shuyan_customer_renewals(quote, url)
                             or idc_erm_deployment_comparison(quote, url) or bairong_aicc_billing(quote, url))
    if declared not in {'out_of_scope', 'ambiguous', 'uncertain'}:
        item['scope_match'] = 'in_scope' if actual_match else 'uncertain'
    if any(str(segment).lower() in blob.lower() for segment in scope.get('excluded_segments', []) if segment):
        item['scope_match'] = 'out_of_scope'
    source_date = str(item.get('date') or item.get('fact_date') or '').strip()
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', source_date):
        try:
            if date.fromisoformat(source_date) > date.fromisoformat(scope['as_of_date']):
                item['scope_match'] = 'out_of_scope'
        except (ValueError, KeyError):
            pass
    if item['scope_match'] != 'in_scope':
        item['eligible_for_report'] = False
        item['eligible_for_risk_scoring'] = False
    if item.get('evidence_scope') == 'capital_market' and scope.get('capital_market') == 'none':
        item['eligible_for_report'] = False
        item['eligible_for_risk_scoring'] = False
    if isinstance(item.get('numeric_context'), dict):
        item['numeric_context'] = normalized_numeric_context(item['numeric_context'])
    if (item.get('cleaning_method') in {'industry_rule', 'llm'} and item.get('evidence_quote_verified') is True
            and isinstance(item.get('numeric_context'), dict)):
        context = item['numeric_context']
        quote = normalize_pdf_spacing(item.get('evidence_quote') or '')
        from industry_grounding import agent_collaboration_survey, compound_market_number, finance_agent_tender_watch, framework_measurements, deployment_stage_measurements, agent_enforcement_measurements, hkex_investor_lockup_periods, skadden_listing_lockup_sample, listing_price_evidence
        specialist_listing_metric = any(all(context.get(key) == value for key, value in row.items())
                              for row in (hkex_investor_lockup_periods(quote, item.get('source_url'))
                                          or skadden_listing_lockup_sample(quote, item.get('source_url'))
                                          or listing_price_evidence(item.get('evidence_quote') or '', item.get('source_url'))
                                          or issuer_market_observations(item.get('evidence_quote') or '', item.get('source_url'))))
        benchmark_row = any(all(context.get(key) == value for key, value in row.items())
                            for row in framework_measurements(quote, item.get('source_url')))
        enforcement_count = any(all(context.get(key) == value for key, value in row.items())
                                for row in agent_enforcement_measurements(quote, item.get('source_url')))
        collaboration_sample = any(all(context.get(key) == value for key, value in row.items())
                                   for row in agent_collaboration_survey(quote, item.get("source_url")))
        deployment_sample = any(all(context.get(key) == value for key, value in row.items())
                                for row in deployment_stage_measurements(quote, item.get('source_url')))
        renewal_sample = any(all(context.get(key) == value for key, value in row.items())
                             for row in shuyan_customer_renewals(quote, item.get('source_url')))
        tender_sample = any(all(context.get(key) == value for key, value in row.items())
                            for row in finance_agent_tender_watch(quote, item.get('source_url')))
        compound = compound_market_number(quote, context.get('metric'), context.get('value'), str(context.get('unit') or ''))
        if not context.get('definition'):
            from industry_grounding import growth_definition
            context['definition'] = (compound['definition'] if compound else growth_definition(
                quote, context.get('metric'), context.get('value'), str(context.get('unit') or '')))
        nature = local_forecast_attribute(quote, str(context.get('metric') or ''),
                                          context.get('value'), str(context.get('unit') or ''))
        if nature is not None:
            context['is_forecast'] = nature
        # Chart footnotes can label a named year after several plotted values.
        # Preserve that warning without guessing which unlabeled value pairs.
        years = set(re.findall(r'20\d{2}', str(context.get('period') or '')))
        for note in re.finditer(r'(20\d{2})\s*年?(?:数据)?\s*(?:为|系|是)\s*(?:预估|预测|预计|估计|目标)值?', quote):
            if years == {note[1]}:
                context['is_forecast'] = True
        local_period, local_region = metric_period_region(quote, str(context.get('metric') or ''), context.get('value'), str(context.get('unit') or ''))
        if local_region and not specialist_listing_metric:
            context['geography'] = local_region
        # A cutoff year or publication year is not the metric's statistical year.
        claimed_years = re.findall(r'20\d{2}',str(context.get('period') or ''))
        if (claimed_years and not (collaboration_sample or deployment_sample or enforcement_count or benchmark_row
                                      or (specialist_listing_metric and context.get('listed_placing_observation')))
                and any(y not in str(item.get('evidence_quote') or '') for y in claimed_years)):
            context['period'] = ''
            item['period_validation_warning'] = '数值引文未给出所填统计期，不能以报告截止日期补齐。'
        elif local_period and not (tender_sample or renewal_sample or deployment_sample or enforcement_count or specialist_listing_metric or context.get('agent_equity_financing') or context.get('diki_domestic_agent_count') or context.get('xiniu_agent_financing_events')) and (
                compound or not context.get('period') or len(set(claimed_years))==1):
            context['period'] = local_period
        if (re.fullmatch(r'20\d{2}-\d{2}-\d{2}', str(context.get('period') or ''))
                and str(context['period']) not in quote):
            context['period'] = str(context['period'])[:4] if str(context['period'])[:4] in quote else ''
            item['period_validation_warning'] = '引文未提供具体月日，仅保留可定位的年度，不补成年末日期。'
        if context.get('metric') == '板块涨幅':
            try:
                within_cutoff = date.fromisoformat(context['period']) <= date.fromisoformat(scope['as_of_date'])
            except (KeyError, TypeError, ValueError):
                within_cutoff = False
            if not within_cutoff:
                item.update(scope_match='out_of_scope', eligible_for_report=False, eligible_for_risk_scoring=False)
        from industry_passages import numeric_temporal_attribute
        if (numeric_temporal_attribute(quote, str(context.get('metric') or ''), context.get('value'), str(context.get('unit') or '')) == 'estimate'
                and scope.get('as_of_date') and str(context.get('period') or '')[:4] > str(scope['as_of_date'])[:4]):
            context['is_forecast'] = True
    identity = str(item.get('source_url') or '') + '\n' + str(item.get('fact') or '')
    if item.get('cleaning_method') == 'industry_rule':
        identity += '\nindustry_rule\n' + json.dumps(item.get('numeric_context') or {}, sort_keys=True, ensure_ascii=False)
    elif item.get('cleaning_method') == 'llm' and item.get('numeric_context') and item.get('evidence_quote_verified') is True:
        identity += '\nllm_numeric_quote\n' + json.dumps(item.get('numeric_context') or {}, sort_keys=True, ensure_ascii=False)
    item['evidence_id'] = 'E-' + hashlib.sha256(identity.encode()).hexdigest()[:12].upper()
    numeric = item.get('numeric_context') if isinstance(item.get('numeric_context'), dict) else {}
    numerical = bool(numeric or numeric_mentions(blob)
                     or re.search(r'\d[\d,.]*\s*(?:亿|万|CAGR|PE|PB|PS)', numeric_scan_text(blob), re.I))
    if numerical:
        from industry_grounding import agent_collaboration_survey, agent_equity_financing, agent_product_market_base, agent_roi_survey, attributed_submarket_shares, disclosed_private_round, financing_sample_share, framework_measurements, issuer_metrics, issuer_product_financials, listed_offer_proceeds, modeled_chain_shares, predicted_service_agent_adoption, raas_project_sample, non_robotic_agent_history, diki_domestic_agent_count, industrial_agent_concentration, deployment_stage_measurements, reported_acquisition_valuation, agent_enforcement_measurements, cio_deployment_survey, finance_agent_tender_watch, shuyan_customer_renewals, xiniu_agent_financing_events, hkex_investor_lockup_periods, minglue_yulian_sale, skadden_listing_lockup_sample, listing_price_evidence
        metric_rows = (issuer_metrics(str(item.get('evidence_quote') or ''), item.get('source_url'),
                                       item.get('company_name'))
                        if item.get('company_role') == 'requested_due_diligence'
                        and item.get('company_name') in scope.get('named_companies', []) else [])
        issuer_perimeter = any(all(numeric.get(key) == value for key, value in row.items()) for row in metric_rows)
        benchmark_metrics = framework_measurements(str(item.get('evidence_quote') or ''), item.get('source_url'))
        known_benchmark = any(all(numeric.get(key) == value for key, value in row.items()) for row in benchmark_metrics)
        offering_rows = listed_offer_proceeds(str(item.get('evidence_quote') or ''), item.get('source_url'), item.get('company_name'))
        offer_perimeter = (item.get('evidence_scope') in {'capital_market', 'representative_company'}
                           and any(all(numeric.get(key) == value for key, value in row.items()) for row in offering_rows))
        product_perimeter = (item.get('evidence_scope') == 'representative_company'
                            and any(all(numeric.get(key) == value for key, value in row.items())
                                    for row in issuer_product_financials(str(item.get('evidence_quote') or ''), item.get('source_url'))))
        financing_perimeter = (item.get('evidence_scope') == 'capital_market'
                               and any(all(numeric.get(key) == value for key, value in row.items())
                                       for row in agent_equity_financing(item.get('evidence_quote') or '', item.get('source_url'))))
        deployment_perimeter = any(all(numeric.get(key) == value for key, value in row.items())
                                   for row in deployment_stage_measurements(
                                       item.get('evidence_quote') or '', item.get('source_url')))
        renewal_perimeter = any(all(numeric.get(key) == value for key, value in row.items())
                                for row in shuyan_customer_renewals(item.get('evidence_quote') or '', item.get('source_url')))
        required = ('metric', 'unit', 'period', 'definition') + (
            () if (renewal_perimeter or issuer_perimeter or known_benchmark or offer_perimeter or product_perimeter
                   or financing_perimeter or deployment_perimeter) else ('geography',))
        missing = [key for key in required if not numeric.get(key)]
        if numeric.get('value') is None or isinstance(numeric.get('value'), bool) or numeric.get('value') == '':
            missing.append('value')
        if not item.get('source_url'):
            missing.append('source_url')
        enforcement_count = any(all(numeric.get(key) == value for key, value in row.items())
                                for row in agent_enforcement_measurements(item.get('evidence_quote') or '', item.get('source_url')))
        listing_perimeter = (item.get('evidence_scope') == 'capital_market'
                             and scope.get('capital_market') in {'full', 'summary'}
                             and any(all(numeric.get(key) == value for key, value in period.items())
                                     for period in (hkex_investor_lockup_periods(item.get('evidence_quote') or '', item.get('source_url'))
                                                    or skadden_listing_lockup_sample(item.get('evidence_quote') or '', item.get('source_url'))
                                                    or listing_price_evidence(item.get('evidence_quote') or '', item.get('source_url')))))
        verified_hk_share_sale = (item.get('evidence_scope') == 'representative_company'
                                  and scope.get('capital_market') in {'full', 'summary'}
                                  and any(all(numeric.get(key) == value for key, value in row.items())
                                          for row in minglue_yulian_sale(item.get('evidence_quote') or '', item.get('source_url'))))
        issuer_market_perimeter = (item.get('evidence_scope') == 'representative_company'
                             and scope.get('capital_market') in {'full', 'summary'}
                             and any(all(numeric.get(key) == value for key, value in row.items())
                                     for row in issuer_market_observations(item.get('evidence_quote') or '', item.get('source_url'))))
        if numeric.get('geography') and scope.get('geography'):
            aliases = {'中国': '中国大陆', 'china': '中国大陆', 'mainlandchina': '中国大陆',
                       'usa': '美国', 'unitedstates': '美国', 'us': '美国', 'europe': '欧洲', 'eu': '欧盟'}
            def region_key(value):
                key = re.sub(r'\s+', '', str(value)).lower()
                return aliases.get(key, key)
            requested, actual = region_key(scope['geography']), region_key(numeric['geography'])
            within_region = actual in requested or (enforcement_count and actual == '上海' and requested == '中国大陆')
            within_region = within_region or ((listing_perimeter or verified_hk_share_sale or issuer_market_perimeter) and actual == '香港' and requested == '中国大陆')
            if not any(word in requested for word in ('全球', 'global', 'worldwide')) and not within_region:
                missing.append('geography_scope_match')
        period_years = re.findall(r'20\d{2}', str(numeric.get('period') or ''))
        if 'is_forecast' in numeric and not isinstance(numeric['is_forecast'], bool):
            missing.append('is_forecast_boolean')
        expected_number = number_key(str(numeric.get('value', '')) + str(numeric.get('unit', '')))
        if expected_number is None and not listing_perimeter and numeric.get('value') is not None:
            missing.append('unsupported_numeric_unit')
        grounded = item.get('cleaning_method') in {'industry_rule', 'llm'}
        if grounded and item.get('evidence_quote_verified') is not True:
            missing.append('unverified_evidence_quote')
        attributed_share = any(all(numeric.get(key) == value for key, value in row.items())
                               for row in attributed_submarket_shares(str(item.get('evidence_quote') or ''), item.get('source_url')))
        verified_composition = any(all(numeric.get(key) == value for key, value in row.items())
                                   for row in modeled_chain_shares(str(item.get('evidence_quote') or ''),
                                                                  item.get('source_url')))
        quote = str(item.get('evidence_quote') or '')
        origin_url = item.get('source_url')
        from industry_grounding import dingjie_acquisition_payments, jizhi_acquisition_followup
        scoped_numeric = (dingjie_acquisition_payments(quote, origin_url) or jizhi_acquisition_followup(quote, origin_url) or minglue_yulian_sale(quote, origin_url)
                          or financing_sample_share(quote, origin_url) or predicted_service_agent_adoption(quote, origin_url)
                          or disclosed_private_round(quote, origin_url)
                          or agent_product_market_base(quote, origin_url)
                          or agent_collaboration_survey(quote, origin_url) or raas_project_sample(quote, origin_url)
                          or non_robotic_agent_history(quote, origin_url)
                          or diki_domestic_agent_count(quote, origin_url) or industrial_agent_concentration(quote, origin_url)
                          or agent_roi_survey(quote, origin_url, item.get('published_date'))
                          or agent_enforcement_measurements(quote, origin_url) or xiniu_agent_financing_events(quote, origin_url)
                          or cio_deployment_survey(quote, origin_url) or finance_agent_tender_watch(quote, origin_url)
                          or reported_acquisition_valuation(quote, origin_url) or shuyan_customer_renewals(quote, origin_url)
                          or hkex_investor_lockup_periods(quote, origin_url) or skadden_listing_lockup_sample(quote, origin_url)
                          or listing_price_evidence(quote, origin_url)
                          or issuer_market_observations(item.get('evidence_quote') or '', origin_url))
        reported_sample = deployment_perimeter or any(all(numeric.get(key) == value for key, value in row.items()) for row in scoped_numeric)
        if expected_number is not None:
            grounded = item.get('cleaning_method') in {'industry_rule', 'llm'}
            evidence = str(item.get('evidence_quote') or '') if grounded else str(item.get('fact') or '') + ' ' + str(item.get('evidence_quote') or '')
            evidence = normalize_pdf_spacing(evidence)
            quote_numbers = numeric_mentions(evidence)
            verified_quantity = reported_sample and (numeric.get('disclosed_private_round') or numeric.get('minglue_yulian_sale'))
            if not (verified_quantity or known_benchmark) and not any(number_key(n) == expected_number for n in quote_numbers):
                missing.append('value_not_in_evidence_quote')
            if grounded and not (known_benchmark or attributed_share or offer_perimeter or verified_composition or reported_sample or financing_perimeter or product_perimeter
                                 or issuer_perimeter and numeric.get('comparator') == '<'):
                anchor = re.sub(r'\s+', '', str(numeric.get('metric') or ''))
                compact_quote = re.sub(r'\s+', '', evidence)
                if anchor not in compact_quote:
                    for name in [*names, numeric.get('geography')]:
                        if name:
                            anchor = anchor.replace(re.sub(r'\s+', '', str(name)), '')
                if anchor and anchor not in compact_quote:
                    missing.append('metric_not_in_evidence_quote')
                elif anchor:
                    # The matching value must follow this metric, without a different
                    # number intervening. A shared sentence is not shared attribution.
                    paired = False
                    for metric_match in re.finditer(re.escape(anchor), compact_quote):
                        tail = compact_quote[metric_match.end():]
                        next_number = re.search(NUMBER_PATTERN, tail)
                        if (next_number and next_number.start() <= 60
                                and not re.search(r'[。；;]', tail[:next_number.start()])
                                and number_key(next_number.group()) == expected_number):
                            paired = True
                            break
                    if not paired:
                        from industry_grounding import compound_market_number
                        value, unit = numeric['value'], str(numeric['unit'])
                        if not (compound_market_number(compact_quote, anchor, value, unit)
                                or metric_endpoint_period(compact_quote, anchor, value, unit)):
                            missing.append('metric_value_not_paired')
        cutoff = str(scope.get('as_of_date') or '')
        if period_years and cutoff and numeric.get('is_forecast') is not True and max(period_years) > cutoff[:4]:
            missing.append('period_after_cutoff')
        item['numeric_validation'] = {'passed': not missing, 'missing_fields': missing}
        if missing:
            item['eligible_for_risk_scoring'] = False
            item['attribution_boundary'] = '数值口径不完整，按原来源摘录并标注待核验；不用于合计、增长计算或评分。'
    if item.get('evidence_scope') == 'representative_company':
        item['eligible_for_risk_scoring'] = False
    return item


def restore_delivery_section_packages(payload: dict, diagnostic: dict) -> dict:
    """Resolve the writer's saved selection from the same fact snapshot without reranking."""
    by_id = {f['evidence_id']: f for f in payload.get('facts', [])
             if isinstance(f, dict) and f.get('evidence_id') and f.get('eligible_for_report') is not False}
    selections = diagnostic.get('chapter_evidence_ids')
    if not isinstance(selections, dict):
        return {}
    packages = {}
    for chapter, ids in selections.items():
        if (not str(chapter).isdigit() or not isinstance(ids, list)
                or any(not isinstance(eid, str) or eid not in by_id for eid in ids)):
            return {}
        packages[int(chapter)] = {'facts': [by_id[eid] for eid in ids]}
    return packages


def append_evidence_index(report: str, payload: dict, outline: list, packages: dict | None = None) -> tuple[str, dict]:
    """Index the same evidence packages that writers received, including valid reuse."""
    rows = []
    compact = bool(payload.get('fact_contract_version'))
    indexed = {}
    referenced = set()
    cited_ids = set()
    chapter_ids = {}
    facts = [f for f in payload.get('facts', []) if isinstance(f, dict)]
    originals = {f.get('evidence_id'): f for f in facts if f.get('evidence_id')}
    total_sources = {f.get('source_url') for f in facts if f.get('eligible_for_report') is not False and f.get('source_url')}
    for index, (title, requirements) in enumerate(outline, 1):
        if index == 15:
            continue
        package = (packages or {}).get(index)
        if isinstance(package, str):
            try:
                package = json.loads(package)
            except ValueError:
                package = None
        selected = package.get('facts', []) if isinstance(package, dict) else select_chapter_evidence(payload, title, requirements)['facts']
        chapter_ids[index] = [f.get('evidence_id') for f in selected if f.get('evidence_id')]
        chapter_match = re.search(rf'(?ms)^##\s*{index}[.、．][^\n]*\n(.*?)(?=^##\s*\d+[.、．]|\Z)', report)
        mentioned = set(re.findall(r'\bE-[A-Z0-9-]{6,}\b', chapter_match[1], re.I)) if chapter_match else set()
        if index in {1, 14, 16}:
            # The final summary, risk assessment and verification tasks can
            # cite reviewable facts outside the original writing packages.
            selected = [f for f in facts if f.get('evidence_id') in mentioned and f.get('eligible_for_report') is not False
                        and (index == 14 or (f.get('scope_match') == 'in_scope'
                             and (f.get('provenance') or {}).get('locator', {}).get('status') == 'verified'))]
            chapter_ids[index] = [f['evidence_id'] for f in selected]
        for fact in selected:
            eid = str(fact.get('evidence_id') or '')
            url = str(fact.get('source_url') or '')
            if not eid or not url or not url.startswith(('https://', 'http://', 'structured://')):
                continue
            cited_ids.add(eid)
            if eid not in mentioned:
                continue
            def cell(value):
                return re.sub(r'\s+', ' ', str(value or '待标注')).replace('|', '/')[:160]
            record = indexed.setdefault(eid, {'fact': {**originals.get(eid, {}), **fact}, 'chapters': set(), 'url': url})
            record['chapters'].add(index)
            referenced.add(url)
    compact_groups = {}
    for eid, record in indexed.items():
        fact = record['fact']
        locator = ((fact.get('provenance') or {}).get('locator') or {})
        from industry_grounding import display_source_title, source_markdown_link
        title = fact.get('source_display_title') or fact.get('source_title')
        publication = cell(fact.get('published_date') or fact.get('date') or fact.get('fact_date') or '日期待核验')
        numeric_context = fact.get('numeric_context') or {}
        if compact:
            support_chapters = record['chapters'] - {16}
            if not support_chapters:
                continue  # Candidate references live with the verification tasks.
            group = compact_groups.setdefault(record['url'], {
                'title': title, 'publication': publication, 'ids': [], 'chapters': set(), 'weekly': False,
            })
            if group['publication'] == '日期待核验' and publication != '日期待核验':
                group.update(title=title, publication=publication)
            group['ids'].append(eid)
            group['chapters'].update(support_chapters)
            group['weekly'] |= bool(numeric_context.get('hkex_cohort_weekly_observation'))
        else:
            derived_cohort = numeric_context.get('hkex_fixed_cohort_price_summary') and numeric_context.get('value_nature') == 'derived'
            location_label = '复算摘录位置' if derived_cohort else '原文位置'
            location = (f'{location_label}：{locator.get("start")}–{locator.get("end")}'
                        if locator.get('status') == 'verified' else '原文定位待核验')
            version = str(locator.get('body_version_id') or ('sha256:'+locator['body_sha256'] if locator.get('body_sha256') else '正文版本待核验'))
            source = cell(display_source_title(title)) + '<br>' + record['url'] + '<br>发布：' + publication + '<br>' + location + ' / ' + version
            chapters = '、'.join(str(n) for n in sorted(record['chapters']))
            from industry_assertions import reader_evidence_excerpt
            from urllib.parse import urlsplit
            excerpt = reader_evidence_excerpt(fact)
            rows.append(f'| {eid}（第{chapters}章） | {source} | {cell(excerpt or "完整原文见定位；本摘录不足以单独形成判断，待核验。")} | {cell(fact.get("publisher") or fact.get("provider") or urlsplit(record["url"]).hostname or fact.get("source_type") or "保存来源正文")} / {cell(fact.get("source_grade"))} |')
    if compact_groups:
        from industry_grounding import HKEX_18C_FRIDAY_SERIES_LINKS, display_source_title, source_markdown_link
        for url, group in compact_groups.items():
            source = source_markdown_link(display_source_title(group['title'], limit=52), url)
            if group['publication'] != '日期待核验':
                source += ' · ' + group['publication']
            if group['weekly']:
                source += '<br>港交所收市日报：' + '、'.join(
                    f'[{day[5:]}]({daily_url})' for day, daily_url in HKEX_18C_FRIDAY_SERIES_LINKS.items())
            chapters = '、'.join(map(str, sorted(group['chapters'])))
            rows.append(f'| {source} | {" ".join(group["ids"])} | {chapters} |')
    lines = ['## 15. 信息来源（自动生成审计索引）', '',
             '本索引列出章节正文实际引用且属于对应证据包的事实编号；同一来源的不同事实可支持多个章节。', '',
             '第16章的候选原文链接用于安排核验，不表示其已支持风险评分或事实结论。', '',
             '| 证据编号及支持章节 | 原始来源与定位 | 信息点 | 获取方式与信源等级 |',
             '| --- | --- | --- | --- |', *rows, '',
             f'> 已纳入章节证据包的唯一来源：{len(referenced)} / 清洗事实库可追溯来源：{len(total_sources)}。', '']
    if compact:
        lines = ['## 15. 信息来源（自动生成审计索引）', '',
                 '点击来源可查看原文。逐条原文位置和存档指纹见本报告的清洗事实库及结论证据台账。', '',
                 '第16章待核验的候选资料见任务材料索引。', '',
                 '| 原始来源与发布日期 | 证据编号 | 章节 |', '| --- | --- | --- |', *rows, '',
                 f'> 正文及核验任务实际引用来源：{len(referenced)}；来源数量不等于研究独立性。', '']
    if not rows:
        lines.insert(3, '本次未形成可引用来源，报告需复核并补充研究。')
    pattern = r'(?ms)^##\s*15[.、．][^\n]*\n.*?(?=^##\s*16[.、．]|\Z)'
    updated, count = re.subn(pattern, lambda _: '\n'.join(lines) + '\n', report)
    if count == 0:
        marker = re.search(r'(?m)^##\s*16[.、．]', report)
        position = marker.start() if marker else len(report)
        before = report[:position].rstrip()
        updated = (before + '\n\n' if before else '') + '\n'.join(lines) + '\n' + report[position:]
    return updated, {'referenced_sources': len(referenced), 'total_fact_sources': len(total_sources),
                     'evidence_ids': sorted(cited_ids), 'chapter_evidence_ids': chapter_ids,
                     'numeric_evidence': {f['evidence_id']: {'validation': f.get('numeric_validation') or {},
                                         'fact': str(f.get('fact', ''))[:900], 'context': f.get('numeric_context') or {},
                                         'evidence_quote': f.get('evidence_quote',''), 'source_title':f.get('source_title',''),
                                         'claim_type':f.get('claim_type'), 'module':f.get('module'),
                                         'date':f.get('date'), 'published_date':f.get('published_date'),
                                         'original_source_url':f.get('original_source_url'), 'original_publisher':f.get('original_publisher'),
                                         'publisher':f.get('publisher'),
                                         'source_url': f.get('source_url', ''), 'evidence_scope': f.get('evidence_scope'),
                                         'eligible_for_risk_scoring': f.get('eligible_for_risk_scoring')}
                                          for f in facts if f.get('evidence_id') in cited_ids}}


def delivery_errors(report: str, diagnostic: dict, scope: dict) -> list[str]:
    chapters = list(re.finditer(r'(?m)^##\s*(\d{1,2})[.、．]\s*[^\n]*', report))
    present = [int(match.group(1)) for match in chapters]
    errors = []
    if present != list(range(1, 17)):
        errors.append('行业报告目录必须为完整且不重复的16章。')
    valid = set(diagnostic.get('evidence_ids') or [])
    disabled = ({8, 9} if scope.get('capital_market') == 'none' else set()) | ({12} if not scope.get('named_companies') else set())
    cited_chapters = 0
    for position, match in enumerate(chapters):
        chapter = int(match.group(1))
        if chapter == 15:
            continue
        end = chapters[position + 1].start() if position + 1 < len(chapters) else len(report)
        body = report[match.end():end]
        body = re.split(r'(?m)^## (?:集中式待核验清单|报告编制说明)', body)[0]
        if chapter == 1 and summary_length(report[match.start():end]) > 600:
            errors.append('摘要正文超过600字，需要压缩并保留事实引用。')
        ids = set(re.findall(r'\bE-[A-Z0-9-]{6,}\b', body, flags=re.I))
        chapter_map = diagnostic.get('chapter_evidence_ids', {})
        allowed = set(chapter_map.get(chapter, chapter_map.get(str(chapter), [])) or [])
        if chapter in {1, 14}:
            allowed = valid
        missing = ids - allowed
        if missing:
            errors.append(f'第{chapter}章引用了不属于本章的证据编号：' + '、'.join(sorted(missing)))
        if ids & allowed and chapter < 15:
            cited_chapters += 1
        if chapter not in disabled and chapter != 16 and len(re.sub(r'\s+', '', body)) >= 120 and not ids & allowed:
            errors.append(f'第{chapter}章存在分析正文但缺少有效证据编号。')
        if chapter in {3, 4, 6, 7} and not ids & allowed:
            errors.append(f'核心第{chapter}章缺少有效政策、规模、竞争或技术证据。')
        if re.search(r'(?:不存在|没有|无)(?:任何)?(?:行业风险|监管风险|技术风险)', body):
            errors.append(f'第{chapter}章存在确定无风险的越界结论。')
        from text_integrity import text_issues
        if text_issues(body):
            errors.append(f'第{chapter}章存在乱码或缺字标记，需核对原文后重新编排。')
        # Candidate source titles are retrieval metadata, not report claims.
        # Their IDs remain subject to the chapter allow-list above.
        claim_body = re.split(r'(?m)^候选核验编号清单：',body,maxsplit=1)[0] if chapter == 16 else body
        from industry_delivery import risk_reference_bindings
        reference_bindings = risk_reference_bindings(claim_body, scope) if chapter == 14 else {}
        for line in claim_body.splitlines():
            if chapter == 16:
                line=re.sub(r'精选\d+/\d+个核验入口', '精选核验入口',line)
            if chapter == 14 and re.match(r'^本轮\d+个启用风险维度中',line.strip()):
                continue  # Deterministic assessment counts are not source statistics.
            line_ids = (set(re.findall(EVIDENCE_ID_PATTERN, line, re.I))
                        | reference_bindings.get(line, set())) & allowed
            numeric = diagnostic.get('numeric_evidence', {})
            cards = [{'evidence_id':eid, 'source_url':numeric.get(eid, {}).get('source_url', ''),
                      'evidence_scope':numeric.get(eid, {}).get('evidence_scope'),
                      'eligible_for_risk_scoring':numeric.get(eid, {}).get('eligible_for_risk_scoring'),
                      'fact':numeric.get(eid,{}).get('fact',''), 'evidence_quote':numeric.get(eid,{}).get('evidence_quote',''),
                      'source_title':numeric.get(eid,{}).get('source_title',''), 'claim_type':numeric.get(eid,{}).get('claim_type'),
                      'date':numeric.get(eid,{}).get('date'), 'published_date':numeric.get(eid,{}).get('published_date'),
                      'original_source_url':numeric.get(eid,{}).get('original_source_url'), 'original_publisher':numeric.get(eid,{}).get('original_publisher'),
                      'publisher':numeric.get(eid,{}).get('publisher'),
                      'numeric_context':numeric.get(eid, {}).get('context') or {},
                      'numeric_validation':numeric.get(eid, {}).get('validation') or {}} for eid in line_ids]
            from industry_answer_quality import without_document_titles
            checked_line = without_document_titles(line, cards)
            for issue in claim_semantic_issues(checked_line, cards):
                errors.append(f'第{chapter}章语义核验：' + issue['message'])
            numbers = numeric_mentions(checked_line)
            if not numbers:
                continue
            for number in numbers:
                supported = any(numeric_supported(number, eid, numeric) for eid in line_ids)
                if not supported and '待核验' not in line:
                    errors.append(f'第{chapter}章数值 {number} 缺少同一行的有效口径证据或待核验标注。')
        from industry_claims import table_completeness_issues
        for issue in table_completeness_issues(body):
            errors.append(f'第{chapter}章表格核验：'+issue['message'])
    if not valid or cited_chapters < 4:
        errors.append('至少四个研究章节需要引用有效事实，当前证据覆盖不足。')
    market_ids = set((diagnostic.get('chapter_evidence_ids') or {}).get(4,
                     (diagnostic.get('chapter_evidence_ids') or {}).get('4', [])))
    market_body = re.search(r'(?ms)^##\s*4[.、．][^\n]*\n(.*?)(?=^##\s*5[.、．]|\Z)', report)
    market_ids &= set(re.findall(r'\bE-[A-Z0-9-]{6,}\b', market_body[1], re.I)) if market_body else set()
    numeric = diagnostic.get('numeric_evidence') or {}
    if any(numeric_mentions(str(numeric.get(eid, {}).get('fact') or '')) for eid in market_ids):
        if not any(numeric.get(eid, {}).get('validation', {}).get('passed') is True for eid in market_ids):
            errors.append('市场规模章节尚无口径完整的数值证据，仅可作为待复核稿交付。')
    if '研究边界与口径' not in report:
        errors.append('缺少研究边界与口径。')
    bodies = {}
    for position, match in enumerate(chapters):
        chapter = int(match[1])
        if chapter == 15 or chapter in disabled:
            continue
        end = chapters[position+1].start() if position+1 < len(chapters) else len(report)
        body = re.split(r'(?m)^## (?:集中式待核验清单|报告编制说明)', report[match.end():end])[0]
        key = re.sub(r'\s+', '', body)
        if len(key) >= 120 and key in bodies:
            errors.append(f'第{chapter}章与第{bodies[key]}章正文完全重复，尚未完成各自章节任务。')
        bodies[key] = chapter
    return list(dict.fromkeys(errors))


def trace_snapshot(events: list[dict], limit: int = 2000) -> tuple[list[dict], dict]:
    """Keep individual industry events plus full-run counts when history is bounded."""
    rows = [dict(event) for event in events if isinstance(event, dict)]
    counts = {}
    for event in rows:
        key = str(event.get('status') or 'unknown')
        counts[key] = counts.get(key, 0) + 1
    actual = [row for row in rows if not row.get('heartbeat')]
    return rows[-limit:], {'total_event_count': len(rows), 'event_status_counts': counts,
                          'last_backend_event_timestamp': max((str(row.get('timestamp') or '') for row in actual), default=''),
                          'history_truncated': len(rows) > limit}


def balanced_risk_facts(facts: list[dict], limit: int = 60) -> list[dict]:
    from industry_evidence import evidence_requirements, fact_requirement_ids
    from industry_grounding import sample_boundary
    groups = {}
    for fact in facts:
        if not isinstance(fact, dict) or fact.get('eligible_for_risk_scoring') is False or fact.get('scope_match') != 'in_scope':
            continue
        if fact.get('evidence_scope') not in {'industry_level', 'segment_level', 'capital_market'}:
            continue
        if sample_boundary(fact):
            continue
        if (fact.get('module') == '竞争格局与代表企业'
                and not risk_fact_applicable(fact, '竞争格局与集中度风险')):
            continue
        groups.setdefault(fact.get('module') or '其他', []).append(fact)
    for rows in groups.values():
        rows.sort(key=lambda f: (f.get('claim_type') != 'source_excerpt',
                                 f.get('numeric_validation', {}).get('passed') is True,
                                 float(f.get('quality_score') or 0)), reverse=True)
        requirements = evidence_requirements([rows[0].get('module')])
        metric_ids = {id(f):set(fact_requirement_ids(f, requirements, True)) for f in rows}
        document_keys = {id(f):source_document_key(f.get('source_url', '')) for f in rows}
        ordered, covered, documents = [], set(), set()
        while rows and len(ordered) < limit:
            def rank(pair):
                index, fact = pair
                return (fact.get('claim_type') != 'source_excerpt',
                        bool(metric_ids[id(fact)] - covered),
                        bool(document_keys[id(fact)] and document_keys[id(fact)] not in documents),
                        (fact.get('numeric_context') or {}).get('is_forecast') is not True,
                        fact.get('numeric_validation', {}).get('passed') is True, -index)
            index, fact = max(enumerate(rows), key=rank)
            rows.pop(index); ordered.append(fact)
            covered.update(metric_ids[id(fact)])
            documents.add(document_keys[id(fact)])
        rows[:] = ordered + rows
    result = []
    offset = 0
    while len(result) < limit:
        items = [rows[offset] for rows in groups.values() if offset < len(rows)]
        if not items:
            break
        result.extend(items[:limit - len(result)])
        offset += 1
    return result
