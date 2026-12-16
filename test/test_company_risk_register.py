import json
from collections import Counter, defaultdict
from copy import deepcopy
from types import SimpleNamespace

import pytest

from report_agents.company_risk_register import (
    _judicial_entries, build_risk_register, dictionary, iso_date,
    recall_discovery_queries, recall_events, render_risk_register,
    risk_register_errors, source_anchor, subsidiary_relations,
)

ROOT = '青禾制造股份有限公司'
CHILD = '青禾汽车制造有限公司'
OTHER = '青禾汽车有限公司'


def test_issuer_impairment_notice_keeps_distinct_loss_and_profit_effect():
    notice = '关于计提资产减值准备的公告'
    source = {'title': ROOT + notice, 'url': 'https://static.cninfo.com.cn/finalpage/2026-04-18/1.PDF',
              'content': ROOT + notice, 'source_metadata': {'document_pages': [
                  {'page': 1, 'text': ROOT + '\n' + notice},
                  {'page': 4, 'text': '2025 年度，公司信用减值损失和资产减值损失金额合计 363,561,325 元，计\n'
                                     '入公司 2025 年度利润表，导致公司 2025 年度合并报表归属于母公司所有者的净\n'
                                     '利润降低 308,677,124 元。'}]}}

    def entries(sources, cutoff='2026-12-03'):
        result = build_risk_register({}, ROOT, sources, intake={'as_of_date': cutoff})
        return [entry for entry in result['entries'] if entry['kind'] == 'issuer_impairment_notice']

    result, = entries([source])
    fact = result['fact_record']
    assert (fact['loss_amount'], fact['parent_profit_decrease'], fact['page']) == (363561325, 308677124, 4)
    assert fact['source_url'] == source['url']
    assert not entries([source], '2026-04-17')
    assert not entries([{**source, 'url': 'https://news.example.com/article'}])
    conflict = deepcopy(source)
    conflict['url'] = source['url'].replace('/1.PDF', '/2.PDF')
    page = conflict['source_metadata']['document_pages'][1]
    page['text'] = page['text'].replace('308,677,124', '399,000,000')
    assert not entries([source, conflict])


def report(child=CHILD, year=2025, half=False, pct='96.79 3.21', star=False):
    title = ROOT + str(year) + ('年半年度报告' if half else '年年度报告')
    pages = [{'page': 1, 'text': ROOT + '\n' + title},
             {'page': 10, 'text': '合并资产负债表\n' + str(year) + ('年6月30日' if half else '年12月31日') + '\n单位：人民币元'},
             {'page': 25, 'text': '在子公司中的权益\n企业集团的构成\n持股比例(%) 直接 间接\n'
              + child + ('*' if star else '') + ' 深圳 深圳 制造 人民币1,000,000元 ' + pct}]
    return {'title': title, 'url': f'https://www.hkexnews.hk/{year}/report{int(half)}.pdf',
            'content': '\n'.join(p['text'] for p in pages),
            'source_metadata': {'content_kind': 'pdf_text_extracted', 'document_pages': pages}}


def notice(owner=CHILD, index=1, publication='2026-09-18', body=None):
    if body is None:
        body = ('召回编号S2026M0116V：自即日起，召回2021年3月2日至2022年9月29日期间生产的甲型汽车，共计40辆。\n'
                '本次召回范围内部分车辆，因部件制造原因，可能引发短路，存在起火风险。\n'
                + owner + '将为召回范围内车辆免费更换改进后的部件，以消除安全隐患。')
    text = (owner + '召回部分汽车\n发布时间：' + publication + ' 15:01\n日前，' + owner
            + '根据《缺陷汽车产品召回管理条例》，向国家市场监督管理总局备案了召回计划。\n' + body)
    return {'title': owner + '召回部分汽车', 'url': f'https://www.samr.gov.cn/recall/{index}.html',
            'content': text, 'source_metadata': {'content_kind': 'html_text_extracted', 'fetch_status': 'done'}}


def card(s, eid='E-000000000001', fact='均为低风险，股权集中证明决策科学。'):
    return {'source_url': s['url'], 'source_title': s['title'], 'evidence_id': eid,
            'fact': fact, 'evidence_scope': 'target_direct', 'eligible_for_risk_scoring': True}


def build(*sources, target=ROOT, facts=None, **kwargs):
    return build_risk_register({'facts': facts or []}, target, sources, **kwargs)


def recalls(p):
    return [e['fact_record'] for e in p['entries'] if e['kind'] == 'recall']


def test_dictionary_exactly_preserves_75_template_questions_and_three_categories():
    d = dictionary()
    assert len(d['items']) == len({i['id'] for i in d['items']}) == 75
    assert Counter(i['category'] for i in d['items']) == {'组织与管理风险': 23, '业务与运营风险': 24, '行业特殊风险': 28}
    assert all(i['origin'] == 'template' for i in d['items'])
    assert 'B24' in d['template_reference']


