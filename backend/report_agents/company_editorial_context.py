"""Identical native evidence scope for the producer and independent reviewer."""
import hashlib
import re
from .company_evidence import document_pages, source_body
from .company_governance import EID, cited_evidence_ids, compact, get


def cited_reader_rows(text, chapter, rows):
    """Locate bounded review candidates for amended prose from its explicit citations."""
    aliases = set(re.findall(r'\bI-[0-9A-F]{16}\b',text.upper()))
    cited = {eid.upper() for eid in cited_evidence_ids(text)}
    if not aliases and not cited:
        return []
    normalized = compact(text)
    found = []
    for row in rows:
        if not row.get('provenance'):
            continue
        sid = row['information_id']
        if sid.upper() in aliases:
            found.append((0,sid,row))
            continue
        if (str((row.get('decision') or {}).get('chapter'))!=str(chapter)
                or not cited.intersection(id_.upper() for id_ in row.get('evidence_ids',[]))):
            continue
        original = compact(row.get('text',''))
        if len(original)>1500 or len((row.get('context') or {}).get('context_quote') or '')>1200:
            continue
        # An article can support many claims. Select a local phrase, not all
        # the records from its URL, and let the reviewer decide actual support.
        overlap = sum(original[i:i+8] in normalized for i in range(0,len(original)-7,4))
        if overlap >= 2:
            found.append((-overlap,sid,row))
    explicit = [row for _,sid,row in found if sid.upper() in aliases]
    inferred = [row for _,sid,row in sorted(found,key=lambda item:item[:2]) if sid.upper() not in aliases][:3]
    return explicit+inferred


def reader_original_index(sources, evidence_sources, source_index=''):
    """Index retrieved sources by content identity and established citation provenance."""
    from .company_source_review import evidence_id
    from search_results import canonical_source_url

    lookup = {}
    by_source = {str(get(source,'id')):source for source in sources}
    for source in sources:
        lookup[evidence_id(source)] = source
    for eid, ids in evidence_sources.items():
        if eid not in lookup and len(ids)==1:
            source = by_source.get(next(iter(ids)))
            if source is not None:
                lookup[eid] = source
    # Some retained findings cite an older ID produced for the same source.
    # Recover that alias only from the report's declared URL and local records.
    # Do not guess between different originals recorded at one address.
    declared = {}
    conflicting_ids = set()
    for eid, url in re.findall(r'(?m)^\|\s*(E-[0-9A-F]{12})\s*\|[^\n]*?原始链接\s*→\s*(https?://[^|\s)]+)',source_index):
        address = canonical_source_url(url)
        if eid in declared and declared[eid] != address:
            conflicting_ids.add(eid)
        declared[eid] = address
    missing = {url for eid,url in declared.items() if eid not in lookup and eid not in conflicting_ids}
    if not missing:
        return lookup
    by_url = {}
    ambiguous_urls = set()
    for source in sources:
        url = canonical_source_url(get(source,'url'))
        if url not in missing:
            continue
        raw, origin = source_body(source)
        if origin == 'discovery_summary':
            continue
        previous = by_url.get(url)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        if previous is None:
            by_url[url] = (digest,source)
        elif previous[0] != digest:
            ambiguous_urls.add(url)
    for eid, url in declared.items():
        if eid not in lookup and eid not in conflicting_ids and url in by_url and url not in ambiguous_urls:
            lookup[eid] = by_url[url][1]
    return lookup


_READER_PAGE = re.compile(r'(?:PDF\s*第\s*|物理页\s*)(\d{1,4}(?:\s*[、,，]\s*\d{1,4}){0,2})\s*页?', re.I)
_READER_CITATIONS = re.compile(rf'(?:[\[［]{EID.pattern}[\]］][ \t]*)+', re.I)
_READER_AMOUNT = re.compile(r'(?<![0-9A-Za-z.-])[-−]?(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?%?')
_READER_NEGATIVE_AMOUNT = re.compile(
    r'(?:净亏损(?:额)?|经营活动现金净流出|现金(?:流量)?净流出|净流出)'
    r'\s*(?:(?:为|达(?:到)?|至)\s*)?(?:人民币\s*)?'
    r'(?P<magnitude>(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?)'
    r'(?=\s*(?:元|万元|亿元))')

