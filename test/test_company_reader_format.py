from zipfile import ZipFile
from io import BytesIO

from docx_exporter import markdown_to_docx_bytes
from report_agents.company_reader_format import excerpt_appendix, reading_projection


def test_reader_relocates_exact_excerpt_but_keeps_claim_graph_image_and_index():
    quote='据原文披露：「子公司\n当期营业收入10万元」\n\n[E-ABCDEF123456]'
    graph='\x60\x60\x60mermaid\ngraph TD\nA[甲公司] --> B[乙公司]\n\x60\x60\x60'
    source=('## 2. 股东\n\n公司营业收入10万元。[E-ABCDEF123456]\n\n'+quote+'\n\n'
            +graph+'\n\n![股权图](chart.svg)\n\n## 13. 信息来源\n\n[E-ABCDEF123456]\n')
    report,archive=reading_projection(source)
    assert archive=={2:[quote,graph]}
    assert '公司营业收入10万元。[E-ABCDEF123456]' in report
    assert '![股权图](chart.svg)' in report
    assert '## 13. 信息来源' in report
    assert 'graph TD' not in report and '据原文披露' not in report
    assert quote in excerpt_appendix(archive)
    assert reading_projection(report)==(report,{})


def test_resumed_excerpt_appendix_uses_one_destination_with_all_records():
    from html import escape
    from bs4 import BeautifulSoup
    from report_agents.company_reader_format import merge_chapter_excerpts

    old = '据原文披露：「归母净利润 < 上年。」[E-ABCDEF123456]'
    revised = '待定位的摘录：[E-123456ABCDEF]'
    other = '<nav><a href="#evidence-9">第9章材料</a></nav><section id="evidence-9">既有附表</section>'
    initial = excerpt_appendix({7: [old]}).replace('</html>',other+'</html>')
    result = excerpt_appendix({7: [revised], 9: ['后补的案件说明']},initial)
    document = BeautifulSoup(result,'html.parser')
    chapter, = document.select('#excerpts-7')
    assert [node.get_text() for node in chapter.select('pre')]==[old,revised]
    assert escape(old) in result and other in result
    assert len(document.select('a[href="#excerpts-7"]'))==1
    assert len(document.select('a[href="#excerpts-9"]'))==1
    assert len(document.select('#excerpts-9'))==1
    assert merge_chapter_excerpts(result)==result


def test_bond_supplement_keeps_quarter_and_only_replaces_proven_annual_overlap():
    from report_agents.company_editorial import compact
    from report_agents.company_reader_format import replayed_bond_operating_tables

    source='[E-ABCDEF123456]'
    report=(
        '## 6. 经营\n\n'
        '| 核验维度 | 具体指标/事项 | 2024年度/年末数值或状态 | 2023年度/年末数值或状态 | '
        '2022年度/年末数值或状态 | 会计期间与口径说明 | 数据来源 |\n'
        '|---|---|---|---|---|---|---|\n'
        f'| 收入 | 营业收入 | 100 | 90 | 80 | 发行人合并报表；人民币，万元 | {source} |\n'
        '| 现金流 | 经营活动现金流 | 净额: -3<br>流入: 98<br>流出: 101 | 净额: 5<br>流入: 92<br>流出: 87 | '
        f'净额: 4<br>流入: 90<br>流出: 86 | 发行人合并报表；人民币，万元 | {source} |\n\n'
        '| 核验维度 | 具体指标/事项 | 2025年1-3月 | 2024年度 | 2023年度 | 2022年度 | 口径与备注 |\n'
        '|---|---|---|---|---|---|---|\n'
        '| 币种 | 货币单位 | 人民币万元 | 人民币万元 | 人民币万元 | 人民币万元 | 见原件 |\n'
        '| 范围 | 报表类型 | 合并财务报表 | 合并财务报表 | 合并财务报表 | 合并财务报表 | 范围未变 |\n'
        '| 收入 | 营业总收入 | 20 | 100 | 90 | 80 | 利润表 |\n'
        '| 现金流 | 经营活动产生的现金流量净额 | -8 | -3 | 5 | 4 | 现金流量表 |\n'
        '| 投入 | 研发费用 | 9 | 11 | 10 | 8 | 保留历年投入 |\n\n'
        f'募集说明书。{source}\n'
    )
    rendered,archive=reading_projection(report)
    old,=archive[6]
    assert '| 营业总收入 | 20 | 见上表 | 见上表 | 见上表 | 利润表 |' in rendered
    assert '| 经营活动产生的现金流量净额 | -8 | 见上表 | 见上表 | 见上表 | 现金流量表 |' in rendered
    assert '| 研发费用 | 9 | 11 | 10 | 8 | 保留历年投入 |' in rendered
    assert replayed_bond_operating_tables(rendered,archive[6])=={compact(old)}
    assert not replayed_bond_operating_tables(rendered.replace('| 20 |','| 21 |'),archive[6])
    assert reading_projection(rendered)==(rendered,{})
    conflicting=report.replace('| 20 | 100 |','| 20 | 101 |')
    assert reading_projection(conflicting)==(conflicting,{})
    standalone=report.replace('发行人合并报表','发行人单体报表')
    assert reading_projection(standalone)==(standalone,{})


