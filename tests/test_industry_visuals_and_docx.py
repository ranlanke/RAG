import base64
import hashlib
from io import BytesIO
import json
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image
import pytest

import industry_chart_renderer as charts
import industry_rolling_engine as rolling
import industry_visuals as visuals
from docx_exporter import markdown_to_docx_bytes
from industry_analysis import market_table, statement_lineage_present
from industry_briefing import _judgment_visible
from industry_fact_contracts import VERSION, attach_contract, chapter_admitted, has_internal_prompt_leakage
from report_agents.industry_report_agent import IndustryReportAgent


SCOPE = {'industry_name': '工业机器人', 'segments': ['工业机器人'], 'geography': '中国大陆',
         'as_of_date': '2026-12-04', 'capital_market': 'none'}
BODY = ('## 4. 市场规模与增长预测\n\n### 研究分析\n\n工业机器人仍有多种应用路径。\n\n'
        '### 关键依据\n\n依据正文。\n\n### 材料覆盖与研究缺口\n\n保留核验事项。')
CHARTS = [
    (charts.render_market_trend_chart, {'title': '市场规模趋势', 'subtitle': '中国企业级市场，亿元',
        'points': [{'year': '2023', 'value': 50}, {'year': '2024', 'value': 60},
                   {'year': '2027', 'value': 80, 'is_forecast': True}]}),
    (charts.render_industry_chain_diagram, {'title': '产业链', 'stages': [
        {'label': '上游', 'detail': '控制器和传感器'}, {'label': '中游', 'detail': '本体制造'},
        {'label': '下游', 'detail': '智能制造' * 35}]}),
    (charts.render_timeline_diagram, {'title': '行业里程碑', 'events': [
        {'date': '2025年12月', 'event': '推出新产品'}, {'date': '2023年2月', 'event': '行业标准发布'},
        {'date': '2024年5月', 'event': '工厂投产'}]}),
    (charts.render_horizontal_bar_chart, {'title': '竞争格局', 'bars': [
        {'label': '头部厂商', 'value': 22, 'display': '22%'}, {'label': '第二厂商', 'value': 17}]}),
]


def test_lines_wrap_mixed_visual_width_without_splitting_model_numbers():
    tokens = ('OpenClaw', 'TC260-PG-2026NA', 'Qwen3.7-Max', 'Agentic')
    for token in tokens:
        line1, line2 = charts._lines('模型说明文字' + token, 9, 3)
        assert line1 == '模型说明文字' and line2 == token
        assert all(sum(.55 if ch.isascii() else 1 for ch in line) <= 9 for line in (line1, line2))
    limited = charts._lines('OpenClaw 中文说明很长', 6, 1)
    assert limited == ['OpenClaw…']
    assert charts._lines('编号 [E-123456] 中文', 6, 4) == ['编号', '[E-123456]', '中文']


def test_competition_landscape_expands_card_for_all_company_names(monkeypatch):
    original = charts._render
    names = [f'头部企业代表样本{i}' for i in range(18)]
    observed = []

    def capture(canvas, vega=None):
        labels = [shape for shape in canvas.shapes if shape[0] == 'text' and shape[1] == 354]
        assert len(labels) > 2 and ''.join(shape[3] for shape in labels) == '、'.join(names)
        card = next(shape for shape in canvas.shapes if shape[0] == 'rect')
        assert all(shape[2] + shape[4] < card[2] + card[4] for shape in labels)
        observed.extend(labels)
        return original(canvas, vega)

    monkeypatch.setattr(charts, '_render', capture)
    png = charts.render_competition_landscape(dict(title='竞争梯队', groups=[dict(role='头部厂商', companies=names)]))
    assert observed
    assert_png(png)


def assert_png(data):
    assert data and data.startswith(b'\x89PNG\r\n\x1a\n')
    with Image.open(BytesIO(data)) as image:
        assert image.width > 0 and image.height > 0
        image.verify()


@pytest.mark.parametrize(('render', 'spec'), CHARTS)
def test_chinese_chart_png(render, spec):
    assert_png(render(spec))
    assert render({}) is None


@pytest.mark.parametrize(('render', 'spec'), CHARTS)
def test_chinese_chart_pillow_fallback(monkeypatch, render, spec):
    import sys

    def unavailable(*args):
        raise ImportError('matplotlib unavailable')

    monkeypatch.setitem(sys.modules, 'vl_convert', None)
    monkeypatch.setattr(charts._Canvas, 'matplotlib', unavailable)
    assert_png(render(spec))


