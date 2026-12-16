import pytest

from report_agents.company_financial_review import (
    apply_confirmed_financial_issues, confirmed_financial_issues, fill_annual_profit_comparatives,
    correct_commitment_periods,
)


def test_interim_rd_spending_keeps_asset_stock_separate_and_checks_comparative_totals():
    from report_agents.company_financial_review import (
        interim_rd_spending_is_verified, project_interim_rd_spending, verified_rd_asset_scope,
    )
    from report_agents.company_source_review import evidence_id

    target='远山股份有限公司'
    title=target+'2026年半年度报告'
    originals=[{'title':title,'content':title,'url':'https://static.cninfo.com.cn/finalpage/2026-08-22/1220000001.PDF',
                'source_metadata':{'document_pages':[
                    {'page':1,'text':title},
                    {'page':102,'text':'期末账面价值 300,000 本期末通过公司内部研发形成的无形资产占无形资产余额的比例87%'},
                    {'page':130,'text':'八、研发支出 1、按费用性质列示 单位：元 币种：人民币 项目 本期发生额 上期发生额'},
                    {'page':131,'text':'合计 100,000 120,000\n其中：费用化研发支出 60,000 60,000\n资本化研发支出 40,000 60,000'},
                ]}}]
    sid=evidence_id(originals[0])
    statement=(f'根据{title}披露，截至本期末，公司通过内部研发形成的无形资产占无形资产余额的比例为87%。'
               '该数据反映了公司在软件及云应用系统平台等领域的研发投入资本化程度较高，'
               f'体现了技术部门在研发落地及产品资产形成方面的实际进展。[{sid}]')
    end='\n\n进一步核对项目状态。'
    projected=project_interim_rd_spending(statement+end,target,originals,'2026-12-03',indexed_ids={sid})
    assert '比例反映期末资产来源结构（半年报 PDF 第 102 页）' in projected
    assert '| 资本化支出占比 | 40.00% | 50.00% |' in projected
    assert interim_rd_spending_is_verified(projected,target,originals,{sid},'2026-12-03')
    finding={'text':statement.removesuffix(f'[{sid}]'),'evidence_ids':[sid]}
    assert verified_rd_asset_scope(projected,finding,target,originals,{sid},'2026-12-03')
    assert not interim_rd_spending_is_verified(projected.replace('40.00%','87%'),target,originals,{sid},'2026-12-03')
    assert not verified_rd_asset_scope(projected.replace('40.00%','87%'),finding,target,originals,{sid},'2026-12-03')
    assert project_interim_rd_spending(projected,target,originals,'2026-12-03',indexed_ids={sid})==projected
    assert project_interim_rd_spending(statement,target,originals,'2026-07-31',indexed_ids={sid})==statement
    note=originals[0]['source_metadata']['document_pages'][-1]
    note['text']=note['text'].replace('合计 100,000','合计 100,001')
    assert not interim_rd_spending_is_verified(projected,target,originals,{sid},'2026-12-03')


def test_operating_cost_share_is_reconciled_to_consolidated_cost():
    from report_agents.company_financial_review import project_annual_operating_metric_basis
    from report_agents.company_source_review import evidence_id

    target='远山股份有限公司'
    title=target+'2025年年度报告'
    annual={'title':title,'content':title,'url':'https://static.cninfo.com.cn/finalpage/2026-04-18/1220000001.PDF',
            'source_metadata':{'document_pages':[
                {'page':1,'text':title},
                {'page':8,'text':'主要会计数据\n营业收入 1,300,000 1,400,000 -7.14\n归属于上市公司股东的净利润 1,000 2,000\n'
                          '扣除与主营业务无关的业务收入和不具备商业实质的收入后的营业收入 1,200,000'},
                {'page':27,'text':'成本分析表 本期占总成本比例 云与软件业务 实施运维人员成本等 800,000 80.00 900,000 90.00'},
                {'page':186,'text':'营业收入和营业成本情况 单位：元 币种：人民币\n合计 1,300,000 1,000,000 1,400,000 1,000,000'},
                {'page':257,'text':'营业收入和营业成本情况 单位：元 币种：人民币\n合计 900,000 800,000 950,000 900,000'},
            ]}}
    original='\n'.join((
        '| **收入与利润调整口径** | 扣除与主营业务无关的业务收入和不具备商业实质的收入后的营业收入为1,200,000元。 | '
        '依据2025年年度报告披露；币种为人民币，单位为元。该数据反映了经调整后的核心业务收入规模。 | I-aaaaaaaaaaaaaaaa |',
        '| | 产品及服务成本构成 | 实施运维人员成本等占云与软件总成本80.00% | 实施运维人员成本等占云与软件总成本90.00% | '
        '占比下降10.00个百分点 | 2025年度；人民币；成本分析表 | I-bbbbbbbbbbbbbbbb |',
    ))
    ids={evidence_id(annual)}
    projected=project_annual_operating_metric_basis(original,target,[annual],'2026-12-03',indexed_ids=ids)
    assert '营业收入扣除口径' in projected and '第 8 页' in projected
    assert '800,000 元，占合并营业成本80.00%' in projected and '第 27、186 页' in projected
    assert project_annual_operating_metric_basis(projected,target,[annual],'2026-12-03',indexed_ids=ids)==projected
    assert project_annual_operating_metric_basis(original,target,[annual],'2026-01-01',indexed_ids=ids)==original
    annual['source_metadata']['document_pages'][-2]['text']=(
        '营业收入和营业成本情况 单位：元 币种：人民币\n合计 1,300,000 800,000 1,400,000 900,000')
    rejected=project_annual_operating_metric_basis(original,target,[annual],'2026-12-03',indexed_ids=ids)
    assert '营业收入扣除口径' in rejected and '占云与软件总成本80.00%' in rejected


def test_reader_links_shareholder_approval_without_turning_the_cap_into_a_balance():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '远山股份有限公司'
    title = target+'2024年年度股东大会决议公告'
    decision_text = (title+'\n股东大会召开的时间：2025年4月18日。'
                     '11、议案名称：《公司关于使用部分闲置自有资金进行存款业务暨关联交易的议案》'
                     '审议结果：通过。')
    decision = {'title':title, 'url':'https://static.cninfo.com.cn/finalpage/decision.PDF', 'content':decision_text,
                'source_metadata':{'document_pages':[{'page':1,'text':decision_text}]}}
    sid = evidence_id(decision)
    pending = '3. 该议案尚需提交公司2024年年度股东大会审议。'
    report = ('## 10. 专项核查\n\n1. 关联存款事项。\n'
              '2. 公司拟在远山银行办理存款业务，单日存款余额上限不超过60,000万元。\n'
              f'{pending}\n\n## 13. 信息来源\n\n| {sid} | 10 | 决议公告 |\n')
    fixed, archived = reading_projection(report,target=target,sources=[decision],as_of='2025-05-01')
    assert '2025年4月18日，股东大会审议通过该关联存款议案' in fixed
    assert '单日存款余额上限不超过60,000万元' in fixed and '截至2025年末' not in fixed
    assert pending in archived[10]
    annual_title = target+'2025年年度报告'
    balance_text = ('公司披露《使用部分闲置自有资金进行存款业务暨关联交易的公告》，'
                    '公司及子公司拟在远山银行办理存款。'
                    '截至报告期末，公司及子公司在远山银行存款金额为18,912万元。')
    annual = {'title':annual_title, 'url':'https://static.cninfo.com.cn/finalpage/2026-04-18/annual.PDF',
              'content':annual_title+'\n'+balance_text,
              'source_metadata':{'document_pages':[{'page':1,'text':annual_title},{'page':69,'text':balance_text}]}}
    aid = evidence_id(annual)
    updated, _ = reading_projection(report+f'| {aid} | 10 | 年报 |\n',
                                    target=target,sources=[decision,annual],as_of='2026-05-01')
    assert f'决议公告 PDF 第 1 页）。[{sid}]' in updated
    assert f'18,912万元（年报 PDF 第 69 页）。[{aid}]' in updated
    earlier, _ = reading_projection(report,target=target,sources=[decision],as_of='2025-04-17')
    assert pending in earlier
    rejected = {**decision, 'source_metadata':{'document_pages':[{
        'page':1,'text':decision_text.replace('审议结果：通过','审议结果：未通过')}]}}
    unfixed, _ = reading_projection(report,target=target,sources=[rejected],as_of='2025-05-01')
    assert pending in unfixed


def test_annual_cash_drivers_require_matching_group_totals_and_explain_flow_change():
    from report_agents.company_financial_statements import annual_operating_cash_totals
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '远山股份有限公司'
    title = target+'2025年年度报告'
    statement = ('合并现金流量表\n2025年1—12月\n单位：元 币种：人民币\n'
                 '项目 附注 2025年度 2024年度\n经营活动现金流入小计 110 100\n'
                 '经营活动现金流出小计 七、78 90 140\n经营活动产生的现金流\n量净额 20 -40')
    rows = [{'page':1,'text':title},{'page':13,'text':statement}]
    assert annual_operating_cash_totals(rows,target,2025)==(60,10,50,13)
    bad_rows = [rows[0],{'page':13,'text':statement.replace('20 -40','21 -40')}]
    assert annual_operating_cash_totals(bad_rows,target,2025) is None
    source = {'title':title,'url':'https://static.cninfo.com.cn/finalpage/annual.pdf',
              'content':title+'\n'+statement,'source_metadata':{'document_pages':rows}}
    sid = evidence_id(source)
    overclaim = '经营性现金流的改善反映了公司在该年度主要业务环节的资金回笼能力有所增强，但整体仍受净利润亏损影响。'
    report = ('## 10. 专项\n\n2025年，公司经营活动产生的现金流量净额为20元。'+overclaim
              +f'\n\n## 13. 信息来源\n\n| {sid} | 10 | 年报 |\n')
    fixed, archived = reading_projection(report,target=target,sources=[source])
    assert '净额改善主要来自经营现金流出减少' in fixed and overclaim not in fixed
    assert '年报 PDF 第 13 页' in fixed and any(overclaim in block for block in archived[10])


