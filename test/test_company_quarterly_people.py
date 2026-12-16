from report_agents.company_quarterly_people import (
    project_quarterly_workforce,
    quarterly_workforce_sources,
    replayed_quarterly_headcount,
    verified_quarterly_history,
)
from report_agents.company_source_review import evidence_id


def test_quarterly_workforce_accepts_issuer_display_title_with_official_cover():
    target = '样例软件股份有限公司'
    title = target + '2026年第三季度报告'
    body = ('员工与组织发展情况\n公司持续完善人才体系建设。'
            '截至报告期末，公司员工数量为3,701人，比2026年初减少50人。')
    source = {
        'title': target+'：公司 2026 年第三季度报告',
        'url': 'https://static.cninfo.com.cn/finalpage/2026-10-31/sample.pdf',
        'content': title+'\n'+body,
        'source_metadata': {'document_pages': [{'page': 1, 'text': title}, {'page': 9, 'text': body}]},
    }
    row=quarterly_workforce_sources([source],target,'2026-11-01')[evidence_id(source)]
    assert row['count']=='3,701' and row['delta']=='-50' and row['page']==9
    assert quarterly_workforce_sources([source],target,'2026-10-30')=={}


def test_quarterly_workforce_binds_cited_copy_to_the_same_original_page_and_replays():
    target = '样例软件股份有限公司'
    title = target + '2025年第三季度报告'
    text = (
        '员工与组织发展情况\n报告期内，公司持续优化人员结构，升级人才发展体系，加强干部梯队建设，'
        '人员规模保持稳定。截至报告期末，公司员工数量为1,050人，比2025年初减少100人。'
    )
    original = {
        'title': title, 'url': 'https://static.cninfo.com.cn/finalpage/2025-10-30/sample.pdf',
        'content': title + '\n' + text,
        'source_metadata': {'document_pages': [{'page': 1, 'text': title}, {'page': 9, 'text': text}]},
    }
    copy = {**original, 'url': 'https://filings.example.com/current-quarter.pdf'}
    copy_id, original_id = map(evidence_id,(copy,original))
    draft = (
        '截至2025年9月30日，公司披露员工总数1,050人，较2025年初减少100人。'
        '三季报同时称，公司持续优化人员结构、升级人才发展体系并加强干部梯队建设，人员规模“保持稳定”。'
        '这一表述与期末人数的净变化应一并理解。公开资料未分拆离职、招聘及组织范围变动各自的影响。'
        f'[{copy_id}]'
    )
    legacy = (
        f'根据{target}2025年第三季度报告披露，报告期内公司持续优化人员结构，升级人才发展体系，并加强干部梯队建设。'
        '截至2025年9月30日（报告期末），公司员工数量为1,050人，较2025年初减少100人，官方表述称人员规模保持稳定。'
    )
    args = (target,[copy,original],'2025-11-01')
    updated, prior = project_quarterly_workforce(draft,*args)
    assert prior == [draft]
    assert f'三季报 PDF 第 9 页）。[{original_id}]' in updated
    assert '净减少100人' in updated and '未分别列示离职、招聘和组织范围变动' in updated
    assert project_quarterly_workforce(updated,*args) == (updated,[])
    assert project_quarterly_workforce(legacy,*args) == (updated,[legacy])
    assert project_quarterly_workforce(draft.replace('2025年初','2024年初'),*args)[1] == []
    assert project_quarterly_workforce(draft,target,[copy,original],'2025-10-15') == (draft,[])
    assert replayed_quarterly_headcount(updated,[legacy],target,[copy,original],{original_id},'2025-11-01') == {legacy:updated}
    assert replayed_quarterly_headcount(updated,[legacy],target,[copy,original],{copy_id},'2025-11-01') == {}
    assert replayed_quarterly_headcount(updated.replace('净减少100人','净减少99人'),[legacy],target,
                                       [original],{original_id},'2025-11-01') == {}

    assert verified_quarterly_history(updated,[{'chapter': 8, 'text': legacy}],target,
                                    [original],{original_id},'2025-11-01') == [legacy]


def test_q1_stock_count_uses_original_page_only_when_cited_copy_matches():
    target = '样例软件股份有限公司'
    title = target + '2026年第一季度报告'
    text = (
        '员工与组织发展情况报告期内，公司优化内部培训。'
        '截至报告期末，公司员工数量为3,701人，比2026年初增加50人。'
    )
    metadata = {'document_pages': [{'page': 1, 'text': title}, {'page': 7, 'text': text}]}
    original = {'title': title, 'url': 'https://static.cninfo.com.cn/finalpage/2026-04-25/sample.pdf',
                'content': text, 'source_metadata': metadata}
    copy = {**original, 'url': 'https://filings.example.com/copy.pdf'}
    original_id, copy_id = map(evidence_id, (original,copy))
    header = '| 披露时点 | 公司员工总数 | 较年初净变动 | 原件 |\n| --- | --- | --- | --- |\n'
    row = f'| 2026年3月31日 | 3,701人 | +50人 | [{copy_id}] |'
    draft = header + row
    updated, archive = project_quarterly_workforce(draft,target,[copy,original],'2026-04-30')
    assert updated == header + f'| 2026年3月31日 | 3,701人 | +50人 | 一季报 PDF 第 7 页 [{original_id}] |'
    assert archive == [row]
    copied_wrong_action = {'document_pages': [metadata['document_pages'][0],
                                             {'page': 7, 'text': text.replace('培训','招聘')}]}
    assert project_quarterly_workforce(draft,target,[{**copy,'source_metadata':copied_wrong_action},original],
                                      '2026-04-30') == (draft,[])
