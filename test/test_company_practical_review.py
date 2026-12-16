import json
import pytest
from report_agents.company_practical_review import practical_review


def test_bounded_repair_supplies_direct_issue_source_even_when_search_misses_it(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_repair

    rows=[{'information_id':i,'text':text} for i,text in
          [('old','营业收入100万元。'),('direct','境外主营收入120万元。')]]
    def windows(query, candidates, *, limit):
        row=candidates[0]
        return [{**row,'evidence_ids':[],'quote':row['text'],'provenance':[],'context':{},
                 'field':'text','start':0,'end':len(row['text']),'field_sha256':'fixture'}]
    monkeypatch.setattr('report_agents.company_review_evidence.review_evidence',windows)
    finding={'finding_id':'P','aspect':'收入','text':'境外主营收入100万元。','information_ids':['old']}
    issue={'paragraph_ids':['P'],'source_ids':['direct'],'source_meaning':'境外主营收入为120万元。'}
    def call(role,request):
        data=json.loads(request.rsplit('资料：\n',1)[1])
        assert [r['information_id'] for r in data['sources']]==['direct','old']
        return {'replacements':[{'paragraph_id':'P','text':issue['source_meaning'],'information_ids':['direct']}]}
    result=bounded_repair(rows,[finding],[issue],'企业',{},call,{},lambda:None)
    assert result['replacements'][0]['information_ids']==['direct']


def test_sectional_audit_keeps_cross_section_gap_evidence_and_reuses_clean_sections(monkeypatch):
    from copy import deepcopy
    from report_agents.company_bounded_editorial import bounded_review
    from report_agents.company_task_batches import size, task_limit
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':'S'+str(i),'text':f'verified fact {i}','context':{},'provenance':[],
           'evidence_ids':[],'decision':{'status':'use','chapter':6,'aspect':f'Section {i}'}}
          for i in range(3)]
    findings=[{'finding_id':f'F{i}-{j}','aspect':f'Section {i}',
               'text':('未见相关披露。' if (i,j)==(0,0) else '')+f'Paragraph {i} ' + 'supported text. '*300,
               'information_ids':['S'+str(i)]} for i in range(3) for j in range(3)]
    calls=[];tasks={}
    def call(role,request):
        assert size(request)<=task_limit(role)
        data=json.loads(request.rsplit('资料：\n',1)[1])
        if role=='公司章节原文保留审稿':
            ids=[s['information_id'] for s in data['sources']]
            calls.append((role,ids))
            assert 'F0-0' in {p['paragraph_id'] for p in data['body']}
            assert len({p['paragraph_id'].split('-')[0] for p in data['body']} - {'F0'})<=1
            return {'sources':[{'information_id':i,'status':'pass','paragraph_ids':[],'reason':'Original checked'}
                               for i in ids],'issues':[]}
        calls.append((role,[p['paragraph_id'] for p in data['paragraphs']]))
        return {'paragraphs':[{'paragraph_id':p['paragraph_id'],'status':'pass','source_ids':p.get('source_ids',[]),
                               'reason':'Evidence supports the passage'} for p in data['paragraphs']],
                'critical_checks':[],'summary_delivery_checks':[],'source_issue_decisions':[],'issues':[],'advice':[]}
    def run(body,invoke):
        return bounded_review(rows,body,'Example',invoke,tasks,lambda:None,contract={'chapter':6})
    result=run(findings,call)
    assert len(result['paragraphs'])==9 and len(result['sources'])==3
    assert len(calls)==5
    assert run(findings,lambda *a:pytest.fail('unchanged scope was resent'))==result
    calls.clear()
    revised=deepcopy(findings)
    revised[4]['text']+=' Clarification.'
    run(revised,call)
    assert calls==[('公司章节原文保留审稿',['S1']),('公司整章实用验收',['F1-0','F1-1','F1-2'])]

    def with_conflict(role,request):
        data=json.loads(request.rsplit('资料：\n',1)[1])
        answer=call(role,request)
        if role=='公司章节原文保留审稿' and data['sources'][0]['information_id']=='S2':
            answer['sources'][0].update(status='block',paragraph_ids=['F0-0'])
            answer['issues']=[{'issue_id':'gap','kind':'false_gap','source_ids':['S2'],
                'paragraph_ids':['F0-0'],'source_meaning':'Disclosure exists',
                'output_meaning':'No disclosure','reason':'Directly contradicted'}]
        if role=='公司整章实用验收' and data['source_issues']:
            answer['source_issue_decisions']=[{'issue_id':i['issue_id'],'status':'block',
                'reason':'Directly contradicted','material_impact':'core_conclusion',
                'impact_reason':'The evidence directly answers the reported gap'} for i in data['source_issues']]
        return answer
    tasks.clear()
    blocked=run(findings,with_conflict)
    assert [(i['kind'],i['source_ids']) for i in blocked['issues']]==[('false_gap',['S2'])]
    assert next(v for v in blocked['paragraphs'] if v['paragraph_id']=='F0-0')['status']=='block'

    def partial_reply(role,request):
        answer=call(role,request)
        if role=='公司整章实用验收' and any(p['paragraph_id']=='F1-0' for p in answer['paragraphs']):
            answer['paragraphs']=[p for p in answer['paragraphs'] if p['paragraph_id'] not in {'F1-1','F1-2'}]
        return answer
    tasks.clear()
    calls.clear()
    recovered=run(findings,partial_reply)
    assert len(recovered['paragraphs'])==9
    reviewed=[ids for role,ids in calls if role=='公司整章实用验收']
    assert sum('F1-0' in ids for ids in reviewed)==1
    assert {pid for ids in reviewed[1:] for pid in ids if pid.startswith('F1-')}=={'F1-1','F1-2'}
    assert run(findings,lambda *a:pytest.fail('resent saved partial review'))==recovered


@pytest.mark.parametrize('number',[6,7,9])
def test_new_gap_checks_old_sources_without_resending_unchanged_prose(monkeypatch,number):
    from report_agents.company_bounded_editorial import bounded_review

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':sid,'text':text,'context':{},'provenance':[],'evidence_ids':[],
           'decision':{'status':'use','chapter':number,'aspect':aspect}}
          for sid,text,aspect in [('S1','经审计的原始数据。','经营'),('S2','公告明确披露了调整原因。','治理')]]
    original=[{'finding_id':fid,'text':row['text'],'information_ids':[row['information_id']],
               'aspect':row['decision']['aspect']} for fid,row in zip(('F1','F2'),rows)]
    baseline={'rows':rows,'findings':original,'review':{
        'paragraphs':[{'paragraph_id':f['finding_id'],'source_ids':f['information_ids']} for f in original],
        'critical_checks':[],'sources':[{'information_id':f['information_ids'][0],'status':'pass',
            'paragraph_ids':[f['finding_id']],'reason':'此前已核对原文'} for f in original]}}
    gap={'finding_id':'F-gap','text':'没有披露调整原因。','information_ids':[],
         'aspect':'经营','content_role':'evidence_gap'}
    checked=set()

    def call(role,request):
        assert role=='公司章节原文保留审稿'
        data=json.loads(request.rsplit('资料：\n',1)[1])
        assert [p['paragraph_id'] for p in data['body']]==['F-gap']
        ids={r['information_id'] for r in data['sources']}
        checked.update(ids)
        return {'sources':[{'information_id':i,'status':'block' if i=='S2' else 'pass',
            'paragraph_ids':['F-gap'] if i=='S2' else [],'reason':'只核对新增缺口'} for i in ids],
            'issues':[{'issue_id':'gap','kind':'false_gap','source_ids':['S2'],'paragraph_ids':['F-gap'],
                'source_meaning':'公告披露原因','output_meaning':'正文称没有披露','reason':'已有原文可回答'}]
                if 'S2' in ids else []}

    def review(rows,findings,target,contract,sources,issues,call,tasks,persist,previous,retained):
        assert retained=={'F1','F2'}
        assert {v['information_id']:v['paragraph_ids'] for v in sources}=={'S1':['F1'],'S2':['F2','F-gap']}
        return issues

    monkeypatch.setattr('report_agents.company_incremental_editorial.review_amendments',review)
    issues=bounded_review(rows,original+[gap],'通用企业',call,{},lambda:None,
                          contract={'chapter':number},accepted_baseline=baseline)
    assert checked=={'S1','S2'} and [i['kind'] for i in issues]==['false_gap']


def test_incremental_gap_checks_reused_sources_when_period_or_destination_changes():
    from report_agents.company_incremental_editorial import added_gap_snippets

    old = {'finding_id': 'P', 'aspect': '销售', 'text': '范围为2025年度。尚无人员离职记录。'}
    baseline = {'findings': [old]}
    assert added_gap_snippets([old], baseline) == {}
    assert added_gap_snippets([{**old, 'aspect': '研发'}], baseline) == {
        'P': '范围为2025年度。\n尚无人员离职记录。'}
    assert added_gap_snippets([{**old, 'text': old['text'].replace('2025', '2026')}], baseline) == {
        'P': '范围为2026年度。\n尚无人员离职记录。'}
    assert added_gap_snippets([{**old, 'aspect': '研发'}], baseline, scoped=False) == {}


