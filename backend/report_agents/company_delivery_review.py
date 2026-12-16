"""Reuse exact final-review blocks and pass only changed text to the reviewer."""
import hashlib
import json
import re
from collections import Counter, defaultdict, deque
from difflib import SequenceMatcher
from itertools import combinations
from types import SimpleNamespace

from company_chapters import chapter
from company_flow_state import CompanyFlowLimit, PROMPT_CHAR_LIMIT, fingerprint

from .company_editorial import (
    VERSION, document_review, editorial_policy_fingerprint, narrative_sections, parse_json_response, record_payload,
    review_jobs,
)
from .company_evidence import document_pages, source_body
from .company_editorial_context import (
    _READER_CITATIONS, _READER_PAGE, _reader_fragments, cited_reader_rows,
    reader_original_excerpts as primary_original_excerpts, reader_original_index,
)
from .company_governance import cited_evidence_ids, get, refs
from .company_source_review import evidence_id


_CROSS_CHAPTER_RULE=(
    '\n补充跨章核对：下面是其他章节的只读原句，按同一主体、指标、口径、期间及单位判断重复或矛盾。'
    '正常复述重点、不同期间与不同口径均有可能合理。只定位本次sections里的实质问题，'
    '利润总额、净利润和归母净利润分别核对。收入增速或毛利率同向变化不能单独证明原因。'
    '保留原句独有的事实、限定和引用。跨章对照：\n')
_SAME_CHAPTER_FIGURE_RULE=(
    '\n补充章内数据对照：下面的其他原句只供对照，不能作为待改段落。核对数字对应的主体、时点、指标和出处。'
    '同一组数据如在多个小节重复展开，只在最适合回答该问题的小节详述，其他小节保留各自独有的事实和限制。'
    '期末人数的净变化不能当成离职人数。章内数据对照：\n')
_MEASURED_VALUE=re.compile(r'(?<![\d,，.])([0-9][0-9,，]*(?:\.\d+)?)\s*'
                           r'(万亿元|亿元|万元|万人|小时|人次|人|元|次|%|％)(?!民币)')
_MEASURED_YEAR=re.compile(r'(?<!\d)(?:19|20)\d{2}(?=\s*年)')
_PAGE_COUNT=re.compile(r'(?<![\d.,，])((?:\d{1,3}(?:[,，]\d{3})+|\d+))\s*(?:[余多+＋]\s*)?'
                       r'(人次|人|位|场|次|分钟|小时)(?!民币)')
_SHORT_PAGE_ITEM=re.compile(r'(?<![\u3400-\u9fff])[\u3400-\u9fff]{4,7}(?![\u3400-\u9fff])')


def _reader_original_copy(copies, bound_ids):
    """Keep a provenance-bound or unambiguous admitted copy, independent of input order."""
    if len(copies) == 1:
        return copies[0]
    candidates = []
    for source in copies:
        meta = get(source, 'source_metadata', {}) or {}
        raw, origin = source_body(source)
        if (origin == 'discovery_summary' or meta.get('identity_status') in {'ambiguous', 'rejected'}
                or meta.get('entity_validation') in {'ambiguous', 'rejected', 'related_entity_context'}):
            continue
        candidates.append((source, meta, raw))
    bound = [record for record in candidates if str(get(record[0], 'id')) in bound_ids]
    admitted = [record for record in candidates if record[1].get('identity_status') == 'accepted']
    possible = bound or admitted or candidates
    if len(possible) == 1:
        return possible[0][0]
    signatures = {
        (hashlib.sha256(raw.encode()).hexdigest(), str(meta.get('tool') or ''),
         tuple((p['page'], p['text'], bool(p.get('native_text_issue'))) for p in document_pages(source)))
        for source, meta, raw in possible
    }
    if len(signatures) == 1:
        return min((source for source, _, _ in possible), key=lambda source: str(get(source, 'id')))
    return None


def review_original_index(sources, evidence_sources, source_index=''):
    """Resolve repeated evidence IDs once before the final review assembles excerpts."""
    lookup = reader_original_index(sources, evidence_sources, source_index)
    copies = defaultdict(list)
    for source in sources:
        copies[evidence_id(source)].append(source)
    for eid, records in copies.items():
        if len(records) < 2:
            continue
        original = _reader_original_copy(records, evidence_sources.get(eid, ()))
        if original is None:
            lookup.pop(eid, None)
        else:
            lookup[eid] = original
    return lookup


def _market_specialist_job(project, sections):
    from .company_reputation import assessment_market_scope

    chapter_text = sections.get(12, '')
    fragment = re.search(r'(?m)^### 竞争位置的证据边界\n\n(?P<block>[^\n]+)', chapter_text)
    if not fragment:
        return None
    sources = getattr(project, 'sources', []) or []
    source_index = sections.get(13, '')
    indexed = set(re.findall(r'(?m)^\|\s*(E-[0-9A-F]{12})\s*\|', source_index))
    cited = set(cited_evidence_ids(fragment['block']))
    if not cited or not cited <= indexed:
        return None
    target = str(project.target_name)
    intake = getattr(project, 'company_research_intake', {}) or {}
    market = assessment_market_scope(target, sources, cited, intake.get('as_of_date',''), indexed_ids=indexed)
    if not market or market['text'] != fragment['block']:
        return None
    originals = review_original_index(sources, {}, source_index)
    excerpts = []
    for location in market['locations']:
        sid, number = location['evidence_id'], location['page']
        source = originals.get(sid)
        if source is None:
            return None
        pages = [p['text'] for p in document_pages(source)
                 if p['page'] == number and not p.get('native_text_issue')]
        if len(pages) != 1:
            return None
        excerpts.append({'evidence_id':sid,'page':number,'quote':pages[0],
                         'source_url':get(source,'url'),'source_title':get(source,'title')})
    view = SimpleNamespace(target_name=target, company_research_intake=intake, company_cited_reader_review=True,
                           company_reader_original_pages=excerpts, company_information_usage_package={'records':[]})
    body = {12:chapter_text.splitlines()[0]+'\n\n'+fragment[0]}
    editorial = {'findings':[],'conflicts':[],'input_sha256':fingerprint([12,[]])}
    requests = document_review(view,body,editorial,None,plan_only=True)
    if len(requests) != 1:
        return None
    (role,prompt), = requests
    role += '｜'+chapter(12)['agent_id']
    try:
        prompt = bounded_reader_review_prompt(prompt)
    except CompanyFlowLimit as exc:
        if str(exc) != 'company_flow_prompt_chars_limit':
            raise
        return None
    key = fingerprint(['assessment-market-specialist-v1',role,prompt])
    return view, body, editorial, role, prompt, key


