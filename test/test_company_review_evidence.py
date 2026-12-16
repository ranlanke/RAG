from copy import deepcopy
import json
import pytest
from report_agents.company_review_evidence import review_evidence, bind_reviewed_sources
from report_agents.company_editorial_context import reader_original_excerpts
from report_agents.company_scoped_review import scoped_paragraph_review, claim_units
from report_agents.company_task_batches import size


def test_delivery_review_preserves_each_claim_before_its_own_citation():
    first, second = 'E-000000000001', 'E-000000000002'
    sources = {
        first: {'url': 'https://example.test/annual', 'title': '年报', 'content': '表内数字',
                'source_metadata': {'document_pages': [{'page': 7, 'text': '营业收入 3,727,098,667 元'}]}},
        second: {'url': 'https://example.test/cash', 'title': '现金流量表', 'content': '表内数字',
                 'source_metadata': {'document_pages': [{'page': 15, 'text': '经营活动现金流量净额 -923,133,735 元'}]}},
    }
    excerpts = reader_original_excerpts(
        f'营业收入3,727,098,667元。见PDF第7页。[{first}]'
        f'经营活动现金流量净额为-923,133,735元。见PDF第15页。[{second}]',
        sources, {},
    )
    assert [(item['evidence_id'], item['page']) for item in excerpts] == [(first, 7), (second, 15)]
    excerpts = reader_original_excerpts(
        f'| 两项指标 | 营业收入3,727,098,667元。见PDF第7页。[{first}]'
        f'经营活动现金流量净额为-923,133,735元。见PDF第15页。[{second}] |',
        sources, {},
    )
    assert [(item['evidence_id'], item['page']) for item in excerpts] == [(first, 7), (second, 15)]
    excerpts = reader_original_excerpts(f'营业收入3,727,098,667元。见PDF第7页。\n[{first}]', sources, {})
    assert [(item['evidence_id'], item['page']) for item in excerpts] == [(first, 7)]


def row(i, text, context='', **extra):
    return {'information_id': i, 'text': text, 'evidence_ids': ['E-' + i],
            'context': {'context_quote': context, 'period': '2024', 'subject_basis': '某公司'},
            'provenance': [{'source_id': i, 'source_title': '年度披露', 'source_url': 'https://example.test/' + i}], **extra}


@pytest.mark.parametrize('company,claim', [('制造公司甲', '获得质量奖'), ('运输公司乙', '客户满意度93%'), ('医药公司丙', '认证被撤销')])
def test_recovery_is_verbatim_locatable_bounded_and_company_independent(company, claim):
    records = [row('I1', '其他事实', '背景。' * 800 + company + claim + '。仅涉及2024年。'),
               row('I2', company + claim + '。')]
    original = deepcopy(records)
    recovered = review_evidence(company + claim, records)
    assert size(recovered) <= 22000 and len(recovered) <= 6
    assert any(claim in r['quote'] for r in recovered)
    lookup = {r['information_id']: r for r in records}
    for item in recovered:
        value = lookup[item['information_id']]
        for key in item['field'].split('.'):
            value = value[key]
        assert value[item['start']:item['end']] == item['quote']
        assert item['context']['period'] == '2024'
    assert records == original


def test_same_topic_contradiction_and_different_source_are_retained():
    rows = [row('I1', '甲公司认证有效。'), row('I2', '甲公司认证已被撤销，不再有效。')]
    recovered = review_evidence('甲公司认证有效。', rows)
    assert {r['information_id'] for r in recovered} == {'I1', 'I2'}


def test_compound_claim_retrieves_each_indicator_instead_of_only_first_topic():
    rows = [row('I' + str(i), '核心技术收入占比99%以上。') for i in range(12)]
    rows += [row('R1', '研发投入强度约35%。'), row('R2', '研发人员占比64%。')]
    recovered = review_evidence('核心技术收入占比99%以上，研发投入强度约35%，研发人员占比64%。', rows)
    assert {'R1', 'R2'} <= {r['information_id'] for r in recovered}


def test_original_page_text_is_recoverable_and_tiny_budget_is_not_exceeded():
    rows = [row('I1', '无关', original='unused')]
    rows[0]['context']['original_page_context'] = {'text': '原页转录：认证已撤销。', 'physical_page': 3}
    assert any(r['field'] == 'context.original_page_context.text' for r in review_evidence('认证撤销', rows))
    assert review_evidence('认证撤销', rows, limit=10) == []


