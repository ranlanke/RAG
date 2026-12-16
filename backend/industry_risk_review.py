"""Bounded risk-reason correction followed by a fresh independent review.

The caller supplies the existing normalizer/repair role. No searches or IO run
here; a valid adverse verdict is never retried without a changed reason/basis.
"""
from collections import Counter
from copy import deepcopy
import os

from industry_reasoning import REVIEW_STATES, apply_risk_support, claim_id, fingerprint
from industry_research_stages import review_in_groups


def _claims(rows):
    result = []
    for row in rows:
        if row.get('score') is None:
            continue
        claim = {'question':row['name'], 'text':row.get('reason',''),
                 'evidence_ids':row.get('evidence_ids',[]), 'chapter':14}
        result.append({**claim, 'claim_id':claim_id(claim,14)})
    return result


def _request_limit():
    try:
        return max(1, min(6, int(os.getenv('INDUSTRY_RISK_REVIEW_MAX_REQUESTS', '5'))))
    except ValueError:
        return 5


def _merge_reviews(initial, revised, claims):
    """Keep earlier valid verdicts only for unchanged claim identities."""
    result = {**deepcopy(initial), 'attempts':initial['attempts']+revised['attempts'],
              'groups':deepcopy(initial['groups'])+deepcopy(revised['groups']),
              'max_requests':initial['max_requests']+revised['max_requests'],
              'shared_timeout_seconds':initial['shared_timeout_seconds']+revised['shared_timeout_seconds']}
    all_reviews = {**initial['reviews'], **revised['reviews']}
    current_ids = {c['claim_id'] for c in claims}
    result['reviews'] = {cid:review for cid,review in all_reviews.items() if cid in current_ids}
    submitted = set(initial['submitted_claim_ids']) | set(revised['submitted_claim_ids'])
    result['submitted_claim_ids'] = [c['claim_id'] for c in claims if c['claim_id'] in submitted]
    result['excluded_claim_ids'] = [c['claim_id'] for c in claims if c['claim_id'] not in submitted]
    result['exclusion_reasons'] = {cid:reason for cid,reason in
        {**initial['exclusion_reasons'],**revised['exclusion_reasons']}.items()
        if cid in current_ids and cid not in submitted}
    states = Counter(result['reviews'].get(c['claim_id'],{}).get('status','not_evaluated') for c in claims)
    count = {'total':len(claims), 'submitted':len(result['submitted_claim_ids']),
             'valid':sum(states[s] for s in REVIEW_STATES), 'supported':states['supported']}
    result.update(coverage_by_chapter={'14':count}, total_claim_count=count['total'],
                  submitted_claim_count=count['submitted'], valid_review_count=count['valid'],
                  supported_claim_count=count['supported'], pending_claim_count=count['total']-count['valid'],
                  review_state_counts=dict(states), packet_fingerprint=fingerprint([
                      group['packet_fingerprint'] for group in result['groups']]))
    result['retry_counts'] = {**initial.get('retry_counts',{}),**revised.get('retry_counts',{})}
    return result


