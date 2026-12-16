import json

from report_agents.company_case_table import (MARKER, add_case_table, case_amount_conflicts,
    case_presence_conflicts, restore_case_table_awards, scope_annual_case_disclosures, scope_case_amounts,
    scope_charter_case_absence)


def test_case_table_conflicts_with_blanket_absence_but_not_document_gaps():
    body = (MARKER+'\n| 事项 | 当事人与角色 | 金额及性质 | 裁判或处理进展 | 执行或实际履行 | 来源 |\n'
            '| --- | --- | --- | --- | --- | --- |\n'
            '| 房屋租赁纠纷 | 公司为原告 | 判付约1352万元 | 二审维持原判 | 待核 | [E-74AEF8F5EF12] |\n\n')
    contradiction = '本次核查未获取到甲公司涉及具体司法案件、执行金额或监管处罚的事实性记录。'
    assert case_presence_conflicts(body + contradiction)
    assert not case_presence_conflicts(contradiction)
    assert not case_presence_conflicts(body + '本次未取得完整具体案件记录。')
    assert not case_presence_conflicts(body + '案件实际履行金额未取得。')
    cannot_tabulate = '现有证据不足以构建涉及具体司法负面事件的风险事项分类核查表。'
    assert case_presence_conflicts(body + cannot_tabulate)
    assert not case_presence_conflicts(body + '现有证据不足以形成全部具体案件核查表。')
    assert not case_presence_conflicts(body + f'据原文披露：「{cannot_tabulate}」')


def test_regulatory_announcement_cutoff_does_not_erase_later_cited_case():
    from report_agents.company_reader_format import reading_projection

    part='上述信息仅涵盖截至2020年7月披露的监管措施情况。'
    stale=('对于2020年7月之后至研究截止日（2026-12-03）期间的司法案件、执行情况及最新监管动态，'
           '本次提供的资料片段未包含相关信息，无法确认是否存在新的重大诉讼或负面舆情。')
    body=('## 9. 企业司法负面核查\n\n'+part+stale+'[E-FD2BCE590A33]\n\n'+MARKER
          +'\n| 房屋租赁纠纷（2021）京0108民初46163号 | 公司为原告 | 判付约1352万元 | '
           '二审维持原判 | 待核 | [E-74AEF8F5EF12] |\n\n')
    assert case_presence_conflicts(body)==[stale]
    revised,archive=reading_projection(body)
    assert archive=={9:[stale]}
    assert part in revised and '既有' not in revised and '实际履行状态' in revised
    assert '[E-FD2BCE590A33]' in revised and '[E-74AEF8F5EF12]' in revised
    assert not case_presence_conflicts(revised)
    assert reading_projection(revised)==(revised,{})
    earlier=body.replace('（2021）京','（2018）京')
    assert not case_presence_conflicts(earlier)
    assert reading_projection(earlier)==(earlier,{})


