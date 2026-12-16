import json
from types import SimpleNamespace

import pytest

from report_agents.company_management import (
    HEADINGS,iso,issuer,roster_rows,change_rows,appointments,biography_rows,
    relationship_rows,outside_roles,build_management_package,latest_roles,render_management,management_errors,
    biography_excerpt,
    period_date,
)
from report_agents.company_report_agent import CompanyReportAgent,COMPANY_SECTION_FEW_SHOTS,COMPANY_REPORT_OUTLINE
from research_workflow import ResearchWorkflow
from test_company_history import filing


def roster_page(name='赵一',role='董事长、总裁',*,page=8):
    return {'page':page,'text':'董事和高级管理人员情况 任期起始日期 任职状态',
            'tables':[[['姓名','性别','年龄','职务','任职状态','任期起始日期','任期终止日期'],
                       [name,'男','50',role,'现任','2024年7月1日','2027年6月30日']]]}


def source(name='青禾食品有限公司',*,pages=None,i=1):
    pages=pages or [roster_page(),{'page':9,'text':'赵一先生，硕士研究生学历。赵先生曾任甲公司总经理，现任本公司董事长兼总裁，负责经营管理。'}]
    c,s=filing(name,'\n'+ '\n'.join(p['text'] for p in pages),i=i)
    s['source_metadata']['document_pages']=pages
    return c,s


def package(name,*pairs,**kw):
    return build_management_package({'facts':[p[0] for p in pairs]},name,[p[1] for p in pairs],**kw)


def announcement(text,*,page=2):
    return [{'page':page,'text':text}],text+'\n公司董事会2026年9月29日'


@pytest.mark.parametrize('name',['星河精密股份有限公司','青禾食品有限公司','Northstar Robotics Limited'])
def test_company_independent_roster_and_biography_no_example_conclusions(name):
    b=package(name,source(name));t=render_management(b)
    assert all('### '+h in t for h in HEADINGS) and '赵一' in t and '硕士研究生学历' in t
    assert '比亚迪' not in t and '治理联盟' not in t and '≥30%' not in t
    assert management_errors(t,b)==[]


def test_original_chapter_few_shot_mismatch_does_not_seed_supply_chain_assurance():
    assert '整体保持运转稳定' not in COMPANY_SECTION_FEW_SHOTS[7]
    assert '供应商/经销体系关系型合作信号研判' not in COMPANY_REPORT_OUTLINE[6][1]


def test_merged_role_rows_inherit_person_not_signatory_or_other_director():
    p=roster_page('钱二','董事');p['tables'][0]+=[['','','','执行总裁','现任','2025/9/24','2027/7/1'],['','','','副总裁','离任','2017/12/14','2025/9/24']]
    r=roster_rows([p],'2025年年度报告')
    assert [(x['entity'],x['role'],x['status']) for x in r]==[('钱二','董事','现任'),('钱二','执行总裁','现任'),('钱二','副总裁','离任')]