def test_annual_net_outflow_bridge_reconciles_two_physical_group_statement_pages():
    from report_agents.company_financial_review import (
        annual_operating_cash_pressure_is_verified, project_annual_operating_cash_pressure,
    )
    from report_agents.company_financial_statements import annual_operating_cash_totals
    from report_agents.company_source_review import evidence_id

    target='远山股份有限公司'
    title=target+'2024年年度报告'
    note='经营活动产生的现金流量净额变动原因说明：主要系销售商品提供劳务收到的现金同比下降所致。'
    columns='单位：元 币种：人民币\n项目 附注 2024年度 2023年度\n'
    pages=[{'page':1,'text':title},{'page':20,'text':note},
           {'page':93,'text':'合并现金流量表\n'+columns+'经营活动现金流入小计 750 900'},
           {'page':94,'text':'经营活动现金流出小计 820 960\n经营活动产生的现金流\n量净额 -70 -60'},
           {'page':95,'text':'母公司现金流量表\n'+columns+'经营活动现金流入小计 650 670\n'
                            '经营活动现金流出小计 640 640\n经营活动产生的现金流量净额 10 30'}]
    source={'title':title,'url':'https://static.cninfo.com.cn/finalpage/2025-03-29/1234.PDF',
            'content':title,'source_metadata':{'document_pages':pages}}
    ids={evidence_id(source)}
    old=('| 核验维度 | 关键指标/事实 | 数值/状态 (2024年度) | 比较数/变动 | 口径说明 (期间/币种/范围) | 证据编号 |\n'
         '| --- | --- | --- | --- | --- | --- |\n'
         '| **现金流** | 经营活动产生的现金流量净额 | -70 元 | 上年同期: -60 元<br>变动比例: -16.67% | 集团合并 | — |\n\n'
         '2. **经营稳定性风险点**：经营活动现金流净额由上年同期的-60元降到-70元，经营性现金流出压力显著增大。')
    revised=project_annual_operating_cash_pressure(old,target,[source],'2025-04-01',indexed_ids=ids)
    assert '现金流入同比减少150元，流出同比减少140元，净流出扩大10元（年报 PDF 第 93、94 页）' in revised
    assert annual_operating_cash_pressure_is_verified(revised,target,[source],ids,'2025-04-01')
    assert not annual_operating_cash_pressure_is_verified(
        revised.replace('流出同比减少140元','流出同比增加140元'),target,[source],ids,'2025-04-01')
    older=old.split('\n\n2. ',1)[0].replace('(2024年度)','(2023年度)')
    assert project_annual_operating_cash_pressure(
        older+'\n\n'+old,target,[source],'2025-04-01',indexed_ids=ids)==older+'\n\n'+revised
    assert project_annual_operating_cash_pressure(old,target,[source],'2025-03-28',indexed_ids=ids)==old
    assert annual_operating_cash_totals(pages,target,2024) is None
    pages[3]['text']=pages[3]['text'].replace('820 960','821 960')
    assert project_annual_operating_cash_pressure(old,target,[source],'2025-04-01',indexed_ids=ids)==old


def test_reader_cash_flow_uses_cumulative_group_columns_at_physical_page():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '远山股份有限公司'
    header = (f'2026 年 1—9 月\n编制单位：{target}\n单位：元 币种：人民币 审计类型：未经审计\n'
              '项目 2026 年前三季度\n（1-9 月）\n2025 年前三季度\n（1-9 月）\n')
    pages = [{'page':1,'text':target+'\n单季经营活动产生的现金流量净额 78,062,095'},
             {'page':6,'text':'公司前三季度实现营业收入 575,555 万元，归母净亏损额为 124,707 万元。'},
             {'page':14,'text':'合并现金流量表\n'+header},
             {'page':15,'text':'经营活动产生的现金流量净额 -923,133,735 -933,700,937'},
             {'page':16,'text':'母公司现金流量表\n'+header+'经营活动产生的现金流量净额 -149,698,895 39,632,305'}]
    origin = {'title':target+'2026年第三季度报告', 'url':'https://static.cninfo.com.cn/finalpage/report.PDF',
              'source_metadata':{'document_pages':pages}}
    sid = evidence_id(origin)
    historical = '| 项目 | 本期数值 (2024年度) |\n| --- | --- |\n| 收入 | 100万元 |'
    quarterly = f'根据{target}2026年第三季度报告，公司前三季度营业收入575,555万元，归母净亏损额为124,707万元。'
    report = ('## 1. 摘要\n\n2026年前三季度归母亏损收窄。\n\n'
              f'## 6. 财务\n\n### 分部门业务运营数据核验表\n\n{historical}\n\n{quarterly}\n\n'
              '## 12. 综合评估\n\n- 公司2026年前三季度归母亏损收窄。\n\n'
              f'## 13. 信息来源\n\n| {sid} | 11 | 三季报 |\n')
    fixed, _ = reading_projection(report,target=target,sources=[origin])
    assert '-923,133,735元' in fixed and '-933,700,937元' in fixed
    assert '三季报 PDF 第 15 页' in fixed and f'| {sid} | 1、6、11、12 |' in fixed
    assert fixed.count('合并经营现金流净额为-9.23亿元，上年同期为-9.34亿元') == 2
    assert '78,062,095' not in fixed and '-149,698,895' not in fixed
    assert fixed.index(quarterly) < fixed.index(historical)
    assert fixed.count(historical) == 1 and fixed.count(quarterly) == 1
    assert reading_projection(fixed,target=target,sources=[origin]) == (fixed,{})
    mismatch,_ = reading_projection(report.replace('575,555','575,554'),target=target,sources=[origin])
    assert '最新经营数据' not in mismatch
    later = {'title':target+'2026年年度报告','url':'https://static.cninfo.com.cn/finalpage/annual.PDF'}
    newer = report+f'| {evidence_id(later)} | 6 | 年报 |\n'
    covered,_ = reading_projection(newer,target=target,sources=[origin,later])
    assert '最新经营数据' not in covered
def test_reader_distinguishes_issue_label_approval_and_funds_receipt():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='远山股份有限公司'
    origin={'title':'关于2025年度募集资金存放与实际使用情况专项报告',
            'url':'https://static.cninfo.com.cn/finalpage/example.PDF',
            'content':f'证券代码：600000\n\n## {target}\n\n证监许可〔2021〕2973号。'
                      '\n募集资金净额为人民币5,257,527,633.50元。\n'
                      '| 发行名称 | 2020 年非公开发行 A 股股票 |\n'
                      '| --- | --- |\n| 募集资金到账时间 | 2022 年 1 月 17 日 |'}
    sid=evidence_id(origin)
    sentence='公司2021年非公开发行募集资金净额约52.58亿元，募投项目已结项。'
    report=f'## 10. 定向核查\n\n{sentence}\n\n## 13. 信息来源\n\n| {sid} | 3 | 专项报告 |\n'
    fixed,archive=reading_projection(report,target=target,sources=[origin])
    assert archive=={10:[sentence]}
    assert '定增方案“2020年非公开发行A股股票”所募资金于2022年1月17日到账' in fixed
    assert f'| {sid} | 3、10 |' in fixed
    assert reading_projection(fixed,target=target,sources=[origin])==(fixed,{})
    for mismatch in (report.replace('52.58','53.58'),report.replace('2021年非公开','2024年非公开')):
        assert reading_projection(mismatch,target=target,sources=[origin])==(mismatch,{})


def test_reader_disambiguates_customer_concentration_from_consecutive_annual_reports():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='远山股份有限公司'
    sources=[]
    for year,amount,ratio,page in [(2024,'32,502','3.55',22),(2025,'29,546','3.22',28)]:
        title=f'{target}{year}年年度报告'
        sources.append({'title':title,'url':f'https://static.cninfo.com.cn/finalpage/{year}.PDF',
            'source_metadata':{'document_pages':[{'page':1,'text':title},
                {'page':page,'text':f'前五名客户销售额{amount}万元，占年度销售总额{ratio}%；其中关联销售额0万元。'}]}})
    first,second=map(evidence_id,sources)
    claim='2024年前五大客户销售占比仅3.55%（另一处披露为3.22%，销售额29,546万元），本期无新增重大依赖。'
    report=f'## 6. 经营\n\n{claim}\n\n## 13. 信息来源\n\n| {first} | 10 | 年报 |\n| {second} | 10 | 年报 |\n'
    fixed, archived=reading_projection(report,target=target,sources=sources)
    assert archived=={6:[claim]}
    assert f'3.55%（年报 PDF 第 22 页）[{first}]。2025年按相同口径为29,546万元' in fixed
    assert f'3.22%（年报 PDF 第 28 页）[{second}]，本期无新增重大依赖。' in fixed
    assert reading_projection(fixed,target=target,sources=sources)==(fixed,{})
    assert reading_projection(report,target=target,sources=sources[:1])==(report,{})
    mismatch=report.replace('29,546','29,564')
    assert reading_projection(mismatch,target=target,sources=sources)==(mismatch,{})


