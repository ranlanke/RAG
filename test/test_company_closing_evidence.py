import json
from types import SimpleNamespace

import pytest

from company_chapters import outline
from report_agents.company_closing_evidence import closing_followups, closing_risk_items, reviewed_risk_items
from report_agents.company_delivery_contract import followup_chapter
from report_agents.company_summary import fallback_company_summary, summary_errors
from report_agents.company_closing_read import prepare_closing_read, closing_judgments, referenced_sources, research_rows


def project():
    facts = {'finding_id':'f6','chapter':6,'evidence_ids':['E-000000000001'],
             'text':'截至问询回复出具日，项目合同违约诉讼仍在审理。实际发行净额为99万元。公司披露验资报告确认资金到位。'}
    pending = {**facts, 'finding_id':'f-pending', 'text':'出现重大事故但未审。'}
    return SimpleNamespace(target_name='甲公司',company_editorial_package={
        'batches':[{'accepted':True,'findings':[facts]},{'accepted':False,'findings':[pending]}],
        'findings':[facts,pending]}, company_question_coverage={
        6:{'questions':[{'id':'Q06-1','review_origin':'model_review','status':'partial',
            'question':'发行与到账如何核实？','missing_fields':['实际发行净额','到账银行回单'],
            'reason':'实际发行净额及回单均未确认。','next_step':'核对实际发行净额和到账回单。'}]}})


def test_closing_keeps_issuer_notice_and_distinct_reviewed_event_without_calls():
    p = project()
    def event(kind, label, text, eid):
        return {'id':kind, 'kind':kind, 'label':label, 'category':'业务与运营风险',
                'evidence_ids':[eid], 'fact_record':{'fact':text, 'evidence_ids':[eid]}}

    p.company_risk_register_package = {'entries':[
        event('issuer_impairment_notice', '信用及资产减值', '归母净利润减少308,677,124元。', 'E-000000000001'),
        event('reviewed_event', '诉讼', '另有一项合同诉讼仍在审理。', 'E-000000000002'),
        event('reviewed_event', '激励', '股权激励对象大规模作废/回购。', 'E-000000000003'),
    ]}

    def unexpected_call(*args):
        raise AssertionError('Existing verified facts do not require a model call')

    result = closing_judgments(p, unexpected_call, {'items':[]}, [])
    risk, = result['findings']
    assert risk['evidence_ids'] == ['E-000000000001', 'E-000000000002']
    assert len(risk['paragraphs']) == 2 and not result['batches'] and not result['errors']


def test_risk_reuses_only_exact_reviewed_receipts():
    p=project()
    def invoke(role,prompt,trace):
        return json.dumps({'items':[
            {'paragraph_id':'f6:1','category':'业务与运营风险','label':'公司作为原告提起合同违约诉讼',
             'quote':'截至问询回复出具日，项目合同违约诉讼仍在审理。','followup':'核对后续裁判和执行原件。'},
            {'paragraph_id':'f-pending:1','category':'业务与运营风险','label':'重大事故',
             'quote':'出现重大事故但未审。','followup':'核对事故认定。'}]},ensure_ascii=False)
    items=reviewed_risk_items(p,invoke)
    assert len(items)==1 and items[0]['evidence_ids']==['E-000000000001']
    assert items[0]['quote'].startswith('截至问询回复出具日')
    assert items[0]['label']=='合同违约诉讼'


def test_risk_review_distinguishes_no_events_from_an_invalid_response():
    p=project()
    for reply,expected_errors in [({'items':[]},[]),({},[['f6:1']])]:
        errors=[]
        assert reviewed_risk_items(p,lambda *args:json.dumps(reply),review_errors=errors)==[]
        assert errors==expected_errors