def test_reader_aligns_president_tenure_only_when_issuer_roster_and_handover_match():
    from report_agents.company_management import disclosed_president_handover
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    name='青禾食品有限公司'
    pages=[
        {'page':8,'text':'赵一 董事长 男 62 1999/11/28 注 1\n总裁 2025/4/1 注 2'},
        {'page':10,'text':'董事会于 2025 年 1 月 1 日收到公司董事兼总裁孙三先生提交的书面辞职函，'
                        '申请辞去所担任的公司总裁职务，其辞职申请自辞职函送达公司董事会之日起生效。'
                        '公司于 1 月 2 日召开董事会会议，决定聘任钱二先生担任公司总裁。'
                        '公司于 2025 年 3 月 27 日召开董事会会议，公司决定聘任董事长赵一先生兼任公司总裁。'
                        '钱二先生自 2025 年 4 月 1 日起不再担任公司总裁职务。'},
    ]
    _,original=source(name,pages=pages)
    original['title']=name+'2025年年度报告'
    eid=evidence_id(original)
    _,mirror=source(name,pages=pages,i=31)
    mirror['title']=original['title']
    mirror_id=evidence_id(mirror)
    assert mirror_id!=eid
    assert disclosed_president_handover([original,mirror],name,{eid,mirror_id})[6]=='2025-04-01'
    different=[{**p,'text':p['text'].replace('2025/4/1','2025/4/2').replace('4 月 1 日','4 月 2 日')} for p in pages]
    _,conflicting=source(name,pages=different,i=32)
    conflicting['title']=original['title']
    assert disclosed_president_handover([original,conflicting],name,{eid,evidence_id(conflicting)}) is None
    same='## 8. 人员\n\n原章正文。\n'
    report=(f'## 7. 管理\n\n### 任职变动与时间线\n\n赵一长期担任董事长兼总裁。[{eid}]\n\n'
            '*   **赵一**：继续担任董事长兼总裁。\n\n'+same)
    rendered,archive=reading_projection(report,target=name,sources=[original])
    assert len(archive[7])==2 and rendered.endswith(same)
    assert '长期担任董事长兼总裁' not in rendered and '继续担任董事长兼总裁' not in rendered
    assert '| 2025-03-27 | 董事会决定聘任董事长赵一兼任总裁 |' in rendered
    assert '| 2025-04-01 | 钱二卸任总裁，赵一自该日起兼任总裁 |' in rendered
    assert reading_projection(rendered,target=name,sources=[original])==(rendered,{})

    visuals=[]
    def save(svg):
        visuals.append(svg)
        return 'assets/president-handover.svg'

    illustrated,old_table=reading_projection(rendered,target=name,sources=[original],save_svg=save)
    fresh,_=reading_projection(report,target=name,sources=[original],save_svg=save)
    assert illustrated==fresh and illustrated.endswith(same)
    assert len(visuals)==2 and visuals[0]==visuals[1]
    assert all(date in visuals[0] for date in ('2025-01-01','2025-01-02','2025-03-27','2025-04-01'))
    assert '![总裁交接（按生效与决议日期）](assets/president-handover.svg)' in illustrated
    assert f'治理说明见 PDF 第 10 页。[{eid}]' in illustrated
    assert '| 2025-04-01 | 钱二卸任总裁，赵一自该日起兼任总裁 |' in old_table[7][0]
    assert reading_projection(illustrated,target=name,sources=[original],save_svg=save)==(illustrated,{})
    assert len(visuals)==2
    def unavailable(svg):
        raise OSError('store unavailable')
    assert reading_projection(report,target=name,sources=[original],save_svg=unavailable)[0]==rendered
    _,prior=source(name,pages=[{'page':42,'text':'刘四 独立董事 选举 新聘任\n周五 监事会主席 选举 新聘任'}],i=2)
    prior['title']=name+'2024年年度报告'
    prior_id=evidence_id(prior)
    mixed=('在资本运作与公司治理方面，2025年发生显著变动：孙三辞去总裁职务，赵一兼任总裁；'
           '刘四当选独立董事，周五当选监事会主席。')
    report3=f'## 3. 沿革\n\n{mixed}原来的融资内容。\n\n[{eid}][{prior_id}]\n\n'
    corrected,previous=reading_projection(report3+same,target=name,sources=[prior,original])
    assert mixed not in corrected and mixed in previous[3][0] and corrected.endswith(same)
    assert f'2024年度，刘四当选独立董事，周五当选监事会主席。[{prior_id}]' in corrected
    assert '2025-01-01，孙三辞去总裁职务。2025-01-02，董事会决定聘任钱二担任总裁。' in corrected
    assert f'2025-04-01起，赵一再次兼任总裁，交接过程见第7章（年报 PDF 第 10 页）。[{eid}]原来的融资内容。' in corrected
    assert reading_projection(corrected,target=name,sources=[prior,original])==(corrected,{})
    assert reading_projection(report3+same,target=name,sources=[original])==(report3+same,{})
    shortened=f'2025年，孙三辞去总裁职务，赵一于2025-04-01起再次兼任总裁，交接过程见第7章。[{eid}]'
    out_of_order=('原总裁孙三因工作调动离任，赵一重新聘任为总裁；'
                  '钱二先被聘任为总裁后亦因工作调动离任，随后由赵一接任。')
    vote='第九届董事会第二十一次会议（2025年6月6日）全票通过相关议案，显示董事会内部高度协同。'
    shortened_report=f'## 3. 沿革\n\n{shortened}\n\n## 7. 管理\n\n{out_of_order}[{eid}]\n\n{vote}\n\n'
    revised,archived=reading_projection(shortened_report,target=name,sources=[original])
    assert revised.count('2025-01-02，董事会决定聘任钱二担任总裁')==2
    assert out_of_order not in revised and shortened not in revised
    assert '通过相关议案。长期决策协同情况仍需结合其他会议及执行记录核对。' in revised
    assert set(archived)=={3,7}
    assert reading_projection(revised,target=name,sources=[original])==(revised,{})
    from report_agents.company_delivery_contract import split_sections
    from report_agents.company_management import replayed_president_handover_lines
    chapters=split_sections(revised)
    correct=chapters[3]
    assert set(replayed_president_handover_lines(correct,archived[3],[original],name,3))=={shortened}
    assert not replayed_president_handover_lines(correct.replace('钱二','周五'),archived[3],[original],name,3)
    assert not replayed_president_handover_lines(correct,archived[3],[],name,3)
    from report_agents.company_reader_format import excerpt_appendix
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery
    finding={'chapter':7,'finding_id':'F-handover','text':out_of_order,'evidence_ids':[eid],'information_ids':[]}
    project=SimpleNamespace(target_name=name,sources=[original],company_editorial_package={'findings':[finding]},
        company_reader_excerpts=archived,company_chapter_appendix_html=excerpt_appendix(archived))
    assert not assess_delivery(project,revised)['unconfirmed_editorial_findings']
    finding['evidence_ids']=['E-000000000000']
    assert assess_delivery(project,revised)['unconfirmed_editorial_findings']

    changed={**original,'source_metadata':{**original['source_metadata'],'document_pages':[
        {**pages[0],'text':pages[0]['text'].replace('2025/4/1','2025/5/1')},pages[1]]}}
    assert reading_projection(report,target=name,sources=[changed])==(report,{})
    assert reading_projection(report,target=name,sources=[changed],save_svg=save)==(report,{})
    assert len(visuals)==2
    assert reading_projection(report.replace(eid,'E-00000000BBBB'),target=name,sources=[original])==(
        report.replace(eid,'E-00000000BBBB'),{})


