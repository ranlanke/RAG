import hashlib
import json
import re
from types import SimpleNamespace

import pytest

from industry_answer_quality import writer_card
from industry_editorial import _review_prompt, _revision_prompt
from industry_evidence import attach_provenance
from industry_fact_contracts import (
    CHAPTER_QUESTIONS,
    VERSION,
    attach_contract,
    build_contract,
    chapter_admitted,
    chapter_coverage,
    has_internal_prompt_leakage,
    plan_prompt,
    sanitize_internal_leakage,
    validate_analyses,
)
from industry_reasoning import review_packet
from industry_research import annotate_fact, extract_industry_source_facts, select_chapter_evidence
from report_agents.industry_report_agent import IndustryReportAgent
from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE


EID = 'E-123456789ABC'
SCOPE = {'industry_name': 'AI智能体', 'segments': ['智能体'], 'geography': '中国大陆',
         'as_of_date': '2026-12-04', 'capital_market': 'none'}


def card(quote, *, prefix='', **fields):
    body = prefix + quote
    fact = {'evidence_id': EID, 'fact': quote, 'evidence_quote': quote,
            'source_title': '中国企业级AI智能体市场', 'source_url': 'https://example.org/report',
            'scope_match': 'in_scope', 'evidence_scope': 'industry_level',
            'industry_name': 'AI智能体', 'module': '市场规模与增长',
            'provenance': {'locator': {'status': 'verified', 'quote': quote, 'start': len(prefix),
                                       'end': len(body), 'body_sha256': hashlib.sha256(body.encode()).hexdigest()}}}
    fact.update(fields)
    return fact, body


def market_card(quote, definition, *, value=' 256 . 8 ', period='2025', prefix=''):
    return card(quote, prefix=prefix, numeric_context={
        'metric': '市 场 规模', 'value': value, 'unit': ' 亿 元 ',
        'definition': definition, 'period': period, 'geography': '中国大陆', 'is_forecast': False,
    }, numeric_validation={'passed': True})


def chain_card():
    fact, body = card('智能体上游由芯片厂商供应算力，中游由软件商集成工具与权限，下游部署客服应用。'
                      '各环节的代表企业按其所提供的产品列示。',
                      evidence_scope='representative_company', module='竞争格局与代表企业',
                      eligible_for_risk_scoring=False, sample_boundary_reason='产业链代表企业样本')
    return attach_contract(fact, SCOPE, body)


def test_pdf_spacing_and_explicit_year_preserve_verified_amount_and_original_quote():
    quote = '2025 年中国企业级 AI 智能体市 场规模达到 256.8 亿 元以上。'
    fact, body = market_card(quote, '2025 年中国企业级 AI 智能体市场规模')
    contract = build_contract(fact, SCOPE, body)
    assert contract['report_admitted'], contract['issues']
    assert (contract['period'], contract['comparator']) == ('2025', '>=')
    checked = attach_contract(fact, SCOPE, body)
    assert checked['numeric_context']['unit'] == '亿元'
    assert '不少于256.8亿元' in checked['fact_contract']['statement']
    assert checked['provenance'] == fact['provenance']
    assert fact['numeric_context']['value'] == ' 256 . 8 '
    fact['numeric_context']['metric'] = '中国企业级 AI 智能体市 场 规模'
    annotated = annotate_fact({**fact, 'cleaning_method': 'llm', 'evidence_quote_verified': True}, SCOPE)
    assert annotated['numeric_validation']['passed'], annotated['numeric_validation']
    assert attach_contract(annotated, SCOPE, body)['fact_contract']['report_admitted']


def test_pdf_spacing_preserves_both_endpoints_in_multi_period_quote():
    quote = '2025 - 2030 年中国企业级 AI 智能体市场规模预计从 256.8 亿 元增长至 598 亿 元。'
    for value, period in [('256.8', '2025'), ('598', '2030')]:
        fact, body = market_card(quote, '2025—2030 年中国企业级AI智能体市场', value=value, period=period)
        contract = build_contract(fact, SCOPE, body)
        assert contract['report_admitted'], contract['issues']
        assert (contract['period'], contract['value_nature']) == (period, 'forecast')


