import json
from copy import deepcopy
import pytest

from company_chapters import chapters
from report_agents.company_information_usage import (
    information_records,finalize_usage,validate_review,build_information_usage,
    render_information_sections,append_information_markdown,routing_fingerprint,VERSION,
    review_prompt,
)
from report_agents.company_report_agent import COMPANY_REPORT_OUTLINE as OUTLINE


def statement(sid='T-1',text='平台载明本期招聘研发岗位，不等于已入职人数。',url='https://platform.test/company'):
    return {'statement_id':sid,'chapter':8,'text':text,'evidence_ids':['E-123456ABCDEF'],
        'context':{'source_kind':'professional_platform_record','period':'数据基准日未载','scope':'target'},
        'origin':'literal_original_statement','source_url':url,'source_title':'招聘平台原表'}


def decision(row,**kwargs):
    return {'information_id':row['information_id'],'status':'use','chapter':8,
        'aspect':'团队激励与人才结构现状','relevance':'招聘岗位是人才配置观察，不能转成实际人数。',
        'voice':'平台招聘记录',**kwargs}


def test_same_text_different_url_is_one_information_with_every_source():
    rows=information_records([statement(),statement('T-2',url='https://second.test/company')])
    assert len(rows)==1 and len(rows[0]['statement_ids'])==2
    assert {p['source_url'] for p in rows[0]['provenance']}=={'https://platform.test/company','https://second.test/company'}


@pytest.mark.parametrize('chapter',[c['chapter'] for c in chapters() if c['mode']=='research'])
@pytest.mark.parametrize('status',['answered','partial'])
def test_question_coverage_reuses_only_current_unambiguous_support(chapter,status):
    item=statement(text='本期已完成技术人员培训。',url='https://company.test/report')
    item['chapter']=chapter
    item['context'].update(chapter_question_owner=chapter,source_kind='annual_report',period='2025')
    aspect=OUTLINE[chapter-1][1][0]
    q={'id':f'Q{chapter:02d}-1','question':'本期进行过哪些培训？','status':status,
       'review_origin':'model_review','support_ids':['P-1']}
    coverage={'questions':[q],'proofs':[{'id':'P-1','text':item['text'],'source_url':item['source_url'],
        'evidence_id':item['evidence_ids'][0],'scope':'target','period':'2025'}],
        'batches':[{'proof_ids':['P-1'],'response':{'questions':[q],'writing_uses':[
            {'question_id':q['id'],'proof_id':'P-1','aspect_id':'S1','voice':'公司年报'}]}}]}
    calls=[]
    def run(data, previous=None):
        def invoke(role,prompt,trace):
            calls.append(role)
            return json.dumps({'records':[decision(information_records([item])[0],chapter=chapter,aspect=aspect)]})
        return build_information_usage({'statements':[item]},{chapter:''},OUTLINE,'公司',invoke,
            current_chapter=chapter,chapter_coverage=data,previous=previous,workers=1)
    result=run(coverage)
    assert not calls and result['diagnostic']['reused_question_coverage']==1
    assert result['records'][0]['decision']['aspect']==aspect
    no_new_hint=deepcopy(coverage)
    no_new_hint['batches'][0]['response'].pop('writing_uses')
    assert run(no_new_hint,result)['diagnostic']['reused_question_coverage']==1
    assert not calls
    representative=deepcopy(coverage)
    representative['questions']=[{**q,'support_ids':['P-2']}]
    representative['proofs'].append({**coverage['proofs'][0],'id':'P-2','text':'Another statement'})
    assert run(representative,result)['diagnostic']['reused_question_coverage']==1
    missing_hint=deepcopy(representative)
    missing_hint['batches'][0]['response'].pop('writing_uses')
    assert run(missing_hint,result)['diagnostic']['reused_question_coverage']==1
    assert not calls
    uncertain=deepcopy(representative)
    uncertain['batches'][0]['response']['unclear_writing_use_ids']=['P-1']
    assert run(uncertain,result)['diagnostic']['reused_question_coverage']==0
    revised_voice=deepcopy(representative)
    revised_voice['batches'][0]['response']['writing_uses'][0]['voice']='Different attribution'
    assert run(revised_voice,result)['diagnostic']['reused_question_coverage']==0
    calls.clear()
    changed=deepcopy(coverage)
    changed['proofs'][0]['period']='2024'
    assert run(changed,result)['diagnostic']['reused_question_coverage']==0
    assert calls==['公司信息逐项用途核对']
    conflicted=deepcopy(coverage)
    conflicted['questions'][0]['status']='conflict'
    assert run(conflicted)['diagnostic']['reused_question_coverage']==0
    unclear=deepcopy(coverage)
    unclear['batches'][0]['response']['unclear_writing_use_ids']=['P-1']
    assert run(unclear)['diagnostic']['reused_question_coverage']==0


