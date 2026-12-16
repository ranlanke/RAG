import json
from copy import deepcopy
from types import SimpleNamespace
import pytest

from company_chapters import chapters,chapter_summary_required
from report_agents.company_chapter_synthesis import contract_for,input_key,summary_finding,validate_draft
from report_agents.company_semantic_review import (LEGACY_BODY_POLICY,VERSION,build_package,digest,
    package_errors,prepare_findings,review_prompt)
from report_agents.company_editorial import record_payload,digest_groups
from report_agents.company_corpus_writer import render_compact_chapters
from test_company_chapter_synthesis import fixture
from test_company_semantic_review import passing


@pytest.fixture
def summary_enabled(monkeypatch):
    import company_chapters
    monkeypatch.setattr(company_chapters,'chapter_summary_required',lambda number:number==2)
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','strict_core')


def old_package(target='海岳设备有限公司'):
    rows,c,plan,draft=fixture(target)
    outline=[('摘要',[]),(c['title'],c['sections'])]
    contract=contract_for(2,outline,target);contract.pop('chapter_summary_required')
    findings=prepare_findings(draft['findings'],rows,2,c['sections'][0])
    review=passing(json.loads(review_prompt(rows,findings,target).rsplit('资料：\n',1)[1]))
    key=digest([VERSION,LEGACY_BODY_POLICY,target,[record_payload(r) for r in rows],findings])
    synthesis={'input_sha256':input_key(rows,target,contract),'contract':contract,'plan':plan,
        'draft':{'findings':draft['findings']},'attempts':{'plan':1,'draft':1}}
    b={'review_mode':VERSION,'accepted':True,'chapter':2,'aspect':c['sections'][0],
       'information_ids':['S1'],'findings':findings,'semantic_review':review,'input_sha256':key,
       'policy_sha256':LEGACY_BODY_POLICY,'records_sha256':digest([record_payload(r) for r in rows]),
       'synthesis':synthesis,'synthesis_applied':True,'semantic_history':[]}
    return rows,outline,{'review_mode':VERSION,'policy_sha256':LEGACY_BODY_POLICY,'input_sha256':key,'findings':findings,'batches':[b]}


def summary_model(calls):
    def invoke(role,prompt):
        calls.append(role);data=json.loads(prompt.rsplit('资料：\n',1)[1])
        if '小结补写' in role:
            assert '不列待核事项' in prompt and data['body'][0]['text']
            return json.dumps({'chapter_summary':{'text':data['body'][0]['text'],'information_ids':['S1']}},ensure_ascii=False)
        assert '局部复审' in role
        assert len(data['paragraphs'])==1 and data['paragraphs'][0]['content_role']=='chapter_summary'
        assert data['read_only_context']
        return json.dumps(passing(data),ensure_ascii=False)
    return invoke


@pytest.mark.parametrize('target',['海岳设备有限公司','星川生物股份有限公司'])
def test_accepted_body_gets_summary_only_and_zero_call_replay(target,summary_enabled):
    rows,outline,previous=old_package(target);calls=[]
    out=build_package({'records':rows},target,summary_model(calls),previous,outline=outline)
    assert out['batches'][0]['accepted'] and len(calls)==2 and not package_errors(out,rows,target)
    body=[f for f in out['findings'] if f.get('content_role')!='chapter_summary']
    assert body==previous['findings'] and out['chapter_summary']['text']==body[0]['text']
    again=build_package({'records':rows},target,lambda *a:pytest.fail('cache missed'),out,outline=outline)
    assert again==out


