"""Render comparable market and workforce tables from the issuer's HKEX application."""
from datetime import date
from decimal import Decimal
import re
from urllib.parse import urlsplit

from .company_diligence import issuer_heading
from .company_evidence import document_pages, source_body
from .company_governance import _table, get
from .company_source_review import evidence_id
from .company_text import match_text


_APPLICATION_PATH = re.compile(r'/app/sehk/(20\d{2})/\d+/documents/sehk(\d{2})(\d{2})(\d{2})\d+(?:_c)?\.pdf', re.I)
_NUMBER = r'\d+(?:\.\d+)?'
_MARKET_ROW = re.compile(rf'(?m)^(\d+)[ \t]*\.{{2,}}[ \t]*(本公司|公司[ \t]*[A-Z])[ \t]+({_NUMBER})[ \t]+({_NUMBER})%[ \t]+\d+[ \t]*$')
_PEOPLE_ROW = re.compile(rf'(?m)^([^\n.]+?)[ \t]*\.{{2,}}[ \t]*([\d,]+)[ \t]+({_NUMBER})[ \t]*%?[ \t]*$')


def _application_pages(source, target, cutoff):
    try:
        parsed = urlsplit(str(get(source, 'url') or ''))
    except ValueError:
        return '', {}
    path = _APPLICATION_PATH.fullmatch(parsed.path)
    metadata = get(source, 'source_metadata', {}) or {}
    if (parsed.scheme != 'https' or parsed.hostname not in {'www1.hkexnews.hk', 'www.hkexnews.hk'}
            or parsed.username or not path or path[1][-2:] != path[2]
            or source_body(source)[1] == 'discovery_summary'
            or metadata.get('entity_validation') in {'rejected', 'ambiguous', 'related_entity_context'}):
        return '', {}
    try:
        published = date(int(path[1]), int(path[3]), int(path[4])).isoformat()
    except ValueError:
        return '', {}
    pages = document_pages(source)
    if ((cutoff and published > cutoff) or not pages or pages[0]['page'] != 1
            or not issuer_heading(pages[:2], target)):
        return '', {}
    cover = match_text(pages[0]['text'][:2500])
    if '本申请版本' not in cover or '草拟本' not in cover:
        return '', {}
    return published, {p['page']: p['text'] for p in pages if not p.get('native_text_issue')}


def _market_comparison(pages):
    for number, raw in pages.items():
        if '本公司' not in raw or not re.search(r'市場佔有率|市场占有率', raw):
            continue
        table = match_text(raw).replace('\r', '')
        if not re.search(r'排名\s+公司\s+收入\s+市场占有率', table) or '人民币十亿元' not in table:
            continue
        context = ''.join(match_text(pages.get(number - 1, '')).split())
        scope = re.search(r'(中国[^。；，,\n]{2,28}市场)竞争格局以(20\d{2})年(?:的)?收入计[，,]', context)
        credit = ''.join(match_text(pages.get(number + 1, '')).split())
        commissioned = re.search(r'(?:我们|本公司)已委聘([^，。；]{2,25})对我们经营所在市场开展分析并编制行业报告', credit)
        rows = _MARKET_ROW.findall(table)
        if (not scope or not commissioned or len(rows) < 2 or rows[0][1] != '本公司'
                or [int(row[0]) for row in rows] != list(range(1, len(rows) + 1))
                or len({row[1] for row in rows}) != len(rows)
                or not all(Decimal(0) < Decimal(row[3]) <= Decimal(100) for row in rows)):
            continue
        return {'year':scope[2],'market':scope[1],'commissioner':commissioned[1],
                'context_page':number-1,'table_page':number,'method_page':number+1,'rows':rows}
    return None


def _market_block(pages, citation):
    market=_market_comparison(pages)
    if not market:
        return None
    return '\n'.join([
        f'港交所刊载的发行人上市申请稿列示了{market["year"]}年{market["market"]}的收入与市场份额'
        f'（PDF 第 {market["table_page"]} 页）。{citation} 研究由发行人委托{market["commissioner"]}编制'
        f'（PDF 第 {market["method_page"]} 页）。{citation}', '',
        *_table(['原表排名', '原表主体', '口径内收入（人民币十亿元）', '市场份额'],
                [[rank, name, revenue, share + '%'] for rank,name,revenue,share in market['rows']]), '',
        '对照沿用原表匿名标签。收入为所列市场口径，集团合并营收和其他产品、地域的排名按各自来源另列。',
    ])


