import json
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS

import pytest

from company_chapters import VERSION as TEMPLATE_VERSION, outline
from company_flow_state import FlowJournal, CompanyFlowLimit
from company_reading import ReadingIndex, assess_questions
from company_chapter_flow import ChapterFlow
from research_store import ResearchObjectStore
from research_workflow import ResearchWorkflow, WorkflowPaused
from search_results import SearchResults

TARGET='示例制造股份有限公司'


def test_checkpoint_retries_transient_pointer_lock_and_preserves_old_pointer_on_failure(tmp_path,monkeypatch):
    import company_flow_state as module
    journal=FlowJournal(local_store(tmp_path),1,{'target':'另一家企业'})
    journal.save();old=journal.store.get_text(journal.prefix+'/current.json')
    replace=module.os.replace;calls=[];sleeps=[]
    def locked_once(source,target):
        if target.name!='current.json':return replace(source,target)
        calls.append(target)
        if len(calls)==1:raise PermissionError('transient reader lock')
        return replace(source,target)
    monkeypatch.setattr(module.os,'replace',locked_once)
    monkeypatch.setattr(module.time,'sleep',sleeps.append)
    journal.data['stage']='changed';journal.save()
    assert len(calls)==2 and sleeps==[.05]
    assert journal.store.get_text(journal.prefix+'/current.json')!=old
    old=journal.store.get_text(journal.prefix+'/current.json')
    def locked(source,target):
        if target.name!='current.json':return replace(source,target)
        raise PermissionError('persistent lock')
    monkeypatch.setattr(module.os,'replace',locked)
    journal.data['stage']='must not publish'
    with pytest.raises(PermissionError):journal.save()
    assert journal.store.get_text(journal.prefix+'/current.json')==old
    assert len(sleeps)==5
FINANCE=TARGET+'披露2025年度营业收入12.34亿元，经营活动现金流量净额为2.10亿元，数据为本期合并报表口径。'
TEAM=TARGET+'披露张某于2025年5月1日正式担任总经理，曾任某企业技术负责人，董事会已于同日通过聘任决议。'


def source(number=1,text=None):
    return NS(id=number,url=f'https://original.test/report/{number}',title=TARGET+'2025年度报告',
        source_type='filing',content=text or '\n\n'.join([
            '--- PDF page 30 ---\n第六节 财务报告','截至2025年12月31日止年度：',FINANCE,
            '--- PDF page 80 ---\n第七节 董事及高级管理人员',TEAM]),summary='',
        object_key='',credibility_score=90,source_metadata={'content_kind':'full_text','fetch_status':'done',
            'entity_validation':'verified','target':TARGET})


def project(sources=()):
    return NS(id=42,title='测试公司报告',target_name=TARGET,target_type='company',industry='制造业',
        description='',sources=list(sources),artifacts=[],status='draft')


def config(selected=('company.ch06','company.ch07')):
    return {'target_name':TARGET,'company_name':TARGET,'target_type':'company','industry':'制造业',
        'company_template_version':TEMPLATE_VERSION,'focus_modules':list(selected),'as_of_date':'2026-11-03',
        'ai_search_enabled':True,'search_queries':[],'focus_questions':[],'special_requirements':''}


def local_store(tmp_path):
    store=ResearchObjectStore();store.mode='local';store.local_root=tmp_path/'objects';return store


def fake_model(calls):
    def invoke(role,prompt,trace=None,**kwargs):
        calls.append((role,prompt))
        role=role.split('｜')[0]
        if role=='公司全量原文分析 Agent':
            docs=json.loads(prompt.rsplit('资料：\n',1)[1])['originals']
            facts=[];window_reviews=[]
            import re
            for d in docs:
                for w in d['windows']:
                    relevant=False
                    for owner,pattern in [(6,r'[^。\n]*营业收入[^。]*。'),(7,r'[^。\n]*正式担任总经理[^。]*。')]:
                        for match in re.finditer(pattern,w['quote']):
                            relevant=True
                            facts.append({'evidence_id':d['evidence_id'],'window_id':w['window_id'],
                                'quote':match[0],'quote_start':w['start']+match.start(),
                                'chapter':owner,'scope':'group','relevance':'原文明确披露对应事实与期间。'})
                    window_reviews.append({'evidence_id':d['evidence_id'],'window_id':w['window_id'],
                        'disposition':'accepted' if relevant else 'no_relevant_claim','reason':'核对本批原文范围。','missing_fields':[]})
            answer={'decisions':[{'evidence_id':d['evidence_id'],'disposition':'accepted' if any(f['evidence_id']==d['evidence_id'] for f in facts) else 'no_relevant_claim',
                'reason':'只判断给出的原文范围。'} for d in docs],'facts':facts,'window_reviews':window_reviews}
        elif role=='公司本章问题覆盖核对':
            data=json.loads(prompt.rsplit('资料：\n',1)[1])
            answer={'questions':[{'id':q['id'],'status':'answered','support_ids':[data['proofs'][0]['id']],
                'missing_fields':[],'reason':'原文给出对应主体与期间及完整事件状态。'} for q in data['questions']],
                'follow_up_queries':[]}
        elif role=='公司信息逐项用途核对':
            rows=json.loads(prompt.rsplit('信息：\n',1)[1])
            import re
            owner=re.search(r'当前章节：\{"chapter": (\d+)',prompt)
            current=int(owner[1]) if owner else None
            answer={'records':[{'information_id':r['information_id'],'status':'use','chapter':r['chapters'][0],
                'aspect':outline()[r['chapters'][0]-1][1][0],'voice':'公司披露',
                'relevance':'本段保留对应主体和期间的具体事实与限制。'} if current is None or current in r['chapters'] else
                {'information_id':r['information_id'],'status':'defer','reason':'本测试原文只支持另一问题，保留供后续章节复用。'} for r in rows]}
        elif role=='公司交付正文编写':
            rows=json.loads(prompt.rsplit('材料：\n',1)[1].split('\n上一稿',1)[0])
            answer={'findings':[{'finding_id':'p'+str(n),'text':r['text'],'information_ids':[r['information_id']]}
                for n,r in enumerate(rows)]}
        elif role=='公司交付正文独立审稿':
            from report_agents.company_editorial import REVIEW_CRITERIA
            data=json.loads(prompt.rsplit('资料：\n',1)[1])
            answer={'criteria':dict.fromkeys(REVIEW_CRITERIA,True),
                'findings':[{'finding_id':f['finding_id'],'status':'supported','reason':'原文完整支持该陈述。'} for f in data['findings']],
                'information':[{'information_id':r['information_id'],'status':'retained','reason':'本条原文和范围完整保留。',
                    'spans':[{'finding_id':f['finding_id'],'source_excerpt':r['text'],'output_excerpt':f['text']}
                        for f in data['findings'] if r['information_id'] in f['information_ids']]} for r in data['records']],
                'issues':[]}
        else:answer={'status':'pass','issues':[]}
        return json.dumps(answer,ensure_ascii=False)
    return invoke


def flow(tmp_path,monkeypatch,sources=()):
    # Dynamic planner has explicit integration tests; legacy model fixtures do
    # not implement that separate role.
    monkeypatch.setenv('COMPANY_CHAPTER_QUERY_PLANNING_ENABLED','false')
    # These fixtures exercise the retained legacy full-corpus path. The new
    # default progressive path has separate bounded-round tests.
    monkeypatch.setenv('COMPANY_PROGRESSIVE_CHAPTER_ENABLED','false')
    monkeypatch.setenv('COMPANY_EDITORIAL_REVIEW_MODE','legacy')
    store=local_store(tmp_path)
    monkeypatch.setattr('research_store.research_store',store)
    p=project(sources);w=ResearchWorkflow();calls=[];events=[]
    monkeypatch.setattr(w,'_invoke_company_report_editor',fake_model(calls))
    # Collection is deterministic here; live provider validation belongs to
    # the explicit --research runner, never to a unit-test fixture.
    monkeypatch.setattr(w,'collect_structured_sources',lambda *a,**kw:0)
    monkeypatch.setattr(w,'collect_web_sources',lambda *a,**kw:0)
    db=NS(commit=lambda:None,rollback=lambda:None,expire=lambda *a:None)
    return ChapterFlow(w,db,p,config(),events.append),calls,events