@pytest.mark.parametrize('decision', ['supported', 'contradicted'])
def test_missing_binding_is_resolved_by_model_and_cached_without_repeating_batches(decision):
    rows = [row('I1', '收入增长。'), row('I2', '相关产品信息。'), row('I3', '公司获得质量奖。')]
    finding = {'finding_id': 'F', 'text': '公司获得质量奖。', 'information_ids': ['I1', 'I2']}
    claim = claim_units(finding)[0]; tasks = {}; calls = []
    def invoke(role, prompt):
        calls.append(role)
        data = json.loads(prompt.rsplit('资料：\n', 1)[1])
        check = {'claim_id': claim['claim_id'], 'kind': 'direct_fact', 'reason': '已核验', 'source_ids': [], 'status': 'not_assessed'}
        if role == '公司跨批主张复核':
            assert any(r['information_id'] == 'I3' and '质量奖' in r['quote'] for r in data['recovered_originals'])
            check.update(status=decision, source_ids=['I3'])
            if decision == 'contradicted':
                check.update(issue_kind='wrong_subject', source_meaning='获得者为另一主体')
        return {'checks': [check]}
    result = scoped_paragraph_review(finding, [[rows[0]], [rows[1]]], '任意公司', [], [], invoke, tasks, lambda: None, evidence_rows=rows)
    assert len(calls) == 3 and result['paragraphs'][0]['status'] == ('pass' if decision == 'supported' else 'block')
    assert scoped_paragraph_review(finding, [[rows[0]], [rows[1]]], '任意公司', [], [],
        lambda *a: pytest.fail('paid replay'), tasks, lambda: None, evidence_rows=rows) == result
    bind_reviewed_sources([finding], result)
    assert finding['information_ids'] == ['I1', 'I2', 'I3'] and finding['text'] == '公司获得质量奖。'


@pytest.mark.parametrize('fact_size', [17000, 34000])
def test_recovery_uses_remaining_request_budget_without_clipping_original_facts(monkeypatch, fact_size):
    import report_agents.company_review_evidence as recovery
    rows = [row('I1', 'A' * fact_size), row('I2', 'B' * fact_size)]
    finding = {'finding_id': 'F', 'text': '公司获得质量奖。', 'information_ids': ['I1', 'I2']}
    claim = claim_units(finding)[0]
    monkeypatch.setattr(recovery, 'review_evidence', lambda *a: [
        {'information_id': 'I3', 'quote': '原文' * 2000, 'evidence_ids': ['E-3']} for _ in range(4)])
    def invoke(role, prompt):
        assert size(prompt) <= 54000
        data = json.loads(prompt.rsplit('资料：\n', 1)[1])
        resolved = role == '公司跨批主张复核'
        if resolved:
            assert [r['text'] for r in data['sources']] == ([r['text'] for r in rows] if fact_size == 17000 else [])
            assert 0 < len(data['recovered_originals']) <= 4
            if fact_size == 17000:
                assert len(data['recovered_originals']) < 4
        return {'checks': [{'claim_id': claim['claim_id'], 'kind': 'direct_fact', 'reason': '核验依据',
                            'status': 'supported' if resolved else 'not_assessed',
                            'source_ids': ['I3'] if resolved else []}]}
    result = scoped_paragraph_review(finding, [[rows[0]], [rows[1]]], '任意公司', [], [],
        invoke, {}, lambda: None, evidence_rows=rows + [row('I3', '原文')])
    assert result['paragraphs'][0]['status'] == 'pass'


@pytest.mark.parametrize('final_status', ['supported', 'contradicted', 'not_assessed'])
def test_partial_year_conflict_requires_actual_model_resolution(final_status):
    rows = [row('I1', '2021年用户为5亿。'), row('I2', '2026年用户为7亿。')]
    finding = {'finding_id': 'F', 'text': '2026年用户为7亿。', 'information_ids': ['I1', 'I2']}
    claim = claim_units(finding)[0]; calls = []
    def invoke(role, prompt):
        calls.append(role); data = json.loads(prompt.rsplit('资料：\n', 1)[1])
        if role == '公司跨批主张复核':
            assert any(c['status'] == 'contradicted' for c in data['batch_checks'])
            assert '不同主体、指标口径或年份' in prompt
            status = final_status; sources = ['I1', 'I2']
        else:
            sources = [s['information_id'] for s in data['sources']]
            status = 'contradicted' if sources == ['I1'] else 'supported'
        return {'checks': [{'claim_id': claim['claim_id'], 'kind': 'direct_fact', 'status': status,
            'source_ids': sources, 'reason': '结合期间核验', 'issue_kind': 'wrong_time', 'source_meaning': '2021与2026为不同期间'}]}
    result = scoped_paragraph_review(finding, [[rows[0]], [rows[1]]], '任意公司', [], [],
        invoke, {}, lambda: None, evidence_rows=rows)
    assert calls == ['公司局部证据主张核验'] * 2 + ['公司跨批主张复核']
    assert result['paragraphs'][0]['status'] == ('pass' if final_status == 'supported' else 'block')


