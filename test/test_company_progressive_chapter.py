import json
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest
from test_company_chapter_flow import flow, source, TARGET, FINANCE, fake_model
from company_progressive_reading import directory, plan_reading, plan_collection
from company_reading import assess_questions
from research_workflow import WorkflowPaused
from web_search import WebSearchProvider


def progressive_flow(tmp_path, monkeypatch, sources=()):
    f, calls, events = flow(tmp_path, monkeypatch, sources)
    f.progressive = True
    base = fake_model(calls)
    def model(role, prompt, trace=None, **kwargs):
        if '公司本章阅读取证规划' in role:
            p=json.loads(prompt.rsplit('资料：\n',1)[1])
            return json.dumps({'read_node_ids':[n['node_id'] for n in p['directory']],
                'initial_search_required':not p['directory'],'queries':[],'platform_routes':[], 'reason':'按本章问题选原文'})
        if '公司本章集中取证计划' in role:
            p=json.loads(prompt.rsplit('资料：\n',1)[1])
            return json.dumps({'queries':[{'question_id':p['questions'][0]['id'],'query':TARGET+' 最新登记原文',
                'reason':'补登记时点','expected_fields':['登记日期']}],'platform_routes':[]})
        if role.startswith(('公司本章问题覆盖核对','公司本章问题跨批综合核对','公司本章补采计划独立核对')):
            p=json.loads(prompt.rsplit('资料：\n',1)[1])
            return json.dumps({'questions':[{'id':q['id'],'status':'partial','support_ids':[p['proofs'][0]['id']],
                'missing_fields':['最新登记日期'],'reason':'已有事实可写，最新日期尚未取得。',
                'next_step':'向登记机关取得登记档案。'} for q in p['questions']], 'follow_up_queries':[]})
        return base(role,prompt,trace,**kwargs)
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',model)
    return f,calls,events


def test_directory_exposes_question_match_beyond_opening():
    windows=[{'start':0,'end':100,'quote':'一般经营安排。'*20,'window_id':'W1','physical_page':1},
             {'start':100,'end':240,'quote':'其他事项。'*10+'员工激励实际授予已有记录。','window_id':'W2','physical_page':6}]
    node=directory(([{'source_id':'1','source_title':'年度行动方案','original_sha256':'hash',
                      'windows':windows}],{},[]),('激励',))[0]
    assert '激励' not in node['opening_locator']
    assert node['question_locators'][0]['term']=='激励'
    assert node['question_locators'][0]['page']==6
    assert '实际授予' in node['question_locators'][0]['excerpt']


def test_vector_creation_count_does_not_invalidate_same_reading_plan(tmp_path,monkeypatch):
    import embedding
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(1)])
    planner=f.workflow._invoke_company_report_editor
    planning_calls=[]
    def counted(role,prompt,trace=None,**kwargs):
        if '公司本章阅读取证规划' in role:planning_calls.append(role)
        return planner(role,prompt,trace,**kwargs)
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',counted)
    monkeypatch.setenv('COMPANY_CHAPTER_VECTOR_ENABLED','true')
    monkeypatch.setattr(embedding.embedding_service,'get_embeddings',
        lambda texts:[[float(len(text)),1.0] for text in texts])
    first=plan_reading(f,4)
    second=plan_reading(f,4)
    assert first['input_sha256']==second['input_sha256']
    assert len(planning_calls)==1


def test_unanswered_question_reads_new_local_plan_before_closing_round(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(1),source(2,text=FINANCE+' 补充原文')])
    def planner(role,prompt,trace=None,**kwargs):
        packet=json.loads(prompt.rsplit('资料：\n',1)[1])
        sid='2' if packet['phase']=='supplement' else '1'
        return json.dumps({'read_node_ids':[n['node_id'] for n in packet['directory'] if n['source_id']==sid],
            'initial_search_required':False,'queries':[],'platform_routes':[],'reason':'按问题补读原文'})
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',planner)
    passes=[]
    def read(number,**kwargs):
        passes.append(kwargs.get('expanded',False))
        f.reads[number]={'source_review':{},'facts':[]}
        f.coverage[number]={'complete':False,'questions':[{'id':'Q06-1','status':'missing'}]}
    monkeypatch.setattr(f,'read',read)
    monkeypatch.setattr(f,'write',lambda number:f.sections.update({number:'## 6. 财务分析\n\n已保存正文。'}))
    monkeypatch.setattr(f,'persist_chapter_draft',lambda *a,**kw:None)
    monkeypatch.setattr(f,'collect',lambda *a,**kw:0)
    f.run_chapter(6)
    # Program-required candidates may already cover the second original in
    # the first pass, without an extra paid supplement plan.
    assert passes==[False,False]  # final cached pass performs one coverage check
    assert f.progressive_selections[6]['mandatory_node_ids']
    assert f.journal.data['chapters']['6']['round_closed']


def test_unanswered_question_gets_read_budget_before_answered_question(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(1),source(2,text=FINANCE+' 补充原文')])
    f.coverage[6]={'questions':[{'id':'Q06-1','status':'answered'}, {'id':'Q06-2','status':'partial'}]}
    def planner(role,prompt,trace=None,**kwargs):
        packet=json.loads(prompt.rsplit('资料：\n',1)[1])
        nodes={n['source_id']:n for n in packet['directory']}
        return json.dumps({'read_node_ids':[nodes['1']['node_id'],nodes['2']['node_id']],
            'question_node_ids':{'Q06-1':[nodes['1']['node_id']], 'Q06-2':[nodes['2']['node_id']]},
            'initial_search_required':False,'queries':[],'platform_routes':[],'reason':'优先解决未答问题'})
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',planner)
    f.read_char_budget=next(n['chars'] for n in directory(f.reader.prepare(f.project)) if n['source_id']=='2')
    result=plan_reading(f,6,expanded=True)
    assert result['selected_node_ids']==[next(n['node_id'] for n in directory(f.reader.prepare(f.project)) if n['source_id']=='2')]
    assert result['budget_deferred_node_ids']


