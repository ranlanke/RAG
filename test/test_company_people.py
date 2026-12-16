import json
from types import SimpleNamespace

import pytest

from report_agents.company_people import table_metrics,formula_notes,source_notes,policy_rows,build_people_package,render_people,people_errors
from report_agents.company_people import annual_workforce_rows
from test_company_history import filing


def page(raw,number=155):return {'page':number,'text':raw}


def test_relief_fund_is_kept_in_its_historical_disclosure_period():
    from report_agents.company_people import project_employee_relief_scope
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    annual_cover = target + '2025年年度报告'
    benefit_scope = '报告编制说明' + target + '可持续发展报告。报告时间范围：2025年1月1日至2025年12月31日。'
    relief_cover = target + '2020年度企业社会责任报告'
    terms = [
        ('2026-04-18/1200000001.PDF', [(1, annual_cover),
            (57, '薪酬由月度基本工资、季度绩效奖金、年度绩效奖金组成。季度绩效奖金与员工季度个人业绩挂钩，年度绩效奖金与公司经营目标完成情况、部门目标实现情况、个人年度绩效挂钩。公司另有股权激励计划。'),
            (59, '绩效评价制度是公司董事会按年度考核，考评结果决定下一年度的年薪定级、岗位安排直至聘用与否，实行与公司年度经营业绩挂钩的绩效奖金制。')]),
        ('2026-04-18/1200000002.PDF', [(2, benefit_scope),
            (20, '依法为全体员工足额缴纳养老保险、医疗保险、失业保险、工伤保险、生育保险及住房公积金，并落实带薪年假等法定休假权益。')]),
        ('2021-03-27/1200000003.PDF', [(1, relief_cover),
            (28, '自2003年起，公司初创人员建立青禾员工救助基金，每年定期投入资金100万元用于基金运行，用以救助因重大事件造成经济特别困难的员工及其父母、未成年子女。')]),
    ]
    sources = []
    for url, content in terms:
        _, source = filing(target, '\n'.join(t for _, t in content))
        source['url'] = 'https://static.cninfo.com.cn/finalpage/' + url
        source['source_metadata']['document_pages'] = [page(t, n) for n, t in content]
        sources.append(source)
    cites = ''.join(f'[{evidence_id(source)}]' for source in sources)
    draft = ('短期激励包括月度基本工资与季度绩效奖金。福利体系方面，公司依法缴纳五险一金。'
             '此外，公司自2003年起由董事长和部分初创人员自发捐助建立“青禾员工救助基金”，'
             '每年定期投入资金100万元用于基金运行。' + cites)
    revised = project_employee_relief_scope(draft, target, sources, '2026-12-03')
    assert '2025年报列示月度基本工资、季度和年度绩效奖金' in revised
    assert '2025年可持续发展报告称' in revised
    assert '2020年社会责任报告记载' in revised and 'PDF 第 28 页' in revised
    assert '该报告列示当时每年投入100万元' in revised and '后续年度实际投入仍待核对' in revised
    assert project_employee_relief_scope(revised, target, sources, '2026-12-03') == revised
    assert project_employee_relief_scope(draft, target, sources[:-1], '2026-12-03') == draft
    expanded = '同节还披露一项异地派驻津贴。' + draft
    assert project_employee_relief_scope(expanded, target, sources, '2026-12-03') == expanded


def test_reader_recovers_total_turnover_from_esg_with_nontext_cover():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    scope = (target+'\n可持续发展（ESG）报告\n报告编制说明\n'
             '报告时间范围：2025年1月1日至2025年12月31日。')
    contents = '指标名称 单位 2025 年\n员工总人数 人 19,055\n其中：新招聘员工人数 人 2,081\n员工流失率 % 18.50\n'
    _, source = filing(target, '\n'+scope+'\n'+contents)
    source['source_metadata']['document_pages'] = [page('600000.SH',1),page(scope,2),page(contents,38)]
    eid = evidence_id(source)
    report = ('## 8. 文化和人员\n\n### 销售/研发/技术等核心岗位人员流失情况\n\n核心岗位证据待补。\n\n### 本章小结\n\n分岗位离职人数仍待核。\n\n'
              f'## 13. 信息来源\n\n| {eid} | 5 | ESG报告 |\n')
    fixed,_ = reading_projection(report,target=target,sources=[source])
    assert '整体员工流失率为18.50%（PDF 第 38 页）' in fixed
    assert '当年新招聘员工2,081人' in fixed
    assert '2025年度公司披露的整体员工流失率为18.50%' in fixed.split('### 本章小结')[1]
    assert '分岗位流失、主动与被动离职及统计分母需另核' in fixed
    assert f'| {eid} | 5、8 |' in fixed
    assert reading_projection(fixed,target=target,sources=[source]) == (fixed,{})
    headcount=('**在职人数变化**\n\n| 披露时点 | 公司员工总数 | 较2026年初净变动 | 原件 |\n'
               '| --- | --- | --- | --- |\n| 2026年9月30日 | 900人 | -100人 | 表1 |')
    draft=report.replace('核心岗位证据待补。','核心岗位证据待补。\n\n'+headcount)
    reordered,_=reading_projection(draft,target=target,sources=[source])
    assert reordered.index(headcount)<reordered.index('核心岗位证据待补。')
    assert reordered.count(headcount)==1
    assert reading_projection(reordered,target=target,sources=[source])==(reordered,{})