def market_fact(year, pos, *, geography='中国大陆', layer='企业级', unit='亿元', forecast=False, source_url='https://example.org/industry/report'):
    value = str(50 + pos)
    metric = '市场规模'
    definition = f'{year}年{geography}{layer}工业机器人{metric}'
    verb = '预计达到' if forecast else '为'
    quote = f'{definition}{verb}{value}{unit}。'
    eid = f'E-{pos:012X}'
    item = {'evidence_id': eid, 'fact': quote, 'evidence_quote': quote, 'source_title': definition,
            'source_url': source_url, 'industry_name': SCOPE['industry_name'],
            'scope_match': 'in_scope', 'evidence_scope': 'industry_level', 'module': '市场规模与增长',
            'provenance': {'locator': {'status': 'verified', 'quote': quote, 'start': 0, 'end': len(quote),
                                       'body_sha256': hashlib.sha256(quote.encode()).hexdigest()}},
            'numeric_context': {'metric': metric, 'definition': definition, 'value': value,
                                'unit': unit, 'geography': geography, 'period': str(year), 'is_forecast': forecast},
            'numeric_validation': {'passed': True}}
    return attach_contract(item, SCOPE, quote)


def sample_fact(index, text, pos=1, **contract):
    task = {2: 'chain', 3: 'policy', 4: 'market', 5: 'event', 6: 'competition', 7: 'technology',
            8: 'capital', 9: 'capital', 10: 'business', 11: 'forecast', 12: 'company', 13: 'risk'}[index]
    return {'evidence_id': f'E-{pos:012X}', 'evidence_quote': text,
            'fact_contract': {'statement': text, 'report_admitted': True, 'tasks': [task],
                              'source_role': 'source_statement', **contract}}


def test_comparable_market_chart_is_idempotent_and_preserves_judgments():
    facts = [market_fact(2023, 1), market_fact(2024, 2), market_fact(2027, 3, forecast=True)]
    assert all(chapter_admitted(f, 4) for f in facts), [f['fact_contract']['issues'] for f in facts]
    package = {'industry_scope': SCOPE, 'facts': facts}
    saved = {}

    def save(name, data):
        saved[name] = data
        return f'projects/1/industry_visuals/{name}.png'

    original_table, _ = market_table(facts)
    body = BODY.replace('依据正文。', original_table)
    result, receipt = visuals.enrich_chapter_visuals(4, body, package, save)
    assert receipt['status'] == 'rendered'
    assert_png(saved['market_trend'])
    assert receipt['visuals'][0]['evidence_ids'] == [f['evidence_id'] for f in facts]
    assert result.index(visuals.MARKER) < result.index('### 关键依据')
    assert all(statement_lineage_present(fact, result, package, 4) for fact in facts)
    assert _judgment_visible({'text': '工业机器人仍有多种应用路径。'}, result)
    assert not has_internal_prompt_leakage(result)
    again, repeated = visuals.enrich_chapter_visuals(4, result, package, save)
    assert again == result and result.count(visuals.MARKER) == 1
    assert repeated['status'] == 'skipped'


@pytest.mark.parametrize('third', [
    None, {'geography': '全球', 'layer': '全口径'}, {'layer': '全口径'}, {'unit': '万亿元'},
    {'invalid': True}, {'duplicate_year': True}, {'source_url': 'https://second-researcher.example/report'},
])
def test_market_gate_cross_scope_unit_or_insufficient_points(monkeypatch, third):
    facts = [market_fact(2023, 1), market_fact(2024, 2)]
    if third is not None:
        options = dict(third)
        invalid = options.pop('invalid', False)
        year = 2024 if options.pop('duplicate_year', False) else 2027
        added = market_fact(year, 3, **options)
        if invalid:
            added['numeric_validation']['passed'] = False
        facts.append(added)
    monkeypatch.setattr(visuals, 'render_market_trend_chart', lambda *args: pytest.fail('混组或不足三年'))
    result, receipt = visuals.enrich_chapter_visuals(4, BODY, {'facts': facts}, lambda *args: None)
    assert receipt['status'] == 'rendered'
    assert receipt['visuals'][0]['reason'] == 'insufficient_comparable_annual_points'
    assert '### 市场规模与口径对照表' in result and '![' not in result
    assert '期间与数值性质' in result and '来源列示值' in result


