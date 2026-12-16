"""Validate additive share-payment columns without guessing missing positions."""

import hashlib
import re
from urllib.parse import urlsplit

from .company_accounting_tables import amount, compact, number
from .company_evidence import document_pages, source_body
from .company_governance import _table, get
from .company_text import issuer_anchor


_TABLE = re.compile(r'(?m)(?:^[ \t]*\|[^\n]*\|[ \t]*\n?){3,}')
_SEPARATOR = re.compile(r':?-{2,}:?')
_PERIOD_COLUMN = re.compile(r'本期(?:授予|行权|解锁|失效)')
_MEASURES = {'数量', '金额', '数量(股)', '金额(元)', '(股)', '(元)'}
_FILING = re.compile(r'20\d{2}年(?:年度|半年度|第一季度|第三季度)报告')
_UNITS = re.compile(r'数量单位[：:]股金额单位[：:]元')
_NATIVE_BLANK_NOTE = '表中“—”表示原表该单元格留空。'
_GRID_LOCATOR = re.compile(r'股份支付原表（PDF 第 (\d+) 页）。\[(E-[0-9A-F]{12})\]')
_INTERIM_FEE_HEADERS = ['期间', '授予对象类别', '以权益结算的股份支付费用(元)', '数据来源']
_INTERIM_FEE_PERIOD = re.compile(r'(20\d{2})年1[-—–]6月')
_INTERIM_FEE_SOURCE = re.compile(r'I-[0-9a-f]{16}|PDF 第 \d+ 页 \[E-[0-9a-f]{12}\]', re.I)
_INTERIM_FEE_UNIT = re.compile(r'单位[:：]元币种[:：]人民币')
_NATIVE_FEES = re.compile(
    r'本期股份支付费用[^\n]*\n(?P<preamble>[^|]{0,260}?)'
    r'授予对象类别[ \t]+以权益结算的股份支付费用[ \t]+以现金结算的股份支付费用\s*\n'
    r'(?P<rows>(?:[^\n\d]+[ \t]+[\d,]+[ \t]*\n)+)'
)


def markdown_grids(text):
    for paragraph in _TABLE.finditer(text):
        yield [
            [cell.strip(' *\t') for cell in line.strip()[1:-1].split('|')]
            for line in paragraph[0].splitlines()
        ]


def share_payment_grid(rows):
    """Use explicit paired headers and retain every empty native cell."""
    if len(rows) < 3 or not rows[0]:
        return None
    headers = [compact(cell) for cell in rows[0]]
    if headers[0] != '授予对象类别':
        return None
    if headers[-1] in {'来源', '资料来源', '数据来源', '原件'}:
        if any(len(row) != len(headers) for row in rows):
            return None
        headers.pop()
        rows = [row[:-1] for row in rows]
    if len(rows[1]) == len(headers) and all(_SEPARATOR.fullmatch(c) for c in rows[1]):
        rows = [rows[0], *rows[2:]]
    data = rows[1:]
    if data and len(data[0]) == len(headers) and not compact(data[0][0]):
        # A merged group header spans the quantity and amount columns.
        subheaders = [compact(cell) for cell in data[0]]
        for index in range(1, len(headers), 2):
            if (headers[index + 1:index + 2] != [''] or
                    not _PERIOD_COLUMN.fullmatch(headers[index]) or
                    subheaders[index:index + 2] != ['数量', '金额']):
                return None
            headers[index:index + 2] = [headers[index] + '数量', headers[index] + '金额']
        data = data[1:]
    if len(headers) < 2 or any(not _PERIOD_COLUMN.match(header) for header in headers[1:]):
        return None
    if not data or any(len(row) != len(headers) for row in data):
        return None
    labels = [compact(row[0]) for row in data]
    if len(set(labels)) != len(labels) or any(not label for label in labels):
        return None
    return headers, data


def share_payment_table_errors(text):
    errors = []
    for rows in markdown_grids(text):
        grid = share_payment_grid(rows)
        if not grid:
            continue
        headers, data = grid
        # Skip partial views and nested subtotals. Check a declared total
        # only against rows that explicitly belong to the same table.
        if len(data) < 3 or compact(data[-1][0]) != '合计' or any(
                re.search(r'小计|其中|其他详见|部分列示', compact(row[0])) for row in data[:-1]):
            continue
        for index, header in enumerate(headers[1:], 1):
            period = _PERIOD_COLUMN.match(header)
            if header[period.end():] not in _MEASURES:
                continue
            total = number(amount(data[-1][index]))
            details = [compact(row[index]) for row in data[:-1]]
            values = [0 if detail in {'', '-', '—', '–'} else number(amount(detail)) for detail in details]
            if total is not None and all(value is not None for value in values) and sum(values) != total:
                errors.append(f'第8章股份支付表“{header}”明细与合计不符，需按原表核对列位')
    return list(dict.fromkeys(errors))


