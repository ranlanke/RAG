"""Follow an explicit document lead during the shared company gap search."""
import re
from urllib.parse import urljoin, urlsplit

from company_collection_audit import EXCHANGES as DISCLOSURE_DOMAINS
from search_results import canonical_source_url
from report_agents.company_evidence import source_body
from report_agents.company_text import match_compact


DOCUMENT = r'(?:报告|公告|说明书|意见书|决议|批复|问询函|回复|判决书|裁定书|决定书|通知|章程)'
QUOTED_TITLE = re.compile(r'《([^《》\n]{3,90}?' + DOCUMENT + r')(?:[（(]摘要[）)])?》')
DATED_DOCUMENT = r'(20\d{2}\s*年[^\n：:《》]{1,45}?' + DOCUMENT + r')'
SUMMARY_TITLE = re.compile(DATED_DOCUMENT + r'\s*[（(]?摘要')
DATED_TITLE = re.compile(DATED_DOCUMENT)
POINTER = re.compile(r'详见|全文|完整版|引自|来源于|根据|参见|摘自|请查阅|请阅读')
ATTACHMENT = re.compile(r'公告原文|全文|下载(?:公告|报告|原文)|查看(?:附件|原文)|附件|完整版')
ESG_REPORT = r'(?:可持续发展报告|环境社会[及与和]?治理(?:esg)?报告|esg报告)'
DISCLOSURE_MIRRORS = ('finance.sina.com.cn',)


def document_url(url, domains):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ''
        return (parts.scheme in {'http', 'https'} and not parts.username and not parts.password
                and parts.port in {None, 80, 443}
                and any(host == root or host.endswith('.' + root) for root in domains))
    except ValueError:
        return False


def document_fetch_url(url):
    if url.startswith('http://') and document_url(url, (*DISCLOSURE_DOMAINS, *DISCLOSURE_MIRRORS)):
        return 'https://' + url[7:]
    return url


def document_title(title, target):
    prefix = re.compile(r'^' + re.escape(target) + r'\s*[：:]?\s*')
    title = prefix.sub('', title.strip()).strip()
    dated = DATED_TITLE.search(title)
    if dated and match_compact(target) in match_compact(title[:dated.start()]):
        return title[dated.start():]
    return title


def document_key(text):
    return re.sub(r'[\W_]+', '', match_compact(text))


def document_identity(name):
    return re.sub(r'^(20\d{2})(?:年度?)?' + ESG_REPORT + r'$', r'\1可持续发展报告', document_key(name))


def named_leads(batches, sources, target):
    for query, items in batches:
        if not query.get('gap_question_id'):
            continue
        # Archived summaries can contain the pointer even if the new query does not return it.
        for item in [*items, *(s for s in sources if SUMMARY_TITLE.search(s['title'] or ''))]:
            title = str(item.get('title') or '')[:300]
            excerpt = str(item.get('summary') or '')[:1200]
            body = str(item.get('content') or '')[:2400]
            context = title + '\n' + excerpt + '\n' + body
            if match_compact(target) not in match_compact(context):
                continue
            # A provider's display title can describe the wrong PDF. Use the
            # document heading or confirm an attachment-only listing by title.
            hint = SUMMARY_TITLE.search(body[:1200]) or SUMMARY_TITLE.search(title)
            if not hint:
                dated = DATED_TITLE.search(title)
                if dated and ATTACHMENT.search(excerpt) and (
                        document_key(dated[1]) in document_key(excerpt + body)
                        or re.fullmatch(r'(?:公告内容)?(?:详见|请查阅)(?:公告)?附件[。.]?', excerpt.strip())):
                    hint = dated
            names = [hint[1]] if hint else []
            names.extend(match[1] for match in QUOTED_TITLE.finditer(context)
                         if POINTER.search(context[max(0, match.start()-32):match.end()+40]))
            for name in names:
                name = document_title(name, target)
                if name and '摘要' not in name:
                    yield query, name, item


def attachment_urls(page, target, name):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(page.get('raw_html') or '', 'html.parser')
    for link in soup.find_all('a', href=True):
        label = link.get_text(' ', strip=True)
        if '摘要' in label:
            continue
        address = urljoin(page.get('final_url') or page.get('requested_url') or '', link['href'])
        named = document_key(name) in document_key(label)
        if ATTACHMENT.search(label) or (named and match_compact(target) in match_compact(label)):
            yield address


def exact_original(text, target, name):
    cover = document_key(text[:4500])
    document = document_key(name)
    year = re.match(r'20\d{2}', document)
    if year and re.search(ESG_REPORT, document, re.I):
        # Disclosure titles and designed covers regularly name the same ESG report differently.
        pattern = year[0] + r'(?:年度?)?' + ESG_REPORT
        matches = [m for m in re.finditer(pattern, cover, re.I)]
        named = bool(matches) and not any(cover[m.end():].startswith('摘要') for m in matches)
    else:
        named = bool(document and document in cover and document + '摘要' not in cover)
    return named and document_key(target) in document_key(text[:12000])