def test_selected_windows_finish_before_writing_even_when_coverage_says_answered(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    passes=[]
    def read(number,**kwargs):
        passes.append(kwargs)
        f.reads[number]={'source_review':{'1':{'review_windows':1,'reviewed_windows':int(len(passes)>=3)}},'facts':[]}
        f.coverage[number]={'complete':True,'questions':[]}
    monkeypatch.setattr(f,'read',read)
    monkeypatch.setattr(f,'write',lambda number:f.sections.update({number:'## 6. 财务分析\n\n已保存正文。'}))
    monkeypatch.setattr(f,'persist_chapter_draft',lambda *a,**kw:None)
    monkeypatch.setattr(f,'collect',lambda *a,**kw:0)
    f.run_chapter(6)
    assert len(passes)==4
    assert all(p.get('assess') is False for p in passes[:3])
    assert passes[-1]=={'cached_only':True}
    assert f.journal.data['chapters']['6']['round_closed']


def test_fourth_selected_original_is_read_before_first_draft(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(i,text=FINANCE+f' 原文{i}') for i in range(1,5)])
    passes=[];wrote=[]
    def read(number,**kwargs):
        passes.append(kwargs)
        f.reads[number]={'source_review':{'4':{'review_windows':1,
            'reviewed_windows':int(len(passes)>=4)}},'facts':[]}
        f.coverage[number]={'complete':True,'questions':[]}
    monkeypatch.setattr(f,'read',read)
    monkeypatch.setattr(f,'write',lambda number:wrote.append(len(passes)) or
        f.sections.update({number:'## 6. 财务分析\n\n已保存正文。'}))
    monkeypatch.setattr(f,'persist_chapter_draft',lambda *a,**kw:None)
    monkeypatch.setattr(f,'collect',lambda *a,**kw:0)
    f.run_chapter(6)
    assert len(f.progressive_selections[6]['window_ids_by_source'])==4
    assert wrote and wrote[0]==5
    assert all(p.get('assess') is False for p in passes[:4])
    assert passes[4]=={'cached_only':True}


def test_cached_receipts_do_not_trigger_draft_before_selected_reading(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(i,text=FINANCE+f' 原文{i}') for i in range(1,5)])
    f.journal.data['shared_read_receipts']={'saved':{'response':{},'input_sha256':'saved'}}
    passes=[];wrote=[]
    def read(number,**kwargs):
        passes.append(kwargs)
        f.reads[number]={'source_review':{'4':{'review_windows':1,
            'reviewed_windows':int(len(passes)>=4)}},'facts':[{'chapter':6}]}
        f.coverage[number]={'complete':True,'questions':[]}
    monkeypatch.setattr(f,'read',read)
    monkeypatch.setattr(f,'write',lambda number:wrote.append(len(passes)) or
        f.sections.update({number:'## 6. 财务分析\n\n已保存正文。'}))
    monkeypatch.setattr(f,'persist_chapter_draft',lambda *a,**kw:None)
    monkeypatch.setattr(f,'collect',lambda *a,**kw:0)
    f.run_chapter(6)
    assert passes[0]=={'cached_only':True,'assess':False}
    assert wrote and wrote[0]>=4


def test_heading_only_writer_failure_does_not_start_gap_search_or_close_round(tmp_path,monkeypatch):
    f,_,events=progressive_flow(tmp_path,monkeypatch,[source()]);searches=[]
    monkeypatch.setattr(f,'write',lambda number:f.sections.update({number:'## 6. 本章标题\n\n'}))
    monkeypatch.setattr(f,'collect',lambda *a,**kw:searches.append(kw) or 0)
    f.run_chapter(6)
    record=f.journal.data['chapters']['6']
    assert record['status']=='pending_writing' and record['draft_saved'] is False
    assert not record.get('round_closed') and searches==[]
    assert not any(e.get('label')=='本章初稿已保存，开始一次集中补查' for e in events)


def test_completed_native_read_finishes_interrupted_coverage_before_writing(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.journal.data['shared_read_receipts']={'saved':{'response':{},'input_sha256':'saved'}}
    f.journal.data['partial_coverage']={'6':{'batches':[{'input_sha256':'done'}]}}
    f.coverage[6]={'questions':[{'id':'Q06-1','status':'pending_review'}],'errors':[],'complete':False}
    passes=[]
    def read(number,**kwargs):
        passes.append(kwargs)
        f.reads[number]={'source_review':{'1':{'review_windows':1,'reviewed_windows':1}},'facts':[{'chapter':6}]}
        if kwargs.get('assess',True):f.coverage[number]['complete']=True
    def write(number):
        assert f.coverage[number]['complete']
        f.sections[number]='## 6. 主营业务\n\n已核验正文。'
    monkeypatch.setattr(f,'read',read)
    monkeypatch.setattr(f,'write',write)
    monkeypatch.setattr(f,'persist_chapter_draft',lambda *a,**kw:None)
    monkeypatch.setattr(f,'collect',lambda *a,**kw:0)
    f.run_chapter(6)
    assert passes==[{'cached_only':True,'assess':False},{'cached_only':True}]


def test_positive_new_sources_cannot_reopen_gap_round_and_draft_precedes_search(tmp_path,monkeypatch):
    f,model_calls,events=progressive_flow(tmp_path,monkeypatch,[source()]); searches=[]
    def collect(db,p,*args,**kw):
        assert f.journal.data['chapters']['6']['draft_saved']
        assert FINANCE in f.sections[6]
        searches.append({k:deepcopy(v) for k,v in kw['intake'].items() if not k.startswith('_company_query_cache') and not callable(v)})
        p.sources.append(source(len(p.sources)+1)); return 1
    monkeypatch.setattr(f.workflow,'collect_web_sources',collect)
    f.run_chapter(6)
    assert len(searches)==1 and searches[0]['_company_all_web_engines']
    assert all(q['company_all_web_engines'] for q in searches[0]['_company_chapter_query_items'])
    assert f.journal.data['chapters']['6']['round_closed']
    assert f.journal.data['chapters']['6']['gap_search_done_attempted']
    assert FINANCE in f.sections[6]
    before_replay=len(model_calls)
    f.run_chapter(6)
    assert len(searches)==1 and len(model_calls)==before_replay
    f.project.sources.append(source(99)); f.run_chapter(6)
    assert len(searches)==1  # Changed sources refresh writing, not the round allowance.


def test_closed_chapter_reuses_unchanged_originals_after_later_source_addition(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(1),source(2)])
    f.run_progressive_chapter(6,local_only=True)
    chapters=f.journal.data['chapters']
    chapters['6'].update(gap_search_done=True,gap_search_done_attempted=True)
    chapters['7']={'search_receipts':[{'changed_source_ids':['2'],'sources_after':2}]}
    chapters['8']={'search_receipts':[{'changed_source_ids':['3'],'sources_after':3}]}
    f.project.sources.append(source(3))
    before=f.sections[6]

    def replan(*args,**kwargs):
        raise RuntimeError('originals_need_recheck')

    monkeypatch.setattr('company_progressive_reading.plan_reading',replan)
    f.run_progressive_chapter(6)
    assert f.sections[6]==before and chapters['6']['round_closed']

    f.project.sources[0].content=FINANCE+' 更新后的原文。'
    with pytest.raises(RuntimeError,match='originals_need_recheck'):
        f.run_progressive_chapter(6)


