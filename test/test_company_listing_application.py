import json
from types import SimpleNamespace

import pytest

from report_agents.company_listing_application import add_application_evidence


ISSUER = '样例软件股份有限公司'
URL = 'https://www1.hkexnews.hk/app/sehk/2026/108737/documents/sehk26071500937_c.pdf'
SECTIONS = {
    5: '## 5. 行业\n\n### 同业对标\n\n原有判断。\n\n### 本章小结\n\n结论。',
    8: '## 8. 人员\n\n### 销售/研发/技术等核心岗位人员流失情况\n\n原有判断。\n\n### 本章小结\n\n结论。',
    12: '## 12. 综合评估\n\n原文。',
}


@pytest.fixture
def source():
    pages = [
        (1, '本申请版本为草拟本\n' + ISSUER),
        (18, '中国企业软件及服务市场竞争格局以2025年收入计，'),
        (19, '排名 公司 收入 市场占有率\n人民币十亿元\n1 .... 本公司 1.1 4.1% 7\n2 .... 公司A 1.0 3.7% 5'),
        (20, '我们已委聘某市场研究机构对我们经营所在市场开展分析并编制行业报告'),
        (49, '截至2026年3月31日按职能划分的全职雇员人数\n职能 雇员人数 占总人数的 %\n'
             '研发 .... 60 60\n销售 .... 40 40\n总计 .... 100 100'),
        (50, '此项人力调整主要影响研发及销售等职能部门的雇员'),
    ]
    return SimpleNamespace(url=URL, title=ISSUER+'上市申请稿', content='\n'.join(text for _, text in pages),
                           source_metadata={'document_pages': [{'page': n, 'text': text} for n, text in pages]})


def test_application_fills_only_matching_sections_and_is_idempotent(source):
    result = add_application_evidence(SECTIONS, ISSUER, [source], '2026-07-15')
    assert result[12] == SECTIONS[12]
    assert 'PDF 第 19 页' in result[5] and 'PDF 第 20 页' in result[5]
    assert '| 2 | 公司A | 1.0 | 3.7% |' in result[5]
    assert 'PDF 第 49 页' in result[8] and 'PDF 第 50 页' in result[8]
    assert '期末在岗人数' in result[8]
    assert '若公开资料中仍未取得分职能离职数据' in result[8]
    assert '后续访谈可核对同期离职人数、统计分母、人员范围及计算口径' in result[8]
    assert all(text.count('原有判断。') == 1 and text.count('结论。') == 1 for text in (result[5], result[8]))
    assert add_application_evidence(result, ISSUER, [source, source], '2026-07-15') == result
    assert add_application_evidence(result, ISSUER, [source], '2026-07-14') == SECTIONS


@pytest.mark.parametrize('url,issuer,cutoff,content_kind', [
    ('https://example.org/app/sehk/2026/108737/documents/sehk26071500937_c.pdf', ISSUER, '2026-07-15', ''),
    ('https://[malformed', ISSUER, '2026-07-15', ''),
    (URL, '另一家软件股份有限公司', '2026-07-15', ''),
    (URL, ISSUER, '2026-07-14', ''),
    (URL, ISSUER, '2026-07-15', 'search_summary'),
])
def test_application_requires_public_issuer_original(source, url, issuer, cutoff, content_kind):
    source.url = url
    source.source_metadata['content_kind'] = content_kind
    assert add_application_evidence(SECTIONS, issuer, [source], cutoff) == SECTIONS


def test_application_excludes_inconsistent_or_unreadable_tables(source):
    pages = {page['page']: page for page in source.source_metadata['document_pages']}
    pages[19]['native_text_issue'] = 'low_text_quality'
    pages[49]['text'] = pages[49]['text'].replace('销售 .... 40', '销售 .... 39')
    assert add_application_evidence(SECTIONS, ISSUER, [source], '2026-07-15') == SECTIONS