def test_pdf_amounts_survive_extraction_validation_and_chapter_selection():
    quote = '2025 - 2030 年中国企业级 AI 智能体市 场规模预计从 256.8 亿 元增长至 598 亿 元。'
    source = SimpleNamespace(title='中国企业级AI智能体市场', content=quote, source_type='report',
                             source_metadata={'module': '市场规模与增长'}, credibility_score=80,
                             url='https://example.org/pdf')
    extracted = extract_industry_source_facts([source], SCOPE)
    annotated = [annotate_fact(fact, SCOPE) for fact in extracted]
    assert len(annotated) == 2
    assert all(f['numeric_validation']['passed'] for f in annotated), annotated
    located = attach_provenance(annotated, [source])
    admitted = [attach_contract(fact, SCOPE, quote) for fact in located]
    title, questions = INDUSTRY_REPORT_OUTLINE[3]
    package = select_chapter_evidence({'facts': admitted, 'industry_scope': SCOPE}, title, questions)
    selected = package['facts']
    assert {(f['numeric_context']['period'], f['numeric_context']['value']) for f in selected} == {
        ('2025', '256.8'), ('2030', '598'),
    }
    for fact in selected:
        locator = fact['provenance']['locator']
        assert quote[locator['start']:locator['end']] == locator['quote']
        assert '亿 元' in locator['quote']


@pytest.mark.parametrize('extra', ['300 亿 元', '7倍', '五倍', '300', '2026 年', '2025—2026 年'])
def test_definition_rejects_other_quantities_even_if_another_metric_has_that_value(extra):
    quote = '2025 年中国企业级 AI 智能体市场规模达到 256.8 亿 元。另有 300 亿 元的云服务收入。'
    fact, body = market_card(quote, '2025年中国企业级AI智能体市场，另含' + extra)
    contract = build_contract(fact, SCOPE, body)
    assert not contract['report_admitted']
    assert 'definition_has_unauthorized_quantity' in contract['issues']


def test_metric_does_not_match_a_suffix_of_a_larger_number():
    quote = '2025 年中国企业级 AI 智能体市场规模达到 1256.8 亿 元。'
    fact, body = market_card(quote, '2025年企业级AI智能体市场规模')
    assert 'metric_value_pair_missing' in build_contract(fact, SCOPE, body)['issues']


@pytest.mark.parametrize('terms', [
    {'segments': ['智能体']}, {'scope': SCOPE}, {'focus_terms': ['智能体']},
    {'scope': {'industry_name': 'AI智能体', 'segments': ['企业级AI智能体']}},
])
def test_chapter_two_anchors_short_names_and_focus_aliases(terms):
    fact, body = card('智能体是指能够执行任务并按授权调用工具的软件系统。', **terms)
    assert chapter_admitted(attach_contract(fact, source_text=body), 2)


def test_workflow_scope_is_retained_and_catalogue_and_unrelated_background_stay_blocked():
    fact, body = card('智能体是指能够执行任务并按授权调用工具的软件系统。')
    assert chapter_admitted(attach_contract(fact, SCOPE, body), 2)
    for quote in ('本报告从智能体产业链、应用场景及核心瓶颈等维度展开研究。',
                  '制造业产品的主要用途包括仓储搬运与自动分拣。'):
        fact, body = card(quote, module='细分赛道与产业链')
        assert not chapter_admitted(attach_contract(fact, SCOPE, body), 2)


def test_chapter_two_selects_chain_samples_without_widening_to_company_operations():
    title, questions = INDUSTRY_REPORT_OUTLINE[1]
    sample = chain_card()
    assert sample['fact_contract']['report_admitted'], sample['fact_contract']['issues']
    unrelated, body = card('智能体代表企业的经营瓶颈是公司的回款流程依赖人工核对。',
                           evidence_id='E-223456789ABC', evidence_scope='representative_company',
                           module='细分赛道与产业链')
    packet = select_chapter_evidence({'facts': [sample, attach_contract(unrelated, SCOPE, body)],
                                      'industry_scope': SCOPE}, title, questions)
    assert [f['evidence_id'] for f in packet['facts']] == [EID]
    chosen = packet['facts'][0]
    assert chosen['eligible_for_risk_scoring'] is False
    assert chosen['fact_contract']['risk_admitted'] is False
    assert chosen['fact_contract']['sample_boundary'] == '产业链代表企业样本'
    assert '不能外推行业整体' in chosen['fact_contract']['statement']


@pytest.mark.parametrize(('quote', 'question'), [
    ('中国企业级AI智能体采用效率提升与流程自动化双轮驱动。', '增长驱动与商业化阶段'),
    ('中国企业级AI智能体仍处于早期阶段，落地以客服流程试点为主。', '增长驱动与商业化阶段'),
    ('数据授权是企业级AI智能体规模化应用的核心约束。', '情景假设和约束因素'),
    ('中国企业级AI智能体商业化面临客户数据隔离的挑战。', '情景假设和约束因素'),
    ('客户数据限制决定了企业级AI智能体的渗透率上限。', '情景假设和约束因素'),
])
def test_chapter_four_business_synonyms_reach_real_coverage(quote, question):
    assert re.search(dict(CHAPTER_QUESTIONS[4])[question], quote)
    fact, body = card(quote)
    checked = attach_contract(fact, SCOPE, body)
    assert chapter_admitted(checked, 4), checked['fact_contract']['issues']
    coverage = {r['question']: r for r in chapter_coverage({'facts': [checked]}, 4, [EID])}
    assert coverage[question]['evidence_ids'] == [EID]
    assert coverage['规模、期间和统计口径']['evidence_ids'] == []