@pytest.mark.parametrize('route,valid',[
    ('qcc_people',True),({'route_id':'qcc_people','reason':'核对公开披露'},True),
    ({'route_id':'tyc_people'},False),({'route_id':['qcc_people']},False),
])
def test_collection_accepts_bound_route_objects_without_enabling_disabled_tools(tmp_path,monkeypatch,route,valid):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.disabled_platforms.add('tyc')
    calls=[]
    def model(role,request,trace):
        calls.append(role)
        packet=json.loads(request.rsplit('资料：\n',1)[1])
        assert 'qcc_people' in packet['available_platform_routes']
        return json.dumps({'queries':[{'question_id':'Q07-1','query':'公司任职公告','reason':'补公开来源'}],
                           'platform_routes':[route]})

    monkeypatch.setattr(f,'chapter_invoke',lambda _:model)
    if not valid:
        with pytest.raises(ValueError,match='invalid_chapter_collection_plan'):
            plan_collection(f,7,gap=True)
        return
    plan=plan_collection(f,7,gap=True)
    assert plan['platform_routes']==['qcc_people'] and plan['queries'][0]['query']=='公司任职公告'
    assert plan_collection(f,7,gap=True)==plan
    assert calls==['公司本章集中取证计划']


def test_failed_search_is_attempted_once_and_recorded_not_infinite_retry(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()]); calls=[]
    def fail(*args,**kwargs):calls.append(1);raise ConnectionError('offline')
    monkeypatch.setattr(f.workflow,'collect_web_sources',fail)
    with pytest.raises(ConnectionError):f.run_chapter(6)
    assert FINANCE in f.sections[6]
    f.run_chapter(6)
    assert len(calls)==1 and f.journal.data['chapters']['6']['round_closed']
    assert f.journal.data['chapters']['6']['search_receipts'][0]['status']=='interrupted'


def test_reading_budget_keeps_full_native_directory_and_deferred_ranges(tmp_path,monkeypatch):
    s=source();s.content+='\n\n'+('\n\n'.join('与当前问题无关的完整原文段落。'*100 for _ in range(40)))
    f,_,_=progressive_flow(tmp_path,monkeypatch,[s]); f.read_char_budget=3600
    p=plan_reading(f,6);f.progressive_selections[6]=p
    selected=f.selection(6)
    assert selected['diagnostic']['selected_chars']<=3600
    assert p['budget_deferred_node_ids'] and selected['diagnostic']['unread_ranges']
    assert len(directory(f.reader.prepare(f.project)))>1
    assert s.content.endswith('与当前问题无关的完整原文段落。'*100)


def test_unknown_directory_ids_are_rejected_without_claiming_material_useless(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',lambda *a,**kw:json.dumps(
        {'read_node_ids':['invented'],'initial_search_required':False,'platform_routes':[]}))
    plan=plan_reading(f,6)
    assert plan['response']['unresolved_node_ids']==['invented']
    assert 'invented' not in plan['selected_node_ids']
    assert plan['selected_node_ids'] and plan['mandatory_node_ids']
    assert plan['response']['node_selection_status']=='partial_fallback_to_verified_candidates'


def test_pause_propagates_without_becoming_missing_material():
    def paused(*a):raise WorkflowPaused('pause')
    with pytest.raises(WorkflowPaused):assess_questions(6,TARGET,[{'fact':FINANCE}],paused)


def test_redirected_pdf_html_is_not_successful_pdf(monkeypatch):
    response=NS(url='https://q.stock.sohu.com/',headers={'Content-Type':'text/html'},content=b'<html>navigation</html>',
        history=[NS(url='https://q.stock.sohu.com/newpdf/a.pdf',status_code=302,headers={'Location':'/'})],
        raise_for_status=lambda:None)
    monkeypatch.setattr('web_search.requests.get',lambda *a,**kw:response)
    result=WebSearchProvider()._fetch_url_once('https://q.stock.sohu.com/newpdf/a.pdf',12,30000,'ua','desktop',document_profile='company')
    assert result['status']=='invalid_pdf_response' and not result['content']
    assert result['error']=='pdf_url_returned_html' and not result['pdf_signature_verified']
    assert result['final_url']==response.url and result['redirect_chain'][0]['status_code']==302


def test_html_views_keep_table_cells_and_image_links_without_ocr():
    html='<article><table><tr><th>股东</th><th>比例</th></tr><tr><td>甲公司</td><td>51%</td></tr></table><img src="table.png" alt="股东表"></article>'
    result=WebSearchProvider._html_reading_views(html)
    assert result['raw_html']==html
    assert result['html_tables'][0]['rows'][1][1]['text']=='51%'
    assert result['image_links'][0]['status']=='retained_link_unread_no_ocr'


def test_model_selected_platform_routes_respect_disabled_providers(tmp_path,monkeypatch):
    from company_requirements import selected_platform_tools
    assert selected_platform_tools({'_company_platform_routes':['qcc_registration']},'qcc')=={'get_company_registration_info'}
    assert selected_platform_tools({'_company_platform_routes':['qcc_registration']},'tyc')==set()
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()]);f.disabled_platforms={'tyc','xiniu'}
    assert plan_collection(f,6)['queries'][0]['expected_fields']==['登记日期']


def test_all_engine_round_bypasses_single_provider_preference(tmp_path,monkeypatch):
    from research_workflow import ResearchWorkflow
    from search_results import SearchResults
    import research_workflow
    calls=[]
    monkeypatch.setenv('WEB_SEARCH_PROVIDER','tavily')
    provider=research_workflow.web_search_provider
    def multi(query,**kwargs):
        calls.append(query)
        return SearchResults([{'url':'https://original.test/one','title':'原文'}],
            audit={'engine_states':{'tavily':{'status':'returned'},'bocha':{'status':'returned'}}})
    monkeypatch.setattr(provider,'multi_engine_search',multi)
    monkeypatch.setattr(provider,'search',lambda *a,**k:pytest.fail('must not use single-provider override'))
    rows=ResearchWorkflow()._search_query_items_parallel(
        [{'query':TARGET+'登记','company_all_web_engines':True}],30,['tavily','bocha'])
    assert calls==[TARGET+'登记']
    assert len(rows)==1


def test_company_web_receipt_keeps_single_provider_and_all_engines_distinct(tmp_path,monkeypatch):
    from company_flow_state import FlowJournal
    from research_store import ResearchObjectStore
    from search_results import SearchResults
    import research_workflow

    calls=[]
    store=ResearchObjectStore()
    store.mode='local'
    store.local_root=tmp_path
    journal=FlowJournal(store,1,{'company':TARGET})
    monkeypatch.setenv('WEB_SEARCH_PROVIDER','tavily')
    def results(mode):
        def execute(*args,**kwargs):
            calls.append(mode)
            return SearchResults([{'url':f'https://source.test/{mode}','title':'原文'}],
                                 audit={'status':'success'})
        return execute
    monkeypatch.setattr(research_workflow.web_search_provider,'search',results('single'))
    monkeypatch.setattr(research_workflow.web_search_provider,'multi_engine_search',results('all'))
    workflow=research_workflow.ResearchWorkflow()
    for use_all in (False,True,False,True):
        rows=workflow._search_query_items_parallel([{'query':TARGET+'报告','company_all_web_engines':use_all}],
                                                   5,['tavily','bocha'],query_cache=journal)
        mode='all' if use_all else 'single'
        assert rows[0][1][0]['url']==f'https://source.test/{mode}'
    assert calls==['single','all']