def test_training_camp_merges_only_with_issuer_original_and_keeps_other_programmes():
    from report_agents.company_people import consolidate_young_manager_training, replayed_young_manager_training_lines
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    cover = target + '2020年度企业社会责任报告'
    text = ('开展预备干部、新任干部、后备分公司总经理、新任总裁、现任总经理等培养项目。'
            '公司举办青年干部训练营，采用721原则、线上线下、授课辅导、实践复盘等方式。')
    _, source = filing(target, cover + text)
    source['source_metadata']['document_pages'] = [page(cover, 1), page(text, 23)]
    sid = evidence_id(source)
    first = ('为推进干部年轻化、激发队伍活力并搭建基于业务发展的干部人才梯队，公司建立了青年干部培养体系。'
             '具体措施包括举办青年干部训练营，采用721原则（70%实践、20%辅导、10%培训）、'
             '线上线下结合、授课辅导及实践复盘等训战结合方式。')
    repeat = ('此外，公司还针对预备干部、后备分公司总经理、现任总经理等特定岗位开展专项培养。'
              '为激发队伍活力，公司制定了相关制度建立青年干部培养体系，举办青年干部训练营，'
              '采用“721原则”（即70%实践、20%辅导、10%培训）及线上线下结合的方式进行全方位培养。')
    chapter = first + f'\n\n[{sid}]\n\n公司在2020年度社会责任报告中披露。\n\n' + repeat
    revised, archived = consolidate_young_manager_training(chapter, target, [source], {sid})
    assert archived == [first, repeat]
    assert revised.count('青年干部训练营') == 1 and '70%实践' not in revised
    assert '后备分公司总经理、现任总经理' in revised
    assert f'社会责任报告 PDF 第 23 页）。[{sid}]' in revised
    assert consolidate_young_manager_training(revised, target, [source], {sid}) == (revised, [])
    assert set(replayed_young_manager_training_lines(revised, archived, target, [source], {sid})) == {first, repeat}
    assert not replayed_young_manager_training_lines(revised.replace('青年干部（', '机构高管（'), archived, target, [source], {sid})
    assert not replayed_young_manager_training_lines(revised, archived[:1], target, [source], {sid})
    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import excerpt_appendix

    finding = {'chapter': 8, 'finding_id': 'training-camp', 'text': chapter, 'evidence_ids': [sid], 'information_ids': []}
    project = SimpleNamespace(target_name=target, sources=[source], company_reader_excerpts={8: archived},
                              company_chapter_appendix_html=excerpt_appendix({8: archived}),
                              company_editorial_package={'findings': [finding]})
    report = f'## 8. 人员\n\n{revised}\n\n## 13. 信息来源\n\n| {sid} | 8 | 社会责任报告 |'
    assert not assess_delivery(project, report)['unconfirmed_editorial_findings']
    assert assess_delivery(project, report.replace('青年干部（', '机构高管（'))['unconfirmed_editorial_findings']
    assert consolidate_young_manager_training(chapter, '另一公司', [source], {sid}) == (chapter, [])
    assert consolidate_young_manager_training(chapter, target, [source], set()) == (chapter, [])


def test_share_payment_amount_does_not_establish_workforce_coverage():
    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import reading_projection

    claim=('2. **激励覆盖范围参考**：虽然缺乏直接的流失率计算数据，但报告列示股份支付费用5,034,320元。'
           '这反映了公司对上述核心岗位的激励覆盖现状，但不能直接等同于人员留存或流失数据。')
    report='## 8. 人员\n\n'+claim
    corrected,archive=reading_projection(report)
    assert '分岗位股份支付费用' in corrected and '5,034,320元' in corrected
    assert '激励覆盖人数、人员留存和离职情况须分别核对' in corrected
    assert archive=={8:[claim]} and reading_projection(corrected)==(corrected,{})
    project=SimpleNamespace(target_name='甲公司')
    issue='第8章从股份支付费用推断激励覆盖范围，需区分金额和人数'
    assert issue in assess_delivery(project,report)['errors']
    assert issue not in assess_delivery(project,corrected)['errors']


def test_reader_labels_annual_role_expenses_without_changing_interim_comparison():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    raw = ('本期股份支付费用\n以权益结算的股份支付费用\n'
           '销售人员 12,000\n管理人员 4,000\n研发人员 18,000\n实施人员 6,000\n合计 40,000')
    _, source = filing(target, raw)
    source['title'] = target + '2025年年度报告'
    source['source_metadata']['document_pages'] = [page(raw, 77)]
    sid = evidence_id(source)
    paragraph = (
        '2025年度公司以权益结算的股份支付费用总额为40,000元。'
        '分岗位来看，研发人员获得的股份支付费用最高（18,000元），'
        '其次是销售人员（12,000元）、实施人员（6,000元）和管理人员（4,000元）。'
        '这表明公司在激励资源分配上向核心技术与销售一线倾斜。具体半年度数据如下表所示：'
    )
    table = '| 期间 | 合计 |\n| --- | --- |\n| 2026年上半年 | 9,000元 |'
    report = f'## 8. 人员\n\n{paragraph}\n\n{table}\n\n## 13. 信息来源\n\n| {sid} | 8 | 年报 |\n'
    fixed, archives = reading_projection(report, target=target, sources=[source])
    assert '2025年全年按授予对象类别确认' in fixed
    assert '研发人员18,000元' in fixed and f'年报 PDF 第 77 页）。[{sid}]' in fixed
    assert '倾斜' not in fixed and table in fixed and paragraph in archives[8]
    assert reading_projection(fixed, target=target, sources=[source]) == (fixed, {})
    wrong_amount = report.replace('18,000元', '18,001元')
    assert reading_projection(wrong_amount, target=target, sources=[source]) == (wrong_amount, {})


