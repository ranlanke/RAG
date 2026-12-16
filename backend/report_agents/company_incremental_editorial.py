"""Apply admitted evidence changes to an accepted, source-bound draft."""
from collections import Counter
from copy import deepcopy
import json
import re

from .company_task_batches import checked_call, digest, size, stable_batches


def evidence_keys(rows):
    from .company_chapter_synthesis import evidence_packet
    return {r['information_id']:digest(evidence_packet([r])) for r in rows}


def changed_evidence(rows, previous_rows):
    before=evidence_keys(previous_rows)
    after=evidence_keys(rows)
    return {i for i in before.keys() | after.keys() if before.get(i)!=after.get(i)}


_NEW_GAP_LANGUAGE = re.compile(r'未披露|未提供|未取得|未见|未找到|缺乏|缺少|缺失|无证据|无法核|没有披露|没有提供')
_SCOPED_GAP_LANGUAGE = re.compile(_NEW_GAP_LANGUAGE.pattern + r'|未获得|尚无|无法确认')


def added_gap_snippets(findings, baseline, *, scoped=True):
    if not baseline:
        return {}

    def scope(f):
        return f.get('finding_id'), f.get('aspect'), f.get('content_role', 'body')

    def statements(f):
        lines = [sentence.strip() for sentence in re.split(r'(?<=[。！？；])|\n', f['text']) if sentence.strip()]
        dedicated = f.get('content_role') == 'evidence_gap'
        pattern = _SCOPED_GAP_LANGUAGE if scoped else _NEW_GAP_LANGUAGE
        for index, sentence in enumerate(lines):
            if dedicated or pattern.search(sentence):
                if scoped:
                    # Dates and subject qualifiers are often stated in the preceding sentence.
                    prior = lines[index-1] if index else ''
                    yield (scope(f), prior, sentence), (prior + '\n' if prior else '') + sentence
                else:
                    yield sentence, sentence

    before = {key for f in baseline['findings'] for key, _ in statements(f)}
    return {
        f['finding_id']: '\n'.join(dict.fromkeys(new))
        for f in findings
        if (new := [text for key, text in statements(f) if key not in before])
    }


def reusable_review(rows,findings,baseline):
    if not baseline:
        return {},set()
    changed=changed_evidence(rows,baseline['rows'])
    review=baseline['review']
    old={f['finding_id']:f for f in baseline['findings']}
    checks={}
    for field in ('paragraphs','critical_checks'):
        for check in review[field]:
            checks.setdefault(check['paragraph_id'],set()).update(check['source_ids'])
    clean=set()
    source_clean=set()
    for f in findings:
        fid=f['finding_id']
        if (fid in old and all(f.get(k)==old[fid].get(k) for k in ('text','aspect','content_role'))
                and Counter(f['information_ids']) == Counter(old[fid]['information_ids'])):
            # Citation presentation order does not change the reviewed literal
            # prose, the evidence membership, or the reviewed source bytes.
            if not (set(f['information_ids']) | checks.get(fid,set())) & changed:
                source_clean.add(fid)
                # A changed body requires a fresh summary consistency check even if its own citations did not change.
                if f.get('summary_of_sha256')==old[fid].get('summary_of_sha256'):
                    clean.add(fid)
        elif fid in old and f.get('content_role')=='chapter_summary' and old[fid].get('content_role')=='chapter_summary':
            prior=old[fid]
            old_ids=set(prior['information_ids'])
            appended_ids=set(f['information_ids'])-old_ids
            def sentences(text):
                return Counter(s.strip() for s in re.split(r'(?<=[。！？])',text) if s.strip())
            before, after=sentences(prior['text']),sentences(f['text'])
            extra=after-before
            if (old_ids<=set(f['information_ids']) and not (old_ids | checks.get(fid,set())) & changed and before<=after
                    and appended_ids and extra and all(s.endswith(('。','！','？')) for s in after) and any(
                        part.get('content_role','body')=='body' and part['finding_id'] not in old
                        and sentences(part['text'])==extra and set(part['information_ids'])==appended_ids
                        for part in findings)):
                # Only the new source/verbatim appended paragraph needs the source pass.
                # Keep the changed summary out of clean so it still gets an independent review.
                source_clean.add(fid)
    affected={i for f in baseline['findings']+findings if f['finding_id'] not in source_clean for i in f['information_ids']}
    return ({v['information_id']:v for v in review['sources']
        if v['information_id'] not in changed | affected and set(v['paragraph_ids'])<=source_clean},clean)