def test_company_multi_engine_search_resumes_only_confirmed_unsent_provider(tmp_path,monkeypatch):
    from company_flow_state import FlowJournal
    from requests.exceptions import ConnectTimeout
    from research_store import ResearchObjectStore
    import research_workflow

    store=ResearchObjectStore()
    store.mode='local'
    store.local_root=tmp_path
    scope={'company':TARGET}
    journal=FlowJournal(store,1,scope)
    provider=WebSearchProvider()
    calls=[]
    def request(name):
        def execute(*args,**kwargs):
            calls.append(name)
            if name=='bocha' and calls.count('bocha')==1:
                raise ConnectTimeout()
            return [{'title':name,'url':f'https://source.test/{name}','content':'原文'}]
        return execute
    monkeypatch.setattr(provider,'engines',[(name,request(name)) for name in ('exa','bocha')])
    monkeypatch.setattr(provider,'is_configured',lambda name:True)
    monkeypatch.setattr(research_workflow,'web_search_provider',provider)
    workflow=research_workflow.ResearchWorkflow()
    def search(checkpoint):
        return workflow._search_query_items_parallel([{'query':TARGET+'报告','company_all_web_engines':True}],
                                                     5,['exa','bocha'],query_cache=checkpoint)[0][1]
    first=search(journal)
    assert [r['title'] for r in first]==['exa'] and first.audit['engine_states']['bocha']['status']=='failed'
    restored=FlowJournal(store,1,scope)
    assert restored.restore()
    second=search(restored)
    assert {r['title'] for r in second}=={'exa','bocha'}
    assert second.audit['engine_request_audits']['exa']['company_engine_reused']
    assert search(restored)==second and calls==['exa','bocha','bocha']
    assert restored.data['metrics']['web_engine_requests']==3


@pytest.mark.parametrize('stop',['timeout','balance'])
def test_company_web_stop_blocks_unscheduled_engines_and_later_queries(tmp_path,monkeypatch,stop):
    from company_flow_state import CompanyFlowLimit, FlowJournal
    from requests import Response
    from requests.exceptions import HTTPError,ReadTimeout
    from research_store import ResearchObjectStore
    import research_workflow

    store=ResearchObjectStore()
    store.mode='local'
    store.local_root=tmp_path
    scope={'company':TARGET}
    journal=FlowJournal(store,1,scope)
    provider=WebSearchProvider()
    calls=[]
    def stop_request(*args,**kwargs):
        calls.append(args[0])
        if stop=='timeout':
            raise ReadTimeout()
        response=Response()
        response.status_code=402
        raise HTTPError(response=response)

    monkeypatch.setattr(provider,'engines',[('exa',stop_request),('bocha',lambda *a:pytest.fail('another engine sent after stop'))])
    monkeypatch.setattr(provider,'is_configured',lambda name:True)
    monkeypatch.setattr(research_workflow,'web_search_provider',provider)
    workflow=research_workflow.ResearchWorkflow()
    queries=[{'query':q,'company_all_web_engines':True} for q in ('第一条','第二条','第三条')]
    reason='uncertain_web_request' if stop=='timeout' else 'web_balance'
    with pytest.raises(CompanyFlowLimit,match=reason):
        workflow._search_query_items_parallel(queries,5,['exa','bocha'],query_cache=journal)
    restored=FlowJournal(store,1,scope)
    assert restored.restore()
    with pytest.raises(CompanyFlowLimit,match=reason):
        workflow._search_query_items_parallel([{'query':'新的检索','company_all_web_engines':True}],
                                              5,['exa','bocha'],query_cache=restored)
    assert (calls,restored.data['metrics']['web_engine_requests'])==(['第一条'],1)
    assert bool(restored.provider_balance_resume_token())==(stop=='balance')


def test_failed_coverage_is_pending_review_not_absent_material():
    def fail(*args):raise ConnectionError('disconnected')
    result=assess_questions(6,TARGET,[{'fact':FINANCE}],fail)
    assert result['errors']
    assert all(q['status']=='pending_review' and not q['missing_fields'] for q in result['questions'])


def test_cached_only_partial_recovery_can_write_before_coverage_calls(tmp_path,monkeypatch):
    f,calls,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.read(6)
    assert f.journal.data['shared_read_receipts']
    f.coverage.clear()
    calls.clear()
    f.read(6,cached_only=True,assess=False)
    assert f.coverage[6]['questions'][0]['status']=='pending_review'
    assert not any(role.startswith('公司本章问题覆盖核对') for role,_ in calls)
    f.write(6)
    assert FINANCE in f.sections[6]


def test_cold_read_pass_caps_new_batches_and_retains_the_unread_tail(tmp_path,monkeypatch):
    s=source(text='\n\n'.join(FINANCE+'\n'+('完整上下文原句。'*70) for _ in range(50)))
    f,calls,_=progressive_flow(tmp_path,monkeypatch,[s]);f.read_char_budget=100000
    monkeypatch.setenv('COMPANY_CHAPTER_NEW_READ_BATCHES','2')
    f.read(6,assess=False)
    actual=[r for r,p in calls if r.startswith('公司全量原文分析')]
    assert len(actual)<=2
    review=f.reads[6]
    assert review['diagnostic']['review_batches']>2
    assert review['facts']
    assert any(s.get('unread_ranges') for s in review['source_review'].values())
    assert any(r.get('error')=='deferred_unread_batch' for r in review['review_receipts'])


def test_chapter_audit_does_not_reattach_entire_long_original():
    from report_agents.company_editorial_context import make_evidence_context
    s=source(text='原文完整背景。'*4000+FINANCE)
    row={'information_id':'I-known','text':FINANCE,'context':{'chapter_question_owner':6,'context_quote':FINANCE},
        'provenance':[{'source_id':1,'source_url':s.url,'original_offset':s.content.index(FINANCE)}]}
    scoped=make_evidence_context([row],[s])['sources'][0]
    assert scoped['visible_scope']=='bounded_native_excerpts'
    assert 'complete_original' not in scoped
    assert scoped['native_excerpts'][0]['native_context']==FINANCE
    assert s.content.endswith(FINANCE)