_READER_DAY = re.compile(r'(?<!\d)(20\d{2})\s*[年/-]\s*(\d{1,2})\s*[月/-]\s*(\d{1,2})(?:\s*日)?(?!\d)')
_READER_EVENT_TERMS = re.compile(
    r'口头警示|监管措施|聘任|辞职|离任|不再担任|总裁|减值测试|关键审计事项|商誉|判决|占有使用费'
    r'|财务报告内部控制|所有重大方面|香港联交所|发行申请|核准|备案|IDC|赛迪顾问|股票期权|业绩考核'
    r'|最终控制人|实际控制人', re.I
)
_READER_TABLE_HEADER = re.compile(
    r'(?m)^[ \t]*(?:合并|母公司)(?:现金流量|资产负债|利润)表[ \t]*\n[^\n]*(?:\n[^\n]+){0,5}'
    r'|^[ \t]*指标(?:名称)?\s+单位[ \t]+20\d{2}[ \t]*年[^\n]*', re.M)


def _reader_amounts(value):
    return {m.rstrip('%').replace(',','').replace('，','').replace('−','-') for m in _READER_AMOUNT.findall(value)
            if '%' in m or len(m.replace(',','').replace('，',''))>=5 or '.' in m}


def _reader_claim_amounts(value):
    """Search signed source values for losses expressed as positive magnitudes."""
    signed=_READER_NEGATIVE_AMOUNT.sub(
        lambda match: match[0][:-len(match['magnitude'])]+'-'+match['magnitude'], value)
    return _reader_amounts(signed)


def _reader_days(value):
    return {tuple(map(int,match.groups())) for match in _READER_DAY.finditer(value)}


def _reader_fragments(text):
    previous = ''
    for line in text.splitlines():
        citations = list(_READER_CITATIONS.finditer(line))
        if line.startswith('|') and len(citations)==1:
            yield line
        elif _READER_CITATIONS.fullmatch(line.strip()) and previous:
            yield previous+' '+line
        else:
            start = 0
            for citation in citations:
                yield line[start:citation.end()]
                start = citation.end()
        previous = line if line.strip() and not line.startswith(('#','|')) and not citations else ''


def _reader_windows(text):
    lines = text.splitlines(keepends=True)
    windows = []
    for i,line in enumerate(lines):
        quote=''.join(lines[max(0,i-2):i+3]).strip()
        if len(quote)>540:
            quote=line.strip()
        if quote and len(quote)<=540:
            windows.append((i,quote,compact(quote),_reader_amounts(quote),_reader_amounts(line),_reader_days(quote)))
    return windows


def _review_excerpt_matches(matches, requested):
    chosen=[]
    claimed=set()
    for score,page,line,quote,matched_values in sorted(matches,key=lambda m:(-m[0],m[1] or 0,m[2])):
        if chosen and not matched_values-claimed:
            continue
        chosen.append((page,line,quote))
        claimed.update(matched_values)
        if len(chosen)>=(4 if requested else 3) or (
                not requested and len(chosen)>=2 and not any(isinstance(value,tuple) for value in claimed)):
            break
    return chosen


def _reader_platform_case(source, eid, claim, target):
    from .company_case_table import _DECISION_ITEM, verified_platform_payment_cases

    matching=[(case,number) for _,_,case,number,_,_ in verified_platform_payment_cases([source],target,{eid})
              if number in compact(claim)]
    if len(matching)!=1:
        return None
    case,number=matching[0]
    result=case['裁判结果']
    positions=[match.start() for match in _DECISION_ITEM.finditer(result)]
    edges=[0,*positions,len(result)]
    wanted=_reader_amounts(claim)
    quotes=[result[start:end].strip() for start,end in zip(edges,edges[1:])
            if end>start and wanted & _reader_amounts(re.sub(r'\s+','',result[start:end]))]
    if not quotes or sum(map(len,quotes))>1000:
        return None
    return {'evidence_id':eid,'source_url':get(source,'url'),'source_title':get(source,'title'),
            'page':None,'case_number':number,'record_field':'专业平台列示裁判结果',
            'quote':'\n[…]\n'.join(quotes)}