def test_risk_keeps_original_overall_turnover_with_page_reference():
    from report_agents.company_source_review import evidence_id
    from test_company_history import filing

    scope=ROOT+'\n可持续发展（ESG）报告\n报告时间范围：2025年1月1日至2025年12月31日。'
    table='指标名称 单位 2025 年\n员工总人数 人 19,055\n员工流失率 % 18.50\n'
    _, source=filing(ROOT,scope+'\n'+table)
    source['source_metadata']['document_pages']=[{'page':1,'text':scope},{'page':38,'text':table}]
    p=build(source,notice(ROOT),intake={'as_of_date':'2026-12-03'})
    md=render_risk_register(p)
    assert '整体员工流失率为18.50%（PDF 第 38 页）' in md
    assert p['annual_turnover']['evidence_ids']==[evidence_id(source)]
    assert '现有资料不足以判断是否异常流失' in md
    assert not risk_register_errors(md,p)


def test_risk_display_lists_same_original_fact_once_and_keeps_both_locators():
    from report_agents.company_risk_register import _context_sample

    first={'source_url':'https://example.test/a.pdf','entity':ROOT,'period':'2025年年度报告',
           'fact':'商誉减值测试\n于期末完成。','evidence_ids':['E-000000000001']}
    copy={**first,'source_url':'https://example.test/b.pdf','fact':'商誉减值测试于期末完成。',
          'evidence_ids':['E-000000000002']}
    row,=_context_sample([first,copy])
    assert set(row['evidence_ids'])=={'E-000000000001','E-000000000002'}
    assert first['evidence_ids']==['E-000000000001']


def test_risk_reuses_issuer_president_handover_and_historical_warnings():
    annual=report()
    annual['source_metadata']['document_pages'].extend([
        {'page':40,'text':'赵一 董事长 男 62 1999/11/28 注 1\n总裁 2025/4/1 注 2'},
        {'page':42,'text':'董事会于2025年1月1日收到公司董事兼总裁孙三先生提交的书面辞职函，'
                          '申请辞去所担任的公司总裁职务，其辞职申请自辞职函送达公司董事会之日起生效。'
                          '公司于1月2日召开董事会会议，决定聘任钱二先生担任公司总裁。'
                          '公司于2025年3月27日召开董事会会议，公司决定聘任董事长赵一先生兼任公司总裁。'
                          '钱二先生自2025年4月1日起不再担任公司总裁职务。'},
    ])
    title=ROOT+'关于最近五年被证券监管部门和上海证券交易所处罚或采取监管措施及整改情况的公告'
    warning='2019年1月8日，上海证券交易所对公司及董事会秘书予以口头警示。'
    suffix='2020年2月28日，上海证券交易所对本公司及董事长予以口头警示。'
    disclosure=title+'\n'+warning+warning+suffix
    disclosed={'title':title,'url':'https://static.cninfo.com.cn/finalpage/2020-07-01/1.PDF','content':disclosure,
               'source_metadata':{'document_pages':[{'page':1,'text':ROOT+'\n'+disclosure}]}}
    previous=report(year=2024)
    previous['url']='https://static.cninfo.com.cn/finalpage/2025-03-28/123456.PDF'
    previous['source_metadata']['document_pages'].append(
        {'page':42,'text':'赵一 总裁 离任 解任\n孙三 董事、总裁 聘任 新聘任'})
    package=build(annual,previous,disclosed,intake={'as_of_date':'2026-12-03'})
    entries={e['kind']:e for e in package['entries']}
    assert '2024年年报列示赵一离任总裁，孙三新聘任董事、总裁' in entries['president_handover_previous']['fact_record']['fact']
    assert '钱二担任总裁' in entries['president_handover']['fact_record']['fact']
    assert '2025-04-01生效' in entries['president_handover']['fact_record']['fact']
    assert '2次口头警示' in entries['issuer_oral_warning']['fact_record']['fact']
    assert not risk_register_errors(render_risk_register(package),package)
    before=build(annual,disclosed,intake={'as_of_date':'2020-06-30'})
    assert not {'president_handover','issuer_oral_warning'} & {e['kind'] for e in before['entries']}


def test_delivery_accepts_risk_synthesis_only_for_displayed_target_original():
    from report_agents.company_delivery_contract import assess_delivery, report_hash

    official=notice(ROOT)
    package=build(official)
    chapter=render_risk_register(package)
    project=SimpleNamespace(target_name=ROOT,company_flow_version='chapter-flow',
        company_research_intake={'required_chapters':[11]},
        company_risk_register_package=package,sources=[official])
    project.company_document_review={'status':'passed','issues':[],'report_sha256':report_hash(chapter)}

    def check(section):
        result=assess_delivery(project,section)
        risk_errors=[e for e in result['errors'] if '第11章' in e and ('必答问题' in e or '目标主体证据' in e)]
        return result['risk_synthesis_verified'],risk_errors

    assert check(chapter)==(True,[])
    assert check(chapter+'\n集团整体风险很低。')[0] is False
    project.sources=[]
    verified,errors=check(chapter)
    assert not verified and len(errors)==2
    project.sources=[official]
    project.company_risk_register_package={**package,'event_review_pending':[official['url']]}
    assert check(chapter)[0] is False
    child=notice(CHILD)
    child_only=build(child,report())
    assert child_only['entries']
    project.sources=[child,report()]
    project.company_risk_register_package=child_only
    assert check(render_risk_register(child_only))[0] is False


