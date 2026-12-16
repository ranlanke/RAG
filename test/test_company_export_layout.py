import io
import zipfile
from xml.etree import ElementTree as ET

from docx_exporter import markdown_to_docx_bytes

W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
URL='https://issuer.test/2026/0929/long_original_announcement.pdf?download=1&lang=cn'
INDEX=('## 13. 信息来源（自动生成审计索引）\n\n'
       '| 证据编号 | 支持章节 | 来源与关键摘要 | 台账定位 |\n'
       '| --- | --- | --- | --- |\n'
       '| E-ABC123DEF456 | 第 7 章 | 任命公告 | 原始链接 → '+URL+' |')


def exported(text):
    data=markdown_to_docx_bytes(text,title='公司报告排版核对')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return ET.fromstring(z.read('word/document.xml')),ET.fromstring(z.read('word/_rels/document.xml.rels'))


def test_standalone_emphasis_markers_do_not_print_in_table_notes():
    doc, _ = exported(
        '## 7. 团队\n\n| 条件 | 说明 |\n| --- | --- |\n'
        '| 金额 | 10 × 2<br>*注：只含当期。* |\n\n'
        '*资料来源：年度报告。*\n\n公式为 10 * 2。\n\n' + INDEX
    )
    labels = ''.join(node.text or '' for node in doc.iter(W+'t'))
    assert '注：只含当期。' in labels and '*注：只含当期。*' not in labels
    assert '资料来源：年度报告。' in labels and '*资料来源：年度报告。*' not in labels
    assert '公式为 10 * 2。' in labels


def test_company_index_short_link_keeps_exact_original_relationship_and_eid_jump():
    doc,rels=exported('## 7. 团队\n公司聘任披露。[E-ABC123DEF456]\n\n'+INDEX)
    labels=''.join(x.text or '' for x in doc.iter(W+'t'))
    assert '打开原件' in labels and URL not in labels
    assert URL in {r.get('Target') for r in rels}
    assert any(r.get(W+'anchor')=='evidence_E_ABC123DEF456' for r in doc.iter(W+'hyperlink'))
    assert any(r.get(W+'name')=='evidence_E_ABC123DEF456' for r in doc.iter(W+'bookmarkStart'))


def test_compact_source_title_index_preserves_links_and_evidence_bookmarks():
    index=INDEX.replace('来源与关键摘要','来源标题').replace('第 7 章','7')
    doc,rels=exported('## 7. 团队\n公司聘任披露。[E-ABC123DEF456]\n\n'+index)
    labels=''.join(x.text or '' for x in doc.iter(W+'t'))
    assert '打开原件' in labels and URL not in labels
    assert URL in {r.get('Target') for r in rels}
    assert any(r.get(W+'name')=='evidence_E_ABC123DEF456' for r in doc.iter(W+'bookmarkStart'))
    assert any(r.get(W+'val')=='CompanySource' for r in doc.iter(W+'pStyle'))
    assert any(r.get(W+'w')=='40' for r in doc.iter(W+'top'))


def test_long_company_alias_index_starts_on_a_new_page_with_all_links():
    index = INDEX + '\n\n### 章内证据编号对照\n\n'
    index += '| 章内编号 | 引用章节 | 对应原件编号 |\n| --- | --- | --- |\n'
    aliases = [f'I-{number:016X}' for number in range(132)]
    index += '\n'.join(f'| {alias} | 第 7 章 | E-ABC123DEF456 |' for alias in aliases)
    doc,_ = exported('## 7. 团队\n任命披露。[E-ABC123DEF456]\n\n'+index)
    body = list(doc.find(W+'body'))
    position = next(i for i, node in enumerate(body)
                    if ''.join(part.text or '' for part in node.iter(W+'t')) == '章内证据编号对照')
    heading,table = body[position:position+2]
    assert heading.find('.//'+W+'pageBreakBefore') is not None
    assert heading.find('.//'+W+'keepNext') is not None
    rows = table.findall(W+'tr')[1:]
    assert [row.find('.//'+W+'t').text for row in rows] == aliases
    assert all(row.find('.//'+W+'hyperlink').get(W+'anchor') == 'evidence_E_ABC123DEF456' for row in rows)



