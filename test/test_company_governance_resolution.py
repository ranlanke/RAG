from report_agents.company_governance_resolution import reconcile_governance_votes
from report_agents.company_risk_register import source_anchor


def test_subsidiary_holding_columns_bind_the_report_period_and_archive():
    from report_agents.company_governance_resolution import project_subsidiary_holding_columns
    from report_agents.company_source_review import evidence_id

    parent = '青禾食品股份有限公司'
    first = '青禾运营服务有限公司'
    second = '青禾软件有限公司'
    pages = [
        {'page':1,'text':parent+'2025年半年度报告'},
        {'page':20,'text':'持股比例(%) 取得方式 直接 间接'},
        {'page':21,'text':first+'(以下简称“青禾运营”) 北京市 服务业 65.45 34.55 通过设立或投资等方式取得'},
        {'page':22,'text':second+'(以下简称“青禾软件”) 北京市 软件业 90 10 通过设立或投资等方式取得'},
    ]
    source = {'title':parent+'2025年半年度报告','url':'https://static.cninfo.com.cn/finalpage/2025-08-27/a.pdf',
              'content':'\n'.join(p['text'] for p in pages),'source_metadata':{'document_pages':pages}}
    mismatched = {**source,'url':'https://static.cninfo.com.cn/finalpage/2026-08-27/b.pdf'}
    text = (f'根据{parent}2025年半年度报告披露的子公司权益结构，公司列示了持股比例。\n\n'
            f'此外，{first}（简称“青禾运营”）的直接持股比例为65.45%，间接持股比例为34.55%'
            f'（注：原文表格列示为直接65.45、间接34.55，通常合计超过100%可能涉及口径差异），'
            f'{second}（简称“青禾软件”）的直接持股比例为90%，间接持股比例为10%。'
            '这些数据显示母公司保持控制，但少数股东权益仍须跟进。')
    revised=project_subsidiary_holding_columns(text,parent,[mismatched,source],'2026-12-03')
    assert '直接和间接持股比例合计均为100%' in revised
    assert f'半年报 PDF 第 21 页）。[{evidence_id(source)}]' in revised
    assert evidence_id(mismatched) not in revised
    assert project_subsidiary_holding_columns(text,parent,[mismatched],'2026-12-03')==text


def test_company_vote_replaces_only_the_pending_status_for_the_same_agenda():
    name='青禾食品股份有限公司'
    title='第九届董事会第二十一次会议决议公告'
    board={'title':title,'url':'https://static.cninfo.com.cn/board.pdf','source_type':'filing',
           'content':name+'\n'+title+'\n本公司于2025年6月6日召开第九届董事会第二十一次会议。'
                     '议案：《关于取消公司监事会并修订〈'+name+'章程〉的议案》。'}
    vote_title='2025年第一次临时股东大会决议公告'
    heading=name+'\n'+vote_title+'\n股东大会召开的时间：2025年6月24日'
    result='议案名称：《关于取消公司监事会并修订〈'+name+'章程〉的议案》\n审议结果：通过'
    vote={'title':name+vote_title,'url':'https://static.cninfo.com.cn/vote.pdf','source_type':'filing',
          'content':heading+'\n'+result,
          'source_metadata':{'document_pages':[{'page':1,'text':heading},{'page':2,'text':result}]}}
    board_id=source_anchor(board,{})['evidence_id']
    vote_id=source_anchor(vote,{})['evidence_id']
    block=('公司董事会已经审议通过取消监事会并修订《公司章程》的议案，目前该议案尚需提交股东大会审议。'
           f'[{board_id}][{board_id}]\n\n另一项议案仍需提交股东大会审议。')
    revised=reconcile_governance_votes(block,name,[board,vote],'2025-07-01')
    assert f'。[{board_id}]该议案于2025年6月24日经股东大会审议通过（决议公告 PDF 第 2 页）。[{vote_id}]' in revised
    assert revised.count(board_id)==1 and '另一项议案仍需提交股东大会审议。' in revised
    assert reconcile_governance_votes(revised,name,[board,vote],'2025-07-01')==revised
    assert reconcile_governance_votes(block,name,[board,vote],'2025-06-20')==block
    later={**vote,'url':'https://static.cninfo.com.cn/finalpage/2025-06-25/vote.pdf'}
    assert reconcile_governance_votes(block,name,[board,later],'2025-06-24')==block
    ambiguous=block.replace('目前','另有一项融资议案，目前')
    assert reconcile_governance_votes(ambiguous,name,[board,vote],'2025-07-01')==ambiguous
    opposite={**vote,'source_metadata':{'document_pages':[{'page':1,'text':heading},
              {'page':2,'text':result.replace('：通过','：不通过')}]}}
    assert reconcile_governance_votes(block,name,[board,vote,opposite],'2025-07-01')==block

    listing='关于公司于境外公开发行股票（H 股）并在香港联合交易所有限公司主板上市的议案'
    h_board={**board,'content':board['content']+'\n《'+listing+'》'}
    h_vote={**vote,'source_metadata':{'document_pages':[{'page':1,'text':heading},
              {'page':5,'text':'议案名称：《'+listing+'》\n审议结果：通过'}]}}
    h_block=('公司董事会审议通过《'+listing+'》。目前该事项尚需提交股东大会审议，'
             '且需监管批准，尚未完成实际发行。\n\n['+board_id+']')
    h_revised=reconcile_governance_votes(h_block,name,[h_board,h_vote],'2025-07-01')
    assert h_revised==('公司董事会审议通过《'+listing+'》。该议案于2025年6月24日经股东大会审议通过'
                       f'（决议公告 PDF 第 5 页）[{vote_id}]，且需监管批准，尚未完成实际发行。\n\n[{board_id}]')
    assert reconcile_governance_votes(h_block,name,[h_board,vote],'2025-07-01')==h_block


