import json

from report_agents.company_optional_visuals import add_visuals, add_visuals_with_fallback, visual_evidence


def test_relationship_visual_keeps_disclosed_links_and_excludes_explicit_negatives():
    from report_agents.company_optional_visuals import valid_items
    evidence={'A':{'text':'甲公司不存在关联关系乙公司。甲公司持股丙公司。','evidence_ids':['E-1']}}
    proposed=[{'information_id':'A','values':v} for v in
              [['甲公司','不存在关联关系','乙公司',''],['甲公司','持股','丙公司','']]]
    assert list(valid_items(proposed,'relationship',evidence))==[
        (['甲公司','持股','丙公司',''],['E-1'])]


def test_company_governance_graph_excludes_representatives_of_case_parties():
    from types import SimpleNamespace
    from research_workflow import ResearchWorkflow

    registry=SimpleNamespace(source_metadata={'provider':'qcc_company'}, content='法定代表人：王文京', summary='')
    case=SimpleNamespace(source_metadata={'provider':'qcc_risk','module':'司法裁判'},
                         content='原告：其他公司。法定代表人：李某。',summary='')
    workflow=SimpleNamespace(_is_structured_professional_source=lambda source: True,
                             _structured_source_is_safe=lambda source: True)
    project=SimpleNamespace(target_type='company',target_name='样本公司',title='',sources=[registry,case])
    assert ResearchWorkflow._professional_graph_nodes(workflow,project,'relationship')==[
        ('王文京','法定代表人','qcc_company')]


def test_visual_evidence_prefers_actual_biographies_under_the_section_budget():
    section = '管理层履历与岗位配置'
    def record(i, text):
        return {'information_id': i, 'text': text, 'evidence_ids': ['E-document'],
                'decision': {'status': 'use', 'aspect': section}}
    boilerplate = [record(f'I-{n}', '人员聘任通用规定' * 120) for n in range(12)]
    biography = record('I-biography', '主要工作经历：李某就职于甲公司。曾任董事，现任总经理。')
    pool = visual_evidence(boilerplate + [biography], section, 'table')
    assert next(iter(pool)) == 'I-biography'
    assert pool == visual_evidence([biography] + boilerplate, section, 'table')


def test_optional_visuals_render_valid_items_and_preserve_prose_on_failure():
    section = '任职变动与时间线'
    body = f'## 第7章\n\n### {section}\n\n原有正文。\n'
    facts = ['2025年11月 姚冬就任董事', '2026年3月 董事会换届']
    records = [
        {'information_id': f'I-{n}', 'text': text, 'evidence_ids': [f'E-{n}'],
         'decision': {'status': 'use', 'aspect': section}}
        for n, text in enumerate(facts)
    ]
    items = [
        {'values': ['2026年3月', '董事会换届'], 'information_id': 'I-1'},
        {'values': ['2025年11月', '姚冬就任董事'], 'information_id': 'I-0'},
        {'values': ['2029年', '编造的事件'], 'information_id': 'I-0'},
    ]
    calls = []
    def invoke(role, prompt, trace):
        calls.append(role)
        return json.dumps({'visuals': [{'section': section, 'kind': 'timeline', 'items': items}]})

    rendered = []
    def save_svg(svg):
        rendered.append(svg)
        return 'timeline.svg'

    cache = {}
    result = add_visuals(body, records, invoke, cache, save_svg)
    assert '原有正文。' in result and 'timeline.svg' in result and '[E-0]' in result
    assert '编造的事件' not in rendered[0]
    assert rendered[0].index('2025年11月') < rendered[0].index('2026年3月')
    def failed_storage(svg):
        raise OSError('test')
    assert add_visuals(body, records, invoke, cache, failed_storage) == body
    assert len(calls) == 1


