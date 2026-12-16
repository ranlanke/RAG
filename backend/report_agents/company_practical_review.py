"""One overall acceptance after complete source audits, without sentence polishing."""
from copy import deepcopy
import json
from .company_task_batches import checked_call,size,TASK_BYTES
from .company_review_evidence import review_evidence,excerpt_rows
from .company_review_references import normalize_review_references
from .company_issue_resolution import apply_issue_decisions


EVIDENCE_BOUND_RULES=(
    '时点和金额须按证据所能确认的事实阶段核对。历史材料只证明其明确时点的状态，'
    '不能据此断言后续结果或当前状态；后续未核实的，在正文中注明已核时点和未确认事项。'
    '分别核对申请或主张金额、决定或判决金额、执行金额和实际支付、到账或履行金额。'
    '请求被驳回、没有判赔或未见支付记录均不能证明实际支付或履行为零；未知金额写未确认，零值须有同一口径的直接证据。'
    '影响核心判断的时点或金额错置分别按wrong_time或wrong_amount处理。')

DETAIL_RULES=(
    '用户验收规则：不影响主要判断的措辞、范围限定和轻微解释不阻塞出稿，不要求修改，不为其追加核对。'
    '例如“股份支付间接体现研发团队稳定性或激励力度”，以及把“本公司记账本位币为人民币”简写为“全公司统一”，'
    '在未改变核心财务数值或主要结论时均只advice；不能仅因推断缺乏直接依据或用词范围不严密判block。'
    'unsupported_claim、misleading_scope、false_gap、substantial_repetition只有确实改变核心结论'
    '或遗漏关键证据才允许block；必须填写material_impact为core_conclusion或key_evidence_omission，'
    '并用impact_reason明确哪项主要结论错误或哪个主要问题因此未回答。'
    '已核实的事实仅有页码、在同一来源内的定位或片段挂接不准，且不影响主要判断时，'
    '填material_impact=citation_location_only，保留定位建议并允许交付。'
    'citation_location_only不得用于正文主体、时间、关键数字错误、核心结论缺少证据、来源编号不存在或关键证据遗漏。'
    '普通细节填material_impact=minor_detail，仅放advice。不得把普通细节升级成核心问题。'
    +EVIDENCE_BOUND_RULES)


def materiality_decision(issue, decision):
    """Soft objections cannot trigger repair without a stated material impact."""
    result=deepcopy(decision)
    if (result.get('status')=='block' and result.get('material_impact')=='citation_location_only'
            and issue.get('kind') in {'wrong_subject','unsupported_claim','misleading_scope'}):
        result.update(status='advice',original_status='block',
            reason='已核事实的非关键来源定位建议。原意见：'+str(result.get('reason') or ''))
    elif (result.get('status')=='block' and issue.get('kind') in
            {'unsupported_claim','misleading_scope','false_gap','substantial_repetition'} and not (
            result.get('material_impact') in {'core_conclusion','key_evidence_omission'} and
            isinstance(result.get('impact_reason'),str) and result['impact_reason'].strip())):
        result.update(status='advice',original_status='block',
            reason='一般细节不阻塞出稿、不触发修改或追加核对；未说明对主要结论的具体影响。原意见：'+result.get('reason',''))
    return result


class IncompleteSectionReview(ValueError):
    semantic_review_incomplete=True

    def __init__(self, verified, objections):
        super().__init__('incomplete_section_review')
        self.verified=verified
        self.objections=objections


def verified_paragraph_subset(result, rows, findings, issues):
    from .company_semantic_review import validate_review
    fields=('paragraphs','critical_checks','summary_delivery_checks')
    verified={field:[] for field in fields}
    objections=issues+result['issues']
    if any(not issue['paragraph_ids'] for issue in objections):
        return verified
    challenged={pid for issue in objections for pid in issue['paragraph_ids']}
    for finding in findings:
        pid=finding['finding_id']
        if pid in challenged:
            continue
        candidate={field:[v for v in result.get(field,[]) if isinstance(v,dict) and v.get('paragraph_id')==pid]
                   for field in fields}
        if len(candidate['paragraphs'])!=1 or candidate['paragraphs'][0]['status']=='block':
            continue
        sources=[{**s,'paragraph_ids':[p for p in s['paragraph_ids'] if p==pid],
                  'status':'advice' if s['status']=='block' else s['status']} for s in result['sources']]
        try:
            validate_review({**candidate,'sources':sources,'issues':[],'advice':[]},rows,[finding])
        except (ValueError, KeyError, TypeError):
            continue
        for field in fields:
            verified[field].extend(candidate[field])
    return verified