def test_transport_change_reuses_exact_accepted_body_but_not_changed_rules(summary_enabled,monkeypatch):
    from report_agents.company_semantic_review import policy,reusable_body_review
    target='海岳设备有限公司'
    rows,outline,previous=old_package(target)
    accepted=build_package({'records':rows},target,summary_model([]),previous,outline=outline)
    batch=accepted['batches'][0]
    old_policy=accepted['policy_sha256']
    monkeypatch.setenv('COMPANY_RELAY_PREFERRED_MODEL','different-test-transport')
    assert policy(chapter=2)!=old_policy
    assert not package_errors(accepted,rows,target)
    assert reusable_body_review(batch,rows,batch['findings'],target)
    restored=build_package({'records':rows},target,lambda *a:pytest.fail('paid replay'),accepted,outline=outline)
    assert restored==accepted
    changed=deepcopy(accepted)
    changed['batches'][0]['review_rules_sha256']='other-rules'
    assert package_errors(changed,rows,target)==['semantic_policy_changed']
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    assert package_errors(accepted,rows,target)==['semantic_policy_changed']
    assert not reusable_body_review(batch,rows,batch['findings'],target)


def test_legacy_receipt_only_routes_exact_source_and_body_under_new_policy(summary_enabled):
    from report_agents.company_semantic_review import prior_audit_links, source_audit_baseline
    rows,_,old=old_package()
    receipt=old['batches'][0]
    findings=receipt['findings']
    contract=receipt['synthesis']['contract']
    assert prior_audit_links([receipt],rows,findings,'海岳设备有限公司',contract)=={
        r['information_id']:r['paragraph_ids'] for r in receipt['semantic_review']['sources']}
    changed=deepcopy(findings)
    changed[0]['text']+='内容已改。'
    assert not prior_audit_links([receipt],rows,changed,'海岳设备有限公司',contract)
    bad=deepcopy(receipt)
    bad['semantic_review']['sources']=[]
    assert not prior_audit_links([bad],rows,findings,'海岳设备有限公司',contract)
    assert not prior_audit_links([receipt],rows,findings,'另一家公司',contract)
    assert source_audit_baseline([receipt],rows,'海岳设备有限公司',contract)['review']==receipt['semantic_review']
    assert not source_audit_baseline([bad],rows,'海岳设备有限公司',contract)
    assert not source_audit_baseline([receipt],rows,'另一家公司',contract)
    changed_sources=[{**rows[0],'text':rows[0]['text']+'时期改变。'}]
    assert not source_audit_baseline([receipt],changed_sources,'海岳设备有限公司',contract)
    sealed={**receipt,'accepted_source_rows':[record_payload(r) for r in rows]}
    fresh={**rows[0],'information_id':'S2','text':'新证据使用了另一报告期。'}
    partial=source_audit_baseline([sealed],rows+[fresh],'海岳设备有限公司',contract)
    assert partial['unchanged_source_ids']=={'S1'} and not partial['complete_source_match']
    progress_only = {**rows[0], 'context': {**rows[0].get('context', {}),
                                          'source_reading_coverage': {'pages_read': 7}}}
    same_audit = source_audit_baseline([sealed], [progress_only, fresh], '海岳设备有限公司', contract)
    assert same_audit['unchanged_source_ids'] == {'S1'}
    assert not same_audit['complete_source_match']
    assert not source_audit_baseline([sealed], [progress_only, fresh], '海岳设备有限公司', contract,
                                     ignore_reading_progress=False)
    changed_scope = {**progress_only, 'decision': {**progress_only['decision'], 'aspect': '另一主题'}}
    changed_original = {**progress_only, 'context': {**progress_only['context'], 'original_sha256': 'changed'}}
    assert not source_audit_baseline([sealed], [changed_scope, fresh], '海岳设备有限公司', contract)
    assert not source_audit_baseline([sealed], [changed_original, fresh], '海岳设备有限公司', contract)
    disk_receipt={k:v for k,v in receipt.items() if k!='accepted_source_rows'}
    recovered=source_audit_baseline([disk_receipt],rows+[fresh],'海岳设备有限公司',contract,
                                    recover_rows=lambda _: rows)
    assert recovered==partial
    assert not source_audit_baseline([disk_receipt],rows+[fresh],'海岳设备有限公司',contract,
                                     recover_rows=lambda _: changed_sources)
    assert prior_audit_links([disk_receipt],rows+[fresh],findings,'海岳设备有限公司',contract,
                             recover_rows=lambda _: rows)=={
        item['information_id']:item['paragraph_ids'] for item in receipt['semantic_review']['sources']}
    assert not source_audit_baseline([sealed],changed_sources+[fresh],'海岳设备有限公司',contract)
    unresolved=deepcopy(receipt)
    unresolved['semantic_review']['cross_batch_checks']=[{'decision':{'status':'pending'}}]
    assert not source_audit_baseline([unresolved],rows,'海岳设备有限公司',contract)


