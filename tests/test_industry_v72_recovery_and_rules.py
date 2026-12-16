import json
from types import SimpleNamespace

import pytest

from industry_answer_quality import writer_card
from industry_checkpoint import VERSION, binding, digest, encode, prefix, restore_chapters, save_chapter
from industry_claims import claim_contract_issues
from industry_conclusion_recovery import recovery_plan, targeted_queries
from industry_evidence import attach_provenance
from industry_fact_contracts import (
    attach_contract,
    chapter_admitted,
    has_internal_prompt_leakage,
    normalize_analysis,
    statement_markdown,
    validate_analyses,
)
from industry_passages import numeric_temporal_attribute
from industry_question_generation import MAX_PROMPT_CHARS, compile_jobs, generate_questions, job_prompt
from industry_research import annotate_fact, extract_industry_source_facts
from research_store import ResearchObjectStore


EID = 'E-123456789ABC'
SCOPE = {'industry_name': '智能体', 'segments': ['智能体'], 'geography': '中国大陆',
         'as_of_date': '2026-12-04', 'capital_market': 'none'}
POLICY = '第八条 企业应当保护用户知情权，办法于2025年9月1日施行。'
EVENT = '甲公司于2025年6月发布智能体部署工具，采用可复用的配置模板。'
MARKET = '爱分析预计2030年中国智能体市场规模为4925.2亿元。'
COMPETITION = '智能体厂商分层包括头部厂商与中小玩家，产品覆盖不同使用场景。'
QUESTIONS = {3: '适用政策原文', 4: '规模、期间和统计口径',
             5: '有日期的主体事件', 6: '竞争机制与玩家分层'}


def test_targeted_search_uses_chapter_sources_and_skips_answer_rewrites():
    from industry_fact_contracts import CHAPTER_QUESTIONS

    def task(chapter, action):
        return {'chapter': chapter, 'question': CHAPTER_QUESTIONS[chapter][0][0], 'action': action}

    plan = {'tasks': [task(4, 'collect_evidence'), task(7, 'rewrite_conclusion'),
                      task(10, 'collect_evidence')], 'search_geography': '中国大陆'}
    first = targeted_queries(plan, 'AI智能体')
    assert [row['chapter'] for row in first] == [4, 10]
    assert all('中国大陆' in row['query'] for row in first)
    assert '原始统计表' in first[0]['query']
    assert '实际回款' in first[1]['query']
    second = targeted_queries(plan, 'AI智能体', [first[0]['query']])
    assert second[0]['query'] != first[0]['query']
    plan['tasks'].append({'chapter': 11, 'question': '来源假设和情景条件', 'action': 'collect_evidence'})
    plan['tasks'].append({'chapter': 4, 'question': '情景假设和约束因素', 'action': 'collect_evidence'})
    assert '需求假设' in targeted_queries(plan, 'AI智能体')[-1]['query']


def test_industry_payment_circuit_blocks_other_workers_without_disclosing_provider_body(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from industry_model_output import IndustryModelOutputError, IndustryRunBudget, call_with_run_budget, invoke_model

    monkeypatch.setenv('INDUSTRY_MODEL_STREAMING_ENABLED', 'false')
    calls = []

    def refused(_messages):
        calls.append(1)
        raise ValueError('Overdue-payment provider detail')

    project = SimpleNamespace(industry_model_budget=IndustryRunBudget())
    model = SimpleNamespace(invoke=refused)
    with ThreadPoolExecutor(max_workers=2) as workers:
        for _ in range(2):
            reply = workers.submit(call_with_run_budget, project, invoke_model, model, [])
            with pytest.raises(IndustryModelOutputError, match='^industry_provider_payment_required$'):
                reply.result()
    assert len(calls) == 1
    assert project.industry_model_budget.snapshot()['stop_reason'] == 'industry_provider_payment_required'


def test_industry_token_circuit_accounts_provider_usage_before_blocking_next_request(monkeypatch):
    from industry_model_output import IndustryModelOutputError, IndustryRunBudget, call_with_run_budget, invoke_model

    monkeypatch.setenv('INDUSTRY_MODEL_STREAMING_ENABLED', 'false')
    response = SimpleNamespace(content='ok', usage_metadata={'input_tokens': 450, 'output_tokens': 50})
    model = SimpleNamespace(invoke=lambda _: response)
    project = SimpleNamespace(industry_model_budget=IndustryRunBudget(token_limit=500))
    assert call_with_run_budget(project, invoke_model, model, []) is response
    with pytest.raises(IndustryModelOutputError, match='^industry_run_token_limit$'):
        call_with_run_budget(project, invoke_model, model, [])
    assert project.industry_model_budget.snapshot()['tokens'] == 500
    assert project.industry_model_budget.snapshot()['calls'] == 1


def test_book_repetition_distinguishes_reused_source_from_reused_analysis():
    from industry_findings import build_registry, consistency_issues, evidence_chapter_owners

    common = make_fact(4, MARKET)
    packages = {4: json.dumps({'facts': [common]}), 10: json.dumps({'facts': [common]})}
    assert evidence_chapter_owners(packages) == {EID: 4}

    first = '机构预测以明确的市场口径计算规模，企业买方需要按同一统计范围比较现有产品的业务覆盖与采用情况。'
    duplicate = first.replace('现有产品', '当前产品')
    distinct = '对潜在买方而言，预算审批还须拆分采购和维护支出。公开市场预测无法确认单个产品是否已经收费。'
    plans = {chapter: {'analysis_claims': [{'text': text, 'evidence_ids': [EID]}]}
             for chapter, text in ((4, first), (10, duplicate), (11, distinct), (14, duplicate))}
    issue, = consistency_issues(build_registry(plans, [common]))
    assert (issue['code'], issue['related_chapter'], issue['chapter']) == ('shared_finding_repetition', 4, 10)


def test_empty_capital_and_named_company_chapters_schedule_scoped_recovery():
    scope = {**SCOPE, 'capital_market': 'summary', 'named_companies': ['示例甲', '示例乙']}
    packages = {number: {'facts': [], 'industry_scope': scope} for number in (8, 9, 12)}
    packages[12]['facts'] = [{'company_role': 'requested_due_diligence', 'company_name': '示例甲'}]
    tasks = recovery_plan({}, packages)
    assert tasks['chapters'] == [8, 9, 12]
    queries = targeted_queries(tasks, '智能体')
    named = next(row for row in queries if row['chapter'] == 12)
    assert named['company_role'] == 'requested_due_diligence'
    assert named['company_name'] == '示例乙'
    assert '"示例乙"' in named['query'] and '中国大陆' in named['query']
    disabled = {**scope, 'capital_market': 'none', 'named_companies': []}
    assert recovery_plan({}, packages, disabled)['tasks'] == []


def test_legacy_full_capital_scope_preserves_coverage_and_explicit_opt_out():
    from industry_research import normalize_scope

    project = SimpleNamespace(target_name=SCOPE['industry_name'])
    archived = {'industry_scope': {**SCOPE, 'capital_market': 'full'}}
    assert normalize_scope(project, {}, archived)['capital_market'] == 'summary'
    assert normalize_scope(project, {}, {**archived, 'include_capital_markets': False})['capital_market'] == 'none'


def test_industry_extraction_matches_traditional_disclosure_without_changing_quote():
    quote = '示例企業推出新的工作智能體，用於輔助企業處理日常任務。'
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    source = SimpleNamespace(title='示例企業智能體產品公告', content=quote, source_type='web',
                             source_metadata={}, credibility_score=95, url='https://example.com/disclosure')
    extracted = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    located = attach_provenance(extracted, [source])
    assert len(located) == 1 and located[0]['scope_match'] == 'in_scope'
    assert located[0]['provenance']['locator']['quote'] == quote.rstrip('。')


def test_concept_index_launch_is_kept_in_chapter_nine_without_satisfying_market_observation():
    from industry_research import select_chapter_evidence
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    quote = '示例数据商新增概念指数”智能体”，相关指数代码123456。'
    scope = {**SCOPE, 'capital_market': 'summary'}
    source = SimpleNamespace(title='新建智能体概念指数', content=quote, source_type='web',
                             source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'capital_market'},
                             credibility_score=95, url='https://example.com/index-launch')
    extracted = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(fact, scope, quote) for fact in attach_provenance(extracted, [source])]
    title, requirements = INDUSTRY_REPORT_OUTLINE[8]
    package = select_chapter_evidence({'facts': facts, 'industry_scope': scope}, title, requirements)
    assert len(package['facts']) == 1
    assert package['facts'][0]['fact_contract']['capital_concept_sample']
    assert not chapter_admitted(package['facts'][0], 8)
    assert not package['facts'][0]['fact_contract']['risk_admitted']
    assert recovery_plan({}, {9: package})['tasks'][0]['chapter'] == 9


@pytest.mark.parametrize('fields', ['板块涨幅： 4.39%', '板块涨幅： 4.39% | 上证涨幅： -0.07% | 涨停家数： 33家'])
def test_dated_concept_market_observation_keeps_exact_trade_date_and_scope(fields):
    quote = f'2026-11-30\n{fields}'
    scope = {**SCOPE, 'capital_market': 'summary'}
    source = SimpleNamespace(title='同花顺智能体概念板块', content=quote, source_type='web',
                             source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'capital_market'},
                             credibility_score=95, url='https://basic.10jqka.com.cn/48/886099/')
    facts = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(fact, scope, quote) for fact in attach_provenance(facts, [source])]
    card, = [row for row in cards if row['numeric_context']['metric'] == '板块涨幅']
    benchmarks = [row for row in cards if row['numeric_context']['metric'] == '上证涨幅']
    assert len(benchmarks) == int('上证涨幅' in fields)
    if benchmarks:
        benchmark, = benchmarks
        assert benchmark['numeric_validation']['passed']
        assert benchmark['numeric_context']['period'] == '2026-11-30'
        assert benchmark['numeric_context']['value'] == '-0.07'
        assert chapter_admitted(benchmark, 9) and not chapter_admitted(benchmark, 8)
    assert card['numeric_validation']['passed']
    assert card['numeric_context']['period'] == '2026-11-30'
    assert card['numeric_context']['value'] == '4.39'
    assert chapter_admitted(card, 9) and not chapter_admitted(card, 8)

    claim = {'question': '可比指数与成交观察', 'claim_kind': 'comparison',
             'evidence_ids': [card['evidence_id']]}
    package = {'industry_scope': scope, 'facts': [card]}
    positive = '所列交易日中，2026年11月30日的概念板块单日涨幅为4.39%，缺少完整序列时无法判断区间趋势。'
    invalid = '概念板块在所列观察区间累计涨幅达4.39%。'
    accepted, rejected = validate_analyses([{**claim, 'text': positive}, {**claim, 'text': invalid}],
                                           package, 9, claim['evidence_ids'])
    assert len(accepted) == 1
    assert 'selected_market_days_as_period_return' in rejected[0]['issues']
    earlier_scope = {**scope, 'as_of_date': '2026-11-29'}
    assert not annotate_fact(facts[0], earlier_scope)['eligible_for_report']


def test_two_dated_attention_samples_reach_the_formal_heat_writer():
    from industry_research import select_chapter_evidence
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    sources = [
        SimpleNamespace(title='办公智能体平台访问量', url=f'https://example.test/attention/{month}',
                        source_type='web', credibility_score=90, source_metadata={'module': '市场规模与增长'},
                        content=f'本次共有{size}款中国主流办公智能体平台纳入统计，2026年{month}月合计访问量突破{visits}')
        for month, size, visits in [(6,17,'6000万次'), (9,20,'3亿次')]
    ]
    facts = []
    for source in sources:
        extracted = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
        facts.extend(attach_contract(fact, scope, source.content) for fact in attach_provenance(extracted, [source]))
    assert [(f['numeric_context']['period'], f['numeric_context']['sample_size']) for f in facts] == [('2026-06','17'), ('2026-09','20')]
    title, requirements = INDUSTRY_REPORT_OUTLINE[4]
    package = select_chapter_evidence({'facts': facts, 'industry_scope': scope}, title, requirements)
    jobs, _ = compile_jobs(package, 5)
    question, = [q for job in jobs for q in job['questions'] if q['question'] == '传播或关注度数据']
    assert len(question['direct_refs']) == 2
    from industry_question_generation import generate_questions
    def invoke(role, prompt, trace):
        assert '行业证据筛选' in role
        return '{}'
    result = generate_questions(package, 5, title, invoke, lambda *args, **kwargs: None, None,
                                retry_questions=['传播或关注度数据'])
    [observation] = result['analyses']
    assert '17款' in observation['text'] and '20款' in observation['text']
    assert '6000万次' in observation['text'] and '3亿次' in observation['text']
    assert result['diagnostic']['requests'][0]['method'] == 'validated_sample_thresholds'
    claim = {'question': question['question'], 'claim_kind': 'comparison',
             'evidence_ids': [f['evidence_id'] for f in facts],
             'text': '所引样本分别覆盖17款和20款产品，因此9月同比增长近5倍。'}
    _, rejected = validate_analyses([claim], package, 5, claim['evidence_ids'])
    assert 'attention_samples_as_fixed_series' in rejected[0]['issues']


@pytest.mark.parametrize('with_benchmark', [False, True])
def test_two_same_source_session_returns_have_a_reviewable_comparison(with_benchmark):
    from industry_analysis import selected_session_comparison
    from industry_draft_policy import usable_analysis

    scope = {**SCOPE, 'capital_market': 'summary'}
    quote = '2026-11-30\n板块涨幅：4.39%\n\n2026-11-27\n板块涨幅：8.93%'
    if with_benchmark:
        quote = quote.replace('4.39%', '4.39% | 上证涨幅： -0.07%').replace('8.93%', '8.93% | 上证涨幅： -0.38%')
    source = SimpleNamespace(title='同花顺智能体概念板块', content=quote, source_type='web',
                             source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'capital_market'},
                             credibility_score=95, url='https://basic.10jqka.com.cn/48/886099/')
    extracted = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(fact, scope, quote) for fact in attach_provenance(extracted, [source])]
    package = {'industry_scope': scope, 'facts': facts}
    claim = selected_session_comparison(package)
    assert claim and claim['conclusion'] == claim['text'] and usable_analysis(claim)
    assert '11月27日概念板块的单日涨幅高于2026年11月30日' in claim['text']
    accepted, rejected = validate_analyses([claim], package, 9, claim['evidence_ids'])
    assert len(accepted) == 1 and not rejected
    from industry_fact_contracts import render_plan

    rendered = render_plan(package, 9, '二级市场情绪', claim['evidence_ids'], accepted)
    assert '表中数据只反映所列指数当日价格表现' in rendered
    assert ('同日上证指数均下跌' in claim['text']) == with_benchmark
    assert ('-0.07%' in rendered and '-0.38%' in rendered) == with_benchmark
    if with_benchmark:
        assert '| 2026-11-27 | 8.93% | -0.38% |' in rendered
        assert '| 2026-11-30 | 4.39% | -0.07% |' in rendered
    else:
        assert '分别保留的统计口径与出处' in rendered
    assert '资金流向、估值变化或企业经营' in rendered
    facts[0]['source_url'] = 'https://basic.10jqka.com.cn/48/different-index/'
    assert selected_session_comparison(package) is None


@pytest.mark.parametrize(('quote', 'completed'), [
    ('本公司股份自2025年11月3日起於香港聯合交易所有限公司上市。', True),
    ('本公司股份擬於香港聯合交易所有限公司上市。', False),
    ('本公司尚未完成智能体项目融资。', False),
    ('本公司完成智能体项目融资方案。', False),
])
def test_capital_recovery_requires_completed_event(quote, completed):
    from industry_fact_contracts import completed_capital_event

    assert completed_capital_event(quote) is completed
    package = {'industry_scope': {**SCOPE, 'capital_market': 'summary'}, 'facts': [{'evidence_quote': quote}]}
    assert bool(recovery_plan({}, {8: package})['tasks']) is not completed
    if completed:
        event = {'evidence_quote': quote, 'fact_contract': {'report_admitted': True,
                 'statement': quote, 'capital_event_completed': True}}
        assert not chapter_admitted(event, 9)


def test_procurement_result_reaches_investment_screening_without_claiming_payment():
    quote = '辽宁理工职业大学AI智能体平台采购项目中标公告\n七、中标单位：武汉览山科技有限公司'
    source = SimpleNamespace(title='辽宁理工职业大学AI智能体平台采购项目中标公告', content=quote, source_type='web',
                             source_metadata={'module': '市场规模与增长'}, credibility_score=95,
                             url='https://www.lnvut.edu.cn/info/1040/17085.htm')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    extracted = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(fact, scope, quote) for fact in attach_provenance(extracted, [source])]
    jobs, diagnostic = compile_jobs({'facts': facts, 'industry_scope': scope}, 10)
    assert jobs
    decisions = {entry['question']: entry for entry in diagnostic['questions']}
    assert decisions['细分赛道与筛选标准']['candidate_count']
    assert decisions['实际收费与付费客户']['status'] == 'material_gap'


def test_accounting_policy_is_direct_income_evidence_without_becoming_payment():
    quote = '收入於智能體一體機交付至客戶指定地點、經客戶驗收時確認。'
    source = SimpleNamespace(title='示例发行人 2025 年报', content=quote, source_type='web',
                             source_metadata={'module': '商业模式与盈利逻辑',
                                              'evidence_scope': 'representative_company'},
                             credibility_score=95, url='https://www.hkexnews.hk/issuer/report.pdf')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    facts = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    card, = [attach_contract(fact, scope, quote) for fact in attach_provenance(facts, [source])]
    assert chapter_admitted(card, 10)
    jobs, _ = compile_jobs({'facts': [card], 'industry_scope': scope}, 10)
    questions = {q['question']: q for job in jobs for q in job['questions']}
    assert questions['盈利及收入成本材料']['direct_refs']
    assert not questions.get('实际收费与付费客户', {}).get('direct_refs')


def test_actual_payment_question_retains_disclosed_signal_after_selection():
    direct = make_fact(6, '甲企业披露智能体订阅业务已有付费客户。')
    background = make_fact(6, '乙企业介绍智能体平台的按量计费设计。', eid='E-23456789ABCD')
    for fact in (direct, background):
        fact['fact_contract']['tasks'] = ['business']
    package = {'facts': [direct, background], 'industry_scope': SCOPE}
    jobs, _ = compile_jobs(package, 10, only_questions={'实际收费与付费客户'},
                           evidence_selection={'Q1': [background['evidence_id']]})
    job, = jobs
    question, = job['questions']
    assert [job['_refs'][ref] for ref in question['direct_refs']] == [direct['evidence_id']]


def test_payment_mix_does_not_support_commercial_success():
    card = make_fact(6, '甲企业披露，智能体产品的付费电商类用户占比持续提升。')
    card['fact_contract'].update(tasks=['business'], sample_boundary='企业样本')
    claim = {'question': '实际收费与付费客户', 'claim_kind': 'observation', 'evidence_ids': [card['evidence_id']]}
    ok = '在该企业样本中，付费电商类用户占比上升。缺少分母、续费和回款资料时，不能据此认定已实现商业化验证。'
    bad = '在该企业样本中，付费电商类用户占比上升，表明智能体产品已实现商业化验证。'
    accepted, rejected = validate_analyses([{**claim, 'text': ok}, {**claim, 'text': bad}],
                                           {'facts': [card], 'industry_scope': SCOPE}, 10, claim['evidence_ids'])
    assert len(accepted) == 1
    assert 'payment_mix_as_commercial_validation' in rejected[0]['issues']
    for unsupported in ('在该企业样本中，电商版付费用户占比上升。',
                        '在该企业样本中，付费电商类用户占比上升，付费群体规模扩大。'):
        accepted, rejected = validate_analyses([{**claim, 'text': unsupported}],
                                               {'facts': [card], 'industry_scope': SCOPE}, 10, claim['evidence_ids'])
        assert not accepted
        assert 'payment_cohort_or_count_unsupported' in rejected[0]['issues']


@pytest.mark.parametrize(('title', 'quote', 'expected'), [
    ('某大学智能体平台采购结果公告', '示例科技有限公司满足项目要求，确认为中标公司。', True),
    ('某大学智能体平台采购项目中标公告', '供应商名称：示例科技有限公司', True),
    ('某大学智能体平台预成交结果公示', '示例科技有限公司满足项目要求，确认为中标公司。', False),
    ('某大学智能体平台采购结果公告', '若通过复核，示例科技有限公司将确认为中标公司。', False),
    ('某大学智能体平台采购结果公告', '示例科技有限公司通过审核，但未确认为中标公司。', False),
])
def test_chapter_five_uses_award_as_milestone_without_inventing_event_date(title, quote, expected):
    from industry_fact_contracts import chapter_coverage
    from industry_research import select_chapter_evidence
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    body = title + '\n\n' + quote
    source = SimpleNamespace(title=title, content=body, source_type='web', credibility_score=95,
                             source_metadata={}, url='https://example.edu.cn/procurement/result')
    extracted = [annotate_fact(fact, SCOPE) for fact in extract_industry_source_facts([source], SCOPE)]
    facts = [attach_contract(fact, SCOPE, body) for fact in attach_provenance(extracted, [source])]
    chapter_title, requirements = INDUSTRY_REPORT_OUTLINE[4]
    package = select_chapter_evidence({'facts': facts, 'industry_scope': SCOPE}, chapter_title, requirements)
    rows = chapter_coverage(package, 5, [fact['evidence_id'] for fact in package['facts']])
    coverage = {row['question']: row['evidence_ids'] for row in rows}
    assert bool(coverage['商业化里程碑与终端需求']) is expected
    assert not coverage['有日期的主体事件']


def test_chapter_five_requires_adoption_or_attention_evidence():
    contract = {'report_admitted': True, 'tasks': ['event'], 'source_role': 'opinion'}
    anecdote = '2026年2月，一个智能体在论坛发表了一篇批评文章。'
    launch = '2026年2月，甲企业开放智能体测试平台。'
    attention = '根据平台统计，智能体相关讨论量在样本期间增加。'
    assert not chapter_admitted({'evidence_quote': anecdote, 'fact_contract': {**contract, 'statement': anecdote}}, 5)
    assert chapter_admitted({'evidence_quote': launch, 'fact_contract': {**contract, 'statement': launch}}, 5)
    assert chapter_admitted({'evidence_quote': attention, 'fact_contract': {**contract, 'statement': attention}}, 5)


@pytest.mark.parametrize(('url', 'quote', 'expected'), [
    ('https://www.cac.gov.cn/report', '相关平台持续下架违规智能体，打击恶意引流行为。', True),
    ('https://www.cac.gov.cn/report', '地方网信办拟对相关网站采取下架违规智能体服务措施。', False),
    ('https://news.example.com/report', '地方网信办通报，相关网站已下架违规智能体服务。', False),
])
def test_policy_execution_uses_observed_action_from_official_source(url, quote, expected):
    from industry_fact_contracts import chapter_coverage

    source = SimpleNamespace(title='智能体平台治理通报', content=quote, source_type='web',
                             source_metadata={'module': '政策与监管'}, credibility_score=95, url=url)
    extracted = [annotate_fact(fact, SCOPE) for fact in extract_industry_source_facts([source], SCOPE)]
    facts = [attach_contract(fact, SCOPE, quote) for fact in attach_provenance(extracted, [source])]
    rows = chapter_coverage({'facts': facts, 'industry_scope': SCOPE}, 3,
                            [fact['evidence_id'] for fact in facts])
    execution = next(row for row in rows if row['question'] == '实际执行材料')
    assert bool(execution['evidence_ids']) is expected
    assert all(fact['fact_contract']['source_role'] != 'policy_primary' for fact in facts)


def make_fact(chapter, quote, *, eid=EID, background=False):
    task = {3: 'policy', 4: 'market', 5: 'event', 6: 'competition'}[chapter]
    fact = {'evidence_id': eid, 'evidence_quote': quote, 'fact': quote,
            'source_url': 'https://example.gov.cn/report', 'evidence_scope': 'industry_level',
            'fact_contract': {'statement': quote, 'report_admitted': True, 'tasks': [task],
                              'sample_boundary': '仅限样本' if background else '',
                              'quantity_type': 'amount' if chapter == 4 else 'other',
                              'source_role': 'policy_primary' if chapter == 3 else 'source_statement'}}
    if chapter == 4:
        fact.update(numeric_context={'metric': '市场规模', 'value': '4925.2', 'unit': '亿元',
                                     'definition': '中国智能体市场规模', 'geography': '中国大陆',
                                     'period': '2030', 'is_forecast': True},
                    numeric_validation={'passed': True})
    return fact


def check_draft(chapter, quote, text, *, conclusion=None):
    claim = {'question': QUESTIONS[chapter], 'text': text, 'evidence_ids': [EID]}
    if conclusion:
        claim['conclusion'] = conclusion
    package = {'facts': [make_fact(chapter, quote)], 'industry_scope': SCOPE}
    return package, validate_analyses([claim], package, chapter, [EID])