@pytest.mark.parametrize('index', [2, 3, 5, 6, 7, 10, 11, 13])
def test_sparse_chapters_leave_prose_untouched(index):
    fact = sample_fact(index, '工业机器人用于精密制造。')
    result, receipt = visuals.enrich_chapter_visuals(index, BODY, {'facts': [fact]})
    assert result == BODY
    assert receipt['status'] == 'fallback_to_text'


def test_existing_chain_and_market_tables_are_not_duplicated():
    chain = [sample_fact(2, '工业机器人上游代表企业为甲公司，中游代表企业为乙公司。')]
    chain_body = BODY + '\n\n### 产业分工示意\n\n| 上游 | 中游 | 下游 |\n| --- | --- | --- |\n| 甲 | 乙 | 丙 |'
    market = [market_fact(2023, 1), market_fact(2024, 2)]
    comparison, _ = market_table(market)
    market_body = BODY.replace('依据正文。', comparison)
    for index, original, facts in ((2, chain_body, chain), (4, market_body, market)):
        new, receipt = visuals.enrich_chapter_visuals(index, original, {'facts': facts})
        assert new == original
        assert any(item['reason'] == 'equivalent_table_present' for item in receipt['visuals'])


def test_chain_draws_with_three_identified_layers_and_two_concrete_layers():
    facts = [sample_fact(2, '工业机器人上游供应传感器，中游生产机器人本体，并涉及下游。')]
    result, receipt = visuals.enrich_chapter_visuals(
        2, BODY, {'facts': facts}, lambda name, data: f'{name}.png' if data.startswith(b'\x89PNG') else None)
    assert '![产业链分工图' in result
    assert receipt['visuals'][0]['evidence_ids'] == [facts[0]['evidence_id']]


@pytest.mark.parametrize('same_period', [True, False])
def test_share_bars_require_comparable_periods(same_period):
    facts = []
    for i, (metric, value) in enumerate((('CR3', '32'), ('CR5', '51')), 1):
        period = '2025' if i == 1 or same_period else '2024'
        definition = f'{period}年中国工业机器人{metric}'
        fact = sample_fact(6, f'{definition}为{value}%。', i)
        facts.append({**fact, 'numeric_validation': {'passed': True}, 'numeric_context': {
            'metric': metric, 'period': period, 'value': value, 'unit': '%',
            'geography': '中国', 'definition': definition}})
    assets = []

    def save(name, data):
        assert_png(data)
        assets.append(name)
        return f'{name}.png'

    _, receipt = visuals.enrich_chapter_visuals(6, BODY, {'facts': facts}, save)
    assert assets == (['competition_bar'] if same_period else [])
    assert receipt['status'] == ('rendered' if same_period else 'fallback_to_text')


def test_market_store_error_downgrades_to_table():
    facts = [market_fact(year, i) for i, year in enumerate((2022, 2023, 2024), 1)]

    def save(*args):
        raise OSError('store unavailable')

    body, receipt = visuals.enrich_chapter_visuals(4, BODY, {'facts': facts}, save)
    assert '![' not in body and '### 市场规模与口径对照表' in body
    assert receipt['visuals'][0]['reason'] == 'render_or_asset_save_failed'
    assert receipt['visuals'][1]['status'] == 'rendered'


@pytest.mark.parametrize(('index', 'statements', 'heading'), [
    (2, ['工业机器人上游代表企业为甲公司，中游代表企业为乙公司。'], '产业链环节对照表'),
    (3, ['2024年3月发布《工业机器人质量办法》，要求保存检测记录。',
         '2025年5月印发《工业机器人行动计划》，支持试点。'], '近期核心政策摘录表'),
    (6, ['头部厂商依靠全国渠道覆盖。', '腰部玩家侧重定制交付。'], '玩家分层表'),
    (7, ['端侧部署可降低网络延迟。', '云端侧重吞吐优化。'], '技术路线对照表'),
    (11, ['基准情景以需求平稳为前提。', '乐观情景要求新产线提前投产。'], '情景与触发条件对照表'),
    (13, ['供应链风险来自控制器短缺。', '合规风险来自数据留存要求。'], '风险分类矩阵'),
])
def test_structured_chapter_tables(index, statements, heading):
    facts = [sample_fact(index, text, i) for i, text in enumerate(statements, 1)]
    result, receipt = visuals.enrich_chapter_visuals(index, BODY, {'facts': facts})
    assert f'### {heading}' in result
    assert receipt['status'] == 'rendered'
    assert receipt['visuals'][-1]['evidence_ids'] == [f['evidence_id'] for f in facts]


