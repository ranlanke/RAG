import json
from copy import deepcopy
import pytest
from report_agents.company_semantic_review import build_package,review_prompt,validate_review,package_errors,merge_missing_critical_checks
from report_agents.company_editorial import VERSION,record_payload,fingerprint


@pytest.fixture(autouse=True)
def strict_review_path(monkeypatch):
    # This suite verifies the stricter claim path; defaults have a separate suite.
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','strict_core')

def setup():
    rows=[{'information_id':'S1','text':'甲公司注册资本100万元。','context':{},'decision':{'status':'use','chapter':2,'aspect':'工商'},'evidence_ids':['E-ABCDEF'],'provenance':[]},
          {'information_id':'S2','text':'甲公司承诺在承诺期间内不从事竞争业务。','context':{},'decision':{'status':'use','chapter':2,'aspect':'工商'},'evidence_ids':['E-ABCDEF'],'provenance':[]}]
    proposed=[{'finding_id':'p1','text':'甲公司注册资本100万元。','information_ids':['S1']},{'finding_id':'p2','text':'甲公司承诺不从事竞争业务。','information_ids':['S2']}]
    key=fingerprint({'version':VERSION,'target':'甲公司','chapter':2,'aspect':'工商','records':[record_payload(r) for r in rows],'feedback':[]})
    previous={'batches':[{'input_sha256':key,'chapter':2,'aspect':'工商','information_ids':['S1','S2'],'findings':proposed,'attempts':[{'proposal':{'findings':proposed}}]}]}
    return rows,previous

def passing(data):
    return {'paragraphs':[{'paragraph_id':p['paragraph_id'],'status':'pass','source_ids':p['source_ids'],'reason':'核心事实正确'} for p in data['paragraphs']],
            'critical_checks':[{'paragraph_id':p['paragraph_id'],'kind':'direct_fact','claim':p['text'],'evidence_check':'已按所引证据核对','source_ids':p['source_ids'],'status':'pass'} for p in data['paragraphs']],
            'sources':[{'information_id':r['information_id'],'status':'advice','paragraph_ids':[p['paragraph_id'] for p in data['paragraphs'] if r['information_id'] in p['source_ids']],'reason':'一般限定省略不影响核心事实'} for r in data['sources']], 'issues':[],'advice':['一般细节不要求补回'],
            'summary_delivery_checks':[{'paragraph_id':p['paragraph_id'],'contains_evidence_gap':False,'reason':'小结只概括已写内容'} for p in data['paragraphs'] if p.get('content_role')=='chapter_summary']}


def test_gap_without_citations_is_reviewed_against_all_sources_and_cannot_skip_review():
    from report_agents.company_semantic_review import prepare_findings
    rows,_=setup()
    findings=prepare_findings([{'finding_id':'G1','text':'本次材料不足以评价应变能力。',
        'information_ids':[],'content_role':'evidence_gap'}],rows,2,'应变能力')
    data=json.loads(review_prompt(rows,findings,'另一家企业').rsplit('资料：\n',1)[1])
    assert len(data['sources'])==2 and data['paragraphs'][0]['content_role']=='evidence_gap'
    good=passing(data);validate_review(good,rows,findings)
    missing=deepcopy(good);missing['paragraphs']=[]
    with pytest.raises(ValueError,match='incomplete_semantic_paragraphs'):validate_review(missing,rows,findings)
    bad=deepcopy(good);bad['paragraphs'][0]['status']='block';bad['critical_checks'][0]['status']='block'
    bad['issues']=[{'issue_id':'X1','kind':'false_gap','paragraph_ids':['G1'],'source_ids':['S1'],
        'source_meaning':'来源已有注册资本','output_meaning':'正文声称没有注册资本','reason':'已有事实被写成缺口'}]
    validate_review(bad,rows,findings)
    assert bad['issues'] and bad['paragraphs'][0]['status']=='block'
    del findings[0]['content_role']
    with pytest.raises(ValueError,match='unknown_semantic_reference'):validate_review(good,rows,findings)