def test_related_party_registry_shares_require_a_matching_original_and_cutoff():
    from report_agents.company_governance_resolution import qualify_related_party_holdings
    from report_agents.company_source_review import evidence_id

    company = '青禾食品股份有限公司'
    disclosure = '青禾物流股份有限公司关于预计2025年度日常关联交易的公告'
    row = (
        '| 主要股东构成 | 青禾投资有限公司持股26.83%；禾谷咨询有限公司持股11.42% | '
        'I-ABCDEF0123456789 |'
    )
    native = [
        {'page': 1, 'text': disclosure},
        {'page': 3, 'text': '公司名称 ' + company + ' 统一社会信用代码 91110000600001760P '
                            '股东构成 青禾投资有限公司持股26.83%，禾谷咨询'},
        {'page': 4, 'text': '有限公司持股11.42%。'},
    ]
    source = {'title': disclosure, 'url': 'https://static.cninfo.com.cn/finalpage/2025-03-29/example.pdf',
              'content': '\n'.join(page['text'] for page in native), 'source_metadata': {'document_pages': native}}
    eid = evidence_id(source)
    alias = {'I-ABCDEF0123456789': [eid]}
    result = qualify_related_party_holdings(row, company, [source], alias, '2025-03-29')
    assert '关联方资料（2025-03-29披露）' in result
    assert '持股统计日未单列。' in result and 'PDF 第 3 页[' + eid + ']' in result
    assert qualify_related_party_holdings(result, company, [source], alias, '2025-03-29') == result
    assert qualify_related_party_holdings(row, company, [source], {}, '2025-03-29') == row
    assert qualify_related_party_holdings(row, company, [source], alias, '2025-03-28') == row
    assert qualify_related_party_holdings(row, '其他股份有限公司', [source], alias, '2025-03-29') == row
    wrong_row = row.replace('11.42%', '11.47%')
    assert qualify_related_party_holdings(wrong_row, company, [source], alias, '2025-03-29') == wrong_row