def test_liquidity_risk_reads_only_same_issuer_group_rows_and_annual_cash_flow():
    filing=report()
    pages=filing['source_metadata']['document_pages']
    pages.extend([
        {'page':89,'text':f'合并资产负债表\n2025年12月31日\n编制单位：{ROOT}\n'
                           '单位：元 币种：人民币\n项目 附注 2025年12月31日 2024年12月31日\n流动资产合计 100 120'},
        {'page':90,'text':'流动负债合计 140 130\n母公司资产负债表\n流动资产合计 999 888\n流动负债合计 5 6'},
        {'page':96,'text':'合并现金流量表\n2025年1—12月\n单位：元 币种：人民币'},
        {'page':97,'text':'项目 附注 2025年度 2024年度\n经营活动产生的现金流\n量净额 27 -12'
                          '\n母公司现金流量表\n经营活动产生的现金流量净额 99 88'},
    ])
    filing['content']='\n'.join(page['text'] for page in pages)
    package=build(filing)
    entry=next(entry for entry in package['entries'] if entry['kind']=='annual_liquidity_gap')
    record=entry['fact_record']
    assert record['cutoff']=='2025-12-31' and record['evidence_scope']=='target_direct'
    assert '超过流动资产40元' in record['fact'] and '净额为27元' in record['fact']
    assert record['native_rows']['流动负债合计']['page']==90
    assert '999' not in record['fact'] and '99元' not in record['fact']
    assert not risk_register_errors(render_risk_register(package),package)
    mismatch=deepcopy(filing)
    mismatch['source_metadata']['document_pages'][-4]['text']=pages[-4]['text'].replace(ROOT,OTHER)
    assert not any(e['kind']=='annual_liquidity_gap' for e in build(mismatch)['entries'])
    conflict=deepcopy(filing)
    conflict['url']='https://www.hkexnews.hk/other-copy.pdf'
    conflict['source_metadata']['document_pages'][-3]['text']=pages[-3]['text'].replace('140 130','143 130')
    assert not any(e['kind']=='annual_liquidity_gap' for e in build(filing,conflict)['entries'])

    quarter=report(year=2026,half=True)
    quarter['title']=ROOT+'：公司2026年第三季度报告'
    quarter['url']='https://static.cninfo.com.cn/finalpage/2026-10-31/123456.PDF'
    quarter['source_metadata']['document_pages']=[
        {'page':1,'text':ROOT+'\n'+quarter['title']},
        {'page':9,'text':'合并资产负债表\n2026年9月30日\n编制单位：'+ROOT+'\n'
                         '单位：元 币种：人民币 审计类型：未经审计\n项目 2026年9月30日 2025年12月31日\n流动资产合计 90 100'},
        {'page':10,'text':'流动负债合计 160 140\n母公司资产负债表\n流动资产合计 999 888\n流动负债合计 5 6'},
        {'page':15,'text':f'合并现金流量表\n编制单位：{ROOT}\n审计类型：未经审计\n'
                          '单位：元 币种：人民币\n项目 2026年前三季度（1—9月） 2025年前三季度（1—9月）\n'
                          '经营活动产生的现金流量净额 -35 -50\n母公司现金流量表\n经营活动产生的现金流量净额 777 555'},
    ]
    quarter['content']='\n'.join(page['text'] for page in quarter['source_metadata']['document_pages'])
    latest=build(filing,quarter)
    interim=next(e['fact_record'] for e in latest['entries'] if e['kind']=='interim_liquidity_gap')
    assert interim['cutoff']=='2026-09-30' and '未经审计' in interim['period']
    assert '高于流动资产70元' in interim['fact'] and '同表上年末比较列相差40元' in interim['fact']
    assert '经营活动现金流量净额为-35元，上年同期为-50元' in interim['fact']
    assert interim['native_rows']['经营活动产生的现金流量净额']['page']==15
    assert '777' not in interim['fact']
    conflicting_cash=deepcopy(quarter)
    conflicting_cash['url']='https://www.hkexnews.hk/2026-10-31/quarter-copy.pdf'
    copy_page=conflicting_cash['source_metadata']['document_pages'][-1]
    copy_page['text']=copy_page['text'].replace('-35 -50','-30 -50')
    disagreement=next(e for e in build(filing,quarter,conflicting_cash)['entries'] if e['kind']=='interim_liquidity_gap')
    assert '现金流量净额' not in disagreement['fact_record']['fact']
    assert '999' not in interim['fact'] and '2025年度经营活动现金流量净额为27元' in render_risk_register(latest)
    assert not risk_register_errors(render_risk_register(latest),latest)
    assert not any(e['kind']=='interim_liquidity_gap' for e in build(filing,quarter,intake={'as_of_date':'2026-08-01'})['entries'])
    assert not any(e['kind']=='interim_liquidity_gap' for e in build(filing,quarter,intake={'as_of_date':'2026-10-15'})['entries'])
    quarter['source_metadata']['document_pages'][-2]['text']=quarter['source_metadata']['document_pages'][-2]['text'].replace('160 140','160 139')
    assert not any(e['kind']=='interim_liquidity_gap' for e in build(filing,quarter)['entries'])