@pytest.mark.parametrize(('chapter', 'quote', 'draft', 'code', 'guide'), [
    (3, POLICY, '第九条规定企业应当保护用户知情权，办法于2025年3月1日施行。',
     'analysis_unauthorized_legal_statement', '第九条'),
    (4, MARKET, '爱分析预计中国智能体市场规模将达到6000亿元。',
     'analysis_unauthorized_number', '6000亿元'),
    (4, MARKET, '爱分析披露中国智能体市场规模已经达到4925.2亿元。',
     'forecast_presented_as_actual', '同一分句'),
    (5, EVENT, '多个来源交叉印证了甲公司推出智能体部署工具的事件。',
     'source_corroboration_overstated', '单一来源'),
    (6, COMPETITION, '厂商层级分布说明整个行业存在低门槛。',
     'entry_barrier_inference_unsupported', '按原文描述功能'),
])
def test_rejected_draft_routes_to_actionable_rewrite(chapter, quote, draft, code, guide):
    package, (accepted, rejected) = check_draft(chapter, quote, draft, conclusion=draft)
    assert not accepted
    rejection, = rejected
    assert code in rejection['issues']
    detail, = [row for row in rejection['details'] if row['code'] == code]
    if code == 'analysis_unauthorized_legal_statement':
        assert {'第九条', '2025年3月1日'} <= set(detail['unmatched_phrases'])
    elif code == 'analysis_unauthorized_number':
        assert detail['unauthorized_numbers'] == ['6000亿元']
        assert detail['authorized_numbers'] == ['4925.2亿元']
        assert 'derived_forecast_unvalidated' in rejection['issues']
    elif code == 'forecast_presented_as_actual':
        assert detail['number'] == '4925.2亿元' and detail['message']
    plan = recovery_plan({chapter: {'analysis_rejections': rejected}}, {chapter: package})
    task = next(task for task in plan['tasks'] if task['question'] == QUESTIONS[chapter])
    assert task['action'] == 'narrow_conclusion'
    assert guide in task['feedback'] and len(task['feedback']) <= 500
    assert task['revision_draft']['text'] == draft


def test_primary_customer_concentration_strict_bound_cannot_be_written_as_equality():
    from industry_research import claim_semantic_issues

    fact = {'evidence_id': EID,
            'numeric_context': {'value': '30', 'unit': '%', 'comparator': '<'},
            'numeric_validation': {'passed': True}}
    assert not claim_semantic_issues('前五大客户收入合计占比不到30%。', [fact])
    issue, = claim_semantic_issues('前五大客户收入合计占比为30%。', [fact])
    assert issue['code'] == 'upper_bound_presented_as_equality'
    assert issue['number'] == '30%'
    assert issue['evidence_ids'] == [EID]


def test_business_impact_requires_regulatory_basis_and_preserves_strict_verbatim_fields():
    text = '这项义务的业务含义是，在产品设计层面企业必须为用户保留可见的告知入口。'
    _, (accepted, rejected) = check_draft(3, POLICY, text)
    assert accepted and not rejected
    _, (accepted, rejected) = check_draft(3, '有关行业情况已在公开材料中介绍。', text)
    assert not accepted and 'analysis_unauthorized_legal_statement' in rejected[0]['issues']
    _, (accepted, rejected) = check_draft(3, POLICY, '企业，必须缴纳额外的运营保证金。')
    assert not accepted and 'analysis_unauthorized_legal_statement' in rejected[0]['issues']
    _, (accepted, rejected) = check_draft(3, POLICY, text + '据第九条于2025年8月1日施行。')
    assert not accepted
    assert {'第九条', '2025年8月1日'} == set(rejected[0]['details'][0]['unmatched_phrases'])


def test_product_threshold_exemption_does_not_exempt_a_separate_industry_claim():
    fact = make_fact(5, EVENT)
    text = '工具通过配置模板简化部署降低门槛，使用门槛较低。'

    def codes(text):
        return {issue['code'] for issue in claim_contract_issues(f'{text} {EID}', [fact])}

    assert 'entry_barrier_inference_unsupported' not in codes(text)
    assert 'entry_barrier_inference_unsupported' in codes(text + '该行业进入壁垒较高。')
    assert 'entry_barrier_inference_unsupported' in codes('产品使用门槛，行业门槛较低。')
    fact['evidence_quote'] = '产品文档明确说明配置模板可以降低门槛。'
    assert 'entry_barrier_inference_unsupported' not in codes('文档介绍了低门槛的配置工具。')


def test_background_feedback_and_writer_ref_classification():
    direct = make_fact(6, COMPETITION, eid='E-000000000001')
    background = make_fact(6, COMPETITION, background=True)
    package = {'facts': [direct, background], 'industry_scope': SCOPE}
    question = QUESTIONS[6]
    claim = {'question': question, 'text': '所引样本的产品覆盖不同场景，厂商按服务类型分层。', 'evidence_ids': [EID]}
    _, rejected = validate_analyses([claim], package, 6, [direct['evidence_id'], EID])
    assert {'code': 'background_presented_as_answer', 'direct_ids': [direct['evidence_id']],
            'background_ids': [EID]} in rejected[0]['details']
    plan = recovery_plan({6: {'analysis_rejections': rejected}}, {6: package})
    task = next(task for task in plan['tasks'] if task['question'] == question)
    assert task['action'] == 'narrow_conclusion' and '仅作背景' in task['feedback']
    packets, _ = compile_jobs(package, 6, only_questions=[question])
    packet, = packets
    row, = packet['questions']
    assert [packet['_refs'][ref] for ref in row['direct_refs']] == [direct['evidence_id']]
    assert [packet['_refs'][ref] for ref in row['background_refs']] == [EID]
    assert set(row['direct_refs'] + row['background_refs']) == set(row['allowed_refs'])
    assert len(job_prompt(packet)) <= MAX_PROMPT_CHARS
    assert not has_internal_prompt_leakage('direct_refs background_refs authorized_numbers')
    fact = make_fact(4, MARKET)
    assert writer_card('F1', fact)['authorized_numbers'] == ['4925.2亿元']
    fact['numeric_validation']['passed'] = False
    assert writer_card('F1', fact)['authorized_numbers'] == []


def test_actionable_guide_reaches_single_question_retry_prompt(monkeypatch):
    draft = '爱分析披露中国智能体市场规模已经达到4925.2亿元。'
    package, (_, rejected) = check_draft(4, MARKET, draft)
    plan = recovery_plan({4: {'analysis_rejections': rejected}}, {4: package})
    task = next(task for task in plan['tasks'] if task['question'] == QUESTIONS[4])
    monkeypatch.setenv('INDUSTRY_EDITORIAL_MAX_CALLS', '0')
    sent = []

    def invoke(role, prompt, trace):
        sent.append(prompt)
        return '{"answers":[{"question_id":"Q1","status":"insufficient","reason":"仅验证重试提示。"}]}'

    generate_questions(package, 4, '市场规模与增长', invoke, lambda *args, **kwargs: None, None,
                       retry_questions=[task['question']], retry_tasks=[task])
    prompt, = sent
    assert task['feedback'] in prompt and len(prompt) <= MAX_PROMPT_CHARS


@pytest.mark.parametrize(('quote', 'expected'), [
    ('摘要：据知名AI研究机构爱分析测算数据显示，中国智能体市场规模将从2025年的256.8亿元增长至2030年的4925.2亿元，复合年增长率高达80.5%',
     {'256.8': ('2025', 'historical_base'), '4925.2': ('2030', 'forecast'), '80.5': ('2025—2030', 'forecast')}),
    ('爱分析测算，2025年中国智能体市场规模为256.8亿元，预计2030年将增长至4925.2亿元，五年复合年增长率（CAGR）高达80.5%',
     {'256.8': ('2025', 'historical_base'), '4925.2': ('2030', 'forecast'), '80.5': ('2025—2030', 'forecast')}),
    ('白皮书数据显示，中国企业级AI智能体市场正呈现爆发式增长态势。2025年，该市场规模已达到212亿元，预计到2026年将增至449亿元，而到2029年，这一数字有望突破3320亿元，2024-2029年的年复合增长率（CAGR）高达107%',
     {'212': ('2025', 'historical_base'), '449': ('2026', 'forecast'), '3320': ('2029', 'forecast')}),
    ('中国智能体市场2025-2030年CAGR达80.5%，规模将达4925亿元',
     {'4925': ('2030', 'forecast'), '80.5': ('2025—2030', 'forecast')}),
    ('二、五年狂飙80.5%，中国智能体市场规模将在2030年冲破4900亿元大关',
     {'4900': ('2030', 'forecast')}),
    ('2025-2030年间，中国智能体市场总规模将迎来爆发式增长。爱分析测算，市场规模将从2025年的256.8亿元大幅跃升至2030年的4925.2亿元，五年间将实现高达80.5%的复合年增长率（CAGR）',
     {'256.8': ('2025', 'historical_base'), '4925.2': ('2030', 'forecast'), '80.5': ('2025—2030', 'forecast')}),
])
def test_compound_market_numbers_pass_real_extraction_and_validation(quote, expected):
    source = SimpleNamespace(title='爱分析：中国智能体市场', content=quote, source_type='report',
                             source_metadata={'module': '市场规模与增长'}, credibility_score=80,
                             url='https://example.org/report')
    facts = [annotate_fact(fact, SCOPE) for fact in extract_industry_source_facts([source], SCOPE)]
    assert len(facts) == len(expected)
    for fact in attach_provenance(facts, [source]):
        assert fact['evidence_quote'] == quote
        assert fact['numeric_validation'] == {'passed': True, 'missing_fields': []}
        context = fact['numeric_context']
        period, nature = expected[context['value']]
        assert context['period'] == period and context['definition']
        assert context['is_forecast'] is (nature == 'forecast')
        assert numeric_temporal_attribute(quote, context['metric'], context['value'], context['unit']) == nature
        contracted = attach_contract(fact, SCOPE, quote)
        assert chapter_admitted(contracted, 4), contracted['fact_contract']['issues']
        if context['value'] in {'4900', '3320'}:
            assert contracted['fact_contract']['comparator'] == '>'


@pytest.mark.parametrize(('quote', 'value', 'unit'), [
    ('企業級智能體收入由2024年的人民幣47.5百萬元增至2025年的人民幣165.7百萬元，增幅達248.8%。',
     '165.7', '百万元'),
    ('企業級智能體業務的毛利潤由2024年的人民幣23.4百萬元增至2025年的人民幣86.7百萬元，同比增長270.5%，毛利率由2024年的49.3%略微上升至2025年的52.3%。',
     '52.3', '%'),
])
def test_filed_agent_financials_bind_latest_year_without_inventing_geography(quote, value, unit):
    source = SimpleNamespace(title='智譜2025年年度報告', content=quote, source_type='report',
                             source_metadata={'module': '商业模式与盈利逻辑', 'company_name': '智谱',
                                              'evidence_scope': 'representative_company'},
                             credibility_score=95,
                             url='https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0419/2026041900086_c.pdf')
    facts = [annotate_fact(fact, SCOPE) for fact in extract_industry_source_facts([source], SCOPE)]
    fact = next(fact for fact in attach_provenance(facts, [source]) if fact.get('numeric_validation', {}).get('passed'))
    contracted = attach_contract(fact, SCOPE, quote)
    context = contracted['numeric_context']
    assert (context['value'], context['unit'], context['period']) == (value, unit, '2025')
    assert not context.get('geography')
    assert chapter_admitted(contracted, 10)
    assert contracted['fact_contract']['sample_boundary']
    assert not contracted['fact_contract']['risk_admitted']


def test_model_prose_artifacts_are_removed_before_binding_and_escaping():
    finding = '智能体部署工具使用可复用的配置模板。'
    draft = {'conclusion': rf'\*\*{finding}\*\*（REFS: [F1]）',
             'text': finding + r'(refs: ["F1"]) \[1\]\[2\]'}
    result, changes = normalize_analysis(draft, [])
    assert result == {'conclusion': finding, 'text': finding}
    assert changes == ['model_formatting_removed', 'whitespace_normalized']
    assert statement_markdown(draft['conclusion']) == finding
    assert statement_markdown(draft['text'] + ' <test> [原文]') == finding + r' &lt;test&gt; \[原文\]'
    raw_source = '3. **技术端**：多智能体协作、低延迟交互技术突破，端侧推理成本下降[2][7]（见[2025]及[原文]）。'
    rendered = statement_markdown(raw_source)
    assert r'\*' not in rendered and r'\[2\]' not in rendered and r'\[7\]' not in rendered
    assert rendered == r'3. 技术端：多智能体协作、低延迟交互技术突破，端侧推理成本下降（见\[2025\]及\[原文\]）。'


def test_dynamic_chart_sizing_and_line_budget_prevent_truncation(monkeypatch):
    from io import BytesIO
    from PIL import Image
    import industry_chart_renderer as charts

    captured = []
    original_render = charts._render

    def spy_render(canvas, vega=None):
        captured.append((canvas.height, [s[3] for s in canvas.shapes if s[0] == 'text']))
        return original_render(canvas, vega)

    monkeypatch.setattr(charts, '_render', spy_render)
    chain_detail = '；'.join(['上游算力芯片、云基础设施与高质量训练数据集加速供给，企业级智能体平台持续演进'] * 1)
    long_chain = chain_detail + '，涵盖多模态感知、记忆调度与任务编排等核心环节能力建设。'
    chain_png = charts.render_industry_chain_diagram({
        'title': '产业链分工图',
        'stages': [
            {'label': '上游', 'detail': '算力与云底座'},
            {'label': '中游', 'detail': '大模型与编排平台'},
            {'label': '下游', 'detail': long_chain},
        ],
    })
    assert chain_png and chain_png.startswith(b'\x89PNG\r\n\x1a\n')
    with Image.open(BytesIO(chain_png)) as im:
        assert im.height > 330 * charts.SCALE

    long_event = '国家网信办等三部门联合印发《智能体规范应用与创新发展实施意见》，明确安全底线、分类分级治理框架与用户自主决策知情权及授权边界要求。'
    timeline_png = charts.render_timeline_diagram({
        'title': '行业关键里程碑',
        'events': [
            {'date': '2025年05月', 'event': '推出新一代编程智能体。'},
            {'date': '2026年05月', 'event': long_event},
        ],
    })
    assert timeline_png and timeline_png.startswith(b'\x89PNG\r\n\x1a\n')
    assert len(captured) == 2
    assert all('…' not in line for _, lines in captured for line in lines)


def test_checkpoint_short_paths_and_full_digest(tmp_path):
    root = tmp_path / ('s' * max(1, 135 - len(str(tmp_path)) - 1))
    assert len(str(root)) >= 130
    store = ResearchObjectStore()
    store.mode, store.local_root = 'local', root
    project = SimpleNamespace(id=1, industry_checkpoint_store=store, industry_statement_plans={4: {'id': 4}})
    key = binding(project, 'clean', 'risk')
    folder = prefix(project, key)
    assert folder.endswith('/' + key[:16])
    save_chapter(project, 'clean', 'risk', 4, 'first section', 'package')
    pointer = json.loads(store.get_text(f'{folder}/4.json'))
    sha = pointer['sha256']
    payload = f'{folder}/4-{sha[:16]}.json'
    assert len(sha) == 64 and digest(store.get_text(payload)) == sha
    save_chapter(project, 'clean', 'risk', 4, 'second section', 'package')
    head = json.loads(store.get_text(f'{folder}/4.json'))['sha256']
    assert json.loads(store.get_text(f'{folder}/4.previous.json')) == pointer
    assert restore_chapters(project, 'clean', 'risk', {4: 'package'}) == {4: 'second section'}
    head_key = f'{folder}/4-{head[:16]}.json'
    store.put_text(head_key, store.get_text(head_key).replace('second', 'tampered'))
    assert restore_chapters(project, 'clean', 'risk', {4: 'package'}) == {4: 'first section'}
    assert restore_chapters(project, 'clean', 'risk', {4: 'other package'}) == {}


@pytest.mark.parametrize('legacy_folder', [False, True])
def test_checkpoint_legacy_content_lookup_and_previous_pointer(legacy_folder):
    data = {}

    def get_text(key):
        if key not in data:
            raise FileNotFoundError(key)
        return data[key]

    store = SimpleNamespace(get_text=get_text, put_text=lambda key, text, *args: data.update({key: text}))
    project = SimpleNamespace(id=1, industry_checkpoint_store=store, industry_statement_plans={4: {'id': 4}})
    key = binding(project, 'clean', 'risk')
    folder = prefix(project, key)
    old_folder = f'{folder.rsplit("/", 1)[0]}/{key}' if legacy_folder else folder
    text = encode({'version': VERSION, 'chapter': 4, 'section': 'legacy section',
                   'plan': {'id': 4}, 'package_sha256': digest('package')})
    sha = digest(text)
    pointer = encode({'version': VERSION, 'sha256': sha})
    data.update({f'{old_folder}/4.json': pointer, f'{old_folder}/4-{sha}.json': text})
    assert restore_chapters(project, 'clean', 'risk', {4: 'package'}) == {4: 'legacy section'}
    save_chapter(project, 'clean', 'risk', 4, 'new section', 'package')
    assert data[f'{folder}/4.previous.json'] == pointer
    del data[f'{folder}/4.json']
    assert restore_chapters(project, 'clean', 'risk', {4: 'package'}) == {4: 'legacy section'}


def test_issuer_revenue_preserves_disclosed_quarter_and_perimeter():
    from industry_grounding import issuer_revenue, metric_period_region
    from industry_research import number_key

    quote = '2026年第三季度，智能雲基礎設施收入為人民幣82億元，同比增長94%。'
    filing = 'https://www.hkexnews.hk/listedco/listconews/sehk/2026/1116/2026111600627_c.pdf#page=3'
    metric = issuer_revenue(quote, filing, '百度')
    assert metric['issuer_scope'] == '百度'
    assert metric['period'] == '2026年第三季度'
    assert 'geography' not in metric
    assert number_key('82億元') == number_key('82亿元')
    assert metric_period_region(quote, metric['metric'], metric['value'], metric['unit']) == ('2026年第三季度', '')
    assert issuer_revenue(quote, 'https://example.org/copied-filing', '百度') is None


def test_future_breakthrough_is_local_to_the_forecast_metric():
    from industry_passages import numeric_temporal_attribute

    quote = '中国企业活跃智能体数量将在2031年突破3.5亿规模，年复合增长率达到135%以上。'
    assert numeric_temporal_attribute(quote, '活跃智能体数量', '3.5', '亿') == 'forecast'
    assert numeric_temporal_attribute(quote, '复合增长率', '135', '%') == 'reported'

def test_issuer_concentration_binds_each_upper_bound_to_its_own_denominator():
    from industry_grounding import issuer_metrics

    quote = ('截至2026年3月31日止財務年度，我們不到12%的總收入來自我們的前五大客戶的總和，'
             '及不到26%的總營業成本及運營費用來自前五大供應商的總和。')
    filing = 'https://www.hkexnews.hk/listedco/listconews/sehk/2026/0618/2026061800845_c.pdf#page=141'
    rows = issuer_metrics(quote, filing, '阿里')
    assert [(x['definition'], x['comparator'], x['value']) for x in rows] == [
        ('集团总收入', '<', '12'), ('集团总营业成本及运营费用', '<', '26')
    ]
    assert not issuer_metrics(quote, 'https://example.org/copied-filing', '阿里')



def test_investor_financing_keeps_the_two_round_total_bound_to_one_company():
    from industry_analysis import capital_event_answer

    url = 'https://www.cathaycapital.com/investment/'
    quote = 'To date, DeepWisdom has completed both its Series A and Series A+ rounds, raising a total of US$31 million.'
    anchor = 'DeepWisdom is a company focused on foundation agent technology.'
    source = SimpleNamespace(title='Cathay Capital investment in DeepWisdom', url=url,
                             content=f'{quote}\n\n{anchor}', source_type='web', credibility_score=85,
                             source_metadata={'module': '投融资与资本市场', 'publisher': '凯辉基金',
                                              'evidence_scope': 'capital_market'})
    scope = {'industry_name': 'AI智能体', 'segments': ['智能体'], 'capital_market': 'summary'}
    [fact] = [annotate_fact(item, scope) for item in extract_industry_source_facts([source], scope)
              if item['evidence_quote'] == quote]
    assert fact['scope_match'] == 'in_scope'
    wrong_anchor = {**fact, 'scope_match': '', 'scope_anchor_quote': anchor.replace('DeepWisdom', 'Another firm')}
    assert annotate_fact(wrong_anchor, scope)['scope_match'] != 'in_scope'

    question = {'id': 'financing', 'question': '一级市场融资与并购事件', 'direct_refs': ['F1']}
    packet = {'_refs': {'F1': 'E-FINANCING'}, '_facts': {'E-FINANCING': fact}}
    [claim] = capital_event_answer(question, packet)['claims']
    assert 'A轮及A+轮，两轮合计融资 US$31 million' in claim['conclusion']
    assert '单轮融资金额待查' in claim['analysis']
    assert claim['refs'] == ['F1']


def test_unreviewed_risk_scores_stay_out_of_the_assessment():
    from industry_reasoning import apply_risk_support, claim_id
    from industry_research import normalize_risk, risk_repair_package

    name = '数据口径与证据可靠性风险'
    evidence = [{'evidence_id': f'E-{n:012X}', 'scope_match': 'in_scope',
                 'source_url': f'https://example.org/{n}', 'evidence_scope': 'industry_level',
                 'module': '市场规模与增长', 'fact': '中国企业级智能体市场的统计口径存在差异。'}
                for n in range(4)]
    refs = [fact['evidence_id'] for fact in evidence]
    reason = '发布方的统计边界不同，定义差异限制直接比较。'
    scored = {'name': name, 'score': 45, 'level': 'medium', 'reason': reason, 'evidence_ids': refs}
    rejected = normalize_risk({'dimensions': [scored]}, evidence)
    row = next(d for d in rejected['dimensions'] if d['name'] == name)
    assert row['score'] is None and row['unknown_cause'] == 'too_many_risk_citations'
    repair = risk_repair_package({'facts': evidence, 'dimension_evidence_ids': {name: refs}}, rejected)
    assert [item['name'] for item in repair['dimensions_to_repair']] == [name]

    row = {**scored, 'evidence_ids': refs[:2]}
    cid = claim_id({'question': name, 'text': reason, 'evidence_ids': row['evidence_ids']}, 14)
    pending = apply_risk_support({'dimensions': [row]}, {}, evidence, {})
    assert pending['assessed_dimension_count'] == 0
    assert pending['dimensions'][0]['unknown_cause'] == 'claim_support_pending'
    assert pending['dimensions'][0]['validation_diagnostic']['original_score'] == 45
    supported = apply_risk_support({'dimensions': [row]}, {'reviews': {cid: {'status': 'supported'}}}, evidence, {})
    assert supported['assessed_dimension_count'] == 1
    assert supported['dimensions'][0]['score'] == 45


def test_service_stop_and_migration_show_platform_impact_only():
    from industry_analysis import documented_risk_answer
    from industry_research import risk_fact_applicable

    facts = [
        {'source_url': 'https://yuanqi.tencent.com/cl/service-discontinuation',
         'evidence_quote': '通过元器平台发布到其他渠道（包括公众号、服务号、微信客服等）的智能体将不支持响应用户对话'},
        {'source_url': 'https://yuanqi.tencent.com/cl/adp-guide',
         'evidence_quote': '智能体设置与自定义工具需要在 ADP 重新设置一次'},
    ]
    for fact in facts:
        fact.update(evidence_scope='representative_company', scope_match='in_scope', module='行业风险与不确定性')
        assert not risk_fact_applicable(fact, '技术迭代与替代风险')

    question = {'id': 'replacement', 'question': '行业经营与技术研发风险', 'direct_refs': ['F1', 'F2']}
    packet = {'_refs': {'F1': 'E-STOP', 'F2': 'E-MIGRATE'}, '_facts': dict(zip(('E-STOP', 'E-MIGRATE'), facts))}
    stop, migration = documented_risk_answer(question, packet)['claims']
    assert stop['refs'] == ['F1'] and migration['refs'] == ['F2']
    assert '经元器发布' in stop['conclusion']
    assert '重新设置智能体配置和自定义工具' in migration['conclusion']
    assert not documented_risk_answer({**question, 'direct_refs': ['F1']}, packet)