def test_reader_consolidates_only_original_bound_duplicate_warning_rows():
    from report_agents.company_case_table import replayed_regulatory_warnings
    from report_agents.company_delivery_contract import split_sections
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='青禾食品有限公司'
    title=target+'关于最近五年监管措施及整改情况的公告'
    event='集中竞价回购股份实际完成比例46.91%，未完成回购计划'
    text=f'{target}\n{title}\n{event}。2020年2月28日，上海证券交易所对公司及董事长予以口头警示。'
    source={'title':title,'url':'https://example.test/issuer.pdf','content':text,
            'source_metadata':{'document_pages':[{'page':1,'text':text}]}}
    eid=evidence_id(source)
    alias='I-1111111111111111'
    status='已收到口头警示；公司已按公告所述整改'
    first=('| 事件日期 | 监管机构/来源 | 公司角色 | 其他当事人/责任人 | 违规/警示事由 | 程序状态/后续处理 | 涉及金额/单位 | 义务主体 |\n'
           '| --- | --- | --- | --- | --- | --- | --- | --- |\n'
           f'| 2020-02-28 | 上海证券交易所 | 被警示方 | 董事长 | {event} | {status} | 无 | 公司及董事长 |')
    second=('| 事件日期 | 监管/处罚机构 | 违规/负面事项描述 | 义务主体/角色 | 请求/判赔/执行金额及单位 | 程序状态/后续处理 | 证据编号 |\n'
            '| --- | --- | --- | --- | --- | --- | --- |\n'
            f'| 2020-02-28 | 上海证券交易所 | {event} | 公司、董事长 | 无（口头警示） | {status} | {alias} |')
    duplicate=f'| {event} | 公司、董事长 | — | {status} | — | [{eid}] |'
    case='| 租赁纠纷 | 公司为收款方 | 判付100万元 | 一审判决 | 实际回款待核 | [E-000000000099] |'
    simple_table=(f'{MARKER}\n| 事项 | 当事人与角色 | 金额及性质 | 裁判或处理进展 | 执行或实际履行 | 来源 |\n'
                  '| --- | --- | --- | --- | --- | --- |\n'+duplicate+'\n'+case)
    index=(f'## 13. 信息来源\n\n| {eid} | 9 | 原件 |\n\n| 章内编号 | 引用章节 | 对应原件编号 |\n'
           f'| --- | --- | --- |\n| {alias} | 第 9 章 | {eid} |')
    report='\n\n'.join(('## 9. 司法核查',first,simple_table,second,index))
    fixed,archive=reading_projection(report,target=target,sources=[source])
    assert archive[9]==[first,second,duplicate]
    assert fixed.count('| 2020-02-28 |')==1 and case in fixed and f'[{eid}][{alias}]' in fixed
    assert duplicate not in fixed and reading_projection(fixed,target=target,sources=[source])==(fixed,{})
    chapter=split_sections(fixed)[9]
    mapping=replayed_regulatory_warnings(chapter,archive[9],[source],target,index)
    assert mapping[first] in chapter and mapping[second]==''
    assert not replayed_regulatory_warnings(chapter.replace('46.91%','46.90%'),archive[9],[source],target,index)
    assert not replayed_regulatory_warnings(chapter,[first],[source],target,index)
    for wrong in (report.replace(second,second.replace('46.91%','46.90%')),
                  report.replace('46.91%','46.90%'),
                  report.replace(second,second.replace(event,'临时信息披露业务完成比例46.91%')),
                  report.replace('2020-02-28','2020-02-29'),
                  report.replace(f'第 9 章 | {eid}', '第 9 章 | E-000000000099')):
        assert reading_projection(wrong,target=target,sources=[source])==(wrong,{})


def test_case_table_preserves_prose_and_rejects_cross_case_amount():
    section = '合规事项'
    first = '甲公司为侵权案被告。法院驳回诉讼请求。'
    second = '甲公司为违约案被告。原告请求1亿元。截至披露日一审未判。'
    body = f'### {section}\n\n{first}\n\n{second}\n\n### 本章小结\n\n历史案件已核对。'
    findings = [{'aspect': section, 'text': first+'\n\n'+second, 'evidence_ids': ['E-000000000001']}]
    calls = []

    def invoke(role, prompt, trace):
        calls.append(role)
        return json.dumps({'rows': [
            {'passage': 1, 'sentence_range': [1, 2],
             'cells': ['侵权案', '甲公司为侵权案被告', '请求1亿元', '法院驳回诉讼请求', '']},
            {'passage': 1, 'sentence_range': [1, 2],
             'cells': ['侵权案', '甲公司为侵权案被告', '', '法院驳回诉讼请求', '']},
            {'passage': 2, 'sentence_range': [1, 3],
             'cells': ['违约案', '甲公司为违约案被告', '请求1亿元', '截至披露日一审未判', '']}
        ]}, ensure_ascii=False)

    rendered = add_case_table(body, section, findings, invoke)
    assert '| 侵权案 | 甲公司为侵权案被告 | — | 法院驳回诉讼请求 | — | [E-000000000001] |' in rendered
    assert '| 违约案 | 甲公司为违约案被告 | 请求1亿元 | 截至披露日一审未判 | — | [E-000000000001] |' in rendered
    start = rendered.index(MARKER)
    end = rendered.index('\n\n', start)
    assert rendered[:start-1] + rendered[end+1:] == body
    assert add_case_table(rendered, section, findings, invoke) == rendered
    assert len(calls) == 1