def issuer_application_market_position(target, sources, cutoff='', *, indexed_ids=None):
    """Bind a share to the issuer, market, period, basis and commissioning disclosure."""
    candidates=[]
    for source in sources:
        sid=evidence_id(source)
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        published,pages=_application_pages(source,target,cutoff)
        if pages and (market:=_market_comparison(pages)):
            candidates.append({'source_id':sid,'published':published,**market})
    if not candidates:
        return None
    latest=max(market['published'] for market in candidates)
    matching={(market['source_id'],market['year'],market['market'],market['commissioner'],market['context_page'],
               market['table_page'],market['method_page'],tuple(market['rows'])):market
              for market in candidates if market['published']==latest}
    if len(matching)==1:
        return next(iter(matching.values()))
    return None


def _workforce_block(pages, citation):
    for number, raw in pages.items():
        if not re.search(r'全職僱員|全职雇员', raw):
            continue
        table = match_text(raw).replace('\r', '')
        scope = re.search(r'截至(20\d{2}年\d{1,2}月\d{1,2}日)按职能划分的全职雇员人数', table)
        if not scope or not re.search(r'职能\s+雇员人数\s+占总人数的\s*%', table):
            continue
        rows = [(label.strip(), count, share) for label, count, share in _PEOPLE_ROW.findall(table)]
        if len(rows) < 3 or rows[-1][0] != '总计' or Decimal(rows[-1][2]) != 100:
            continue
        total = int(rows[-1][1].replace(',', ''))
        counts = [int(row[1].replace(',', '')) for row in rows[:-1]]
        if (total <= 0 or sum(counts) != total or len({row[0] for row in rows}) != len(rows)
                or any(abs(Decimal(count) * 100 / total - Decimal(row[2])) > Decimal('0.15')
                       for count, row in zip(counts, rows))):
            continue
        parts = [f'发行人上市申请稿列示截至{scope[1]}的分职能全职在岗人数（PDF 第 {number} 页）。{citation}', '',
                 *_table(['职能', '全职人数', '占全职人数比例'],
                         [[label, count, share + '%'] for label, count, share in rows]), '']
        nearby = ''.join(match_text(pages.get(number + 1, '')).split())
        affected = re.search(r'此项人力调整主要影响([^。；]{2,65})等职能部门的雇员', nearby)
        if affected:
            parts += [f'申请稿称人员调整主要涉及{affected[1]}等职能（PDF 第 {number + 1} 页）。{citation}']
        parts += ['这张表反映期末在岗人数。若公开资料中仍未取得分职能离职数据，后续访谈可核对同期离职人数、'
                  '统计分母、人员范围及计算口径，再比较各职能的流失率。']
        return '\n'.join(parts)
    return None


def add_application_evidence(sections, target, sources, cutoff):
    supported = {
        5: ('同业对标', '#### 上市申请稿的同口径市场对照', _market_block),
        8: ('销售/研发/技术等核心岗位人员流失情况', '#### 上市申请稿的分职能在岗数据', _workforce_block),
    }
    candidates = {number: [] for number in supported if number in sections}
    if not candidates:
        return dict(sections)
    for source in sources:
        published, pages = _application_pages(source, target, cutoff)
        if not pages:
            continue
        citation = f'[{evidence_id(source)}]'
        for number in candidates:
            body = supported[number][2](pages, citation)
            if body:
                candidates[number].append((published, body))

    result = dict(sections)
    for number, items in candidates.items():
        section = sections[number]
        parent_title, title, _ = supported[number]
        parent = re.search(r'(?m)^###[ \t]+' + re.escape(parent_title) + r'[ \t]*$', section)
        if not parent:
            continue
        boundary = re.search(r'(?m)^###[ \t]+', section[parent.end():])
        end = parent.end() + boundary.start() if boundary else len(section)
        parent_body = section[parent.end():end]
        generated = r'(?m)^' + re.escape(title) + r'[ \t]*\n[\s\S]*?(?=^#{3,4}[ \t]|\Z)'
        retained = re.sub(generated, '', parent_body, count=1)
        if items:
            latest = max(published for published, _ in items)
            blocks = {body for published, body in items if published == latest}
            if len(blocks) == 1:
                retained = retained.rstrip() + '\n\n' + title + '\n\n' + blocks.pop() + '\n\n'
        if retained != parent_body:
            result[number] = section[:parent.end()] + retained.rstrip() + '\n\n' + section[end:].lstrip()
    return result