def checked_share_payment_grids(section, sources, target, indexed_ids, *, place_locators=False):
    """Bind corrected display cells to a native grid, including every blank."""
    from .company_source_review import evidence_id

    def values(rows):
        return tuple((compact(row[0]), *(compact(c) if compact(c) not in {'—', '–', '-'} else ''
                                        for c in row[1:])) for row in rows)

    grids=[]
    for match in _TABLE.finditer(section):
        tail=section[match.end():]
        if not tail.lstrip().startswith(_NATIVE_BLANK_NOTE):
            continue
        grid=share_payment_grid(next(markdown_grids(match[0])))
        paragraph=section[:match.start()].rstrip().rsplit('\n\n',1)[-1]
        periods=set(_FILING.findall(compact(paragraph)))
        note_end=tail.find('\n',tail.index(_NATIVE_BLANK_NOTE))
        locator=_GRID_LOCATOR.search(tail if note_end<0 else tail[:note_end])
        grids.append((match,grid,periods,locator))
    if not grids:
        return section,[]
    originals={}
    for source in sources:
        sid=evidence_id(source)
        meta=get(source,'source_metadata',{}) or {}
        if sid not in indexed_ids or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:
            continue
        raw,origin=source_body(source)
        if origin=='discovery_summary' or not issuer_anchor(raw,target)['matched']:
            continue
        for page in document_pages(source):
            if page.get('table_method')!='pdf_vector_grid' or not _UNITS.search(compact(page['text'])):
                continue
            periods=set(_FILING.findall(compact(page['text'])))
            for native in page.get('tables') or []:
                grid=share_payment_grid(native)
                if not grid or not periods:
                    continue
                headers,rows=grid
                columns=[i for i in range(1,len(headers)) if any(compact(row[i]) for row in rows)]
                if any(not headers[i].endswith(('数量','金额')) for i in columns):
                    continue
                display=(headers[0],*(headers[i]+('(股)' if headers[i].endswith('数量') else '(元)') for i in columns))
                signature=(display,values([[row[0],*(row[i] for i in columns)] for row in rows]))
                for period in periods:
                    originals.setdefault((period,signature),set()).add((page['page'],sid))
    checks=[]
    insertions=[]
    for match,grid,periods,locator in grids:
        matches=set()
        if grid and len(periods)==1 and not share_payment_table_errors(match[0]):
            headers,rows=grid
            matches=originals.get((next(iter(periods)),(tuple(headers),values(rows))),set())
        bound=(int(locator[1]),locator[2]) if locator else None
        if not bound and place_locators and len(matches)==1:
            bound=next(iter(matches))
            position=section.index(_NATIVE_BLANK_NOTE,match.end())+len(_NATIVE_BLANK_NOTE)
            insertions.append((position,f'股份支付原表（PDF 第 {bound[0]} 页）。[{bound[1]}]'))
        checks.append({'period':next(iter(periods)) if len(periods)==1 else '',
                       'status':'passed' if bound and bound in matches else 'source_grid_unverified',
                       **({'source':bound[1],'page':bound[0]} if bound else {})})
    for position,locator in reversed(insertions):
        section=section[:position]+locator+section[position:]
    return section,checks


def _interim_fee_originals(sources,target,indexed_ids):
    from .company_source_review import evidence_id

    originals={}
    for source in sources:
        sid=evidence_id(source)
        meta=get(source,'source_metadata',{}) or {}
        if sid not in indexed_ids or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}:
            continue
        raw,origin=source_body(source)
        if origin=='discovery_summary' or not issuer_anchor(raw,target)['matched']:
            continue
        host=urlsplit(get(source,'url') or '').hostname or ''
        official=any(host==domain or host.endswith('.'+domain) for domain in ('cninfo.com.cn','sse.com.cn','szse.cn'))
        for page in document_pages(source):
            period=re.search(r'(20\d{2})年半年度报告',compact(page['text'][:240]))
            native=_NATIVE_FEES.search(page['text'])
            if not period or not native or not _INTERIM_FEE_UNIT.search(compact(native['preamble'])):
                continue
            values=tuple((compact(label),number(amount(value))) for label,value in
                         re.findall(r'(?m)^([^\n\d]+?)[ \t]+([\d,]+)[ \t]*$',native['rows']))
            if values and values[-1][0]=='合计':
                originals.setdefault(period[1],[]).append((values,official,page['page'],sid))
    return originals