def test_semantic_acceptance_uses_ids_not_literal_spans_and_replays_without_calls():
    rows,previous=setup();calls=[]
    def invoke(role,prompt):calls.append(role);return json.dumps(passing(json.loads(prompt.rsplit('资料：\n',1)[1])),ensure_ascii=False)
    out=build_package({'records':rows},'甲公司',invoke,previous)
    assert out['batches'][0]['accepted'] and len(calls)==1 and not package_errors(out,rows,'甲公司')
    assert build_package({'records':rows},'甲公司',lambda *a:pytest.fail('cache missed'),out)['batches'][0]['accepted']
    changed=deepcopy(out);changed['findings'][0]['text']='乙公司注册资本200万元。'
    assert package_errors(changed,rows,'甲公司')


def test_whole_report_revalidates_each_chapters_semantic_receipt():
    from report_agents.company_delivery_contract import merged_editorial_errors as report_errors
    from report_agents.company_editorial import editorial_policy_fingerprint

    def review(role, prompt):
        return json.dumps(passing(json.loads(prompt.rsplit('资料：\n', 1)[1])), ensure_ascii=False)

    rows, draft = setup()
    second_rows = [{**row, 'information_id': f'next-{row["information_id"]}',
                    'decision': {**row['decision'], 'chapter': 7}} for row in rows]
    second_findings = [{**finding, 'finding_id': f'next-{finding["finding_id"]}',
                        'information_ids': [f'next-{iid}' for iid in finding['information_ids']]}
                       for finding in draft['batches'][0]['findings']]
    second_key = fingerprint({'version': VERSION, 'target': '甲公司', 'chapter': 7, 'aspect': '工商',
                              'records': [record_payload(row) for row in second_rows], 'feedback': []})
    second_draft = {'batches': [{'input_sha256': second_key, 'chapter': 7, 'aspect': '工商',
                                 'information_ids': [row['information_id'] for row in second_rows],
                                 'findings': second_findings, 'attempts': [{'proposal': {'findings': second_findings}}]}]}
    first = build_package({'records': rows}, '甲公司', review, draft)
    second = build_package({'records': second_rows}, '甲公司', review, second_draft)
    report = {'policy_sha256': editorial_policy_fingerprint(),
              'batches': first['batches'] + second['batches'], 'findings': first['findings'] + second['findings']}
    all_rows = rows + second_rows
    assert report_errors(report, all_rows, '甲公司') == []
    restored = {**report, 'policy_sha256': 'legacy-aggregate-policy'}
    assert report_errors(restored, all_rows, '甲公司') == []

    changed = deepcopy(report)
    changed['batches'][1]['semantic_review']['paragraphs'].pop()
    assert report_errors(changed, all_rows, '甲公司') == ['invalid_semantic_package']

    missing = {**restored, 'batches': first['batches']}
    assert report_errors(missing, all_rows, '甲公司') == [
        'editorial_receipts_do_not_cover_all_information', 'editorial_findings_differ_from_reviewed_receipts']