def test_reader_separates_board_proposal_from_disclosed_registered_capital():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '远山股份有限公司'
    board = {'title': target+'董事会决议公告', 'url': 'https://example.com/board',
             'content': '关于变更注册资本的议案：公司登记的注册资本为100,000元，公司注册资本变更为120,000元。'
                        '该议案将提交公司年度股东大会审议。'}
    prospectus = {'title': '债券募集说明书', 'url': 'https://example.com/bond.pdf',
                  'content': f'{target}债券募集说明书\n注册名称：{target}\n注册资本：12万元\n实缴资本：12万元',
                  'source_metadata': {'document_pages': [{'page': 1, 'text': target+'债券募集说明书'},
                   {'page': 8, 'text': f'注册名称：{target}\n注册资本：12万元\n实缴资本：12万元'}]}}
    board_id, bond_id = evidence_id(board), evidence_id(prospectus)
    line = ('公司曾于交易所上市。截至最新披露，公司注册资本为12万元，实缴资本同为12万元。'
            '近期注册资本变动源于股票回购，由登记的100,000元变更为120,000元（即12万元），'
            '该变更事项已通过董事会决议并拟提交股东大会审议。')
    report = f'## 10. 核查\n\n{line}\n\n## 13. 来源\n\n| {board_id} | 2 | 公告 |\n| {bond_id} | 2 | 说明书 |\n'
    fixed, archived = reading_projection(report, target=target, sources=[board, prospectus])
    assert archived == {10: [line]}
    assert f'公告发布时尚待股东大会审议。[{board_id}]' in fixed
    assert f'均为12万元（PDF 第 8 页）。[{bond_id}]工商变更的确切办结日期待核。' in fixed
    assert '公司曾于交易所上市。' in fixed
    assert reading_projection(fixed, target=target, sources=[board, prospectus]) == (fixed,{})
    assert reading_projection(report, target=target, sources=[board]) == (report,{})
    mismatch = report.replace('由登记的100,000元', '由登记的101,000元')
    assert reading_projection(mismatch, target=target, sources=[board, prospectus]) == (mismatch,{})


def test_reader_consolidates_verified_annual_policy_without_removing_other_facts():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='远山股份有限公司'
    pages=[
        {'page':1,'text':target},
        {'page':9,'text':'本公司会计年度自公历1月1日起至12月31日止。'
                         '本公司记账本位币和编制本财务报表所采用的货币均为人民币。'},
        {'page':10,'text':'合并范围以控制为基础确定。资产、负债、权益、收入、费用和现金流量于合并时全额抵销。'
                          '非同一控制下自取得控制权之日起纳入合并财务报表，以购买日确定的各项可辨认资产公允价值调整。'
                          '同一控制下自合并当期期初纳入合并财务报表。对前期财务报表的相关项目进行调整，'
                          '视同合并后形成的报告主体自最终控制方开始实施控制时一直存在。'},
    ]
    source={'title':target+'2025年年度报告','url':'https://static.cninfo.com.cn/finalpage/annual.pdf',
            'content':'\n'.join(p['text'] for p in pages),'source_metadata':{'document_pages':pages}}
    sid=evidence_id(source)
    intro=f'根据{target}2025年年度报告，'
    first=(intro+'公司会计年度自公历1月1日起至12月31日止，记账本位币及财务报表编制货币均为人民币。'
           '合并范围以控制为基础确定，包括本公司及全部子公司；'
           f'内部交易产生的资产、负债、权益、收入、费用和现金流量在合并时全额抵销。[{sid}]')
    tail='在利润及扣非调整口径方面，期初未分配利润调整合计为0元。'
    second=(intro+'公司财务数据以人民币为记账本位币及报告币种。'
            '对于通过非同一控制下企业合并取得的子公司，其经营成果和现金流量自取得控制权之日起纳入合并报表，'
            '并以购买日公允价值为基础进行调整；对于通过同一控制下企业合并取得的子公司，'
            f'其经营成果和现金流量自合并当期期初纳入合并报表，比较报表对前期项目进行调整视同一直存在。{tail}[{sid}]')
    report=f'## 6. 财务\n\n{first}\n\n原有其他数据。\n\n{second}\n\n## 13. 来源\n\n| {sid} | 6 | 年报 |'
    result,archive=reading_projection(report,target=target,sources=[source])
    assert result.count('采用公历会计年度和人民币记账、列报')==1
    assert f'年报 PDF 第 9–10 页）。[{sid}]' in result
    assert f'{tail}[{sid}]' in result and '原有其他数据。' in result
    assert [text.split('\n',1)[1] for text in archive[6]]==[first,second]
    assert reading_projection(result,target=target,sources=[source])==(result,{})
    from report_agents.company_delivery_contract import split_sections
    from report_agents.company_financial_review import replayed_annual_policy_lines
    chapter=split_sections(result)[6]
    assert set(replayed_annual_policy_lines(chapter,archive[6],[source],target,{sid}))=={first,second}
    assert not replayed_annual_policy_lines(chapter.replace('相关余额','部分余额'),archive[6],[source],target,{sid})
    unconfirmed={**source,'source_metadata':{'document_pages':pages[:2]}}
    unchanged,history=reading_projection(report,target=target,sources=[unconfirmed])
    assert (unchanged,history)==(report,{})
    mirror={**source,'url':'https://annual.example.test/annual.pdf'}
    mirror_id=evidence_id(mirror)
    with_mirror=report.replace(sid,mirror_id)+f'\n| {sid} | 6 | 发行人年报 |'
    linked,_=reading_projection(with_mirror,target=target,sources=[mirror,source])
    assert f'年报 PDF 第 9–10 页）。[{sid}]' in linked and f'{tail}[{mirror_id}]' in linked
    altered={**mirror,'content':mirror['content']+'另一版本'}
    assert reading_projection(with_mirror,target=target,sources=[altered,source])==(with_mirror,{})


def test_annual_table_after_interim_cash_flow_has_its_own_heading():
    from report_agents.company_reader_format import reading_projection

    table='| 核验维度 | 具体指标/事项 | 2024年度/年末数值或状态 |\n| --- | --- | --- |\n| 现金流 | 净额 | 100 |'
    section='## 6. 财务\n\n#### 2025年上半年合并现金流（人民币元）\n\n半年报说明。\n\n'+table
    reader,archive=reading_projection(section)
    assert not archive
    assert reader.endswith('#### 历期财务及经营数据\n\n'+table)
    assert reading_projection(reader)==(reader,{})


def test_reader_distinguishes_sponsor_check_assurance_and_reconciliation():
    from report_agents.company_financial_review import replayed_fund_assurance_blocks
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '远山股份有限公司'
    parts = [
        ('募集资金存放与使用情况专项报告',
         f'保荐机构查阅了公司募集资金存放银行对账单，抽查了大额募集资金使用原始凭证。'
         f'截至2025年12月31日，不存在变更募集资金用途、改变实施地点等情形。'
         f'保荐机构对公司在2025年度募集资金存放与使用情况无异议。{target}董事会'),
        ('募集资金存放与实际使用情况鉴证报告',
         '募集资金存放与实际使用情况鉴证报告。公司专项报告在所有重大方面按照规定编制，'
         '如实反映了2025年度募集资金存放与实际使用情况。'),
        ('非经营性资金占用及其他关联资金往来情况的专项说明',
         '非经营性资金占用及其他关联资金往来情况的专项说明。2025年度汇总表在所有重大方面没有发现不一致之处。'
         '我们并未对汇总表所载资料执行额外的审计程序。'),
    ]
    sources = []
    for i, (title, passage) in enumerate(parts, 1):
        text = f'{target}\n{title}\n{passage}'
        sources.append({
            'title': target + title, 'url': f'https://static.cninfo.com.cn/{i}.PDF',
            'content': '证券代码：600000\n' + text,
            'source_metadata': {'document_pages': [{'page': i, 'text': '证券代码：600000\n' + text}]},
        })
    ids = [evidence_id(source) for source in sources]
    old = ('* **监管评价**：不存在募集资金管理违规情形。保荐机构已完成核查，并对2025年度募集资金存放与使用情况无异议。\n'
           '* **审计意见**：对公司2025年度非经营性资金占用及其他关联资金往来情况汇总表进行了专项审计。')
    report = '## 10. 专项\n\n' + old + '\n\n## 13. 信息来源\n\n' + '\n'.join(f'| {sid} | 10 | 原件 |' for sid in ids)
    fixed, archive = reading_projection(report, target=target, sources=sources)
    assert '监管评价' not in fixed and archive == {10: [old]}
    for i, label in enumerate(('保荐核查','募集资金鉴证','关联资金往来专项说明'), 1):
        line, = (line for line in fixed.splitlines() if line.startswith(f'* **{label}**'))
        assert f'（PDF 第 {i} 页）。[{ids[i - 1]}]' in line
    assert '会计师未执行额外审计程序' in fixed
    assert reading_projection(report, target=target, sources=sources[:2]) == (report, {})
    assert old in replayed_fund_assurance_blocks(fixed, archive[10], sources, target, set(ids))
    tampered = fixed.replace('会计师未执行额外审计程序','会计师核对了全部凭证')
    assert not replayed_fund_assurance_blocks(tampered, archive[10], sources, target, set(ids))