def verified_interim_fee_grid(section, sources, target, indexed_ids, year):
    """Return the displayed period grid only when its physical source matches."""
    originals=_interim_fee_originals(sources,target,indexed_ids).get(year,[])
    if not originals:
        return None
    proofs=set()
    for grid in markdown_grids(section):
        if [compact(cell) for cell in grid[0]]!=_INTERIM_FEE_HEADERS:
            continue
        current=None
        rows=[]
        if any(len(row)!=4 for row in grid[2:]):
            continue
        for period,label,value,locator in grid[2:]:
            if period:
                found=_INTERIM_FEE_PERIOD.fullmatch(compact(period))
                current=found[1] if found else None
            if current==year:
                rows.append((compact(label),number(amount(value)),locator))
        values=tuple((label,value) for label,value,_ in rows)
        for original,official,page,sid in originals:
            if (official and values==original
                    and all(locator==f'PDF 第 {page} 页 [{sid}]' for _,_,locator in rows)):
                proofs.add((values,page,sid))
    return proofs.pop() if len(proofs)==1 else None


def bind_interim_fee_table_sources(section, sources, target, indexed_ids):
    """Replace internal row identifiers only after matching the entire original period grid."""
    from .company_source_review import evidence_id

    tables=[match for match in _TABLE.finditer(section)
            if re.search(r'\bI-[0-9a-f]{16}\b', match[0], re.I)
            and [compact(cell) for cell in next(markdown_grids(match[0]))[0]]==_INTERIM_FEE_HEADERS]
    if not tables:
        return section,[]
    originals=_interim_fee_originals(sources,target,indexed_ids)

    archive=[]
    for match in reversed(tables):
        lines=match[0].splitlines(keepends=True)
        periods={}
        year=None
        for index,row in enumerate(next(markdown_grids(match[0]))[2:],2):
            if len(row)!=4 or not _INTERIM_FEE_SOURCE.fullmatch(row[3]):
                break
            if row[0]:
                period=_INTERIM_FEE_PERIOD.fullmatch(compact(row[0]))
                year=period[1] if period else None
            if year is None:
                break
            periods.setdefault(year,[]).append((index,compact(row[1]),number(amount(row[2])),row[3]))
        else:
            for year,rows in periods.items():
                values=tuple((label,value) for _,label,value,_ in rows)
                candidates=originals.get(year,[])
                if not candidates or {data for data,*_ in candidates}!={values}:
                    continue
                _,_,page,sid=min(candidates,key=lambda item:(not item[1],item[2],item[3]))
                for index,_,_,ref in rows:
                    if ref.startswith(('I-','i-')):
                        lines[index]=lines[index].replace(ref,f'PDF 第 {page} 页 [{sid}]',1)
        updated=''.join(lines)
        if updated!=match[0]:
            archive.append(match[0].rstrip())
            section=section[:match.start()]+updated+section[match.end():]
    return section,list(reversed(archive))


def replayed_interim_fee_tables(section, archived, sources, target, indexed_ids):
    """Accept a prior table only when the displayed replacement can be replayed exactly."""
    visible=set(section.split('\n\n'))
    replacements={}
    for prior in archived:
        if not prior.startswith('| 期间 |') or '以权益结算的股份支付费用' not in prior:
            continue
        revised,old=bind_interim_fee_table_sources(prior,sources,target,indexed_ids)
        if old==[prior] and revised in visible:
            replacements[prior]=revised
    return replacements