def test_rollup_uses_issuer_share_payment_note_and_removes_repeated_amounts():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    title = target + '2025年年度报告'
    _, source = filing(target, title)
    source['title'] = title
    note = ('以权益结算的股份支付费用\n合计 30\n本年本公司确认的股份支付费用为20元，'
            '本公司之子公司确认的股份支付费用为10元。')
    source['source_metadata']['document_pages'] = [page(title, 1), page(note, 7)]
    sid = evidence_id(source)
    duplicate = ('*   **岗位分布**：股权激励覆盖销售人员。2025年度合计30元。\n'
                 '*   **子公司激励**：本公司确认20元、子公司确认10元，通常指合并报表口径下的分摊或独立核算部分。')
    report = ('## 8. 人员\n\n### 团队激励与人才结构现状\n\n'
              '2025年度公司以权益结算的股份支付费用总额为30元。\n\n'
              '### 人才储备、培养与梯队建设\n\n' + duplicate +
              f'\n\n## 13. 信息来源\n\n| {sid} | 8 | 年报 |\n')
    corrected, archive = reading_projection(report, target=target, sources=[source])
    assert '本公司确认股份支付费用20元、子公司确认10元' in corrected
    assert f'PDF 第 7 页）。[{sid}]' in corrected
    assert duplicate not in corrected and archive[8] == [duplicate]
    assert reading_projection(corrected,target=target,sources=[source]) == (corrected,{})
    source['source_metadata']['document_pages'].append(page(note.replace('20元','19元'), 8))
    source['source_metadata']['document_pages'][1] = page(note.replace('合计 30','合计 31'), 7)
    assert '通常指合并报表口径' in reading_projection(report, target=target, sources=[source])[0]


def test_annual_single_year_workforce_table_keeps_populations_and_no_fake_turnover():
    raw=('七、审计委员会工作情况\n八、公司员工情况\n报告期末母公司在职员工的数量（人） 50\n报告期末主要子公司在职员工的数量（人） 800\n'
         '报告期末在职员工的数量合计（人） 1,000\n当期领取薪酬员工总人数（人） 1,000\n'
         '专业构成\n专业构成类别 专业构成人数（人）\n销售人员 100\n研发人员 200\n')
    rows=annual_workforce_rows([page(raw)],'2025年')
    assert len(rows)==6 and all(r['kind']=='workforce' and r['unit']=='人' for r in rows)
    assert {r['value'] for r in rows if r['metric']=='报告期末在职员工的数量合计'}=={'1,000'}
    assert any(r['metric']=='研发人员（专业构成）' and r['value']=='200' for r in rows)
    assert all(r['previous_value']=='—' for r in rows)
    assert not any(r['kind']=='turnover' for r in rows)


def test_annual_workforce_rejects_missing_unit_missing_year_and_numeric_column_gluing():
    assert not annual_workforce_rows([page('报告期末在职员工的数量合计 100')],'2025年')
    assert not annual_workforce_rows([page('报告期末在职员工的数量合计（人） 100')],'报告年度未绑定')
    assert not annual_workforce_rows([page('报告期末在职员工的数量合计（人） 100 90')],'2025年')


def test_short_annual_employee_labels_and_rows_are_located_in_the_original():
    from report_agents.company_people import cite_annual_workforce_table
    from report_agents.company_risk_register import source_anchor
    name='青禾食品有限公司'
    raw=('七、报告期末母公司和主要子公司的员工情况\r\n'
         '母公司在职员工的数量 100\r\n主要子公司在职员工的数量 200\r\n在职员工的数量合计 300\r\n'
         '专业构成\r\n专业构成类别 专业构成人数\r\n运维服务人员 135\r\n实施运营人员 165\r\n合计 300\r\n'
         '教育程度\r\n专科人员 18\r\n')
    _,source=filing(name,'\n'+raw)
    source['title']=name+'2025年年度报告'
    source['source_metadata']['document_pages']=[page(raw)]
    evidence=source_anchor(source,{})['evidence_id']
    rows=annual_workforce_rows([page(raw)],'2025年')
    assert [row['value'] for row in rows]==['100','200','300','135','165','300']
    report=('根据2025年年度报告披露，人员结构如下。\n\n'
            '| 专业构成类别 | 人数 (人) |\n| --- | --- |\n'
            '| 运维服务人员 | 135 |\n| 实施运营人员 | 165 |\n| **合计** | **300** |\n\n'
            f'[{evidence}]\n')
    cited=cite_annual_workforce_table(report,name,[source])
    assert f'表格来源（员工专业构成）：2025年年度报告（PDF 第 155 页）。[{evidence}]' in cited
    assert cite_annual_workforce_table(cited,name,[source])==cited
    altered=report.replace('135','136').replace('165','164')
    assert cite_annual_workforce_table(altered,name,[source])==altered
    assert cite_annual_workforce_table(report,name,[])==report


def test_chapter_8_binds_training_scope_and_survey_to_matching_native_pages():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    name='青禾食品有限公司'
    training='公司设立三级培训培养体系。采取训战结合的方式。'
    survey='员工满意度调查得分为 77 分（100 分），共计 17,162 名员工参与满意度调查。'
    _,annual=filing(name,training)
    annual['title']=name+'2025年年度报告'
    annual['source_metadata']['document_pages']=[page(training,57)]
    _,esg=filing(name,survey,i=2)
    esg['title']=name+'2025年可持续发展报告'
    esg['source_metadata']['document_pages']=[page(f'2025\n{name}\n可持续发展报告',1),page(survey,21)]
    a,e=evidence_id(annual),evidence_id(esg)
    body=('## 8. 人员\n\n2025年，公司员工满意度调查得分为77分（满分100分），'
          '共计17,162名员工参与该调查。[E-FFFFFFFFFFFF]\n\n'
          '本次依据主要为2025年年度报告中的股份支付章节。'
          '报告未直接提供关于内部培训体系、导师制、轮岗机制等常规“人才培养”手段的具体描述。'
          f'[{a}][{e}]\n')
    fixed,archive=reading_projection(body,target=name,sources=[annual,esg])
    assert f'调查原件见2025年可持续发展报告 PDF 第 21 页。[{e}]' in fixed
    assert f'训战结合的培养方式（PDF 第 57 页）。[{a}]' in fixed
    assert '股份支付章节未列导师制、轮岗' in fixed
    assert len(archive[8])==1 and '已校正' in archive[8][0]
    assert reading_projection(fixed,target=name,sources=[annual,esg])==(fixed,{})
    without_match=body.replace('17,162','17,163').replace(a,'E-000000000001')
    assert reading_projection(without_match,target=name,sources=[annual,esg])==(without_match,{})


