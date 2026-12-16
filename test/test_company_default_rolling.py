import json
from types import SimpleNamespace

import pytest

from company_flow_state import CHECKPOINT_SCOPE_STOP, CompanyFlowLimit, FlowJournal, REPEATED_MODEL_STOP, fingerprint
from report_agents.company_delivery_review import review_delivery_delta
from report_agents.company_transport import CompanyModelUnavailable
from research_store import ResearchObjectStore


def journal_at(tmp_path):
    store = ResearchObjectStore()
    store.mode = 'local'
    store.local_root = tmp_path
    journal = FlowJournal(store, 1, {'target_name': '某公司'})
    journal.protect_model_calls = True
    journal.model_chapter = 8
    return journal


def test_changed_company_scope_cannot_replace_the_checkpoint_or_reset_a_paid_stop(tmp_path, monkeypatch):
    from company_chapter_flow import ChapterFlow

    store = journal_at(tmp_path).store
    monkeypatch.setattr('research_store.research_store', store)
    db = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    project = SimpleNamespace(id=1, target_name='样本股份有限公司', sources=[])
    workflow = SimpleNamespace(resolve_business_entity=lambda *a, **kw: pytest.fail('scope change reached research'))
    intake = {'target_name': project.target_name, 'focus_questions': ['原问题']}
    first = ChapterFlow(workflow, db, project, intake)
    assert first.journal.invoke(lambda *a: '已保存答案', 'review｜company_chapter_08_agent', '已有请求') == '已保存答案'
    first.journal.stop_model('company_flow_provider_balance', '8', 'review', 'balance-stop')
    first.journal.save()
    key = first.journal.prefix+'/current.json'
    original = store.get_text(key)
    confirmation = first.journal.provider_balance_resume_token()

    changed = ChapterFlow(workflow, db, project, {**intake, 'focus_questions': ['另一个问题'],
                                                  '_company_balance_resume_token': confirmation})
    with pytest.raises(CompanyFlowLimit, match=CHECKPOINT_SCOPE_STOP):
        changed.run()
    assert store.get_text(key) == original

    resumed = ChapterFlow(workflow, db, project, intake)
    with pytest.raises(CompanyFlowLimit, match='company_flow_provider_balance') as stopped:
        resumed.run()
    assert stopped.value.provider_balance_resume_token == confirmation
    assert resumed.journal.chapter_model_usage(8)[0] == 1


@pytest.mark.parametrize('stop',['elapsed','balance','repeated_model_error','manual','platform_uncertain','web_uncertain'])
def test_company_start_checks_saved_stop_before_business_research(tmp_path, monkeypatch, stop):
    import research_store
    from company_chapter_flow import ChapterFlow
    from research_workflow import WorkflowPaused

    db=SimpleNamespace(commit=lambda:None,rollback=lambda:None)
    events=[]
    def forbidden(*args,**kwargs):
        pytest.fail('startup guard allowed external research')

    def create():
        project=SimpleNamespace(id=1,target_name='样本股份有限公司',sources=[])
        workflow=SimpleNamespace(resolve_business_entity=forbidden,plan_research=forbidden)
        return ChapterFlow(workflow,db,project,{'target_name':project.target_name},events.append,lambda:stop=='manual')

    local=journal_at(tmp_path).store
    monkeypatch.setattr(research_store,'research_store',local)
    initial=create()
    if stop=='elapsed':
        import time
        initial.journal.started=time.monotonic()-initial.journal.limits['elapsed_seconds']-1
    if stop=='balance':
        initial.journal.stop_model('company_flow_provider_balance','8','editorial','fixture')
    if stop=='repeated_model_error':
        initial.journal.stop_model(REPEATED_MODEL_STOP,'8','editorial','fixture')
    if stop=='platform_uncertain':
        from requests.exceptions import ReadTimeout
        def timeout():
            raise ReadTimeout('no response')
        with pytest.raises(CompanyFlowLimit,match='uncertain_platform_request'):
            initial.journal.platform('qcc','get_company',{},timeout)
    if stop=='web_uncertain':
        from requests.exceptions import ReadTimeout
        def web_timeout():
            raise ReadTimeout('no response')
        with pytest.raises(CompanyFlowLimit,match='uncertain_web_request'):
            initial.journal.web_engine({'query':'样本公司原件'},'exa',web_timeout)
    initial.journal.save()
    resumed=create()
    expect=WorkflowPaused if stop=='manual' else CompanyFlowLimit
    with pytest.raises(expect) as failure:
        resumed.run()
    if stop=='elapsed':
        assert str(failure.value)=='company_flow_time_budget_exhausted'
    if stop=='balance':
        assert resumed.journal.provider_balance_resume_token()==failure.value.provider_balance_resume_token
    if stop=='repeated_model_error':
        assert str(failure.value)==REPEATED_MODEL_STOP
        assert '连续两次出现同类错误' in failure.value.pause_message
    if stop=='platform_uncertain':
        assert str(failure.value)=='company_flow_uncertain_platform_request'
    if stop=='web_uncertain':
        assert str(failure.value)=='company_flow_uncertain_web_request'
    assert not any(event.get('run_started') for event in events)
    assert resumed.project.status=='paused' and resumed.journal.data['metrics']['model_calls']==0


@pytest.mark.parametrize(('reason', 'count', 'tokens', 'prompt'), [
    ('prompt_chars', 0, 0, '字' * 40001),
    ('chapter_calls', 35, 1, 'new'),
    ('chapter_tokens', 1, 349999, 'new'),
],ids=['prompt-chars','chapter-calls','chapter-tokens'])
def test_company_default_budget_blocks_before_model(tmp_path, reason, count, tokens, prompt):
    journal = journal_at(tmp_path)
    journal.data['protected_model_requests'] = {
        str(i): {'chapter': '8', 'tokens': tokens, 'status': 'complete'} for i in range(count)}
    with pytest.raises(CompanyFlowLimit, match=reason):
        journal.invoke(lambda *args: pytest.fail('model should not run'), 'test', prompt)
    assert journal.data['model_cost_stop']['chapter'] == '8'


def test_company_default_entry_reports_the_chapter_that_hit_the_call_limit(tmp_path, monkeypatch):
    import research_store
    from company_chapter_flow import ChapterFlow

    monkeypatch.setattr(research_store,'research_store',journal_at(tmp_path).store)
    project=SimpleNamespace(id=1,target_name='样本公司',sources=[])
    db=SimpleNamespace(commit=lambda:None,rollback=lambda:None)
    workflow=SimpleNamespace(resolve_business_entity=lambda project,intake,**kwargs:intake,
                             plan_research=lambda *args,**kwargs:{})
    flow=ChapterFlow(workflow,db,project,{'target_name':project.target_name})
    flow.journal.data['protected_model_requests']={
        str(i):{'chapter':'2','tokens':1,'status':'complete'} for i in range(35)}
    def run_chapter(number):
        flow.journal.preflight_model_calls(number,[('review','new input')])
        pytest.fail('a paid request could have been sent')
    monkeypatch.setattr(flow,'run_chapter',run_chapter)
    with pytest.raises(CompanyFlowLimit,match='chapter_calls') as stopped:
        flow.run()
    assert '第 2 章已达到模型调用次数上限' in stopped.value.pause_message
    assert '增加本轮预算都无法提高单章上限' in stopped.value.pause_message
    assert project.status=='paused' and flow.journal.data['metrics']['model_calls']==0


def test_persisted_uncertain_request_never_repeats_with_another_role(tmp_path):
    journal = journal_at(tmp_path)
    def lost(*args):
        raise ConnectionError('no headers')
    with pytest.raises(ConnectionError):
        journal.invoke(lost, 'first', 'same')
    restored = journal_at(tmp_path)
    assert restored.restore()
    with pytest.raises(CompanyFlowLimit, match='duplicate_model_request'):
        restored.invoke(lambda *args: pytest.fail('duplicate was sent'), 'second', 'same')


@pytest.mark.parametrize('dispatch', ['preflight', 'invoke'])
def test_legacy_checkpoint_spending_counts_at_both_paid_entry_points(tmp_path, dispatch):
    journal = journal_at(tmp_path)
    role = 'review｜company_chapter_08_agent'
    for i in range(34):
        request_hash=fingerprint([role, f'old {i}'])
        journal.data['events'].append({
            'kind': 'model', 'role': role, 'input_sha256': request_hash,
            'input_chars': 7, 'request_sent': True,
        })
        journal.usage({'stage':role,'input_sha256':request_hash,'input_tokens':15,'output_tokens':25})
    journal.data['events'].append({'kind': 'model', 'role': role, 'request_sent': False})
    journal.invoke(lambda *args: 'last allowed reply', role, 'last allowed')
    assert journal.chapter_model_usage(8)[0] == 35
    restored = journal_at(tmp_path)
    assert restored.restore()
    with pytest.raises(CompanyFlowLimit, match='chapter_calls'):
        if dispatch == 'preflight':
            restored.preflight_model_calls(8, [(role, 'new')])
        else:
            restored.invoke(lambda *args: pytest.fail('legacy chapter was charged again'), role, 'new')
    assert restored.data['metrics']['model_calls'] == 1
    assert restored.run_cost_reserved_yuan == 0