def merge_interim_fee_tables(section):
    """Keep the period comparison and point the later duplicate back to it."""
    blocks = re.split(r'(?m)(?=^### )', section)
    comparisons = {}
    archive = []
    citation_line = re.compile(r'(?m)^[ \t]*((?:\[E-[0-9A-F]{12}\][ \t]*)+)$', re.I)
    for index, block in enumerate(blocks):
        heading = re.match(r'^### ([^\n]+)', block)
        if not heading:
            continue
        for match in reversed(list(_TABLE.finditer(block))):
            grid = next(markdown_grids(match[0]))
            headers = [compact(cell) for cell in grid[0]]
            data = grid[2:]
            if headers == _INTERIM_FEE_HEADERS:
                if not citation_line.match(block[match.end():].lstrip('\n')):
                    continue
                current = ''
                groups = {}
                for row in data:
                    if len(row) != 4 or not _INTERIM_FEE_SOURCE.fullmatch(row[3]):
                        groups = {}
                        break
                    current = compact(row[0]) or current
                    period = _INTERIM_FEE_PERIOD.fullmatch(current)
                    if period:
                        groups.setdefault(period[1], []).append((compact(row[1]), number(amount(row[2]))))
                for year, values in groups.items():
                    if values and values[-1][0] == '合计' and all(value is not None for _, value in values):
                        comparisons.setdefault(year, []).append((tuple(values), heading[1]))
                continue
            if headers != ['授予对象类别', '本期股份支付费用(元)'] or not data or any(len(row)!=2 for row in data):
                continue
            intro = re.search(r'(?m)^此外，报告披露了本期分岗位的以权益结算股份支付费用，'
                              r'可作为人员结构及激励覆盖面的间接参考[：:]\s*\Z',
                              block[:match.start()])
            periods = set(re.findall(r'(20\d{2})年\s*半年度报告', block[:match.start()]))
            citation = citation_line.search(block[match.end():])
            if not intro or len(periods)!=1 or not citation:
                continue
            year = periods.pop()
            values = tuple((compact(row[0]), number(amount(row[1]))) for row in data)
            if (values[-1][0] != '合计' or any(value is None for _, value in values)
                    or sum(value for _, value in values[:-1]) != values[-1][1]):
                continue
            known = {title for prior, title in comparisons.get(year, []) if prior==values}
            if len(known)!=1:
                continue
            title = known.pop()
            cites = citation[1].strip()
            archive.append(block[intro.start():match.end()].rstrip() + '\n\n' + cites)
            note = (f'{year}年上半年分岗位股份支付费用见本章“{title}”的对照表。'
                    '费用反映激励投入，无法据此推算岗位离职人数或流失率。' + cites)
            block = block[:intro.start()] + note + '\n\n' + block[match.end():].lstrip('\n')
        blocks[index] = block
    return ''.join(blocks), archive


