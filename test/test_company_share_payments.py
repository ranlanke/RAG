import hashlib
from types import SimpleNamespace

from report_agents.company_delivery_contract import assess_delivery
from report_agents.company_share_payments import (
    correct_share_payment_findings, markdown_grids, share_payment_grid, share_payment_table_errors,
)


def test_share_payment_grid_keeps_blank_unlock_cells():
    text = """| 授予对象类别 | 本期授予 | | 本期行权 | | 本期解锁 | | 本期失效 | |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | 数量 | 金额 | 数量 | 金额 | 数量 | 金额 | 数量 | 金额 |
| 销售人员 | | | | | | | 7,500 | 16,950 |
| 管理人员 | 7,500,000 | 6,225,000 | | | | | 60,000 | 135,600 |
| 研发人员 | | | | | | | 15,000 | 33,900 |
| 合计 | 7,500,000 | 6,225,000 | | | | | 82,500 | 186,450 |"""
    headers, rows = share_payment_grid(next(markdown_grids(text)))
    assert headers[5:] == ['本期解锁数量', '本期解锁金额', '本期失效数量', '本期失效金额']
    assert rows[1][5:] == ['', '', '60,000', '135,600']
    assert not share_payment_table_errors(text)


def test_wrong_share_payment_totals_cannot_pass_delivery():
    text = """## 8. 企业文化及人员流失情况

| 授予对象类别 | 本期解锁数量 (股) | 本期失效数量 (股) | 本期失效金额 (元) |
| --- | --- | --- | --- |
| 销售人员 | - | 7,500 | 16,950 |
| 管理人员 | 60,000 | 7,500,000 | 6,225,000 |
| 研发人员 | - | 15,000 | 33,900 |
| **合计** | **82,500** | **7,500,000** | **6,225,000** |
"""
    errors = share_payment_table_errors(text)
    assert len(errors) == 3
    assert set(errors) <= set(assess_delivery(SimpleNamespace(target_name='某公司'), text)['errors'])
    assert not share_payment_table_errors(text.replace('**合计**', '部分列示'))
    with_citations = '\n'.join(
        line + (' --- |' if line.startswith('| ---') else ' 来源 |' if line.startswith('| 授予对象') else ' [E-123] |')
        if line.startswith('|') else line for line in text.splitlines()
    )
    assert share_payment_table_errors(with_citations) == errors


def test_share_payment_repair_requires_same_issuer_period_and_saved_source():
    target = '样本科技股份有限公司'
    title = '2025年半年度报告'
    quote = '销售人员 1 4\n管理人员 10 30 2 8\n合计 10 30 3 12'
    source = SimpleNamespace(id=1, content=f'{target}\n{title}\n数量单位：股 金额单位：元\n{quote}')
    grid = SimpleNamespace(id=2, content=f"""{target}
{title}

| 授予对象类别 | 本期授予 | | 本期失效 | |
| --- | --- | --- | --- | --- |
| | 数量 | 金额 | 数量 | 金额 |
| 销售人员 | | | 1 | 4 |
| 管理人员 | 10 | 30 | 2 | 8 |
| 合计 | 10 | 30 | 3 | 12 |
""")
    rows = [{'information_id': 'I-0', 'text': quote, 'provenance': [{'source_id': '1'}],
             'decision': {'chapter': 8, 'status': 'use'},
             'context': {'original_sha256': hashlib.sha256(source.content.encode()).hexdigest()}}]
    findings = [{'finding_id': 'F-0', 'chapter': 8, 'information_ids': ['I-0'], 'text': f'''根据{title}，工具失效如下。

| 授予对象类别 | 本期失效数量 (股) | 本期失效金额 (元) |
| --- | --- | --- |
| 销售人员 | 1 | 4 |
| 管理人员 | 10 | 30 |
| 合计 | 3 | 12 |

另一项已审正文。'''}]
    corrected = correct_share_payment_findings(findings, rows, [source, grid], target)
    assert '| 管理人员 | 10 | 30 | 2 | 8 |' in corrected[0]['text']
    assert corrected[0]['text'].endswith('另一项已审正文。')
    assert corrected[0]['information_ids'] == findings[0]['information_ids']
    assert not share_payment_table_errors(corrected[0]['text'])
    assert correct_share_payment_findings(corrected, rows, [source, grid], target) == corrected

    from report_agents.company_reader_format import SHARE_PAYMENT_REVIEW_PENDING, excerpt_appendix, reading_projection
    options={'target':target,'sources':[source,grid],'records':rows,'findings':findings}
    report='## 8. 人员情况\n\n'+findings[0]['text']+'\n\n## 13. 信息来源\n'
    preview,archive=reading_projection(report,**options)
    assert SHARE_PAYMENT_REVIEW_PENDING in preview and not share_payment_table_errors(preview)
    gate='第8章股份支付表的期间、原件页码、列位或单元格未核对通过'
    assert gate in assess_delivery(SimpleNamespace(target_name=target),preview)['errors']
    assert '股份支付表校正前的正文' in excerpt_appendix(archive)
    assert reading_projection(preview,**options)==(preview,{})

    from report_agents.company_source_review import evidence_id
    source_grid=next(markdown_grids(grid.content))
    native=SimpleNamespace(title=f'{target}{title}',url='https://static.cninfo.com.cn/sample.pdf',
        content=source.content,source_metadata={'document_pages':[{
            'page':176,'text':f'{target}{title}\n数量单位：股 金额单位：元',
            'tables':[source_grid],'table_method':'pdf_vector_grid'}]})
    sid=evidence_id(native)
    indexed=preview+f'\n\n| {sid} | 8 | 原件 |\n'
    certified,_=reading_projection(indexed,target=target,sources=[native])
    project=SimpleNamespace(target_name=target,sources=[native])
    contract=assess_delivery(project,certified)
    assert SHARE_PAYMENT_REVIEW_PENDING not in certified
    assert contract['share_payment_checks']==[
        {'period':title,'status':'passed','source':sid,'page':176}]
    assert gate not in contract['errors']
    for old,new in (('| 销售人员 | — | — |','| 销售人员 | 0 | — |'),
                    ('本期失效金额(元)','本期解锁金额(元)'),('PDF 第 176 页','PDF 第 175 页')):
        assert old in certified and gate in assess_delivery(project,certified.replace(old,new,1))['errors']

    grid.content = grid.content.replace(title, '2024年半年度报告')
    assert correct_share_payment_findings(findings, rows, [source, grid], target) == findings
    grid.content = grid.content.replace('2024年半年度报告', title)
    source.content += '\n原件已变化'
    assert correct_share_payment_findings(findings, rows, [source, grid], target) == findings