def test_business_model_is_background_and_does_not_prove_actual_payment_or_profit():
    fact, body = card('企业级AI智能体的变现路径包括按服务调用量计费。', module='商业模式与盈利逻辑')
    checked = attach_contract(fact, SCOPE, body)
    coverage = {r['question']: r for r in chapter_coverage({'facts': [checked]}, 10, [EID])}
    for question in ('实际收费与付费客户', '盈利及收入成本材料'):
        assert coverage[question]['evidence_ids'] == []
        assert coverage[question]['background_evidence_ids'] == [EID]


@pytest.mark.parametrize('text', [
    '所列环节体现了智能体代表企业在供应链中的分工。',
    '智能体权限集成是这家单一企业提供的服务。',
    '这组智能体产品与应用的分工不可外推至行业整体。',
    '材料仅反映这组智能体企业所参与的产业链环节。',
    '对智能体中游工具集成角色的判断属于局部观察。',
])
def test_sample_boundary_equivalents_are_allowed_in_body_and_finding(text):
    analysis = {'question': '产业链主体和分层关系', 'conclusion': text, 'text': text,
                'evidence_ids': [EID]}
    accepted, rejected = validate_analyses([analysis], {'facts': [chain_card()]}, 2, [EID])
    assert not rejected
    assert len(accepted) == 1


def test_sample_boundary_required_even_when_other_field_has_a_caveat():
    boundary = '仅反映所引代表企业的智能体供应链分工。'
    no_boundary = '智能体供应链的主要分工是供给算力、集成工具和部署客服。'
    for conclusion, body in ((boundary, no_boundary), (no_boundary, boundary),
                             (boundary, '智能体行业整体均按上述同一种模式分工。')):
        claim = {'question': '产业链主体和分层关系', 'conclusion': conclusion, 'text': body,
                 'evidence_ids': [EID]}
        accepted, rejected = validate_analyses([claim], {'facts': [chain_card()]}, 2, [EID])
        assert not accepted
        assert 'analysis_sample_boundary_missing' in rejected[0]['issues']


@pytest.mark.parametrize(('field', 'leak'), [('conclusion', 'writing_profile'), ('text', 'local_scope')])
def test_analysis_with_internal_fields_is_rejected(field, leak):
    text = '所引代表企业的智能体供应链分工包括算力供应、工具集成和客服部署。'
    claim = {'question': '产业链主体和分层关系', 'conclusion': text, 'text': text, 'evidence_ids': [EID]}
    claim[field] = '依据' + leak + '要求、' + text
    accepted, rejected = validate_analyses([claim], {'facts': [chain_card()]}, 2, [EID])
    assert not accepted
    assert 'internal_prompt_leakage' in rejected[0]['issues']


def test_final_sanitizer_preserves_markdown_citations_tables_and_url_tokens():
    clean = ('## 市场范围\n\n> 仅反映本轮观察。\n\n'
             '| 指标 | 来源 |\n| --- | --- |\n'
             '| 256.8 亿元 | [E-123456789ABC](https://example.org/(report)/local_scope?q=writing_profile) |\n\n'
             '正常标识 my_focus_terms 和[相对链接](/reports/evidence_ids)保留。')
    dirty = clean.replace('> 仅反映', '> 依据writing_profile要求、按local_scope限定，仅反映')
    dirty = dirty.replace('256.8', '**fact_contract**256.8')
    dirty = dirty.replace('正常标识', '<|im_start|>依据__scope_match__要求、正常标识')
    assert has_internal_prompt_leakage(dirty)
    assert sanitize_internal_leakage(dirty) == clean
    assert not has_internal_prompt_leakage(clean)