def test_same_directory_initial_plan_reuses_after_reading_progress(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    first=plan_reading(f,6)
    f.coverage[6]={'questions':[{'id':'Q06-1','status':'partial','reason':'新增阅读结果'}]}
    monkeypatch.setattr(f.workflow,'_invoke_company_report_editor',lambda *a,**kw:pytest.fail('same initial directory must reuse navigation'))
    assert plan_reading(f,6)['input_sha256']==first['input_sha256']


def test_pending_preview_is_not_overwritten_by_heading_only_accepted_section(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    saved=[]
    f.db=NS(add=lambda *a:None,commit=lambda:None)
    def save(db,project,kind,title,text,meta):
        saved.append((text,meta));return NS(id=1)
    monkeypatch.setattr(f.workflow,'save_artifact',save)
    f.sections[6]='## 财务分析'
    f.journal.data['chapters']['6']={'status':'pending_review'}
    f.journal.data['draft_previews']={'6':{'text':FINANCE,'review_status':'pending_review'}}
    f.persist_chapter_draft(6)
    assert saved[0][0]==FINANCE
    assert saved[0][1]['narrative_review_status']=='pending_review'
    assert not saved[0][1]['full_report_accepted']
    assert f.sections[6]=='## 财务分析'


def test_restored_preview_uses_one_evidence_generation(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.read(6);f.write(6)
    saved=f.journal.data['partial_editorials']['6']
    current=deepcopy(saved)
    old=deepcopy(next(b for b in saved if b.get('findings')))
    old['draft_generation']='historical-input'
    old['input_sha256']='historical-batch'
    f.journal.data['partial_editorials']['6']=[old]+current
    f.restore_draft_preview(6)
    assert f.journal.data['draft_previews']['6']['text'].count(FINANCE)==1


def test_recovered_first_draft_goes_to_gap_without_second_initial_read(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.read(6)
    read=f.read;passes=[]
    def tracked(number,**kwargs):
        passes.append(kwargs.get('cached_only',False));return read(number,**kwargs)
    monkeypatch.setattr(f,'read',tracked)
    monkeypatch.setattr(f,'collect',lambda *a,**kw:0)
    f.run_chapter(6)
    assert passes==[True]
    assert FINANCE in f.sections[6]


def test_interrupted_writer_finishes_same_evidence_before_any_new_read(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.read(6);f.write(6)
    f.journal.data['chapters']['6']['status']='partial_draft'
    monkeypatch.setattr(f,'read',lambda *a,**kw:pytest.fail('finish persisted draft before adding evidence'))
    monkeypatch.setattr(f,'collect',lambda *a,**kw:0)
    f.run_chapter(6)
    assert FINANCE in f.sections[6]


@pytest.mark.parametrize('number',[6,7,9])
def test_budget_interruption_resumes_exact_saved_writer_before_planning(tmp_path,monkeypatch,number):
    from report_agents.company_editorial import record_payload
    from report_agents.company_semantic_review import digest

    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.read(number)
    rows=[{'information_id':'saved','text':'已核实的原文事实','decision':{'status':'use'}}]
    f.usages[number]={'records':rows}
    f.journal.data['chapters'].setdefault(str(number),{}).update(status='pending_selected_reading')
    f.journal.data.setdefault('partial_editorials',{})[str(number)]=[{
        'input_sha256':'saved-writer-input',
        'records_sha256':digest([record_payload(r) for r in rows]),
        'synthesis':{'bounded_sections':{'已有小节':{'draft':{}}}}}]

    def forbidden(*args,**kwargs):
        pytest.fail('a source-bound writer checkpoint must resume before planning, search, or reading')

    calls=[]
    def write(chapter,**options):
        calls.append((chapter,options))
        f.editorials[chapter]={'batches':[{'errors':['chapter_synthesis_failed:WorkflowPaused']}]}

    monkeypatch.setattr('company_progressive_reading.plan_reading',forbidden)
    monkeypatch.setattr(f,'read',forbidden)
    monkeypatch.setattr(f,'collect',forbidden)
    monkeypatch.setattr(f,'write',write)
    f.run_progressive_chapter(number)
    assert calls==[(number,{'reuse_saved_usage':True,'resume_open_editorial':True})]


def test_closed_pending_review_is_not_reused_as_completed_chapter(tmp_path,monkeypatch):
    from company_flow_state import fingerprint
    from company_progressive_reading import VERSION as RESEARCH_VERSION
    from report_agents.company_editorial import editorial_policy_fingerprint,record_payload
    from report_agents.company_evidence import source_body
    from report_agents.company_information_usage import routing_scope

    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()]);f.read(6);f.write(6)
    record=f.journal.data['chapters']['6']
    record.update(status='pending_review',round_closed=True,research_policy=RESEARCH_VERSION,
        settled_sources_sha256=fingerprint([(str(s.id),fingerprint(source_body(s))) for s in f.project.sources]),
        settled_policy_sha256=fingerprint([RESEARCH_VERSION,routing_scope(f.project),editorial_policy_fingerprint()]),
        settled_dependency_sha256=fingerprint([record_payload(r) for r in f.routed_records(6)]))
    def reached(*args,**kwargs):raise RuntimeError('pending_review_must_continue')
    monkeypatch.setattr('company_progressive_reading.plan_reading',reached)
    with pytest.raises(RuntimeError,match='pending_review_must_continue'):f.run_chapter(6)


def test_editorial_rules_change_revalidates_saved_evidence_without_reopening_research(tmp_path,monkeypatch):
    from company_flow_state import fingerprint
    from company_progressive_reading import VERSION as RESEARCH_VERSION
    from report_agents.company_editorial import record_payload
    from report_agents.company_evidence import source_body

    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()]);f.read(6);f.write(6)
    record=f.journal.data['chapters']['6']
    record.update(status='written_with_gaps',round_closed=True,research_policy=RESEARCH_VERSION,
        gap_search_done_attempted=True,settled_policy_sha256='former editorial rules',
        settled_sources_sha256=fingerprint([(str(s.id),fingerprint(source_body(s))) for s in f.project.sources]),
        settled_dependency_sha256=fingerprint([record_payload(r) for r in f.routed_records(6)]))
    calls=[]

    def refresh(number,*,reuse_saved_usage):
        assert reuse_saved_usage
        calls.append(number)
        record['status']='pending_review' if len(calls)==1 else 'written_with_gaps'

    def forbidden(*args,**kwargs):
        pytest.fail('editorial refresh must not plan, read or collect settled research')

    monkeypatch.setattr(f,'write',refresh)
    monkeypatch.setattr(f,'read',forbidden)
    monkeypatch.setattr(f,'collect',forbidden)
    monkeypatch.setattr('company_progressive_reading.plan_reading',forbidden)
    f.run_chapter(6)
    assert record['editorial_refresh_pending'] and record['settled_policy_sha256']=='former editorial rules'
    f.run_chapter(6)
    assert calls==[6,6] and record['round_closed']
    assert 'editorial_refresh_pending' not in record and record['settled_policy_sha256']!='former editorial rules'
    f.run_chapter(6)
    assert calls==[6,6]


def test_policy_change_reuses_compatible_settled_semantic_receipt(tmp_path,monkeypatch):
    from company_flow_state import fingerprint
    from company_progressive_reading import VERSION as RESEARCH_VERSION
    from company_chapters import outline
    from report_agents.company_chapter_synthesis import contract_for
    from report_agents.company_editorial import record_payload
    from report_agents.company_evidence import source_body

    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()]);f.read(6);f.write(6)
    record=f.journal.data['chapters']['6']
    record.update(status='written_with_gaps',round_closed=True,research_policy=RESEARCH_VERSION,
        gap_search_done_attempted=True,settled_policy_sha256='former editorial rules',
        settled_sources_sha256=fingerprint([(str(s.id),fingerprint(source_body(s))) for s in f.project.sources]),
        settled_dependency_sha256=fingerprint([record_payload(r) for r in f.routed_records(6)]))
    editorial=f.editorials[6]
    editorial['review_mode']='company-core-semantic-v1'
    editorial['batches'][0].update(accepted=True,synthesis={
        'contract':contract_for(6,outline(),f.project.target_name,f.project._company_chapter_agents),
    })
    original=f.sections[6]
    checked=[]

    def compatible(package,rows,target):
        assert package is editorial and rows and target==f.project.target_name
        checked.append(target)
        return []

    def forbidden(*args,**kwargs):
        pytest.fail('a revalidated chapter must not be rewritten or researched again')

    monkeypatch.setattr('report_agents.company_semantic_review.package_errors',compatible)
    monkeypatch.setattr('report_agents.company_semantic_review.reconcile_core_findings',lambda findings,*args:findings)
    monkeypatch.setattr('company_progressive_reading.plan_reading',forbidden)
    monkeypatch.setattr(f,'write',forbidden)
    monkeypatch.setattr(f,'read',forbidden)
    monkeypatch.setattr(f,'collect',forbidden)
    f.run_chapter(6)
    assert len(checked)==1 and record['settled_policy_sha256']!='former editorial rules'
    assert record['status']=='written_with_gaps' and f.sections[6]==original