def complete_summary_checks(result, findings, call, tasks, persist):
    from .company_semantic_review import summary_delivery_prompt
    summaries={f['finding_id']:f for f in findings if f.get('content_role')=='chapter_summary'}
    checks=result.get('summary_delivery_checks',[])
    if not summaries or not isinstance(checks,list):
        return
    known={v.get('paragraph_id') for v in checks if isinstance(v,dict)}
    missing=summaries.keys()-known
    if not missing:
        return
    def validate(reply):
        records=reply.get('summary_delivery_checks',[]) if isinstance(reply,dict) else []
        if (not isinstance(records,list) or len(records)!=len(missing) or
                any(not isinstance(v,dict) or type(v.get('contains_evidence_gap')) is not bool
                    or not isinstance(v.get('reason'),str) or not v['reason'].strip() for v in records)
                or {v.get('paragraph_id') for v in records}!=missing):
            raise ValueError('incomplete_summary_delivery_checks')
    reply=checked_call('公司章节小结交付核验',
        summary_delivery_prompt([], [f for fid,f in summaries.items() if fid in missing]),
        call,tasks,persist,validate,policy='scoped-summary-delivery-v1')
    for check in reply['summary_delivery_checks']:
        fid=check['paragraph_id']
        if check['contains_evidence_gap']:
            finding=summaries[fid]
            result['issues'].append({'issue_id':'SUMMARY-GAP-'+fid,'kind':'missing_deliverable',
                'paragraph_ids':[fid],'source_ids':finding['information_ids'],'source_meaning':'小结应归纳已有证据明确的事实。',
                'output_meaning':finding['text'],'reason':check['reason']})
    result['summary_delivery_checks']=checks+reply['summary_delivery_checks']