def test_risk_synthesis_reuses_verified_checkpoint_and_rechecks_changed_inputs(tmp_path,monkeypatch):
    original=source()
    original.title=TARGET+'关于计提资产减值准备的公告'
    original.url='https://static.cninfo.com.cn/finalpage/2026-04-18/1.PDF'
    original.source_metadata['document_pages']=[
        {'page':1,'text':TARGET+'\n关于计提资产减值准备的公告'},
        {'page':4,'text':'2025 年度，公司信用减值损失和资产减值损失金额合计 363,561,325 元，计入公司 2025 年度利润表，'
             '导致公司 2025 年度合并报表归属于母公司所有者的净利润降低 308,677,124 元。'},
    ]
    original.content='\n'.join(page['text'] for page in original.source_metadata['document_pages'])
    first,calls,_=flow(tmp_path,monkeypatch,[original])
    first.synthesize_risk_chapter()
    assert '363,561,325' in first.sections[11]
    assert not first.project.company_risk_register_diagnostic['errors']

    resumed=ChapterFlow(first.workflow,first.db,project([original]),config())
    resumed.restore()
    render=resumed.writer.render_evidence_chapter
    renders=[]

    def track(*args,**kwargs):
        renders.append(args[1])
        return render(*args,**kwargs)

    monkeypatch.setattr(resumed.writer,'render_evidence_chapter',track)
    resumed.synthesize_risk_chapter()
    assert not renders and not calls
    assert resumed.sections[11]==first.sections[11]

    resumed.sections[11]+='\n未经审查的追加结论。'
    resumed.synthesize_risk_chapter()
    assert renders==[11] and resumed.sections[11]==first.sections[11]

    original.source_metadata['document_pages'][1]['text']=original.source_metadata['document_pages'][1]['text'].replace('363,561,325','364,561,325')
    resumed.synthesize_risk_chapter()
    assert renders==[11,11] and '364,561,325' in resumed.sections[11]
    assert not calls


def test_failed_request_is_not_resent_but_distinct_company_batch_can_run(tmp_path,monkeypatch):
    from report_agents.company_transport import CompanyModelUnavailable
    f,_,_=flow(tmp_path,monkeypatch);calls=[]
    def provider(role,prompt,**kwargs):
        calls.append((role,prompt))
        if prompt=='保留全部原文的失败输入':raise ConnectionError('temporary relay disconnect')
        return '另一个原文批次已完整返回'
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',provider)
    with pytest.raises(CompanyModelUnavailable) as failed:f.invoke('read','保留全部原文的失败输入')
    assert failed.value.attempts==1 and len(calls)==1
    assert f.invoke('read','另一个完整输入')=='另一个原文批次已完整返回'
    assert len(calls)==2 and f.journal.data['metrics']['model_calls']==2
    with pytest.raises(CompanyFlowLimit,match='duplicate_model_request'):f.invoke('read','保留全部原文的失败输入')
    assert len(calls)==2


def test_company_outage_stops_after_two_distinct_inputs_get_the_same_error(tmp_path,monkeypatch):
    from report_agents.company_transport import CompanyModelUnavailable
    f,_,_=flow(tmp_path,monkeypatch);calls=[]
    def provider(role,prompt,**kwargs):calls.append(prompt);raise ConnectionError('temporary relay outage')
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',provider)
    with pytest.raises(CompanyModelUnavailable) as failed:f.invoke('read','第一个原文输入')
    assert failed.value.attempts==1
    with pytest.raises(CompanyFlowLimit,match='repeated_model_error'):f.invoke('read','第二个原文输入')
    with pytest.raises(CompanyFlowLimit,match='repeated_model_error'):f.invoke('read','尚未尝试的第三个输入')
    assert len(calls)==2 and f.journal.data['metrics']['model_calls']==2


@pytest.mark.parametrize('status',[401,402,403,422])
def test_fatal_provider_errors_still_stop_company_batches_immediately(tmp_path,monkeypatch,status):
    from report_agents.company_transport import CompanyModelUnavailable
    f,_,_=flow(tmp_path,monkeypatch);calls=[]
    def provider(role,prompt,**kwargs):
        calls.append(prompt);error=RuntimeError('fatal provider response');error.status_code=status;raise error
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',provider)
    if status==402:
        for prompt in ('第一个完整输入','其他完整输入'):
            with pytest.raises(CompanyFlowLimit,match='provider_balance'):f.invoke('read',prompt)
        assert len(calls)==1
        return
    with pytest.raises(CompanyModelUnavailable) as failed:f.invoke('read','第一个完整输入')
    assert failed.value.attempts==1
    with pytest.raises(CompanyModelUnavailable) as deferred:f.invoke('read','其他完整输入')
    assert deferred.value.attempts==0 and len(calls)==1


def test_long_document_is_located_by_chapter_without_embedding_or_full_prompt():
    noise='\n\n'.join(TARGET+'在本页说明图书馆楼层及服务时间，原件本页不涉及本章所需的具体事实或指标。' for _ in range(200))
    s=source();s.content+='\n\n'+noise;p=project([s]);p.company_research_intake=config()
    reader=ReadingIndex()
    six=reader.select(p,6);seven=reader.select(p,7)
    assert six['diagnostic']['embeddings_created']==seven['diagnostic']['embeddings_created']==0
    text6='\n'.join(w['quote'] for d in six['prepared'][0] for w in d['windows'])
    text7='\n'.join(w['quote'] for d in seven['prepared'][0] for w in d['windows'])
    assert FINANCE in text6
    assert six['diagnostic']['selected_chars']>0
    assert TEAM in text7
    assert seven['diagnostic']['selected_chars']<=len(s.content)
    assert all(st['reading_scope']!='full_native_text' for st in seven['prepared'][1].values())
    assert reader.parsed_sources==1
    assert any(w['physical_page']==80 for w in seven['manifest'])
    assert all(s.content[w['start']:w['start']+len(w['quote'])]==w['quote'] for d in seven['prepared'][0] for w in d['windows'])


def test_query_cache_is_single_flight_scoped_and_preserves_failing_requests(tmp_path):
    j=FlowJournal(local_store(tmp_path),1,{'target':TARGET});calls=[]
    def search():calls.append(1);return SearchResults([{'url':'https://original.test/a'}],audit={'status':'success'})
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:j.query({'query':'same','limit':5},search),range(4)))
    assert len(calls)==1 and sum(reused for _,reused in results)==3
    j.query({'query':'same','limit':6},search);assert len(calls)==2
    def fail():calls.append(1);return SearchResults([],audit={'status':'failed'})
    j.query({'query':'failure'},fail);j.query({'query':'failure'},fail)
    assert len(calls)==4
    j.save();restored=FlowJournal(j.store,1,{'target':TARGET});assert restored.restore()
    _,reused=restored.query({'query':'same','limit':5},search);assert reused and len(calls)==4


def test_reported_model_usage_releases_only_confirmed_reservations(tmp_path,monkeypatch):
    from company_flow_state import fingerprint, CompanyFlowLimit
    monkeypatch.setenv('COMPANY_FLOW_SETTLE_REPORTED_USAGE','true')
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0.04')
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','12288')
    monkeypatch.setenv('COMPANY_FLOW_INPUT_YUAN_PER_MILLION','0.8')
    monkeypatch.setenv('COMPANY_FLOW_OUTPUT_YUAN_PER_MILLION','2.8')
    journal=FlowJournal(local_store(tmp_path),1,{'target':TARGET})
    def reported(role,prompt,trace):
        journal.usage({'stage':role,'input_sha256':fingerprint([role,prompt]),'input_tokens':100,'output_tokens':10})
        return 'ok'
    journal.invoke(reported,'role','one')
    assert journal.run_cost_reserved_yuan==pytest.approx(.000108)
    journal.invoke(lambda *args:'ok','role','unreported')
    assert journal.run_cost_reserved_yuan>.034
    with pytest.raises(CompanyFlowLimit,match='cost_budget_exhausted'):
        journal.invoke(reported,'role','third')