@pytest.mark.parametrize('edit_risk',[False,True])
def test_final_review_rebuilds_risk_only_when_risk_inputs_change(monkeypatch,edit_risk):
    from report_agents import company_corpus_writer, company_delivery_contract, company_editorial
    from report_agents.company_report_agent import CompanyReportAgent
    from research_workflow import ResearchWorkflow

    p=project()
    p.company_risk_register_package={'diagnostic':{'entries':1}}
    risk={**p.company_editorial_package['findings'][0],'information_ids':[]}
    business={**risk,'finding_id':'business','text':'公司披露报告期主营业务收入为3亿元。'}
    original=[risk,business]
    updated=[{**risk,'text':risk['text'].replace('仍在审理','已作出判决')} if edit_risk else risk,
             business if edit_risk else {**business,'text':business['text'].replace('3亿元','4亿元')}]

    def editorial(findings):
        return {'findings':findings,'batches':[{'accepted':True,'findings':findings}],
                'diagnostic':{'pending_information_ids':[]}}

    p.company_editorial_package=editorial(original)
    workflow=ResearchWorkflow()
    stages=[]
    reviews=iter([{'status':'failed','issues':[{'chapter':'6','finding_ids':['f6' if edit_risk else 'business']}]},
                  {'status':'passed','issues':[]}])
    monkeypatch.setattr(company_editorial,'document_review',lambda *a,**k:next(reviews))
    monkeypatch.setattr(company_editorial,'build_editorial_package',lambda *a,**k:editorial(updated))
    monkeypatch.setattr(company_editorial,'digest_groups',lambda *a:[])
    monkeypatch.setattr(company_editorial,'render_conflicts',lambda editorial,sections:sections)
    monkeypatch.setattr(company_editorial,'apply_narrative_uses',lambda *a:None)
    monkeypatch.setattr(company_corpus_writer,'render_compact_chapters',lambda *a:{6:'## 6. 经营\n\n完成定向修改。'})
    monkeypatch.setattr(company_delivery_contract,'fill_evidence_gaps',lambda sections,*a,**k:sections)
    monkeypatch.setattr(company_delivery_contract,'followup_chapter',lambda *a:'## 14. 后续\n\n原有跟进。')
    monkeypatch.setattr(workflow,'_append_report_evidence_index',lambda project,report,*a,**k:report)
    monkeypatch.setattr(CompanyReportAgent,'_write_summary',lambda *a:'## 1. 摘要\n\n已更新摘要。')

    def rebuild(self,project,index,*args):
        stages.append(index)
        return '## 11. 风险\n\n风险程序已更新。',None

    monkeypatch.setattr(CompanyReportAgent,'render_evidence_chapter',rebuild)
    report,_=workflow._prepare_company_delivery(p,'## 6. 经营\n\n原有正文。\n\n## 11. 风险\n\n原有风险程序。')
    assert stages==([11] if edit_risk else [])
    assert ('风险程序已更新。' if edit_risk else '原有风险程序。') in report


def test_followup_closes_confirmed_field_and_keeps_distinct_receipt_gap():
    p=project()
    def invoke(role,prompt,trace):
        if role.endswith('复核'):
            return json.dumps({'confirmed':['G0-0','G0-1']})
        return json.dumps({'resolved':[
            {'field_key':'G0-0','paragraph_id':'f6:1','quote':'实际发行净额为99万元。'},
            {'field_key':'G0-1','paragraph_id':'f6:1','quote':'公司披露验资报告确认资金到位。'}]},ensure_ascii=False)
    text=followup_chapter(p,outline(),invoke)
    assert '到账银行回单' in text and '实际发行净额' not in text
    assert set(p.company_followup_resolution_receipt)=={'G0-0'}


def test_followup_retains_only_unanswered_part_of_a_composite_question():
    p = project()
    q = p.company_question_coverage[6]['questions'][0]
    q['missing_fields'] = ['合同违约诉讼审理状态及案号']
    def invoke(role, prompt, trace):
        if role.endswith('复核'):
            return json.dumps({'confirmed': ['G0-0']})
        return json.dumps({'resolved': [{'field_key': 'G0-0', 'paragraph_id': 'f6:1',
                           'quote': '截至问询回复出具日，项目合同违约诉讼仍在审理。',
                           'remaining': '案件编号', 'action': '查法院受理通知补齐案号。'}]})
    text = followup_chapter(p, outline(), invoke)
    assert '已核：截至问询回复出具日' in text
    assert '| 案件编号 | 查法院受理通知补齐案号。 |' in text
    assert '审理状态及案号' not in text