def test_reader_consolidates_identical_interim_fees_and_preserves_sources():
    from report_agents.company_reader_format import reading_projection

    comparison = ('## 8. 人员\n\n### 团队激励\n\n'
                  '| 期间 | 授予对象类别 | 以权益结算的股份支付费用 (元) | 数据来源 |\n'
                  '| --- | --- | --- | --- |\n'
                  '| 2024年1-6月 | 销售人员 | 8 | I-0123456789abcdef |\n'
                  '| | 合计 | 8 | I-0123456789abcdef |\n'
                  '| 2025年1-6月 | 销售人员 | 12 | I-1234567890abcdef |\n'
                  '| | 合计 | 12 | I-1234567890abcdef |\n\n[E-A00000000001]\n\n')
    later = ('### 核心岗位流失\n\n根据2025年半年度报告。\n\n'
             '此外，报告披露了本期分岗位的以权益结算股份支付费用，可作为人员结构及激励覆盖面的间接参考：\n\n'
             '| 授予对象类别 | 本期股份支付费用 (元) |\n'
             '| --- | --- |\n| 销售人员 | 12 |\n| 合计 | 12 |\n\n'
             '其他已核证事实。\n\n[E-B00000000002]\n\n')
    suffix = '## 9. 司法\n\n其他章节原文。\n'
    report = comparison + later + suffix
    rendered, archive = reading_projection(report)
    assert rendered.startswith(comparison) and rendered.endswith(suffix)
    assert '2025年上半年分岗位股份支付费用见本章“团队激励”的对照表。' in rendered
    assert '费用反映激励投入，无法据此推算岗位离职人数或流失率。[E-B00000000002]' in rendered
    assert '其他已核证事实。' in rendered
    assert rendered.count('| 合计 | 12 |') == 1
    assert '| 合计 | 12 |' in archive[8][0] and '[E-B00000000002]' in archive[8][0]
    assert reading_projection(rendered) == (rendered, {})
    for counterexample in (later.replace('根据2025', '根据2024'), later.replace('12 |', '13 |'),
                           later.replace('[E-B00000000002]', '')):
        draft = comparison + counterexample + suffix
        assert reading_projection(draft) == (draft, {})


def test_interim_fee_table_links_each_period_to_exact_original_grid():
    from report_agents.company_reader_format import reading_projection
    from report_agents.company_share_payments import replayed_interim_fee_tables
    from report_agents.company_source_review import evidence_id

    target='青禾食品有限公司'
    def filing(year,page,fee):
        title=f'{target}{year}年半年度报告'
        body=(f'{title}\n4、本期股份支付费用\n单位：元 币种：人民币\n'
              '授予对象类别 以权益结算的股份支付费用 以现金结算的股份支付费用\n'
              f'销售人员 {fee}\n合计 {fee}\n其他说明\n无\n')
        return SimpleNamespace(title=title,url=f'https://static.cninfo.com.cn/{year}.pdf',content=body,
                               source_metadata={'document_pages':[{'page':page,'text':body}]})

    older=filing(2025,178,8)
    latest=filing(2026,177,12)
    one,two=evidence_id(older),evidence_id(latest)
    raw=('## 8. 人员\n\n### 团队激励\n\n'
         '| 期间 | 授予对象类别 | 以权益结算的股份支付费用 (元) | 数据来源 |\n'
         '| --- | --- | --- | --- |\n'
         '| 2025年1-6月 | 销售人员 | 8 | I-0123456789abcdef |\n'
         '| | 合计 | 8 | I-0123456789abcdef |\n'
         '| 2026年1-6月 | 销售人员 | 12 | I-1234567890abcdef |\n'
         '| | 合计 | 12 | I-1234567890abcdef |\n\n'
         f'## 13. 信息来源\n\n| {one} | 8 | 原件 |\n| {two} | 8 | 原件 |\n')
    rendered,archive=reading_projection(raw,target=target,sources=[older,latest])
    assert rendered.count(f'PDF 第 178 页 [{one}]')==2
    assert rendered.count(f'PDF 第 177 页 [{two}]')==2
    assert len(archive[8])==1 and 'I-1234567890abcdef' in archive[8][0]
    assert reading_projection(rendered,target=target,sources=[older,latest])==(rendered,{})
    assert set(replayed_interim_fee_tables(rendered,archive[8],[older,latest],target,{one,two}))==set(archive[8])
    wrong_page=rendered.replace('PDF 第 177 页','PDF 第 178 页')
    assert not replayed_interim_fee_tables(wrong_page,archive[8],[older,latest],target,{one,two})
    wrong=raw.replace('| 合计 | 12 |','| 合计 | 13 |')
    revised,_=reading_projection(wrong,target=target,sources=[older,latest])
    assert 'I-1234567890abcdef' in revised and f'PDF 第 177 页 [{two}]' not in revised