def test_employee_feedback_keeps_verified_survey_first_and_preserves_other_facts():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    name='青禾食品有限公司'
    quote='员工满意度调查得分为77分（100分），共计17,162名员工参与满意度调查。'
    _,esg=filing(name,quote)
    esg['title']=name+'2025年可持续发展报告'
    esg['source_metadata']['document_pages']=[page(f'2025\n{name}\n可持续发展报告',1),page(quote,21)]
    eid=evidence_id(esg)
    prior='制度有所披露，但本次已核对的资料中尚未见到普通员工的满意度调查、独立访谈记录。'
    survey='2025年，公司员工满意度调查得分为77分（满分100分），共计17,162名员工参与'
    raw=(f'## 5. 口碑\n\n### 员工评价\n\n{prior}\n\n{survey}满意度调查。[{eid}]\n\n'
         f'{survey}该调查；年内另举办17场校园活动。[{eid}]\n\n### 竞品评价\n\n原文。\n\n'
         f'## 13. 信息来源\n\n| {eid} | 8 | 原件 |\n')
    fixed,archive=reading_projection(raw,target=name,sources=[esg])
    assert '### 员工评价\n\n2025年，公司员工满意度调查' in fixed
    assert fixed.count('17,162')==1
    assert '尚未见到独立访谈记录' in fixed and '17场校园活动' in fixed
    assert f'PDF 第 21 页。[{eid}]' in fixed
    assert prior in archive[5][0]
    assert reading_projection(fixed,target=name,sources=[esg])==(fixed,{})
    wrong=raw.replace('17,162','17,163')
    assert reading_projection(wrong,target=name,sources=[esg])==(wrong,{})


def test_governance_recap_points_to_the_verified_workforce_survey():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    name='青禾食品有限公司'
    quote='员工满意度调查得分为77分（100分），共计17,162名员工参与满意度调查。'
    _,source=filing(name,quote)
    source['title']=name+'2025年可持续发展报告'
    source['source_metadata']['document_pages']=[page(f'2025\n{name}\n可持续发展报告',1),page(quote,21)]
    eid=evidence_id(source)
    recap='公司举办60场沟通活动；2025年员工满意度调查得分为77分（17,162人参与）。'
    long='公司定期开展员工满意度调查，2025年得分为77分（满分100分），共有17,162名员工参与 。'
    survey='2025年，公司员工满意度调查得分为77分（满分100分），共计17,162名员工参与该调查。'
    body=(f'## 7. 团队\n\n{recap}[{eid}]\n\n{long}77分的满意度得分提示仍存在改进空间。\n\n'
          f'## 8. 人员\n\n{survey}[{eid}]调查原件见2025年可持续发展报告 PDF 第 21 页。[{eid}]\n\n'
          f'## 13. 信息来源\n\n| {eid} | 7、8 | 原件 |\n')
    result,archive=reading_projection(body,target=name,sources=[source])
    assert result.count('17,162')==1 and result.count('见第8章')==2
    assert '60场沟通活动' in result and '暂无法判断满意度变化' in result
    assert '满意度仍有改进空间' not in result
    assert set(archive)=={7} and len(archive[7])==2
    assert reading_projection(result,target=name,sources=[source])==(result,{})
    other=body.replace('77分（17,162人参与）','77分（17,163人参与）')
    fixed,_=reading_projection(other,target=name,sources=[source])
    assert '77分（17,163人参与）' in fixed
    assert reading_projection(body,target=name,sources=[])==(body,{})
    old_pointer='公司定期开展员工满意度调查，结果见第8章。调查结果提示员工满意度仍有改进空间。'
    old_reader=body.replace(long+'77分的满意度得分提示仍存在改进空间。',old_pointer)
    assert '暂无法判断满意度变化' in reading_projection(old_reader,target=name,sources=[source])[0]


def test_reputation_reconciles_turnover_with_workforce_and_limits_survey_conclusion():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    quote = '员工满意度调查得分为77分（100分），共计17,162名员工参与满意度调查。'
    _, source = filing(target, quote)
    source['title'] = target+'2025年可持续发展报告'
    cover = page(f'2025\n{target}\n可持续发展报告\n报告时间范围：2025年1月1日至2025年12月31日。',1)
    survey_page = page(quote,21)
    metrics = page('指标名称 单位 2025 年\n员工流失率 % 18.50\n',38)
    cover['page'] = 2
    source['source_metadata']['document_pages'] = [page('证券代码 000000',1),cover,survey_page,metrics]
    eid = evidence_id(source)
    gap = '本次核对尚未见到第三方独立访谈记录或具体的员工离职率等量化评价指标。'
    raw = ('## 5. 口碑\n\n### 员工评价\n\n'
           f'2025年，公司员工满意度调查得分为77分（满分100分），共计17,162名员工参与该调查。'
           f'基于上述满意度得分及参与人数，可对员工对公司的整体评价进行初步研判。[{eid}]\n\n{gap}\n\n'
           '## 8. 人员\n\n### 核心岗位人员流失情况\n\n'
           f'公司2025年度可持续发展资料披露的整体员工流失率为18.50%（PDF 第 38 页）。[{eid}]\n\n'
           f'## 13. 信息来源\n\n| {eid} | 5、8 | 原件 |\n')
    report, archive = reading_projection(raw,target=target,sources=[source])
    assert f'尚未见到第三方独立访谈记录。公司已披露2025年整体员工流失率，具体口径见第8章。[{eid}]' in report
    assert report.count('18.50%') == 1 and gap in archive[5][0]
    assert '该得分反映参与调查员工的反馈' in report and '可对员工对公司的整体评价进行初步研判' not in report
    assert reading_projection(report,target=target,sources=[source]) == (report,{})
    source['source_metadata']['document_pages'] = [page('证券代码 000000',1),cover,survey_page]
    assert gap in reading_projection(raw,target=target,sources=[source])[0]