def test_oversized_summary_reviews_body_and_located_originals(monkeypatch):
    import report_agents.company_bounded_editorial as bounded
    from test_company_semantic_review import passing
    original_batches = bounded.stable_batches
    def batches(rows, key, packet, *args, **kwargs):
        if packet.__name__ == 'paragraph_prompt':
            raise ValueError('native_task_record_exceeds_input_budget:I1')
        return original_batches(rows, key, packet, *args, **kwargs)
    monkeypatch.setattr(bounded, 'stable_batches', batches)
    rows = [row('I1', '公司获得质量奖。')]
    findings = [{'finding_id': 'F', 'text': '公司获得质量奖。', 'information_ids': ['I1']},
                {'finding_id': 'S', 'text': '公司获得质量奖。', 'information_ids': ['I1'], 'content_role': 'chapter_summary'}]
    def invoke(role, prompt):
        data = json.loads(prompt.rsplit('资料：\n', 1)[1])
        if role == '公司章节原文保留审稿':
            return {'sources': [{'information_id': 'I1', 'status': 'pass', 'paragraph_ids': ['F', 'S'], 'reason': '原文支持'}], 'issues': []}
        if role == '公司局部证据主张核验':
            return {'checks': [{'claim_id': c['claim_id'], 'status': 'supported', 'kind': 'direct_fact', 'source_ids': ['I1'], 'reason': '原文支持'} for c in data['claims']]}
        if role == '公司章节一致性审稿':return {'issues': [], 'advice': []}
        assert role == '公司核心事实逐段审稿'
        assert size(prompt) <= 54000 and data['read_only_context'][0]['paragraph_id'] == 'F'
        assert data['sources'][0]['text'] == rows[0]['text']
        return passing(data)
    result = bounded.bounded_review(rows, findings, '任意公司', invoke, {}, lambda: None)
    assert result['summary_delivery_checks'][0]['contains_evidence_gap'] is False


def test_final_unverified_claim_requests_revision_instead_of_passing_or_looping():
    rows = [row('I1', '仅披露业务收入。')]
    finding = {'finding_id': 'F', 'text': '治理体系达到行业最优水平。', 'information_ids': ['I1']}
    def invoke(role, prompt):
        data = json.loads(prompt.rsplit('资料：\n', 1)[1])
        return {'checks': [{'claim_id': c['claim_id'], 'kind': 'conclusion', 'status': 'not_assessed',
                            'source_ids': [], 'reason': '未能证实该比较性评价'} for c in data['claims']]}
    result = scoped_paragraph_review(finding, [rows], '任意公司', [], [], invoke, {}, lambda: None, evidence_rows=rows)
    assert result['paragraphs'][0]['status'] == 'block'
    assert result['issues'][0]['verification_status'] == 'not_assessed'
    assert result['issues'][0]['source_reference_scope'] == 'reviewed_scope'
    assert '不等于原文不存在' in result['issues'][0]['reason']