def test_opportunity_matrix_only_reports_supported_business_signals():
    paid = {**sample_fact(10, '工业机器人平台已有付费客户。', 1), 'source_url': 'https://example.test/report'}
    recognition = {**sample_fact(10, '智能体一体机收入于交付并验收后确认。', 2),
                   'source_url': 'https://www.hkexnews.hk/issuer/report.pdf'}
    opinion = sample_fact(10, '观点认为金融与编程已跑通商业闭环。', 3, source_role='opinion')
    paid_ref = f"[{paid['evidence_id']}]({paid['source_url']})"
    recognition_ref = f"[{recognition['evidence_id']}]({recognition['source_url']})"
    body = (f"### 研究分析\n\n分析段保留。\n\n### 关键依据\n\n"
            f"- 工业机器人平台已有付费客户。 {paid_ref}\n\n"
            f"- 智能体一体机收入于交付并验收后确认。 {recognition_ref}\n\n"
            "### 后续安排\n\n继续核对。")
    result, receipt = visuals.enrich_chapter_visuals(10, body, {'facts': [paid, recognition, opinion]})
    assert '实际付费或回款信号' in result and '收入确认条件' in result
    assert result.count('工业机器人平台已有付费客户。') == 1 and paid_ref in result
    assert result.count('智能体一体机收入于交付并验收后确认。') == 1 and recognition_ref in result
    assert '### 关键依据' not in result and '### 后续安排' in result
    assert receipt['visuals'][-1]['evidence_ids'] == [paid['evidence_id'], recognition['evidence_id']]
    assert '商业闭环' not in result


def test_formal_policy_timeline_uses_dated_primary_documents_only():
    def policy(index, role, date, url):
        return {**sample_fact(3, '主管部门要求核对智能体适用范围。', index, source_role=role),
                'source_url': url, 'source_title': f'智能体管理办法（第{index}号）', 'published_date': date}

    originals = [policy(1, 'policy_primary', '2026-05-08', 'https://www.cac.gov.cn/rule1'),
                 policy(2, 'policy_primary', '2026-07-23', 'https://www.beijing.gov.cn/rule2')]
    commentary = policy(3, 'policy_commentary', '2026-08-05', 'https://example.test/research')
    saved = {}

    def save(name, data):
        saved[name] = data
        return f'projects/1/industry_visuals/{name}.png'

    _, receipt = visuals.enrich_chapter_visuals(3, BODY, {'facts': [*originals, commentary]}, save)
    assert_png(saved['policy_timeline'])
    assert receipt['visuals'][0]['evidence_ids'] == [f['evidence_id'] for f in originals]


def test_timeline_uses_only_admitted_deduplicated_events_and_falls_back(monkeypatch):
    facts = [sample_fact(5, '2025年5月发布《工业机器人标准》。', 1),
             sample_fact(5, '2024年12月首条工业机器人专用产线投产。', 2),
             sample_fact(5, '2026年2月工业机器人开放测试平台。', 3),
             sample_fact(5, '2025年5月公布《工业机器人标准》。', 4),
             sample_fact(5, '2023年5月工业机器人展会举行。', 5, report_admitted=False)]
    received = []

    def fail(spec):
        received.extend(event['date'] for event in spec['events'])
        return None

    monkeypatch.setattr(visuals, 'render_timeline_diagram', fail)
    body, receipt = visuals.enrich_chapter_visuals(5, BODY, {'facts': facts}, lambda *args: None)
    assert received == ['2024年12月', '2025年05月', '2026年02月']
    assert '### 行业里程碑时间轴表' in body
    assert receipt['visuals'][-1]['evidence_ids'] == [facts[i]['evidence_id'] for i in (1, 0, 2)]