def practical_review(rows,findings,target,contract,source_verdicts,source_issues,call,tasks,persist,*,section_scope=False):
    from .company_bounded_editorial import prompt
    from .company_semantic_review import validate_review
    issues=[{**i,'issue_id':'SRC-'+str(n)} for n,i in enumerate(source_issues)]
    body=[{'paragraph_id':f['finding_id'],'text':f['text'],'source_ids':f['information_ids'],
           'content_role':f.get('content_role','body')} for f in findings]
    if not section_scope and len(findings)>1 and size(body)>32000:
        return review_sections(rows,findings,target,contract,source_verdicts,source_issues,call,tasks,persist)
    windows=review_evidence('\n'.join(f['text'] for f in findings),rows,limit=3000)
    issue_windows={i['issue_id']:review_evidence(i['output_meaning']+'\n'+i['source_meaning'],
        rows,limit=18000) for i in issues}
    def display(windows):
        excerpts=excerpt_rows(windows)
        for row in excerpts:
            row['context']={k:v for k,v in row['context'].items() if k in
                {'subject_basis','period','scope','source_kind','time_context','review_windows','review_scope'}}
            row['provenance']=[{k:v for k,v in p.items() if k in
                {'source_id','source_url','source_title','original_offset'}} for p in row['provenance']]
        return excerpts
    packet={'target':target,'chapter_contract':contract,'paragraphs':body,
            'completed_source_audits':[{'information_id':s['information_id'],'status':s['status'],
                **({'source_audit_scope':s['source_audit_scope']} if s.get('source_audit_scope') else {})} for s in source_verdicts],
            'source_issues':issues,'located_originals':display(windows),
            'issue_originals':{k:display(v) for k,v in issue_windows.items()}}
    disputed={iid for issue in issues for iid in issue['source_ids']}
    packet['issue_source_contexts']={r['information_id']:{k:v for k,v in r.get('context',{}).items()
        if k in {'subject_basis','scope','period','time_context','currency'}} for r in rows if r['information_id'] in disputed}
    rule=('进行一次整章实用验收，不做逐句细审，不要求修改一般细节。全部来源已针对当前正文完成已读证据核对，'
          'source_audit_scope为verified_read_facts时核对的是已读逐字事实及限定，未重读全部相邻原文；关键疑问须结合issue_originals定位原文判断。'
          'completed_source_audits为其真实结果，原始核验完整保留。结合全文、原文核验意见和定位原文做最终判断。'
          '仅明显错主体、关键数字或核心结论错误、重要已有材料明显漏用、模板主要问题未回答才block。'
          '措辞不够严密、非关键时间限定或细节省略只advice；同段或本章已经给出评价与数据而缺口句不精确，也只advice。'
          '不得从旧材料推断新的无依据事实，不得因本次片段未覆盖就推翻已完成的原文核验。'
          '优先检查每条issue_originals，它包含跨来源为该问题定位的直接原文，不可照搬先前局部批次的反对意见。'
          '较早已经达到某指标不意味着较晚截至时点仍报告该指标是错误；截至日期不等于首次达成日期。'
          '核对金额必须先对齐主体和报表范围；母公司单体与合并报表金额不同不是矛盾，'
          '必须结合issue_source_contexts中的原有主体口径及正文口径，不得以母公司金额推翻合并金额。'
          '荣誉或名录未逐字列出具体批次号、公司评价缺少非关键限定，均只属于advice，不是金额错误。'
          '现有资料确实不足且正文说明范围，可以通过。公司披露不应冒充独立验证。'
          '保留既定章节表格、关系图、时间线和小结要求；小结不应列资料缺口。'
          '每个paragraphs至少一个合并的核心核对critical_checks即可，不逐句拆分。'
          '每条source_issues必须在source_issue_decisions明确判block/advice/resolved并说明理由；不得漏掉反证。'
          'issues仅列新增实质错误，每条block要有具体影响和实际来源，非实质意见只放advice。'
          +DETAIL_RULES+
          '返回JSON {"paragraphs":[{"paragraph_id":"实际编号","status":"pass/advice/block","source_ids":[],"reason":"理由"}],'
          '"critical_checks":[{"paragraph_id":"实际编号","kind":"direct_fact/calculation/relationship/absence/conclusion",'
          '"claim":"本段核心含义","evidence_check":"结合已核证据的整体判断","source_ids":[],"status":"pass/advice/block"}],'
          '"source_issue_decisions":[{"issue_id":"SRC编号","status":"block/advice/resolved","reason":"实际影响及依据",'
          '"material_impact":"minor_detail/citation_location_only/core_conclusion/key_evidence_omission","impact_reason":"对主要判断的具体影响；一般细节留空"}],'
          '"issues":[{"issue_id":"唯一编号","kind":"wrong_subject/wrong_amount/wrong_time/negation_reversal/unsupported_claim/material_contradiction/misleading_scope/false_gap/substantial_repetition/missing_deliverable",'
          '"paragraph_ids":[],"source_ids":[],"source_meaning":"依据","output_meaning":"正文含义","reason":"实质影响",'
          '"material_impact":"citation_location_only/core_conclusion/key_evidence_omission","impact_reason":"对主要判断的具体影响"}],'
          '"summary_delivery_checks":[{"paragraph_id":"小结编号","contains_evidence_gap":false,"reason":"依据"}],"advice":[]}。')
    request=prompt(rule,packet)
    if size(request)>TASK_BYTES:
        # Completed pass receipts stay in the ledger. The final decision only
        # needs their counts plus the non-pass records and actual objections.
        from collections import Counter
        packet['source_audit_summary']={'total':len(source_verdicts),
            'statuses':dict(Counter(s['status'] for s in source_verdicts))}
        related={iid for issue in issues for iid in issue['source_ids']}
        packet['completed_source_audits']=[s for s in packet['completed_source_audits'] if s['status']=='block' or s['information_id'] in related]
        packet['source_audit_records_scope']='仅展示问题关联与block记录；其余状态的数量见source_audit_summary，完整逐条回执已保存；所有问题仍完整列在source_issues。'
        request=prompt(rule,packet)
    if size(request)>TASK_BYTES:
        # Citation catalogs are retained locally for receipt validation. Keep
        # verbatim prose and disputed originals ahead of repeated ID lists.
        packet['paragraphs']=[{k:v for k,v in p.items() if k!='source_ids'} for p in body]
        packet['paragraph_evidence_scope']='逐段引用清单及完整原文核验回执已保存；本次保留完整正文、争议和定位原文，普通整段核对可空source_ids表示沿用该段既有核对范围，不得猜测编号。'
        request=prompt(rule,packet)
    while size(request)>TASK_BYTES and windows:
        windows.pop();packet['located_originals']=display(windows);request=prompt(rule,packet)
    while size(request)>TASK_BYTES and any(issue_windows.values()):
        key=max(issue_windows,key=lambda k:size(issue_windows[k]))
        issue_windows[key].pop();packet['issue_originals'][key]=display(issue_windows[key]);request=prompt(rule,packet)
    if size(request)>TASK_BYTES and not section_scope and len(findings)>1:
        return review_sections(rows,findings,target,contract,source_verdicts,source_issues,call,tasks,persist)
    def normalize(answer):
        result=normalize_review_references(answer,rows,body)
        if (section_scope and not any(f.get('content_role')=='chapter_summary' for f in findings)
                and isinstance(result.get('summary_delivery_checks'),list)):
            result['summary_delivery_checks']=[check for check in result['summary_delivery_checks']
                if not isinstance(check,dict) or check.get('paragraph_id') not in ('N/A','无')]
        # An overall paragraph verdict may omit individual citations. Bind it
        # to the supplied paragraph evidence, explicitly as a broad scope.
        bindings={p['paragraph_id']:p['source_ids'] for p in body}
        for field in ('paragraphs','critical_checks'):
            for item in result.get(field,[]):
                if item.get('source_ids')==[] and bindings.get(item.get('paragraph_id')):
                    item.update(source_ids=list(bindings[item['paragraph_id']]),
                        source_reference_scope='reviewed_paragraph',
                        paragraph_reference_ids=[item['paragraph_id']])
        if isinstance(result.get('advice'),list):
            result['advice']=[
                next((a[key] for key in ('reason', 'message') if isinstance(a.get(key), str) and a[key].strip()), a)
                if isinstance(a, dict) else a for a in result['advice']]
        # An explicit whole-paragraph verdict is the overall check in this
        # mode; preserve that verdict rather than asking for a duplicate field.
        checked={c.get('paragraph_id') for c in result.get('critical_checks',[]) if isinstance(c,dict)}
        for p in result.get('paragraphs',[]):
            if p.get('paragraph_id') not in checked and p.get('reason') and isinstance(p.get('source_ids'),list):
                result.setdefault('critical_checks',[]).append({'paragraph_id':p['paragraph_id'],
                    'kind':'conclusion','claim':'本段核心含义整体核验','evidence_check':p['reason'],
                    'source_ids':p['source_ids'],'status':p['status'],'check_scope':'paragraph_overall'})
        return result
    def assembled(answer):
        result=deepcopy(answer)
        decisions=result.pop('source_issue_decisions',None)
        if (not isinstance(decisions,list) or len(decisions)!=len(issues) or
            {d.get('issue_id') for d in decisions if isinstance(d,dict)}!={i['issue_id'] for i in issues}):
            raise ValueError('incomplete_source_issue_decisions')
        lookup={d['issue_id']:d for d in decisions};records=[]
        for issue in issues:
            d=materiality_decision(issue,lookup[issue['issue_id']])
            if d.get('status') not in {'block','advice','resolved'} or not isinstance(d.get('reason'),str) or not d['reason'].strip():
                raise ValueError('invalid_source_issue_decision')
            records.append({'original_issue':issue,'decision':d})
            if d['status']=='block':result['issues'].append(issue)
        retained=[]
        for issue in result['issues']:
            # Source decisions have already passed the same gate above.
            if issue['issue_id'] in lookup:
                retained.append(issue);continue
            d=materiality_decision(issue,{'status':'block',**{k:issue.get(k) for k in
                ('reason','material_impact','impact_reason')}})
            if d['status']=='block':retained.append(issue)
            else:records.append({'original_issue':deepcopy(issue),'decision':d})
        result['issues']=retained
        result['sources']=deepcopy(source_verdicts)
        if section_scope:
            complete_summary_checks(result,findings,call,tasks,persist)
        apply_issue_decisions(result,records)
        try:
            validate_review(result,rows,findings)
        except ValueError as exc:
            if (section_scope and len(findings)>1 and
                    str(exc).startswith(('incomplete_semantic_paragraphs:', 'incomplete_critical_checks:'))):
                original_ids={i['issue_id'] for i in issues}
                objections=[i for i in result['issues'] if i['issue_id'] not in original_ids]
                raise IncompleteSectionReview(verified_paragraph_subset(result,rows,findings,issues),objections) from exc
            raise
        return result
    answer=checked_call('公司整章实用验收',request,call,tasks,persist,assembled,
                        policy='practical-overall-v3-details-nonblocking',normalize=normalize)
    return assembled(answer)