def test_grant_cancellation_keeps_approval_and_execution_separate_across_chapters():
    from types import SimpleNamespace

    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_source_review import evidence_id

    target='青禾科技股份有限公司'
    planned='公司原股权激励对象赵某等28人发生了计划中规定的激励对象发生变动或业绩考核不达标的情形，公司于2024年3月28日召开董事会，审议通过回购注销限制性股票共计153,000股。'
    done='公司于2024年9月25日合计注销了153,000股限制性股票。'
    pages=[{'page':1,'text':target+'\n2024年年度报告'},{'page':50,'text':planned},{'page':71,'text':done}]
    filing={'title':target+'2024年年度报告','url':'https://static.cninfo.com.cn/sample.pdf',
            'content':'\n'.join(page['text'] for page in pages),'source_metadata':{'document_pages':pages}}
    sid=evidence_id(filing)
    governance=('鉴于28名激励对象发生变动或业绩考核不达标，公司于2024年3月28日及9月25日分别决定回购注销'
                '限制性股票共计153,000股。报告期内，公司已实际完成上述限制性股票的回购注销。')
    people=('涉及28人。公司于2024年3月28日审议通过回购注销限制性股票共计153,000股；'
            '并于2024年9月25日再次确认鉴于上述人员不具备解锁条件，决定回购注销相应限制性股票。'
            '原文未列实际离职人数。\n另按离职台账核对。')
    report=f'## 4. 治理\n\n{governance}\n\n## 8. 人员\n\n{people}\n\n## 13. 来源\n\n| {sid} | 4、8 | 年报 |\n'
    rendered,archive=reading_projection(report,target=target,sources=[filing])
    assert rendered.count(f'2024年9月25日完成该批限制性股票注销（年报 PDF 第 71 页）。[{sid}]')==2
    assert archive=={4:[governance],8:[people]} and '原文未列实际离职人数。' in rendered
    assert reading_projection(rendered,target=target,sources=[filing])==(rendered,{})
    mismatched=[*pages[:-1],{**pages[-1],'text':done.replace('153,000','154,000')}]
    rejected={**filing,'content':'\n'.join(p['text'] for p in mismatched),'source_metadata':{'document_pages':mismatched}}
    assert reading_projection(report,target=target,sources=[rejected])==(report,{})
    project=SimpleNamespace(target_name=target,sources=[filing],company_reader_excerpts=archive,
        company_chapter_appendix_html=excerpt_appendix(archive),
        company_editorial_package={'findings':[{'chapter':8,'finding_id':'F-grant-timing',
            'text':people,'information_ids':[]}]})
    assert not any('F-grant-timing' in error for error in assess_delivery(project,rendered)['errors'])
    tampered=rendered.replace('2024年9月25日完成','2024年9月26日完成')
    assert any('F-grant-timing' in error for error in assess_delivery(project,tampered)['errors'])


def test_reader_recovers_a_missing_verbatim_excerpt_only_from_the_indexed_original():
    from types import SimpleNamespace

    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_source_review import evidence_id

    literal='公司确认本期共召开董事会会议八次。'
    filing={'url':'https://static.cninfo.com.cn/sample.pdf','title':'样本年报','content':literal,
            'source_metadata':{'document_pages':[{'page':2,'text':literal}]}}
    sid=evidence_id(filing)
    finding={'chapter':4,'finding_id':'F-board','text':f'据原文披露：「{literal}」',
             'evidence_ids':[sid],'information_ids':[]}
    report=f'## 4. 组织治理\n\n报告期内共召开八次董事会。[{sid}]\n\n## 13. 信息来源\n\n| {sid} | 4 | 年报 |\n'
    rendered,archive=reading_projection(report,sources=[filing],findings=[finding,finding])
    assert archive=={4:[finding['text']+f' [{sid}]']}
    assert literal not in rendered
    project=SimpleNamespace(target_name='示例公司',company_reader_excerpts=archive,
                            company_chapter_appendix_html=excerpt_appendix(archive),
                            company_editorial_package={'findings':[finding]})
    assert not any('F-board' in error for error in assess_delivery(project,rendered)['errors'])
    stale={**filing,'source_metadata':{'document_pages':[{'page':2,'text':literal.replace('八','九')}]}}
    summary={**filing,'source_metadata':{'content_kind':'summary'},'content':literal}
    for source in (stale,summary):
        assert reading_projection(report,sources=[source],findings=[finding])==(report,{})
    assert reading_projection(report.replace(f'| {sid} |','| 空 |'),sources=[filing],findings=[finding])[1]=={}


def test_reader_combines_same_company_registry_rows_and_keeps_distinct_values():
    from report_agents.company_reader_format import replayed_registration_tables

    target='示例科技股份有限公司'
    sid='E-ABCDEF123456'
    tables=[]
    for heading,capital,date in [('来源说明','100万元','1998-03-07'),('来源依据','120万元','1998年3月7日')]:
        tables.append(f'| 项目 | 内容/数值 | {heading} |\n| --- | --- | --- |\n'
                      f'| 企业全称 | {target} | 登记记录 |\n| 统一社会信用代码 | 91110000600001760P | 登记记录 |\n'
                      f'| 成立时间 | {date} | 登记记录 |\n| 注册资本 | {capital} | 登记记录 |\n\n[{sid}]')
    section='## 2. 工商\n\n### 主体工商信息表\n\n'+'\n\n'.join(tables)
    index=f'\n\n## 13. 信息来源\n\n| {sid} | 2 | 登记记录 |\n'
    report,archive=reading_projection(section+index,target=target)
    assert report.count('| 成立日期 |')==1
    assert '| 注册资本 | 100万元 |' in report and '| 注册资本 | 120万元 |' in report
    assert len(replayed_registration_tables(report,archive[2],target,{sid}))==2
    assert not replayed_registration_tables(report.replace('120万元','130万元'),archive[2],target,{sid})
    assert not replayed_registration_tables(report,archive[2][1:],target,{sid})
    conflicting=section.replace('91110000600001760P','91110000600001761P',1)
    assert reading_projection(conflicting+index,target=target)==(conflicting+index,{})