def test_unresolved_routing_batches_count_only_the_text_sent_to_the_model():
    items=[]
    for index in range(3):
        text=f'已完成第{index}次员工培训。'+'完整原文内容。'*1000
        item=statement(f'T-{index}',text=text)
        item['context']['context_quote']=text
        items.append(item)
    rows=information_records(items)
    by_id={row['information_id']:row for row in rows}
    calls=[]

    def invoke(role,prompt,trace):
        calls.append(role)
        assert len(prompt.encode())<=54000
        sent=json.loads(prompt.split('\n信息：\n',1)[1])
        for row in sent:
            original=by_id[row['information_id']]
            assert row['text']==original['context']['context_quote']
            assert row['context']=={k:v for k,v in original['context'].items() if k!='context_quote'}
        return json.dumps({'records':[decision(by_id[row['information_id']]) for row in sent]})

    result=build_information_usage({'statements':items},{8:''},OUTLINE,'公司',invoke,current_chapter=8,workers=1)
    assert len(calls)==2
    assert all(row['decision']['status']=='use' for row in result['records'])


def test_source_trace_does_not_mutate_already_classified_evidence():
    from types import SimpleNamespace
    from report_agents.company_information_usage import source_information_map
    quote='公司收入占比超过百分之九十九。'
    row=information_records([statement(text=quote)])[0]
    row['state']='adopted';row['context']['period']=''
    package={'records':[row]};before=deepcopy(package)
    src=SimpleNamespace(id=2,url='https://another.test',title='另一年度报告',content=quote)
    fact={'source_id':2,'source_url':src.url,'source_title':src.title,'fact':quote,
        'original_offset':0,'scope':'target','period':'','chapter':5}
    for _ in range(2):source_information_map([src],{'facts':[fact]},package)
    assert package==before


def test_source_trace_separates_historical_ranges_from_missing_current_usage():
    from hashlib import sha256
    from types import SimpleNamespace
    from company_progressive_reading import previously_read_passages
    from report_agents.company_information_usage import source_information_map

    first = '历史披露只保留在原文阅读档案。'
    second = '本轮新选的原文须核对用途。'
    raw = first + second
    sid = sha256(raw.encode()).hexdigest()
    source = SimpleNamespace(id=2, url='https://issuer.test/report', title='年度报告', content=raw)
    facts = [
        {'source_id': 2, 'statement_id': 'old', 'chapter': 6,
         'fact': first, 'original_offset': 0, 'original_sha256': sid},
        {'source_id': 2, 'statement_id': 'current', 'chapter': 6,
         'fact': second, 'original_offset': len(first), 'original_sha256': sid},
    ]
    review = {'facts': facts, 'source_review': {'2': {'original_sha256': sid,
                                                     'coverage_ranges': [[len(first), len(raw)]]}}}
    usage = {'records': [], '_statements': []}
    historic = previously_read_passages({6: review}, {6: usage})
    trace = source_information_map([source], review, usage, previously_read=historic)
    assert trace['diagnostic']['historically_read_passages_outside_current_ranges'] == 1
    assert [item['review_statement_id'] for item in trace['diagnostic']['unmapped_accepted_passages']] == ['current']
    assert trace['source_records'][0]['native_passages'][0]['routing_scope'] == 'outside_current_reading_ranges'
    assert trace['diagnostic']['literal_offset_failures'] == []


