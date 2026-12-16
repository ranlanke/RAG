import json
from types import SimpleNamespace as NS
import pytest

from company_chapters import outline, VERSION
from company_reading import assess_questions
from report_agents.company_research_completeness import (qualitative_assessment,
    relationship_evidence,render_relationship_graphs,graph_block)
from report_agents.company_delivery_contract import fill_evidence_gaps
from report_agents.company_corpus_writer import render_compact_chapters


def project():
    return NS(id=10,target_name='样本软件股份有限公司',sources=[],
        company_research_intake={'company_template_version':VERSION,'ai_search_enabled':True},
        company_editorial_package={'findings':[{'finding_id':'f6','chapter':6,
            'text':'公司披露2026年上半年收入同比增长8%，该披露未验证逐笔回款。',
            'evidence_ids':['E-ABCDEF']}]},company_assessment_package={'dimensions':[{'score':None}]},
        company_assessment_diagnostic={})


def test_no_local_facts_still_plans_chapter_question_search():
    result=assess_questions(7,'样本公司',[],lambda *a: (_ for _ in ()).throw(AssertionError()))
    assert not result['complete']
    assert {q['question_id'] for q in result['follow_up_queries']}=={q['id'] for q in result['questions']}
    assert all('样本公司' in q['query'] for q in result['follow_up_queries'])


def test_unscored_assessment_keeps_supported_qualitative_judgment():
    p=project();calls=[]
    def invoke(role,prompt,trace):
        calls.append(role)
        if role=='公司定性综合评价编写':
            return json.dumps({'findings':[{'id':'performance','text':'收入增长支持当期业务扩张判断，回款质量仍需逐笔凭证。','support_ids':['QF0']}]})
        return json.dumps({'findings':[{'id':'performance','status':'supported','reason':'判断范围与原段一致。'}],'issues':[]})
    text=qualitative_assessment(p,'## 12. 综合评价',invoke,outline())
    assert '业务扩张判断' in text and '[E-ABCDEF]' in text
    from report_agents.company_summary import summary_from_assessment
    findings = p.company_qualitative_assessment_package['findings']
    assert findings[0]['text'] in summary_from_assessment(p, {}, findings)
    assert findings[0]['text'] in text
    assert '数值评分：未形成' in text
    assert len(calls)==2 and p.company_qualitative_assessment_package['batches'][0]['accepted']
    assert p.company_assessment_package['dimensions'][0]['score'] is None


def test_rejected_or_unbound_assessment_never_becomes_a_conclusion():
    for bad_support in (True,False):
        p=project()
        def invoke(role,prompt,trace):
            if role=='公司定性综合评价编写':return json.dumps({'findings':[{'id':'a','text':'整体无风险，可评90分。','support_ids':['unknown' if bad_support else 'QF0']}]})
            return json.dumps({'findings':[{'id':'a','status':'reject','reason':'原文无法支持。'}],'issues':['无评分依据']})
        text=qualitative_assessment(p,'## 12. 综合评价',invoke,outline())
        assert '整体无风险' not in text and '90分' not in text
        assert '未形成通过复核的综合判断' in text
        assert p.company_qualitative_assessment_package['errors']


@pytest.mark.parametrize('reviewed,accepted',[
    ('张甲离任总裁，本次尚未确认后续状态。',False),
    ('张甲离任总裁，2025年重新兼任总裁。',False),
    ('张甲离任总裁，2025年4月1日起再次兼任公司总裁。',True),
])
def test_current_president_disclosure_blocks_a_stale_assessment_risk(monkeypatch,reviewed,accepted):
    p=project()
    p.company_editorial_package['findings']=[
        {'chapter':7,'text':'上一年度披露张甲离任总裁。','evidence_ids':['E-ABCDEF']}]
    handover=('王甲','李甲','张甲','2025-01-15','2025-01-15','2025-03-27','2025-04-01','E-123456',50)
    monkeypatch.setattr('report_agents.company_management.disclosed_president_handover',lambda *args:handover)
    def invoke(role,prompt,trace):
        if role=='公司定性综合评价编写':
            assert '2025-04-01' in prompt
            return json.dumps({'findings':[{'id':'risk','text':reviewed,'support_ids':['QF0','QF1']}]})
        assert '2025-04-01' in prompt
        return json.dumps({'findings':[{'id':'risk','text':reviewed,'status':'supported'}],'issues':[]})
    text=qualitative_assessment(p,'## 12. 综合评价',invoke,outline())
    assert (reviewed in text)==accepted
    assert p.company_qualitative_assessment_package['errors']==([] if accepted else ['qualitative_review_rejected'])