def test_registry_display_separates_legal_form_and_merges_only_equal_capital_values():
    target='示例科技股份有限公司'
    sid='E-ABCDEF123456'
    old=('\n| 字段 | 登记记录 | 来源 |\n| --- | --- | --- |\n'
         f'| 企业全称 | {target} | [{sid}] |\n'
         f'| 登记状态 | 存续（在营、开业、在册） | [{sid}] |\n'
         f'| 登记状态 | 存续（基于有效披露推断） | [{sid}] |\n'
         f'| 登记状态 | 其他股份有限公司（上市） | [{sid}] |\n'
         '| 企业类型 | 其他股份有限公司(上市) | I-1234567890ABCDEF |\n'
         f'| 注册资本 | 120万元 | [{sid}] |\n'
         f'| 注册资本 | 100万元（历史公告） | [{sid}] |\n'
         f'| 实缴资本 | 120万元 | [{sid}] |\n'
         '| 实缴资本 | 120 万元（源自募集说明书） | I-1234567890ABCDEF |')
    text='## 2. 工商\n\n### 主体工商信息表\n'+old+f'\n\n## 13. 信息来源\n\n| {sid} | 2 | 登记记录 |\n'
    report,archive=reading_projection(text,target=target)
    assert archive=={2:[old.strip()]}
    assert report.count('| 登记状态 |')==1
    assert report.count('| 企业类型 |')==1 and 'I-1234567890ABCDEF' in report
    assert report.count('| 实缴资本 |')==1
    assert '| 注册资本 | 100万元（历史公告） |' in report and '| 注册资本 | 120万元 |' in report
    assert reading_projection(report,target=target)==(report,{})
    conflicting=text.replace('| 登记状态 | 存续（在营、开业、在册） |', '| 登记状态 | 吊销 |')
    assert '存续（基于有效披露推断）' in reading_projection(conflicting,target=target)[0]


def test_people_practices_merge_only_when_cited_prior_text_covers_every_clause():
    from types import SimpleNamespace

    from company_chapters import chapter
    from report_agents.company_delivery_contract import assess_delivery

    target='样本科技股份有限公司'
    heading='## 8. 人员\n\n### '+chapter(8)['sections'][0]+'\n\n'
    prior=('据年报披露，2025年公司举办了两期“现场交流”活动，累计参与1,100人次，'
           '回应员工关切。同年，公司在各业务单元组织了60场座谈。')
    primary='[E-ABCDEF123456][E-ABCDEF123457]'
    original=(f'{target}在2025年通过高层对话沟通。具体实践包括：举办两期“现场交流”活动，'
              '累计参与1,100人次；同时，在各业务单元组织60场座谈。\n\n'
              '此外，董事会审议通过新的考核制度。')
    other_citation='[E-ABCDEF123458]'
    other_chapter='\n\n## 13. 信息来源\n\n> 来源说明\n\n见[章节证据附件](evidence-annex.html)。\n'
    findings=[{'chapter':8,'finding_id':'F-practices','text':original,'information_ids':[]}]
    report=heading+prior+'\n\n'+primary+'\n\n'+original+'\n\n'+other_citation+other_chapter
    rendered,archive=reading_projection(report,target=target,findings=findings)
    assert archive=={8:[original+'\n\n'+other_citation]}
    assert rendered.count('累计参与1,100人次')==rendered.count('60场座谈')==1
    assert prior in rendered and '董事会审议通过新的考核制度。' in rendered
    assert other_citation in rendered and primary in rendered
    assert rendered.endswith(other_chapter)
    assert reading_projection(rendered,target=target,findings=findings)==(rendered,{})
    project=SimpleNamespace(target_name=target,company_reader_excerpts=archive,
                            company_chapter_appendix_html=excerpt_appendix(archive),
                            company_editorial_package={'findings':findings})
    assert not any('F-practices' in error for error in assess_delivery(project,rendered)['errors'])
    assert any('F-practices' in error for error in assess_delivery(project,rendered.replace('60场','61场'))['errors'])
    assert any('F-practices' in error for error in assess_delivery(project,rendered.replace('董事会审议通过新的考核制度。',''))['errors'])
    for mismatch in (prior.replace('60场','61场'),prior.replace('2025年','2024年'),
                     prior.replace('同年','另据2024年披露'),prior.replace('1,100','1,100余')):
        unchanged=report.replace(prior,mismatch,1)
        assert reading_projection(unchanged,target=target,findings=findings)==(unchanged,{})
    no_source=report.replace(primary,'其他材料中未列来源编号。',1)
    assert reading_projection(no_source,target=target,findings=findings)==(no_source,{})


def test_company_word_does_not_print_old_graph_code():
    raw='## 2. 股东\n\n\x60\x60\x60mermaid\ngraph TD\nUnused[内部图节点]\n\x60\x60\x60\n\n<!-- optional-visual -->\n\n已核查的股东信息。'
    doc=markdown_to_docx_bytes(raw,document_kind='company_report')
    with ZipFile(BytesIO(doc)) as file:
        xml=file.read('word/document.xml').decode()
    assert '已核查的股东信息。' in xml
    assert 'graph TD' not in xml and '内部图节点' not in xml and 'optional-visual' not in xml


def test_governance_summary_keeps_disclosed_threshold_and_events_within_source_scope():
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery

    pledge=('累计质押比例未达到80%以上，这一指标排除了因高比例质押导致的极端控制权不稳定情形。'
            '[E-ABCDEF123456]')
    changes=('王某离任总裁，年报列示“解任”。“解任”作为变动原因，相较于正常的任期届满或辞职，'
             '可能暗示了非自愿性的人事变动背景。328人获授的1,523,950股已回购注销。'
             '这一事项表明大量激励对象在报告期内离职或未能达到考核标准，侧面反映团队稳定性面临挑战。'
             '控股股东及其一致行动人合计持股41.59%，截至2026年6月24日质押比例占其持股40.27%。[E-ABCDEF123457]')
    raw=f'## 2. 主体\n\n{pledge}\n\n## 7. 管理层\n\n{changes}\n\n## 8. 员工\n\n保持原文。'
    project=SimpleNamespace(target_name='样本公司')
    assert len([e for e in assess_delivery(project,raw)['errors'] if '扩大解释' in e])==2
    projected,archive=reading_projection(raw)
    assert archive=={2:[pledge],7:[changes]}
    assert '年报列示的80%门槛' in projected and '王某离任总裁' in projected
    assert '328人获授的1,523,950股已回购注销' in projected and '岗位离职人数仍待单独核对' in projected
    assert '累计质押股份占该组股东合计持股的40.27%' in projected
    assert '[E-ABCDEF123456]' in projected and '[E-ABCDEF123457]' in projected
    assert projected.endswith('## 8. 员工\n\n保持原文。')
    assert not any('扩大解释' in e for e in assess_delivery(project,projected)['errors'])
    assert reading_projection(projected)==(projected,{})