def test_reader_checks_components_of_equity_fund_replacement():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target = '远山股份有限公司'
    pages = [
        {'page': 1, 'text': f'证券代码：600000\n{target}\n募集资金专项报告'},
        {'page': 7, 'text': ('2022年1月26日，公司董事会同意以募集资金置换项目自筹资金人民币250元进行置换'
                            '（其中实际投资额200元，以及前期已支付的发行费用，共计人民币50元）。'
                            '截至2022年6月30日上述款项已用募集资金予以置换。')},
    ]
    source = {'title': target + '募集资金专项报告', 'url': 'https://static.cninfo.com.cn/filing.PDF',
              'content': '\n'.join(page['text'] for page in pages),
              'source_metadata': {'document_pages': pages}}
    sid = evidence_id(source)
    statement = ('在募集资金使用相关的专项穿透核验中，有一项决议，公司于2022年1月26日召开会议，'
                 f'同意将募集资金投资项目自筹资金人民币250元进行置换。[{sid}]')
    report = f'## 10. 专项\n\n{statement}\n\n## 13. 信息来源\n\n| {sid} | 10 | 原件 |'
    fixed, archive = reading_projection(report, target=target, sources=[source])
    assert '置换总额250.00元，其中募投项目先期投入200.00元、已支付的发行费用50.00元' in fixed
    assert f'截至2022年6月30日，上述款项已完成置换（募集资金专项报告 PDF 第 7 页）。[{sid}]' in fixed
    assert archive == {10: [statement]}
    assert reading_projection(fixed, target=target, sources=[source]) == (fixed, {})

    pages[1]['text'] = pages[1]['text'].replace('50元', '40元')
    assert reading_projection(report, target=target, sources=[source]) == (report, {})


def test_reader_separates_fund_approval_from_draw_and_return():
    from html import escape
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='远山股份有限公司'
    pages=[
        {'page':1,'text':target+'\n关于募集资金存放与实际使用情况的专项报告'},
        {'page':8,'text':'闲置募集资金临时补充流动资金明细表\n单位：人民币万元\n'
                        '金额 起始日期 计划时长 董事会审议通过日期 归还募集资金日期 归还募集资金金额\n'
                        '22,000 2025 年 4 月 27 日 2 个月 2025 年 4 月 24 日 2025 年 6 月\n24 日 22,000'},
    ]
    original={'title':target+'募集资金专项报告','url':'https://static.cninfo.com.cn/finalpage/fund.pdf',
              'content':'\n'.join(page['text'] for page in pages),
              'source_metadata':{'document_pages':pages}}
    sid=evidence_id(original)
    wrong='子公司于2025年4月24日使用2.2亿元闲置募集资金临时补流，同年6月24日归还。'
    report=f'## 10. 定向核查\n\n{wrong}\n\n## 13. 信息来源\n\n| {sid} | 10 | 专项报告 |'
    fixed,archive=reading_projection(report,target=target,sources=[original])
    assert '2025-04-24审议通过临时补流，子公司于2025-04-27实际使用2.2亿元，于2025-06-24全额归还' in fixed
    assert f'专项报告 PDF 第 8 页）[{sid}]' in fixed
    assert wrong in archive[10][0]
    assert reading_projection(fixed,target=target,sources=[original])==(fixed,{})
    project=SimpleNamespace(target_name=target,sources=[original])
    issue='第10章把临时补流审批日写成实际使用日，需按原表校正'
    assert issue in assess_delivery(project,report)['errors']
    assert issue not in assess_delivery(project,fixed)['errors']
    different=report.replace('2.2亿元','2.3亿元')
    assert reading_projection(different,target=target,sources=[original])==(different,{})
    detail=('* **实际执行**：报告期内，子公司实际使用了2.2亿元闲置募集资金进行暂时补流。'
            '起始日期为2025年4月27日，归还日期为2025年6月24日，已按期全额归还至募集资金专项账户。')
    duplicate=report.replace('## 13.', '### 资金使用合规性\n\n另有实质内容。\n\n'+detail+'\n\n## 13.')
    revised,archive=reading_projection(duplicate,target=target,sources=[original])
    assert revised.count('2025-04-27')==1 and '临时补流的审批、用款及归还日期见本章' in revised
    assert len(archive[10])==2 and reading_projection(revised,target=target,sources=[original])==(revised,{})
    project.company_editorial_package={'findings':[{'chapter':10,'finding_id':'F-fund',
        'information_ids':[],'text':'另有实质内容。\n\n'+detail}]}
    project.company_reader_excerpts=archive
    project.company_chapter_appendix_html=''.join('<pre>'+escape(line)+'</pre>' for line in archive[10])
    assert not assess_delivery(project,revised)['unconfirmed_editorial_findings']
    for variant in (revised.replace('2025-04-27','2025-04-28'),revised.replace('另有实质内容。','')):
        assert assess_delivery(project,variant)['unconfirmed_editorial_findings']
    project.company_chapter_appendix_html=''
    assert assess_delivery(project,revised)['unconfirmed_editorial_findings']


def test_missing_annual_profit_comparative_is_detected_from_original_table():
    original='加：本期归属于母公司所有者的净利\n润 -1,389 -2,061'
    source={'information_id':'I-0123456789abcdef','text':original,'context':{'scope':'group','context_quote':
            '未分配利润\n√适用 □不适用\n单位：元 币种：人民币\n项目 本期 上期\n'+original},
            'provenance':[{'source_title':'远山公司2025年年度报告','original_offset':250,'native_quote':original}]}
    finding={'finding_id':'F','aspect':'分部门业务运营数据核验表','information_ids':['I-abcdef0123456789'],'text':
        '| | 归属于上市公司股东的净利润 | -1,389 元 | 未直接提供上年数 | 亏损 | 2025年度；人民币；合并报表 | I-abcdef0123456789 |'}
    issue,=confirmed_financial_issues([source],[finding])
    assert issue['kind']=='false_gap' and issue['source_ids']==[source['information_id']] and '-2,061' in issue['source_meaning']
    for replacement in ('2024年度','2025年半年度'):
        assert not list(confirmed_financial_issues([source],[{**finding,'text':finding['text'].replace('2025年度',replacement)}]))
    assert not list(confirmed_financial_issues([{**source,'context':{**source['context'],'scope':'parent'}}],[finding]))
    updated,=fill_annual_profit_comparatives([source],[finding])
    assert '| -2,061 元 |' in updated['text']
    assert updated['information_ids']==finding['information_ids']+[source['information_id']]
    assert source['information_id'] in updated['text']
    assert fill_annual_profit_comparatives([source],[updated])==[updated]

    from report_agents.company_chapter_synthesis import summary_finding
    from report_agents.company_semantic_review import prepare_findings,verified_table_source_reuse

    current={'information_id':finding['information_ids'][0],'text':'集团本期归母净利润为负。'}
    sources=[current,source]
    summary={'text':'集团报告期仍处于亏损状态。','information_ids':finding['information_ids']}
    contract={'chapter':6,'chapter_summary_required':True}
    old=prepare_findings([finding,summary_finding(summary,[finding],6)],sources,6,'')
    fixed=prepare_findings([updated,summary_finding(summary,[updated],6)],sources,6,'')
    baseline={'findings':old}
    assert verified_table_source_reuse(baseline,sources,fixed,contract,[],'远山公司')
    changed_amount=[{**fixed[0],'text':fixed[0]['text'].replace('-2,061','-2,060')},fixed[1]]
    assert not verified_table_source_reuse(baseline,sources,changed_amount,contract,[],'远山公司')
    changed_summary=[fixed[0],{**fixed[1],'text':'集团利润快速好转。'}]
    assert not verified_table_source_reuse(baseline,sources,changed_summary,contract,[],'远山公司')


def row(iid, text, *, context=None):
    return {'information_id': iid, 'text': text, 'context': {'scope': 'target', **(context or {})}}


def paragraph(text, ids):
    return {'finding_id': 'P', 'text': text, 'information_ids': ids}