@pytest.mark.parametrize('reject_amendment',[False,True])
def test_located_delivery_feedback_uses_only_changed_paragraphs(monkeypatch,reject_amendment):
    from report_agents.company_delivery_repairs import repair_delivery_feedback
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    text='2025年公司举办两场员工交流活动，合计参加超过1000人次。'
    unique='公司同时设立了书面申诉渠道。'
    rows=[{'information_id':'S1','text':text+unique,'context':{},'decision':{'status':'use','chapter':8,'aspect':'员工沟通'},
           'evidence_ids':['E-ABCDEF123456'],'provenance':[]}]
    findings=[{'finding_id':'A','text':text,'information_ids':['S1']},
              {'finding_id':'B','text':'据公司披露，'+text+unique,'information_ids':['S1']}]
    record_key=fingerprint({'version':VERSION,'target':'甲公司','chapter':8,'aspect':'员工沟通',
                            'records':[record_payload(r) for r in rows],'feedback':[]})
    draft={'batches':[{'input_sha256':record_key,'chapter':8,'aspect':'员工沟通','information_ids':['S1'],
                       'findings':findings,'attempts':[{'proposal':{'findings':findings}}]}]}
    calls=[]

    def invoke(role,request):
        packet=json.loads(request.rsplit('资料：\n',1)[1])
        calls.append((role,packet))
        if role=='公司章节原文保留审稿':
            return json.dumps({'sources':[{'information_id':'S1','status':'pass','reason':'来源明确',
                                          'paragraph_ids':[p['paragraph_id'] for p in packet['body']]}],'issues':[]})
        if role=='公司交付段落局部修改':
            return json.dumps({'paragraph_id':packet['paragraph']['finding_id'],'text':unique})
        assert role=='公司整章实用验收'
        paragraphs=packet['paragraphs']
        issues=([{'issue_id':'bad','kind':'wrong_subject','paragraph_ids':[paragraphs[0]['paragraph_id']],
                  'source_ids':['S1'],'source_meaning':'确有原据','output_meaning':'改写不充分',
                  'reason':'不通过','current_quote':unique}] if reject_amendment and paragraphs[0]['text']==unique else [])
        return json.dumps({'paragraphs':[{'paragraph_id':p['paragraph_id'],'status':'block' if issues else 'pass',
                    'source_ids':['S1'],'reason':'已复核'} for p in paragraphs],
                    'critical_checks':[],'issues':issues,'source_issue_decisions':[],'advice':[],'summary_delivery_checks':[]})

    original=build_package({'records':rows},'甲公司',invoke,draft)
    assert not package_errors(original,rows,'甲公司')
    head,tail=original['findings']
    calls.clear()
    feedback=[{'chapter':8,'finding_ids':[tail['finding_id']],'quote':text,'message':'只删除第二次叙述，保留申诉渠道。'}]
    other={'chapter':7,'finding_id':'elsewhere','text':'保留其他章节','information_ids':[]}
    combined={**original,'findings':[other,*original['findings']]}
    output,changed=repair_delivery_feedback({'records':rows},combined,feedback,'甲公司',invoke,outline=None)
    assert [role for role,_ in calls]==['公司交付段落局部修改','公司整章实用验收']
    assert [p['text'] for p in calls[-1][1]['paragraphs']]==[unique]
    assert output['findings'][:2]==[other,head]
    assert changed==(set() if reject_amendment else {8})
    assert output['findings'][-1]['text']==(tail['text'] if reject_amendment else unique)
    stale={**combined,'batches':[{**combined['batches'][0],'policy_sha256':'superseded','review_rules_sha256':'superseded'}]}
    assert repair_delivery_feedback({'records':rows},stale,feedback,'甲公司',
        lambda *a:pytest.fail('unverified old policy must stop before provider'),outline=None)==(stale,set())


def test_pending_repair_can_resume_across_format_policy_without_migrating_acceptance():
    from report_agents.company_semantic_review import pending_repair_review,prepare_findings,digest,VERSION as REVIEW_VERSION
    rows,_=setup()
    findings=prepare_findings([{'finding_id':'P','text':'甲公司注册资本200万元。','information_ids':['S1']}],rows,2,'工商')
    data=json.loads(review_prompt(rows,findings,'甲公司').rsplit('资料：\n',1)[1]);review=passing(data)
    review['paragraphs'][0]['status']='block'
    review['issues']=[{'issue_id':'B','kind':'wrong_amount','paragraph_ids':['P'],'source_ids':['S1'],
                       'source_meaning':'资本100万元','output_meaning':'资本200万元','reason':'金额错'}]
    saved=deepcopy(findings);saved[0]['evidence_ids']=[]
    records=[record_payload(r) for r in rows]
    receipt={'review_mode':REVIEW_VERSION,'findings':saved,'semantic_review':review,'policy_sha256':'old-format',
             'records_sha256':digest(records),'input_sha256':digest([REVIEW_VERSION,'old-format','甲公司',records,saved])}
    receipt['semantic_history']=[{'input_sha256':receipt['input_sha256'],'review':deepcopy(review)}]
    assert pending_repair_review([receipt],rows,findings,'甲公司')==review
    modified=deepcopy(findings);modified[0]['text']='甲公司注册资本100万元。'
    assert pending_repair_review([receipt],rows,modified,'甲公司') is None
    changed=deepcopy(rows);changed[0]['text']='新的原文'
    assert pending_repair_review([receipt],changed,findings,'甲公司') is None
    assert pending_repair_review([receipt],rows,findings,'乙公司') is None
    stale=deepcopy(receipt);stale['semantic_history'][0]['input_sha256']='review-of-previous-body'
    assert pending_repair_review([stale],rows,findings,'甲公司') is None
    receipt['semantic_review']['issues']=[]
    assert pending_repair_review([receipt],rows,findings,'甲公司') is None


