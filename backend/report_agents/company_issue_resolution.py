"""Reconcile partial-source objections with the chapter's actual evidence."""
from copy import deepcopy
import json
import re
from .company_task_batches import checked_call, digest, size, stable_batches, TASK_BYTES
from .company_review_evidence import review_evidence, excerpt_rows
from .company_review_references import normalize_review_references


def partition_source_issues(answer, batch):
    """Keep out-of-batch citations as leads, never as source verdicts."""
    if not isinstance(answer,dict) or not isinstance(answer.get('issues'),list):
        return answer
    local_ids={row['information_id'] for row in batch}
    local=local_ids | {ref for row in batch for ref in row.get('evidence_ids',[])}
    pending=answer.get('cross_batch_checks',[])
    if not isinstance(pending,list):raise ValueError('invalid_cross_batch_review_checks')
    def lead_kind(issue):
        if isinstance(issue,dict) and issue.get('kind')=='missing_evidence':
            return {**issue,'kind':'unsupported_claim'}
        return issue
    kept=[];deferred=[lead_kind(issue) for issue in pending]
    for issue in answer['issues']:
        refs=issue.get('source_ids') if isinstance(issue,dict) else None
        if (isinstance(refs,list) and all(isinstance(i,str) for i in refs)
                and (set(refs)-local or (not refs and issue.get('kind') in {'unsupported_claim','missing_evidence'}))):
            deferred.append(lead_kind(issue))
        else:
            kept.append(issue)
    result={**answer,'issues':kept,'cross_batch_checks':deferred,'out_of_batch_source_verdicts':0}
    sources=answer.get('sources')
    if deferred and isinstance(sources,list) and all(isinstance(s,dict) and isinstance(s.get('information_id'),str)
                                                      for s in sources):
        result['sources']=[s for s in sources if s['information_id'] in local_ids]
        result['out_of_batch_source_verdicts']=len(sources)-len(result['sources'])
    return normalize_review_references(result,batch)