def test_capital_scope_and_company_scope_are_respected():
    facts = [sample_fact(8, '甲公司在2025年完成A轮融资。', 1),
             sample_fact(8, '乙公司在2026年获得B轮融资。', 2),
             sample_fact(8, '甲公司简介。发展历程完成A轮融资产品正式发布。', 6),
             sample_fact(8, '丙公司拟在2026年开展B轮融资。', 7),
             sample_fact(8, '丁公司已于2025年在港交所上市。', 8)]
    facts[2]['claim_type'] = 'source_excerpt'
    closed, receipt = visuals.enrich_chapter_visuals(8, BODY, {'facts': facts}, scope=SCOPE)
    assert closed == BODY and receipt['status'] == 'skipped'
    opened, receipt = visuals.enrich_chapter_visuals(8, BODY, {'facts': facts}, scope={'capital_market': 'full'})
    assert '### 融资与估值观察表' in opened and receipt['status'] == 'rendered'
    assert all(fact['evidence_id'] not in opened for fact in facts[2:])
    structured = sample_fact(8, '戊公司在2026年完成B轮融资。', 9)
    reviewed = BODY + '\n甲公司在2025年完成A轮融资。\n'
    opened, receipt = visuals.enrich_chapter_visuals(
        8, reviewed, {'facts': [*facts, structured]}, scope={'capital_market': 'full'})
    assert receipt['status'] == 'rendered' and opened.count('甲公司在2025年完成A轮融资。') == 1
    assert facts[0]['evidence_id'] not in opened
    financing = sample_fact(9, '2025年样本融资总额为100亿元。', 3)
    financing.update(numeric_context={'metric': '融资总额', 'period': '2025', 'unit': '亿元', 'value': '100'},
                     numeric_validation={'passed': True})
    valuation = sample_fact(9, '2026年样本市销率为16倍。', 4)
    valuation.update(numeric_context={'metric': '市销率', 'period': '2026', 'unit': '倍', 'value': '16'},
                     numeric_validation={'passed': True})
    turnover = sample_fact(9, '2026年样本成交额为27亿元。', 5)
    turnover.update(numeric_context={'metric': '成交额', 'period': '2026', 'unit': '亿元', 'value': '27'},
                    numeric_validation={'passed': True})
    secondary, proof = visuals.enrich_chapter_visuals(9, BODY, {'facts': [financing, valuation, turnover]},
                                                        scope={'capital_market': 'full'})
    assert '二级市场估值与交易指标' in secondary
    assert financing['evidence_id'] not in secondary
    assert proof['visuals'][0]['evidence_ids'] == [valuation['evidence_id'], turnover['evidence_id']]
    companies = []
    for i, name in enumerate(('甲公司', '乙公司'), 1):
        fact = sample_fact(12, f'2025年{name}营收为{i}亿元。', i)
        companies.append({**fact, 'numeric_context': {'metric': '营收', 'period': '2025', 'unit': '亿元',
                                                        'geography': '中国大陆', 'definition': '智能体订阅净收入',
                                                        'is_forecast': False, 'value': str(i)},
                          'numeric_validation': {'passed': True}})
    assert visuals.enrich_chapter_visuals(12, BODY, {'facts': companies})[0] == BODY
    names = {'named_companies': ['甲公司', '乙公司']}
    compared, _ = visuals.enrich_chapter_visuals(12, BODY, {'facts': companies}, scope=names)
    assert '### 指定企业指标对照表' in compared

    mismatched = {**companies[1], 'numeric_context': {**companies[1]['numeric_context'], 'definition': '集团总收入'}}
    assert visuals.enrich_chapter_visuals(12, BODY, {'facts': [companies[0], mismatched]}, scope=names)[0] == BODY
    missing_scope = {**companies[1], 'numeric_context': {**companies[1]['numeric_context'], 'definition': ''}}
    assert visuals.enrich_chapter_visuals(12, BODY, {'facts': [companies[0], missing_scope]}, scope=names)[0] == BODY


