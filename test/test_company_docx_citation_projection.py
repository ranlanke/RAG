"""Actual DOCX bytes must keep prose on both sides of native citations."""
import io
import zipfile
from xml.etree import ElementTree as ET

import pytest

from docx_exporter import markdown_to_docx_bytes
from report_agents.company_delivery_contract import validate_docx
from report_agents.company_report_agent import COMPANY_REPORT_OUTLINE as OUTLINE


def report_with(body):
    return '\n\n'.join(
        f'## {n}. {title}' + ('（自动生成审计索引）' if n == 13 else '') + '\n\n' + (
            body if n == 6 else
            '| 证据编号 | 原件 |\n| --- | --- |\n| E-123456ABCDEF | 原始披露 |' if n == 13 else
            '具体正文内容必须完整保留以便阅读和核对。'
        ) for n, (title, _) in enumerate(OUTLINE, 1)
    )


@pytest.mark.parametrize('body', [
    '- 公司披露营业收入为人民币351.4百万元。[E-123456ABCDEF]（物理页30）',
    '公司新增产线计划尚未完成。[E-123456ABCDEF]该计划仍须股东会批准。',
    '收入本期为人民币0元。[E-123456ABCDEF]上年同期为人民币12.50万元。',
    'Remote-Northstar retained API_V2 unchanged.[E-123456ABCDEF]Subject to approval.',
    '| 项目 | 原值和条件 |\n| --- | --- |\n| 收入 | 351.4百万元[E-123456ABCDEF]（物理页30） |',
    '<!-- reviewed-case-table -->\n| 事项 | 金额 |\n| --- | --- |\n| 租赁纠纷 | 判付租金351.4万元[E-123456ABCDEF] |',
])
def test_exact_prose_after_native_citation_survives_export(body):
    report = report_with(body)
    payload = markdown_to_docx_bytes(report, outline=OUTLINE)
    result = validate_docx(payload, report, OUTLINE)
    assert result['docx_integrity_status'] == 'passed', result


def test_short_table_source_caption_stays_with_all_rows():
    table='| 项目 | 人数 |\n| --- | --- |\n| 研发 | 120 |\n| 合计 | 300 |'
    body=table+'\n\n表格来源（员工专业构成）：原件第 56 页。[E-123456ABCDEF]'
    payload=markdown_to_docx_bytes(report_with(body),outline=OUTLINE)
    w='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        root=ET.fromstring(archive.read('word/document.xml'))
    workforce,index=list(root.iter(w+'tbl'))
    rows=workforce.findall(w+'tr')
    assert all(row.find('.//'+w+'keepNext') is not None for row in rows)
    assert index.findall(w+'tr')[-1].find('.//'+w+'keepNext') is None


def test_explicit_original_page_is_clickable_without_replacing_evidence_bookmark():
    first, second = 'E-123456ABCDEF', 'E-ABCDEF123456'
    report = report_with(
        f'收入见三季报（PDF 第 6 页）。[{first}] 现金流见物理页15［{first}］。\n\n'
        f'其他说明见 PDF 第 8、9 页。［{first}］ 跨原件比较见 PDF 第 4 页。[{first}][{second}]\n\n'
        f'区间页见 PDF 第 124–125 页。［{first}］'
    ).replace('| 证据编号 | 原件 |\n| --- | --- |\n| E-123456ABCDEF | 原始披露 |',
              '| 证据编号 | 引用章节 | 原件 | 原文入口 |\n| --- | --- | --- | --- |\n'
              f'| {first} | 6 | 三季报 | https://example.com/report.PDF |\n'
              f'| {second} | 6 | 其他披露 | https://example.com/other.pdf |')
    payload = markdown_to_docx_bytes(report, outline=OUTLINE, document_kind='company_report')
    w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        document = ET.fromstring(archive.read('word/document.xml'))
        relationships = ET.fromstring(archive.read('word/_rels/document.xml.rels'))
    targets = {link.get('Target') for link in relationships if '#page=' in link.get('Target', '')}
    assert targets == {f'https://example.com/report.PDF#page={page}' for page in (6,8,9,15,124,125)}
    assert any(link.get(w+'anchor') == 'evidence_E_123456ABCDEF' for link in document.iter(w+'hyperlink'))
    assert validate_docx(payload, report, OUTLINE)['docx_integrity_status'] == 'passed'