def test_auditor_renewal_summary_reconciles_only_the_cited_proposal():
    name = '青禾食品股份有限公司'
    board = {'title':name+'第九届董事会第二十八次会议决议公告','url':'https://static.cninfo.com.cn/board.pdf',
             'content':name+'第九届董事会第二十八次会议决议公告。公司于 2026 年 4 月 16 日召开董事会。'
                            '会议通过《关于续聘会计师事务所的议案》。'}
    header = name+'\n2025年年度股东会决议公告\n股东会召开的时间：2026年5月8日'
    result = '议案名称：《公司关于续聘会计师事务所的议案》\n审议结果：通过'
    vote = {'title':name+'2025年年度股东会决议公告',
            'url':'https://static.cninfo.com.cn/finalpage/2026-05-09/vote.pdf',
            'content':header+'\n'+result,'source_metadata':{'document_pages':[
                {'page':1,'text':header},{'page':3,'text':result}]}}
    board_id=source_anchor(board,{})['evidence_id']
    vote_id=source_anchor(vote,{})['evidence_id']
    paragraph='2026年4月董事会审议了续聘议案，公告载明将提交年度股东会（PDF 第 2–3 页）。['+board_id+']'
    final=reconcile_governance_votes(paragraph,name,[board,vote],'2026-05-10')
    assert f'2026年5月8日股东会审议通过续聘会计师事务所议案（决议公告 PDF 第 3 页）。[{vote_id}]' in final
    assert board_id in final
    assert reconcile_governance_votes(paragraph,name,[board,vote],'2026-05-08')==paragraph
    assert reconcile_governance_votes(paragraph,name,[vote],'2026-05-10')==paragraph
    assert reconcile_governance_votes(final,name,[board,vote],'2026-05-10')==final
def test_dividend_payout_mix_uses_adopted_charter_and_distribution_denominator():
    from report_agents.company_interim_governance import project_dividend_charter_vote

    target='青禾食品股份有限公司'

    def filing(path, title, texts):
        return {'title':target+title,
                'url':f'https://static.cninfo.com.cn/finalpage/{path}.PDF',
                'content':texts[0], 'source_metadata':{'document_pages':[
                    {'page':n,'text':value} for n,value in enumerate(texts,1)]}}

    charter=filing('2026-04-18/charter','章程',[
        target+'章程',
        '第一百八十六条公司董事会应当综合考虑发展阶段，提出差异化的现金分红政策：'
        '成熟期且无重大资金支出安排80%；成熟期且有重大资金支出安排40%；成长期且有重大资金支出安排20%。',
        '本章程自股东会审议通过之日起生效。',
    ])
    agenda=filing('2026-04-28/agenda','2025年年度股东会会议资料',[
        target+'2025年年度股东会会议资料',
        '修订后的《公司章程》详见公司于2026年4月18日在指定网站刊载的《'+target+'章程（2026年修订版）》。',
    ])
    vote=filing('2026-05-09/result','2025年年度股东会决议公告',[
        target+'2025年年度股东会决议公告 股东会召开的时间：2026年5月8日',
        '议案名称：《公司关于修订〈公司章程〉的议案》审议结果：通过',
    ])
    old='* **章程规定：** 公司章程第一百八十七条规定了差异化现金分红政策：现金分红比例最低80%、40%或20%。'
    result=project_dividend_charter_vote(old,target,[charter,agenda,vote],'2026-05-09')
    assert '该版第一百八十六条规定' in result
    assert '现金分红占本次利润分配的最低比例' in result
    assert '第一百八十七条' not in result
    assert project_dividend_charter_vote(old,target,[charter,agenda,vote],'2026-05-08')==old
    assert project_dividend_charter_vote(old,target,[charter,agenda],'2026-05-09')==old


def test_registry_address_note_uses_the_index_in_its_own_subsection():
    from report_agents.company_governance_resolution import project_registry_filing_footnotes

    target='远帆股份有限公司'
    title=target+'2025年半年度报告'
    summary=('三、基本情况变更简介 公司注册地址 东路一号 公司注册地址的历史变更情况 西路二号 公司办公地址 东路一号 '
             '报告期内变更情况查询索引 无 四、信息披露及备置地点变更情况简介 报告期内变更情况查询索引 无')
    source={'title':title,'url':'https://static.cninfo.com.cn/finalpage/2025-08-27/1220000605.PDF','content':title,
            'source_metadata':{'document_pages':[{'page':1,'text':title},{'page':6,'text':summary}]}}
    old=('3. **地址变更细节**：根据2025年半年度报告，公司当前注册地址与办公地址均为“东路一号”，历史地址曾为“西路二号”。'
         '在2025年上半年报告期内，公司基本情况（含注册地址）未发生新的变更。')
    new=project_registry_filing_footnotes(old,target,[source],'2026-12-03')
    assert '基本情况项的报告期内变更查询索引列为“无”（PDF 第 6 页）' in new
    source['source_metadata']['document_pages'][1]['text']=summary.replace('索引 无','索引 见公告',1)
    assert project_registry_filing_footnotes(old,target,[source],'2026-12-03')==old