def test_bounded_repair_edits_only_requested_paragraphs_and_reuses_paid_results(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_repair
    rows = [row('I1', '公司2024年收入增长。'),row('I2','公司2024年获得质量奖。')]
    import report_agents.company_review_evidence as recovery
    locate=recovery.review_evidence
    monkeypatch.setattr(recovery,'review_evidence',lambda claim,rows,**kw:locate(claim,rows[:1],**kw))
    findings = [{'finding_id': 'F1', 'text': '公司2024年收入增长且业内最优，并获得质量奖。', 'information_ids': ['I1','I2']},
                {'finding_id': 'F2', 'text': '保留其他段落。', 'information_ids': ['I1']}]
    issues = [{'paragraph_ids': ['F1'], 'source_ids': ['I1'], 'source_meaning': '原文仅称收入增长',
               'output_meaning': '业内最优', 'reason': '比较无依据', 'kind': 'unsupported_claim'}]
    tasks = {}; before = deepcopy(findings)
    def invoke(role, prompt):
        assert size(prompt) <= 54000
        data = json.loads(prompt.rsplit('资料：\n', 1)[1])
        assert data['paragraph']['finding_id'] == 'F1'
        assert all(r['information_id']!='I2' for r in data['sources'])
        return {'replacements': [{'paragraph_id': 'F1', 'text': '公司2024年收入增长，并获得质量奖。', 'information_ids': ['I1','I2']}],
                'remove_paragraph_ids': [], 'additions': []}
    result = bounded_repair(rows, findings, issues, '任意公司', {}, invoke, tasks, lambda: None)
    assert len(result['replacements']) == 1 and findings == before
    assert bounded_repair(rows, findings, issues, '任意公司', {},
        lambda *a: pytest.fail('paid replay'), tasks, lambda: None) == result


def test_summary_repair_cites_revised_body_instead_of_removed_body_references():
    from report_agents.company_bounded_editorial import bounded_repair
    rows=[row('OLD','公司收入增长。'),row('NEW','公司收入增长。')]
    findings=[{'finding_id':'F','text':'公司收入增长。','information_ids':['OLD']},
              {'finding_id':'S','text':'公司收入增长，但仍待核。','information_ids':['OLD'],'content_role':'chapter_summary'}]
    issues=[{'paragraph_ids':['F'],'source_ids':['NEW'],'source_meaning':'使用新版正文来源'},
            {'paragraph_ids':['S'],'source_ids':['OLD'],'source_meaning':'小结不列缺口'}]
    def invoke(role,prompt):
        data=json.loads(prompt.rsplit('资料：\n',1)[1]);fid=data['paragraph']['finding_id']
        if fid=='S':assert data['read_only_body'][0]['information_ids']==['NEW']
        return {'replacements':[{'paragraph_id':fid,'text':'公司收入增长。','information_ids':['NEW']}],
                'remove_paragraph_ids':[],'additions':[]}
    result=bounded_repair(rows,findings,issues,'任意公司',{},invoke,{},lambda:None)
    assert result['replacements'][-1]['information_ids']==['NEW']


def test_disputed_amount_recall_keeps_both_accounting_scopes():
    rows=[row('M'+str(i),'母公司现金流量净额7,355,600.96元。') for i in range(15)]
    rows.append(row('GROUP','合并现金流量净额642,693,273.51元。'))
    found=review_evidence('正文经营现金流净额642,693,273.51元，但反证称7,355,600.96元。',rows)
    assert found[0]['information_id']=='GROUP'
    assert any('7,355,600.96' in w['quote'] for w in found)


def test_large_summary_repair_keeps_full_revised_body_without_duplicate_originals():
    from report_agents.company_bounded_editorial import bounded_repair
    rows=[row('I','公司收入100万元。'*500)]
    body='公司收入100万元。'*1400
    findings=[{'finding_id':'F','text':body,'information_ids':['I']},
        {'finding_id':'S','text':'公司收入100万元，但资料待核。','information_ids':['I'],'content_role':'chapter_summary'}]
    issues=[{'paragraph_ids':['S'],'source_ids':['I'],'source_meaning':'小结不列缺口'}]
    def invoke(role,prompt):
        assert size(prompt)<=54000
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        assert data['read_only_body'][0]['text']==body and data['sources']==[]
        return {'replacements':[{'paragraph_id':'S','text':'公司收入100万元。','information_ids':['I']}],
            'remove_paragraph_ids':[],'additions':[]}
    assert bounded_repair(rows,findings,issues,'任意公司',{},invoke,{},lambda:None)['replacements']


def test_oversized_summary_repair_uses_only_bound_body_excerpts():
    from report_agents.company_bounded_editorial import repair_with_bounded_summary

    fact='公司收入100万元。'
    rows=[row('I',fact)]
    findings=[{'finding_id':'F','aspect':'财务','text':fact*4000,'information_ids':['I']},
              {'finding_id':'S','aspect':'本章小结','text':'收入情况还待核。','information_ids':['I'],
               'content_role':'chapter_summary'}]
    issues=[{'paragraph_ids':['S'],'source_ids':['I'],'source_meaning':'已有业绩数据'}]
    calls=[]
    def invoke(role,request):
        calls.append(role)
        data=json.loads(request.rsplit('资料：\n',1)[1])
        assert size(request)<12000 and data['sources']==[]
        assert [(p['text'],p['information_ids']) for p in data['read_only_body']]==[(fact,['I'])]
        return {'replacements':[{'paragraph_id':'S','text':fact,'information_ids':['I']}],
                'remove_paragraph_ids':[],'additions':[]}

    result=repair_with_bounded_summary(rows,findings,issues,'通用企业',{},invoke,{},lambda:None)
    assert result['replacements'][0]['paragraph_id']=='S'
    assert calls==['公司核心事实局部修改']


def test_citation_enrichment_refreshes_summary_but_prose_changes_do_not():
    from report_agents.company_review_evidence import refresh_summary_bindings
    from report_agents.company_chapter_synthesis import body_key
    old=[{'finding_id':'F','aspect':'财务','text':'公司收入100万元。','information_ids':['I1']}]
    current=deepcopy(old)
    current[0]['information_ids'].append('I2')
    current.append({'finding_id':'S','text':'公司收入100万元。','content_role':'chapter_summary',
        'information_ids':['I1'],'summary_of_sha256':body_key(old)})
    refresh_summary_bindings(current,old)
    assert current[-1]['summary_of_sha256']==body_key(current)
    changed=deepcopy(current);changed[0]['text']='公司收入200万元。'
    refresh_summary_bindings(changed,current)
    assert changed[-1]['summary_of_sha256']!=body_key(changed)


def test_cash_and_loss_magnitudes_attach_the_signed_rows_from_the_cited_page():
    from types import SimpleNamespace

    eid='E-ABCDEF123456'
    page=('主要会计数据 2025年 2024年 同比\n'
          '营业收入 9,181,696,358 9,152,729,443 0.32\n'
          '扣除与主营业务无关的业务收入\n'
          '相关收入折算\n'
          '归属于上市公司股东的净利润 -1,389,222,622 -2,061,309,357\n'
          '归属于上市公司股东的扣除非经常性损益的净利润 -1,597,165,530 -2,038,213,700\n'
          '经营活动产生的现金流量净额 812,386,051 -273,649,390\n')
    source=SimpleNamespace(title='样本公司2025年年度报告',url='https://example.com/annual.pdf',
                           content=page,source_metadata={'document_pages':[{'page':8,'text':page}]})
    claim=('2025年营业收入91.82亿元，同比增长0.32%。归母净亏损1,389,222,622元，'
           f'经营活动现金流量净额由上年的净流出273,649,390元转为净流入812,386,051元（完整年报 PDF 第 8 页）。[{eid}]')
    rows=reader_original_excerpts(claim,{eid:source},{})
    assert all(r['page']==8 for r in rows)
    assert any('净利润 -1,389,222,622' in r['quote'] for r in rows)
    assert any('净额 812,386,051 -273,649,390' in r['quote'] for r in rows)
    from report_agents.company_editorial_context import _reader_claim_amounts
    assert _reader_claim_amounts('归母净利润1,389,222,622元')=={'1389222622'}
    assert _reader_claim_amounts('归母净亏损同比减亏15,108万元')=={'15108'}
    assert _reader_claim_amounts('净亏损为人民币123,456元，营业收入123,456元')=={'-123456','123456'}
def test_employee_plan_eligibility_does_not_represent_disposal():
    from report_agents.company_employee_plan import project_employee_plan

    issuer='样本软件股份有限公司'
    title='2023年度员工持股计划第一个锁定期届满的提示性公告'
    first=issuer+title
    results=('本次实际可归属人数为2,242人，可归属股份数量为5,900,268股。'
             '第一个考核期可以归属的股份数量为5,900,268股，占公司当前总股本的0.17%。'
             '第一个锁定期已于2024年10月30日届满，可归属部分由管理委员会择机出售'
             '并分配，或将对应的标的股票过户至持有人。')
    annual_title=issuer+'2024年年度报告'
    note=('本公司出售2023年员工持股计划第一批未解锁部分股票11,470,092股，确认股本溢价28,109,428元；'
          '本公司2023年员工持股计划第一批有部分股票解锁，将以前年度确认的股权激励成本转入股本溢价，金额为46,081,093元。')
    def original(title,day,pages):
        return {'title':title,'url':f'https://static.cninfo.com.cn/finalpage/{day}/source.PDF',
                'content':pages[0]['text'],'source_metadata':{'document_pages':pages}}
    sources=[
        original(title,'2024-10-31',[{'page':1,'text':first},{'page':4,'text':results}]),
        original(annual_title,'2025-03-29',[{'page':1,'text':annual_title},{'page':182,'text':note}]),
    ]
    body=('在员工持股计划的归属执行流程方面，依据内部考核。以2023年度员工持股计划为例，'
          '其第一个锁定期于2024年10月30日届满。经核对，可以归属的股份数量为5,900,268股，'
          '占公司当前总股本的0.17%。这一过程展示了从考核到结果落地（股份归属）的完整闭环流程。')
    result=project_employee_plan(body,4,issuer,sources,'2026-12-03')
    assert '公告确认2,242人可归属5,900,268股' in result
    assert '出售该批未解锁股份11,470,092股' in result
    assert '5,900,268股可归属股份的最终出售、分配或逐户过户状态仍待核对' in result
    assert '完整闭环流程' not in result
    assert project_employee_plan(result,4,issuer,sources,'2026-12-03')==result
    assert project_employee_plan(body,4,issuer,sources,'2024-10-30')==body


def test_cross_chapter_restricted_grant_requires_matching_governance_and_native_source():
    from report_agents.company_employee_plan import project_employee_plan, reference_repeated_restricted_grant
    from report_agents.company_source_review import evidence_id

    target = '样本软件股份有限公司'

    def original(title, day, text, page):
        return {'title': title, 'url': f'https://static.cninfo.com.cn/finalpage/{day}/source.PDF', 'content': title,
                'source_metadata': {'document_pages': [{'page': 1, 'text': title}, {'page': page, 'text': text}]}}

    sources = [
        original(target + '独立董事意见', '2023-06-16',
                 '一致同意公司本次激励计划的授予日为2023年6月15日，并同意向符合授予条件的20名激励对象授予100股限制性股票', 2),
        original(target + '2023年年度报告', '2024-04-18',
                 '于2023年7月21日披露了《公司关于2023年限制性股票激励计划授予结果公告》，'
                 '以12.56元/股的授予价格向符合条件的18名激励对象授予90股限制性股票', 73),
        original(target + '2025年年度报告', '2026-04-18',
                 '第一个解除限售期以2022年“软件业务收入”和“云服务业务收入”之和为基数，'
                 '2023年度“软件业务收入”和“云服务业务收入”之和的增长率不低于20%'
                 '限制性股票第二个解除限售期以2022年“软件业务收入”和“云服务业务收入”之和为基数，'
                 '2024年度“软件业务收入”和“云服务业务收入”之和的增长率不低于30%', 242),
        original(target + '2025年可持续发展报告', '2026-04-18',
                 '同时，公司对下属子公司均实施了股权激励计划或中长期奖励计划，以支持团队发展。'
                 + target + '2025年可持续发展（ESG）报告', 20),
    ]
    indexed = set(map(evidence_id, sources))
    cutoff = '2026-12-03'
    draft = ('此外，公司亦实施了2023年限制性股票激励计划，于2023年6月15日向18位激励对象授予90股，'
             '授予价格12.56元/股，分两期解锁，考核基于“软件业务收入”和“云服务业务收入”之和的增长率。')
    canonical = project_employee_plan(draft, 4, target, sources, cutoff, indexed_ids=indexed)
    assert canonical != draft
    governance = '## 4. 治理\n\n### 内部激励\n\n' + canonical + '\n\n### 后续事项\n'
    workforce = canonical + '公司对下属子公司均实施了股权激励计划或中长期奖励计划。\n\n同时披露分岗位费用。'
    reader, archived = reference_repeated_restricted_grant(workforce, governance, target, sources, cutoff, indexed_ids=indexed)
    assert '两期解除限售条件，见第4章“内部激励”' in reader
    assert f'PDF 第 20 页）。[{evidence_id(sources[-1])}]' in reader
    assert '同时披露分岗位费用。' in reader and canonical not in reader
    assert archived == [workforce.split('\n', 1)[0]]
    assert reference_repeated_restricted_grant(reader, governance, target, sources, cutoff, indexed_ids=indexed) == (reader, [])
    assert reference_repeated_restricted_grant(workforce, governance, target, sources[:-1], cutoff, indexed_ids=indexed) == (workforce, [])
    different = governance.replace('90股','91股')
    assert reference_repeated_restricted_grant(workforce, different, target, sources, cutoff, indexed_ids=indexed) == (workforce, [])