def test_earlier_committee_descriptions_are_dated_after_an_indexed_board_decision():
    from types import SimpleNamespace

    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_source_review import evidence_id

    target='样本科技股份有限公司'
    decision=('董事会同意取消关联交易控制委员会，将关联交易控制委员会相关工作及职责纳入独立董事专门会议。')
    filing={
        'title':f'{target}第九届董事会第二次会议决议公告',
        'url':'https://www.cninfo.com.cn/disclosure/sample.pdf',
        'content':f'{target}第九届董事会第二次会议决议公告\n公司于2026年4月16日召开第九届董事会第二次会议。{decision}',
        'source_metadata':{'document_pages':[{'page':4,'text':decision}]},
    }
    source=evidence_id(filing)
    charter='在关联交易控制方面，公司章程规定，董事会下设关联交易控制委员会，负责审查。'
    prospectus='董事会设立了审计委员会、关联交易控制委员会等专门委员会。'
    quote='据原文披露：「董事会下设关联交易控制委员会。」'
    proposal=('根据年度股东会会议资料，公司拟取消“关联交易控制委员会”，'
              '并相应修订《公司章程》部分条款。[E-444444444444]')
    proposal_body=proposal+'材料还附有修订对照表。'
    raw=(f'## 2. 主体\n\n{charter}\n\n{quote}\n\n'
         f'## 4. 治理\n\n### 组织架构合理性\n\n{prospectus}\n\n'
         f'## 7. 管理团队\n\n{proposal_body}\n\n'
         f'## 13. 信息来源\n\n| {source} | 9 | 原件 |\n')
    rendered,archive=reading_projection(raw,target=target,sources=[filing])
    assert '董事会曾下设关联交易控制委员会' in rendered
    assert '董事会曾设立了审计委员会、关联交易控制委员会' in rendered
    assert rendered.count('2026-04-16董事会通过取消关联交易控制委员会')==3
    assert rendered.count('董事会决议 PDF 第 4 页')==3
    assert proposal in rendered and '章程修订的股东会表决结果以决议公告为准' in rendered
    assert f'| {source} | 2、4、7、9 | 原件 |' in rendered
    assert archive=={2:[charter,quote],4:[prospectus],7:[proposal_body]}
    assert reading_projection(rendered,target=target,sources=[filing])==(rendered,{})

    unverified={**filing,'source_metadata':{'content_kind':'search_summary'}}
    unchanged,_=reading_projection(raw,target=target,sources=[unverified])
    assert charter in unchanged and prospectus in unchanged
    assert '章程修订的股东会表决结果以决议公告为准' not in unchanged
    assert '现行监督架构' not in unchanged
    early,_=reading_projection(raw,target=target,sources=[filing],as_of='2026-04-15')
    assert proposal in early and '章程修订的股东会表决结果以决议公告为准' not in early
    findings=[{'chapter':chapter,'finding_id':f'F-committee-{chapter}','text':text,'information_ids':[]}
              for chapter,text in ((2,charter),(4,prospectus),(7,proposal_body))]
    project=SimpleNamespace(target_name=target,sources=[filing],company_editorial_package={'findings':findings})

    def unresolved(candidate):
        return [e for e in assess_delivery(project,candidate)['errors'] if 'F-committee-' in e]

    assert not unresolved(rendered)
    assert any('F-committee-2' in e for e in unresolved(rendered.replace('负责审查','负责审批')))

    # A historical search title can give the same PDF a different evidence ID.
    alias={**filing,'title':f'{target}内部控制评价报告'}
    alias_id=evidence_id(alias)
    assert alias_id!=source
    old_report,_=reading_projection(raw.replace(source,alias_id),target=target,sources=[alias])
    both_indexes=old_report.replace(f'| {alias_id} |',f'| {source} | 2、4、7、9 | 同一原件 |\n| {alias_id} |')
    for candidates in ([filing,alias],[alias,filing]):
        project.sources=candidates
        assert not unresolved(both_indexes)
        new_report,_=reading_projection(raw+f'\n| {alias_id} | 2、4、7、9 | 同一原件 |',
                                        target=target,sources=candidates)
        assert f'董事会决议 PDF 第 4 页）。[{source}]' in new_report
    project.sources=[filing,{**alias,'source_metadata':{'content_kind':'search_summary'}}]
    assert any('F-committee-2' in e for e in unresolved(both_indexes))
    project.sources=[unverified]
    assert any('F-committee-7' in e for e in unresolved(rendered))