def test_older_source_locations_survive_changed_routing_without_reusing_verdicts():
    from report_agents.company_semantic_review import digest, prior_audit_links
    rows,previous=setup()
    def invoke(role,prompt):
        return json.dumps(passing(json.loads(prompt.rsplit('资料：\n',1)[1])),ensure_ascii=False)
    original=build_package({'records':rows},'甲公司',invoke,previous)
    batch=deepcopy(original['batches'][0])
    saved=[record_payload(r) for r in rows]
    batch['accepted_source_rows']=saved
    assert digest(saved)==batch['records_sha256']
    rerouted={**rows[1],'decision':{**rows[1]['decision'],'aspect':'新增范围'}}
    added={**rows[0],'information_id':'S3','text':'新资料中所载的事由。'}
    current=[rows[0],rerouted,added]
    links=prior_audit_links([batch],current,batch['findings'],'甲公司',None)
    assert set(links)=={'S1'} and links['S1']
    assert package_errors(original,current,'甲公司')
    tampered=deepcopy(batch);tampered['accepted_source_rows'][1]['text']='未经核准的旧材料更改。'
    assert prior_audit_links([tampered],current,batch['findings'],'甲公司',None)=={}
    assert prior_audit_links([batch],current,batch['findings'],'另一家公司',None)=={}

    preserved=batch['findings'][0]['finding_id']
    additions=[
        {'finding_id':'direct','text':'与旧来源直接相关','information_ids':['S1'],'aspect':'新范围'},
        {'finding_id':'same-aspect','text':'与旧来源同一主题','information_ids':['S3'],'aspect':'工商'},
        {'finding_id':'different-aspect','text':'另一主题已有独立来源','information_ids':['S3'],'aspect':'新范围'},
        {'finding_id':'unassigned','text':'全章待核实事项','information_ids':[],'aspect':'新范围'},
    ]
    changed_body=batch['findings']+additions
    assert prior_audit_links([batch],current,changed_body,'甲公司',None)=={
        'S1':[preserved,'direct','same-aspect','unassigned']}
    assert prior_audit_links([batch],current,changed_body,'甲公司',None,retain_old_scope=True)=={
        'S1':[preserved,*[f['finding_id'] for f in additions]]}


def test_missing_critical_check_is_repaired_without_repeating_full_review():
    rows,previous=setup();calls=[]
    def invoke(role,prompt):
        calls.append(role)
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        if role=='公司核心事实审稿缺项补核':
            paragraph=data['missing_paragraphs'][0]
            return json.dumps({'critical_checks':[{'paragraph_id':paragraph['paragraph_id'],
                'kind':'direct_fact','claim':paragraph['text'],'evidence_check':'已核对对应原文',
                'source_ids':paragraph['source_ids'],'status':'pass'}]},ensure_ascii=False)
        answer=passing(data);answer['critical_checks'].pop()
        return json.dumps(answer,ensure_ascii=False)
    out=build_package({'records':rows},'甲公司',invoke,previous)
    assert out['batches'][0]['accepted']
    assert calls==['公司核心事实集中审稿','公司核心事实审稿缺项补核']
    broken=deepcopy(out['batches'][0]['semantic_review']);broken['critical_checks'].pop()
    with pytest.raises(ValueError,match='incomplete_targeted_critical_checks'):
        merge_missing_critical_checks(broken,{'critical_checks':[]},rows,out['findings'])

def test_block_requires_material_evidence_and_all_ids_must_be_reviewed():
    rows,_=setup();findings=[{'finding_id':'P1','text':'甲公司资本100万元','information_ids':['S1','S2']}]
    data=json.loads(review_prompt(rows,findings,'甲公司').rsplit('资料：\n',1)[1]);r=passing(data)
    r['paragraphs'][0]['status']='block'
    with pytest.raises(ValueError,match='block_without_material_issue'):validate_review(r,rows,findings)
    r=passing(data);r['paragraphs'][0]['source_ids']=['missing']
    with pytest.raises(ValueError,match='unknown_semantic_reference'):validate_review(r,rows,findings)
    r=passing(data);r['sources'].pop()
    with pytest.raises(ValueError,match='incomplete_semantic_sources'):validate_review(r,rows,findings)