def reader_original_excerpts(text, originals, pages_cache, *, already_bound=(), target='', max_excerpts=12):
    """Locate small original passages for changed text, keeping exact page and source."""
    found = []
    for fragment in _reader_fragments(text):
        ids = list(dict.fromkeys(eid.upper() for eid in cited_evidence_ids(fragment)
                                 if eid.upper() not in already_bound and eid.upper() in originals))
        if not ids:
            continue
        requested = set(int(number) for group in _READER_PAGE.findall(fragment)
                        for number in re.findall(r'\d+',group))
        claim = _READER_CITATIONS.sub('',_READER_PAGE.sub('',fragment))
        claim = re.sub(r'\[I-[\w-]+\]','',claim)
        normalized = compact(claim)
        phrases = {word[i:i+8] for word in re.findall(r'[\u3400-\u9fff]{8,}',normalized)
                   for i in range(0,len(word)-7,4)}
        phrases.update(_READER_EVENT_TERMS.findall(normalized))
        wanted = _reader_claim_amounts(claim)
        dates = _reader_days(claim)
        for eid in ids:
            source = originals[eid]
            if target and (get(source,'source_metadata',{}) or {}).get('tool')=='get_judicial_documents':
                case=_reader_platform_case(source,eid,claim,target)
                if case and case not in found:
                    found.append(case)
                continue
            if eid not in pages_cache:
                metadata = get(source,'source_metadata') or {}
                raw, origin = source_body(source)
                usable = (metadata.get('entity_validation') not in {'rejected','ambiguous','related_entity_context'}
                          and origin != 'discovery_summary')
                entries = document_pages(source) if usable else []
                if usable and not entries and raw:
                    entries = [{'page':None,'text':raw}]
                pages_cache[eid] = [dict(page) for page in entries]
            matches = []
            for page in pages_cache[eid]:
                if requested and page['page'] not in requested:
                    continue
                if 'review_windows' not in page:
                    page['review_windows']=_reader_windows(page['text'])
                for i,quote,local,numbers,line_numbers,original_dates in page['review_windows']:
                    overlap=sum(phrase in local for phrase in phrases)
                    matched_amounts=wanted & numbers
                    matched_days=dates & original_dates
                    exact,date_match=len(matched_amounts),len(matched_days)
                    distinctive=any(len(amount.replace('-','').replace('.',''))>=7 for amount in matched_amounts)
                    if (overlap < 2 and exact < 2 and date_match < 2
                            and not distinctive and (not (exact or date_match) or not (requested or overlap))):
                        continue
                    weighted=exact*3+date_match*3+overlap+len(wanted & line_numbers)
                    matches.append((weighted,page['page'],i,quote,matched_amounts|matched_days))
            if not matches:
                continue
            for page,line_index,quote in _review_excerpt_matches(matches,requested):
                identity=(eid,page,quote)
                if any((item['evidence_id'],item['page'],item['quote'])==identity for item in found):
                    continue
                item={'evidence_id':eid,'source_url':get(source,'url'),'source_title':get(source,'title'),
                      'page':page,'quote':quote}
                if page is None:
                    item['retrieved_text_line']=line_index+1
                nearby = [p for p in pages_cache[eid] if page is not None and p['page'] in {page,page-1}]
                for header_page in sorted(nearby,key=lambda candidate:candidate['page'],reverse=True):
                    prefix=header_page['text']
                    if header_page['page']==page:
                        prefix='\n'.join(prefix.splitlines()[:line_index])
                    headers=list(_READER_TABLE_HEADER.finditer(prefix))
                    if headers:
                        header=headers[-1][0].strip()[:230]
                        if header not in quote:
                            item['nearby_table_header']={'page':header_page['page'],'quote':header}
                        break
                found.append(item)
    if len(found)<=max_excerpts:
        return found
    # Give each original and each cited physical page a turn before adding
    # a second passage from the same page.
    first_by_source={}
    first_by_page={}
    for item in found:
        first_by_source.setdefault(item['evidence_id'],item)
        first_by_page.setdefault((item['evidence_id'],item['page']),item)
    prioritized=list(first_by_source.values())
    prioritized.extend(item for item in first_by_page.values() if item is not first_by_source[item['evidence_id']])
    prioritized.extend(item for item in found if item is not first_by_page[(item['evidence_id'],item['page'])])
    return prioritized[:max_excerpts]