def test_platform_risk_keeps_awards_separate_and_does_not_infer_recovery():
    from report_agents.company_risk_register import platform_receivable_case

    number='（2021）京0108民初46163号'
    case={'案号':number,'案由':'房屋租赁合同纠纷','裁判日期':'2022-05-10',
          '发布日期':'2022-07-15','当事人':{'原告':[ROOT],'被告':[OTHER]},'案件金额':'15242088.78',
          '裁判结果':f'一、{OTHER}向{ROOT}支付租金及占用费13520859.98元；'
                     f'二、{OTHER}向{ROOT}支付逾期违约金13389664.85元；三、驳回其他诉讼请求。'}

    def original(item,url='https://example.test/judgment'):
        return {'title':'专业平台裁判摘要','url':url,
                'source_metadata':{'tool':'get_judicial_documents','entity_validation':'verified'},
                'content':json.dumps({'企业名称':ROOT,'裁判文书':[item]},ensure_ascii=False)}
    source=original(case)
    package=build(source)
    text=render_risk_register(package)
    assert '13,520,859.98元' in text and '13,389,664.85元' in text and '15,242,088.78' not in text
    assert '实际回款与现行执行状态待核' in text and '平台列目标公司为原告' in text
    assert not risk_register_errors(text,package)
    assert not platform_receivable_case(ROOT,[source],'2022-06-01',set())
    assert not platform_receivable_case(ROOT,[source],'2025-01-01',{number})
    wrong_role=original({**case,'当事人':{'被告':[ROOT],'原告':[OTHER]}})
    assert not platform_receivable_case(ROOT,[wrong_role],None,set())
    changed=original({**case,'裁判结果':case['裁判结果'].replace('13520859','23520859')},'https://example.test/mirror')
    assert not platform_receivable_case(ROOT,[source,changed],None,set())


def test_platform_cloud_and_ai_questions_extend_scope_without_changing_75_items_or_scoring_absence():
    p=build(industry='互联网平台、云计算与人工智能模型服务')
    assert len(p['checklist'])==75 and len(p['industry_extensions'])==6
    assert p['overall_score'] is None and not p['entries']
    assert all(r['score'] is None and not r['entry_ids'] for r in p['industry_extensions'])
    assert '不是已发生的风险事实或评分' in render_risk_register(p)
    assert '尚未形成具体可追溯风险事项' in '；'.join(risk_register_errors(render_risk_register(p),p))


@pytest.mark.parametrize('value, expected', [('2026-09-18', '2026-09-18'), ('2026年6月30日', '2026-06-30'),
                                          ('2025年2月30日', None), ('2025年', None)])
def test_date_parsing_rejects_incomplete_or_invalid_dates(value, expected):
    assert iso_date(value) == expected


def test_missing_cleaned_card_does_not_hide_original_recall_or_relation():
    p = build(report(), notice())
    assert len(recalls(p)) == 1
    assert all(e.startswith('E-') for e in recalls(p)[0]['evidence_ids'])
    assert len(recalls(p)[0]['evidence_ids']) == 2


def test_parent_name_prefix_does_not_prove_child_ownership():
    assert not recalls(build(notice()))
    assert build(notice())['diagnostic']['filters']['unproven_manufacturer_relationship'] == 1


def test_direct_manufacturer_needs_no_parent_relationship():
    p = build(notice(owner=ROOT))
    assert len(recalls(p)) == 1 and 'relationship' not in recalls(p)[0]


@pytest.mark.parametrize('star, half', [(False, False), (True, True)])
def test_subsidiary_grid_requires_owned_report_and_preserves_direct_indirect(star, half):
    s = report(half=half, star=star)
    rs = subsidiary_relations(ROOT, [s], defaultdict(list))
    assert len(rs) == 1 and rs[0]['direct_pct'] == '96.79' and rs[0]['indirect_pct'] == '3.21'
    assert rs[0]['as_of'] == ('2025-06-30' if half else '2025-12-31')