def test_history_keeps_shareholder_accounts_separate_and_dates_the_no_major_case_disclosure():
    from report_agents.company_source_review import evidence_id

    target='青禾食品有限公司'
    issuer=f'{target}2025年度第一期募集说明书\n发行人 {target}'
    shareholder='控股股东截至2024年末，青禾控股有限公司持有发行人股份。2024年度营业收入为58.12亿元，净利润为-3.20亿元。'
    pending='截至2024年末，发行人无重大未决诉讼或重大未决仲裁。'
    source={'title':'募集说明书','url':'https://static.cninfo.com.cn/notice.pdf','content':issuer,
            'source_metadata':{'document_pages':[{'page':38,'text':shareholder},{'page':123,'text':pending}]}}
    eid=evidence_id(source)
    accounts='此外，控股股东青禾控股有限公司2024年净利润为-3.20亿元，提示集团层面盈利压力。'
    caution='本次资料范围内未见披露重大历史遗留问题、未决诉讼或行政处罚。其他事项见原件。'
    case='| 劳动争议 | 一审判决 | [E-FFFFFFFFFFFF] |'
    text=(f'## 3. 历史\n\n{accounts}\n\n{caution}\n\n## 9. 法律\n\n{case}\n\n'
          f'## 13. 来源\n\n| {eid} | 9 | 原件 |\n')
    projected,archive=reading_projection(text,target=target,sources=[source])
    assert archive=={3:[accounts,caution]}
    assert '控股股东自身财务资料（募集说明书 PDF 第 38 页）' in projected
    assert '截至2024年末发行人无重大未决诉讼或重大未决仲裁（PDF 第 123 页）' in projected
    assert '已核具体案件及其状态见第9章' in projected and case in projected
    assert f'| {eid} | 3、9 | 原件 |' in projected
    assert reading_projection(projected,target=target,sources=[source])==(projected,{})
    mismatched={**source,'content':issuer.replace('发行人 '+target,'发行人 另一家公司')}
    assert reading_projection(text,target=target,sources=[mismatched])==(text,{})


def test_contract_breakdown_uses_its_own_subtotal_from_the_cited_annual_report():
    from report_agents.company_source_review import evidence_id
    from test_company_history import filing

    target='青禾食品有限公司'
    _,annual=filing(target,'合并财务报表。')
    annual['title']=target+'2025年年度报告'
    annual['source_metadata']['document_pages']=[
        {'page':80,'text':('合计 1,000 700 950 680\n营业收入、营业成本的分解信息\n'
                           '合同分类\n商品类型\n按经营地区分类')},
        {'page':81,'text':'按销售渠道分类\n合计 900 620\n其他说明：\n合计 1,200 720'},
    ]
    eid=evidence_id(annual)
    block=('2025年度，公司实现营业收入合计1,000元，营业成本合计700元。'
           f'按商品类型列示。按地区分类列示。[{eid}]')
    text=f'## 6. 经营\n\n{block}\n\n## 13. 来源\n\n| {eid} | 6 | 文件 |\n'
    revised,archive=reading_projection(text,target=target,sources=[annual])
    assert block in revised and archive=={6:[block]}
    assert '合同分类表小计为营业收入900元、营业成本620元' in revised
    assert f'PDF 第 80–81 页）。[{eid}]' in revised
    assert reading_projection(revised,target=target,sources=[annual])==(revised,{})
    mismatched=text.replace('营业成本合计700元','营业成本合计701元')
    assert reading_projection(mismatched,target=target,sources=[annual])==(mismatched,{})


def test_operating_table_header_stays_with_first_row_in_word():
    from xml.etree import ElementTree as ET

    text='## 6. 经营\n\n| 项目 | 本期 |\n| --- | --- |\n| 收入 | 100 元 |'
    doc=markdown_to_docx_bytes(text,document_kind='company_report')
    with ZipFile(BytesIO(doc)) as file:
        w='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        root=ET.fromstring(file.read('word/document.xml'))
    header=root.find('.//'+w+'tbl').find(w+'tr')
    assert all(cell.find('.//'+w+'keepNext') is not None for cell in header.findall(w+'tc'))


def test_annual_operating_tables_merge_only_matching_scope_and_keep_original_copy():
    before=(
        '## 6. 经营\n\n'
        '| 核验维度 | 关键指标/事实 | 数值/状态 (2024年度) | 比较数/变动 | 口径说明 | 证据编号 |\n'
        '| --- | --- | --- | --- | --- | --- |\n'
        '| 财务 | 营业收入 | 100 元 | 上年同期: 80 元<br>变动比例: +25% | 2024年度人民币合并范围 | I-123 |\n'
        '| 财务 | 经营活动产生的现金流量净额 | 20 元 | 上年同期: 10 元<br>变动比例: +100% | 同上 | I-124 |\n\n'
        '[E-123ABCDEF123]\n\n'
    )
    duplicate=(
        '| 业务/财务维度 | 关键指标 | 本期数值 (2024年度) | 上年同期数值 | 变动比例 (%) | 币种及单位 | 合并范围/口径说明 | 备注/原因分析 |\n'
        '| --- | --- | --- | --- | --- | --- | --- | --- |\n'
        '| 财务 | 营业收入 | 100 | 80 | 25 | 人民币/元 | 合并报表 | 新客户收入增加。 |\n'
        '| 财务 | 经营活动产生的现金流量净额 | 20 | 10 | 100 | 人民币/元 | 合并报表 | 销售回款增长。 |\n'
        '| 业务 | 云与软件业务收入 | 91 | 未单列 | 20 | 人民币/元 | 合并报表 | 毛利率50%。 |\n\n'
        '旧口径说明及引文。[E-123ABCDEF123]'
    )
    after='\n\n| 主体 | 营业收入 |\n| --- | --- |\n| 子公司 | 10 元 |\n'
    report,archive=reading_projection(before+duplicate+after)
    assert archive=={6:[duplicate]}
    assert report.startswith(before)
    assert '新客户收入增加' in report and '销售回款增长' in report
    assert '云与软件业务收入**。本期 91 元，上年同期金额未单列，同比 20%。毛利率50%。' in report
    assert '| 子公司 | 10 元 |' in report
    assert '归并前的经营对照表及说明' in excerpt_appendix(archive)
    assert reading_projection(report)==(report,{})
    for incompatible in (duplicate.replace('合并报表','母公司'),duplicate.replace(' | 100 | 80',' | 101 | 80'),
                         duplicate.replace('E-123ABCDEF123','E-000ABCDEF123'),duplicate.replace('2024年度','2023年度')):
        changed=before+incompatible+after
        assert reading_projection(changed)==(changed,{})