def review_risk_assessment(result, facts, scope, invoke, repair):
    """Review every scored reason; correct semantic rejections at most once.

    Format/transport failures use the same bounded group recovery as chapters.
    The repair callback must normalize its output against retained facts. Only
    requested dimensions with a changed reason or evidence basis are accepted
    for a new review; successful/abstained dimensions cannot be overwritten.
    """
    def review_reason(prompt):
        return invoke(prompt + (
            '\n评分理由复核须区分来源记录与严重度判断。整改、限制分发或下架条款只支持所列主体和触发条件；'
            '特定行动的处置数量不能证明其他规则的实施结果或合规成本。'
            '份额数据可说明分母内的结构；若理由直接给集中程度分级，核对其判据，亦不能从份额直接推出准入门槛。'
            '卡片中经过绑定的原报标题及发布者可核验归属和市场对象，不能单凭标题补入规模、份额或新增因果判断。'
            '融资事件数量反映所引统计范围内的交易活跃度，核对估值、融资兑现和流动性是否另有证据。'
            '若资本理由仅就明确的上市退出路径写实际禁售范围、期限或受限股本，核对该限定范围。不得将未覆盖的行业估值和其他退出路径视作该理由已提出的命题。'
            '若理由只考察固定上市名单收市价相对于拆股调整后发行价，逐项核对观察日、名单、价格基准及对照关系。'
            '按收市价与认购价比较是价格差的条件判断。若仅说明账面差额，不要求解释股价变化的成因；如声称由上市路径导致下跌、影响流动性、发生实际退出损失或推广到范围之外，须另有直接证据。'
            '研究机构已明确描述的可观察障碍可作为所列细分范围内的风险依据；逐项核验其范围和后果，不要求增加总体市场趋势或其他维度前提。'
            '对超过120字的陈述，选一段含直接风险机制的连续文字。不要将并列事项压缩改写后当作原文引用。'
            '对每一种复核状态，凡引用whole_quote_allowed=true的卡片，quote只填ENTIRE_STATEMENT；'
            '其他卡片从statement逐字复制含限定条件的连续文字，不从其他字段抄录。'
        ))

    original_claims = _claims(result.get('dimensions',[]))
    current_names = {claim['question'] for claim in original_claims}
    initial = review_in_groups(original_claims, facts, review_reason, max_requests=_request_limit(), group_size=2)
    checked = apply_risk_support(result,initial,facts,scope)
    rejected = [row['name'] for row in checked.get('dimensions',[])
                if row['name'] in current_names and row.get('score') is None
                and row.get('unknown_cause')=='claim_support_rejected']
    if not rejected:
        return checked
    audit = {'attempted':True, 'attempts':1, 'requested_dimensions':rejected,
             'changed_dimensions':[], 'unchanged_dimensions':[], 'repaired_dimensions':[],
             'remaining_dimensions':rejected.copy(),
             'initial_rejections':{row['name']:deepcopy(row.get('validation_diagnostic',{}))
                for row in checked.get('dimensions',[]) if row['name'] in rejected}}
    checked.setdefault('validation_diagnostics',{})['support_repair'] = audit
    try:
        candidate = repair(deepcopy(checked))
    except Exception as exc:
        audit.update(status='repair_failed',error_type=type(exc).__name__)
        return checked
    if not isinstance(candidate,dict) or not isinstance(candidate.get('dimensions'),list):
        audit['status'] = 'invalid_repair_result'
        return checked
    audit['repair_diagnostic'] = deepcopy(candidate.get('validation_diagnostics',{}).get('repair',{}))
    before = {c['question']:c for c in original_claims}
    from industry_delivery import _assessed_dimension
    allowed = {f['evidence_id'] for f in facts if f.get('evidence_id')}
    counts = Counter(row['name'] for row in candidate['dimensions']
                     if isinstance(row,dict) and isinstance(row.get('name'),str))
    replacements = {}
    for row in candidate['dimensions']:
        if (not isinstance(row,dict) or not isinstance(row.get('name'),str)
                or row['name'] not in rejected or counts[row['name']]!=1):
            continue
        name = row['name']
        refs = row.get('evidence_ids')
        if (not isinstance(row.get('reason'),str) or not row['reason'].strip()
                or not isinstance(refs,list) or not refs
                or any(not isinstance(eid,str) for eid in refs) or len(set(refs))!=len(refs)
                or not _assessed_dimension(row) or not set(refs) <= allowed):
            continue
        if (str(row.get('reason','')).strip()==before[name]['text'].strip()
                and set(row['evidence_ids'])==set(before[name]['evidence_ids'])):
            audit['unchanged_dimensions'].append(name)
            continue
        replacements[name] = deepcopy(row)
        replacements[name].pop('unknown_cause',None)
        replacements[name].pop('claim_support_review',None)
        replacements[name].pop('validation_diagnostic',None)
    if not replacements:
        audit['status'] = 'no_valid_changed_reason'
        return checked
    audit['changed_dimensions'] = list(replacements)
    rows = []
    for row in checked['dimensions']:
        if row['name'] not in replacements:
            rows.append(row)
            continue
        replacement = replacements[row['name']]
        if 'input_selection' in row and 'input_selection' not in replacement:
            replacement['input_selection'] = deepcopy(row['input_selection'])
        rows.append(replacement)
    changed_claims = _claims(list(replacements.values()))
    revised = review_in_groups(changed_claims, facts, review_reason, max_requests=_request_limit(), group_size=2)
    claims = [c for c in original_claims if c['question'] not in replacements] + changed_claims
    combined = _merge_reviews(initial,revised,claims)
    combined['reason_repair_attempts'] = 1
    final = apply_risk_support({**checked,'dimensions':rows},combined,facts,scope)
    # Count a repair only after the new reasoning passes its independent check.
    audit = final['validation_diagnostics']['support_repair']
    audit['repaired_dimensions'] = [row['name'] for row in final['dimensions']
        if row['name'] in replacements and row.get('score') is not None
        and row.get('claim_support_review',{}).get('status')=='supported']
    audit['remaining_dimensions'] = [name for name in rejected if name not in audit['repaired_dimensions']]
    audit['status'] = 'complete' if not audit['remaining_dimensions'] else 'partial' if audit['repaired_dimensions'] else 'rejected'
    final['unknowns'] = [note for note in final.get('unknowns',[]) if not any(
        str(note).startswith(name+'：') for name in audit['repaired_dimensions'])]
    return final