def test_material_error_repairs_only_affected_paragraph_and_reviews_only_affected_scope():
    rows,previous=setup();calls=[];first=[True];badid=[None];original_other=[None]
    previous['batches'][0]['findings'][0]['text']='甲公司注册资本200万元。'
    def invoke(role,prompt):
        calls.append(role)
        if '局部修改' in role:
            d=json.loads(prompt.rsplit('资料：',1)[1]);assert len(d['paragraphs'])==1
            return json.dumps({'replacements':[{'paragraph_id':badid[0],'text':'甲公司注册资本100万元。','information_ids':['S1']}],'additions':[]},ensure_ascii=False)
        data=json.loads(prompt.rsplit('资料：\n',1)[1]);r=passing(data)
        if first[0]:
            first[0]=False;badid[0]=data['paragraphs'][0]['paragraph_id'];original_other[0]=data['paragraphs'][1]['text']
            r['paragraphs'][0]['status']='block';r['issues']=[{'issue_id':'B1','kind':'wrong_amount','paragraph_ids':[badid[0]],'source_ids':['S1'],'source_meaning':'资本100万元','output_meaning':'资本错误','reason':'金额错误影响判断'}]
        else:assert len(data['paragraphs'])==1 and data['paragraphs'][0]['paragraph_id']==badid[0] and len(data['sources'])==1
        return json.dumps(r,ensure_ascii=False)
    out=build_package({'records':rows},'甲公司',invoke,previous)
    assert out['batches'][0]['accepted'] and len(calls)==3
    assert out['findings'][1]['text']==original_other[0]
    assert sum(bool(h.get('repair')) for h in out['batches'][0]['semantic_history'])==1

def test_utf8_budget_is_reserved_before_request(monkeypatch,tmp_path):
    from company_flow_state import FlowJournal,CompanyFlowLimit
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0.000001')
    j=FlowJournal(object(),1,{})
    with pytest.raises(CompanyFlowLimit,match='estimated_cost'):j.invoke(lambda *a:pytest.fail('request must not be sent'),'test','测试')
    assert j.data['metrics']['model_calls']==0


def test_provider_rates_enforce_budget_before_request(monkeypatch):
    from company_flow_state import FlowJournal,CompanyFlowLimit
    monkeypatch.setenv('COMPANY_FLOW_INPUT_YUAN_PER_MILLION','2')
    monkeypatch.setenv('COMPANY_FLOW_OUTPUT_YUAN_PER_MILLION','8')
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','2')
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0.00002')
    j=FlowJournal(object(),1,{})
    with pytest.raises(CompanyFlowLimit,match='estimated_cost'):
        j.invoke(lambda *a:pytest.fail('must not spend beyond provider budget'),'test','测试')
    assert j.data['metrics']['model_calls']==0 and j.run_cost_reserved_yuan==0


@pytest.mark.parametrize('rate',['-1','nan','inf'])
def test_invalid_provider_rate_cannot_disable_budget(monkeypatch,rate):
    from company_flow_state import FlowJournal
    monkeypatch.setenv('COMPANY_FLOW_INPUT_YUAN_PER_MILLION',rate)
    j=FlowJournal(object(),1,{})
    with pytest.raises(ValueError,match='invalid_company_model_cost_rates'):
        j.invoke(lambda *a:pytest.fail('invalid price must not invoke model'),'test','测试')


def test_semantic_paragraphs_render_in_existing_aspects_without_dropping_text():
    from types import SimpleNamespace
    from company_chapters import outline
    from report_agents.company_editorial import digest_groups
    from report_agents.company_corpus_writer import render_compact_chapters
    rows,previous=setup();rows[0]['decision']['aspect']=outline()[1][1][0]
    project=SimpleNamespace(target_name='甲公司',company_information_usage_package={'records':rows})
    finding={'finding_id':'P1','text':'甲公司注册资本100万元。','information_ids':['S1'],'evidence_ids':['E-ABCDEF'],'statement_ids':[],'chapter':2,'aspect':'核心事实语义审稿'}
    groups=digest_groups({'findings':[finding]})
    text=render_compact_chapters(project,{'groups':groups},outline(),{2:'old draft'})[2]
    assert finding['text'] in text and '### '+outline()[1][1][0] in text