def test_assessment_preserves_original_ranking_attribution_without_model_rewrite():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id
    from test_company_history import filing

    p=project()
    quote='据 IDC 及赛迪顾问报告显示，公司位居中国企业级软件市场第一位。'
    _,annual=filing(p.target_name,quote)
    annual['title']=p.target_name+'2025年年度报告'
    annual['source_metadata']['document_pages']=[
        {'page':1,'text':annual['title']},{'page':22,'text':quote}]
    p.sources=[annual]
    eid=evidence_id(annual)
    p.company_editorial_package['findings'].append({'finding_id':'f5','chapter':5,'aspect':'行业地位',
        'text':quote,'evidence_ids':[eid]})

    def invoke(role,prompt,trace):
        if role=='公司定性综合评价编写':
            assert '"verified_topics": ["competition"]' in prompt
            return json.dumps({'findings':[
                {'id':'competition','text':'公司排名绝对领先。','support_ids':['QF0']},
                {'id':'performance','text':'公司披露当期收入增长。','support_ids':['QF1']}]})
        assert '公司排名绝对领先' not in prompt
        return json.dumps({'findings':[{'id':'performance','status':'supported'}],'issues':[]})

    text=qualitative_assessment(p,'## 12. 综合评价',invoke,outline())
    assert '转引IDC及赛迪顾问的市场排名（PDF 第 22 页）' in text and f'[{eid}]' in text
    assert '独立核定竞争位次仍需' in text and '绝对领先' not in text
    assert not p.company_qualitative_assessment_package['errors']
    baseline=('## 12. 综合评价\n\n### 竞争位置的证据边界\n\n'
              f'公司定期报告转引IDC和赛迪顾问对企业级软件市场的排名。当前资料的比较口径有限。[{eid}]\n')
    updated,archive=reading_projection(baseline,target=p.target_name,sources=[annual])
    assert '对企业级软件市场的排名（2025年年度报告 PDF 第 22 页）。' in updated
    assert '当前资料的比较口径有限。' in updated and archive.keys()=={12}
    assert reading_projection(updated,target=p.target_name,sources=[annual])==(updated,{})


@pytest.mark.parametrize('reviewed,accepted', [
    ('股权激励对象大规模作废/回购。', False),
    ('部分激励对象所持股份被回购注销。', True),
])
def test_closing_assessment_distinguishes_people_from_awarded_rights(reviewed, accepted):
    p = project()

    def invoke(role, prompt, trace):
        finding = {'id': 'risk', 'text': reviewed, 'support_ids': ['QF0'], 'status': 'supported'}
        return json.dumps({'findings': [finding], 'issues': []}, ensure_ascii=False)

    text = qualitative_assessment(p, '## 12. 综合评价', invoke, outline())
    assert (reviewed in text) == accepted
    receipt, = p.company_qualitative_assessment_package['batches']
    assert receipt['accepted'] == accepted
    if not accepted:
        assert receipt['rejected_claims']['risk'] == 'equity_rights_misreported_as_people'


def test_non_registry_common_partner_relationship_is_read_and_reviewed():
    p=project();quote='截至2026年6月30日，甲合伙企业与乙合伙企业的普通合伙人均为丙管理有限公司。'
    p.company_source_review_package={'facts':[{'fact':quote,'evidence_id':'E-ABCDEF','chapter':10}]}
    def invoke(role,prompt,trace):
        data=json.loads(prompt.rsplit('资料：\n',1)[1])
        if role=='公司关系图原文关系提取':return json.dumps({'edges':[
            {'id':name,'source':name,'target':'丙管理有限公司','relation':'普通合伙人为','period':'2026年6月30日',
             'kind':'relationship','support_id':data['records'][0]['id'],'quote':quote} for name in ('甲合伙企业','乙合伙企业')]})
        return json.dumps({'edges':[{'id':e['id'],'status':'supported','reason':'原文明示共同节点，未推断双方控制。'} for e in data['edges']]})
    p.company_relationship_package=relationship_evidence(p,invoke)
    assert len(p.company_relationship_package['edges'])==2
    saved={};store=NS(put_bytes=lambda k,b,m:saved.update({k:b}))
    block=render_relationship_graphs(p,store)
    assert '甲合伙企业' in block and '乙合伙企业' in block and '丙管理有限公司' in block
    assert '[E-ABCDEF]' in block and len(saved)==1
    assert '实际控制人' not in ''.join(v.decode() for v in saved.values())


def test_relationship_graphs_paginate_without_ten_node_drop_and_survive_repair():
    p=project();p.company_relationship_package={'edges':[
        {'source':'股东'+str(i),'target':p.target_name,'relation':'披露持股1.00%，非实控结论',
         'period':'2026年6月30日','kind':'equity','evidence_ids':['E-ABCDEF']} for i in range(19)]}
    saved={};block=render_relationship_graphs(p,NS(put_bytes=lambda k,b,m:saved.update({k:b})))
    assert len(saved)==5 and '股东18' in block
    assert sum(len(a['edges']) for a in p.company_relationship_package['assets'])==19
    original={2:'## 2. 工商\n\n'+block,6:'## 6. 经营'}
    rebuilt=render_compact_chapters(p,{'groups':[]},outline(),original)
    assert graph_block(rebuilt[2])==block