def test_bold_numbered_company_subheading_stays_with_its_content():
    doc, _ = exported('## 6. 经营信息\n\n**4. 会计口径与结构性风险**\n\n'
                      '* 公司披露其记账本位币为人民币。\n\n' + INDEX)
    paragraphs = list(doc.iter(W + 'p'))
    heading_position = next(
        index for index, paragraph in enumerate(paragraphs)
        if ''.join(run.text or '' for run in paragraph.iter(W + 't')) == '4. 会计口径与结构性风险'
    )
    assert paragraphs[heading_position].find('.//' + W + 'keepNext') is not None
    assert '公司披露其记账本位币' in ''.join(
        run.text or '' for run in paragraphs[heading_position + 1].iter(W + 't')
    )


def test_package_annex_links_remain_clickable_in_word():
    body=('参见[证据附件](evidence-annex.html)及[原表对照](reader-excerpts.html)。'
          '历史[内部路径](../outside.html)只保留名称。\n\n')
    doc,rels=exported(body+INDEX)
    links={''.join(x.text or '' for x in r.iter(W+'t')) for r in doc.iter(W+'hyperlink')}
    external={r.get('Target') for r in rels if r.get('TargetMode')=='External'}
    assert {'证据附件','原表对照'} <= links
    assert {'evidence-annex.html','reader-excerpts.html',URL} <= external
    assert '../outside.html' not in external


def test_company_table_repeats_header_and_keeps_short_rows_together():
    table='| 人员 | 职务 |\n| --- | --- |\n| 王甲 | 董事 |\n| 乙 | '+'长文本'*200+' |\n'
    doc,_=exported('## 7. 团队\n'+table+'\n'+INDEX)
    rows=doc.find('.//'+W+'tbl').findall(W+'tr')
    assert rows[0].find('.//'+W+'tblHeader') is not None
    assert rows[1].find('.//'+W+'cantSplit') is not None
    assert rows[2].find('.//'+W+'cantSplit') is None


def test_governance_tables_reserve_room_for_dates_and_source_links():
    structure=('| 项目 | 内容/状态 | 有效期/时点 | 依据来源及说明 |\n'
               '| --- | --- | --- | --- |\n'
               '| 实际控制人 | 王某 | 截至 2026-11-09 | 已核对年报第82页。[E-ABC123DEF456] |')
    edges=('| 关系起点 | 关系终点 | 原文关系 | 适用时点 | 出处 |\n'
           '| --- | --- | --- | --- | --- |\n'
           '| 王某 | 某公司 | 100% | 2025年年报披露 | [E-ABC123DEF456] |')
    doc,_=exported('## 2. 工商与治理\n\n'+structure+'\n\n'+edges+'\n\n'+INDEX)
    dates,links=[[
        int(col.get(W+'w')) for col in table.find(W+'tblGrid')
    ] for table in doc.findall('.//'+W+'tbl')[:2]]
    assert dates[2] >= 1800
    assert links[3] >= 1500 and links[4] >= 1700


def test_company_case_table_preserves_the_case_reference_with_its_awards():
    header='| 事项 | 当事人与角色 | 金额及性质 | 裁判或处理进展 | 执行或实际履行 | 来源 |\n'
    rule='| --- | --- | --- | --- | --- | --- |\n'
    medium='<br>'.join(['判项细节'*12]*5)
    large='<br>'.join(['超长判项'*20]*13)
    rows=lambda amount:f'| 房屋租赁合同纠纷 | 公司为原告 | {amount} | 平台所载一审判决 | 执行状态待核 | [E-ABC123DEF456] |\n'
    doc,_=exported('## 9. 司法\n\n'+header+rule+rows(medium)+rows(large)+'\n'+
                   '| 风险类别 | 状态 |\n| --- | --- |\n| 合规 | 待核 |\n\n'+INDEX)
    body=doc.find(W+'body')
    table=body.find(W+'tbl')
    head,first,long=table.findall(W+'tr')
    assert first.find('.//'+W+'cantSplit') is not None and long.find('.//'+W+'cantSplit') is None
    assert head.find('.//'+W+'tblHeader') is not None and head.find('.//'+W+'keepNext') is not None
    widths=[int(col.get(W+'w')) for col in table.find(W+'tblGrid')]
    assert sum(widths)==9026 and widths[0]>=1800 and widths[1]>=1600 and widths[2]>=2400
    spacer=list(body)[list(body).index(table)+1]
    assert spacer.tag==W+'p' and spacer.find('.//'+W+'spacing').get(W+'line')=='140'
    assert all(link.get(W+'anchor')=='evidence_E_ABC123DEF456' for link in table.iter(W+'hyperlink'))


def test_word_uses_portable_bullet_for_extracted_wingdings_marker():
    doc,_=exported('## 10. 专项\n\n重要内容提示： \uf06c 拟转让未实缴份额。\n\n'+INDEX)
    labels=''.join(node.text or '' for node in doc.iter(W+'t'))
    assert '重要内容提示： • 拟转让未实缴份额。' in labels
    assert '\uf06c' not in labels