def test_blank_indirect_is_not_zero_and_invalid_percentage_not_admitted():
    rs = subsidiary_relations(ROOT, [report(pct='99.00 -')], defaultdict(list))
    assert rs[0]['indirect_pct'] == '-'
    assert not subsidiary_relations(ROOT, [report(pct='120.0 3.0')], defaultdict(list))


def test_fiscal_year_is_not_automatically_calendar_year_end():
    s = report(); s['source_metadata']['document_pages'][1]['text'] = '合并资产负债表\n2025年3月31日\n单位：人民币元'
    rs = subsidiary_relations(ROOT, [s], defaultdict(list))
    assert rs[0]['as_of'] == '2025-03-31'


def test_relationship_cutoff_not_invented_when_only_report_year_or_contents_available():
    s = report(); s['source_metadata']['document_pages'][1]['text'] = '目录\n合并资产负债表......10'
    assert not subsidiary_relations(ROOT, [s], defaultdict(list))


def test_wrong_issuer_and_generic_table_comention_are_not_relationship_proof():
    s = report(); s['source_metadata']['document_pages'][0]['text'] = '其他股份有限公司\n2025年年度报告'
    assert not recalls(build(s, notice()))
    s = report(); s['source_metadata']['document_pages'][2]['text'] = CHILD + ' 深圳 深圳 制造 人民币100元 96.79 3.21'
    assert not recalls(build(s, notice()))


def test_historical_recall_with_later_relationship_is_explicitly_retrospective():
    p = build(report(), notice(publication='2024-09-29', body='召回2021年3月2日至2022年9月29日期间生产的甲型汽车，共计40辆。\n本次召回范围内部分车辆可能发生短路，存在安全风险。\n' + CHILD + '将免费更换部件。'))
    assert len(recalls(p)) == 1
    assert '事后' in recalls(p)[0]['relationship_timing']
    assert '事件当日关系未证' in render_risk_register(p)


def test_research_cutoff_excludes_future_notice_and_future_relationship():
    assert not recalls(build(report(), notice(), intake={'as_of_date': '2026-09-17'}))
    assert not recalls(build(report(year=2027), notice(), intake={'as_of_date': '2026-10-14'}))


def test_future_financial_statement_and_later_exchange_release_do_not_leak_into_risk():
    s = report(year=2027)
    s['source_metadata']['document_pages'].append({'page': 30, 'text': '本公司截至2027年12月31日尚有余额为人民币1,000万元的应付票据到期未付。'})
    s['content'] += '\n' + s['source_metadata']['document_pages'][-1]['text']
    p = build(s, intake={'as_of_date': '2026-10-14'})
    assert not p['entries'] and p['diagnostic']['filters']['records_after_research_cutoff'] >= 1
    assert p['post_cutoff_observations']
    s = report(); s['url'] = 'https://www.hkexnews.hk/listedco/listconews/sehk/2026/0422/report.pdf'
    rows=subsidiary_relations(ROOT,[s],defaultdict(list),as_of='2026-01-01')
    assert rows and all(r['time_context']['post_cutoff_publication_hint'] and not r['time_context']['publication_date'] for r in rows)


def test_recent_h1_relation_selected_without_claiming_event_date_unchanged():
    p = build(report(), report(year=2026, half=True, star=True), notice())
    assert recalls(p)[0]['relationship']['as_of'] == '2026-06-30'
    assert '公告日股权未变化' in render_risk_register(p)


@pytest.mark.parametrize('status', ['failed', 'blocked_or_challenge', 'wrong_page_or_homepage', 'fetch_timeout'])
def test_failed_or_wrong_page_never_becomes_no_recall_or_event(status):
    s = notice(owner=ROOT); s['source_metadata']['fetch_status'] = status
    p = build(s)
    assert not recalls(p) and p['overall_score'] is None
    assert p['coverage'][0]['state'] == 'not_usable_primary_notice'


def test_search_snippet_and_homepage_even_http200_are_not_original_notices():
    s = notice(owner=ROOT); s['source_metadata']['content_kind'] = 'search_summary'
    assert not recalls(build(s))
    s = notice(owner=ROOT); s['source_metadata']['target_article_matched'] = False
    assert not recalls(build(s))


def test_primary_web_reader_cache_is_distinguished_from_direct_403():
    s = notice(owner=ROOT)
    s['source_metadata'].update(acquisition_method='web_reader_primary_page_cache', direct_http_fetch_status=403)
    p = build(s)
    assert recalls(p)[0]['acquisition_method'] == 'web_reader_primary_page_cache'


def test_notice_date_wins_over_portal_index_and_quantity_not_annual_sales():
    s = notice(owner=ROOT); s['source_metadata']['publication_date'] = '2026-09-24'
    r = recalls(build(s))[0]
    assert r['publication_date'] == r['effective_date'] == '2026-09-18'
    assert r['scope_parts'][0]['reported_quantity'] == 40
    assert r['scope_parts'][0]['production_from'] == '2021-03-02'
    assert r['defect_quote'].endswith('起火风险。')
    assert '事故' not in r['fact']


