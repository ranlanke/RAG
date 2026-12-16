"""Separate completed reading with missing material from unfinished execution."""
from copy import deepcopy
import re
from company_flow_state import fingerprint

EXHAUSTED='available_native_context_exhausted_need_original_or_targeted_source'


def classify_context_gap(gap,result):
    row={**deepcopy(gap),'gap_kind':'pending_reading'}
    row.pop('context_review_receipt_sha256',None)
    if row.get('error') or row.get('stop_reason')!=EXHAUSTED:return row
    pair=(row.get('evidence_id'),row.get('window_id'))
    if not all(pair):return row
    for history in reversed(result.get('context_recovery',[])):
        request=history.get('request') or {};answer=history.get('response') or {}
        if (request.get('evidence_id'),request.get('window_id'))!=pair:continue
        verdicts=[v for v in answer.get('window_reviews',[]) if
            (v.get('evidence_id'),v.get('window_id'))==pair]
        decisions=[d for d in answer.get('decisions',[]) if d.get('evidence_id')==pair[0]]
        fields=row.get('missing_fields')
        if (not verdicts or not decisions or any(d.get('disposition') not in {'accepted','needs_context','no_relevant_claim'} for d in decisions)
                or any(v.get('disposition')!='needs_context' for v in verdicts)
                or not isinstance(fields,list) or not fields or not all(isinstance(f,str) and f.strip() for f in fields)):
            return row
        if not any(v.get('missing_fields')==fields for v in verdicts):return row
        pages=[e.get('original_page_context') or {} for e in result.get('context_expansions',[])
            if (e.get('evidence_id'),e.get('window_id'))==pair]
        if not pages or any(p.get('status')=='failed' for p in pages):return row
        row.update(gap_kind='material_unavailable',context_review_receipt_sha256=fingerprint([request,answer]))
        return row
    return row


def pending_native_reading(state):
    if state.get('unread_ranges'):return True
    return any(not (g.get('gap_kind')=='material_unavailable' and
        g.get('stop_reason')==EXHAUSTED and g.get('context_review_receipt_sha256') and
        g.get('missing_fields') and not g.get('error')) for g in state.get('structural_gaps',[]))


def discovery_lead_without_original(state):
    return (state.get('state')=='original_not_available_discovery_only'
            and state.get('text_origin')=='discovery_summary'
            and all(state.get(key)==0 for key in ('candidate_windows','review_windows','reviewed_windows','accepted_claims'))
            and not state.get('structural_gaps'))


def pending_selected_native_reading(state):
    """Preserve pending selected windows while retaining explicit deferrals."""
    if discovery_lead_without_original(state):
        return False
    if state.get('selection_scope') != 'chapter_progressive_plan':
        return pending_native_reading(state)
    planned=state.get('planned_ranges')
    window_ids=state.get('planned_window_ids')
    reviewed=state.get('reviewed_windows')
    if (not isinstance(planned,list) or not isinstance(window_ids,list) or type(reviewed) is not int
            or reviewed!=state.get('review_windows') or reviewed!=len(planned) or reviewed!=len(window_ids)):
        return True
    if not {tuple(pair) for pair in planned}<={tuple(pair) for pair in state.get('coverage_ranges',[])}:
        return True
    unread=state.get('unread_ranges') or []
    if not unread:
        return pending_native_reading(state)
    deferred=state.get('deferred_ranges')
    length=state.get('scanned_chars')
    if not isinstance(deferred,list) or not deferred or type(length) is not int:
        return True
    from .company_reading_recovery import uncovered_ranges
    outside_deferred=uncovered_ranges(length,deferred)
    must_be_read=[*outside_deferred,*planned]
    if any(not 0<=a<b<=length or any(a<d and c<b for c,d in must_be_read) for a,b in unread):
        return True
    return pending_native_reading({**state,'unread_ranges':[]})


def pending_delivery_native_reading(project, corpus, body=""):
    """Check chapter manifests before the best-coverage display merge."""
    journal=getattr(project,'_company_flow_journal',None)
    reads=getattr(project,'_company_chapter_reads',None)
    if reads is None:
        reads=journal.data.get('reads',{}) if journal else {}
    merged=corpus.get('source_review',{})
    checked_inputs=set()
    cited={sid.upper() for sid in re.findall(r'E-[0-9A-F]{12}',body,re.I)}

    def pending(state, *, selected_plan):
        if discovery_lead_without_original(state):
            return not state.get('evidence_id') or state['evidence_id'].upper() in cited
        return (pending_selected_native_reading(state) if selected_plan else pending_native_reading(state))

    def key(sid,state):
        return (str(sid),state.get('original_sha256'),state.get('source_input_sha256'))
    for read in reads.values():
        if not isinstance(read,dict) or not re.fullmatch(r'[0-9a-f]{64}',str(read.get('reading_plan_sha256',''))):
            continue
        states=read.get('source_review',{})
        if any(pending(state,selected_plan=True) for state in states.values()):
            return True
        checked_inputs.update(key(sid,state) for sid,state in states.items() if state.get('original_sha256'))
    return any(pending(state,selected_plan=False) for sid,state in merged.items()
               if key(sid,state) not in checked_inputs)


def completed_reading_state(state, manifest, receipts, project, page_reader):
    """Revalidate cached context proofs for the gate without rewriting fact inputs."""
    from types import SimpleNamespace
    from .company_reading_recovery import bind_context_expansions
    result=deepcopy(state)
    doc={'source_id':str(next((m['source_id'] for m in manifest if m.get('evidence_id')==state.get('evidence_id')),'')),
         'evidence_id':state.get('evidence_id'),'original_sha256':state.get('original_sha256'),
         'windows':[m for m in manifest if m.get('evidence_id')==state.get('evidence_id')]}
    if not doc['source_id'] or not doc['windows']:return result
    view=SimpleNamespace(sources=project.sources,company_native_page_reader=page_reader)
    for index,gap in enumerate(result.get('structural_gaps',[])):
        if gap.get('gap_kind')=='material_unavailable' or gap.get('stop_reason')!=EXHAUSTED:continue
        pair=(gap.get('evidence_id'),gap.get('window_id'))
        for receipt in receipts:
            if receipt.get('error'):continue
            response=receipt.get('response') or {}
            expansions=[x for x in response.get('context_expansions',[])
                if (x.get('evidence_id'),x.get('window_id'))==pair]
            if not expansions:continue
            try:bind_context_expansions(view,[doc],{'context_expansions':expansions})
            except (ValueError,TypeError,KeyError):continue
            classified=classify_context_gap(gap,response)
            if classified.get('gap_kind')=='material_unavailable':
                result['structural_gaps'][index]=classified;break
    return result