def test_summary_fallback_stays_bounded_and_uses_shared_assessment_state():
    card={'evidence_id':'E-000000000001','fact':'原财务报告披露实际发行净额为99万元。','summary_topic':'funding'}
    long={**card,'fact':'很长的评估段落。'*250}
    multi={**card,'support_evidence_ids':['E-000000000001','E-000000000002'],
        'fact':'另一个需要两份证据支持的原段。'}
    package={'facts':[long,card,multi],
             'assessment_state':{'scored':['收入'],'unscored':['融资'],'has_overall_score':False}}
    text=fallback_company_summary(project(),package)
    assert '已有部分维度评分' in text and '很长的评估段落' not in text
    assert '99万元' in text and not summary_errors(text,package)


def test_closing_read_keeps_late_table_rows_and_distinguishes_numeric_hallucinations():
    p = project()
    iid, eid = 'I-0123456789abcdef', 'E-000000000001'
    p.company_information_usage_package = {'records':[{'information_id':iid, 'evidence_ids':[eid]}]}
    proof = '海湾仪器研发项目已进入小批试制阶段，年内交付样品15套。'
    chapter = '\n'.join(['## 6. 技术研发', *[f'第{i}项背景说明。' for i in range(16)],
                         '| 项目 | 进度 | 来源 |', '| --- | --- | --- |',
                         f'| 传感器 | {proof} | {iid} |'])
    attempts = []
    def invoke(role, prompt, trace):
        data = json.loads(prompt.rsplit('资料：\n', 1)[1].split('\n只修复', 1)[0])
        if role.endswith('阅读'):
            assert len(data) == 20 and iid in data[-1]['text']
            return json.dumps({'read_ids':[r['id'] for r in data], 'items':[
                {'row_id':data[-1]['id'], 'topic':'technology', 'kind':'fact', 'quote':proof, 'label':'小批试制'}]})
        if role.endswith('编写'):
            attempts.append(role)
            row = data['rows']['technology'][0]
            text = proof.replace('15套', '90套') if len(attempts) == 1 else proof
            return json.dumps({'findings':[{'id':'technology','text':text,'support_ids':[row['id']]}]})
        return json.dumps({'findings':[{'id':'technology','status':'supported',
                                       'support_ids':data[0]['support_ids']}]})
    reading = prepare_closing_read(p, {6:chapter}, invoke)
    assert not reading['errors'] and reading['chapters'][6]['read_rows'] == 20
    assert reading['items'][0]['line'] == 20
    result = closing_judgments(p, invoke, reading, [])
    assert not result['errors'] and result['findings'][0]['text'] == proof
    assert len(attempts) == 2 and result['findings'][0]['evidence_ids'] == [eid]
    assert referenced_sources(f'{iid}［{eid}］', {iid.upper(): [eid]}) == [eid]


def test_closing_read_rejects_quote_located_in_a_different_record():
    p = project()
    def invoke(role, prompt, trace):
        rows = json.loads(prompt.rsplit('资料：\n', 1)[1])
        return json.dumps({'read_ids':[r['id'] for r in rows], 'items':[
            {'row_id':rows[1]['id'], 'topic':'risk', 'kind':'fact', 'quote':'乙项目已完成安全整改工作。'}]})
    reading = prepare_closing_read(p, {8:'## 8. 风险\n甲项目未确认整改。 [E-000000000001]\n乙项目已完成安全整改工作。 [E-000000000002]'}, invoke)
    assert not reading['items']


def test_untraceable_citation_cannot_borrow_adjacent_valid_source_and_is_nonblocking():
    from report_agents.company_delivery_contract import assess_delivery

    project = SimpleNamespace(target_name='海岳设备有限公司')
    valid, absent = 'I-0123456789abcdef', 'I-fedcba9876543210'
    proof = 'E-000000000001'
    project.company_information_usage_package = {'records':[
        {'information_id':valid,'evidence_ids':[proof]}]}
    section = f'## 6. 运营\n| 已证和未证混合行 | {valid}、编号{absent}待核 |\n| 单独已证行 | {valid} |'
    first, second = research_rows(6, section, {valid.upper():[proof]})[1:]
    assert first['unresolved_information_ids'] == [absent.upper()] and first['evidence_ids'] == []
    assert second['evidence_ids'] == [proof]
    result = assess_delivery(project, section + '\n\n## 13. 信息来源\nI-9999999999999999')
    baseline = assess_delivery(project, section.replace(absent, valid) + '\n\n## 13. 信息来源')
    assert result['status'] == baseline['status']
    assert result['errors'] == baseline['errors']
    assert result['unresolved_information_citations'] == {6:[absent.upper()]}