def test_standalone_source_notes_keep_their_group_and_native_destinations():
    first, second = 'E-123456ABCDEF', 'E-ABCDEF123456'
    report = report_with(
        f'公司明确列示了收入、成本和计算口径。\n\n[{first}]\n\n[{second}]\n\n'
        f'| 指标 | 金额 |\n| --- | --- |\n| 营业收入 | 351.4万元 |\n\n[{first}]'
    ).replace(f'| {first} | 原始披露 |', f'| {first} | 原始披露 |\n| {second} | 补充披露 |')
    payload = markdown_to_docx_bytes(report, outline=OUTLINE, document_kind='company_report')
    w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        root = ET.fromstring(archive.read('word/document.xml'))
        body = list(root.find(w+'body'))
        notes = [p for p in body if any(s.get(w+'val') == 'CompanySource' for s in p.iter(w+'pStyle'))
                 and p.tag == w+'p']
        assert [tuple(link.get(w+'tooltip') for link in p.findall(w+'hyperlink')) for p in notes] == [
            (first, second), (first,)]
        assert [''.join(t.text or '' for t in p.iter(w+'t')) for p in notes] == ['来源1 · 来源2', '来源']
        assert body[body.index(notes[0])-1].find('.//'+w+'keepNext') is not None
        assert body[body.index(notes[1])-1].findall(w+'tr')[-1].find('.//'+w+'keepNext') is not None
        assert validate_docx(payload, report, OUTLINE)['docx_integrity_status'] == 'passed'
        notes[0].remove(notes[0].findall(w+'hyperlink')[-1])
        damaged = io.BytesIO()
        with zipfile.ZipFile(damaged, 'w') as output:
            for name in archive.namelist():
                output.writestr(name, ET.tostring(root) if name == 'word/document.xml' else archive.read(name))
        assert 'docx_source_note_changed' in validate_docx(damaged.getvalue(), report, OUTLINE)['docx_integrity_errors']


@pytest.mark.parametrize('multiple_sources',[False,True])
def test_chapter_alias_in_table_links_to_a_single_original_without_hiding_multiple_sources(multiple_sources):
    citation='I-1234567890abcdef'
    missing='I-0000000000000001'
    report=report_with(f'| 依据来源 | 金额 |\n| --- | --- |\n| {citation} | 351.4 百万元 |\n'
                       f'| {missing} | 仍待回溯 |')
    targets='E-123456ABCDEF、E-ABCDEF123456' if multiple_sources else 'E-123456ABCDEF'
    report=report.replace('| E-123456ABCDEF | 原始披露 |',
        '| E-123456ABCDEF | 原始披露 |\n| E-ABCDEF123456 | 另一原件 |\n\n### 章内证据编号对照\n\n'
        '| 章内编号 | 引用章节 | 对应原件编号 |\n| --- | --- | --- |\n'
        f'| {citation.upper()} | 第 6 章 | {targets} |\n'
        f'| {missing} | 第 6 章 | 待回溯原件 |')
    payload=markdown_to_docx_bytes(report,outline=OUTLINE,document_kind='company_report')
    with zipfile.ZipFile(io.BytesIO(payload)) as package:
        root=ET.fromstring(package.read('word/document.xml'))
    w='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    names=[n.get(w+'name') for n in root.iter(w+'bookmarkStart')]
    anchors=[n.get(w+'anchor') for n in root.iter(w+'hyperlink')]
    alias='evidence_I_1234567890ABCDEF'
    assert names.count(alias)==1 and anchors.count(alias)==int(multiple_sources)
    assert 'evidence_E_123456ABCDEF' in names and 'evidence_E_123456ABCDEF' in anchors
    assert 'evidence_I_0000000000000001' not in names+anchors
    assert validate_docx(payload,report,OUTLINE)['docx_integrity_status']=='passed'
    jump,=[n for n in root.iter(w+'hyperlink') if n.get(w+'tooltip')==citation.upper()]
    assert jump.get(w+'anchor')==(alias if multiple_sources else 'evidence_E_123456ABCDEF')
    assert ''.join(n.text or '' for n in jump.iter(w+'t'))=='来源'
    jump.set(w+'anchor','evidence_E_ABCDEF123456')  # Real bookmark, wrong direct link.
    corrupt_target=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(payload)) as original, zipfile.ZipFile(corrupt_target,'w') as altered:
        for name in original.namelist():
            altered.writestr(name,ET.tostring(root) if name=='word/document.xml' else original.read(name))
    assert 'docx_table_row_changed:6' in validate_docx(corrupt_target.getvalue(),report,OUTLINE)['docx_integrity_errors']
    jump.set(w+'anchor','missing_destination')
    corrupted=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(payload)) as original, zipfile.ZipFile(corrupted,'w') as altered:
        for name in original.namelist():
            altered.writestr(name,ET.tostring(root) if name=='word/document.xml' else original.read(name))
    assert 'docx_missing_native_citation_links' in validate_docx(corrupted.getvalue(),report,OUTLINE)['docx_integrity_errors']