def _matching_market_specialist(receipts, key):
    for row in receipts:
        if (row.get('kind') != 'assessment_market_specialist' or row.get('chapters') != [12]
                or row.get('input_sha256') != key or row.get('response') != {'status':'pass','issues':[]}):
            continue
        checks = row.get('checks')
        if not isinstance(checks,list) or len(checks) != 1 or not isinstance(checks[0],dict):
            continue
        response = checks[0].get('response')
        if (checks[0].get('input_sha256') and isinstance(response,dict)
                and response.get('status') == 'pass' and response.get('issues') == []):
            return row
    return None


def current_market_specialist_review(project, sections, receipts):
    """Validate a separate market vote against the current native pages and review input."""
    if not any(r.get('kind') == 'assessment_market_specialist' for r in receipts):
        return False
    job = _market_specialist_job(project,sections)
    return bool(job and _matching_market_specialist(receipts,job[-1]))


def _reuse_market_specialist_review(project, sections, journal, prior):
    """Carry forward an exact prior reply through the normal independent review parser."""
    job = _market_specialist_job(project,sections)
    if not job:
        return None
    view, body, editorial, role, prompt, key = job
    previous = _matching_market_specialist(prior,key)
    if previous:
        return {**previous,'reused':True}
    lookup = getattr(journal,'model_response',None)
    saved = lookup(role,prompt,count_hit=False) if callable(lookup) else None
    if not saved or not saved.get('answer'):
        return None
    try:
        response = parse_json_response(saved['answer'])
    except (TypeError,ValueError):
        return None
    if response.get('status') != 'pass' or response.get('issues') != []:
        return None

    def answer(request_role, request, trace):
        if request_role+'｜'+chapter(12)['agent_id'] != role or bounded_reader_review_prompt(request) != prompt:
            raise ValueError('unbound_market_specialist_review')
        return saved['answer']

    verified = document_review(view,body,editorial,answer)
    if verified['status'] != 'passed' or verified['issues'] or len(verified['receipts']) != 1:
        return None
    return {'kind':'assessment_market_specialist','chapters':[12],'input_sha256':key,
            'checks':verified['receipts'],'replayed_from_checkpoint':True,
            'response':{'status':'pass','issues':[]}}


def reader_original_excerpts(text, originals, pages_cache, *, already_bound=(), target='', max_excerpts=12):
    """Fill missing explicitly cited pages without replacing existing review evidence."""
    def counts(value):
        return {f'{number.replace(",", "").replace("，", "")}{unit.replace("位", "人")}'
                for number,unit in _PAGE_COUNT.findall(value)}

    excluded={eid.upper() for eid in already_bound}
    found=primary_original_excerpts(text,originals,pages_cache,already_bound=excluded,
                                    target=target,max_excerpts=max_excerpts)
    located={(item['evidence_id'],item['page']) for item in found}
    for fragment in _reader_fragments(text):
        pages={int(number) for group in _READER_PAGE.findall(fragment) for number in re.findall(r'\d+',group)}
        if not pages or len(found)>=max_excerpts:
            continue
        claim=_READER_CITATIONS.sub('',_READER_PAGE.sub('',fragment))
        items=set(_SHORT_PAGE_ITEM.findall(claim))
        wanted=counts(claim)
        if not wanted and len(items)<2:
            continue
        for eid in dict.fromkeys(eid.upper() for eid in cited_evidence_ids(fragment)):
            if eid in excluded:
                continue
            for page in pages_cache.get(eid,[]):
                number=page['page']
                if number not in pages or (eid,number) in located or len(found)>=max_excerpts:
                    continue
                best=None
                for _,quote,compact,*_ in page.get('review_windows',[]):
                    overlap=sum(item in compact for item in items)
                    exact=len(wanted & counts(quote))
                    if exact or overlap>=2:
                        score=exact*3+overlap
                        if best is None or score>best[0]:
                            best=(score,quote)
                if best is not None:
                    source=originals[eid]
                    found.append({'evidence_id':eid,'source_url':get(source,'url'),'source_title':get(source,'title'),
                                  'page':number,'quote':best[1]})
                    located.add((eid,number))
    return found


def prose_sentences(text, minimum=42):
    return [sentence.strip() for block in re.split(r'\n\s*\n',text)
            if not block.lstrip().startswith(('#','|','>','!','<','[','据原文披露','\x60'))
            for sentence in re.split(r'(?<=[。！？])|\n',block)
            if minimum<=len(sentence.strip())<=240]


def repeated_prose_context(fragment, chapter_text):
    """Find literal overlaps worth checking alongside a pending review batch."""
    active=prose_sentences(fragment)
    if not active:return []
    other_counts=Counter(prose_sentences(chapter_text))-Counter(active)
    others=list(other_counts)
    width=28
    lookup=defaultdict(set)
    for index,line in enumerate(others):
        for start in range(len(line)-width+1):
            lookup[line[start:start+width]].add(index)
    candidates=[]
    for line in active:
        hits=defaultdict(int)
        for start in range(len(line)-width+1):
            for index in lookup.get(line[start:start+width],()):
                hits[index]+=1
        for index in sorted(hits,key=lambda i:(-hits[i],i))[:3]:
            peer=others[index]
            match=SequenceMatcher(None,line,peer,autojunk=False).find_longest_match()
            if match.size>=36 and match.size>=min(len(line),len(peer))*.5:
                candidates.append((match.size,line,peer))
    return [{'quote_in_review':line,'other_literal_quote':peer}
            for _,line,peer in sorted(candidates,reverse=True)[:2]]