def test_reader_updates_supervisory_structure_only_after_shareholder_approval():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='青禾食品有限公司'
    cover={'page':1,'text':target+'2025年第一次临时股东大会决议公告\n股东大会召开的时间：2025年6月24日'}
    resolution={'page':2,'text':f'议案名称：《关于取消公司监事会并修订〈{target}章程〉及相关议事规则的议案》\n审议结果：通过'}
    approved={'title':target+'决议','url':'https://static.cninfo.com.cn/finalpage/vote.pdf',
              'content':cover['text']+'\n'+resolution['text'],
              'source_metadata':{'document_pages':[cover,resolution]}}
    charter={'title':target,'url':'https://static.cninfo.com.cn/finalpage/charter.pdf',
             'content':f'## {target}\n## 章程\n### 二零二六年四月\n'
                       '公司董事会设置审计委员会，行使《公司法》规定的监事会的职权。'}
    vote,rule=evidence_id(approved),evidence_id(charter)
    history='根据2024年年报，公司在报告期内召开6次监事会会议。'
    raw=f'## 4. 组织\n\n### 组织架构合理性\n\n{history}\n\n## 13. 来源\n\n| {vote} | 2 | 决议 |\n| {rule} | 7 | 章程 |'
    updated,archive=reading_projection(raw,target=target,sources=[approved,charter])
    assert not archive and '2025-06-24股东大会通过取消监事会' in updated
    assert '决议公告 PDF 第 2 页' in updated and '现行章程规定由董事会审计委员会行使监事会职权' in updated
    assert history in updated and f'| {vote} | 2、4 |' in updated and f'| {rule} | 4、7 |' in updated
    assert reading_projection(updated,target=target,sources=[approved,charter])==(updated,{})
    invalid={**approved,'source_metadata':{'document_pages':[cover,{**resolution,'text':resolution['text'].replace('结果：通过','结果：未通过')}]}}
    assert reading_projection(raw,target=target,sources=[invalid,charter])==(raw,{})


def test_cross_page_merged_role_with_blank_state_uses_previous_person():
    p=roster_page('钱二','副总裁');q={'page':9,'text':'续页','tables':[[['','','','首席财务官','','2022/2/22','2027/7/1']]]}
    r=roster_rows([p,q],'2025年年度报告')
    assert r[-1]['entity']=='钱二' and r[-1]['role']=='首席财务官' and r[-1]['status']=='现任' and r[-1]['page']==9


def test_pdf_sliver_columns_and_actual_term_not_holding_number():
    p=roster_page();p['tables'][0][1]=[v for c in p['tables'][0][1] for v in (c,None,None)]+['100000']
    r=roster_rows([p],'2025年年度报告')[0]
    assert r['start']=='2024-07-01' and r['end']=='2027-06-30'


def test_source_status_current_bound_to_fiscal_date_not_today():
    b=package('青禾食品有限公司',source());t=render_management(b)
    assert '2025年年度报告' in t and '未另认定为精确年末时点' in t and '不保证今天状态' in t and '本届董事会统一起始日' in t


@pytest.mark.parametrize('value',['2026年2月30日','2026/13/1','2026年7月','20260203'])
def test_dates_not_completed_or_corrected_from_invalid_ambiguous_fields(value):
    assert iso(value)==''


def test_formal_appointment_list_expands_exact_names_and_role():
    pages,raw=announcement('董事会同意聘任赵一先生、钱二女士为公司副总裁，同意聘任孙三女士为公司副总裁兼财务总监；同意聘任周四先生为董事会秘书及公司秘书。')
    r=appointments(pages,raw)
    assert [(x['entity'],x['role']) for x in r]==[('赵一','副总裁'),('钱二','副总裁'),('孙三','副总裁兼财务总监'),('周四','董事会秘书及公司秘书')]
    assert {x['start'] for x in r}=={'2026-09-29'}


def test_nomination_not_appointment_and_qualification_list_not_risk_event():
    pages,raw=announcement('董事会同意提名赵一先生为公司独立董事候选人。赵一先生不存在以下情形：（1）受过处罚；（2）涉嫌犯罪被司法机关立案。')
    assert appointments(pages,raw)==[]
    b=package('青禾食品有限公司',source());t=render_management(b)
    assert '不能改写为本项目完成司法' in t and '不能把条款列举当作已发生处罚' in t


def test_actual_election_results_cross_page_keep_independent_categories():
    pages=[{'page':2,'text':'关于公司董事会换届选举非独立董事的议案\n表决结果：通过。'},
           {'page':3,'text':'赵一先生 4,445 90.71 279 85.56 当选\n关于公司董事会换届选举独立董事的议案\n表决结果：通过。\n钱二女士 4,872 99.42 314 96.10 当选'}]
    r=appointments(pages,'公司董事会2026年9月29日')
    assert [(x['entity'],x['role'],x['page']) for x in r]==[('赵一','非独立董事',3),('钱二','独立董事',3)]


def test_new_explicit_director_class_replaces_prior_term_instead_of_silent_merge():
    old=roster_rows([roster_page(role='独立董事')],'2025年年度报告')
    pages,raw=announcement('董事会同意选举赵一先生为公司董事长。')
    election=appointments([{'page':2,'text':'关于公司董事会换届选举非独立董事的议案\n赵一先生 100 99.0 当选'}],raw)
    new=appointments(pages,raw);roles=latest_roles(old+election+new)
    assert {r['role'] for _,rs in roles for r in rs}=={'董事长','非独立董事'}