def test_reworded_gap_context_limits_reaudit_to_the_gap_on_fresh_or_resumed_plan(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE', 'practical_core')
    row = {'information_id': 'S1', 'text': '原件披露2026年研发员工离职人数。',
           'context': {}, 'provenance': [], 'evidence_ids': [],
           'decision': {'status': 'use', 'chapter': 8, 'aspect': '研发'}}
    stable = {'finding_id': 'stable', 'text': row['text'], 'information_ids': ['S1'], 'aspect': '研发'}
    gap = {'finding_id': 'gap', 'text': '统计范围是2025年度。尚无研发离职人数。',
           'information_ids': [], 'aspect': '研发'}
    baseline = {'rows': [row], 'findings': [stable, gap], 'review': {
        'paragraphs': [], 'critical_checks': [], 'sources': [
            {'information_id': 'S1', 'status': 'pass', 'paragraph_ids': ['stable'], 'reason': '原件已核对'}]}}
    current = [stable, {**gap, 'text': gap['text'].replace('2025', '2026')}]
    class Captured(Exception):
        pass

    def plan(tasks):
        outgoing = []

        def preflight(role, requests):
            assert role == '公司章节原文保留审稿'
            outgoing.extend(requests)
            raise Captured()

        with pytest.raises(Captured):
            bounded_review([row], current, '样本公司', lambda *_: pytest.fail('paid dispatch'), tasks,
                           lambda: None, contract={'chapter': 8}, accepted_baseline=baseline,
                           preflight=preflight)
        return outgoing

    tasks = {}
    requests = plan(tasks)
    request, = requests
    packet = json.loads(request.rsplit('资料：\n', 1)[1])
    assert [(p['paragraph_id'], p['text']) for p in packet['body']] == [
        ('gap', '统计范围是2026年度。\n尚无研发离职人数。')]
    assert [source['information_id'] for source in packet['sources']] == ['S1']
    assert plan(json.loads(json.dumps(tasks))) == requests


def test_source_review_reuses_order_only_changes_but_rechecks_changed_evidence():
    from report_agents.company_incremental_editorial import reusable_review

    rows = [{'information_id': 'S1','text': '公司披露员工人数。'},
            {'information_id': 'S2','text': '公司披露统计期间。'}]
    finding = {'finding_id': 'P', 'aspect': '人员', 'text': '员工总数按年末统计。',
               'information_ids': ['S1', 'S2'], 'content_role': 'body'}
    verdicts = [{'information_id': row['information_id'], 'paragraph_ids': ['P'], 'status': 'pass'} for row in rows]
    baseline = {'rows': rows, 'findings': [finding],
                'review': {'sources': verdicts, 'paragraphs': [], 'critical_checks': []}}
    reordered = {**finding, 'information_ids': ['S2', 'S1']}
    retained, clean = reusable_review(rows, [reordered], baseline)
    assert set(retained) == {'S1', 'S2'} and clean == {'P'}
    assert reusable_review(rows, [{**reordered, 'text': '员工总数按年初统计。'}], baseline) == ({}, set())
    assert reusable_review(rows, [{**reordered, 'information_ids': ['S1']}], baseline) == ({}, set())
    assert reusable_review([rows[0], {**rows[1], 'text': '公司调整了统计期间。'}], [reordered], baseline) == ({}, set())


def test_oversized_source_record_repair_requeues_smaller_batches(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':f'S{i}','text':f'Fact {i}','context':{},'provenance':[],
           'evidence_ids':[],'decision':{'status':'use','chapter':6}} for i in range(2)]
    finding={'finding_id':'P','aspect':'Section','text':'Verified facts.','information_ids':['S0','S1']}
    calls=[]
    def final(rows,findings,target,contract,sources,issues,*rest):
        return {s['information_id'] for s in sources}
    monkeypatch.setattr('report_agents.company_practical_review.practical_review',final)
    def call(role,request):
        data=json.loads(request.rsplit('资料：\n',1)[1])
        ids=[r['information_id'] for r in data['sources']]
        calls.append(ids)
        if len(ids)==2:
            return {'sources':[],'issues':[],'malformed_record':'x'*58000}
        return {'sources':[{'information_id':ids[0],'status':'pass','paragraph_ids':['P'],
                            'reason':'Evidence verified'}],'issues':[]}
    assert bounded_review(rows,[finding],'Example',call,{},lambda:None,contract={'chapter':6})=={'S0','S1'}
    assert calls==[['S0','S1'],['S0'],['S1']]


@pytest.mark.parametrize('source, draft, kind, expected', [
    ('截至上年年末，扩产项目尚未投产。', '扩产项目目前尚未投产。', 'wrong_time',
     '历史材料只证明其明确时点的状态'),
    ('已核准补贴100万元，拨付情况未披露。', '实际到账金额为0元。', 'wrong_amount',
     '未知金额写未确认，零值须有同一口径的直接证据'),
])
def test_practical_review_and_local_repair_share_evidence_bounds(source, draft, kind, expected):
    from report_agents.company_bounded_editorial import bounded_repair

    rows = [{'information_id': 'I', 'text': source, 'context': {}, 'evidence_ids': ['E']}]
    findings = [{'finding_id': 'P', 'text': draft, 'information_ids': ['I']}]
    issue = {'issue_id': 'X', 'kind': kind, 'paragraph_ids': ['P'], 'source_ids': ['I'],
             'source_meaning': source, 'output_meaning': draft, 'reason': '混淆事实阶段'}
    calls = []

    def call(role, prompt):
        calls.append(role)
        assert expected in prompt
        if role == '公司核心事实局部修改':
            return {'replacements': [{'paragraph_id': 'P', 'text': source, 'information_ids': ['I']}]}
        return {'paragraphs': [{'paragraph_id': 'P', 'status': 'block', 'source_ids': ['I'], 'reason': issue['reason']}],
                'critical_checks': [{'paragraph_id': 'P', 'status': 'block', 'source_ids': ['I'],
                                     'kind': 'direct_fact', 'claim': draft, 'evidence_check': source}],
                'source_issue_decisions': [{'issue_id': 'SRC-0', 'status': 'block', 'reason': issue['reason']}],
                'issues': [], 'advice': [], 'summary_delivery_checks': []}

    verdict = {'information_id': 'I', 'status': 'block', 'paragraph_ids': ['P'], 'reason': issue['reason']}
    review = practical_review(rows, findings, '示例企业', {}, [verdict], [issue], call, {}, lambda: None)
    assert [item['kind'] for item in review['issues']] == [kind]
    repaired = bounded_repair(rows, findings, review['issues'], '示例企业', {}, call, {}, lambda: None)
    assert repaired['replacements'][0]['text'] == source
    assert calls == ['公司整章实用验收', '公司核心事实局部修改']


@pytest.mark.parametrize('status',['block','advice','resolved','citation_location_only'])
@pytest.mark.parametrize('company',['制造企业甲','服务企业乙'])
def test_overall_acceptance_preserves_audits_and_explicit_verdicts(company,status):
    rows=[{'information_id':'I','text':company+'实际已有合作方评价。','context':{'subject_basis':'母公司现金流量表'},'evidence_ids':['E']}]
    findings=[{'finding_id':'P','text':company+'缺少评价，但合作方肯定其服务。','information_ids':['I']}]
    source={'information_id':'I','status':'block','paragraph_ids':['P'],'reason':'已有评价，缺口措辞不准确'}
    kind='wrong_subject' if status=='citation_location_only' else 'false_gap'
    issue={'issue_id':'X','kind':kind,'paragraph_ids':['P'],'source_ids':['I'],
           'source_meaning':'已有评价','output_meaning':'缺少评价','reason':'缺口措辞'}
    calls=[];tasks={}
    def call(role,prompt):
        calls.append(role)
        assert '不做逐句细审' in prompt
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        assert data['issue_source_contexts']['I']['subject_basis']=='母公司现金流量表'
        assert data['completed_source_audits']==[{'information_id':'I','status':'block'}]
        verdict='block' if status in {'block','citation_location_only'} else 'advice'
        assert company in json.dumps(data['issue_originals'],ensure_ascii=False)
        answer={'paragraphs':[{'paragraph_id':'P','status':verdict,'source_ids':['I'],'reason':'整体判断'}],
                'critical_checks':[{'paragraph_id':'P','status':verdict,'source_ids':['I'],'kind':'direct_fact',
                                    'claim':'合作方评价','evidence_check':'已核原文记录实际评价'}],
                'source_issue_decisions':[{'issue_id':'SRC-0','status':verdict if status=='citation_location_only' else status,
                    'reason':'同一报告内片段定位有误' if status=='citation_location_only' else '整体实质性判断',
                    'material_impact':'citation_location_only' if status=='citation_location_only' else 'key_evidence_omission',
                    'impact_reason':'' if status=='citation_location_only' else '主要问题所需的评价证据整段漏用，导致主要问题未回答'}],
                'issues':[],'advice':[],'summary_delivery_checks':[
                    {'paragraph_id':'P','contains_evidence_gap':False,'reason':'Misclassified body paragraph'}]}
        if status=='advice':
            answer['critical_checks']=[]
            answer['advice']=[{'reason':'一般文字建议'}]
        return answer
    result=practical_review(rows,findings,company,{},[source],[issue],call,tasks,lambda:None)
    assert result['summary_delivery_checks']==[]
    assert bool(result['issues'])==(status=='block')
    assert result['sources'][0]['status']==('block' if status=='block' else 'advice')
    assert result['issue_crosschecks'][0]['original_issue']['reason']==issue['reason']
    if status=='citation_location_only':
        assert result['issue_crosschecks'][0]['decision']['status']=='advice'
        assert all(result[field][0]['status']=='advice' for field in ('paragraphs','critical_checks','sources'))
    if status=='advice':
        assert result['critical_checks'][0]['check_scope']=='paragraph_overall'
        assert result['critical_checks'][0]['status']=='advice'
        assert result['advice']==['一般文字建议']
    assert practical_review(rows,findings,company,{},[source],[issue],lambda *a:pytest.fail('repeated paid audit'),tasks,lambda:None)==result
    assert calls==['公司整章实用验收']