def test_checkpoint_tamper_budget_and_scope_are_not_silent_success(tmp_path,monkeypatch):
    monkeypatch.setenv('COMPANY_FLOW_MAX_MODEL_CALLS','1')
    j=FlowJournal(local_store(tmp_path),1,{'target':TARGET});j.invoke(lambda *a:'ok','role','prompt')
    assert j.invoke(lambda *a:'must not run','role','prompt')=='ok'
    with pytest.raises(CompanyFlowLimit):j.invoke(lambda *a:'must not run','role','new prompt')
    assert j.data['budget_stop_reason']=='model_calls'
    j.save();assert not FlowJournal(j.store,1,{'target':'another'}).restore()
    pointer=json.loads(j.store.get_text(j.prefix+'/current.json'))
    j.store.put_text(pointer['key'],'{}')
    with pytest.raises(ValueError,match='hash_mismatch'):FlowJournal(j.store,1,{'target':TARGET}).restore()


def test_question_completion_requires_known_native_proofs():
    def invalid(role,prompt,trace):
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        return json.dumps({'questions':[{'id':q['id'],'status':'answered','support_ids':['invented']}
            for q in data['questions']]})
    result=assess_questions(7,TARGET,[{'fact':TEAM}],invalid)
    assert not result['complete'] and all(q['status']=='pending_review' for q in result['questions'])


def test_real_chapter_loop_writes_six_before_seven_reusing_the_same_yearbook(tmp_path,monkeypatch):
    f,calls,events=flow(tmp_path,monkeypatch)
    from company_chapter_flow import render_compact_chapters as real_render
    def checked_render(view,digest,*args,**kwargs):
        available={r['information_id'] for r in view.company_information_usage_package['records']}
        assert {i for g in digest['groups'] for i in g.get('information_ids',[])}<=available
        return real_render(view,digest,*args,**kwargs)
    monkeypatch.setattr('company_chapter_flow.render_compact_chapters',checked_render)
    searches=[]
    monkeypatch.setattr(f.workflow,'collect_structured_sources',lambda *a,**kw:0)
    def collect(db,p,*a,**kw):
        searches.append(kw['intake']['focus_modules'])
        if p.sources:return 0
        p.sources.append(source());return 1
    monkeypatch.setattr(f.workflow,'collect_web_sources',collect)
    f.run_chapter(6)
    assert not f.editorials[6]['diagnostic']['pending_information_ids'],[(b['errors'],b.get('attempts')) for b in f.editorials[6]['batches']]
    assert FINANCE in f.sections[6],{'review':f.reads[6],'usage':f.usages[6],'calls':[r for r,p in calls]}
    f.run_chapter(7);assert TEAM in f.sections[7]
    assert not f.editorials[7]['diagnostic']['pending_information_ids']
    assert searches==[['company.ch06'],['company.ch07']]
    roles7=[prompt for role,prompt in calls if role.startswith('公司全量原文分析') and 'company_chapter_07_agent' in role]
    assert roles7==[]  # Shared native reading is reused before chapter 7 writing.
    assert any(b.get('attempts')==0 for b in f.reads[7]['review_receipts'])
    finished=[e['chapter'] for e in events if e.get('label')=='本章正文与核验结果已保存']
    assert finished==[6,7]
    assert f.journal.data['chapters']['6']['initial_search_done']
    assert f.journal.data['chapters']['7']['initial_search_done']


def test_resume_revalidates_receipts_and_does_not_rewrite_unchanged_chapter(tmp_path,monkeypatch):
    f,calls,events=flow(tmp_path,monkeypatch,[source()]);f.run_chapter(7)
    assert not f.editorials[7]['diagnostic']['pending_information_ids']
    p=f.project;w=f.workflow;db=f.db
    resumed=ChapterFlow(w,db,p,config(),events.append);resumed.restore()
    count=len(calls);resumed.run_chapter(7)
    assert len(calls)==count
    assert any(e.get('label')=='复用已核本章正文' for e in events)


def test_default_company_entry_restores_balance_stop_before_research(tmp_path,monkeypatch):
    from company_flow_state import CompanyFlowLimit

    f,_,events=flow(tmp_path,monkeypatch,[source()])
    f.journal.stop_model('company_flow_provider_balance','6','review','known-stop')
    f.journal.save()
    token=f.journal.provider_balance_resume_token()
    def resolve(project,intake,**kwargs):
        assert '_company_balance_resume_token' not in intake
        raise RuntimeError('research_reached_after_recharge_confirmation')
    monkeypatch.setattr(f.workflow,'resolve_business_entity',resolve)
    bare=ChapterFlow(f.workflow,f.db,f.project,config(),events.append)
    with pytest.raises(CompanyFlowLimit,match='provider_balance') as stopped:
        bare.run()
    assert stopped.value.provider_balance_resume_token==token
    confirmed=ChapterFlow(f.workflow,f.db,f.project,{**config(),'_company_balance_resume_token':token},events.append)
    with pytest.raises(RuntimeError,match='research_reached_after_recharge_confirmation'):
        confirmed.run()
    assert not confirmed.journal.provider_balance_resume_token()


@pytest.mark.parametrize('change',['scope','version'])
def test_changed_routing_policy_cannot_reuse_an_entire_finished_chapter(tmp_path,monkeypatch,change):
    f,calls,events=flow(tmp_path,monkeypatch,[source()]);f.run_chapter(7)
    if change=='scope':f.usages[7]['review_scope']={**f.usages[7]['review_scope'],'routing_policy_sha256':'old-policy'}
    else:f.usages[7]['version']='old-routing-version'
    # Both the complete package and its durable step receipts belong to the
    # simulated old policy. A current exact step receipt remains reusable.
    for receipt in f.journal.data.get('routing_step_receipts',{}).values():
        if change=='scope':receipt['review_scope']={**receipt['review_scope'],'routing_policy_sha256':'old-policy'}
        else:receipt['routing_version']='old-routing-version'
    # Old routing decisions cannot be accepted as a package. The identical
    # transport reply may be reused and revalidated under current rules.
    calls.clear();events.clear();f.run_chapter(7)
    assert not any(role.startswith('公司信息逐项用途核对') for role,prompt in calls)
    assert not any(e.get('label')=='复用已核本章正文' for e in events)
    from report_agents.company_information_usage import routing_scope,VERSION
    assert f.usages[7]['review_scope']==routing_scope(f.project) and f.usages[7]['version']==VERSION


def test_unused_chapter_material_is_retained_and_cached_without_outbound_routing(tmp_path,monkeypatch):
    f,calls,_=flow(tmp_path,monkeypatch,[source()]);base=f.workflow._invoke_company_report_editor
    def invoke(role,prompt,trace=None,**kwargs):
        answer=base(role,prompt,trace,**kwargs)
        if role=='公司信息逐项用途核对':
            data=json.loads(answer)
            data['records']=[{'information_id':d['information_id'],'status':'defer',
                'reason':'本条材料不回答本章问题，保留原文供以后按需取用。'} for d in data['records']]
            return json.dumps(data)
        return answer
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',invoke)
    f.run_chapter(6)
    assert f.usages[6]['records'] and not f.usages[6]['outbound_routes']
    assert all(r['state']=='retained_outside_chapter' for r in f.usages[6]['records'])
    before=sum(role=='公司信息逐项用途核对' for role,prompt in calls)
    f.write(6)
    assert sum(role=='公司信息逐项用途核对' for role,prompt in calls)==before
    assert not f.routed_records(7)


@pytest.mark.parametrize('number',range(2,13))
def test_usage_scope_follows_chapter_mode_without_entering_writer(tmp_path,monkeypatch,number):
    from company_chapters import chapter
    f,calls,_=flow(tmp_path,monkeypatch)
    f.sections[number]='existing chapter text';f.reads[number]={}
    monkeypatch.setattr('company_chapter_flow.collect_statements',lambda *a,**kw:[])
    class RelevanceChecked(Exception):pass
    def check_usage(*args,**kwargs):
        expected=number if chapter(number)['mode']=='research' else None
        assert kwargs['current_chapter']==expected
        assert args[1]=={number:'existing chapter text'}
        raise RelevanceChecked()
    monkeypatch.setattr('company_chapter_flow.build_information_usage',check_usage)
    with pytest.raises(RelevanceChecked):f.write(number)
    assert f.sections[number]=='existing chapter text' and not calls