def test_verified_multilevel_graph_keeps_direct_and_cross_holdings_separate():
    p=project()
    def edge(a,b,ratio):
        return {'source':a,'target':b,'relation':ratio,'kind':'equity',
                'period':'2025年末','evidence_ids':['E-ABCDEF']}
    edges=[edge('王某','持股甲公司','100%'),edge('王某','持股乙公司','67.52%'),
           edge('持股甲公司','持股乙公司','17.63%'),edge('持股甲公司',p.target_name,'26.96%'),
           edge('持股乙公司',p.target_name,'11.47%')]
    p.company_relationship_package={'edges':edges}
    saved={}
    report=render_relationship_graphs(p,NS(put_bytes=lambda k,b,m:saved.update({k:b})))
    asset,=p.company_relationship_package['assets']
    svg=saved[asset['object_key']].decode()
    assert '股权控制路径' in report and asset['edges']==edges
    assert all(e['relation'] in svg and e['source'] in svg for e in edges)
    assert svg.count('marker-end')==len(edges) and 'E-ABCDEF' in svg
    from xml.etree import ElementTree as ET
    text_nodes={node.text:node for node in ET.fromstring(svg).iter('{http://www.w3.org/2000/svg}text')}
    labels={value:float(node.get('x')) for value,node in text_nodes.items()}
    assert labels['100%'] < labels['67.52%']
    assert labels['26.96%'] < labels['11.47%']
    assert 300 < labels['26.96%'] < 492 and 708 < labels['11.47%'] < 900
    assert all(text_nodes[edge['relation']].get('font-size')=='28' for edge in edges)


def test_fresh_and_resume_use_same_issuer_chart_without_model(monkeypatch):
    import research_workflow
    from report_agents.company_research_completeness import reconcile_native_control_prose,replayed_native_control_lines

    corpus=project()
    name=corpus.target_name
    nodes=[('王某','甲公司','100%'),('王某','乙公司','85%'),
           ('甲公司',name,'35%'),('乙公司',name,'20%'),('甲公司','乙公司','15%')]
    edges=[{'source':s,'target':t,'relation':r,'kind':'equity','period':'2025年报披露',
            'evidence_ids':['E-123456ABCDEF'],'physical_page':82} for s,t,r in nodes]
    receipt={'status':'passed','edges':edges,'physical_page':82,'source_id':'E-123456ABCDEF',
             'issuer':name,'original_sha256':'a'*64}
    monkeypatch.setattr('company_control_pdf.issuer_control_chart', lambda *args: receipt)
    monkeypatch.setattr(research_workflow.research_store,'put_bytes',lambda *args:None)
    w=research_workflow.ResearchWorkflow.__new__(research_workflow.ResearchWorkflow)
    gap='虽然年报中提及产权及控制关系方框图，但材料未包含该方框图的视觉内容，因此控制路径仍需核实。'
    before='| **实际控制人** | 王某 | 通过担任控股股东法定代表人实现控制。 |'
    holder_gap = '*   关于“甲公司”的具体股权结构及其背后的实际控制人穿透信息，在本次引用的片段中未详细展开，仅确认其为上市公司控股股东。'
    tail='## 3. 历史\n\n'+gap
    raw=('## 2. 工商\n\n### 股东/实控人/关联方关系网图\n\n原正文。\n\n'
         +gap+'[E-987654ABCDEF]\n\n'+before+'\n\n'+holder_gap+'\n\n'+tail)
    def forbidden(*args):pytest.fail('issuer image path made a model call')
    fresh=project();fresh.target_type='company';fresh.sources=[]
    resume=project();resume.target_type='company';resume.sources=[];resume.title=resume.target_name
    a=w._append_professional_evidence_assets(fresh,raw,'{}',relationship_invoke=forbidden)
    b=w._append_professional_evidence_assets(resume,raw,'{}')
    assert a==b and 'PDF 第 82 页' in b
    assert b.endswith(tail)
    assert b.count(gap)==1
    assert '列示披露的控制路径和各段持股比例。[E-123456ABCDEF][E-987654ABCDEF]' in b
    assert resume.company_relationship_package['assets'][0]['edges']==edges
    assert resume.company_control_reader_excerpts==[before, holder_gap]
    direct=f'   - **直接控制链**：王某 -> {name}。'
    stock_path=w._append_professional_evidence_assets(fresh,raw.replace('原正文。',direct),'{}')
    assert direct not in stock_path
    assert '**控制链**。年报原图列示，王某持有甲公司100%股权，后者持有上市公司35%股份' in stock_path
    assert '甲公司通往上市公司的控制路径及各段持股比例见本章股权图' in b
    assert holder_gap not in b
    assert holder_gap in reconcile_native_control_prose(raw,receipt)
    corrected=reconcile_native_control_prose(b,receipt)
    matched=replayed_native_control_lines(corrected,[before],receipt,{'E-123456ABCDEF'})
    assert '持有上市公司35%股份' in matched[before]
    assert not replayed_native_control_lines(corrected.replace('| 35% |','| 36% |'),[before],receipt,{'E-123456ABCDEF'})
    monkeypatch.setattr('company_control_pdf.issuer_control_chart',
                        lambda *args:{'status':'layout_unverified','candidate_pages':[82]})
    refreshed=w._append_professional_evidence_assets(resume,b,'{}')
    assert 'PDF 第 82 页' not in refreshed
    assert '年报方框图的控制路径及各段持股比例待核。[E-987654ABCDEF]' in refreshed
    assert not resume.company_relationship_package['edges']