def correct_share_payment_findings(findings, rows, originals, target):
    """Rebuild a mislabelled table from a uniquely bound native grid."""
    if not originals or not target or not any(share_payment_table_errors(f['text']) for f in findings):
        return findings
    sources = {}
    for source in originals:
        if (get(source, 'source_metadata', {}) or {}).get('entity_validation') in {
                'rejected', 'ambiguous', 'related_entity_context'}:
            continue
        text, origin = source_body(source)
        if origin != 'discovery_summary':
            sources[str(get(source, 'id'))] = (source, text)
    candidates = []
    named_issuer = {'公司名称', '公司中文名称', '公司的中文名称'}
    for source, text in sources.values():
        front = compact(text[:8000])
        periods = set(_FILING.findall(compact(text[:2500])))
        if not periods or not (
                issuer_anchor(text, target)['matched'] or
                re.search(r'\|(?:' + '|'.join(sorted(named_issuer)) + r')\|'
                          + re.escape(compact(target)) + r'\|', front)):
            continue
        tables = (table for page in document_pages(source) for table in page.get('tables') or [])
        for grid in [*tables, *markdown_grids(text)]:
            parsed = share_payment_grid(grid)
            if not parsed:
                continue
            headers, data = parsed
            if (not {'本期授予数量', '本期授予金额', '本期失效数量', '本期失效金额'} <= set(headers)
                    or len(set(headers)) != len(headers) or compact(data[-1][0]) != '合计'
                    or any(amount(cell) is None for row in data for cell in row[1:] if compact(cell))):
                continue
            # Compare the entire contiguous sequence of row labels and printed
            # values across serializations. The grid alone assigns columns.
            collapsed = ''.join(compact(cell) for row in data for cell in row)
            candidates.append((periods, collapsed, headers, data))
    if not candidates:
        return findings
    used = {row['information_id']: row for row in rows}
    updated = []
    for finding in findings:
        text = finding['text']
        broken = [match for match in _TABLE.finditer(text) if share_payment_table_errors(match[0])]
        if len(broken) != 1:
            updated.append(finding)
            continue
        match = broken[0]
        periods = set(_FILING.findall(compact(text)))
        bindings = []
        for iid in finding['information_ids']:
            row = used.get(iid)
            if row is None:
                continue
            quote = row['text']
            for proof in row.get('provenance', []):
                _, original = sources.get(str(proof.get('source_id')), (None, ''))
                if not original or not issuer_anchor(original, target)['matched']:
                    continue
                if hashlib.sha256(original.encode()).hexdigest() != row.get('context', {}).get('original_sha256'):
                    continue
                start = original.find(quote)
                if start < 0 or original.find(quote, start + 1) >= 0:
                    continue
                scoped = compact(original[max(0, start - 500):start + len(quote)]).replace('|', '')
                original_periods = set(_FILING.findall(compact(original[:2500])))
                for candidate_periods, collapsed, headers, data in candidates:
                    if (periods & original_periods & candidate_periods and collapsed in scoped
                            and _UNITS.search(scoped)):
                        bindings.append((headers, data))
        unique = {tuple(tuple(row) for row in [headers, *data]) for headers, data in bindings}
        if len(unique) == 1:
            headers, *data = unique.pop()
            _, drafted = share_payment_grid(next(markdown_grids(match[0])))
            by_label = {compact(row[0]): {amount(value) for value in row[1:]} for row in data}
            if any(compact(row[0]) not in by_label or
                   any(amount(value) not in by_label[compact(row[0])] for value in row[1:] if amount(value) is not None)
                   for row in drafted):
                updated.append(finding)
                continue
            # Keep every populated native column and its actual unit.
            columns = [i for i in range(1, len(headers)) if any(row[i] for row in data)]
            labels = [headers[0], *(headers[i] + ('(股)' if headers[i].endswith('数量') else '(元)')
                                    for i in columns)]
            replacement = '\n'.join(_table(labels, [
                [row[0], *(row[i] or '—' for i in columns)] for row in data
            ]))
            # Keep the existing evidence binding and unrelated tables/prose.
            # A note tied to the replaced columns cannot carry forward.
            tail = re.sub(r'\A\s*\*注[：:].{0,240}(?:本期解锁数量|本期失效).{0,240}\*[ \t]*\n',
                          '\n', text[match.end():])
            note = '\n\n表中“—”表示原表该单元格留空。权益工具失效数不能用于计算员工离职人数或流失率。\n'
            text = text[:match.start()] + replacement + note + tail
        updated.append(finding if text == finding['text'] else {**finding, 'text': text})
    return updated



def verified_legacy_share_payment_scope(section, finding, target, sources, indexed_ids):
    """Recheck misaligned awards and lapses without equating equity events to departures."""
    old = finding['text'].strip()
    period = re.match(re.escape(f'根据{target}')+r'(20\d{2})年半年度报告披露的股份支付明细',old)
    if not period or not share_payment_table_errors(old):
        return False
    year = period[1]
    fees = [rows for rows in markdown_grids(old) if [compact(x) for x in rows[0]] ==
            ['授予对象类别','本期股份支付费用(元)']]
    if len(fees)!=1 or any(len(row)!=2 for row in fees[0][2:]):
        return False
    expected_fees=tuple((compact(role),number(amount(value))) for role,value in fees[0][2:])
    verified = verified_interim_fee_grid(section,sources,target,indexed_ids,year)
    if not verified or verified[0]!=expected_fees:
        return False
    current = re.search(
        r'(?ms)^'+re.escape(period[0])+r'.*?\n\n(?P<table>(?:\|[^\n]*\|\n)+)\n'
        +re.escape(_NATIVE_BLANK_NOTE)+r'(?P<note>[^\n]+)$', section)
    if not current:
        return False
    grid = share_payment_grid(next(markdown_grids(current['table'])))
    if not grid or tuple(grid[0])!=(
        '授予对象类别','本期授予数量(股)','本期授予金额(元)','本期失效数量(股)','本期失效金额(元)'
    ):
        return False
    if not all(term in current['note'] for term in (
        '权益工具失效数不能用于计算员工离职人数或流失率',
        f'统计期间为{year}年1月1日至{year}年6月30日',
        '分岗位期初、期末在职人数及流失率分母和公式仍待核对',
        '本期“失效”的具体构成（是因离职还是因业绩未达标）',
    )):
        return False
    _,proofs = checked_share_payment_grids(current[0],sources,target,indexed_ids)
    return len(proofs)==1 and proofs[0]['status']=='passed' and proofs[0]['period']==f'{year}年半年度报告'
