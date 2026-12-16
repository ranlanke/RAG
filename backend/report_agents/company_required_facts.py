"""Protect explicitly selected facts and validate references before rendering."""
import re
import unicodedata

from .company_reader_format import reader_text

def _contains_quote(text, quote, *, aggregate_wording=False):
    def normalize(value):
        value=unicodedata.normalize('NFKC',value)
        value=re.sub(r'(?<=\d),(?=\d{3}(?!\d))','',value)
        value=re.sub(r'\s+','',value)
        if aggregate_wording:
            value=re.sub(r'(?:的)?(?:数量合计|人数合计|总数(?:为)?|共计|合计)(?=\d)','',value)
        return value
    needle=normalize(quote)
    pattern=re.escape(needle)
    if needle[:1].isdigit():
        pattern=r'(?<![\d.])'+pattern
    if needle[-1:].isdigit():
        pattern+=r'(?!\d|\.\d)'
    return bool(re.search(pattern,normalize(text)))


def exact_generated_excerpt(finding, sources):
    """Verify a previously accepted source excerpt without interpreting prose."""
    from .company_task_batches import digest

    ids=finding['information_ids']
    if len(ids)!=1 or finding.get('content_role','body')!='body':
        return False
    iid=ids[0]
    matched=re.fullmatch(r'据原文披露：「(.+)」',finding['text'],re.S)
    if not matched or iid not in sources or matched[1] not in sources[iid]:
        return False
    return finding['finding_id']=='F-'+digest([finding['aspect'],iid,matched[1]])[:16]


def missing_required_facts(findings, rows, plan):
    main={x['information_id'] for x in plan.get('source_handling',[]) if x['disposition']=='main'}
    sources={r['information_id']:r['text'] for r in rows if r['information_id'] in main}
    emitted=set()
    for question in plan.get('questions',[]):
        aspect=question['aspect']
        passages=[f for f in findings if f.get('aspect')==aspect and f.get('content_role','body')=='body']
        required=question.get('required_facts')
        if not isinstance(required,list):
            continue
        for fact in required:
            if not isinstance(fact,dict):
                continue
            iid,quote=fact.get('information_id'),fact.get('quote')
            if (not isinstance(iid,str) or iid not in question.get('source_ids',[]) or iid not in sources
                    or not isinstance(quote,str) or not 4<=len(quote.strip())<=110
                    or not _contains_quote(sources[iid],quote)):
                continue
            key=(aspect,iid,quote.strip())
            if key in emitted:
                continue
            emitted.add(key)
            # The reader may render a source's Markdown heading as bold prose.
            heading=r'(?m)^#{1,6}\s+([^\n]+)$'
            displayed_quote=re.sub(heading,r'**\1**',reader_text(quote))
            visible_quotes={quote,displayed_quote} if displayed_quote.strip() else {quote}
            # On a final heading line the closing quotation mark is bold too.
            wrapped=reader_text(f'据原文披露：「{quote.strip()}」')
            displayed_wrapped=''.join(part if i%2 else re.sub(heading,r'**\1**',part)
                for i,part in enumerate(re.split(r'(```[\s\S]*?```)',wrapped)))
            if not any(iid in f['information_ids'] and (
                    (displayed_quote.strip() and f['text']==displayed_wrapped) or any(
                    _contains_quote(f['text'],version,aggregate_wording=True) for version in visible_quotes))
                    for f in passages):
                yield key


def retain_required_facts(findings, rows, plan):
    from .company_task_batches import digest

    result=list(findings)
    for aspect,iid,quote in missing_required_facts(result,rows,plan):
        last=max((i for i,f in enumerate(result) if f.get('aspect')==aspect),default=len(result)-1)
        result.insert(last+1,{'finding_id':'F-'+digest([aspect,iid,quote])[:16],
            'aspect':aspect,'text':f'据原文披露：「{quote}」','information_ids':[iid]})
    return result


def validate_output_citations(findings, rows):
    source_ids={r['information_id'] for r in rows}
    known_inline={i.upper() for i in source_ids}
    known_inline.update(i.upper() for r in rows for i in r.get('evidence_ids',[]))
    for finding in findings:
        inline={value.upper() for value in re.findall(
            r'(?<![A-Za-z0-9])[IE]-[0-9a-f]{6,64}(?![A-Za-z0-9])', finding['text'], re.I)}
        unknown=(set(finding['information_ids'])-source_ids) | (inline-known_inline)
        if unknown:
            raise ValueError('unknown_output_citation:'+','.join(sorted(unknown)))