def multi_notice():
    body = ('一、' + CHILD + '\n召回编号S2026M0116V：自2026年10月1日起，召回2021年3月2日至2022年9月29日生产的甲型，共计40辆；2022年10月1日至2023年1月2日生产的乙型，共计12辆。\n'
            '二、' + OTHER + '\n召回编号S2026M0117V：自2026年10月1日起，召回2021年1月1日至2022年1月1日期间生产的丙型，共计8辆。\n'
            '本次召回范围内的车辆，限位垫可能脱落，造成制动灯常亮，存在安全隐患。\n'
            + CHILD + '、' + OTHER + '将免费更换改善后的限位垫。')
    return notice(owner=CHILD + '、' + OTHER, body=body)


def test_multiple_manufacturers_shared_defect_and_three_model_rows_not_summed():
    p = build(report(), report(child=OTHER, year=2024), multi_notice())
    rs = recalls(p)
    assert len(rs) == 2 and len(rs[0]['scope_parts']) == 2
    assert all(r['effective_date'] == '2026-10-01' for r in rs)
    text = render_risk_register(p)
    assert text.count('潜在缺陷及后果（原文）') == 1
    assert '40辆' in text and '12辆' in text and '8辆' in text and '60辆' not in text
    assert '制动失效' not in text


def test_separate_campaigns_do_not_share_the_wrong_defect_or_investigation():
    a = '召回编号S2026M0116V：自即日起，召回2021年1月1日至2022年1月1日生产的甲型，共计40辆。\n本次召回范围内部分车辆存在起火风险。\n本次召回活动是在国家市场监督管理总局启动缺陷调查情况下开展的。' + CHILD + '将免费更新软件。'
    b = '召回编号S2026M0117V：自即日起，召回2022年1月1日至2023年1月1日生产的乙型，共计12辆。\n本次召回范围内部分车辆存在密封不足。\n' + CHILD + '将免费补强密封。'
    s = notice(body='一、' + a + '\n二、' + b)
    rs = recalls(build(report(), s))
    assert len(rs) == 2 and rs[0]['under_defect_investigation']
    assert not rs[1]['under_defect_investigation'] and '起火' not in rs[1]['defect_quote']


def test_unshown_recall_number_is_null_not_fabricated():
    s = notice(owner=ROOT); s['content'] = s['content'].replace('召回编号S2026M0116V：', '')
    assert recalls(build(s))[0]['recall_number'] is None


def test_impossible_future_production_period_not_admitted():
    s = notice(owner=ROOT); s['content'] = s['content'].replace('2022年9月29日', '2028年9月29日')
    assert not recalls(build(s))


def test_shared_total_across_two_production_periods_is_a_manual_gap_not_wrong_assignment():
    s = notice(owner=ROOT, body='召回2021年1月1日至2022年1月1日期间生产的甲型以及2022年2月1日至2023年2月1日期间生产的乙型，共计40辆。\n本次召回范围内部分车辆存在起火风险。\n' + ROOT + '将免费更换部件。')
    p = build(s)
    assert not recalls(p)
    assert p['coverage'][0]['state'] == 'recall_body_requires_manual_scope_review'


def test_unproven_shared_remedy_does_not_assign_defect_to_first_manufacturer():
    s = multi_notice(); s['content'] = s['content'].replace(CHILD + '、' + OTHER + '将免费', OTHER + '将免费')
    parsed, _ = recall_events(s, source_anchor(s, defaultdict(list)))
    assert len(parsed) == 1 and parsed[0]['entity'] == OTHER


def test_unknown_sector_not_clearance_and_verified_related_events_still_admitted():
    p = build(report(), notice(), industry='新能源汽车')
    assert p['active_template_sectors'] == ['新能源行业']
    assert len(recalls(p)) == 1
    consumer = next(i for i in p['checklist'] if i['id'] == 'CON-07')
    assert consumer['state'] == 'outside_declared_sector_scope'
    assert not consumer['entry_ids']


@pytest.mark.parametrize('industry', ['办公协同软件', '调味原料', '精密运动控制', '海洋工程服务'])
def test_unmapped_declared_industry_cannot_exclude_sector_checks(industry):
    package = build_risk_register({'facts': []}, '远山实业有限公司', industry=industry)
    assert not package['active_template_sectors']
    states = package['diagnostic']['checklist_states']
    assert states.get('requires_sector_confirmation', 0) > 0
    assert not states.get('outside_declared_sector_scope')
    assert sum(states.values()) == 75


def test_consumer_quality_question_links_event_but_not_parameter_fraud():
    p = build(notice(owner=ROOT), industry='消费品家电')
    assert next(i for i in p['checklist'] if i['id'] == 'CON-07')['entry_ids']
    assert next(i for i in p['checklist'] if i['id'] == 'OPS-07')['state'] == 'requires_event_evidence'