def test_commitment_amounts_must_stay_in_the_period_confirmed_by_both_totals():
    original=('资产负债表日存在的对外重要承诺、性质、金额\n2025 年 6 月 30 日 2024 年 12 月 31 日\n'
              '资本承诺 15,100 27,300\n投资承诺 65,000\n合计 15,100 92,300\n注：本集团资本\n承诺共计 15,100 元。')
    issuer={**row('issuer',original,context={'subject_binding':{
        'matched':True,'issuer_document':True,'issuer_name':'华川设备公司'}}),
        'provenance':[{'original_offset':400,'native_quote':original}]}
    republication={**issuer,'information_id':'copy','context':{'scope':'target'}}
    old=paragraph('截至2025年6月30日，公司资本承诺为15,100元，投资承诺为65,000元，合计92,300元。', ['copy'])
    issue,=confirmed_financial_issues([republication,issuer],[old])
    assert issue['kind']=='wrong_time' and issue['source_ids']==['issuer']
    fixed,=correct_commitment_periods([republication,issuer],[old])
    assert '投资承诺栏未列示金额，承诺合计15,100元' in fixed['text']
    assert '2024年12月31日投资承诺为65,000元，承诺合计92,300元' in fixed['text']
    assert fixed['information_ids']==['copy','issuer']
    assert correct_commitment_periods([republication,issuer],[fixed])==[fixed]
    assert not list(confirmed_financial_issues([republication,issuer],[fixed]))
    rounded={**old,'text':'截至2025年6月30日，资本承诺为1.51万元，投资承诺为6.50万元，显示新增投资趋于平静。其他原文保持。'}
    corrected,=correct_commitment_periods([republication,issuer],[rounded])
    assert '承诺合计15,100元' in corrected['text'] and '投资承诺为65,000元' in corrected['text']
    assert '趋于平静' not in corrected['text'] and corrected['text'].endswith('。其他原文保持。')
    outside={**rounded,'text':rounded['text'].replace('1.51万元','1.52万元')}
    assert correct_commitment_periods([republication,issuer],[outside])==[outside]
    assert correct_commitment_periods([republication],[old])==[old]
    changed=original.replace('合计 15,100 92,300','合计 16,100 92,300')
    neither={**issuer,'text':changed,'provenance':[{'original_offset':400,'native_quote':changed}]}
    assert correct_commitment_periods([republication,neither],[old])==[old]


@pytest.mark.parametrize('company', ['华川设备公司', '北河医药公司'])
def test_ipo_plan_total_cannot_pass_as_actual(company):
    table = '项目名称 总投资额 拟用募集资金投入金额\n合计 3,500.00 3,500.00'
    rows = [row('plan', table, context={'context_quote': '单位：万元\n'+table}),
            row('paid', company+'首次公开发行股票，募集资金总额为8,000.00万元，已到位。')]
    old = paragraph(company+'首次公开发行股票的3,500.00万元募集资金全额用于新项目。', ['plan','paid'])
    review = {'issues': [], 'paragraphs': [{'paragraph_id': 'P', 'status': 'pass', 'source_ids': ['plan']}]}
    apply_confirmed_financial_issues(review, rows, [old])
    assert review['paragraphs'][0]['status'] == 'block'
    assert [(issue['kind'],issue['source_ids']) for issue in review['issues']] == [('wrong_amount',['plan','paid'])]
    apply_confirmed_financial_issues(review, rows, [old])
    assert len(review['issues']) == 1
    corrected = {**old,'text':company+'四个募投项目拟投入3,500万元。IPO实际募资总额为8,000万元。'}
    assert not list(confirmed_financial_issues(rows, [corrected]))
    assert not list(confirmed_financial_issues(rows, [{**old,'information_ids':['plan']}]))


@pytest.mark.parametrize('company', ['东湖贸易公司', '海岳机电公司'])
def test_loan_reversal_blocks_only_same_amount_and_year(company):
    source = '关联方资金拆借情况如下。\n2023年度 '+company+' 120.00\n'+company+'从发行人处借款120万元，后已偿还。'
    rows = [row('loan', source)]
    old = paragraph('2023年度发行人向关联方'+company+'借款120万元。', ['loan'])
    issues = list(confirmed_financial_issues(rows, [old]))
    assert [(issue['kind'],issue['source_ids']) for issue in issues] == [('wrong_subject',['loan'])]
    for text in ('2023年度'+company+'向发行人借款120万元。',
                 old['text'].replace('2023','2024'), old['text'].replace('120','121')):
        assert not list(confirmed_financial_issues(rows, [{**old,'text':text}]))
    reciprocal = row('also', old['text'])
    assert not list(confirmed_financial_issues(rows+[reciprocal], [{**old,'information_ids':['loan','also']}]))
def test_financial_reader_limits_opinion_and_disclosure_to_their_evidence():
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='青禾制造股份有限公司'
    opinion='财务报表在所有重大方面按照企业会计准则的规定编制，公允反映'
    cover=f'{target}\n2025年年度报告'
    audit=f'{target}全体股东：\n一、审计意见\n我们审计了{target}的财务报表。我们认为，后附的{target}的{opinion}财务状况。\n二、形成审计意见'
    source={'title':target+'2025年年度报告','url':'https://static.cninfo.com.cn/example.pdf',
            'content':cover+'\n'+audit,'source_metadata':{'document_pages':[
                {'page':1,'text':cover},{'page':85,'text':audit}]}}
    ref=evidence_id(source)
    audit_line=('审计机构对2025年度财务报表出具了标准无保留意见的审计报告。'
                '结合前述营业收入扣除专项说明，现有证据支持公司主营业务收入具备真实交易背景且经独立第三方验证，'
                '未发现指向虚构业务的负面证据或重大疑点。[E-ABCDEF123456]')
    funds='公司未把超募资金用于归还银行贷款。这一披露排除了通过违规挪用超募资金虚构项目投资或掩盖资金真实流向的可能性，从资金合规使用的侧面支持了业务活动的真实性。'
    trade='公司披露报告期内不存在贸易业务收入，排除了通过低毛利大宗贸易虚增营收的可能性。'
    report=f'## 10. 业务\n\n{audit_line}\n\n{funds}\n\n{trade}\n\n## 13. 来源\n\n| {ref} | 6 | 年报 |'
    msg='第10章把财务报表审计或资金用途披露扩大为逐笔交易保证，需回原件核对'
    project=SimpleNamespace(target_name=target)
    assert msg in assess_delivery(project,report)['errors']
    updated,archived=reading_projection(report,target=target,sources=[source])
    assert set(archived[10])=={audit_line,funds,trade}
    assert f'审计意见适用于财务报表整体（年报 PDF 第 85 页）。[{ref}]' in updated
    assert '逐笔交易仍需结合合同、交付验收、发票及回款资料核验' in updated
    assert '未把超募资金用于归还银行贷款' in updated and '不存在贸易业务收入' in updated
    assert f'| {ref} | 6、10 | 年报 |' in updated and msg not in assess_delivery(project,updated)['errors']
    assert reading_projection(updated,target=target,sources=[source])==(updated,{})
    qualified=audit.replace('我们认为，','我们认为，除附注所述事项外，')
    weaker={**source,'source_metadata':{'document_pages':[{'page':1,'text':cover},{'page':85,'text':qualified}]}}
    partial,_=reading_projection(report,target=target,sources=[weaker])
    assert audit_line in partial and msg in assess_delivery(project,partial)['errors']


def test_reader_keeps_operating_cash_flow_values_without_equating_one_period_to_recovery():
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_reader_format import reading_projection

    fact='2025年经营活动产生的现金流量净额由2024年的-273,649,390元转正至812,386,051元'
    original=fact+'，显示主业造血能力恢复。[E-ABCDEF123456]'
    report=f'## 6. 经营\n\n{original}\n\n> {original}\n\n## 9. 司法\n\n原章。'
    msg='第6章把单一期间经营现金流转正扩大为主业恢复，需复核期间与原因'
    project=SimpleNamespace(target_name='青禾制造股份有限公司')
    assert msg in assess_delivery(project,report)['errors']
    updated,archived=reading_projection(report)
    assert fact+'。主业现金创造能力能否持续改善' in updated
    assert f'> {original}' in updated and updated.endswith('原章。')
    assert archived[6]==[original]
    assert msg not in assess_delivery(project,updated)['errors']


def test_reader_keeps_customer_concentration_without_vouching_for_transactions():
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery
    from report_agents.company_financial_review import has_financial_scope_overreach
    from report_agents.company_reader_format import excerpt_appendix, reading_projection

    disclosure='前五大客户销售额占比3.55%，前五大供应商采购额占比3.27%'
    overclaim=disclosure+'，高度分散的结构降低了资金闭环造假风险。[E-ABCDEF123456]'
    confirmed='已逐笔核对银行回单，表明资金流向清晰。'
    report=f'## 10. 专项尽调\n\n{overclaim}\n\n{confirmed}\n\n## 11. 风险\n\n原章。'
    assert has_financial_scope_overreach(report)
    updated,archive=reading_projection(report)
    assert disclosure+'。集中度反映交易分布' in updated
    assert '[E-ABCDEF123456]' in updated and confirmed in updated
    assert archive[10]==[overclaim] and updated.endswith('原章。')
    assert not has_financial_scope_overreach(updated)
    assert reading_projection(updated)==(updated,{})

    project=SimpleNamespace(target_name='青禾制造股份有限公司',
        company_editorial_package={'findings':[{'chapter':10,'finding_id':'F-concentration',
            'information_ids':[],'evidence_ids':['E-ABCDEF123456'],'text':overclaim}]},
        company_reader_excerpts=archive,company_chapter_appendix_html=excerpt_appendix(archive))
    indexed=updated+'\n\n## 13. 来源\n\n| E-ABCDEF123456 | 10 | 年报 |'
    assert not assess_delivery(project,indexed)['unconfirmed_editorial_findings']
    assert assess_delivery(project,indexed.replace('3.55%','3.56%'))['unconfirmed_editorial_findings']
    project.company_chapter_appendix_html=''
    assert assess_delivery(project,indexed)['unconfirmed_editorial_findings']


