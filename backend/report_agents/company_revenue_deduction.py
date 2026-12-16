"""Recover the issuer's revenue deduction table and its separate assurance scope."""
from decimal import Decimal, ROUND_HALF_UP
import re

from .company_diligence import exchange
from .company_evidence import document_pages, get, source_body
from .company_financial_review import NUMBER, money
from .company_source_review import evidence_id
from .company_text import match_compact


_LABELS = ('营业收入金额', '营业收入扣除项目合计金额', '营业收入扣除项目合计金额占营业收入的比重', '营业收入扣除后金额')
_CURRENT = re.compile(
    rf'(?m)^公司编制的(?P<year>20\d{{2}})年度营业收入扣除情况表列示，营业收入(?P<gross>{NUMBER})万元，'
    rf'扣除房屋租赁等(?P<deducted>{NUMBER})万元后，金额为(?P<net>{NUMBER})万元，扣除比例为(?P<ratio>{NUMBER})%。'
    r'(?P<firm>[\u4e00-\u9fff]{2,25})就该表与年度财务报表及审计时所审核资料的重大一致性出具专项说明'
    r'（PDF 第 (?P<opinion>\d+)–(?P<table>\d+) 页）。\[(?P<eid>E-[A-F0-9]{12})\]$'
)
_LEGACY_OVERVIEW = re.compile(
    r'根据(?P<firm>[\u4e00-\u9fff]{2,25})会计师事务所出具的《(?P<year>20\d{2})年度营业收入扣除情况专项说明》，'
    rf'(?P<target>[^。\n]+?)(?P=year)年度营业收入为(?P<gross>{NUMBER})万元。'
    rf'经确认，扣除房屋租赁等非主业收入(?P<deducted>{NUMBER})万元后，主营业务收入金额为(?P<net>{NUMBER})万元，'
    rf'非主业收入占比(?:仅)?为(?P<ratio>{NUMBER})%。[^\n]*\n\n'
    r'(?P<table>\| 指标项目 \| 金额/比例 \| 备注 \|(?:\n\|[^\n]+\|){5})'
)


def _comparative_columns(page, target, year):
    if page.get('ocr_status') != 'accepted_transcription':
        return None
    words = []
    for line in page.get('ocr_lines', []):
        box = line.get('box', [])
        if len(box) != 4 or line.get('confidence', 0) < .90:
            continue
        x, y = (sum(point[axis] for point in box) / 4 for axis in (0, 1))
        height = max(p[1] for p in box) - min(p[1] for p in box)
        words.append((match_compact(line['text']), x, y, height))
    labels = {key: [word for word in words if word[0] == key]
              for key in ('本年度', '上年度', *_LABELS)}
    if any(len(items) != 1 for items in labels.values()):
        return None
    names = {word[0] for word in words}
    if target not in names or f'{year}年度营业收入扣除情况表' not in names:
        return None
    _, first, header_y, _ = labels['本年度'][0]
    _, second, other_y, height = labels['上年度'][0]
    if first >= second or abs(header_y - other_y) > height or not all(
        any(text in {'(万元)', '（万元）'} and abs(x - column) < (second - first) / 6 and header_y < y < header_y + height * 3
            for text, x, y, _ in words) for column in (first, second)
    ):
        return None
    values = []
    for label in _LABELS:
        _, x0, y0, h0 = labels[label][0]
        if not x0 < first or y0 <= header_y:
            return None
        row = []
        for column in (first, second):
            cell = [text for text, x, y, _ in words if abs(y - y0) <= h0 / 2
                    and abs(x - column) < (second - first) / 4 and re.fullmatch(NUMBER + r'%?', text)]
            if len(cell) != 1:
                return None
            row.append(cell[0])
        values.append(tuple(row))
    for gross, deduction, ratio, remainder in zip(*values):
        if not ratio.endswith('%') or any(value.endswith('%') for value in (gross, deduction, remainder)):
            return None
        total, amount, after = (money(v, '万元') for v in (gross, deduction, remainder))
        if total <= 0 or total - amount != after or (amount * 100 / total).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        ) != money(ratio[:-1], '元'):
            return None
    return values