def test_unmapped_source_trace_locates_the_literal_passage_in_its_own_edition():
    from types import SimpleNamespace
    from report_agents.company_information_usage import source_information_map

    quote = '本期调整了经营单元。'
    fact = {'source_id': 4, 'statement_id': 'current', 'chapter': 4, 'fact': quote, 'original_offset': 0}
    url = 'https://issuer.test/annual.pdf'
    source = SimpleNamespace(id=4, url=url, title='年度报告', content=quote,
                             source_metadata={'document_pages': [{'page': 18, 'text': quote}]})

    def pending(fact):
        trace = source_information_map([source], {'facts': [fact]}, {'records': []})
        return trace['diagnostic']['unmapped_accepted_passages'][0]

    located = pending(fact)
    assert (located['chapter'], located['source_url'], located['original_offset'], located['physical_page']) == (4, url, 0, 18)
    assert 'physical_page' not in pending({**fact, 'original_offset': 1})
    source.source_metadata['document_pages'].append({'page': 21, 'text': quote})
    assert 'physical_page' not in pending(fact)
    source.source_metadata['document_pages'].pop()
    source.source_metadata['content_kind'] = 'search_summary'
    assert 'physical_page' not in pending(fact)


def test_saved_source_map_detects_replaced_native_text_and_keeps_page_supplements():
    from types import SimpleNamespace
    from report_agents.company_information_usage import changed_native_mapping_sources,source_information_map

    quote = '本期调整了经营单元。'
    native = SimpleNamespace(id=4,url='https://issuer.test/annual.pdf',title='年度报告',content=quote)
    fact = {'source_id':4,'statement_id':'current','chapter':4,'fact':quote,'original_offset':0}
    trace = source_information_map([native],{'facts':[fact]},{'records':[]})
    native.source_metadata = {'document_pages':[{'page':18,'text':quote}]}
    assert changed_native_mapping_sources([native],trace) == []
    native.content = '更换版面提取后：'+quote
    assert changed_native_mapping_sources([native],trace) == ['4']
    assert changed_native_mapping_sources([],trace) == ['4']


def test_local_relevance_omits_other_chapters_and_retains_unused_original():
    s=statement(text='公司本期现金分红每股1元，按公告口径记录。');rows=information_records([s]);calls=[]
    prompt=review_prompt(rows,'公司',OUTLINE,4)
    assert '历史资本事项状态' not in prompt and '综合判断与评分口径' not in prompt
    def invoke(role,prompt,trace):
        calls.append(role)
        return json.dumps({'records':[{'information_id':rows[0]['information_id'],'status':'defer',
            'reason':'本条只有现金分红金额，不支持本章的组织治理问题。'}]})
    package=build_information_usage({'statements':[s]},{4:''},OUTLINE,'公司',invoke,current_chapter=4,workers=1)
    row=package['records'][0]
    assert len(calls)==1 and calls==['公司信息逐项用途核对']
    assert row['text']==s['text'] and row['provenance'] and row['evidence_ids']==s['evidence_ids']
    assert row['state']=='retained_outside_chapter' and row['uses']==[]
    assert 'chapter' not in row['decision'] and not package['diagnostic']['pending_information_ids']
    assert not render_information_sections(package,OUTLINE)
    calls.clear()
    again=build_information_usage({'statements':[s]},{4:''},OUTLINE,'公司',invoke,current_chapter=4,previous=package,workers=1)
    assert not calls and again['records'][0]['decision']==row['decision']
    def finance_invoke(*args):
        calls.append('finance')
        return json.dumps({'records':[decision(rows[0],chapter=6,aspect=OUTLINE[5][1][0])]})
    later=build_information_usage({'statements':[s]},{6:''},OUTLINE,'公司',finance_invoke,current_chapter=6,previous=package,workers=1)
    assert calls==['finance'] and later['records'][0]['decision']['status']=='use'
    assert later['records'][0]['text']==s['text']  # A chapter-4 deferral is not a chapter-6 exclusion.


def test_local_relevance_rejects_destination_12_and_missing_decisions():
    rows=information_records([statement()]);iid=rows[0]['information_id']
    for candidate in (decision(rows[0],chapter=12,aspect='历史资本事项状态'),
                      {'information_id':iid,'status':'defer','chapter':12,'reason':'准备转交第十二章继续处理。'}):
        accepted,errors=validate_review(rows,{'records':[candidate]},OUTLINE,4)
        assert not accepted and errors
    package=build_information_usage({'statements':[statement()]},{4:''},OUTLINE,'公司',
        lambda *a:json.dumps({'records':[]}),current_chapter=4,workers=1)
    assert package['diagnostic']['pending_information_ids']==[iid]