def repeated_figure_context(blocks):
    """Find paraphrased repeats of a pair of measurements across prose blocks."""
    seen=defaultdict(list)
    contexts={}
    for block in blocks:
        matches=[]
        for line in prose_sentences(block,minimum=20):
            years=tuple(sorted(set(_MEASURED_YEAR.findall(line))))
            values=tuple((n.replace(',','').replace('，',''),unit.replace('％','%'))
                         for n,unit in _MEASURED_VALUE.findall(line))
            if not years or len(set(values))<2:
                continue
            signature=(years, values)
            # Use only nearby wording so a long shared source preamble alone
            # cannot link two different metrics. Dates and figures may coincide.
            marker=_MEASURED_VALUE.search(line)
            phrase=line[max(0,marker.start()-16):marker.end()+30]
            phrase=_MEASURED_VALUE.sub('',phrase)
            for prior_block, prior_line, prior_phrase in seen[signature]:
                if prior_block==block:
                    continue
                overlap=SequenceMatcher(None,phrase,prior_phrase,autojunk=False).find_longest_match()
                if len(re.findall(r'[\u4e00-\u9fff]', phrase[overlap.a:overlap.a+overlap.size]))>=4:
                    matches.append({'quote_in_review':line,'other_literal_quote':prior_line})
                    break
            seen[signature].append((block,line,phrase))
        if matches:
            contexts[block]=matches[:2]
    return contexts


def table_prose_comparisons(sections):
    """Locate prose that repeats a dated, cited pair of table measurements."""
    def keys(line, evidence):
        values=sorted({(n.replace(',','').replace('，',''),unit.replace('％','%'))
                       for n,unit in _MEASURED_VALUE.findall(line)})
        return [(ref,year,pair) for ref in sorted(evidence) for year in sorted(set(_MEASURED_YEAR.findall(line)))
                for pair in combinations(values,2)]

    table_index=defaultdict(list)
    separator=re.compile(r'\|(?:\s*:?-{2,}:?\s*\|)+\s*')
    for number,text in sections.items():
        if not 2<=int(number)<=12:
            continue
        header=previous=''
        for line in text.splitlines():
            if not line.startswith('|'):
                header=previous=''
                continue
            if separator.fullmatch(line):
                header=previous
            previous=line
            if not header or len(header)+len(line)>480:
                continue
            for key in keys(line,cited_evidence_ids(line)):
                table_index[key].append((int(number),line,header))

    comparisons=defaultdict(dict)
    for number,text in sections.items():
        if not 2<=int(number)<=12:
            continue
        blocks=re.split(r'\n\s*\n',text)
        for index,block in enumerate(blocks):
            evidence=cited_evidence_ids(block)
            if index+1<len(blocks) and re.fullmatch(r'(?:\s*\[[EI]-[0-9A-Fa-f]+\])+\s*',blocks[index+1]):
                evidence+=cited_evidence_ids(blocks[index+1])
            for line in prose_sentences(block,minimum=20):
                peers=Counter(peer for key in keys(line,evidence) for peer in table_index.get(key,())
                              if peer[0]!=int(number))
                if peers:
                    (owner,row,header),_=peers.most_common(1)[0]
                    comparisons[number][line]={'quote_in_review':line,'other_chapter':owner,'other_literal_quote':row,
                                               'other_table_header':header}
    return comparisons


def chapter_comparisons(sections):
    """Link repeated prose to earlier chapters and competing figures in either direction."""
    number_pattern=re.compile(r'\d[\d,.，]*(?:[%％])?')
    citation_pattern=re.compile(r'\[(?:[EI]-[0-9A-Fa-f]{12,16}|\d{1,3})\]')
    source_lead=re.compile(
        r'^(?:(?:[-*]|\d+[.、])\s*)?(?:根据|依据|据)'
        r'(?:《[^》]+》(?:披露|显示|规定|所载)?|[^。；：，\n]{4,85}?'
        r'(?:报告|募集说明书|招股说明书|公告|章程)(?:披露|显示|规定|所载))'
        r'(?:[，,：:]|的)\s*')
    dependent_subject=re.compile(r'^(?:该|此|上述|前述|这项|本项)(?:议案|事项|方案|交易|项目|指标|比例|金额|数据)')

    def normalize(line):
        return source_lead.sub('',citation_pattern.sub('',line))
    anchors=defaultdict(set)
    figures=defaultdict(list)
    table_hints=table_prose_comparisons(sections)
    comparisons={}
    chapter_lines={}
    for number,text in sorted(sections.items(),key=lambda item:int(item[0])):
        if not 2<=int(number)<=12:
            continue
        chapter_lines[number]={line:clean for line in prose_sentences(text,minimum=20)
                               if not dependent_subject.match(clean:=normalize(line).strip())}
        for line,clean in chapter_lines[number].items():
            numbers=number_pattern.findall(clean)
            if numbers:
                figures[number_pattern.sub('#',clean)].append((number,line,numbers))
    width=28
    for chapter_number,normalized in chapter_lines.items():
        chapter_hints=dict(table_hints.get(chapter_number,{}))
        for line,clean in normalized.items():
            varied=number_pattern.sub('#',clean)
            numbers=number_pattern.findall(clean)
            competing=[(owner,other) for owner,other,values in figures[varied]
                       if owner!=chapter_number and numbers!=values] if numbers and len(varied)>=18 else []
            if competing:
                earlier=[peer for peer in competing if int(peer[0])<int(chapter_number)]
                owner,other=max(earlier or competing,key=lambda peer:(int(peer[0]),peer[1]))
                chapter_hints[line]={'quote_in_review':line,'other_chapter':int(owner),'other_literal_quote':other}
                continue
            if line in chapter_hints:
                continue
            peers=[]
            hits=Counter(peer for start in range(len(clean)-width+1)
                         for peer in anchors.get(clean[start:start+width],()))
            for (owner,other),_ in sorted(hits.items(),key=lambda pair:(-pair[1],pair[0]))[:3]:
                other_clean=normalize(other)
                match=SequenceMatcher(None,clean,other_clean,autojunk=False).find_longest_match()
                if match.size>=36 and match.size>=min(len(clean),len(other_clean))*.6:
                    peers.append((match.size,owner,other))
            if peers:
                _,owner,other=max(peers)
                chapter_hints[line]={'quote_in_review':line,'other_chapter':int(owner),'other_literal_quote':other}
        for line,clean in normalized.items():
            for start in range(len(clean)-width+1):
                anchors[clean[start:start+width]].add((chapter_number,line))
        comparisons[chapter_number]=chapter_hints
    return comparisons