def test_training_scorecard_preserves_scope_and_adds_only_matching_original_amount():
    from report_agents.company_people import HEADINGS
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    name='青禾食品有限公司'
    raw=('指标名称 单位 2025 年\n员工培训次数 次 324\n员工培训支出金额 万元 223\n'
         '员工培训覆盖率 % 99.90\n员工培训覆盖人数 人 20,151\n员工人均培训时长 小时 15.80')
    _,source=filing(name,raw)
    source['title']=name+'2025年可持续发展报告'
    source['source_metadata']['document_pages']=[page(raw,39)]
    eid=evidence_id(source)
    report=(f'## 8. 人员\n\n### {HEADINGS[2]}\n\n'
            '同期ESG报告披露，2025年共开展员工培训324次，覆盖20,151人，覆盖率99.90%，人均培训15.80小时；'
            '以上为ESG报告的年度培训指标，前述BIP考试参加人数为单项学习数据。'
            f'现有材料未列各层级晋升率。[{eid}]\n\n### {HEADINGS[3]}\n\n流失率仍待核对。\n')
    fixed,archive=reading_projection(report,target=name,sources=[source])
    assert '员工培训支出金额 | 223万元' in fixed
    assert '员工培训覆盖人数 | 20,151人' in fixed and 'PDF 第 39 页' in fixed
    assert '现有材料未列各层级晋升率' in fixed and '流失率仍待核对' in fixed
    assert '同期ESG报告披露' in archive[8][0]
    assert reading_projection(fixed,target=name,sources=[source])==(fixed,{})
    different=report.replace('324次','325次')
    assert reading_projection(different,target=name,sources=[source])==(different,{})


def test_constructed_training_system_is_attributed_practice_not_effect_proof():
    rows=policy_rows([page('青禾食品有限公司构建覆盖全体员工的培训体系，提供不同的技能提升与领导力发展课程。')],'2025年','青禾食品有限公司')
    assert rows and rows[0]['kind']=='practice' and '公司制度/实践自述' in rows[0]['mode']


def test_employee_benefit_accounting_policy_is_not_cultural_practice():
    raw='本集团在职工提供服务的会计期间，将实际发生的短期薪酬确认为负债，并计入当期损益或相关资产成本。'
    assert policy_rows([page(raw)],'2025年','青禾食品有限公司')==[]


def sample(name='青禾食品有限公司',*,i=1):
    raw='指标 单位 2024年 2025年\n员工总人数 人 1000 900\n员工流失率\n68\n% 2.53 2.89\n员工培训次数 次 5000 9000\n员工ESG相关培训覆盖人次 人次 2000 33000\n68 员工流失率=(年度主动离职人数+年度被动离职人数)/(年度主动离职人数+年度被动离职人数+年末在职人数)/12；按各类别划分的员工流失率=该类别年度主动离职人数/(该类别年度主动离职人数+该类别年度被动离职人数+该类别年末在职人数)/12'
    c,s=filing(name,'\n'+raw,i=i);s['source_metadata']['document_pages']=[page(raw)]
    return c,s


def package(name,*pairs,**kw):return build_people_package({'facts':[x[0] for x in pairs]},name,[x[1] for x in pairs],**kw)


@pytest.mark.parametrize('name',['星河精密股份有限公司','青禾食品有限公司','Northstar Robotics Limited'])
def test_company_independent_people_metrics_keep_formula_and_units(name):
    p=package(name,sample(name));t=render_people(p)
    assert '2.89%' in t and '/12' in t and '9,000' not in t and '9000次' in t and '33000人次' in t
    assert '比亚迪' not in t and people_errors(t,p)==[]
    from company_chapters import chapter
    assert [line[4:] for line in t.splitlines() if line.startswith('### ')]==chapter(8)['sections']
    assert len(chapter(8)['sections'])==4


def test_reversed_and_three_year_headers_choose_latest_two_cells():
    r=table_metrics(page('指标 单位 2025年 2024年 2023年\n员工流失率 % 10.62 8.66 6.23'))[0]
    assert (r['value'],r['previous_value'],r['period'])==('10.62','8.66','2025年')


def test_separate_tables_on_same_page_do_not_share_first_header_years():
    rows=table_metrics(page('指标 单位 2023年 2024年\n员工总数 人 100 200\n指标 单位 2024年 2025年\n员工培训次数 次 500 600'))
    assert [(r['period'],r['value']) for r in rows]==[('2024年','200'),('2025年','600')]


def test_wrapped_internal_superscript_not_inserted_into_metric_or_value():
    r=table_metrics(page('指标 单位 2024年 2025年\n绩效管理制度\n75\n的员工覆盖率 % 100 100'))
    assert len(r)==1 and r[0]['metric']=='绩效管理制度的员工覆盖率' and r[0]['value']=='100'


def test_missing_prior_value_not_zero_and_money_scale_preserved():
    r=table_metrics(page('指标 单位 2023年 2024年\n员工培训总支出\n1\n万元人民币 / 291.76'))[0]
    assert r['previous_value']=='/' and r['unit']=='万元人民币' and r['value']=='291.76'