def test_financing_sample_ratio_keeps_its_application_denominator():
    from industry_grounding import financing_sample_share, sample_boundary

    url = 'https://zhidx.com/p/sample.html'
    quote = ('2026年上半年中国AI产业链上亿元融资共77起。'
             '据智东西统计，在上半年国内AI产业链上亿元融资中，AI应用方向融资事件最多，共33起，占比43%。'
             '在AI应用方向中，视频生成融资最集中；AI Agent共6起，占比18%。')
    [metric] = financing_sample_share(quote, url)
    assert metric['value'] == '18'
    assert metric['period'] == '2026上半年'
    assert metric['definition'] == '中国超亿元AI应用融资事件样本中划为AI Agent的事件比例'
    assert '样本' in sample_boundary({'numeric_context': metric, 'evidence_quote': quote, 'source_url': url})
    assert not financing_sample_share(quote.replace('在AI应用方向中', '在所有融资中'), url)
    assert not financing_sample_share(quote, 'https://example.org/reprint')


def test_customer_service_forecast_does_not_license_a_new_population():
    from industry_fact_contracts import _definition_has_unauthorized_quantity
    from industry_grounding import predicted_service_agent_adoption

    url = 'https://www.idc.com/resource-center/blog/section-idc-futurescape-2026智能体十大预测发布/'
    quote = '到2029年，30%的中国500强企业将运用AI客户服务智能体，主动且个性化地联系客户。'
    [metric] = predicted_service_agent_adoption(quote, url)
    assert metric['period'] == '2029' and metric['is_forecast'] is True
    assert metric['value'] == '30'
    assert not _definition_has_unauthorized_quantity(metric['definition'], quote, '30', '%')
    assert _definition_has_unauthorized_quantity('中国1000强企业', quote, '30', '%')
    assert not predicted_service_agent_adoption(quote.replace('500强', '所有'), url)



def test_market_table_keeps_forecast_distinct_from_same_reported_value():
    from industry_analysis import market_table

    base = {'fact_contract': {'comparator': '='}, 'numeric_validation': {'passed': True}}
    context = {'metric': '市场规模', 'value': '50', 'unit': '亿元', 'period': '2029',
               'geography': '中国大陆', 'definition': '中国智能体市场'}
    forecast = {**base, 'evidence_id': 'E-FORECAST', 'numeric_context': {**context, 'is_forecast': True}}
    reported = {**base, 'evidence_id': 'E-REPORTED', 'numeric_context': {**context, 'is_forecast': False}}
    table, included = market_table([forecast, reported])
    rows = [line for line in table.splitlines() if line.startswith('| 2029')]
    assert included == {'E-FORECAST', 'E-REPORTED'} and len(rows) == 2
    assert '预测/目标值' in rows[0] and 'E-REPORTED' not in rows[0]
    assert '来源报告值' in rows[1] and 'E-FORECAST' not in rows[1]
    assert '相同期间与列示值合列展示' not in table
    second_forecast = {**forecast, 'evidence_id': 'E-SECOND-FORECAST'}
    grouped, grouped_ids = market_table([forecast, second_forecast])
    assert '相同期间与列示值合列展示' in grouped
    assert grouped_ids == {'E-FORECAST', 'E-SECOND-FORECAST'}


def test_standard_registry_keeps_two_explicit_date_fields():
    from industry_grounding import official_standard_dates

    url = 'https://std.samr.gov.cn/hb/search/stdHBDetailed?id=example'
    title = '人工智能 关键基础技术 多智能体协同技术要求'
    quote = '标准号 YD/T 7360—2026 发布日期 2026-08-17 实施日期 2026-12-01'
    assert official_standard_dates(quote, url, title) == ('2026-08-17', '2026-12-01')
    assert official_standard_dates(quote.replace('08-17', '08-99'), url, title) is None
    assert official_standard_dates(quote.replace('发布', '成文'), url, title) is None
    assert official_standard_dates(quote, 'https://example.org/std/reprint', title) is None



def test_group_review_retries_a_stale_response_without_accepting_its_verdict(monkeypatch):
    import json

    from industry_research_stages import review_in_groups

    monkeypatch.setenv('INDUSTRY_REVIEW_FORMAT_RETRIES', '1')
    statement = '企业本次披露的期末应收账款已经在附注列出。'
    evidence_id = 'E-TEST12345'
    claim = {'claim_id': 'C-TEST12345', 'chapter': 8, 'question': '披露内容',
             'text': statement, 'evidence_ids': [evidence_id]}
    fact = {'evidence_id': evidence_id, 'fact_contract': {'report_admitted': True, 'statement': statement},
            'provenance': {'locator': {'status': 'verified'}}}
    prompts = []

    def reviewer(prompt):
        prompts.append(prompt)
        packet = json.JSONDecoder().raw_decode(prompt[prompt.index('\n{"version":') + 1:])[0]
        is_retry = len(prompts) == 2
        return json.dumps({'packet_fingerprint': packet['packet_fingerprint'] if is_retry else 'stale',
            'reviews': [{'claim_id': claim['claim_id'], 'status': 'supported' if is_retry else 'unsupported',
                         'reason': '所引原文已经直接披露该会计科目。',
                         'quotes': [{'evidence_id': evidence_id, 'quote': statement}]}]}, ensure_ascii=False)

    result = review_in_groups([claim], [fact], reviewer, max_requests=2)
    assert result['attempts'] == 2
    assert result['groups'][0]['reviews'][claim['claim_id']]['diagnostic_code'] == 'stale_packet_fingerprint'
    assert result['groups'][1]['format_retry']
    assert result['reviews'][claim['claim_id']]['status'] == 'supported'



def test_historical_series_requires_a_single_comparable_source_and_excludes_forecast_cagr():
    from industry_fact_contracts import chapter_coverage

    def fact(eid, period, publisher, *, rate=False, forecast=False):
        nature = 'forecast' if forecast else 'reported'
        return {'evidence_id': eid, 'publisher': publisher,
                'numeric_validation': {'passed': True},
                'fact_contract': {'report_admitted': True, 'tasks': ['market'], 'statement': '中国智能体市场金额。',
                                  'quantity_type': 'growth' if rate else 'amount'},
                'numeric_context': {'metric': '复合增长率' if rate else '市场规模', 'period': period,
                                    'value': '10', 'unit': '%' if rate else '亿元', 'geography': '中国大陆',
                                    'definition': '中国智能体市场', 'is_forecast': forecast, 'value_nature': nature}}

    def history(facts):
        return next(row for row in chapter_coverage({'facts': facts}, 4,
                    [f['evidence_id'] for f in facts]) if row['question'] == '近三至五年历史序列与CAGR')

    rows = [fact('E-FIRST1', '2022', '甲'), fact('E-FIRST2', '2023', '甲'),
            fact('E-SECOND', '2024', '乙'), fact('E-FUTURE', '2024—2028', '甲', rate=True, forecast=True)]
    assert not history(rows)['historical_series_available']
    assert not history(rows)['cagr_available']
    rows += [fact('E-FIRST3', '2024', '甲'), fact('E-HISTORY', '2022—2024', '甲', rate=True)]
    result = history(rows)
    assert result['historical_series_available'] and result['cagr_available']
    assert result['evidence_ids'] == ['E-FIRST1', 'E-FIRST2', 'E-FIRST3', 'E-HISTORY']



def test_filed_product_margin_keeps_the_issuer_scope_and_half_year():
    from industry_grounding import issuer_product_financials
    from industry_research import select_chapter_evidence
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    quote = '其中，截至2025年6月30日止六個月本集團新增的智能體一體機業務毛利率為58.5%。'
    source = SimpleNamespace(title='示例公司中期報告', content=quote, source_type='web',
                             source_metadata={'module': '细分赛道与产业链', 'evidence_scope': 'representative_company'},
                             credibility_score=85, url='https://www.hkexnews.hk/listedco/listconews/sehk/2025/0926/2025092602219_c.pdf')
    extracted = [annotate_fact({**f, 'company_name': '示例公司'}, SCOPE)
                 for f in extract_industry_source_facts([source], SCOPE)]
    facts = [attach_contract(f, SCOPE, quote) for f in attach_provenance(extracted, [source])]
    title, requirements = INDUSTRY_REPORT_OUTLINE[1]
    package = select_chapter_evidence({'facts': facts, 'industry_scope': SCOPE}, title, requirements)
    card, = package['facts']
    assert card['numeric_context']['period'] == '截至2025年6月30日止六個月'
    assert card['numeric_context']['value'] == '58.5'
    assert card['fact_contract']['sample_boundary']
    assert not card['fact_contract']['risk_admitted']
    assert not issuer_product_financials(quote, 'https://example.com/reprint')

def test_official_app_store_notice_distinguishes_required_action_from_enforcement():
    from industry_fact_contracts import observed_policy_action
    from industry_passages import policy_obligation
    from industry_research import risk_fact_applicable

    quote = '应用分发平台应加强在架智能体适配验证情况巡查，对未完成适配验证的智能体应采取限期整改、下架处置等措施。'
    source = SimpleNamespace(
        title='工业和信息化部办公厅关于加强智能体终端设备进网管理的通知',
        content='（四）加强智能体分发管理。' + quote, source_type='web',
        source_metadata={'module': '政策与监管', 'published_date': '2026-11-06'},
        credibility_score=95, url='https://www.miit.gov.cn/jgsj/xgj/sbgl/art/2026/example.html',
    )
    extracted = [annotate_fact(f, SCOPE) for f in extract_industry_source_facts([source], SCOPE)]
    facts = [attach_contract(f, SCOPE, source.content) for f in attach_provenance(extracted, [source])]
    fact = next(f for f in facts if '应采取限期整改' in f['fact_contract']['statement'])
    actor, modal, action = policy_obligation(fact['fact_contract']['statement'])
    assert '分发平台' in actor and '未完成适配验证' in actor
    assert modal == '应' and '下架处置' in action
    assert fact['fact_contract']['source_role'] == 'policy_primary'
    assert risk_fact_applicable(fact, '政策与监管风险')
    assert not observed_policy_action(source.url, quote)
    assert policy_obligation('平台应采取鼓励措施，支持应用创新。') is None

    from industry_research import normalize_risk
    dimension = '政策与监管风险'
    row = {'name': dimension, 'score': 45, 'evidence_ids': [fact['evidence_id']]}
    row['reason'] = '应用分发平台对未完成适配验证的智能体应采取限期整改或下架措施。'
    result = normalize_risk({'dimensions': [row]}, [fact], SCOPE)
    assert next(r for r in result['dimensions'] if r['name'] == dimension)['unknown_cause'] == 'app_store_rule_scope_missing'
    row['reason'] = row['reason'].replace('验证的智能体', '验证的在架智能体')
    result = normalize_risk({'dimensions': [row]}, [fact], SCOPE)
    assert next(r for r in result['dimensions'] if r['name'] == dimension)['score'] == 45


def test_developer_feedback_is_verified_without_becoming_a_safety_failure_rate():
    from industry_grounding import agent_collaboration_survey
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    quote = '受访者反馈的最大痛点是状态与上下文在多 Agent 协作中衰减，占 60%'
    source = SimpleNamespace(
        title='阿里云2026年1月至7月 AI Agent 智能体开发者调研报告',
        content=quote + '。第二和第三大痛点分别是死锁雪崩与成本失控。', source_type='web',
        source_metadata={'module': '技术路线对比', 'publisher': '阿里云', 'evidence_scope': 'survey_sample'},
        credibility_score=85, url='https://aliyun.github.io/ai-agent-handbook/survey/archive/2026-original.html',
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, source.content) for f in attach_provenance(extracted, [source])]
    fact, = [f for f in facts if f.get('numeric_context', {}).get('agent_collaboration_survey')]
    assert fact['numeric_validation']['passed']
    assert fact['fact_contract']['report_admitted']
    assert '问卷样本' in fact['fact_contract']['sample_boundary']
    assert not risk_fact_applicable(fact, '技术迭代与替代风险')
    assert not fact['numeric_context'].get('sample_size')
    assert fact['numeric_context']['value'] == '60'
    assert not agent_collaboration_survey(quote, 'https://example.com/reprint')


def test_filed_half_year_margin_binds_to_the_original_year_columns():
    from industry_grounding import issuer_product_financials

    quote = ('截至6月30日止六個月 項目 2026年毛利 2026年毛利率 2025年毛利 2025年毛利率 '
             '（人民幣千元） (%) （人民幣千元） (%) AI智能體及虛實場景註2 23,874 70.7% 14,985 62.4%')
    source = SimpleNamespace(
        title='示例公司 AI智能体中期業績公告', content=quote, source_type='web',
        source_metadata={'module': '细分赛道与产业链', 'evidence_scope': 'representative_company'},
        credibility_score=85, url='https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0827/example.pdf#page=19',
    )
    extracted = [annotate_fact({**f, 'company_name': '示例公司'}, SCOPE)
                 for f in extract_industry_source_facts([source], SCOPE)]
    facts = [attach_contract(f, SCOPE, quote) for f in attach_provenance(extracted, [source])]
    cards = [f for f in facts if f['fact_contract']['report_admitted']]
    assert len(cards) == 2
    assert {(f['numeric_context']['period'], f['numeric_context']['value']) for f in cards} == {
        ('2026年上半年', '70.7'), ('2025年上半年', '62.4')}
    assert all(f['numeric_context']['definition'] == 'AI智能體及虛實場景' for f in cards)
    assert all(f['fact_contract']['sample_boundary'] and not f['fact_contract']['risk_admitted'] for f in cards)
    assert not issuer_product_financials(quote.replace('2025年毛利率', '2026年毛利率'), source.url)
    assert not issuer_product_financials(quote.replace('AI智能體及虛實場景註2', '總計'), source.url)

    from industry_analysis import chain_disclosure_answer
    from industry_question_generation import parse_answers
    from industry_research import select_chapter_evidence
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    package = select_chapter_evidence({'facts': facts, 'industry_scope': SCOPE},
                                      *INDUSTRY_REPORT_OUTLINE[1], deduplicate_statements=True)
    question = '产品业务毛利率样本'
    packets, _ = compile_jobs(package, 2, only_questions={question}, single_question=True)
    packet, = packets
    question_row, = packet['questions']
    assert len(question_row['direct_refs']) == 2
    answer = chain_disclosure_answer(question_row, packet)
    claims, rejected, _ = parse_answers(json.dumps({'answers': [answer]}, ensure_ascii=False), packet)
    assert not rejected
    claim, = claims
    assert '2025年上半年为62.4%' in claim['text']
    assert '2026年上半年为70.7%' in claim['text']


def test_agent_spending_baseline_keeps_its_year_and_exclusions():
    from industry_grounding import agent_product_market_base

    quote = ('中国企业级智能体市场规模（产品及解决方案市场） 2025 | 55.9亿元 | '
             'RaaS模式项目不纳入本次统计范畴。模型微调/Token消费，不纳入统计范畴。')
    source = SimpleNamespace(
        title='艾瑞咨询2026中国企业级AI Agent发展洞察报告 图18', content=quote,
        source_type='web', credibility_score=85,
        source_metadata={'module': '市场规模与增长', 'publisher': '艾瑞咨询', 'published_date': '2026-08-14'},
        url='https://img.jiemian.com/101/original/20260814/178667987998280200.png',
    )
    extracted = [annotate_fact(f, SCOPE) for f in extract_industry_source_facts([source], SCOPE)]
    fact, = [attach_contract(f, SCOPE, quote) for f in attach_provenance(extracted, [source])]
    assert fact['numeric_validation']['passed']
    assert fact['fact_contract']['report_admitted']
    context = fact['numeric_context']
    assert (context['period'], context['value'], context['is_forecast']) == ('2025', '55.9', False)
    for exclusion in ('RaaS模式项目', '模型微调', 'Token消费'):
        assert exclusion in fact['fact_contract']['statement']
    assert not agent_product_market_base(quote, 'https://example.com/unverified')


def test_filed_private_round_keeps_exact_amount_separate_from_strategic_disclosure():
    from industry_analysis import private_round_disclosure
    from industry_grounding import disclosed_private_round

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'full'}
    quote = ('每日互动股份有限公司 2025年半年度报告全文 公司参股的中数睿智则完成'
             '2亿元A+轮融资，此轮融资由鼎晖VGC和北京市人工智能产业投资基金联合领投。')
    source = SimpleNamespace(
        title='每日互动股份有限公司2025年半年度报告全文 参股公司融资',
        content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'capital_market', 'publisher': '每日互动'},
        url='https://static.cninfo.com.cn/finalpage/2025-08-20/1224517816.PDF#page=25',
    )
    extracted = [annotate_fact({**f, 'company_name': '中数睿智'}, scope)
                 for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    fact, = [f for f in facts if f.get('numeric_context', {}).get('disclosed_private_round')]
    assert fact['fact_contract']['report_admitted'] and fact['numeric_validation']['passed']
    assert private_round_disclosure(fact) == 'exact'
    assert fact['numeric_context']['value'] == '2'
    assert not disclosed_private_round(quote.replace('则完成', '拟完成'), source.url)
    assert not disclosed_private_round(quote, 'https://example.com/reprint')


def test_issuer_performance_billing_stays_a_qualitative_company_check(monkeypatch):
    from industry_risk_review import review_risk_checks

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    quote = ('就向客戶提供的若干智能體化營銷服務而言，本集團主要負責向客戶交付指定服務，'
             '且通常按績效付費模式向客戶收費。')
    source = SimpleNamespace(
        title='明略科技2026年中期公告第29页 智能体化服务收入确认',
        content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '商业模式与盈利能力', 'publisher': '明略科技',
                         'company_name': '明略科技', 'evidence_scope': 'representative_company'},
        url='https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0831/2026083100416_c.pdf#page=29',
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    fact, = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    assert fact['fact_contract']['report_admitted']
    assert not fact['fact_contract']['risk_admitted']

    def reviewed(claims, *args, **kwargs):
        return {'reviews': {claim['claim_id']: {'status': 'supported', 'answer_quality': 'answered'}
                            for claim in claims}}

    monkeypatch.setattr('industry_risk_review.review_in_groups', reviewed)
    claim, = review_risk_checks([{**fact, 'publisher': ''}], None)[0]
    assert '若干智能体化营销服务' in claim['text']
    assert claim['evidence_ids'] == [fact['evidence_id']]


def test_raas_project_share_preserves_estimate_and_has_no_fabricated_denominator():
    from industry_grounding import raas_project_sample

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    quote = 'RaaS模式项目数占比（2025年+2026年Q1） | RaaS项目数占比 ~5%'
    source = SimpleNamespace(
        title='艾瑞咨询图17 企业级智能体RaaS模式项目数占比',
        content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '商业模式与盈利逻辑', 'publisher': '艾瑞咨询',
                         'evidence_scope': 'survey_sample'},
        url='https://img.jiemian.com/101/original/20260814/178667987997797800.png',
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    fact, = [f for f in facts if f.get('numeric_context', {}).get('raas_project_sample')]
    assert fact['numeric_validation']['passed']
    assert fact['fact_contract']['report_admitted']
    assert not fact['fact_contract']['risk_admitted']
    assert fact['numeric_context']['period'] == '2025年及2026年一季度'
    assert fact['numeric_context']['comparator'] == 'approx'
    assert '约5%' in fact['fact_contract']['statement']
    assert 'sample_size' not in fact['numeric_context']
    assert not raas_project_sample(quote.replace('~5%', '38.3%'), source.url)
    assert not raas_project_sample(quote, 'https://example.org/figure17.png')


def test_filed_market_exhibit_keeps_five_historical_observations_and_published_cagr():
    from industry_analysis import market_historical_answer
    from industry_fact_contracts import chapter_coverage
    from industry_grounding import FROST_NON_ROBOTIC_CHART, FROST_NON_ROBOTIC_ROW, non_robotic_agent_history
    from industry_question_generation import compile_jobs, parse_answers
    from industry_research import number_key

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    history = [('2020年', '0.2十億元'), ('2021年', '0.4十億元'), ('2022年', '0.8十億元'),
               ('2023年', '1.6十億元'), ('2024年', '3.1十億元'), ('2020年至2024年', '年複合增長率 97.7%')]
    forecast = FROST_NON_ROBOTIC_ROW + ' | 2025年（預計） | 5.7十億元'
    wrong_row = FROST_NON_ROBOTIC_ROW.replace('無實體', '有實體') + ' | 2024年 | 28.7十億元'
    assert not non_robotic_agent_history(forecast, FROST_NON_ROBOTIC_CHART)
    assert not non_robotic_agent_history(wrong_row, FROST_NON_ROBOTIC_CHART)
    assert number_key('3.1十億元') == number_key('31亿元')
    quote = '\n\n'.join(f'{FROST_NON_ROBOTIC_ROW} | {period} | {value}' for period, value in history)
    source = SimpleNamespace(
        title='弗若斯特沙利文测算 中国无实体机器人形态智能体收入 云迹科技招股章程第126页',
        content=quote, source_type='web', credibility_score=85, url=FROST_NON_ROBOTIC_CHART,
        source_metadata={'module': '市场规模与增长', 'publisher': '弗若斯特沙利文', 'published_date': '2025-10-08'},
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    package = {'facts': facts, 'industry_scope': scope}
    name = '近三至五年历史序列与CAGR'
    row = next(r for r in chapter_coverage(package, 4, [f['evidence_id'] for f in facts]) if r['question'] == name)
    assert row['historical_series_available'] and row['cagr_available']
    assert len(row['evidence_ids']) == 6
    packets, _ = compile_jobs(package, 4, only_questions=[name], single_question=True)
    packet, = packets
    question, = packet['questions']
    assert len(question['direct_refs']) == 6
    answer = market_historical_answer(question, packet)
    accepted, rejections, _ = parse_answers(json.dumps({'answers': [answer]}, ensure_ascii=False), packet)
    assert not rejections
    assert len(accepted) == 2
    assert {eid for claim in accepted for eid in claim['evidence_ids']} == set(row['evidence_ids'])
    assert '97.7%' in accepted[1]['conclusion']

    from industry_risk_input import risk_input
    retained = risk_input(facts, scope)['dimension_evidence_ids']['市场增长与需求风险']
    periods = {f['evidence_id']: f['numeric_context']['period'] for f in facts}
    assert periods[retained[0]] == '2024'
    assert {'2022', '2023', '2024'} <= {periods[eid] for eid in retained}


def test_diki_count_keeps_domestic_sample_separate_from_global_financing_totals():
    from industry_fact_contracts import chapter_coverage
    from industry_grounding import diki_domestic_agent_count

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    quote = ('DIKI看赛道 | 中国AI Agent赛道 | H-Tech Data | 数据截至2025年11月19日 | '
             '2025年，中国该赛道呈现井喷式发展——事件数从2024年的5起跃升至2025年（1-11月）的24起。')
    source = SimpleNamespace(
        title='深国创中心 DIKI 中国AI Agent赛道投融资样本',
        content=quote, source_type='web', credibility_score=85, url='https://www.10100.com/article/69329981',
        source_metadata={'module': '投融资与资本市场', 'publisher': '深国创中心',
                         'evidence_scope': 'survey_sample'},
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    fact, = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    assert fact['numeric_validation']['passed'] and fact['fact_contract']['report_admitted']
    assert not fact['fact_contract']['risk_admitted']
    assert fact['numeric_context']['value'] == '24'
    assert fact['numeric_context']['period'] == '2025年1至11月（数据截至2025年11月19日）'
    assert '2025年1至11月' in fact['fact_contract']['statement']
    assert '不完全统计' in fact['fact_contract']['sample_boundary']
    assert not diki_domestic_agent_count(quote.replace('中国该赛道', '全球该赛道'), source.url)
    covered = chapter_coverage({'facts': [fact], 'industry_scope': scope}, 8, [fact['evidence_id']])
    assert next(row for row in covered if row['question'] == '融资规模及阶段地域分布')['evidence_ids'] == [fact['evidence_id']]
    assert not next(row for row in covered if row['question'] == '可核验的代理式AI融资金额')['evidence_ids']


def test_market_jobs_keep_verified_spending_and_roi_alongside_other_questions():
    from industry_question_generation import compile_jobs

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'as_of_date': '2026-12-04'}
    passages = [
        ('爱分析', 'https://www.ifenxi.com/research/content/6781',
         '爱分析测算，2025年中国智能体市场规模为256.8亿元，预计2030年将增长至4925.2亿元，五年复合年增长率（CAGR）高达80.5%。'),
        ('艾瑞咨询', 'https://img.jiemian.com/101/original/20260814/178667987998280200.png',
         '中国企业级智能体市场规模（产品及解决方案市场） 2025 | 55.9亿元 | RaaS模式项目不纳入本次统计范畴。模型微调/Token消费，不纳入统计范畴。'),
        ('IDC', 'https://www.idc.com/wp-content/uploads/2026/09/f4c38d25cca92b776ebd3c52ecdcace1.png',
         '企业规模化落地的核心挑战 TOP5 ROI难以量化 52.0% 来源：IDC Syndicated Survey 2026: China AI Agents Market, N=200。'),
        ('中国通信工业协会数据中心委员会', 'https://www.cidc.org.cn/resource/image/20260428/1233728849607393280.png',
         '中国企业级AI智能体市场规模在2024年测算为86亿元。'),
        ('中国通信工业协会数据中心委员会', 'https://www.cidc.org.cn/baipishujiedu/20260508/1237342530408808448.html',
         '白皮书数据显示，中国企业级AI智能体市场正呈现爆发式增长态势。2025年，该市场规模已达到212亿元，'
         '预计到2026年将增至449亿元，而到2029年，这一数字有望突破3320亿元。'),
        ('IDC', 'https://www.idc.com/source/adoption',
         '例如得帆和中国弹簧的案例中，就由中国弹簧的业务人员参与提供了具体的Agent业务定义和测试样例，并完整参与了结果验证。'),
        ('IDC', 'https://www.idc.com/source/deployment',
         '中国企业活跃智能体数量将在2031年突破3.5亿规模，年复合增长率达到135%以上。'),
    ]
    sources = [SimpleNamespace(url=url, title=f'{publisher}中国智能体报告', content=quote, source_type='web',
                              credibility_score=85, source_metadata={'module': '市场规模与增长',
                                  'publisher': publisher, 'published_date': '2026-09-15'}) for publisher, url, quote in passages]
    quotes = {source.url: source.content for source in sources}
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts(sources, scope)]
    facts = [attach_contract(f, scope, quotes[f['source_url']]) for f in attach_provenance(extracted, sources)]
    packets, _ = compile_jobs({'facts': facts, 'industry_scope': scope}, 4)
    scheduled = {q['question']: [packet['_facts'][packet['_refs'][ref]] for ref in q['direct_refs']]
                 for packet in packets for q in packet['questions']}
    scale = scheduled['规模、期间和统计口径']
    assert {f['numeric_context']['value'] for f in scale} == {'256.8', '4925.2', '55.9', '86', '212'}
    roi, = scheduled['情景假设和约束因素']
    assert roi['numeric_context']['agent_roi_survey']


def test_a_government_digest_about_one_financing_remains_a_company_sample():
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'full'}
    quote = ('近日，北京示例科技有限公司完成数亿元战略融资。该公司提供从基础模型到智能体构建的一站式服务。')
    source = SimpleNamespace(
        title='智能体企业融资动态', content=quote, source_type='government', credibility_score=85,
        source_metadata={'module': '投融资与资本市场', 'publisher': '北京市科委'},
        url='https://kw.beijing.gov.cn/example/financing.html',
    )
    excerpt = annotate_fact({'fact': quote, 'evidence_quote': quote, 'scope_match': 'in_scope',
                             'source_title': source.title, 'source_url': source.url, 'source_type': 'government',
                             'module': '投融资与资本市场'}, scope)
    attached, = attach_provenance([excerpt], [source])
    fact = attach_contract(attached, scope, quote)
    assert '单一企业' in fact['fact_contract']['sample_boundary']
    assert not fact['fact_contract']['risk_admitted']
    assert not risk_fact_applicable(fact, '资本热度与估值风险')