def test_closing_followups_keep_unpaid_balance_separate_from_a_confirmed_award():
    p = project()
    awarded = '蓝桥装备获判设备款82万元，2024年终结本次执行，实际回款待核。'
    supplier = '北港仓储在租赁争议一审被判赔付7万元，付款已确认。'
    p.company_risk_register_package = {'entries':[{'fact_record':{'fact':awarded}},
                                                 {'fact_record':{'fact':supplier}}]}
    items = [{'id':'C9L3:0','kind':'gap','text':awarded,'evidence_ids':['E-000000000001']},
             {'id':'C9L4:0','kind':'gap','text':supplier,'evidence_ids':['E-000000000002']}]
    def invoke(role, prompt, trace):
        data = json.loads(prompt.rsplit('资料：\n', 1)[1])
        if role.endswith('复核'):
            assert all(len(row['known_risk']) == 2 for row in data)
            assert data[1]['gap']['text'] == supplier
            return json.dumps({'confirmed':['C9L3:0']})
        return json.dumps({'items':[
            {'id':'C9L3:0','text':'核对蓝桥装备设备款后续执行记录及实际回款。'},
            {'id':'C9L4:0','text':'补查北港仓储是否已经支付一审判赔款。'}]})
    followups = closing_followups(p, {'items':items,'errors':[]}, invoke)
    assert [item['location'] for item in followups] == ['C9L3:0']
    assert followups[0]['evidence_ids'] == ['E-000000000001']


def test_incomplete_reading_retries_only_the_unacknowledged_rows():
    p = project()
    seen = []
    def invoke(role, prompt, trace):
        rows = json.loads(prompt.rsplit('资料：\n', 1)[1].split('\n本批', 1)[0])
        seen.append([row['id'] for row in rows])
        read_ids = [row['id'] for row in (rows if len(seen) > 1 else rows[:-1])]
        return json.dumps({'read_ids':read_ids,'items':[]})
    chapter = '## 4. 治理\n前期披露。\n最后一行补充材料。'
    reading = prepare_closing_read(p, {4:chapter}, invoke)
    assert seen == [['C4L1','C4L2','C4L3'],['C4L3']]
    assert reading['chapters'][4]['read_rows'] == 3 and not reading['errors']


def test_risk_table_accepts_short_amount_field_with_separate_verified_recovery_gap():
    main = '设备买卖合同纠纷 | 原告为蓝桥装备 | 获判82万元 | 执行终结 | 实际回款待核'
    other = '仓库租赁争议 | 被告为蓝桥装备 | 判赔7万元 | 已付款'
    reading = {'errors':[], 'items':[
        {'id':'C9L4:0','chapter':9,'topic':'risk','text':main,'evidence_ids':['E-000000000001']},
        {'id':'C9L5:0','chapter':9,'topic':'risk','text':other,'evidence_ids':['E-000000000002']}]}
    def invoke(role, prompt, trace):
        if role.endswith('复核'):
            return json.dumps({'confirmed':[{'id':'0'}]})
        return json.dumps({'items':[
            {'known_id':'C9L4','gap_id':'C9L4','label':'设备买卖合同纠纷','entity':'原告为蓝桥装备',
             'quote':'获判82万元','known_detail':'执行终结','unknown':'实际回款待核',
             'category':'业务与运营风险','followup':'核对财务实收凭证。'},
            {'known_id':'C9L5','gap_id':'C9L4','label':'仓库租赁争议','entity':'被告为蓝桥装备',
             'quote':'判赔7万元','known_detail':'已付款','unknown':'实际回款待核',
             'category':'业务与运营风险','followup':'核对财务实收凭证。'}]})
    items = closing_risk_items(project(), invoke, reading)
    assert len(items) == 1 and items[0]['quote'] == '获判82万元，执行终结'
    assert items[0]['unknown'] == '实际回款待核' and items[0]['evidence_ids'] == ['E-000000000001']