def review_amendments(rows,findings,target,contract,sources,issues,call,tasks,persist,baseline,retained,*,
                      preflight=None,include_retained_context=True,has_model_request=None):
    from .company_practical_review import practical_review,review_sections
    from .company_semantic_review import validate_review

    retained=set(retained)
    for issue in issues:
        if not issue['paragraph_ids']:
            retained.clear()
            break
        retained.difference_update(issue['paragraph_ids'])
    if not retained:
        if preflight and not include_retained_context and len(findings)>12:
            return review_sections(rows,findings,target,contract,sources,issues,call,tasks,persist,
                                   preflight=preflight,has_model_request=has_model_request)
        return practical_review(rows,findings,target,contract,sources,issues,call,tasks,persist)
    context=[{'paragraph_id':f['finding_id'],'text':f['text']} for f in findings
             if include_retained_context and f['finding_id'] in retained]
    scope=('read_only_context为已验收、未改的段落，仅用于核对改动前后的逻辑一致性。'
           '只为paragraphs输出审稿结论。若发现新旧冲突，在本次改动的段落提出问题。'
           if include_retained_context else
           '已经逐字匹配原文的独立引文保留原核对结果。对paragraphs中的正文按当前规则做完整验收。')
    local={**contract,'read_only_context':context,'review_scope':scope}
    active=[f for f in findings if f['finding_id'] not in retained]
    if not active and not issues:
        return validate_review({**deepcopy(baseline['review']),'sources':deepcopy(sources)},rows,findings)
    audit=[{**v,'paragraph_ids':[i for i in v['paragraph_ids'] if i not in retained]} for v in sources]
    try:
        if preflight and not include_retained_context and len(active)>12:
            result=review_sections(rows,active,target,local,audit,issues,call,tasks,persist,
                                   preflight=preflight,has_model_request=has_model_request)
        else:
            result=practical_review(rows,active,target,local,audit,issues,call,tasks,persist)
    except ValueError as exc:
        if not include_retained_context or str(exc)!='model_task_exceeds_input_budget:公司整章实用验收':
            raise
        related={iid for f in active for iid in f['information_ids']}
        related.update(iid for issue in issues for iid in issue['source_ids'])
        supporting={f['finding_id'] for f in findings if related.intersection(f['information_ids'])}
        keep=[]
        for item in context:
            if item['paragraph_id'] in supporting and size(keep+[item])<=2000:
                keep.append(item)
        local={**local,'read_only_context':keep,'review_scope':local['review_scope']+
            '其余未改段落的审稿结论沿用已保存回执，来源核对已覆盖全章。'}
        result=practical_review(rows,active,target,local,audit,issues,call,tasks,persist)
    review=baseline['review']
    for field in ('paragraphs','critical_checks','summary_delivery_checks'):
        result.setdefault(field,[]).extend(deepcopy([p for p in review.get(field,[]) if p['paragraph_id'] in retained]))
    previous_links={v['information_id']:[i for i in v['paragraph_ids'] if i in retained] for v in sources}
    for verdict in result['sources']:
        verdict['paragraph_ids']=list(dict.fromkeys(verdict['paragraph_ids']+previous_links[verdict['information_id']]))
    return validate_review(result,rows,findings)