def test_chair_and_director_class_with_different_dates_do_not_overwrite_each_other():
    election=appointments([{'page':2,'text':'关于公司董事会换届选举非独立董事的议案\n赵一先生 100 99.0 当选'}],'公司董事会2026年9月28日')
    pages,raw=announcement('董事会同意选举赵一先生为公司董事长。')
    roles=latest_roles(election+appointments(pages,raw))[0][1]
    assert {r['role']:r['as_of'] for r in roles}=={'董事长':'2026-09-29','非独立董事':'2026-09-28'}


def test_board_secretary_appointment_does_not_erase_company_secretary():
    old=roster_rows([roster_page(role='公司秘书')],'2025年年度报告')
    pages,raw=announcement('董事会同意聘任赵一先生为公司董事会秘书。')
    roles=latest_roles(old+appointments(pages,raw))[0][1]
    assert {r['role'] for r in roles}=={'公司秘书','董事会秘书'}


def test_chair_title_alone_cannot_invent_change_in_director_independence():
    old=roster_rows([roster_page(role='独立董事')],'2025年年度报告')
    pages,raw=announcement('董事会同意选举赵一先生为公司董事长。')
    roles=latest_roles(old+appointments(pages,raw))[0][1]
    assert {r['role'] for r in roles}=={'独立董事','董事长'}
    # The two disclosures have different dates; this is not proof of a
    # simultaneous legal status, nor an invented non-independent category.
    assert {r['as_of'] for r in roles}=={'2025-12-31','2026-09-29'}


def test_shared_terms_and_appointments_do_not_repeat_the_full_roster():
    pages,raw=announcement('董事会同意聘任赵一先生、钱二女士为公司副总裁，任期三年，自本次董事会审议通过之日起至本届董事会任期届满为止。')
    c,s=source(pages=pages)
    s['content']='青禾食品有限公司\n'+raw;c['fact']=raw;c['evidence_quote']=raw
    p=package('青禾食品有限公司',(c,s));text=render_management(p)
    assert text.count('任期三年，自本次董事会审议通过之日起至本届董事会任期届满为止')==1
    assert '涉及2名人员' in text and '具体人员、岗位及任期见上表' in text
    assert text.count('| 赵一 |')==1 and text.count('| 钱二 |')==1
    assert management_errors(text,p)==[]


def test_merged_role_sources_keep_their_own_physical_page_in_package():
    first=source(pages=[roster_page(page=8)],i=1)
    second=source(pages=[roster_page(page=12)],i=2)
    p=package('青禾食品有限公司',first,second)
    role=next(r for r in p['facts'] if r['kind']=='role')
    assert role['evidence_ids']==[first[0]['evidence_id'],second[0]['evidence_id']]
    assert {(loc['evidence_id'],loc['page']) for loc in role['evidence_locations']}=={(first[0]['evidence_id'],8),(second[0]['evidence_id'],12)}
    text=render_management(p)
    assert first[0]['evidence_id'] in text and second[0]['evidence_id'] not in text


def test_biography_excerpt_keeps_education_and_prior_employer_without_repeating_current_posts():
    bio={'fact':'一九六六年出生，中国国籍，硕士研究生学历。王先生毕业于甲大学，获工程硕士学位。王先生曾任乙研究院工程师，现任本公司董事长、总裁。',
         'as_of':'2026-09-29','period':'2026-09-29'}
    text=biography_excerpt(bio,[{'as_of':'2026-09-29'}])
    assert '甲大学' in text and '乙研究院工程师' in text
    assert '一九六六年出生' not in text and '现任' not in text and '董事长' not in text


def test_biography_cross_page_locations_use_original_offsets_not_selected_character_count():
    pages=[{'page':1,'text':'赵一先生，硕士研究生学历。'},
           {'page':2,'text':'其他说明'*150+'。'},
           {'page':3,'text':'赵先生曾任甲公司工程师。'}]
    rows=biography_rows(pages,{'赵一'},'2025年年度报告','青禾食品有限公司')
    assert rows and '曾任甲公司工程师' in rows[0]['fact'] and 3 in rows[0]['pages']


def test_announcement_biography_does_not_become_a_future_year_end_snapshot():
    assert period_date('2026-09-29')=='2026-09-29'
    assert period_date('2026年半年度报告')=='2026-06-30'
    rows=biography_rows([{'page':2,'text':'赵一先生，硕士研究生学历。曾任甲公司工程师。'}],{'赵一'},'2026-09-29','青禾食品有限公司')
    assert rows[0]['as_of']=='2026-09-29'


def test_index_keeps_each_corroborating_id_original_url_after_claim_merge():
    first=source(pages=[roster_page(page=8)],i=1)
    second=source(pages=[roster_page(page=12)],i=2)
    p=package('青禾食品有限公司',first,second)
    project=SimpleNamespace(target_name='青禾食品有限公司',target_type='company',company_management_package=p)
    text='## 7. 核心管理团队风险研判\n任职披露。['+first[0]['evidence_id']+']['+second[0]['evidence_id']+']\n\n## 13. 信息来源\n\n## 14. 后续研究建议'
    result=ResearchWorkflow.__new__(ResearchWorkflow)._append_company_claim_evidence_index(project,text,[first[0],second[0]],total_traceable_sources=2,eligible_company_sources=2)
    for card,_ in (first,second):
        line=next(line for line in result.splitlines() if line.startswith('| '+card['evidence_id']+' |'))
        assert card['source_url'] in line