def test_compact_table_citations_keep_full_index_destinations_and_leave_locator_text():
    second='E-222222ABCDEF'
    table=('| 事项 | 来源 |\n| --- | --- |\n'
           '| 股权状态 | [E-ABC123DEF456] |\n'
           f'| 交易记录 | [E-ABC123DEF456]、[{second}] |\n'
           '| 明细表 | PDF 第 82 页 [E-ABC123DEF456] |\n')
    doc,_=exported('## 2. 治理\n\n'+table+'\n'+INDEX+f'\n| {second} | 2 | 附件 | {URL} |')
    main,index=doc.findall('.//'+W+'tbl')
    cells=[row.findall(W+'tc')[1] for row in main.findall(W+'tr')[1:]]
    one=list(cells[0].iter(W+'hyperlink'))
    two=list(cells[1].iter(W+'hyperlink'))
    assert [node.find('.//'+W+'t').text for node in one+two]==['来源','来源1','来源2']
    assert [node.get(W+'tooltip') for node in one+two]==['E-ABC123DEF456','E-ABC123DEF456',second]
    assert [node.get(W+'anchor') for node in two]==['evidence_E_ABC123DEF456','evidence_'+second.replace('-','_')]
    assert 'PDF 第 82 页' in ''.join(node.text for node in cells[2].iter(W+'t') if node.text)
    assert second in [node.text for node in index.iter(W+'t')]


def test_registry_explanations_link_the_original_page_and_index_in_word():
    table=('| 字段 | 登记记录 | 来源 |\n| --- | --- | --- |\n'
           '| 注册资本 | 120万元 | 核准公告 PDF 第 3 页 [E-ABC123DEF456]<br>历史金额见附件 |\n')
    doc,rels=exported('## 2. 工商\n\n'+table+'\n'+INDEX)
    registry=doc.find('.//'+W+'tbl')
    notes=registry.findall(W+'tr')[1].findall(W+'tc')[2]
    text=''.join(node.text or '' for node in notes.iter(W+'t'))
    assert '核准公告 PDF 第 3 页' in text and '历史金额见附件' in text
    assert 'E-ABC123DEF456' not in text
    page_link, index_link=notes.iter(W+'hyperlink')
    assert page_link.find('.//'+W+'t').text=='PDF 第 3 页'
    relation=page_link.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
    assert {row.get('Id'): row.get('Target') for row in rels}[relation]==URL+'#page=3'
    assert index_link.get(W+'tooltip')=='E-ABC123DEF456'
    assert index_link.get(W+'anchor')=='evidence_E_ABC123DEF456'


def test_short_company_tables_stay_on_one_page_and_long_tables_can_flow():
    scores = '| 培训指标 | 原表数据 |\n| --- | --- |\n' + '\n'.join(
        f'| 指标{n} | {n}人 |' for n in range(1,6))
    report = '## 8. 人员\n**培训概况**\n\n'+scores+'\n\n'+scores+'\n| 另一项 | 6人 |\n\n'+INDEX
    doc,_=exported(report)
    small,large,index=doc.findall('.//'+W+'tbl')
    assert all(row.find('.//'+W+'keepNext') is not None for row in small.findall(W+'tr')[:-1])
    assert small.findall(W+'tr')[-1].find('.//'+W+'keepNext') is None
    assert large.find('.//'+W+'keepNext') is None
    assert index.find('.//'+W+'keepNext') is None


def test_company_annual_comparison_keeps_equal_width_for_each_period():
    table=('| 核验维度 | 具体指标/事项 | 2024年度/年末数值或状态 | 2023年度/年末数值或状态 | '
           '2022年度/年末数值或状态 | 会计期间与口径说明 | 数据来源 |\n'
           '| --- | --- | --- | --- | --- | --- | --- |\n'
           '| 现金流 | 筹资活动现金流入小计 | 530,916.32万元 | 722,198.69万元 | 1,031,755.24万元 | '
           '合并报表；人民币；经审计 | E-ABC123DEF456 |')
    doc,_=exported('## 6. 经营\n\n'+table+'\n\n'+INDEX)
    grid=doc.find('.//'+W+'tbl').find(W+'tblGrid')
    widths=[int(col.get(W+'w')) for col in grid]
    assert widths[2:5]==[1534]*3 and sum(widths)==9026


