from types import SimpleNamespace

from company_original_followup import exact_original, follow_originals, named_leads


def test_cover_accepts_disclosure_alias_but_checks_year_and_issuer():
    name = '2025年度可持续发展报告'
    assert exact_original('2025 环境、社会和治理报告\n北方软件', '北方软件', name)
    assert not exact_original('2024 环境、社会和治理报告\n北方软件', '北方软件', name)
    assert not exact_original('2025 ESG报告摘要\n北方软件', '北方软件', name)
    assert not exact_original('2025 ESG报告\n北方电气', '北方软件', name)


def test_original_uses_attachment_and_reuses_document_across_questions():
    target, name = '北方软件', '2024年度可持续发展报告'
    page = 'https://www.sse.com.cn/disclosure/report'
    attachment = 'https://www.sse.com.cn/disclosure/full.pdf'
    item = {'title': target + name + '摘要', 'url': page}
    batches = [({'gap_question_id': 'Q04-1', 'query': target + name}, [item])]
    documents = {
        page: {'final_url': page, 'raw_html': '<a href="full.pdf">公告原文</a>'},
        attachment: {'pdf_signature_verified': True, 'content': target + name + ' 本报告覆盖总部及各分公司。'},
    }
    receipts, requests = {}, []

    def fetch(url, domains):
        requests.append(url)
        return documents[url]

    def search(query):
        raise AssertionError('The attachment already resolves the lead')

    extra, prefetched = follow_originals(batches, [], target, (), search, fetch, receipts)
    assert requests == [page, attachment]
    assert extra[0][1][0]['url'] == attachment
    assert list(prefetched) == [attachment]
    assert next(iter(receipts.values()))['status'] == 'resolved'
    batches[0][0]['gap_question_id'] = 'Q09-2'
    item['title'] = target + '2024年度环境、社会和治理报告摘要'
    assert follow_originals(batches, [], target, (), search, fetch, receipts) == ([], {})
    assert requests == [page, attachment]


def test_original_search_uses_named_source_and_rejects_wrong_cover():
    target, name = '远峰科技', '2025年内部控制评价报告'
    source = SimpleNamespace(id=42, title='远峰科技2025年内部控制评价报告摘要',
        url='https://news.example.org/summary', content='', summary='请查阅完整报告', source_metadata={})
    batch = [({'gap_question_id': 'Q07-2', 'query': f'{target} {name}'}, [])]
    wrong = 'https://www.szse.cn/wrong.pdf'
    correct = 'https://www.szse.cn/right.pdf'
    queried, fetched, receipts = [], [], {}

    def search(question):
        queried.append(question['query'])
        return question, [
            {'title': target + name, 'url': 'https://unsafe.example.org/file.pdf'},
            {'title': target + name, 'url': wrong},
            {'title': target + name, 'url': correct},
        ]

    def fetch(url, domains):
        fetched.append(url)
        name_on_cover = '另一家公司' if url == wrong else target
        return {'pdf_signature_verified': True, 'content': name_on_cover + name}

    _, prefetched = follow_originals(batch, [source], target, (), search, fetch, receipts)
    assert queried == [f'{target} {name} 公司公告']
    assert fetched == [wrong, correct]
    assert list(prefetched) == [correct]


def test_original_lead_uses_pdf_heading_when_search_title_is_wrong():
    item = {'title': '北方软件2024年一季度报告', 'url': 'https://example.org/summary',
            'summary': '详见员工发展报告全文',
            'content': '北方软件股份有限公司\n2025年度可持续发展报告摘要\n请查看全文'}
    query = {'gap_question_id': 'Q08-1', 'query': '北方软件 2025年度可持续发展报告'}
    leads = list(named_leads([(query, [item])], [], '北方软件'))
    assert [name for _, name, _ in leads] == ['2025年度可持续发展报告']


def test_original_followup_skips_missing_named_lead_and_records_search_failure():
    target = '远峰科技'
    query = {'query': f'{target} 人员变更', 'gap_question_id': 'Q07-2'}
    candidate = {'title': f'{target}重视员工培训', 'url': 'https://example.org/news'}
    receipts = {}

    def search(question):
        return {**question, 'person_search_status': 'failed'}, []

    def fetch(url, domains):
        raise AssertionError('No eligible document URL')

    assert follow_originals([(query, [candidate])], [], target, (), search, fetch, receipts) == ([], {})
    assert not receipts
    candidate['summary'] = f'详情参见{target}《2025年内部控制评价报告》'
    assert follow_originals([(query, [candidate])], [], target, (), search, fetch, receipts) == ([], {})
    assert next(iter(receipts.values()))['status'] == 'search_failed'


def test_attachment_fetch_checks_redirect_before_requesting_it(monkeypatch):
    import socket
    import web_search

    requests = []

    def get(url, **kwargs):
        assert kwargs['allow_redirects'] is False
        requests.append(url)
        return SimpleNamespace(is_redirect=True, headers={'Location': 'http://127.0.0.1/attachment'})

    monkeypatch.setattr(socket, 'getaddrinfo', lambda *args, **kwargs: [(0, 0, 0, '', ('1.1.1.1', 443))])
    monkeypatch.setattr(web_search.requests, 'get', get)
    url = 'https://www.sse.com.cn/disclosure/report'
    result = web_search.web_search_provider.fetch_url(url, False, document_profile='company',
        document_domains=('sse.com.cn',))
    assert requests == [url]
    assert result['error'] == 'unapproved_document_domain'