def test_bond_cash_flow_tables_merge_only_matching_sourced_amounts():
    from report_agents.company_reader_format import (merge_bond_cash_flow_tables, replayed_bond_cash_flow_tables,
                                                   verified_bond_cash_flow_finding)
    from report_agents.company_editorial import compact

    source='[E-ABCDEF123456]'
    item='I-1234567890abcdef'
    detail=('| 核验维度 | 具体指标/事项 | 2024年度/年末数值或状态 | 2023年度/年末数值或状态 | 2022年度/年末数值或状态 | 会计期间与口径说明 | 数据来源 |\n'
            '| --- | --- | --- | --- | --- | --- | --- |\n'
            f'| 现金流 | 筹资活动现金流入小计 | 10万元 | 8万元 | 7万元 | 合并报表；人民币；经审计 | {item} |\n'
            f'| 现金流 | 筹资活动现金流出小计 | 9万元 | 6万元 | 4万元 | 合并报表；人民币；经审计 | {item} |\n'
            f'| 现金流 | 筹资活动产生的现金流量净额 | 1万元 | 2万元 | 3万元 | 合并报表；人民币；经审计 | {item} |\n'
            f'| 财务基础 | 审计机构及意见类型 | 标准无保留意见 | 标准无保留意见 | 标准无保留意见 | 发行人审计报告 | {item} |')
    recap=('| 业务/财务维度 | 会计期间 | 币种及单位 | 合并范围 | 关键数值 (2024年度) | 关键数值 (2023年度) | 关键数值 (2022年度) | 变动原因/备注 |\n'
           '| --- | --- | --- | --- | --- | --- | --- | --- |\n'
           '| **筹资活动现金流** | 2022-2024年度 | 人民币，万元 | 发行人（青禾公司） | 净额: 1<br>流入: 10<br>流出: 9 | 净额: 2<br>流入: 8<br>流出: 6 | 净额: 3<br>流入: 7<br>流出: 4 | 吸收投资收到现金减少。 |\n'
           '| **净利润** | 2022-2024年度 | 人民币，万元 | 发行人（青禾公司） | -20 | -3 | 40 | 发行人披露净利润。 |')
    report=f'## 6. 经营\n\n{detail}\n\n口径为发行人合并报表。\n\n{source}\n\n{recap}\n\n募集说明书口径。\n\n{source}\n'
    merged,archive=merge_bond_cash_flow_tables(report)
    assert len(archive)==1 and detail in archive[0] and recap in archive[0]
    assert '1万元 | 2万元 | 3万元 | 合并报表；人民币；经审计。吸收投资收到现金减少。' in merged
    assert '| 净利润 | -20 | -3 | 40 |' in merged and '标准无保留意见' in merged
    assert '募集说明书口径。' in merged and merged.count(source)==3
    assert merge_bond_cash_flow_tables(merged)==(merged,[])
    proofs=replayed_bond_cash_flow_tables(merged,archive)
    assert proofs=={compact(detail),compact(recap)}
    assert verified_bond_cash_flow_finding(recap+'\n\n募集说明书口径。',compact(merged),proofs)
    assert not verified_bond_cash_flow_finding(recap+'\n\n需要独立核验的新结论。',compact(merged),proofs)
    assert not replayed_bond_cash_flow_tables(merged.replace('| -20 |','| -50 |'),archive)
    for before,after in [('净额: 1','净额: 2'),('发行人（青禾公司）','母公司'),('发行人合并报表','母公司报表'),
                         (f'{source}\n\n{recap}',f'[E-FFFFFFFFFFFF]\n\n{recap}')]:
        changed=report.replace(before,after)
        assert merge_bond_cash_flow_tables(changed)==(changed,[])


def test_annual_operating_prose_merge_keeps_unique_amounts_and_sources():
    source='[E-123ABCDEF123]'
    first=('在收入与成本运营数据方面，2025年度（本期）公司实现营业收入合计100元，营业成本合计60元；'
           '其中主营业务收入为91元，主营业务成本为50元。作为比较数，上期营业收入合计为80元，营业成本合计为55元。'
           '按商品类型分解，许可销售及技术服务的收入最高，达75元，金融服务收入为10元，外购商品销售收入为6元。'
           '按经营地区分类，中国境内收入为85元，中国境外收入为15元。'+source)
    second=('2025年度（本期），公司实现营业收入合计100元，营业成本合计60元。'
            '其中主营业务收入91元，其他业务收入9元。按商品类型分解，许可销售及技术服务收入为75元，'
            '金融服务收入10元，外购商品销售6元，其他收入9元。按地区分类，中国境内收入85元，中国境外收入15元。'
            '上期（2024年度）营业收入合计为80元，营业成本合计为55元。'+source)
    prefix='## 6. 经营\n\n'
    middle='\n\n财务报表为合并口径。\n\n'
    report,archive=reading_projection(prefix+first+middle+second)
    assert archive=={6:[first,second]}
    assert report.count('营业收入合计100元')==1
    assert '主营业务成本50元' in report and '其他业务收入9元' in report
    assert '在所列商品类型中最高' in report and '财务报表为合并口径。' in report
    assert reading_projection(report)==(report,{})
    for incompatible in (second.replace('中国境外收入15元','中国境外收入14元'),second.replace(source,'[E-000ABCDEF123]')):
        changed=prefix+first+middle+incompatible
        assert reading_projection(changed)==(changed,{})

    detailed=('在业务运营数据方面，2025年度公司合计营业收入为100元，营业成本为60元。'
              '其中主营业务收入91元，其他业务收入9元。按商品类型分解，'
              '许可销售及技术服务收入为75元（成本35元），金融服务收入10元（成本7元），'
              '外购商品销售收入6元（成本4元）。按经营地区分类，'
              '中国境内收入85元（成本52元），中国境外收入15元（成本8元）。'+source)
    existing_notice='\n\n## 13. 信息来源\n\n原件逐字摘录见随附的《章节证据附件》，按章节和来源编号查阅。\n'
    report,archive=reading_projection(prefix+detailed+middle+first+middle+second+existing_notice)
    assert archive=={6:[detailed,first,second]}
    assert report.count('营业收入合计100元')==1 and report.count('见随附的《章节证据附件》')==1
    assert all(f'（成本{value}元）' in report for value in (35,7,4,52,8))
    assert reading_projection(report)==(report,{})

    different=detailed.replace('中国境外收入15元','中国境外收入14元')
    report,archive=reading_projection(prefix+different+middle+first+middle+second)
    assert different in report and archive=={6:[first,second]}