@pytest.mark.parametrize('raw',['员工流失率 % 2.53 2.89','指标 单位 2024年 2025年\n员工总数 人 100900','指标 单位 2024年 2025年\n员工总数 人 100 /'])
def test_no_header_no_cell_boundaries_or_missing_latest_not_guessed(raw):
    assert not table_metrics(page(raw))


def test_turnover_definition_not_converted_to_standard_annual_rate():
    c,s=sample();p=package('青禾食品有限公司',(c,s));t=render_people(p)
    assert '年度主动离职人数+年度被动离职人数' in t and '不机械换算为年度离职率' in t
    assert '34.68%' not in t and '裁员100人' not in t and '高流失风险' in t


def test_different_formula_stays_original_and_no_same_denominator_assumption():
    text='注 1：【计算公式】各类别员工流失率 = 年内该类别员工流失人数 / 年末该类别员工总数 *100%。'
    assert formula_notes(page(text))==[text]


def test_table_average_training_share_not_relabelled_as_skill_coverage():
    raw='指标 单位 2024年 2025年\n受训员工占比 % 100 100\n74 按各类别划分的受训员工占比=该类别受培训员工人数/受训员工总人数'
    notes=formula_notes(page(raw));assert len(notes)==1 and '受训员工总人数' in notes[0]


def test_wrong_issuer_and_generated_search_abstract_not_people_evidence():
    c,s=sample('青禾食品包装有限公司');s['title']=c['source_title']='青禾食品有限公司年报'
    assert not package('青禾食品有限公司',(c,s))['facts']
    c,s=sample();s['source_metadata']['content_kind']='search_snippet'
    assert not package('青禾食品有限公司',(c,s))['facts']


def test_scope_note_management_population_not_statutory_top_officers():
    text='60 指公司管理架构下口径，不适用《中华人民共和国公司法》或本公司《公司章程》中的相关定义'
    assert source_notes([page(text)])[0]['text']==text


def test_budget_does_not_truncate_metric_into_another_value():
    p=package('青禾食品有限公司',sample(),limit=5100)
    assert len(json.dumps(p['facts'],ensure_ascii=False))<=100 and people_errors(render_people(p),p)


def test_multi_stakeholder_target_table_not_flattened_into_employee_execution():
    raw='政府股东客户员工供应商关注领域 • 文化 • 薪酬 • 员工发展培训 • 产业合作 • 推动行业发展，公司建立绩效管理体系，到2030年覆盖100%员工。'
    assert not policy_rows([page(raw)],'2025年','青禾食品有限公司')


def test_employee_development_paragraph_prioritised_and_plan_label_kept():
    raw='人才培养与发展我们建立多层次人才培养体系，针对性开展管理与技术人才专项培训，并完善员工职业发展过渡计划。'
    r=policy_rows([page(raw)],'2025年','青禾食品有限公司')[0]
    assert r['selection_priority']>=1 and r['fact'].startswith('我们建立')


def test_formula_on_next_page_stays_with_turnover_not_headcount():
    c,s=sample();s['source_metadata']['document_pages']=[page('指标 单位 2024年 2025年\n员工总数 人 100 90\n员工流失率 % 2.53 2.89'),page('68 员工流失率=年度离职人数/年末人数/12',156)]
    b=package('青禾食品有限公司',(c,s));r={x['kind']:x for x in b['facts']}
    assert r['turnover']['definitions'][0]['page']==156 and r['workforce']['definitions']==[]


def test_same_value_different_formulas_not_merged_or_silently_ranked():
    a=sample(i=1);b=sample(i=2);b[1]['source_metadata']['document_pages'][0]['text']=b[1]['source_metadata']['document_pages'][0]['text'].replace('/12','*100%')
    p=package('青禾食品有限公司',a,b);t=render_people(p)
    assert len([r for r in p['facts'] if r['kind']=='turnover'])==2
    assert p['diagnostic']['filters']['same_name_differences']==1 and '公式差异待核' in t and '/12' in t and '*100%' in t


def test_newer_metric_keeps_own_comparison_not_duplicate_old_year_row():
    a=sample(i=1);b=sample(i=2)
    s=b[1];s['source_metadata']['document_pages'][0]['text']=s['source_metadata']['document_pages'][0]['text'].replace('2024年 2025年','2023年 2024年')
    p=package('青禾食品有限公司',a,b)
    assert {r['period'] for r in p['facts']}=={'2025年'}


def test_plan_and_goal_narrative_not_called_achieved_effect():
    raw='我们计划建立员工人才培养体系，未来将设立专业导师团队，通过长期培训支持员工能力发展，但具体完成数量尚待后续统计。'
    r=policy_rows([page(raw)],'2025年','青禾食品有限公司')[0]
    assert '非完成或效果证明' in r['mode']


def test_ambiguous_and_explicitly_rejected_cards_not_recovered():
    for changes in [{'eligible_for_report':False},{'entity_match':'ambiguous'},{'source_entity_validation':'rejected'}]:
        c,s=sample();c.update(changes)
        assert not package('青禾食品有限公司',(c,s))['facts']


def test_missing_scan_or_document_pages_are_explicit():
    c,s=sample();s['source_metadata']['document_extraction']={'omitted_pages':10,'needs_ocr_pages':[1]}
    t=render_people(package('青禾食品有限公司',(c,s)))
    assert '尚未提取全文' in t and '尚未执行OCR' in t and '不等于未披露' in t