def test_company_operating_comparison_reserves_room_for_scope_and_changes():
    table=('| 核验维度 | 具体指标/事项 | 2025年度数值/状态 | 上年同期数值/状态 | 变动情况 | 口径说明（期间、币种、范围） | 证据编号 |\n'
           '| --- | --- | --- | --- | --- | --- | --- |\n'
           '| 整体财务表现 | 营业收入 | 9,181,696,358 元 | 9,152,729,443 元 | +0.32% | '
           '2025年度；人民币；合并报表 | [E-ABC123DEF456] |')
    doc,rels=exported('## 6. 经营\n\n'+table+'\n\n'+INDEX)
    operating=doc.find('.//'+W+'tbl')
    widths=[int(col.get(W+'w')) for col in operating.find(W+'tblGrid')]
    assert sum(widths)==9026 and widths[2]==widths[3]>=1700
    assert widths[0]>=810 and widths[4]>=1080 and widths[5]>=1600
    header,body=operating.findall(W+'tr')
    assert header.find('.//'+W+'tblHeader') is not None
    labels=[''.join(t.text or '' for t in cell.iter(W+'t')) for cell in header.findall(W+'tc')]
    assert labels==['核验维度','具体指标/事项','2025年度数值/状态','上年同期数值/状态','变动情况','口径说明（期间、币种、范围）','证据编号']
    assert {'9,181,696,358 元','+0.32%'} <= {t.text for t in body.iter(W+'t')}
    assert any(r.get(W+'anchor')=='evidence_E_ABC123DEF456' for r in body.iter(W+'hyperlink'))
    assert URL in {r.get('Target') for r in rels}


def test_company_quarter_and_annual_comparison_reserves_width_for_financial_amounts():
    table=('| 具体指标/事项 | 2025年1-3月 | 2024年度 | 2023年度 | 2022年度 | 口径与备注 |\n'
           '| --- | --- | --- | --- | --- | --- |\n'
           '| 经营活动现金流量净额 | -102,248.28 | 见上表 | 见上表 | 见上表 | 合并现金流量表，人民币万元 |')
    doc,_=exported('## 6. 经营\n\n'+table+'\n\n'+INDEX)
    grid=doc.find('.//'+W+'tbl').find(W+'tblGrid')
    widths=[int(col.get(W+'w')) for col in grid]
    assert widths[1:5]==[1444]*4 and sum(widths)==9026


def test_generic_export_keeps_shared_headers_without_company_table_profile():
    doc,_=exported('## 14. 信息来源\n| 来源 | URL |\n| --- | --- |\n| 原件 | '+URL+' |')
    assert URL in ''.join(x.text or '' for x in doc.iter(W+'t'))
    # Repeated headers are shared pagination behavior, not a company profile.
    assert doc.find('.//'+W+'tblHeader') is not None
    assert not any(style.get(W+'val') == 'CompanyTable' for style in doc.iter(W+'pStyle'))


def test_company_body_urls_are_not_hidden_by_source_index_compaction():
    doc,_=exported('## 7. 团队\n正文URL：'+URL+'\n\n'+INDEX)
    assert URL in ''.join(x.text or '' for x in doc.iter(W+'t'))


def test_company_roster_allocates_width_to_biography_and_stays_within_page_body():
    table='| 姓名 | 职务／披露时点 | 履历要点（公司自述） | 出处 |\n| --- | --- | --- | --- |\n| 王甲 | 董事 | 既往经历 | 原件 |\n'
    doc,_=exported('## 7. 团队\n'+table+'\n'+INDEX)
    t=doc.find('.//'+W+'tbl');widths=[int(x.get(W+'w')) for x in t.find(W+'tblGrid')]
    assert sum(widths)==11906-1440-1440
    assert widths[2]>2*widths[0] and widths[2]>widths[1]
    assert all(x.get(W+'val')=='top' for x in t.iter(W+'vAlign'))
    assert any(x.get(W+'val')=='CompanyTable' for x in t.iter(W+'pStyle'))


def test_company_heading_stays_with_following_content():
    doc,_=exported('## 7. 团队\n### 任职\n具体任职披露。\n\n'+INDEX)
    headings=[p for p in doc.iter(W+'p') if any(s.get(W+'val') in {'Heading1','Heading2','SectionHeading'} for s in p.iter(W+'pStyle'))]
    assert headings and all(p.find('.//'+W+'keepNext') is not None for p in headings)


def test_company_source_chapter_ranges_and_platform_locator_are_readable():
    index=INDEX.replace('第 7 章','第 1 章、第 2 章、第 3 章、第 5 章').replace('原始链接 → '+URL,'结构化记录 → qcc_company / 企查查-get_key_personnel-目标公司')
    doc,_=exported(index)
    text=''.join(x.text or '' for x in doc.iter(W+'t'))
    assert '第1—3、5章' in text and '企查查记录；按本行证据编号查项目台账' in text