def test_legacy_checkpoint_reported_tokens_reduce_headroom(tmp_path):
    journal = journal_at(tmp_path)
    role = 'review｜company_chapter_08_agent'
    old_hash = fingerprint([role, 'old request'])
    journal.data['events'].append({
        'kind': 'model', 'role': role, 'input_sha256': old_hash, 'request_sent': True,
    })
    journal.usage({'stage': role, 'input_sha256': old_hash, 'input_tokens': 339_900, 'output_tokens': 100})
    assert journal.chapter_model_usage(8) == (1, 340_000)
    with pytest.raises(CompanyFlowLimit, match='chapter_tokens'):
        journal.preflight_model_calls(8, [(role, '新正文' * 4000)])
    assert journal.run_cost_reserved_yuan == 0


@pytest.mark.parametrize('send_state',[True,None])
@pytest.mark.parametrize('dispatch',['preflight','invoke'])
def test_legacy_unsettled_attempt_reserves_tokens_before_resuming(tmp_path,send_state,dispatch):
    journal=journal_at(tmp_path)
    role='review｜company_chapter_08_agent'
    reported=fingerprint([role,'reported']); unresolved=fingerprint([role,'possibly sent'])
    journal.data['events']=[
        {'kind':'model','role':role,'input_sha256':reported,'input_chars':8000,'request_sent':True},
        {'kind':'model','role':role,'input_sha256':unresolved,'input_chars':10000,'request_sent':send_state},
        {'kind':'model','role':role,'input_chars':39000,'request_sent':False},
        {'kind':'model','role':role,'input_chars':39000,'request_invoked':False},
    ]
    journal.usage({'stage':role,'input_sha256':reported,'input_tokens':260000,'output_tokens':1000})
    journal.usage({'stage':role,'input_sha256':unresolved,'input_tokens':1})
    journal.save()
    restored=journal_at(tmp_path)
    assert restored.restore()
    assert restored.chapter_model_usage(8)==(2,334792)
    with pytest.raises(CompanyFlowLimit,match='chapter_tokens'):
        if dispatch=='preflight':
            restored.preflight_model_calls(8,[(role,'新正文'*1000)])
        else:
            restored.invoke(lambda *args:pytest.fail('unsettled old usage allowed a paid request'),role,'新正文'*1000)
    assert restored.run_cost_reserved_yuan==0 and restored.data['metrics']['model_calls']==0


@pytest.mark.parametrize('cap',['NaN','Infinity','-1'])
def test_invalid_run_cost_cap_cannot_disable_ledger(tmp_path,monkeypatch,cap):
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN',cap)
    journal=journal_at(tmp_path)
    with pytest.raises(ValueError,match='invalid_company_model_cost_cap'):
        journal.invoke(lambda *args:pytest.fail('invalid cap allowed a paid request'),'review','new')


@pytest.mark.parametrize('category', ['connection', 'balance'])
def test_budget_pause_stops_sending_after_fatal_or_repeated_failure(tmp_path, category):
    journal = journal_at(tmp_path)
    def fail(*args):
        raise CompanyModelUnavailable(diagnostic={'category': category, 'request_invoked': True,
                                                  'request_sent': True, 'attempts': 1})
    if category == 'connection':
        with pytest.raises(CompanyModelUnavailable):
            journal.invoke(fail, 'owner', 'first')
    with pytest.raises(CompanyFlowLimit, match='provider_balance|repeated_model_error'):
        journal.invoke(fail, 'owner', 'second')
    with pytest.raises(CompanyFlowLimit):
        journal.invoke(lambda *args: pytest.fail('sent after stop'), 'owner', 'third')


def test_presend_failures_release_cost_but_still_stop_after_two(tmp_path, monkeypatch):
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN', '2')
    journal = journal_at(tmp_path)

    def refused(*args):
        error = ConnectionError('failed before opening a connection')
        error.company_request_sent = False
        raise error

    with pytest.raises(ConnectionError):
        journal.invoke(refused, 'owner', 'first')
    restored = journal_at(tmp_path)
    assert restored.restore()
    with pytest.raises(CompanyFlowLimit, match='repeated_model_error'):
        restored.invoke(refused, 'owner', 'second')
    assert restored.run_cost_reserved_yuan == 0
    assert {row['status'] for row in restored.data['protected_model_requests'].values()} == {'not_sent'}
    assert all(not row['tokens'] for row in restored.data['protected_model_requests'].values())

    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN', '3')
    restarted = journal_at(tmp_path)
    assert restarted.restore()
    with pytest.raises(CompanyFlowLimit, match=REPEATED_MODEL_STOP):
        restarted.preflight_model_calls(8, [('owner', 'third')])
    with pytest.raises(CompanyFlowLimit, match=REPEATED_MODEL_STOP):
        restarted.invoke(lambda *args: pytest.fail('sent after restart'), 'owner', 'third')


def test_chapter_token_reservation_settles_real_usage_and_cache_is_free(tmp_path):
    journal = journal_at(tmp_path)
    def model(role, prompt, trace):
        journal.usage({'stage': role, 'input_sha256': fingerprint([role,prompt]),
                       'input_tokens': 20, 'output_tokens': 10})
        return 'ok'
    role = 'review｜company_chapter_09_agent'
    assert journal.invoke(model, role, 'p') == 'ok'
    record, = journal.data['protected_model_requests'].values()
    assert record['chapter'] == '9' and record['tokens'] == 30
    assert journal.invoke(lambda *a: pytest.fail('cache miss'), role, 'p') == 'ok'
    assert journal.data['metrics']['model_calls'] == 1


@pytest.mark.parametrize('reason', ['company_flow_duplicate_model_request', 'company_flow_token_reservation_exceeded'])
def test_abnormal_model_stop_survives_restart_and_allows_cached_answer(tmp_path, reason):
    journal = journal_at(tmp_path)
    role = 'review｜company_chapter_08_agent'
    sent = []

    def model(request_role, prompt, _trace):
        sent.append(prompt)
        if prompt == 'unexpected usage':
            reserved = sum(journal.model_reservation_bounds(prompt))
            journal.usage({'stage': request_role, 'input_sha256': fingerprint([request_role, prompt]),
                           'input_tokens': reserved, 'output_tokens': 1})
        return 'cached result'

    assert journal.invoke(model, role, 'prior answer') == 'cached result'
    with pytest.raises(CompanyFlowLimit, match=reason):
        if reason == 'company_flow_duplicate_model_request':
            journal.invoke(model, 'other｜company_chapter_08_agent', 'prior answer')
        else:
            journal.invoke(model, role, 'unexpected usage')
    before = list(sent)
    restored = journal_at(tmp_path)
    assert restored.restore()
    assert restored.invoke(model, role, 'prior answer') == 'cached result'
    with pytest.raises(CompanyFlowLimit, match=reason):
        restored.preflight_model_calls(8, [(role, 'new input')])
    with pytest.raises(CompanyFlowLimit, match=reason):
        restored.invoke(model, role, 'new input')
    assert sent == before


def test_unsent_duplicate_plan_can_be_corrected_on_resume(tmp_path):
    journal = journal_at(tmp_path)
    with pytest.raises(CompanyFlowLimit, match='duplicate_model_request'):
        journal.preflight_model_calls(8, [('review', 'same'), ('review again', 'same')])
    assert journal.data['model_cost_stop']['requires_review'] is False
    restored = journal_at(tmp_path)
    assert restored.restore()
    assert restored.data['metrics']['model_calls'] == 0
    restored.preflight_model_calls(8, [('review', 'same')])


def test_answer_survives_cache_file_write_failure_and_resumes_without_charge(tmp_path, monkeypatch):
    journal = journal_at(tmp_path)
    put = journal.store.put_text
    def fail_cache_file(key, *args):
        if '/cache/model_response_cache/' in key:
            raise OSError('cache file unavailable')
        return put(key, *args)
    monkeypatch.setattr(journal.store, 'put_text', fail_cache_file)
    role, prompt = 'review｜company_chapter_09_agent', 'new input'

    def model(role, prompt, trace):
        journal.usage({'stage':role, 'input_sha256':fingerprint([role,prompt]),
                       'input_tokens':20, 'output_tokens':10})
        return 'paid answer'

    assert journal.invoke(model, role, prompt) == 'paid answer'
    restored = journal_at(tmp_path)
    assert restored.restore()
    assert restored.data['events'][-1]['response_storage'] == 'checkpoint'
    assert restored.chapter_model_usage(9) == (1, 30)
    restored.preflight_model_calls(9, [(role, prompt)])
    assert restored.invoke(lambda *_: pytest.fail('sent the paid input twice'), role, prompt) == 'paid answer'
    assert restored.data['metrics']['model_calls'] == 1


def test_missing_final_checkpoint_stops_after_the_charged_request(tmp_path, monkeypatch):
    journal = journal_at(tmp_path)
    save = journal.save
    sent = []
    def model(*_):
        sent.append(True)
        return 'paid answer'
    def fail_after_model():
        if sent:
            raise OSError('checkpoint unavailable')
        return save()
    monkeypatch.setattr(journal, 'save', fail_after_model)
    role, prompt = 'review｜company_chapter_09_agent', 'new input'
    with pytest.raises(CompanyFlowLimit, match='model_receipt_storage'):
        journal.invoke(model, role, prompt)
    with pytest.raises(CompanyFlowLimit, match='model_receipt_storage'):
        journal.invoke(model, role, 'another input')
    restored = journal_at(tmp_path)
    assert restored.restore()
    with pytest.raises(CompanyFlowLimit, match='duplicate_model_request'):
        restored.invoke(model, role, prompt)
    assert len(sent) == 1