def test_partial_executive_appointment_does_not_erase_concurrent_board_role():
    old=roster_rows([roster_page(role='董事、总裁')],'2025年年度报告')
    pages,raw=announcement('董事会同意聘任赵一先生为公司总裁。')
    roles=latest_roles(old+appointments(pages,raw));r=roles[0][1]
    assert {x['role'] for x in r}=={'董事','总裁'}
    assert next(x for x in r if x['role']=='董事')['as_of']=='2025-12-31'


def test_departed_position_not_displayed_as_current_but_other_role_preserved():
    p=roster_page('赵一','董事');p['tables'][0]+=[['','','','副总裁','离任','2020/1/1','2025/3/28']]
    r=latest_roles(roster_rows([p],'2025年年度报告'))
    assert [x['role'] for _,rows in r for x in rows]==['董事']


def test_role_specific_departure_reasons_and_merged_name_rows():
    p={'page':10,'text':'变动','tables':[[['姓名','担任的职务','类型','日期','原因'],['赵一','董事','离任','2025/3/28','工作安排变动'],['','副总裁','离任','2025/12/26','个人原因']]]}
    r=change_rows([p],'2025年年度报告')
    assert [(x['entity'],x['role'],x['reason']) for x in r]==[('赵一','董事','工作安排变动'),('赵一','副总裁','个人原因')]


def test_biography_anchored_to_exact_person_not_same_surname_or_search_preface():
    pages=[{'page':9,'text':'赵一先生，一九七零年出生，硕士学历。赵先生曾任甲公司总经理。钱二女士，博士。钱女士现任财务总监。'}]
    r=biography_rows(pages,{'赵一','钱二'},'2025年年度报告','青禾食品有限公司')
    assert len(r)==2 and '财务总监' not in r[0]['fact'] and '甲公司' not in r[1]['fact']


def test_explicit_family_relation_not_inferred_from_same_surname_or_number():
    rows=relationship_rows([{'page':9,'text':'赵一先生与赵二先生为兄弟关系；赵三先生关联企业36家。'}],{'赵一','赵二','赵三'},'2025年年度报告','青禾食品有限公司')
    assert len(rows)==1 and rows[0]['entity']=='赵一、赵二'


def test_other_unit_role_keeps_end_date_and_compensation_not_owner_control():
    p={'page':9,'text':'在其他单位任职情况','tables':[[['任职人员姓名','其他单位名称','在其他单位担任的职务','任期起始日期','任期终止日期','是否领取报酬津贴'],['赵一','甲投资有限公司','董事长','2020年1月1日','2025年12月31日','否']]]}
    r=outside_roles([p],'2025年年度报告')[0]
    assert r['end']=='2025-12-31' and r['remunerated']=='否' and '不推导控制权' in r['mode']


def test_wrong_issuer_source_title_or_parent_mention_cannot_authenticate():
    c,s=source('青禾食品包装有限公司');s['title']=c['source_title']='青禾食品有限公司2025年年度报告';s['content']+='其母公司青禾食品有限公司拥有丰富资源。'
    assert not package('青禾食品有限公司',(c,s))['facts']


@pytest.mark.parametrize('field,value',[('eligible_for_report',False),('source_entity_validation','rejected'),('entity_match','ambiguous')])
def test_rejected_card_never_admitted_by_whole_document_recovery(field,value):
    c,s=source();c[field]=value
    assert not package('青禾食品有限公司',(c,s))['facts']


def test_source_generated_snippet_not_actual_management_record():
    c,s=source();s['source_metadata']['content_kind']='search_snippet'
    assert not package('青禾食品有限公司',(c,s))['facts']


def test_primary_issuer_related_page_scope_recovered_and_mirrors_merged():
    a=source(i=1);b=source(i=2);a[0]['evidence_scope']='related_entity_context'
    p=package('青禾食品有限公司',a,b)
    assert p['diagnostic']['filters']['duplicate_claim']>0
    assert len([r for r in p['facts'] if r['kind']=='role'])==1


def test_sparse_or_budgeted_management_keeps_limits_and_no_clean_bill():
    c,s=source();s['source_metadata']['document_extraction']={'omitted_pages':12,'needs_ocr_pages':[9],'management_tables':{'pending_pages':[8]}}
    p=package('青禾食品有限公司',(c,s),limit=4100);t=render_management(p)
    assert management_errors(t,p) and '尚未执行OCR' in t and '不能写为企业未披露' in t
    assert '未发现任何派系斗争' not in t and '不能据此判断不存在风险' in t


def test_index_records_chapter_seven_recovered_role_instead_of_generated_claim():
    c,s=source();c['evidence_scope']='related_entity_context';p=package('青禾食品有限公司',(c,s));project=SimpleNamespace(target_name='青禾食品有限公司',target_type='company',company_management_package=p)
    t=render_management(p)+'\n\n## 13. 信息来源\n\n## 14. 后续研究建议\n待核验。'
    r=ResearchWorkflow.__new__(ResearchWorkflow)._append_company_claim_evidence_index(project,t,[c],total_traceable_sources=1,eligible_company_sources=0)
    assert '第七章原文核对' in r and '赵一' in r and '第 7 章' in r