def test_summary_body_version_rechecks_consistency_without_reauditing_unchanged_citations():
    from report_agents.company_incremental_editorial import reusable_review

    rows=[{'information_id':'S1','text':'披露经营收入。'}, {'information_id':'S2','text':'披露董事调整。'}]
    summary={'finding_id':'C2-SUMMARY','content_role':'chapter_summary','text':'公司披露经营收入。',
             'information_ids':['S1'],'summary_of_sha256':'old-body'}
    old={'finding_id':'P','text':'董事调整。','information_ids':['S2']}
    sources=[{'information_id':'S1','paragraph_ids':['C2-SUMMARY'],'status':'pass'},
             {'information_id':'S2','paragraph_ids':['P'],'status':'pass'}]
    baseline={'rows':rows,'findings':[old,summary],
              'review':{'sources':sources,'paragraphs':[],'critical_checks':[]}}
    edited=[{**old,'text':'本期披露董事调整。'},{**summary,'summary_of_sha256':'new-body'}]
    retained, clean=reusable_review(rows,edited,baseline)
    assert retained=={'S1':sources[0]} and clean==set()
    edited[1]['text']='公司确认收入增长。'
    assert reusable_review(rows,edited,baseline)==({},set())


def test_legacy_source_routes_keep_stable_links_and_include_local_edits(summary_enabled):
    from report_agents.company_semantic_review import prior_audit_links

    target='海岳设备有限公司'
    rows,_,old=old_package(target)
    rows.append({**rows[0],'information_id':'S2','text':'另一条曾经查阅、但未定位到正文的材料。'})
    receipt=old['batches'][0]
    contract=receipt['synthesis']['contract']
    stable=receipt['findings'][0]
    second={**stable,'finding_id':'P2','text':'暂未取得该事项的公开披露。',
        'information_ids':[],'content_role':'evidence_gap'}
    findings=[stable,second]
    records=[record_payload(r) for r in rows]
    receipt.update(findings=findings,records_sha256=digest(records),
        input_sha256=digest([VERSION,LEGACY_BODY_POLICY,target,records,findings]),
        semantic_review=passing(json.loads(review_prompt(rows,findings,target).rsplit('资料：\n',1)[1])))
    changed=[stable,{**second,'text':'未发现该事项的公开披露。'}]
    assert prior_audit_links([receipt],rows,changed,target,contract)=={
        'S1':[stable['finding_id'],'P2'],'S2':[]}
    assert prior_audit_links([receipt],rows,[second],target,contract)=={'S2':[]}
    altered_rows=deepcopy(rows)
    altered_rows[0]['text']+='原件发生变化。'
    assert prior_audit_links([receipt],altered_rows,changed,target,contract)=={}


def test_summary_attempt_survives_resume_and_body_is_not_rewritten(summary_enabled):
    rows,outline,previous=old_package();calls=[];receipts=[]
    draft=build_package({'records':rows},'海岳设备有限公司',summary_model(calls),previous,
        receipt_callback=receipts.append,draft_only=True,outline=outline)
    assert len(calls)==1 and draft['batches'][0]['chapter_summary'] and not draft['batches'][0]['accepted']
    done=build_package({'records':rows},'海岳设备有限公司',summary_model(calls),draft,outline=outline)
    assert len(calls)==2 and done['batches'][0]['accepted']