def test_batch_preflight_skips_cached_responses_and_stops_before_spending(tmp_path):
    journal = journal_at(tmp_path)
    role = 'review｜company_chapter_08_agent'
    journal.invoke(lambda *args: 'already paid',role,'previous')
    for i in range(33):
        journal.data['protected_model_requests'][str(i)]={'chapter':'8','tokens':1,'status':'complete'}
    journal.data['protected_model_requests']['unused']={'chapter':'8','tokens':0,'status':'not_sent'}
    journal.data['protected_model_requests']['other']={'chapter':'7','tokens':1,'status':'complete'}
    journal.preflight_model_calls(8,[(role,'previous'),(role,'new'),(role,'new')])
    with pytest.raises(CompanyFlowLimit, match='chapter_calls'):
        journal.preflight_model_calls(8,[(role,'previous'),(role,'new'),(role,'another')])

    restored=journal_at(tmp_path)
    assert restored.restore()
    assert restored.data['metrics']['model_calls']==1
    assert restored.data['metrics'].get('model_response_cache_hits',0)==0
    stop=restored.data['model_cost_stop']
    assert stop['preflight'] and stop['chapter_calls_used']==34
    assert stop['additional_calls_required_at_least']==2


def test_serial_source_review_uses_real_receipts_between_requests_and_preserves_cap(tmp_path,monkeypatch):
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','12288')
    role='公司章节原文保留审稿｜company_chapter_08_agent'
    requests=[(role,'第一批'),(role,'第二批')]
    grouped=journal_at(tmp_path/'grouped')
    serial=journal_at(tmp_path/'serial')
    for journal in (grouped,serial):
        journal.data['protected_model_requests']={'prior':{'chapter':'8','tokens':330000,'status':'complete'}}
    with pytest.raises(CompanyFlowLimit,match='chapter_tokens'):
        grouped.preflight_model_calls(8,requests)

    serial.preflight_model_calls(8,requests,settle_between_requests=True)
    def settle(role,prompt,trace):
        serial.usage({'stage':role,'input_sha256':fingerprint([role,prompt]),
                      'input_tokens':1000,'output_tokens':8000})
        return 'ok'
    assert serial.invoke(settle,*requests[0])=='ok'
    assert serial.chapter_model_usage('8')==(2,339000)
    with pytest.raises(CompanyFlowLimit,match='chapter_tokens'):
        serial.invoke(lambda *args:pytest.fail('request exceeded remaining tokens'),*requests[1])
    assert serial.data['metrics']['model_calls']==1
    assert serial.invoke(lambda *args:pytest.fail('settled reply was not reused'),*requests[0])=='ok'


@pytest.mark.parametrize('budget',['model_calls','input_chars'])
@pytest.mark.parametrize('settled',[False,True])
def test_batch_preflight_blocks_whole_stage_when_remaining_run_budget_is_too_small(tmp_path,budget,settled):
    journal=journal_at(tmp_path)
    role='review｜company_chapter_08_agent'
    journal.invoke(lambda *args:'saved',role,'done')
    journal.limits[budget]=journal.data['metrics'][budget]+1
    with pytest.raises(CompanyFlowLimit,match=f'{budget}_budget_exhausted'):
        journal.preflight_model_calls(8,[(role,'done'),(role,'a'),(role,'b')],settle_between_requests=settled)
    assert journal.data['metrics']['model_calls']==1
    assert journal.data['budget_stop_reason']==budget


def test_serial_source_preflight_keeps_the_run_cost_ceiling(tmp_path,monkeypatch):
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0.05')
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','12288')
    journal=journal_at(tmp_path)
    role='公司章节原文保留审稿｜company_chapter_08_agent'
    with pytest.raises(CompanyFlowLimit, match='estimated_cost_budget_exhausted'):
        journal.preflight_model_calls(8,[(role,'甲'),(role,'乙')],settle_between_requests=True)
    assert journal.data['metrics']['model_calls']==0


def test_batch_preflight_preserves_a_provider_balance_stop(tmp_path):
    journal=journal_at(tmp_path)
    role='review｜company_chapter_08_agent'
    journal.invoke(lambda *args:'saved',role,'done')
    journal.stop_model('company_flow_provider_balance','8',role,'provider-stop')
    journal.preflight_model_calls(8,[(role,'done')])
    with pytest.raises(CompanyFlowLimit,match='provider_balance'):
        journal.preflight_model_calls(8,[(role,'done'),(role,'原文'*41000)])
    assert journal.data['model_cost_stop']['input_sha256']=='provider-stop'


def test_balance_stop_survives_restart_and_requires_current_recharge_confirmation(tmp_path):
    role='review｜company_chapter_08_agent'
    def arrearage(*args):
        raise CompanyModelUnavailable(diagnostic={'category':'balance','request_invoked':True,
                                                  'request_sent':True,'attempts':1})

    initial=journal_at(tmp_path)
    initial.invoke(lambda *args:'先前完成',role,'existing')
    with pytest.raises(CompanyFlowLimit,match='provider_balance'):
        initial.invoke(arrearage,role,'need balance')
    token=initial.provider_balance_resume_token()
    journal=journal_at(tmp_path)
    assert journal.restore() and journal.provider_balance_resume_token()==token
    assert journal.invoke(lambda *args:pytest.fail('repeated paid request'),role,'existing')=='先前完成'
    assert not journal.confirm_provider_balance('wrong')
    with pytest.raises(CompanyFlowLimit,match='provider_balance'):
        journal.preflight_model_calls(8,[(role,'new')])
    with pytest.raises(CompanyFlowLimit,match='provider_balance'):
        journal.invoke(lambda *args:pytest.fail('automatic balance retry'),role,'need balance')
    assert journal.confirm_provider_balance(token)
    assert not journal.confirm_provider_balance(token)
    with pytest.raises(CompanyFlowLimit,match='provider_balance'):
        journal.invoke(arrearage,role,'need balance')
    assert journal.provider_balance_resume_token()!=token
    assert not journal.confirm_provider_balance(token)


def test_new_validation_policy_can_reuse_the_exact_transport_reply(tmp_path):
    journal = journal_at(tmp_path)
    journal.model_policy=lambda role:'previous validation'
    assert journal.invoke(lambda *args:'original reply','owner','unchanged input')=='original reply'
    journal.model_policy=lambda role:'new validation'
    assert journal.invoke(lambda *args:pytest.fail('identical prompt sent again'),
                          'owner','unchanged input')=='original reply'


def test_preflight_stops_before_spending_when_a_later_request_cannot_fit_token_headroom(tmp_path,monkeypatch):
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','1024')
    journal=journal_at(tmp_path)
    journal.data.setdefault('protected_model_requests',{})['already_settled']={
        'chapter':'6','tokens':340_000,'status':'complete'}
    role='review｜company_chapter_06_agent'
    journal.preflight_model_calls(6,[(role,'small first request')])
    with pytest.raises(CompanyFlowLimit,match='chapter_tokens_limit'):
        journal.preflight_model_calls(6,[(role,'small first request'),(role,'原文'*4000)])
    assert journal.data['metrics']['model_calls']==0
    assert journal.run_cost_reserved_yuan==0
    assert journal.data['model_cost_stop']['chapter_token_headroom']==10_000


def test_preflight_counts_the_batch_token_reservations_together(tmp_path,monkeypatch):
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','1024')
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0')
    journal=journal_at(tmp_path)
    journal.data.setdefault('protected_model_requests',{})['used']={'chapter':'8','tokens':344_000,'status':'complete'}
    role='review｜company_chapter_08_agent'
    a='甲'*800
    b='乙'*800
    journal.preflight_model_calls(8,[(role,a),(role,a)])
    journal.preflight_model_calls(8,[(role,b)])
    with pytest.raises(CompanyFlowLimit,match='chapter_tokens_limit'):
        journal.preflight_model_calls(8,[(role,a),(role,b)])
    assert journal.data['metrics']['model_calls']==0
    stop=journal.data['model_cost_stop']
    assert stop['additional_calls_required_at_least']==2
    assert stop['chapter_token_headroom']==6000
    assert stop['batch_tokens_reserved_at_least']==8896


def test_preflight_counts_the_batch_fee_reservations_together(tmp_path,monkeypatch):
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','1024')
    monkeypatch.setenv('COMPANY_FLOW_INPUT_YUAN_PER_MILLION','0.8')
    monkeypatch.setenv('COMPANY_FLOW_OUTPUT_YUAN_PER_MILLION','2.8')
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0.009')
    journal=journal_at(tmp_path)
    role='review｜company_chapter_08_agent'
    a='甲'*800
    b='乙'*800
    journal.preflight_model_calls(8,[(role,a),(role,a)])
    journal.preflight_model_calls(8,[(role,b)])
    with pytest.raises(CompanyFlowLimit,match='estimated_cost_budget_exhausted'):
        journal.preflight_model_calls(8,[(role,a),(role,b)])
    assert journal.data['metrics']['model_calls']==0
    assert journal.run_cost_reserved_yuan==0
    assert journal.data.get('budget_stop_reason') is None
    monkeypatch.setenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0.02')
    journal.preflight_model_calls(8,[(role,a),(role,b)])


@pytest.mark.parametrize('duplicate_origin',['older_checkpoint','same_batch'])
def test_preflight_stops_before_spending_on_a_batch_with_a_duplicate(tmp_path,duplicate_origin):
    journal=journal_at(tmp_path)
    role='review｜company_chapter_06_agent'
    old_role='older review｜company_chapter_06_agent'
    prompt='exact same evidence and instructions'
    requests=[(role,'new first request'),(role,prompt)]
    if duplicate_origin=='older_checkpoint':
        journal.data['events'].append({'kind':'model','role':old_role,'request_sent':True,
            'input_chars':len(prompt),'input_sha256':fingerprint([old_role,prompt])})
    else:
        requests.append((old_role,prompt))

    with pytest.raises(CompanyFlowLimit,match='duplicate_model_request'):
        journal.preflight_model_calls(6,requests)

    assert journal.data['metrics']['model_calls']==0
    assert journal.run_cost_reserved_yuan==0
    assert journal.data['model_cost_stop']['preflight']