def test_industrial_agent_concentration_uses_revenue_rankings_from_the_same_table():
    from industry_analysis import competition_disclosure_answer
    from industry_grounding import FROST_INDUSTRIAL_AGENT_SHARE, industrial_agent_concentration
    from industry_question_generation import compile_jobs, parse_answers
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    heading = '產業級AI智能體市場排名（按收入計），中國，2024年 | 市場份額(%)'
    top_five = f'{heading} | 前五 | 57.6%'
    leader = f'{heading} | 1 | 公司A | 22.6%'
    body = '\n\n'.join([top_five, leader])
    source = SimpleNamespace(title='海致科技招股章程 弗若斯特沙利文中国产业级AI智能体收入份额',
                             url=FROST_INDUSTRIAL_AGENT_SHARE, content=body, source_type='web',
                             credibility_score=85, source_metadata={'module': '竞争格局与代表企业',
                             'publisher': '弗若斯特沙利文', 'evidence_scope': 'segment_level'})
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, body) for f in attach_provenance(extracted, [source])]
    assert len(facts) == 2 and all(risk_fact_applicable(f, '竞争格局与集中度风险') for f in facts)
    assert not industrial_agent_concentration(top_five.replace('前五', '公司A'), source.url)
    assert not industrial_agent_concentration(top_five, 'https://example.com/table')

    from industry_risk_input import risk_input

    # A more highly ranked card with no matching concentration denominator
    # must not crowd either verified table row out of the dimension.
    competing_card = {**facts[0], 'evidence_id': 'E-OTHER', 'quality_score': 100,
                      'numeric_context': {key: value for key, value in facts[0]['numeric_context'].items()
                                          if key != 'industrial_agent_concentration'}}
    risk_packet = risk_input([competing_card, *facts], scope)
    selected = risk_packet['dimension_evidence_ids']['竞争格局与集中度风险']
    concentration_ids = {fact['evidence_id'] for fact in facts}
    assert selected[0] in concentration_ids
    assert concentration_ids.issubset(selected)
    packets, _ = compile_jobs({'facts': facts, 'industry_scope': scope}, 6)
    packet, = packets
    question, = packet['questions']
    answer = competition_disclosure_answer(question, packet)
    claims, rejected, _ = parse_answers(json.dumps({'answers': [answer]}, ensure_ascii=False), packet)
    assert not rejected
    claim, = claims
    assert '前五家厂商合计市场份额为57.6%' in claim['text']
    assert '单家最高份额为22.6%' in claim['text']


def test_shanghai_agent_takedowns_retain_platform_and_campaign_scope():
    from industry_grounding import shanghai_agent_takedowns
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    quote = ('上海市委网信办坚持问题导向，指导17家重点网站平台深入开展自查自纠，累计清理拦截去AI标识的工具和教程、'
             '数据投毒、未经授权“换脸拟声”、AI制谣传谣、AI低俗内容等违法违规信息487万余条，处置违规账号1.8万余个，'
             '下架违规智能体1.4万余个，处置违规商品1300余个，并对多次违规的账号实施阶梯式约束与封禁，'
             '对AI应用服务典型违规问题形成有力遏制。')
    url = 'https://www.cac.gov.cn/2026-07/08/c_1785254413025115.htm'
    source = SimpleNamespace(title='上海深入开展“清朗·整治AI应用乱象”专项行动第一阶段工作',
                             url=url, content=quote, source_type='government',
                             credibility_score=90, source_metadata={'module': '政策与监管',
                             'published_date': '2026-07-08', 'publisher': '中央网信办'})
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    fact, = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    assert risk_fact_applicable(fact, '政策与监管风险'), (fact['numeric_validation'], fact['fact_contract']['issues'])
    statement = fact['fact_contract']['statement']
    assert '上海重点网站平台' in statement and '指导17家重点网站平台' in fact['evidence_quote']
    assert '第一阶段' in statement and '1.4万余个' in statement
    assert '487万' not in statement and '1.8万' not in statement
    assert not shanghai_agent_takedowns(quote, 'https://example.com/governance')
    assert not shanghai_agent_takedowns(quote.replace('上海', '北京'), url)
    from industry_grounding import SHANGHAI_AGENT_TAKEDOWNS_PHASE_TWO
    followup = ('第二阶段专项行动期间，上海属地网站平台共清理违法和不良信息219.3万余条，'
                '处置违规账号1.8万余个，下架违规智能体1065个。')
    phase_two, = shanghai_agent_takedowns(followup, SHANGHAI_AGENT_TAKEDOWNS_PHASE_TWO)
    assert phase_two['period'] == '2026年专项行动第二阶段'
    assert (phase_two['geography'], phase_two['value'], phase_two['unit']) == ('上海', '1065', '个')
    assert not shanghai_agent_takedowns(followup, url)
    assert not shanghai_agent_takedowns(quote, SHANGHAI_AGENT_TAKEDOWNS_PHASE_TWO)

    from industry_analysis import policy_clause_answer
    from industry_question_generation import compile_jobs, parse_answers

    packets, _ = compile_jobs({'facts': [fact], 'industry_scope': scope}, 3)
    packet, question = next((packet, question) for packet in packets for question in packet['questions']
                            if question['question'] == '实际执行材料')
    answer = policy_clause_answer(question, packet)
    claims, rejected, _ = parse_answers(json.dumps({'answers': [answer]}, ensure_ascii=False), packet)
    assert not rejected
    claim, = claims
    assert '上海重点网站平台在自查自纠中累计下架违规智能体1.4万余个' in claim['text']


def test_executive_market_gap_respects_available_historical_series():
    from industry_quality import executive_context

    market = {'content_coverage': [
        {'question': '近三至五年历史序列与CAGR', 'historical_series_available': True,
         'cagr_available': True, 'evidence_ids': ['E-HISTORY'], 'status': 'source_material_pending_review'},
        {'question': '增长驱动与商业化阶段', 'evidence_ids': [], 'status': 'missing'},
    ]}
    uncertainty, priority = executive_context({4: market})
    assert all('市场连续序列' not in text and '其他市场统计口径与增长依据' in text
               for text in (uncertainty, priority))
    market['content_coverage'][0]['status'] = 'unsupported'
    assert '市场连续序列与口径' in executive_context({4: market})[0]

    synthesis = {'content_coverage': [
        {'question': '总体判断及成立条件', 'evidence_ids': ['E-SYNTHESIS'], 'model_revision_complete': False},
    ]}
    uncertainty, priority = executive_context({4: market, '14': synthesis})
    assert '总体判断及成立条件、' in uncertainty
    assert '先核对总体判断及成立条件' in priority
    synthesis['content_coverage'][0]['model_revision_complete'] = True
    assert '总体判断及成立条件' not in ''.join(executive_context({4: market, '14': synthesis}))


def test_xiniu_agent_events_keep_same_source_half_years_and_measure():
    from industry_analysis import capital_event_answer
    from industry_grounding import xiniu_agent_financing_events
    from industry_question_generation import compile_jobs, parse_answers

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'full'}
    heading = '全国私募股权投资市场 热门赛道融资情况（按融资事件数量统计，2025H1 VS 2026H1，起）'
    earlier = f'{heading} | AI Agent | 2025H1 | 36起'
    latest = f'{heading} | AI Agent | 2026H1 | 83起'
    body = '\n\n'.join((earlier, latest))
    url = 'https://finance.sina.cn/2026-07-16/detail-inihzmmx8174761.d.html?vt=4'
    source = SimpleNamespace(title='烯牛数据 2026年上半年中国私募股权市场 全国热门赛道融资情况',
                             url=url, content=body, source_type='web',
                             credibility_score=85, source_metadata={'module': '投融资与资本市场',
                             'publisher': '烯牛数据', 'evidence_scope': 'segment_level'})
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, body) for f in attach_provenance(extracted, [source])]
    assert len(facts) == 2
    assert all(fact['fact_contract']['report_admitted'] for fact in facts), [
        (fact['scope_match'], fact.get('eligible_for_report'), fact['provenance']['locator']['status'],
         fact['numeric_validation'], fact['fact_contract']['issues']) for fact in facts]
    assert not xiniu_agent_financing_events(earlier.replace('AI Agent', '具身智能'), url)
    assert not xiniu_agent_financing_events(latest, 'https://example.com/chart')
    regional_statement = '从国内格局来看，北京、上海、深圳、杭州是国内AI Agent产业的核心聚集区。'
    diki_body = ('DIKI看赛道 | 投融资规模倍增，中国领跑 AI Agent 风口 | H-Tech Data | 数据截至2025年11月19日 | '
                 '2025年，中国该赛道呈现井喷式发展，首次在融资事件数量与披露金额上全面超越美国'
                 '——事件数从2024年的5起跃升至2025年（1-11月）的24起。' + regional_statement)
    diki = SimpleNamespace(title='深国创中心 DIKI 中国AI Agent赛道投融资样本',
                            url='https://www.10100.com/article/69329981', content=diki_body, source_type='web',
                            credibility_score=80, source_metadata={'module': '投融资与资本市场',
                            'publisher': '深国创中心', 'evidence_scope': 'survey_sample'})
    diki_rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([diki], scope)]
    regional, = [attach_contract(f, scope, diki_body) for f in attach_provenance(diki_rows, [diki])
                 if f['evidence_quote'] == regional_statement.removesuffix('。')]
    assert regional['fact_contract']['report_admitted'], regional['fact_contract']['issues']
    assert not regional['fact_contract']['risk_admitted']
    facts.append(regional)
    packets, _ = compile_jobs({'facts': facts, 'industry_scope': scope}, 8)
    packet, question = next((p, q) for p in packets for q in p['questions'] if q['question'] == '融资规模及阶段地域分布')
    answer = capital_event_answer(question, packet)
    assert answer, [(f['numeric_context'], f['fact_contract']['period']) for f in packet['_facts'].values()]
    claims, rejected, _ = parse_answers(json.dumps({'answers': [answer]}, ensure_ascii=False), packet)
    assert not rejected
    claim, = claims
    assert '2025年上半年的36起增至2026年上半年的83起' in claim['text']
    assert set(claim['evidence_ids']) == {fact['evidence_id'] for fact in facts}


def test_idc_xwork_review_keeps_simulation_scope_and_the_model_exception(monkeypatch):
    from industry_fact_contracts import chapter_admitted
    from industry_grounding import IDC_XWORK_BENCHMARK, idc_xwork_observation
    from industry_research import risk_fact_applicable
    from industry_risk_review import review_risk_checks

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    conditions = ('参评产品在统一模型（DeepSeek-v4 Pro）、统一测试环境（产品开箱状态）、'
                  '统一工具接口和数据基线（统一仿真MCP Server）下完成近百道非公开测试任务。')
    exception = '（注：产品模型均统一配置为Deepseek-V4 Pro，TeleAgent因无法配置模型默认使用旗舰模式）'
    outcome = ('复杂任务： 能交付，但还不能直接可用。复杂任务涉及长上下文、长链路和多步骤循环'
               '（复杂PPT、复杂表格、浏览器操作、财报抓取与分析、视频生成等），'
               '大部分产品能花数十分钟至数小时交付，但结果通常不能直接用。'
               '问题集中在：结构与版式不到位；处理要求遗漏，链路越长漏得越多；长上下文内容常被压缩改写；'
               '数据错位与识别异常；并且整体执行代价偏高。')
    body = conditions + '\n' + exception + '\n\n' + outcome
    source = SimpleNamespace(title='IDC 首发Xwork通用Agent实测', url=IDC_XWORK_BENCHMARK,
                             content=body, source_type='web', credibility_score=85,
                             source_metadata={'module': '技术演进与平台生态', 'publisher': 'IDC',
                                              'published_date': '2026-09-17', 'evidence_scope': 'segment_level'})
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, body) for f in attach_provenance(extracted, [source])]
    assert len(facts) == 2 and all(chapter_admitted(f, 7) for f in facts)
    assert exception in facts[0]['evidence_quote']
    assert 'TeleAgent无法配置该模型，实际使用默认旗舰模式' in facts[0]['fact_contract']['statement']
    assert all(len(f['fact_contract']['statement']) <= 120 for f in facts)
    assert not idc_xwork_observation(conditions, IDC_XWORK_BENCHMARK)
    assert not any(risk_fact_applicable(f, '技术迭代与替代风险') for f in facts)

    def reviewed(claims, *args, **kwargs):
        return {'reviews': {c['claim_id']: {'status': 'supported', 'answer_quality': 'answered'}
                            for c in claims}}

    monkeypatch.setattr('industry_risk_review.review_in_groups', reviewed)
    check, = review_risk_checks(facts, None)[0]
    assert check['question'] == 'IDC仿真测试中的复杂任务交付'
    assert '参评产品及相应任务' in check['text'] and '不能直接使用' in check['text']
    assert len(check['evidence_ids']) == 2


def test_completed_history_stays_in_review_inventory_but_not_in_missing_material():
    from industry_delivery import verification_tasks
    from industry_substance import concise_tasks

    history = {'question': '近三至五年历史序列与CAGR', 'historical_series_available': True,
               'cagr_available': True, 'model_revision_complete': True}
    synthesis = {'chapter': 4, 'review_type': 'statement_synthesis_review',
                 'content_coverage': [history]}
    tasks = verification_tasks({'facts': []}, {'dimensions': []}, [synthesis], SCOPE)
    subtask, = tasks[0]['subtasks']
    assert subtask['history_reviewed']
    assert '人工核对所引连续历史序列' in subtask['action']
    assert '主要章节缺口' not in concise_tasks(tasks)
    history['model_revision_complete'] = False
    pending = verification_tasks({'facts': []}, {'dimensions': []}, [synthesis], SCOPE)
    assert '近三至五年历史序列与CAGR' in concise_tasks(pending)


def test_synthesis_keeps_independent_reviewed_claim_when_another_locator_changes():
    from copy import deepcopy
    from industry_briefing import _basis, current_conclusions
    from industry_research import bounded_package

    policy = '智能体提供者应当保障用户知情权和最终决策权。'
    contest = '中国智能体厂商分层包括头部厂商与中小玩家，产品覆盖不同使用场景。'
    first = make_fact(3, policy)
    second = make_fact(6, contest, eid='E-DDDDDDDDDDDD')
    for fact in (first, second):
        fact['provenance'] = {'locator': {'status': 'verified', 'quote': fact['evidence_quote'],
                                         'start': 0, 'end': len(fact['evidence_quote']), 'body_sha256': 'before'}}
    facts = [first, second]
    cards = json.loads(bounded_package({'facts': facts}))['facts']
    claims = [{'question': question, 'conclusion': clause, 'text': clause, 'evidence_ids': [fact['evidence_id']],
               'support_review': {'status': 'supported', 'answer_quality': 'answered'}}
              for question, clause, fact in [('政策与经营约束', policy, first), ('竞争与商业化判断', contest, second)]]
    report = f'## 3. 政策\n\n{policy} [{first["evidence_id"]}]\n\n## 6. 竞争\n\n{contest} [{second["evidence_id"]}]\n'
    plan = {14: {'synthesis_basis': _basis(cards, SCOPE), 'synthesis_cards': cards, 'analysis_claims': claims,
                 'synthesis_lineage': {first['evidence_id']: [3], second['evidence_id']: [6]},
                 'evidence_ids': [first['evidence_id'], second['evidence_id']]}}
    baseline = current_conclusions(report, {'facts': facts}, plan, SCOPE)
    assert len(baseline) == 2
    changed = deepcopy(facts)
    changed[0]['provenance']['locator']['body_sha256'] = 'after'
    retained, = current_conclusions(report, {'facts': changed}, plan, SCOPE)
    assert retained['evidence_ids'] == [second['evidence_id']]
    assert not current_conclusions(report, {'facts': changed}, plan, {**SCOPE, 'geography': '全球'})


def test_openclaw_adoption_rows_preserve_survey_denominator_and_stage(monkeypatch):
    from industry_grounding import OPENCLAW_DEPLOYMENT_SURVEY, openclaw_deployment_sample
    from industry_research import risk_fact_applicable
    from industry_risk_review import review_risk_checks

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    quote = ('企业OpenClaw采用阶段分布 | 公司统一部署/推动，多个部门在用 | 27.0% | '
             '公司在试点阶段，少数团队在试用 | 48.0% | B端全样本n=100')
    source = SimpleNamespace(
        title='增长黑盒与网易智企2026中国OpenClaw生态现状', url=OPENCLAW_DEPLOYMENT_SURVEY,
        content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '市场规模与增长', 'publisher': '增长黑盒',
                         'published_date': '2026-05-14', 'evidence_scope': 'segment_level'},
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    cards = [f for f in facts if f.get('numeric_context', {}).get('openclaw_deployment_sample')]
    assert len(cards) == 2
    assert all(f['numeric_validation']['passed'] and f['fact_contract']['report_admitted'] for f in cards)
    assert all(not risk_fact_applicable(f, '市场增长与需求风险') for f in cards)
    assert all(f['numeric_context']['sample_size'] == '100' for f in cards)
    assert not openclaw_deployment_sample(quote.replace('n=100', 'n=88'), OPENCLAW_DEPLOYMENT_SURVEY)
    assert not openclaw_deployment_sample(quote, 'https://example.com/reprint')

    def reviewed(claims, *args, **kwargs):
        return {'reviews': {c['claim_id']: {'status': 'supported', 'answer_quality': 'answered'}
                            for c in claims}}

    monkeypatch.setattr('industry_risk_review.review_in_groups', reviewed)
    claim, = review_risk_checks(cards, None)[0]
    assert '48.0%的受访企业仍处于少数团队试点阶段' in claim['text']
    assert '27.0%的受访企业已统一部署或推动' in claim['text']
    assert len(claim['evidence_ids']) == 2



def test_cdc_agent_upgrade_separates_procurement_rationale_from_award(monkeypatch):
    from industry_grounding import CDC_AGENT_UPGRADE_AWARD, CDC_AGENT_UPGRADE_NOTICE, cdc_agent_upgrade_stage
    from industry_research import risk_fact_applicable
    from industry_risk_review import review_risk_checks

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    notice = '原厂商具备不可替代的时效优势，能快速推进智能体嵌入与系统升级，同时掌握核心源码与接口，可确保系统兼容及千万级数据安全。'
    award = '成交供应商名称：深圳市金卫信信息技术有限公司，主要成交内容：AI智能体便民服务能力提升，采购方式：单一来源。'
    sources = [SimpleNamespace(title='贵州省疾控中心AI智能体便民服务能力提升项目' + title, url=url,
                               content=quote, source_type='web', credibility_score=85,
                               source_metadata={'module': '竞争格局与代表企业', 'publisher': '贵州省疾病预防控制中心',
                                                'evidence_scope': 'representative_company'})
               for title, url, quote in [('单一来源公示', CDC_AGENT_UPGRADE_NOTICE, notice),
                                         ('成交公告', CDC_AGENT_UPGRADE_AWARD, award)]]
    bodies = {s.url: s.content for s in sources}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts(sources, scope)]
    cards = [attach_contract(f, scope, bodies[f['source_url']]) for f in attach_provenance(rows, sources)]
    assert len(cards) == 2 and all(f['fact_contract']['report_admitted'] for f in cards)
    assert not any(risk_fact_applicable(f, '竞争格局与集中度风险') for f in cards)
    assert not cdc_agent_upgrade_stage(award, CDC_AGENT_UPGRADE_NOTICE)

    def reviewed(claims, *args, **kwargs):
        return {'reviews': {c['claim_id']: {'status': 'supported', 'answer_quality': 'answered'}
                            for c in claims}}

    monkeypatch.setattr('industry_risk_review.review_in_groups', reviewed)
    assert not review_risk_checks(cards[:1], None)[0]
    rationale, award = review_risk_checks(cards, None)[0]
    assert '采购公示' in rationale['text'] and '单一来源采购成交' in award['text']
    assert [c['evidence_ids'] for c in (rationale, award)] == [[f['evidence_id']] for f in cards]


def test_official_agent_platform_migration_constraints_reach_technical_risk_input():
    from industry_grounding import AGENTTEAMS_MIGRATION_GUIDE, agent_platform_migration_constraint
    from industry_research import risk_fact_applicable
    from industry_risk_input import risk_input

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    retention = ('AgentTeams 迁移至 AgentCore | 以下内容不在本次迁移范围内： OSS 中 Agent 的运行时数据，'
                 '包括运行期间产生的配置、记忆、临时产物、任务产物及相关持久化数据。 历史任务、会话、调用与用量数据。')
    endpoint = ('AgentTeams 迁移至 AgentCore | 新 Workspace 会生成新的 Endpoint。迁移完成后，需结合业务安排'
                '完成调用方切换、外部渠道验证和业务验收。')
    source = SimpleNamespace(
        title='阿里云多智能体治理平台 AgentTeams 迁移至 AgentCore', url=AGENTTEAMS_MIGRATION_GUIDE,
        content=retention + '\n\n' + endpoint, source_type='web', credibility_score=85,
        source_metadata={'module': '技术演进与平台生态', 'publisher': '阿里云',
                         'published_date': '2026-09-01', 'evidence_scope': 'segment_level'},
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, source.content) for f in attach_provenance(extracted, [source])]
    assert len(facts) == 2
    assert all(risk_fact_applicable(f, '技术迭代与替代风险') for f in facts)
    assert not any(risk_fact_applicable(f, '商业化与盈利模式风险') for f in facts)
    assert all('阿里云AgentTeams迁至AgentCore' in f['fact_contract']['statement'] for f in facts)
    assert not agent_platform_migration_constraint(endpoint, 'https://example.com/post')
    assert not agent_platform_migration_constraint(endpoint.replace('调用方切换、', ''), source.url)
    package = risk_input(facts, scope)
    assert package['dimension_evidence_ids']['技术迭代与替代风险'] == [f['evidence_id'] for f in facts]
    from industry_research import normalize_risk, risk_repair_package
    name = '技术迭代与替代风险'
    endpoint_card = next(f for f in facts if '新的 Endpoint' in f['evidence_quote'])
    proposal = {'name': name, 'score': 55, 'level': 'medium', 'evidence_ids': [endpoint_card['evidence_id']],
                'reason': '阿里云AgentTeams迁至AgentCore后需切换调用方并验证外部渠道、开展业务验收。'}
    checked = normalize_risk({'dimensions': [proposal]}, facts, scope)
    assert next(row for row in checked['dimensions'] if row['name'] == name)['score'] == 55
    proposal['reason'] += '这表明技术栈切换存在操作障碍和适配成本。'
    rejected = normalize_risk({'dimensions': [proposal]}, facts, scope)
    row = next(row for row in rejected['dimensions'] if row['name'] == name)
    assert row['unknown_cause'] == 'platform_migration_scope_overstated'
    repair = risk_repair_package(package, rejected)
    assert repair['dimension_evidence_ids'] == {name: [endpoint_card['evidence_id']]}