def test_pending_older_draft_does_not_hide_accepted_body(summary_enabled):
    rows,outline,previous=old_package();calls=[]
    pending=deepcopy(previous['batches'][0]);pending['accepted']=False
    pending['findings'][0]['text']='尚未审稿的旧草稿。'
    pending['synthesis']={'contract':pending['synthesis']['contract'],'attempts':{'plan':0}}
    previous['batches'].append(pending)
    out=build_package({'records':rows},'海岳设备有限公司',summary_model(calls),previous,outline=outline)
    assert out['batches'][0]['accepted'] and len(calls)==2
    assert out['findings'][:-1]==previous['findings']


@pytest.mark.parametrize('role',['公司章节小结补写','公司核心事实局部复审','公司核心事实局部修改'])
def test_local_tasks_do_not_inherit_full_chapter_examples(role,monkeypatch):
    import report_agents.company_chapter_agent as module
    monkeypatch.setattr(module,'prompt_contract',lambda *a:pytest.fail('full chapter prompt leaked'))
    agent=module.CompanyChapterAgent(2,SimpleNamespace(target_name='测试公司'),lambda *a,**k:None)
    captured=[]
    agent.invoke(lambda role,prompt,*a:captured.append(prompt),role,'仅处理本次指定内容')
    assert '局部编辑任务' in captured[0] and '仅处理本次指定内容' in captured[0]


def test_summary_sources_and_body_dependency_are_checked():
    rows,c,plan,draft=fixture();body=draft['findings']
    with pytest.raises(ValueError,match='unbound_chapter_summary'):
        summary_finding({'text':'已知结论','information_ids':['new-id']},body,2)
    s=summary_finding(draft['chapter_summary'],body,2)
    changed=deepcopy(body);changed[0]['text']='正文内容发生变化。'
    with pytest.raises(ValueError,match='stale_chapter_summary'):
        validate_draft({'findings':changed+[s]},rows,c)
    with pytest.raises(ValueError,match='duplicate_chapter_summary'):
        validate_draft({'findings':body+[s,s]},rows,c)
    with pytest.raises(ValueError,match='missing_chapter_summary'):
        validate_draft({'findings':body},rows,c)


def test_render_summary_at_end_and_keep_legacy_draft_readable(summary_enabled):
    rows,outline,previous=old_package();out=build_package({'records':rows},'海岳设备有限公司',summary_model([]),previous,outline=outline)
    project=SimpleNamespace(target_name='海岳设备有限公司',company_information_usage_package={'records':rows})
    old=render_compact_chapters(project,{'groups':digest_groups(previous)},outline,{2:''})[2]
    new=render_compact_chapters(project,{'groups':digest_groups(out)},outline,{2:''})[2]
    assert new.startswith(old) and new.count('### 本章小结')==1
    assert new.split('### 本章小结')[1].strip().startswith(out['chapter_summary']['text'])
    assert '[E-123456]' in new.split('### 本章小结')[1]


def test_summary_requirement_comes_from_chapter_configuration():
    for spec in chapters():
        assert chapter_summary_required(spec['chapter'])==(spec['mode']=='research')


def test_removed_summary_reuses_previously_approved_body_without_model(monkeypatch):
    import company_chapters
    with monkeypatch.context() as old_template:
        old_template.setattr(company_chapters,'chapter_summary_required',lambda number:number==2)
        old_template.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','strict_core')
        rows,outline,previous=old_package()
        accepted=build_package({'records':rows},'海岳设备有限公司',summary_model([]),previous,outline=outline)
        assert accepted['chapter_summary']
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','strict_core')
    monkeypatch.setattr(company_chapters,'chapter_summary_required',lambda number:False)
    body=build_package({'records':rows},'海岳设备有限公司',
        lambda *args:pytest.fail('removing a summary must reuse the approved body'),accepted,outline=outline)
    assert body['batches'][0]['accepted']
    assert body['findings']==previous['findings'] and body['chapter_summary'] is None