def risk_check_inputs(facts):
    """Build the scoped observations and review context from current facts."""
    from industry_fact_contracts import chapter_admitted

    facts = [f for f in facts if isinstance(f, dict) and f.get('evidence_id') and f.get('fact_contract')]
    regulation = next((f for f in facts if chapter_admitted(f, 3)
                       and f['fact_contract'].get('source_role') == 'policy_primary'
                       and '须在进网检测中依据有关标准开展智能体适配验证' in (f.get('evidence_quote') or '')), None)
    distribution_rule = next((f for f in facts if chapter_admitted(f, 3)
                              and f['fact_contract'].get('source_role') == 'policy_primary'
                              and '对未完成适配验证的智能体应采取限期整改、下架处置等措施' in
                                  (f.get('evidence_quote') or '')), None)
    survey = next((f for f in facts if chapter_admitted(f, 4)
                   and (f.get('numeric_context') or {}).get('agent_roi_survey')
                   and f.get('numeric_validation', {}).get('passed')), None)
    collaboration = next((f for f in facts if f['fact_contract'].get('report_admitted')
                          and (f.get('numeric_context') or {}).get('agent_collaboration_survey')
                          and f.get('numeric_validation', {}).get('passed')), None)
    baseline = next((f for f in facts if f.get('publisher') == 'IDC'
                     and f['fact_contract'].get('report_admitted')
                     and '上线前后的业务基线计算增量' in (f.get('evidence_quote') or '')), None)
    platform_notice = next((f for f in facts if f.get('source_url', '').startswith('https://www.cac.gov.cn/')
                            and f.get('publisher') == '中央网信办'
                            and f['fact_contract'].get('report_admitted')
                            and '多个智能体封面、简介和生成对话中含有' in (f.get('evidence_quote') or '')
                            and '危害未成年人身心健康' in (f.get('evidence_quote') or '')), None)
    performance_billing = next((f for f in facts if f.get('source_url') ==
                                'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0831/2026083100416_c.pdf#page=29'
                                and f['fact_contract'].get('report_admitted')
                                and f['fact_contract'].get('sample_boundary')
                                and '通常按績效付費模式向客戶收費' in (f.get('evidence_quote') or '')), None)
    acquisition_decision = next((f for f in facts
                                 if f.get('source_url') == 'https://zfxxgk.ndrc.gov.cn/web/iteminfo.jsp?id=20623'
                                 and f.get('claim_type') == 'fact'
                                 and f['fact_contract'].get('report_admitted')
                                 and f['fact_contract'].get('observed_policy_action')), None)
    checks = [
        ('Manus 外资收购项目的安全审查处置决定', acquisition_decision,
         '国家发展改革委公布，外商投资安全审查工作机制办公室对外资收购Manus项目作出禁止投资决定，要求当事人撤销交易。'),
        ('终端适配', regulation, '预置智能体的终端在进网检测环节须完成适配验证。'),
        ('应用分发处置', distribution_rule, '工信部通知要求应用分发平台对未完成适配验证的在架智能体采取限期整改、下架等措施。'),
        ('平台内容治理', platform_notice, '中央网信办通报列举了网站平台智能体的有害内容问题，涉及封面、简介和生成对话。'),
        ('收益核算方法', baseline, 'IDC指出，应用收益需要通过上线前后的业务基线计算增量。'),
    ]
    if survey:
        value = survey['numeric_context']['value']
        checks.append(('收益核算障碍', survey,
                       f'在所引IDC受访企业样本中，{value}%的受访企业将ROI难量化列为规模化落地挑战。'))
    if collaboration:
        value = collaboration['numeric_context']['value']
        checks.append(('协作交接风险', collaboration,
                       f'阿里云2026年1至7月的开发者调查中，{value}%的受访者反馈多智能体协作中的状态与上下文衰减。'))
    checks.append(('按绩效收费样本', performance_billing, '明略科技披露，其若干智能体化营销服务通常按绩效付费模式收费。'))
    projects = next((f for f in facts if f['fact_contract'].get('report_admitted')
                     and (f.get('numeric_context') or {}).get('raas_project_sample')
                     and f.get('numeric_validation', {}).get('passed')), None)
    if projects:
        context = projects['numeric_context']
        checks.append(('按结果收费项目样本', projects,
                       f"艾瑞咨询统计的{context['period']}企业级智能体项目中，RaaS模式项目数占比约为{context['value']}%。"))
    market_values = {}
    for fact in facts:
        context = fact.get('numeric_context') or {}
        definition = context.get('definition')
        if (chapter_admitted(fact, 4) and fact.get('numeric_validation', {}).get('passed')
                and context.get('period') == '2025' and context.get('is_forecast') is False
                and context.get('unit') == '亿元' and context.get('metric') == '市场规模'
                and definition in {'中国智能体市场规模', '中国企业级AI智能体市场规模'}):
            market_values.setdefault((fact.get('publisher'), definition), fact)
    issuer_reports = [
        market_values.get(('赛迪顾问', '中国智能体市场规模')),
        market_values.get(('中国通信工业协会数据中心委员会', '中国企业级AI智能体市场规模')),
    ]
    claims = []
    if all(issuer_reports):
        overall, enterprise = issuer_reports
        values = [fact['numeric_context']['value'] for fact in issuer_reports]
        claim = {'question': '市场规模来源口径检查', 'chapter': 14,
                 'text': f'赛迪顾问披露的2025年中国智能体市场规模为{values[0]}亿元，白皮书发布方披露的2025年中国企业级AI智能体市场规模为{values[1]}亿元。两份披露的市场名称和范围各自保留，使用前需核对收入覆盖及测算定义。',
                 'evidence_ids': [overall['evidence_id'], enterprise['evidence_id']]}
        from industry_grounding import agent_market_definition_comparison
        definition_note = next((f for f in facts if f['fact_contract'].get('report_admitted')
                                and agent_market_definition_comparison(f.get('evidence_quote'), f.get('source_url'))), None)
        if definition_note:
            claim['text'] = (f'赛迪顾问披露的2025年中国智能体市场规模为{values[0]}亿元，'
                             f'白皮书发布方披露的2025年中国企业级AI智能体市场规模为{values[1]}亿元。'
                             '两份披露的市场范围不同，数值无法直接比较。')
            claim['evidence_ids'].append(definition_note['evidence_id'])
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    for question, fact, text in checks:
        if fact:
            claim = {'question': question, 'text': text, 'evidence_ids': [fact['evidence_id']], 'chapter': 14}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    adoption = {f['numeric_context']['metric']: f for f in facts
                if f['fact_contract'].get('report_admitted')
                and (f.get('numeric_context') or {}).get('openclaw_deployment_sample')
                and f.get('numeric_validation', {}).get('passed')}
    pilot = adoption.get('OpenClaw处于试点且少数团队试用的受访企业占比')
    rollout = adoption.get('OpenClaw统一部署或推动且多个部门在用的受访企业占比')
    if pilot and rollout and pilot['source_url'] == rollout['source_url']:
        claim = {'question': 'OpenClaw受访企业的试点和部署进度', 'chapter': 14,
                 'text': (f"在增长黑盒与网易智企的OpenClaw企业问卷中，{pilot['numeric_context']['value']}%"
                          f"的受访企业仍处于少数团队试点阶段，{rollout['numeric_context']['value']}%"
                          '的受访企业已统一部署或推动、并有多个部门使用。两项比例均为该问卷自报的采用阶段。'),
                 'evidence_ids': [pilot['evidence_id'], rollout['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    soe_stages = {ctx['metric']: f for f in facts
                  if f['fact_contract'].get('report_admitted') and f.get('numeric_validation', {}).get('passed')
                  and (ctx := f.get('numeric_context') or {}).get('soe_agent_deployment_sample')
                  and ctx.get('period') == '2026'}
    piloting = soe_stages.get('试点速赢阶段企业占比')
    promoting = soe_stages.get('全面推广阶段企业占比')
    if piloting and promoting and piloting['source_url'] == promoting['source_url']:
        claim = {
            'question': '爱分析央国企样本中试点和全面推广的阶段占比',
            'chapter': 14,
            'text': ('爱分析央国企智能体应用落地进展图显示，在2026年调研样本中，'
                     f"处于试点速赢阶段的企业占{piloting['numeric_context']['value']}%，"
                     f"处于全面推广阶段的企业占{promoting['numeric_context']['value']}%。"
                     '两项占比均按2026年图示样本计算。'),
            'evidence_ids': [piloting['evidence_id'], promoting['evidence_id']],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    for fact in facts:
        numeric = fact.get('numeric_context') or {}
        if (fact['fact_contract'].get('report_admitted') and numeric.get('reported_acquisition_valuation')
                and fact.get('numeric_validation', {}).get('passed')):
            target = '基智智能' if numeric['definition'].startswith('基智智能') else '数珩科技'
            claim = {'question': f'{target}收购样本的估值口径', 'chapter': 14,
                     'text': (f"并购材料载明，{numeric['period']}为评估基准日，"
                              f"{numeric['definition'].removesuffix('评估值')}估值为{numeric['value']}{numeric['unit']}。"),
                     'evidence_ids': [fact['evidence_id']]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    from industry_grounding import (agent_platform_migration_constraint, cdc_agent_upgrade_stage,
                                    hengwei_acquisition_plan_step, idc_xwork_observation, jizhi_acquisition_closing,
                                    idc_cloud_commercial_phase, idc_control_agent_observation,
                                    low_price_delivery_observation, public_tender_notice_stage, tencent_workbuddy_compute)
    from industry_grounding import BAIRONG_AICC_REVENUE, NATIONAL_AI_PRODUCT_ENFORCEMENT, SHANGHAI_AGENT_TAKEDOWNS_PHASE_TWO
    from industry_grounding import (DEEPZERO_ALLOTMENT_FLOAT, HAIZHI_VOLUNTARY_LOCKUP, MINGLUE_CORNERSTONE_LOCKUP,
                                    ZHIPU_LISTING_LOCKUP, issuer_listing_observation, skadden_listing_lockup_sample)
    for url, question in ((ZHIPU_LISTING_LOCKUP, '智谱发行股份的禁售对象'),
                          (HAIZHI_VOLUNTARY_LOCKUP, '海致科技基石投资者的禁售延长'),
                          (MINGLUE_CORNERSTONE_LOCKUP, '明略科技基石投资者的禁售范围'),
                          (DEEPZERO_ALLOTMENT_FLOAT, '深演智能公布的公众持股与预计不受出售限制的发售H股')):
        match = next((f for f in facts if f.get('source_url') == url and f['fact_contract'].get('report_admitted')
                      and issuer_listing_observation(f.get('evidence_quote') or '', url)), None)
        if match:
            claim = {'question': question, 'chapter': 14,
                     'text': issuer_listing_observation(match['evidence_quote'], url),
                     'evidence_ids': [match['evidence_id']]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    from industry_grounding import MINGLUE_YULIAN_LOCKUP

    yulian_lockup = next((f for f in facts if f.get('source_url') == MINGLUE_YULIAN_LOCKUP
                          and chapter_admitted(f, 14)), None)
    yulian_sale = next((f for f in facts if (f.get('numeric_context') or {}).get('minglue_yulian_sale')
                        and f.get('numeric_validation', {}).get('passed') and chapter_admitted(f, 14)), None)
    if yulian_lockup and yulian_sale:
        context = yulian_sale['numeric_context']
        claim = {'question': '明略科技上市前股东的禁售期和实际出售', 'chapter': 14,
                 'text': (f"{yulian_lockup['fact_contract']['statement']}"
                          f"该股东在港交所披露其于{context['period']}实际出售了"
                          f"{context['value']}股明略科技A类普通股。"),
                 'evidence_ids': [yulian_lockup['evidence_id'], yulian_sale['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    lockup_sample = next((f for f in facts if f['fact_contract'].get('report_admitted')
                          and f.get('numeric_validation', {}).get('passed')
                          and skadden_listing_lockup_sample(f.get('evidence_quote') or '', f.get('source_url'))), None)
    if lockup_sample:
        ratio = lockup_sample['numeric_context']['value']
        claim = {'question': '港股特专科技上市样本实际受禁售股份比例', 'chapter': 14,
                 'text': (f'世达律师事务所统计的港股特专科技上市样本剔除文远知行和星环科技后，'
                          f'上市时受禁售限制的总股本比例平均约为{ratio}%。'),
                 'evidence_ids': [lockup_sample['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    listing_prices = {
        ctx['metric']: f for f in facts if chapter_admitted(f, 14)
        and f.get('numeric_validation', {}).get('passed')
        and (ctx := f.get('numeric_context') or {}).get('skadden_listing_performance')
    }
    if listing_prices.keys() >= {'上市样本公司数', '股价低于发行价的公司数', '相对发行价的股价变动中位数'}:
        cohort = listing_prices['上市样本公司数']
        below = listing_prices['股价低于发行价的公司数']
        median = listing_prices['相对发行价的股价变动中位数']
        period = cohort['numeric_context']['period']
        if all(f['numeric_context']['period'] == period for f in (below, median)):
            claim = {'question': '港股第18C章上市样本的发行价后续表现', 'chapter': 14,
                     'text': (f"世达报告统计了{cohort['numeric_context']['definition']}，共{cohort['numeric_context']['value']}家。"
                              f"{period}，{below['numeric_context']['value']}家公司股价低于发行价，"
                              f"相对发行价的股价变动中位数为{median['numeric_context']['value']}%。"),
                     'evidence_ids': [f['evidence_id'] for f in (cohort, below, median)]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    placing_metrics = {
        (f.get('company_name'), ctx['metric']): f for f in facts if chapter_admitted(f, 14)
        and f.get('numeric_validation', {}).get('passed')
        and (ctx := f.get('numeric_context') or {}).get('listed_placing_observation')
    }
    placing_keys = [(issuer, metric) for issuer in ('智谱', 'MiniMax')
                    for metric in ('配售折让比例', '新增股份占扩大后股本比例')]
    if placing_metrics.keys() >= set(placing_keys):
        zai_terms, zai_completion, minimax_terms, minimax_completion = (
            placing_metrics[key] for key in placing_keys)
        comparison = []
        for terms, completion in ((zai_terms, zai_completion), (minimax_terms, minimax_completion)):
            terms_context = terms['numeric_context']
            completion_context = completion['numeric_context']
            comparison.append(
                f"{completion['company_name']}于{completion_context['period']}完成的港股配售，"
                f"配售价比协议前最后一个交易日同类股份的收市价低约{terms_context['value']}%，"
                f"所发新股约占配售完成时扩大后全部已发行股本的{completion_context['value']}%。")
        claim = {'question': '两笔已完成港股配售的发行折让与新增股本', 'chapter': 14,
                 'text': ''.join(comparison),
                 'evidence_ids': [placing_metrics[key]['evidence_id'] for key in placing_keys]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    deepexi_metrics = {(ctx['metric'], ctx['period']): fact for fact in facts
                       if fact.get('company_name') == '滴普科技' and chapter_admitted(fact, 14)
                       and fact.get('numeric_validation', {}).get('passed')
                       and (ctx := fact.get('numeric_context') or {}).get('listed_placing_observation')}
    for metric, periods, question, ending in (
        ('已完成配售每股H股价格', ('2026年5月28日', '2026年8月17日'), '滴普科技两笔已交割配售的每股融资价格', '港元'),
        ('配售折让比例', ('2026年5月20日', '2026年8月12日'), '滴普科技两笔配售的同类H股收市价折让', '%'),
    ):
        pair = [deepexi_metrics.get((metric, period)) for period in periods]
        if not all(pair):
            continue
        first, second = (fact['numeric_context']['value'] for fact in pair)
        text = (f'滴普科技两笔已完成的新H股配售，{periods[0]}每股配售价为{first}{ending}，'
                f'{periods[1]}每股配售价为{second}{ending}。' if ending == '港元'
                else f'滴普科技两笔新H股配售，以各自协议前最后交易日的同类H股收市价为基准，'
                f'相对{periods[0]}的收市价折让约{first}{ending}，相对{periods[1]}的收市价折让约{second}{ending}。')
        claim = {'question': question, 'chapter': 14, 'text': text,
                 'evidence_ids': [fact['evidence_id'] for fact in pair]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    cohort_rows = {}
    roster = None
    for fact in facts:
        ctx = fact.get('numeric_context') or {}
        if not (ctx.get('hkex_fixed_cohort_price_summary') and fact.get('numeric_validation', {}).get('passed')
                and chapter_admitted(fact, 14)):
            continue
        if ctx['metric'] == '第18C章上市公司数':
            roster = fact
        else:
            cohort_rows.setdefault(ctx['period'], {})[ctx['metric']] = fact
    for day, metrics in cohort_rows.items():
        weekly = metrics.get('六个周五收市价均低于拆股调整后发行价的公司数')
        if roster and weekly:
            claim = {
                'question': '第18C章固定名单的六个周五发行价对照', 'chapter': 14,
                'text': (f"港交所截至2026年三月底的第18C章上市公司名册共有{roster['numeric_context']['value']}家。"
                         f"根据原始配发公告、拆股资料及港交所日报复算，{day}，其中"
                         f"{weekly['numeric_context']['value']}家公司在六个周五的收市价均低于拆股调整后的发行价。"),
                'evidence_ids': [roster['evidence_id'], weekly['evidence_id']],
            }
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
        below = metrics.get('低于拆股调整后发行价的公司数')
        midpoint = metrics.get('相对拆股调整后发行价的收市价变动中位数')
        if not (roster and below and midpoint):
            continue
        claim = {
            'question': f'第18C章固定名单的发行价对照（{day}）', 'chapter': 14,
            'text': (f"以港交所截至2026年三月底的第18C章上市公司名册{roster['numeric_context']['value']}家为范围，"
                     f"按原始配发公告、拆股资料和港交所日报表复算，{day}有"
                     f"{below['numeric_context']['value']}家公司收市价低于拆股调整后的发行价，"
                     f"收市价相对该发行价的变动中位数为{midpoint['numeric_context']['value']}%。"),
            'evidence_ids': [f['evidence_id'] for f in (roster, below, midpoint)],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    listed_prices = {}
    for fact in facts:
        ctx = fact.get('numeric_context') or {}
        if (ctx.get('listed_agent_price_observation') and fact.get('numeric_validation', {}).get('passed')
                and chapter_admitted(fact, 14)):
            listed_prices.setdefault(ctx['security_code'], {})[(ctx['metric'], ctx['period'])] = fact
    from decimal import Decimal
    from industry_grounding import HKEX_SESSION_FOR_AGENT_SAMPLES
    observed_days = sorted(HKEX_SESSION_FOR_AGENT_SAMPLES.values())
    for prices in listed_prices.values():
        offer = next((f for (metric, _), f in prices.items() if metric == '上市最终发售价'), None)
        closes = [prices.get(('收市价', day)) for day in observed_days]
        if not offer or not all(closes):
            continue
        offer_value = offer['numeric_context']['value']
        issuer = offer['numeric_context']['issuer_name']
        close_values = [f['numeric_context']['value'] for f in closes]
        direction = ('均低于' if all(Decimal(value) < Decimal(offer_value) for value in close_values)
                     else '均高于' if all(Decimal(value) > Decimal(offer_value) for value in close_values) else '')
        closes_text = '、'.join(f'{day}收市{value}港元' for day, value in zip(observed_days, close_values))
        relation = f'，两日收市价{direction}该发行价' if direction else ''
        claim = {'question': f'{issuer}具名港股样本的收市价与发行价', 'chapter': 14,
                 'text': f'{issuer}每股上市最终发售价为{offer_value}港元。港交所日报表列示{closes_text}{relation}。',
                 'evidence_ids': [f['evidence_id'] for f in [offer, *closes]]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    aicc = {ctx['period']: (f, ctx) for f in facts
            if f.get('source_url') == BAIRONG_AICC_REVENUE and f['fact_contract'].get('report_admitted')
            and f.get('numeric_validation', {}).get('passed')
            and (ctx := f.get('numeric_context') or {}).get('issuer_product_revenue')}
    if aicc.keys() >= {'2025年上半年', '2026年上半年'}:
        prior, current = (aicc[period] for period in ('2025年上半年', '2026年上半年'))
        claim = {
            'question': '百融智能AICC业务同期收入披露', 'chapter': 14,
            'text': (f"百融智能中期公告披露，AICC业务收入为2025年上半年人民币{prior[1]['value']}百万元、"
                     f"2026年上半年人民币{current[1]['value']}百万元。两期数据均为AICC业务收入。"),
            'evidence_ids': [prior[0]['evidence_id'], current[0]['evidence_id']],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    national = next((f for f in facts if f['fact_contract'].get('report_admitted')
                     and f.get('source_url') == NATIONAL_AI_PRODUCT_ENFORCEMENT
                     and (f.get('numeric_context') or {}).get('national_ai_product_enforcement')
                     and f.get('numeric_validation', {}).get('passed')), None)
    if national:
        value = national['numeric_context']['value']
        claim = {
            'question': '全国第一阶段专项行动的各类AI产品处置口径',
            'chapter': 14,
            'text': (f'中央网信办通报，全国第一阶段累计处置违规网站、应用程序、智能体等AI产品{value}万余款。'
                     '该数据合计多类产品。'),
            'evidence_ids': [national['evidence_id']],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    shanghai = next((f for f in facts if f['fact_contract'].get('report_admitted')
                     and f.get('source_url') == SHANGHAI_AGENT_TAKEDOWNS_PHASE_TWO
                     and (f.get('numeric_context') or {}).get('shanghai_agent_takedowns')
                     and f.get('numeric_validation', {}).get('passed')), None)
    if shanghai:
        value = shanghai['numeric_context']['value']
        claim = {
            'question': '上海专项行动第二阶段的违规智能体下架情况', 'chapter': 14,
            'text': f'据网信上海通报，专项行动第二阶段，上海属地网站平台下架{value}个违规智能体。',
            'evidence_ids': [shanghai['evidence_id']],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    from industry_source_quality import PERSONIFIED_INTERACTION_RULE
    personified = next((f for f in facts if f['fact_contract'].get('source_role') == 'policy_primary'
                        and f['fact_contract'].get('report_admitted')
                        and f.get('source_url') == PERSONIFIED_INTERACTION_RULE
                        and all(term in f['fact_contract']['statement'] for term in
                                ('第二十五条', '持续性的情感互动', '不适用本办法'))), None)
    if personified:
        for question, text in (
            ('拟人化互动服务违规时的分发处置',
             '提供拟人化互动服务的应用违反国家有关规定时，应用分发平台须采取包括不予上架、暂停服务或下架在内的适当措施。'),
            ('拟人化互动服务办法对客服、问答和工作助手的适用条件',
             '智能客服、知识问答和工作助手如不涉及持续性的情感互动，不适用《人工智能拟人化互动服务管理暂行办法》。'),
        ):
            claim = {'question': question, 'chapter': 14, 'text': text, 'evidence_ids': [personified['evidence_id']]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    compute = next((f for f in facts if f['fact_contract'].get('report_admitted') and f.get('claim_type') == 'fact'
                    and tencent_workbuddy_compute(f.get('evidence_quote') or '', f.get('source_url'))), None)
    if compute:
        claim = {
            'question': '腾讯三季度算力采购预付款的披露范围', 'chapter': 14,
            'text': ('腾讯披露，第三季度合并经营现金流包含算力采购预付款，WorkBuddy推理为所列用途之一。'
                     '该段披露未单列WorkBuddy对应的金额。'),
            'evidence_ids': [compute['evidence_id']],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    control = next((f for f in facts if f['fact_contract'].get('report_admitted')
                    and idc_control_agent_observation(f.get('evidence_quote') or '', f.get('source_url'))), None)
    if control:
        claim = {
            'question': '中国工控智能体的工程执行与验证短板', 'chapter': 14,
            'text': ('IDC的中国工控智能体评估将工程执行闭环、独立行为验证、'
                     '异常与回归测试列为该细分市场的主要能力短板。'),
            'evidence_ids': [control['evidence_id']],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    renewals = {f['numeric_context']['period']: f for f in facts
                if f['fact_contract'].get('report_admitted') and f.get('numeric_validation', {}).get('passed')
                and (f.get('numeric_context') or {}).get('shuyan_customer_renewals')}
    for periods, question in (
        (('2024年', '2025年'), '数衍科技两个完整年度的续约率披露'),
        (('2026年上半年',), '数衍科技2026年上半年的续约率披露'),
    ):
        if all(period in renewals for period in periods):
            values = '、'.join(f"{period}为{renewals[period]['numeric_context']['value']}%" for period in periods)
            claim = {'question': question, 'chapter': 14, 'text': f'恒为科技披露的数衍科技整体续约率，{values}。',
                     'evidence_ids': [renewals[period]['evidence_id'] for period in periods]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    tender_watch = {f['numeric_context']['period']: f for f in facts
                    if f['fact_contract'].get('report_admitted') and f.get('numeric_validation', {}).get('passed')
                    and (f.get('numeric_context') or {}).get('finance_agent_tender_watch')}
    if len(tender_watch) == 3:
        periods = sorted(tender_watch)
        counts = '、'.join(f"{month}为{tender_watch[month]['numeric_context']['value']}条" for month in periods)
        claim = {
            'question': '金融智能体样本的公开招标节奏', 'chapter': 14,
            'text': f'零壹智库统计的公开金融智能体招标公告，{counts}。这些数据反映该组公告数量。',
            'evidence_ids': [tender_watch[month]['evidence_id'] for month in periods],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    deployment = {f['numeric_context']['metric']: f for f in facts
                  if f['fact_contract'].get('report_admitted') and f.get('numeric_validation', {}).get('passed')
                  and (f.get('numeric_context') or {}).get('cio_deployment_survey')}
    stages = ('已部署在生产环境正式使用占比', '公司各业务线全面应用占比')
    if all(stage in deployment for stage in stages):
        production, across_business = (deployment[stage] for stage in stages)
        claim = {
            'question': 'IDC国内政企调查的正式使用与全业务线部署阶段', 'chapter': 14,
            'text': ('IDC受联想委托的国内政企决策者调查将正式使用分列为两组，'
                     f"生产环境正式使用组占{production['numeric_context']['value']}%，"
                     f"公司各业务线全面应用组占{across_business['numeric_context']['value']}%。"),
            'evidence_ids': [production['evidence_id'], across_business['evidence_id']],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    transaction_steps = {
        hengwei_acquisition_plan_step(f.get('evidence_quote') or '', f.get('source_url')): f
        for f in facts if f.get('claim_type') == 'fact' and f['fact_contract'].get('report_admitted')
    }
    for stage, question in (
        ('ended_share_issuance_plan', '恒为科技原发行股份购买方案的终止'),
        ('signed_cash_agreement', '恒为科技现金收购方案签约与审议'),
        ('completed_cash_acquisition', '恒为科技收购数珩科技的交割状态'),
        ('approved_pledge_resolution', '恒为科技并购相关股权质押的股东会决议'),
    ):
        if stage in transaction_steps:
            fact = transaction_steps[stage]
            claim = {'question': question, 'chapter': 14, 'text': fact['fact_contract']['statement'],
                     'evidence_ids': [fact['evidence_id']]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    closing = next((f for f in facts if f.get('claim_type') == 'fact' and f['fact_contract'].get('report_admitted')
                    and jizhi_acquisition_closing(f.get('evidence_quote'), f.get('source_url'))), None)
    if closing:
        claim = {'question': '彩讯股份收购基智智能的支付及交割状态', 'chapter': 14,
                 'text': '彩讯股份公告称，其收购基智智能的交易对价已全部支付，股权工商变更登记已完成。',
                 'evidence_ids': [closing['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    jizhi_followup = {f['numeric_context']['metric']: f for f in facts
                      if (f.get('numeric_context') or {}).get('jizhi_acquisition_followup')
                      and f.get('numeric_validation', {}).get('passed') and chapter_admitted(f, 14)}
    goodwill = jizhi_followup.get('商誉')
    interim = jizhi_followup.get('实际净利润')
    if goodwill and interim:
        claim = {'question': '基智智能收购商誉与上半年实际业绩', 'chapter': 14,
                 'text': (f"彩讯股份发行保荐书披露，收购基智智能后在合并资产负债表确认商誉"
                          f"{goodwill['numeric_context']['value']}万元。彩讯股份中报披露，"
                          f"基智智能2026年上半年实现净利润{interim['numeric_context']['value']}万元，"
                          '该数据只覆盖上半年。'),
                 'evidence_ids': [goodwill['evidence_id'], interim['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    from industry_grounding import dingjie_acquisition_closing
    closing = next((f for f in facts if chapter_admitted(f, 14)
                    and dingjie_acquisition_closing(f.get('evidence_quote'), f.get('source_url'))), None)
    payment_rows = {f['numeric_context']['metric']: f for f in facts
                    if (f.get('numeric_context') or {}).get('dingjie_acquisition_payment')
                    and f.get('numeric_validation', {}).get('passed') and chapter_admitted(f, 14)}
    paid = payment_rows.get('收购日已支付股权转让款')
    outstanding = payment_rows.get('尚未支付的股权转让款')
    if closing and paid and outstanding:
        claim = {'question': '鼎捷数智收购能誉科技的实际交割与未付对价', 'chapter': 14,
                 'text': ('鼎捷数智中报披露能誉科技股权收购已交割。'
                          f"收购日已支付股权转让款{paid['numeric_context']['value']}万元，"
                          f"尚未支付的股权转让款为{outstanding['numeric_context']['value']}万元。"),
                 'evidence_ids': [closing['evidence_id'], paid['evidence_id'], outstanding['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    cloud_phases = {idc_cloud_commercial_phase(f.get('evidence_quote') or '', f.get('source_url')): f
                    for f in facts if f.get('claim_type') == 'fact' and f['fact_contract'].get('report_admitted')}
    for phase, question in (
        ('free_and_subsidized_acquisition', '公有云智能体开发平台的2025年上半年获客方式和收入来源'),
        ('early_paid_features', '部分公有云智能体开发平台的2025年下半年计费动作'),
    ):
        if phase in cloud_phases:
            fact = cloud_phases[phase]
            claim = {'question': question, 'chapter': 14, 'text': fact['fact_contract']['statement'],
                     'evidence_ids': [fact['evidence_id']]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    pricing_case = next((f for f in facts if f.get('claim_type') == 'fact' and f['fact_contract'].get('report_admitted')
                         and low_price_delivery_observation(f.get('evidence_quote') or '', f.get('source_url'))), None)
    if pricing_case:
        claim = {'question': '艾瑞调研中的低价竞标与后续服务承接', 'chapter': 14,
                 'text': '艾瑞调研观察到，个别以低价竞标的头部云厂商后续无法提供服务，项目由其他厂商承接。',
                 'evidence_ids': [pricing_case['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    migrations = {agent_platform_migration_constraint(f.get('evidence_quote') or '', f.get('source_url')): f
                  for f in facts if f.get('claim_type') == 'fact' and f['fact_contract'].get('report_admitted')}
    for kind, question in (
        ('endpoint_and_validation', 'AgentTeams迁至AgentCore的调用切换与验收'),
        ('excluded_runtime_and_history', 'AgentTeams迁往AgentCore不随迁的数据'),
        ('yuanqi_adp_reconfiguration', '腾讯元器迁往ADP需要重新配置的内容'),
        ('baidu_modelbuilder_service_retirement', '百度千帆迁移公告中的既有服务停用安排'),
    ):
        if kind in migrations:
            fact = migrations[kind]
            claim = {'question': question, 'chapter': 14, 'text': fact['fact_contract']['statement'],
                     'evidence_ids': [fact['evidence_id']]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    procurement = {cdc_agent_upgrade_stage(f.get('evidence_quote') or '', f.get('source_url')): f
                   for f in facts if f.get('claim_type') == 'fact' and f['fact_contract'].get('report_admitted')}
    if procurement.get('notice') and procurement.get('award'):
        for step, question, text in (
            ('notice', '贵州疾控智能体升级公示中的既有系统兼容说明',
             '贵州疾控便民服务智能体升级项目的采购公示称，原厂商掌握核心源码与接口，可确保系统兼容。'),
            ('award', '贵州疾控智能体升级的成交方式与供应商',
             '贵州疾控便民服务智能体升级项目通过单一来源采购成交，供应商为深圳市金卫信信息技术有限公司。'),
        ):
            claim = {'question': question, 'chapter': 14, 'text': text,
                     'evidence_ids': [procurement[step]['evidence_id']]}
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    lingxi = {}
    for fact in facts:
        title = fact.get('source_title') or ''
        if (not title.startswith('国泰海通证券2025年灵犀智能体建设及语音大模型服务采购项目')
                or fact.get('claim_type') != 'fact' or not fact['fact_contract'].get('report_admitted')):
            continue
        stage = public_tender_notice_stage(fact.get('evidence_quote'), fact.get('source_url'), title)
        if stage:
            lingxi.setdefault(stage, fact)
    if lingxi.keys() >= {'candidates', 'award'}:
        claim = {
            'question': '国泰海通灵犀智能体公开招标的候选与中标结果', 'chapter': 14,
            'text': ('国泰海通灵犀智能体建设及语音大模型服务项目采用公开招标。'
                     '上海财跃星辰智能科技有限公司和中移在线服务有限公司分别列为第一、第二中标候选人，'
                     '结果公告确认上海财跃星辰智能科技有限公司中标。'),
            'evidence_ids': [lingxi[stage]['evidence_id'] for stage in ('candidates', 'award')],
        }
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    benchmark = {idc_xwork_observation(f.get('evidence_quote') or '', f.get('source_url')): f
                 for f in facts if chapter_admitted(f, 7) and f.get('publisher') == 'IDC'}
    if benchmark.get('test_conditions') and benchmark.get('complex_deliverables'):
        claim = {'question': 'IDC仿真测试中的复杂任务交付', 'chapter': 14,
                 'text': '在IDC这组仿真测试的复杂任务中，大部分受测产品能交付结果，但结果通常不能直接使用。'
                         '这项观察覆盖IDC本次仿真测试中的参评产品及相应任务。',
                 'evidence_ids': [benchmark['test_conditions']['evidence_id'], benchmark['complex_deliverables']['evidence_id']]}
        claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    workflow_results = {
        (ctx['configuration'], ctx['metric']): f for f in facts
        if f['fact_contract'].get('report_admitted') and f.get('numeric_validation', {}).get('passed')
        and (ctx := f.get('numeric_context') or {}).get('benchmark') == 'Workflow-GYM v4'
    }
    metrics = ('平均任务通过率', '三次尝试至少通过一次的任务占比')
    keys = [('Kimi-k2.6', metric) for metric in metrics]
    if all(key in workflow_results for key in keys):
        average, repeated = [workflow_results[key] for key in keys]
        if average['source_url'] == repeated['source_url']:
            claim = {
                'question': 'Workflow-GYM专业软件任务的平均通过率和重复尝试',
                'chapter': 14,
                'text': ('在Workflow-GYM表2的专业软件图形界面任务中，'
                         f"Kimi-k2.6的平均任务通过率为{average['numeric_context']['value']}%，"
                         f"三次尝试至少通过一次的任务占比为{repeated['numeric_context']['value']}%。"),
                'evidence_ids': [average['evidence_id'], repeated['evidence_id']],
            }
            claims.append({**claim, 'claim_id': claim_id(claim, 14)})
    quote_hints = (
        (control, ('当前中国工控智能体整体仍处于发展早期', '工程执行闭环、独立行为验证、异常与回归测试')),
        (compute, ('prepayments for compute procurement to support enhancements to our Hy model family, WorkBuddy inference needs',)),
    )

    return facts, claims, personified, quote_hints


def review_risk_checks(facts, invoke):
    """Keep reviewed evidence-based checks available even when severity is unknown."""
    facts, claims, personified, quote_hints = risk_check_inputs(facts)

    def review_check(prompt):
        if personified and personified['evidence_id'] in prompt:
            prompt += ('\n拟人化互动服务的每项结论只引用同一编号下的一段逐字原文。'
                       '分发处置引用从“核验提供拟人化互动服务应用程序”到“下架等处置措施”之间的连续文字；'
                       '适用条件引用从“提供智能客服、知识问答”到“不适用本办法。”之间的连续文字。')
        for fact, excerpts in quote_hints:
            if fact and fact['evidence_id'] in prompt and all(text in fact['fact_contract']['statement'] for text in excerpts):
                spans = '、'.join(f'「{text}」' for text in excerpts)
                prompt += (f"\n{fact['evidence_id']} 可逐字核对引文 {spans}。"
                           "每项引用分别填一个 quotes 对象，复制卡内原语言及标点，勿拼接，勿扩成超过120字符的整句。")
        return invoke(prompt)

    # Leave one call for a malformed reply after the initial groups.
    review = review_in_groups(claims, facts, review_check, max_requests=(len(claims) + 2) // 3 + 1, group_size=3)
    accepted = [claim for claim in claims if review['reviews'].get(claim['claim_id'], {}).get('status') == 'supported'
                and review['reviews'][claim['claim_id']].get('answer_quality') == 'answered']
    return accepted, review