def test_delivery_delta_reviews_only_changed_body_blocks():
    project = SimpleNamespace(target_name='某公司')
    calls = []
    def review(role, prompt, trace):
        calls.append((role, prompt))
        return json.dumps({'status': 'pass', 'issues': [], 'notes': []})
    original = {2: '## 2. 主体\n\n主体已核段落。\n\n需要更新的旧段落。', 3: '## 3. 历史\n\n历史已核段落。'}
    first = review_delivery_delta(project, original, {}, review)
    assert first['status'] == 'passed' and len(calls) == 2
    calls.clear()
    updated = {**original, 2: original[2].replace('需要更新的旧段落。', '只复核新的段落。')}
    second = review_delivery_delta(project, updated, {}, review, previous=first)
    assert second['status'] == 'passed' and len(calls) == 1
    role, prompt = calls[0]
    assert role.endswith('company_chapter_02_agent')
    assert '只复核新的段落' in prompt
    assert '主体已核段落' not in prompt and '历史已核段落' not in prompt


@pytest.mark.parametrize('selected,other', [(6, 11), (11, 6)])
def test_scoped_delivery_review_keeps_cross_chapter_context_and_cannot_pass_the_whole_report(selected,other):
    calls=[]
    p=SimpleNamespace(target_name='某公司')
    shared='公司2025年度合并经营活动现金流净额为'
    rest='万元，报告同时说明实际支付和当期收款是两项不同的资金口径。'
    sections={6:'## 6. 经营\n\n'+shared+'12345'+rest,
              11:'## 11. 风险\n\n'+shared+'91234'+rest}

    def review(role,prompt,trace):
        calls.append((role,prompt))
        return '{"status":"pass","issues":[]}'

    result=review_delivery_delta(p,sections,{},review,chapter_numbers={selected})
    assert result['status']=='scoped_passed' and result['reviewed_chapters']==[selected]
    role,prompt=calls.pop()
    assert not calls and role.endswith(f'company_chapter_{selected:02d}_agent')
    assert '12345' in prompt and '91234' in prompt and '跨章对照' in prompt
    assert f'"other_chapter": {other}' in prompt


def test_cross_chapter_review_does_not_match_two_distinct_resolutions_by_pdf_page():
    from report_agents.company_delivery_review import chapter_comparisons

    governance = '同日审议取消公司监事会并修订公司章程。该议案获股东大会通过（决议公告 PDF 第 2 页）。'
    financing = '公司申请发行H股并于香港联交所主板上市。该议案获股东大会通过（决议公告 PDF 第 5 页）。'
    sections = {'2': governance, '10': financing}
    assert chapter_comparisons(sections) == {'2': {}, '10': {}}


def test_overlarge_reader_packet_preserves_original_amounts_locator_and_cross_check():
    from report_agents.company_delivery_review import bounded_reader_review_prompt

    claim='2025年度合并营业收入为123,456万元。'
    literal='2025年度合并营业收\n入为123,456万元。'
    context='单位：人民币万元。'+'其他表格数据。'*2400+literal+'资料续表。'*8000
    suffix='\n跨章对照：\n[{"unit":"人民币元","old":"另一口径原句"}]'
    packet={'sections':{'6':'## 6. 经营\n\n'+claim},
            'paragraphs':[{'chapter':6,'finding_id':'F-1','text':claim,'information_ids':['I-native']}],
            'evidence_context':{'sources':[{'source_id':1,'native_excerpts':[
                {'information_id':'I-native','selected_text':claim,'native_context':context,
                 'reading_receipt':{'hash':'内部读档凭证'},'original_offset':125}]}]}}
    prompt='审稿。范围及正文：\n'+json.dumps(packet,ensure_ascii=False)+suffix
    narrowed=bounded_reader_review_prompt(prompt)
    assert len(prompt)>40000 and len(narrowed)+256<40000 and narrowed.endswith(suffix)
    result,_=json.JSONDecoder().raw_decode(narrowed.split('范围及正文：\n',1)[1])
    excerpt=result['evidence_context']['sources'][0]['native_excerpts'][0]
    assert excerpt['selected_text']==claim and literal in excerpt['native_context']
    assert '人民币万元' in excerpt['native_context'] and excerpt['original_offset']==125
    start,end=result['paragraphs'][0]['section_span']
    assert result['sections']['6'][start:end]==claim
    assert bounded_reader_review_prompt(narrowed)==narrowed


def test_delivery_delta_splits_oversized_groups_before_dispatch_and_reuses_reviews(monkeypatch):
    from report_agents import company_delivery_review as module

    limit=3800
    monkeypatch.setattr(module,'PROMPT_CHAR_LIMIT',limit)
    paragraphs=[f'主体的独立核验指标第{i}项为'+chr(ord('甲')+i)*120+'。' for i in range(6)]
    p=SimpleNamespace(target_name='某公司')
    received=[]

    def invoke(role,prompt,trace):
        assert len(prompt)+256<=limit
        received.append(prompt)
        return '{"status":"pass","issues":[]}'

    body={2:'## 2. 主体\n\n'+'\n\n'.join(paragraphs)}
    result=module.review_delivery_delta(p,body,{},invoke)
    assert result['status']=='passed' and len(received)>1
    reviewed=[json.JSONDecoder().raw_decode(prompt.split('范围及正文：\n',1)[1])[0]['sections']['2'] for prompt in received]
    assert all(sum(paragraph in fragment for fragment in reviewed)==1 for paragraph in paragraphs)
    resumed=module.review_delivery_delta(p,body,{},lambda *a:pytest.fail('Replayed a checked block'),previous=result)
    assert resumed['status']=='passed'


def test_delivery_preflights_exact_summary_requests_before_sending_either():
    from company_flow_state import CompanyFlowLimit
    from report_agents.company_delivery_review import review_delivery_delta

    planned=[]
    def stop(chapter,requests):
        assert chapter=='1'
        planned.extend(requests)
        raise CompanyFlowLimit('company_flow_chapter_calls_limit')

    p=SimpleNamespace(target_name='某公司',_company_flow_journal=SimpleNamespace(preflight_model_calls=stop))
    with pytest.raises(CompanyFlowLimit,match='company_flow_chapter_calls_limit'):
        review_delivery_delta(p,{1:'## 1. 摘要\n\n公司已披露本年度经营数据。'}, {},
                              lambda *args:pytest.fail('Paid work started before batch preflight'))
    assert {role for role,_ in planned}=={'公司交付全文审稿｜company_chapter_01_agent','公司交付摘要语义审稿｜company_chapter_01_agent'}


def test_delivery_resumes_only_unfinished_summary_check():
    from report_agents.company_delivery_review import review_delivery_delta

    checked=[]
    project=SimpleNamespace(target_name='某公司', _company_flow_journal=SimpleNamespace(
        preflight_model_calls=lambda chapter,requests: checked.extend(requests)))
    sections={1:'## 1. 摘要\n\n公司已披露本年度经营数据。'}
    def first_review(role,prompt,trace):
        if role.startswith('公司交付全文审稿'):
            raise RuntimeError('review unavailable')
        return '{"status":"pass","issues":[]}'

    previous=review_delivery_delta(project,sections,{},first_review)
    assert previous['status']=='failed'
    assert not previous['receipts'][0]['verified_blocks']
    checked.clear()
    planned=review_delivery_delta(project,sections,{},None,previous=previous,plan_only=True)
    assert len(planned['requests'])==1
    assert planned['requests'][0][0]=='公司交付全文审稿｜company_chapter_01_agent'
    assert checked==[]

    def complete_review(role,prompt,trace):
        assert [(role,prompt)]==planned['requests']
        return '{"status":"pass","issues":[]}'

    resumed=review_delivery_delta(project,sections,{},complete_review,previous=previous)
    assert resumed['status']=='passed'
    assert checked==planned['requests']*2
    assert [(r['kind'],r.get('reused',False)) for r in resumed['receipts'][0]['checks']]==[
        ('chapter',False),('summary_support',True)]
    changed={1:sections[1].replace('本年度','上年度')}
    assert len(review_delivery_delta(project,changed,{},None,previous=previous,plan_only=True)['requests'])==2


def test_delivery_checks_the_entire_chapters_call_headroom_before_dispatch(tmp_path):
    journal=journal_at(tmp_path)
    journal.data['protected_model_requests']={
        str(i):{'chapter':'8','tokens':1,'status':'complete'} for i in range(34)}
    first='员工培养制度。'+'人才培养'*950
    second='员工激励制度。'+'股权激励'*950
    third='员工岗位调整。'+'岗位调整'*1250
    report={8:f'## 8. 企业文化及人员流失情况\n\n{first}\n\n{second}\n\n{third}\n'}
    project=SimpleNamespace(target_name='某公司',_company_flow_journal=journal)
    with pytest.raises(CompanyFlowLimit,match='company_flow_chapter_calls_limit'):
        review_delivery_delta(project,report,{},lambda *args:pytest.fail('An incomplete chapter began paid review'))
    stop=journal.data['model_cost_stop']
    assert stop['preflight'] and stop['chapter']=='8'
    assert stop['additional_calls_required_at_least']==2
    assert journal.data['metrics']['model_calls']==0