def amend_plan(rows,target,contract,call,state,persist,baseline):
    from .company_bounded_editorial import bounded_plan,section_contract
    from .company_chapter_synthesis import validate_plan

    old=baseline['synthesis']['plan']
    changed=changed_evidence(rows,baseline['rows'])
    current={r['information_id']:r for r in rows}
    groups={}
    for iid,row in current.items():
        if iid not in changed:
            continue
        aspect=row.get('decision',{}).get('aspect')
        if aspect not in contract['sections']:
            return None
        groups.setdefault(aspect,[]).append(row)
    plan=deepcopy(old)
    questions={q['aspect']:q for q in plan['questions']}
    if len(questions)!=len(plan['questions']):
        return None
    handled={item['information_id']:item for item in plan['source_handling']
             if item['information_id'] in current and item['information_id'] not in changed}
    for aspect,q in questions.items():
        linked=q['source_ids']
        q['source_ids']=[iid for iid in linked if iid in current and iid not in changed]
        if isinstance(q.get('required_facts'),list):
            q['required_facts']=[f for f in q['required_facts'] if f.get('information_id') in q['source_ids']]
        incoming=groups.get(aspect)
        if not incoming:
            if len(q['source_ids'])!=len(linked):
                q.update(status='unread',assessment='Recheck the current evidence and its limits where the former source has changed.')
            continue
        layout=state.setdefault('amendment_plan_layouts',{}).setdefault(aspect,{})
        partial={'bounded_tasks':state.setdefault('bounded_tasks',{}),'bounded_layout':layout}
        added=bounded_plan(incoming,target,section_contract(contract,[aspect]),call,partial,persist)
        supplement=added['questions'][0]
        had_stable_support=q['status']=='supported' and bool(q['source_ids'])
        q['source_ids']=list(dict.fromkeys(q['source_ids']+supplement['source_ids']))
        q.setdefault('required_facts',[]).extend(supplement.get('required_facts',[]))
        q['assessment']=q['assessment']+'\n' + supplement['assessment'] if len(q['source_ids'])>len(supplement['source_ids']) else supplement['assessment']
        q['status']=('supported' if had_stable_support and supplement['status'] in {'unread','not_obtained'}
                     else supplement['status'])
        handled.update({item['information_id']:item for item in added['source_handling']})
    plan['source_handling']=[handled[r['information_id']] for r in rows]
    return validate_plan(plan,rows,contract)