def test_shared_judgments_do_not_rewrite_separately_reviewed_case_outcomes():
    p = project()
    eid = 'E-000000000001'
    p.company_risk_register_package = {'entries':[{
        'id':'case-1','kind':'reviewed_event','category':'业务与运营风险',
        'label':'仓库租赁争议','evidence_ids':[eid],
        'fact_record':{'fact':'出租方索赔26万元，当时尚未开庭',
                       'unknown':'后续裁判及实际支付尚待核实','evidence_ids':[eid]},
    }]}
    def invoke(role, prompt, trace):
        packet = json.loads(prompt.rsplit('资料：\n', 1)[1])
        assert role.endswith('编写') and 'risk' in packet['skip_topics']
        return json.dumps({'findings':[{'id':'risk','text':'法院已判赔26万元。','support_ids':[]}]})
    result = closing_judgments(p, invoke, {'items':[]}, [])
    assert not result['errors']
    assert len(result['findings']) == 1 and '索赔26万元' in result['findings'][0]['text']
    assert '判赔' not in result['findings'][0]['text']


def test_technology_judgment_keeps_supported_progress_without_cross_topic_legal_claim():
    p = project()
    row_id = 'C6L3:0'
    reading = {'items':[{'id':row_id,'topic':'technology','kind':'fact','chapter':6,'line':3,
                         'text':'小批试制完成，年内已交付样品15套。',
                         'evidence_ids':['E-000000000001']}]}
    def invoke(role, prompt, trace):
        if role.endswith('编写'):
            return json.dumps({'findings':[{'id':'technology','text':'年内已交付样品15套；核心专利无诉讼。','support_ids':[row_id]}]})
        batch = json.loads(prompt.rsplit('资料：\n', 1)[1])
        assert batch[0]['text'] == '年内已交付样品15套。'
        return json.dumps({'findings':[{'id':'technology','status':'supported','support_ids':[row_id]}]})
    result = closing_judgments(p, invoke, reading, [])
    assert not result['errors'] and len(result['findings']) == 1


def test_missing_numeric_support_keeps_the_exact_reviewed_technology_fact():
    p = project()
    row_id = 'C6L3:0'
    proof = '截至2025年，小批试制完成，已交付样品15套。'
    reading = {'items':[{'id':row_id,'topic':'technology','kind':'fact','chapter':6,'line':3,
                         'text':proof,'evidence_ids':['E-000000000001']}]}

    def invoke(role, prompt, trace):
        return json.dumps({'findings':[{'id':'technology','text':'已交付50套样品。','support_ids':[row_id]}]})

    result = closing_judgments(p, invoke, reading, [])
    assert not result['errors']
    assert result['findings'][0]['text'] == proof


def test_business_judgment_preserves_the_cited_segments_and_market_boundary():
    p = project()
    rows = [
        {'id':f'C6L{line}:0', 'chapter':6, 'line':line, 'topic':'business', 'kind':'fact',
         'text':f'| | {name} | {amount} 万元 | - | {change} | 业务收入分项；2025年度 | 来源 |',
         'evidence_ids':['E-000000000001']}
        for line, name, amount, change in [(2,'设备收入',42,'+8%'),(3,'维护收入',17,'-4%')]]
    market = '行业主要对手未披露市场份额，本轮缺少可比的量化数据。'
    rows.append({'id':'C5L3:0','chapter':5,'line':3,'topic':'competition','kind':'gap',
                 'text':market,'evidence_ids':['E-000000000002']})

    def invoke(role, prompt, trace):
        packet = json.loads(prompt.rsplit('资料：\n', 1)[1])
        assert set(packet['skip_topics']) == {'business', 'competition'}
        return '{"findings":[]}'

    result = closing_judgments(p, invoke, {'items':rows}, [])
    business, competition = result['findings']
    assert '设备收入42万元（+8%）' in business['text'] and '维护收入17万元（-4%）' in business['text']
    assert competition['text'] == market and not result['errors']