def test_reader_separates_project_delay_from_change_in_use_of_proceeds():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_source_review import evidence_id

    target='青禾科技股份有限公司'
    project='东城研发中心建设项目'
    source={'url':'https://static.cninfo.com.cn/fund-report.pdf','title':target+'募集资金专项报告',
            'content':f'{project}达到预定可使用日期的时间由2024年12月预计延期至2025年6月30日。'
                      '不存在变更募集资金用途、改变实施地点。所有募集资金投资项目已结项。'
                      '不存在用超募资金永久补充流动资金或归还银行贷款。不存'
                      '在超募资金用于在建项目及新项目。'}
    sid=evidence_id(source)
    old='* **项目进展**：各项目按计划推进，无变更或超募使用情况。全部结项。'
    report=(f'## 10. 定向核查\n\n{project}原计划2024年12月，延期至2025年6月30日。[{sid}]\n\n'
            f'{old}\n\n## 13. 信息来源\n\n| {sid} | 10 | 募集资金专项报告 |')
    updated,archive=reading_projection(report,target=target,sources=[source])
    assert f'{project}的预定可使用日期由2024年12月延至2025年6月30日。' in updated
    assert f'专项报告披露募集资金用途及实施地点未变更。[{sid}]' in updated
    assert archive[10]==[old]
    assert reading_projection(updated,target=target,sources=[source])==(updated,{})
    assert reading_projection(report,target=target,sources=[])==(report,{})
def test_equity_receipt_table_distinguishes_approval_from_spending_and_binds_original():
    from report_agents.company_financial_review import bind_equity_receipt_table
    from report_agents.company_source_review import evidence_id

    target = '青禾食品有限公司'
    raw = (
        f'{target}2025年度募集资金存放与实际使用情况专项报告\n实际募集资金金额和资金到账时间。'
        '证监许可〔2021〕2973号，获准非公开发行不超过12股，发行人民币普通股（A股）10股，'
        '发行价格为3.00元/股，募集资金总额人民币30.00元。2022年1月17日，主承销商中信证券股份有限公司'
        '将剩余款项划转至公司指定账户。天圆全于2022年1月17日出具了验资报告。扣除不含税发行费用人民币1.00元，'
        '募集资金净额为人民币29.00元，计入股本人民币10.00元，计入资本公积人民币19.00元。'
    )
    source = {'url': 'https://static.cninfo.com.cn/test.pdf', 'title': target+'募集资金专项报告',
              'content': raw, 'source_metadata': {'document_pages': [{'page': 1, 'text': raw}]}}
    sid = evidence_id(source)
    rows = {
        '专项委托':'证监许可〔2021〕2973号', '融资主体':target,
        '计划签约完成状态':'核准12股，实际10股，3.00元/股', '毛额费用净额':'30.00元、1.00元、29.00元',
        '币种单位':'人民币（元）', '收款主体':'公司指定账户', '到账日期':'2022年1月17日',
        '用途':'股本10.00元，资本公积19.00元',
    }
    table = '| 项目 | 具体内容/数值 | 依据来源 |\n| --- | --- | --- |\n' + '\n'.join(
        f'| **{label}** | {value} | I-0123456789abcdef |' for label,value in rows.items())
    revised,archive = bind_equity_receipt_table(table,[source],target,{sid})
    assert revised.count(f'PDF 第 1 页 [{sid}]') == 8 and archive == [table]
    assert '监管核准' in revised and '会计入账' in revised and '专项委托' not in revised and '**用途**' not in revised
    assert bind_equity_receipt_table(revised,[source],target,{sid}) == (revised, [])
    wrong = table.replace('29.00元','28.00元')
    assert bind_equity_receipt_table(wrong,[source],target,{sid}) == (wrong, [])
    assert bind_equity_receipt_table(table,[source],target,set()) == (table, [])
def test_distribution_notice_cash_flow_is_compared_to_both_audited_scopes():
    from report_agents.company_financial_review import align_distribution_cash_flow_scope
    from report_agents.company_source_review import evidence_id

    name = '远山股份有限公司'
    yearly = [
        {'page': 1, 'text': f'{name}2025年年度报告'},
        {'page': 96, 'text': '合并现金流量表\n2025 年 1—12 月\n单位：元 币种：人民币'},
        {'page': 97, 'text': '经营活动产生的现金流\n量净额 812,386,051 -273,649,390'},
        {'page': 98, 'text': '母公司现金流量表\n2025 年 1—12 月\n单位：元 币种：人民币'},
        {'page': 99, 'text': '经营活动产生的现金流量净\n额 1,490,550,682 281,269,703'},
    ]
    annual = {'url':'https://static.cninfo.com.cn/annual.pdf', 'title':f'{name}2025年年度报告',
              'content':'\n'.join(page['text'] for page in yearly), 'source_metadata':{'document_pages':yearly}}
    notice = {'url':'https://static.cninfo.com.cn/notice.pdf', 'title':f'{name}2025年年度利润分配方案',
              'content':f'{name}2025年年度利润分配方案。鉴于公司2025年度出现亏损且经营活动产生的现金流量净额为负。'}
    aid,nid = evidence_id(annual),evidence_id(notice)
    before = ('该公告同时表述经营活动现金流量净额为负；2025年经审计年报列示集团经营活动现金流量净额为'
              f'812,386,051元，上年为-273,649,390元。集团口径按经审计年报列示，公告未在该段说明其现金流口径，差异原因仍待核实。[{nid}][{aid}]')
    args = ([notice,annual],name,{aid,nid})
    after, archive = align_distribution_cash_flow_scope(before,*args)
    assert archive == [before]
    assert '812,386,051元' in after and 'PDF 第 97 页' in after
    assert '1,490,550,682元' in after and f'PDF 第 99 页）。[{aid}]' in after
    assert f'公告称经营活动现金流量净额为负。[{nid}]' in after
    assert '差异原因仍待核实' in after
    assert align_distribution_cash_flow_scope(after,*args) == (after,[])
    assert align_distribution_cash_flow_scope(before,[annual],name,{aid,nid}) == (before,[])
    yearly.pop()
    assert align_distribution_cash_flow_scope(before,*args) == (before,[])
def test_bond_timeline_requires_the_result_and_matching_board_decision():
    from report_agents.company_financial_review import align_bond_issuance_timeline
    from report_agents.company_source_review import evidence_id

    name='青禾制造股份有限公司'
    def source(title,date,key,pages):
        return {'title':name+title,'url':f'https://static.cninfo.com.cn/finalpage/{date}/{key}.PDF',
                'content':'\n'.join(pages),'source_metadata':{'document_pages':[
                    {'page':number,'text':text} for number,text in enumerate(pages,1)]}}

    result=source('关于2026年度第一期科技创新债券发行结果的公告','2026-10-24','1',[
        name+'\n关于2026年度第一期科技创新债券发行结果的公告\n'
        '发行总额为人民币5亿元，募集资金已于2026年10月23日到账。债券期限5年 起息日2026年10月23日。'
        '票面利率1.98% 发行价格100元。'])
    decision=source('第九届董事会第二十四次会议决议公告','2025-10-31','2',[
        name+'\n董事会决议公告\n公司于2025年10月30日召开董事会会议。',
        '将已注册未发行的中期票据期限由“不超过3年（含本数）”调整为“不超过5年（含本数）”。'
        '该议案同意票数为8票，反对票数为0票。'])
    collateral=source('关于为发行2026年度第一期科技创新债券提供反担保的公告','2026-09-22','3',[
        name+'\n关于为发行2026年度第一期科技创新债券提供反担保的公告\n'
        '公司审议通过了相关议案，拟由信用增进机构提供连带责任保证。',
        '本期债券的本金（不超过人民币5亿元）及相应票面利息。\n反担保房地产抵押合同\n'
        f'被担保方：甲信用增进股份有限公司\n担保方：{name}\n担保期限自取得抵押登记之日起。'])
    sources=[result,decision,collateral]
    receipt_id,decision_id,collateral_id=map(evidence_id,sources)
    original=(f'发行人披露，2026年度第一期科技创新债券实际发行人民币5亿元，募集资金于2026-10-23到账'
              f'（公告 PDF 第 1 页）。[{receipt_id}]下述2025年度募集说明书用于核对当期拟发行安排。')
    ids={receipt_id,decision_id,collateral_id}
    revised,archive=align_bond_issuance_timeline(original,sources,name,ids,as_of='2026-12-03')
    assert archive==[original] and '期限上限由3年调至5年' in revised
    assert '票面利率1.98%' in revised and '实际抵押登记及资金用途另核' in revised
    assert f'[{decision_id}]' in revised and f'[{collateral_id}]' in revised
    assert align_bond_issuance_timeline(revised,sources,name,ids,as_of='2026-12-03')==(revised,[])
    for available, cutoff in (([result,collateral],'2026-12-03'),(sources,'2026-10-22')):
        assert align_bond_issuance_timeline(original,available,name,ids,as_of=cutoff)==(original,[])