def test_cached_draft_reads_pending_selected_originals_before_gap_search(tmp_path,monkeypatch):
    f,calls,_=progressive_flow(tmp_path,monkeypatch,[source()]);f.read(6)
    calls.clear()
    original=f.read;passes=[]
    def read(number,**kwargs):
        cached=kwargs.get('cached_only',False);passes.append(cached)
        result=original(number,**kwargs)
        if len(passes)==1 or (not cached and passes.count(False)==1):
            state=next(st for st in f.reads[number]['source_review'].values() if st.get('review_windows'))
            state['reviewed_windows']=0
        return result
    def collect(*a,**kw):
        assert passes==[True,False,False,True]
        assert FINANCE in f.sections[6]
        return 0
    monkeypatch.setattr(f,'read',read);monkeypatch.setattr(f,'collect',collect)
    f.run_chapter(6)
    assert sum(role.startswith('公司本章问题覆盖核对') for role,_ in calls)<=1
    assert f.journal.data['chapters']['6']['selected_read_complete_sha256']
    f.run_chapter(6)
    assert passes==[True,False,False,True]


def test_failed_platform_receipt_is_saved_when_project_requirements_are_none(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch);f.project.company_research_requirements=None
    saved=[]
    db=NS(query=lambda *a:NS(filter=lambda *a:NS(first=lambda:None)),add=saved.append,commit=lambda:None)
    assert f.workflow._save_structured_source(db,f.project,'qcc','raw_receipt','平台失败回执',
        '{"error":"quota"}',{'target':TARGET,'tool':'test_tool','collection_failure':'quota'},
        intake={**f.intake,'target_type':'company'})
    assert saved[0].source_metadata['collection_failure']=='quota'
    assert saved[0].source_metadata['company_requirement_ids']==[]


def test_budget_exhaustion_during_collection_is_interrupted_not_finished(tmp_path,monkeypatch):
    from company_flow_state import CompanyFlowLimit
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    def exhausted(*args,**kwargs):
        f.journal.data['budget_stop_reason']='elapsed_seconds'
        raise CompanyFlowLimit('company_flow_time_budget_exhausted')
    monkeypatch.setattr(f.workflow,'collect_web_sources',exhausted)
    with pytest.raises(CompanyFlowLimit):f.run_chapter(6)
    state=f.journal.data['chapters']['6']
    assert state['gap_search_done_status']=='interrupted_budget'
    assert not state['gap_search_done_attempted']
    assert not any(state['search_receipts'][-1]['request_deltas'].values())
    assert state['search_receipts'][-1]['budget_stop_reason']=='elapsed_seconds'
    assert not state.get('round_closed')


def test_parallel_search_propagates_budget_before_provider_call(monkeypatch):
    from company_flow_state import CompanyFlowLimit
    from research_workflow import ResearchWorkflow,web_search_provider
    class Exhausted:
        def query(self,*args):raise CompanyFlowLimit('company_flow_time_budget_exhausted')
    calls=[]
    monkeypatch.setattr(web_search_provider,'search',lambda *a,**k:calls.append(1))
    with pytest.raises(CompanyFlowLimit):
        ResearchWorkflow()._search_query_items_parallel([{'query':'specific missing date'}],3,[],query_cache=Exhausted())
    assert not calls


def test_structured_collector_propagates_budget_without_false_transport_failure(monkeypatch):
    from types import SimpleNamespace
    from company_flow_state import CompanyFlowLimit
    from research_workflow import ResearchWorkflow
    w=ResearchWorkflow();calls=[]
    def exhausted(*a,**k):raise CompanyFlowLimit('company_flow_time_budget_exhausted')
    monkeypatch.setattr(w,'_collect_qcc_sources',exhausted)
    monkeypatch.setattr(w,'_collect_tyc_sources',lambda *a,**k:calls.append(1) or 0)
    with pytest.raises(CompanyFlowLimit):
        w.collect_structured_sources(None,SimpleNamespace(target_type='company',target_name='Example',title='Example',description='',industry=''),
            {'target_type':'company','target_name':'Example','_company_chapter_pass':True})
    assert not calls


def test_expired_budget_does_not_consume_collection_round(tmp_path,monkeypatch):
    from company_flow_state import CompanyFlowLimit
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.journal.started-=f.journal.limits['elapsed_seconds']+1
    with pytest.raises(CompanyFlowLimit):f.collect(6,gap=True)
    assert not f.journal.data['chapters']['6'].get('gap_search_done_attempted')
    assert f.journal.data['metrics']['search_queries']==0


def test_platform_budget_is_not_recorded_as_provider_transport_failure():
    from types import SimpleNamespace
    from company_flow_state import CompanyFlowLimit
    from company_platform import CompanyPlatformAudit
    class Exhausted:
        def platform(self,*args):raise CompanyFlowLimit('company_flow_time_budget_exhausted')
    project=SimpleNamespace(_company_flow_journal=Exhausted(),company_professional_platform_attempts=[])
    audit=CompanyPlatformAudit(project,'qcc','test-credential',{})
    with pytest.raises(CompanyFlowLimit):audit.call(None,'https://example.invalid',{},'registration',{})
    assert not project.company_professional_platform_attempts
    assert not audit.stop_reason