def test_visual_model_permission_switches_but_account_block_stops():
    from report_agents.company_relay_model import RelayHTTPError

    section = '管理层履历与岗位配置'
    body = f'### {section}\n\n原有正文。'
    records = [
        {'information_id': f'I-{n}', 'text': f'{name} 董事', 'evidence_ids': [f'E-{n}'],
         'decision': {'status': 'use', 'aspect': section}}
        for n, name in enumerate(('甲某', '乙某'))
    ]
    calls = []
    def invoke(model, role, prompt, timeout):
        calls.append(model)
        if model == 'qwen-primary':
            raise RelayHTTPError(403)
        if model == 'qwen-balance':
            exc = RelayHTTPError(400)
            exc.company_provider_error_code = 'Arrearage'
            raise exc
        return json.dumps({'visuals': [{'section': section, 'kind': 'table', 'items': [
            {'values': [name, '董事', ''], 'information_id': f'I-{i}'}
            for i, name in enumerate(('甲某', '乙某'))]}]})

    result = add_visuals_with_fallback(body, records,
        ['qwen-primary', 'qwen-ok', 'qwen-unused'], invoke, {}, lambda svg: '')
    assert '| 甲某 | 董事 |' in result and '原有正文。' in result
    assert calls == ['qwen-primary', 'qwen-ok']
    calls.clear()
    assert add_visuals_with_fallback(body, records,
        ['qwen-primary', 'qwen-balance', 'qwen-unused'], invoke, {}, lambda svg: '') == body
    assert calls == ['qwen-primary', 'qwen-balance']


def test_flexible_visuals_choose_columns_bars_and_text_with_section_bound_evidence():
    from report_agents.company_optional_visuals import bar_series

    body = '### 技能培养\n\n培养正文。\n\n### 人员变化\n\n流失正文。\n\n### 文化\n\n文化正文。\n'
    facts = [
        ('技能培养', '新员工参加入职训练32人'),
        ('技能培养', '一线员工参加师带徒18人'),
        ('人员变化', '全公司正式员工自愿流失率2024年为6.22%，2025年为5.62%。'),
        ('文化', '以安全为先'),
    ]
    records = [{'information_id': f'I-{i}', 'text': text, 'evidence_ids': [f'E-{i}'],
                'decision': {'status': 'use', 'aspect': heading}}
               for i, (heading, text) in enumerate(facts)]
    bar = {'section': '人员变化', 'kind': 'bar', 'information_id': 'I-2',
           'label': '全公司正式员工自愿流失率', 'quote': facts[2][1]}
    plans = [{'section': '技能培养', 'kind': 'table', 'columns': ['培养对象', '培训措施', '参加人数'],
              'items': [{'values': ['新员工', '入职训练', '32人'], 'information_id': 'I-0'},
                        {'values': ['一线员工', '师带徒', '18人'], 'information_id': 'I-1'},
                        {'values': ['外部人员', '外部活动', '99人'], 'information_id': 'I-2'}]},
             bar, {'section': '文化', 'kind': 'text'}]
    calls, rendered, cache = [], [], {}

    def invoke(model, role, prompt, timeout):
        calls.append(model)
        packet = json.loads(prompt.split('证据：\n', 1)[1])
        aliases = {f'I-{i}': row['information_id'] for section in packet['sections'] for row in section['facts']
                   for i, (_, text) in enumerate(facts) if row['text'] == text}
        result = []
        for plan in plans:
            if 'items' in plan:
                result.append({**plan, 'items': [{**item, 'information_id': aliases.get(item['information_id'])}
                                                 for item in plan['items']]})
            elif 'information_id' in plan:
                result.append({**plan, 'information_id': aliases.get(plan['information_id'])})
            else:
                result.append(plan)
        return json.dumps({'visuals': result}, ensure_ascii=False)

    def save_svg(svg):
        rendered.append(svg)
        return 'bars.svg'

    result = add_visuals_with_fallback(body, records, ['primary', 'unused'], invoke, cache, save_svg, flexible=True)
    assert calls == ['primary']
    assert '| 培养对象 | 培训措施 | 参加人数 | 资料来源 |' in result
    assert '| 一线员工 | 师带徒 | 18人 | [E-1] |' in result and '外部活动' not in result
    assert '![全公司正式员工自愿流失率](bars.svg)' in result and '[E-2]' in result
    assert '<desc>2024年 6.22%，2025年 5.62%</desc>' in rendered[0]
    assert '### 文化\n\n文化正文。' in result
    evidence = visual_evidence(records, '人员变化', 'flexible')
    assert bar_series({**bar, 'quote': facts[2][1].replace('6.22', '7.11')}, evidence) is None
    assert bar_series({**bar, 'label': '员工自愿流失率', 'quote': facts[2][1][6:]}, evidence) is None
    assert add_visuals_with_fallback(result, records, ['primary'], invoke, cache, save_svg, flexible=True).count(
        '<!-- optional-visual -->') == 2