def test_case_note_keeps_disclosed_amounts_separate_from_judgment_and_payment():
    row='| 房屋租赁纠纷 | 公司为原告 | 法院判决被告支付约1352万元 | 二审维持原判 | — | [E-74AEF8F5EF12] |'
    table=MARKER+'\n'+row+'\n\n'
    passage=('“请求、判赔、执行及实际履行金额”在现有证据中仅体现为商业承诺金额（300万元）'
             '和受限资产金额（200万元），未披露具体的司法判决赔偿额或强制执行额，因为发行人声明无重大未决诉讼。')
    original=table+passage+'[E-000000000001]\n\n据原文披露：「'+passage+'」'
    assert len(case_amount_conflicts(original))==1
    corrected=scope_case_amounts(original)
    assert corrected.startswith(table+'募集说明书中的商业承诺金额（300万元）和受限资产金额（200万元）')
    assert '具体案件的判决金额见案件表，执行或实际履行情况按各案披露列示。[E-000000000001]' in corrected
    assert corrected.endswith('据原文披露：「'+passage+'」')
    assert scope_case_amounts(corrected)==corrected and not case_amount_conflicts(corrected)
    assert scope_case_amounts(passage)==passage


def test_case_table_keeps_the_exact_cited_payment_items_and_their_limits():
    from report_agents.company_source_review import evidence_id

    target='甲方实业有限公司'
    counterparty='乙方科技有限公司'
    case={
        '案号':'（2021）京0108民初46163号','案由':'房屋租赁合同纠纷',
        '当事人':{'原告':[target],'被告':[counterparty]},'案件金额':'15242088.78',
        '裁判结果':f'一、{counterparty}向{target}支付租金及占用费共计13520859.98元；'
                   f'二、{counterparty}向{target}支付逾期违约金（2021年11月18日之前共计13389664.85元；'
                   '此后以13520859.98元为基数按日计算）；三、驳回其他诉讼请求。',
    }
    source={'title':'平台原始返回','url':'https://example.com/judgments',
            'source_metadata':{'tool':'get_judicial_documents','entity_validation':'verified'}}

    def native(cases):
        payload=json.dumps({'企业名称':target,'裁判文书':cases},ensure_ascii=False)
        return {**source,'content':json.dumps({'result':{'content':[{'text':payload}]}})}

    cite=f'[{evidence_id(source)}]'
    merged='法院判决被告支付租金及违约金共计约1352万元'
    old=f'{MARKER}\n| 房屋租赁合同纠纷 | 公司起诉{counterparty} | 案件金额约1524万元…{merged} | 二审维持原判 | — | {cite} |\n\n'
    old+=f'该案（2021）京0108民初46163号中，{merged}，二审维持原判。{cite}\n\n据原文披露：「{merged}」'
    formatted=restore_case_table_awards(old,[native([case])],target)
    assert '平台列示案件金额15,242,088.78元（统计口径待核）' in formatted
    assert '租金及占用费共计13,520,859.98元<br>判付逾期违约金（2021年11月18日之前共计13,389,664.85元；' in formatted
    assert '此后以13,520,859.98元为基数按日计算' in formatted
    assert '具体判项和金额见本章案件表，二审维持原判。' in formatted
    assert formatted.endswith(f'据原文披露：「{merged}」')
    assert f'| 二审维持原判 | — | {cite} |' in formatted
    assert restore_case_table_awards(formatted,[native([case])],target)==formatted
    unrelated={**case,'案号':'（2021）京0108民初99999号'}
    assert restore_case_table_awards(old,[native([case,unrelated])],target)==old
    assert restore_case_table_awards(old,[native([case])],'丙方有限公司')==old


def test_charter_limits_do_not_override_case_number_verified_in_another_original():
    charter={'finding_id':'charter','information_ids':['doc'],'content_role':'evidence_gap','text':
        '本次提供的资料仅包含《甲公司章程》中关于董事任职资格的一般性制度条款，未包含任何针对具体已发生案件的记录。'
        '因此，无法从现有材料中提取具体的案号、当事人角色。现有证据不足以构建风险事项分类核查表。'}
    case={'finding_id':'case','information_ids':['judgment'],'text':'（2022）京0108民初10479号，二审情况待核。'}
    sources={'doc':{'context':{'context_quote':'甲公司章程，第一百〇一条'},'text':'董事任职资格规定。'},
             'judgment':{'text':'(2022)京0108民初10479号，房屋租赁合同纠纷。'}}
    revised=scope_charter_case_absence([charter,case],sources)
    assert revised==[{**charter,'content_role':'body',
                      'text':'《甲公司章程》中关于董事任职资格的一般性制度条款为一般性规定。该章程未记载具体案件。'},case]
    assert scope_charter_case_absence([charter,case],{**sources,'judgment':{'text':'没有对应文书。'}})==[charter,case]
    assert scope_charter_case_absence(revised,sources)==revised