def test_interim_agent_margin_binds_each_half_year_and_keeps_delivery_cost_with_it():
    from industry_analysis import business_disclosure_answer
    from industry_fact_contracts import chapter_admitted
    from industry_grounding import ZHIPU_AGENT_INTERIM_RESULTS, issuer_product_financials
    from industry_question_generation import compile_jobs, parse_answers
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    margin = ('Enterprise-level Agents | The gross profit margin decreased from 64.6% for '
              'the six months ended June 30, 2025 to 35.6% for the six months ended June 30, 2026.')
    costs = ('Enterprise-level Agents | To ensure delivery quality and the depth of scenario coverage, '
             'relatively significant development and delivery costs were made to meet diversified customer needs')
    source = SimpleNamespace(
        title='智谱2026年中期业绩企业级智能体业务', url=ZHIPU_AGENT_INTERIM_RESULTS,
        content=margin + '\n\n' + costs, source_type='web', credibility_score=85,
        source_metadata={'module': '商业模式与盈利逻辑', 'publisher': '北京智谱华章科技股份有限公司',
                         'company_name': '智谱', 'published_date': '2026-08-31',
                         'evidence_scope': 'representative_company'},
    )
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(f, scope, source.content) for f in attach_provenance(extracted, [source])]
    assert len(facts) == 3
    assert all(chapter_admitted(f, 10) and not chapter_admitted(f, 2) for f in facts)
    assert not any(risk_fact_applicable(f, '商业化与盈利模式风险') for f in facts)
    assert not issuer_product_financials(margin.replace('Enterprise-level Agents', 'Group Total'), source.url)
    packet, = compile_jobs({'facts': facts, 'industry_scope': scope}, 10,
                           only_questions={'盈利及收入成本材料'}, single_question=True)[0]
    answer = business_disclosure_answer(packet['questions'][0], packet)
    assert answer and '64.6%' in answer['conclusion'] and '35.6%' in answer['conclusion']
    accepted, rejected, _ = parse_answers(json.dumps({'answers': [answer]}, ensure_ascii=False), packet)
    assert not rejected and len(accepted) == 1 and len(accepted[0]['evidence_ids']) == 3


def test_filed_acquisition_appraisal_is_bound_to_the_selected_valuation_basis():
    from industry_grounding import (JIZHI_ACQUISITION_VALUATION, SHUYAN_ACQUISITION_VALUATION,
                                    reported_acquisition_valuation)
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    jizhi = ('估值基准日2025年8月31日的估值结论如下：基智智能模拟财务报表口径下母公司报表股东全部权益'
             '账面值为10,015.07万元，估值为36,764.15万元；基智智能模拟财务报表口径下合并报表股东全部权益'
             '账面值为2,827.26万元，估值为36,764.15万元。')
    shuyan = ('以2026年3月31日为评估基准日，标的公司股东全部权益按照市场法确定的评估值为88,500.00万元，'
              '评估增值为77,081.46万元；按照收益法确定的评估值为88,000.00万元。最终选用收益法作为评估结论。')
    sources = [SimpleNamespace(title=title, url=url, content=quote, source_type='web', credibility_score=85,
                               source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'representative_company'})
               for title, url, quote in (('彩讯股份基智智能收购股东权益评估', JIZHI_ACQUISITION_VALUATION, jizhi),
                                         ('恒为科技数珩科技股东权益评估', SHUYAN_ACQUISITION_VALUATION, shuyan))]
    bodies = {s.url: s.content for s in sources}
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts(sources, scope)]
    facts = [attach_contract(f, scope, bodies[f['source_url']]) for f in attach_provenance(extracted, sources)]
    values = [f for f in facts if (f.get('numeric_context') or {}).get('reported_acquisition_valuation')]
    assert [(f['numeric_context']['value'], f['numeric_context']['period']) for f in values] == [
        ('36,764.15', '2025年8月31日'), ('88,000.00', '2026年3月31日')]
    assert all(f['fact_contract']['report_admitted'] and not risk_fact_applicable(f, '资本热度与估值风险') for f in values)
    assert not reported_acquisition_valuation(shuyan.replace('最终选用收益法', '最终选用市场法'),
                                              SHUYAN_ACQUISITION_VALUATION)
    assert not reported_acquisition_valuation(jizhi, SHUYAN_ACQUISITION_VALUATION)


def test_risk_calibration_requires_evidence_for_cost_or_competitive_pressure():
    from industry_research import normalize_risk

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    policy = '政策与监管风险'
    competition = '竞争格局与集中度风险'
    enforcement = {'evidence_id': 'E-A0A0A0A0A0A0', 'scope_match': 'in_scope', 'evidence_scope': 'industry_level',
                   'module': '政策与监管', 'fact': '专项行动下架违规智能体。',
                   'fact_contract': {'risk_admitted': True, 'tasks': ['policy'], 'observed_policy_action': True,
                                     'statement': '专项行动下架违规智能体。'}}
    concentration = {'evidence_id': 'E-B0B0B0B0B0B0', 'scope_match': 'in_scope', 'evidence_scope': 'segment_level',
                     'module': '竞争格局与代表企业', 'fact': '分项收入市场份额。',
                     'numeric_context': {'metric': '市场份额'},
                     'fact_contract': {'risk_admitted': True, 'tasks': ['competition'], 'statement': '分项收入市场份额。'}}
    inputs = {
        'dimensions': [
            {'name': policy, 'score': 50, 'level': 'medium', 'evidence_ids': [enforcement['evidence_id']],
             'reason': '专项行动的下架数量证实监管执行和合规成本压力。'},
            {'name': competition, 'score': 50, 'level': 'medium', 'evidence_ids': [concentration['evidence_id']],
             'reason': '份额仅反映细分市场的收入结构，未体现进入壁垒或替代竞争压力。'},
        ]
    }
    result = {r['name']: r for r in normalize_risk(inputs, [enforcement, concentration], scope)['dimensions']}
    assert result[policy]['score'] is None
    assert result[policy]['unknown_cause'] == 'enforcement_count_cost_inference_unsupported'
    assert result[competition]['score'] is None
    assert result[competition]['unknown_cause'] == 'market_structure_severity_unsubstantiated'
    inputs['dimensions'][1]['reason'] = '该份额反映该细分市场收入结构相对集中。'
    second = {r['name']: r for r in normalize_risk(inputs, [enforcement, concentration], scope)['dimensions']}
    assert second[competition]['unknown_cause'] == 'market_structure_severity_unsubstantiated'


def test_iresearch_low_bid_observation_is_localized_and_sample_bounded():
    from industry_grounding import IRESEARCH_AGENT_AUTHOR_SUMMARY, low_price_delivery_observation
    from industry_research import risk_fact_applicable

    quote = (
        '本次调研发现，个别头部云厂商为快速抢占市场而以低价方式参与项目竞争，'
        '但后续无法提供服务而被其他厂商承接，导致客户体验不佳。'
    )
    source = SimpleNamespace(
        title='艾瑞咨询 2026中国企业级AI Agent发展洞察',
        url=IRESEARCH_AGENT_AUTHOR_SUMMARY,
        content=quote,
        source_type='web',
        credibility_score=85,
        source_metadata={'module': '竞争格局与代表企业', 'publisher': '艾瑞咨询',
                         'published_date': '2026-08-14'},
    )
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert len(cards) == 1
    contract = cards[0]['fact_contract']
    assert contract['report_admitted']
    assert contract['tasks'] == ['competition']
    assert '不能外推发生率' in contract['sample_boundary']
    assert not risk_fact_applicable(cards[0], '竞争格局与集中度风险')
    assert not low_price_delivery_observation(quote, 'https://example.com/reprint')
    assert not low_price_delivery_observation(quote.rstrip('。'), source.url)


def test_executive_summary_prioritizes_synthesis_over_a_repeated_premise():
    from industry_briefing import refresh_conclusion_summary

    reference = 'E-000000000001'
    premise = {'text': '原文单列了治理条件。', 'evidence_ids': [reference]}
    synthesis = {'text': '治理条件可与相同场景下的验收结果对照。',
                 'evidence_ids': [reference, 'E-000000000002'],
                 'support_review': {'status': 'supported', 'answer_quality': 'answered'}}
    other = [{'text': f'已确认的独立判断{index}。', 'evidence_ids': [f'E-{index:012d}']}
             for index in range(3, 9)]
    source = '## 1. 摘要\n\n原摘要。\n\n## 2. 正文\n\n原文单列了治理条件。'

    rendered = refresh_conclusion_summary(source, [premise, synthesis, *other], SCOPE)
    summary, body = rendered.split('## 2. 正文', 1)
    assert synthesis['text'] in summary
    assert premise['text'] not in summary and premise['text'] in body
    assert sum(row['text'] in summary for row in other) == 4

    one_source = {**synthesis, 'evidence_ids': [reference]}
    rendered = refresh_conclusion_summary(source, [{**premise, 'chapter': 11}, one_source, *other], SCOPE)
    summary, body = rendered.split('## 2. 正文', 1)
    assert one_source['text'] in summary
    assert premise['text'] not in summary and premise['text'] in body


def test_platform_retirement_notice_does_not_assert_observed_outage():
    from industry_grounding import BAIDU_APPBUILDER_MIGRATION_NOTICE
    from industry_research import risk_fact_applicable

    quote = '请注意，千帆ModelBuilder的知识库和插件编排应用将在 7月31日 正式停止服务'
    source = SimpleNamespace(
        title='千帆大模型平台插件编排与知识库迁移至AppBuilder指导说明',
        url=BAIDU_APPBUILDER_MIGRATION_NOTICE, content=quote, source_type='web',
        credibility_score=85, source_metadata={'module': '技术演进与平台生态', 'publisher': '百度智能云',
                                               'published_date': '2024-06-05', 'evidence_scope': 'representative_company'},
    )
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert len(cards) == 1
    contract = cards[0]['fact_contract']
    assert contract['report_admitted']
    assert '迁移公告安排' in contract['statement'] and '2024年' in contract['statement']
    assert '已停服' not in contract['statement']
    assert not risk_fact_applicable(cards[0], '技术迭代与替代风险')


def test_idc_commercial_phases_stay_in_the_public_cloud_submarket():
    from industry_grounding import IDC_AGENT_PLATFORM_SHARE, idc_cloud_commercial_phase
    from industry_risk_input import risk_input

    first = '2025上半年，国内智能体开发平台公有云产品多以免费或补贴方式获客，平台收入更多依赖底层模型服务和MaaS调用。'
    second = ('到2025下半年，部分平台开始引入资源点体系，升级团队版、企业版订阅方案，'
              '并推动工具、插件、知识库等平台能力进入商用计费，公有云智能体开发平台的商业化也开始起步。')
    body = first + second
    source = SimpleNamespace(
        title='IDC 中国智能体开发平台市场份额，2025', url=IDC_AGENT_PLATFORM_SHARE,
        content=body, source_type='web', credibility_score=85,
        source_metadata={'module': '竞争格局与代表企业', 'publisher': 'IDC', 'published_date': '2026-06-15'},
    )
    rows = [annotate_fact(f, SCOPE) for f in extract_industry_source_facts([source], SCOPE)]
    cards = [attach_contract(f, SCOPE, body) for f in attach_provenance(rows, [source])]
    assert len(cards) == 2 and all(c['evidence_scope'] == 'segment_level' for c in cards)
    expected = {c['evidence_id'] for c in cards}
    pack = risk_input(cards, SCOPE)
    assert set(pack['dimension_evidence_ids']['商业化与盈利模式风险']) == expected
    assert not pack['dimension_evidence_ids']['竞争格局与集中度风险']
    assert any('部分公有云' in card['fact_contract']['statement'] for card in cards)
    assert not idc_cloud_commercial_phase(first, 'https://example.com/reprint')
    from industry_research import normalize_risk
    name = '商业化与盈利模式风险'
    result = normalize_risk({'dimensions': [{'name': name, 'score': 60, 'level': 'medium',
                                             'reason': '商业模式仍在演进中。', 'evidence_ids': sorted(expected)}]},
                            cards, SCOPE)
    assert next(r for r in result['dimensions'] if r['name'] == name)['unknown_cause'] == 'billing_transition_severity_unsubstantiated'

    from industry_grounding import IRESEARCH_COST_PASSAGE, IRESEARCH_COST_PASSAGES
    cost_url = next(url for url, quote in IRESEARCH_COST_PASSAGES.items() if quote == IRESEARCH_COST_PASSAGE)
    cost_source = SimpleNamespace(title='艾瑞研究院 企业级智能体总体拥有成本', url=cost_url,
        content=IRESEARCH_COST_PASSAGE, source_type='web', credibility_score=85,
        source_metadata={'module': '商业模式与盈利逻辑', 'publisher': '艾瑞研究院'})
    rows = [annotate_fact(f, SCOPE) for f in extract_industry_source_facts([cost_source], SCOPE)]
    cost, = [attach_contract(f, SCOPE, cost_source.content) for f in attach_provenance(rows, [cost_source])]
    first_card = next(card for card in cards if 'MaaS' in card['evidence_quote'])
    citations = [cost['evidence_id'], first_card['evidence_id']]
    unsupported = ('艾瑞咨询指出智能体持续运行推高企业运营成本，Token用量失控是重要因素。'
                   'IDC披露平台早期依赖免费获客及底层模型服务收入，尚未形成独立闭环。')
    result = normalize_risk({'dimensions': [{'name': name, 'score': 60, 'level': 'medium',
                                            'reason': unsupported, 'evidence_ids': citations}]},
                            [cost, first_card], SCOPE)
    commercial = next(r for r in result['dimensions'] if r['name'] == name)
    assert commercial['score'] is None
    semantic_issues = commercial['validation_diagnostic']['semantic_issues']
    assert {issue['code'] for issue in semantic_issues} >= {
        'commercial_cost_to_profit_inference_unsupported', 'commercial_usage_observation_not_cited',
    }

    later_card = next(card for card in cards if '资源点体系' in card['evidence_quote'])
    draft = ('艾瑞咨询指出智能体交互运行持续产生Token消耗推高企业运营成本；'
             'IDC披露部分平台虽引入订阅计费，但前期多依赖免费获客及底层模型服务收入，盈利闭环尚不稳固。')
    result = normalize_risk({'dimensions': [{'name': name, 'score': 65, 'level': 'medium', 'reason': draft,
                                            'evidence_ids': [cost['evidence_id'], later_card['evidence_id']]}]},
                            [cost, later_card], SCOPE)
    assert next(r for r in result['dimensions'] if r['name'] == name)['unknown_cause'] == (
        'commercial_cost_to_profit_inference_unsupported')


def test_commercial_repair_keeps_operating_cost_separate_from_platform_profit_inference():
    from industry_grounding import IRESEARCH_COST_PASSAGE, IRESEARCH_COST_PASSAGES, IRESEARCH_USAGE_PASSAGE
    from industry_research import risk_repair_package

    name = '商业化与盈利模式风险'
    cost_id, usage_id, platform_id = 'E-111111111111', 'E-222222222222', 'E-333333333333'
    sources = {quote: url for url, quote in IRESEARCH_COST_PASSAGES.items()}
    packet = {'facts': [
        {'evidence_id': cost_id, 'source_url': sources[IRESEARCH_COST_PASSAGE], 'fact': IRESEARCH_COST_PASSAGE},
        {'evidence_id': usage_id, 'source_url': sources[IRESEARCH_USAGE_PASSAGE], 'fact': IRESEARCH_USAGE_PASSAGE},
        {'evidence_id': platform_id, 'source_url': 'https://example.test/market', 'fact': '部分平台引入订阅计费。'},
    ], 'dimension_evidence_ids': {name: [cost_id, usage_id, platform_id]}}
    rejected = {'dimensions': [
        {'name': name, 'score': None, 'unknown_cause': 'commercial_cost_to_profit_inference_unsupported',
         'validation_diagnostic': {'original_score': 65, 'admissible_evidence_ids': [cost_id, platform_id]}},
    ]}
    repair = risk_repair_package(packet, rejected)
    assert repair['dimension_evidence_ids'] == {name: [cost_id, usage_id]}
    assert [row['evidence_id'] for row in repair['facts']] == [cost_id, usage_id]


def test_acquisition_close_and_shareholder_approval_have_distinct_stages():
    from industry_grounding import (
        HENGWEI_ACQUISITION_CLOSING, HENGWEI_ACQUISITION_PLEDGE_VOTE, hengwei_acquisition_plan_step,
    )
    closing = '本次收购的股权交割工作已完成，公司已成为数珩科技的控股股东'
    approval = '议案名称：关于质押控股子公司股权的议案 审议结果：通过'
    assert hengwei_acquisition_plan_step(closing, HENGWEI_ACQUISITION_CLOSING) == 'completed_cash_acquisition'
    assert hengwei_acquisition_plan_step(approval, HENGWEI_ACQUISITION_PLEDGE_VOTE) == 'approved_pledge_resolution'
    assert not hengwei_acquisition_plan_step(approval, HENGWEI_ACQUISITION_CLOSING)
    assert not hengwei_acquisition_plan_step(approval.replace('通过', '拟审议'), HENGWEI_ACQUISITION_PLEDGE_VOTE)


def test_jizhi_acquisition_followup_keeps_goodwill_and_half_year_profit_distinct():
    from industry_grounding import JIZHI_GOODWILL_DISCLOSURE, JIZHI_INTERIM_COMMITMENT, jizhi_acquisition_followup
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'summary'}
    goodwill = ('2026年5月，公司完成对基智智能科技（上海）有限公司100%股权的收购。'
                '本次并购属于非同一控制下企业合并，交易对价超过被收购公司可辨认净资产公允价值份额的部分，'
                '已在公司合并资产负债表中确认为商誉29,399.27万元。')
    progress = ('2026年度基智智能科技（上海）有限公司全年业绩承诺为净利润不少于2,000万元，'
                '1-6月实现净利润1,494.04万元，占全年承诺的74.70%。')
    sources = [SimpleNamespace(title=title, url=url, content=quote, source_type='web', credibility_score=85,
                               source_metadata={'module': '投融资与资本市场', 'company_name': '基智智能',
                                                'published_date': date, 'evidence_scope': 'representative_company'})
               for title, url, date, quote in (
                   ('彩讯股份发行保荐书', JIZHI_GOODWILL_DISCLOSURE, '2026-09-11', goodwill),
                   ('彩讯股份半年度报告', JIZHI_INTERIM_COMMITMENT, '2026-08-28', progress))]
    facts = [annotate_fact(fact, scope) for fact in extract_industry_source_facts(sources, scope)]
    by_url = {source.url: source.content for source in sources}
    cards = [attach_contract(fact, scope, by_url[fact['source_url']]) for fact in attach_provenance(facts, sources)]
    assert {(card['numeric_context']['metric'], card['numeric_context']['period'], card['numeric_context']['value'])
            for card in cards} == {('商誉', '2026年5月', '29,399.27'), ('实际净利润', '2026年上半年', '1,494.04')}
    assert all(chapter_admitted(card, 14) and not chapter_admitted(card, 8) for card in cards)
    assert not any(risk_fact_applicable(card, '资本热度与估值风险') for card in cards)
    assert not jizhi_acquisition_followup(progress.replace('1-6月实现净利润', '预计全年实现净利润'), JIZHI_INTERIM_COMMITMENT)
    assert not jizhi_acquisition_followup(goodwill, JIZHI_GOODWILL_DISCLOSURE.replace('page=32', 'page=33'))


def test_acquisition_payments_keep_unpaid_balance_at_closing():
    from industry_grounding import DINGJIE_ENERAI_INTERIM, dingjie_acquisition_payments

    quote = ('依据协议约定的对价，本集团以自有资金及自筹资金合计人民币19,635.00万元收购能誉科技'
             '现有股东持有的能誉科技51%股权。于收购日，本集团已支付股权转让款10,799.25万元；'
             '剩余股权转让款8,835.75万元根据股权转让协议约定，将于2027年至2029年期间分期支付。')
    url = DINGJIE_ENERAI_INTERIM + '#page=141'
    source = SimpleNamespace(title='鼎捷数智2026年中报 能誉科技AI智能体并购对价与分期支付',
                             url=url, content=quote, source_type='web', credibility_score=85,
                             source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'representative_company',
                                              'company_name': '能誉科技', 'published_date': '2026-08-28'})
    scope = {**SCOPE, 'capital_market': 'summary'}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(card, scope, quote) for card in attach_provenance(rows, [source])]
    payments = {c['numeric_context']['metric']: c for c in cards if chapter_admitted(c, 14)}
    assert set(payments) == {'协议约定对价', '收购日已支付股权转让款', '尚未支付的股权转让款'}
    unpaid = payments['尚未支付的股权转让款']
    assert unpaid['numeric_context']['value'] == '8,835.75'
    assert unpaid['numeric_context']['period'] == '收购日'
    assert unpaid['numeric_validation']['passed']
    assert not unpaid['fact_contract']['risk_admitted']
    assert not dingjie_acquisition_payments(quote, url.replace('#page=141', '#page=142'))


def test_source_index_links_final_summary_to_the_cited_premises():
    from industry_research import append_evidence_index
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    url = 'https://example.com/market-original'
    evidence = {
        'evidence_id': EID, 'fact': '来源披露的判断', 'source_title': '原始披露', 'source_url': url,
        'scope_match': 'in_scope', 'eligible_for_report': True,
        'provenance': {'locator': {'status': 'verified', 'start': 4, 'end': 11, 'body_sha256': 'a' * 64}},
    }
    report = f'## 1. 摘要\n\n综合判断 [{EID}]\n\n## 4. 市场规模\n\n市场依据 [{EID}]\n\n## 15. 信息来源'
    packages = {index: {'facts': []} for index in range(1, 17)}
    packages[4] = {'facts': [evidence]}
    revised, _ = append_evidence_index(
        report, {'facts': [evidence], 'fact_contract_version': 'verified'}, INDUSTRY_REPORT_OUTLINE, packages,
    )
    assert f'{EID}<br>第1、4章' in revised
    assert f'[原始披露]({url})' in revised


def test_filing_revenue_recognition_is_classified_as_a_condition():
    from industry_analysis import observed_business
    from industry_grounding import MARKETINGFORCE_AGENT_ANNUAL_RESULTS
    from industry_visuals import _opportunity_rows

    quote = ('就智能體一體機業務而言，收入於某一時間點確認。'
             '履約責任於智能體服務交付並獲客戶驗收後滿足')
    source = SimpleNamespace(
        title='邁富時管理有限公司2025年年報 智能體一體機收入確認',
        url=MARKETINGFORCE_AGENT_ANNUAL_RESULTS, content=quote, source_type='web',
        credibility_score=85, source_metadata={'module': '商业模式与盈利逻辑', 'publisher': '迈富时',
                                               'published_date': '2026-04-30', 'evidence_scope': 'representative_company'},
    )
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert len(cards) == 1 and chapter_admitted(cards[0], 10)
    assert not observed_business(cards[0])
    assert observed_business({'evidence_quote': '公司披露2025年营业收入20亿元。'})
    [(label, statement, _)] = list(_opportunity_rows(cards))
    assert label == '收入确认条件' and '客户验收' in statement


def test_shuyan_renewal_disclosure_keeps_two_full_years_and_a_separate_half_year():
    from industry_grounding import HENGWEI_SHUYAN_CUSTOMER_RENEWALS, shuyan_customer_renewals
    from industry_research import risk_fact_applicable

    quote = '2024、2025年、2026年上半年的整体续约率分别为41%、62%和78%'
    source = SimpleNamespace(
        title='恒为科技监管工作函回复 数衍科技的续约率',
        url=HENGWEI_SHUYAN_CUSTOMER_RENEWALS, content=quote, source_type='web',
        credibility_score=85, source_metadata={'module': '商业模式与盈利逻辑', 'publisher': '恒为科技',
                                               'published_date': '2026-08-01', 'evidence_scope': 'representative_company'},
    )
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert {(f['numeric_context']['period'], f['numeric_context']['value']) for f in cards} == {
        ('2024年', '41'), ('2025年', '62'), ('2026年上半年', '78'),
    }
    assert all(f['fact_contract']['report_admitted'] for f in cards)
    assert not any(risk_fact_applicable(f, '商业化与盈利模式风险') for f in cards)
    assert not shuyan_customer_renewals(quote, 'https://example.com/reprint')