def test_old_global_assignment_is_rejudged_for_current_chapter():
    s=statement();rows=information_records([s]);calls=[]
    def old_model(*args):return json.dumps({'records':[decision(rows[0],chapter=12,aspect='历史资本事项状态')]})
    old=build_information_usage({'statements':[s]},{4:''},OUTLINE,'公司',old_model,workers=1)
    def local_model(*args):
        calls.append(1)
        return json.dumps({'records':[decision(rows[0],chapter=4,aspect=OUTLINE[3][1][0])]})
    new=build_information_usage({'statements':[s]},{4:''},OUTLINE,'公司',local_model,previous=old,current_chapter=4,workers=1)
    assert calls==[1] and new['records'][0]['decision']['chapter']==4


def test_different_fields_periods_and_numeric_precision_are_not_fuzzy_duplicates():
    a=statement();b=statement('T-2');b['context']={**b['context'],'period':'2025年度'}
    c=statement('T-3','平台记录持股比例8.52%。');d=statement('T-4','平台记录持股比例8.5214%。')
    assert len(information_records([a,b,c,d]))==4


def test_nested_context_key_order_does_not_change_information_id_after_checkpoint():
    a=statement();a['context']['source_reading_coverage']={'review_windows':4,'reviewed_windows':4}
    b=json.loads(json.dumps(a,ensure_ascii=False,sort_keys=True))
    assert information_records([a])[0]['information_id']==information_records([b])[0]['information_id']


def test_exact_prior_routing_survives_canonical_information_id_change():
    s=statement();current=information_records([s])[0]
    old=deepcopy(current);old['information_id']='I-prior-id'
    old['decision']={**decision(current),'information_id':old['information_id']}
    previous={'version':VERSION,'target_name':'公司','review_scope':{},'records':[old],
        'routing_record_hashes':{old['information_id']:routing_fingerprint(old,'公司',{},OUTLINE)}}
    def no_model(*args):raise AssertionError('exact evidence should reuse its reviewed decision')
    package=build_information_usage({'statements':[s]},{8:'old'},OUTLINE,'公司',no_model,
        previous=previous,review_scope={},workers=1)
    assert package['diagnostic']['cached_information_records']==1
    assert package['records'][0]['decision']['information_id']==current['information_id']


@pytest.mark.parametrize('chapter',[2,6,8,9])
@pytest.mark.parametrize('change',[None,'text','source_url','original_offset','period','scope','original_sha256','receipt'])
def test_prior_use_rebinds_after_reading_progress_only(chapter,change):
    item=statement()
    item['chapter']=chapter
    item['context'].update(original_sha256='original-hash',source_reading_coverage={'reviewed_windows':4})
    item['raw_record']={'source_id':1,'original_offset':100}
    calls=[]
    def invoke(role,prompt,trace):
        calls.append(role)
        row=json.loads(prompt.split('信息：\n')[1])[0]
        return json.dumps({'records':[decision(row,chapter=chapter,aspect=OUTLINE[chapter-1][1][0])]})
    def run(item,previous=None):
        return build_information_usage({'statements':[item]},{chapter:''},OUTLINE,'公司',invoke,
            previous=previous,current_chapter=chapter,workers=1)
    previous=run(item)
    updated=deepcopy(item)
    updated['statement_id']='T-updated'
    updated['context']['source_reading_coverage']={'reviewed_windows':9}
    if change in ('text','source_url'):
        updated[change]+='变更'
    elif change=='original_offset':
        updated['raw_record'][change]+=1
    elif change=='receipt':
        previous['routing_record_hashes'].clear()
    elif change:
        updated['context'][change]='变更'
    calls.clear()
    result=run(updated,previous)
    assert len(calls)==int(change is not None)
    assert result['records'][0]['statement_ids']==['T-updated']
    assert result['diagnostic']['cached_information_records']==int(change is None)
    if change is None:
        assert result['records'][0]['decision']==previous['records'][0]['decision']