def test_export_gate_flags_truncated_amounts_but_allows_explicit_data_gaps():
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery

    project=SimpleNamespace(target_name='样本公司')
    report='## 6. 经营\n\n管理费用为1,074,665,xxx元。期末授信未披露。'
    marker='第6章有未填完整的金额或股数，需回原件确认'
    assert marker in assess_delivery(project,report)['errors']
    assert marker not in assess_delivery(project,report.replace('xxx','618'))['errors']


def test_reader_restores_expense_only_from_the_cited_issuer_group_statement():
    from report_agents.company_risk_register import source_anchor

    target='样本科技股份有限公司'
    source={'url':'https://example.invalid/annual.pdf','title':f'{target}2025年年度报告','content':
            f'--- PDF page 1 ---\n{target}\n2025年年度报告\n\n'
            '--- PDF page 93 ---\n合并利润表\n2025 年 1—12 月\n单位：元 币种：人民币\n'
            '项目 附注 2025 年度 2024 年度\n销售费用 七、63 2,442,599,746 2,621,738,984\n'
            '管理费用 七、64 1,074,665,618 1,220,628,994'}
    eid=source_anchor(source,{})['evidence_id']
    paragraph=f'年报显示2025年度销售费用合计2,442,599,746元，管理费用合计1,074,665,xxx元。[{eid}]'
    report='## 6. 经营\n\n'+paragraph+'\n\n## 13. 信息来源\n'
    rendered,archive=reading_projection(report,target=target,sources=[source])
    assert ',xxx元' not in rendered and '管理费用合计1,074,665,618元' in rendered
    assert '合并利润表（PDF 第 93 页）' in rendered and f'[{eid}]' in rendered
    assert paragraph in archive[6] and reading_projection(rendered,target=target,sources=[source])==(rendered,{})
    for old,new in (('合并利润表','母公司利润表'),('币种：人民币','币种：美元'),
                    ('2,442,599,746','2,442,599,000'),(target,'其他股份有限公司')):
        incompatible={**source,'content':source['content'].replace(old,new)}
        assert reading_projection(report,target=target,sources=[incompatible])==(report,{})
    later=report.replace('显示2025年度','显示2026年度')
    assert reading_projection(later,target=target,sources=[source])==(later,{})


