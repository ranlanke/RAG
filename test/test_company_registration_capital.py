from report_agents.company_financial_review import align_registration_vote, registration_capital_approval
from report_agents.company_registration_capital import project_primary_capital
from report_agents.company_source_review import evidence_id


def test_primary_capital_replays_normal_and_resumed_reports_with_distinct_bases():
    issuer = '样例软件股份有限公司'
    meeting = '2024年年度股东大会'

    def filing(title, published, key, contents):
        return {
            'title': issuer+title, 'url':f'https://static.cninfo.com.cn/finalpage/{published}/{key}.PDF',
            'content':'\n'.join(contents),
            'source_metadata':{'document_pages':[{'page':i,'text':text} for i,text in enumerate(contents,1)]},
        }

    board_title = '董事会决议公告（更新版）'
    board = filing(board_title,'2025-03-29','board',[
        issuer+board_title,
        '《公司关于变更注册资本的议案》公司登记的注册资本为125,000,000元，'
        '拟变更注册资本变更为120,000,000元。公司将同步修订章程。该议案将提交公司2024年年度股东大会审议。',
    ])
    vote_title = meeting+'决议公告'
    vote = filing(vote_title,'2025-04-19','vote',[
        issuer+vote_title+'股东大会召开的时间：2025年4月18日',
        '议案名称：《公司关于变更注册资本的议案》审议结果：通过',
    ])
    packet = filing(meeting+'会议资料','2025-04-11','packet',[
        issuer+meeting+'会议资料',
        issuer+'关于变更注册资本的议案公司登记的注册资本为125,000,000元，注册资本变更为120,000,000元。请审议。',
        issuer+'关于修订《公司章程》的议案原条款：第五条 公司注册资本为人民币122,000,000元。'
        '修订为：第五条 公司注册资本为人民币120,000,000元。',
    ])
    charter = filing('章程','2025-05-01','charter',[issuer+'章程',
                       '第三条 公司注册名称：'+issuer+'第五条 公司注册资本为人民币120,000,000元。'])
    sources = [board,vote,packet,charter]
    eids = {evidence_id(s) for s in sources}
    heading = '### 主体工商信息表\n\n| 字段 | 登记记录 | 来源 |\n| --- | --- | --- |\n'
    rows = '| 注册资本 | 12,000万元 | 登记信息 |\n| 注册资本 | 12,500万元 | 旧公告 |\n'
    section = heading + rows + '\n### 其他信息\n\n原有分析。\n'
    cutoff = '2025-05-10'

    seeded, _ = project_primary_capital(section,issuer,sources,cutoff,seed=True)
    assert all(f'[{eid}]' in seeded for eid in eids)
    decision = registration_capital_approval(sources,issuer,eids,cutoff)
    merged, _ = align_registration_vote(seeded,2,decision)
    final, _ = project_primary_capital(merged,issuer,sources,cutoff,index=eids)
    assert final.count('| 注册资本 |') == 1
    assert '12,500万元（董事会决议 PDF 第 2 页）' in final
    assert '原章程金额为122,000,000元' in final and '章程列示注册资本为120,000,000元' in final
    assert '确切工商变更办结日仍待登记原件确认' in final
    assert '原有分析。' in final and '董事会提出变更登记资本' not in final
    assert project_primary_capital(final,issuer,sources,cutoff,index=eids) == (final,[])
    assert project_primary_capital(merged,issuer,sources,cutoff,index=eids-{evidence_id(charter)}) == (merged,[])
    assert project_primary_capital(section,issuer,sources,'2025-04-30',seed=True) == (section,[])