def test_company_directory_links_to_actual_chapters_without_repeating_all_subheadings():
    doc,_=exported('## 7. 团队\n### 任职时间线\n具体任职披露。\n\n'+INDEX)
    anchors={r.get(W+'name') for r in doc.iter(W+'bookmarkStart')}
    jumps=[r for r in doc.iter(W+'hyperlink') if str(r.get(W+'anchor','')).startswith('company_chapter_')]
    assert len(jumps)==2 and all(r.get(W+'anchor') in anchors for r in jumps)
    text=''.join(r.text or '' for r in doc.iter(W+'t'))
    assert text.count('7. 团队')==3 and text.count('任职时间线')==1  # cover, directory and body
    ids=[r.get(W+'id') for r in doc.iter(W+'bookmarkStart')]
    assert len(ids)==len(set(ids))


def test_person_directory_preserves_existing_subheading_inventory():
    doc,_=exported('## 7. 人物履历\n### 任职时间线\n实际履历。')
    text=''.join(r.text or '' for r in doc.iter(W+'t'))
    assert text.count('任职时间线')==2
    assert not any(str(r.get(W+'anchor','')).startswith('company_chapter_') for r in doc.iter(W+'hyperlink'))


def test_company_narrative_keeps_its_citation_on_same_page():
    doc,_=exported('## 7. 团队\n具体任职披露及核验边界。[E-ABC123DEF456]\n\n'+INDEX)
    para=next(p for p in doc.iter(W+'p') if '具体任职披露及核验边界' in ''.join(t.text or '' for t in p.iter(W+'t')))
    assert para.find('.//'+W+'keepLines') is not None
    assert para.find('.//'+W+'keepNext') is None


def test_company_registry_allocates_space_for_business_scope_without_shrinking_font():
    doc,_=exported('## 2. 主体\n| 字段 | 登记记录 | 来源 |\n| --- | --- | --- |\n| 经营范围 | '+'生产经营范围'*40+' | [E-ABC123DEF456] |\n\n'+INDEX)
    widths=[int(x.get(W+'w')) for x in doc.find('.//'+W+'tbl').find(W+'tblGrid')]
    assert sum(widths)==9026 and widths[1]>2*widths[0] and widths[2]>=3200


def test_company_figure_does_not_repeat_existing_caption_and_keeps_accessible_description():
    import base64
    svg='<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect width="100" height="100"/></svg>'
    image='data:image/svg+xml;base64,'+base64.b64encode(svg.encode()).decode()
    doc,_=exported('## 2. 主体\n### 股权关系图\n\n![股权关系图]('+image+')\n\n'+INDEX)
    assert ''.join(r.text or '' for r in doc.iter(W+'t')).count('股权关系图')==1
    drawing=next(doc.iter('{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}docPr'))
    assert drawing.get('descr')=='股权关系图'


def test_company_word_export_preserves_ownership_labels_when_svg_text_turns_black():
    import base64
    svg=(b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
         b'<rect width="100" height="50" fill="#214767"/>'
         b'<text x="5" y="22" fill="#fff">26.96%</text></svg>')
    image='data:image/svg+xml;base64,'+base64.b64encode(svg).decode()
    body=f'## 2. 主体\n\n![股权控制路径]({image})\n\n![其他来源的图]({image})\n\n'+INDEX
    payload=markdown_to_docx_bytes(body,title='公司报告',document_kind='company_report')
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        updated=z.read('word/media/image1.svg')
        assert updated==svg.replace(b'#214767',b'#dceafa').replace(b'#fff',b'#14283c')
        assert z.read('word/media/image2.svg')==svg
        assert '26.96%' in ''.join(ET.fromstring(updated).itertext())


def test_company_case_table_hides_internal_marker_and_keeps_header_with_first_row():
    text=('## 9. 司法核查\n\n### 风险事项分类核查表\n\n<!-- reviewed-case-table -->\n'
          '| 事项 | 金额 |\n| --- | --- |\n| 租赁纠纷 | 判付租金 |\n\n'+INDEX)
    doc,_=exported(text)
    assert 'reviewed-case-table' not in ''.join(node.text or '' for node in doc.iter(W+'t'))
    header=doc.find('.//'+W+'tbl').find(W+'tr')
    assert all(cell.find('.//'+W+'keepNext') is not None for cell in header.findall(W+'tc'))