@pytest.mark.parametrize('unresolved',[False,True])
def test_local_unused_material_does_not_block_but_unresolved_review_does(tmp_path,monkeypatch,unresolved):
    extra=TARGET+'的营业收入附页另列图书借阅开放时间。'
    f,calls,_=flow(tmp_path,monkeypatch,[source(text=FINANCE+'\n'+extra)])
    base=f.workflow._invoke_company_report_editor
    def invoke(role,prompt,trace=None,**kwargs):
        answer=base(role,prompt,trace,**kwargs)
        if role=='公司信息逐项用途核对':
            rows=json.loads(prompt.rsplit('信息：\n',1)[1]);result=json.loads(answer)
            unrelated={r['information_id'] for r in rows if '图书借阅' in r['text']}
            result['records']=[d for d in result['records'] if d['information_id'] not in unrelated]
            if not unresolved:
                result['records'] += [{'information_id':iid,'status':'defer',
                    'reason':'图书借阅开放时间不支持本章经营表现判断，保留原文。'} for iid in unrelated]
            return json.dumps(result)
        return answer
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',invoke)
    f.run_chapter(6)
    assert FINANCE in f.sections[6] and extra not in f.sections[6]
    assert any('图书借阅' in r['text'] for r in f.usages[6]['records'])
    assert not f.usages[6]['outbound_routes']
    assert bool(f.usages[6]['diagnostic']['pending_information_ids'])==unresolved
    assert (f.journal.data['chapters']['6']['status']=='pending_review')==unresolved
    if not unresolved:
        f.checkpoint('local_relevance_saved',6)
        restored=ChapterFlow(f.workflow,f.db,f.project,config(),lambda e:None);restored.restore()
        before=len(calls);restored.run_chapter(6)
        assert len(calls)==before


def test_changed_native_body_invalidates_index_and_earlier_chapter_only_when_related(tmp_path,monkeypatch):
    f,calls,_=flow(tmp_path,monkeypatch,[source()]);f.run_chapter(7)
    first=f.reads[7]['input_sha256'];count=len(calls)
    unrelated=source(2,TARGET+'公告公司办公楼的图书借阅开放时间与楼层安排。')
    f.project.sources.append(unrelated);f.run_chapter(7)
    assert len(calls)>count and f.reads[7]['input_sha256']!=first
    assert not f.reads[7]['rejected_selections']
    assert any(st['state']=='reviewed_no_accepted_claim' for st in f.reads[7]['source_review'].values())
    count=len(calls)
    f.run_chapter(7);assert len(calls)==count
    # Same URL/title/metadata, changed original: it cannot reuse a stale index.
    f.project.sources[0].content=f.project.sources[0].content.replace('2025年5月1日','2025年6月1日')
    f.run_chapter(7)
    assert len(calls)>count and f.reads[7]['input_sha256']!=first
    assert '2025年6月1日' in f.sections[7]


def test_search_partial_provider_failure_is_not_frozen_in_cache(tmp_path):
    j=FlowJournal(local_store(tmp_path),1,{'target':TARGET});calls=[]
    def partial():
        calls.append(1)
        return SearchResults([{'url':'https://original.test/a'}],audit={
            'engine_states':{'exa':{'status':'returned'},'tavily':{'status':'failed'}}})
    j.query({'query':'same'},partial);j.query({'query':'same'},partial)
    assert len(calls)==2
    def empty():
        calls.append(1);return SearchResults([],audit={'engine_states':{
            'exa':{'status':'returned','result_count':0},'unconfigured':{'status':'not_configured'}}})
    j.query({'query':'empty'},empty);j.query({'query':'empty'},empty)
    assert len(calls)==3
    # Success is durable before a separate chapter checkpoint.
    restored=FlowJournal(j.store,1,{'target':TARGET});assert restored.restore()
    assert restored.query({'query':'empty'},empty)[1]


def test_platform_reuses_success_and_stops_after_repeated_rejection(tmp_path):
    from company_platform import CompanyPlatformAudit
    j=FlowJournal(local_store(tmp_path),1,{'target':TARGET});p=project();p._company_flow_journal=j
    audit=CompanyPlatformAudit(p,'qcc','fixture-only',{});calls=[]
    def tool(*a,**kw):calls.append(1);return {'rows':[{'name':TARGET}]},'old-session'
    first=audit.call(tool,'url',{},'get_company',{'searchKey':TARGET},session='s1')
    reused=audit.call(tool,'url',{},'get_company',{'searchKey':TARGET},session='s2')
    assert len(calls)==1 and first[1]=='old-session' and reused[1]=='s2'
    audit.call(tool,'url',{},'get_company',{'searchKey':'another'},session='s3')
    assert len(calls)==2
    def fail(*a,**kw):calls.append(1);return {'error':'unauthorized'},'session'
    audit.call(fail,'url',{},'other_tool',{},session='s1')
    restored=FlowJournal(j.store,1,j.scope);assert restored.restore()
    p._company_flow_journal=restored
    with pytest.raises(CompanyFlowLimit,match='company_flow_repeated_collection_error'):
        audit.call(fail,'url',{},'another_tool',{},session='s1')
    assert len(calls)==4
    with pytest.raises(CompanyFlowLimit,match='company_flow_repeated_collection_error'):
        audit.call(fail,'url',{},'third_tool',{},session='s1')
    assert len(calls)==4


def test_web_engine_stops_after_two_distinct_rate_limited_calls(tmp_path):
    import requests

    store=local_store(tmp_path)
    j=FlowJournal(store,1,{'target':TARGET})
    calls=[]
    def rate_limited():
        calls.append(1)
        response=requests.Response()
        response.status_code=429
        response._content=b'{"error":"rate_limited"}'
        raise requests.HTTPError(response=response)
    with pytest.raises(requests.HTTPError):
        j.web_engine({'query':'first'},'bocha',rate_limited)
    j=FlowJournal(store,1,j.scope)
    assert j.restore()
    with pytest.raises(CompanyFlowLimit,match='company_flow_repeated_collection_error'):
        j.web_engine({'query':'second'},'bocha',rate_limited)
    with pytest.raises(CompanyFlowLimit,match='company_flow_repeated_collection_error'):
        j.web_engine({'query':'third'},'bocha',rate_limited)
    assert len(calls)==2