def test_cross_page_original_is_shown_in_fresh_and_resumed_chapter(monkeypatch):
    import research_workflow
    from company_control_pdf import _continued_control_image

    current=NS(get_textpage=lambda:NS(close=lambda:None, get_text_range=lambda:
        '公司与实际控制人之间的产权及控制关系的方框图\n√适用 □不适用'))
    picture=NS(get_bounds=lambda:(90,462,330,765))
    pictures=[picture]
    following=NS(get_textpage=lambda:NS(close=lambda:None,get_charbox=lambda i:(110,433,120,443),
        search=lambda phrase:NS(get_next=lambda:(1,len(phrase)),close=lambda:None)),
        get_objects=lambda **kw:pictures,get_size=lambda:(595,842))
    assert _continued_control_image(current,following,3) is picture
    pictures.append(picture)
    assert _continued_control_image(current,following,3) is None

    key='projects/1/visual_evidence/control_original_abcd.png'
    proof={'status':'original_image','image_key':key,'physical_page':99,'source_id':'E-123456ABCDEF'}
    monkeypatch.setattr('company_control_pdf.issuer_control_chart',lambda *args:proof)
    w=research_workflow.ResearchWorkflow.__new__(research_workflow.ResearchWorkflow)
    p=project();p.target_type='company';p.sources=[]
    raw='## 2. 工商\n\n### 股东/实控人/关联方关系网图\n\n年报方框图的控制路径及各段持股比例待核。\n'
    first=w._append_professional_evidence_assets(p,raw,'{}')
    second=w._append_professional_evidence_assets(p,first,'{}')
    assert first.strip()==second.strip()
    assert first.count(f']({key})')==1 and 'PDF 第 99 页' in first
    assert '图中各段关系及比例以发行人原图为准。[E-123456ABCDEF]' in first
    assert p.company_relationship_package['edges']==[]


def test_converging_control_chart_preserves_voting_rights_separately_from_equity():
    from PIL import Image, ImageDraw
    from company_control_pdf import converging_ownership_edges

    image=Image.new('RGB',(740,920),'white')
    draw=ImageDraw.Draw(image)
    rects=[(55,30,255,108),(395,30,595,108),(225,248,425,326),
           (225,428,425,506),(225,617,425,695),(115,800,535,888)]
    for rect in rects:
        draw.rectangle(rect, fill='#add5f2')
    for x in (155,495):
        draw.line((x,109,x,180),fill='black',width=3)
    draw.line((155,180,495,180),fill='black',width=3)
    for start,end in ((180,248),(327,428),(507,617),(696,800)):
        draw.line((325,start,325,end-7),fill='black',width=3)
        draw.polygon([(316,end-22),(334,end-22),(325,end)],fill='black')
    target='样本科技股份有限公司'
    glyphs=[('自然人甲',155,70),('自然人乙',495,70),('6.43%',157,145),('15.22%',495,146),
            ('自然人乙实际控制21.65%的股份表决权',520,214),('控股主体',325,285),
            ('100%',325,370),('中间主体',325,470),('100%',325,558),('持股主体',325,660),
            ('51.47%',325,755),(target,325,842)]
    read=lambda image:[([(2*x,2*y)]*4,label,1) for label,x,y in glyphs]
    edges=converging_ownership_edges(image,target,read)
    assert [edge['relation'] for edge in edges[:5]]==['6.43%','15.22%','100%','100%','51.47%']
    assert edges[-1]=={'source':'自然人乙','target':'控股主体','relation':'实际控制21.65%的股份表决权',
                       'kind':'relationship'}
    wrong=lambda image:[(box,label.replace('21.65%','31.65%'),score) for box,label,score in read(image)]
    assert not converging_ownership_edges(image,target,wrong)
    draw.rectangle((155,178,495,182), fill='white')
    assert not converging_ownership_edges(image,target,read)