def test_template_and_60_plus_model_claims_do_not_establish_events_or_score():
    n = notice(owner=ROOT)
    facts = [card(n, fact='权威来源确认管理失效、造假，风险95分。') for _ in range(80)]
    p = build(n, facts=facts)
    assert len(recalls(p)) == 1 and len(p['checklist']) == 75
    assert p['overall_score'] is None and all(d['score'] is None for d in p['dimensions'])
    assert '95分' not in render_risk_register(p)
    assert not any(e['kind'] == 'fraud' for e in p['entries'])


def test_company_workflow_uses_originals_without_model_or_old_normalizers():
    from research_workflow import ResearchWorkflow
    w = ResearchWorkflow.__new__(ResearchWorkflow)
    def forbidden(*a, **kw):
        raise AssertionError('legacy model scoring must not run')
    w._invoke = w._normalize_company_risk_evidence = w._normalize_risk_unknowns = forbidden
    s = notice(owner=ROOT)
    project = SimpleNamespace(target_type='company', target_name=ROOT, industry='制造', sources=[s])
    r = json.loads(w.assess_risk(project, json.dumps({'facts': []})))
    from report_agents.company_risk_register import VERSION
    assert r['version'] == VERSION and len(r['entries']) == 1


def test_person_and_industry_risk_paths_keep_their_own_model_dispatch():
    from research_workflow import ResearchWorkflow
    for kind in ('person', 'industry'):
        calls = []
        w = ResearchWorkflow.__new__(ResearchWorkflow)
        w._invoke = lambda agent, prompt, **kw: calls.append(('person',agent)) or json.dumps({'dimensions': [], 'overall_score': None})
        w._invoke_industry_risk = lambda agent, prompt, **kw: calls.append(('industry',agent)) or json.dumps({'dimensions': [], 'overall_score': None})
        p = SimpleNamespace(target_type=kind, title='测试', target_name='独立对象', industry='测试', sources=[])
        result = json.loads(w.assess_risk(p, '{}'))
        assert [call[0] for call in calls] == ([] if kind == 'person' else ['industry'])
        assert not hasattr(p, 'company_risk_register_package')
        if kind == 'person':
            assert result['overall_score'] is None and len(result['dimensions']) == 17


def judicial_row(**kw):
    return {'kind': 'disclosed_case', 'evidence_id': 'E-000000000001', 'evidence_ids': ['E-000000000001'],
            'source_url': 'https://www.hkexnews.hk/case.pdf', 'source_title': '年报', 'case_description': '甲公司与乙公司合同纠纷',
            'amount': '100万元', 'stage': '执行中', 'result': '乙方向甲方赔偿', 'execution': '乙方暂无财产可供执行',
            'period': '2025年年度报告', 'fact': '原件具体案件及角色', **kw}


def test_recovery_obstacle_is_case_specific_and_latest_exact_case_preferred():
    rows = [judicial_row(case_description='1.甲公司与乙公司合同纠纷'),
            judicial_row(period='2026年半年度报告')]
    es = _judicial_entries(rows)
    assert len(es) == 1 and es[0]['kind'] == 'recovery_obstacle'
    assert es[0]['fact_record']['period'] == '2026年半年度报告'
    assert '追偿方不据此变成失信被执行人' in es[0]['assessment']


def test_different_claim_amounts_not_collapsed_and_scan_counts_not_adverse_judgments():
    es = _judicial_entries([judicial_row(), judicial_row(amount='200万元'), judicial_row(kind='scan')])
    assert len(es) == 2


def test_labour_notice_does_not_imply_illegal_employment_or_loss():
    es = _judicial_entries([judicial_row(kind='labour', case_number='测试仲案2025号')])
    assert es[0]['state'] == 'procedure_pending'
    assert '尚不能据公告认定违法用工' in es[0]['assessment']


def test_writer_and_audit_index_resolve_event_recovered_without_any_fact_card():
    from report_agents.company_report_agent import CompanyReportAgent
    from research_workflow import ResearchWorkflow
    p = build(notice(owner=ROOT))
    project = SimpleNamespace(target_type='company', target_name=ROOT, company_risk_register_package=p)
    t = CompanyReportAgent()._write_risk_register(project, p, lambda *a, **kw: None)
    assert not project.company_risk_register_diagnostic['degraded']
    indexed = ResearchWorkflow.__new__(ResearchWorkflow)._append_company_claim_evidence_index(
        project, t + '\n\n## 13. 信息来源\n\n## 14. 后续研究建议\n待核验。', [],
        total_traceable_sources=1, eligible_company_sources=1)
    assert '第十一章原文核对' in indexed and 'samr.gov.cn/recall/1.html' in indexed