def bounded_reader_review_prompt(prompt):
    if len(prompt)+256<=PROMPT_CHAR_LIMIT:
        return prompt
    marker='范围及正文：\n'
    intro, found, raw=prompt.partition(marker)
    if found:
        from .company_research_completeness import _native_quote

        packet,end=json.JSONDecoder().raw_decode(raw)
        for source in packet.get('evidence_context',{}).get('sources',[]):
            for row in source.get('native_excerpts',[]):
                row.pop('reading_receipt',None)
                selected=row.get('selected_text') or ''
                original=row.get('native_context') or ''
                at=original.find(selected) if selected else -1
                if at==-1 and selected and original and (anchor:=_native_quote(original,selected)):
                    selected=anchor['quote']
                    at=anchor['quote_start']
                if original==selected:
                    row.pop('native_context',None)
                elif at>=0 and original.find(selected,at+1)<0 and len(original)>len(selected)+520:
                    start=max(0,at-180)
                    head=original[:160]+'\n[…]\n' if start>=320 else original[:start]
                    row['native_context']=head+original[start:at+len(selected)+180]
                    row['native_context_is_excerpt']=True
        sections=packet.get('sections',{})
        for paragraph in packet.get('paragraphs',[]):
            body=sections.get(str(paragraph['chapter']),'')
            text=paragraph.get('text','')
            at=body.find(text) if text else -1
            if at>=0 and body.find(text,at+1)<0:
                paragraph['section_span']=[at,at+len(text)]
                paragraph.pop('text')
        intro+=('若paragraphs的段落提供section_span，则其原文是对应sections章节内按Unicode字符从0计数的区间，'
                '右端不含。使用其finding_id定位，quote仍须复制正文原句。'
                'native_context_is_excerpt表示原文上下文仅为片段，省略号表示有未呈现内容。')
        prompt=intro+marker+json.dumps(packet,ensure_ascii=False,separators=(',',':'))+raw[end:]
    if len(prompt)+256>PROMPT_CHAR_LIMIT:
        limit=CompanyFlowLimit('company_flow_prompt_chars_limit')
        limit.prompt_chars=len(prompt)
        raise limit
    return prompt


def share_duplicate_reader_context(prompt):
    """Send exact repeated native context once, without narrowing its scope."""
    marker='范围及正文：\n'
    intro,found,raw=prompt.partition(marker)
    if not found:
        return prompt
    packet,end=json.JSONDecoder().raw_decode(raw)
    shared=False
    for source in packet.get('evidence_context',{}).get('sources',[]):
        rows=source.get('native_excerpts',[])
        for row in rows:
            if row.get('selected_text') and row.get('native_context')==row['selected_text']:
                row.pop('native_context')
                row['native_context_is_selected_text']=True
                shared=True
        duplicates=Counter(row.get('native_context','') for row in rows)
        repeated={text:count for text,count in duplicates.items() if text and count>1}
        if not repeated:
            continue
        source['shared_native_contexts']=list(repeated)
        indexes={text:index for index,text in enumerate(repeated)}
        for row in rows:
            text=row.get('native_context')
            if text in indexes:
                row['shared_native_context_index']=indexes[row.pop('native_context')]
        shared=True
    if not shared:
        return prompt
    intro+=('如原文摘录包含shared_native_context_index，从该条来源的shared_native_contexts'
            '按从0开始的序号读取完整native_context。native_context_is_selected_text表示原文上下文与'
            'selected_text完全相同。摘录原句、定位及表头照常核对。')
    compressed=intro+marker+json.dumps(packet,ensure_ascii=False,separators=(',',':'))+raw[end:]
    return compressed if len(compressed)<len(prompt) else prompt


def review_evidence_preserved(previous_jobs, merged_job):
    """Merge only if the visible evidence, issue locations and peer checks all survive."""
    marker='范围及正文：\n'

    def packet(job):
        (_,wire),=job[5].values()
        raw=wire.split(marker,1)[1]
        text,end=json.JSONDecoder().raw_decode(raw)
        extra=raw[end:].partition('对照资料：\n')[2]
        return text,json.loads(extra) if extra else []

    merged,merged_repetitions=packet(merged_job)
    context=merged['evidence_context']
    for job in previous_jobs:
        old,old_repetitions=packet(job)
        if any(hint not in merged_repetitions for hint in old_repetitions):
            return False
        # Tables or long source packets whose context was narrowed keep their individual jobs.
        if any(item not in merged.get(field,[]) for field in (
                'paragraphs','source_identities','advisory_legal_phrases_not_verdicts','conflicts') for item in old.get(field,[])):
            return False
        for page in old['evidence_context'].get('cited_original_pages',[]):
            if page not in context.get('cited_original_pages',[]):
                return False
        for source in old['evidence_context'].get('sources',[]):
            if source not in context.get('sources',[]):
                return False
        if any(hint not in merged_job[3] for hint in job[3]) or any(hint not in merged_job[4] for hint in job[4]):
            return False
    return True