def test_verified_original_chain_keeps_other_disclosed_relationships(monkeypatch):
    import research_workflow
    from report_agents import company_research_completeness as checks

    p=project()
    p.target_type='company'
    p.sources=[]
    sid='E-123456ABCDEF'
    equity={'source':'持股主体','target':p.target_name,'relation':'51.47%','kind':'equity',
            'period':'2025年年报披露','physical_page':99,'evidence_ids':[sid]}
    peer={'source':'甲方','target':'乙方','relation':'普通合伙人','kind':'relationship',
          'period':'2025年度','evidence_ids':[sid]}
    receipt={'status':'passed','image_key':'projects/1/visual_evidence/control_original_example.png',
             'physical_page':99,'source_id':sid,'edges':[equity]}
    monkeypatch.setattr('company_control_pdf.issuer_control_chart',lambda *args:receipt)
    monkeypatch.setattr(checks,'relationship_evidence',lambda *args:{'edges':[peer],'batches':[],'errors':[]})
    monkeypatch.setattr(checks,'complete_explicit_concert_edges',lambda *args:None)
    monkeypatch.setattr(research_workflow,'research_store',NS(put_bytes=lambda *args:None))
    workflow=research_workflow.ResearchWorkflow.__new__(research_workflow.ResearchWorkflow)
    raw='## 2. 工商\n\n### 股东/实控人/关联方关系网图\n'
    rendered=workflow._append_professional_evidence_assets(p,raw,'{}',relationship_invoke=lambda *args:None)
    assert [equity,peer]==p.company_relationship_package['edges']
    assert receipt['image_key'] in rendered and '51.47%' in rendered and '普通合伙人' in rendered
    assets=p.company_relationship_package['assets']
    assert checks.native_control_delivered(rendered,receipt,assets)
    assert not checks.native_control_delivered(rendered.replace('| 51.47% |','| 52.47% |'),receipt,assets)
    assert not checks.native_control_delivered(rendered.replace('PDF 第 99 页','PDF 第 98 页'),receipt,assets)
    assert not checks.native_control_delivered(rendered.replace(receipt['image_key'],'assets/other.png'),receipt,assets)


def test_native_concert_disclosure_keeps_members_date_and_original_quote():
    from report_agents.company_research_completeness import issuer_concert_edges

    target='样本股份有限公司'
    owner='甲投资有限公司'
    peer='乙和管理有限公司'
    second='丙科技有限公司'
    control={'edges':[{'source':p,'target':target} for p in (owner,peer,second)]}
    text=(f'{target}\n关于股东解除质押的公告\n'
          f'{owner}（以下简称“甲投资”）持有公司股份。\n'
          f'截至2026年11月9日，甲投资及其一致行动人{peer}、\n{second}共持有本公司股份100股。')
    source=NS(url='https://static.cninfo.com.cn/finalpage/2026-11-12/notice.PDF',title='公告',
              source_metadata={'document_pages':[{'page':1,'text':text}]},content=text)
    p=NS(target_name=target,sources=[source],company_research_intake={'as_of_date':'2026-12-01'})
    edges=issuer_concert_edges(p,control,lambda *args:'E-example')
    assert {e['target'] for e in edges}=={peer,second}
    assert all(e['source']==owner and e['relation']=='一致行动人' and e['period']=='截至2026-11-09'
               and e['evidence_ids']==['E-example'] and e['quote'] in text for e in edges)
    p.company_research_intake['as_of_date']='2026-11-01'
    assert issuer_concert_edges(p,control,lambda *args:'E-example')==[]
    p.company_research_intake['as_of_date']='2026-12-01'
    source.source_metadata['document_pages'][0]['text']=text.replace('及其一致行动人','与其他股东')
    assert issuer_concert_edges(p,control,lambda *args:'E-example')==[]


def test_annual_appointment_edges_require_explicit_affiliation_with_the_same_shareholder():
    from report_agents.company_research_completeness import align_appointment_prose, issuer_appointment_edges
    from report_agents.company_source_review import evidence_id

    target='样本股份有限公司'
    url='https://static.cninfo.com.cn/finalpage/2026-04-12/annual.PDF'
    text=('上述股东关联关系或一致行动的说明\n'
          '甲科技有限公司（简称“甲科技”）与控股股东有关联，'
          '乙管理有限公司（简称“乙管理”）执行董事与丙投资合伙企业（有限合伙）（简称“丙投资”）'
          '执行事务合伙人因同时担任甲科技的董事而与甲科技形成关联关系。'
          '乙管理与丙投资不存在关联关系。')
    title=target+'2025年年度报告'
    source=NS(url=url,title=title,source_metadata={'document_pages':[{'page':1,'text':title},{'page':80,'text':text}]},content=text)
    p=NS(target_name=target,sources=[source])
    receipt={'source_url':url,'source_id':'E-example',
             'edges':[{'source':'甲科技有限公司','target':target,'period':'2025年年报披露'}]}
    edges=issuer_appointment_edges(p,receipt)
    assert {e['source'] for e in edges}=={'乙管理有限公司','丙投资合伙企业（有限合伙）'}
    assert {e['target'] for e in edges}=={'甲科技有限公司'}
    assert all(e['relation']=='交叉任职关联' and e['physical_page']==80 and
               e['evidence_ids']==['E-example'] and e['quote'] in text for e in edges)
    claim='**乙管理**执行董事与丙投资执行事务合伙人因同时担任甲科技董事而形成关联关系。'
    eid=evidence_id(source)
    amended,archived=align_appointment_prose(claim,[source],target,{eid})
    assert archived==[claim] and f'两家股东分别与该任职主体形成关联（财报 PDF 第 80 页）[{eid}]。' in amended
    assert align_appointment_prose(amended,[source],target,{eid})==(amended,[])
    assert align_appointment_prose(claim,[source],'另一家股份有限公司',{eid})==(claim,[])
    source.source_metadata['document_pages'][1]['text']=text.replace('而与甲科技','而与乙管理')
    assert issuer_appointment_edges(p,receipt)==[]
    assert align_appointment_prose(claim,[source],target,{eid})==(claim,[])
    source.source_metadata['document_pages'][1]['text']=text.replace('上述股东关联关系或一致行动的说明','其他内容')
    assert issuer_appointment_edges(p,receipt)==[]