def test_chapter_owner_is_selected_from_records_not_first_agent():
    rows,previous=setup();called=[]
    class Agent:
        def __init__(self,n):self.number=n
        def invoke(self,invoke,role,prompt):
            called.append(self.number)
            return json.dumps(passing(json.loads(prompt.rsplit('资料：\n',1)[1])),ensure_ascii=False)
    out=build_package({'records':rows},'甲公司',lambda *a:None,previous,chapter_agents={1:Agent(1),2:Agent(2)})
    assert out['batches'][0]['accepted'] and called==[2] and out['batches'][0]['chapter']==2
    with pytest.raises(ValueError,match='ownership mismatch'):
        build_package({'records':rows},'甲公司',lambda *a:pytest.fail('wrong chapter sent'),
                      previous,chapter_agents={2:Agent(1)})
    assert called==[2]


@pytest.mark.parametrize('unchanged',[False,True])
def test_repair_stop_survives_resume(unchanged):
    rows,previous=setup()
    def invoke(role,prompt):
        if '局部修改' in role:
            data=json.loads(prompt.rsplit('资料：',1)[1]);f=data['paragraphs'][0]
            edited=f['text'] if unchanged else '据披露，'+f['text']
            return json.dumps({'replacements':[{'paragraph_id':f['finding_id'],'text':edited,'information_ids':f['information_ids']}],'additions':[]},ensure_ascii=False)
        data=json.loads(prompt.rsplit('资料：\n',1)[1]);answer=passing(data);pid=data['paragraphs'][0]['paragraph_id'];answer['paragraphs'][0]['status']='block'
        answer['issues']=[{'issue_id':'B1','kind':'wrong_amount','paragraph_ids':[pid],'source_ids':['S1'],'source_meaning':'100万元','output_meaning':'错误金额','reason':'实质金额错误'}]
        return json.dumps(answer,ensure_ascii=False)
    first=build_package({'records':rows},'甲公司',invoke,previous)
    history=first['batches'][0]['semantic_history']
    assert not first['batches'][0]['accepted']
    assert sum(bool(h.get('repair')) for h in history)==(0 if unchanged else 2)
    assert sum('unchanged_edit_scope' in h for h in history)==int(unchanged)
    calls=[]
    again=build_package({'records':rows},'甲公司',lambda *a:calls.append(a) or pytest.fail('repair budget reset'),first)
    assert not again['batches'][0]['accepted'] and not calls