def test_full_delivery_preflights_later_chapter_before_sending_any_request(tmp_path):
    journal=journal_at(tmp_path)
    journal.data['protected_model_requests']={
        str(i):{'chapter':'8','tokens':1,'status':'complete'} for i in range(35)}
    project=SimpleNamespace(target_name='某公司',_company_flow_journal=journal)
    report={1:'## 1. 摘要\n\n公司已披露本年度经营数据。',
            8:'## 8. 人员情况\n\n年报披露公司开展员工培训。'}

    with pytest.raises(CompanyFlowLimit,match='company_flow_chapter_calls_limit'):
        review_delivery_delta(project,report,{},lambda *args:pytest.fail('Summary began before chapter 8 preflight'))
    assert journal.data['model_cost_stop']['chapter']=='8'
    assert journal.data['model_cost_stop']['preflight']
    assert journal.data['metrics']['model_calls']==0


@pytest.mark.parametrize('answer,checkpointed',[
    ('{"status":"pass","issues":[]}',True),
    ('{"status":"fail","issues":[{"quote":"取得年度培训覆盖率及岗位明细。"}]}',False),
])
def test_delivery_checkpoints_exact_cached_review_before_another_chapter_hits_limit(tmp_path,answer,checkpointed):
    journal=journal_at(tmp_path)
    journal.data['protected_model_requests']={
        str(i):{'chapter':'8','tokens':1,'status':'complete'} for i in range(35)}
    project=SimpleNamespace(target_name='某公司',_company_flow_journal=journal)
    report={1:'## 1. 摘要\n\n公司已披露本年度经营数据。',
            8:'## 8. 人员情况\n\n年报披露公司开展员工培训。',
            14:'## 14. 后续核查\n\n取得年度培训覆盖率及岗位明细。'}
    plan=review_delivery_delta(project,report,{},None,plan_only=True)
    role,prompt=next(request for request in plan['requests'] if request[0].endswith('_14_agent'))
    journal.data.setdefault('model_response_cache',{})
    journal.remember('model_response_cache',journal.model_response_key(role,prompt),{'answer':answer})

    def checkpoint(receipt):
        journal.data.setdefault('document_review_receipts',{})[receipt['input_sha256']]=receipt
        journal.save()

    with pytest.raises(CompanyFlowLimit,match='company_flow_chapter_calls_limit'):
        review_delivery_delta(project,report,{},lambda *args:pytest.fail('A paid request was started'),
                              receipt_callback=checkpoint)
    assert journal.restore()
    assert journal.data['model_cost_stop']['chapter']=='8'
    assert journal.data['metrics']['model_calls']==0
    if not checkpointed:
        assert not journal.data.get('document_review_receipts')
        return
    saved=list(journal.data['document_review_receipts'].values())
    assert len(saved)==1 and saved[0]['chapters']==['14']
    assert saved[0]['response']=={'status':'pass','issues':[]}
    assert saved[0]['verified_blocks'] and saved[0]['replayed_from_checkpoint']
    resumed=review_delivery_delta(project,report,{},None,previous={'receipts':saved},plan_only=True)
    assert [item for item in plan['requests'] if item!=(role,prompt)]==resumed['requests']


def test_delivery_preview_never_calls_model_and_real_review_preflights_format_repair():
    checked=[]
    sent=[]
    def preflight(chapter,requests):
        assert chapter=='8'
        checked.extend(requests)

    def model(role,prompt,trace):
        assert (role,prompt) in checked
        sent.append((role,prompt))
        return 'not json' if len(sent)==1 else '{"status":"pass","issues":[]}'

    project=SimpleNamespace(target_name='某公司',_company_flow_journal=SimpleNamespace(preflight_model_calls=preflight))
    sections={8:'## 8. 人员情况\n\n年报披露公司开展员工培训。'}
    preview=review_delivery_delta(project,sections,{},model,plan_only=True)
    assert preview['status']=='planned' and len(preview['requests'])==1 and preview['receipts']==[]
    assert sent==[] and checked==[]
    result=review_delivery_delta(project,sections,{},model)
    assert result['status']=='passed'
    assert len(sent)==2 and '格式定位修复' in sent[1][0] and sent[0][1]!=sent[1][1]
    assert sent==list(dict.fromkeys(checked))


def test_summary_policy_change_only_invalidates_summary_delivery_review(monkeypatch):
    from report_agents import company_delivery_review as module

    versions={'full':'old','chapter':'old'}
    def policy(*,include_summary=True):
        return versions['full' if include_summary else 'chapter']

    monkeypatch.setattr(module,'editorial_policy_fingerprint',policy)
    project=SimpleNamespace(target_name='某公司')
    sections={1:'## 1. 摘要\n\n公司已披露本年度经营数据。',
              11:'## 11. 风险核查\n\n核对后续到期债务。',
              12:'## 12. 综合评估\n\n继续核对客户续约和回款。'}
    legacy=module.review_delivery_delta(project,sections,{},lambda *args:'{"status":"pass","issues":[]}')
    versions['chapter']='chapter-scope'
    carried=module.review_delivery_delta(project,sections,{},
        lambda *args:pytest.fail('Exact legacy approval should carry forward'),previous=legacy)
    assert carried['status']=='passed' and all(receipt.get('reused') for receipt in carried['receipts'])
    versions['full']='summary-only-changed'
    revised=module.review_delivery_delta(project,sections,{},None,previous=carried,plan_only=True)
    assert {receipt['chapters'][0] for receipt in revised['receipts']}=={'11','12'}
    assert len(revised['requests'])==2
    assert all(role.endswith('chapter_01_agent') for role,_ in revised['requests'])
    versions['chapter']='shared-rules-changed'
    recheck=module.review_delivery_delta(project,sections,{},None,previous=carried,plan_only=True)
    assert len(recheck['requests'])==4 and not recheck['receipts']


def test_delivery_delta_repeats_table_header_and_carries_every_evidence_row(monkeypatch):
    from report_agents import company_delivery_review as module
    from test_company_editorial import record

    limit=6200
    monkeypatch.setattr(module,'PROMPT_CHAR_LIMIT',limit)
    header='| 指标 | 金额（万元） | 原件 |\n| --- | --- | --- |'
    rows=[]; lines=[]; received=[]
    for i in range(14):
        sid=f'I-{i:016X}'
        text=f'2025年度项目{i}的营业收入为{10000+i:,}万元。'
        row=record(sid,chapter=6,text=text)
        row['context']={'context_quote':'旧表单位：人民币万元。'+'原文辅助行。'*1000+text+'原文续表。'*1000}
        row['provenance']=[{'source_id':1,'evidence_id':'E-123456ABCDEF','source_title':'年报','original_offset':i}]
        rows.append(row)
        lines.append(f'| 项目{i}营业收入 | {10000+i:,} | {sid} |')
    p=SimpleNamespace(target_name='某公司',company_information_usage_package={'records':rows})
    body={6:'## 6. 经营\n\n'+header+'\n'+'\n'.join(lines)}

    def check(role,prompt,trace):
        assert len(prompt)+256<=limit
        payload,_=json.JSONDecoder().raw_decode(prompt.split('范围及正文：\n',1)[1])
        reviewed=payload['sections']['6']
        if reviewed.startswith('|'):
            assert reviewed.startswith(header)
            received.append(payload)
        return '{"status":"pass","issues":[]}'

    result=module.review_delivery_delta(p,body,{},check)
    assert result['status']=='passed' and len(received)>1
    for row,line in zip(rows,lines):
        sample,=[p for p in received if line in p['sections']['6']]
        assert row['information_id'] in {item['information_id'] for source in sample['evidence_context']['sources']
                                         for item in source['native_excerpts']}
    resumed=module.review_delivery_delta(p,body,{},lambda *a:pytest.fail('Verified table rows were resent'),previous=result)
    assert resumed['status']=='passed'


def test_changed_reader_prose_reuses_its_cited_native_evidence_without_reopening_other_chapters():
    from test_company_editorial import record

    quote = '公司披露2025年度研发人员为200人，统计范围为境内研发团队。'
    cited = '[E-123456ABCDEF]'
    sid = 'I-AAAAAAAAAAAAAAAA'
    support = record(sid,chapter=8,text=quote)
    support['evidence_ids'] = ['E-123456ABCDEF']
    support['provenance'] = [{'source_id':1,'source_url':'https://example.com/year.pdf',
                              'source_title':'年度员工构成表','evidence_id':'E-123456ABCDEF'}]
    unrelated = {**support,'information_id':'I-BBBBBBBBBBBBBBBB','text':'公告另披露董事会换届选举安排。'}
    project = SimpleNamespace(target_name='某公司',sources=[],
                              company_information_usage_package={'records':[support,unrelated]})
    original = {3:'## 3. 历史\n\n本章已有独立复核记录。',
                8:'## 8. 人员\n\n2025年度研发人员为200人。'+cited}
    replies=[]
    def review(role,prompt,trace):
        replies.append((role,prompt))
        return json.dumps({'status':'pass','issues':[]})

    first=review_delivery_delta(project,original,{},review)
    replies.clear()
    changed={**original,8:original[8].replace('200人。','200人，统计范围为境内研发团队。')}
    second=review_delivery_delta(project,changed,{},review,previous=first)
    assert second['status']=='passed' and len(replies)==1
    _,prompt=replies[0]
    assert quote in prompt and sid in prompt
    assert unrelated['information_id'] not in prompt and '本章已有独立复核记录' not in prompt
    review_delivery_delta(project,changed,{},lambda *args:pytest.fail('repeat paid request'),previous=second)