def align_revenue_deduction(section, sources, target, indexed_ids):
    match = _CURRENT.search(section)
    if not match:
        return section, []
    claim = match.groupdict()
    for source in sources:
        if (claim['eid'] != evidence_id(source) or claim['eid'] not in indexed_ids or not exchange(source)
                or source_body(source)[1] == 'discovery_summary'):
            continue
        meta = get(source, 'source_metadata', {}) or {}
        if meta.get('entity_validation') in {'rejected', 'ambiguous', 'related_entity_context'}:
            continue
        pages = {p['page']:p for p in document_pages(source)}
        cover = match_compact(pages.get(1, {}).get('text', ''))
        opinion = match_compact(pages.get(int(claim['opinion']), {}).get('text', ''))
        if match_compact(target) not in cover or '营业收入扣除情况专项说明' not in cover:
            continue
        if not re.search(r'我们未发现后附情况表所载相关信息与[^。]{1,260}重大不一致', opinion):
            continue
        if not all(token in opinion for token in (
            target+'董事会', claim['firm'], claim['year']+'年度营业收入扣除情况专项说明',
            '编制了后附的', '情况表', '我们未发现', '会计资料', '财务报表', '重大不一致', '仅供', '年度报告披露使用',
        )):
            continue
        columns = _comparative_columns(pages.get(int(claim['table']), {}), match_compact(target), claim['year'])
        if not columns or tuple(row[0] for row in columns) != (
            claim['gross'], claim['deducted'], claim['ratio']+'%', claim['net']
        ):
            continue
        following = section[match.end():]
        old_table = re.match(r'\n\n(\| 指标项目 \| 金额/比例 \| 备注 \|(?:\n\|[^\n]+\|){5})(?!\n\|)', following)
        if not old_table or not all(num in old_table[1] for num in (claim['gross'], claim['deducted'], claim['net'], claim['ratio']+'%')):
            continue
        year = int(claim['year'])
        sid = claim['eid']
        body = (
            f"{claim['firm']}将公司编制的{year}年度营业收入扣除情况表与已审财务报表及审计资料核对，"
            f"未发现重大不一致。专项说明供该年度年报披露使用（PDF 第 {claim['opinion']} 页）。[{sid}]\n\n"
            f"公司原表按人民币万元列示两年金额（PDF 第 {claim['table']} 页）。[{sid}]\n\n"
            f"| 指标 | {year}年 | {year - 1}年 |\n| --- | ---: | ---: |\n"
            + '\n'.join(f'| {label} | {first} | {second} |' for label, (first, second) in zip(
                ('营业收入', '营业收入扣除额', '营业收入扣除比例', '营业收入扣除后金额'), columns))
        )
        return section[:match.start()]+body+following[old_table.end():], [match[0],old_table[1]]
    return section, []


def replayed_revenue_deduction(section, archived, sources, target, indexed_ids):
    paragraphs = [block for block in archived if _CURRENT.fullmatch(block)]
    tables = [block for block in archived if block.startswith('| 指标项目 | 金额/比例 | 备注 |')]
    for paragraph in paragraphs:
        claim = _CURRENT.fullmatch(paragraph)
        for table in tables:
            changed, old = align_revenue_deduction(paragraph+'\n\n'+table, sources, target, indexed_ids)
            if old != [paragraph,table] or changed not in section:
                continue
            quote = (f"据原文披露：「{claim['firm']}出具专项说明，确认公司{claim['year']}年度营业收入扣除情况表"
                     f"与其审计资料无重大不一致。{claim['year']}年营业收入{claim['gross']}万元，"
                     f"扣除房屋租赁等非主业收入{claim['deducted']}万元后，扣除后金额为{claim['net']}万元，"
                     f"扣除比例{claim['ratio']}%。」")
            if any(block.startswith(quote) and re.fullmatch(r'(?:\s*\[E-[A-F0-9]{12}\])*', block[len(quote):])
                   for block in archived):
                return {quote:changed}
    return {}


def verified_legacy_revenue_overview(text, target, replacements):
    """Identify the superseded overview only when its table and verified figures match."""
    prior = _LEGACY_OVERVIEW.fullmatch(text)
    if not prior or prior['target'] != target:
        return False
    table = [tuple(cell.strip() for cell in row.strip('|').split('|'))
             for row in prior['table'].splitlines()[2:]]
    expected = (
        (f"{prior['year']}年营业收入总额", prior['gross']+'万元'),
        ('非主业收入扣除额', prior['deducted']+'万元'),
        ('扣除后主营业务收入', prior['net']+'万元'),
        ('非主业收入占比', prior['ratio']+'%'),
    )
    if tuple(row[:2] for row in table) != expected:
        return False
    quote = (
        f"据原文披露：「{prior['firm']}出具专项说明，确认公司{prior['year']}年度营业收入扣除情况表"
        f"与其审计资料无重大不一致。{prior['year']}年营业收入{prior['gross']}万元，"
        f"扣除房屋租赁等非主业收入{prior['deducted']}万元后，扣除后金额为{prior['net']}万元，"
        f"扣除比例{prior['ratio']}%。」"
    )
    return quote in replacements