def follow_originals(batches, saved_sources, target, domains, search, fetch, receipts):
    """Resolve at most two distinct documents. Search hits alone stay locators."""
    if not target or not any(query.get('gap_question_id') for query, _ in batches):
        return [], {}
    source_views = [{'title': s.title, 'url': s.url, 'content': body if origin != 'discovery_summary' else '',
                     'summary': s.summary} for s in saved_sources for body, origin in [source_body(s)]]
    trusted = (*DISCLOSURE_DOMAINS, *domains)
    allowed = (*trusted, *DISCLOSURE_MIRRORS)
    candidates = [item for _, items in batches for item in items]
    visited = {}
    additions, originals = [], {}
    attempted = 0

    def read(url):
        address = document_fetch_url(url)
        key = canonical_source_url(address)
        if key not in visited:
            visited[key] = fetch(address, allowed)
        return visited[key]

    leads = sorted(named_leads(batches, source_views, target),
                   key=lambda lead: document_key(lead[1]) not in document_key(lead[0]['query']))
    for question, name, lead in leads:
        key = document_key(name)
        identity = document_identity(name)
        if identity in receipts or attempted >= 2:
            continue
        if any(key in document_key(s['title']) and '摘要' not in str(s['title'] or '')
               and exact_original(s['content'], target, name) for s in source_views):
            receipts[identity] = {'status': 'already_archived', 'title': name}
            continue
        attempted += 1
        query = {**question, 'query': f'{target} {name} 公司公告', 'search_tier': 'open_web'}
        receipt = {'title': name, 'lead_url': lead.get('url'), 'question_id': question['gap_question_id'],
                   'query': query['query'], 'status': 'not_found', 'attempted_urls': [], 'fetch_failures': []}

        def record_fetch(url):
            result = read(url)
            status = result.get('status')
            if status and status not in {'done', 'empty', 'empty_pdf'}:
                receipt['fetch_failures'].append({'url': url, 'status': status})
            return result

        def find(rows):
            plausible = []
            for row in rows:
                url, title = str(row.get('url') or ''), str(row.get('title') or '')
                if not document_url(url, allowed):
                    continue
                title_match = key in document_key(title)
                year = re.match(r'20\d{2}', key)
                is_pdf = urlsplit(url).path.lower().endswith('.pdf')
                if '摘要' in title and (is_pdf or row is not lead):
                    continue
                # Search engines sometimes index an official PDF under a heading from its body.
                alias = is_pdf and document_url(url, trusted) and year and year[0] in title and '报告' in title
                excerpt_match = key in document_key(str(row.get('summary') or '')[:1500])
                if title_match or excerpt_match or alias:
                    priority = 0 if title_match and document_url(url, trusted) else 1 if alias else 2 if is_pdf else 3
                    plausible.append((priority, url))
            submitted = set(receipt['attempted_urls'])
            for _, url in sorted(dict.fromkeys(plausible), key=lambda pair: pair[0]):
                if url in submitted or canonical_source_url(url) in visited or len(receipt['attempted_urls']) >= 4:
                    continue
                submitted.add(url)
                receipt['attempted_urls'].append(url)
                page = record_fetch(url)
                links = [url] if page.get('pdf_signature_verified') else attachment_urls(page, target, name)
                for index, link in enumerate(dict.fromkeys(link for link in links if document_url(link, allowed))):
                    if index == 2:
                        break
                    raw = page if link == url else record_fetch(link)
                    if raw.get('pdf_signature_verified') and exact_original(raw.get('content') or '', target, name):
                        return raw.get('final_url') or link, raw
            return None

        # A matching landing page may already be in the first batch, including a named
        # official page with an attachment. Spend a query only if it cannot resolve the lead.
        found = find([lead, *candidates])
        if not found:
            # Leave room for fresh results if some original candidates were tried first.
            receipt['original_batch_attempts'] = receipt.pop('attempted_urls')
            receipt['attempted_urls'] = []
            request, rows = search(query)
            audit = request.get('search_result_audit') or {}
            states = (audit.get('engine_states') or {}).values()
            if request.get('person_search_status') == 'failed' or any(
                    state.get('status') in {'failed', 'error', 'unavailable'} for state in states):
                receipt['status'] = 'search_failed'
            found = find(rows)
        if found:
            url, original = found
            receipt.update(status='resolved', original_url=url)
            additions.append((query, [{'url': url, 'title': f'{target}：{name}', 'summary': '',
                'metadata': {'provider': 'document_followup', 'original_lead_url': lead.get('url'),
                             'original_lead_title': name}}]))
            originals[canonical_source_url(url)] = original
        elif receipt['status'] == 'not_found' and receipt['fetch_failures']:
            receipt['status'] = 'fetch_failed'
        receipts[identity] = receipt
    return additions, originals