def test_changed_reader_prose_passes_its_cited_physical_page_without_legacy_usage():
    from report_agents.company_source_review import evidence_id

    quote='经营活动产生的现金流量净额 -923,133,735 -933,700,937'
    source=SimpleNamespace(id=7,title='公司2026年第三季度报告',
        url='https://static.cninfo.com.cn/finalpage/report.PDF',content='合并现金流量表\n'+quote,
        source_metadata={'document_pages':[
            {'page':15,'text':'合并现金流量表\n'+quote},
            {'page':20,'text':'母公司现金流量表\n经营活动产生的现金流量净额 -149,698,895 39,632,305'}]})
    eid=evidence_id(source)
    project=SimpleNamespace(target_name='某公司',sources=[source])
    body={6:'## 6. 财务\n\n'+f'2026年1–9月合并经营现金流净额为-923,133,735元（PDF 第 15 页）。[{eid}]'}
    packets=[]
    def review(role,prompt,trace):
        packets.append(prompt)
        return json.dumps({'status':'pass','issues':[]})

    accepted=review_delivery_delta(project,body,{},review)
    assert accepted['status']=='passed' and len(packets)==1
    assert quote in packets[0] and '"page": 15' in packets[0] and '39,632,305' not in packets[0]
    review_delivery_delta(project,body,{},lambda *args:pytest.fail('repeat paid request'),previous=accepted)
    source.source_metadata['document_pages'][0]['text']+='\n合并口径。'
    review_delivery_delta(project,body,{},review,previous=accepted)
    assert len(packets)==2
    wrong_page={6:body[6].replace('第 15 页','第 8 页')}
    review_delivery_delta(project,wrong_page,{},review,previous=accepted)
    assert quote not in packets[-1]


def test_reader_matches_legacy_license_url_and_rejects_competing_originals():
    from report_agents.company_editorial_context import reader_original_excerpts,reader_original_index

    url='https://example.com/final/notice.pdf'
    eid='E-010203040506'
    source=SimpleNamespace(id=7,title='财务报表',url=url,content='财务报表原文，合并口径。',
        source_metadata={'document_pages':[{'page':9,'text':
            '同口径比较情况\n流动资产总额\n8,041,823,617\n上年同期 8,478,792,355'}]})
    ledger=f'## 13. 信息来源\n\n| {eid} | 6、11 | 历史引用标题 | 原始链接 → {url} |'
    claim=f'2026年当前资产为8,041,823,617元，上期8,478,792,355元。[{eid}]'
    recovered=reader_original_index([source],{},ledger)
    result,=reader_original_excerpts(claim,recovered,{})
    assert result['evidence_id']==eid and result['page']==9
    assert '8,041,823,617' in result['quote'] and '8,478,792,355' in result['quote']
    conflicting=SimpleNamespace(**{**vars(source),'id':8,'title':'另一份报表','content':'相同地址保存过不同正文。'})
    assert eid not in reader_original_index([source,conflicting],{},ledger)


def test_reader_receipt_reuses_admitted_original_when_duplicate_rows_are_reordered():
    from report_agents.company_delivery_review import review_original_index
    from report_agents.company_source_review import evidence_id

    url = 'https://example.test/filing.pdf'
    original_text = '2026年1至9月合并经营活动现金流量净额为18,123,456元。'
    copy_text = '2026年1至9月合并经营活动现金流量净额为98,000,000元。'
    original = SimpleNamespace(id=7, title='第三季度报告', url=url, content=original_text,
                               source_metadata={'identity_status':'accepted',
                                                'document_pages':[{'page':8,'text':original_text}]})
    copy = SimpleNamespace(id=8, title=original.title, url=url, content=copy_text,
                           source_metadata={'document_pages':[{'page':8,'text':copy_text}]})
    eid = evidence_id(original)
    assert eid == evidence_id(copy)
    for sources in ([original,copy], [copy,original]):
        assert review_original_index(sources,{})[eid] is original
        assert review_original_index(sources,{eid:{'8'}})[eid] is copy
    project = SimpleNamespace(target_name='某公司', sources=[original,copy])
    report = {6: f'## 6. 财务\n\n{original_text[:-1]}（PDF 第 8 页）。[{eid}]'}
    seen = []

    def review(role,prompt,trace):
        seen.append(prompt)
        return json.dumps({'status':'pass','issues':[]})

    accepted = review_delivery_delta(project, report, {}, review)
    assert accepted['status'] == 'passed' and len(seen) == 1 and original_text in seen[0]
    project.sources.reverse()
    repeated = review_delivery_delta(project, report, {},
                                     lambda *args: pytest.fail('duplicate review request'), previous=accepted)
    assert repeated['status'] == 'passed' and repeated['receipts'][0]['reused']
    copy.source_metadata['identity_status'] = 'accepted'
    assert eid not in review_original_index(project.sources,{},f'| {eid} | 6 | 季报 | 原始链接 → {url} |')


def test_reader_review_keeps_multi_page_table_values_and_terminal_regulatory_source_together():
    from report_agents.company_editorial_context import reader_original_excerpts

    finance='E-000000000081'; regulator='E-000000000082'
    sources={
        finance:{'title':'年报','url':'https://example.test/annual','content':'原始年报正文','source_metadata':{'document_pages':[
            {'page':10,'text':'合并资产负债表\n流动资产合计 8,478,792,355元。'},
            {'page':11,'text':'流动负债合计 11,212,879,758元。'}]}},
        regulator:{'title':'监管情况公告','url':'https://example.test/reg','content':'原始公告正文','source_metadata':{'document_pages':[
            {'page':1,'text':'2017 年 8 月 17 日，证券交易所予以口头警示。'},
            {'page':2,'text':'2019 年 7 月 13 日，证券交易所予以口头警示。\n公司说明后续整改。'}]}},
    }
    body=(f'| 流动性 | 截至期末，流动资产合计8,478,792,355元。流动负债合计11,212,879,758元（PDF 第10、11页）。[{finance}] |\n\n'
          f'历史口头警示发生在2017-08-17和2019-07-13。公司另披露整改情况。后续落实仍需查证。[{regulator}]')
    excerpts=reader_original_excerpts(body,sources,{})
    assert {(item['evidence_id'],item['page']) for item in excerpts}=={(finance,10),(finance,11),(regulator,1),(regulator,2)}


def test_reader_review_keeps_unit_counts_on_the_explicit_source_page():
    from report_agents.company_delivery_review import reader_original_excerpts

    eid='E-000000000083'
    source={'title':'可持续发展报告','url':'https://example.test/esg','content':'公司可持续发展报告原文',
            'source_metadata':{'document_pages':[
                {'page':20,'text':'2025 年工会活动登记为 500 人次。'},
                {'page':21,'text':'面向中高层开设相关课程，项目覆盖 500+ 人。'},
            ]}}
    claim=f'领导力项目触达500余位人员（PDF 第 21 页）。[{eid}]'
    found,=reader_original_excerpts(claim,{eid:source},{})
    assert found['page']==21 and '500+ 人' in found['quote']
    assert not reader_original_excerpts(claim.replace('第 21 页','第 20 页'),{eid:source},{})
    assert not reader_original_excerpts(claim.replace('（PDF 第 21 页）',''),{eid:source},{})
    earlier='年度培训与专业资格认证覆盖13,526人。'
    page=source['source_metadata']['document_pages'][1]
    page['text']='\n'.join([earlier,*['说明']*5,page['text']])
    strong=f'{earlier}另记录课程覆盖500余位人员（PDF 第 21 页）。[{eid}]'
    kept,=reader_original_excerpts(strong,{eid:source},{})
    assert '13,526人' in kept['quote'] and '500+ 人' not in kept['quote']


def test_reader_review_locates_short_literal_items_only_on_the_cited_page():
    from report_agents.company_delivery_review import reader_original_excerpts

    eid='E-000000000084'
    source={'title':'员工福利','url':'https://example.test/welfare','content':'可持续发展报告原文',
            'source_metadata':{'document_pages':[
                {'page':19,'text':'关怀项目提供意外险、重大疾病保障、年度健康体检等服务。'},
                {'page':20,'text':'病假，年度健康体检另行安排。'},
            ]}}
    claim=f'员工关怀包括意外险、重大疾病保障、年度健康体检（PDF 第 19 页）。[{eid}]'
    found,=reader_original_excerpts(claim,{eid:source},{})
    assert found['page']==19 and '年度健康体检' in found['quote']
    assert not reader_original_excerpts(claim.replace('第 19 页','第 20 页'),{eid:source},{})


def test_reader_review_uses_only_the_verified_platform_case_and_literal_award():
    from report_agents.company_editorial_context import reader_original_excerpts
    from report_agents.company_source_review import evidence_id

    target='甲方实业有限公司'
    number='（2021）京0108民初46163号'
    award=f'一、乙方科技有限公司向{target}支付租金及占用费共计13520859.98元；二、驳回其他请求。'
    payload={'企业名称':target,'裁判文书':[{'案号':number,'当事人':{'原告':[target],'被告':['乙方科技有限公司']},'裁判结果':award}]}
    source={'title':'平台返回','url':'https://example.test/judgments','content':json.dumps(payload,ensure_ascii=False),
            'source_metadata':{'tool':'get_judicial_documents','entity_validation':'verified'}}
    eid=evidence_id(source)
    claim=f'| {number} | 平台载判项13,520,859.98元，实际回款待核。[{eid}] |'
    result,=reader_original_excerpts(claim,{eid:source},{},target=target)
    assert result['page'] is None and result['record_field']=='专业平台列示裁判结果'
    assert result['quote'] in award and '实际回款' not in result['quote']
    assert not reader_original_excerpts(claim.replace('46163','46164'),{eid:source},{},target=target)
    assert not reader_original_excerpts(claim,{eid:source},{},target='乙方科技有限公司')