@pytest.mark.parametrize('origin',['source','overall'])
@pytest.mark.parametrize('source_text,draft_text,kind',[
    ('股份支付计入所有者权益的金额262,849,226.23元。',
     '股份支付间接体现研发团队稳定性或激励力度。','unsupported_claim'),
    ('本公司的记账本位币为人民币。','记账本位币人民币，全公司统一。','misleading_scope'),
])
def test_minor_details_never_trigger_repair_or_additional_calls(origin,source_text,draft_text,kind):
    rows=[{'information_id':'I','text':source_text,'context':{},'evidence_ids':['E']}]
    findings=[{'finding_id':'P','text':draft_text,'information_ids':['I']}]
    issue={'issue_id':'X','kind':kind,'paragraph_ids':['P'],'source_ids':['I'],
           'source_meaning':source_text,'output_meaning':draft_text,'reason':'措辞范围或轻微推断缺少直接依据'}
    source={'information_id':'I','status':'block' if origin=='source' else 'pass',
            'paragraph_ids':['P'],'reason':'原文核验记录'}
    calls=[];tasks={}
    def call(role,prompt):
        calls.append(role)
        assert '不要求修改，不为其追加核对' in prompt
        assert '研发团队稳定性' in prompt and '全公司统一' in prompt
        return {'paragraphs':[{'paragraph_id':'P','status':'block','source_ids':['I'],'reason':'局部细节意见'}],
            'critical_checks':[{'paragraph_id':'P','kind':'conclusion','claim':draft_text,
                'evidence_check':'局部表述不严密','source_ids':['I'],'status':'block'}],
            'source_issue_decisions':[{'issue_id':'SRC-0','status':'block','reason':issue['reason']}]
                if origin=='source' else [],
            'issues':[{**issue,'material_impact':'minor_detail','impact_reason':''}] if origin=='overall' else [],
            'advice':[],'summary_delivery_checks':[]}
    source_issues=[issue] if origin=='source' else []
    result=practical_review(rows,findings,'任意公司',{},[source],source_issues,call,tasks,lambda:None)
    assert result['issues']==[]
    assert all(r['status']!='block' for key in ('paragraphs','sources','critical_checks') for r in result[key])
    assert result['issue_crosschecks'][0]['decision']['status']=='advice'
    def forbidden(*args):pytest.fail('minor detail caused another paid call')
    assert practical_review(rows,findings,'任意公司',{},[source],source_issues,forbidden,tasks,lambda:None)==result
    assert calls==['公司整章实用验收']


@pytest.mark.parametrize('kind,impact',[
    ('wrong_subject',{}),('wrong_amount',{}),('wrong_time',{}),('negation_reversal',{}),
    ('wrong_amount',{'material_impact':'citation_location_only'}),
    ('wrong_time',{'material_impact':'citation_location_only'}),
    ('unsupported_claim',{'material_impact':'core_conclusion','impact_reason':'主要结论把亏损写成盈利'}),
    ('false_gap',{'material_impact':'key_evidence_omission','impact_reason':'整段经营计划漏用导致主要问题未回答'}),
])
def test_material_errors_remain_blockers(kind,impact):
    from report_agents.company_practical_review import materiality_decision
    decision={'status':'block','reason':'实质错误',**impact}
    assert materiality_decision({'kind':kind},decision)==decision


def test_large_context_reuses_complete_read_facts_and_still_blocks_wrong_amount(monkeypatch):
    from copy import deepcopy
    from report_agents.company_bounded_editorial import bounded_review
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':iid,'text':text,'context':{'context_quote':'相邻完整原文'*12000,
        'period':'2026年上半年','currency':'人民币','subject_basis':'目标公司'},'evidence_ids':[]}
        for iid,text in [('I-a','公司营业收入100万元。'),('I-b','公司提供办公软件服务。')]]
    findings=[{'finding_id':'P','text':'公司营业收入200万元，提供办公软件服务。',
        'information_ids':['I-a','I-b']}]
    original=deepcopy(rows);calls=[];tasks={}
    issue={'issue_id':'X','kind':'wrong_amount','paragraph_ids':['P'],'source_ids':['I-a'],
        'source_meaning':'营业收入100万元','output_meaning':'营业收入200万元','reason':'关键金额错误'}
    def call(role,prompt):
        calls.append(role);data=json.loads(prompt.rsplit('资料：\n',1)[1])
        assert len(prompt.encode())<=57000
        if role=='公司章节原文保留审稿':
            assert data['source_audit_scope']=='verified_read_facts'
            assert data['body'][0]['text']==findings[0]['text']
            assert {r['information_id'] for r in data['sources']}=={'I-a','I-b'}
            assert '相邻完整原文'*50 not in prompt
            for row in data['sources']:
                context=data['contexts'][row['context_id']]
                assert context['period']=='2026年上半年' and context['currency']=='人民币'
                text=row['text']
                if isinstance(text,dict):text=data['texts'][text['text_ref']]
                assert text==next(r['text'] for r in rows if r['information_id']==row['information_id'])
            return {'sources':[{'information_id':r['information_id'],'status':'block' if r['information_id']=='I-a' else 'pass',
                'paragraph_ids':['P'],'reason':'核对已读原文事实'} for r in data['sources']], 'issues':[issue]}
        assert role=='公司整章实用验收'
        assert all(r['source_audit_scope']=='verified_read_facts' for r in data['completed_source_audits'])
        return {'paragraphs':[{'paragraph_id':'P','source_ids':['I-a','I-b'],'status':'block','reason':'关键金额错误'}],
            'critical_checks':[{'paragraph_id':'P','kind':'direct_fact','claim':'营业收入','evidence_check':'100万元被写成200万元',
                'source_ids':['I-a'],'status':'block'}],
            'source_issue_decisions':[{'issue_id':'SRC-0','status':'block','reason':'关键金额错误'}],
            'issues':[],'advice':[],'summary_delivery_checks':[]}
    result=bounded_review(rows,findings,'任意公司',call,tasks,lambda:None,contract={'chapter':6})
    assert result['issues'][0]['kind']=='wrong_amount' and result['paragraphs'][0]['status']=='block'
    assert rows==original
    assert all(r['source_audit_scope']=='verified_read_facts' for r in result['sources'])
    assert len(calls)==2
    assert bounded_review(rows,findings,'任意公司',lambda *a:pytest.fail('repeated paid review'),tasks,
        lambda:None,contract={'chapter':6})==result
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','strict_core')
    with pytest.raises(ValueError,match='native_task_record_exceeds_input_budget'):
        bounded_review(rows,findings,'任意公司',lambda *a:pytest.fail('strict path silently changed'),{},
            lambda:None,contract={'chapter':6})


def test_fresh_source_groups_share_requests_and_resume_with_the_same_payload(monkeypatch):
    import company_flow_state
    from report_agents.company_bounded_editorial import bounded_review

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    monkeypatch.setattr(company_flow_state,'CHAPTER_CALL_LIMIT',3)
    rows = [{'information_id':f'I-{n}', 'text':f'来源{n}披露本项数据。', 'context':{},
             'decision':{'status':'use', 'chapter':6, 'aspect':f'主题{n}'}} for n in range(4)]
    findings = [{'finding_id':f'P{n}', 'aspect':f'主题{n}', 'text':f'证据{n}。'+'业务要点'*780,
                 'information_ids':[row['information_id']]} for n, row in enumerate(rows)]
    class PreflightOnly(Exception):
        pass

    def requests(tasks):
        emitted = []
        def capture(role, prompts):
            assert role == '公司章节原文保留审稿'
            emitted.extend(prompts)
            raise PreflightOnly()
        with pytest.raises(PreflightOnly):
            bounded_review(rows, findings, '目标企业', lambda *_: pytest.fail('entered model transport'),
                           tasks, lambda:None, contract={'chapter':6}, preflight=capture)
        return emitted

    previous = requests({'_source_pack_fresh_groups_enabled':False})
    tasks = {}
    packed = requests(tasks)
    assert len(previous) == 4 and len(packed) < len(previous)
    covered = set()
    for prompt in packed:
        packet = json.loads(prompt.rsplit('资料：\n',1)[1])
        assert 'cross_batch_checks' in prompt
        bodies = {block['paragraph_id']:block['text'] for block in packet['body']}
        for source in packet['sources']:
            index = int(source['information_id'][-1])
            assert bodies[f'P{index}'] == findings[index]['text']
            covered.add(index)
    assert covered == set(range(4))
    assert requests(json.loads(json.dumps(tasks))) == packed
    monkeypatch.setattr(company_flow_state,'PROMPT_CHAR_LIMIT',max(map(len,previous))+256)
    assert requests({}) == previous