def test_bond_prospectus_keeps_proposed_amounts_distinct_from_receipt():
    from report_agents.company_financial_review import qualify_bond_prospectus_amounts
    from report_agents.company_source_review import evidence_id

    target = '青禾制造股份有限公司'
    cover = f'{target}2025年度第一期科技创新债券募集说明书 发行人 {target}'
    page = (
        '科技创新债券注册金额人民币20.00亿元。本期发行金额为10.00亿元。'
        '6亿元拟用于偿还金融机构借款，4亿元拟用于补充流动资金。'
    )
    original = {
        'title': '年度第一期科技创新债券募集说明书',
        'url': 'https://example.com/original.pdf',
        'content': cover + page,
        'source_metadata': {'document_pages': [
            {'page': 1, 'text': cover}, {'page': 26, 'text': page},
        ]},
    }
    paragraph = (
        f'根据《{target}2025年度第一期科技创新债券募集说明书》，'
        '发行人本次科技创新债券注册金额为人民币20.00亿元，本期发行金额为10.00亿元。'
        '募集资金用途明确划分为两部分：6亿元拟用于偿还金融机构借款，4亿元拟用于补充流动资金。'
    )
    receipt = '2026年度第一期科技创新债券实际发行人民币5亿元。'
    draft = paragraph + '\n\n' + receipt
    sid = evidence_id(original)
    revised, archive = qualify_bond_prospectus_amounts(draft, [original], target, {sid})
    assert archive == [paragraph]
    assert f'募集说明书 PDF 第 26 页）。[{sid}]' in revised
    assert '当期方案拟发行10.00亿元' in revised and receipt in revised
    assert qualify_bond_prospectus_amounts(revised, [original], target, {sid}) == (revised, [])
    assert qualify_bond_prospectus_amounts(draft, [original], target, set()) == (draft, [])
    mismatched = draft.replace('6亿元拟用于', '7亿元拟用于')
    assert qualify_bond_prospectus_amounts(mismatched, [original], target, {sid}) == (mismatched, [])


def test_history_bond_plan_requires_matching_issuer_amounts_and_use():
    from report_agents.company_financial_review import qualify_historical_bond_plan
    from report_agents.company_source_review import evidence_id

    target = '青禾制造股份有限公司'
    cover = (f'发行人 {target} 2025年度第一期科技创新债券募集说明书 '
             '注册金额 人民币20.00亿元 本期发行金额 人民币10.00亿元')
    use = '募集资金的使用。6亿元拟用于偿还金融机构借款，4亿元拟用于补充流动资金。'
    original = {
        'title': '年度第一期科技创新债券募集说明书',
        'url': 'https://example.com/prospectus.pdf',
        'content': cover + use,
        'source_metadata': {'document_pages': [{'page': 1, 'text': cover}, {'page': 26, 'text': use}]},
    }
    line = ('4. **2025年**：拟发行科技创新债券，注册金额20亿元，本期发行10亿元，'
            '资金用于补流及偿还借款，该事项处于计划/签约阶段。')
    sid = evidence_id(original)
    revised, archived = qualify_historical_bond_plan(line, [original], target, {sid})
    assert archived == [line]
    assert f'该期拟发行10亿元（PDF 第 1 页）。[{sid}]' in revised
    assert f'拟用6亿元偿还金融机构借款、4亿元补充流动资金（PDF 第 26 页）。[{sid}]' in revised
    assert qualify_historical_bond_plan(revised, [original], target, {sid}) == (revised, [])
    assert qualify_historical_bond_plan(line, [original], target, set()) == (line, [])
    wrong_amount = line.replace('10亿元', '11亿元')
    assert qualify_historical_bond_plan(wrong_amount, [original], target, {sid}) == (wrong_amount, [])

def test_fund_balance_archive_needs_a_matching_issuer_tranche_period_and_amount():
    from report_agents.company_financial_review import replayed_fund_balance_quotes
    from report_agents.company_source_review import evidence_id

    target = '青禾制造股份有限公司'
    native = [
        {'page': 1, 'text': target + '\n关于2025年年度募集资金存放与实际使用情况专项报告\n净额为人民币12,345,678.90元'},
        {'page': 2, 'text': '2020年非公开发行A股股票 截至2025年12月31日 二、募集资金净额1,234.57\n'
                            '三、报告期期末募集资金余额0.00'},
        {'page': 3, 'text': '截至2025年12月31日，公司募集资金专户存放情况如下：'
                            '2020年非公开发行A股股票 报告期末余额 账户状态 0.00 已注销'},
        {'page': 5, 'text': '2025年，公司所有募集资金投资项目已结项'},
    ]
    source = {'url': 'https://static.cninfo.com.cn/finalpage/2026-04-18/test.pdf', 'title': '募集资金专项报告',
              'content': '\n'.join(page['text'] for page in native), 'source_metadata': {'document_pages': native}}
    sid = evidence_id(source)
    section = (f'根据公开披露信息，{target}2020年非公开发行A股募集资金净额为12,345,678.90元'
               f'（约1,234.57万元）。截至2025年12月31日，该募投项目已全部结项，募集资金专户余额为0.00万元。[{sid}]')
    quote = ('据原文披露：「公司2020年非公开发行A股募集资金净额1,234.57万元，'
             '截至2025年12月31日，募投项目已全部结项，募集资金专户余额为0.00万元。」')
    replay = replayed_fund_balance_quotes
    assert replay(section, [quote], [source], target, {sid}) == {quote: section}
    for invalid in (quote.replace('1,234.57', '1,234.56'), quote.replace('2020年', '2019年'),
                    quote.replace('。」', '。累计投入517.45亿元。」')):
        assert not replay(section, [invalid], [source], target, {sid})
    assert not replay(section.replace('0.00万元', '1.00万元'), [quote], [source], target, {sid})
    assert not replay(section, [quote], [source], '另一发行人股份有限公司', {sid})
    corrected = section.replace(f'[{sid}]',
        f'在资金使用方面，2025年度投入金额为10.00万元，累计投入总额为100.00万元，约0.01亿元，'
        f'按募集资金专项报告原表列示。[{sid}]')
    old_amount = ('据原文披露：「公司2020年非公开发行募集资金净额12,345,678.90元，'
                  '截至2025年12月31日专户余额为零。本年度投入10.00万元，累计投入0.10亿元。」')
    assert not replay(corrected, [], [source], target, {sid}, corrections=[old_amount])
    native.append({'page':8,'text':'募集资金使用情况对照表 单位：万元 2020年非公开发行A股股票 '
                                  '本年度投入募集资金总额10.00 已累计投入募集资金总额：100.00'})
    assert replay(corrected, [], [source], target, {sid}, corrections=[old_amount]) == {old_amount: corrected}
    assert not replay(corrected.replace('0.01亿元', '0.10亿元'), [], [source], target, {sid}, corrections=[old_amount])
    assert not replay(corrected, [], [source], target, {sid}, corrections=[old_amount.replace('10.00万元', '9.00万元')])



def test_occupation_scope_refuses_to_treat_consistency_as_audit_of_transactions():
    from report_agents.company_financial_review import align_occupation_scope, replayed_occupation_scope
    from report_agents.company_source_review import evidence_id

    target = '青禾制造科技股份有限公司'
    topic = '非经营性资金占用及其他关联资金往来情况'
    cover = f'关于{target}\n{topic}\n汇总表的专项审计报告\n委托单位：{target}\n审计单位：远山会计师事务所'
    opinion = (f'{topic}的专项说明\n{target}\n{target}董事会：按照《上市公司监管指引第8号》，编制了后附的'
               f'2025年度{topic}汇总表。我们核对了所复核的会计资料和经审计的财务报表，'
               f'在所有重大方面没有发现不一致之处。我们并未对汇总表所载资料执行额外的审计程序。'
               f'本专项说明仅供{target}为2025年度报告披露使用。')
    source = {'title':topic, 'url':'https://static.cninfo.com.cn/statement.pdf', 'content':cover+'\n'+opinion,
              'source_metadata':{'document_pages':[{'page':1,'text':cover}, {'page':2,'text':opinion}]}}
    sid = evidence_id(source)
    current = ('* **关联资金往来专项说明**：会计师将2025年度公司编制的汇总表与审计时复核的会计资料和'
               '已审财务报表核对，未发现重大不一致。汇总表沿用财报审计程序，会计师未执行额外审计程序'
               f'（PDF 第 2 页）。[{sid}]')
    historic = f'据原文披露：「远山会计师事务所确认，青禾制造2025年度{topic}汇总表与审计财务报表内容在所有重大方面未发现不一致。'
    concise = historic + '」'
    detailed = historic + '该表依据《上市公司监管指引第8号》编制，仅供年度报告披露使用。」'
    args = ([source], target, {sid})
    revised, archived = align_occupation_scope(current, *args)
    assert archived == [current]
    assert '专项说明供该年度年报披露使用' in revised
    assert replayed_occupation_scope(revised, [concise, detailed], *args) == {concise:revised, detailed:revised}
    assert replayed_occupation_scope(current, [concise, detailed], *args) == {concise:current}
    assert not replayed_occupation_scope(revised.replace('未发现重大不一致','确认全部资金往来合规'), [concise], *args)
    assert not replayed_occupation_scope(revised, [concise.replace('远山','他所')], *args)