def test_delivery_delta_retains_other_blocks_from_a_located_failure():
    project = SimpleNamespace(target_name='某公司')
    calls = []
    def review(role, prompt, trace):
        calls.append(prompt)
        issues = [{'chapter': 2, 'quote': '金额有误。', 'finding_ids': [], 'message': '金额口径冲突'}]
        return json.dumps({'status': 'fail', 'issues': issues} if len(calls)==1 else
                          {'status': 'pass', 'issues': []}, ensure_ascii=False)
    body = '## 2. 核查\n\n已核记录保留。\n\n金额有误。'
    first = review_delivery_delta(project, {2: body}, {}, review)
    assert first['status'] == 'failed'
    result = review_delivery_delta(project, {2: body.replace('金额有误。', '已按合并口径修正。')},
                                   {}, review, previous=first)
    assert result['status'] == 'passed' and len(calls) == 2
    assert '已按合并口径修正' in calls[-1] and '已核记录保留' not in calls[-1]


@pytest.mark.parametrize('locator', ['fact_id','source_and_value','unlocated'])
def test_source_conflict_change_only_rechecks_matched_paragraphs_when_locatable(locator):
    project = SimpleNamespace(target_name='某公司')
    claim = '2025年营业收入为100亿元，两份公示材料的差异仍需核对。'
    claim += ' [I-1234567890ABCDEF]' if locator=='fact_id' else ' [E-012345ABCDEF]'
    other = '公司已披露主要生产基地的选址与建设进展。'
    sections = {6:'## 6. 运营\n\n'+claim+'\n\n'+other}
    initial = review_delivery_delta(project,sections,{},lambda *a:'{"status":"pass","issues":[]}')
    conflict = {'chapter':6,'conflict_id':'D-new','information_ids':['I-1234567890ABCDEF'],
                'entity':'某公司','field':'营业收入','period':'2025年度',
                'values':[{'value':'100亿元','evidence_ids':['E-012345ABCDEF']}
                          if locator=='source_and_value' else {'value':'120亿元'}]}
    calls = []
    def review(role,prompt,trace):
        packet, _ = json.JSONDecoder().raw_decode(prompt.split('范围及正文：\n',1)[1])
        calls.append(packet)
        return '{"status":"pass","issues":[]}'

    result = review_delivery_delta(project,sections,{'conflicts':[conflict]},review,previous=initial)
    assert result['status']=='passed' and len(calls)==1
    assert calls[0]['conflicts']==[conflict]
    assert claim in calls[0]['sections']['6']
    assert (other in calls[0]['sections']['6']) == (locator=='unlocated')
    review_delivery_delta(project,sections,{'conflicts':[conflict]},
                          lambda *a:pytest.fail('unchanged conflict context was sent again'),previous=result)


def test_new_repetition_context_preserves_the_verified_peer_and_old_transport():
    project=SimpleNamespace(target_name='某公司')
    common='公司在各业务单元组织了六十场员工面对面交流活动，由业务单元负责人直接听取一线员工反馈并形成书面纪要'
    peer=common+'，项目组随后按季度归档。'
    current='据年度报告，'+common+'，另设书面申诉渠道。'
    original={8:'## 8. 员工\n\n'+peer}
    updated={8:original[8]+'\n\n'+current}
    prompts=[]
    def review(role,prompt,trace):
        prompts.append((role,prompt))
        return json.dumps({'status':'pass','issues':[],'notes':[]})
    previous=review_delivery_delta(project,original,{},review)
    prompts.clear()
    accepted=review_delivery_delta(project,updated,{},review,previous=previous)
    assert accepted['status']=='passed' and len(prompts)==1
    prefix,_,context=prompts[0][1].partition('对照资料：\n')
    assert current in prefix and peer not in prefix
    assert json.loads(context)==[{'quote_in_review':current,'other_literal_quote':peer}]
    review_delivery_delta(project,updated,{},lambda *args:pytest.fail('unchanged paragraphs were reviewed again'),
                          previous=accepted)

    legacy_prompt=prefix.split('\n只读对照原句',1)[0]
    journal=SimpleNamespace(has_model_request=lambda role,prompt:prompt==legacy_prompt)
    project._company_flow_journal=journal
    prompts.clear()
    review_delivery_delta(project,updated,{},review,previous=previous)
    assert len(prompts)==1 and prompts[0][1]==legacy_prompt


def test_delivery_rechecks_a_later_chapter_when_an_earlier_figure_changes():
    project=SimpleNamespace(target_name='某公司')
    current='据公开年报，同一报告期内母公司口径营业收入为100亿元。'
    revised=current.replace('100','120')
    unchanged='系统核验了已保存的治理访谈议程与组织流程资料。'
    original={2:'## 2. 主体\n\n'+current, 6:'## 6. 运营\n\n'+current,
              8:'## 8. 人员\n\n'+unchanged}
    prompts=[]
    def review(role,prompt,trace):
        prompts.append((role,prompt))
        _,marker,context=prompt.partition('跨章对照：\n')
        if role.endswith('company_chapter_02_agent'):
            assert marker
            assert json.loads(context)==[{'quote_in_review':revised,'other_chapter':6,
                                          'other_literal_quote':current}]
        if role.endswith('company_chapter_06_agent'):
            assert marker
            assert json.loads(context)==[{'quote_in_review':current,'other_chapter':2,
                                          'other_literal_quote':revised}]
            return json.dumps({'status':'fail','issues':[{'chapter':6,'quote':current,
                               'message':'同一期间及口径的收入金额与第2章存在冲突。'}]})
        return json.dumps({'status':'pass','issues':[]})
    previous=review_delivery_delta(project,original,{},lambda *args:json.dumps({'status':'pass','issues':[]}))
    result=review_delivery_delta(project,{**original,2:original[2].replace(current,revised)},{},review,previous=previous)
    assert result['status']=='failed'
    assert len(prompts)==2
    assert all('company_chapter_08_agent' not in role for role,_ in prompts)
    assert result['issues'][0]['cross_chapter_comparisons'][0]['other_literal_quote']==revised


def test_cross_chapter_hints_include_bullets_and_ignore_shared_source_preamble():
    from report_agents.company_delivery_review import chapter_comparisons

    source='根据海岳设备股份有限公司2025年度第一期科技创新债券募集说明书披露，'
    early=source+'同一报告期内母公司口径营业收入为100亿元。'
    later='- '+source+'同一报告期内母公司口径营业收入为120亿元。'
    unrelated='- '+source+'公司计划进一步完善内部合规与员工培训机制。'
    hints=chapter_comparisons({2:early,6:later+'\n'+unrelated})
    assert hints[6]=={later:{'quote_in_review':later,'other_chapter':2,'other_literal_quote':early}}


def test_same_chapter_paraphrased_figures_recheck_only_the_later_block():
    from report_agents.company_delivery_review import repeated_figure_context

    project=SimpleNamespace(target_name='某公司')
    first='截至2025年9月30日，公司员工数量为19,110人，比2025年初减少2,173人。'
    later='截至2025年9月30日（报告期末），公司员工总数为19110人，较2025年初减少2173人。'
    different_year=later.replace('2025','2024')
    head='## 8. 员工\n\n### 人员结构\n\n'
    original={8:head+first+'\n\n'+different_year}
    with_repeat={8:original[8]+'\n\n'+later}
    assert repeated_figure_context([first,different_year,later])=={
        later:[{'quote_in_review':later,'other_literal_quote':first}],
    }
    previous=review_delivery_delta(project,original,{},lambda *args:json.dumps({'status':'pass','issues':[]}))
    prompts=[]

    def check(role, prompt, trace):
        prompts.append(prompt)
        prefix,_,context=prompt.partition('章内数据对照：\n')
        hint,_=json.JSONDecoder().raw_decode(context)
        assert hint==[{'quote_in_review':later,'other_literal_quote':first}]
        assert later in prefix and first not in prefix and different_year not in prefix
        return json.dumps({'status':'pass','issues':[]})

    reviewed=review_delivery_delta(project,with_repeat,{},check,previous=previous)
    assert reviewed['status']=='passed' and len(prompts)==1
    review_delivery_delta(project,with_repeat,{},lambda *args:pytest.fail('exact receipt was ignored'),previous=reviewed)


def test_cross_chapter_table_context_reviews_prose_and_preserves_the_table():
    from report_agents.company_delivery_review import chapter_comparisons

    ref='[E-DF2416680389]'
    prose='据2026年半年度报告，截至期末公司员工数量为17,498人，较2026年初减少1,557人。'
    header='| 披露时点 | 公司员工总数 | 较2026年初净变动 | 原件 |'
    row=f'| 2026年6月30日 | 17,498人 | -1,557人 | {ref} |'
    original={4:'## 4. 治理\n\n'+prose+'\n\n'+ref, 8:'## 8. 人员\n\n'+header+'\n| --- | --- | --- | --- |\n'+row}
    assert chapter_comparisons(original)[4]=={prose:{'quote_in_review':prose,'other_chapter':8,
                                                     'other_literal_quote':row,'other_table_header':header}}
    assert not chapter_comparisons({**original,4:original[4].replace('2026','2025')})[4]
    assert not chapter_comparisons({**original,4:original[4].replace(ref,'[E-AAAAAAAAAAAA]')})[4]
    project=SimpleNamespace(target_name='某公司')
    replies=[]
    def review(role,prompt,trace):
        replies.append((role,prompt))
        return json.dumps({'status':'pass','issues':[]})
    accepted=review_delivery_delta(project,original,{},review)
    prose_prompt=next(prompt for role,prompt in replies if role.endswith('company_chapter_04_agent'))
    table_prompt=next(prompt for role,prompt in replies if role.endswith('company_chapter_08_agent'))
    assert row in prose_prompt and header in prose_prompt
    assert prose not in table_prompt
    review_delivery_delta(project,original,{},lambda *args:pytest.fail('unchanged citations were reviewed again'),previous=accepted)