def test_checked_risk_chapter_is_restored_after_unfounded_editor_rewrite(monkeypatch):
    from report_agents.company_report_agent import CompanyReportAgent
    s = notice(owner=ROOT)
    project = SimpleNamespace(target_name=ROOT, target_type='company', title=ROOT, industry='制造', description='', sources=[s])
    agent = CompanyReportAgent()
    monkeypatch.setattr(agent, '_write_section', lambda *a, **kw: '')
    monkeypatch.setattr(agent, '_write_summary', lambda *a, **kw: '## 1. 摘要\n摘要。')
    monkeypatch.setenv('COMPANY_REPORT_EDITOR_ENABLED', 'true')
    monkeypatch.setattr(agent, '_edit_batched', lambda *a, **kw: '\n'.join(
        f'## {i}. 标题\n' + ('无召回，已确认低风险。[E-FFFFFFFFFFFF]' if i == 11 else '待核验。') for i in range(1, 15)))
    text = agent.generate(project, '{"facts":[]}', '{}', lambda *a, **kw: '', lambda s, n: s[:n], lambda *a, **kw: None)
    chapter = text.split('## 11.')[1].split('## 12.')[0]
    assert '40辆' in chapter and '无召回，已确认低风险' not in chapter and 'FFFFFFFFFFFF' not in chapter


def test_empty_chapter_detail_survives_legacy_marker_pass():
    from report_agents.company_report_agent import CompanyReportAgent
    p = build()
    text = CompanyReportAgent._ensure_section_evidence_markers(render_risk_register(p), {11: []})
    assert '75个原始词条' in text and '当前召回/司法材料' in text


def test_empty_packet_is_degraded_and_unknown_does_not_masquerade_as_acceptance():
    p = build()
    assert risk_register_errors(render_risk_register(p), p)
    assert p['risk_level'] == 'unknown' and not p['entries']


def test_tampered_checklist_and_orphan_evidence_are_rejected():
    p = build(notice(owner=ROOT)); p['checklist'].pop()
    errors = risk_register_errors(render_risk_register(p) + '[E-FFFFFFFFFFFF]', p)
    assert len(errors) == 2


def test_discovery_is_bounded_and_only_uses_proven_manufacturers():
    seen = set(); ss = [report(), notice()]
    qs = recall_discovery_queries(ss, ROOT, seen)
    assert {q['recall_entity'] for q in qs} == {ROOT, CHILD}
    assert all(q['include_domains'] == ['samr.gov.cn', 'samrdprc.org.cn'] for q in qs)
    assert next(q for q in qs if q['recall_entity'] == CHILD)['recall_relationship_source'] == ss[0]['url']
    assert not recall_discovery_queries(ss, ROOT, seen)
    assert len(recall_discovery_queries([notice()], ROOT)) == 1


def test_discovery_does_not_search_a_co_mentioned_or_investment_vehicle_as_manufacturer():
    s = report(); s['source_metadata']['document_pages'][2]['text'] = s['source_metadata']['document_pages'][2]['text'].replace(' 制造 ', ' 投资控股 ')
    assert len(recall_discovery_queries([s], ROOT)) == 1
    # An actual primary recall notice independently identifies a manufacturer
    # (which may legally be an importer investment company).
    assert len(recall_discovery_queries([s, notice()], ROOT)) == 2


@pytest.mark.parametrize('name', ['星河精密股份有限公司', '青禾食品有限公司', 'Northstar Robotics Limited'])
def test_no_target_company_constant_in_generic_builder(name):
    p = build(notice(owner=name), target=name)
    text = render_risk_register(p)
    # The current Chinese primary parser handles legal Chinese manufacturers;
    # unparsed foreign notices remain a review gap rather than an invented event.
    if name.endswith('有限公司'):
        assert len(recalls(p)) == 1
    assert '比亚迪' not in text and '青禾制造股份有限公司' not in text


def test_risk_post_balance_sheet_bond_does_not_adjust_period_end_cash():
    from report_agents.company_risk_register import subsequent_debt_funding_entries

    title=ROOT+'关于科技创新债券发行结果的公告'
    text=(ROOT+'\n'+title+'\n近日，公司发行了2026年度第一期科技创新债券，发行总额为人民币5亿元，'
          '募集资金已于2026年10月10日到账。\n债券期限 5 年\n票面利率 1.98%')
    original={'title':title,'url':'https://static.cninfo.com.cn/finalpage/2026-10-11/120000.PDF',
              'content':text,'source_metadata':{'document_pages':[{'page':1,'text':text}]}}
    interim={'fact_record':{'cutoff':'2026-09-30'}}
    entry,=subsequent_debt_funding_entries(ROOT,[original],{},interim,'2026-10-12')
    assert '2026-10-10到账' in entry['fact_record']['fact']
    assert '期限5年、票面利率1.98%' in entry['fact_record']['fact']
    assert '期末余额按原报告列示' in entry['assessment']
    assert not list(subsequent_debt_funding_entries(ROOT,[original],{},interim,'2026-10-10'))
    assert not list(subsequent_debt_funding_entries(ROOT,[original],{},{'fact_record':{'cutoff':'2026-10-10'}},'2026-10-12'))