def test_agent_persists_visual_before_checkpoint_and_restores_it_after_review(monkeypatch):
    checkpoints, assets = {}, {}
    facts = [market_fact(2023, 1), market_fact(2024, 2), market_fact(2027, 3, forecast=True)]
    monkeypatch.setattr('industry_checkpoint.save_chapter', lambda *args: checkpoints.update({args[3]: args[4]}))
    monkeypatch.setattr('industry_research_stages.plan_questions', lambda *args: ({}, {}))
    agent = IndustryReportAgent()
    judgment = '工业机器人仍有多种应用路径。'

    def chapter(index, title):
        return f'## {index}. {title}\n\n### 研究分析\n\n{judgment}\n\n### 关键依据\n\n材料核对。'

    def write_section(project, package, risk, index, title, *args, **kwargs):
        return chapter(index, title)

    def review(project, payload, packages, sections, *args):
        assert visuals.MARKER in checkpoints[4]
        sections[4] = chapter(4, agent.outline[3][0])

    def save(name, data):
        assert_png(data)
        assert name not in assets
        key = f'projects/1/industry_visuals/{name}.png'
        assets[name] = key
        return key

    monkeypatch.setattr(agent, '_write_section', write_section)
    monkeypatch.setattr(agent, '_write_synthesis', lambda *args: None)
    monkeypatch.setattr(agent, '_review_statement_claims', review)
    project = SimpleNamespace(title='工业机器人行业报告', target_type='industry', target_name='工业机器人',
                              industry='工业机器人', industry_scope=SCOPE, industry_visual_save_asset=save)
    payload = {'facts': facts, 'fact_contract_version': VERSION, 'industry_scope': SCOPE}
    report = agent.generate(project, json.dumps(payload), '{}', lambda *args: pytest.fail('验收不调用模型'),
                            lambda value, limit: value[:limit], lambda *args, **kwargs: None)
    assert assets['market_trend'] in report
    receipt = project.industry_visual_receipts[4]
    assert receipt['status'] == 'rendered' and receipt['visuals'][0]['asset_key'] == assets['market_trend']
    assert _judgment_visible({'text': judgment}, project.industry_generated_sections[4])
    assert not has_internal_prompt_leakage(report)


def test_industry_docx_keeps_citations_with_their_rows_on_continued_tables():
    sources = ' '.join(f'[E-{number:020X}]' for number in range(1, 6))
    markdown = ('## 3. 政策环境\n\n| 发布机构 | 政策文件 | 来源 |\n| --- | --- | --- |\n'
                f'| 主管部门 | 实施方案 | {sources} |\n')
    payload = markdown_to_docx_bytes(markdown, document_kind='industry_report')
    with ZipFile(BytesIO(payload)) as doc:
        xml = ET.fromstring(doc.read('word/document.xml'))
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    rows = xml.findall('.//w:tbl/w:tr', ns)
    assert rows[0].find('w:trPr/w:tblHeader', ns) is not None
    assert rows[1].find('w:trPr/w:cantSplit', ns) is not None


def test_industry_docx_keeps_wide_and_tall_images_in_proportion():
    sizes = [(1200, 400), (900, 1100)]
    markdown = ['## 4. 市场规模与增长预测', '', visuals.MARKER]
    for caption, size in zip(('年度宽图', '产业链高图'), sizes):
        stream = BytesIO()
        Image.new('RGB', size, '#F8FAFC').save(stream, 'PNG')
        data = base64.b64encode(stream.getvalue()).decode()
        markdown += ['', f'![{caption}](data:image/png;base64,{data})']
    docx = markdown_to_docx_bytes('\n'.join(markdown), document_kind='industry_report')
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
          'wp': 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
          'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}
    with ZipFile(BytesIO(docx)) as archive:
        doc = ET.fromstring(archive.read('word/document.xml'))
        assert len([name for name in archive.namelist() if name.startswith('word/media/')]) == 2
    assert visuals.MARKER not in ''.join(doc.itertext())
    extents = doc.findall('.//wp:extent', ns)
    transforms = doc.findall('.//a:xfrm/a:ext', ns)
    assert len(extents) == len(transforms) == 2
    for extent, transform, (w, h) in zip(extents, transforms, sizes):
        assert transform.attrib == extent.attrib
        cx, cy = int(extent.attrib['cx']), int(extent.attrib['cy'])
        assert cx <= 5.8 * 914400 and cy <= 6.8 * 914400
        assert abs((cy / cx) / (h / w) - 1) < .01
    paragraphs = doc.findall('./w:body/w:p', ns)
    for i, paragraph in enumerate(paragraphs):
        if paragraph.find('.//wp:extent', ns) is not None:
            assert paragraph.find('w:pPr/w:keepNext', ns) is not None
            caption = paragraphs[i + 1].find('w:pPr/w:pStyle', ns)
            assert caption.get('{' + ns['w'] + '}val') == 'IndustryCaption'