@pytest.mark.parametrize('error,status',[
    ('chapter_synthesis_failed:ValueError','pending_writing'),
    ('semantic_review_failed:ValueError','pending_review'),
])
def test_synthesis_failure_stops_before_expanding_reading(tmp_path,monkeypatch,error,status):
    f,calls,events=progressive_flow(tmp_path,monkeypatch,[source(1)])
    def failed_write(number):
        f.editorials[number]={'batches':[{'errors':[error]}]}
    monkeypatch.setattr(f,'write',failed_write)
    f.run_progressive_chapter(2)
    assert f.journal.data['chapters']['2']['status']==status
    assert not any(e.get('label')=='本章已有原文补读' for e in events)
    assert not any('公司本章集中取证计划' in role for role,_ in calls)


@pytest.mark.parametrize('number',[2,3,4,5,6,9])
def test_pending_synthesis_resumes_without_reopening_reading(tmp_path,monkeypatch,number):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(1)])
    f.read(number,assess=False)
    f.journal.data['chapters'].setdefault(str(number),{}).update(status='pending_writing',draft_saved=False)
    f.journal.data.setdefault('partial_editorials',{})[str(number)]=[{'input_sha256':'source-bound',
        'information_ids':[],'findings':[],'synthesis':{'plan':{'saved':'paid'}}}]
    f.journal.data['shared_read_receipts']={'saved':{'response':{}}}
    monkeypatch.setattr(f,'read',lambda *a,**k:pytest.fail('reopened reading before saved writer'))
    wrote=[]
    def fail(number):
        wrote.append(number)
        f.editorials[number]={'batches':[{'errors':['chapter_synthesis_failed:ValueError']}]}
    monkeypatch.setattr(f,'write',fail)
    f.run_progressive_chapter(number)
    assert wrote==[number]
    assert f.journal.data['chapters'][str(number)]['status']=='pending_writing'


def test_cached_read_does_not_rethrow_old_question_failure_before_retry(tmp_path,monkeypatch):
    f,calls,events=progressive_flow(tmp_path,monkeypatch,[source(1)])
    f.read(2,assess=False)
    f.coverage[2]={'questions':[{'id':'Q02-1','status':'pending_review'}],'errors':['ValueError']}
    f.read(2,cached_only=True,assess=False)
    assert f.coverage[2]['errors']==['ValueError']
    f.read(2,cached_only=True,assess=True)
    assert not f.coverage[2].get('errors')


@pytest.mark.parametrize('scope_changed',[False,True])
def test_pending_question_coverage_resumes_after_selected_originals_are_saved(tmp_path,monkeypatch,scope_changed):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(1)])
    f.read(5,assess=False)
    saved=f.reads[5]
    plan=f.progressive_selections[5]
    assert all(s['reviewed_windows']==s['review_windows'] for s in saved['source_review'].values())
    if scope_changed:
        f.coverage[5]['questions'][0]['question']+='旧版范围。'
    else:
        f.journal.data.setdefault('pending_question_coverage',{})['5']=True
    monkeypatch.setattr(f,'read',lambda *a,**k:pytest.fail('completed originals must be reused'))
    monkeypatch.setattr(f,'collect',lambda *a,**k:pytest.fail('completed originals must not be recollected'))
    calls=[]
    def assess(number,review):
        assert number==5 and review is saved and f.progressive_selections[5]==plan
        calls.append('remaining coverage')
    def write(number):
        calls.append('delivery')
        f.editorials[number]={'batches':[{'errors':['semantic_review_failed:ValueError']}]}
    monkeypatch.setattr(f,'assess_reading',assess)
    monkeypatch.setattr(f,'write',write)
    f.run_progressive_chapter(5,local_only=True)
    assert calls==['remaining coverage','delivery']


def test_semantic_preview_restore_keeps_gap_aspects_and_summary_position(tmp_path,monkeypatch):
    from company_chapters import outline
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()]);f.read(6);f.write(6)
    rows=[r for r in f.usages[6]['records'] if r['decision']['status']=='use'];assert rows
    aspects=outline()[5][1];iid=rows[0]['information_id']
    findings=[{'finding_id':'gap','aspect':aspects[0],'content_role':'evidence_gap',
        'text':'本次核验片段未提供该项直接评价资料。','information_ids':[]},
        {'finding_id':'body','aspect':aspects[1],'text':FINANCE,'information_ids':[iid]},
        {'finding_id':'summary','aspect':'本章小结','content_role':'chapter_summary','text':'据公司披露，已有相关业务数据。','information_ids':[iid]}]
    from report_agents.company_chapter_synthesis import body_key
    findings[-1]['summary_of_sha256']=body_key(findings[:-1])
    f.journal.data['partial_editorials']['6']=[{'input_sha256':'one-generation','draft_generation':'one',
        'review_mode':'company-core-semantic-v1','aspect':'核心事实语义审稿','chapter':6,
        'information_ids':[r['information_id'] for r in rows],'findings':findings}]
    f.restore_draft_preview(6)
    text=f.journal.data['draft_previews']['6']['text']
    assert '### '+aspects[0] in text and '本次核验片段未提供' in text
    assert '### '+aspects[1] in text
    assert text.index('### 本章小结')>text.index('### '+aspects[1])