def test_company_platform_concurrent_lookup_uses_one_provider_call(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    journal=FlowJournal(local_store(tmp_path),1,{'target':TARGET})
    started,released=Event(),Event()
    calls=[]
    def execute():
        calls.append(1)
        started.set()
        assert released.wait(5)
        return {'rows':[{'name':TARGET}]},'session'

    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(journal.platform,'qcc','get_company',{'searchKey':TARGET},execute)
        try:
            assert started.wait(5)
            next_call=pool.submit(journal.platform,'qcc','get_company',{'searchKey':TARGET},execute)
        finally:
            released.set()
        assert not first.result(timeout=5)[1]
        assert next_call.result(timeout=5)[1]
    assert len(calls)==journal.data['metrics']['platform_requests']==1


def test_company_platform_timeout_after_send_stays_paused_across_restart(tmp_path):
    from requests.exceptions import ReadTimeout

    journal=FlowJournal(local_store(tmp_path),1,{'target':TARGET})
    def timeout():
        raise ReadTimeout('response timed out')
    with pytest.raises(CompanyFlowLimit,match='uncertain_platform_request'):
        journal.platform('qcc','get_company',{},timeout)
    restored=FlowJournal(journal.store,1,{'target':TARGET})
    assert restored.restore()
    with pytest.raises(CompanyFlowLimit,match='uncertain_platform_request'):
        restored.platform('qcc','get_company',{},lambda:pytest.fail('duplicate outbound request'))
    assert restored.data['metrics']['platform_requests']==1


def test_company_platform_credit_rejection_requires_explicit_recharge_ack(tmp_path):
    journal=FlowJournal(local_store(tmp_path),1,{'target':TARGET})
    with pytest.raises(CompanyFlowLimit,match='platform_balance') as failure:
        journal.platform('xiniu','get_company',{},lambda:({'error':{'code':'Arrearage'}},'session'))
    assert '充值' in failure.value.pause_message
    restored=FlowJournal(journal.store,1,{'target':TARGET})
    assert restored.restore() and restored.provider_balance_resume_token()
    with pytest.raises(CompanyFlowLimit,match='platform_balance'):
        restored.platform('qcc','other_tool',{},lambda:pytest.fail('unacknowledged balance stop'))
    assert restored.confirm_provider_balance(restored.provider_balance_resume_token())
    assert not restored.data['platform_requests_pending']


def test_pause_and_model_budget_keep_native_material_and_checkpoint(tmp_path,monkeypatch):
    f,_,_=flow(tmp_path,monkeypatch,[source()]);f.pause_requested=lambda:True
    with pytest.raises(WorkflowPaused):f.run_chapter(7)
    assert f.project.sources[0].content and f.project.status=='paused'
    restored=FlowJournal(f.store,42,f.journal.scope);assert restored.restore()
    assert restored.data['reads']['7']['source_review']
    assert f.journal.data['metrics']['model_calls']==0
    f.pause_requested=None;f.journal.limits['model_calls']=f.journal.data['metrics']['model_calls']
    with pytest.raises(CompanyFlowLimit):f.invoke('must stop','prompt')
    assert f.project.sources[0].content


def test_failed_question_review_keeps_originals_without_starting_missing_material_search(tmp_path,monkeypatch):
    from report_agents.company_transport import CompanyModelUnavailable
    f,_,events=flow(tmp_path,monkeypatch,[source()])
    blocked={'questions':[{'id':'Q07-1','status':'missing','support_ids':[],'missing_fields':[]}],
        'complete':False,'errors':['CompanyModelUnavailable'],
        'error_diagnostics':[{'category':'connection','retryable':True}],
        'follow_up_queries':[{'question_id':'Q07-1','query':TARGET+' 本来已经取得的资料'}]}
    monkeypatch.setattr('company_chapter_flow.assess_questions',lambda *a,**kw:deepcopy(blocked))
    f.workflow.collect_web_sources=lambda *a,**kw:pytest.fail('failed review is not a real material gap')
    with pytest.raises(CompanyModelUnavailable):f.run_chapter(7)
    assert f.journal.data['metrics']['search_queries']==0 and f.project.sources[0].content
    restored=FlowJournal(f.store,42,f.journal.scope);assert restored.restore()
    assert restored.data['reads']['7']['facts']
    assert restored.data['coverage']['7']['errors']==['CompanyModelUnavailable']
    assert any(e.get('label')=='本章问题核对待重试' and e.get('status')=='warning' for e in events)


@pytest.mark.parametrize('reason',['unauthorized','quota_exceeded','access_denied','tool_unavailable'])
def test_completed_initial_collection_retains_access_gaps_without_replaying_initial_search(tmp_path,monkeypatch,reason):
    f,_,_=flow(tmp_path,monkeypatch,[source()]);web=[]
    def structured(db,p,intake,**kwargs):
        p.company_professional_platform_attempts.extend([
            {'provider':'fixture','tool':'one','status':'failed','reason':reason},
            {'provider':'fixture','tool':'two','status':'not_queried','reason':reason}])
        return 0
    monkeypatch.setattr(f.workflow,'collect_structured_sources',structured)
    monkeypatch.setattr(f.workflow,'collect_web_sources',lambda *a,**kw:web.append(True) or 0)
    f.collect(7);f.collect(7)
    state=f.journal.data['chapters']['7']
    assert len(web)==1 and state['initial_search_done'] is True
    assert state['initial_search_done_status']=='finished_with_gaps'
    receipt=state['search_receipts'][-1]
    assert receipt['status']=='finished_with_gaps' and receipt['platform_attempts'][0]['reason']==reason
    assert f.project.sources[0].content


@pytest.mark.parametrize('reason',['rate_limited','request_failed'])
def test_transient_platform_failure_keeps_initial_collection_retryable(tmp_path,monkeypatch,reason):
    f,_,_=flow(tmp_path,monkeypatch,[source()]);web=[]
    def structured(db,p,intake,**kwargs):
        p.company_professional_platform_attempts.append({'provider':'fixture','tool':'one','status':'failed','reason':reason})
        return 0
    monkeypatch.setattr(f.workflow,'collect_structured_sources',structured)
    monkeypatch.setattr(f.workflow,'collect_web_sources',lambda *a,**kw:web.append(True) or 0)
    f.collect(7);f.collect(7)
    assert len(web)==2 and f.journal.data['chapters']['7']['initial_search_done'] is False
    assert f.journal.data['chapters']['7']['initial_search_done_status']=='retryable_transport_failure'


def test_cleanup_requires_validated_export_and_retry_does_not_research(tmp_path,monkeypatch):
    f,calls,_=flow(tmp_path,monkeypatch,[source()]);a=NS(id=9,artifact_metadata={'delivery_status':'export_failed'})
    with pytest.raises(ValueError,match='cleanup_before'):f.finish_cleanup(a)
    a.artifact_metadata={'delivery_status':'final_candidate','company_delivery_contract':{'delivery_ready':True}}
    f.project.artifacts=[a];f.journal.data.update(status='cleanup_pending',report_artifact_id=9)
    f.journal.save();clean=[]
    monkeypatch.setattr(f.workflow,'_latest_artifact',lambda *a:f.project.artifacts[0])
    monkeypatch.setattr(f.workflow,'_finalize_source_records',lambda *a:clean.append(1) or True)
    result=f.run()
    assert result==([a],0) and clean==[1] and not calls
    assert a.artifact_metadata['temporary_materials_status']=='cleared_after_success'
    assert not (f.store.local_root/f.journal.prefix).exists()


def test_cleanup_failure_keeps_checkpoint_for_retry(tmp_path,monkeypatch):
    f,_,_=flow(tmp_path,monkeypatch,[source()]);a=NS(id=9,artifact_metadata={
        'delivery_status':'final_candidate','company_delivery_contract':{'delivery_ready':True}})
    f.journal.data['report_artifact_id']=9
    monkeypatch.setattr(f.workflow,'_finalize_source_records',lambda *a:False)
    f.finish_cleanup(a)
    assert a.artifact_metadata['temporary_materials_status']=='cleanup_pending'
    restored=FlowJournal(f.store,42,f.journal.scope);assert restored.restore()
    assert restored.data['status']=='cleanup_pending' and f.project.sources[0].content


def test_company_cleanup_deletes_only_server_upload_copies_and_preserves_assets(tmp_path):
    from source_retention import finalize_company_sources
    store=local_store(tmp_path);p=project();server_root=tmp_path/'uploads';folder=server_root/str(p.id)
    folder.mkdir(parents=True);copy=folder/'annual.pdf';copy.write_bytes(b'public-file')
    desktop=tmp_path/'desktop.pdf';desktop.write_bytes(b'user-original')
    key=store.put_text(f'projects/{p.id}/uploads/native.txt',TEAM)
    final_key=store.put_text(f'projects/{p.id}/desktop_report/report.md','final report')
    other_key=store.put_text('projects/43/uploads/native.txt','other project')
    s=source();s.object_key=key;s.source_metadata.update(local_path=str(copy),document_pages=[{'text':TEAM}])
    p.sources=[s]
    assert finalize_company_sources(NS(commit=lambda:None),p,store,server_root)==1
    assert not copy.exists() and desktop.read_bytes()==b'user-original'
    assert not s.content and not s.object_key and s.source_metadata['retention_policy']=='record_only'
    assert 'document_pages' not in s.source_metadata
    assert store.get_text(final_key)=='final report' and store.get_text(other_key)=='other project'


def test_actual_company_entrypoint_dispatches_only_to_new_flow(tmp_path,monkeypatch):
    f,_,_=flow(tmp_path,monkeypatch);seen=[]
    monkeypatch.setattr('proposal_branch.load_context',lambda *a,**kw: {})
    def run(w,db,p,intake,*a):seen.append(intake);return [],0
    monkeypatch.setattr('company_chapter_flow.run_company_chapters',run)
    assert f.workflow.run_project(f.db,f.project,[],[],intake=config())==([],0)
    assert seen[0]['company_template_version']==TEMPLATE_VERSION


def test_two_field_api_reaches_default_collectors_and_resumes_without_resending(tmp_path, monkeypatch):
    import socket
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import research_api
    import research_workflow
    from models import Base, ResearchProject, User
    from web_search import WebSearchProvider

    engine = create_engine('sqlite:///'+(tmp_path/'entry.sqlite').as_posix())
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        db.add(User(id=1, username='company-entry', password_hash='fixture'))
        db.commit()

    def database():
        with sessions() as db:
            yield db

    def account():
        with sessions() as db:
            return db.get(User, 1)

    def offline_transport(method):
        def connect(sock, address):
            if sock.family in {socket.AF_INET, socket.AF_INET6} and address[0] not in {'127.0.0.1', '::1'}:
                pytest.fail('An offline entrypoint test reached a real transport')
            return method(sock, address)
        return connect

    store = local_store(tmp_path)
    for module in ('research_store', 'research_workflow', 'research_api'):
        monkeypatch.setattr(f'{module}.research_store', store)
    monkeypatch.setattr(research_api, 'SessionLocal', sessions)
    monkeypatch.setattr(socket.socket, 'connect', offline_transport(socket.socket.connect))
    monkeypatch.setattr(socket.socket, 'connect_ex', offline_transport(socket.socket.connect_ex))
    monkeypatch.delenv('COMPANY_PROGRESSIVE_CHAPTER_ENABLED', raising=False)
    monkeypatch.setenv('COMPANY_CHAPTER_VECTOR_ENABLED', 'false')
    monkeypatch.setenv('QCC_API_KEY', uuid4().hex)
    workflow = research_api.research_workflow
    code = '91110000600001760P'
    query = TARGET + ' 最新工商登记'
    observations = {'model': [], 'qcc': [], 'web': [], 'before_read': []}

    def model(role, prompt, *args, **kwargs):
        action = role.split('｜')[0]
        packet = json.loads(prompt.rsplit('资料：\n', 1)[1])
        observations['model'].append(action)
        assert packet['target'] == TARGET and packet['chapter'] == 2
        if action == '公司本章检索查询规划':
            return json.dumps({'extensions': []})
        if action == '公司本章阅读取证规划':
            nodes = [n['node_id'] for n in packet['directory']]
            return json.dumps({'read_node_ids': nodes, 'initial_search_required': not nodes,
                               'queries': [], 'platform_routes': [], 'reason': '优先使用已取得的工商原件'})
        if action == '公司本章集中取证计划':
            assert 'qcc_registration' in packet['available_platform_routes']
            return json.dumps({'queries': [{'query': query, 'question_id': 'Q02-1', 'reason': '核实工商登记'}],
                               'platform_routes': ['qcc_registration']})
        pytest.fail(f'Unexpected model stage: {action}')

    def qcc_tool(url, headers, tool, args, **kwargs):
        observations['qcc'].append((tool, dict(args)))
        data = {'公司名称': TARGET, '统一社会信用代码': code, '企业状态': '存续',
                '登记机关': '测试登记机构', '法定代表人': '钱一'}
        return {'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False)}]}, None

    def test_engine(name):
        def lookup(actual_query, *args, **kwargs):
            observations['web'].append((name, actual_query))
            return SearchResults([])
        return lookup

    def stop_after_collection(flow, number, **kwargs):
        assert flow.progressive and number == 2
        assert flow.intake['official_identifier'] == code
        observations['before_read'].append(number)
        raise WorkflowPaused('测试限定到第一章取证，已保存断点')

    monkeypatch.setattr(workflow, '_invoke_company_report_editor', model)
    monkeypatch.setattr(workflow, '_mcp_initialize', lambda *args, **kwargs: (None, True, ''))
    monkeypatch.setattr(workflow, '_mcp_call_tool', qcc_tool)
    web = research_workflow.web_search_provider
    monkeypatch.setattr(web, 'engines', [(name, test_engine(name)) for name in ('tavily', 'bocha')])
    monkeypatch.setattr(web, '_disabled_engines', set())
    monkeypatch.setattr(WebSearchProvider, 'is_configured', staticmethod(lambda name: name in {'tavily', 'bocha'}))
    monkeypatch.setattr(ChapterFlow, 'read', stop_after_collection)

    app = FastAPI()
    app.include_router(research_api.router)
    app.dependency_overrides[research_api.get_db] = database
    app.dependency_overrides[research_api.get_current_user] = account
    creation = str(uuid4())
    with TestClient(app) as client:
        data = {'title': TARGET + '尽调报告', 'target_name': TARGET, 'target_type': 'company',
                'unified_social_credit_code': code, 'creation_request_id': creation}
        created = client.post('/research/projects', json=data)
        assert created.status_code == 200
        pid = created.json()['id']
        stream = f'/research/projects/{pid}/run/stream'
        first = client.post(stream, json={'target_type': 'company', 'company_creation_request_id': creation})
        assert first.status_code == 200 and 'run_started' in first.text
        assert observations['before_read'] == [2], first.text[-2300:]
        marker = json.loads(store.get_text(f'projects/{pid}/company_chapter_flow/current.json'))
        saved = json.loads(store.get_text(marker['key']))
        assert saved['status'] == 'paused'
        with sessions() as db:
            project = db.get(ResearchProject, pid)
            assert any(item.source_type == 'business_database' and code in item.content
                       and item.source_metadata['entity_validation'] == 'verified' for item in project.sources)
        resumed = client.post(stream, json={'target_type': 'company'})
        assert resumed.status_code == 200 and observations['before_read'] == [2, 2], resumed.text[-2300:]
    assert observations['qcc'] == [('get_company_registration_info', {'searchKey': code})]
    assert sorted(observations['web']) == [('bocha', query), ('tavily', query)]
    assert observations['model'][:3] == ['公司本章检索查询规划', '公司本章阅读取证规划', '公司本章集中取证计划']
    assert observations['model'].count('公司本章集中取证计划') == 1


def test_unanswered_selected_questions_block_delivery_even_when_other_gates_pass(tmp_path,monkeypatch):
    from report_agents.company_delivery_contract import assess_delivery
    f,_,_=flow(tmp_path,monkeypatch,[source()]);f.run_chapter(7)
    f.coverage[7]['complete']=False;f.merge()
    contract=assess_delivery(f.project,'\n\n'.join(f.sections.values()))
    assert '第7章必答问题尚未全部核对完成' in contract['errors']


@pytest.mark.parametrize('pause_at_review', [False,True])
def test_full_company_flow_exports_fourteen_sections_and_keeps_raw_on_failed_gate(tmp_path,monkeypatch,pause_at_review):
    monkeypatch.setenv('COMPANY_PROGRESSIVE_CHAPTER_ENABLED','false')
    monkeypatch.setenv('COMPANY_EDITORIAL_REVIEW_MODE','legacy')
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from database import Base
    from models import User,ResearchProject,ResearchSource,ResearchArtifact
    from report_agents.company_delivery_contract import split_sections
    store=local_store(tmp_path)
    monkeypatch.setattr('research_store.research_store',store)
    monkeypatch.setattr('research_workflow.research_store',store)
    monkeypatch.setenv('DOCX_RENDER_QA_ENABLED','false')
    monkeypatch.setenv('RESEARCH_KNOWLEDGE_ARCHIVE_ENABLED','false')
    engine=create_engine('sqlite://');Base.metadata.create_all(engine)
    with Session(engine) as db:
        user=User(username='isolated-test',password_hash='unused');db.add(user);db.flush()
        p=ResearchProject(title='公司逐章集成验收',target_name=TARGET,target_type='company',
            industry='制造业',created_by_id=user.id);db.add(p);db.flush()
        key=store.put_text(f'projects/{p.id}/raw_web/annual.txt',source().content)
        s=source();db.add(ResearchSource(project_id=p.id,title=s.title,url=s.url,content=s.content,
            source_type='filing',object_key=key,source_metadata={**s.source_metadata,'retention_policy':'transient_web_body'}))
        db.commit();w=ResearchWorkflow();calls=[]
        monkeypatch.setattr(w,'_invoke_company_report_editor',fake_model(calls))
        options={**config([]),'ai_search_enabled':False}
        if pause_at_review:
            from company_flow_state import CompanyFlowLimit

            def stop(project,*args,**kwargs):
                project._company_flow_journal.stop_model('company_flow_chapter_calls_limit','8','review','fixture')
                raise CompanyFlowLimit('company_flow_chapter_calls_limit')

            monkeypatch.setattr('report_agents.company_delivery_review.review_delivery_delta',stop)
            monkeypatch.setattr(ResearchWorkflow,'generate_proposal',
                                lambda *args,**kwargs: pytest.fail('Model work continued after the final review stop'))
            monkeypatch.setattr('report_knowledge.sync_report_safely',
                                lambda *args,**kwargs: pytest.fail('Draft was sent to the knowledge queue after the stop'))
            with pytest.raises(CompanyFlowLimit,match='company_flow_chapter_calls_limit') as failure:
                w.run_project(db,p,[],[],intake=options)
            assert failure.value.chapter==8 and p.status=='paused'
            saved=db.query(ResearchArtifact).filter_by(project_id=p.id,artifact_type='desktop_report').one()
            assert set(split_sections(saved.content))==set(range(1,15))
            meta=saved.artifact_metadata
            assert meta['delivery_status']=='review_draft' and meta['requires_human_review']
            assert meta['company_document_review']['status']=='paused'
            assert meta['company_document_review']['stop_reason']=='company_flow_chapter_calls_limit'
            assert meta['knowledge_sync_status']=='deferred'
            assert not meta['company_delivery_contract']['delivery_ready']
            assert store.get_bytes(meta['docx_object_key']).startswith(b'PK') and store.get_text(key)
            assert not db.query(ResearchArtifact).filter_by(project_id=p.id,artifact_type='proposal').count()
            return
        artifacts,added=w.run_project(db,p,[],[],intake=options)
        report=next(a for a in artifacts if a.artifact_type=='desktop_report')
        assert set(split_sections(report.content))==set(range(1,15))
        assert report.artifact_metadata['company_flow_version']=='company-chapter-flow-v1'
        from research_workflow import COMPANY_REPORT_VERSION
        assert report.artifact_metadata['report_pipeline_version']==COMPANY_REPORT_VERSION
        assert report.artifact_metadata['docx_object_key']
        assert report.artifact_metadata['company_delivery_contract']['delivery_ready'] is False
        from report_agents.company_delivery_contract import report_hash
        assert report.artifact_metadata['company_document_review']['report_sha256']==report_hash(report.content)
        assert '待人工复核稿' not in report.content
        assert '相同字节' not in '；'.join(report.artifact_metadata['company_delivery_contract']['errors'])
        assert '重复章节正文' not in report.artifact_metadata.get('quality_warning','')
        assert p.status=='diagnostic' and added==0
        assert p.sources[0].content and store.get_text(key)
        assert (store.local_root/f'projects/{p.id}/company_chapter_flow/current.json').exists()
        assert any(a.artifact_type=='proposal' for a in artifacts)
        resumed=ChapterFlow(w,db,p,w._normalize_intake(p,{**config([]),'ai_search_enabled':False},[],[]))
        resumed.restore();count=len(calls);resumed.run_chapter(7)
        assert len(calls)==count  # Actual final-review receipts remain reusable.


def test_actual_search_adapter_reuses_request_across_chapter_labels(tmp_path,monkeypatch):
    import research_workflow
    j=FlowJournal(local_store(tmp_path),1,{'target':TARGET});calls=[]
    def search(query,**parameters):
        calls.append((query,parameters));return SearchResults([{'url':'https://original.test/a','title':'原文'}],
            audit={'engine_states':{'fixture':{'status':'returned'}}})
    monkeypatch.setattr(research_workflow,'web_search_provider',NS(engines=[('fixture',search)],search=search))
    w=ResearchWorkflow()
    first=w._search_query_items_parallel([{'query':'same public question','module':'company.ch06'}],5,['fixture'],query_cache=j)
    second=w._search_query_items_parallel([{'query':'same public question','module':'company.ch07'}],5,['fixture'],query_cache=j)
    assert len(calls)==1 and first[0][1]==second[0][1]
    assert second[0][0]['company_query_reused'] is True


@pytest.mark.parametrize('identity,expected_reason', [
    ('correct', 'credit_code_match'),
    ('different_code', 'official_credit_code_mismatch'),
    ('different_company', 'enterprise_name_field_mismatch'),
    ('name_only', 'enterprise_name_field_match'),
])
def test_default_collection_uses_credit_code_and_reuses_receipt(
    tmp_path, monkeypatch, identity, expected_reason,
):
    from secrets import token_urlsafe

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from database import Base
    from models import ResearchProject, User

    code = '91110000600001760P'
    other_code = '91110000600001763X'
    target = '用友网络科技股份有限公司'
    query = f'{target} 2025年年度报告'
    url = 'https://static.cninfo.com.cn/finalpage/2026-04-18/1225120765.PDF'
    original = f'{target} 2025年年度报告\n\n公司主体及报告期间已披露。'
    monkeypatch.setenv('COMPANY_PROGRESSIVE_CHAPTER_ENABLED', 'true')
    monkeypatch.setenv('QCC_API_KEY', token_urlsafe(24))
    store = local_store(tmp_path)
    monkeypatch.setattr('research_store.research_store', store)
    monkeypatch.setattr('research_workflow.research_store', store)
    monkeypatch.setattr('company_progressive_reading.plan_collection', lambda *args, **kw: {
        'queries': [{'question_id': 'Q02-1', 'query': query}],
        'platform_routes': ['qcc_registration'],
    })
    monkeypatch.setattr('company_candidate_planning.select_originals', lambda flow, number, batches, **kw: batches)
    search_calls = []
    def search(text, **kwargs):
        search_calls.append(text)
        return SearchResults([{'url': url, 'title': query, 'provider': 'fixture'}],
                             audit={'engine_states': {'fixture': {'status': 'returned'}}})
    monkeypatch.setattr('research_workflow.web_search_provider', NS(
        engines=[('fixture', search)], multi_engine_search=search,
    ))
    fields = {'企业名称': target, '统一社会信用代码': code}
    if identity == 'name_only':
        del fields['统一社会信用代码']
    elif identity == 'different_code':
        fields['统一社会信用代码'] = other_code
    elif identity == 'different_company':
        fields['企业名称'] = '另一家公司的全称股份有限公司'
    sent = []
    def call(url, headers, tool, arguments, **kwargs):
        sent.append((tool, arguments))
        return {'result': {'content': [{'type': 'text', 'text': json.dumps(fields, ensure_ascii=False)}]}}, 'local-session'
    workflow = ResearchWorkflow()
    fetches = []
    def fetch(requested, **kwargs):
        fetches.append(requested)
        return {'status': 'done', 'content': original, 'content_type': 'application/pdf'}
    monkeypatch.setattr(workflow, '_fetch_web_url_with_timeout', fetch)
    monkeypatch.setattr(workflow, '_mcp_initialize', lambda *args, **kw: ('local-session', True, ''))
    monkeypatch.setattr(workflow, '_mcp_call_tool', call)
    monkeypatch.setattr(workflow, '_invoke_company_report_editor',
                        lambda *a, **kw: pytest.fail('offline collection must not send a model request'))
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    intake = {**config(('company.ch02',)), 'target_name': target, 'company_name': target,
              'official_identifier': code.lower()}
    with Session(engine) as db:
        user = User(username='local-pilot', role='user', password_hash='unused')
        db.add(user)
        db.flush()
        company = ResearchProject(title=target, target_name=target, target_type='company', created_by_id=user.id)
        db.add(company)
        db.commit()
        current = ChapterFlow(workflow, db, company, intake)
        assert current.collect(2) == 2
        attempts = current.journal.data['chapters']['2']['search_receipts'][-1]['platform_attempts']
        assert any(row['arguments'].get('searchKey') == code and row.get('company_requirement_ids') for row in attempts)
        web = next(item for item in company.sources if item.url == url)
        assert web.content == original
        assert web.source_metadata['fetch_status'] == 'done'
        by_module = {item.source_metadata['module']: item.source_metadata for item in company.sources
                     if item.source_type == 'business_database'}
        assert 'raw_receipt' in by_module and '公司背景' in by_module
        for metadata in by_module.values():
            assert metadata['entity_validation_reason'] == expected_reason
            assert (metadata['evidence_scope'] == 'target_direct') == (identity in {'correct', 'name_only'})
        if identity in {'different_code', 'different_company'}:
            _, states, _ = current.reader.prepare(company)
            for item in company.sources:
                if item.source_type == 'business_database':
                    assert states[str(item.id)]['state'] == 'entity_subject_quarantined'
        resumed = ChapterFlow(workflow, db, company, intake)
        resumed.restore()
        assert resumed.journal.data['run_id'] == current.journal.data['run_id']
        assert resumed.collect(2) == 0
        assert sent == [('get_company_registration_info', {'searchKey': code})]
        assert search_calls == [query]
        assert fetches == [url]
        assert resumed.journal.data['metrics']['model_calls'] == 0


def test_failed_search_pass_can_retry_on_resume_without_becoming_a_completed_round(tmp_path,monkeypatch):
    f,_,_=flow(tmp_path,monkeypatch)
    monkeypatch.setattr(f.workflow,'collect_structured_sources',lambda *a,**kw:0)
    calls=[]
    def fail(*a,**kw):
        calls.append(1);f.journal.data['metrics']['search_failures']=len(calls);return 0
    monkeypatch.setattr(f.workflow,'collect_web_sources',fail)
    f.run_chapter(6)
    assert f.journal.data['chapters']['6']['initial_search_done'] is False
    f.run_chapter(6)
    assert len(calls)==4  # Initial and concrete question-gap passes retry.


def test_traditional_locator_preserves_native_quotes_and_offsets():
    from opencc import OpenCC
    s=source();s.content=OpenCC('s2t').convert(s.content)
    p=project([s]);p.company_research_intake=config()
    selected=ReadingIndex().select(p,7)
    windows=[w for d in selected['prepared'][0] for w in d['windows']]
    assert windows and any('總經理' in w['quote'] for w in windows)
    assert all(s.content[w['start']:w['start']+len(w['quote'])]==w['quote'] for w in windows)


def test_complete_native_reading_plan_covers_tail_without_claiming_all_is_useful():
    p=project([source(text='\n\n'.join([source().content]+[
        TARGET+f'于2025年设立第{i}号业务服务中心，为当地经销商提供售后支持，公告未列示相关投入金额。'
        for i in range(30)]+[
        TARGET+'于2025年开通经销商专线，向各地经销商提供远程售后服务，公告未披露该项业务的收费金额。']))])
    p.company_research_intake=config();reader=ReadingIndex()
    initial=reader.select(p,6);expanded=reader.select(p,6,expanded=True,gap_terms=['经销商专线'])
    native=sum(len(d['windows']) for d in reader.prepare(p)[0])
    assert native>1
    assert initial['diagnostic']['selected_passages']<=expanded['diagnostic']['selected_passages']==native
    assert expanded['diagnostic']['unread_ranges']=={}
    assert all(st['reviewed_windows']==0 for st in expanded['prepared'][1].values())
    assert any('开通经销商专线' in w['quote'] for d in expanded['prepared'][0] for w in d['windows'])


def test_completed_native_batches_survive_a_later_parser_failure(tmp_path,monkeypatch):
    f,calls,_=flow(tmp_path,monkeypatch,[source()])
    def fail(*a,**kw):raise RuntimeError('simulated parser outage')
    monkeypatch.setattr(f.writer,'render_evidence_chapter',fail)
    with pytest.raises(RuntimeError,match='parser outage'):f.read(7)
    restored=ChapterFlow(f.workflow,f.db,f.project,config());restored.restore()
    assert restored.journal.data['partial_reads']['7']
    count=sum(r.startswith('公司全量原文分析') for r,p in calls)
    restored.read(7)
    assert sum(r.startswith('公司全量原文分析') for r,p in calls)==count


def test_successful_question_batch_cache_survives_a_later_interrupted_input(tmp_path,monkeypatch):
    f,_,_=flow(tmp_path,monkeypatch,[source()])
    good={'input_sha256':'a'*64,'response':{'questions':[]},'error':None}
    def interrupted(*args,receipt_callback=None,**kwargs):
        receipt_callback({'batches':[good]})
        raise RuntimeError('simulated later question interruption')
    monkeypatch.setattr('company_chapter_flow.assess_questions',interrupted)
    with pytest.raises(RuntimeError,match='later question interruption'):f.read(7)
    f.journal.data['partial_coverage']['7']={'batches':[{'input_sha256':'b'*64,'error':{'category':'connection'}}]}
    f.journal.save()
    restored=ChapterFlow(f.workflow,f.db,f.project,config());restored.restore()
    def inspect_saved(*args,**kwargs):
        assert good in kwargs['cached_batches']
        assert good not in args[4].get('batches',[])
        raise RuntimeError('saved exact-input receipt observed')
    monkeypatch.setattr('company_chapter_flow.assess_questions',inspect_saved)
    with pytest.raises(RuntimeError,match='saved exact-input receipt observed'):restored.read(7)


def test_company_uploads_never_embed_even_when_legacy_vector_settings_are_enabled(monkeypatch):
    import research_api
    monkeypatch.setenv('VECTOR_INDEX_UPLOADS','true');monkeypatch.setenv('RESEARCH_LEGACY_RAG_ENABLED','true')
    def forbidden(*a,**kw):raise AssertionError('Company documents must not enter embedding preparation.')
    monkeypatch.setattr(research_api,'_source_text_chunks',forbidden)
    result=research_api._index_source_for_rag(project(),source())
    assert result['vector_indexed'] is False and result['vector_index_reason']=='company_task_local_reading'


@pytest.mark.anyio
async def test_company_pdf_upload_keeps_native_pages_and_skips_overlapping_chunks(tmp_path,monkeypatch,anyio_backend):
    import research_api
    from io import BytesIO
    from starlette.datastructures import UploadFile
    store=local_store(tmp_path);p=project();rows=[]
    monkeypatch.setattr(research_api,'UPLOAD_DIR',tmp_path/'uploads')
    monkeypatch.setattr(research_api,'research_store',store)
    monkeypatch.setattr(research_api,'_merge_upload_identity_into_intake',lambda *a:{})
    def forbidden(*a,**kw):raise AssertionError('Company PDF must use its native page parser.')
    monkeypatch.setattr(research_api,'_lightweight_upload_text',forbidden)
    def native(payload):
        assert payload==b'%PDF-fixture'
        return {'content':'--- PDF page 9 ---\n'+TEAM,'document_pages':[{'page':9,'text':TEAM}],
            'document_extraction':{'complete':True,'extracted_pages':1}}
    monkeypatch.setattr('company_pdf.extract_company_pdf',native)
    db=NS(add=rows.append,commit=lambda:None,refresh=lambda r:setattr(r,'id',1))
    result=await research_api._store_uploaded_research_source(db,p,
        UploadFile(file=BytesIO(b'%PDF-fixture'),filename='native-annual.pdf'),
        source_type='upload',module='company.ch07',credibility_score=90)
    assert result.source_metadata['document_pages']==[{'page':9,'text':TEAM}]
    assert result.source_metadata['vector_index_reason']=='company_task_local_reading'
    assert store.get_text(result.object_key)=='--- PDF page 9 ---\n'+TEAM


def test_large_provider_body_is_stored_once_outside_checkpoint_and_hash_checked(tmp_path):
    j=FlowJournal(local_store(tmp_path),1,{'target':TARGET});body='public original body '*50000
    def execute():return SearchResults([{'url':'https://original.test/a','raw_content':body}],audit={'status':'success'})
    j.query({'query':'large public document'},execute)
    pointer=json.loads(j.store.get_text(j.prefix+'/current.json'))
    assert len(j.store.get_text(pointer['key']))<len(body)/10
    cache=next(iter(j.data['query_cache'].values()))
    assert j.query({'query':'large public document'},execute)[0]['rows'][0]['raw_content']==body
    j.store.put_text(cache['key'],'{}')
    with pytest.raises(ValueError,match='cache_object_hash_mismatch'):
        j.query({'query':'large public document'},execute)


def test_task_budget_stop_is_not_misclassified_as_provider_outage():
    from report_agents.company_transport import bounded_company_invoke
    def stop(*a,**kw):raise CompanyFlowLimit('experiment_budget')
    guarded=bounded_company_invoke(stop,threshold=1,cooldown_seconds=60)
    with pytest.raises(CompanyFlowLimit):guarded('role','prompt')