def test_market_comparison_renders_web_headings_without_emoji():
    label = '#### 📈增长趋势☀️：从449亿到千亿级市场'
    assert charts._lines(label, 52, 2) == ['增长趋势：从449亿到千亿级市场']
    assert_png(charts.render_market_scale_comparison({
        'title': '# 📊市场规模多口径对比',
        'subtitle': '## ⚠️各项采用所引来源口径',
        'bars': [{'label': label, 'value': 449, 'display': '449亿元'},
                 {'label': '2027年 · 企业级预测', 'value': 880, 'display': '880亿元'}],
        'sources': '[E-196CC20A7464EDDF8F73]',
    }))


def test_wave4_chain_chart_uses_downstream_samples_without_literal_layer_labels(monkeypatch):
    quotes = [
        '上游星河公司供应算力和云服务。',
        '中游山海公司提供智能体开发平台，推出“扣子”和“云帆”两项应用。',
        '下游包括面向用户的流程自动化应用。',
        '明光公司推出面向零售的SaaS智能体。',
        '远航公司推出政务财税智能体。',
        '星河公司也推出政务智能体。',
        '山海公司也提供财税智能体。',
    ]
    sources = [dict(title=f'产业链披露{i}', url=f'https://example.test/chain/{i}', content=q)
               for i, q in enumerate(quotes)]
    scope = {'industry_name': 'AI智能体', 'segments': ['企业智能体']}
    captured = {}

    def render(spec):
        captured.update(spec)
        return charts.render_industry_chain_diagram(spec)

    monkeypatch.setattr(rolling, 'render_industry_chain_diagram', render)
    result = rolling.run_rolling_chapter(2, store=None, sources=sources, scope=scope, anchors={}, invoke=None)
    asset, = result['assets']
    assert_png(asset['png'])
    middle = next(s for s in captured['stages'] if s['label'] == '中游')
    assert middle['samples'] == ['山海公司']
    downstream = next(s for s in captured['stages'] if s['label'] == '下游')
    assert set(downstream['samples']) == {'明光公司', '远航公司'}
    by_quote = {r['quote']: r['evidence_id'] for r in result['store'].records}
    assert {by_quote[q] for q in quotes[3:5]} <= set(asset['evidence_ids'])
    assert set(asset['evidence_ids']) <= result['context_pack']['evidence_map'].keys()


def test_wave4_policy_timeline_png_uses_only_policy_and_standards_events(monkeypatch):
    quotes = [
        '2025年11月IDC发布《智能体市场份额研究报告》。',
        '2025年12月机构发布《中国AI智能体落地成效白皮书》。',
        '2026年1月Gartner发布《行业技术路线标准与应用指南》。',
        '2026年2月企业发布《政府应用标准化白皮书》。',
        '行业进入规模化阶段，三方面驱动：政策体系成熟化：2026年3月工业和信息化部印发《智能体应用行动方案》，明确试点方向。',
        '2026年4月TC260立项智能体安全评测规范。',
        '2026年5月国家数据局发布《可信数据空间白皮书》。',
    ]
    sources = [dict(title=f'发布原文{i}', url=f'https://example.test/policy/{i}', content=q)
               for i, q in enumerate(quotes)]
    captured = {}

    def render(spec):
        captured.update(spec)
        return charts.render_timeline_diagram(spec)

    monkeypatch.setattr(rolling, 'render_timeline_diagram', render)
    scope = {'industry_name': 'AI智能体', 'segments': ['企业智能体']}
    result = rolling.run_rolling_chapter(3, store=None, sources=sources, scope=scope, anchors={}, invoke=None)
    asset, = result['assets']
    assert_png(asset['png'])
    assert asset['filename'].startswith('policy-timeline-')
    assert [event['date'] for event in captured['events']] == ['2026年03月', '2026年04月', '2026年05月']
    assert captured['events'][0]['event'] == '工业和信息化部印发《智能体应用行动方案》'
    by_quote = {r['quote']: r['evidence_id'] for r in result['store'].records}
    assert asset['evidence_ids'] == [by_quote[q] for q in quotes[4:]]