def test_legacy_fact_context_requires_exact_bytes_and_the_original_issuer():
    from hashlib import sha256
    from report_agents.company_bounded_editorial import _verified_fact_context_ids

    target='样本科技股份有限公司'
    fact='报告期末集团在岗人数100人。'
    raw=f'{target}2025年年度报告\n{fact}\n计数包含控股子公司。'
    source={'id':1,'content':raw,'url':'https://www.cninfo.com.cn/sample.pdf'}
    context={'scope':'group','subject_binding':{'issuer_document':False},
             'time_context':{'period':'2025'},'original_sha256':sha256(raw.encode()).hexdigest()}
    proof={'source_id':'1','native_quote':fact,'original_offset':raw.index(fact)}
    entry={'information_id':'I-one','text':fact,'context':context,'provenance':[proof]}
    assert _verified_fact_context_ids([entry],target,[source])=={'I-one'}
    assert not _verified_fact_context_ids([entry],target,[])
    assert not _verified_fact_context_ids([entry],'其他科技股份有限公司',[source])
    assert not _verified_fact_context_ids([entry],target,[{**source,'content':raw+'修订说明'}])
    assert not _verified_fact_context_ids([{**entry,'provenance':[{**proof,'original_offset':0}]}],target,[source])
    assert not _verified_fact_context_ids([{**entry,'context':{**context,'scope':'third_party_about_target'}}],target,[source])
    assert not _verified_fact_context_ids([entry],target,[{**source,'source_metadata':{'entity_validation':'rejected'}}])


