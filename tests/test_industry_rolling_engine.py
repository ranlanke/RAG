"""Offline contract tests. Every model response and search result is local."""
import json
import re
from pathlib import Path

import pytest

import industry_chapter_research as bridge
import industry_corpus as corpus
import industry_rolling_engine as engine
from industry_chapter_specs import CHAIN, INDUSTRY_CHAPTER_SPECS, PLAYERS


SCOPE = dict(industry_name='光学模组', segments=['精密玻璃'], named_companies=['星河公司'])
CHAIN_TEXT = '上游星河公司生产精密玻璃，研磨良率是核心瓶颈。\n中游山海公司采用堆叠工艺完成光学模组装配。\n下游明光公司将模组用于车载成像。'
NEW = '星河公司于2025年向车载客户交付12万台光学模组。'


def source(key, body, **kwargs):
    return dict(url='https://example.test/' + key, title=key, content=body, **kwargs)


@pytest.mark.parametrize('s,expected', [
    (source('水滴研报', '第一章 行业目录\n第二章 市场份额\n买报告 咨询电话'), 'toc_shell_low_value'),
    (source('经济管理文库', '目录 第一章\n咨询电话 400-8888'), 'toc_shell_low_value'),
    (source('道客巴巴研究院', '目录\n' + CHAIN_TEXT), 'authoritative_research'),
    (source('产品年度报告', CHAIN_TEXT), 'company_official'),
    (dict(url='https://www.miit.gov.cn/a', title='公告', content='行业政策'), 'primary_policy'),
    (source('行业新闻', CHAIN_TEXT), 'industry_media')])
def test_source_tiers(s, expected):
    tier = corpus.classify_source_tier(s)
    assert tier['tier'] == expected and tier['reason']
    assert tier['is_shell'] == (tier['weight'] == 0)


def test_full_text_offsets_summary_and_incremental_cache(monkeypatch):
    body = '\r\n'.join(['  普通前言。  '] * 32 + ['## 下游进展', '  ' + NEW])
    s = source('第一份', body, summary='新增摘要：下游客户采购模组100台。', metadata={'publisher': '协会'})
    windows = corpus.iter_document_windows(body, max_chars=12)
    assert all(body[w['original_offset']:w['end_offset']] == w['quote'] and len(w['quote']) <= 12 for w in windows)
    assert windows[-1]['section_heading'] == '## 下游进展'
    calls = []
    def invoke(role, prompt):
        calls.append(role)
        return '{"records":[{"window_index":0,"quote":"虚构的原文"}]}'
    initial = corpus.review_sources_incremental([s], scope=SCOPE, invoke=invoke, max_windows_per_source=2)
    store = corpus.IndustryCorpusStore.from_dict(json.loads(json.dumps(initial['store'].to_dict())))
    assert {r['quote'] for r in store.records} == {NEW, s['summary']}
    old_ids = {r['evidence_id'] for r in store.records}
    for r in store.records:
        pos = r['original_offset']
        assert corpus.source_text(s)[pos:pos+len(r['quote'])] == r['quote']
        assert re.fullmatch(r'E-[A-Z0-9-]{6,}', r['evidence_id'])
    seen = []
    split = corpus.iter_document_windows
    def counted(text):
        seen.append(text)
        return split(text)
    monkeypatch.setattr(corpus, 'iter_document_windows', counted)
    calls.clear()
    another = source('第二份', CHAIN_TEXT)
    updated = corpus.review_sources_incremental([s, another], scope=SCOPE, store=store, invoke=invoke)
    assert (updated['reused_sources'], updated['reviewed_new_sources'], seen, calls) == (1, 1, [CHAIN_TEXT], ['industry_corpus_review'])
    calls.clear()
    seen.clear()
    corpus.review_sources_incremental([s, another], scope=SCOPE, store=store, invoke=invoke, target_chapters=[6])
    assert calls == seen == []
    altered = dict(s, content='客户采购10台。', summary='')
    corpus.review_sources_incremental([altered], scope=SCOPE, store=store, invoke=invoke)
    assert not old_ids.intersection(r['evidence_id'] for r in store.records)
    assert corpus.source_input_fingerprint(s) != corpus.source_input_fingerprint(dict(s, metadata={}))


def test_batch_extraction_and_bad_batch_fallback():
    lines = ['上游星河公司预计2028年交付%d台产品。' % i for i in range(1, 9)]
    def invoke(role, prompt, emit):
        data = json.loads(prompt.split('\n', 1)[1])
        if len(data['windows']) == 6:
            return {'records': [dict(window_index=0, quote='预计2028年交付1台产品', entities=['产品', '虚构公司'], chapters=[6, 99])]}
        return 'bad json'
    r = corpus.review_sources_incremental([source('研报', '\n'.join(lines))], scope=SCOPE, invoke=invoke)
    rows = r['store'].records
    assert len(rows) == 8 and rows[-1]['quote'] == lines[-1]
    assert rows[0]['original_offset'] == lines[0].index('预计')
    assert rows[0]['metrics'] == [dict(value='1', unit='台', period='2028年', is_forecast=True)]
    assert '虚构公司' not in rows[0]['entities'] and 99 not in rows[0]['chapters']


def test_pack_density_prioritization_budget_and_reprints():
    body = '\n'.join(f'企业客户已签约采购{i}台产品。' for i in range(32))
    distinct = [source(f'补充{i}', f'客户签约第{i}批。') for i in range(24)]
    store = corpus.review_sources_incremental([source('a', body), source('b', body), source('c', NEW),
                                              *distinct], scope=SCOPE)['store']
    anchors = dict(representative_companies=[dict(name='星河公司')])
    pack = engine.build_chapter_context_pack(store, 6, anchors=anchors)
    rows = pack['subtopics'][PLAYERS[0]]
    assert len(rows) == len({r['quote'] for r in rows}) == 24
    assert max(sum(r['source_id'] == sid for r in rows) for sid in {r['source_id'] for r in rows}) == 4
    assert rows[0]['quote'] == NEW
    bounded = engine.build_chapter_context_pack(store, 6, anchors=anchors, max_total_chars=80)
    assert sum(len(r['context_quote']) for r in bounded['evidence_map'].values()) <= 80


def test_multichapter_research_and_local_repair(tmp_path):
    events, searches = [], []
    shell = source('水滴研报', '第一章 目录\n购买报告')
    def search(query):
        searches.append(query)
        events.append(('search', query))
        return [source('补充披露', NEW), shell] if '星河公司' in query else [shell]
    def invoke(role, prompt, emit=None):
        data = json.loads(prompt.split('\n', 1)[1])
        events.append((role, data))
        if role == 'industry_section_draft' and data['heading'] == PLAYERS[0]:
            r = next(r for r in data['evidence'] if '星河公司' in r['quote'])
            return dict(markdown='星河公司位于上游，其产品包括精密玻璃。 [' + r['evidence_id'] + ']')
        if role == 'industry_targeted_rewrite' and data['heading'] == PLAYERS[0]:
            assert '精密玻璃' in data['anchors']['sub_segments']
            assert '星河公司位于上游' in data['previous']
            r = next(r for r in data['evidence'] if r['quote'] == NEW)
            previous = data['previous'].split('\n\n')[0]
            return dict(markdown=previous + '\n\n待人工复核稿 local_scope\n' + NEW + ' [' + r['evidence_id'] +
                        ']\n\n已覆盖全球全部客户。 [' + r['evidence_id'] + '] [E-ORPHAN] [12]')
        if role == 'industry_independent_verify':
            issues = [dict(text='已覆盖全球全部客户。', reason='客户范围外推')] if '已覆盖全球全部客户。' in data['markdown'] else []
            return dict(issues=issues)
        if role == 'industry_local_repair':
            return dict(replacement='交付范围限于所披露的车载客户。')
        return {}
    result = engine.run_rolling_chapters([2, 6], sources=[source('行业研究院', CHAIN_TEXT)],
               scope=SCOPE, invoke=invoke, search_fn=search, asset_dir=tmp_path)
    c2, c6 = result['chapters'].values()
    assert c2['assets'] and Path(c2['assets'][0]['path']).read_bytes().startswith(b'\x89PNG')
    assert '![产业链全景]' in c2['markdown'] and c2['markdown'].split('### 本章小结')[-1].strip()
    assert any(c['name'] == '星河公司' and c['layer'] == '上游' for c in c2['anchors']['representative_companies'])
    assert c6['review_stats']['reused_sources'] == 1 and c6['review_stats']['reviewed_new_sources'] == 0
    assert c6['incremental_reviews'][0]['new_records'] == 1
    assert 1 <= len(c6['queries']) == len(set(c6['queries'])) <= 6
    assert any('星河公司' in q for q in c6['queries']) and len(result['sources']) == 2
    assert '已覆盖全球全部客户' not in c6['markdown'] and '交付范围限于' in c6['markdown'] and NEW in c6['markdown']
    assert '星河公司位于上游' in c6['markdown']
    assert c6['dangling_citations'] == ['E-ORPHAN'] and c6['warnings']
    assert any(g.get('issue') == '客户范围外推' for g in c6['gap_ledger'])
    roles = [role for role, _ in events]
    edit = roles.index('industry_targeted_rewrite')
    first = next(i for i, (role, data) in enumerate(events) if role == 'industry_section_draft' and data['chapter'] == 6)
    diagnosis = roles.index('industry_gap_diagnosis', first)
    search_index = roles.index('search', diagnosis)
    assert first < diagnosis < search_index < roles.index('industry_corpus_review', search_index) < edit < roles.index('industry_local_repair')
    assert 'industry_independent_verify' in roles[roles.index('industry_local_repair')+1:]
    for c in (c2, c6):
        md = c['markdown']
        assert re.findall(r'^### (.*)$', md, re.M) == INDUSTRY_CHAPTER_SPECS[c['chapter']]['subheadings']
        assert c['citation_closure_rate'] == 1 and set(engine.REF.findall(md)) <= c['context_pack']['evidence_map'].keys()
        assert not engine.INTERNAL.search(md) and 'local_scope' not in md and '[12]' not in md
        assert all(' | '.join(t['columns']) in md for t in INDUSTRY_CHAPTER_SPECS[c['chapter']]['required_tables'] if not t['condition'])
    assert engine.SHARE_BOUNDARY in c6['markdown']


def test_budget_and_share_table():
    n = 0
    def search(query):
        nonlocal n
        n += 1
        return [source(str((n, i)), f'星河公司2025年在车载模组市场份额为{i}%。') for i in range(30)]
    result = engine.run_rolling_chapter(6, store=None, sources=[], scope=SCOPE, anchors={}, invoke=None, search_fn=search)
    assert len(result['sources']) == 15 and n == 1
    assert '市场集中度与份额核验表' in result['markdown']


def test_query_limit_across_two_rounds_and_shell_cache():
    shell = source('空壳', '目录\n第一章\n咨询电话')
    calls = []
    def search(query):
        calls.append(query)
        return [shell]
    result = engine.run_rolling_chapter(6, store=None, sources=[shell], scope=SCOPE, anchors={}, invoke=None, search_fn=search)
    assert len(set(calls)) == len(calls) == 6
    assert result['review_stats']['skipped_shell_sources'] == 1 and not result['store'].records
    cached = corpus.review_sources_incremental([shell], scope=SCOPE, store=result['store'])
    assert cached['reused_sources'] == 1 and cached['new_records'] == 0
    assert '市场集中度与份额核验表' not in result['markdown']