def test_cio_deployment_chart_separates_adoption_stages_without_score():
    from industry_grounding import CIO_DEPLOYMENT_SURVEY, cio_deployment_survey
    from industry_research import risk_fact_applicable

    quote = ('IDC受联想委托对国内620名政企机构IT和业务决策者进行调研。'
             '第6页企业智能体采纳率图将本次调查的企业智能体采纳阶段分为：没有应用8%，'
             '初步测试或项目试点20%，已部署在生产环境正式使用48%，公司各业务线全面应用24%。')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    source = SimpleNamespace(
        title='IDC 企业CIO行动指南（2026）：企业智能体采纳阶段',
        url=CIO_DEPLOYMENT_SURVEY, content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '市场规模与增长', 'publisher': 'IDC', 'published_date': '2026-03-13',
                         'evidence_scope': 'sample'},
    )
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])
             if (f.get('numeric_context') or {}).get('cio_deployment_survey')]
    assert {f['numeric_context']['metric']: f['numeric_context']['value'] for f in cards} == {
        '没有应用占比': '8', '初步测试或项目试点占比': '20',
        '已部署在生产环境正式使用占比': '48', '公司各业务线全面应用占比': '24',
    }
    assert all(f['numeric_validation']['passed'] and f['fact_contract']['report_admitted'] for f in cards)
    assert all('sample_size' not in f['numeric_context'] for f in cards)
    assert not any(risk_fact_applicable(f, '市场增长与需求风险') for f in cards)
    assert not cio_deployment_survey(quote.replace('全面应用24%', '全面应用34%'), CIO_DEPLOYMENT_SURVEY)
    assert not cio_deployment_survey(quote, CIO_DEPLOYMENT_SURVEY.replace('page=6', 'page=5'))



def test_idc_control_agent_benchmark_keeps_observation_and_engineering_scope():
    from industry_grounding import IDC_CONTROL_AGENT_EVALUATION
    from industry_research import risk_fact_applicable

    quote = ('基于全市场广泛调研形成的行业平均能力基准显示，当前中国工控智能体整体仍处于发展早期：'
             '需求理解、基础代码生成和传统服务支持已形成初步能力，但多数产品仍停留在建议输出、片段生成或有限工具调用阶段。'
             '工程执行闭环、独立行为验证、异常与回归测试、标准化商业产品形态以及可量化的投资回报，是当前行业最突出的能力短板。')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    source = SimpleNamespace(
        title='IDC 中国工业控制智能体技术评估：工程闭环和验证短板',
        url=IDC_CONTROL_AGENT_EVALUATION, content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '技术路线对比', 'publisher': 'IDC', 'published_date': '2026-11-09',
                         'evidence_scope': 'segment_level'},
    )
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert len(cards) == 1
    card = cards[0]
    assert card['fact_contract']['source_role'] == 'source_statement'
    assert card['fact_contract']['statement'] == quote
    assert card['evidence_scope'] == 'segment_level'
    assert risk_fact_applicable(card, '技术迭代与替代风险')
    assert not risk_fact_applicable(card, '市场增长与需求风险')

    from industry_reasoning import claim_id, review_packet
    from industry_research import normalize_risk
    dimension = '技术迭代与替代风险'
    reason = 'IDC评估把工程执行闭环与独立行为验证列为中国工控智能体的能力短板。'
    row = {'name': dimension, 'score': 55, 'reason': reason, 'evidence_ids': [card['evidence_id']]}
    claim = {'question': dimension, 'text': reason, 'chapter': 14, 'evidence_ids': row['evidence_ids']}
    packet, excluded = review_packet([{**claim, 'claim_id': claim_id(claim, 14)}], cards)
    assert not excluded
    premise = packet['cards'][card['evidence_id']]
    assert premise['whole_quote_allowed']
    assert premise['statement_context'] + premise['statement'] == quote
    assert premise['licensed_statement_offset'] == len(premise['statement_context'])
    result = normalize_risk({'dimensions': [row]}, cards, scope)
    assert next(r for r in result['dimensions'] if r['name'] == dimension)['score'] == 55
    row['reason'] += '这些短板限制了标准化商业形态和可量化投资回报。'
    result = normalize_risk({'dimensions': [row]}, cards, scope)
    rejected = next(r for r in result['dimensions'] if r['name'] == dimension)
    assert rejected['unknown_cause'] == 'engineering_gap_commercial_causality_unsupported'



def test_ndrc_manus_order_is_a_named_observed_policy_action():
    from industry_fact_contracts import observed_policy_action
    from industry_research import risk_fact_applicable

    quote = ('外商投资安全审查工作机制办公室（国家发展改革委）依法依规对外资收购Manus项目'
             '作出禁止投资决定，要求当事人撤销该收购交易。')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    source = SimpleNamespace(
        title='国家发展改革委：智能体项目 Manus 外资收购安全审查决定',
        url='https://zfxxgk.ndrc.gov.cn/web/iteminfo.jsp?id=20623', content=quote,
        source_type='government', credibility_score=95,
        source_metadata={'module': '政策与监管', 'publisher': '国家发展改革委', 'published_date': '2026-04-27',
                         'company_name': 'Manus', 'evidence_scope': 'representative_company'},
    )
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    observed = [f for f in cards if f['fact_contract']['observed_policy_action']]
    assert len(observed) == 1
    assert observed[0]['fact_contract']['report_admitted'], observed[0]['fact_contract']['issues']
    assert observed[0]['fact_contract']['statement'].endswith(quote)
    assert not risk_fact_applicable(observed[0], '政策与监管风险')
    assert not observed_policy_action('https://example.org/repost', quote)
    assert not observed_policy_action(source.url, quote.replace('作出禁止投资决定', '拟作出禁止投资决定'))



def test_tencent_compute_prepayment_remains_a_multi_use_company_disclosure():
    from industry_grounding import TENCENT_WORKBUDDY_COMPUTE, tencent_workbuddy_compute
    from industry_research import risk_fact_applicable

    quote = ('Included in our operating cash flow were significant prepayments for compute procurement '
             'to support enhancements to our Hy model family, WorkBuddy inference needs, and development '
             'of AI capabilities across our products and services, as well as to meet external demand for our cloud services.')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    source = SimpleNamespace(
        title='腾讯三季报：办公智能体 WorkBuddy 的推理与算力采购预付款',
        url=TENCENT_WORKBUDDY_COMPUTE, content=quote, source_type='web', credibility_score=95,
        source_metadata={'module': '商业模式与盈利逻辑', 'publisher': '腾讯', 'published_date': '2026-11-18',
                         'company_name': '腾讯', 'evidence_scope': 'representative_company'},
    )
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert len(cards) == 1
    assert cards[0]['fact_contract']['report_admitted'], cards[0]['fact_contract']['issues']
    assert cards[0]['fact_contract']['sample_boundary']
    assert not risk_fact_applicable(cards[0], '商业化与盈利模式风险')
    assert not tencent_workbuddy_compute(quote.replace('WorkBuddy inference needs', 'unrelated services'),
                                        TENCENT_WORKBUDDY_COMPUTE)



def test_financial_agent_tenders_keep_months_and_bounded_notice_scope():
    from industry_grounding import FINANCE_AGENT_TENDER_WATCH
    from industry_research import risk_fact_applicable

    quote = ('2026年7—9月金融智能体招标公告数量\n从招标数量来看，7月28条，8月40条，9月33条，'
             '既没有延续8月的回升，也没有跌回7月的低点。')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    source = SimpleNamespace(
        title='零壹智库 金融智能体招标观察：7至9月公开公告',
        url=FINANCE_AGENT_TENDER_WATCH, content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '市场规模与增长', 'publisher': '零壹智库', 'published_date': '2026-10-12',
                         'evidence_scope': 'sample'},
    )
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])
             if (f.get('numeric_context') or {}).get('finance_agent_tender_watch')]
    assert {(f['numeric_context']['period'],f['numeric_context']['value']) for f in cards} == {
        ('2026年7月', '28'), ('2026年8月', '40'), ('2026年9月', '33'),
    }
    for card in cards:
        assert card['numeric_validation']['passed'], card['numeric_validation']
        assert card['fact_contract']['report_admitted'], card['fact_contract']['issues']
    assert not any(risk_fact_applicable(f, '市场增长与需求风险') for f in cards)


def test_public_agent_tender_distinguishes_candidate_from_result(monkeypatch):
    from industry_grounding import public_tender_notice_stage
    from industry_research import risk_fact_applicable
    from industry_risk_review import review_risk_checks

    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    title = '国泰海通证券2025年灵犀智能体建设及语音大模型服务采购项目'
    root = 'https://www.shbid.com/html/jidian/gonggaogongshi/zhongbiaogonggao/'
    candidate = ('招标方式：公开招标\n第一中标候选人名称：上海财跃星辰智能科技有限公司\n'
                 '第二中标候选人名称：中移在线服务有限公司')
    result = ('招标方式：公开招标\n中标人名称：上海财跃星辰智能科技有限公司\n'
              '中标内容：灵犀智能体建设及语音大模型服务')
    sources = [SimpleNamespace(
        title=title + suffix, url=f'{root}{index}.html', content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '竞争格局与代表企业', 'evidence_scope': 'representative_company'},
    ) for index, (suffix, quote) in enumerate((('中标候选人公示', candidate), ('结果公告', result)), 1)]
    assert not public_tender_notice_stage(candidate, sources[1].url, sources[1].title)
    assert not public_tender_notice_stage(result, sources[0].url, sources[0].title)
    bodies = {s.url: s.content for s in sources}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts(sources, scope)]
    cards = [attach_contract(f, scope, bodies[f['source_url']]) for f in attach_provenance(rows, sources)]
    assert len(cards) == 2 and all(f['fact_contract']['report_admitted'] for f in cards)
    assert not any(risk_fact_applicable(f, '竞争格局与集中度风险') for f in cards)

    def reviewed(claims, *args, **kwargs):
        return {'reviews': {c['claim_id']: {'status': 'supported', 'answer_quality': 'answered'} for c in claims}}

    monkeypatch.setattr('industry_risk_review.review_in_groups', reviewed)
    assert not review_risk_checks(cards[:1], None)[0]
    claim, = review_risk_checks(cards, None)[0]
    assert '第二中标候选人' in claim['text'] and '结果公告确认上海财跃星辰智能科技有限公司中标' in claim['text']
    assert claim['evidence_ids'] == [f['evidence_id'] for f in cards]


def test_personified_interaction_rule_keeps_the_service_scope_and_trigger():
    from industry_research import risk_fact_applicable
    from industry_source_quality import PERSONIFIED_INTERACTION_RULE

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'segments': ['智能体']}
    application = ('第二条 利用人工智能技术，向中华人民共和国境内公众提供模拟自然人人格特征、'
                   '思维模式和沟通风格的持续性的情感互动服务（以下简称拟人化互动服务），适用本办法。')
    exclusion = '提供智能客服、知识问答、工作助手、学习教育、科学研究等服务，不涉及持续性的情感互动的，不适用本办法。'
    platform = ('第二十五条 互联网应用商店等应用程序分发平台应当落实上架审核、日常管理、应急处置等安全管理责任，'
                '核验提供拟人化互动服务应用程序相关安全评估、备案等情况；对违反国家有关规定的，'
                '应当及时采取不予上架、警示、暂停服务或者下架等处置措施。')
    body = '\n\n'.join((application, exclusion, platform))
    source = SimpleNamespace(
        title='人工智能拟人化互动服务管理暂行办法', url=PERSONIFIED_INTERACTION_RULE, content=body,
        source_type='government', credibility_score=95, source_metadata={
            'module': '政策与监管', 'published_date': '2026-04-10', 'evidence_scope': 'segment_level',
        },
    )
    row, = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cited, = attach_provenance([row], [source])
    card = attach_contract(cited, scope, body)
    contract = card['fact_contract']
    assert contract['report_admitted'] and risk_fact_applicable(card, '政策与监管风险')
    assert not contract['observed_policy_action']
    assert application in contract['statement'] and exclusion in contract['statement']
    assert '对违反国家有关规定的' in contract['statement'] and '下架' in contract['statement']


def test_erm_deployment_assessment_reaches_chapter_six_without_scoring_market_concentration():
    from industry_analysis import competition_disclosure_answer
    from industry_fact_contracts import chapter_coverage
    from industry_grounding import IDC_ERM_AGENT_EVALUATION
    from industry_research import risk_fact_applicable, select_chapter_evidence
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'segments': ['智能体']}
    quote = ('面向数据不出域诉求较强的央国企和大型工业企业，本地和专属云是选型因素。'
             '报告中的厂商在部署能力上存在明显差异：部分已支持全本地私有化和多模型切换，'
             '部分仍以公有云为主，纯私有化能力尚未落地。')
    source = SimpleNamespace(
        title='IDC MarketScape 中国企业资源管理市场 AI Agent 厂商评估', url=IDC_ERM_AGENT_EVALUATION,
        content=quote, source_type='web', credibility_score=85, source_metadata={
            'module': '竞争格局与代表企业', 'published_date': '2026-09-28', 'publisher': 'IDC',
            'evidence_scope': 'segment_level',
        },
    )
    row, = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    located, = attach_provenance([row], [source])
    fact = attach_contract(located, scope, quote)
    title, requirements = INDUSTRY_REPORT_OUTLINE[5]
    package = select_chapter_evidence({'facts': [fact], 'industry_scope': scope}, title, requirements)
    eid = fact['evidence_id']
    questions = {q['question']: q['evidence_ids'] for q in chapter_coverage(package, 6, [eid])}
    assert questions['竞争机制与玩家分层'] == [eid] and not questions['份额及集中度']
    assert not risk_fact_applicable(fact, '竞争格局与集中度风险')
    answer = competition_disclosure_answer({'id': 'competition', 'question': '竞争机制与玩家分层', 'direct_refs': ['R1']},
                                           {'_facts': {eid: fact}, '_refs': {'R1': eid}})
    claim, = answer['claims']
    assert '部分受评厂商' in claim['conclusion'] and '中国企业资源管理市场' in claim['conclusion']


def test_bairong_case_scopes_billing_and_interim_revenue_separately():
    from industry_analysis import business_disclosure_answer, observed_business
    from industry_draft_policy import question_alignment_issue
    from industry_fact_contracts import chapter_admitted
    from industry_grounding import BAIRONG_AICC_BILLING, BAIRONG_AICC_REVENUE
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'segments': ['智能体']}
    billing = '在物流場景中，本集團按照硅基客服成功完成且無需轉碳基的有效通話次數收費，使收費與客戶實際獲得的服務效果直接掛鈎。'
    revenue = ('AICC業務收入由截至2025年6月30日止六個月人民幣109.28百萬元增加52%至'
               '截至2026年6月30日止六個月人民幣165.77百萬元。')
    sources = [SimpleNamespace(
        title=f'百融智能2026年中期业绩公告 {label}', url=url, content=quote, source_type='web',
        credibility_score=90, source_metadata={'module': '商业模式与盈利逻辑', 'published_date': '2026-08-31',
             'publisher': '百融智能', 'company_name': '百融智能', 'evidence_scope': 'representative_company'},
    ) for url, quote, label in ((BAIRONG_AICC_BILLING, billing, '物流场景收费'), (BAIRONG_AICC_REVENUE, revenue, '业务收入'))]
    bodies = {s.url: s.content for s in sources}
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts(sources, scope)]
    cards = [attach_contract(f, scope, bodies[f['source_url']]) for f in attach_provenance(rows, sources)]
    charge, = [f for f in cards if observed_business(f)]
    assert charge['source_url'] == BAIRONG_AICC_BILLING and chapter_admitted(charge, 10)
    from industry_visuals import _opportunity_rows
    membership = {**charge, 'source_url': 'https://test.invalid/earnings', 'evidence_quote': '',
                  'fact_contract': {**charge['fact_contract'], 'statement': '付费电商类用户占比持续提升。'}}
    assert [label for label, _, _ in _opportunity_rows([membership, charge])] == [
        '付费用户构成', '百融智能按效果计费']
    question = {'id': 'payment', 'question': '实际收费与付费客户', 'direct_refs': ['F1']}
    eid = charge['evidence_id']
    answer = business_disclosure_answer(question, {'_facts': {eid: charge}, '_refs': {'F1': eid}})
    stated, = answer['claims']
    assert question_alignment_issue({'question': question['question'], 'conclusion': stated['conclusion'],
                                     'text': stated['analysis']}) is None
    income = [f for f in cards if f.get('numeric_validation', {}).get('passed')]
    assert {(f['numeric_context']['period'], f['numeric_context']['value']) for f in income} == {
        ('2025年上半年', '109.28'), ('2026年上半年', '165.77')}
    assert not any(risk_fact_applicable(f, '商业化与盈利模式风险') for f in cards)


def test_completed_jizhi_acquisition_is_a_located_capital_case(monkeypatch):
    from industry_fact_contracts import chapter_admitted
    from industry_grounding import JIZHI_ACQUISITION_CLOSING, jizhi_acquisition_closing
    from industry_research import risk_fact_applicable
    from industry_risk_review import review_risk_checks

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'segments': ['智能体']}
    quote = ('根据《股权转让协议》中价款支付的约定，近日，公司已支付完毕全部的交易对价款，'
             '同时本次股权转让的相关工商变更登记手续已完成，本次股权收购实施完毕。')
    source = SimpleNamespace(
        title='彩讯股份收购语音智能体服务商基智智能进展暨收购完成公告',
        url=JIZHI_ACQUISITION_CLOSING, content=quote, source_type='web', credibility_score=90,
        source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'representative_company',
                         'published_date': '2026-05-29', 'publisher': '彩讯股份'},
    )
    assert not jizhi_acquisition_closing(quote.replace('已支付完毕', '拟支付'), source.url)
    assert not jizhi_acquisition_closing(quote, 'https://example.com/material.pdf')
    facts = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    fact, = [attach_contract(f, scope, quote) for f in attach_provenance(facts, [source])]
    assert fact['fact_contract']['capital_event_completed']
    assert chapter_admitted(fact, 8) and not chapter_admitted(fact, 9)
    assert not risk_fact_applicable(fact, '资本热度与估值风险')

    def reviewed(claims, *args, **kwargs):
        return {'reviews': {c['claim_id']: {'status': 'supported', 'answer_quality': 'answered'} for c in claims}}

    monkeypatch.setattr('industry_risk_review.review_in_groups', reviewed)
    claim, = review_risk_checks([fact], None)[0]
    assert '交易对价已全部支付，股权工商变更登记已完成' in claim['text']
    assert claim['evidence_ids'] == [fact['evidence_id']]


def test_workflow_gym_keeps_average_and_repeat_pass_rates_separate():
    from industry_fact_contracts import chapter_admitted
    from industry_grounding import WORKFLOW_GYM_RESULTS, framework_measurements
    from industry_research import risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'segments': ['智能体']}
    quote = ('Model AvgPass(%) Pass@3 Easy Medium Hard Gemini-3.1-pro 30.67 41.12 39.28 26.62 21.33 '
             'Kimi-k2.6 29.68 41.42 34.63 27.04 25.33')
    source = SimpleNamespace(
        title='Workflow-GYM v4 专业软件图形界面智能体评测 主结果表',
        url=WORKFLOW_GYM_RESULTS, content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '技术路线对比', 'evidence_scope': 'representative_company',
                         'published_date': '2026-07-17', 'publisher': 'Workflow-GYM研究团队'},
    )
    assert not framework_measurements(quote.replace('Pass@3', 'Pass@1'), source.url)
    raw = extract_industry_source_facts([source], scope)
    rows = [annotate_fact(f, scope) for f in raw]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert len(cards) == 4
    assert all(chapter_admitted(f, 7) and f['numeric_validation']['passed'] for f in cards)
    assert all(not risk_fact_applicable(f, '技术迭代与替代风险') for f in cards)
    outcomes = {(ctx['configuration'], ctx['metric']): ctx['value']
                for f in cards if (ctx := f.get('numeric_context'))}
    assert outcomes[('Kimi-k2.6', '平均任务通过率')] == '29.68'
    assert outcomes[('Kimi-k2.6', '三次尝试至少通过一次的任务占比')] == '41.42'
    original = next(f for f in raw if f['numeric_context']['configuration'] == 'Kimi-k2.6')
    wrong = {**original, 'numeric_context': {**original['numeric_context'], 'value': '41.12'}}
    assert not annotate_fact(wrong, scope)['numeric_validation']['passed']


def test_national_enforcement_uses_mixed_ai_product_denominator():
    from industry_grounding import NATIONAL_AI_PRODUCT_ENFORCEMENT, agent_enforcement_measurements
    from industry_research import claim_semantic_issues, risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'segments': ['智能体'], 'geography': '中国大陆'}
    quote = ('专项行动自2026年4月启动以来，中央网信办部署各地网信部门推进第一阶段工作。'
             '在各方共同努力下，第一阶段累计处置违规网站、应用程序、智能体等AI产品1.4万余款，清理违法违规信息600余万条。')
    source = SimpleNamespace(
        title='中央网信办专项行动第一阶段通报', url=NATIONAL_AI_PRODUCT_ENFORCEMENT,
        content=quote, source_type='web', credibility_score=95,
        source_metadata={'module': '政策与监管', 'evidence_scope': 'segment_level',
                         'published_date': '2026-07-06', 'publisher': '中央网信办'},
    )
    assert not agent_enforcement_measurements(quote.replace('网站、应用程序、', ''), source.url)
    raw = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    evidence, = [attach_contract(f, scope, quote) for f in attach_provenance(raw, [source])
                 if (f.get('numeric_context') or {}).get('national_ai_product_enforcement')]
    assert risk_fact_applicable(evidence, '政策与监管风险')
    assert not claim_semantic_issues('第一阶段累计处置违规网站、应用程序、智能体等AI产品1.4万余款。', [evidence])
    assert not claim_semantic_issues('第一阶段全国处置违规AI产品1.4万余款（含智能体）。', [evidence])
    assert not claim_semantic_issues('全国多类AI产品合计处置1.4万余款。', [evidence])
    issues = claim_semantic_issues('第一阶段全国累计下架1.4万余款违规智能体。', [evidence])
    assert any(issue['code'] == 'mixed_product_enforcement_scope' for issue in issues)


def test_soe_deployment_chart_does_not_infer_trial_conversion():
    from industry_grounding import SOE_AGENT_DEPLOYMENT_SURVEY, deployment_stage_measurements
    from industry_research import claim_semantic_issues, risk_fact_applicable

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'segments': ['智能体'], 'geography': '中国大陆'}
    chart = ('央国企Agent应用落地进展 | 2025年 | 观望学习 19% | 探索可研 52% | 试点速赢 29% | 全面推广 0%\n\n'
             '央国企Agent应用落地进展 | 2026年 | 观望学习 6% | 探索可研 25% | 试点速赢 56% | 全面推广 13%')
    source = SimpleNamespace(
        title='爱分析央国企智能体应用落地进展原图', url=SOE_AGENT_DEPLOYMENT_SURVEY,
        content=chart, source_type='web', credibility_score=82,
        source_metadata={'module': '市场规模与增长', 'evidence_scope': 'representative_company',
                         'published_date': '2026-04-08', 'publisher': '爱分析'},
    )
    assert not deployment_stage_measurements(chart, source.url)
    raw = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, chart) for f in attach_provenance(raw, [source])]
    assert len(cards) == 4 and all(f['fact_contract']['report_admitted'] for f in cards)
    assert not any(risk_fact_applicable(f, '市场增长与需求风险') for f in cards)
    rollout, = [f for f in cards if f['numeric_context']['metric'] == '全面推广阶段企业占比'
                and f['numeric_context']['period'] == '2026']
    assert rollout['numeric_context']['value'] == '13'
    issues = claim_semantic_issues('2025年试点企业中有13%转为全面推广。', [rollout])
    assert any(issue['code'] == 'survey_stage_share_as_conversion' for issue in issues)