def amend_draft(rows,target,contract,call,state,persist,baseline):
    from .company_bounded_editorial import prompt, section_contract
    from .company_chapter_synthesis import evidence_packet, validate_draft
    from .company_required_facts import validate_output_citations

    lookup={r['information_id']:r for r in rows}
    changes=changed_evidence(rows,baseline['rows'])
    questions=state['plan']['questions']
    tasks=state.setdefault('bounded_tasks',{})
    findings=[]
    for aspect in contract['sections']:
        body=[deepcopy(f) for f in baseline['findings'] if f['aspect']==aspect]
        relevant={i for f in body for i in f['information_ids']}
        # New evidence has one writing destination. The chapter-wide delta
        # source audit still checks whether it contradicts another paragraph.
        relevant.update(i for i in changes & lookup.keys()
            if lookup[i].get('decision',{}).get('aspect')==aspect)
        relevant.update(i for q in questions if q['aspect']==aspect for i in q['source_ids']
            if lookup[i].get('decision',{}).get('aspect') not in contract['sections'])
        delta=changes & relevant
        if not delta:
            findings.extend(body)
            continue
        dropped=sorted(delta-lookup.keys())
        withdrawn=set(dropped)
        sub=section_contract(contract,[aspect])
        limit=50000
        def request(batch,previous=None):
            if previous is None:
                previous=body
            data=prompt(
                '只补改本小节受新增、变更或撤回证据实质影响的段落。previous_paragraphs是已验收正文；'
                '完整保留无需改动的段落和旧段落中仍成立的事实。新证据只是重复或不影响正文时返回空列表。'
                '修改必须对应本批变更的证据，或原段落已引用的变更或撤回证据。'
                '撤回的编号不能再引用；逐段检查其支持的事实是否仍有依据，不能只删编号却保留无依据断言。'
                '只有明确核心补充才新增段落。不得新增其他小节、不作全章缺失判断。'
                '返回JSON {"replacements":[{"finding_id":"既有段落编号","text":"修订后的完整段落",'
                '"content_role":"body或evidence_gap","information_ids":["实际支持编号"]}],'
                '"additions":[{"text":"新增正文","content_role":"body或evidence_gap","information_ids":["实际支持编号"]}]}。',
                {'target':target,'contract':sub,'previous_paragraphs':previous,
                 'withdrawn_information_ids':dropped,**evidence_packet(batch)})
            if previous is body and size(data)>limit:
                affected=set(dropped)|{row['information_id'] for row in batch}
                scoped=[f for f in body if affected.intersection(f['information_ids'])]
                return request(batch,scoped)
            return data
        ordered=[lookup[i] for i in sorted(delta & lookup.keys())]
        for index,row in enumerate(ordered):
            context=row.get('context',{})
            quote=context.get('context_quote')
            if not isinstance(quote,str) or size(request([row]))<=limit:
                continue
            # The full fact and its binding stay intact; native review still sees the full page.
            start=quote.find(row['text'])
            excerpt=quote[max(0,start-800):start+len(row['text'])+800] if start>=0 else ''
            ordered[index]={**row,'context':{**context,'context_quote':excerpt,
                'context_quote_is_excerpt':True}}
        batches=stable_batches(ordered,lambda r:r['information_id'],request,limit=limit,max_items=12) or [[]]
        for batch in batches:
            existing={f['finding_id']:f for f in body}
            available={r['information_id'] for r in batch}
            def revised(a):
                if not isinstance(a,dict) or any(not isinstance(a.get(k),list) for k in ('replacements','additions')):
                    raise ValueError('invalid_incremental_draft')
                edits={}
                for operation,piece in [(key,item) for key in ('replacements','additions') for item in a[key]]:
                    if not isinstance(piece,dict) or not isinstance(piece.get('information_ids'),list):
                        raise ValueError('invalid_incremental_paragraph')
                    fid=piece.get('finding_id') if operation=='replacements' else None
                    if operation=='replacements' and (fid not in existing or fid in edits):
                        raise ValueError('unknown_incremental_paragraph')
                    if fid and (piece.get('text')==existing[fid]['text']
                            and piece['information_ids']==existing[fid]['information_ids']
                            and piece.get('content_role','body')==existing[fid].get('content_role','body')):
                        continue
                    prior_ids=set(existing[fid]['information_ids']) if fid else set()
                    cited=set(piece['information_ids'])
                    if not cited and isinstance(piece.get('text'),str) and not piece['text'].strip():
                        # An empty edit adds nothing. The withdrawal rule below
                        # decides whether an original paragraph must be removed.
                        continue
                    if operation=='additions' and not cited and piece.get('content_role')=='evidence_gap':
                        # Only chapter coverage can establish a new gap.
                        continue
                    if not cited<=available | (prior_ids & lookup.keys()):
                        raise ValueError('unknown_incremental_source')
                    if not (cited & available or prior_ids & delta):
                        raise ValueError('unbound_incremental_change')
                    value={k:piece[k] for k in ('text','content_role','information_ids') if k in piece}
                    fid=fid or 'F-'+digest([aspect,value])[:16]
                    if fid in edits or (operation=='additions' and fid in existing):
                        raise ValueError('duplicate_incremental_paragraph')
                    edits[fid]={**value,'aspect':aspect,'finding_id':fid}
                updated=[]
                for finding in body:
                    fid=finding['finding_id']
                    cited=set(finding['information_ids'])
                    if fid in edits:
                        updated.append(edits.pop(fid))
                    elif not cited or not cited<=withdrawn:
                        updated.append(finding)
                updated.extend(edits.values())
                validate_output_citations(updated,rows)
                validate_draft({'findings':updated},rows,sub)
                return updated
            def validate(a):
                revised(a)
            answer=checked_call('公司章节局部证据合稿',request(batch),call,tasks,persist,validate,
                policy='accepted-paragraph-amendment-v1',
                repair_guidance=('修改、新增及来源变化必须绑定本批实际新证据。若新正文引用本批新报告，'
                    'information_ids必须包含该报告对应的本批真实编号，不能只沿用旧引文。'
                    '只有旧段落本身引用了已变更或撤回的证据时，才可仅据旧段落来源修正。'
                    '若本批证据没有必要写入，返回空修改。可用的本批来源编号：'
                    +json.dumps(sorted(available),ensure_ascii=False)+'。'))
            body=revised(answer)
        findings.extend(body)
    return {'findings':findings}