def test_checked_management_chapter_survives_editor_and_no_unused_eids(monkeypatch):
    c,s=source();p=SimpleNamespace(target_name='青禾食品有限公司',title='青禾',target_type='company',industry='食品',description='',sources=[s]);a=CompanyReportAgent()
    monkeypatch.setattr(a,'_write_section',lambda *x,**kw:'');monkeypatch.setattr(a,'_write_summary',lambda *x,**kw:'## 1. 摘要\n摘要。');monkeypatch.setenv('COMPANY_REPORT_EDITOR_ENABLED','true')
    monkeypatch.setattr(a,'_edit_batched',lambda *x,**kw:'\n'.join(f'## {i}. 标题\n'+('关联企业36家证明管理层派系联盟。[E-FFFFFFFFFFFF]' if i==7 else '待核验。') for i in range(1,15)))
    t=a.generate(p,json.dumps({'facts':[c]}),'{}',lambda *x:'',lambda s,n:s[:n],lambda *x,**kw:None)
    ch=t.split('## 7.')[1].split('## 8.')[0]
    assert '赵一' in ch and '派系联盟' not in ch and 'FFFFFFFFFFFF' not in ch and '本章引用证据' not in ch


def test_later_departure_only_removes_that_position_not_other_jobs():
    p=roster_page(role='董事、副总裁、首席财务官');old=roster_rows([p],'2025年年度报告')
    q={'page':10,'text':'变动','tables':[[['姓名','担任的职务','类型','日期','原因'],['赵一','副总裁','离任','2026年4月28日','工作安排']]]}
    r=latest_roles(old+change_rows([q],'2026年半年度报告'))
    assert {x['role'] for _,rows in r for x in rows}=={'董事','首席财务官'}


def test_management_pdf_selector_retains_cross_page_roster_and_finite_part_time_pages(monkeypatch):
    import company_pdf
    captured=[]
    monkeypatch.setattr(company_pdf,'_extract_grids',lambda payload,pages,selected,name:captured.append((set(selected),name)) or {})
    pages=[{'page':n,'text':t} for n,t in [(1,'任期起始日期 任职状态'),(2,'续页'),(3,'其他文字'),(4,'在其他单位任职情况'),(5,'兼职续页'),(6,'董事报酬情况'),(7,'无关')]]
    company_pdf.extract_management_tables(b'fixture',pages)
    assert captured==[({1,2,4,5,6},'COMPANY_PDF_MANAGEMENT_MAX_PAGES')]


def test_appointment_term_is_literal_not_guessed_calendar_end_date():
    pages,raw=announcement('董事会同意聘任赵一先生为公司总裁，任期三年，自本次董事会审议通过之日起至本届董事会任期届满为止。')
    r=appointments(pages,raw)[0]
    assert r['end']=='任期三年，自本次董事会审议通过之日起至本届董事会任期届满为止' and '2029' not in r['end']


def test_table_preface_removed_without_losing_explicit_cousin_relationship():
    p={'page':10,'text':'上述股东关联关系或一致行动的说明1、赵二先生为赵一先生之表兄，持有甲公司股份。'}
    r=relationship_rows([p],{'赵一','赵二'},'2025年年度报告','青禾食品有限公司')
    assert len(r)==1 and r[0]['entity']=='赵二、赵一' and '表兄' in r[0]['fact']


def test_previous_biography_subject_cannot_contaminate_full_named_family_table():
    p={'page':10,'text':'周四先生，一九七零年出生，博士学历。上述股东关联关系或一致行动的说明赵二先生为赵一先生之表兄。'}
    r=relationship_rows([p],{'赵一','赵二','周四'},'2025年年度报告','青禾食品有限公司')
    assert len(r)==1 and '周四' not in r[0]['entity'] and r[0]['entity']=='赵二、赵一'


def test_unbound_abbreviated_subject_not_turned_into_edge_between_other_people():
    p={'page':10,'text':'周四先生，一九七零年出生。赵先生为钱二先生的兄长，与孙三先生为表兄弟。'}
    assert relationship_rows([p],{'周四','钱二','孙三'},'2025年年度报告','青禾食品有限公司')==[]
def test_grant_repetition_requires_matching_dates_amounts_and_original_page():
    from report_agents.company_management import grant_event_reference, reference_grant_events
    from report_agents.company_source_review import evidence_id

    target='样本科技股份有限公司'
    options='2025年9月28日因业绩考核不达标作废31人未获准行权的股票期权2,060,000份。'
    shares='2025年3月28日因328名激励对象发生变动，回购注销限制性股票1,523,950股。'
    waiver='3人放弃第三期股票期权5,630份。'
    text=options+shares+waiver
    filing={'title':target+'2025年年度报告','url':'https://www.cninfo.com.cn/sample-annual.pdf',
            'content':target+'2025年年度报告\n'+text,
            'source_metadata':{'document_pages':[{'page':50,'text':text}]}}
    sid=evidence_id(filing)
    canonical=f'### 内部激励\n\n{text}[{sid}]\n\n### 小结\n'
    draft=(f'### 员工评价\n\n1. **股票期权作废**：{options}\n\n'
           f'2. **限制性股票回购注销**：{shares}{waiver}\n\n'
           f'3. **员工持股计划**：另有可归属安排。\n\n[{sid}]\n\n### 竞品评价\n')
    reference=grant_event_reference(canonical,[filing],target)
    assert reference is not None
    revised,archive=reference_grant_events(draft,reference)
    assert '内部激励”（年度报告 PDF 第 50 页）' in revised
    assert '另有可归属安排' in revised and len(archive)==2
    assert reference_grant_events(revised,reference)==(revised,[])
    for mismatch in (draft.replace('31人','131人'),draft.replace('9月28日','9月29日'),
                     draft.replace(sid,'E-FFFFFFFFFFFF')):
        assert reference_grant_events(mismatch,reference)==(mismatch,[])