def test_specialist_listing_lockup_applies_only_to_the_named_capital_route():
    from industry_grounding import HKEX_SPECIALIST_LOCKUP, hkex_specialist_lockup
    from industry_research import normalize_risk, risk_fact_applicable

    quote = ('特專科技公司的上市文件中所指明的以下人士及其各自的緊密聯繫人，'
             '至下表所述期間屆滿之適用日期（由特專科技公司證券開始在本交易所買賣日起計）止期間，'
             '不得出售上市文件所列示由其實益擁有的特專科技公司證券。'
             '特專科技公司的關鍵人士；指引中列明的特專科技公司現有投資者。')
    source = SimpleNamespace(title='香港联交所主板上市规则 特专科技公司上市禁售范围',
                             url=HKEX_SPECIALIST_LOCKUP, content=quote, source_type='web',
                             credibility_score=85, source_metadata={'module': '投融资与资本市场',
                                 'publisher': '香港联合交易所', 'evidence_scope': 'capital_market'})
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'full'}
    rows = [annotate_fact(row, scope) for row in extract_industry_source_facts([source], scope)]
    card, = [attach_contract(row, scope, quote) for row in attach_provenance(rows, [source])]
    name = '资本热度与估值风险'
    assert risk_fact_applicable(card, name)
    assert not risk_fact_applicable(card, '数据口径与证据可靠性风险')
    assert not chapter_admitted(card, 8)
    assert not hkex_specialist_lockup(quote, 'https://example.com/reprint')
    assert not extract_industry_source_facts([source], {**scope, 'capital_market': 'none'})
    row = {'name': name, 'score': 45, 'evidence_ids': [card['evidence_id']]}
    row['reason'] = '特专科技公司上市规则限制上市文件列明的关键人士和现有投资者在禁售期间出售所列股份。'
    accepted = normalize_risk({'dimensions': [row]}, [card], scope)
    assert next(r for r in accepted['dimensions'] if r['name'] == name)['score'] == 45
    low = normalize_risk({'dimensions': [{**row, 'score': 30}]}, [card], scope)
    assert next(r for r in low['dimensions'] if r['name'] == name)['unknown_cause'] == 'listing_lockup_low_risk_unsubstantiated'
    from industry_research import risk_repair_package
    from industry_risk_input import risk_input
    repair = risk_repair_package(risk_input([card], scope), low)
    request, = repair['dimensions_to_repair']
    assert request['name'] == name and request['previous_score'] == 30
    row['reason'] = '全行业上市后均受禁售限制，二级市场流动性下降。'
    rejected = normalize_risk({'dimensions': [row]}, [card], scope)
    assert next(r for r in rejected['dimensions'] if r['name'] == name)['unknown_cause'] == 'listing_lockup_scope_overstated'

    table = quote.rstrip('。') + ' | 已商業化公司 6個月 | 未商業化公司 12個月'
    source.content = table
    rows = [annotate_fact(row, scope) for row in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(row, scope, table) for row in attach_provenance(rows, [source])]
    assert len(cards) == 2 and all(risk_fact_applicable(c, name) for c in cards)
    commercial = next(c for c in cards if c['numeric_context']['value'] == '6')
    assert '开始买卖日起计6个月' in commercial['fact_contract']['statement']
    periods = {'name': name, 'score': 45, 'evidence_ids': [c['evidence_id'] for c in cards],
               'reason': ('香港特专科技上市规则对指引列明的现有投资者实施禁售。'
                          '已商业化公司从开始买卖日起计6个月后结束。未商业化公司从同日起计12个月后结束。')}
    validated = normalize_risk({'dimensions': [periods]}, cards, scope)
    assert next(r for r in validated['dimensions'] if r['name'] == name)['score'] == 45
    periods['reason'] = periods['reason'].replace('已商业化公司从开始买卖日起计6个月', '已商业化公司从开始买卖日起计12个月')
    rejected = normalize_risk({'dimensions': [periods]}, cards, scope)
    assert next(r for r in rejected['dimensions'] if r['name'] == name)['unknown_cause'] == 'unverified_reason_numbers'


def test_agent_market_definition_comparison_supports_comparability_only():
    from industry_grounding import agent_market_definition_comparison
    from industry_research import risk_fact_applicable
    from industry_risk_input import risk_input

    quote = ('口径说明：赛迪顾问统计的是中国智能体整体市场，科智咨询/CIDC统计的是企业级AI智能体市场，'
             '两者范围不同、数值不可直接比较。')
    scope = {**SCOPE, 'industry_name': 'AI智能体'}
    source = SimpleNamespace(title='智能体市场口径说明', content=quote, source_type='web', credibility_score=85,
        url='https://pdf.dfcfw.com/pdf/H3_AP202610171830637675_1.pdf#page=11',
        source_metadata={'module': '市场规模与增长', 'evidence_scope': 'segment_level',
                         'publisher': '南方新华人才数据研究组'})
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    card, = [attach_contract(f, scope, quote) for f in attach_provenance(rows, [source])]
    assert risk_fact_applicable(card, '数据口径与证据可靠性风险')
    assert not risk_fact_applicable(card, '市场增长与需求风险')
    assert not agent_market_definition_comparison(quote, source.url.replace('#page=11', '#page=12'))
    other_text = '研究报告的样本定义、收录方式与统计期间各有约束。'
    other = {**card, 'evidence_id': 'E-222222222222', 'source_url': 'https://example.test/study',
             'module': '行业风险与不确定性', 'quality_score': 100, 'fact': other_text, 'evidence_quote': other_text,
             'fact_contract': {**card['fact_contract'], 'statement': other_text}}
    dimension = '数据口径与证据可靠性风险'
    assert risk_fact_applicable(other, dimension)
    scoring_packet = risk_input([other, card], scope)
    assert scoring_packet['dimension_evidence_ids'][dimension] == [card['evidence_id'], other['evidence_id']]


def test_market_fragmentation_uses_publisher_printed_on_original_pdf():
    from industry_grounding import ISC_AGENT_DEVELOPMENT_REPORT, source_metadata
    from industry_research import claim_semantic_issues

    quote = '目前，智能体市场需求呈现突出的“碎片化”特征，难以快速实现规模化应用推广。'
    source = SimpleNamespace(title='智能体应用发展报告（2025）', content=quote, source_type='web',
                             url=ISC_AGENT_DEVELOPMENT_REPORT, source_metadata={})
    identity = source_metadata(source)
    assert identity['publisher'] == '中国互联网协会'
    assert not identity['published_date']  # The PDF gives the month, not a day.
    card = {'source_url': source.url, 'publisher': identity['publisher'], 'evidence_id': EID, 'evidence_quote': quote}
    wrong = '赛迪顾问指出，智能体需求呈现碎片化，难以快速实现规模化应用推广。'
    assert any(i['code'] == 'publisher_attribution_unsupported' for i in claim_semantic_issues(wrong, [card]))
    valid = wrong.replace('赛迪顾问', '中国互联网协会')
    assert not claim_semantic_issues(valid, [card])
    for overreach in ('制约短期爆发式增长', '制约行业整体增速'):
        forecast = valid.rstrip('。') + f'，{overreach}。'
        assert any(i['code'] == 'market_adoption_growth_inference_unsupported'
                   for i in claim_semantic_issues(forecast, [card]))


def test_recovery_accepts_identical_verified_source_import_with_new_row_id():
    from copy import deepcopy
    from industry_answer_quality import same_premises

    reference = 'E-000000000001'
    claim = {'evidence_ids': [reference]}
    prior = {reference: {
        'source_url': 'https://example.test/industry-report',
        'fact_contract': {'statement': '原文摘录', 'report_admitted': True},
        'provenance': {'locator': {'status': 'verified', 'source_id': 17,
                                   'body_sha256': 'a' * 64, 'start': 4, 'end': 8, 'quote': '原文摘录'}},
    }}
    current = deepcopy(prior)
    locator = current[reference]['provenance']['locator']
    locator['source_id'] = 29
    assert same_premises(claim, prior, current)

    for field, value in [('body_sha256', 'b' * 64), ('start', 3), ('quote', '另段原文'),
                         ('status', 'unverified')]:
        changed = deepcopy(current)
        changed[reference]['provenance']['locator'][field] = value
        assert not same_premises(claim, prior, changed)
    current[reference]['fact_contract']['statement'] = '改写后陈述'
    assert not same_premises(claim, prior, current)


def test_synthesis_uses_scoped_paid_share_from_current_commercial_chapter():
    from industry_briefing import grounded_synthesis_candidates, synthesis_package, synthesis_source_issues
    from industry_grounding import ALIBABA_2026_SEP_EARNINGS_CALL, IDC_AGENT_PLATFORM_SHARE

    competition = make_fact(6, '公有云市场的头部集中度更高，主要原因在于公有云平台更依赖开发者入口、模型服务能力、工具生态和在线产品体验，综合云厂商在这些环节拥有更完整的资源组合。')
    competition['source_url'] = IDC_AGENT_PLATFORM_SHARE
    competition['publisher'] = 'IDC'
    share_text = '千问办公推出电商版，付费电商类用户占比持续提升。'
    paid = make_fact(5, share_text, eid='E-DDDDDDDDDDDD', background=True)
    paid['source_url'] = ALIBABA_2026_SEP_EARNINGS_CALL
    paid['fact_contract']['tasks'] = ['business', 'event']
    for fact in (competition, paid):
        fact['provenance'] = {'locator': {'status': 'verified', 'body_sha256': 'a' * 64}}
    claims = {
        6: {'question': '五力机制与护城河', 'claim_kind': 'observation',
            'text': 'IDC指出，公有云平台更依赖开发者入口、模型服务能力、工具生态和在线产品体验。',
            'evidence_ids': [competition['evidence_id']]},
        10: {'question': '实际收费与付费客户', 'claim_kind': 'observation',
             'text': f'在所引企业样本中，阿里披露{share_text}', 'evidence_ids': [paid['evidence_id']]},
    }
    packages = {6: {'facts': [competition]}, 10: {'facts': [paid]}}
    plans = {chapter: {'analysis_claims': [claim]} for chapter, claim in claims.items()}
    sections = {chapter: f"{claims[chapter]['text']}\n\n### 关键依据\n\n"
                + f"{fact['fact_contract']['statement']} [{fact['evidence_id']}]"
                for chapter, fact in [(6, competition), (10, paid)]}
    package = synthesis_package(packages, sections, SCOPE, plans, current_facts=[competition, paid])
    candidate, = grounded_synthesis_candidates(package)
    assert candidate['question'] == '竞争与商业化判断'
    assert package['synthesis_lineage'][paid['evidence_id']] == [10]
    assert package['synthesis_input_budget']['actual_prompt_chars'] <= 18000
    kept, rejected = validate_analyses([candidate], package, 14, candidate['evidence_ids'])
    assert not rejected and len(kept) == 1
    assert not synthesis_source_issues(kept[0], package)
    claim = {**kept[0], 'text': kept[0]['text'] + '公司收入增长。'}
    assert synthesis_source_issues(claim, package) == ['synthesis_paid_share_sample_scope_missing']
    claim['text'] = kept[0]['text'] + '不能据此判断行业整体付费变化。'
    assert not synthesis_source_issues(claim, package)
    package = synthesis_package(packages, {6: sections[6], 10: ''}, SCOPE, plans)
    assert not grounded_synthesis_candidates(package)


def test_review_anchors_interop_and_testbed_to_single_verified_quote():
    from industry_reasoning import claim_id, review_packet, review_prompt, validate_reviews

    sources = (
        (2, '核心瓶颈', '不同厂商的智能体接口和协议不统一，制约跨厂商协同。',
         'https://www.digitalchina.gov.cn/2026/szzg/xyzx/202607/t20260706_5343060.htm',
         '一方面，不同厂商智能体之间接口、协议不统一，形成“智能体孤岛”，严重制约了规模化协同应用；另一方面，需要统一身份认证。'),
        (7, '落地难度与迭代成熟度', '所引PipeSD云边协同推理框架样本已完成真实云边协同测试床评估。',
         'https://www.bza.edu.cn/detail/inews_6typbbqd9r7y99a7hktif3zbkaa02k5t',
         '样本观察（不能外推行业整体）：论文提出 PipeSD，一种面向云边协同场景的流水线式推测解码推理框架。 '
         '这既利用了边缘端的本地计算能力，又保留了云端大模型的能力上限，是面向未来端侧智能、移动智能体和隐私敏感应用的重要系统路径。 '
         '论文在真实云边协同测试床上进行了系统评估。后文为测试设备说明。'),
    )
    for chapter, question, judgment, url, statement in sources:
        claim = {'chapter': chapter, 'question': question, 'text': judgment, 'evidence_ids': [EID]}
        claim['claim_id'] = claim_id(claim, chapter)
        fact = make_fact(5, statement)
        fact.update(source_url=url, provenance={'locator': {'status': 'verified', 'body_sha256': 'a' * 64}})
        packet, excluded = review_packet([claim], [fact])
        assert not excluded
        card = packet['cards'][EID]
        start = card['licensed_statement_offset']
        assert card['whole_quote_allowed'] and 12 <= len(card['statement']) <= 120
        assert statement[start:start + len(card['statement'])] == card['statement']
        assert f'"packet_fingerprint":"{packet["packet_fingerprint"]}"' in review_prompt(packet)
        receipt = {'claim_id': claim['claim_id'], 'status': 'supported', 'reason': '原文提供明确的主体和事实依据。',
                   'quotes': [{'evidence_id': EID, 'quote': 'ENTIRE_STATEMENT'}]}
        response = json.dumps({'packet_fingerprint': packet['packet_fingerprint'], 'reviews': [receipt]})
        checked = validate_reviews(response, packet)[claim['claim_id']]
        assert checked['located_premises'][0]['statement_start'] == start
        assert checked['quotes'][0]['quote'] == card['statement']
        shared, _ = review_packet([claim, {**claim, 'claim_id': 'C-other'}], [fact])
        assert shared['cards'][EID]['statement'] == statement


def test_chapter_seven_reserves_reported_execution_tradeoffs_in_evidence_budget():
    from industry_research import select_chapter_evidence
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE

    settings_id, tradeoff_id = 'E-111111111111', 'E-222222222222'
    normal = '端侧智能采用端云协同部署，路线及适用场景随设备能力变化。'
    original = ('Cloud-only execution achieves the strongest task performance, whereas edge-only '
                'execution avoids cloud usage and exposure at the cost of lower task performance.')
    shared = {'module': '技术路线对比', 'scope_match': 'in_scope', 'eligible_for_report': True}
    facts = [
        {**shared, 'evidence_id': settings_id, 'fact': normal, 'evidence_quote': normal,
         'source_url': 'https://example.test/technical', 'evidence_scope': 'industry_level',
         'fact_contract': {'statement': normal, 'report_admitted': True, 'tasks': ['technology'], 'source_role': 'source_statement', 'quantity_type': 'qualitative'}},
        {**shared, 'evidence_id': tradeoff_id, 'fact': original, 'evidence_quote': original,
         'source_url': 'https://arxiv.org/html/2610.17816v1#S6.SS1', 'evidence_scope': 'representative_company',
         'fact_contract': {'statement': original, 'report_admitted': True, 'tasks': ['technology'], 'source_role': 'source_statement', 'quantity_type': 'qualitative',
                           'sample_boundary': '仅限评测样本'}},
    ]
    title, requirements = INDUSTRY_REPORT_OUTLINE[6]
    package = select_chapter_evidence({'facts': facts, 'industry_scope': SCOPE},
                                      title, requirements, max_facts=1, deduplicate_statements=True)
    assert {fact['evidence_id'] for fact in package['facts']} == {settings_id, tradeoff_id}


def test_risk_repair_keeps_quoted_policy_obligation_apart_from_mixed_enforcement_total():
    from industry_research import risk_repair_package

    name = '政策与监管风险'
    rule_id, total_id = 'E-111111111111', 'E-222222222222'
    refs = [rule_id, total_id]
    packet = {'facts': [
        {'evidence_id': rule_id, 'module': '政策与监管',
         'fact': '对未完成适配验证的在架智能体应采取限期整改、下架处置',
         'fact_contract': {'source_role': 'policy_primary'}},
        {'evidence_id': total_id, 'module': '政策与监管',
         'fact': '专项行动处置违规网站、应用程序、智能体等产品1.4万余款。',
         'fact_contract': {'source_role': 'policy_primary'}},
    ], 'dimension_evidence_ids': {name: refs}}
    rejected = {'dimensions': [
        {'name': name, 'score': None, 'unknown_cause': 'mixed_product_enforcement_scope',
         'validation_diagnostic': {'original_score': 60, 'admissible_evidence_ids': refs}},
    ]}
    repair = risk_repair_package(packet, rejected)
    assert repair['dimension_evidence_ids'] == {name: [rule_id]}
    assert [fact['evidence_id'] for fact in repair['facts']] == [rule_id]


@pytest.mark.parametrize('review_reason', [
    '开发平台和产业级市场统计口径不同。',
    'CR5数据为产业级市场，非公有云智能体开发平台，不能直接证明该子市场的集中度。',
])
def test_risk_repair_keeps_other_market_out_of_scoped_competition_reason(monkeypatch, review_reason):
    import dotenv
    from industry_grounding import IDC_AGENT_PLATFORM_SHARE
    from industry_research import normalize_risk

    monkeypatch.setattr(dotenv, 'load_dotenv', lambda *args, **kwargs: False)
    from research_workflow import ResearchWorkflow

    name = '竞争格局与集中度风险'
    separate = '数据口径与证据可靠性风险'
    platform_id, industry_id = 'E-111111111111', 'E-222222222222'
    platform = {'evidence_id': platform_id, 'source_url': IDC_AGENT_PLATFORM_SHARE,
                'publisher': 'IDC', 'fact': '公有云市场的头部集中度更高，综合云厂商的工具生态更完整。'}
    industry = {'evidence_id': industry_id, 'source_url': 'https://example.test/disclosure',
                'fact': '所引中国产业级AI智能体市场按收入定义，头部厂商具备较丰富的交付资源。'}
    facts = [{**fact, 'module': '竞争格局与代表企业', 'scope_match': 'in_scope', 'evidence_scope': 'industry_level'}
             for fact in (platform, industry)]
    wrong_scope = {'name': name, 'score': 45, 'level': 'medium', 'evidence_ids': [industry_id],
                   'reason': '产业级AI智能体市场所引头部厂商的交付资源较丰富。'}
    assert next(r for r in normalize_risk({'dimensions': [wrong_scope]}, facts, SCOPE)['dimensions']
                if r['name'] == name)['score'] == 45
    packet = {'facts': facts, 'dimension_evidence_ids': {name: [platform_id, industry_id], separate: [industry_id]}}
    risk = {'dimensions': [
        {'name': name, 'score': None, 'unknown_cause': 'claim_support_rejected',
         'validation_diagnostic': {'original_score': 55, 'admissible_evidence_ids': [platform_id, industry_id],
                                   'support_review': {'reason': review_reason}}},
        {'name': separate, 'score': None, 'unknown_cause': 'invalid_score',
         'validation_diagnostic': {'original_score': 101}},
    ]}
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    workflow._invoke_industry_risk = lambda *args, **kwargs: json.dumps({'dimensions': [wrong_scope]})
    repaired = workflow._repair_industry_risk(risk, packet, facts, SCOPE)
    assert repaired['dimensions'][0]['score'] is None
    diagnostics = repaired['validation_diagnostics']['repair']['rejected_diagnostics']
    assert {'name': name, 'cause': 'risk_repair_scope_mismatch',
            'out_of_scope_evidence_ids': [industry_id]} in diagnostics


def test_specialist_listing_performance_keeps_listing_cohort_and_cannot_imply_lockup_caused_decline():
    from industry_grounding import SKADDEN_LISTING_PERFORMANCE, skadden_listing_performance
    from industry_research import normalize_risk, risk_fact_applicable
    from industry_risk_input import risk_input

    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'summary'}
    quote = ('统计范围 | 2026年上半年香港联交所第18C章上市的13家公司 比较基准 | 各公司的上市发行价 '
             '观察日 | 2026年9月30日 股价低于发行价的公司 | 5家 股价高于发行价的公司 | 8家 '
             '相对发行价的股价变动中位数 | +28.0%')
    source = SimpleNamespace(title='世达律师事务所 香港上市特专科技公司报告第24页 上市后股价表现',
                             url=SKADDEN_LISTING_PERFORMANCE, content=quote, source_type='web', credibility_score=85,
                             source_metadata={'module': '投融资与资本市场', 'publisher': '世达律师事务所',
                                              'published_date': '2026-10-29', 'evidence_scope': 'capital_market'})
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    dimension = '资本热度与估值风险'
    assert {c['numeric_context']['value'] for c in cards} == {'13', '5', '+28.0'}
    assert all(c['numeric_validation']['passed'] and risk_fact_applicable(c, dimension)
               and chapter_admitted(c, 14) and not chapter_admitted(c, 9) for c in cards)
    assert {c['numeric_context']['period'] for c in cards} == {'截至2026年9月30日'}
    assert not skadden_listing_performance(quote.replace('高于发行价的公司 | 8家', '高于发行价的公司 | 7家'), source.url)
    refs = [c['evidence_id'] for c in cards]
    assert set(risk_input(cards, scope)['dimension_evidence_ids'][dimension]) == set(refs)
    assessment = {'name': dimension, 'score': 50, 'level': 'medium', 'evidence_ids': refs,
                  'reason': ('世达统计的2026年上半年港股第18C章上市13家公司中，截至2026年9月30日，'
                             '5家股价低于发行价，股价较发行价变动的中位数为+28.0%。')}
    result = normalize_risk({'dimensions': [assessment]}, cards, scope)
    assert next(r for r in result['dimensions'] if r['name'] == dimension)['score'] == 50
    assessment['reason'] += '禁售导致部分公司股价下跌。'
    result = normalize_risk({'dimensions': [assessment]}, cards, scope)
    assert next(r for r in result['dimensions'] if r['name'] == dimension)['unknown_cause'] == (
        'listing_performance_scope_overstated')


def test_minglue_allotment_lockup_only_supports_its_cornerstone_shares():
    from industry_grounding import MINGLUE_CORNERSTONE_LOCKUP, issuer_listing_observation
    from industry_research import risk_fact_applicable

    quote = ('根據相關基石投資協議，所規定的禁售於2026年7月30日結束。於指示日期後，'
             '根據相關基石投資協議，將不再禁止基石投資者出售或轉讓所認購的A類股份。')
    source = SimpleNamespace(title='明略科技最终发售价及分配结果公告 基石投资者禁售承诺',
                             content=quote, url=MINGLUE_CORNERSTONE_LOCKUP, source_type='web',
                             credibility_score=85, source_metadata={'module': '投融资与资本市场',
                                 'published_date': '2025-10-31', 'company_name': '明略科技'})
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'summary'}
    raw, = extract_industry_source_facts([source], scope)
    located, = attach_provenance([annotate_fact(raw, scope)], [source])
    fact = attach_contract(located, scope, quote)
    assert chapter_admitted(fact, 14) and not chapter_admitted(fact, 8)
    assert '基石投资者出售或转让其认购的A类股份' in fact['fact_contract']['statement']
    assert '已经出售' not in fact['fact_contract']['statement']
    assert not risk_fact_applicable(fact, '资本热度与估值风险')
    assert not issuer_listing_observation(quote, MINGLUE_CORNERSTONE_LOCKUP.replace('page=11', 'page=26'))


def test_minglue_filing_binds_actual_share_sale_to_reported_class_and_keeps_lockup_scoped():
    from industry_grounding import MINGLUE_YULIAN_LOCKUP, MINGLUE_YULIAN_SALE, minglue_yulian_sale
    from industry_research import risk_fact_applicable

    lockup = ('現有股東 | 最後一日附註1 | '
              '上海予連投資中心（有限合夥） 10,319,145 7.15% 2026年7月30日')
    sale = ('Mininglamp Technology - W | Shanghai Yulian Investment Center (Limited Partnership) | '
            '05/08/2026 | 1201 The percentage level of your interest in the shares has reduced because: '
            'you completed a sale of the shares | Number of shares bought/sold or involved | 660,000 | '
            'The class of shares concerned is class A ordinary shares of Mininglamp Technology.')
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'summary'}
    sources = [SimpleNamespace(title='明略科技权益披露及禁售期限', url=url, content=quote, source_type='web',
                               credibility_score=85, source_metadata={'module': '投融资与资本市场',
                                   'published_date': date, 'company_name': '明略科技',
                                   'evidence_scope': 'representative_company'})
               for url, quote, date in ((MINGLUE_YULIAN_LOCKUP, lockup, '2025-10-31'),
                                        (MINGLUE_YULIAN_SALE, sale, '2026-08-10'))]
    rows = [annotate_fact(f, scope) for f in extract_industry_source_facts(sources, scope)]
    by_url = {source.url: source.content for source in sources}
    cards = [attach_contract(f, scope, by_url[f['source_url']]) for f in attach_provenance(rows, sources)]
    assert len(cards) == 2 and all(chapter_admitted(f, 14) and not chapter_admitted(f, 8) for f in cards)
    assert not any(risk_fact_applicable(f, '资本热度与估值风险') for f in cards)
    sold, = [f for f in cards if (f.get('numeric_context') or {}).get('minglue_yulian_sale')]
    assert sold['numeric_validation']['passed']
    assert sold['numeric_context']['unit'] == '股'
    assert sold['numeric_context']['period'] == '2026年8月5日'
    assert not minglue_yulian_sale(sale.replace('class A ordinary shares', 'class B ordinary shares'), MINGLUE_YULIAN_SALE)
    assert not minglue_yulian_sale(sale.replace('you completed a sale', 'you proposed a sale'), MINGLUE_YULIAN_SALE)