@pytest.mark.parametrize('practical',[False,True])
def test_false_gap_local_revision_resumes_without_reauditing_unchanged_chapter(monkeypatch,practical):
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core' if practical else 'strict_core')
    local_role='公司整章实用验收' if practical else '公司核心事实局部复审'
    from company_flow_state import CompanyFlowLimit
    rows,previous=setup();saved=[];seen=[]
    def first(role,prompt):
        seen.append(role)
        if role==local_role and (not practical or '据披露，甲公司注册资本' in prompt):raise CompanyFlowLimit('test_pause_after_edit')
        if role=='公司核心事实局部修改':
            data=json.loads(prompt.rsplit('资料：',1)[1]);p=data['paragraphs'][0]
            return json.dumps({'replacements':[{'paragraph_id':p['finding_id'],'text':'据披露，甲公司注册资本100万元。','information_ids':['S1']}],'additions':[]})
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        if role=='公司章节原文保留审稿':
            return json.dumps({'sources':[{'information_id':r['information_id'],'status':'pass',
                'paragraph_ids':[],'reason':'已核原文'} for r in data['sources']],'issues':[]})
        if practical:data['sources']=[r for r in rows if r['information_id'] in {s['information_id'] for s in data['completed_source_audits']}]
        answer=passing(data);pid=data['paragraphs'][0]['paragraph_id']
        if practical:answer['source_issue_decisions']=[]
        answer['paragraphs'][0]['status']='block'
        answer['issues']=[{'issue_id':'G','kind':'false_gap','paragraph_ids':[pid],'source_ids':['S1'],
                           'source_meaning':'原文披露资本','output_meaning':'正文表述有误','reason':'必须更正',
                           'material_impact':'key_evidence_omission','impact_reason':'工商核验主要问题要求的注册资本漏用，主要问题未回答'}]
        return json.dumps(answer)
    with pytest.raises(CompanyFlowLimit,match='test_pause_after_edit'):
        build_package({'records':rows},'甲公司',first,previous,receipt_callback=lambda b:saved.append(deepcopy(b)))
    pending=json.loads(json.dumps(saved[-1],sort_keys=True))
    assert pending['pending_local_review'] and '据披露' in pending['findings'][0]['text']
    resumed=[]
    def finish(role,prompt):
        resumed.append(role);assert role==local_role
        data=json.loads(prompt.rsplit('资料：\n',1)[1]);assert len(data['paragraphs'])==1
        if practical:data['sources']=[r for r in rows if r['information_id'] in {s['information_id'] for s in data['completed_source_audits']}]
        answer=passing(data)
        if practical:answer['source_issue_decisions']=[{'issue_id':i['issue_id'],'status':'resolved','reason':'更正后核心事实符合已核原文'} for i in data['source_issues']]
        return json.dumps(answer)
    result=build_package({'records':rows},'甲公司',finish,{'batches':[pending]})
    assert result['batches'][0]['accepted'] and resumed==[local_role], (resumed,result['batches'][0]['semantic_history'][-2:])
    assert 'pending_local_review' not in result['batches'][0]


def test_unchanged_summary_retains_document_reference_after_local_body_reference_changes():
    from report_agents.company_semantic_review import apply_semantic_repair
    from report_agents.company_chapter_synthesis import body_key
    rows,_=setup();rows[1]={**rows[0],'information_id':'S2'}
    findings=[{'finding_id':'F','aspect':'工商','text':'资本100万元。','information_ids':['S1']},
              {'finding_id':'S','text':'资本100万元。','information_ids':['S1'],'content_role':'chapter_summary'}]
    findings[-1]['summary_of_sha256']=body_key(findings[:-1])
    repair={'replacements':[{'paragraph_id':'F','text':'据披露，资本100万元。','information_ids':['S2']}]}
    synthesis={'contract':{'sections':['工商'],'chapter_summary_required':True}}
    result,receipt,_=apply_semantic_repair(repair,findings,rows,5,'工商',{'F'},synthesis)
    assert result[-1]['information_ids']==['S2'] and result[-1]['text']==findings[-1]['text']
    assert receipt['reference_normalizations'][0]['source_reference_scope']=='document'
    rows[1]['evidence_ids']=['E-other']
    with pytest.raises(ValueError,match='unbound_chapter_summary'):
        apply_semantic_repair(repair,findings,rows,5,'工商',{'F'},synthesis)


def test_unchanged_repair_is_not_accepted_as_a_revised_paragraph():
    from report_agents.company_semantic_review import apply_semantic_repair, prepare_findings

    rows,_=setup()
    body=prepare_findings([{'finding_id':'F','aspect':'工商','text':'已核实注册资本。',
                            'information_ids':['S1']}],rows,5,'工商')
    unchanged={'replacements':[{'paragraph_id':'F','text':body[0]['text'],
                                'information_ids':['S1']}]}
    with pytest.raises(ValueError,match='semantic_repair_unchanged'):
        apply_semantic_repair(unchanged,body,rows,5,'工商',{'F'},{})


def test_delivery_scopes_absence_to_read_materials_and_preserves_quotes():
    from report_agents.company_semantic_review import scope_absence_statements

    text='甲公司未披露技术团队人数。据报告原文：「资料未提供同期期初数据」。公开资料中仍缺乏流失率公式。'
    scoped=scope_absence_statements(text)
    assert scoped=='甲公司在本次已核对的资料中未披露技术团队人数。据报告原文：「资料未提供同期期初数据」。本次已核对的资料中尚未见到流失率公式。'
    assert scope_absence_statements(scoped)==scoped
    assert scope_absence_statements('无法基于现有证据判断流失风险。')=='无法基于现有证据判断流失风险。'