def test_reader_keeps_audit_fact_without_inferring_management_effectiveness():
    from report_agents.company_management import qualify_governance_inferences

    claim=('审计师通过复核假设等方式验证，未发现导致保留意见的重大错报，间接支持管理层在财务技术领域的履职有效性，'
           '但也揭示了其对财务数据生成的实质掌控力及潜在的主观裁量风险。')
    original='商誉账面价值1,495,925,883元。'+claim+'[E-ABCDEF123456]'
    quoted='> '+claim
    updated,archive=qualify_governance_inferences(original+'\n\n'+quoted,7)
    assert archive==[original] and updated.endswith(quoted)
    assert '1,495,925,883元' in updated and updated.count('[E-ABCDEF123456]')==1
    assert '履职成效和权限实际执行情况，仍需核对授权、绩效及执行记录' in updated
    assert qualify_governance_inferences(updated,7)==(updated,[])

    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import excerpt_appendix

    report='## 7. 管理\n\n'+updated+'\n\n## 13. 来源\n\n| E-ABCDEF123456 | 7 | 年报 |'
    project=SimpleNamespace(target_name='青禾制造股份有限公司',
        company_editorial_package={'findings':[{'chapter':7,'finding_id':'F-management',
            'information_ids':[],'evidence_ids':['E-ABCDEF123456'],'text':original}]},
        company_reader_excerpts={7:archive},company_chapter_appendix_html=excerpt_appendix({7:archive}))
    assert not assess_delivery(project,report)['unconfirmed_editorial_findings']
    assert assess_delivery(project,report.replace('1,495,925,883','1,595,925,883'))['unconfirmed_editorial_findings']
    project.company_chapter_appendix_html=''
    assert assess_delivery(project,report)['unconfirmed_editorial_findings']
def test_roster_definition_change_does_not_imply_internal_departures():
    from report_agents.company_management import align_management_roster_scope
    from report_agents.company_source_review import evidence_id

    target = '远山股份有限公司'
    names = '范东、王勇、李俊毅、张成雨、史周军'
    cover = f'{target}2025年年度报告'
    raw = cover+'\n任职情况如下。'+names+'不再担任公司高级管理人员，其公司内部职务保持不变。'
    source = {'url':'https://static.cninfo.com.cn/annual.pdf','title':cover,'content':raw,
              'source_metadata':{'document_pages':[{'page':46,'text':raw}]}}
    sid=evidence_id(source)
    before = (f'{names}等多名高级副总裁因“高管定义调整”离任，沈崇锋新聘为高级副总裁。'
              f'尽管存在频繁的高管更替，但年报明确说明近三年内公司未受证券监管机构处罚。[{sid}]')
    result, archive = align_management_roster_scope(before,[source],target,{sid})
    assert archive==[before]
    assert '内部职务保持不变（年报 PDF 第 46 页）' in result
    assert '频繁的高管更替' not in result and '沈崇锋新聘为高级副总裁' in result
    assert align_management_roster_scope(result,[source],target,{sid})==(result,[])
    mismatch = before.replace('史周军','其他人员')
    assert align_management_roster_scope(mismatch,[source],target,{sid})==(mismatch,[])
    unproven = {**source,'source_metadata':{'document_pages':[{'page':46,'text':raw.replace('保持不变','有调整')}]}}
    assert align_management_roster_scope(before,[unproven],target,{sid})==(before,[])
def test_governance_warning_summary_requires_the_original_and_complete_case_rows():
    from report_agents.company_governance import compact
    from report_agents.company_management import reference_governance_warnings, verified_governance_warning_relocation
    from report_agents.company_source_review import evidence_id

    name='青禾食品有限公司'
    title=name+'关于最近五年监管措施及整改情况的公告'
    warning='2020年2月28日，上海证券交易所对公司及董事长予以口头警示。'
    text=name+'\n'+title+'\n'+warning
    source={'title':title,'url':'https://example.test/issuer.pdf','content':text,
            'source_metadata':{'document_pages':[{'page':1,'text':text}]}}
    eid=evidence_id(source)
    body=('公司本期有任职调整。此外，公司历史上曾收到交易所口头警示。具体监管事件如下：\n\n'
          f'1. **历史监管**：集中竞价回购股份未完成原有计划，实际完成比例46.91%。{warning}')
    chapter=f'## 7. 团队\n\n{body}\n\n有关腐败事实仍待核查，亦未发现公开披露的重大负面治理事件。\n\n[{eid}]'
    cases=f'## 9. 司法核查\n\n| 2020-02-28 | 上海证券交易所 | 集中竞价回购股份未完成原有计划，比例46.91% | 口头警示 | [{eid}] |'
    args=(cases,name,[source],{eid})
    updated,archive=reference_governance_warnings(chapter,*args)
    assert len(archive)==2 and '公司本期有任职调整' in updated and '见第9章' in updated
    assert not '具体监管事件如下' in updated and not '未发现公开披露' in updated
    assert reference_governance_warnings(updated,*args)==(updated,[])
    wrong=cases.replace('2020-02-28','2020-02-29')
    assert reference_governance_warnings(chapter,wrong,name,[source],{eid})==(chapter,[])
    assert reference_governance_warnings(chapter,cases,name,
        [{**source,'source_metadata':{**source['source_metadata'],'content_kind':'summary'}}],{eid})==(chapter,[])
    finding={'text':body,'evidence_ids':[eid]}
    replayed,_=reference_governance_warnings(body+'\n\n['+eid+']',*args)
    exact_archive=[compact(archive[0])]
    assert verified_governance_warning_relocation(replayed,*args,finding,exact_archive)
    assert not verified_governance_warning_relocation(replayed,*args,finding,[])
    assert not verified_governance_warning_relocation(replayed.replace('任职调整','任职稳定'),*args,finding,exact_archive)
    wrong_amount=cases.replace('46.91%','46.90%')+'\n\n另一笔交易的比例是46.91%。'
    assert not verified_governance_warning_relocation(replayed,wrong_amount,
        name,[source],{eid},finding,exact_archive)