def test_changed_local_annual_pdf_invalidates_cached_control_chart(monkeypatch):
    import hashlib
    import json
    from company_control_pdf import HEADING, VERSION, issuer_control_chart
    from report_agents import company_diligence, company_evidence

    p=project()
    url='https://www.sse.com.cn/annual.pdf'
    source={'url':url,'title':'2025年年度报告','object_key':'annual.pdf','source_metadata':{}}
    p.sources=[source]
    old=b'%PDF-original'
    new=b'%PDF-corrected'
    saved={'version':VERSION,'status':'passed','issuer':p.target_name,'source_id':'E-123',
           'source_url':url,'original_sha256':hashlib.sha256(old).hexdigest(),
           'edges':[{'source':'甲','target':'乙','relation':'55%'}]}
    original={'payload':old}
    monkeypatch.setattr(company_diligence,'exchange',lambda *a:True)
    monkeypatch.setattr(company_diligence,'issuer_heading',lambda *a:True)
    monkeypatch.setattr(company_evidence,'document_pages',lambda *a:[{'page':5,'text':HEADING.pattern.replace('(?:的)?','')}])
    calls=[]
    def get(key):
        return original['payload'] if key=='annual.pdf' else json.dumps(saved).encode()
    def extract(payload,*args,**kwargs):
        calls.append(payload)
        return {'version':VERSION,'status':'layout_unverified','candidate_pages':[5]}
    monkeypatch.setattr('company_control_pdf.extract_control_charts',extract)
    store=NS(get_bytes=get)
    def fail(*args):
        raise AssertionError('No network needed for a saved annual PDF')
    assert issuer_control_chart(p,store,lambda *a:'E-123',fetch_original=fail)==saved
    original['payload']=new
    assert issuer_control_chart(p,store,lambda *a:'E-123',fetch_original=fail)['status']=='layout_unverified'
    assert calls==[new]


def test_sparse_chapter_shows_exact_gaps_and_real_failed_collection_without_filler():
    p=project();p.company_question_coverage={8:{'questions':[{'id':'Q8','status':'partial',
        'question':'核心研发人员流失情况如何？','missing_fields':['研发岗位离职人数与平均在册人数'],
        'next_step':'向公司取得2026年研发岗位离职台账和月均在册分母。'}]}}
    p._company_flow_journal=NS(data={'chapters':{'8':{'search_receipts':[{'phase':'initial',
        'queries':[{'query':'样本软件 2026 员工 离职 研发'}],'added_sources':0,'status':'failed'}]}}})
    sections={8:'## 8. 人员\n\n公司披露研发员工数量。[E-ABCDEF]'}
    result=fill_evidence_gaps(sections,{},outline(),project=p)
    assert '公司披露研发员工数量' in result[8]
    assert '研发岗位离职人数与平均在册人数' in result[8]
    assert '向公司取得2026年研发岗位离职台账' in result[8]
    assert '| 初次补采 | 1 | 0 | 检索或平台调用失败，仍需重试 |' in result[8]
    assert '样本软件 2026 员工 离职 研发' not in result[8]
    from company_flow_state import fingerprint
    receipts=p._company_flow_journal.data['chapters']['8']['search_receipts']
    assert f'<!-- company-gap-search-receipts:{fingerprint(receipts)} -->' in result[8]
    assert '### ' not in result[8]
    assert '整体风险较低' not in result[8]
    assert fill_evidence_gaps(result,{},outline(),project=p)==result