def test_reader_restores_interim_cash_flows_from_two_group_pages():
    from types import SimpleNamespace

    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import INTERIM_CASH_FLOW_REVIEW_PENDING,replayed_interim_cash_flow_lines
    from report_agents.company_source_review import evidence_id

    target='样本科技股份有限公司'
    source={'id': 11, 'title': f'{target}2025年半年度报告', 'url': 'https://example.invalid/interim.pdf',
            'content': '--- PDF page 49 ---\n合并现金流量表\n2025 年 1—6 月\n单位：元 币种：人民币\n'
                       '项目 附注 2025年半年度 2024年半年度\n经营活动产生的现金流量净额 -100 -200\n'
                       '--- PDF page 50 ---\n投资活动产生的现金流量净额 -300 -400\n'
                       '筹资活动产生的现金流量净额 -500 -600\n母公司现金流量表\n'
                       '经营活动产生的现金流量净额 -15 -18'}
    reference='I-553a9e240245263e'
    record={'information_id': reference, 'context': {'scope': 'group'}, 'decision': {'status': 'use'},
            'text': '合并现金流量表', 'provenance': [{'source_id': '11',
            'original_offset': source['content'].index('合并现金流量表'), 'native_quote': '合并现金流量表'}]}
    row=(f'| **整体经营业绩** | 2025年半年度 | {target}（本集团） | 人民币，元 | 收入 | '
         f'本次提供片段未披露具体经营活动、投资活动或筹资活动现金流量净额数值。 | 来源：{reference} |')
    stale=('2. **现金流缺失**：片段未包含现金流量表的具体数值，'
           '因此无法核验各业务板块对应的经营性现金流情况。')
    notes='**说明：**\n1. **合并范围**：本集团。\n'+stale+'\n3. **研发**：保持原文。'
    chapter_seven='## 7. 客户\n\n第7章原有文字。\n'+stale+'\n'
    report='## 6. 经营\n\n'+row+'\n\n'+notes+'\n\n'+chapter_seven
    rendered,archive=reading_projection(report,target=target,sources=[source],records=[record])
    assert archive=={6:[row,stale]}
    assert rendered.endswith(chapter_seven)
    assert rendered.count(stale)==1
    assert f'该表未按业务板块列示经营活动现金流。[{evidence_id(source)}]' in rendered
    assert '3. **研发**：保持原文。' in rendered
    assert all(value in rendered for value in ('| 经营活动净额 | -100 | -200 |',
               '| 投资活动净额 | -300 | -400 |', '| 筹资活动净额 | -500 | -600 |',
               f'PDF 第 49–50 页）[{evidence_id(source)}]', INTERIM_CASH_FLOW_REVIEW_PENDING))
    assert '-15' not in rendered
    assert reading_projection(rendered,target=target,sources=[source],records=[record])==(rendered,{})
    error='第6章半年报合并现金流表的期间、原件页码或金额未核对通过'
    assert error in assess_delivery(SimpleNamespace(target_name=target),rendered)['errors']
    original={**source,'content':f'--- PDF page 1 ---\n{target}2025年半年度报告\n'+source['content']}
    project=SimpleNamespace(target_name=target,sources=[original])
    checked,_=reading_projection(rendered,target=target,sources=[original])
    assert INTERIM_CASH_FLOW_REVIEW_PENDING not in checked
    contract=assess_delivery(project,checked)
    assert contract['interim_cash_flow_checks']==[
        {'year':2025,'source':evidence_id(source),'page_span':[49,50],'status':'passed'}]
    assert error not in contract['errors']
    proof=replayed_interim_cash_flow_lines(checked,archive[6],contract['interim_cash_flow_checks'],target)
    assert set(proof)=={row,stale}
    assert not replayed_interim_cash_flow_lines(checked,archive[6],
        [{**contract['interim_cash_flow_checks'][0],'status':'source_values_unverified'}],target)
    for old,new in (('-100 | -200','100 | -200'),('-100 | -200','-200 | -100'),
                    ('第 49–50 页','第 48–50 页'),('人民币元','美元'),
                    ('| 项目 | 2025年上半年 | 2024年上半年 |','| 项目 | 2024年上半年 | 2025年上半年 |')):
        assert error in assess_delivery(project,checked.replace(old,new,1))['errors']
    for old,new in (('合并现金流量表','母公司现金流量表'),('币种：人民币','币种：美元'),
                    ('2025年半年度 2024年半年度','2024年半年度 2025年半年度'),
                    ('PDF page 50','PDF page 51')):
        incompatible={**source,'content':source['content'].replace(old,new)}
        assert reading_projection(report,target=target,sources=[incompatible],records=[record])==(report,{})
    unrelated={**record,'decision': {'status': 'exclude'}}
    assert reading_projection(report,target=target,sources=[source],records=[unrelated])==(report,{})
    unbound={**record,'provenance':[{**record['provenance'][0],'original_offset':0}]}
    assert reading_projection(report,target=target,sources=[source],records=[unbound])==(report,{})


def test_appendix_requires_literal_text_in_retained_source():
    from report_agents.company_reader_format import unbound_archive_excerpts
    from report_agents.company_source_review import evidence_id

    content='公司期末余额为零。'
    source={'url':'https://static.cninfo.com.cn/source.pdf','title':'样本年报','content':'公司期末\n余额为零。'}
    sid=evidence_id(source)
    quote=f'据原文披露：「{content}」\n\n[{sid}]'
    missing='据原文披露：「各项目按计划推进。」[E-ABCDEF123456]'
    unsupported=f'据原文披露：「公司期末余额为十万元。」[{sid}]'
    archive={10:[quote,missing,unsupported]}
    report=f'## 10. 融资\n\n## 13. 来源\n\n| {sid} | 10 | 年报 |'
    unbound=unbound_archive_excerpts(archive,report,[source])
    assert unbound=={missing,unsupported}
    rendered=excerpt_appendix(archive,unbound=unbound)
    assert rendered.index(content)<rendered.index('待核对原文的旧稿记录')<rendered.index('各项目按计划推进')
    assert rendered.index('待核对原文的旧稿记录')<rendered.index('公司期末余额为十万元')
    assert unbound_archive_excerpts(archive,report,[])=={quote,missing,unsupported}
    styled=f'据原文披露：「公司期末余额为**零**。」[{sid}]'
    styled_wrong=f'据原文披露：「公司期末余额为**百万元**。」[{sid}]'
    old=excerpt_appendix({10:[styled,styled_wrong]},unbound={styled,styled_wrong})
    pending=unbound_archive_excerpts({10:[styled,styled_wrong]},report,[source])
    assert pending=={styled_wrong}
    rebuilt=excerpt_appendix({10:[styled]},old,unbound=pending)
    assert rebuilt.count(styled)==1
    assert rebuilt.index(styled_wrong)<rebuilt.index('</details>')<rebuilt.index(styled)
def test_registry_summary_keeps_missing_fields_and_capital_history():
    from report_agents.company_reader_format import prune_repeated_registry_summary

    section=(
        '## 2. 工商\n\n### 主体工商信息表\n\n'
        '| 字段 | 登记记录 | 来源 |\n| --- | --- | --- |\n'
        '| 统一社会信用代码 | 91110000600001760P | [E-123456ABCDEF] |\n'
        '| 注册资本 | 341699.7409万元 | [E-123456ABCDEF] |\n'
        '\n### 股权与治理信息表\n\n'
        '| **工商登记基本信息** | 1. 统一社会信用代码：91110000600001760P<br>'
        '2. 注册资本：341,699.7409万人民币<br>3. 登记机关：市场监督管理局 | [E-ABCDEF123456] |\n'
        '| **历史资本变更参考** | 历史登记金额 343632.3835万元 | [E-ABCDEF123456] |\n'
    )
    result,archive=prune_repeated_registry_summary(section)
    assert '| **工商登记补充字段** | 登记机关：市场监督管理局 | [E-ABCDEF123456] |' in result
    assert '| 核对事项 | 记录 | 来源与口径 |' in result
    assert result.count('91110000600001760P')==1
    assert '343632.3835万元' in result and '341,699.7409万人民币' in archive[0]
    assert prune_repeated_registry_summary(result)==(result,[])