def test_settled_local_draft_can_execute_missing_external_gap_round_without_reading_again(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.run_progressive_chapter(6,local_only=True)
    record=f.journal.data['chapters']['6']
    assert record['round_closed'] and not f.coverage[6]['complete']
    assert not record.get('gap_search_done_attempted')
    f.intake.update(ai_search_enabled=True,focus_modules=['company.ch06'])
    before=f.sections[6]
    runs=[]
    def collect(number,*,gap=False):
        assert gap and number==6
        runs.append(number)
        record['gap_search_done_attempted']=True
        return 0
    def forbidden(*args,**kwargs):
        pytest.fail('unchanged chapter must resume directly at supplemental search')
    monkeypatch.setattr(f,'collect',collect)
    monkeypatch.setattr(f,'read',forbidden)
    monkeypatch.setattr(f,'write',forbidden)
    monkeypatch.setattr('company_progressive_reading.plan_reading',forbidden)
    f.run_progressive_chapter(6)
    assert f.sections[6]==before and runs==[6]
    f.run_progressive_chapter(6)
    assert runs==[6]


def test_interrupted_gap_read_resumes_saved_windows_without_a_second_search(tmp_path, monkeypatch):
    f, _, _ = progressive_flow(tmp_path, monkeypatch, [source()])
    f.run_progressive_chapter(6, local_only=True)
    f.intake.update(ai_search_enabled=True, focus_modules=['company.ch06'])
    record = f.journal.data['chapters']['6']
    record.update(round_closed=False, gap_search_done_attempted=True)
    reading = f.reads[6]
    reading['reading_diagnostic']['expanded_in_file'] = True
    state = next(iter(reading['source_review'].values()))
    state['reviewed_windows'] = 0
    assert state['review_windows'] > 0
    plan = f.journal.data['progressive_reading_plans'][reading['reading_plan_sha256']]
    calls = []

    def read(number, **options):
        assert number == 6 and options['expanded'] and options['reading_plan'] is plan
        calls.append('coverage' if options.get('cached_only') else 'read')
        state['reviewed_windows'] = state['review_windows']

    def unexpected(*args, **kwargs):
        pytest.fail('saved supplement should not repeat discovery or plan a new round')

    monkeypatch.setattr(f, 'collect', unexpected)
    monkeypatch.setattr('company_progressive_reading.plan_reading', unexpected)
    monkeypatch.setattr(f, 'read', read)
    monkeypatch.setattr(f, 'write', lambda number: calls.append('write'))
    f.run_progressive_chapter(6)
    assert calls == ['read', 'coverage', 'write']
    assert record['round_closed']

def test_accepted_legacy_draft_never_restarts_the_initial_directory(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.run_progressive_chapter(6,local_only=True)
    record=f.journal.data['chapters']['6']
    assert record['draft_saved'] and not f.coverage[6]['complete']
    record.update(round_closed=False)
    record.pop('settled_policy_sha256',None)
    f.intake.update(ai_search_enabled=True,focus_modules=['company.ch06'])
    f.journal.data['progressive_reading_plans'].clear()
    before=f.sections[6]
    phases=[]

    def plan(flow,number,*,expanded=False,source_ids=None):
        assert number==6 and expanded
        phases.append('targeted')
        return {'reread_windows':[],'window_ids_by_source':{},'input_sha256':'gap'}

    def collect(number,*,gap=False):
        assert gap and number==6
        phases.append('search')
        record['gap_search_done_attempted']=True
        return 0

    def forbidden(*args,**kwargs):
        pytest.fail('accepted chapter must not restart reading or writing')

    monkeypatch.setattr('company_progressive_reading.plan_reading',plan)
    monkeypatch.setattr(f,'collect',collect)
    monkeypatch.setattr(f,'read',forbidden)
    monkeypatch.setattr(f,'write',forbidden)
    f.run_progressive_chapter(6)
    assert f.sections[6]==before and phases==['targeted','search']

def test_gap_reading_uses_only_open_questions_and_new_originals(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source(1),source(2,text=FINANCE+' Supplement')])
    f.coverage[6]={'questions':[{'id':'Q06-1','status':'answered'},{'id':'Q06-2','status':'partial'}]}
    f.progressive_selections[6]=plan_reading(f,6)
    old=f.progressive_selections[6]['window_ids_by_source']['1']
    plan=plan_reading(f,6,expanded=True,source_ids={'2'})
    assert set(plan['question_ranked_node_ids']) and all(
        key.split('#',1)[0]!='Q06-1' for key in plan['question_ranked_node_ids'])
    assert plan['priority_windows'] and all(str(sid)=='2' for sid,_ in plan['priority_windows'])
    assert plan['window_ids_by_source']['1']==old

@pytest.mark.parametrize('persisted_state',['paused','running','plan_only'])
def test_paused_gap_selection_reuses_queries_and_does_not_replan(tmp_path,monkeypatch,persisted_state):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    f.intake.update(ai_search_enabled=True,focus_modules=['company.ch06'])
    f.coverage[6]={'complete':False,'questions':[]}
    plans=[]
    def plan(*args,**kwargs):
        plans.append(True)
        return {'queries':[{'question_id':'Q06-1','query':'Company disclosure','reason':'Gap'}],
                'platform_routes':[]}
    monkeypatch.setattr('company_progressive_reading.plan_collection',plan)
    provider_calls=[]
    def web(*args,intake,**kwargs):
        assert intake['_company_chapter_query_items'][0]['query']=='Company disclosure'
        def send():
            provider_calls.append(True)
            return [{'url':'https://example.test/original'}]
        _,cached=intake['_company_query_cache'].query({'query':'Company disclosure'},send)
        if not cached:
            if persisted_state!='plan_only':
                f.project.sources.append(source(2))
            raise WorkflowPaused('pause after retrieval')
        return 0
    monkeypatch.setattr(f.workflow,'collect_web_sources',web)
    monkeypatch.setattr(f.workflow,'collect_structured_sources',lambda *a,**kw:0)
    with pytest.raises(WorkflowPaused):
        f.collect(6,gap=True)
    record=f.journal.data['chapters']['6']
    if persisted_state=='running':
        record['search_receipts'][-1]['status']='running'
        record['search_receipts'][-1].pop('error_type')
    if persisted_state=='plan_only':
        record['search_receipts'].clear()
    f.journal.save()
    assert f.journal.restore()
    assert f.collect(6,gap=True)==0
    assert len(plans)==len(provider_calls)==1
    record=f.journal.data['chapters']['6']
    assert record['gap_search_done_status']=='finished'
    assert record['search_receipts'][-1]['changed_source_ids']==([] if persisted_state=='plan_only' else ['2'])

def test_only_accepted_supplement_draft_scopes_writing_review(tmp_path,monkeypatch):
    f,_,_=progressive_flow(tmp_path,monkeypatch,[source()])
    review={'reading_plan_sha256':'supplement','reading_manifest':[
        {'source_id':'1','window_id':'W1','start':3,'end':19},
        {'source_id':'2','window_id':'W2','start':1,'end':8},
    ]}
    f.editorials[6]={'batches':[{'accepted':True}]}
    f.sections[6]='Accepted draft'
    f.journal.data['chapters']['6']={'gap_read_plan_sha256':'supplement'}
    f.journal.data['progressive_reading_plans']={'supplement':{'priority_windows':[('1','W1')]}}
    monkeypatch.setattr('company_progressive_reading.chapter_fact_candidates',lambda *a,**k:[])
    monkeypatch.setattr('company_progressive_reading.recalled_fact_candidates',lambda *a,**k:[])
    monkeypatch.setattr('company_chapter_flow.collect_statements',lambda *a,**k:[])
    seen=[]
    def usage(*args,current_chapter,supplement_windows,**kwargs):
        seen.append(supplement_windows)
        return {'current_chapter':current_chapter,'records':[]}
    monkeypatch.setattr('company_chapter_flow.build_information_usage',usage)
    f.prepare_writing_usage(6,object(),review,{})
    f.prepare_writing_usage(6,object(),{**review,'reading_manifest':[]},{})
    f.prepare_writing_usage(6,object(),{**review,'reading_plan_sha256':'initial'},{})
    f.editorials[6]={'batches':[{'accepted':False}]}
    f.prepare_writing_usage(6,object(),review,{})
    assert seen==[{'1':[(3,19)]},{},{},{}]