def test_appointment_start_and_end_are_bound_to_the_named_officer_and_original():
    from report_agents.company_management import align_shareholder_appointment_periods, replayed_shareholder_appointment_lines
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    issuer = '青禾科技股份有限公司'
    cover = issuer + '2025年年度报告'
    contents = ('在股东单位担任的职务 任期起始日期 任期终止日期\n'
                '钱一 甲控股有限公司 法定代表人、执行董事 2024/6/14 2027/6/13\n'
                '在其他单位任职情况\n钱一 乙科技股份有限公司 董事 2024/9/1 2027/8/31')
    source = {'title': cover, 'url': 'https://static.cninfo.com.cn/finalpage/2026-04-18/a.PDF',
              'content': cover + contents, 'source_metadata': {'document_pages': [
                  {'page': 1, 'text': cover}, {'page': 47, 'text': contents}]}}
    sid = evidence_id(source)
    line = (f'根据{cover}披露，创始人兼董事长钱一在其他单位任职。'
            '具体包括：在甲控股有限公司任执行董事（任期至2024/6/14）。'
            '兼任丙机构经理以及乙科技股份有限公司董事长职务。')
    corrected, archived = align_shareholder_appointment_periods(line, [source], issuer, {sid})
    assert archived == [line]
    assert '表列任期 2024-06-14 至 2027-06-13' in corrected
    assert '乙科技股份有限公司董事职务' in corrected
    assert f'PDF 第 47 页。[{sid}]' in corrected
    report = f'## 7. 核心团队\n\n{line}\n\n## 13. 信息来源\n\n| {sid} | 7 | 年报 |'
    projected, report_archive = reading_projection(report, target=issuer, sources=[source])
    assert corrected in projected and line in report_archive[7]
    assert align_shareholder_appointment_periods(corrected, [source], issuer, {sid}) == (corrected, [])
    assert replayed_shareholder_appointment_lines(corrected, archived, [source], issuer, {sid}) == {line: corrected}
    assert not replayed_shareholder_appointment_lines(corrected.replace('2027-06-13', '2028-06-13'),
                                                      archived, [source], issuer, {sid})
    wrong_person = line.replace('钱一', '孙二')
    assert align_shareholder_appointment_periods(wrong_person, [source], issuer, {sid}) == (wrong_person, [])
    assert align_shareholder_appointment_periods(line, [source], issuer, set()) == (line, [])


def test_holder_snapshot_treats_http_and_https_as_one_original():
    from report_agents.company_management import align_control_holder_date_label
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    url = 'https://static.cninfo.com.cn/finalpage/2026-11-10/1234.PDF'
    text = f'{target}\n截至2026年11月9日，青禾控股及其一致行动人持有本公司股份。\n青禾控股 10,000 25.00'
    original = {'title':'解除质押公告', 'url':url, 'content':text,
                'source_metadata':{'document_pages':[{'page':2, 'text':text}]}}
    legacy = {**original, 'url':url.replace('https:', 'http:')}
    separate = {**original, 'url':url.replace('1234.PDF', '5678.PDF')}
    reference = evidence_id(legacy)
    row = ('| **控股股东** | 青禾控股<br>持股：10,000股 (25.00%) | '
           '截至2026年11月9日（公告披露日） | 原公告披露 |')

    amended, archived = align_control_holder_date_label(row,target,[legacy,original],
                                                         {reference,evidence_id(original)})
    assert archived == [row]
    assert '（持股数据时点）' in amended
    assert f'PDF 第 2 页。[{evidence_id(original)}]' in amended
    assert align_control_holder_date_label(row,target,[original,legacy],
                                           {reference,evidence_id(original)}) == (amended,archived)
    cited_row = row.replace('原公告披露', f'原公告披露。[{reference}]')
    kept, _ = align_control_holder_date_label(cited_row,target,[original,legacy],
                                               {reference,evidence_id(original)})
    assert f'PDF 第 2 页。[{reference}]' in kept
    assert align_control_holder_date_label(row,target,[legacy,separate],
                                           {reference,evidence_id(separate)}) == (row,[])