def test_bad_numeric_claim_and_failed_repair_preserve_supported_cells():
    store = corpus.review_sources_incremental([source('披露', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    eid = store.records[0]['evidence_id']
    ref = '[' + eid + ']'
    table = '| 样本梯队 | 星河公司 | 光学模组 | 交付12万台 | 市占率89% | ' + ref + ' |'
    spec = INDUSTRY_CHAPTER_SPECS[6]
    text = '### ' + PLAYERS[0] + '\n' + NEW + ref + '\n' + table
    def invoke(role, prompt):
        if role == 'industry_local_repair':
            return {'replacement': '市占率90%'}
        if role == 'industry_independent_verify':
            assert '市占率90%' not in json.loads(prompt.split('\n',1)[1])['markdown']
        return {'issues': []}
    result = engine.verify_and_repair_chapter(6, spec, text, pack, scope=SCOPE, invoke=invoke)
    assert '89%' not in result['markdown'] and '90%' not in result['markdown']
    assert table.replace('市占率89%', '公开资料未单列') in result['markdown']
    assert NEW + ref in result['markdown'] and result['gap_ledger']
    assert result['markdown'].startswith('## 6. 竞争格局\n')


def test_without_prior_layers_no_chart_or_invented_anchors(tmp_path):
    result = engine.run_rolling_chapter(2, sources=[], store=None, scope=SCOPE, anchors={}, invoke=None, asset_dir=tmp_path)
    assert result['assets'] == [] and not list(tmp_path.iterdir())
    assert result['anchors']['industry_name'] == '光学模组'
    assert result['anchors']['representative_companies'] == []
    assert [h for h in CHAIN if '### ' + h in result['markdown']] == CHAIN


def test_opt_in_and_old_entry_points(monkeypatch):
    monkeypatch.delenv('INDUSTRY_ROLLING_ENGINE_ENABLED', raising=False)
    assert not bridge.rolling_engine_enabled()
    assert bridge.run_rolling_chapter_subset(sources=[], scope={}, invoke=None) is None
    monkeypatch.setenv('INDUSTRY_ROLLING_ENGINE_ENABLED', 'true')
    monkeypatch.setenv('INDUSTRY_ROLLING_ENGINE_CHAPTERS', '2,6,2,99,bad')
    assert bridge.rolling_engine_chapters() == [2, 6]
    result = bridge.run_rolling_chapter_subset([1, 6], sources=[], scope={}, invoke=None)
    assert list(result['chapters']) == [6]
    assert len(INDUSTRY_CHAPTER_SPECS) == 16


def test_doc88_navigation_shell_and_research_brand():
    shell = dict(url='https://www.doc88.com/p-1.html', title='IDC中国智能体研报',
                 content='上传文档 首页 视图设置 缩略图 幻灯片 字体设置 微软雅黑。开通会员 下载。')
    assert corpus.classify_source_tier(shell)['is_shell']
    shell['content'] = CHAIN_TEXT
    assert corpus.classify_source_tier(shell)['tier'] == 'authoritative_research'
    assert corpus.classify_source_tier(source('九思行研', CHAIN_TEXT))['weight'] == .9


def test_focus_specificity_and_policy_weight():
    scope = {'industry_name': '智能体'}
    rows = [source('工信部政策原文', '新三样产业市场份额继续扩大。\n智能体行业份额持续受到关注。'),
            source('IDC中国报告', '企业Agent市场份额为25%。'),
            source('行业媒体', '智能体市场份额为32%。'),
            source('九思行研', '\n'.join(f'智能体厂商市场份额为{i}%。' for i in range(30, 48)))]
    store = corpus.review_sources_incremental(rows, scope=scope)['store']
    for kwargs in ({}, {'scope': scope}):
        pack = engine.build_chapter_context_pack(store, 6, **kwargs)
        quotes = [r['quote'] for r in pack['subtopics'][PLAYERS[1]]]
        titles = [r['source_title'] for r in pack['subtopics'][PLAYERS[1]]]
        assert titles.count('九思行研') == 4
        assert quotes.index('企业Agent市场份额为25%。') < quotes.index('智能体市场份额为32%。')
        assert titles[-2:] == ['工信部政策原文'] * 2
        assert quotes[-1].startswith('新三样')


def test_numeric_syntax_and_markdown_recovery():
    assert not engine._unsupported_numbers('1. 采用 GPT-4、Qwen3.7-flash 与 ToB 模式。', {})
    assert not engine._unsupported_numbers('2. （1）第2梯队使用3.0，未来3至5年参考CR5、TOP 10与五力。', {})
    assert engine._unsupported_numbers('Qwen3.7-flash份额为 20.5％。', {})
    assert engine._unsupported_numbers('企业在2025获得订单。', {})
    assert not engine._unsupported_numbers('2025份额为20.5％。[E-ABCDEF]', {
        'E-ABCDEF': {'quote': '2025年市场占比为 20.5%。'}})
    md = '先分析"客户"选择。\n\n再比较交付。'
    assert engine._extract_markdown_reply('{"markdown": "' + md + '"}') == md
    assert engine._extract_markdown_reply(json.dumps({'markdown': md})) == md
    assert engine._extract_markdown_reply(md) == md
    fence = chr(96) * 3
    assert engine._extract_markdown_reply(fence + 'markdown\n' + md + '\n' + fence) == md


def test_cross_sentence_brand_anchors():
    from industry_chapter_specs import extract_chapter2_anchors
    records = [{'quote': '中游提供智能体开发平台。字节跳动发布扣子。', 'entities': []},
               {'quote': '阿里云提供智能体开发环境。', 'entities': []},
               {'quote': '虚构导航品牌', 'source_tier': 'toc_shell_low_value'}]
    def invoke(role, prompt):
        return {'representative_companies': [
            dict(name='字节跳动', layer='中游', segment='开发平台', tier_hint='头部'),
            dict(name='阿里云', layer='中游', segment='开发平台'),
            dict(name='扣子', layer='侧游'), dict(name='虚构导航品牌', layer=''),
        ]}
    result = extract_chapter2_anchors(records, '### 产业链上下游全景图谱与结构剖析\n开发平台位于中游。', invoke)
    assert {r['name'] for r in result['representative_companies']} == {'字节跳动', '阿里云'}
    assert all(r['segment'] == '开发平台' for r in result['representative_companies'])


def test_chapter2_anchor_prompt_size_is_bounded():
    from industry_chapter_specs import extract_chapter2_anchors
    records = [{'quote': f'第{i}条：上游算力与中游智能体平台持续协同，阿里云提供开发环境。' + '说明' * 200,
                'entities': ['阿里云'], 'companies': ['阿里云']} for i in range(60)]
    seen_lengths = []
    def invoke(role, prompt):
        seen_lengths.append(len(prompt))
        return {'representative_companies': [dict(name='阿里云', layer='中游', segment='', tier_hint='')]}
    extract_chapter2_anchors(records, '长正文' * 6000, invoke)
    assert seen_lengths and max(seen_lengths) <= 16000


def test_repair_cap_no_midsentence_boundary_and_strips_fake_eids():
    store = corpus.review_sources_incremental([source('披露', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    eid = store.records[0]['evidence_id']
    ref = '[' + eid + ']'
    text = (f'### {PLAYERS[0]}\n2025年，随着开源生态快速普及等变化，星河公司向车载客户交付12万台光学模组 {ref} [E-key_drivers_constraints] [E-IDC Report]。')
    def invoke(role, prompt):
        if role == 'industry_independent_verify':
            return {'issues': [dict(text='开源生态快速普及', reason='未见细化描述')]}
        return {}
    result = engine.verify_and_repair_chapter(6, INDUSTRY_CHAPTER_SPECS[6], text, pack,
                                              scope=SCOPE, invoke=invoke, max_repairs_per_chapter=0)
    md = result['markdown']
    first_sec = md.split('### ' + PLAYERS[1])[0]
    assert '开源生态快速普及' not in first_sec
    assert engine.BOUNDARY in first_sec
    assert '[E-key_drivers_constraints]' not in md and '[E-IDC Report]' not in md
    assert ref in first_sec


def test_truncated_source_expands_without_resplitting(monkeypatch):
    s = source('长文', '\n'.join(['上游生产精密玻璃。'] * 30 + ['竞争者对客户议价形成替代压力。']))
    store = corpus.review_sources_incremental([s], scope=SCOPE, target_chapters=[2],
                                               max_windows_per_source=5)['store']
    assert not any('替代' in r['quote'] for r in store.records)
    store = corpus.IndustryCorpusStore.from_dict(json.loads(json.dumps(store.to_dict())))
    def forbidden(text):
        pytest.fail('cached source must not be split again')
    monkeypatch.setattr(corpus, 'iter_document_windows', forbidden)
    result = corpus.review_sources_incremental([s], scope=SCOPE, store=store, target_chapters=[6],
                                               max_windows_per_source=5, llm_review=False)
    assert result['new_records'] == 5 and any('替代' in r['quote'] for r in store.records)


def test_multi_chapter_offline_initial_index_and_incremental_llm_review():
    late = '新进入者影响光学模组客户议价与替代竞争。'
    index = source('原始资料', '\n'.join([CHAIN_TEXT] + ['上游企业生产精密玻璃。'] * 40 + [late]))
    reviewed = []
    evidence_keys = set()
    def invoke(role, prompt):
        data = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_corpus_review':
            reviewed.extend(data['windows'])
        if role == 'industry_section_draft' and data['evidence']:
            evidence_keys.update(data['evidence'][0])
        return {}
    def search(query):
        return [source('增量公告', NEW)] if '星河公司' in query else []
    result = engine.run_rolling_chapters(iter([2, 6]), sources=[index], scope=SCOPE, invoke=invoke,
                                         search_fn=search, initial_corpus_llm=False)
    assert reviewed == [NEW]
    assert evidence_keys == {'evidence_id', 'source_title', 'source_tier', 'quote', 'entities', 'companies', 'metrics'}
    six = result['chapters'][6]
    assert six['review_stats']['reused_sources'] == 1 and six['incremental_reviews'][0]['new_records'] == 1
    assert late in {r['quote'] for r in six['context_pack']['subtopics'][PLAYERS[2]]}


def test_spaced_evidence_and_near_match_table_header():
    store = corpus.review_sources_incremental([source('披露', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    eid = store.records[0]['evidence_id']
    spec = INDUSTRY_CHAPTER_SPECS[6]
    table = ('| 竞争梯队 | 代表企业/类型 | 核心产品 | 商业化 | 优劣势 | 来源 |\n'
             '| --- | --- | --- | --- | --- | --- |\n'
             '| 样本 | 星河公司 | 光学模组 | 交付12万台 | 产品布局 | [ ' + eid + ' ] |')
    result = engine.verify_and_repair_chapter(6, spec, '### ' + PLAYERS[0] + '\n' + table,
                                              pack, scope=SCOPE, invoke=None)
    assert '交付12万台' in result['markdown'] and '本项未单列披露' not in result['markdown']
    assert result['markdown'].count('| 竞争梯队 |') == 1
    assert '[' + eid + ']' in result['markdown'] and '[ ' + eid not in result['markdown']
    assert result['draft_citation_closure_rate'] == 1 and not result['gap_ledger']


def test_repair_fallback_no_source_dump_and_keeps_supported_table_cells():
    noise = '--- PDF page 19 ---\n来源：发现报告研究资料\n'
    chunk = '报告重点分析了扩大业务规模所需的渠道结构、交付能力和采购周期。' * 28
    store = corpus.review_sources_incremental([source('长披露', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    eid = store.records[0]['evidence_id']
    pack['evidence_map'][eid] = {'quote': noise + NEW + chunk}
    ref = '[' + eid + ']'
    row = '| 样本 | 星河公司 | 光学模组 | 交付12万台 | 份额99% | ' + ref + ' |'
    claim = '市场份额达到89%。'
    text = ('### ' + PLAYERS[0] + '\n' + noise + '客户范围有据可查。' + claim + claim + ref
            + '\n\n' + engine.BOUNDARY * 4 + '\n\n' + row)
    def invoke(role, prompt):
        payload = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_independent_verify' and row in payload['markdown']:
            return {'issues': [dict(line=row, text=row, reason='整行份额错误')]}
        return {}
    result = engine.verify_and_repair_chapter(6, INDUSTRY_CHAPTER_SPECS[6], text, pack,
                                              scope=SCOPE, invoke=invoke)
    md = result['markdown']
    assert '89%' not in md and '99%' not in md and chunk[:45] not in md
    assert 'PDF page' not in md and '发现报告' not in md and engine.BOUNDARY * 2 not in md
    assert '客户范围有据可查。' in md
    assert row.replace('份额99%', '公开资料未单列') in md


def test_legal_repair_survives_unstructured_review():
    store = corpus.review_sources_incremental([source('披露', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    ref = '[' + store.records[0]['evidence_id'] + ']'
    def invoke(role, prompt):
        return {'replacement': '该公司交付12万台。'} if role == 'industry_local_repair' else '{}'
    md = '### ' + PLAYERS[0] + '\n交付了99万台。 ' + ref
    result = engine.verify_and_repair_chapter(6, INDUSTRY_CHAPTER_SPECS[6], md, pack, scope=SCOPE, invoke=invoke)
    assert '该公司交付12万台。 ' + ref in result['markdown'] and result['warnings']


def test_clean_company_anchors_and_full_middle_stage(monkeypatch):
    noise = ['就是对公司', '国家科技', '一家公司', '也是创业公司', '头部基础模型公司',
             '数亿美元量级的公司', '多家海外智能体公司', '一人公司', '上海市杨浦区科技', '在新一轮科技']
    middle = '中游——AI智能体研发与集成商 工作内容:负责将上游的技术和资源进行整合，并把经过验证的模型能力接入企业工作流'
    body = '\n'.join([CHAIN_TEXT, middle, '、'.join(noise), '中游：阿里云、字节跳动和OpenAI提供平台。'])
    examples = dict(representative_companies=[{'name': n, 'layer': '中游'} for n in noise + ['阿里云', 'OpenAI']])
    captured = {}
    def render(spec):
        captured.update(spec)
        return b'png'
    monkeypatch.setattr(engine, 'render_industry_chain_diagram', render)
    def invoke(role, prompt):
        return examples if role == 'industry_chapter2_anchors' else {}
    r = engine.run_rolling_chapter(2, store=None, sources=[source('链路', body)], scope=SCOPE, anchors={},
                                   invoke=invoke)
    firms = {v['name'] for v in r['anchors']['representative_companies']}
    assert not set(noise) & firms and {'星河公司', '山海公司', '明光公司', '阿里云', '字节跳动', 'OpenAI'} <= firms
    assert middle in r['anchors']['chain_layers']['中游']
    detail = next(s['detail'] for s in captured['stages'] if s['label'] == '中游')
    assert '负责将上游的技术和资源进行整合' in detail and 40 <= len(detail) <= 90


def test_targeted_model_batches_are_bounded_but_rules_keep_all_windows():
    lines = [f'企业客户签约采购{i}台光学模组。' for i in range(25)] + ['颜色是红色。', '这是一条普通的语句。']
    batches = []
    def invoke(role, prompt):
        batches.append(json.loads(prompt.split('\n', 1)[1])['windows'])
        return {}
    kwargs = dict(sources=[source('资料', '\n'.join(lines))], scope=SCOPE, invoke=invoke, max_windows_per_source=30)
    result = corpus.review_sources_incremental(**kwargs, target_chapters=[6])
    assert len(batches) == 3 and sum(map(len, batches)) == 18
    assert all(q in lines[:25] for batch in batches for q in batch)
    assert [r['quote'] for r in result['store'].records] == lines
    batches.clear()
    corpus.review_sources_incremental(**kwargs)
    assert len(batches) == 5


def test_gap_diagnosis_caps_evidence_payload_and_company_queries():
    rows = {f'E-{i:06d}': dict(quote='这是客户选择平台的原文。' * 100, source_id=str(i)) for i in range(80)}
    spec = INDUSTRY_CHAPTER_SPECS[6]
    pack = dict(evidence_map=rows, subtopics={h: [] for h in spec['subheadings']})
    firms = [dict(name=f'品牌{i}') for i in range(8)] + [dict(name='国家科技')]
    def invoke(role, prompt):
        payload = json.loads(prompt.split('\n', 1)[1])
        assert len(prompt) <= 15000 and all(len(q) <= 240 for q in payload['evidence'].values())
        assert len(payload['representative_companies']) == 3
        return {}
    result = engine.diagnose_chapter_gaps(6, spec, pack, {'markdown': '分析。' * 1500}, scope=SCOPE,
                                          anchors={'representative_companies': firms}, invoke=invoke)
    assert all('品牌3' not in query and '国家科技' not in query for query in result['queries'])


def test_full_anchor_chain_and_actual_chapter_pngs(tmp_path, monkeypatch):
    import industry_chapter_specs as specs
    monkeypatch.delenv('INDUSTRY_ROLLING_ENGINE_CHAPTERS', raising=False)
    assert bridge.rolling_engine_chapters() == [2, 3, 4, 5, 6]
    policies = [f'北京市政府于202{i}年04月印发《产业专项规划{i}》，不得违规采集数据。' for i in range(1, 4)]
    figures = [f'202{i}年中国光学模组市场规模为{20*i}亿元。' for i in range(1, 4)]
    events = [f'202{i}年06月星河公司签约交付第{i}批产品，客户订单带动需求增长。' for i in range(1, 4)]
    library = [source('产业链', CHAIN_TEXT), source('政府公报', '\n'.join(policies)),
               source('研究院', '\n'.join(figures + ['行业已进入规模化商用阶段。', '市场规模复合增速CAGR为12%。'])),
               source('企业公告', '\n'.join(events))]
    seen = {}
    roles = []
    def invoke(role, prompt):
        roles.append(role)
        if role == 'industry_section_draft':
            payload = json.loads(prompt.split('\n', 1)[1])
            seen[payload['chapter']] = payload['anchors']
        return {}
    result = engine.run_rolling_chapters([2, 3, 4, 5, 6], sources=library, scope=SCOPE, invoke=invoke,
                initial_corpus_llm=False, incremental_corpus_llm=False, max_rewrites_per_round=1,
                search_fn=lambda q: [source('新公告', NEW)], asset_dir=tmp_path)
    assert 'industry_corpus_review' not in roles and roles.count('industry_targeted_rewrite') == 1
    assert any(c['incremental_reviews'] for c in result['chapters'].values())
    assert seen[3]['chain_layers'] and seen[4]['sub_segments']
    assert seen[5]['key_policy_titles'] and seen[5]['verified_market_figures']
    for k in ('representative_companies', 'policy_milestones', 'verified_market_figures',
              'verified_growth_rates', 'development_stage', 'milestone_events', 'commercialization_signals'):
        assert seen[6][k] and result['anchors'][k]
    for chapter, prefix in [(3, 'policy-timeline'), (4, 'market-trend'), (5, 'heat-timeline')]:
        c = result['chapters'][chapter]
        spec = specs.INDUSTRY_CHAPTER_SPECS[chapter]
        assert re.findall(r'^### (.*)$', c['markdown'], re.M) == spec['subheadings']
        assert ' | '.join(spec['required_tables'][0]['columns']) in c['markdown']
        asset = Path(c['assets'][0]['path'])
        assert asset.name.startswith(prefix) and asset.read_bytes().startswith(b'\x89PNG')
        section = engine._sections(c['markdown'], spec)[spec['required_tables'][0]['heading']]
        assert asset.name in section and set(c['assets'][0]['evidence_ids']) <= c['context_pack']['evidence_map'].keys()
    merged = specs.merge_anchors(result['anchors'], result['anchors'])
    assert merged == result['anchors']


@pytest.mark.parametrize('third', ['2023年全球模组市场规模为32亿元。', '2023年中国模组市场规模为32亿美元。',
                                   '2023年中国高端模组市场规模为32亿元。', '2022年中国模组市场规模为31亿元。'])
def test_market_chart_requires_comparable_unique_years(third):
    data = '2021年中国模组市场规模为20亿元。\n2022年中国模组市场规模为30亿元。\n' + third
    r = engine.run_rolling_chapter(4, store=None, sources=[source('研究院', data)], scope=SCOPE,
                                   anchors={}, invoke=None)
    if '全球' in third or '高端' in third:
        assert len(r['assets']) == 1 and r['assets'][0]['filename'].startswith('market-scale-compare-')
        assert r['assets'][0]['png'].startswith(b'\x89PNG') and len(set(r['assets'][0]['evidence_ids'])) == 3
    else:
        assert not r['assets'] and any('年度点' in g['issue'] for g in r['gap_ledger'])


def test_hard_chapter_call_budget_resets_and_repairs_stop():
    calls = []
    def invoke(role, prompt):
        calls.append(role)
        return {}
    result = engine.run_rolling_chapters([3, 4, 5], sources=[], scope=SCOPE, invoke=invoke, max_calls_per_chapter=2)
    assert len(calls) == 6 and all(c['model_calls'] == 2 and c['budget_exhausted'] for c in result['chapters'].values())
    store = corpus.review_sources_incremental([source('公司公告', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    ref = '[' + store.records[0]['evidence_id'] + ']'
    draft = '### ' + PLAYERS[0] + '\n' + '\n\n'.join(f'交付{i}台。{ref}' for i in range(50, 57))
    checked = engine.verify_and_repair_chapter(6, INDUSTRY_CHAPTER_SPECS[6], draft, pack, scope=SCOPE,
                                               invoke=invoke, max_repairs_per_chapter=2)
    assert calls.count('industry_local_repair') == 2
    assert any('上限' in w for w in checked['warnings'])
    assert any('上限' in g['issue'] for g in checked['gap_ledger'])


def test_prompt_limits_measure_actual_serialized_request():
    limits = dict(industry_targeted_rewrite=22000, industry_gap_diagnosis=15000,
                  industry_independent_verify=18000, industry_local_repair=10000,
                  industry_paragraph_repair=14000, industry_table_synthesize=22000)
    sizes = {}
    def invoke(role, prompt):
        sizes[role] = max(len(prompt), sizes.get(role, 0))
        json.loads(prompt.split('\n', 1)[1])
        return {}
    store = corpus.review_sources_incremental([source('企业公告', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    huge = '模组企业披露"市场情况"和数据。' * 2400
    row = next(iter(pack['evidence_map'].values()))
    row['quote'] = huge
    scope = dict(SCOPE, detail=huge)
    spec = INDUSTRY_CHAPTER_SPECS[6]
    h = PLAYERS[0]
    engine._write_section(6, spec, h, pack, scope, {'sub_segments': [huge]}, invoke, None, previous=huge)
    engine.diagnose_chapter_gaps(6, spec, pack, {'markdown': huge}, scope=scope, anchors={}, invoke=invoke)
    engine.verify_and_repair_chapter(6, spec, '### '+h+'\n'+huge+'交付99万台。 ['+row['evidence_id']+']',
                                     pack, scope=scope, invoke=invoke)
    engine.verify_and_repair_chapter(6, spec, '### '+h+'\n交付99万台。 ['+row['evidence_id']+']',
                                     pack, scope=scope, invoke=invoke)
    assert sizes.keys() == limits.keys()
    assert all(sizes[k] <= limits[k] for k in sizes)


@pytest.mark.parametrize('chapter', [8, 9, 12])
def test_scope_skip_bypasses_every_research_stage(monkeypatch, chapter):
    def forbidden(*args, **kwargs):
        pytest.fail('scope-only chapter attempted research')
    monkeypatch.setattr(engine, 'review_sources_incremental', forbidden)
    r = engine.run_rolling_chapter(chapter, store=None, sources=[source('公告', NEW)], anchors={},
                                   invoke=forbidden, search_fn=forbidden, scope={'capital_market': 'none'})
    assert r['scope_skipped'] and r['model_calls'] == 0 and not r['queries']
    assert r['markdown'].startswith(f"## {chapter}. {INDUSTRY_CHAPTER_SPECS[chapter]['title']}\n")
    assert '### 本章小结' in r['markdown']


def test_full_book_execution_assembly_and_reference_index(monkeypatch, tmp_path):
    monkeypatch.setenv('INDUSTRY_ROLLING_ENGINE_CHAPTERS', 'all')
    monkeypatch.setenv('INDUSTRY_ROLLING_ENGINE_ENABLED', 'true')
    assert bridge.rolling_engine_chapters() == list(range(2, 15)) + [1, 15, 16]
    scope = dict(SCOPE, capital_market='enabled')
    extra = '\n'.join(['星河公司采用堆叠工艺，技术路线的优势是减少占用面积，局限在于良率。',
                       '星河公司披露股权结构及研发业务收入，客户集中度构成经营风险。',
                       '企业完成融资，产业资本参与并购，板块估值与机构配置存在预期差。',
                       '细分赛道的渗透率与订单形成筛选标准，多情景预测取决于需求和供应链。'])
    seen, roles, summaries = {}, [], []
    def invoke(role, prompt):
        roles.append(role)
        data = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_section_draft':
            seen[data['chapter']] = data['anchors']
            if data['evidence']:
                evidence = data['evidence'][0]
                sentence = next(engine._sentences(evidence['quote']))
                return {'markdown': f"{sentence} [{evidence['evidence_id']}]"}
        if role == 'industry_report_summary':
            assert len(prompt) <= 20000
            summaries.append(data)
        return {}
    r = bridge.run_rolling_chapter_subset(sources=[source('报告', CHAIN_TEXT + '\n' + NEW + '\n' + extra)],
                scope=scope, invoke=invoke, initial_corpus_llm=False, asset_dir=tmp_path)
    chapters = r['chapters']
    assert list(chapters) == bridge.rolling_engine_chapters()
    assert all(chapters[ch]['model_calls'] == 0 for ch in (15, 16))
    assert [chapters[ch]['model_calls'] for ch in (14, 1)] == [4, 1]
    assert not any(chapters[ch]['queries'] for ch in (14, 1))
    assert [s['chapter'] for s in summaries] == [14, 14, 1] and summaries[1]['tables'] == {}
    assert set(summaries[-1]['chapters']) == {str(ch) for ch in range(2, 15)}
    assert seen[10]['tech_routes'] and seen[11]['opportunity_findings'] and seen[13]['competition_findings']
    assert r['anchors']['risk_highlights']
    for ch, result in chapters.items():
        spec = INDUSTRY_CHAPTER_SPECS[ch]
        assert re.findall(r'^### (.+)$', result['markdown'], re.M) == spec['subheadings']
        for t in spec['required_tables']:
            if not t['condition']:
                assert t['name'] in engine._sections(result['markdown'], spec)[t['heading']]
    assembled = engine.assemble_full_rolling_report(r, scope=scope)
    assert assembled['structure_passed'] and assembled['validation']['structure_passed']
    assert [int(ch) for ch in re.findall(r'^## (\d+)\.', assembled['markdown'], re.M)] == list(range(1, 17))
    refs = {eid for ch, c in chapters.items() if ch != 15 for eid in engine.REF.findall(c['markdown'])}
    assert refs and refs == set(engine.REF.findall(chapters[15]['markdown']))
    assert assembled['citation_closure_rate'] == 1 and assembled['missing_evidence_ids'] == []
    assert assembled['total_calls'] == len(roles) and assembled['total_chars'] == len(assembled['markdown'])
    assert assembled['images'] and assembled['table_count'] >= 12 and len(assembled['chapter_chars']) == 16


def test_deterministic_gap_register_and_exact_support_chapters():
    store = corpus.review_sources_incremental([source('已引', NEW), source('未引', CHAIN_TEXT)], scope=SCOPE)['store']
    eid = store.records[0]['evidence_id']
    prior = {3: {'markdown': '披露。 [' + eid + ']', 'gap_ledger': [
        {'heading': '监管方向', 'issue': '缺少实施细则'}, {'heading': '监管方向', 'issue': '缺少实施细则'},
        {'issue': '旧的数字越界', 'replacement': '已修复'}]},
             6: {'markdown': '客户。 [' + eid + ']', 'gap_ledger': []}}
    def run(ch):
        return engine.run_rolling_chapter(ch, store=store, sources=[], scope={}, anchors={},
            invoke=lambda *args: pytest.fail('unexpected LLM call'), prior_chapters=prior)['markdown']
    assert '3、6' in run(15) and '未引' not in run(15)
    md = run(16)
    assert md.count('缺少实施细则') == 1 and '| 高 | 3 |' in md and '旧的数字越界' not in md


def test_technology_and_synthesis_prompt_caps_with_oversized_inputs():
    huge = '路线为检索增强架构，优势在于降低成本。' * 2000
    observed = {}
    def invoke(role, prompt):
        observed[role] = len(prompt)
        return {'tech_routes': ['检索增强', '编造路线'], 'sections': {}}
    rs = [{'quote': huge, 'evidence_id': 'E-ABCDEF'} for _ in range(36)]
    extracted = engine.contracts.extract_chapter7_anchors(rs, huge, invoke)
    assert '检索增强' in extracted['tech_routes'] and '编造路线' not in extracted['tech_routes']
    r = engine.run_rolling_chapter(1, scope={'detail': huge}, store=None, sources=[], invoke=invoke, anchors={},
                                   prior_chapters={2: {'markdown': huge}})
    assert r['model_calls'] == 1
    assert observed['industry_tech_anchors'] <= 14000 and observed['industry_report_summary'] <= 20000



def test_failed_partial_span_removes_sentence_and_its_citation_only():
    store = corpus.review_sources_incremental([source('披露', NEW)], scope=SCOPE)['store']
    pack = engine.build_chapter_context_pack(store, 6)
    ref = '[' + store.records[0]['evidence_id'] + ']'
    text = ('### ' + PLAYERS[-1] + '\n已披露车载订单。 ' + ref +
            ' 全球全部客户均已采用；' + ref + '车载产品已有交付。 ' + ref +
            '\n\n这条（具体口径待核验）旧稿需清除。')
    def invoke(role, prompt):
        if role == 'industry_independent_verify':
            return {'issues': [{'text': '全部客户', 'reason': '超出范围'}]}
        return {}
    checked = engine.verify_and_repair_chapter(6, INDUSTRY_CHAPTER_SPECS[6], text, pack, scope=SCOPE, invoke=invoke)
    summary = engine._sections(checked['markdown'], INDUSTRY_CHAPTER_SPECS[6])[PLAYERS[-1]]
    assert summary.count(ref) == 2 and summary.count(engine.BOUNDARY) == 1
    assert '已披露车载订单。' in summary and '车载产品已有交付。' in summary
    assert all(s not in checked['markdown'] for s in ('全球全部', '均已采用', '具体口径待核验', '旧稿需清除'))


def test_evaluation_matrices_use_grounded_fallback_and_length_contract():
    store = corpus.review_sources_incremental([source('原始披露', NEW)], scope=SCOPE)['store']
    ref = '[' + store.records[0]['evidence_id'] + ']'
    prior = {ch: {'markdown': NEW + ' ' + ref} for ch in range(2, 14)}
    calls = []
    spec = INDUSTRY_CHAPTER_SPECS[14]
    def invoke(role, prompt):
        calls.append(role)
        if role == 'industry_table_synthesize':
            return {}
        assert len(prompt) <= 26000 and '2200–3200' in prompt
        data = json.loads(prompt.split('\n', 1)[1])
        assert len(data['tables']) == 2 and all(len(v) <= 5 for v in data['chapters'].values())
        return {'sections': {h: '综合评分为9.9分。 [E-FAKE123]' for h in spec['subheadings']}}
    result = engine.run_rolling_chapter(14, store=store, sources=[], scope=SCOPE, anchors={}, invoke=invoke, prior_chapters=prior)
    sections = engine._sections(result['markdown'], spec)
    assert calls == ['industry_report_summary', 'industry_table_synthesize', 'industry_table_synthesize']
    assert result['citation_closure_rate'] == 1
    assert '9.9' not in result['markdown'] and set(engine.REF.findall(result['markdown'])) == {ref[1:-1]}
    for t in spec['required_tables']:
        block = sections[t['heading']]
        assert block.count(t['name']) == 1 and ' | '.join(t['columns']) in block
        assert any(line.strip().endswith(ref+' |') for line in block.splitlines())


def test_evaluation_publishable_length_with_sufficient_material():
    store = corpus.review_sources_incremental([source('原始披露', NEW)], scope=SCOPE)['store']
    ref = '[' + store.records[0]['evidence_id'] + ']'
    prior = {ch: {'markdown': NEW + ref} for ch in range(2, 14)}
    sentence = '评估客户导入进度时，应结合订单签署条件、产品交付范围及后续验收安排，持续跟踪样本披露的可比性。'
    def invoke(role, prompt):
        return {'sections': {h: '\n\n'.join((sentence*3 + ref) for _ in range(4))
                             for h in INDUSTRY_CHAPTER_SPECS[14]['subheadings']}}
    result = engine.run_rolling_chapter(14, store=store, sources=[], scope=SCOPE, anchors={}, invoke=invoke, prior_chapters=prior)
    assert 2500 <= len(result['markdown']) <= 4000
    assert not result['warnings']


def test_publication_images_embedded_and_listed(tmp_path, monkeypatch):
    captured = {}
    for key in ['render_market_scale_comparison', 'render_competition_landscape']:
        original = getattr(engine, key)
        def capture(spec, key=key, original=original):
            captured[key] = spec
            return original(spec)
        monkeypatch.setattr(engine, key, capture)
    sources = [source('甲研究院', '2022年中国模组市场规模为30亿元。'),
               source('乙研究院', '2023年全球模组市场规模为50亿元。'),
               source('丙研究院', '2024年中国车载模组市场规模为20亿元。'),
               source('企业定位研究', '星河公司提供**基础模型与算力底座**。\n山海公司运营平台型生态入口。\n明光公司提供垂直场景应用。')]
    result = engine.run_rolling_chapters(range(1, 17), sources=sources, scope=SCOPE, invoke=None, asset_dir=tmp_path)
    report = engine.assemble_full_rolling_report(result, scope=SCOPE)
    for ch, prefix in [(4, 'market-scale-compare-'), (6, 'competition-landscape-')]:
        asset, = result['chapters'][ch]['assets']
        path = Path(asset['path'])
        assert path.name.startswith(prefix) and path.read_bytes().startswith(b'\x89PNG')
        assert path.name in report['images'] and path.name in result['chapters'][ch]['markdown']
        assert len(set(asset['evidence_ids'])) == 3
    chart = captured['render_market_scale_comparison']
    assert all('年' in b['label'] and '研究院' in b['label'] and '模组' in b['label'] and '亿元' in b['display'] for b in chart['bars'])
    assert '跨项增速' in chart['sources']
    landscape = captured['render_competition_landscape']
    assert '**' not in str(landscape) and '%' not in str(landscape)
    assert {n for g in landscape['groups'] for n in g['companies']} == {'星河公司', '山海公司', '明光公司'}
    small = engine.run_rolling_chapter(6, store=None, scope=SCOPE, anchors={}, invoke=None,
                                       sources=[source('定位', '星河公司提供垂直应用。')])
    assert not small['assets'] and '![' not in small['markdown']


AGENT_SCOPE = dict(industry_name='AI智能体', segments=['企业智能体'],
                   named_companies=['星河公司', '山海公司'])
GENERIC = ('| 维度 | 平台型生态Agent | 垂直场景Agent |\n'
           '| --- | --- | --- |\n| 入口 | 统一平台 | 专用工具 |\n\n*数据来源：旧综述*')
NON_CONTRACT = ('维度 | 经营特征\n--- | ---\n能力 | 降本\n渠道 | 直销')


def test_generic_and_repeated_tables_are_stripped_during_draft_and_verification():
    prior = {2: {'markdown': NON_CONTRACT + '\n\n' + GENERIC}}
    spec = INDUSTRY_CHAPTER_SPECS[4]
    h0, h1, h2, h3, *_ = spec['subheadings']
    pack = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 4, prior_chapters=prior)
    table = spec['required_tables'][0]
    header = '| ' + ' | '.join(table['columns']) + ' |'
    authorized = header + '\n| --- | --- | --- | --- | --- | --- |\n' + (
        '| 甲研究院 | 中国智能体 | 历史期间 | 公开资料未单列 | 采用原报告范围 | 原表 |')
    same_table = NON_CONTRACT.replace('降本', '提高效率')
    new_table = NON_CONTRACT.replace('经营特征', '业务边界')

    def invoke(role, prompt):
        instruction, raw = prompt.split('\n', 1)
        payload = json.loads(raw)
        if payload['heading'] == h1:
            assert '仅输出 tables' in instruction and payload['tables'][0]['exact_header'] == header
            return {'markdown': authorized + '\n\n' + GENERIC}
        assert '本小节不输出任何 Markdown 表格，严禁复制原始资料中的通用对比表' in instruction
        if payload['heading'] == h0:
            return {'markdown': '研究依据。\n\n' + same_table + '\n\n*数据来源：重复引文*\n\n' + GENERIC}
        return {'markdown': '研究依据。\n\n' + new_table}

    draft = engine.draft_chapter_markdown(4, spec, pack, scope=AGENT_SCOPE, anchors={}, invoke=invoke)
    assert draft['markdown'].count('业务边界') == 1
    assert '平台型生态Agent' not in draft['markdown'] and '经营特征' not in draft['markdown']
    assert '重复引文' not in draft['markdown'] and draft['markdown'].count(header) == 1
    assert table['name'] not in draft['markdown']  # A populated contract needs no fallback.
    stale_draft = engine._assemble(4, spec, {h0: GENERIC, h1: authorized, h2: new_table, h3: new_table})
    checked = engine.verify_and_repair_chapter(4, spec, stale_draft, pack, scope=AGENT_SCOPE, invoke=None)['markdown']
    assert checked.count('维度 | 业务边界') == 1 and checked.count(header) == 1
    assert '平台型生态Agent' not in checked and '旧综述' not in checked


def test_generic_table_is_absent_from_all_sixteen_chapters():
    def invoke(role, prompt):
        payload = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_section_draft':
            return {'markdown': '当前节依据原文展开。\n\n' + GENERIC}
        if role == 'industry_report_summary':
            return {'sections': {h: GENERIC for h in payload['headings']}}
        return {}

    book = engine.run_rolling_chapters(range(1, 17), sources=[], scope=AGENT_SCOPE, invoke=invoke)
    assert len(book['chapters']) == 16
    assert all('平台型生态Agent' not in result['markdown'] and '旧综述' not in result['markdown']
               for result in book['chapters'].values())


def test_prior_evidence_demotion_and_first_chapter_brief_reach_writer():
    policy = '主管部门印发《智能体应用管理办法》，该政策规定企业智能体产品的安全评估范围。'
    fresh = '智能体相关政策首次披露独立评估流程和适用范围。'
    sources = [source('独立研究', fresh), dict(url='https://www.miit.gov.cn/policy', title='政策原文', content=policy)]
    store = corpus.review_sources_incremental(sources, scope=AGENT_SCOPE, llm_review=False)['store']
    old, new = (next(r for r in store.records if r['quote'] == q) for q in (policy, fresh))
    cited = f"{policy} [{old['evidence_id']}]"
    prior = {2: {'markdown': cited}, 3: {'markdown': f"《智能体应用管理办法》界定产品安全评估范围。 [{old['evidence_id']}]"}}
    pack = engine.build_chapter_context_pack(store, 5, scope=AGENT_SCOPE, prior_chapters=prior)
    heat_policy = engine.contracts.HEAT[2]
    assert pack['subtopics'][heat_policy][:2] == [new, old]
    primary = engine.build_chapter_context_pack(store, 3, scope=AGENT_SCOPE, prior_chapters={2: {'markdown': cited * 3}})
    assert primary['subtopics'][engine.contracts.POLICY[3]][0] == old
    brief = engine.build_cross_chapter_dedup_brief(prior, 5)
    assert len(brief) <= 1200 and brief.count('《智能体应用管理办法》') == 1 and '第2章' in brief
    captured = []

    def invoke(role, prompt):
        if role == 'industry_section_draft':
            instruction, raw = prompt.split('\n', 1)
            payload = json.loads(raw)
            assert payload['already_covered_in_prior_chapters'] == brief
            assert '（见第X章）' in instruction
        captured.append(role)
        return {}

    engine.run_rolling_chapter(5, store=store, sources=sources, scope=AGENT_SCOPE,
                               anchors={}, invoke=invoke, prior_chapters=prior)
    assert captured.count('industry_section_draft') == len(INDUSTRY_CHAPTER_SPECS[5]['subheadings'])


def test_market_multiple_pairs_and_numeric_ledger_reject_unrelated_scale():
    good = ('2024年中国AI智能体市场规模为47.5亿元，2025年为3,320亿元。\n'
            '全球企业智能体市场规模由2025年的144.3亿元增至2030年的2471.2亿元。')
    bad = '\n'.join(f'2025年中国{industry}市场规模为9999亿元，智能体行业将受益。'
                    for industry in ('隐私计算', 'AI芯片', '边缘AI芯片', '工业软件', '云服务'))
    sources = [source('规模调研', good), source('上下游参考', bad)]
    store = corpus.review_sources_incremental(sources, scope=AGENT_SCOPE, llm_review=False)['store']
    points = engine.contracts.extract_chapter4_anchors(store.records, '')['verified_market_figures']
    assert {(p['year'], p['geography'], p['value']) for p in points} == {
        ('2024', '中国', 47.5), ('2025', '中国', 3320), ('2025', '全球', 144.3), ('2030', '全球', 2471.2)}
    for ch in (4, 5):
        pack = engine.build_chapter_context_pack(store, ch, scope=AGENT_SCOPE)
        assert all('9999' not in row['quote'] for row in pack['evidence_map'].values())
        table = INDUSTRY_CHAPTER_SPECS[ch]['required_tables'][0]
        assert '9999' not in engine._table_body(table, store.records, AGENT_SCOPE)
    prior = {2: {'markdown': good + '\n2024年中国智能体同比增长12%，渗透率为6%。'},
             4: {'markdown': good + '\n2025年中国AI智能体市场规模为3,000亿元。\n\n'
                 '| 统计地域 | 基准年份 | 规模数值与增速(CAGR) |\n'
                 '| --- | --- | --- |\n| 亚太 | 2026 | 800亿元，增长15% |'}}
    ledger = engine.build_prior_numeric_ledger(prior)
    assert {(x['metric'], x['year'], x['value'], x['first_chapter']) for x in ledger} == {
        ('市场规模', '2024', 47.5, 2), ('市场规模', '2025', 3320, 2),
        ('市场规模', '2025', 144.3, 2), ('市场规模', '2030', 2471.2, 2),
        ('市场规模', '2025', 3000, 4), ('增速', '2024', 12, 2), ('渗透率', '2024', 6, 2),
        ('市场规模', '2026', 800, 4), ('增速', '2026', 15, 4)}
    assert next(x for x in ledger if x['value'] == 800)['geography'] == '亚太'

    def invoke(role, prompt):
        if role == 'industry_section_draft':
            instruction, raw = prompt.split('\n', 1)
            assert json.loads(raw)['prior_key_metrics'] == ledger
            assert '发布机构、统计口径与差异原因' in instruction
        return {}

    engine.run_rolling_chapter(4, store=store, sources=sources, scope=AGENT_SCOPE,
                               anchors={}, invoke=invoke, prior_chapters=prior)


def test_numeric_ledger_citations_are_available_to_verify_cross_chapter_comparison(monkeypatch):
    prior_text = '2025年中国企业智能体市场规模为47.5亿元。'
    new_text = '2025年中国全部智能体市场规模为82亿元，需求来自多个应用领域。'
    sources = [source('甲研究院', prior_text), source('乙研究院', new_text)]
    store = corpus.review_sources_incremental(sources, scope=AGENT_SCOPE, llm_review=False)['store']
    old, new = store.records
    old_id, new_id = old['evidence_id'], new['evidence_id']
    prior = {2: {'markdown': f'{prior_text} [{old_id}]', 'context_pack': {'evidence_map': {old_id: old}}}}
    comparison = f'2025年甲研究院企业口径为47.5亿元，乙研究院全行业口径为82亿元，统计范围不同。 [{old_id}] [{new_id}]'
    # Restrict the Ch4 pack so that the prior citation has to come from the ledger.
    build = engine.build_chapter_context_pack
    monkeypatch.setattr(engine, 'build_chapter_context_pack', lambda *a, **kw: build(*a, max_records_per_subtopic=1, **kw))
    initial = engine.build_chapter_context_pack(store, 4, scope=AGENT_SCOPE, prior_chapters=prior)
    assert old_id not in initial['evidence_map'] and new_id in initial['evidence_map']

    def invoke(role, prompt):
        if role == 'industry_section_draft':
            payload = json.loads(prompt.split('\n', 1)[1])
            assert payload['prior_key_metrics'][0]['source_titles'] == ['甲研究院']
            if payload['heading'] == engine.contracts.MARKET[1]:
                return {'markdown': comparison}
        return {'issues': []}

    result = engine.run_rolling_chapter(4, store=store, sources=sources, scope=AGENT_SCOPE,
                                        anchors={}, invoke=invoke, prior_chapters=prior)
    assert comparison in result['markdown'] and result['citation_closure_rate'] == 1
    assert old_id in result['context_pack']['evidence_map']


def test_market_comparison_uses_store_and_links_all_png_evidence_in_chapter15(monkeypatch):
    sources = [
        source('甲研究院', '#### 📈增长趋势：从449亿到千亿级市场' + '及细分口径统计标准' * 6
               + '\n2025年中国AI智能体市场规模为3,320亿元。'),
        source('乙研究院', '全球企业智能体市场规模从2025年的144.3亿元增至2030年的2471.2亿元。'),
        source('丙研究院', '2025年中国边缘AI芯片市场规模为7,777亿元。'),
    ]
    original_pack = engine.build_chapter_context_pack
    render = engine.render_market_scale_comparison
    captured = {}

    def capture(spec):
        captured.update(spec)
        return render(spec)

    monkeypatch.setattr(engine, 'render_market_scale_comparison', capture)
    monkeypatch.setattr(engine, 'build_chapter_context_pack',
                        lambda *args, **kwargs: original_pack(*args, max_total_chars=0, **kwargs))
    chapters = engine.run_rolling_chapters([4, 15], sources=sources, scope=AGENT_SCOPE, invoke=None)['chapters']
    chapter = chapters[4]
    asset, = chapter['assets']
    assert asset['filename'].startswith('market-scale-compare-') and asset['png'].startswith(b'\x89PNG')
    assert {b['display'] for b in captured['bars']} == {'3,320亿元', '144.3亿元', '2471.2亿元'}
    assert all(len(b['label']) <= 56 and '📈' not in b['label'] and '#' not in b['label'] for b in captured['bars'])
    assert any('增长趋势' in b['label'] and b['label'].endswith('…') for b in captured['bars'])
    ids = asset['evidence_ids']
    assert len(ids) == len(set(ids)) == 2
    assert set(ids) <= chapter['context_pack']['evidence_map'].keys()
    assert engine.REF.findall(captured['sources']) == ids and '跨项增速' in captured['sources']
    assert all(f'[{eid}]' in chapters[15]['markdown'] for eid in ids) and not chapters[15]['warnings']
    assert chapter['citation_closure_rate'] == 1


def test_chapter5_timeline_cleans_event_prefixes_and_deduplicates_shared_evidence(monkeypatch):
    text = ('一、当前行业基础: 2024年1月 2024年01月 发布 OpenClaw。'
            '05 新加坡: 2025年02月 上线 Qwen3.7-Max。'
            '二、技术安全规范: 2026年3月 试点 TC260-PG-2026NA。')
    render = engine.render_timeline_diagram
    captured = {}

    def capture(spec):
        captured.update(spec)
        return render(spec)

    monkeypatch.setattr(engine, 'render_timeline_diagram', capture)
    result = engine.run_rolling_chapter(5, store=None, sources=[source('事件公报', text)],
                                        scope=AGENT_SCOPE, anchors={}, invoke=None)
    assert [e['event'] for e in captured['events']] == [
        '发布 OpenClaw', '上线 Qwen3.7-Max', '试点 TC260-PG-2026NA']
    asset, = result['assets']
    assert asset['filename'].startswith('heat-timeline-') and asset['png'].startswith(b'\x89PNG')
    eid, = asset['evidence_ids']
    assert captured['sources'] == f'[{eid}]'


def test_chapter2_samples_and_chapter6_multi_company_tiers_render_pngs(monkeypatch):
    captured = {}
    for key in ('render_industry_chain_diagram', 'render_competition_landscape'):
        render = getattr(engine, key)

        def capture(spec, key=key, render=render):
            captured[key] = spec
            return render(spec)

        monkeypatch.setattr(engine, key, capture)
    fake_names = ['上市公司', '咨询集团', '咨询公司', '城投集团', '团队通过交付公司', '报告核心数据公司']
    assert not any(map(corpus.is_company_name, fake_names))
    library = [source('产业链公告',
                      '上游星河公司供应智能体所需算力，推出“星河算力盒”。\n'
                      '中游山海公司提供智能体开发平台。\n下游明光公司部署客服智能体。'),
               source('竞争研究', '头部厂商：星河公司、山海公司。\n腰部专业：明光公司。\n'
                      '| 初创创新 | 远航公司、海帆公司 | 专业化部署 |\n'
                      '| 海外巨头 | OpenAI、Anthropic | 模型服务 |')]
    result = engine.run_rolling_chapters([2, 6], sources=library, scope=AGENT_SCOPE, invoke=None)['chapters']
    stages = captured['render_industry_chain_diagram']['stages']
    assert [stage['samples'] for stage in stages] == [['星河公司'], ['山海公司'], ['明光公司']]
    assert {g['role']: g['companies'] for g in captured['render_competition_landscape']['groups']} == {
        '头部厂商': ['星河公司', '山海公司'], '腰部专业': ['明光公司'],
        '初创创新': ['远航公司', '海帆公司'], '海外巨头': ['OpenAI', 'Anthropic']}
    for ch, prefix in [(2, 'industry-chain-'), (6, 'competition-landscape-')]:
        asset, = result[ch]['assets']
        assert asset['filename'].startswith(prefix) and asset['png'].startswith(b'\x89PNG')
        assert set(asset['evidence_ids']) <= result[ch]['context_pack']['evidence_map'].keys()


def test_chapter12_diligence_contracts_focus_and_sentence_excerpts():
    target = '星河公司推出智能体产品并为制造客户提供按年定价。'
    competitor = '山海公司对标同类智能体产品，优势是交付流程标准化。'
    sources = [source('星河公司年度报告', target), source('山海公司公告', competitor),
               source('星河公司行业综述', '智能体行业产品呈多元化。' + GENERIC)]
    calls = {}
    excerpts = []
    complete = '业务聚焦已披露的渠道、客户和商业化安排。'

    def invoke(role, prompt):
        instruction, raw = prompt.split('\n', 1)
        payload = json.loads(raw)
        if role == 'industry_section_draft':
            calls[payload['heading']] = payload
            assert '逐家展开主体尽调' in instruction
            if payload['tables']:
                return {'markdown': complete * 75}
        if role == 'industry_gap_diagnosis':
            excerpts.extend(payload['draft'].values())
            assert '节选省略号不是正文截断' in instruction
            h = next(iter(calls))
            return {'gaps': [{'heading': h, 'issue': '结尾描述中断', 'query': '正文截断'}]}
        return {}

    result = engine.run_rolling_chapter(12, store=None, sources=sources, scope=AGENT_SCOPE, anchors={},
                                        invoke=invoke, initial_corpus_llm=False)
    spec = INDUSTRY_CHAPTER_SPECS[12]
    assert set(t['name'] for t in spec['required_tables']) == {
        '行业核心公司主体尽调对比表', '核心公司竞品及可比业务对标表'}
    for table in spec['required_tables']:
        heading = table['heading']
        header = '| ' + ' | '.join(table['columns']) + ' |'
        assert calls[heading]['tables'] == [{'name': table['name'], 'exact_header': header}]
        section = engine._sections(result['markdown'], spec)[heading]
        assert table['name'] in section and header in section and '| ' in section
    assert '| 星河公司 |' in result['markdown'] and '| 山海公司 |' in result['markdown']
    assert calls['核心业务经营与研发商业化进展']['evidence'][0]['quote'] == target
    truncated = [excerpt for excerpt in excerpts if excerpt.endswith('…（节选）')]
    assert truncated and all(excerpt.endswith('。…（节选）') and len(excerpt) <= 900 for excerpt in truncated)
    assert not any('截断' in g['query'] for g in result['gap_ledger'])
    assert not engine._open_gaps({12: {'gap_ledger': [{'issue': '描述中断'}, {'issue': '结尾疑似截断'}]}})


def test_full_agent_research_agenda_groups_current_questions_without_stale_draft_claims():
    prior = {ch: {'markdown': '已验收章节内容'} for ch in range(2, 14)}
    prior[3]['markdown'] = '表内有公开发布文件及另列的征求意见稿。'
    prior[3]['gap_ledger'] = [{'issue': '独立来源覆盖偏薄'}]
    prior[4]['gap_ledger'] = [{'issue': '原文称240亿元，但统计口径和历史市场规模需复核'}]
    prior[9]['gap_ledger'] = [{'issue': '仍缺机构持仓变化'}, {'issue': '缺可核对的卖方评级变化'}]
    prior[10]['gap_ledger'] = [{'issue': '原文提及屏墩墩集团属于有潜力标的'}]
    prior[12]['gap_ledger'] = [{'issue': '仍缺单列营收及客户资料'}, {'issue': '主体日期', 'replacement': '已核对'}]
    rows = engine._open_gaps(prior, {'industry_name': 'AI智能体'})
    joined = str(rows)
    assert len([row for row in rows if row[1] == 9]) == 1
    assert '240亿元' not in joined and '屏墩墩' not in joined and '独立来源覆盖偏薄' not in joined
    assert '文件状态、适用主体' in joined and '企业级软件智能体是否有三年以上' in joined
    assert '客户结构' in joined and '同一标的' in joined


def test_open_gaps_excludes_preview_truncation():
    prior = {7: {'gap_ledger': [{'issue': '原文摘要中关于客户的表述不完整'}, {'issue': '引文在技术路线处截断'},
                               {'issue': '需补充相同条件下的能耗实测'}]}}
    rows = engine._open_gaps(prior)
    assert len(rows) == 1 and '能耗实测' in rows[0][2]


def test_wave1_bare_citations_preserve_market_table_and_clean_fake_keys():
    spec = INDUSTRY_CHAPTER_SPECS[4]
    table, = spec['required_tables']
    store = corpus.review_sources_incremental([source('IDC预测', '预计2026年中国市场规模为950亿元。')], scope={})['store']
    pack = engine.build_chapter_context_pack(store, 4)
    eid = store.records[0]['evidence_id']
    body = engine._markdown_table(table, [['IDC', '中国', '2026年', '950亿元', '预测', eid]])
    body += f'\n\n（{eid}）及 E-anchors [B-1234567890ABCDEF]。'
    result = engine.verify_and_repair_chapter(4, spec, '### ' + table['heading'] + '\n' + body, pack, scope={}, invoke=None)
    assert f'| 950亿元 | 预测 | [{eid}] |' in result['markdown']
    assert f'（[{eid}]）' in result['markdown'] and result['draft_citation_closure_rate'] == 1
    assert 'E-anchors' not in result['markdown'] and 'B-123' not in result['markdown']
    fields = ['anchors', 'key_drivers_constraints', 'milestone_events', 'verified_market_figures',
              'representative_companies', 'competition_findings', 'development_stage']
    prior = {10: {'gap_ledger': [dict(issue='缺少 ' + key) for key in fields] + [dict(issue='需补充客户准入条件')]}}
    final = engine.run_rolling_chapter(16, prior_chapters=prior, scope={}, store=store,
                                       sources=[], anchors={}, invoke=None)['markdown']
    assert '客户准入条件' in final and not any(key in final for key in fields)


@pytest.mark.parametrize('draft_type', ['missing', 'one_row', 'hollow', 'healthy'])
def test_wave1_table_synthesis_trigger_and_row_validation(draft_type):
    spec = INDUSTRY_CHAPTER_SPECS[4]
    t, = spec['required_tables']
    sources = [source(n, f'预计2026年中国市场规模为{v}亿元。') for n, v in [('甲研究院', 950), ('乙研究院', 256.8)]]
    store = corpus.review_sources_incremental(sources, scope={})['store']
    pack = engine.build_chapter_context_pack(store, 4)
    a, b = [r['evidence_id'] for r in store.records]
    healthy = [['甲研究院', '中国', '2026年', '950亿元', '预测', f'[{a}]'],
               ['乙研究院', '中国', '2026年', '256.8亿元', '预测', f'[{b}]']]
    initial = {'one_row': healthy[:1], 'hollow': [[r[0], *['公开资料未单列'] * 4, r[-1]] for r in healthy],
               'healthy': healthy}.get(draft_type, [])
    body = '原文为中国市场预测。' + f' [{a}]'
    if initial:
        body += '\n\n' + engine._markdown_table(t, initial)
    calls = []
    def invoke(role, prompt):
        if role != 'industry_table_synthesize':
            return {'issues': []}
        data = json.loads(prompt.split('\n', 1)[1])
        assert set(data['evidence']) == {a, b} and '中国市场预测' in data['verified_body']
        calls.append(role)
        return {'rows': [dict(cells=healthy[0][:-1], evidence_ids=[a]),
                         dict(cells=['乙研究院', '中国', '2027年', '256.8亿元', '预测', '错误来源列'], evidence_ids=[f'[ {b} ]']),
                         dict(cells=['宽度错误'], evidence_ids=[a]),
                         dict(cells=['虚构机构'] * 5, evidence_ids=[a, 'E-UNKNOWN'])]}
    final = engine.verify_and_repair_chapter(4, spec, '### '+t['heading']+'\n'+body, pack, scope={}, invoke=invoke)
    grid = next(engine._markdown_tables(engine._sections(final['markdown'], spec)[t['heading']].splitlines()))[3]
    assert len(calls) == int(draft_type != 'healthy')
    assert len(grid) == 2 and grid[0] == healthy[0]
    assert grid[1][2] == ('2026年' if draft_type == 'healthy' else '未单独披露')
    assert grid[1][3:] == healthy[1][3:]


def test_wave1_offline_company_and_risk_tables():
    scope = {'named_companies': ['阿里', '百度', '字节跳动']}
    texts = ['阿里主营云平台。', '阿里披露研发投入。', '阿里客户采用订阅定价。', '百度发布搜索产品。',
             '字节跳动的客户按量付费。', '阿里与百度共同推出合作产品。']
    library = [source(f'公告{i}', q) for i, q in enumerate(texts)]
    ch = engine.run_rolling_chapter(12, store=None, sources=library, anchors={}, scope=scope, invoke=None)
    t = INDUSTRY_CHAPTER_SPECS[12]['required_tables'][0]
    section = engine._sections(ch['markdown'], INDUSTRY_CHAPTER_SPECS[12])[t['heading']]
    data = next(engine._markdown_tables(section.splitlines()))[3]
    assert [r[0] for r in data] == scope['named_companies']
    assert all(term in cell for term, cell in zip(('云平台', '研发投入', '订阅定价'), data[0][1:4]))
    assert len(engine.REF.findall(data[0][-1])) == 3 and '合作产品' not in str(data)
    assert set(engine.REF.findall(str(data))) <= ch['context_pack']['evidence_map'].keys()
    t = INDUSTRY_CHAPTER_SPECS[13]['required_tables'][0]
    risks = ['开源生态加速转化。', '沙利文七大维度评估。', '模型幻觉导致输出失真。', '芯片断供导致供应链延迟。',
             '客户回款延迟引发经营风险。', '数据合规监管趋严。', '周期波动带来行业系统性风险。']
    rows = corpus.review_sources_incremental([source('研究', '\n'.join(risks))], scope={})['store'].records
    grid = next(engine._markdown_tables(engine._table_body(t, rows).splitlines()))[3]
    assert {r[0] for r in grid} == {'合规安全', '资本供应链', '商业化经营', '技术工程', '行业系统性'}
    assert '开源生态' not in str(grid) and '沙利文' not in str(grid)


@pytest.mark.parametrize('budget', [0, 1])
def test_wave1_one_repair_per_paragraph_and_coherent_fallback(budget):
    spec = INDUSTRY_CHAPTER_SPECS[6]
    store = corpus.review_sources_incremental([source('企业公告', NEW)], scope=SCOPE)['store']
    ref = '[' + store.records[0]['evidence_id'] + ']'
    pack = engine.build_chapter_context_pack(store, 6)
    body = '供应范围扩展至全球（覆盖所有客户）。' + ref + '\n该路径已成为市场首选。其收益持续提升。' + NEW.rstrip('。') + '； ' + ref
    calls = []
    def invoke(role, prompt):
        data = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_independent_verify' and '覆盖所有客户' in data['markdown']:
            return {'issues': [dict(text='覆盖所有客户'), dict(text='市场首选')]}
        if role == 'industry_paragraph_repair':
            calls.append(data)
            return {'replacement': NEW + ' ' + ref}
        return {'issues': []}
    final = engine.verify_and_repair_chapter(6, spec, '### '+PLAYERS[-1]+'\n'+body, pack, scope=SCOPE,
                                             invoke=invoke, max_repairs_per_chapter=budget)
    section = engine._sections(final['markdown'], spec)[PLAYERS[-1]]
    assert section == NEW + ' ' + ref
    assert len(calls) == budget and (not calls or len(calls[0]['issues']) == 2)


def test_wave1_ch14_accepts_semantic_numbers_and_distinct_matrices():
    texts = ['交付收入增长，订单约束仍需观察。', '智能体模型研发关注推理成本。', '办公智能体在客户验收后开始收费。']
    library = [source(n, text + '样本限于已披露的业务范围。' * 40) for n, text in zip('甲乙丙', texts)]
    store = corpus.review_sources_incremental(library, scope={})['store']
    ids = [r['evidence_id'] for r in store.records]
    prior = {ch: {'markdown': text.rstrip('。') + f' [{eid}]'} for ch, text, eid in zip((4, 7, 10), texts, ids)}
    spec = INDUSTRY_CHAPTER_SPECS[14]
    analysis = f'未来3-5年跟踪18C上市路径，Qwen3.7的应用边界见第4章。 [{ids[0]}]'
    def invoke(role, prompt):
        if role == 'industry_table_synthesize':
            return {}
        payload = json.loads(prompt.split('\n', 1)[1])
        assert all(len(q) == 420 for q in payload['evidence'].values())
        return {'sections': {h: analysis for h in spec['subheadings']}}
    result = engine.run_rolling_chapter(14, prior_chapters=prior, sources=[], store=store, anchors={}, scope={}, invoke=invoke)
    assert analysis in result['markdown']
    evidence = {r['evidence_id']: r for r in store.records}
    assert not engine._evaluation_supported(f'综合评分为9分。 [{ids[0]}]', evidence)
    assert not engine._evaluation_supported(f'取得99%份额。 [{ids[0]}]', evidence)
    assert engine._findings(prior[4]['markdown'], 1) == [texts[0] + f' [{ids[0]}]']
    matrices = [data for _, _, _, data in engine._markdown_tables(result['markdown'].splitlines())]
    assert len(matrices) == 2 and {r[1] for r in matrices[0]}.isdisjoint(r[1] for r in matrices[1])
    assert any('验收后开始收费' in r[1] for r in matrices[1])


@pytest.mark.parametrize('chapter', range(5, 14))
def test_wave1_hard_ownership_at_six_alternatives_and_no_ledger_in_writer(chapter):
    spec = INDUSTRY_CHAPTER_SPECS[chapter]
    heading = spec['subheadings'][0]
    scope = dict(named_companies=['百度'])
    quotes = ['百度引用的中国智能体市场规模为950亿元。', '百度列入多章背景材料。',
              *[f'百度业务披露了样本批次{n}的验收安排。' for n in range(6)]]
    if chapter == 9:
        quotes = [f'2026年11月20日披露市场市盈率{i + 10}倍，{q}' for i, q in enumerate(quotes)]
    if chapter == 12:
        quotes = [f'主要股东持股情况披露{i + 10}份，{q}' for i, q in enumerate(quotes)]
    store = corpus.review_sources_incremental([source(str(i), q) for i, q in enumerate(quotes)], scope=scope)['store']
    for row in store.records:
        row.update(chapters=[4, chapter], subtopics=[heading])
    macro, repeat = [r['evidence_id'] for r in store.records[:2]]
    prior = {3: dict(markdown=f'{quotes[1]} [{repeat}]'),
             4: dict(markdown=f'{quotes[0]} [{macro}]\n{quotes[1]} [{repeat}] [{repeat}]')}
    pack = engine.build_chapter_context_pack(store, chapter, scope=scope, prior_chapters=prior)
    assert len(pack['subtopics'][heading]) == 6
    assert not ({macro, repeat} & {r['evidence_id'] for r in pack['subtopics'][heading]})
    def invoke(role, prompt):
        instruction, raw = prompt.split('\n', 1)
        data = json.loads(raw)
        assert 'prior_key_metrics' not in data and '950亿元' not in raw
        assert '本章严禁重复展开市场规模口径对比段落' in instruction
        return {'markdown': '本章讨论样本验收安排。'}
    engine._write_section(chapter, spec, heading, pack, scope,
                          {'verified_market_figures': [{'quote': quotes[0]}]}, invoke, None, defer_tables=True)
    sparse = corpus.IndustryCorpusStore.from_dict(store.to_dict())
    sparse.sources.pop(store.records[-1]['source_id'])
    small = engine.build_chapter_context_pack(sparse, chapter, scope=scope, prior_chapters=prior)
    assert macro in {r['evidence_id'] for r in small['subtopics'][heading]}


@pytest.mark.parametrize('domain', ['baike.baidu.com', 'www.360doc.com', 'toutiao.com', 'm.weibo.com',
                                   'sohu.com', 'baijiahao.baidu.com', 'www.163.com/dy'])
def test_wave1_aggregators_cannot_claim_primary_source_weight(domain):
    tier = corpus.classify_source_tier(dict(title='转载：工信部与IDC研报', url=f'https://{domain}/a', content=NEW))
    assert tier['tier'] == 'aggregator_media' and tier['weight'] == .35 and not tier['is_shell']
    for title, expected in [('上市公司季报', .98), ('IDC产业研报', 1), ('信通院白皮书', 1), ('政府公报', 1)]:
        assert corpus.classify_source_tier(source(title, NEW))['weight'] == expected
    assert corpus.classify_source_tier(dict(title='新闻', url='https://news.163.com/article', content=NEW))['tier'] == 'industry_media'


def test_wave1_chart_inputs_and_pngs_through_chapter_entry(monkeypatch):
    captured = {}
    for ch, name in [(2, 'render_industry_chain_diagram'), (3, 'render_timeline_diagram'),
                     (4, 'render_market_trend_chart'), (6, 'render_competition_landscape')]:
        original = getattr(engine, name)
        def render(spec, ch=ch, original=original):
            captured[ch] = spec
            return original(spec)
        monkeypatch.setattr(engine, name, render)
    policies = [dict(title='2026年06月政策公报', url='https://example.test/a', content='一、政策摘要：印发《数据管理办法》。'),
                dict(title='202607政策公报', url='https://example.test/b', content='发布《算力建设规划》。'),
                dict(title='政策公报', url='https://example.test/2026-08/c', content='颁布《模型治理条例》。')]
    figures = '\n'.join(f'202{n}年中国智能体市场规模为{n}亿元。' for n in (1, 2, 3))
    tiers = [('基础设施供应商', '华为'), ('智能体编排厂商', '扣子'), ('行业解决方案商', '金蝶')]
    library = [source('产业链', '上游华为供应算力芯片，扣子使用该算力。\n中游字节跳动提供智能体编排平台扣子。\n下游金蝶提供财务行业应用。'),
               source('趋势研报', figures), *policies]
    def invoke(role, prompt):
        data = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_section_draft' and data['heading'] == PLAYERS[0]:
            table = INDUSTRY_CHAPTER_SPECS[6]['required_tables'][0]
            rows = []
            for tier, firm in tiers:
                eid = next(r['evidence_id'] for r in data['evidence'] if firm in r['quote'])
                rows.append([tier, firm+'、虚构公司', '产品', '披露范围内', '按企业比较', f'[{eid}]'])
            return {'markdown': engine._markdown_table(table, rows)}
        return {'issues': []}
    # Materialize Ch6 topic evidence even when the industry names carry no formal company suffix.
    library += [source(firm+'官方披露', firm+'为企业客户提供产品交付。') for _, firm in tiers]
    result = engine.run_rolling_chapters([2, 3, 4, 6], sources=library, scope={'industry_name': '# **智能体**'},
                                         invoke=invoke, initial_corpus_llm=False)['chapters']
    for ch, prefix in [(2, 'industry-chain-'), (3, 'policy-timeline-'), (4, 'market-trend-'), (6, 'competition-landscape-')]:
        asset, = result[ch]['assets']
        assert asset['filename'].startswith(prefix) and asset['png'].startswith(b'\x89PNG')
        assert set(asset['evidence_ids']) <= result[ch]['context_pack']['evidence_map'].keys()
    assert [stage['samples'] for stage in captured[2]['stages']] == [['华为'], ['字节跳动'], ['金蝶']]
    assert [(r['date'], r['event']) for r in captured[3]['events']] == [
        ('2026年06月', '印发《数据管理办法》'), ('2026年07月', '发布《算力建设规划》'), ('2026年08月', '颁布《模型治理条例》')]
    assert captured[4]['subtitle'] == '智能体 · 中国市场规模（亿元）'
    assert {r['role']: r['companies'] for r in captured[6]['groups']} == {tier: [firm] for tier, firm in tiers}


def test_wave1_ambiguous_policy_dates_do_not_become_publication_dates():
    rows = [dict(quote=q, source_title=title, source_url=url, evidence_id=f'E-{i:012X}')
            for i, (q, title, url) in enumerate([
                ('发布《政策规划》。', '2026年6月', '/2026-07/'),
                ('《定价办法》施行。', '公报202606', ''),
                ('2021年印发《旧规划》。', '公报202606', ''),
                ('2026年2月和2026年3月分别发布规划。', '公报202606', '')])]
    assert not engine.contracts.extract_chapter3_anchors(rows, '')['policy_milestones']


def test_wave3_chain_recovers_only_cited_records_and_indexes_them(monkeypatch):
    middle, downstream = CHAIN_TEXT.splitlines()[1:]
    quotes = [middle, downstream, '上游华为提供云计算底座，负责芯片供应与资源调度。',
              '腾讯云通过云计算服务为企业提供基础设施。', '其他未入图的材料不应补入来源。']
    sources = [source(f'产业披露{i}', quote) for i, quote in enumerate(quotes)]
    build = engine.build_chapter_context_pack
    render = engine.render_industry_chain_diagram
    captured = {}

    def limited_pack(*args, **kwargs):
        pack = build(*args, **kwargs)
        kept = {eid: row for eid, row in pack['evidence_map'].items() if row['quote'] in quotes[:2]}
        pack['evidence_map'] = kept
        for rows in pack['subtopics'].values():
            rows[:] = [row for row in rows if row['evidence_id'] in kept]
        return pack

    def capture(spec):
        captured.update(spec)
        return render(spec)

    monkeypatch.setattr(engine, 'build_chapter_context_pack', limited_pack)
    monkeypatch.setattr(engine, 'render_industry_chain_diagram', capture)
    assert all(not corpus.is_company_name(name) for name in ('公司', '有限公司', '股份有限公司', '责任公司'))
    assert corpus.is_company_name('星河股份有限公司')
    result = engine.run_rolling_chapters([2, 15], sources=sources, scope=SCOPE, invoke=None)
    ch2, ch15 = (result['chapters'][i] for i in (2, 15))
    by_quote = {row['quote']: row['evidence_id'] for row in result['store'].records}
    asset, = ch2['assets']
    assert asset['filename'].startswith('industry-chain-') and asset['png'].startswith(b'\x89PNG')
    assert [stage['label'] for stage in captured['stages']] == ['上游', '中游', '下游']
    assert captured['stages'][0]['samples'] == ['华为', '腾讯云']
    assert '上游' in ch2['anchors']['chain_layers']
    ids = {by_quote[quote] for quote in quotes[:4]}
    assert ids == set(asset['evidence_ids']) == ch2['context_pack']['evidence_map'].keys()
    assert ids == set(engine.REF.findall(captured['sources']))
    indexed = set(engine.REF.findall(ch15['markdown']))
    assert set(engine.REF.findall(ch2['markdown'])) == indexed == ids
    assert ch2['citation_closure_rate'] == 1.0 and not ch15['warnings']


def test_chain_chart_deduplicates_company_brands_and_prefers_downstream_roles():
    rows = [dict(evidence_id='E-UP', quote='上游基础支撑层包括算力和云服务，阿里云与华为提供基础资源。',
                 companies=['阿里', '阿里云', '华为']),
            dict(evidence_id='E-MID', quote='中游研发平台由百度与星海科技有限公司提供。',
                 companies=['百度', '星海科技有限公司']),
            dict(evidence_id='E-DOWN', quote='下游应用的核心痛点是多系统接入。下游提供客服、办公和工业应用。', companies=[])]
    scopes = engine.extract_chapter2_anchors(rows, '')
    stages, _, _ = engine._chain_diagram_data(rows, scopes, rows)
    assert stages[0]['samples'] == ['阿里云', '华为']
    assert '办公和工业应用' in stages[2]['detail'] and '核心痛点' not in stages[2]['detail']


def test_policy_timeline_links_original_document_and_distinguishes_enforcement():
    title = '智能体服务管理办法'
    official, recap, effective, local = 'E-OFFICIAL', 'E-RECAP', 'E-EFFECTIVE', 'E-LOCAL'
    records = {official: dict(evidence_id=official, source_tier='primary_policy', source_title=title,
                             quote=f'2026年5月，工信部公布《{title}》。'),
               recap: dict(evidence_id=recap, source_tier='industry_media', source_title='市场资讯',
                           quote=f'2026年6月，《{title}》发布。'),
               effective: dict(evidence_id=effective, source_tier='primary_policy', source_title=title,
                               quote='第二十四条 本办法自2026年7月1日起施行。'),
               local: dict(evidence_id=local, source_tier='primary_policy', source_title='甲市智能体产业规划',
                           quote='2026年6月，甲市政府公布《甲市智能体产业规划》。')}
    anchors = engine.contracts.extract_chapter3_anchors([records[recap]], '')
    selected = engine._policy_timeline_events(anchors, records, {'industry_name': 'AI智能体', 'as_of_date': '2026-08-01'})
    assert [item['evidence_id'] for item in selected] == [official, local, effective]


def test_policy_excerpt_table_reports_original_clause_without_confusing_publication_and_enforcement():
    spec = INDUSTRY_CHAPTER_SPECS[3]
    title = '智能体服务管理办法'
    ids = ('E-11111111111111111111', 'E-22222222222222222222', 'E-33333333333333333333')
    rows = [dict(evidence_id=eid, source_id='a', source_title=title, source_tier='primary_policy', quote=quote)
            for eid, quote in zip(ids, (f'2026年5月6日，工信部公布《{title}》。',
                                        '第二十四条 本办法自2026年7月1日起施行。',
                                        '智能体执行操作不得超出用户授权范围。'))]
    anchors = engine.contracts.extract_chapter3_anchors(rows, '')
    evidence = {row['evidence_id']: row for row in rows}
    events = engine._policy_timeline_events(anchors, evidence, {'industry_name': 'AI智能体'})
    result = engine._refresh_policy_excerpt_table(engine.BOUNDARY, events, evidence, spec['required_tables'][0])
    assert '2026年5月6日（公开发布）；自2026年7月1日起施行' in result
    assert '条文摘编：“不得超出用户授权范围”' in result
    assert set(engine.REF.findall(result)) == set(ids)
    assert engine.BOUNDARY not in result



def test_policy_excerpt_table_merges_title_aliases_without_merging_draft_and_final():
    table = INDUSTRY_CHAPTER_SPECS[3]['required_tables'][0]
    title = '北京市关于加快智能体引领发展的若干措施'
    eid = 'E-11111111111111111111'
    evidence = {eid: dict(evidence_id=eid, source_id='notice', source_title=title,
                          source_tier='primary_policy',
                          quote=f'2026年7月21日，北京市发展改革委印发《{title}》。支持创新主体建设智能体开发平台。')}
    events = [dict(date='2026年07月', event=f'北京市发展改革委印发《{title}》', evidence_id=eid)]
    body = engine._markdown_table(table, [
        ['北京市经信局', '《关于加快智能体引领发展的若干措施》', '2025年4月', '地方支持', '北京'],
        ['北京市经信局', f'《{title}政策》', engine.BOUNDARY, engine.BOUNDARY, '北京'],
        ['北京市经信局', f'《{title}（征求意见稿）》', '2026年3月', '公开征求意见', '北京'],
        ['天津市发展改革委', '《关于加快智能体引领发展的若干措施》', '2026年4月', '地方支持', '天津'],
    ])
    result = engine._refresh_policy_excerpt_table(body, events, evidence, table)
    assert '2025年4月' not in result and f'{title}政策' not in result
    assert '2026年7月21日（印发）' in result
    assert '征求意见稿' in result and '天津市发展改革委' in result

def test_wave3_policy_milestones_require_a_document_or_issuer_and_policy_action():
    quotes = [
        '据IDC分析，2025年政策变化推动市场增长。',
        'A2A协议通过定义通用标准化接口来交换消息。',
        '大会官方发布十款“镇馆之宝”，展品覆盖标准接口。',
        '算力、数据、模型和标准是产业发展的基础。',
        '网信办介绍监管工作进展。',
        '各行业对智能化升级的需求愈发迫切，政府部门期望通过AI智能体提升办事效率、优化服务体验。',
        '发布《治理指引》。',
        '2026年3月TC260立项评测规范。',
        '2026年3月中国互联网协会起草治理规则。',
        '2026年3月《治理办法》正式施行。',
    ]
    rows = [dict(quote=quote, source_url='https://example.test/2026-03/policy', evidence_id=f'E-{i:012X}')
            for i, quote in enumerate(quotes)]
    events = engine.contracts.extract_chapter3_anchors(rows, '')['policy_milestones']
    assert [event['evidence_id'] for event in events] == [row['evidence_id'] for row in rows[6:]]
    assert all(event['date'] == '2026年03月' for event in events)


@pytest.mark.parametrize('chapter', [3, 5])
def test_wave3_timelines_deduplicate_same_month_and_keep_fullest_event(chapter, monkeypatch):
    quotes = [
        '2026年3月发布《中国AI智能体落地成效白皮书》。',
        '2026年3月发布《中国AI智能体落地成效白皮书》，有42%的受访企业报告落地成效。',
        '2026年3月发布《中国AI智能体落地成效白皮书》。',
        '2026年3月工信部发布智能体工程评估标准。',
        '2026年3月工信部发布智能体工程评估标准，明确测试范围。',
        '2026年3月国家数据局发布可信数据空间建设指南。',
        '2026年4月发布《中国AI智能体落地成效白皮书》。',
        '2026年4月TC260立项智能体安全标准。',
        '| AI智能体行业资讯 | | | --- | | 时间：2026年5月15日 发布新协议 |',
    ]
    sources = [source(f'发布公告{i}', quote) for i, quote in enumerate(quotes)]
    captured = {}
    render = engine.render_timeline_diagram

    def capture(spec):
        captured.update(spec)
        return render(spec)

    monkeypatch.setattr(engine, 'render_timeline_diagram', capture)
    result = engine.run_rolling_chapter(chapter, store=None, sources=sources, scope=AGENT_SCOPE, anchors={}, invoke=None)
    expected = [quotes[i] for i in ((4, 5, 7) if chapter == 3 else (1, 4, 5, 6))]
    by_id = {row['evidence_id']: row['quote'] for row in result['store'].records}
    assert sorted(by_id[event['evidence_id']] for event in captured['events']) == sorted(expected)
    assert [event['date'] for event in captured['events']] == (
        ['2026年03月'] * (2 if chapter == 3 else 3) + ['2026年04月'])
    asset, = result['assets']
    assert asset['png'].startswith(b'\x89PNG')
    assert engine.REF.findall(captured['sources']) == asset['evidence_ids'] == [
        event['evidence_id'] for event in captured['events']]


def test_wave3_risk_synthesis_requests_and_retains_distinct_supported_dimensions():
    risks = {
        '行业系统性': '周期波动带来行业系统性风险。',
        '商业化落地': '客户验收延迟导致回款风险。',
        '技术工程': '工程化部署时模型幻觉导致输出失真。',
        '合规安全': '数据合规监管趋严。',
        '资本供应链': '芯片断供导致供应链延迟。',
    }
    calls = []

    def invoke(role, prompt):
        if role != 'industry_table_synthesize':
            return {}
        instruction, raw = prompt.split('\n', 1)
        calls.append(instruction)
        assert '4–5类不同维度' in instruction and all(label in instruction for label in risks)
        evidence = json.loads(raw)['evidence']
        return dict(rows=[dict(cells=[label, quote, '', ''], evidence_ids=[eid])
                          for label, quote in risks.items() for eid, text in evidence.items() if text == quote])

    sources = [source(f'风险披露{i}', quote) for i, quote in enumerate(risks.values())]
    result = engine.run_rolling_chapter(13, store=None, sources=sources, scope={}, anchors={}, invoke=invoke,
                                        initial_corpus_llm=False)
    assert calls
    _, _, _, rows = next(engine._markdown_tables(result['markdown'].splitlines()))
    assert set(risks) <= {row[0] for row in rows}
    assert set(engine.REF.findall(str(rows))) <= result['context_pack']['evidence_map'].keys()


def test_wave3_summary_keeps_model_matrices_with_alignment_bold_headers_and_bare_refs():
    quotes = ['模型推理需要专用算力，推理成本限制部署。', '办公智能体在验收后开始收费，合同限定试点范围。']
    sources = [source(f'行业披露{i}', quote) for i, quote in enumerate(quotes)]
    store = corpus.review_sources_incremental(sources, scope={})['store']
    ids = [row['evidence_id'] for row in store.records]
    prior = {ch: {'markdown': f'{quote} [{eid}]'} for ch, quote, eid in zip((7, 10), quotes, ids)}
    spec = INDUSTRY_CHAPTER_SPECS[14]
    facts = [('推理成本限制部署', '需要专用算力'), ('验收后开始收费', '合同限定试点范围')]

    def invoke(role, prompt):
        assert role == 'industry_report_summary'
        instruction = prompt.split('\n', 1)[0]
        assert '标准四列 Markdown 表格' in instruction and '末列' in instruction and '[E-...]' in instruction
        sections = {h: f'{quotes[0]} [{ids[0]}]' for h in spec['subheadings']}
        for table, label, (fact, driver), eid in zip(spec['required_tables'], ('模型部署', '办公智能体'), facts, ids):
            heading = '  | ' + ' | '.join(f' **{column}** ' for column in table['columns']) + ' |  '
            sections[table['heading']] += (f'\n\n{heading}\n  | :--- | ---: | :---: | :--- |  \n'
                                           f'| {label} | {fact} | {driver} | {eid} |')
        return dict(sections=sections)

    result = engine.run_rolling_chapter(14, prior_chapters=prior, store=store, sources=[], scope={}, anchors={}, invoke=invoke)
    matrices = list(engine._markdown_tables(result['markdown'].splitlines()))
    assert len(matrices) == 2
    for (_, _, header, rows), table, (fact, driver), eid in zip(matrices, spec['required_tables'], facts, ids):
        assert header == table['columns'] and rows[0][1:] == [fact, driver, f'[{eid}]']
    assert '驱动强度仍待同口径验证' not in result['markdown'] and '扩展条件仍需单独验证' not in result['markdown']


@pytest.mark.parametrize('first_reply', ['truncated', 'three_sections'])
def test_wave4_ch14_compact_retry_synthesizes_tables_with_all_prior_citations(first_reply):
    quotes = ['办公智能体在客户验收后开始收费。', '试点项目交付12台设备。']
    store = corpus.review_sources_incremental(
        [source(f'交付披露{i}', quote + '披露范围仅限合同试点项目。' * 40) for i, quote in enumerate(quotes)],
        scope={}, llm_review=False)['store']
    digest_id, table_id = (r['evidence_id'] for r in store.records)
    prior = {10: {'markdown': f'{quotes[0]} [{digest_id}]\n\n| 试点项目 | 12台 | [{table_id}] |'}}
    spec = INDUSTRY_CHAPTER_SPECS[14]
    prose = f'推进试点时可参考已完成的交付。{quotes[1]} [{table_id}]'
    calls = []

    def invoke(role, prompt):
        instruction, raw = prompt.split('\n', 1)
        data = json.loads(raw)
        calls.append(role)
        if calls == ['industry_report_summary']:
            assert '2200–3200' in instruction and '每表3–5行' in instruction and '最多60字' in instruction
            assert len(data['tables']) == 2 and list(data['evidence']) == [digest_id]
            assert len(data['evidence'][digest_id]) == 420
            if first_reply == 'truncated':
                return '{"sections":{"行业吸引力与成长性综合评价":"未完成'
            return {'sections': dict.fromkeys(spec['subheadings'][:3], '初稿。')}
        if role == 'industry_report_summary':
            assert '1800–2600' in instruction and data['tables'] == {}
            assert set(data['evidence']) == {digest_id} and len(data['evidence'][digest_id]) == 260
            return {'sections': dict.fromkeys(spec['subheadings'], prose)}
        assert role == 'industry_table_synthesize' and data['verified_body'] == prose
        assert set(data['evidence']) == {digest_id, table_id}
        cells, eid = (['交付成熟度', '试点交付12台设备', '限合同试点'], table_id) if data['columns'][0] == '评估维度' else (
            ['办公智能体', '客户验收后开始收费', '先核对验收条件'], digest_id)
        return {'rows': [dict(cells=cells, evidence_ids=[eid])]}

    result = engine.run_rolling_chapter(14, prior_chapters=prior, store=store, sources=[], anchors={}, scope={}, invoke=invoke)
    assert calls == ['industry_report_summary'] * 2 + ['industry_table_synthesize'] * 2
    grid = [data for _, _, _, data in engine._markdown_tables(result['markdown'].splitlines())]
    assert [data[0][0] for data in grid] == ['交付成熟度', '办公智能体']
    assert all(len(data[0]) == 4 for data in grid)
    assert result['markdown'].count(prose) == len(spec['subheadings'])
    assert '驱动强度仍待同口径验证' not in result['markdown'] and result['citation_closure_rate'] == 1


def test_wave4_ch14_fallback_deduplicates_dimensions_and_cleans_findings():
    quotes = ['模型研发依赖专用算力。', '工程技术需要验证。', '市场规模仍需同口径对比。']
    evidence = {f'E-{i:012X}': {'quote': text} for i, text in enumerate(quotes)}
    a, b, c = evidence
    findings = engine._findings(
        f'现有披露的范围有限。 [{a}]\n进一步比较需要相同期间。 [{a}]\n；、： {quotes[0]} [{a}]', 5)
    assert findings == [f'{quotes[0]} [{a}]']
    digests = {4: findings, 6: [f'； {quotes[1]} [{b}]', f'，{quotes[2]} [{c}]'], 7: [f'{quotes[1]} [{b}]']}
    table = INDUSTRY_CHAPTER_SPECS[14]['required_tables'][0]
    body = engine._evaluation_table('', table, digests, evidence)
    rows = next(engine._markdown_tables(body.splitlines()))[3]
    assert [r[0] for r in rows] == ['技术成熟度', '市场成长性']
    assert rows[1][1] == quotes[2]


def test_wave4_ch1_keeps_supported_sentences_and_falls_back_to_actual_risks():
    competitor = '以阿里、百度、字节跳动为代表的互联网巨头提供开发平台。'
    risk = '客户回款延迟可能引发经营风险。'
    assessment = '总体建议以验收条件评估交付进度。'
    store = corpus.review_sources_incremental(
        [source(f'摘要披露{i}', quote) for i, quote in enumerate((competitor, risk, assessment))],
        scope={}, llm_review=False)['store']
    a, b, c = [f'[{r["evidence_id"]}]' for r in store.records]
    prior = {6: {'markdown': f'{competitor} {a}'},
             13: {'markdown': f'{competitor} {a}\n{risk} {b}'},
             14: {'markdown': f'{assessment} {c}'}}
    spec = INDUSTRY_CHAPTER_SPECS[1]
    bad = f'已占有99%市场份额。 {a}'
    good = f'此外，平台化竞争逐步形成。 {a}'

    def invoke(role, prompt):
        assert role == 'industry_report_summary'
        return {'sections': {'核心研究发现': f'{bad} {good}', '需关注的核心风险与信号': bad}}

    result = engine.run_rolling_chapter(1, prior_chapters=prior, store=store, sources=[], anchors={}, scope={}, invoke=invoke)
    sections = engine._sections(result['markdown'], spec)
    assert sections['核心研究发现'] == good and '99%' not in result['markdown']
    assert sections['需关注的核心风险与信号'] == f'{risk} {b}'
    assert sections['总体评估与建议'] == f'{assessment} {c}'
    assert competitor in sections['赛道竞争格局与商业化速览']


@pytest.mark.parametrize('fresh_count, kept', [(5, ('one',)), (2, ('one', 'two')), (1, ('one', 'two', 'three'))])
def test_wave4_hot_evidence_counts_distinct_chapters_with_two_safety_floors(fresh_count, kept):
    heading = INDUSTRY_CHAPTER_SPECS[6]['subheadings'][0]
    quotes = ['头部企业市场份额及进入壁垒来自行业调研。', '各企业的市场份额体现在不同样本中。',
              '进入壁垒主要取决于产品部署周期。', *[f'本期厂商发布样本{i}的完整竞争定位。' for i in range(fresh_count)]]
    store = corpus.review_sources_incremental([source(f'格局{i}', q) for i, q in enumerate(quotes)], scope={},
                                              llm_review=False)['store']
    for row in store.records:
        row.update(chapters=[6], subtopics=[heading])
    one, two, three = [r['evidence_id'] for r in store.records[:3]]
    prior = {2: {'markdown': ' '.join([f'[{one}]'] * 8 + [f'[{two}]', f'[{three}]'])},
             3: {'markdown': f'[{two}] [{three}]'}, 4: {'markdown': f'[{three}]'}}
    pack = engine.build_chapter_context_pack(store, 6, prior_chapters=prior)
    ids = [r['evidence_id'] for r in pack['subtopics'][heading]]
    hot = {'one': one, 'two': two, 'three': three}
    assert set(ids) & set(hot.values()) == {hot[name] for name in kept}
    assert ids[:fresh_count] == [r['evidence_id'] for r in store.records[3:]]
    assert ids[fresh_count:] == [hot[name] for name in kept]


def test_market_gap_prioritizes_dated_valuation_and_institutional_disclosures():
    spec = INDUSTRY_CHAPTER_SPECS[9]
    valuation, institutions = spec['subheadings'][:2]
    pack = dict(evidence_map={}, subtopics={h: [] for h in spec['subheadings']})
    pack['subtopics'][valuation].append(dict(source_id='historic', quote='2026年3月单月涨跌幅11.42%。'))
    scope = dict(industry_name='智能体', as_of_date='2026-12-04')
    pending = engine.diagnose_chapter_gaps(9, spec, pack, dict(markdown=''), scope=scope, anchors={})
    assert pending['gaps'][0]['heading'] == valuation
    assert '2026-12-04' in pending['queries'][0] and '市净率' in pending['queries'][0]
    assert pending['gaps'][1]['heading'] == institutions
    pack['subtopics'][valuation].append(dict(source_id='current', quote='2026年11月板块市盈率为30倍，指数涨跌幅为4%。'))
    pack['subtopics'][institutions].append(dict(source_id='holdings', quote='2026年11月公告披露某公募机构持仓比例下降，并减持公司股权。'))
    updated = engine.diagnose_chapter_gaps(9, spec, pack, dict(markdown=''), scope=scope, anchors={})
    assert all('近期走势和估值缺少' not in gap['issue'] and '机构持仓或卖方评级缺少' not in gap['issue']
               for gap in updated['gaps'])


def test_failed_targeted_rewrite_retains_prior_prose_without_repeating_source_controls():
    spec = INDUSTRY_CHAPTER_SPECS[9]
    heading = spec['subheadings'][2]
    ref = 'E-1234567890ABCDEF1234'
    row = dict(evidence_id=ref, quote='筛选 按综合分 导出 TXT。', source_title='行情网页')
    pack = dict(subtopics={heading: [row]}, evidence_map={ref: row})
    prior = f'已核资料只支持观察个别交易日。 [{ref}] 本章严禁重复展开市场规模。'
    result = engine._write_section(9, spec, heading, pack, {}, {}, lambda *args: {}, None,
                                  previous=prior, new_rows=[row], defer_tables=True)
    assert result == f'已核资料只支持观察个别交易日。 [{ref}]'


def test_market_panel_retains_dated_report_scope_observations_separately():
    spec = INDUSTRY_CHAPTER_SPECS[9]
    table, = spec['required_tables']
    ref = 'E-1234567890ABCDEF1234'
    rows = [dict(evidence_id=ref, source_title='农业科技概念板块行情',
                 quote='2026-12-05板块涨幅9.1%，2026-11-30板块涨幅4.39%，2026-11-27涨幅8.93%。')]
    scope = dict(industry_name='农业科技', as_of_date='2026-12-04')
    report = engine._ensure_tables('板块同口径期间尚待核验。', [table], rows, scope=scope, chapter=9)
    data = next(engine._markdown_tables(report.splitlines()))[3]
    assert [cells[2] for cells in data] == ['4.39%', '8.93%']
    assert all(ref in cells[-1] for cells in data)

    headings = spec['subheadings']
    first = f'板块涨幅为8.93%。 次日涨幅4.39%。 [{ref}]'
    unrelated = '机构关注度仍处于高位。'
    bundle = dict(evidence_map={ref: rows[0]}, subtopics={h: rows if h == headings[0] else [] for h in headings})
    checked = engine.verify_and_repair_chapter(9, spec,
        f'### {headings[0]}\n{first}\n### {headings[1]}\n{unrelated} [{ref}]', bundle, scope=scope, invoke=None)
    assert '2026-11-30 涨幅4.39%' in checked['markdown'] and '次日' not in checked['markdown']
    assert '已核资料未确认可比较的机构持仓变化或卖方评级调整' in checked['markdown']


def test_industry_holdings_pair_same_fund_stock_basis_and_dates_from_official_filings():
    snapshot = ('星河科技（688123）截至{period}的前十名无限售条件股东持股情况（不含通过转融通出借股份）：'
                '远航指数ETF持有{balance}股，明光指数ETF持有1,000股。')
    ids = [f'E-{i:020X}' for i in range(1, 6)]
    six = snapshot.format(period='2026年6月30日', balance='2,580,723')
    nine = snapshot.format(period='2026年9月30日', balance='3,580,119')
    rows = [dict(evidence_id=ids[0], quote=six, source_tier='company_official'),
            dict(evidence_id=ids[1], quote=nine, source_tier='company_official'),
            dict(evidence_id=ids[2], quote=nine.replace('不含', '含'), source_tier='company_official'),
            dict(evidence_id=ids[3], quote=nine.replace('3,580,119', '6,000'), source_tier='industry_media'),
            dict(evidence_id=ids[4], quote=nine.replace('9月30日', '12月31日'), source_tier='company_official')]
    scope = {'as_of_date': '2026-12-04'}
    actual = engine._institutional_positions(rows, scope)
    assert len(actual) == 2
    assert '2026-06-30的2,580,723股增至2026-09-30的3,580,119股' in actual[0]
    assert all(set(engine.REF.findall(line)) == set(ids[:2]) for line in actual)
    assert not engine._institutional_positions(rows[1:], scope)


def test_industry_shares_keep_supplier_market_scope_and_exclude_financing_or_deployment_mix():
    ids = [f'E-{i:020X}' for i in range(1, 5)]
    rows = [
        dict(evidence_id=ids[0], quote='2025年全球云服务市场前三大厂商合计份额超过65%。'),
        dict(evidence_id=ids[1], quote='2025年医疗影像云解决方案市场前五名份额为30.8%。'),
        dict(evidence_id=ids[2], quote='全球AI智能体投融资中B轮及以后轮次占比62%。'),
        dict(evidence_id=ids[3], quote='私有化部署贡献智能体开发平台市场80%的份额。'),
    ]
    table = INDUSTRY_CHAPTER_SPECS[6]['required_tables'][1]
    exhibit = [
        ['全球云计算市场', '前三大厂商', '>65%', '2025年', f'[{ids[0]}]'],
        ['公开资料未单列', '前五名厂商', '30.8%', '2025年', f'[{ids[1]}]'],
        ['全球AI智能体投融资', 'B轮及以后轮次', '62%', '2025年', f'[{ids[2]}]'],
        ['私有化部署模式占比', '私有化部署', '80%', '2025年', f'[{ids[3]}]'],
    ]
    result = engine._ensure_tables(engine._markdown_table(table, exhibit), [table], rows, chapter=6)
    assert next(engine._markdown_tables(result.splitlines()))[3] == exhibit[:1]


def test_competitive_portability_compares_distinct_vendor_documents_without_performance_ranking():
    docs = [
        dict(evidence_id='E-00000000000000000001', source_tier='company_official',
             source_url='https://docs.a.example/workflow',
             quote='星河平台的工作流可以导出DSL。导入工作流后需重新关联知识库和鉴权。'),
        dict(evidence_id='E-00000000000000000002', source_tier='company_official',
             source_url='https://docs.b.test/agent',
             quote='明光平台的自主规划Agent可导出应用配置并重新导入为另一应用。'),
    ]
    assert engine._portability_findings(docs[:1]) == []
    findings = engine._portability_findings(docs)
    assert len(findings) == 3
    assert '重新关联知识库' in findings[0]
    assert '自主规划Agent' in findings[1]
    assert '无法比较' in findings[2]


def test_publisher_market_forecast_reaches_chapter_table_and_chart(monkeypatch):
    original = dict(title='CIDC联合发布企业级应用白皮书', source_type='authoritative_research',
                    url='https://www.cidc.example/posts/forecast',
                    content='中国企业级AI智能体市场规模：2025年估计为212亿元，2026年预计达到449亿元，2029年预测可突破3320亿元。')
    secondary = dict(title='中国企业级AI智能体市场规模 | CIDC | 引用专栏',
                     url='https://unrelated.example/data',
                     content='中国企业级AI智能体市场规模2025年约240亿元，预计2026年达到449亿元。')
    captured = {}
    render = engine.render_market_scale_comparison

    def capture(spec):
        captured.update(spec)
        return render(spec)

    monkeypatch.setattr(engine, 'render_market_scale_comparison', capture)
    output = engine.run_rolling_chapter(4, store=None, sources=[original, secondary], scope={'industry_name': 'AI智能体'},
                                        anchors={}, invoke=None)
    chapter = output['markdown']
    assert '| CIDC等联合发布白皮书 | 中国企业级AI智能体市场 | 2025 / 2026 / 2029 |' in chapter
    assert '240亿元' not in chapter
    assert [bar['display'] for bar in captured['bars']] == ['212亿元', '449亿元', '>3320亿元']
    chart, = output['assets']
    assert chart['png'].startswith(b'\x89PNG') and len(chart['evidence_ids']) == 1
    assert chart['evidence_ids'][0] in output['context_pack']['evidence_map']


def test_market_prose_drops_anonymous_forecast_but_keeps_named_estimate():
    anonymous, named = 'E-11111111111111111111', 'E-22222222222222222222'
    evidence = {
        anonymous: {'quote': '采访主要讨论企业试点。机构预测，中国AI智能体市场规模将于2028年突破3.3万亿元。'},
        named: {'quote': '甲研究院预测中国AI智能体市场规模将在2028年突破900亿元。'},
    }
    sections = {'行业展望': f'市场规模将于2028年突破3.3万亿元 [{anonymous}]。甲研究院预测市场规模达到900亿元 [{named}]。'}
    engine._reconcile_enterprise_market(sections, evidence, engine.INDUSTRY_CHAPTER_SPECS[4])
    assert '3.3万亿元' not in sections['行业展望']
    assert f'900亿元 [{named}]' in sections['行业展望']


def test_capital_mix_preserves_broad_ai_scope_and_adds_a_distinct_screening_test():
    broad, unrelated = 'E-11111111111111111111', 'E-22222222222222222222'
    evidence = {broad: {'quote': '地方国资基金、产业CVC在AI投资中的出 资占比过半'},
                unrelated: {'quote': '标准化流程有助于缩短部署工期'}}
    claim = '地方国资基金与产业CVC出资占比过半，招商式投资已成为主流'
    financing = {'产业资本': f'{claim} [{broad}]。'}
    screening = {'整合路径': f'{claim} [{unrelated}]。', '筛选条件': f'{claim} [{unrelated}]。其他独立分析。'}
    engine._align_capital_mix(financing, evidence, 8)
    engine._align_capital_mix(screening, evidence, 10)
    assert '广义AI投资' in financing['产业资本'] and f'[{broad}]' in financing['产业资本']
    assert '查验客户合同的付款和验收条件' in screening['整合路径']
    assert screening['筛选条件'] == '其他独立分析。'


def test_market_multiple_date_cannot_be_borrowed_from_index_composition():
    eid = 'E-1234567890ABCDEF1234'
    row = ['甲指数', '2026-08-31 PE-TTM', '121.78倍', '观察日', f'[{eid}]']
    evidence = {eid: {'quote': '甲指数最新市盈率（PE-TTM）为121.78倍。'
                               '截至2026年8月31日，甲指数前十大成分股占69.06%。'}}
    assert not engine._market_row_supported(row, evidence)
    evidence[eid]['quote'] = '截至2026年8月31日，甲指数的PE-TTM为121.78倍。'
    assert engine._market_row_supported(row, evidence)


def test_market_table_preserves_dated_prices_but_rejects_revenue_and_undated_multiples():
    spec = INDUSTRY_CHAPTER_SPECS[9]
    table, = spec['required_tables']
    refs = ['E-1234567890ABCDEF1234', 'E-11111111111111111111', 'E-22222222222222222222']
    evidence = {refs[0]: {'quote': '2026年11月20日甲公司股价涨跌幅为9.2%。'},
                refs[1]: {'quote': '2026年11月20日公告称乙公司收入同比增长111.2%。'},
                refs[2]: {'quote': '网页展示板块市盈率为29.04倍，未提供观察日期。'}}
    rows = [['甲公司', '2026-11-20 股价涨跌幅', '9.2%', '对应交易日', f'[{refs[0]}]'],
            ['甲公司', '2026-11-21 股价涨跌幅', '9.2%', '对应交易日', f'[{refs[0]}]'],
            ['乙公司', '2026年11月20日 股价涨跌幅', '111.2%', '财报样本', f'[{refs[1]}]'],
            ['概念板块', '未披露日期 市盈率', '29.04倍', '行业样本', f'[{refs[2]}]']]
    final = engine._ensure_tables(engine._markdown_table(table, rows), [table], [], chapter=9,
                                  verified_evidence=evidence)
    assert next(engine._markdown_tables(final.splitlines()))[3] == rows[:1]


def test_company_table_fills_product_launch_and_trial_from_matching_official_sources():
    spec = INDUSTRY_CHAPTER_SPECS[12]
    business, comps = spec['required_tables']
    eid, channel, other = 'E-11111111111111111111', 'E-22222222222222222222', 'E-33333333333333333333'
    def row(key, title, quote):
        return dict(evidence_id=key, source_title=title, quote=quote, source_tier='company_official')
    evidence = {eid: row(eid, '样本公司官网：研析助手', '研析助手正式发布。研析助手可免费领取30天订阅权益。'),
                channel: row(channel, '飞书官网：研析助手', '研析助手与飞书深度打通。'),
                other: row(other, '飞书官网：另一助手', '另一助手可免费领取99天订阅权益。')}
    sections = {business['heading']: engine._markdown_table(business, [['样本公司','研析助手',engine._MISSING,engine._MISSING,f'[{eid}]']]),
                comps['heading']: engine._markdown_table(comps, [['样本公司','研析助手',engine._MISSING,'对照策略',f'[{eid}]']])}
    engine._fill_public_company_product_disclosures(sections, evidence, spec, ['样本公司'])
    assert '30天订阅试用' in sections[business['heading']] and '99天' not in sections[business['heading']]
    assert '企业收入、续费与客户结构待核' in sections[business['heading']]
    assert '扩大部署前需验证组织知识权限与付费留存' in sections[comps['heading']]
    assert all(section.count(eid) == 1 for section in sections.values())


def test_alibaba_cloud_disclosure_separates_fiscal_period_and_unreported_product_revenue():
    spec = INDUSTRY_CHAPTER_SPECS[12]
    table = spec['required_tables'][0]
    march, sept, sept_ai = 'E-11111111111111111111', 'E-22222222222222222222', 'E-33333333333333333333'
    evidence = {march: dict(evidence_id=march, source_tier='company_official', source_title='阿里巴巴集团季度报告',
                            source_url='https://home.alibabagroup.com/filing-march', quote='截至2026年3月31日，阿里云AI相关产品收入89.71亿元，占外部商业化收入30%。'),
                sept: dict(evidence_id=sept, source_tier='company_official', source_title='阿里巴巴集团季度报告',
                           source_url='https://home.alibabagroup.com/filing-september', quote='截至2026年9月30日，AI云计算及算力服务分部季度收入609.73亿元。'),
                sept_ai: dict(evidence_id=sept_ai, source_tier='company_official', source_title='阿里巴巴集团电话会',
                              source_url='https://home.alibabagroup.com/call-september', quote='截至2026年9月30日，阿里云AI相关产品季度收入179亿元，占外部经常性收入的49%。')}
    headline = '2026年Q4智能体AI收入89.71亿元。百炼客户增8倍，年化ARR预计年底突破300亿元。'
    sections = {table['heading']: headline + '\n\n' + engine._markdown_table(table, [
        ['阿里', '业务定位', '百炼客户增8倍，年化ARR 300亿元', '按量计费', f'[{march}]']])}
    scope = {'named_companies': ['阿里'], 'as_of_date': '2026-12-04'}
    engine._align_alibaba_cloud_reporting(sections, evidence, spec, scope)
    body = sections[table['heading']]
    assert '2026财年第四季度' in body and '阿里云外部商业化收入的30%' in body
    assert '分部包含平头哥' in body and '609.73亿元' in body and f'[{sept}]' in body
    assert '外部经常性收入的49%' in body and '商业化收入口径不同' in body and f'[{sept_ai}]' in body
    assert '300亿元' not in body and '客户增8倍' not in body and '2026年Q4' not in body
    assert '单一智能体产品收入仍待专门披露' in body
    engine._align_alibaba_cloud_reporting(sections, evidence, spec, scope)
    assert sections[table['heading']] == body


def test_vertical_investment_screen_requires_deployment_evidence_and_unit_economics():
    spec = INDUSTRY_CHAPTER_SPECS[10]
    table = spec['required_tables'][0]
    eid = 'E-11111111111111111111'
    sections = {table['heading']: engine._markdown_table(table, [
        ['垂直行业深度应用（金融/政务）','商业闭环已跑通',engine._MISSING,'合规要求',f'[{eid}]']])}
    engine._qualify_vertical_investment_row(sections, {eid: {'quote': '部署率、续费率和单位经济模型是投资观察指标。'}}, table)
    text = sections[table['heading']]
    assert '公开资料未单列' not in text and '商业闭环已跑通' not in text
    assert '按每个已验收任务核算费用' in text and '不同垂直场景的商业化进度需分别确认' in text
    assert engine.REF.findall(text) == [eid]


def test_company_identity_gap_prioritizes_each_missing_named_subject():
    spec = INDUSTRY_CHAPTER_SPECS[12]
    heading = spec['subheadings'][0]
    pack = dict(evidence_map={}, subtopics={h: [] for h in spec['subheadings']})
    pack['subtopics'][heading] = [dict(source_id='a', source_tier='company_official',
                                      quote='甲公司成立于2017年，注册地为北京。'),
                               dict(source_id='b', source_tier='company_official',
                                    quote='甲公司披露主要股东持股情况。')]
    scope = dict(industry_name='智能体', named_companies=['甲公司', '乙公司'])
    pending = engine.diagnose_chapter_gaps(12, spec, pack, dict(markdown=''), scope=scope, anchors={})
    assert pending['gaps'][0]['heading'] == heading
    assert pending['queries'][0].startswith('乙公司 年报 招股书')
    assert all(not term.startswith('甲公司 年报') for term in pending['queries'])


def test_company_founding_date_requires_same_company_official_evidence():
    spec = INDUSTRY_CHAPTER_SPECS[12]
    heading = spec['subheadings'][0]
    original, official = ['E-1234567890ABCDEF1234', 'E-11111111111111111111']
    row = dict(evidence_id=official, quote='甲公司于2000年1月18日成立。', source_tier='company_official')
    refs = {original: dict(evidence_id=original, quote='甲公司成立于1999年。', source_tier='industry_media'),
            official: row}
    pack = dict(evidence_map=refs, subtopics={h: [row] if h == heading else [] for h in spec['subheadings']})
    draft = f'### {heading}\n\n甲公司成立于1999年。 [{original}]'
    result = engine.verify_and_repair_chapter(12, spec, draft, pack, scope={'named_companies': ['甲公司']}, invoke=None)
    assert '1999年' not in result['markdown']
    assert f'甲公司公开披露的成立时间为2000年1月18日。 [{official}]' in result['markdown']


def test_company_operating_section_does_not_credit_a_former_executives_business():
    eid = 'E-11111111111111111111'
    row = dict(evidence_id=eid, quote='甲公司前高管创立乙企，乙企实现收入。', source_tier='industry_media')
    spec = INDUSTRY_CHAPTER_SPECS[12]
    pack = dict(evidence_map={eid: row}, subtopics={h: [] for h in spec['subheadings']})
    draft = f'### {spec["subheadings"][1]}\n\n甲公司通过乙企验证商业化潜力。 [{eid}]'
    result = engine.verify_and_repair_chapter(12, spec, draft, pack, scope={'named_companies': ['甲公司']}, invoke=None)
    assert '通过乙企' not in result['markdown']
    assert any(item['issue'] == '独立主体不计入指定公司的经营事实' for item in result['gap_ledger'])


def test_policy_effective_date_uses_the_matching_document_article():
    eid = 'E-11111111111111111111'
    title = '试点服务管理办法'
    row = dict(source_title=title, source_tier='primary_policy', quote='第二十四条 本办法自2023年8月15日起施行。')
    body = f'2024年7月施行的《{title}》确立了适用边界。2023年7月公布了《{title}》。'
    result = engine._align_policy_effective_dates(body, {eid: row})
    assert f'2023年8月15日施行的《{title}》确立了适用边界。 [{eid}]' in result
    assert f'2023年7月公布了《{title}》。' in result
    unmatched = body.replace(title, '其他服务管理办法')
    assert engine._align_policy_effective_dates(unmatched, {eid: row}) == unmatched
    assert '2024年7月' in engine._align_policy_effective_dates(body, {eid: dict(row, source_tier='industry_media')})
    records = corpus.review_sources_incremental(
        [dict(title=title, url='https://example.gov.cn/measure', content=row['quote'])], scope={}, llm_review=False)
    pack = engine.build_chapter_context_pack(records['store'], 3)
    assert '2023年8月15日施行的' in engine._align_policy_effective_dates(body, pack['evidence_map'])
    anchors = engine.contracts.extract_chapter3_anchors(list(pack['evidence_map'].values()), body)
    assert [(item['date'], item['event']) for item in anchors['policy_milestones']] == [
        ('2023年08月', f'《{title}》自2023年8月15日起施行')]
    spec = INDUSTRY_CHAPTER_SPECS[3]
    draft = {'markdown': f'### {engine.contracts.POLICY[3]}\n\n{body}'}
    empty = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 3)
    queries = engine.diagnose_chapter_gaps(3, spec, empty, draft, scope={}, anchors={})['queries']
    assert queries[0] == f'"{title}" 发布机关 原文 起施行'
    supplied = engine.diagnose_chapter_gaps(3, spec, pack, draft, scope={}, anchors={})['queries']
    assert queries[0] not in supplied


def test_repeated_background_yields_to_its_chapter_but_preserves_added_facts():
    policy = 'TC260发布《智能体安全指引》，进一步细化了部署使用规范。'
    platform = '中游研发商则通过构建开发平台降低造Agent门槛，生态竞争白热化。'
    detail = '中游研发与集成商通过构建开发平台降低技术门槛，生态竞争白热化，而下游应用已出现专门的政务服务试点。'
    specific = '根据《智能体安全指引》，采购方可核对权限配置与变更审批。'
    prior = {3: {'markdown': policy}, 6: {'markdown': platform}}
    pack = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 10, prior_chapters=prior,
                                             report_chapters=(3, 6, 10))
    cleaned = engine._cross_chapter_prose(' '.join((policy, platform, detail, specific)), pack['cross_chapter_ownership'])
    assert cleaned == f'{detail} {specific}'
    local = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 10)
    assert engine._cross_chapter_prose(platform, local['cross_chapter_ownership']) == platform


def test_stage_preamble_drops_generic_openers_but_preserves_evidenced_limits():
    ref = '[E-1234567890ABCDEF1234]'
    stage = '当前AI智能体行业已跨越概念验证期，进入以企业端标准化场景规模化商用为特征的加速落地阶段'
    specific = f'采购仍取决于供应商能否通过高权限流程验收 {ref}。'
    company = '甲公司客服产品已跨越概念验证期，两个具名客户已完成验收。'
    body = f'{stage}。\n\n{stage}，但{specific}\n\n{company}'
    assert engine._remove_stage_preamble(body) == specific + '\n\n' + company


def test_cost_survey_stays_in_risk_chapter_without_removing_independent_cost_measurement():
    sample, case = 'E-11111111111111111111', 'E-22222222222222222222'
    evidence = {sample: {'source_id': 'secondary', 'quote': '阿里云开发者社区的一份行业统计显示，定制开发与运维占比40%，超过65%的企业出现预算超支。'},
                case: {'source_id': 'official', 'quote': '甲公司披露该合同的运维占比40%。'}}
    weak = f'企业端定制开发与运维占比40%，超过65%的企业出现预算超支 [{sample}]。'
    strong = f'甲公司披露该合同的运维占比40% [{case}]。'
    tech = {'成本': weak + ' ' + strong, '迭代': weak}
    engine._scope_cost_survey(tech, 7, evidence)
    assert tech['成本'].count('40%') == 1 and strong in tech['成本']
    assert '同一批验收任务' in tech['成本'] and sample not in tech['成本']
    assert tech['迭代'] == engine.BOUNDARY
    heading = engine.INDUSTRY_CHAPTER_SPECS[13]['subheadings'][1]
    risk = {heading: weak + '\n\n' + weak}
    engine._scope_cost_survey(risk, 13, evidence)
    assert risk[heading].count('40%') == 1 and risk[heading].count('65%') == 1
    assert '原始统计样本、分母和费用边界待核' in risk[heading] and sample in risk[heading]


def test_office_visits_count_is_scoped_and_does_not_replace_cost_evidence():
    traffic, cost = 'E-1234567890ABCDEF1234', 'E-1234567890ABCDEF1235'
    evidence = {traffic: {'evidence_id': traffic, 'quote': '桌面端办公智能体。2026年3月，头部产品合计月访问量突破2000万次。'},
                cost: {'evidence_id': cost, 'quote': '定制运维费用占比为40%。'}}
    heading = engine.INDUSTRY_CHAPTER_SPECS[5]['subheadings'][1]
    activity = f'桌面端办公智能体月访问量超过2000万次，用户付费意愿很强 [{traffic}]。'
    heat = {heading: activity}
    engine._align_office_visits(heat, 5, evidence)
    assert '2026年3月' in heat[heading] and heat[heading].count('2000万次') == 1
    assert '企业采购与续费还需合同或客户留存资料' in heat[heading] and '付费意愿很强' not in heat[heading]
    baseline = heat.copy()
    engine._align_office_visits(heat, 5, evidence)
    assert heat == baseline
    outlook = {'观测指标': f'尽管桌面端办公智能体月访问量超过2000万次，但定制运维费用占比为40% [{traffic}] [{cost}]。'}
    engine._align_office_visits(outlook, 11, evidence)
    assert '40%' in outlook['观测指标'] and f'[{cost}]' in outlook['观测指标']
    assert f'[{traffic}]' not in outlook['观测指标'] and '2000万次' not in outlook['观测指标']



def test_office_visits_remove_false_company_attribution_and_keep_company_evidence():
    traffic, company = 'E-1234567890ABCDEF1234', 'E-1234567890ABCDEF1235'
    evidence = {traffic: {'evidence_id': traffic, 'quote': '桌面端办公智能体。2026年3月，头部产品合计月访问量突破2000万次。'}}
    table = INDUSTRY_CHAPTER_SPECS[12]['required_tables'][0]
    body = engine._markdown_table(table, [
        ['百度', '千帆平台', '支持超130万智能体；办公类应用月访问破2000万', '企业客户', f'[{company}] [{traffic}]'],
    ])
    sections = {table['heading']: body}
    engine._align_office_visits(sections, 12, evidence)
    result = sections[table['heading']]
    assert '支持超130万智能体' in result and company in result
    assert '2000万' not in result and traffic not in result

def test_market_timeline_recovers_official_launch_and_qualifies_a_survey_sample():
    eid, survey, visit = 'E-11111111111111111111', 'E-22222222222222222222', 'E-33333333333333333333'
    records = {eid: dict(evidence_id=eid, source_id='launch', source_tier='company_official', source_title='新产品',
                          quote='2026年8月25日。办公助手正式发布。'),
               'topic': dict(evidence_id='topic', source_id='launch', source_tier='company_official', source_title='新产品',
                             quote='该产品为面向团队的 AI 智能体。')}
    events = [dict(date='2026年03月', event='发布《行业调查白皮书》，企业落地率达到42%', evidence_id=survey),
              dict(date='2026年03月', event='桌面端办公智能体月访问量突破2000万次', evidence_id=visit)]
    selected = engine._market_timeline_events({'milestone_events': events}, records, [], AGENT_SCOPE)
    assert [e['evidence_id'] for e in selected] == [survey, visit, eid]
    assert '分母与范围需核验' in selected[0]['event'] and '42%' not in selected[0]['event']
    assert selected[-1]['event'] == '办公助手正式发布'


def test_heat_timeline_yields_repeated_policy_events_when_market_coverage_survives():
    policy = dict(date='2025年03月', event='有关部门发布《智能体服务管理办法》', evidence_id='E-1234567890ABCDEF1234')
    market = [dict(date=f'2025年{month}月', event=event, evidence_id=f'E-1111111111111111111{i}')
              for i, (month, event) in enumerate((('04', '企业上线客服智能体。'),
                                                   ('06', '垂直平台完成新一轮融资。'),
                                                   ('07', '运营方披露新产品访问量。')))]
    assert engine._timeline_events([policy, *market], False, [policy]) == market
    assert engine._timeline_events([policy, *market[:2]], False, [policy]) == [policy, *market[:2]]


def test_cross_chapter_claim_ownership_preserves_new_company_and_transaction_facts():
    old = '多数企业受历史流程兼容与数据孤岛的影响，往往需要经过完整的验收与回归测试才能部署。'
    ref = '[E-1234567890ABCDEF1234]'
    prior = {5: {'markdown': old + ' ' + ref}}
    pack = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 10,
                                             prior_chapters=prior, report_chapters=(4, 5, 8, 9, 10))
    copy = old.replace('往往', '通常') + ' ' + ref
    rates = '国内产品实际落地率仅为37%，头部厂商则超过79%。'
    cap = '多家关联公司总市值突破630亿元。'
    valuation = '甲公司完成B轮融资，投后估值为35亿元。'
    new = '甲公司对单一试点披露落地成功率为74%。'
    industry_deals = '上半年国内智能体赛道完成83起融资事件。'
    industry_size = '2025年中国智能体市场规模约为950亿元。'
    content = ' '.join((copy, rates, cap, valuation, new, industry_deals, industry_size))
    assert engine._cross_chapter_prose(content, pack['cross_chapter_ownership']) == f'{valuation} {new}'
    single = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 10)
    assert engine._cross_chapter_prose(rates, single['cross_chapter_ownership']) == rates
    unchanged_number = old.replace('完整', '两轮') + ' ' + ref
    assert engine._cross_chapter_prose(unchanged_number, pack['cross_chapter_ownership']) == unchanged_number


def test_financing_series_reuses_owner_section_without_collapsing_different_periods_or_sources():
    ref = '[E-1234567890ABCDEF1234]'
    other_ref = '[E-11111111111111111111]'
    first = f'2026年上半年中国智能体赛道完成83起融资事件，同比增长131% {ref}。'
    copy = f'上半年融资事件达83起，同比增长131%，但下半年资金方向变化 {ref}。'
    risk_copy = f'当前热度虽高，上半年融资事件同比增速达131%，初创公司仍要确认付费需求 {ref}。'
    separate = f'地方国资通过投资协议约定试点和采购的验收条件 {other_ref}。'
    other_year = copy.replace('上半年', '2025年上半年', 1)
    other_source = copy.replace(ref, other_ref)
    store = corpus.IndustryCorpusStore()
    pack = engine.build_chapter_context_pack(store, 8, report_chapters=(8, 13))
    seen = set()
    assert engine._cross_chapter_prose(first, pack['cross_chapter_ownership'], seen) == first
    later = ' '.join((copy, separate, other_year))
    assert engine._cross_chapter_prose(later, pack['cross_chapter_ownership'], seen) == f'{separate} {other_year}'
    prior = {8: {'markdown': first}}
    pack = engine.build_chapter_context_pack(store, 13, report_chapters=(8, 13), prior_chapters=prior)
    assert engine._cross_chapter_prose(f'{risk_copy} {separate}', pack['cross_chapter_ownership']) == separate
    series = pack['cross_chapter_ownership']['prior_financing_series']
    assert engine._keep_section_financing_facts(f'{copy} {other_source}', series) == other_source
    source = {ref[1:-1]: dict(source_title='2026年9月行业研究报告',
                               quote='上半年中国智能体赛道融资83起、同比增长131%，其后披露节奏变化。')}
    peak = f'上半年行业热度达到峰值，仅上半年完成83起融资事件，同比增速达131% {ref}。'
    narrowed = engine._attribute_financing_statistics(peak, source)
    assert narrowed == f'据所引行业报告，上半年中国智能体赛道融资83起、同比增长131% {ref}。'


def test_cross_chapter_metric_row_yields_to_chapter_specific_rows():
    pack = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 9, report_chapters=(5, 9))
    table = ('| 标的 | 指标 | 数值 | 来源 |\n'
             '| --- | --- | --- | --- |\n'
             '| 样本组 | 行业平均落地成功率 | 37% | [E-1234567890ABCDEF1234] |\n'
             '| 甲公司 | 单月涨跌幅 | 9.2% | [E-11111111111111111111] |')
    ownership = pack['cross_chapter_ownership']
    result = engine._cross_chapter_prose(table, ownership)
    assert '37%' not in result
    assert '| 甲公司 | 单月涨跌幅 | 9.2%' in result
    assert len(list(engine._markdown_tables(result.splitlines()))) == 1
    skinny = table.rsplit('\n', 1)[0]
    assert engine._cross_chapter_prose(skinny, ownership) == skinny


def test_cross_chapter_near_duplicate_requires_same_source_and_qualifiers():
    original = ('该项目的企业通过配置符合行业要求的数据访问规则，逐步实现对订单执行过程的自动化监督，'
                '项目验收通过后达到35%的效率提升。')
    ref = '[E-1234567890ABCDEF1234]'
    prior = {2: {'markdown': f'{original} {ref}'}}
    pack = engine.build_chapter_context_pack(corpus.IndustryCorpusStore(), 3, prior_chapters=prior)
    ownership = pack['cross_chapter_ownership']
    copy = original.replace('逐步实现', '实现了')
    assert engine._cross_chapter_prose(f'{copy} {ref}', ownership, set()) == ''
    other_rate = f"{copy.replace('35%', '36%')} {ref}"
    assert engine._cross_chapter_prose(other_rate, ownership, set()) == other_rate
    other_source = f'{copy} [E-11111111111111111111]'
    assert engine._cross_chapter_prose(other_source, ownership, set()) == other_source


def test_wave4_ch13_sparse_risk_categories_are_synthesized_from_full_chapter():
    categories = ('行业系统性', '商业化经营', '技术工程', '合规安全', '资本供应链')
    quotes = ('周期波动引发行业系统性风险。', '客户回款延迟引发商业化风险。', '模型幻觉导致输出失真。',
              '数据合规监管趋严。', '芯片断供限制供应链。', '行业已有多种服务模式。')
    store = corpus.review_sources_incremental([source(f'风险公告{i}', q) for i, q in enumerate(quotes)],
                                              scope={}, llm_review=False)['store']
    spec = INDUSTRY_CHAPTER_SPECS[13]
    table, = spec['required_tables']
    records = {r['evidence_id']: r for r in store.records}
    risk_rows = [[label, quote, '影响项目执行', '持续观察', f'[{eid}]']
                 for label, quote, eid in zip(categories, quotes, records)]
    pack = dict(evidence_map=records, subtopics={h: [] for h in spec['subheadings']})
    pack['subtopics'][table['heading']] = store.records[:1]
    calls = []

    def invoke(role, prompt):
        if role == 'industry_table_synthesize':
            payload = json.loads(prompt.split('\n', 1)[1])
            calls.append(payload['evidence'])
            assert set(payload['evidence']) == records.keys()
            return {'rows': [dict(cells=row[:-1], evidence_ids=[row[-1]]) for row in risk_rows]}
        return {}

    draft = f'### {table["heading"]}\n' + engine._markdown_table(table, risk_rows[:3])
    result = engine.verify_and_repair_chapter(13, spec, draft, pack, scope={}, invoke=invoke)
    rows = next(engine._markdown_tables(result['markdown'].splitlines()))[3]
    assert len(calls) == 1 and [row[0] for row in rows] == list(categories)
    assert result['citation_closure_rate'] == 1


@pytest.mark.parametrize('invalid', ['AI)', '某智能体项目', '信息不足', '某公司', '不详'])
def test_wave4_ch8_financing_rejects_invalid_draft_and_synthesized_entities(invalid):
    table, = INDUSTRY_CHAPTER_SPECS[8]['required_tables']
    names = ['星河公司', '山海公司', '明光 (Mingguang AI)']
    rows = [dict(evidence_id=f'E-{i:012X}', quote=f'{name}完成A轮融资。')
            for i, name in enumerate(names)]
    data = [[name, 'A轮', '完成融资', '按公告范围', f'[{r["evidence_id"]}]'] for name, r in zip(names, rows)]
    draft = engine._markdown_table(table, [*data[:2], [invalid, *data[2][1:]]])
    calls = []

    def invoke(role, prompt):
        assert role == 'industry_table_synthesize'
        calls.append(role)
        assert '真实融资企业或主体名称' in prompt and '缺失项不得写“信息不足”' in prompt
        eid = rows[2]['evidence_id']
        return {'rows': [dict(cells=[invalid, *data[2][1:-1]], evidence_ids=[eid]),
                         dict(cells=['虚构融资方', *data[2][1:-1]], evidence_ids=[eid]),
                         dict(cells=data[2][:-1], evidence_ids=[eid])]}

    result = engine._ensure_tables(draft, [table], rows, chapter=8, invoke=invoke)
    assert next(engine._markdown_tables(result.splitlines()))[3] == data
    assert calls == ['industry_table_synthesize']


def test_financing_round_is_recovered_when_amount_is_copied_into_both_columns():
    table, = INDUSTRY_CHAPTER_SPECS[8]['required_tables']
    eid = 'E-1234567890ABCDEF1234'
    rows = [dict(evidence_id=eid, quote='星河公司完成数千万元种子轮融资，春帆资本参投。')]
    amount = '数千万元，春帆资本参投'
    body = engine._markdown_table(table, [['星河公司', amount, amount, '企业智能体平台', f'[{eid}]']])
    result = engine._ensure_tables(body, [table], rows, chapter=8)
    assert next(engine._markdown_tables(result.splitlines()))[3] == [
        ['星河公司', '种子轮（日期未单列）', amount, '企业智能体平台', f'[{eid}]']]


def test_chapter8_adds_explicit_dated_financing_disclosures_to_sparse_table():
    table, = INDUSTRY_CHAPTER_SPECS[8]['required_tables']
    ids = [f'E-{i:020X}' for i in range(1, 5)]
    quotes = [
        '2026年5月15日，星河科技披露完成数亿元C轮融资。本轮由明光资本领投，远帆基金跟投。业务聚焦企业级智能体。',
        '2026年8月报道，远航科技披露完成天使轮融资金额为2.5亿元。本轮由远帆基金参与。业务聚焦办公智能体。',
        '2027年1月，晨帆科技披露完成数亿元C轮融资。业务聚焦企业级智能体。',
        '2026年8月，北岭科技宣布计划完成数亿元C轮融资。业务聚焦办公智能体。',
    ]
    rows = [dict(evidence_id=eid, quote=quote) for eid, quote in zip(ids, quotes)]
    draft = engine._markdown_table(table, [['星河科技', '数亿元', '数亿元', '企业级智能体', f'[{ids[0]}]']])
    result = engine._ensure_tables(draft, [table], rows, chapter=8, scope={'industry_name': 'AI智能体', 'as_of_date': '2026-12-04'})
    data = next(engine._markdown_tables(result.splitlines()))[3]
    assert [row[0] for row in data] == ['星河科技', '远航科技']
    assert data[0][1:4] == ['C轮（2026年5月15日披露）', '数亿元；本轮由明光资本领投，远帆基金跟投', '业务聚焦企业级智能体']
    assert data[1][1:3] == ['天使轮（2026年8月报道）', '2.5亿元；本轮由远帆基金参与']
    assert [row[-1] for row in data] == [f'[{eid}]' for eid in ids[:2]]


def test_chapter8_keeps_two_round_total_and_labels_hardware_and_governance_samples():
    table, = INDUSTRY_CHAPTER_SPECS[8]['required_tables']
    ids = [f'E-{i:020X}' for i in range(1, 4)]
    quotes = [
        '2026年7月27日报道，甲方智能披露完成A++轮、B轮融资，两轮累计近2亿元。业务聚焦法律智能体应用。',
        '2026年9月14日，灵思云宣布完成近亿元人民币B+轮融资。业务聚焦企业智能体治理平台。',
        '2026年10月21日报道，沃克公司披露完成数千万元天使轮融资。业务聚焦办公智能体硬件。',
    ]
    rows = [dict(evidence_id=eid, quote=quote) for eid, quote in zip(ids, quotes)]
    draft = engine._markdown_table(table, [['甲方智能', 'B轮（2026年7月）', '近2亿元', '法律智能体', f'[{ids[0]}]']])
    result = engine._ensure_tables(draft, [table], rows, chapter=8, scope={'industry_name': 'AI智能体', 'as_of_date': '2026-12-04'})
    data = next(engine._markdown_tables(result.splitlines()))[3]
    assert [row[0] for row in data] == ['甲方智能', '灵思云', '沃克公司']
    assert data[0][1].startswith('A++轮、B轮') and '各轮累计近2亿元，单轮金额未单列' in data[0][2]
    assert '治理基础设施样本' in data[1][3]
    assert '软硬件对照样本' in data[2][3]


def test_agent_technology_routes_compare_control_modes_on_the_same_axis():
    spec = INDUSTRY_CHAPTER_SPECS[7]
    heading, comparison, *_, summary = spec['subheadings']
    ids = ['E-11111111111111111111', 'E-22222222222222222222', 'E-33333333333333333333']
    quotes = ['MoE 模型使用多个专家，由路由器选择。', 'ReAct 交替生成推理和行动，并基于外部反馈修正计划。',
              '工作流沿预设路径组织模型，智能体动态选择工具。']
    evidence = {eid: dict(evidence_id=eid, quote=quote, source_tier='authoritative_research') for eid, quote in zip(ids, quotes)}
    sections = {h: engine.BOUNDARY for h in spec['subheadings']}
    sections[heading] = f'云端方案使用MoE或ReAct处理任务 [{ids[0]}]。部署时还要核对数据驻留。'
    sections[summary] = '头部厂商都在争夺平台入口。'
    engine._align_agent_architecture_comparison(sections, evidence, spec, {'industry_name':'AI智能体'})
    assert 'MoE（混合专家）属于模型架构' in sections[heading] and 'ReAct 属于任务控制框架' in sections[heading]
    assert '部署时还要核对数据驻留' in sections[heading] and 'MoE或ReAct' not in sections[heading]
    matrix, = list(engine._markdown_tables(sections[comparison].splitlines()))
    assert [row[0] for row in matrix[-1]] == ['固定工作流', '自主规划型 Agent', '固定流程加受限规划']
    assert '每个已验收任务的总成本' in sections[summary] and '争夺平台入口' not in sections[summary]
    again = sections.copy()
    engine._align_agent_architecture_comparison(again, evidence, spec, {'industry_name':'AI智能体'})
    assert again == sections


def test_scenario_table_requires_path_types_and_preserves_unverified_slots():
    table, = INDUSTRY_CHAPTER_SPECS[11]['required_tables']
    eid = 'E-1234567890ABCDEF1234'
    rows = [dict(evidence_id=eid, quote='部分项目已进入付费试点，续费表现还需要持续观测。')]
    base = ['基准情景', '付费试点持续', '逐步推进标准业务', '跟踪试点后续费表现', f'[{eid}]']
    draft = engine._markdown_table(table, [['基础设施', *base[1:]], base])
    result = engine._ensure_tables(draft, [table], rows, chapter=11)
    data = next(engine._markdown_tables(result.splitlines()))[3]
    assert [row[0] for row in data] == ['基准', '乐观', '谨慎']
    assert data[0][1:] == base[1:]
    assert all(row[-1] == '—' for row in data[1:])


def test_announcement_attribution_uses_source_body_instead_of_concatenated_headline():
    eid = 'E-1234567890ABCDEF1234'
    evidence = {eid: dict(companies=['腾讯云', 'OpenAI'], source_title='行业简讯 腾讯云OpenAI加速商业化',
                          quote='消息显示，Sierra与Meta联合发布个人智能体协议Poppy，OpenAI等公司参与设计。腾讯云开源TeamAI工具。')}
    body = (f'以腾讯云OpenAI、Sierra与Meta联合发布的个人智能体协议Poppy为例 [{eid}]。\n'
            f'随着产品迭代，腾讯云OpenAI联合发布个人智能体协议Poppy [{eid}]。\n'
            f'腾讯云开源TeamAI工具 [{eid}]。')
    log = []
    corrected = engine._repair_joined_announcement_subjects(body, evidence, set(), log, 11, '趋势')
    assert corrected.count('Sierra与Meta联合发布个人智能体协议Poppy') == 1
    assert '腾讯云OpenAI' not in corrected
    assert f'腾讯云开源TeamAI工具 [{eid}]。' in corrected
    assert len(log) == 2 and all(item['chapter'] == 11 for item in log)


def test_scenarios_compare_shared_evidence_conditions_without_model_repair():
    table, = INDUSTRY_CHAPTER_SPECS[11]['required_tables']
    eval_id, billing_id = 'E-1234567890ABCDEF1234', 'E-123ABCDEF4567890ABCD'
    rows = [dict(evidence_id=eval_id, quote='多数项目仍以人工抽查为主，只有部分企业基于运行轨迹自动评估。'),
            dict(evidence_id=billing_id, quote='按业务结果计费宜先覆盖结果易量化的场景，效果归因尚无统一口径。')]
    refs = f'[{eval_id}] [{billing_id}]'
    draft = engine._markdown_table(table, [
        ['基准', '算力供给改善', '规模化扩张', '关注服务器供应量', refs],
        ['乐观', '平台生态形成', '推进行业扩张', '跟踪工具数量', refs],
        ['谨慎', '监管收紧', '项目转型受阻', '跟踪政策数量', refs],
    ])

    def invoke(*args):
        pytest.fail('可比较的情景可直接由已知证据推演')

    result = engine._ensure_tables(draft, [table], rows, chapter=11, invoke=invoke)
    data = next(engine._markdown_tables(result.splitlines()))[3]
    assert [row[0] for row in data] == ['基准', '乐观', '谨慎']
    assert all('自动评估' in row[1] and '按结果结算' in row[1] and '验收' in row[3] for row in data)
    assert all(set(engine.REF.findall(row[-1])) == {eval_id, billing_id} for row in data)
    assert len({row[1] for row in data}) == len({row[3] for row in data}) == 3


@pytest.mark.parametrize('chapter', [6, 12])
def test_wave4_table_merges_only_missing_cells_when_synthesis_adds_citations(chapter):
    table = INDUSTRY_CHAPTER_SPECS[chapter]['required_tables'][0]
    a, b, c = [f'E-{i:012X}' for i in range(3)]
    rows = [
        dict(evidence_id=a, quote='星河公司主营部署工具。', companies=['星河公司']),
        dict(evidence_id=b, quote='星河公司按年订阅，向客户交付。', companies=['星河公司']),
        dict(evidence_id=c, quote='山海公司提供工具。', companies=['山海公司']),
    ]
    if chapter == 6:
        original = ['头部链主', '星河公司', '部署工具', '公开资料未单列', '未单独披露', f'[{a}]']
        other = ['专业厂商', '山海公司', '部署工具', '试点交付', '试点范围', f'[{c}]']
        filled = ['头部链主', '星河公司', '原文其他描述', '向客户交付', '按年订阅']
        scope = {}
    else:
        original = ['星河公司', '部署工具', '向客户交付', '未单独披露', f'[{a}]']
        other = ['山海公司', '部署工具', '试点交付', '试点客户', f'[{c}]']
        filled = ['星河公司', '原文其他描述', '向客户交付', '按年订阅']
        scope = {'named_companies': ['星河公司', '山海公司']}
    draft = engine._markdown_table(table, [original, other])
    calls = []

    def invoke(role, prompt):
        calls.append(role)
        return {'rows': [dict(cells=filled, evidence_ids=[a, b])]}

    result = engine._ensure_tables(draft, [table], rows, scope, chapter, invoke)
    grid = next(engine._markdown_tables(result.splitlines()))[3]
    expected = [new if old in engine._MISSING_CELLS else old for old, new in zip(original[:-1], filled)]
    assert grid == [[*expected, f'[{a}] [{b}]'], other]
    assert calls == ['industry_table_synthesize']


def test_wave4_orphaned_opening_and_post_citation_punctuation_are_cleaned():
    ref = '[E-ABC123]'
    lead = f'未经证实的前提。 {ref}'
    retained = f'； 经核验的政策适用于试点。 {ref} ；另有交付记录。{ref}；'
    block = f'{lead} 指引从上述条件展开。二是约束扩展范围。经核验的政策适用于试点。 {ref}'
    assert engine._prose_fallback(block, [(lead, '引文无支持')]) == f'经核验的政策适用于试点。 {ref}'
    assert engine._clean_prose(retained) == f'经核验的政策适用于试点。 {ref} 另有交付记录。{ref}'


def test_wave1_reused_corpus_updates_aggregator_metadata_without_reextracting():
    article = dict(url='https://baike.baidu.com/item/agent', title='IDC研报摘录', content=NEW)
    store = corpus.review_sources_incremental([article], scope=SCOPE)['store']
    entry = store.sources[corpus.source_id(article)]
    entry.pop('tier_version')
    entry['tier'].update(tier='authoritative_research', weight=.9)
    entry['records'][0].update(source_tier='authoritative_research', weight=.9)
    restored = corpus.IndustryCorpusStore.from_dict(store.to_dict())
    result = corpus.review_sources_incremental([article], scope=SCOPE, store=restored,
                                              invoke=lambda *args: pytest.fail('reused source was re-read'))
    assert result['reused_sources'] == 1 and not result['new_records']
    assert restored.records[0]['source_tier'] == 'aggregator_media' and restored.records[0]['weight'] == .35


def test_wave1_ch9_valuation_check_replaces_only_unbacked_ratio():
    spec = INDUSTRY_CHAPTER_SPECS[9]
    table, = spec['required_tables']
    store = corpus.review_sources_incremental([source('券商研报', '2026年11月20日百度估值采用市盈率18.6倍。')], scope={})['store']
    pack = engine.build_chapter_context_pack(store, 9)
    eid = store.records[0]['evidence_id']
    draft = engine._markdown_table(table, [['百度', '2026年11月20日 PE 18.6', 'PB为99.2', '收盘口径', eid]])
    final = engine.verify_and_repair_chapter(9, spec, '### '+table['heading']+'\n'+draft,
                                            pack, scope={}, invoke=None)['markdown']
    assert f'| 百度 | 2026年11月20日 PE 18.6 | 公开资料未单列 | 收盘口径 | [{eid}] |' in final


def test_wave1_complete_replacement_for_parenthetical_fragment():
    spec = INDUSTRY_CHAPTER_SPECS[6]
    store = corpus.review_sources_incremental([source('年报', NEW)], scope=SCOPE)['store']
    ref = '[' + store.records[0]['evidence_id'] + ']'
    pack = engine.build_chapter_context_pack(store, 6)
    body = '受限于供货周期（全国独家），公司向车载客户交付产品。 ' + ref
    def invoke(role, prompt):
        payload = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_independent_verify' and '全国独家' in payload['markdown']:
            return {'issues': [dict(text='全国独家', reason='超出披露范围')]}
        if role == 'industry_local_repair':
            return {'replacement': NEW}
        return {'issues': []}
    result = engine.verify_and_repair_chapter(6, spec, '### '+PLAYERS[-1]+'\n'+body, pack,
                                              scope=SCOPE, invoke=invoke)
    assert engine._sections(result['markdown'], spec)[PLAYERS[-1]] == NEW+' '+ref


def test_wave2_corpus_ingests_surrogates_and_removes_broker_footers():
    article = source('券商研报',
        '诚信、专业、稳健、高效\r\n--- PDF page 3 ---\r\n'
        '星河公司交付光学\ud800模组。\r\n第 3 页 / 共 18 页\r\n'
        '请阅读最后一页重要免责声明。', summary='敬请参阅末页重要声明。\n采购方验收\udc00了该批模组。',
        metadata={'publisher': '券商\udfff'})
    assert corpus._hash('\ud800正文\udfff') == corpus._hash('正文')
    clean = corpus.source_text(article)
    clean.encode('utf-8')
    assert [line for line in clean.splitlines() if line] == ['星河公司交付光学模组。', '采购方验收了该批模组。']
    result = corpus.review_sources_incremental([article], scope=SCOPE, llm_review=False)
    rows = result['store'].records
    assert {r['quote'] for r in rows} == set(clean.splitlines()) - {''}
    assert all(clean[r['original_offset']:r['original_offset'] + len(r['quote'])] == r['quote'] for r in rows)


@pytest.mark.parametrize('chapter', [6, 12])
def test_wave2_admits_cross_chapter_citations_and_cleans_source_commas(chapter, monkeypatch):
    spec = INDUSTRY_CHAPTER_SPECS[chapter]
    table = spec['required_tables'][1 if chapter == 12 else 0]
    quotes = ['星河公司对标同类产品，优势是覆盖12家客户。', '星河公司交付20台光学模组。',
              '星河公司支持按年定价。']
    library = [source(f'星河公司公告{i}', quote) for i, quote in enumerate(quotes)]
    store = corpus.review_sources_incremental(library, scope=SCOPE, llm_review=False)['store']
    a, b, c = [r['evidence_id'] for r in store.records]
    unknown = 'E-' + 'F' * 20
    unknown_unprefixed = 'ABCDEF' * 3
    claim = '覆盖12家客户，交付20台光学模组'
    cells = (['头部厂商', '星河公司', claim, '已交付', '按年定价'] if chapter == 6 else
             ['星河公司', claim, '交付限制待披露', '按年定价'])
    expected_source = f'[{a}], [{b}]、 [{c}]'
    prior = {4: {'markdown': f'{quotes[0]} [{a}]'}}
    draft = engine._markdown_table(table, [[*cells, f'[{unknown}], , [{a[2:]}], [{b}]、 {c}、[{unknown}],']])
    section = f'### {table["heading"]}\n{draft}\n\n其他标记 [{unknown_unprefixed}]。'
    assert engine._clean(f'[{a[2:]}] [{unknown_unprefixed}]', {a}) == f'[{a}] [{unknown_unprefixed}]'
    build_pack = engine.build_chapter_context_pack
    def empty_pack(*args, **kwargs):
        pack = build_pack(*args, **kwargs, max_total_chars=0)
        assert not pack['evidence_map'] and not pack['prior_key_metrics']
        return pack
    monkeypatch.setattr(engine, 'build_chapter_context_pack', empty_pack)

    def invoke(role, prompt):
        payload = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_section_draft' and payload['heading'] == table['heading']:
            return {'markdown': section}
        if role == 'industry_independent_verify' and claim in payload['markdown']:
            assert set(payload['evidence']) == {a, b, c}
        return {'issues': []}

    direct_pack = build_pack(store, chapter, scope=SCOPE)
    direct_pack['evidence_map'].update((r['evidence_id'], r) for r in store.records)
    checked = engine.verify_and_repair_chapter(chapter, spec, section, direct_pack, scope=SCOPE, invoke=None)
    assert f'| {expected_source} |' in checked['markdown']

    result = engine.run_rolling_chapter(chapter, store=store, sources=library, scope=SCOPE, anchors={},
                                        invoke=invoke, initial_corpus_llm=False, prior_chapters=prior)
    assert result['dangling_citations'] == [unknown]
    assert 'E-' + unknown_unprefixed not in result['markdown']
    assert {a, b, c} <= result['context_pack']['evidence_map'].keys()
    assert f'| {expected_source} |' in result['markdown'] and claim in result['markdown']
    assert result['citation_closure_rate'] == 1.0
    index = engine.run_rolling_chapter(15, store=store, sources=[], scope=SCOPE, anchors={}, invoke=None,
                                      prior_chapters={**prior, chapter: result})
    assert not index['warnings']
    assert set(engine.REF.findall(index['markdown'])) == set(engine.REF.findall(result['markdown']))


def test_wave2_company_tables_bound_pdf_excerpts_and_rebuild_incomplete_tables():
    scope = {'named_companies': ['字节跳动', '阿里', '百度', '无资料公司']}
    pdf = ('诚信、专业、稳健、高效\n--- PDF page 8 ---\n请阅读最后一页重要免责声明。\n'
           '字节跳动研发部署工具，支持客户在内网使用。' +
           '研发材料原段' * 1000 + '。敬请参阅末页重要声明。')
    ali_facts = ['云平台主营业务支持场景'] * 10 + ['研发项目交付批次'] * 8 + ['客户定价适用方案'] * 8
    library = [source('字节跳动券商研报', pdf),
               source('百度公告', '百度对标同类厂商，优势是覆盖12家客户。'),
               *[source(f'百度材料{i}', f'百度已披露产品对标方案{i}。') for i in range(4)],
               *[source(f'阿里公告{i}', f'阿里{fact}{i}。') for i, fact in enumerate(ali_facts)]]
    store = corpus.review_sources_incremental(library, scope=scope, llm_review=False)['store']
    # Exercise the fallback with records cached before source ingestion cleaned the PDF.
    byte = next(r for r in store.records if '字节跳动研发' in r['quote'])
    byte['quote'] = pdf
    ali = [r['evidence_id'] for r in store.records if '阿里' in r['quote']]
    baidu, *baidu_extra = [r['evidence_id'] for r in store.records if '百度' in r['quote']]
    spec = INDUSTRY_CHAPTER_SPECS[12]
    diligence, benchmark = spec['required_tables']

    def assert_compact(grid):
        assert [r[0] for r in grid] == scope['named_companies'][:3]
        assert all(len(cell) <= 120 for row in grid for cell in row)
        for row in grid:
            ids = engine.REF.findall(row[-1])
            assert 1 <= len(ids) == len(set(ids)) <= 4
        assert not any(noise in str(grid) for noise in ('诚信、专业', '免责声明', '末页重要声明', 'PDF page', '研发材料原段'))

    for table in spec['required_tables']:
        offline = next(engine._markdown_tables(engine._table_body(table, store.records, scope).splitlines()))[3]
        assert_compact(offline)
    diligence_rows = next(engine._markdown_tables(engine._table_body(diligence, store.records, scope).splitlines()))[3]
    assert '内网使用' in diligence_rows[0][2] and diligence_rows[1][1].count('；') == 1
    assert len(engine.REF.findall(diligence_rows[1][-1])) == 4

    clean_rows = [['字节跳动', '提供部署工具', '客户内网试用', '面向企业', f'[{byte["evidence_id"]}]'],
                  ['阿里', '云平台', '支持企业落地', '客户覆盖制造业', f'[{ali[0]}]'],
                  ['百度', '搜索产品', '服务试点', '企业渠道', f'[{baidu}]']]
    oversized = ['字节跳动', '研发材料原段' * 1000, '其他进展', '面向企业', clean_rows[0][-1]]
    drafts = {diligence['heading']: engine._markdown_table(diligence, [*clean_rows, oversized]),
              benchmark['heading']: engine._markdown_table(benchmark, clean_rows[:2])}
    calls = []

    def invoke(role, prompt):
        payload = json.loads(prompt.split('\n', 1)[1])
        if role == 'industry_section_draft' and payload['heading'] in drafts:
            return {'markdown': drafts[payload['heading']]}
        if role == 'industry_table_synthesize':
            columns = payload['columns']
            calls.append(columns[1])
            if columns == benchmark['columns']:
                return {'rows': [{'cells': ['百度', '对标覆盖12家客户。' + '超长材料' * 50, '未单独披露', '未单独披露'],
                                  'evidence_ids': [baidu, baidu, *baidu_extra]}]}
        return {'issues': []}

    result = engine.run_rolling_chapter(12, store=store, sources=library, scope=scope, anchors={}, invoke=invoke,
                                        initial_corpus_llm=False)
    assert calls == [diligence['columns'][1], benchmark['columns'][1]]
    sections = engine._sections(result['markdown'], spec)
    for table in spec['required_tables']:
        grid = next(engine._markdown_tables(sections[table['heading']].splitlines()))[3]
        assert_compact(grid)
    assert engine.REF.findall(grid[-1][-1]) == [baidu, *baidu_extra[:3]]
    assert '对标覆盖12家客户' in sections[benchmark['heading']] and '超长材料' not in result['markdown']


def test_wave2_competition_landscape_keeps_the_longest_alias_within_each_role():
    text = ('| 头部厂商 | Dify.AI、dify、OpenAI | 平台服务 |\n'
            '| 腰部专业 | Dify、明光公司 | 行业应用 |')
    store = corpus.review_sources_incremental([source('竞争研究', text)], scope=SCOPE, llm_review=False)['store']
    anchors = {'representative_companies': [{'name': 'Dify.AI'}, {'name': 'Dify'}, {'name': '明光公司'}]}
    groups, ids = engine._landscape_groups(store.records, '', anchors)
    companies = {g['role']: set(g['companies']) for g in groups}
    assert companies == {'头部厂商': {'Dify.AI', 'OpenAI'}, '腰部专业': {'Dify', '明光公司'}}
    assert set(ids) == {row['evidence_id'] for row in store.records}
def test_independent_review_batches_whole_lines_without_dropping_evidence():
    evidence = {f'E-{i:06}': {'quote': f'样本{num}家'} for i,num in enumerate((12,25,31))}
    lines = [('调研口径说明。' * 325) + f'样本{number}家 [{eid}]'
             for number,eid in zip((12,25,31),evidence)]
    seen = []
    def model(role, prompt, emit=None):
        assert role == 'industry_independent_verify'
        packet = json.loads(prompt[prompt.index('{"markdown"'):])
        seen.append(packet)
        return {'issues': []}
    assert engine._inspect('\n'.join(lines), evidence, model, {}, None, []) == []
    assert len(seen) == 2
    assert [line for item in seen for line in item['markdown'].splitlines()] == lines
    assert set().union(*(set(item['evidence']) for item in seen)) == set(evidence)


def test_shared_financing_case_repetition_preserves_independent_technical_evidence():
    case, tech = 'E-1234567890ABCDEF1234', 'E-1234567890ABCDEF1235'
    table = INDUSTRY_CHAPTER_SPECS[8]['required_tables'][0]
    body = engine._markdown_table(table, [['跃盟科技', 'C轮', '数亿元', '企业应用', f'[{case}]']])
    cases = engine._financing_table_cases(body)
    copied = f'跃盟科技完成数亿元C轮融资，显示资本加注垂直落地企业 [{case}]。'
    timely = f'跃盟科技的客户验收披露了两步工作流和人工接管方式 [{tech}]。'
    ownership = dict(current=10, chapters=(8,10), prior=[], prior_financing_cases=cases)
    assert engine._cross_chapter_prose(copied + timely, ownership) == timely
    assert engine._shared_metric_chapter('阿里云在中国金融智能体市场以32.4%的份额居首') == 6


def test_competition_leaves_disclosed_transactions_for_the_later_financing_chapter():
    quote = '2026年5月15日，星河科技披露完成数亿元C轮融资。业务聚焦企业级智能体。'
    scope = {'industry_name': 'AI智能体', 'as_of_date': '2026-12-04'}
    store = corpus.review_sources_incremental([source('融资披露', quote)], scope=scope, llm_review=False)['store']
    eid, = [record['evidence_id'] for record in store.records]
    pack = engine.build_chapter_context_pack(store, 6, scope=scope, report_chapters=(6, 8))
    deal = f'星河科技完成数亿元C轮融资 [{eid}]。'
    delivery = f'星河科技的智能体上线需要复核客户验收 [{eid}]。'
    comparison = f'| 垂直交付 | 星河科技 | 星河科技获数亿元C轮融资；聚焦企业岗位 | [{eid}] |'
    cleaned = engine._cross_chapter_prose(deal + delivery + '\n\n' + comparison, pack['cross_chapter_ownership'])
    assert cleaned == delivery + f'\n\n| 垂直交付 | 星河科技 | 聚焦企业岗位 | [{eid}] |'
    abbreviated = f'| 垂直交付 | 星河科技 | 星河科技完成数亿元C轮，聚焦企业岗位 | [{eid}] |'
    assert engine._cross_chapter_prose(abbreviated, pack['cross_chapter_ownership']) == (
        f'| 垂直交付 | 星河科技 | 聚焦企业岗位 | [{eid}] |')
    stand_alone = engine.build_chapter_context_pack(store, 6, scope=scope, report_chapters=(6,))
    assert engine._cross_chapter_prose(deal, stand_alone['cross_chapter_ownership']) == deal


def test_fact_checks_preserve_supported_policy_date_and_platform_interoperation():
    eid = 'E-1234567890ABCDEF1234'
    title = '《示例智能体管理办法》'
    quote = f'2026年6月3日，示例管理部门正式印发{title}。'
    source = dict(evidence_id=eid, source_tier='primary_policy', source_title=title, quote=quote)
    sections = {'政策': f'2024年，示例管理部门发布{title}。'}
    cited = {}
    engine._align_formal_policy_notices(sections, [source], cited)
    assert '2026年6月3日' in sections['政策'] and '2024年' not in sections['政策']
    assert cited[eid] == source
    bad = '百度则通过“文心一言”及“百炼”低代码平台降低开发门槛。行业CR3/CR5集中度显著提升。'
    bad += '百度与字节跳动等互联网巨头通过扣子、百炼等低代码平台降低开发门槛。'
    good = '百度通过第三方接口接入百炼。现有披露不足以给出统一口径的 CR3/CR5。'
    assert engine._check_chapter_claim_ownership(bad + good, {}) == good.replace('。现', '。 现')
    assert not engine._platform_misattribution('百度、字节跳动和阿里云依托扣子、百炼等工具开展工作。')


def test_financing_background_has_one_home_and_market_share_words_need_evidence():
    first = '投资人普遍从看DAU转向看留存和毛利，无法证明付费能力的通用项目融资难度上升。'
    repeated = '投资人关注的指标从DAU变为留存率和毛利率，付费能力左右融资难度。'
    measured = '投资人调查显示，2025年有12家机构将留存率、毛利率和付费能力纳入决策。'
    ownership = dict(current=8, chapters=(6, 8), prior=[])
    assert engine._cross_chapter_prose(first + repeated + measured, ownership, set()) == first + ' ' + measured
    assert engine._cross_chapter_prose(first, {**ownership, 'current': 6}, set()) == ''
    eid = 'E-1234567890ABCDEF1234'
    claim = '三家企业占据八成以上市场份额。'
    assert engine._unsupported_numbers(claim, {})
    assert not engine._unsupported_numbers(claim + f' [{eid}]', {eid: {'quote': '三家企业合计份额超过80%。'}})


def test_industry_review_removes_repeated_premises_without_losing_closed_comparisons():
    repeats = ('Sierra发布Poppy，超过40家企业加入，标准化红利开始显现。'
               '企业需求从辅助式问答转向自主执行任务，会提高进入门槛。')
    grounded = '同一流程的实测结果须记录接口失败及重配工时。'
    assert engine._check_chapter_claim_ownership(repeats + grounded, {}, chapter=6) == grounded
    price = '由于概念板块整体PE较低，科创板指数估值更高。'
    assert engine._check_chapter_claim_ownership(price, {}, chapter=9) == ''
    local = '北京市部署140个行业高质量数据集。'
    assert engine._check_chapter_claim_ownership(local, {}, chapter=5) == local


def test_industry_review_preserves_filing_and_drops_unfounded_forecast():
    questionable = '在乐观情景下，市场规模有望保持30%-40%的年复合增长率。'
    source = 'E-1234567890ABCDEF1234'
    cited = f'{questionable[:-1]} [{source}]。'
    assert engine._check_chapter_claim_ownership(cited, {source: {'quote': '某公司开源工具。'}}, chapter=4) == ''
    assert engine._check_chapter_claim_ownership(cited, {source: {'quote': '本情景预计年增长30%-40%。'}}, chapter=4) == cited


def test_financing_sample_does_not_support_domestic_rankings_or_capital_flows():
    eid = 'E-0123456789ABCDEF0123'
    global_stat = f'2025年全球智能体融资总额为168亿美元 [{eid}]。'
    body = '2025年中国智能体资金从模型层转向应用层。地域分布方面，北京和上海占据主导。'
    result = engine._qualify_financing_sample(body + global_stat, {eid: {'quote': global_stat}})
    assert global_stat in result
    assert '地区排名' in result and '转向应用层' not in result and '占据主导' not in result


def test_heat_survey_keeps_one_attributed_rate_and_removes_repeated_table_statistics():
    spec = INDUSTRY_CHAPTER_SPECS[5]
    eid = 'E-1234567890ABCDEF1234'
    evidence = {eid: {'evidence_id': eid, 'quote': '2026年3月发布的《中国智能体落地成效白皮书》显示，国内实际落地率仅为42%。'}}
    claim = f'2026年国内智能体实际落地率仅为42% [{eid}]。'
    followup = '企业能否续费仍取决于生产验收。'
    date, metric, wrap = spec['subheadings'][0], spec['subheadings'][1], spec['subheadings'][-1]
    table = spec['required_tables'][0]
    sections = {
        date: claim + '\n\n' + engine._markdown_table(table, [['2026年3月', '融资', claim, '影响', f'[{eid}]']]),
        metric: claim + followup,
        wrap: claim,
    }
    engine._align_landing_survey(sections, evidence, spec)
    result = engine._assemble(5, spec, sections)
    assert result.count('42%') == 1
    assert '媒体转引2026年3月发布的' in result and '样本分母' in result
    assert '落地调查' in result and followup in result


def test_market_signals_do_not_infer_board_valuation_or_fund_allocation_from_individual_flows():
    eid = 'E-1234567890ABCDEF1234'
    evidence = {eid: {'quote': '科创人工智能ETF兴业近5个交易日内日均净流入约1516.71万元。'}}
    assert not engine._separate_market_signals(f'AI智能体板块估值处于历史相对低位 [{eid}]。', evidence)
    assert not engine._separate_market_signals(f'机构配置热度在中游集成商及垂直应用层显著升温 [{eid}]。', evidence)
    flow = engine._separate_market_signals(f'科创人工智能ETF兴业近5个交易日内日均净流入约1516.71万元，显示出持续吸纳 [{eid}]。', evidence)
    assert '1516.71万元' in flow and '持续吸纳' not in flow and 'ETF的资金流向' in flow


def test_competition_roles_separate_cloud_platform_from_vertical_application():
    spec = INDUSTRY_CHAPTER_SPECS[6]
    table = spec['required_tables'][0]
    cloud, app = 'E-11111111111111111111', 'E-22222222222222222222'
    rows = [
        dict(evidence_id=cloud, source_tier='company_official', source_title='甲云公司产品公告',
             quote='甲云公司提供训练、模型服务和智能体托管。'),
        dict(evidence_id=app, source_tier='primary_policy', source_title='乙科技公司公开产品',
             quote='乙科技公司开发企业岗位智能体。'),
    ]
    evidence = {row['evidence_id']: row for row in rows}
    sections = {table['heading']: engine._markdown_table(table, [
        ['垂直深耕者', '甲云公司、乙科技公司', '混合岗位应用与云平台', '商业化进展', '优势', f'[{cloud}] [{app}]'],
    ])}
    engine._support_competition_roles(sections, evidence, spec)
    body = sections[table['heading']]
    assert '| 垂直与岗位应用 | 乙科技公司 |' in body
    assert '| 独立云与训推平台 | 甲云公司 |' in body
    sections[table['heading']] = engine._markdown_table(table, [
        ['垂直深耕者', '乙科技公司', '岗位应用', '商业化进展', '优势', f'[{app}]'],
        ['初创企业', '公开资料未单列', '通用模型', '商业化进展', '优势', f'[{app}]'],
    ])
    engine._support_competition_roles(sections, evidence, spec)
    body = sections[table['heading']]
    assert '| 独立云与训推平台 | 甲云公司 |' in body
    assert '| 垂直深耕者 | 乙科技公司 |' in body
    assert '公开资料未单列' not in body


def test_archived_funding_claims_do_not_repeat_without_original_citations():
    title, evidence = '甲科技', 'E-11111111111111111111'
    other, other_evidence = '乙科技', 'E-22222222222222222222'
    cases = [(title, [evidence]), (other, [other_evidence])]
    assert engine._repeated_financing_case('甲科技披露C轮融资，乙科技获B轮融资。', cases)
    assert not engine._repeated_financing_case('甲科技和乙科技同时披露试点进展，收入仍待核验。', cases)
    assert not engine._repeated_financing_case('甲科技和乙科技是否有首次融资后的客户回款披露？ [E-33333333333333333333]', cases)


def test_independent_review_combines_distinct_excerpts_from_the_same_source():
    eid = 'E-11111111111111111111'
    evidence = {eid: {'quote': '独立客服验收基线为12个任务。' + '其他资料。' * 460 + '单独审计权限撤回涉及31个任务。'}}
    lines = [
        '调研口径说明。' * 258 + f'独立客服验收基线为12个任务 [{eid}]',
        '调研口径说明。' * 258 + f'单独审计权限撤回涉及31个任务 [{eid}]',
        '第三段补充说明。' * 265,
    ]
    seen = []
    def model(role, prompt, emit=None):
        seen.append(json.loads(prompt[prompt.index('{"markdown"'):]))
        return {'issues': []}
    assert engine._inspect('\n'.join(lines), evidence, model, {}, None, []) == []
    assert len(seen) == 2 and seen[0]['markdown'].splitlines() == lines[:2]
    excerpt = seen[0]['evidence'][eid]
    assert '12个任务' in excerpt and '31个任务' in excerpt
    assert sum(map(len, seen[0]['evidence'].values())) <= 9000


def test_generic_competitive_prediction_is_removed_without_losing_customer_evidence():
    sentence = '未来，具备“平台能力+行业经验+效率提升”三重特征的企业将更易跑通商业闭环，而缺乏标准化协议的新进入者将面临巨大的生存挑战。'
    specific = '本次验收要求在同一客户工单记录回退次数和结算结果。'
    assert engine._cross_chapter_prose(sentence + specific, dict(prior=[], chapters=(7,10), current=10)) == specific


def test_numeric_only_repair_retains_independently_cited_valid_sentence_verbatim():
    good, bad = 'E-11111111111111111111', 'E-22222222222222222222'
    valid = f'办公产品通过了12项独立验收 [{good}]。'
    unsupported = f'另一产品完成98项现场测试 [{bad}]。'
    refs = {good: {'quote':'办公产品通过了12项独立验收。'}, bad: {'quote':'另一产品完成了5项现场测试。'}}
    issues = [(unsupported, '数字或单位超出引文')]
    assert engine._drop_isolated_numeric_claim(valid + ' ' + unsupported, issues, refs) == valid
    assert engine._drop_isolated_numeric_claim(valid + ' ' + unsupported, [(unsupported, '主体错误')], refs) is None
    assert engine._drop_isolated_numeric_claim('另有一段无引用。' + unsupported, issues, refs) is None