def test_untrusted_or_changed_body_receipt_cannot_take_summary_only_shortcut(summary_enabled):
    from report_agents.company_semantic_review import reusable_body_review
    rows,outline,previous=old_package();b=previous['batches'][0]
    assert reusable_body_review(b,rows,b['findings'],'海岳设备有限公司')
    assert not reusable_body_review(b,rows,b['findings'],'另一家公司')
    changed=deepcopy(b['findings']);changed[0]['text']='不同正文'
    assert not reusable_body_review(b,rows,changed,'海岳设备有限公司')
    bad=deepcopy(b);bad['policy_sha256']='untrusted'
    assert not reusable_body_review(bad,rows,b['findings'],'海岳设备有限公司')


def test_summary_invented_conclusion_is_repaired_without_rewriting_body(summary_enabled):
    rows,outline,previous=old_package();calls=[];first=[True]
    def invoke(role,prompt):
        calls.append(role);data=json.loads(prompt.rsplit('资料：\n',1)[1]) if '资料：\n' in prompt else json.loads(prompt.rsplit('资料：',1)[1])
        if '小结补写' in role:return json.dumps({'chapter_summary':{'text':'公司已完成独立审计。','information_ids':['S1']}},ensure_ascii=False)
        if '局部修改' in role:
            assert all(f.get('content_role')=='chapter_summary' for f in data['paragraphs'])
            return json.dumps({'replacements':[{'paragraph_id':data['paragraphs'][0]['finding_id'],'text':rows[0]['text'],'information_ids':['S1']}],'additions':[]},ensure_ascii=False)
        answer=passing(data)
        if first[0]:
            first[0]=False;p=answer['paragraphs'][0];p['status']='block'
            answer['issues']=[{'issue_id':'B1','kind':'unsupported_claim','paragraph_ids':[p['paragraph_id']],
                'source_ids':['S1'],'source_meaning':'正文仅确认登记资本','output_meaning':'小结新增独立审计结论','reason':'正文无此事实'}]
        return json.dumps(answer,ensure_ascii=False)
    out=build_package({'records':rows},'海岳设备有限公司',invoke,previous,outline=outline)
    assert out['batches'][0]['accepted'] and len(calls)==4
    assert [f for f in out['findings'] if f.get('content_role')!='chapter_summary']==previous['findings']
    assert out['chapter_summary']['text']==rows[0]['text']


@pytest.mark.parametrize('target',['青禾餐饮有限公司','星川医疗有限公司'])
def test_summary_gap_is_semantically_flagged_and_only_summary_is_repaired(target,summary_enabled):
    rows,outline,previous=old_package(target);calls=[];reviewed=[False]
    def invoke(role,prompt):
        calls.append(role)
        data=json.loads(prompt.rsplit('资料：\n',1)[1]) if '资料：\n' in prompt else json.loads(prompt.rsplit('资料：',1)[1])
        if '小结补写' in role:
            return json.dumps({'chapter_summary':{'text':rows[0]['text']+'部分事项仍有待补足核验。','information_ids':['S1']}},ensure_ascii=False)
        if '局部修改' in role:
            assert all(f.get('content_role')=='chapter_summary' for f in data['paragraphs'])
            return json.dumps({'chapter_summary':{'text':rows[0]['text'],'information_ids':['S1']}},ensure_ascii=False)
        answer=passing(data)
        if not reviewed[0]:
            reviewed[0]=True;pid=data['paragraphs'][0]['paragraph_id']
            answer['summary_delivery_checks'][0]['contains_evidence_gap']=True
            answer['summary_delivery_checks'][0]['reason']='小结混入未确定事项'
            answer['paragraphs'][0]['status']='block'
            answer['issues']=[{'issue_id':'G1','kind':'missing_deliverable','paragraph_ids':[pid],
                'source_ids':['S1'],'source_meaning':'正文已确定资本，缺口可保留在正文','output_meaning':'小结仍列未确定事项','reason':'仅删除小结中的缺口'}]
        return json.dumps(answer,ensure_ascii=False)
    out=build_package({'records':rows},target,invoke,previous,outline=outline)
    assert out['batches'][0]['accepted'] and len(calls)==4
    assert out['findings'][:-1]==previous['findings']
    assert out['chapter_summary']['text']==rows[0]['text']