def test_cross_chapter_rule_change_only_rechecks_the_bound_later_block(monkeypatch):
    from report_agents import company_delivery_review as flow

    project=SimpleNamespace(target_name='某公司')
    claim='同一报告期内，母公司口径营业收入为100亿元，具体会计期间与报告表头一致。'
    sections={2:'## 2. 主体\n\n'+claim,6:'## 6. 经营\n\n'+claim}
    replies=[]
    def review(role,prompt,trace):
        replies.append((role,prompt))
        return json.dumps({'status':'pass','issues':[]})
    saved=review_delivery_delta(project,sections,{},review)
    replies.clear()
    monkeypatch.setattr(flow,'_CROSS_CHAPTER_RULE','\n变更后的对照规则\n跨章对照：\n')
    updated=review_delivery_delta(project,sections,{},review,previous=saved)
    assert updated['status']=='passed'
    assert len(replies)==1 and 'company_chapter_06_agent' in replies[0][0]
    assert '变更后的对照规则' in replies[0][1]


def test_delivery_resume_reuses_every_split_piece_of_a_long_table():
    project=SimpleNamespace(target_name='某公司')
    table='| 项目 | 说明 |\n| --- | --- |\n'+'\n'.join(
        f'| 第{i}项 | {"资料描述" * 30} |' for i in range(110))
    body={2:'## 2. 主体\n\n'+table}
    first=review_delivery_delta(project,body,{},lambda *args:json.dumps({'status':'pass','issues':[]}))
    assert first['status']=='passed'
    assert sum(len(receipt['verified_blocks']) for receipt in first['receipts'])>=4
    resumed=review_delivery_delta(project,body,{},lambda *args:pytest.fail('Verified table piece was resent'),previous=first)
    assert resumed['status']=='passed'


def test_delivery_resume_preserves_identical_text_under_distinct_headings():
    project=SimpleNamespace(target_name='某公司')
    quote='本段沿用登记资料披露的核验日期。'
    body={2:f'## 2. 主体\n\n### 工商核验\n\n{quote}\n\n### 治理核验\n\n{quote}'}
    first=review_delivery_delta(project,body,{},lambda *args:json.dumps({'status':'pass','issues':[]}))
    assert len({key for receipt in first['receipts'] for key in receipt['verified_blocks']})==5
    result=review_delivery_delta(project,body,{},lambda *args:pytest.fail('Previously verified occurrence was resent'),
                                 previous=first)
    assert result['status']=='passed'


@pytest.mark.parametrize('receipt',[
    {'input_tokens':0,'output_tokens':0},
    {'input_tokens':-20,'output_tokens':10},
    {'input_tokens':20,'output_tokens':None},
    {'input_tokens':True,'output_tokens':10},
    {'input_tokens':'unknown','output_tokens':0},
    {'prompt_tokens':20},
])
def test_invalid_usage_never_releases_reserved_tokens_or_estimated_cost(tmp_path,monkeypatch,receipt):
    monkeypatch.setenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','12288')
    journal=journal_at(tmp_path)
    role='review｜company_chapter_08_agent'
    journal.data['protected_model_requests']={'prior':{'chapter':'8','tokens':330000,'status':'complete'}}
    prompt='请核对一段原文。'
    input_bound,output_bound=journal.model_reservation_bounds(prompt)

    def provider(role,prompt,trace):
        journal.usage({**receipt,'stage':role,'input_sha256':fingerprint([role,prompt])})
        return '已返回'

    assert journal.invoke(provider,role,prompt)=='已返回'
    assert journal.chapter_model_usage('8')==(2,330000+input_bound+output_bound)
    assert journal.run_cost_reserved_yuan==pytest.approx((input_bound*.8+output_bound*2.8)/1_000_000)
    restored=journal_at(tmp_path)
    assert restored.restore() and restored.chapter_model_usage('8')==journal.chapter_model_usage('8')
    with pytest.raises(CompanyFlowLimit,match='chapter_tokens_limit'):
        restored.invoke(lambda *_:pytest.fail('invalid usage reopened chapter token limit'),role,'下一段原文。')


def test_reader_review_reuses_exact_native_context_without_losing_source_offsets():
    from report_agents.company_delivery_review import share_duplicate_reader_context

    marker='范围及正文：\n'
    native='单位：人民币万元。合并营业收入为100万元。'+'期间口径保留。'*80
    one={'information_id':'I-FIRST','selected_text':'合并营业收入为100万元。','native_context':native,'original_offset':42}
    two={**one,'information_id':'I-SECOND','original_offset':96}
    distinct={**one,'native_context':native+'附注内容。','original_offset':160}
    exact={**one,'selected_text':native,'original_offset':250}
    packet={'evidence_context':{'sources':[{'source_id':1,'native_excerpts':[one,two,distinct,exact]},
                                         {'source_id':2,'native_excerpts':[one]}]}}
    suffix='\n跨章对照：仅比较合并报表。'
    prompt='审稿。'+marker+json.dumps(packet,ensure_ascii=False)+suffix
    smaller=share_duplicate_reader_context(prompt)
    assert len(smaller)<len(prompt) and smaller.endswith(suffix)
    result,_=json.JSONDecoder().raw_decode(smaller.split(marker,1)[1])
    first,second=result['evidence_context']['sources']
    assert second==packet['evidence_context']['sources'][1]
    restored=[]
    for row in first['native_excerpts']:
        if 'shared_native_context_index' in row:
            row['native_context']=first['shared_native_contexts'][row.pop('shared_native_context_index')]
        if row.pop('native_context_is_selected_text',False):
            row['native_context']=row['selected_text']
        restored.append(row)
    assert restored==[one,two,distinct,exact]
    assert share_duplicate_reader_context(smaller)==smaller


def test_reader_context_sharing_keeps_the_already_dispatched_wire_request(monkeypatch):
    from report_agents import company_delivery_review as module

    project=SimpleNamespace(target_name='示例公司',sources=[])
    sections={8:'## 8. 文化\n\n公司原件列示员工期末人数。'}
    legacy=module.review_delivery_delta(project,sections,{},None,plan_only=True)['requests']
    assert legacy
    monkeypatch.setattr(module,'share_duplicate_reader_context',lambda prompt: prompt+'新传输格式')
    project._company_flow_journal=SimpleNamespace(has_model_request=lambda role,prompt:(role,prompt) in legacy)
    assert module.review_delivery_delta(project,sections,{},None,plan_only=True)['requests']==legacy
    project._company_flow_journal=SimpleNamespace(has_model_request=lambda role,prompt:False)
    planned=module.review_delivery_delta(project,sections,{},None,plan_only=True)['requests']
    assert planned==[(role,prompt+'新传输格式') for role,prompt in legacy]


def test_reader_packs_undispatched_small_jobs_and_keeps_per_paragraph_receipts():
    first='已核对组织变更材料。'+'甲'*3100+'。'
    second='需要核对股东持股口径。'+'乙'*3120+'。'
    report={8:'## 8. 组织\n\n'+first+'\n\n'+second}
    dispatched=lambda _role,prompt: first in prompt and second not in prompt
    project=SimpleNamespace(target_name='某公司',_company_flow_journal=SimpleNamespace(has_model_request=dispatched))
    separate=review_delivery_delta(project,report,{},None,plan_only=True)['requests']
    assert len(separate)==2 and first in separate[0][1]
    project._company_flow_journal=SimpleNamespace(has_model_request=lambda *_:False)
    packed=review_delivery_delta(project,report,{},None,plan_only=True)['requests']
    (_,wire),=packed
    assert first in wire and second in wire and len(wire)+256<=40000
    calls=[]
    def review(role,prompt,trace):
        calls.append(prompt)
        return json.dumps({'status':'fail','issues':[{'chapter':8,'finding_ids':[],
            'quote':'需要核对股东持股口径。','message':'这项比率仍缺期间。'}]})
    result=review_delivery_delta(project,report,{},review)
    assert len(calls)==1 and result['status']=='failed'
    corrected={8:report[8].replace('需要核对股东持股口径。','股东持股口径已补期间。')}
    (pending,)=review_delivery_delta(project,corrected,{},None,previous=result,plan_only=True)['requests']
    assert first not in pending[1] and '股东持股口径已补期间。' in pending[1]


def test_market_rank_review_locates_the_company_attribution_on_its_cited_page():
    from report_agents.company_editorial_context import reader_original_excerpts

    eid='E-ABCDEF123456'
    original='据 IDC 及赛迪顾问报告显示，公司位居全球企业级应用软件市场第九位。'
    source={'url':'https://static.cninfo.com.cn/annual.pdf','title':'示例年报',
            'content':original,'source_metadata':{'document_pages':[{'page':22,'text':original}]}}
    claim=f'公司年报转引IDC和赛迪顾问的市场排名（PDF 第 22 页）。[{eid}]'
    proof,=reader_original_excerpts(claim,{eid:source},{})
    assert proof['page']==22 and proof['quote']==original
    assert not reader_original_excerpts(claim.replace('第 22 页','第 21 页'),{eid:source},{})