def make_evidence_context(rows, originals=(), max_full_chars=48000):
    """Full small originals or explicit bounded excerpts, never fake full scope.

    The character budget only controls supplementary prompt context. All selected
    records remain in the normal payload and all originals remain in the task.
    """
    # Chapter-local records already retain their exact source context. Do not
    # reattach a 30-48K complete charter to every small writing/review batch.
    # Full originals remain available in task storage; visible scope stays
    # explicitly partial and producer/reviewer receive the same packet.
    if any((r.get('context') or {}).get('chapter_question_owner') for r in rows):
        max_full_chars=min(max_full_chars,8000)
    available={}
    for source in originals or ():
        get=source.get if isinstance(source,dict) else lambda k,d=None:getattr(source,k,d)
        available[str(get('id'))]=source
        available[str(get('url',''))]=source
    grouped={};raw_by_key={};remaining=max_full_chars
    for row in rows:
        for proof in row.get('provenance',[]):
            key=str(proof.get('source_id') or proof.get('source_url') or proof.get('evidence_id'))
            if key not in grouped:
                source=available.get(key) or available.get(str(proof.get('source_url')))
                raw,origin=source_body(source) if source is not None else ('','')
                raw_by_key[key]=raw if origin!='discovery_summary' else ''
                complete=bool(raw and origin!='discovery_summary' and len(raw)<=remaining)
                item={'source_id':proof.get('source_id'),'source_url':proof.get('source_url'),
                    'source_title':proof.get('source_title'),'source_kind':proof.get('source_kind'),
                    'visible_scope':'complete_original' if complete else 'bounded_native_excerpts',
                    'original_sha256':hashlib.sha256(raw.encode()).hexdigest() if raw else row.get('context',{}).get('original_sha256'),
                    'original_chars':len(raw) if raw else None,'native_excerpts':[]}
                if complete:item['complete_original']=raw;remaining-=len(raw)
                grouped[key]=item
            item=grouped[key]
            context=row.get('context') or {}
            excerpt={'information_id':row['information_id'],'selected_text':row['text'],
                'native_context':context.get('context_quote',''),'original_offset':proof.get('original_offset'),
                'reading_receipt':context.get('source_reading_coverage',{})}
            if excerpt not in item['native_excerpts']:item['native_excerpts'].append(excerpt)
    for key,item in grouped.items():
        raw=raw_by_key.get(key,'')
        if not raw or item['visible_scope']=='complete_original' or remaining<256:continue
        ranges=[]
        for excerpt in item['native_excerpts']:
            offset=excerpt['original_offset']
            if type(offset) is not int or not 0<=offset<len(raw):continue
            end=offset+len(excerpt['selected_text'])
            ranges.append((max(0,offset-1800),min(len(raw),end+1800)))
            # These are native header candidates, never inferred table bindings.
            headers=list(re.finditer(r'单位\s*[:：]|增减\s*[（(]%[）)]|币种\s*[:：]',raw[max(0,offset-8000):offset]))
            if headers:
                start=max(0,offset-8000)+headers[-1].start()
                ranges.append((max(0,start-250),min(len(raw),start+1000)))
        merged=[]
        for start,end in sorted(ranges):
            if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
            else:merged.append((start,end))
        slices=[]
        for start,end in merged:
            end=min(end,start+remaining)
            if end<=start:break
            slices.append({'start':start,'end':end,'text':raw[start:end]});remaining-=end-start
        if slices:item['surrounding_original_slices']=slices
    return {'sources':list(grouped.values()),'scope_rule':
        '阅读回执不等于本批看到了全文。只有visible_scope=complete_original且提供complete_original时可核对该原件整体；'
        '其他来源只可对所引片段及相邻上下文作判断。表头、单位、期间、指代与跨页续表须结合native_context；'
        '缺少关系时列具体缺字段，不能因每个单元格没重复单位就否定表头已给出的单位。'
        '不能把所引片段未列示写成公司或全库没有披露；不能把摘要称作全文。'
        '原文只给出“不适用”等栏目状态而未解释原因时，只写“该栏标注不适用”，不要扩写为“不存在”“未发生”或“未披露”。'
        '原文另有明确解释时可直接复述其解释；不能仅凭勾选状态推断控制权、变更、债券存续或表决权情况。'
        '全文用于定位、表源与完整性核对，新增实质结论须列明实际支持的信息ID；跨记录结论须列齐支持ID。'}


def attach_evidence_context(prompt, packet, marker):
    prefix,payload=prompt.rsplit(marker,1)
    import json
    return prefix+'\n写作与审稿共用的原文范围和表格语境：\n'+json.dumps(packet,ensure_ascii=False)+'\n'+marker+payload