def test_delivery_requires_both_citation_levels_in_the_reader_index():
    from types import SimpleNamespace
    from report_agents.company_delivery_contract import assess_delivery

    alias='I-1234567890ABCDEF'
    origin='E-123456ABCDEF'
    project=SimpleNamespace(target_name='样本股份有限公司',company_flow_version='chapter-flow')
    report=report_with(f'公司披露收入351.4百万元。［{origin}］\n\n| 收入 | 351.4百万元 | {alias} |')
    reference_row=f'| {alias} | 6 | {origin} |'
    report=report.replace(f'| {origin} | 原始披露 |',
        f'| {origin} | 原始披露 |\n\n| 章内编号 | 引用章节 | 对应原件编号 |\n| --- | --- | --- |\n{reference_row}')
    good=assess_delivery(project,report)
    assert not good['unresolved_information_citations'] and not good['unresolved_original_citations']
    for defective in (report.replace(reference_row,''),report.replace(reference_row,reference_row+'\n'+reference_row)):
        broken=assess_delivery(project,defective)
        assert broken['unresolved_information_citations']=={6:[alias]}
        assert '第6章有1个引文编号未在交付稿中闭合' in broken['errors']
    broken=assess_delivery(project,report.replace(f'| {origin} | 原始披露 |',''))
    assert broken['unresolved_information_citations']=={6:[alias]}
    assert broken['unresolved_original_citations']=={6:[origin]}
    assert '第6章有2个引文编号未在交付稿中闭合' in broken['errors']


def test_company_docx_gate_requires_actual_timeline_asset(tmp_path):
    figure=tmp_path/'timeline.svg'
    report=report_with(f'![股权时间线]({figure.as_posix()})')
    missing=markdown_to_docx_bytes(report,outline=OUTLINE,document_kind='company_report')
    assert 'docx_missing_embedded_figures' in validate_docx(missing,report,OUTLINE)['docx_integrity_errors']
    figure.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="50" height="50"/>','utf-8')
    present=markdown_to_docx_bytes(report,outline=OUTLINE,document_kind='company_report')
    assert validate_docx(present,report,OUTLINE)['docx_integrity_status']=='passed'


@pytest.mark.parametrize('before,after', [
    ('351.4百万元', '351.4万元'),
    ('（物理页30）', ''),
    ('仍须股东会批准', '已经获得股东会批准'),
    ('API_V2', 'APIV2'),
    ('Remote-Northstar', 'RemoteNorthstar'),
])
def test_projection_does_not_excuse_real_content_changes(before, after):
    report = report_with(
        'Remote-Northstar的API_V2收入为351.4百万元[E-123456ABCDEF]（物理页30）；'
        '新增产线仍须股东会批准。'
    )
    payload = markdown_to_docx_bytes(report, outline=OUTLINE)
    with zipfile.ZipFile(io.BytesIO(payload)) as original:
        root = ET.fromstring(original.read('word/document.xml'))
        changed = False
        for node in root.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t'):
            if before in (node.text or ''):
                node.text = node.text.replace(before, after)
                changed = True
        assert changed
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as edited:
            for name in original.namelist():
                edited.writestr(name, ET.tostring(root) if name == 'word/document.xml' else original.read(name))
    result = validate_docx(output.getvalue(), report, OUTLINE)
    assert result['docx_integrity_status'] == 'failed'
    assert 'docx_missing_prose:6' in result['docx_integrity_errors']