def test_writer_and_review_prompts_expose_verified_statistical_scope_and_ban_leakage():
    prefix = '统计范围限定为中国企业级AI智能体市场，消费级产品不计入。\n'
    fact, body = market_card('2025年中国企业级AI智能体市场规模达到256.8亿元。',
                             '2025年中国企业级AI智能体市场', prefix=prefix)
    checked = attach_contract(fact, SCOPE, body)
    checked['policy_context'] = {'body_sha256': checked['provenance']['locator']['body_sha256'],
                                 'spans': [{'start': 0, 'end': len(prefix.rstrip()), 'quote': prefix.rstrip()}]}
    packet = {'chapter': 4, 'version': VERSION, 'questions': [], 'cards': [],
              '_facts': {EID: checked}}
    records = {'D1': (0, {'evidence_ids': [EID]})}
    writer = plan_prompt({'facts': [checked], 'industry_scope': SCOPE}, 4)
    editor = _review_prompt(records, packet)
    revision = _revision_prompt(packet, [])
    for prompt in (writer, editor, revision):
        assert 'source_document_context.spans' in prompt
        assert 'applicability_context' in prompt
        assert '未限定层级' in prompt and '全口径' in prompt
        assert '禁止输出任何 JSON 字段名' in prompt
        assert all(field in prompt for field in ('writing_profile', 'local_scope', 'focus_terms'))
    assert '误判不可比或写错口径' in editor and '均为阻断项' in editor
    data = json.loads(writer.rsplit('\n', 1)[1])['cards'][0]
    assert prefix.strip() in data['applicability_context']
    assert any(prefix.strip() in s['text'] for s in data['source_document_context']['spans'])
    assert data['source_title'] == '中国企业级AI智能体市场'
    assert writer_card('F1', checked)['source_context'] == data['source_document_context']
    support, excluded = review_packet([{'claim_id': 'C-1', 'evidence_ids': [EID]}], [checked])
    assert not excluded
    assert support['cards'][EID]['identity']['source_document_context'] == data['source_document_context']


def test_active_question_writer_gets_scope_and_leakage_rules(monkeypatch):
    monkeypatch.setattr('industry_research_stages.select_evidence', lambda *args: (None, {'status': 'rule_selection'}))
    monkeypatch.setenv('INDUSTRY_EDITORIAL_MAX_CALLS', '0')
    fact, body = market_card('2025年中国企业级AI智能体市场规模达到256.8亿元。', '中国企业级AI智能体市场')
    package = {'facts': [attach_contract(fact, SCOPE, body)], 'industry_scope': SCOPE}
    prompts = []

    def invoke(role, prompt, trace):
        prompts.append((role, prompt))
        data = json.loads(prompt.rsplit('\n', 1)[1])
        return json.dumps({'answers': [{'question_id': row['id'], 'status': 'insufficient',
                                        'reason': '测试只验证送给写作模型的提示词。'}
                                       for row in data['questions']]})

    project = SimpleNamespace(industry_question_jobs_enabled=True, industry_statement_plans={})
    IndustryReportAgent()._write_statement_section(project, package, 4, INDUSTRY_REPORT_OUTLINE[3][0],
                                                   invoke, lambda *args, **kwargs: None, None)
    assert prompts
    for role, prompt in prompts:
        assert role.startswith('行业问题结论 Agent')
        assert 'source_document_context.spans' in prompt and 'applicability_context' in prompt
        assert '未限定层级' in prompt and '禁止输出任何 JSON 字段名' in prompt


def test_generate_sanitizes_before_checkpoint_and_final_return(monkeypatch):
    checkpoints = []
    monkeypatch.setattr('industry_checkpoint.save_chapter',
                        lambda *args: checkpoints.append((args[3], args[4])))
    monkeypatch.setattr('industry_research_stages.plan_questions', lambda *args: ({}, {}))
    monkeypatch.setattr(IndustryReportAgent, '_review_statement_claims', lambda *args: None)

    agent = IndustryReportAgent()

    def write_section(project, package, risk, index, title, *args, **kwargs):
        return f'## {index}. {title}\n\n> 依据writing_profile要求、智能体采用授权工具。'

    monkeypatch.setattr(agent, '_write_section', write_section)
    monkeypatch.setattr(agent, '_write_synthesis', lambda *args: None)
    project = SimpleNamespace(title='AI智能体行业报告', target_type='industry', target_name='AI智能体',
                              industry='AI智能体', industry_scope=SCOPE)
    payload = {'facts': [chain_card()], 'fact_contract_version': VERSION, 'industry_scope': SCOPE}
    report = agent.generate(project, json.dumps(payload), '{}',
                            lambda *args: pytest.fail('此验收不调用模型'), lambda value, limit: value[:limit],
                            lambda *args, **kwargs: None)
    assert checkpoints and any(index == 2 for index, _ in checkpoints)
    assert all('> 智能体采用授权工具。' in section for _, section in checkpoints)
    assert '> 智能体采用授权工具。' in report
    assert not has_internal_prompt_leakage(report)