def test_deepzero_allotment_distinguishes_public_holding_from_expected_unrestricted_shares():
    from industry_grounding import DEEPZERO_ALLOTMENT_FLOAT
    from industry_research import numeric_mentions, risk_fact_applicable

    quote = ('全球發售完成及非上市股份轉換為H股後，合共27,674,740股H股'
             '（佔本公司已發行股本總額的約30.52%）將於上市後計入公眾持股量。'
             '據董事所深知，根據全球發售擬發行的9,068,000股H股預計將由公眾人士持有，且不受任何出售限制。')
    source = SimpleNamespace(title='深演智能最終發售價及配發結果公告 公眾持股量及自由流通量',
                             content=quote, url=DEEPZERO_ALLOTMENT_FLOAT, source_type='web',
                             credibility_score=85, source_metadata={'module': '投融资与资本市场',
                                 'published_date': '2026-05-26', 'company_name': '深演智能'})
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'capital_market': 'summary'}
    raw, = extract_industry_source_facts([source], scope)
    located, = attach_provenance([annotate_fact(raw, scope)], [source])
    fact = attach_contract(located, scope, quote)
    contract = fact['fact_contract']
    assert contract['report_admitted'] and contract['sample_boundary']
    assert '预计由公众持有且不受出售限制' in contract['statement']
    assert not numeric_mentions(contract['statement'])
    assert chapter_admitted(fact, 14) and not chapter_admitted(fact, 8)
    assert not risk_fact_applicable(fact, '资本热度与估值风险')


def test_recovery_retries_format_failure_without_researching_or_rewriting_claim():
    from industry_conclusion_recovery import reserve_tasks, schedule_tasks

    question = '核心瓶颈'
    text = '不同厂商的智能体接口和协议不统一，制约跨厂商协同。'
    claim = {'question': question, 'conclusion': text, 'text': text, 'evidence_ids': [EID],
             'support_review': {'status': 'not_evaluated', 'diagnostic_code': 'stale_packet_fingerprint'}}
    plans = {2: {'analysis_claims': [claim],
                 'generation_batches': {'questions': [{'question': question, 'status': 'generated'}]}}}
    recovery = recovery_plan(plans, {}, SCOPE)
    task, = recovery['tasks']
    assert task['action'] == 'retry_support'
    assert not targeted_queries(recovery, 'AI智能体')
    record = {'limits': recovery['limits'], 'round': 1}
    assert schedule_tasks(recovery, record) == [task]
    reserve_tasks([task], record, plans, {})
    assert not schedule_tasks(recovery, record)
    claim['support_review'] = {'status': 'supported', 'answer_quality': 'answered'}
    assert not recovery_plan(plans, {}, SCOPE)['tasks']


def test_listed_placing_uses_local_comparison_and_keeps_the_case_out_of_industry_scores():
    from industry_fact_contracts import attach_contract, chapter_admitted
    from industry_grounding import listed_placing_observation
    from industry_research import annotate_fact, extract_industry_source_facts, risk_fact_applicable
    from industry_evidence import attach_provenance

    quote = ("The Placing Price is HK$268.00 per Placing Share which represents: "
             "(i) a discount of approximately 9.89% to the closing price of HK$297.40 per Class A Share "
             "as quoted on the Hong Kong Stock Exchange on the Last Trading Day")
    url = 'https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0710/2026071000027.pdf#page=5'
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'geography': '中国大陆', 'capital_market': 'summary'}
    source = SimpleNamespace(title='MiniMax 港交所配售条款公告第5页', url=url, content=quote, source_type='web',
                             credibility_score=85, source_metadata={'module': '投融资与资本市场',
                                 'company_name': 'MiniMax', 'published_date': '2026-07-10',
                                 'evidence_scope': 'representative_company'})
    extracted = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    fact, = attach_provenance(extracted, [source])
    fact = attach_contract(fact, scope, quote)

    assert fact['numeric_validation']['passed']
    assert fact['numeric_context']['value'] == '9.89'
    assert '最后交易日' in fact['numeric_context']['definition']
    assert chapter_admitted(fact, 14) and not chapter_admitted(fact, 9)
    assert not risk_fact_applicable(fact, '资本热度与估值风险')
    assert not listed_placing_observation(quote.replace('closing price', 'IPO offer price'), url)
    assert not listed_placing_observation(quote, url.replace('#page=5', '#page=4'))


def test_hkex_named_close_does_not_bind_bid_or_another_issuer_to_a_security():
    from industry_evidence import attach_provenance
    from industry_fact_contracts import attach_contract, chapter_admitted
    from industry_grounding import HKEX_SESSION_FOR_AGENT_SAMPLES, listed_agent_price_observation
    from industry_research import annotate_fact, extract_industry_source_facts, risk_fact_applicable

    url = next(iter(HKEX_SESSION_FOR_AGENT_SAMPLES))
    quote = ('港交所主板证券日报表 | 2026年10月27日 | 1384 滴普科技 收市价 11.28港元'
             ' | 2718 明略科技 收市价 29.24港元 | 2706 海致科技 收市价 31.20港元')
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'geography': '中国大陆', 'capital_market': 'summary'}
    source = SimpleNamespace(title='港交所主板证券日报表 2026年10月27日', url=url, content=quote, source_type='web',
                             credibility_score=85, source_metadata={'module': '投融资与资本市场',
                                 'published_date': '2026-10-27', 'evidence_scope': 'representative_company'})
    candidates = [annotate_fact(fact, scope) for fact in extract_industry_source_facts([source], scope)]
    facts = [attach_contract(fact, scope, quote) for fact in attach_provenance(candidates, [source])]
    assert all(f['numeric_validation']['passed'] and chapter_admitted(f, 14) for f in facts)
    assert {f['numeric_context']['security_code']: f['numeric_context']['value'] for f in facts} == {
        '1384': '11.28', '2718': '29.24', '2706': '31.20'}
    assert not any(risk_fact_applicable(f, '资本热度与估值风险') for f in facts)
    assert not listed_agent_price_observation(quote.replace('海致科技 收市价', '海致科技 收市卖价'), url)
    assert not listed_agent_price_observation(quote.replace('1384 滴普科技', '1384 明略科技'), url)
    assert not listed_agent_price_observation(quote.replace('10月27日', '10月28日'), url)


def test_fixed_list_risk_uses_derived_share_price_evidence_within_its_scope():
    from industry_evidence import attach_provenance
    from industry_fact_contracts import attach_contract, chapter_admitted
    from industry_grounding import HKEX_18C_FIXED_COHORT_SESSIONS
    from industry_research import annotate_fact, extract_industry_source_facts, normalize_risk

    url = next(url for url, day in HKEX_18C_FIXED_COHORT_SESSIONS.items() if '11月30日' in day)
    quote = ('本报告复算 | 截至2026年三月底在香港联交所按第18C章上市的公司'
             ' | 观察日 2026年11月30日 | 低于拆股调整后发行价的公司 11家'
             ' | 相对拆股调整后发行价的收市价变动中位数 -18.90%')
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'geography': '中国大陆', 'capital_market': 'summary'}
    source = SimpleNamespace(title='2026年11月30日 港交所资料发行价对照（复算）', url=url, content=quote,
                             source_type='web', credibility_score=85, source_metadata={
                                 'module': '投融资与资本市场', 'published_date': '2026-11-30',
                                 'evidence_scope': 'capital_market'})
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    cards = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    assert len(cards) == 2
    assert all(chapter_admitted(f, 14) and not chapter_admitted(f, 9) for f in cards)
    assert all(f['numeric_context']['value_nature'] == 'derived' and '本报告按港交所名册、发行公告和日报复算' in
               f['fact_contract']['statement'] for f in cards)
    reason = ('港交所3月底第18C章上市公司名单中，2026年11月30日有11家收市低于拆股调整后发行价，'
              '相对该发行价的收市价变动中位数为-18.90%，该上市路径面临价格波动压力。')
    dimension = '资本热度与估值风险'
    base = {'name': dimension, 'score': 55, 'reason': reason, 'evidence_ids': [f['evidence_id'] for f in cards]}
    def checked(**updates):
        payload = normalize_risk({'dimensions': [{**base, **updates}]}, cards, scope)
        return next(row for row in payload['dimensions'] if row['name'] == dimension)
    assert checked()['score'] == 55
    assert checked(score=80)['unknown_cause'] == 'listing_performance_severity_unsubstantiated'
    assert checked(reason=reason.replace('该上市路径', '智能体行业总体'))['unknown_cause'] == 'listing_performance_scope_overstated'


def test_weekly_listing_pressure_preserves_the_sampled_closing_dates():
    from industry_evidence import attach_provenance
    from industry_fact_contracts import attach_contract, chapter_admitted
    from industry_grounding import (HKEX_18C_FIXED_COHORT_SESSIONS, HKEX_18C_FRIDAY_SERIES_SOURCE,
                                    hkex_fixed_cohort_price_summary)
    from industry_research import annotate_fact, extract_industry_source_facts, normalize_risk

    quote = ('本报告复算 | 截至2026年三月底在香港联交所按第18C章上市的公司'
             ' | 2026年10月30日至12月4日 | 六个周五均低于拆股调整后发行价的公司 8家')
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'geography': '中国大陆', 'capital_market': 'summary'}
    source = SimpleNamespace(
        title='第18C章固定名单六个周五收市对照', url=HKEX_18C_FRIDAY_SERIES_SOURCE, content=quote,
        source_type='web', credibility_score=85, source_metadata={
            'module': '投融资与资本市场', 'published_date': '2026-12-04', 'evidence_scope': 'capital_market'})
    assert not hkex_fixed_cohort_price_summary(quote.replace('8家', '15家'), source.url)
    assert not hkex_fixed_cohort_price_summary(quote.replace('六个周五', '每天'), source.url)
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    card, = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    assert card['numeric_context']['value_nature'] == 'derived'
    assert chapter_admitted(card, 14) and not chapter_admitted(card, 9)
    dimension = '资本热度与估值风险'
    reason = ('港交所3月底第18C章上市公司名单中，2026年10月30日至12月4日，有8家公司'
              '在六个周五的收市价均低于拆股调整后发行价，这一上市路径反复出现发行价下方的价格压力。')

    def checked(text, score=55):
        payload = normalize_risk({'dimensions': [{
            'name': dimension, 'score': score, 'reason': text, 'evidence_ids': [card['evidence_id']]}]}, [card], scope)
        return next(row for row in payload['dimensions'] if row['name'] == dimension)

    assert checked(reason)['score'] == 55
    assert checked(reason, 75)['unknown_cause'] == 'listing_performance_severity_unsubstantiated'
    assert checked(reason.replace('六个周五', '每个交易日'))['unknown_cause'] == 'listing_performance_scope_overstated'
    assert checked(reason.replace('拆股调整后', ''))['unknown_cause'] == 'listing_performance_scope_overstated'

    from industry_grounding import HKEX_18C_FIXED_COHORT_SESSIONS

    day_quote = ('本报告复算 | 截至2026年三月底在香港联交所按第18C章上市的公司'
                 ' | 观察日 2026年12月4日 | 低于拆股调整后发行价的公司 11家'
                 ' | 相对拆股调整后发行价的收市价变动中位数 -15.70%')
    day_url = next(url for url, day in HKEX_18C_FIXED_COHORT_SESSIONS.items() if day == '2026年12月4日')
    day_source = SimpleNamespace(**{**vars(source), 'url': day_url, 'content': day_quote})
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([day_source], scope)]
    daily_count = next(f for f in attach_provenance(extracted, [day_source]) if f['numeric_context']['unit'] == '家')
    count = attach_contract(daily_count, scope, day_quote)
    both = {'name': dimension, 'score': 55, 'evidence_ids': [card['evidence_id'], count['evidence_id']]}
    separate = reason + '2026年12月4日收市价低于该发行价的公司有11家。'
    compared = [card, count]
    accepted = normalize_risk({'dimensions': [{**both, 'reason': separate}]}, compared, scope)
    bogus_trend = separate.replace('公司有11家', '公司增至11家')
    rejected = normalize_risk({'dimensions': [{**both, 'reason': bogus_trend}]}, compared, scope)
    assert next(row for row in accepted['dimensions'] if row['name'] == dimension)['score'] == 55
    assert next(row for row in rejected['dimensions'] if row['name'] == dimension)['unknown_cause'] == (
        'listing_performance_scope_overstated')


def test_summary_uses_checked_prefix_without_repeating_synthesis_detail():
    from industry_briefing import refresh_conclusion_summary

    short = '样本中已出现实际付费客户。'
    detail = short + '样本未披露收费规模和续费。'
    claim = {'question': '竞争与商业化判断', 'text': detail, 'conclusion': short, 'chapter': 14,
             'validation_status': 'rule_checked', 'evidence_ids': ['E-000000000001'],
             'support_review': {'status': 'supported', 'answer_quality': 'answered'}}
    alternate = {'text': '接口适配影响跨厂商部署。', 'evidence_ids': ['E-000000000002']}
    report = f'## 1. 摘要\n\n旧稿。\n\n## 14. 综合评估\n\n{detail}'
    rendered = refresh_conclusion_summary(report, [claim, alternate], detailed_conclusions=[claim])
    summary, body = rendered.split('## 14. 综合评估')
    assert short in summary and alternate['text'] in summary
    assert detail not in summary and detail in body

    full_only = {**claim, 'conclusion': detail}
    only_in_detail = refresh_conclusion_summary(report, [full_only], detailed_conclusions=[full_only])
    summary, body = only_in_detail.split('## 14. 综合评估')
    assert detail not in summary and detail in body
    assert '见第14章' in summary


def test_market_stage_comparison_requires_observations_from_one_survey():
    from industry_analysis import market_constraints_answer

    names = ('初步测试或项目试点占比', '已部署在生产环境正式使用占比', '公司各业务线全面应用占比')
    cards = {f'E-{index + 1:012d}': {
        'evidence_id': f'E-{index + 1:012d}', 'source_url': 'https://example.com/survey',
        'numeric_validation': {'passed': True},
        'numeric_context': {'metric': name, 'value': value, 'unit': '%', 'period': '本次调查',
                            'definition': 'IDC受联想委托的国内政企决策者调查', 'cio_deployment_survey': True}
    } for index, (name, value) in enumerate(zip(names, ('20', '48', '24')))}
    question = {'question': '增长驱动与商业化阶段', 'id': 'q4-stages', 'direct_refs': list(cards)}
    packet = {'_facts': cards, '_refs': {eid: eid for eid in cards}}
    result = market_constraints_answer(question, packet)
    assert result['refs'] == list(cards)
    assert all(value in result['conclusion'] for value in ('20%', '48%', '24%'))
    assert '付费转化' in result['analysis']
    cards[question['direct_refs'][-1]]['source_url'] = 'https://example.com/another-survey'
    assert market_constraints_answer(question, packet) is None


def test_cash_placing_limit_needs_scope_and_the_official_rule_exception():
    from industry_evidence import attach_provenance
    from industry_fact_contracts import attach_contract, chapter_admitted
    from industry_grounding import HKEX_MAIN_BOARD_CASH_PLACING_RULE, hkex_cash_placing_discount_limit
    from industry_research import annotate_fact, extract_industry_source_facts, normalize_risk, risk_fact_applicable

    quote = (
        '(5) In the case of a placing or open offer of securities for cash consideration, the issuer may not issue '
        'any securities pursuant to a general mandate given under rule 13.36 (2)(b) if the relevant price represents '
        'a discount of 20% or more to the benchmarked price of the securities | unless the issuer can demonstrate '
        'that it is in a serious financial position and that the only way it can be saved is by an urgent rescue '
        'operation which involves the issue of securities at a price representing a discount of 20% or more to '
        'the benchmarked price of the securities or that there are other exceptional circumstances.'
    )
    scope = {**SCOPE, 'industry_name': 'AI智能体', 'geography': '中国大陆', 'capital_market': 'summary'}
    source = SimpleNamespace(title='港交所主板上市规则13.36(5)：一般授权现金发行及例外',
        url=HKEX_MAIN_BOARD_CASH_PLACING_RULE, content=quote, source_type='web', credibility_score=85,
        source_metadata={'module': '投融资与资本市场', 'evidence_scope': 'capital_market', 'publisher': '香港交易所'})
    assert not hkex_cash_placing_discount_limit(quote.split('|')[0], source.url)
    assert not hkex_cash_placing_discount_limit(quote, 'https://example.com/rule')
    extracted = [annotate_fact(f, scope) for f in extract_industry_source_facts([source], scope)]
    card, = [attach_contract(f, scope, quote) for f in attach_provenance(extracted, [source])]
    dimension = '资本热度与估值风险'
    assert risk_fact_applicable(card, dimension) and chapter_admitted(card, 14) and not chapter_admitted(card, 9)
    reason = '港交所主板一般性授权下，现金配售较规则基准折让达20%或以上原则上不得发行，严重财务困难下唯一可行的紧急救助等特殊情况可例外。'

    def checked(text, score):
        rows = normalize_risk({'dimensions': [{'name': dimension, 'score': score, 'reason': text,
            'evidence_ids': [card['evidence_id']]}]}, [card], scope)['dimensions']
        return next(row for row in rows if row['name'] == dimension)

    assert checked(reason, 50)['score'] == 50
    assert checked(reason, 80)['unknown_cause'] == 'listing_performance_severity_unsubstantiated'
    assert checked(reason.replace('严重财务困难下唯一可行的紧急救助等特殊情况可例外', '全部融资受到影响'), 50)[
        'unknown_cause'] == 'listing_performance_scope_overstated'


def test_editorial_acceptance_binds_review_and_preserves_disclosed_limits():
    from hashlib import sha256
    from types import SimpleNamespace

    from industry_editorial_acceptance import VERSION, chapter_hashes, evidence_hash, finalize_editorial_delivery

    report = '\n\n'.join(f'## {i}. 章节\n\n第{i}章核查内容。' for i in range(1, 17))
    risk = '{"dimensions":[]}'
    facts = {'facts': [{'evidence_id': 'E-000000000001'}]}
    question = {'question': '各环节价值分配及毛利率', 'evidence_ids': ['E-000000000001']}
    notices = [{'review_type': 'statement_synthesis_review', 'chapter': 2, 'content_coverage': [question]}]
    project = SimpleNamespace(industry_evidence_payload=facts, industry_report_degradations=notices)
    calls = []

    def prepare(project, _draft, _risk):
        notes = project.industry_report_degradations
        calls.append(notes)
        reasons = [{'chapter': 2, 'code': 'chapter_analysis_pending_review'}] if notes == notices else []
        return report, {
            'delivery_status': 'review_draft' if reasons else 'final_candidate',
            'delivery_review_reasons': reasons, 'template_validation': {'structure_passed': True},
            'quality_issues': [],
        }

    receipt = {'version': VERSION, 'reviewed_by': '局部验收测试', 'reviewed_at': '2026-12-15T11:00:00Z',
               'review_report_sha256': sha256(report.encode()).hexdigest(), 'evidence_sha256': evidence_hash(facts),
               'risk_sha256': sha256(risk.encode()).hexdigest(), 'reviewed_word_sha256': 'a' * 64,
               'chapters': {n: {'sha256': h, 'decision': 'accepted', 'evidence': '核对当前章节和原文'}
                            for n, h in chapter_hashes(report).items()}}
    receipt['chapters']['2']['research_limits'] = {question['question']: '范围可比的分层毛利率待核。'}
    result, metadata = finalize_editorial_delivery(SimpleNamespace(_prepare_industry_delivery=prepare), project,
                                                  report, risk, receipt)
    assert result == report and metadata['delivery_status'] == 'final_candidate'
    assert calls[-1][0]['review_type'] == 'accepted_research_limits'
    assert calls[-1][0]['content_coverage'][0]['accepted_scope_limit'] == '范围可比的分层毛利率待核。'
    assert project.industry_report_degradations is notices

    from industry_delivery import tasks_section
    followups = [{'key': f'other:{i}', 'topic': f'动作 {i}', 'priority': '最高'} for i in range(6)]
    limits = [
        {'key': 'accepted-limit:2:margin', 'topic': '第2章 分环节毛利率', 'reason': '缺少同口径毛利率。'},
        {'key': 'accepted-limit:8:funding', 'topic': '第8章 融资分布', 'reason': '缺少完整交易总体。'},
    ]
    section = tasks_section(followups + limits)
    assert all(section.count(limit['reason']) == 1 for limit in limits)
    assert section.count('最高') == 6


    rejected = {'delivery_review_reasons': [{'chapter': 14, 'code': 'risk_assessment_incomplete'}],
                'template_validation': {'structure_passed': True}}
    blocked = SimpleNamespace(_prepare_industry_delivery=lambda *args: (report, rejected))
    with pytest.raises(ValueError, match='无法豁免'):
        finalize_editorial_delivery(blocked, project, report, risk, receipt)
    with pytest.raises(ValueError, match='已变化'):
        finalize_editorial_delivery(blocked, project, report, risk + ' ', receipt)



def test_archived_industry_authority_counts_original_documents_once():
    from types import SimpleNamespace
    from research_workflow import ResearchWorkflow

    module = '政策与监管'
    original = 'https://www.cac.gov.cn/2026-04/10/original.htm'

    def source(url, content='部门公布行业政策及适用范围。', **metadata):
        return SimpleNamespace(
            title='行业政策', url=url, source_type='web', content=content, summary='仅供检索的摘要',
            credibility_score=75, source_metadata={'module': module, **metadata},
        )

    project = SimpleNamespace(target_type='industry', sources=[
        source(original),
        source(original + '?utm_source=copy#section'),
        source('https://www.cac.gov.cn/2026-04/10/summary.htm', '', content_kind='summary_only'),
        source('https://www.cac.gov.cn.example.com/copy.htm'),
        source('https://www.cac.gov.cn/2026-04/10/reprint.htm', '转载其他机构资料。'),
    ])
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    workflow._active_industry_sources = lambda candidate: candidate.sources
    quality = workflow.evaluate_source_quality(project, {})
    assert quality['authoritative_counts'] == {module: 1}
    assert [row['grade'] for row in quality['sources']] == ['A', 'A', 'C', 'C', 'B']
    assert workflow._source_grade(project.sources[0]) == 'C'



def test_industry_reexport_keeps_verified_selection_and_current_editorial_receipt(monkeypatch):
    from hashlib import sha256
    from types import SimpleNamespace

    from industry_editorial_acceptance import VERSION, evidence_hash, set_editorial_wording
    from research_workflow import ResearchWorkflow

    report = '关键不确定性：当前判断的证据支持、统计口径与成立条件仍需人工确认。\n\n## 2. 概述\n引用 [E-SECOND]。'
    accepted = set_editorial_wording(report, accepted=True)
    first, second = {'evidence_id': 'E-FIRST'}, {'evidence_id': 'E-SECOND'}
    payload = {'facts': [first, second]}
    risk = '{}'
    receipt = {'version': VERSION, 'reviewed_by': 'test', 'reviewed_at': '2026-12-15',
               'evidence_sha256': evidence_hash(payload), 'risk_sha256': sha256(risk.encode()).hexdigest()}
    metadata = {'editorial_acceptance': receipt, 'delivery_status': 'final_candidate',
                'reasoning_report_sha256': sha256(accepted.encode()).hexdigest(),
                'industry_evidence_diagnostic': {'chapter_evidence_ids': {'2': ['E-SECOND', 'E-FIRST']}}}
    artifact = SimpleNamespace(content=accepted, artifact_metadata=metadata)
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    workflow._report_agents = {}
    project = SimpleNamespace(target_type='industry', industry_evidence_payload=payload)

    monkeypatch.setattr(workflow, '_prepend_industry_scope_card', lambda project, report: report)

    def prepare(project, text, risk_json, emit=None):
        pending = bool(project.industry_report_degradations)
        return set_editorial_wording(text, accepted=False), {
            'delivery_status': 'review_draft' if pending else 'final_candidate', 'quality_issues': [],
            'delivery_review_reasons': project.industry_report_degradations,
        }

    monkeypatch.setattr(workflow, '_prepare_industry_delivery', prepare)
    body, diagnostic = workflow._prepare_industry_reexport(project, artifact, risk)
    assert body == accepted and diagnostic['editorial_acceptance'] == receipt
    assert project.industry_section_packages == {2: {'facts': [second, first]}}
    body, diagnostic = workflow._prepare_industry_reexport(project, artifact, '{"updated":true}')
    assert body == report and diagnostic['delivery_status'] == 'review_draft'
    assert 'editorial_acceptance' not in diagnostic