def conflicts_by_review_block(bound_ids, conflicts):
    """Bind a source disagreement to its visible claims, or keep it chapter-wide."""
    local = {block:[] for block in bound_ids}
    if not conflicts:
        return local
    normalized = {block:re.sub(r'\s+','',block) for block in bound_ids}
    citations = {block:{eid.upper() for eid in cited_evidence_ids(block)} for block in bound_ids}
    for conflict in conflicts:
        ids = {str(value).upper() for value in conflict.get('information_ids') or []}
        label = [re.sub(r'\s+','',str(conflict.get(key) or '')) for key in ('entity','field','period')]
        year = re.fullmatch(r'(20\d{2}年)(?:年度|度)?',label[2])
        witnesses = [(re.sub(r'\s+','',str(v['value'])),
                      {str(eid).upper() for eid in v.get('evidence_ids') or []})
                     for v in conflict.get('values',[]) if v.get('value') is not None]
        located = []
        for block, visible_ids in bound_ids.items():
            if ids & visible_ids:
                located.append(block)
                continue
            # The rendered disagreement may name the exact subject, metric and
            # period while its source table links directly to original filings.
            text = normalized[block]
            if all(label) and all(value in text for value in label):
                located.append(block)
                continue
            # Rewritten prose can keep the original E-ID and disputed value
            # without carrying its internal fact ID or repeating the issuer.
            if (label[1] and label[2] and label[1] in text and (year[1] if year else label[2]) in text
                    and any(value and value in text and source_ids & citations[block] for value,source_ids in witnesses)):
                located.append(block)
        for block in located or bound_ids:
            local[block].append(conflict)
    return local


