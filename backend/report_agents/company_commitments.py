"""Project the current and comparative columns of an issuer's commitment note."""

import re
import unicodedata

from .company_diligence import exchange
from .company_editorial import compact
from .company_evidence import document_pages, get, source_body
from .company_financial_review import _COMMITMENT_CLAIM, _COMMITMENT_TABLE, money
from .company_governance import _table
from .company_management import iso
from .company_source_review import evidence_id
from .company_text import match_compact


_TITLE = '**资产负债表日承诺事项**'
_CAPTION = '投资承诺本期栏为空，表中按原件保留为未列示。'


def _disclosed_commitments(target, sources, indexed_ids, cutoff):
    for source in sources:
        sid = evidence_id(source)
        url = str(get(source,'url') or '')
        date = re.search(r'/(20\d{2}-\d{2}-\d{2})/',url)
        meta = get(source,'source_metadata') or {}
        if (sid not in indexed_ids or not url.startswith('https://') or not exchange(source) or not date
                or (cutoff and date[1]>cutoff) or source_body(source)[1]=='discovery_summary'
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        pages = document_pages(source)
        cover = match_compact('\n'.join(p['text'] for p in pages if p['page']<=2))
        if match_compact(target) not in cover or '半年度报告' not in cover:
            continue
        for page in pages:
            if page.get('native_text_issue'):
                continue
            body = unicodedata.normalize('NFKC',page['text'])
            for match in _COMMITMENT_TABLE.finditer(body):
                now, prior = (compact(match[key]) for key in ('current','prior'))
                if not iso(now) or not iso(prior) or not iso(prior)<iso(now)<=date[1]:
                    continue
                capital, prior_capital, investment, total, prior_total = (
                    money(match[key],'元') for key in ('capital','prior_capital','investment','total','prior_total')
                )
                if investment<=0 or total!=capital or prior_total!=prior_capital+investment:
                    continue
                if not re.search(rf'资本\s*承诺共计\s*{re.escape(match["capital"])}\s*元',
                                 body[match.end():match.end()+500]):
                    continue
                quote = compact(match[0].split('\n',1)[1])
                yield sid,page['page'],now,prior,capital,prior_capital,investment,total,prior_total,quote


def _commitment_report_table(row):
    sid,page,now,prior,capital,prior_capital,investment,total,prior_total,_ = row
    return '\n\n'.join((
        _TITLE,
        '\n'.join(_table(['项目（人民币元）',now,prior],[
            ['资本承诺',f'{capital:,f}',f'{prior_capital:,f}'],
            ['投资承诺','未列示',f'{investment:,f}'],
            ['合计',f'{total:,f}',f'{prior_total:,f}'],
        ])),
        f'半年报承诺事项原表（PDF 第 {page} 页）。[{sid}]{_CAPTION}',
    ))


def show_commitment_comparatives(section, target, sources, indexed_ids, cutoff=''):
    """Replace an already corrected narrative with its complete source comparison."""
    if _TITLE in section:
        if '资本承诺为' not in section or '投资承诺为' not in section:
            return section
        for row in _disclosed_commitments(target,sources,indexed_ids,cutoff):
            _,_,now,_,capital,_,investment,_,prior_total,_=row
            if _commitment_report_table(row) not in section:
                continue
            prior=(f'截至{now}，公司资本承诺为{capital:,f}元，投资承诺为{investment:,f}元，合计{prior_total:,f}元。')
            return section.replace(prior,'',1)
        return section
    if '承诺栏未列示金额' not in section:
        return section
    edits = []
    for row in _disclosed_commitments(target,sources,indexed_ids,cutoff):
        sid,page,now,prior,capital,_,investment,total,prior_total,_ = row
        old = (f'截至{now}，公司资本承诺为{capital:,f}元，投资承诺栏未列示金额，'
               f'承诺合计{total:,f}元；{prior}投资承诺为{investment:,f}元，承诺合计{prior_total:,f}元[{sid}]。')
        summary = (f'资本承诺方面，截至{now}，资本承诺及承诺合计均为{total:,f}元，投资承诺栏未列示金额'
                   f'（半年度报告 PDF 第 {page} 页）。[{sid}]')
        if section.count(old)==1 and section.count(summary)==1:
            edits.append((old,summary,row))
    if len(edits)!=1:
        return section
    old, summary, row = edits[0]
    table = _commitment_report_table(row)
    return section.replace(old,'\n\n'+table,1).replace(summary,'两期承诺事项及未列示项目见前表。',1)


def verified_commitment_rewrite(section, finding, target, sources, indexed_ids, cutoff=''):
    """Close the old quote only when its erroneous annotation is corrected in the table."""
    old = unicodedata.normalize('NFKC',finding['text'].strip())
    quoted = re.fullmatch(r'据原文披露[:：]「(?P<quote>.*?)」\s*注[:：]根据20\d{2}年半年度报告[，,](?P<claim>.+)',
                          old,re.S)
    if not quoted:
        return False
    claim = _COMMITMENT_CLAIM.fullmatch(quoted['claim'].rstrip('。'))
    if not claim or claim['total']:
        return False
    for row in _disclosed_commitments(target,sources,indexed_ids,cutoff):
        _,_,now,_,capital,_,investment,_,_,quote = row
        if (compact(quoted['quote'])==quote and iso(claim['date'])==iso(now)
                and money(claim['capital'],claim['capital_unit'])==capital
                and money(claim['investment'],claim['investment_unit'])==investment
                and _commitment_report_table(row) in section):
            return True
    return False
