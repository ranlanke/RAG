"""Source-bound finding registry and deterministic cross-chapter diagnostics."""
from difflib import SequenceMatcher
import hashlib
import json
import re
from industry_research_workspace import evidence_record

VERSION='industry-findings-v1-shared-source-bindings'

_TASK_CHAPTERS = (('capital', 8), ('policy', 3), ('market', 4), ('competition', 6),
                  ('technology', 7), ('business', 10), ('forecast', 11), ('risk', 13),
                  ('chain', 2), ('event', 5))


def evidence_chapter_owners(packages):
    """Choose where to explain a shared premise in detail, preserving its other uses."""
    occurrences = {}
    for index in range(2, 14):
        package = packages.get(index) or '{}'
        for fact in json.loads(package).get('facts', []):
            key = fact.get('evidence_id')
            if key:
                occurrences.setdefault(key, {})[index] = fact
    owners = {}
    for eid, chapters in occurrences.items():
        if len(chapters) < 2:
            continue
        owners[eid] = next((chapter for task, chapter in _TASK_CHAPTERS if chapter in chapters
                            and task in (chapters[chapter].get('fact_contract') or {}).get('tasks', [])),
                           min(chapters))
    return owners


def build_registry(plans, facts, scope=None):
    records={fact['evidence_id']:evidence_record(fact) for fact in facts if fact.get('evidence_id')}
    findings=[]
    for chapter,plan in plans.items():
        for claim in plan.get('analysis_claims',[]):
            refs=claim.get('evidence_ids') or []
            source_records=[records[e]['record_id'] for e in refs if e in records]
            identity={'chapter':str(chapter),'question':claim.get('question'),
                'text':claim.get('text'),'conclusion':claim.get('conclusion'),
                'claim_kind':claim.get('claim_kind'),'refs':source_records}
            findings.append({'finding_id':'F-'+hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:20],
                **identity,'conclusion':claim.get('conclusion'), 'evidence_ids':refs,
                'claim_kind':claim.get('claim_kind'), 'review_status':(claim.get('support_review') or {}).get('status','not_evaluated')})
    used={eid for f in findings for eid in f['evidence_ids']}
    return {'version':VERSION,'scope':scope or {},'evidence_records':{eid:records[eid] for eid in used if eid in records},
        'findings':findings,'certifies_semantic_truth':False}


def _finding_text(finding):
    return str(finding.get('conclusion') or '') + '\n' + str(finding.get('text') or '')


def _finding_prose(finding):
    return re.sub(r'[^\w%％]', '', str(finding.get('text') or finding.get('conclusion') or '')).casefold()


def consistency_issues(registry, report=''):
    issues=[]
    by_evidence={}
    for finding in registry['findings']:
        for ref in finding['refs']:
            by_evidence.setdefault(ref,[]).append(finding)
    compared = set()
    for ref, findings in by_evidence.items():
        absent=[f for f in findings if re.search(r'(?:未|没有)(?:明确)?(?:规定|说明|指定|披露)?.{0,20}(?:义务(?:承担)?主体|承担主体)|义务(?:承担)?主体.{0,15}(?:未明确|未规定|未知)',_finding_text(f))]
        specific=[f for f in findings if f not in absent and re.search(r'义务(?:承担)?(?:对象|主体)(?:是|为).{0,25}(?:提供|运营|开发|部署)|(?:提供者|运营者|开发者|服务商)(?:应当|必须|须)',_finding_text(f))]
        if absent and specific and any(a['chapter']!=s['chapter'] for a in absent for s in specific):
            issues.append({'code':'shared_policy_actor_conflict','chapter':None,
                'message':'同一原文在不同章节的义务主体认定不一致，需核对明确条款与条件推论。',
                'record_id':ref,'finding_ids':[f['finding_id'] for f in absent+specific]})
        substantive = [f for f in findings if f['chapter'].isdigit() and 2 <= int(f['chapter']) <= 13
                       and f.get('claim_kind') != 'limitation']
        for position, first in enumerate(substantive):
            for second in substantive[position + 1:]:
                pair = tuple(sorted((first['finding_id'], second['finding_id'])))
                if first['chapter'] == second['chapter'] or pair in compared:
                    continue
                compared.add(pair)
                a, b = _finding_prose(first), _finding_prose(second)
                numeric = r'\d+(?:[.,]\d+)?'
                if (min(len(a), len(b)) < 36
                        or min(len(a), len(b)) < .9 * max(len(a), len(b))
                        or re.findall(numeric, _finding_text(first)) != re.findall(numeric, _finding_text(second))
                        or SequenceMatcher(None, a, b, autojunk=False).ratio() < .94):
                    continue
                left, right = sorted((int(first['chapter']), int(second['chapter'])))
                issues.append({'code':'shared_finding_repetition', 'chapter':right, 'related_chapter':left,
                    'message':f'第{left}章和第{right}章依据同一原文给出了高度相似的分析，需复核各章是否有独立贡献。',
                    'record_id':ref, 'finding_ids':list(pair)})
    cutoff=str(registry['scope'].get('as_of_date',''))[:4]
    if cutoff.isdigit():
        pattern=rf'{cutoff}年[^。！？\n]{{0,45}}(?:预测|目标)[^。！？\n]{{0,45}}距[^。！？\n]{{0,20}}(?:截止日|截点)[^。！？\n]{{0,8}}(?:一|1)年'
        if re.search(pattern,report):
            issues.append({'code':'same_year_forecast_horizon','chapter':None,
                'message':'预测目标年与研究截止日同年，正文却写成相距一年，需统一时间口径。'})
    return issues