def review_delivery_delta(project, sections, editorial, invoke, *, previous=None, receipt_callback=None,
                          chapter_numbers=None, plan_only=False):
    substantive = narrative_sections(sections)
    policy = editorial_policy_fingerprint()
    chapter_policy = editorial_policy_fingerprint(include_summary=False)
    intake = getattr(project, 'company_research_intake', {}) or {}
    target = str(project.target_name)
    source_hashes = {str(s.id): hashlib.sha256(source_body(s)[0].encode()).hexdigest()
                     for s in getattr(project, 'sources', [])}
    rows = {r['information_id']: r for r in
            (getattr(project, 'company_information_usage_package', {}) or {}).get('records', [])}
    evidence_sources=defaultdict(set)
    for row in rows.values():
        for proof in row.get('provenance', []):
            if proof.get('evidence_id'):evidence_sources[proof['evidence_id'].upper()].add(str(proof.get('source_id')))
    index=sections.get(13,'')
    originals=review_original_index(getattr(project,'sources',[]),evidence_sources,index)
    indexed_ids=set(re.findall(r'(?m)^\|\s*(E-[0-9A-F]{12})\s*\|',index))
    pages_cache={}
    findings = defaultdict(list)
    for finding in editorial.get('findings', []):
        findings[str(finding['chapter'])].append(finding)
    accepted = {f['finding_id']: f for batch in editorial.get('batches', [])
                if batch.get('accepted') and batch.get('review_mode')=='company-core-semantic-v1'
                for f in batch.get('findings', [])
                if any(p.get('paragraph_id')==f['finding_id'] and p.get('status') in {'pass','advice'}
                       for p in batch.get('semantic_review', {}).get('paragraphs', []))}
    prior = (previous or {}).get('receipts', [])
    hits = {key: r for r in prior for key in r.get('verified_blocks', [])}
    passed_checks = {check['wire_request_sha256']: check for receipt in prior
                     if receipt.get('kind') == 'delivery_delta'
                     for check in receipt.get('checks', [])
                     if check.get('wire_request_sha256') and not check.get('error')
                     and not check.get('pending_locators')
                     and check.get('response', {}).get('status') == 'pass'
                     and check['response'].get('issues') == []}
    receipts, issues = [], []
    requests = []
    pending_chapters = []
    used = {}

    def reuse_verified(match_key, current_key):
        receipt=hits[match_key]
        if receipt['input_sha256'] not in used:
            reused={**receipt,'verified_blocks':list(receipt['verified_blocks']),
                    'reused':True,'response':{'status':'pass','issues':[]}}
            used[receipt['input_sha256']]=reused
            receipts.append(reused)
        verified=used[receipt['input_sha256']]['verified_blocks']
        if current_key not in verified:
            verified.append(current_key)

    journal=getattr(project,'_company_flow_journal',None)
    lookup_model_request=getattr(journal,'has_model_request',None)
    preflight=getattr(journal,'preflight_model_calls',None)
    response_scope=getattr(journal,'response_scope',None)
    cross_chapter=chapter_comparisons(substantive)

    def bindings(number, text):
        matched = [f for f in findings[number] if f['text'] in text]
        ids = {i for f in matched for i in f['information_ids']}
        for fragment in re.split(r'\n\s*\n',text):
            if not any(fragment.strip() in (f['text'],f['text']+refs(f)) for f in matched):
                ids.update(row['information_id'] for row in cited_reader_rows(fragment,number,rows.values()))
        return matched, [rows[i] for i in sorted(ids) if i in rows]

    def original_context(block, evidence, *, summary=False):
        bound={eid.upper() for row in evidence for eid in row.get('evidence_ids',[])}
        return reader_original_excerpts(block,originals,pages_cache,already_bound=bound,target=target,
                                        max_excerpts=16 if summary else 12)

    for number, text in substantive.items():
        if chapter_numbers is not None and int(number) not in chapter_numbers:
            continue
        conflicts = [c for c in editorial.get('conflicts', []) if str(c.get('chapter')) == number]
        summary = getattr(project, 'company_summary_package', {}) if number == '1' else {}
        section_policy=policy if number=='1' else chapter_policy
        pending, keys, inherited, page_proofs = [], defaultdict(deque), [], {}
        native_competition=[]
        compatible_keys={}
        chapter_hints=cross_chapter.get(number,{})
        # Assign receipt keys to the rows actually dispatched. Oversized tables
        # are split before hashing so resuming can reuse each verified piece.
        blocks = [text] if number == '1' else [
            part[number].strip() for block in re.split(r'\n\s*\n',text)
            for part in review_jobs({number:block},max_chars=6000)
        ]
        block_bindings={block:bindings(number,block) for block in blocks if block.strip()}
        bound_ids={block:({str(row['information_id']).upper() for row in evidence}
                         | {str(i).upper() for finding in matched for i in finding['information_ids']}
                         | set(re.findall(r'\bI-[0-9A-F]{16}\b',block.upper())))
                   for block,(matched,evidence) in block_bindings.items()}
        block_conflicts=conflicts_by_review_block(bound_ids,conflicts)
        figure_hints=repeated_figure_context(blocks) if number not in {'1','13','14'} else {}
        heading=''
        for block in filter(str.strip, blocks):
            if block.startswith('#'):heading=block.splitlines()[0]
            matched, evidence = block_bindings[block]
            relevant_conflicts=block_conflicts[block]
            native_ids = {str(p.get('source_id')) for r in evidence for p in r.get('provenance', [])}
            native_ids.update(sid for eid in cited_evidence_ids(block) for sid in evidence_sources[eid.upper()])
            basis=[number,block,heading,[record_payload(r) for r in evidence]]
            context=[summary,
                   {sid:source_hashes.get(sid) for sid in sorted(native_ids)}]
            page_proofs[block]=original_context(block,evidence,summary=number=='1')
            peer_context=[chapter_hints[line] for line in prose_sentences(block,minimum=20) if line in chapter_hints]
            figure_context=figure_hints.get(block)

            def block_key(signature, applied_conflicts):
                value=fingerprint(['delivery-block-v1',target,intake,signature,*basis,applied_conflicts,*context])
                if page_proofs[block]:
                    value=fingerprint([value,'reader-original-page-excerpts-v1',page_proofs[block]])
                if peer_context:
                    value=fingerprint([value,_CROSS_CHAPTER_RULE,peer_context])
                if figure_context:
                    value=fingerprint([value,_SAME_CHAPTER_FIGURE_RULE,figure_context])
                return value

            key=block_key(section_policy,relevant_conflicts)
            # An older receipt may cover extra conflicts. Keep it only when
            # its exact earlier input, including those conflicts, still matches.
            compatible_keys[key]=[key]
            if section_policy!=policy:
                compatible_keys[key].append(block_key(policy,relevant_conflicts))
            if relevant_conflicts!=conflicts:
                compatible_keys[key].extend(block_key(signature,conflicts)
                                            for signature in dict.fromkeys((section_policy,policy)))
            same_native=bool(evidence) and all(
                r.get('context',{}).get('original_sha256') and r.get('provenance') and
                all(source_hashes.get(str(p.get('source_id')))==r['context']['original_sha256']
                    for p in r['provenance']) for r in evidence)
            if (number not in {'1','11','12','14'} and not relevant_conflicts and not peer_context and not figure_context and same_native
                    and len(matched)==1 and len(evidence)==len(matched[0]['information_ids'])
                    and accepted.get(matched[0]['finding_id'])==matched[0]
                    and block.strip()==matched[0]['text']+refs(matched[0])):
                inherited.append(key)
                continue
            if (number=='12' and heading=='### 竞争位置的证据边界'
                    and not relevant_conflicts and not peer_context and not figure_context):
                from .company_reputation import verified_assessment_market_block
                if verified_assessment_market_block(block,target,getattr(project,'sources',[]) or [],
                                                    intake.get('as_of_date'),indexed_ids):
                    native_competition.append(key)
                    continue
            match=next((candidate for candidate in compatible_keys[key] if candidate in hits),None)
            if match is None:
                pending.append(block)
                keys[block].append(key)
                continue
            reuse_verified(match,key)
        if inherited:
            receipts.append({'kind':'chapter_review_basis','chapters':[number],'verified_blocks':inherited,
                             'input_sha256':fingerprint(inherited),'response':{'status':'pass','issues':[]}})
        if native_competition:
            receipt={'kind':'assessment_market_originals','chapters':[12],'verified_blocks':native_competition,
                     'input_sha256':fingerprint(native_competition),'response':{'status':'pass','issues':[]}}
            receipts.append(receipt)
            if receipt_callback and not plan_only:
                receipt_callback(receipt)
            qualitative = getattr(project,'company_qualitative_assessment_package',{}) or {}
            if qualitative.get('errors') == ['qualitative_review_rejected']:
                specialist = _reuse_market_specialist_review(project,sections,journal,prior)
                if specialist:
                    receipts.append(specialist)
                    if receipt_callback and not plan_only:
                        receipt_callback(specialist)
        if not pending:
            continue

        bounded_jobs=[]
        group=[]
        original_pages=[]
        visible_chars=0
        for block in pending:
            additions=[proof for proof in page_proofs[block] if proof not in original_pages]
            if group and (visible_chars+len(block)+2>6000 or
                          sum(len(item['quote'])+len(item.get('nearby_table_header',{}).get('quote',''))
                              for item in original_pages+additions)>2400):
                bounded_jobs.append(('\n\n'.join(group),original_pages))
                group,original_pages,visible_chars=[],[],0
                additions=page_proofs[block]
            group.append(block)
            visible_chars+=len(block)+(2 if len(group)>1 else 0)
            original_pages.extend(additions)
        if group:
            bounded_jobs.append(('\n\n'.join(group),original_pages))
        pending_jobs=deque(bounded_jobs)
        chapter_jobs=[]
        def prepare_review(fragment,original_pages,*,preserve_wire=False):
            local_findings, local_rows = bindings(number, fragment)
            view = SimpleNamespace(target_name=target, company_research_intake=intake,
                                   company_summary_package=summary or {},
                                   company_cited_reader_review=True,
                                   company_reader_original_pages=original_pages,
                                   company_information_usage_package={'records': local_rows})
            repetition=repeated_prose_context(fragment,text) if number not in {'1','13','14'} else []
            cross_context=[chapter_hints[line] for line in prose_sentences(fragment,minimum=20)
                           if line in chapter_hints]
            local_figures=[hint for block in re.split(r'\n\s*\n',fragment) for hint in figure_hints.get(block,[])]
            def scoped_request(role, prompt, *, number=number, cross_context=cross_context, local_figures=local_figures,
                               repetition=repetition):
                bound_role=role+'｜'+chapter(int(number))['agent_id']
                if cross_context and role.startswith('公司交付全文审稿'):
                    prompt+=_CROSS_CHAPTER_RULE+json.dumps(cross_context,ensure_ascii=False)
                if local_figures and role.startswith('公司交付全文审稿'):
                    prompt+=_SAME_CHAPTER_FIGURE_RULE+json.dumps(local_figures,ensure_ascii=False)
                prompt=bounded_reader_review_prompt(prompt)
                if (repetition and role.startswith('公司交付全文审稿')
                        and not (lookup_model_request and lookup_model_request(bound_role,prompt))):
                    candidate=(prompt+'\n只读对照原句，字面重叠只是待判线索。须核对主体、期间、数字和出处，保留各句独有的事实、限定和引用。'
                               '若重复实质影响阅读，只定位本次sections内的原句。对照资料：\n'+json.dumps(repetition,ensure_ascii=False))
                    if len(candidate)+256<=PROMPT_CHAR_LIMIT:prompt=candidate
                candidate=share_duplicate_reader_context(prompt)
                if candidate!=prompt and not (lookup_model_request and lookup_model_request(bound_role,prompt)):
                    prompt=candidate
                return bound_role,prompt

            active_conflicts=[conflict for conflict in conflicts if any(
                conflict in block_conflicts.get(block,()) for block in re.split(r'\n\s*\n',fragment))]
            review_editorial={'findings': local_findings, 'conflicts': active_conflicts,
                              'input_sha256': fingerprint([number,[record_payload(r) for r in local_rows]])}
            raw_requests=document_review(view,{int(number):fragment},review_editorial,None,plan_only=True)
            if preserve_wire and (len(raw_requests)!=1 or len(raw_requests[0][1])+256>PROMPT_CHAR_LIMIT):
                return None
            planned={request:scoped_request(*request) for request in raw_requests}
            wire_hashes=[fingerprint([section_policy,role,prompt,response_scope(role) if response_scope else None])
                         for role,prompt in (planned[request] for request in raw_requests)]
            checked=[passed_checks[key] for key in wire_hashes if key in passed_checks]
            previous_checks={'receipts':checked} if checked else None
            if previous_checks:
                pending=document_review(view,{int(number):fragment},review_editorial,None,
                                        previous=previous_checks,plan_only=True)
                planned={request:planned[request] for request in pending}
            return (fragment,view,review_editorial,cross_context,local_figures,planned,scoped_request,
                    wire_hashes,previous_checks)

        while pending_jobs:
            fragment,original_pages=pending_jobs.popleft()
            try:
                job=prepare_review(fragment,original_pages)
            except CompanyFlowLimit as exc:
                parts=fragment.split('\n\n')
                if number=='1' or str(exc)!='company_flow_prompt_chars_limit':
                    raise
                if len(parts)==1:
                    lines=fragment.splitlines()
                    if (len(lines)<4 or not all(line.startswith('|') for line in lines)
                            or not re.fullmatch(r'[| :\-]+',lines[1])):
                        raise
                    header,table_rows=lines[:2],lines[2:]
                    middle=len(table_rows)//2
                    halves=['\n'.join(header+half) for half in (table_rows[:middle],table_rows[middle:])]
                    covered={row['information_id'] for half in halves for row in bindings(number,half)[1]}
                    if not {row['information_id'] for row in bindings(number,fragment)[1]}<=covered:
                        raise
                    origin=keys[fragment].popleft()
                    for half in reversed(halves):
                        key=fingerprint(['bounded-reader-table-v1',origin,half])
                        compatible_keys[key]=[fingerprint(['bounded-reader-table-v1',candidate,half])
                                              for candidate in compatible_keys[origin]]
                        match=next((candidate for candidate in compatible_keys[key] if candidate in hits),None)
                        if match is not None:
                            reuse_verified(match,key)
                            continue
                        keys[half].appendleft(key)
                        block_conflicts[half]=block_conflicts[fragment]
                        # Page excerpts require a new literal anchor in each
                        # group of rows; don't reattach the whole table's ones.
                        page_proofs[half]=original_context(half,bindings(number,half)[1])
                        pending_jobs.appendleft((half,page_proofs[half]))
                    continue
                middle=len(parts)//2
                for half in (parts[middle:],parts[:middle]):
                    proofs=[]
                    for block in half:
                        proofs.extend(proof for proof in page_proofs[block] if proof not in proofs)
                    pending_jobs.appendleft(('\n\n'.join(half),proofs))
                continue
            if chapter_jobs and number!='1':
                prior_job=chapter_jobs[-1]
                old_requests=[*prior_job[5].values(),*job[5].values()]
                joined=prior_job[0]+'\n\n'+fragment
                if (len(joined)<=12000 and len(old_requests)==2 and not prior_job[-1] and not job[-1] and
                        not (lookup_model_request and any(lookup_model_request(*request) for request in old_requests))):
                    old_pages=prior_job[1].company_reader_original_pages
                    merged_pages=old_pages+[proof for proof in original_pages if proof not in old_pages]
                    try:
                        merged=prepare_review(joined,merged_pages,preserve_wire=True)
                    except CompanyFlowLimit:
                        merged=None
                    if merged and review_evidence_preserved([prior_job,job],merged):
                        chapter_jobs[-1]=merged
                        continue
            chapter_jobs.append(job)
        if plan_only:
            requests.extend(request for job in chapter_jobs for request in job[5].values())
            continue
        pending_chapters.append((number, keys, deque(chapter_jobs)))

    def review_job(number, keys, job, cached_answers=None):
        (fragment,view,review_editorial,cross_context,local_figures,planned,scope_request,
         wire_hashes,previous_checks)=job
        if preflight and planned and cached_answers is None:
            preflight(number,list(planned.values()))

        def scoped_invoke(role,prompt,trace=None):
            request=planned.get((role,prompt))
            if cached_answers is not None:
                if request not in cached_answers:
                    raise RuntimeError('unavailable_cached_company_delivery_review')
                return cached_answers[request]
            if request is None:
                repair_suffix='格式定位修复'
                if not role.endswith(repair_suffix) or role.removesuffix(repair_suffix) not in {key[0] for key in planned}:
                    raise ValueError('unplanned_company_delivery_review_request')
                request=scope_request(role,prompt)
                if preflight:
                    preflight(number,[request])
            return invoke(*request,trace)

        # Literal evidence excerpts already bound by chapter review are
        # sufficient for this reader check; don't attach full originals.
        result = document_review(view,{int(number):fragment},review_editorial,scoped_invoke,
                                 previous=previous_checks)
        found = result['issues']
        for issue in found:
            quote=issue.get('quote')
            if isinstance(quote,str) and quote:
                peer=[hint for hint in cross_context
                      if quote in hint['quote_in_review'] or hint['quote_in_review'] in quote]
                if peer:
                    issue['cross_chapter_comparisons']=peer
                local_peer=[hint for hint in local_figures
                            if quote in hint['quote_in_review'] or hint['quote_in_review'] in quote]
                if local_peer:
                    issue['same_chapter_comparisons']=local_peer
        issues.extend(found)
        unresolved = any(i.get('unresolved_locator') or not i.get('quote') for i in found)
        affected = {i['quote'] for i in found if isinstance(i.get('quote'), str) and i['quote']}
        bad_ids = {fid for i in found for fid in i.get('finding_ids', [])}
        affected.update(f['text'] for f in review_editorial['findings'] if f['finding_id'] in bad_ids)
        candidates=[fragment] if number=='1' else re.split(r'\n\s*\n',fragment)
        scheduled=[(block,keys[block].popleft()) for block in candidates if keys[block]]
        verified = [] if unresolved or (number == '1' and found) else [
            key for block,key in scheduled if not any(t in block for t in affected)]
        checks = [{**check, 'wire_request_sha256': wire_hash}
                  for check,wire_hash in zip(result['receipts'],wire_hashes,strict=True)]
        receipt = {'kind': 'delivery_delta', 'chapters': [number], 'verified_blocks': verified,
                   'input_sha256': fingerprint([result['input_sha256'],_CROSS_CHAPTER_RULE,cross_context])
                       if cross_context else result['input_sha256'], 'checks': checks,
                   'response': {'status': 'fail' if found else 'pass', 'issues': found}}
        if local_figures:
            receipt['input_sha256']=fingerprint([receipt['input_sha256'],_SAME_CHAPTER_FIGURE_RULE,local_figures])
        if cached_answers is not None:
            receipt['replayed_from_checkpoint']=True
        receipts.append(receipt)
        if receipt_callback:receipt_callback(receipt)

    cached_response=getattr(journal,'model_response',None)
    if receipt_callback and cached_response:
        # Validate and checkpoint the already settled work before a later chapter
        # can halt the paid phase. Keep jobs in chapter order for repeated blocks.
        for number,keys,chapter_jobs in pending_chapters:
            while chapter_jobs:
                job=chapter_jobs[0]
                cached_answers={}
                for request in job[5].values():
                    cached=cached_response(*request,count_hit=False)
                    if not cached:
                        break
                    try:
                        answer=parse_json_response(cached['answer'])
                    except (KeyError,TypeError,ValueError):
                        break
                    if answer.get('status')!='pass' or answer.get('issues')!=[]:
                        break
                    cached_answers[request]=cached['answer']
                else:
                    review_job(number,keys,chapter_jobs.popleft(),cached_answers)
                    continue
                break

    # Preflight all remaining chapters before dispatching any paid work.
    if preflight:
        for number,_,chapter_jobs in pending_chapters:
            for_chapter=[request for job in chapter_jobs for request in job[5].values()]
            if len(chapter_jobs)>1 and for_chapter:
                preflight(number,for_chapter,settle_between_requests=True)
            elif for_chapter:
                preflight(number,for_chapter)
    for number,keys,chapter_jobs in pending_chapters:
        for job in chapter_jobs:
            review_job(number,keys,job)
    reviewed = {n:text for n,text in substantive.items() if chapter_numbers is None or int(n) in chapter_numbers}
    if plan_only:
        return {'status':'planned','requests':requests,'receipts':receipts,
                'reviewed_chapters':sorted(map(int,reviewed)), 'section_sha256':fingerprint(reviewed),
                'input_sha256':fingerprint([policy,target,reviewed])}
    status = 'passed' if receipts and not issues else 'failed'
    return {'version': VERSION, 'input_sha256': fingerprint([policy, target, reviewed]),
            'section_sha256': fingerprint(reviewed),
            'status': status if chapter_numbers is None else 'scoped_'+status,
            **({'reviewed_chapters':sorted(map(int,reviewed))} if chapter_numbers is not None else {}),
            'issues': issues, 'receipts': receipts}