def review_sections(rows,findings,target,contract,sources,issues,call,tasks,persist,*,has_model_request=None,preflight=None):
    """Review full paragraphs in bounded groups and assemble only their verified verdicts."""
    from .company_semantic_review import validate_review
    from .company_task_batches import digest, stable_batches, task_prompt_keys
    contract=contract or {}
    issues=list(issues)
    by_aspect={}
    for f in findings:
        by_aspect.setdefault(f.get('aspect',''),[]).append(f)
    known_ids={f['finding_id'] for f in findings}
    allowed_sources={r['information_id'] for r in rows}
    if any(not set(issue['paragraph_ids'])<=known_ids or not issue['source_ids']
           or not set(issue['source_ids'])<=allowed_sources for issue in issues):
        raise ValueError('unbound_section_review_issue')
    result={'paragraphs':[],'critical_checks':[],'summary_delivery_checks':[],
            'sources':deepcopy(sources),'advice':[],'issues':[]}
    decisions=[]
    unassigned={i for i,item in enumerate(issues) if not item['paragraph_ids']}
    all_cited={i for f in findings for i in f['information_ids']}
    without_citation={i for i in unassigned if not all_cited.intersection(issues[i]['source_ids'])}
    def prepare(group,issue_indexes):
        ids={f['finding_id'] for f in group}
        evidence={i for f in group for i in f['information_ids']}
        scoped_issues=[{**issues[i],'paragraph_ids':[p for p in issues[i]['paragraph_ids'] if p in ids]}
                       for i in issue_indexes]
        evidence.update(i for issue in scoped_issues for i in issue['source_ids'])
        evidence.update(s['information_id'] for s in sources if ids.intersection(s['paragraph_ids']))
        related=[r for r in rows if r['information_id'] in evidence]
        local_objections={i for issue in scoped_issues for i in issue['source_ids']}
        verdicts=[]
        for source in sources:
            if source['information_id'] not in evidence:
                continue
            record={**source,'paragraph_ids':[p for p in source['paragraph_ids'] if p in ids]}
            if record['status']=='block' and record['information_id'] not in local_objections:
                # The original blocking receipt stays in the chapter result.
                record.update(status='advice',reason='该来源的实质问题由涉及的其他小节核验。')
            verdicts.append(record)
        local={**contract,'sections':list(dict.fromkeys(f.get('aspect','') for f in group)),
               'review_scope':(contract.get('review_scope','')+' 只核验本批正文。其他小节另行核验。'
                   '不以本批未出现某事实推断整章缺少；涉及其他小节的问题仅根据已提供的原句和证据判断。')}
        if 'section_formats' in contract:
            local['section_formats']={k:v for k,v in contract['section_formats'].items() if k in local['sections']}
        context=[]
        cross_issue_ids={p for i in issue_indexes for p in issues[i]['paragraph_ids']}
        for f in sorted(findings,key=lambda item:item['finding_id'] not in cross_issue_ids):
            if f['finding_id'] not in ids and (f['finding_id'] in cross_issue_ids or evidence.intersection(f['information_ids'])):
                item={'paragraph_id':f['finding_id'],'text':f['text']}
                if size(context+[item])<=3000:context.append(item)
        for item in contract.get('read_only_context',[]):
            if size(context+[item])<=3000:context.append(item)
        local['read_only_context']=context
        return related,local,verdicts,scoped_issues,evidence

    def add_result(part,issue_indexes):
        for field in ('paragraphs','critical_checks','summary_delivery_checks','advice'):
            result[field].extend(part.get(field,[]))
        originals={'SRC-'+str(j):issues[i] for j,i in enumerate(issue_indexes)}
        result['issues'].extend(originals.get(i['issue_id'],i) for i in part['issues'])
        for d in part.get('issue_crosschecks',[]):
            original=d['original_issue']
            decisions.append({**d,'original_issue':originals.get(original['issue_id'],original)})

    def split_jobs(group,issue_indexes,width):
        for i,start in enumerate(range(0,len(group),width)):
            part=group[start:start+width]
            sub_ids={f['finding_id'] for f in part}
            yield part,[k for k in issue_indexes if sub_ids.intersection(issues[k]['paragraph_ids'])
                        or i==0 and not issues[k]['paragraph_ids']]

    def audit(group,issue_indexes):
        related,local,verdicts,scoped_issues,evidence=prepare(group,issue_indexes)
        ids={f['finding_id'] for f in group}
        try:
            try:
                part=practical_review(related,group,target,local,verdicts,scoped_issues,call,tasks,persist,section_scope=True)
            except (ValueError,KeyError) as exc:
                malformed=(isinstance(exc,KeyError) or str(exc)=='unbound_material_issue')
                if not malformed or len(group)>1:
                    raise
                local={**local,'review_scope':local['review_scope']+
                    ' 复核这一段审稿回执。paragraphs和critical_checks必须为本段逐一给status与理由。'
                    'source_ids只能填写本次明确列出的真实来源编号；段落编号、问题编号或空列表不能作为实质错误的依据。'
                    '无法绑定资料的疑问仅作待定位线索；仍须独立核对段落和已交给你的证据，核对出实质问题时给出当前原句和真实来源。'}
                part=practical_review(related,group,target,local,verdicts,scoped_issues,call,tasks,persist,section_scope=True)
        except (ValueError,KeyError) as exc:
            if isinstance(exc,IncompleteSectionReview):
                for field,records in exc.verified.items():
                    result[field].extend(records)
                complete={v['paragraph_id'] for v in exc.verified['paragraphs']}
                pending=[v for v in group if v['finding_id'] not in complete]
                for issue in exc.objections:
                    if (not set(issue['paragraph_ids'])<=ids or not issue['source_ids']
                            or not set(issue['source_ids'])<=evidence):
                        raise ValueError('unbound_section_review_issue') from exc
                    issue_indexes=[*issue_indexes,len(issues)]
                    issues.append(issue)
            elif len(group)>1 and (isinstance(exc,KeyError) or str(exc) in {
                    'unbound_material_issue','model_task_exceeds_input_budget:公司整章实用验收',
                    'task_record_repair_exceeds_input_budget:公司整章实用验收',
                    'task_record_repair_attempts_exhausted:公司整章实用验收'}):
                pending=group
            else:
                raise
            width=max(1,min(8,len(group)//2))
            for part,local_issues in split_jobs(pending,issue_indexes,width):
                audit(part,local_issues)
            return None
        add_result(part,issue_indexes)
        return part
    planned=[]
    for group in by_aspect.values():
        compact=[f for f in group if size([f])<=24000]
        batches=stable_batches(compact,lambda f:f['finding_id'],lambda batch:batch,
                              limit=24000,max_items=30,order_key=lambda _:0)
        batches.extend([f] for f in group if size([f])>24000)
        for batch in batches:
            ids={f['finding_id'] for f in batch}
            evidence={i for f in batch for i in f['information_ids']}
            relevant={i for i,item in enumerate(issues) if ids.intersection(item['paragraph_ids'])}
            unbound={i for i in unassigned if i in without_citation or evidence.intersection(issues[i]['source_ids'])}
            unassigned-=unbound
            planned.append((batch,sorted(relevant|unbound)))
    # No source objection can disappear just because it had no paragraph locator.
    if unassigned:
        raise ValueError('unlocated_section_review_issues')

    class ReviewRequest(BaseException):
        pass

    def capture(role,wire):
        raise ReviewRequest(role,wire)

    def request_preview(group,issue_indexes):
        related,local,verdicts,objections,_=prepare(group,issue_indexes)
        try:
            practical_review(related,group,target,local,verdicts,objections,capture,{},lambda:None,section_scope=True)
        except ReviewRequest as request:
            role,wire=request.args
            _,key,legacy=task_prompt_keys(role,wire,'practical-overall-v3-details-nonblocking')
            return role,wire,key,legacy,related,verdicts
        except ValueError as exc:
            if str(exc)!='model_task_exceeds_input_budget:公司整章实用验收':
                raise
        return None

    def preview(group):
        request=request_preview(group,[])
        if request is None:
            return None
        role,wire,key,legacy,related,verdicts=request
        if size(wire)>TASK_BYTES or len(wire)+256>40000:
            return None
        packet=json.loads(wire.rsplit('资料：\n',1)[1])
        if 'paragraph_evidence_scope' not in packet and 'source_audit_summary' not in packet:
            paid=key in tasks or legacy in tasks or bool(has_model_request and has_model_request(role,wire))
            return digest([key,related,verdicts]),packet,paid
        return None

    def contains_inputs(merged, old):
        for field in ('paragraphs','located_originals','completed_source_audits'):
            available={digest(item) for item in merged[field]}
            if any(digest(item) not in available for item in old[field]):
                return False
        scope=merged['chapter_contract']
        visible={digest({'paragraph_id':p['paragraph_id'],'text':p['text']}) for p in merged['paragraphs']}
        visible.update(digest(p) for p in scope.get('read_only_context',[]))
        return all(digest(item) in visible for item in old['chapter_contract'].get('read_only_context',[]))

    # Keep paid and disputed batches verbatim. Coalesce only when the actual
    # request still contains every original paragraph, locator, and verdict.
    layout_key=digest([[f['finding_id'] for f in group] for group,_ in planned]+[issues])
    layouts=tasks.setdefault('_practical_section_packing',{})
    projections=tasks.setdefault('_practical_section_verdicts',{})
    planned_inputs=[preview(group) if not indexes and len(planned)>1 else None for group,indexes in planned]
    layout=layouts.get(layout_key)
    if layout is None:
        packed=[]
        for index,(group,indexes) in enumerate(planned):
            current=planned_inputs[index]
            packet=current[1] if current and not current[2] and current[0] not in projections else None
            if packet is not None:
                for i,(previous,prior_packet,members) in enumerate(packed):
                    if prior_packet is None or len(previous)+len(group)>30 or size(previous+group)>32000:
                        continue
                    merged=preview(previous+group)
                    if merged is not None and not merged[2] and contains_inputs(merged[1],prior_packet) and contains_inputs(merged[1],packet):
                        packed[i]=(previous+group,merged[1],[*members,index])
                        break
                else:
                    packed.append((group,packet,[index]))
            else:
                packed.append((group,None,[index]))
        layout=[members for _,_,members in packed]
        layouts[layout_key]=layout
        persist()
    if sorted(index for members in layout for index in members)!=list(range(len(planned))):
        raise ValueError('invalid_section_review_packing')
    scheduled=[]
    for members in layout:
        remaining=[]
        reused=[]
        for index in members:
            original=planned_inputs[index]
            saved=projections.get(original[0]) if original else None
            if saved:
                group,issue_indexes=planned[index]
                related,_,verdicts,_,_=prepare(group,issue_indexes)
                try:
                    validate_review({**saved,'sources':verdicts},related,group)
                except (ValueError,KeyError,TypeError):
                    remaining.append(index)
                else:
                    reused.append(saved)
            else:
                remaining.append(index)
        group=[f for index in remaining for f in planned[index][0]]
        indexes=sorted({item for index in remaining for item in planned[index][1]})
        scheduled.append((remaining,reused,group,indexes))
    if preflight:
        def new_requests(group,indexes):
            request=request_preview(group,indexes)
            if request is None:
                if len(group)==1:
                    raise ValueError('model_task_exceeds_input_budget:公司整章实用验收')
                for part,local_issues in split_jobs(group,indexes,max(1,min(8,len(group)//2))):
                    yield from new_requests(part,local_issues)
                return
            role,wire,key,legacy,_,_=request
            saved=tasks.get(key,tasks.get(legacy,{}))
            if 'answer' not in saved and not saved.get('output_truncated'):
                yield role,wire
        preflight(request for _,_,group,indexes in scheduled if group
                  for request in new_requests(group,indexes))
    for remaining,reused,group,indexes in scheduled:
        for saved in reused:
            add_result(saved,[])
        if not group:
            continue
        part=audit(group,indexes)
        if len(remaining)<2 or not part or part['issues'] or part.get('advice') or part.get('issue_crosschecks'):
            continue
        for index in remaining:
            subgroup,_=planned[index]
            original=planned_inputs[index]
            if not original:
                continue
            related,_,verdicts,_,_=prepare(subgroup,[])
            ids={f['finding_id'] for f in subgroup}
            verified={field:[item for item in part[field] if item['paragraph_id'] in ids]
                      for field in ('paragraphs','critical_checks','summary_delivery_checks')}
            candidate={**verified,'issues':[],'advice':[]}
            try:
                validate_review({**candidate,'sources':verdicts},related,subgroup)
            except (ValueError,KeyError,TypeError):
                continue
            projections[original[0]]=candidate
        persist()
    unique={digest({k:v for k,v in issue.items() if k!='issue_id'}):issue for issue in result['issues']}
    result['issues']=[{**issue,'issue_id':'ISS-'+key[:16]} for key,issue in unique.items()]
    apply_issue_decisions(result,decisions)
    return validate_review(result,rows,findings)