def test_verified_fact_projection_retains_unverified_context_and_replays_the_same_tasks(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    monkeypatch.delenv('COMPANY_SOURCE_REVIEW_REUSE_VERIFIED_FACTS',raising=False)
    text='目标公司2025年开始商业运营。'
    rows=[{'information_id':'I-bound','text':text,'evidence_ids':['E-A'],
           'decision':{'chapter':3},'context':{'subject_binding':{'matched':True},'time_context':{'period':'2025'},
           'original_sha256':'a'*64,
           'context_quote':'已读原文的相邻页面'},'provenance':[{'native_quote':text,'original_offset':7}]},
          {'information_id':'I-other','text':'已有登记材料。','decision':{'chapter':3},
           'context':{'context_quote':'条件是目前仅列登记状态。','subject_binding':{'matched':True},
                      'time_context':{'period':'2025'}},
           'provenance':[{'native_quote':'已有登记材料。','original_offset':4}],'evidence_ids':['E-B']}]
    ids=[r['information_id'] for r in rows]
    findings=[{'finding_id':'P','text':text,'information_ids':ids}]
    tasks={};calls=[]

    def call(role,prompt):
        calls.append(role)
        packet=json.loads(prompt.rsplit('资料：\n',1)[1])
        if role=='公司章节原文保留审稿':
            assert packet['verified_read_fact_ids']==['I-bound']
            assert '相邻页面' not in prompt and '仅列登记状态' in prompt
            assert text in prompt and 'subject_binding' in prompt and 'time_context' in prompt
            return {'sources':[{'information_id':r['information_id'],'status':'pass',
                                'paragraph_ids':['P'],'reason':'已核对'} for r in rows],'issues':[]}
        return {'paragraphs':[{'paragraph_id':'P','source_ids':ids,'status':'pass','reason':'已核对'}],
                'critical_checks':[], 'source_issue_decisions':[], 'issues':[], 'advice':[], 'summary_delivery_checks':[]}

    result=bounded_review(rows,findings,'目标公司',call,tasks,lambda:None,contract={'chapter':3})
    assert len(calls)==2
    assert {r['information_id']:r.get('source_audit_scope') for r in result['sources']}=={
        'I-bound':'verified_read_facts','I-other':None}
    monkeypatch.setenv('COMPANY_SOURCE_REVIEW_REUSE_VERIFIED_FACTS','false')
    assert bounded_review(rows,findings,'目标公司',lambda *a:pytest.fail('existing promoted packet repeated'),
                          tasks,lambda:None,contract={'chapter':3})==result
    from report_agents import company_semantic_review
    original_policy=company_semantic_review.policy
    monkeypatch.setattr(company_semantic_review,'policy',
        lambda **kw:'new-overall-review-policy' if kw.get('scoped') is False else original_policy(**kw))
    assert bounded_review(rows,findings,'目标公司',lambda *a:pytest.fail('unchanged source packet repeated'),
                          tasks,lambda:None,contract={'chapter':3})==result

    class StopBeforeDispatch(RuntimeError):
        pass

    def preflight(role, requests):
        assert role=='公司章节原文保留审稿'
        request,=requests
        assert '新增事实' in request
        raise StopBeforeDispatch

    changed=[{**rows[0],'text':text+'新增事实。'},rows[1]]
    with pytest.raises(StopBeforeDispatch):
        bounded_review(changed,findings,'目标公司',lambda *a:pytest.fail('changed packet not checked'),
                       tasks,lambda:None,contract={'chapter':3},preflight=preflight)


def test_fresh_source_audit_routes_verified_literal_to_the_owning_batch():
    from report_agents.company_bounded_editorial import bounded_review
    from report_agents.company_task_batches import digest

    aspect='沿革'
    quote='公司于2024年度正式设立了新的业务团队。'
    rows=[{'information_id':f'I-{index:02}', 'text':quote if index==0 else f'历史资料第{index}项。',
           'decision':{'chapter':3,'aspect':aspect},'evidence_ids':[]} for index in range(13)]
    source_id=rows[0]['information_id']
    literal_id='F-'+digest([aspect,source_id,quote])[:16]
    findings=[{'finding_id':literal_id,'aspect':aspect,'text':f'据原文披露：「{quote}」','information_ids':[source_id]},
              {'finding_id':'authored','aspect':aspect,'text':'仍未披露具体人员名单。',
               'information_ids':[rows[1]['information_id']]}]

    class Captured(Exception):
        pass

    def plan(tasks):
        packets=[]
        def preflight(role, requests):
            packets.extend(json.loads(req.rsplit('资料：\n',1)[1]) for req in requests)
            raise Captured()
        with pytest.raises(Captured):
            bounded_review(rows,findings,'目标公司',lambda *a:pytest.fail('preflight enabled transport'),
                           tasks,lambda:None,contract={'chapter':3},preflight=preflight)
        return packets

    tasks={}
    packets=plan(tasks)
    assert len(packets)==2 and plan(tasks)==packets
    assert {item['information_id'] for packet in packets for item in packet['sources']}=={
        row['information_id'] for row in rows}
    for packet in packets:
        para={p['paragraph_id']:p['text'] for p in packet['body']}
        assert (literal_id in para)==any(s['information_id']==source_id for s in packet['sources'])
        assert para['authored']=='仍未披露具体人员名单。'
    old=plan({'_source_layout':[[row['information_id'] for row in rows[:12]],[rows[-1]['information_id']]]})
    assert all(literal_id in {p['paragraph_id'] for p in packet['body']} for packet in old)


@pytest.mark.parametrize('retained',[set(),{'P-0'}])
def test_changed_body_review_protects_already_sent_transport_packets(monkeypatch,retained):
    from report_agents.company_incremental_editorial import review_amendments

    class Captured(Exception):
        pass

    def previously_sent(role,wire):
        return (role,wire)==('公司整章实用验收','only safe exact request')

    def review_sections(rows,findings,target,contract,sources,issues,call,tasks,persist,*,preflight,has_model_request):
        assert len(findings)==14-len(retained)
        assert has_model_request('公司整章实用验收','only safe exact request')
        assert not has_model_request('公司整章实用验收','new combined request')
        raise Captured()

    monkeypatch.setattr('report_agents.company_practical_review.review_sections',review_sections)
    findings=[{'finding_id':f'P-{i}','text':f'已有正文{i}','information_ids':[]} for i in range(14)]
    with pytest.raises(Captured):
        review_amendments([],findings,'示例公司',{'chapter':6},[],[],
            lambda *a:pytest.fail('unexpected transport'),{},lambda:None,{},retained,
            preflight=lambda *a:None,include_retained_context=False,has_model_request=previously_sent)


def test_section_review_preflights_every_uncached_packet_before_dispatch():
    from report_agents.company_practical_review import review_sections
    from report_agents.company_task_batches import task_prompt_keys

    rows=[{'information_id':'I-1','text':'公司披露经营情况。','evidence_ids':[]}]
    findings=[{'finding_id':f'P{i}','text':f'第{i}段列示已披露营业收入。','information_ids':['I-1']}
              for i in range(31)]
    sources=[{'information_id':'I-1','status':'pass','paragraph_ids':[],'reason':'已核对'}]
    history=[]
    tasks={}

    class StopBeforeDispatch(RuntimeError):
        pass

    def preflight(requests):
        history.append(list(requests))
        raise StopBeforeDispatch

    def run():
        with pytest.raises(StopBeforeDispatch):
            review_sections(rows,findings,'测试公司',{},sources,[],
                            lambda *args:pytest.fail('request sent before batch preflight'),tasks,lambda:None,
                            preflight=preflight)

    run()
    assert len(history[-1])==2
    role,wire=history[-1][0]
    _,key,_=task_prompt_keys(role,wire,'practical-overall-v3-details-nonblocking')
    tasks[key]={'role':role}
    run()
    assert history[-1]==history[-2]
    tasks[key]['answer']={}
    run()
    assert history[-1]==history[-2][1:]


def test_source_preflight_counts_paused_task_without_reply(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review
    from report_agents.company_semantic_review import policy
    from report_agents.company_task_batches import task_prompt_keys

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':'I-1','text':'公司营业收入为100万元。','evidence_ids':[]}]
    findings=[{'finding_id':'P','text':rows[0]['text'],'information_ids':['I-1']}]
    tasks={}
    planned=[]

    class StopBeforeDispatch(RuntimeError):
        pass

    def preflight(role, requests):
        planned.append((role,list(requests)))
        raise StopBeforeDispatch

    def run():
        with pytest.raises(StopBeforeDispatch):
            bounded_review(rows,findings,'目标公司',lambda *a:pytest.fail('unexpected dispatch'),
                           tasks,lambda:None,contract={'chapter':6},preflight=preflight)

    run()
    role, [request]=planned[-1]
    _,key,_=task_prompt_keys(role,request,policy(scoped=False))
    tasks[key]={'role':role}
    run()
    assert planned[-1]==(role,[request])
    tasks[key]['answer']={'sources':[{'information_id':'I-1','status':'pass',
        'paragraph_ids':['P'],'reason':'已核对'}],'issues':[]}
    run()
    assert planned[-1]==(role,[])


def test_native_audit_retries_only_invalid_or_conflicting_source_verdicts(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    ids=['I-keep','I-duplicate','I-invalid','I-conflict']
    rows=[{'information_id':iid,'text':f'资料{i}已归档。','evidence_ids':[],
           'decision':{'chapter':3},'context':{}} for i,iid in enumerate(ids)]
    findings=[{'finding_id':'P','text':'已有四条来源。','information_ids':ids}]
    requests=[]

    def verdict(iid):
        return {'information_id':iid,'paragraph_ids':['P'],'status':'pass','reason':'已核对'}

    def call(role,prompt):
        packet=json.loads(prompt.rsplit('资料：\n',1)[1])
        if role=='公司章节原文保留审稿':
            given={r['information_id'] for r in packet['sources']}
            requests.append(given)
            if len(requests)==1:
                return {'sources':[verdict('I-keep'),verdict('I-duplicate'),verdict('I-duplicate'),
                    {**verdict('I-invalid'),'paragraph_ids':['missing']},
                    verdict('I-conflict'),{**verdict('I-conflict'),'status':'block'}],'issues':[]}
            assert given=={'I-invalid','I-conflict'}
            return {'sources':[verdict(iid) for iid in given],'issues':[]}
        assert role=='公司整章实用验收'
        return {'paragraphs':[{'paragraph_id':'P','source_ids':ids,'status':'pass','reason':'已核对'}],
                'critical_checks':[],'source_issue_decisions':[],'issues':[],'advice':[],'summary_delivery_checks':[]}

    result=bounded_review(rows,findings,'目标公司',call,{},lambda:None,contract={'chapter':3})
    assert requests==[set(ids),{'I-invalid','I-conflict'}]
    assert {item['information_id'] for item in result['sources']}==set(ids)


@pytest.mark.parametrize('paid_already',[False,True])
def test_verified_financial_replay_only_uses_old_prose_for_exact_paid_source_receipts(monkeypatch,paid_already):
    from report_agents.company_bounded_editorial import bounded_review
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    row={'information_id':'I-bound','text':'本期资本承诺10元。','evidence_ids':[],
         'decision':{'chapter':3},'context':{}}
    old=[{'finding_id':'P','text':'本期资本承诺20元。','information_ids':['I-bound']}]
    new=[{**old[0],'text':row['text']}]
    tasks={}; roles=[]; priming=paid_already

    def call(role,prompt):
        roles.append(role)
        packet=json.loads(prompt.rsplit('资料：\n',1)[1])
        expected=old[0]['text'] if priming else new[0]['text']
        if role=='公司章节原文保留审稿':
            assert packet['body'][0]['text']==expected
            return {'sources':[{'information_id':'I-bound','paragraph_ids':['P'],'status':'pass','reason':'已核'}],
                    'issues':[]}
        assert packet['paragraphs'][0]['text']==expected
        if not priming:assert '修正前' in packet['chapter_contract']['review_scope']
        return {'paragraphs':[{'paragraph_id':'P','source_ids':['I-bound'],'status':'pass','reason':'已核'}],
                'critical_checks':[],'source_issue_decisions':[],'issues':[],'advice':[],'summary_delivery_checks':[]}

    if paid_already:
        bounded_review([row],old,'目标公司',call,tasks,lambda:None,contract={'chapter':3})
        roles.clear();priming=False
    result=bounded_review([row],new,'目标公司',call,tasks,lambda:None,contract={'chapter':3},source_audit_findings=old)
    assert roles==(['公司整章实用验收'] if paid_already else ['公司章节原文保留审稿','公司整章实用验收'])
    assert result['paragraphs'][0]['status']=='pass'


def test_practical_section_packing_keeps_full_paragraphs_and_reuses_the_packed_receipt():
    from report_agents.company_practical_review import review_sections

    findings=[{'finding_id':'P1','text':'这次核验未覆盖门店分布。','information_ids':[],
               'aspect':'门店','content_role':'evidence_gap'},
              {'finding_id':'P2','text':'这次核验未覆盖境外业务。','information_ids':[],
               'aspect':'境外业务','content_role':'evidence_gap'}]
    packets=[]
    def reply(role,wire):
        assert role=='公司整章实用验收'
        packet=json.loads(wire.rsplit('资料：\n',1)[1])
        packets.append(packet)
        return {'paragraphs':[{'paragraph_id':p['paragraph_id'],'source_ids':[],
                               'status':'pass','reason':'准确说明核验范围。'} for p in packet['paragraphs']],
                'critical_checks':[],'source_issue_decisions':[],'issues':[],'advice':[],'summary_delivery_checks':[]}
    tasks={}
    def review(call):
        return review_sections([],findings,'示例公司',{'sections':['门店','境外业务']},[],[],call,tasks,lambda:None)
    result=review(reply)
    assert len(packets)==1
    assert [p['text'] for p in packets[0]['paragraphs']]==[p['text'] for p in findings]
    assert review(lambda *args:pytest.fail('合并后的终审请求被重复发送'))==result


def test_source_audit_table_keeps_cited_rows_and_uncertain_rows_without_changing_body():
    from report_agents.company_bounded_editorial import source_table_rows

    first='I-1234567890ABCDEF'
    other='I-1111111111111111'
    unknown='I-2222222222222222'
    header=['引文按公司披露口径。','| 项目 | 金额和来源 |','| --- | --- |']
    own=f'| 本期收入 | 100 元 [{first}] [{other}] |'
    foreign=f'| 另一业务收入 | 200 元 [{other}] |'
    gap=f'| 国外收入 | 未列明 [{other}] |'
    unbound=f'| 营收小计 | 300 元 [{unknown}] |'
    no_citation='| 总计 | 400 元 |'
    closing='数据为合并口径。'
    original='\n'.join([*header,own,foreign,gap,unbound,no_citation,closing])
    paragraph={'paragraph_id':'P','text':original,'source_ids':[first,other],'content_role':'body'}
    projected=source_table_rows(paragraph,{first})
    assert projected['table_rows_excerpted']
    assert projected['text'].splitlines()==[*header,own,gap,unbound,no_citation,closing]
    assert source_table_rows(paragraph,{other})==paragraph
    assert paragraph['text']==original


def test_compact_source_packet_preserves_a_legacy_transport_receipt_without_task_state(monkeypatch):
    from report_agents import company_bounded_editorial as bounded
    from report_agents import company_chapter_synthesis as synthesis
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    row={'information_id':'I-known','text':'已登记的实收资本为100元。','evidence_ids':[],
         'decision':{'chapter':3},'context':{'unit':'元'}}
    findings=[{'finding_id':'P','text':row['text'],'information_ids':['I-known']}]
    contract={'chapter':3}
    original=synthesis.evidence_packet

    class ReachedSourceAudit(Exception):pass

    def intercept(role,prompt):
        assert role=='公司章节原文保留审稿'
        raise ReachedSourceAudit(prompt)

    with monkeypatch.context() as isolated:
        isolated.setattr(synthesis,'evidence_packet',lambda rows,**kwargs:original(rows))
        with pytest.raises(ReachedSourceAudit) as legacy:
            bounded.bounded_review([row],findings,'目标公司',intercept,{},lambda:None,contract=contract)
    legacy_prompt=str(legacy.value)
    with pytest.raises(ReachedSourceAudit) as compact:
        bounded.bounded_review([row],findings,'目标公司',intercept,{},lambda:None,contract=contract)
    assert str(compact.value)!=legacy_prompt
    with pytest.raises(ReachedSourceAudit) as resumed:
        bounded.bounded_review([row],findings,'目标公司',intercept,{},lambda:None,contract=contract,
            has_model_request=lambda role,prompt:prompt==legacy_prompt)
    assert str(resumed.value)==legacy_prompt


@pytest.mark.parametrize('reuse_table_audit', [False, True])
def test_prior_source_review_rechecks_changed_sources_and_keeps_current_prose_gate(monkeypatch, reuse_table_audit):
    from report_agents.company_bounded_editorial import bounded_review

    rows=[{'information_id':iid,'text':text,'context':{},'provenance':[],'evidence_ids':[]}
          for iid,text in [('S1','合并营业收入为100万元。'),('S2','公司于2026年成立。')]]
    original=[{'finding_id':f'P{index}','text':row['text'],'information_ids':[row['information_id']]}
              for index,row in enumerate(rows,1)]
    findings=[{**original[0],'text':'公司合并录得营业收入100万元。'},original[1]]
    verdicts=[{'information_id':row['information_id'],'status':'pass',
               'paragraph_ids':[finding['finding_id']],'reason':'已核对原件'}
              for row,finding in zip(rows,original)]
    old={'rows':rows,'findings':original,'review':{'paragraphs':[],'critical_checks':[],'sources':verdicts}}
    seen=[]
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')

    class ReachedCurrentReview(RuntimeError):
        pass

    def call(role, request):
        data=json.loads(request.rsplit('资料：\n',1)[1])
        seen.append(role)
        if role=='公司章节原文保留审稿':
            assert not reuse_table_audit
            assert [source['information_id'] for source in data['sources']]==['S1']
            return {'sources':[verdicts[0]],'issues':[]}
        assert role=='公司整章实用验收'
        assert [item['text'] for item in data['paragraphs']]==[f['text'] for f in findings]
        assert {item['information_id'] for item in data['completed_source_audits']}=={'S1','S2'}
        raise ReachedCurrentReview

    with pytest.raises(ReachedCurrentReview):
        bounded_review(rows,findings,'目标公司',call,{},lambda:None,
                       contract={'chapter':8},prior_source_review=old,reuse_table_audit=reuse_table_audit)
    assert len(seen)==(1 if reuse_table_audit else 2)


def test_partial_historical_source_receipt_does_not_reuse_changed_routing_or_new_gap(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':iid,'text':text,'context':{},'provenance':[],'evidence_ids':[]}
          for iid,text in [('S1','原件披露营业收入100万元。'),('S2','原件披露收款计划。')]]
    old_findings=[{'finding_id':f'P{i}','text':r['text'],'information_ids':[r['information_id']]}
                  for i,r in enumerate(rows)]
    verdicts=[{'information_id':r['information_id'],'paragraph_ids':[f['finding_id']],
               'status':'pass','reason':'原件已核对'} for r,f in zip(rows,old_findings)]
    baseline={'rows':rows,'findings':old_findings,'unchanged_source_ids':{'S1'},
              'complete_source_match':False,'review':{'paragraphs':[],'critical_checks':[],'sources':verdicts}}
    # Routing can change even if the model-facing source payload is identical.
    current=[rows[0],{**rows[1],'decision':{'voice':'第三方记录'}}]
    findings=old_findings+[{'finding_id':'Gap','text':'本次材料未披露离职人数。',
                             'information_ids':[],'content_role':'evidence_gap'}]
    scopes={}

    class StopBeforeProvider(Exception):
        pass

    def preflight(role,prompts):
        for request in prompts:
            packet=json.loads(request.rsplit('资料：\n',1)[1])
            for source in packet['sources']:
                scopes.setdefault(source['information_id'],set()).update(p['paragraph_id'] for p in packet['body'])
        raise StopBeforeProvider

    with pytest.raises(StopBeforeProvider):
        bounded_review(current,findings,'某公司',lambda *a:pytest.fail('paid request'),{},lambda:None,
                       contract={'chapter':8},prior_source_review=baseline,preflight=preflight)
    assert scopes['S1']=={'Gap'}
    assert {'P1','Gap'}<=scopes['S2']


def test_annual_case_scope_audits_the_filing_and_not_every_unrelated_source(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review
    from report_agents.company_case_table import scope_annual_case_disclosures
    from report_agents.company_editorial import record_payload

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    annual={'information_id':'annual','text':'√本年度公司无重大诉讼、仲裁事项。涉嫌违法违规、受到处罚及整改情况□适用√不适用',
            'provenance':[{'source_title':'公司2024年年度报告'}],'context':{},'evidence_ids':[]}
    case={'information_id':'case','text':'本件诉讼记录的案由为租赁争议。','context':{},'provenance':[],'evidence_ids':[]}
    rows=[{**record,'decision':{'status':'use','chapter':9}} for record in (annual,case)]
    saved=[{'finding_id':'annual-p','text':'公司年报披露当前无重大诉讼及违规处罚记录，且未披露判决金额。','information_ids':['annual']},
           {'finding_id':'case-p','text':case['text'],'information_ids':['case']}]
    narrowed=scope_annual_case_disclosures(saved,{r['information_id']:r for r in rows})
    assert narrowed!=saved
    prior={'rows':[record_payload(r) for r in rows],'findings':saved,'unchanged_source_ids':{'annual','case'},
           'review':{'paragraphs':[],'critical_checks':[],'sources':[
               {'information_id':r['information_id'],'paragraph_ids':[f['finding_id']],'status':'pass','reason':'此前已核对'}
               for r,f in zip(rows,saved)]}}

    class SourcePlanReady(Exception):
        pass

    def outgoing(findings):
        identifiers=set()
        def preflight(role,prompts):
            for request in prompts:
                packet=json.loads(request.rsplit('资料：\n',1)[1])
                identifiers.update(source['information_id'] for source in packet['sources'])
            raise SourcePlanReady

        with pytest.raises(SourcePlanReady):
            bounded_review(rows,findings,'某公司',lambda *a:pytest.fail('paid request'),{},lambda:None,
                           contract={'chapter':9},prior_source_review=prior,preflight=preflight)
        return identifiers

    assert outgoing(narrowed)=={'annual'}
    broadened=[{**narrowed[0],'text':narrowed[0]['text']+'本次全部材料也未披露具体案件。'},narrowed[1]]
    assert outgoing(broadened)=={'annual','case'}


def test_prior_review_reuses_only_source_verified_independent_excerpts(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review
    from report_agents.company_task_batches import digest
    from report_agents.company_required_facts import exact_generated_excerpt

    iid='I-a'
    literal='报告期合并营业收入为100万元。'
    rows=[{'information_id':iid,'text':literal,'context':{},'provenance':[],'evidence_ids':[]}]
    quote={'finding_id':'F-'+digest(['经营',iid,literal])[:16],'text':f'据原文披露：「{literal}」',
           'information_ids':[iid],'aspect':'经营'}
    authored={'finding_id':'P','text':'公司经营有所改善。','information_ids':[iid],'aspect':'经营'}
    stable={iid:literal}
    assert exact_generated_excerpt(quote,stable)
    assert not exact_generated_excerpt({**quote,'finding_id':'P'},stable)
    assert not exact_generated_excerpt(quote,{iid:literal.replace('100','200')})
    assert not exact_generated_excerpt({**quote,'text':quote['text']+'由此可见公司盈利。'},stable)
    original=[quote,authored]
    paragraphs=[{'paragraph_id':f['finding_id'],'source_ids':[iid],'status':'pass','reason':'此前核对'}
                for f in original]
    old_checks=[{'paragraph_id':f['finding_id'],'kind':'direct_fact','claim':f['text'],'evidence_check':'此前核对',
                 'source_ids':[iid],'status':'pass'} for f in original]
    source={'information_id':iid,'paragraph_ids':[f['finding_id'] for f in original],'status':'pass','reason':'此前核对'}
    baseline={'rows':rows,'findings':original,'review':{'paragraphs':paragraphs,'critical_checks':old_checks,
               'summary_delivery_checks':[],'sources':[source]}}
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    seen=[]

    def review(role,wire):
        assert role=='公司整章实用验收'
        packet=json.loads(wire.rsplit('资料：\n',1)[1])
        seen.extend(p['paragraph_id'] for p in packet['paragraphs'])
        assert packet['chapter_contract']['read_only_context']==[]
        return {'paragraphs':[paragraphs[1]],'critical_checks':[old_checks[1]],'summary_delivery_checks':[],
                'source_issue_decisions':[],'issues':[],'advice':[]}

    result=bounded_review(rows,original,'某公司',review,{},lambda:None,
                          contract={'chapter':2},prior_source_review=baseline)
    assert seen==['P']
    assert paragraphs[0] in result['paragraphs'] and old_checks[0] in result['critical_checks']
    assert set(result['sources'][0]['paragraph_ids'])=={f['finding_id'] for f in original}


def test_legacy_source_split_joins_unsent_fragments_without_losing_paragraphs(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    monkeypatch.setenv('COMPANY_SOURCE_REVIEW_REUSE_VERIFIED_FACTS','false')
    text='年报披露本期收入100万元。'
    row={'information_id':'I-a','text':text,'evidence_ids':[],
         'context':{'context_quote':('原件前文'*2250)+text+('原件后文'*100)},
         'provenance':[{'native_quote':text,'original_offset':9000}]}
    findings=[{'finding_id':name,'text':body*1600,'information_ids':['I-a'],'aspect':name}
              for name,body in [('经营','收入已披露'),('财务','期末已核对')]]
    scope={'I-a':['经营','财务']}
    tasks={'_section_source_compact_for_split':False}

    class StopBeforeDispatch(RuntimeError):
        pass

    def preflight(role, requests):
        assert role=='公司章节原文保留审稿'
        request,=requests
        payload=json.loads(request.rsplit('资料：\n',1)[1])
        assert [source['information_id'] for source in payload['sources']]==['I-a']
        assert {paragraph['paragraph_id']:paragraph['text'] for paragraph in payload['body']}=={
            finding['finding_id']:finding['text'] for finding in findings}
        assert len(request.encode())<=57000
        raise StopBeforeDispatch

    with pytest.raises(StopBeforeDispatch):
        bounded_review([row],findings,'目标公司',lambda *a:pytest.fail('unexpected dispatch'),
                       tasks,lambda:None,contract={'chapter':6},
                       prior_audit_paragraph_ids=scope,preflight=preflight)
    assert tasks['_source_fragment_combinations']=={'saved_fragments':0,'unsent_before':2,'unsent_after':1}


def test_oversized_source_review_keeps_prose_and_scopes_only_bound_generated_quotes(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review
    from report_agents.company_task_batches import digest

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    aspect='大额资金往来'
    quotes={'I-a':'公司披露已经收到融资款。','I-b':'转账发生于上一年度。'}
    rows=[{'information_id':iid,'text':quote,'evidence_ids':[],
           'context':{'context_quote':'相邻原文'*12000},
           'decision':{'status':'use','chapter':6,'aspect':aspect}} for iid,quote in quotes.items()]
    snippets=[{'finding_id':'F-'+digest([aspect,iid,quote])[:16],'aspect':aspect,
               'text':f'据原文披露：「{quote}」','information_ids':[iid]} for iid,quote in quotes.items()]
    main={'finding_id':'P','text':'报告描述了融资款的收款与披露情况。','information_ids':['I-a','I-b']}
    ordinary={**snippets[1],'finding_id':'authored-by-model'}
    tasks={'_source_layout':[['I-a'],['I-b']]}
    seen=[]

    def call(role,prompt):
        if role=='公司整章实用验收':raise RuntimeError('source audit verified')
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        iid=data['sources'][0]['information_id']
        seen.append(iid)
        assert data['sources'][0]['text']==quotes[iid]
        assert [p['paragraph_id'] for p in data['body']]==[
            'P',snippets[len(seen)-1]['finding_id'],'authored-by-model']
        return {'sources':[{'information_id':iid,'status':'pass','paragraph_ids':['P'],
                           'reason':'已核原文'}],'issues':[]}

    with pytest.raises(RuntimeError,match='source audit verified'):
        bounded_review(rows,[main,*snippets,ordinary],'示例公司',call,tasks,lambda:None,contract={'chapter':6})
    assert seen==['I-a','I-b']


@pytest.mark.parametrize('chapter,kind,status,foreign,explicit',[
    (9,'wrong_time','confirmed','E-b',False),
    (6,'wrong_amount','resolved','I-b',True),
    (8,'wrong_subject','pending','I-unknown',False),
])
def test_cross_batch_audit_preserves_passes_and_only_recovers_missing_sources(monkeypatch,chapter,kind,status,foreign,explicit):
    from report_agents import company_bounded_editorial as bounded

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    monkeypatch.setattr(bounded,'stable_batches',lambda rows,*a,**kw:[rows[:2],rows[2:]])
    rows=[{'information_id':'I-'+i,'evidence_ids':['E-'+i],'text':t,'context':{},'provenance':[]}
          for i,t in [('a','甲公司在2024年确认人民币100万元。'),('c','原件记载适用期间为2024年。'),
                      ('b','乙公司在2025年确认人民币200万元。')]]
    findings=[{'finding_id':'P','text':'甲公司在2025年确认人民币200万元。','information_ids':['I-a','I-b']}]
    issue={'issue_id':'local-1','kind':kind,'paragraph_ids':['P'],'source_ids':[foreign],
           'source_meaning':'待核主体、时点和金额。','output_meaning':findings[0]['text'],'reason':'需要对照另一份原文。'}
    tasks={};calls=[]
    def call(role,prompt):
        data=json.loads(prompt.rsplit('资料：\n',1)[1]);calls.append((role,data))
        if role=='公司章节原文保留审稿':
            ids={r['information_id'] for r in data['sources']}
            if ids=={'I-a','I-c'}:
                result={'sources':[{'information_id':'I-a','status':'block','paragraph_ids':['P'],'reason':'需要另一份原文。'},
                                   {'information_id':'I-unknown','status':'pass','paragraph_ids':['P'],'reason':'批外记录。'}],
                        'issues':[]}
                result['cross_batch_checks' if explicit else 'issues']=[issue]
                return result
            return {'sources':[{'information_id':i,'status':'pass','paragraph_ids':['P'],'reason':'本批原文已核对。'}
                               for i in sorted(ids)],'issues':[]}
        if role=='公司审稿问题跨批复核':
            assert {r['information_id'] for r in data['located_originals']} >= {'I-a','I-b'}
            assert data['unresolved_reference_hints']==(['I-unknown'] if status=='pending' else [])
            return {'status':status,'source_ids':[] if status=='pending' else ['I-a','I-b'],'reason':'已对照提供的原文。'}
        assert role=='公司整章实用验收'
        issues=data['source_issues']
        assert len(issues)==int(status=='confirmed')
        return {'paragraphs':[{'paragraph_id':'P','source_ids':['I-a','I-b'],'status':'pass','reason':'已核对。'}],
            'critical_checks':[],'source_issue_decisions':[{'issue_id':i['issue_id'],'status':'block','reason':'两份原文确认错误。'}
                        for i in issues], 'issues':[],'advice':[],'summary_delivery_checks':[]}
    def run(invoke):return bounded.bounded_review(rows,findings,'示例公司',invoke,tasks,lambda:None,contract={'chapter':chapter})
    def forbidden(*args):pytest.fail('completed review was repeated')
    if status=='pending':
        with pytest.raises(ValueError,match='cross_batch_review_pending'):run(call)
        with pytest.raises(ValueError,match='cross_batch_review_pending'):run(forbidden)
        assert not any(role=='公司整章实用验收' for role,_ in calls)
    else:
        result=run(call)
        assert run(forbidden)==result
        assert {s['information_id'] for s in result['sources']}=={'I-a','I-b','I-c'}
        assert bool(result['issues'])==(status=='confirmed')
        assert len(result['cross_batch_checks'])==1
    assert [{r['information_id'] for r in d['sources']} for role,d in calls if role=='公司章节原文保留审稿']==[
        {'I-a','I-c'},{'I-b'},{'I-c'}]


def test_source_recovery_splits_only_missing_verdicts_when_headroom_is_low(monkeypatch):
    from report_agents.company_bounded_editorial import bounded_review

    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':f'I-{i}','text':f'已披露的核心事实{i}。','context':{},
           'evidence_ids':[f'E-{i}'],'provenance':[]} for i in range(5)]
    ids=[row['information_id'] for row in rows]
    findings=[{'finding_id':'P','text':'正文按原件概括核心事实。','information_ids':ids}]
    actions=[]
    tasks={}

    def packet(prompt):
        return json.loads(prompt.rsplit('资料：\n',1)[1])

    def fits(role,prompt):
        assert role=='公司章节原文保留审稿'
        return len(packet(prompt)['sources'])<=2

    def call(role,prompt):
        data=packet(prompt)
        if role=='公司章节原文保留审稿':
            current=[row['information_id'] for row in data['sources']]
            actions.append(current)
            assert {row['paragraph_id'] for row in data['body']}=={'P'}
            verdicts=current[:1] if current==ids else current
            return {'sources':[{'information_id':i,'status':'pass','paragraph_ids':['P'],
                                'reason':'已核原文'} for i in verdicts],'issues':[]}
        assert role=='公司整章实用验收'
        return {'paragraphs':[{'paragraph_id':'P','source_ids':ids,'status':'pass','reason':'已核对'}],
                'critical_checks':[],'source_issue_decisions':[],'issues':[],'advice':[],
                'summary_delivery_checks':[]}

    def run(invoke,budget_check=fits):
        return bounded_review(rows,findings,'示例公司',invoke,tasks,lambda:None,
                              contract={'chapter':3},fits_token_budget=budget_check)

    result=run(call)
    assert actions==[ids,ids[1:3],ids[3:]]
    assert {row['information_id'] for row in result['sources']}==set(ids)
    # A resume with more headroom must still replay the same saved child tasks.
    assert run(lambda *args:pytest.fail('已保存的来源复核不应再发送'),lambda *args:True)==result


def test_large_overall_packet_compacts_pass_statuses_without_dropping_objections():
    rows=[{'information_id':'I-'+str(i),'text':'原文明确收入100万元。','context':{},'evidence_ids':[]} for i in range(80)]
    findings=[{'finding_id':'P','text':'正文事实。'*3000,'information_ids':[r['information_id'] for r in rows]}]
    sources=[{'information_id':r['information_id'],'status':'block' if i==0 else 'pass',
        'paragraph_ids':['P'],'reason':'已核对','source_audit_scope':'verified_read_facts'} for i,r in enumerate(rows)]
    issue={'issue_id':'X','kind':'wrong_amount','paragraph_ids':['P'],'source_ids':['I-0'],
        'source_meaning':'100万元','output_meaning':'200万元','reason':'关键金额错误'}
    def call(role,prompt):
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        assert len(prompt.encode())<=54000
        assert data['source_audit_summary']=={'total':80,'statuses':{'block':1,'pass':79}}
        assert [r['information_id'] for r in data['completed_source_audits']]==['I-0']
        assert data['source_issues'][0]['source_meaning']==issue['source_meaning']
        assert data['paragraphs'][0]['text']==findings[0]['text']
        return {'paragraphs':[{'paragraph_id':'P','status':'block','source_ids':['I-0'],'reason':'关键金额错误'}],
            'critical_checks':[{'paragraph_id':'P','status':'block','source_ids':['I-0'],'kind':'direct_fact',
                'claim':'收入','evidence_check':'关键金额不符'}],
            'source_issue_decisions':[{'issue_id':'SRC-0','status':'block','reason':'关键金额不符'}],
            'issues':[],'advice':[],'summary_delivery_checks':[]}
    result=practical_review(rows,findings,'任意公司',{},sources,[issue],call,{},lambda:None)
    assert len(result['sources'])==80 and result['issues'][0]['kind']=='wrong_amount'
    assert result['paragraphs'][0]['status']=='block'


def test_overall_empty_citations_use_explicit_paragraph_scope_without_paid_repair():
    rows=[{'information_id':'I','text':'原文收入100万元。','context':{},'evidence_ids':[]}]
    findings=[{'finding_id':'P','text':'收入100万元。','information_ids':['I']}]
    sources=[{'information_id':'I','status':'pass','paragraph_ids':['P'],'reason':'已核对'}]
    tasks={};calls=[]
    def call(role,prompt):
        calls.append(role)
        return {'paragraphs':[{'paragraph_id':'P','status':'pass','source_ids':[],'reason':'与已核原文一致'}],
            'critical_checks':[{'paragraph_id':'P','kind':'direct_fact','claim':'收入100万元',
                'evidence_check':'与已核原文一致','source_ids':[],'status':'pass'}],
            'source_issue_decisions':[],'issues':[],'advice':[],'summary_delivery_checks':[]}
    result=practical_review(rows,findings,'任意公司',{},sources,[],call,tasks,lambda:None)
    for field in ('paragraphs','critical_checks'):
        assert result[field][0]['source_ids']==['I']
        assert result[field][0]['source_reference_scope']=='reviewed_paragraph'
        assert result[field][0]['status']=='pass'
    assert next(iter(tasks.values()))['answer']['paragraphs'][0]['source_ids']==[]
    assert calls==['公司整章实用验收']


def test_native_audit_reuses_unchanged_prose_after_citation_enrichment(monkeypatch):
    from copy import deepcopy
    from report_agents.company_bounded_editorial import bounded_review
    monkeypatch.setenv('COMPANY_EDITORIAL_ACCEPTANCE_PROFILE','practical_core')
    rows=[{'information_id':i,'text':'公司收入100万元。','context':{},'evidence_ids':[]} for i in ['I-a','I-b']]
    baseline=[{'finding_id':'P','text':'公司收入100万元。','information_ids':['I-a']}]
    tasks={};calls=[]
    def call(role,prompt):
        calls.append(role)
        if role=='公司章节原文保留审稿':
            return {'sources':[{'information_id':r['information_id'],'paragraph_ids':['P'],'status':'pass','reason':'核对一致'} for r in rows],'issues':[]}
        return {'paragraphs':[{'paragraph_id':'P','source_ids':['I-a'],'status':'pass','reason':'核对一致'}],
            'critical_checks':[],'source_issue_decisions':[],'issues':[],'advice':[],'summary_delivery_checks':[]}
    bounded_review(rows,baseline,'任意公司',call,tasks,lambda:None,contract={'chapter':6})
    enriched=deepcopy(baseline);enriched[0]['information_ids'].append('I-b')
    bounded_review(rows,enriched,'任意公司',call,tasks,lambda:None,contract={'chapter':6},audit_baseline=baseline)
    assert calls.count('公司章节原文保留审稿')==1
    enriched[0]['text']='公司收入200万元。'
    bounded_review(rows,enriched,'任意公司',call,tasks,lambda:None,contract={'chapter':6},audit_baseline=baseline)
    assert calls.count('公司章节原文保留审稿')==2

def test_cross_batch_checks_same_paragraph_by_disputed_amount():
    from report_agents.company_issue_resolution import resolve_cross_batch_checks

    rows=[{'information_id':f'I-{i}','evidence_ids':[f'E-{i}'],'context':{},'provenance':[],
           'text':f'Filed original confirms investment of {amount} million.'}
          for i,amount in enumerate(('625.30','415.80'))]
    claims=[f'The investment was {amount} million.' for amount in ('625.30','415.80')]
    body=[{'paragraph_id':'P','text':' '.join(claims),'source_ids':['I-0','I-1']}]
    leads=[({'kind':'unsupported_claim','paragraph_ids':['P'],'source_ids':[],
             'output_meaning':claim,'source_meaning':'Another packet gave no amount.',
             'reason':'Check the competing record.'},set()) for claim in claims]
    visited=[]
    def call(role,text):
        packet=json.loads(text.split('资料：\n')[-1])
        claim=packet['disputed_claim']
        index=claims.index(claim)
        first=packet['located_originals'][0]
        assert first['information_id']==f'I-{index}'
        assert rows[index]['text'] in first['text']
        visited.append(claim)
        return {'status':'resolved','source_ids':[first['information_id']],'reason':'Verified original.'}
    tasks={}
    result=resolve_cross_batch_checks(leads,rows,body,'Sample company',call,tasks,lambda:None)
    assert visited==claims and len(result)==2
    assert resolve_cross_batch_checks(leads,rows,body,'Sample company',
        lambda *_:pytest.fail('Repeated checked claim'),tasks,lambda:None)==result


def test_cross_batch_review_splits_oversized_locators_without_discarding_them(monkeypatch):
    from report_agents import company_issue_resolution as review

    rows=[{'information_id':f'I-{i}','evidence_ids':[f'E-{i}'],'context':{},'provenance':[],
           'text':f'Original {i} confirms the case. '+str(i)*1800} for i in range(7)]
    body=[{'paragraph_id':'P','text':'There were no case records.','source_ids':[]}]
    leads=[({'kind':'false_gap','paragraph_ids':['P'],'source_ids':[r['information_id'] for r in rows],
             'output_meaning':body[0]['text'],'source_meaning':'Case references found.',
             'reason':'Check the saved original case records.'},set())]
    monkeypatch.setattr(review,'TASK_BYTES',6500)
    calls=[]

    def call(role,text):
        assert len(text.encode())<=6500
        packet=json.loads(text.rsplit('资料：\n',1)[1])
        assert packet['paragraphs']==body
        ids=[r['information_id'] for r in packet['located_originals']]
        calls.append(ids)
        return {'status':'confirmed','source_ids':ids,'reason':'Original confirms a case record.'}

    tasks={}
    result=review.resolve_cross_batch_checks(leads,rows,body,'Sample company',call,tasks,lambda:None)
    assert len(calls)>1
    assert set(i for group in calls for i in group)=={r['information_id'] for r in rows}
    assert result[0]['decision']['status']=='block'
    assert review.resolve_cross_batch_checks(leads,rows,body,'Sample company',
        lambda *_:pytest.fail('Repeated paid split review'),tasks,lambda:None)==result


def test_practical_review_drops_pass_for_read_only_summary_but_keeps_material_issues():
    from report_agents.company_bounded_editorial import prompt
    from report_agents.company_task_batches import checked_call

    request=prompt('Review the current paragraph.',{'paragraphs':[{'paragraph_id':'body'}],
        'chapter_contract':{'read_only_context':[{'paragraph_id':'summary'}]}})
    issue={'paragraph_ids':['summary'],'reason':'Independent material concern'}
    answer={'paragraphs':[{'paragraph_id':'body','status':'block'}],
            'critical_checks':[{'paragraph_id':'body','status':'block'},
                               {'paragraph_id':'summary','status':'pass'}],
            'issues':[issue]}
    tasks={}

    def validate(value):
        assert value['critical_checks']==[{'paragraph_id':'body','status':'block'}]
        assert value['issues']==[issue]

    role='公司整章实用验收'
    checked_call(role,request,lambda *_:answer,tasks,lambda:None,validate,policy='fixture')
    checked_call(role,request,lambda *_:pytest.fail('Repeated paid response'),tasks,lambda:None,validate,policy='fixture')