def test_revenue_deduction_ocr_requires_current_and_prior_column_geometry():
    from report_agents.company_revenue_deduction import _comparative_columns

    def line(text, x, y):
        return {'text':text,'confidence':.99,'box':[(x-10,y-8),(x+10,y-8),(x+10,y+8),(x-10,y+8)]}

    name = '青禾制造股份有限公司'
    labels = [
        ('营业收入金额', '1,000', '900'),
        ('营业收入扣除项目合计金额', '20', '45'),
        ('营业收入扣除项目合计金额占营业收入的比重', '2.00%', '5.00%'),
        ('营业收入扣除后金额', '980', '855'),
    ]
    words = [line(name,140,20),line('2025年度营业收入扣除情况表',140,45),
             line('本年度',200,100),line('上年度',300,100),line('（万元）',200,120),line('（万元）',300,120)]
    for n, (label, current, prior) in enumerate(labels):
        y = 160 + n*45
        words += [line(label,50,y),line(current,200,y),line(prior,300,y)]
    page = {'ocr_status':'accepted_transcription','ocr_lines':words}
    assert _comparative_columns(page,name,'2025') == [(row[1],row[2]) for row in labels]
    wrong_order = {**page, 'ocr_lines':[word for word in words if word['text'] not in {'980','855'}]
                   + [line('980',300,295),line('855',200,295)]}
    assert _comparative_columns(wrong_order,name,'2025') is None
    assert _comparative_columns({**page,'ocr_status':'low_confidence'},name,'2025') is None
    assert _comparative_columns(page,name,'2024') is None

def test_audit_key_matters_require_native_pages_and_matching_final_scope():
    from report_agents.company_financial_review import align_audited_key_matters, replayed_audited_key_matters
    from report_agents.company_source_review import evidence_id

    issuer = '样例科技股份有限公司'
    company = '样例科技'
    firm = '样例审计'
    old = (
        f'{firm}会计师事务所对{company}2025年度财务报表出具了标准无保留意见的审计报告，'
        '确认财务报表在所有重大方面公允反映了公司的财务状况、经营成果和现金流量。'
        '关键审计事项涵盖商誉减值测试、非上市股权公允价值计量以及一段时间内确认收入的实施和开发业务，'
        '显示审计机构对核心业务环节进行了重点核查。结合前述营业收入扣除专项说明，'
        '现有证据支持公司主营业务收入具备真实交易背景且经独立第三方验证，'
        '未发现指向虚构业务的负面证据或重大疑点。'
    )
    pages = [
        {'page': 1, 'text': issuer + '2025年年度报告'},
        {'page': 12, 'text': (
            f'一、审计意见{issuer}的财务报表公允反映其财务状况及2025年度的经营成果和现金流量。'
            '二、形成审计意见的基础。三、关键审计事项。我们不对这些事项单独发表意见。\n商誉减值测试\n'
        )},
        {'page': 13, 'text': (
            '非上市股权公允价值计量\n一段时间内确认收入的实施和开发业务\n'
            '检查重大实施和开发合同的条款，对合同抽取样本对履约进度进行复核，并重新测算收入。'
        )},
        {'page': 15, 'text': firm + '会计师事务所 中国注册会计师：张某'},
    ]
    source = {'title': issuer + '2025年年度报告', 'url': 'https://static.cninfo.com.cn/finalpage/example.pdf',
              'content': '\n'.join(p['text'] for p in pages), 'source_metadata': {'document_pages': pages}}
    indexed = {evidence_id(source)}
    mirror = {**source, 'url': 'http://dataclouds.cninfo.com.cn/mirror.pdf'}
    args = ([mirror, source], issuer, indexed | {evidence_id(mirror)})
    scoped, previous = align_audited_key_matters(old, *args)
    assert previous == [old]
    assert '抽样复核履约进度' in scoped and '已确认交易真实' not in scoped
    assert 'PDF 第 12 页' in scoped and 'PDF 第 13 页' in scoped
    assert replayed_audited_key_matters(scoped, [old], *args) == {old: scoped}
    assert not replayed_audited_key_matters(scoped.replace('抽样复核', '逐笔审核'), [old], *args)

    pages[2]['text'] = pages[2]['text'].replace('抽取样本', '')
    assert align_audited_key_matters(old, *args) == (old, [])
    assert not replayed_audited_key_matters(scoped, [old], *args)

def test_official_vote_binds_later_motion_without_crossing_missing_or_closed_pages():
    from report_agents.company_financial_review import _shareholder_approval
    from report_agents.company_source_review import evidence_id

    issuer = '样例软件股份有限公司'
    meeting = '2024年年度股东大会'
    title = issuer + meeting + '决议公告'
    motion = '变更注册资本'
    opening = title + '股东大会召开的时间：2025年4月18日'
    result = '议案名称：《公司关于变更注册资本的议案》审议结果：通过'
    files = [
        {'page':1,'text':opening},
        {'page':2,'text':'二、议案审议情况'},
        {'page':3,'text':result},
    ]
    source = {'title':title,'url':'https://static.cninfo.com.cn/finalpage/2025-04-19/sample.pdf',
              'content':opening + result,'source_metadata':{'document_pages':files}}
    sid = evidence_id(source)
    newspaper = {**source, 'url':'https://epaper.cs.com.cn/images/2025-04/19/sample.pdf',
                 'source_metadata':{'document_pages':[{'page':7,'text':opening + result}]}}
    local_ids = {sid,evidence_id(newspaper)}
    assert _shareholder_approval([newspaper,source],issuer,local_ids,meeting,motion,'2025-04-21') == (
        '2025年4月18日',sid,3)
    assert _shareholder_approval([source],issuer,{sid},meeting,motion,'2025-04-18') is None
    source['source_metadata']['document_pages'] = [files[0],files[2]]
    assert _shareholder_approval([source],issuer,{sid},meeting,motion,'2025-04-21') is None
    source['source_metadata']['document_pages'] = [
        files[0],{'page':2,'text':issuer + '董事会2025年4月18日'},files[2],
    ]
    assert _shareholder_approval([source],issuer,{sid},meeting,motion,'2025-04-21') is None

def test_registered_capital_prefers_equivalent_official_revision_and_rejects_value_conflicts():
    from decimal import Decimal
    from report_agents.company_financial_review import registration_capital_approval
    from report_agents.company_source_review import evidence_id

    issuer = '样例软件股份有限公司'
    title = issuer+'2024年年度股东大会决议公告'
    meeting_date = '股东大会召开的时间：2025年4月18日'
    proposal_title = issuer+'董事会决议公告'
    outcome = '议案名称：《公司关于变更注册资本的议案》审议结果：通过'
    vote = {'title':title,'url':'https://static.cninfo.com.cn/finalpage/2025-04-19/vote.pdf',
            'content':title+meeting_date+outcome,'source_metadata':{'document_pages':[
                {'page':1,'text':title+meeting_date}, {'page':2,'text':outcome},
            ]}}
    proposal = {
        'title':proposal_title,'url':'https://static.cninfo.com.cn/finalpage/2025-03-29/first.pdf',
        'content':'《关于变更注册资本的议案》公司登记的注册资本为120元，拟将注册资本变更为110元。'
                  '公司将相应修订章程。该议案将提交公司2024年年度股东大会审议。',
    }
    revised = {**proposal,'title':proposal_title+'（更新版）',
               'url':'https://static.cninfo.com.cn/finalpage/2025-03-29/updated.pdf'}
    choices = [proposal,vote,revised]
    ids = {evidence_id(source) for source in choices}
    assert registration_capital_approval(choices,issuer,ids,'2025-04-20') == (
        Decimal('120'),Decimal('110'),evidence_id(revised),'2025年4月18日',evidence_id(vote),2,None)
    revised['content'] = revised['content'].replace('110元','108元')
    assert registration_capital_approval(choices,issuer,ids,'2025-04-20') is None


def test_cloud_margin_reuse_requires_both_the_retained_text_and_the_official_row():
    from report_agents.company_financial_review import verified_cloud_margin_attribution
    from report_agents.company_source_review import evidence_id

    target='远帆股份有限公司'
    title=target+'2024年年度报告'
    pdf_line='云与软件业务 8,986,742,672 4,644,475,522 48.32 -7.29 -1.87 减少2.85个百分点'
    source={'title':title,'url':'https://static.cninfo.com.cn/finalpage/2025-03-29/1220000001.PDF','content':title,
            'source_metadata':{'document_pages':[
                {'page':1,'text':title},
                {'page':20,'text':'主营业务分行业 毛利率比上年 '+pdf_line},
            ]}}
    sid=evidence_id(source)
    lead='年报另列交付和研发指标。'
    old='其中，“云与软件业务”作为核心板块，毛利率为48.32%，较上年减少2.85个百分点，显示市场竞争加剧导致盈利空间收窄。'
    finding={'text':lead+old,'evidence_ids':[sid]}
    bullet=('- **云与软件业务收入**。本期 8,986,742,672 元，上年同期金额未单列，同比 -7.29%。'
            '毛利率为48.32%，较上年减少2.85个百分点；营业成本4,644,475,522元，同比下降1.87%'
            f'（年报 PDF 第 20 页）。[{sid}]该分行业表未将毛利率变动归因到竞争因素。')
    report=f'{lead}\n\n[{sid}]\n\n**2024年度合并经营数据补充**（本期、上年同期和同比见上表）\n\n{bullet}'
    assert verified_cloud_margin_attribution(report,finding,target,[source],{sid},'2026-12-03')
    assert not verified_cloud_margin_attribution(report.replace(lead,'年报另列交付指标。'),finding,target,[source],{sid},'2026-12-03')
    assert not verified_cloud_margin_attribution(report.replace('8,986,742,672','8,986,742,671'),finding,target,[source],{sid},'2026-12-03')