def test_assessment_market_receipt_binds_amount_scope_and_commission_to_originals(source):
    from company_flow_state import CompanyFlowLimit
    from report_agents.company_delivery_contract import _replaced_legacy_competition_review
    from report_agents.company_delivery_review import _market_specialist_job, review_delivery_delta
    from report_agents.company_reputation import project_assessment_market_scope, verified_assessment_market_block
    from report_agents.company_source_review import evidence_id

    annual_title=ISSUER+'2025年年度报告'
    claim='据 IDC 及赛迪顾问报告显示，公司位居全球企业级应用软件市场第九位，蝉联中国企业级应用软件市场第一位。'
    annual=SimpleNamespace(
        id=2,url='https://static.cninfo.com.cn/finalpage/2026-04-18/1220000000.PDF',
        title=annual_title,content=annual_title+'\n'+claim,
        source_metadata={'document_pages':[{'page':1,'text':annual_title},{'page':22,'text':claim}]})
    annual_id=evidence_id(annual)
    source.id = 1
    listing_id=evidence_id(source)
    known={annual_id,listing_id}
    heading='## 12. 综合评估\n\n### 竞争位置的证据边界\n\n'
    section=heading+f'公司定期报告转引IDC和赛迪顾问对企业级应用软件市场的排名。[{annual_id}]'
    updated,previous=project_assessment_market_scope(section,ISSUER,[annual,source],'2026-07-15',indexed_ids=known)
    assert len(previous)==1
    paragraph=updated.removeprefix(heading)
    assert '口径内收入11亿元、市场份额4.1%' in paragraph
    assert '发行人委托某市场研究机构' in paragraph
    assert verified_assessment_market_block(paragraph,ISSUER,[annual,source],'2026-07-15',known)
    assert not verified_assessment_market_block(paragraph.replace('4.1%','4.2%'),ISSUER,[annual,source],'2026-07-15',known)
    assert not verified_assessment_market_block(paragraph,ISSUER,[annual,source],'2026-07-14',known)
    assert not verified_assessment_market_block(paragraph,ISSUER,[annual,source],'2026-07-15',{annual_id})
    assert project_assessment_market_scope(updated,ISSUER,[annual,source],'2026-07-15',indexed_ids=known)==(updated,[])

    sections = {12:updated, 13:'## 13. 来源\n\n'+f'| {annual_id} | 12 | 年报 |\n| {listing_id} | 12 | 申请稿 |'}
    qualitative = {'errors':['qualitative_review_rejected'],'findings':[{'id':'business'}],
                   'batches':[{'review':{'findings':[{'id':'business','status':'supported'},
                                                     {'id':'competition','status':'reject'}]}}]}
    project = SimpleNamespace(target_name=ISSUER, sources=[annual,source],
                              company_research_intake={'as_of_date':'2026-07-15'},
                              company_qualitative_assessment_package=qualitative)
    floor = {'status':'failed','issues':[]}
    assert not _replaced_legacy_competition_review(project,sections,qualitative,floor,updated)
    native_plan = review_delivery_delta(project,sections,{},None,chapter_numbers={12},plan_only=True)
    assert any(row['kind']=='assessment_market_originals' for row in native_plan['receipts'])
    assert not _replaced_legacy_competition_review(project,sections,qualitative,
                                                  {**floor,'receipts':native_plan['receipts']},updated)

    _, _, _, role, prompt, _ = _market_specialist_job(project,sections)
    cached = {'answer':json.dumps({'status':'pass','issues':[]})}
    project._company_flow_journal = SimpleNamespace(
        model_response=lambda r,p,**kwargs: cached if (r,p)==(role,prompt) else None)
    plan = review_delivery_delta(project,sections,{},lambda *args: pytest.fail('unexpected paid request'),
                                 chapter_numbers={12},plan_only=True)
    specialist, = [r for r in plan['receipts'] if r['kind']=='assessment_market_specialist']
    assert specialist['replayed_from_checkpoint']
    assert plan['status']=='planned' and plan['requests']
    partial_review = {**floor,'receipts':plan['receipts']}
    assert _replaced_legacy_competition_review(project,sections,qualitative,partial_review,updated)
    malformed_review = {**floor,'receipts':[{**specialist,'checks':[None]}]}
    assert not _replaced_legacy_competition_review(project,sections,qualitative,malformed_review,updated)
    modified = {**sections,12:updated.replace('4.1%','4.2%')}
    assert not _replaced_legacy_competition_review(project,modified,qualitative,partial_review,modified[12])
    assert not _replaced_legacy_competition_review(project,sections,
        {**qualitative,'findings':[]},partial_review,updated)

    def stop_dispatch(*args, **kwargs):
        raise CompanyFlowLimit('company_flow_chapter_calls_limit')

    saved = []
    project._company_flow_journal.preflight_model_calls = stop_dispatch
    with pytest.raises(CompanyFlowLimit,match='company_flow_chapter_calls_limit'):
        review_delivery_delta(project,sections,{},lambda *args: pytest.fail('unexpected paid request'),
                              chapter_numbers={12},receipt_callback=saved.append)
    assert specialist in saved
    project._company_flow_journal = SimpleNamespace()
    resumed = review_delivery_delta(project,sections,{},None,chapter_numbers={12},
                                    previous={'receipts':saved},plan_only=True)
    retained, = [r for r in resumed['receipts'] if r['kind']=='assessment_market_specialist']
    assert retained == {**specialist,'reused':True} and resumed['requests']

    annual.source_metadata['document_pages'][1]['text'] += '\n新增披露文字。'
    assert not _replaced_legacy_competition_review(project,sections,qualitative,partial_review,updated)