def test_platform_case_amount_is_not_a_final_award_total():
    from html import escape
    from types import SimpleNamespace

    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='甲科技有限公司'
    case_no='（2024）京0108民初21234号'
    case={'案号':case_no,'案由':'房屋租赁合同纠纷','文书标题':'房屋租赁合同纠纷民事一审判决书',
          '当事人':{'原告':[target],'被告':['乙公司']},'案件金额':'112074.42','裁判日期':'2024-03-18',
          '裁判结果':f'一、乙公司向{target}支付房屋租金85483元；二、乙公司向{target}支付逾期违约金，'
                     '以76287元为基数计算至实际付清之日止。'}
    source={'title':'法院裁判摘要','url':'structured://qcc/raw_receipt/test',
            'content':json.dumps({'企业名称':target,'裁判文书':[case]},ensure_ascii=False),
            'source_metadata':{'tool':'get_judicial_documents','entity_validation':'verified'}}
    eid=evidence_id(source)
    table=(f'{MARKER}\n| 事项 | 当事人与角色 | 金额及性质 | 裁判或处理进展 | 执行或实际履行 | 来源 |\n'
           '| --- | --- | --- | --- | --- | --- |\n'
           f'| 其他事项 | — | — | 待查 | — | [{eid}] |')
    old=('## 9. 司法\n\n'+table+f'\n\n在{case_no}案中，法院判决被告支付租金及违约金等合计约11.2万元。[{eid}]')
    fixed,archive=reading_projection(old,target=target,sources=[source])
    assert '平台列示案件金额112,074.42元（统计口径待核）<br>判付房屋租金85,483元' in fixed
    assert '76,287元为基数计算至实际付清之日止' in fixed
    assert '平台列示一审判决（2024-03-18），后续程序待核 | 实际收款及执行状态待核' in fixed
    assert '合计约11.2万元' not in fixed and len(archive[9])==1
    assert reading_projection(fixed,target=target,sources=[source])==(fixed,{})
    issue='第9章把平台案件金额写成判付合计，需按裁判摘要分列'
    project=SimpleNamespace(target_name=target,sources=[source])
    assert issue in assess_delivery(project,old)['errors'] and issue not in assess_delivery(project,fixed)['errors']
    statement=old.rsplit('\n\n',1)[-1]
    project.company_editorial_package={'findings':[{'chapter':9,'finding_id':'F-case',
        'information_ids':[],'evidence_ids':[eid],'text':statement.removesuffix(f'[{eid}]')}]}
    project.company_reader_excerpts=archive
    project.company_chapter_appendix_html=''.join('<pre>'+escape(block)+'</pre>' for block in archive[9])
    assert not assess_delivery(project,fixed)['unconfirmed_editorial_findings']
    assert assess_delivery(project,fixed.replace('85,483元','85,484元'))['unconfirmed_editorial_findings']
    for odd in (old.replace('11.2万元','12.2万元'),old.replace(case_no,'（2024）京0108民初99999号')):
        assert reading_projection(odd,target=target,sources=[source])==(odd,{})


def test_annual_disclosure_restores_only_the_bound_reporting_year():
    claim='公司官方年报声明当前无重大诉讼及违规处罚记录'
    finding={'finding_id':'p','information_ids':['annual','platform'],'text':f'{claim}。平台另列有具体案件。'}
    annual={'text':'√本年度公司无重大诉讼、仲裁事项\n涉嫌违法违规、受到处罚及整改情况 □适用 √不适用',
            'provenance':[{'source_title':'甲公司2024年年度报告'}]}
    sources={'annual':annual,'platform':{'text':'公司平台记录涉及具体案件'}}
    revised=scope_annual_case_disclosures([finding],sources)
    assert revised[0]['text']==('公司2024年年度报告披露该报告期无重大诉讼、仲裁事项，'
                               '涉嫌违法违规、受到处罚及整改情况一栏列为不适用。平台另列有具体案件。')
    assert revised[0]['information_ids']==finding['information_ids']
    quoted={**finding,'text':f'据原文披露：「{claim}」'}
    assert scope_annual_case_disclosures([quoted],sources)==[quoted]
    ambiguous={**annual,'provenance':annual['provenance']+[{'source_title':'甲公司2025年年度报告'}]}
    assert scope_annual_case_disclosures([finding],{**sources,'annual':ambiguous})==[finding]