def resolve_cross_batch_checks(pending,rows,body,target,call,tasks,persist,*,defer_pending=False):
    from .company_bounded_editorial import prompt

    registry={r['information_id']:r for r in rows}
    documents={}
    for row in rows:
        for source in row.get('evidence_ids',[]):documents.setdefault(source,set()).add(row['information_id'])
    groups={};linked={}
    for issue,batch_ids in pending:
        local_refs=batch_ids | {doc for doc,ids in documents.items() if ids & batch_ids}
        foreign=tuple(sorted(set(issue['source_ids'])-local_refs))
        claim=''.join(issue['output_meaning'].split())
        key=(tuple(sorted(issue['paragraph_ids'])),issue['kind'],foreign,claim)
        groups.setdefault(key,[]).append((issue,batch_ids))
        for ref in foreign:linked.setdefault(ref,set()).update(issue['source_ids'])
    decisions=[];unresolved=[]
    queue=list(groups.items())
    for (paragraph_ids,kind,foreign,claim),items in queue:
        paragraphs=[p for p in body if p['paragraph_id'] in paragraph_ids]
        leads=list({(i['output_meaning'],i['source_meaning'],i['reason']):{
            k:i[k] for k in ('output_meaning','source_meaning','reason')} for i,_ in items}.values())
        query='\n'.join(dict.fromkeys(lead['output_meaning'] for lead in leads))
        pinned=[]
        hints=set().union(*(set(i['source_ids']) for i,_ in items),*(linked[i] for i in foreign))
        for ref in [*foreign,*sorted(hints-set(foreign))]:
            ids={ref} if ref in registry else documents.get(ref,set())
            matches=review_evidence(query,[registry[i] for i in ids],limit=6000) if ids else []
            pinned.extend(matches[:1])
        local_ids=set().union(*(ids for _,ids in items))
        local_refs={i for p in paragraphs for i in p['source_ids']}
        local_windows=review_evidence(query,[registry[i] for i in (local_ids | local_refs) & registry.keys()],limit=10000)
        # A disputed date can be ranked out by nearby descriptions of another event.
        dated=[]
        for year in list(dict.fromkeys(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)',query)))[:4]:
            matching=[r for r in rows if year in r['text']]
            hits=review_evidence(query,matching,limit=10000)
            dated.extend([w for w in hits if w['field']=='text' and year in w['quote']][:1])
        # Put the disputed value itself ahead of the surrounding paragraph.
        # A single paragraph may discuss unrelated amounts and dates.
        amounts=list(dict.fromkeys(re.findall(r'(?<!\d)\d[\d,]*(?:\.\d+)?(?!\d)',query)))
        values=[v for v in amounts if not re.fullmatch(r'(?:19|20)\d{2}',v)]
        numeric=[]
        for value in values:
            candidates=[r for r in rows if re.search(r'(?<![\d.,])'+re.escape(value)+r'(?![\d.,])',r['text'])]
            hits=review_evidence(value+' '+query,candidates,limit=11000)
            numeric.extend([w for w in hits if w['field']=='text' and value in w['quote']][:1])
        windows=numeric+pinned+review_evidence(query,rows,limit=12000)[:3]+local_windows[:2]+dated
        windows=list({(w['information_id'],w['field'],w['start'],w['end']):w for w in windows}.values())
        packet={'target':target,'paragraphs':paragraphs,'kind':kind,'review_leads':leads,
                'disputed_claim':query,
                'unresolved_reference_hints':[i for i in foreign if i not in registry and i not in documents],
                'located_originals':excerpt_rows(windows)}
        rule=('只核对所给段落中的跨材料疑问。review_leads和编号线索不是事实或已核引用。'
            '先分清主体、日期、金额、案件或披露口径，再按located_originals中的逐字原文判断。'
            'confirmed表示原文能够确认正文核心事实确实有误，resolved表示原文排除这项实质问题（可以注明一般表述建议），'
            'pending表示材料仍不足或无法定位。审查全部疑问，不能用未找到的片段推断不存在。'
            '只引用实际提供且支撑判断的information_id，不能使用未找到的编号。'
            '返回JSON {"status":"confirmed/resolved/pending","source_ids":[],"reason":"具体判断及依据"}。')
        rule+=('Judge only disputed_claim. For unsupported_claim, confirmed can mean the specific assertion lacks support '
               'in its cited evidence while the adjoining statement is supported. Identify exactly what to remove or qualify; '
               'do not treat missing support as evidence that an event did not occur. If the supplied passages do not permit '
               'that assessment, keep pending.')
        request=prompt(rule,packet)
        complete_windows=windows[:]
        while size(request)>TASK_BYTES and len(windows)>len(pinned)+min(1,len(local_windows)):
            windows.pop();packet['located_originals']=excerpt_rows(windows);request=prompt(rule,packet)
        supplied=packet['located_originals'];allowed={r['information_id'] for r in supplied}
        identity=digest([paragraph_ids,kind,foreign,leads])[:16]
        split_requests=[]
        if size(request)>TASK_BYTES and complete_windows:
            split_rule=rule+('本事项的原文分批核对。只判断本批是否有直接证据能确认或排除问题；'
                             '本批没有找到反证不能排除问题，应保留pending。')
            def split_prompt(group):return prompt(split_rule,{**packet,'located_originals':excerpt_rows(group)})
            if all(size(split_prompt([w]))<=TASK_BYTES for w in complete_windows):
                split_requests=stable_batches(complete_windows,lambda w:(w['information_id'],w['field'],w['start'],w['end']),
                    split_prompt,limit=TASK_BYTES,max_items=len(complete_windows),order_key=lambda _:0)
        if not split_requests and size(request)>TASK_BYTES and len(paragraph_ids)>1:
            # Keep every disputed paragraph and its evidence, but review large
            # groups separately rather than sending the same oversized request.
            middle=len(paragraph_ids)//2
            queue.extend(((part,kind,foreign,claim),items)
                         for part in (paragraph_ids[:middle],paragraph_ids[middle:]))
            continue
        if not allowed or (not split_requests and size(request)>TASK_BYTES):
            unresolved.append(identity);continue
        def validate(answer):
            if (not isinstance(answer,dict) or answer.get('status') not in {'confirmed','resolved','pending'} or
                not isinstance(answer.get('reason'),str) or not answer['reason'].strip() or
                not isinstance(answer.get('source_ids'),list) or any(not isinstance(i,str) for i in answer['source_ids']) or
                not set(answer['source_ids'])<=allowed or len(answer['source_ids'])!=len(set(answer['source_ids'])) or
                (answer['status']!='pending' and not answer['source_ids'])):
                raise ValueError('invalid_cross_batch_review_decision')
        if split_requests:
            parts=[]
            for group in split_requests:
                supplied=excerpt_rows(group)
                allowed={r['information_id'] for r in supplied}
                parts.append(checked_call('公司审稿问题跨批复核',split_prompt(group),call,tasks,persist,validate,
                    policy='cross-batch-source-review-split-v1',
                    normalize=lambda a:normalize_review_references({'checks':[a]},supplied)['checks'][0]))
            statuses={part['status'] for part in parts}
            # A conflicting or incomplete decision still needs an overall review.
            answer={'status':statuses.pop() if len(statuses)==1 else 'pending',
                    'source_ids':list(dict.fromkeys(i for part in parts for i in part['source_ids'])),
                    'reason':'\n'.join(dict.fromkeys(part['reason'] for part in parts))}
        else:
            answer=checked_call('公司审稿问题跨批复核',request,call,tasks,persist,validate,policy='cross-batch-source-review-v1',
                normalize=lambda a:normalize_review_references({'checks':[a]},supplied)['checks'][0])
        if answer['status']=='pending' and not split_requests:
            missing_context=answer['reason']
            prior_windows={(w['information_id'],w['field'],w['start'],w['end']) for w in windows}
            # Numeric claims and short count phrases can otherwise rank below nearby boilerplate.
            counts=re.findall(r'([一-鿿]{2,5})([1-9])名([一-鿿]{2,5})',missing_context)
            anchors=[left+'一二三四五六七八九'[int(n)-1]+'名'+right for left,n,right in counts]
            nearby=' '.join(p['text'] for p in paragraphs)
            anchors.extend(re.findall(r'(?<![\d.])\d{1,3}\.\d{1,4}(?=\s*[%％])',missing_context+' '+nearby))
            pinned_extra=[]
            for anchor in list(dict.fromkeys(anchors))[:5]:
                hits=review_evidence(anchor,rows,limit=13000)
                item=next((w for w in hits if anchor in w['quote']
                    and (w['information_id'],w['field'],w['start'],w['end']) not in prior_windows
                    and not any(anchor in saved['quote'] for saved in pinned_extra)),None)
                if item:
                    pinned_extra.append(item)
            candidates=pinned_extra+review_evidence(missing_context+' '+query,rows,limit=22000)
            extra=[w for w in candidates
                if (w['information_id'],w['field'],w['start'],w['end']) not in prior_windows]
            if extra:
                # The first pass names what it could not find. Retry only with newly located saved excerpts.
                recovered={**packet,'previous_unresolved_reason':missing_context}
                recovery_rule=rule+' 只补核此前无法确认的具体事项；新旧原文一起核对。'
                selected=windows[:]
                for item in reversed(extra[:3]):
                    selected.insert(0,item)
                recovered['located_originals']=excerpt_rows(selected)
                retry=prompt(recovery_rule,recovered)
                while size(retry)>TASK_BYTES and len(selected)>len(extra[:3]):
                    selected.pop()
                    recovered['located_originals']=excerpt_rows(selected)
                    retry=prompt(recovery_rule,recovered)
                if size(retry)<=TASK_BYTES:
                    supplied=recovered['located_originals'];allowed={r['information_id'] for r in supplied}
                    answer=checked_call('公司审稿问题跨批补核',retry,call,tasks,persist,validate,
                        policy='cross-batch-targeted-evidence-v1',
                        normalize=lambda a:normalize_review_references({'checks':[a]},supplied)['checks'][0])
        waiting=answer['status']=='pending'
        if waiting and (not defer_pending or not answer['source_ids'] or not paragraphs):
            unresolved.append(identity);continue
        meaning=answer['reason']
        if waiting:
            meaning='跨批定位尚未确认对错。整体验收须核对该段实际绑定的来源，给出结论或要求修正。'+meaning
        issue={'issue_id':'CROSS-'+identity,'kind':kind,'paragraph_ids':list(paragraph_ids),
               'source_ids':answer['source_ids'],'source_meaning':meaning,
               'output_meaning':'\n'.join(dict.fromkeys(i['output_meaning'] for i,_ in items)),
               'reason':answer['reason']}
        status={'confirmed':'block','resolved':'resolved','pending':'pending'}[answer['status']]
        decisions.append({'original_issue':issue,'decision':{**answer,'status':status},'review_leads':leads})
    if unresolved:raise ValueError('cross_batch_review_pending:'+','.join(unresolved))
    return decisions


def resolve_source_issues(issues, rows, findings, checks, target, call, tasks, persist):
    from .company_bounded_editorial import prompt
    retained=[];decisions=[]
    for issue in issues:
        paragraphs=[{'paragraph_id':f['finding_id'],'text':f['text'],'source_ids':f['information_ids']}
                    for f in findings if f['finding_id'] in issue['paragraph_ids']]
        related=[c for c in checks if c['paragraph_id'] in issue['paragraph_ids']]
        windows=review_evidence(issue['output_meaning']+'\n'+issue['source_meaning'],rows,limit=14000)
        packet={'target':target,'acceptance_profile':'practical_core_v1','issue':issue,'paragraphs':paragraphs,'completed_checks':related,
                'located_originals':excerpt_rows(windows),'checks_omitted_for_budget':False}
        rule=('交叉核验这一条审稿意见是否确实构成当前正文的实质错误。原文批次只见局部资料，不能凭本批未见就否认其他来源。'
              '依据正文、已有核验过程和定位的原文，返回block（确有影响主要判断的错误，仍需修改）、'
              'advice（一般措辞或精度建议，不阻塞交付）或resolved（完整证据已排除该问题）。'
              '不同年份、报告期或口径的数据可并存；较早已达成某指标不能证明较晚报告该指标错误；'
              '正文没有作出的假设性主张不能据此阻塞。公司披露不得冒充独立验证。'
              '明确错主体、错重要金额、否定方向相反、无依据的核心因果结论仍须block；'
              '不能为求通过而放行真实反证；完整语境仍不能排除实质错误时保留block。'
              '不要求逐条复述资料全部细节。不要修改正文，只判断该审稿意见。'
              '验收目标是有依据、可用的报告，不追求每句话严丝合缝。若同段已经列明实际评价或数据，'
              '前面的笼统缺口措辞不够精确，仅作为advice；不得为这种局部措辞重新修改和复审。'
              '但重要现有证据确实未进入正文，导致主要问题未回答或主要结论错误，仍须block。'
              '一般时间限定、表述精度或非关键细节不完整，未改变主要判断时只给advice。'
              '返回JSON {"issue_id":"原问题编号","status":"block/advice/resolved","source_ids":["已核来源编号"],"reason":"具体判断及依据"}。')
        request=prompt(rule,packet)
        while size(request)>TASK_BYTES and windows:
            windows.pop();packet['located_originals']=excerpt_rows(windows);request=prompt(rule,packet)
        while size(request)>TASK_BYTES and packet['completed_checks']:
            packet['completed_checks']=packet['completed_checks'][:-1];packet['checks_omitted_for_budget']=True
            request=prompt(rule,packet)
        allowed=set(issue['source_ids']) | {r['information_id'] for r in packet['located_originals']} | {
            i for c in packet['completed_checks'] for i in c['source_ids']}
        def normalize(answer):
            converted=normalize_review_references({'checks':[answer]},[r for r in rows if r['information_id'] in allowed])
            return converted['checks'][0]
        def validate(answer):
            if (not isinstance(answer,dict) or answer.get('issue_id')!=issue['issue_id'] or
                answer.get('status') not in {'block','advice','resolved'} or
                not isinstance(answer.get('reason'),str) or not answer['reason'].strip() or
                not isinstance(answer.get('source_ids'),list) or not answer['source_ids'] or
                any(not isinstance(i,str) or i not in allowed for i in answer['source_ids'])):
                raise ValueError('invalid_issue_crosscheck')
        answer=checked_call('公司审稿问题交叉核验',request,call,tasks,persist,validate,
                            policy='source-issue-resolution-v1',normalize=normalize)
        decisions.append({'original_issue':deepcopy(issue),'decision':answer})
        if answer['status']=='block':retained.append(issue)
    return retained,decisions


def apply_issue_decisions(review, decisions):
    """Keep raw verdicts while applying explicitly adjudicated materiality."""
    blocked_p={p for i in review['issues'] for p in i['paragraph_ids']}
    blocked_s={s for i in review['issues'] for s in i['source_ids']}
    cleared_p={p for d in decisions if d['decision']['status'] in {'resolved','advice'}
               for p in d['original_issue']['paragraph_ids']}
    cleared_s={s for d in decisions if d['decision']['status'] in {'resolved','advice'}
               for s in d['original_issue']['source_ids']}
    for field,key,blocked,cleared in (
        ('paragraphs','paragraph_id',blocked_p,cleared_p),
        ('critical_checks','paragraph_id',blocked_p,cleared_p),
        ('sources','information_id',blocked_s,cleared_s)):
        for record in review[field]:
            if field!='critical_checks' and record[key] in blocked:
                record['status']='block'
            elif record['status']=='block' and record[key] in cleared and record[key] not in blocked:
                record['original_status']='block'
                record['status']='advice'
                record['materiality_resolution']='完整语境交叉核验认定为一般建议或已排除，原核对内容保留，详见issue_crosschecks。'
    review['acceptance_profile']='practical_core_v1'
    review['issue_crosschecks']=decisions