def test_recovered_people_index_uses_actual_metric_not_generated_abstract():
    from research_workflow import ResearchWorkflow
    c,s=sample();c['evidence_scope']='industry_context';c['fact']='员工流失率34.68%。'
    b=package('青禾食品有限公司',(c,s));p=SimpleNamespace(target_type='company',target_name='青禾食品有限公司',company_people_package=b)
    t=render_people(b)+'\n\n## 13. 信息来源\n\n## 14. 后续研究建议\n待核验。'
    result=ResearchWorkflow.__new__(ResearchWorkflow)._append_company_claim_evidence_index(p,t,[c],total_traceable_sources=1,eligible_company_sources=0)
    index=result.split('## 13.')[1]
    assert '第八章原文核对' in index and '第 8 章' in index and '34.68' not in index


def test_source_note_only_citation_has_traceable_index_not_key_error():
    from research_workflow import ResearchWorkflow
    c,s=sample();s['source_metadata']['document_pages']=[page('60 指公司管理架构下口径，不适用《中华人民共和国公司法》或本公司《公司章程》中的相关定义')]
    b=package('青禾食品有限公司',(c,s));p=SimpleNamespace(target_type='company',target_name='青禾食品有限公司',company_people_package=b)
    result=ResearchWorkflow.__new__(ResearchWorkflow)._append_company_claim_evidence_index(p,render_people(b)+'\n\n## 13. 信息来源\n\n## 14. 后续研究建议\n待核验。',[c],total_traceable_sources=1,eligible_company_sources=0)
    assert '第八章原文核对' in result and '管理架构' in result


def test_checked_people_chapter_cannot_be_overwritten_or_pad_unused_eids(monkeypatch):
    from report_agents.company_report_agent import CompanyReportAgent
    c,s=sample();p=SimpleNamespace(target_name='青禾食品有限公司',title='青禾',target_type='company',industry='食品',description='',sources=[s]);a=CompanyReportAgent()
    monkeypatch.setattr(a,'_write_section',lambda *x,**kw:'');monkeypatch.setattr(a,'_write_summary',lambda *x,**kw:'## 1. 摘要\n摘要。');monkeypatch.setenv('COMPANY_REPORT_EDITOR_ENABLED','true')
    monkeypatch.setattr(a,'_edit_batched',lambda *x,**kw:'\n'.join(f'## {i}. 标题\n'+('员工年度离职率34.68%，信息缺口证明高风险。[E-FFFFFFFFFFFF]' if i==8 else '待核验。') for i in range(1,15)))
    t=a.generate(p,json.dumps({'facts':[c]}),'{}',lambda *x:'',lambda s,n:s[:n],lambda *x,**kw:None)
    chapter=t.split('## 8.')[1].split('## 9.')[0]
    assert '2.89%' in chapter and '/12' in chapter and '34.68' not in chapter and 'FFFFFFFFFFFF' not in chapter and '本章引用证据' not in chapter


def test_empty_people_chapter_keeps_specific_unknowns_after_evidence_marker_pass():
    from report_agents.company_report_agent import CompanyReportAgent
    p=build_people_package({'facts':[]},'青禾食品有限公司',[])
    t=CompanyReportAgent._ensure_section_evidence_markers(render_people(p),{8:[]})
    assert '流失率' in t and '高风险或无人员流失' in t and people_errors(t,p)


def test_issuer_pdf_can_identify_its_owner_without_prior_exchange_website_field():
    c,s=sample();c['source_url']=s['url']='https://issuer.example/report.pdf'
    s['content']='青禾食品有限公司\n2025年度可持续发展报告\n本报告是青禾食品有限公司的可持续发展报告。\n'+s['content']
    s['source_metadata']['document_extraction']={'method':'embedded_pdf_text'}
    assert package('青禾食品有限公司',(c,s))['facts']
    s['content']=s['content'].replace('青禾食品有限公司\n','青禾食品包装有限公司\n',1)
    # The second, retained original issuer heading is removed too: a title
    # or a parent's mention in the description must not replace the cover.
    s['content']=s['content'].replace('青禾食品有限公司2025年年度报告。','青禾食品包装有限公司2025年年度报告。')
    assert not package('青禾食品有限公司',(c,s))['facts']


def test_company_sustainability_target_system_not_employee_incentive_evidence():
    raw='报告期内，我们围绕六大核心维度制定量化目标，同步搭建绩效指标管理体系，将目标拆解至各业务单元，通过跟踪确保可持续发展战略得到落实。'
    assert not policy_rows([page(raw)],'2025年','青禾食品有限公司')


def test_statistical_senior_management_turnover_not_legal_officer_roster():
    c,s=sample();s['source_metadata']['document_pages'][0]['text']+='\n高级管理层流失率 % 0.23 0.57\n60 指公司管理架构下口径，不适用《中华人民共和国公司法》中的相关定义'
    p=package('青禾食品有限公司',(c,s));r=next(x for x in p['facts'] if x.get('metric')=='高级管理层流失率')
    assert '不等同第七章法定高管名单' in r['population_note'] and '0.57%' in render_people(p)


def test_repeated_general_training_statements_do_not_crowd_out_specific_programmes():
    c,s=sample();texts=['我们建立多层次人才培养体系，为不同层级的人才提供持续的培养机会，明确发展方向。']*5+['我们建立博士后培养体系，与高校联合培养专业研究人才，设置科研导师并提供项目实践机会。','我们组织新员工入职培训，针对应届生提供导师带教，帮助员工熟悉各岗位的业务要求。']
    s['source_metadata']['document_pages'] += [page(t,160+i) for i,t in enumerate(texts)]
    b=package('青禾食品有限公司',(c,s));t=render_people(b)
    assert '博士后培养体系' in t and '新员工入职培训' in t


def test_environmental_performance_training_not_salary_or_employee_incentive():
    r=policy_rows([page('我们每年积极开展专项培训，强化全员参与的环境管理水平与环境绩效表现，进一步完善节能工作要求。')],'2025年','青禾食品有限公司')
    assert not any(x['aspect']=='团队激励与人才结构现状' for x in r)