def test_support_ids_are_not_actual_semantic_use_and_missing_calls_stay_pending():
    s=statement();rows=information_records([s])
    digest={'statements':[s],'groups':[{'group_id':'G1','statement_ids':['T-1']}]}
    package=finalize_usage(rows,{}, {8:'原文只概括人才问题。'},digest)
    row=package['records'][0]
    assert row['prior_group_ids']==['G1'] and row['prior_exact_body_chapters']==[]
    assert row['uses']==[] and row['state']=='pending_review'
    assert package['diagnostic']['pending_information_ids']==[row['information_id']]


def test_every_literal_atom_maps_to_actual_chapter_content_and_html_is_escaped():
    s=statement(text='平台记录招聘岗位。<script>alert(1)</script>须按原文归因。')
    rows=information_records([s]);package=finalize_usage(rows,{rows[0]['information_id']:decision(rows[0])},{8:'old'},{'statements':[s]})
    output=render_information_sections(package,OUTLINE)[8]
    assert '<script>' not in output and '&lt;script&gt;' in output
    assert package['atoms'] and all(a['uses'] for a in package['atoms'])
    assert rows[0]['information_id'] in output and '平台记录招聘岗位' in output
    assert '平台记录招聘岗位' in append_information_markdown(package,{8:'old'},OUTLINE)[8]


def test_safe_numeric_chapter_string_does_not_block_usable_information():
    rows=information_records([statement()]);d=decision(rows[0],chapter='8')
    accepted,errors=validate_review(rows,{'records':[d]},OUTLINE)
    assert not errors and accepted[rows[0]['information_id']]['chapter']==8


def test_exclusion_requires_independent_support_and_never_source_class():
    s=statement();digest={'statements':[s]}
    def invoke(role,prompt,trace):
        if role=='公司信息排除独立核对':
            iid=information_records([s])[0]['information_id']
            return json.dumps({'records':[{'information_id':iid,'exclusion_supported':False,'reason':'招聘原字段可用，不能因不是员工人数就排除'}]})
        iid=information_records([s])[0]['information_id']
        return json.dumps({'records':[{'information_id':iid,'status':'exclude','exclude_code':'non_substantive','reason':'不能推定员工人数，不形成财务评分'}]})
    package=build_information_usage(digest,{8:'old'},OUTLINE,'公司',invoke,workers=1)
    row=package['records'][0]
    assert row['state']=='used_in_chapter_detail' and row['decision']['exclusion_overturned']


def test_failed_review_cannot_turn_into_no_valid_information():
    def fail(*args):raise RuntimeError('model transport unavailable')
    package=build_information_usage({'statements':[statement()]},{8:'old'},OUTLINE,'公司',fail,workers=1)
    assert len(package['diagnostic']['pending_information_ids'])==1
    assert package['records'][0]['state']=='pending_review'


def test_published_conditional_policy_is_used_as_policy_without_inventing_an_event():
    s=statement(text='若发生合并收购，我们会要求继受方继续履行个人信息保护义务。')
    s['context']['source_kind']='service_self_attribution';s['source_title']='DeepSeek隐私政策'
    rows=information_records([s]);iid=rows[0]['information_id']
    package=finalize_usage(rows,{iid:{'status':'exclude','exclude_code':'non_substantive','reason':'没有实际发生的并购事项'}},{8:'old'},{'statements':[s]})
    row=package['records'][0]
    assert row['uses'][0]['chapter']==4 and row['uses'][0]['aspect']=='执行流程'
    assert row['decision']['voice']=='服务方公布的条款，非执行效果核验'
    assert s['text'] in render_information_sections(package,OUTLINE)[4]


def test_platform_unknown_field_is_information_and_cannot_be_excluded_for_no_score():
    s=statement(text='待查');s['chapter']=2;s['context']['field']='公司盈利情况'
    rows=information_records([s]);iid=rows[0]['information_id']
    package=finalize_usage(rows,{iid:{'status':'exclude','exclude_code':'non_substantive','reason':'未知值不能支持评分'}},{2:'old'},{'statements':[s]})
    assert package['records'][0]['uses'][0]['aspect']=='主体工商信息表'
    assert '公司盈利情况：待查' in render_information_sections(package,OUTLINE)[2]