def test_graph_is_embedded_in_word_with_native_aspect_and_no_internal_markers(monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile
    from xml.etree import ElementTree as ET
    import docx_exporter
    p=project();p.company_relationship_package={'edges':[{'source':'股东甲','target':p.target_name,
        'relation':'持股51.38%，不由此推定实控','period':'2026年6月30日',
        'kind':'equity','evidence_ids':['E-ABCDEF']}]}
    saved={};store=NS(put_bytes=lambda k,b,m:saved.update({k:b}),get_bytes=lambda k:saved[k])
    block=render_relationship_graphs(p,store)
    monkeypatch.setattr(docx_exporter,'research_store',store)
    from report_agents.company_delivery_contract import validate_docx
    report='\n\n'.join('## '+str(i)+'. '+title+ ('\n\n'+block if i==2 else
        '\n\n| 来源编号 | 原件 |\n| --- | --- |\n| E-ABCDEF | 测试原件 |' if i==13 else '')
        for i,(title,_) in enumerate(outline(),1))
    word=docx_exporter.markdown_to_docx_bytes(report,outline=outline(),document_kind='company_report')
    assert validate_docx(word,report,outline())['docx_integrity_status']=='passed'
    with ZipFile(BytesIO(word)) as z:
        xml=z.read('word/document.xml').decode();root=ET.fromstring(xml)
        assert 'company-governance-graphs' not in xml
        media=[n for n in z.namelist() if n.startswith('word/media/')]
        assert len(media)==1 and z.read(media[0])==next(iter(saved.values()))
        extent=root.find('.//{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}extent')
        svg=ET.fromstring(z.read(media[0]));ratio=float(svg.get('height'))/float(svg.get('width'))
        assert abs(int(extent.get('cy'))/int(extent.get('cx'))-ratio)<0.0001


def test_semantic_relation_graph_does_not_discard_platform_visual_evidence(monkeypatch):
    import research_workflow
    p=project();p.target_type='company'
    p.sources=[NS(title='企业关系原件',source_type='qcc',source_metadata={
        'provider':'qcc','images':[{'object_key':'projects/10/visual_evidence/platform.png'}]})]
    p.company_relationship_package={'edges':[{'source':'股东甲','target':p.target_name,
        'relation':'披露股东','period':'2026年6月30日','kind':'equity','evidence_ids':['E-ABCDEF']}]}
    monkeypatch.setattr(research_workflow.research_store,'put_bytes',lambda *a:None)
    w=research_workflow.ResearchWorkflow.__new__(research_workflow.ResearchWorkflow)
    monkeypatch.setattr(w,'_is_structured_professional_source',lambda s:True)
    monkeypatch.setattr(w,'_structured_source_is_safe',lambda s:True)
    text=w._append_professional_evidence_assets(p,'## 2. 工商\n\n## 3. 历史','{}')
    assert '股权结构分析示意图' in text and '(projects/10/visual_evidence/platform.png)' in text


def test_existing_structured_graphs_also_survive_body_repair_and_repeat_insertion():
    from research_workflow import ResearchWorkflow
    from report_agents.company_delivery_contract import split_sections
    w=ResearchWorkflow.__new__(ResearchWorkflow);p=project()
    report='## 2. 工商\n\n已核对原始登记记录。\n\n## 3. 历史'
    rendered=w._insert_company_governance_graphs(report,'projects/10/visual_evidence/old-equity.svg','')
    assert w._insert_company_governance_graphs(rendered,'projects/10/visual_evidence/old-equity.svg','')==rendered
    sections=render_compact_chapters(p,{'groups':[]},outline(),split_sections(rendered))
    assert '(projects/10/visual_evidence/old-equity.svg)' in sections[2]


def test_delivery_restores_verified_relationships_before_rendering_fallback(monkeypatch):
    import research_workflow
    p=project();p.target_type='company';p.sources=[]
    quote='青禾投资持有样本软件30%股份。'
    p.company_source_review_package={'facts':[{'fact':quote,'evidence_id':'E-ABCDEF'}]}
    calls=[]
    def invoke(role,prompt,trace):
        calls.append(role)
        if role=='公司关系图原文关系提取':
            return json.dumps({'edges':[{'id':'edge-1','source':'青禾投资','target':'样本软件',
                'relation':'持有30%股份','period':'','kind':'equity','support_id':'R0','quote':quote}]})
        assert role=='公司关系图独立核对'
        return json.dumps({'edges':[{'id':'edge-1','status':'supported','reason':'原文明示'}]})
    monkeypatch.setattr(research_workflow.research_store,'put_bytes',lambda *a:None)
    w=research_workflow.ResearchWorkflow.__new__(research_workflow.ResearchWorkflow)
    original=('## 2. 工商\n\n### 股东/实控人/关联方关系网图\n\n'
              '原正文。\n\n```mermaid\nold graph\n```\n\n## 3. 历史\n\n```mermaid\nother graph\n```')
    rendered=w._append_professional_evidence_assets(p,original,'{}',relationship_invoke=invoke)
    assert '持有30%股份' in graph_block(rendered) and '原正文。' in rendered
    assert 'old graph' not in rendered and 'other graph' in rendered
    assert w._append_professional_evidence_assets(p,rendered,'{}',relationship_invoke=invoke)==rendered
    assert calls==['公司关系图原文关系提取','公司关系图独立核对']


@pytest.mark.parametrize('decision,expected',[('supported',1),('reject',0)])
def test_explicit_concert_edge_requires_independent_review(decision,expected):
    from report_agents.company_research_completeness import complete_explicit_concert_edges
    text='样本软件实际控制人李明及其一致行动人王琴对相关安排作出承诺。'
    package={'edges':[],'batches':[{'inputs':[{'id':'R7','text':text,
        'evidence_ids':['E-ABCDEF'],'source_title':'样本披露'}]}]}
    calls=[]
    def review(role,prompt,trace):
        assert role=='公司关系图独立核对'
        edge=json.loads(prompt.rsplit('资料：\n',1)[1])['edges'][0]
        assert (edge['source'],edge['target'])==('王琴','李明') and edge['quote'] in text
        calls.append(role)
        return json.dumps({'edges':[{'id':edge['id'],'status':decision,'reason':'已对照原句'}]})
    complete_explicit_concert_edges(project(),package,review)
    complete_explicit_concert_edges(project(),package,review)
    assert len(package['edges'])==expected and len(calls)==1


def test_native_reading_groups_complete_windows_without_dropping_context_or_ids():
    from report_agents.company_corpus import _batches
    windows=[{'window_id':'W'+str(i),'quote':'原文'+str(i)+'。'*500,
        'context_quote':'相邻原文'*900,'start':i*501,'end':i*501+501,
        'native_window_sha256':'window-proof-'+str(i)} for i in range(24)]
    original={'evidence_id':'E-ABCDEF','source_id':'1','model_reading_mode':'native-test','windows':windows}
    batches=list(_batches([original]))
    retained=[w for batch in batches for doc in batch for w in doc['windows']]
    assert retained==windows
    assert len(batches)<len(windows)/2
    assert all(len(json.dumps(batch,ensure_ascii=False))<32000 for batch in batches)
    assert any(len(doc['windows'])>=4 for batch in batches for doc in batch)


def test_completeness_receipts_expire_with_chapter_review_policy_and_request_scope(monkeypatch):
    import company_chapters
    from report_agents.company_research_completeness import _invoke
    p=project();p._company_flow_journal=NS(data={},save=lambda:None);calls=[]
    def invoke(*a):calls.append(1);return '{"status":"checked"}'
    _invoke(p,invoke,'独立核对','相同输入');_invoke(p,invoke,'独立核对','相同输入')
    assert len(calls)==1
    monkeypatch.setattr(company_chapters,'CONTRACT_SHA256','changed-review-contract')
    _invoke(p,invoke,'独立核对','相同输入');assert len(calls)==2
    p.company_research_intake['special_requirements']='新增审稿要求：分别陈述披露与独立验证。'
    _invoke(p,invoke,'独立核对','相同输入');assert len(calls)==3


def test_question_checks_only_repeat_the_native_context_for_their_actual_batch():
    facts=[{'fact':str(i)+'注册资本原件字段与主体期间。'*90,'source_url':'https://example.test/'+str(i%3),
        'evidence_id':'E-ABCDEF'+str(i)} for i in range(43)]
    originals=[NS(id=i,url='https://example.test/'+str(i),content='原始正文'*20000,
        summary='',source_metadata={'content_kind':'full_text'}) for i in range(3)]
    calls=[];seen=[]
    def invoke(role,prompt,trace):
        data=json.loads(prompt.rsplit('资料：\n',1)[1]);calls.append(len(prompt))
        if role in {'公司本章问题跨批综合核对','公司本章补采计划独立核对'}:
            return json.dumps({'questions':[{'id':q['id'],'status':'missing','support_ids':[],
                'missing_fields':['需要对应期间原件'],'reason':'各批原文均未回答该问题。'} for q in data['questions']]})
        ids={p['id'] for p in data['proofs']};seen.extend(ids)
        supplied={r['information_id'] for s in data['evidence_context']['sources'] for r in s['native_excerpts']}
        assert supplied==ids
        return json.dumps({'questions':[{'id':q['id'],'status':'missing','support_ids':[],
            'missing_fields':['需要对应期间原件'],'reason':'本批不能回答该问题。'} for q in data['questions']]})
    result=assess_questions(2,'样本公司',facts,invoke,originals=originals)
    assert not result.get('errors') and len(calls)>=3
    assert len(seen)==len(result['proofs'])==len(facts)


def test_question_coverage_rechecks_when_the_requested_cutoff_changes():
    calls=[]
    def invoke(role,prompt,trace):
        data=json.loads(prompt.rsplit('资料：\n',1)[1]);calls.append(data['request_scope'])
        return json.dumps({'questions':[{'id':q['id'],'status':'partial','support_ids':[data['proofs'][0]['id']],
            'missing_fields':['需要截至日适用的登记原件'],'reason':'该材料只支持原披露时点。'} for q in data['questions']]})
    facts=[{'fact':'公司2026年5月披露其登记地址。','source_url':'https://original.test'}]
    first=assess_questions(2,'样本公司',facts,invoke,research_scope={'as_of_date':'2026-06-30'})
    second=assess_questions(2,'样本公司',facts,invoke,previous=first,research_scope={'as_of_date':'2026-11-05'})
    assert len(calls)==2 and first['input_sha256']!=second['input_sha256']
    assess_questions(2,'样本公司',facts,invoke,previous=second,research_scope={'as_of_date':'2026-11-05'})
    assert len(calls)==2