def test_same_named_course_rephrasing_not_repeated_as_two_culture_practices():
    c,s=sample();s['source_metadata']['document_pages'] += [page('我们在新员工入职培训中增加《员工沟通训练》课程，涵盖反歧视和反骚扰等平等包容相关内容。',100),page('我们已在新员工的入职培训中增加《员工沟通训练》课程，进一步涵盖反歧视和反骚扰等核心内容。',101)]
    p=package('青禾食品有限公司',(c,s))
    assert len([r for r in p['facts'] if r['kind']=='practice' and '《员工沟通训练》' in r['fact']])==1


def test_training_coverage_counts_need_original_and_are_not_added():
    from report_agents.company_people import note_leadership_training_overlap
    from report_agents.company_source_review import evidence_id

    target='青禾食品有限公司'
    original=('公司支持覆盖中高层、基层500余位人员实现领导力提升。'
              '面向中高层干部开设领导力工作坊和领导力课程，覆盖干部500+人。'
              '“启航计划”赋能197位新任基层干部。')
    _, source=filing(target,target+'\n可持续发展报告\n'+original)
    source['source_metadata']['document_pages']=[page(target+'\n可持续发展报告',1),page(original,21)]
    eid=evidence_id(source)
    section=('## 8. 人员\n\n| 培养/储备项目 | 对象/范围 | 关键数据/成果 | 状态 |\n'
             '| --- | --- | --- | --- |\n| 领导力工作坊/课程 | 中高层干部 | 覆盖500+人 | - |\n'
             '| “启航计划” | 新任一线干部 | 赋能197位基层干部 | - |\n\n'+f'[{eid}]')
    updated=note_leadership_training_overlap(section,target,[source],{eid})
    assert '两处披露未说明人数是否重叠' in updated and 'PDF 第 21 页' in updated
    assert '697' not in updated and section.split('\n\n')[1] in updated
    assert note_leadership_training_overlap(updated,target,[source],{eid})==updated
    assert note_leadership_training_overlap(section,target,[source],set())==section



def test_historical_employee_count_uses_annual_table_and_consecutive_pages():
    from report_agents.company_people import supplement_historical_workforce
    from report_agents.company_source_review import evidence_id

    target = '海岳科技股份有限公司'
    cover = target + '2021 年年度报告'
    table = ('报告期末母公司和主要子公司的员工情况\n'
             '| 母公司在职员工的数量 | 10,187 |\n| 主要子公司在职员工的数量 | 10,811 |\n'
             '| 在职员工的数量合计 | 20,998 |')
    raw = f'1 / 49\n{cover}\n2 / 49\n目录\n48 / 49\n{table}\n49 / 49\n教育程度'
    source = {'url': 'https://static.cninfo.com.cn/finalpage/2022-03-26/example.pdf', 'title': cover,
              'content': raw, 'source_metadata': {'identity_status': 'accepted'}}
    sid = evidence_id(source)
    draft = '在整体人员规模方面，2022年末至2024年末，发行人人员数量分别为25,383人、24,949人和21,283人。'
    result = supplement_historical_workforce(draft, target, [source], {sid})
    assert f'2021年末母公司及主要子公司在职员工合计20,998人（2021年年报第 48 页）。[{sid}]' in result
    assert result.endswith(draft)
    assert supplement_historical_workforce(result, target, [source], {sid}) == result
    for altered in (raw.replace('48 / 49', '47 / 49'), raw.replace('20,998', '20,999'),
                    raw.replace('2021 年年度报告', '2020 年年度报告')):
        assert supplement_historical_workforce(draft, target, [{**source, 'content': altered}], {sid}) == draft


def test_training_range_uses_both_originals_without_calculating_growth():
    from report_agents.company_people import distinguish_annual_training_amounts
    from report_agents.company_source_review import evidence_id

    target = '海岳科技股份有限公司'
    _, annual = filing(target, '')
    annual['url'] = 'https://static.cninfo.com.cn/finalpage/2025-04-25/annual.pdf'
    annual['title'] = target + '2024年年度报告'
    annual['content'] = annual['title'] + '投入数千万用于员工的培训与培养。'
    annual['source_metadata']['document_pages'] = [
        page(annual['title'], 1), page('投入数千万用于员工的培训与培养。', 49)]
    _, esg = filing(target, '')
    esg['url'] = 'https://static.cninfo.com.cn/finalpage/2026-04-24/esg.pdf'
    esg['title'] = target + '2025年可持续发展报告'
    esg['content'] = esg['title'] + '指标名称 单位 2025年\n员工培训支出金额 万元 223'
    esg['source_metadata']['document_pages'] = [
        page(esg['title'], 1), page('指标名称 单位 2025年\n员工培训支出金额 万元 223', 39)]
    a, e = map(evidence_id, (annual, esg))
    report = ('**2025年培训概况**\n\n| 培训指标 | 原表数据 |\n| --- | --- |\n'
              f'| 员工培训支出金额 | 223万元 |\n\n来源：公司可持续发展报告，PDF 第 39 页。[{e}]')
    result = distinguish_annual_training_amounts(report, target, [annual, esg], {a, e})
    assert f'PDF 第 49 页）。[{a}]' in result
    assert '两份报告未说明培训费用项目是否一致，金额暂不作同比。' in result
    assert result.startswith(report)
    assert distinguish_annual_training_amounts(result, target, [annual, esg], {a, e}) == result
    assert distinguish_annual_training_amounts(report, target, [annual], {a, e}) == report
    changed = report.replace('223万元', '2230万元')
    assert distinguish_annual_training_amounts(changed, target, [annual, esg], {a, e}) == changed