def test_reprinted_policy_is_retained_with_reprint_attribution():
    s=statement(text='作为本服务的使用者，您不得恶意对抗本服务的过滤机制。')
    s['context']['source_kind']='attributed_publication';s['source_title']='DeepSeek用户协议 法务网转载'
    rows=information_records([s]);iid=rows[0]['information_id']
    package=finalize_usage(rows,{iid:{'status':'exclude','exclude_code':'generic_definition','reason':'属于通用安全条款，没有已发生事项'}},{8:'old'},{'statements':[s]})
    assert package['records'][0]['uses'][0]['chapter']==4
    assert package['records'][0]['decision']['voice']=='原站刊载的条款文本，原发布版本与执行效果另核'


def test_unique_exact_aspect_repairs_chapter_mismatch_without_dropping_information():
    rows=information_records([statement()]);d=decision(rows[0],chapter=2,aspect='历史工商变更')
    result,errors=validate_review(rows,{'records':[d]},OUTLINE)
    assert not errors and result[rows[0]['information_id']]['chapter']==3


def test_repair_preserves_prior_accepted_records_and_requests_only_missing_information():
    a=statement();b=statement('T-2','平台原表另列另一类岗位，不能据此视作实际员工数。')
    records=information_records([a,b]);calls=[]
    def invoke(role,prompt,trace):
        calls.append(prompt)
        if len(calls)==1:return json.dumps({'records':[decision(records[0])]})
        assert records[0]['information_id'] not in prompt.split('信息：\n')[1].split('\n第')[0]
        return json.dumps({'records':[decision(records[1])]})
    p=build_information_usage({'statements':[a,b]},{8:'old'},OUTLINE,'公司',invoke,workers=1)
    assert len(calls)==2 and not p['diagnostic']['pending_information_ids']
    assert all(r['uses'] for r in p['records'])

@pytest.mark.parametrize('chapter',[2,8,10])
def test_supplement_reuses_checked_writing_hints_and_keeps_other_evidence_recoverable(chapter):
    aspect=OUTLINE[chapter-1][1][0]
    items=[]
    for i in range(4):
        item=statement(sid=f'T-{i}',text=f'Company observation {i}',url='https://example.test/original')
        item['chapter']=chapter
        item['context'].update(chapter_question_owner=chapter,scope='target',period='2025')
        item['raw_record']={'source_id':'1','original_offset':i*100}
        items.append(item)
    proofs=[{'id':f'P-{i}','text':row['text'],'source_url':row['source_url'],
             'evidence_id':row['evidence_ids'][0],'scope':'target','period':'2025'}
            for i,row in enumerate(items)]
    q={'id':f'Q{chapter:02d}-1','question':'What does the current report establish?',
       'status':'partial','review_origin':'model_review','support_ids':['P-2']}
    coverage={'questions':[q],'proofs':proofs,'batches':[{'proof_ids':[p['id'] for p in proofs],
        'response':{'questions':[{**q,'support_ids':['P-0','P-2']}],
                    'writing_uses':[{'question_id':q['id'],'proof_id':'P-0','aspect_id':'S1','voice':'Issuer report'}],
                    'unclear_writing_use_ids':['P-3']}}]}
    sent=[]
    def invoke(role,prompt,trace):
        payload=json.loads(prompt.split('信息：\n',1)[1])
        sent.extend(r['text'] for r in payload)
        return json.dumps({'records':[decision(r,chapter=chapter,aspect=aspect) for r in payload]})

    def run(previous=None, windows=None):
        return build_information_usage({'statements':items},{chapter:''},OUTLINE,'Example company',invoke,
            current_chapter=chapter,chapter_coverage=coverage,previous=previous,supplement_windows=windows,workers=1)
    first=run(windows={'1':[(190,230)]})
    assert sent==[items[2]['text'],items[3]['text']]
    assert first['records'][0]['decision']['review_origin']=='question_coverage'
    assert first['records'][1]['decision']['review_origin']=='outside_supplement_scope'
    assert first['diagnostic']['outside_supplement_scope']==1
    assert len(first['statement_to_information'])==4
    sent.clear()
    reopened=run(previous=first)
    assert sent==[items[1]['text']]
    assert all(r['decision']['status']=='use' for r in reopened['records'])
