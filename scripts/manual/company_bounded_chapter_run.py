"""Real first substantive chapter through production ChapterFlow; no full-report claim."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

ROOT=Path(__file__).resolve().parents[2]


def continuation_intake(intake,saved_scope,company):
    if not saved_scope or saved_scope.get('target_name')!=company:
        raise ValueError('continuation_target_mismatch')
    return {**intake,**{key:value for key,value in saved_scope.items() if key in intake}}


def read_confirmed_originals(flow,number):
    prior_section=flow.sections.get(number,'')
    try:flow.read(number,expanded=True,assess=False)
    finally:flow.sections[number]=prior_section
    flow.checkpoint('confirmed_existing_originals_read',number)


def regenerate_narrative(flow,number):
    """Explicit fresh-output experiment; evidence and reading remain untouched."""
    from company_chapters import outline
    flow.editorials.pop(number,None)
    for key in ('partial_editorials','draft_previews'):
        flow.journal.data.get(key,{}).pop(str(number),None)
    flow.sections[number]=f'## {number}. '+outline()[number-1][0]+'\n'
    record=flow.journal.data['chapters'].setdefault(str(number),{})
    for key in ('draft_complete','composition_complete','rendered_paragraphs_complete','draft_artifact_id'):
        record.pop(key,None)
    record['status']='pending_writing'
    flow.checkpoint('fresh_narrative_requested',number)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap=argparse.ArgumentParser()
    ap.add_argument('--input-db')
    ap.add_argument('--company',default='北京金山办公软件股份有限公司')
    ap.add_argument('--directory',default='bounded-first-chapter-20261106')
    ap.add_argument('--chapter',type=int,default=2)
    ap.add_argument('--resume',action='store_true')
    ap.add_argument('--continue-project',action='store_true',help='Run another chapter within the saved project scope, retaining shared reading and prior chapters.')
    ap.add_argument('--reuse-template-checkpoint',action='store_true',help='Reuse an isolated continuation checkpoint when only the template version changed.')
    ap.add_argument('--enable-supplement',action='store_true',help='Explicitly enable the single bounded missing-evidence search after restoring the saved project.')
    ap.add_argument('--confirm-pending-references',action='store_true',help='Confirm saved unresolved candidate references and read the existing originals only; no search or rewriting.')
    ap.add_argument('--review-pending','--finish-pending',dest='review_pending',action='store_true',help='Resume pending writing/verification after closed research; never reopen search.')
    ap.add_argument('--finish-selected-reading',action='store_true',help='With --finish-pending, finish one bounded pass of the existing reading plan before writing; no new search.')
    ap.add_argument('--reuse-saved-usage',action='store_true',help='Deliver using the closed round’s validated evidence decisions.')
    ap.add_argument('--regenerate-narrative',action='store_true',help='Discard only this chapter narrative/review reuse and generate from preserved evidence; use once, then resume normally.')
    ap.add_argument('--draft-replay',action='store_true',help='Verify saved writing only; do not close research or invoke search.')
    ap.add_argument('--provider-env-file',type=Path,help='Local ignored provider credentials/config; loaded after project defaults.')
    ap.add_argument('--relay-model',help='Explicit tested physical relay model; retain already audited batches.')
    ap.add_argument('--relay-base-url',help='Physical relay endpoint; retain logical source/cache identity.')
    ap.add_argument('--relay-reasoning-effort',help='Explicit transport reasoning setting; empty string omits it.')
    ap.add_argument('--relay-max-output-tokens',type=int,default=12288)
    ap.add_argument('--calls',type=int,default=50,help='Maximum additional calls in this invocation.')
    ap.add_argument('--seconds',type=int,default=1800,help='Maximum additional seconds in this invocation.')
    ap.add_argument('--estimated-yuan',type=float,default=0,help='Conservative per-invocation official Flash cost ceiling; zero disables.')
    args=ap.parse_args()
    if args.continue_project and not args.resume:ap.error('continue project requires --resume')
    if args.confirm_pending_references and (not args.resume or args.review_pending or args.draft_replay):ap.error('reference confirmation requires resume without writing replay flags')
    if args.regenerate_narrative and not (args.resume and args.review_pending):ap.error('fresh narrative requires resume and finish-pending')
    if args.finish_selected_reading and not args.review_pending:ap.error('selected reading requires --finish-pending')
    if args.reuse_saved_usage and (not args.review_pending or args.finish_selected_reading or args.regenerate_narrative):
        ap.error('saved usage requires --finish-pending without new reading or narrative regeneration')
    if args.draft_replay and args.review_pending:ap.error('choose either draft replay or finish pending')
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=True)
    if args.provider_env_file:
        if not args.provider_env_file.is_file():raise ValueError('provider_env_file_not_found')
        load_dotenv(args.provider_env_file,override=True)
    if args.relay_model:os.environ['COMPANY_RELAY_PREFERRED_MODEL']=args.relay_model
    if args.relay_base_url:os.environ['COMPANY_RELAY_PREFERRED_BASE_URL']=args.relay_base_url
    if args.relay_reasoning_effort is not None:os.environ['COMPANY_RELAY_REASONING_EFFORT']=args.relay_reasoning_effort
    folder=(ROOT/'work'/args.directory).resolve()
    assert folder.is_relative_to((ROOT/'work').resolve())
    folder.mkdir(parents=True,exist_ok=True)
    previous_elapsed=0;previous_calls=0;previous_input_chars=0;previous_scope=None
    pointer_path=folder/'objects/projects/1/company_chapter_flow/current.json'
    if args.resume and pointer_path.exists():
        pointer=json.loads(pointer_path.read_text(encoding='utf-8'))
        saved_state=json.loads((folder/'objects'/pointer['key']).read_text(encoding='utf-8'))
        previous_metrics=saved_state.get('metrics',{});previous_scope=saved_state.get('scope')
        previous_elapsed=previous_metrics.get('elapsed_seconds',0);previous_calls=previous_metrics.get('model_calls',0)
        previous_input_chars=previous_metrics.get('input_chars',0)
    os.environ.update(PYTHON_DOTENV_DISABLED='1',DATABASE_URL='sqlite:///'+str(folder/'research.sqlite').replace('\\','/'),
        RESEARCH_OBJECT_STORE='local',RESEARCH_LOCAL_STORE=str(folder/'objects'),
        COMPANY_PROGRESSIVE_CHAPTER_ENABLED='true',COMPANY_PDF_OCR_ENABLED='false',
        COMPANY_MODEL_CONCURRENCY='1',COMPANY_CORPUS_REVIEW_WORKERS='1',COMPANY_EDITORIAL_WORKERS='1',
        COMPANY_RELAY_ISOLATED_TRANSPORT_ENABLED='true',COMPANY_RELAY_MAX_OUTPUT_TOKENS=str(args.relay_max_output_tokens),
        COMPANY_RELAY_REQUEST_DEADLINE_SECONDS=os.getenv('COMPANY_RELAY_REQUEST_DEADLINE_SECONDS','180'),
        COMPANY_INFORMATION_USAGE_WORKERS='1',COMPANY_FLOW_MAX_MODEL_CALLS=str(previous_calls+args.calls),
        COMPANY_FLOW_MAX_INPUT_CHARS=str(previous_input_chars+6000000),COMPANY_FLOW_MAX_SECONDS=str(int(previous_elapsed)+args.seconds),
        COMPANY_FLOW_RUN_ESTIMATED_YUAN=str(args.estimated_yuan),
        WEB_SEARCH_QUERY_CONCURRENCY='2',LANGCHAIN_TRACING_V2='false',LANGSMITH_TRACING='false',
        RESEARCH_KNOWLEDGE_ARCHIVE_ENABLED='false')
    sys.path[:0]=[str(ROOT/'backend'),str(ROOT)]
    from database import Base,engine,SessionLocal
    from models import User,ResearchProject,ResearchSource
    from research_workflow import ResearchWorkflow
    from research_store import research_store
    from company_chapter_flow import ChapterFlow
    from company_chapters import VERSION
    from report_agents.company_transport import failure_diagnostic
    Base.metadata.create_all(engine)
    started=time.monotonic()
    def emit(event):
        safe={k:event[k] for k in ('type','stage','role','agent','label','chapter','status','input_chars','output_chars',
            'body_chars','query_count','provider','chapter_status') if k in event}
        safe['seconds']=round(time.monotonic()-started,3)
        with (folder/'events.jsonl').open('a',encoding='utf-8') as out:out.write(json.dumps(safe,ensure_ascii=False)+'\n')
        if safe.get('type')=='trace_step':print(json.dumps(safe,ensure_ascii=False),flush=True)
    with SessionLocal() as db:
        p=db.get(ResearchProject,1)
        if p is None:
            u=User(username='bounded-chapter-local',password_hash='unused-local-only');db.add(u);db.flush()
            p=ResearchProject(title=args.company+'逐章有界验证',target_type='company',target_name=args.company,created_by_id=u.id)
            db.add(p);db.flush()
            if args.input_db:
                original=sqlite3.connect(Path(args.input_db).resolve().as_uri()+'?mode=ro',uri=True)
                original.row_factory=sqlite3.Row
                for row in original.execute('select * from research_sources where project_id=1 order by id'):
                    r=dict(row);meta=json.loads(r['source_metadata'] or '{}')
                    # Copy frozen text into our own object namespace. Never link
                    # mutable databases/checkpoints or claim original PDF pixels.
                    key=f'projects/{p.id}/frozen-source/{r["id"]}.txt'
                    research_store.put_text(key,r['content'] or '', 'text/plain; charset=utf-8')
                    for field in ('original_object_key','raw_html_object_key','images'):meta.pop(field,None)
                    meta['frozen_input_source_id']=r['id']
                    db.add(ResearchSource(project_id=p.id,source_type=r['source_type'],title=r['title'],url=r['url'],
                        content=r['content'],summary=r['summary'],object_key=key,source_metadata=meta,
                        credibility_score=r['credibility_score']))
                original.close()
            db.commit()
        elif not args.resume:raise ValueError('existing_isolated_run_requires_resume')
        w=ResearchWorkflow()
        intake=w._normalize_intake(p,{'target_name':args.company,'company_name':args.company,'target_type':'company',
            'focus_modules':[f'company.ch{args.chapter:02d}'],'company_template_version':VERSION,'ai_search_enabled':True,
            'as_of_date':'2026-11-05','disabled_platforms':'tyc,xiniu','focus_questions':[],
            'search_queries':[],'special_requirements':''},[],[])
        intake['disabled_platforms']='tyc,xiniu'
        if args.continue_project:
            intake=continuation_intake(intake,previous_scope,args.company)
        f=ChapterFlow(w,db,p,intake,emit,pause_requested=lambda:(folder/'request-stop').exists())
        if args.reuse_template_checkpoint:
            if not args.continue_project or not previous_scope:
                raise ValueError('template_checkpoint_requires_continuation')
            compatible={**f.journal.scope,'template_version':previous_scope.get('template_version')}
            if compatible!=previous_scope:
                raise ValueError('template_checkpoint_scope_mismatch')
            f.journal.scope=compatible
        f.restore()
        carried_cost=os.getenv('COMPANY_FLOW_RESUME_COST_YUAN')
        if carried_cost is not None and args.continue_project:
            f.journal.run_cost_reserved_yuan=float(carried_cost)
        if args.enable_supplement:
            f.intake['ai_search_enabled']=True
            p.company_research_intake['ai_search_enabled']=True
            f.journal.data.setdefault('run_overrides',{})['ai_search_enabled']=True
        if args.continue_project and not f.journal.last_state_key:raise ValueError('continuation_scope_not_restored')
        if args.continue_project:
            # Keep the checkpoint identity stable, but authorize collection for
            # the chapter explicitly selected in this continuation invocation.
            f.intake['focus_modules']=[f'company.ch{args.chapter:02d}']
        if args.regenerate_narrative:regenerate_narrative(f,args.chapter)
        report={'fresh_narrative':args.regenerate_narrative,'operator_content_edits':False,'scope':'Real chapter only, not full report or export acceptance. Frozen existing sources plus live supplementation.',
            'model':os.getenv('MODEL'),'relay_model':os.getenv('COMPANY_RELAY_PREFERRED_MODEL') or os.getenv('MODEL'),
            'base_url':os.getenv('BASE_URL'),
            'relay_base_url':os.getenv('COMPANY_RELAY_PREFERRED_BASE_URL') or os.getenv('BASE_URL'),
            'relay_reasoning_effort':os.getenv('COMPANY_RELAY_REASONING_EFFORT'),'chapter':args.chapter,
            'relay_thinking_type':os.getenv('COMPANY_RELAY_THINKING_TYPE'),
            'relay_compact_json':os.getenv('COMPANY_RELAY_COMPACT_JSON_ENABLED')=='true',
            'relay_json_mode':os.getenv('COMPANY_RELAY_JSON_MODE_ENABLED')=='true',
            'relay_max_output_tokens':args.relay_max_output_tokens,
            'draft_first':os.getenv('COMPANY_CHAPTER_DRAFT_FIRST_ENABLED')=='true',
            'review_max_calls':os.getenv('COMPANY_CHAPTER_REVIEW_MAX_CALLS'),
            'sliced_draft':os.getenv('COMPANY_RELAY_SLICED_DRAFT_ENABLED')=='true',
            'draft_propositions':os.getenv('COMPANY_RELAY_DRAFT_PROPOSITIONS'),
            'progress_watchdog':os.getenv('COMPANY_RELAY_PROGRESS_WATCHDOG_ENABLED')=='true',
            'relay_deadline_seconds':os.getenv('COMPANY_RELAY_REQUEST_DEADLINE_SECONDS'),
            'relay_header_seconds':os.getenv('COMPANY_RELAY_HEADER_SECONDS','60'),
            'relay_first_token_seconds':os.getenv('COMPANY_RELAY_FIRST_TOKEN_SECONDS','90'),
            'relay_idle_seconds':os.getenv('COMPANY_RELAY_IDLE_SECONDS','20'),
            'finish_selected_reading':args.finish_selected_reading,
            'ocr_enabled':False,'source_database_read_only':bool(args.input_db),'code_sha256':
                {str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in (ROOT/'backend').rglob('*.py')}}
        try:
            replay_calls=f.journal.data['metrics']['model_calls']
            if args.confirm_pending_references:
                from company_candidate_planning import resolve_references,_entries
                unresolved=[]
                for saved in f.journal.data.get('candidate_selection_receipts',{}).get(str(args.chapter),[]):
                    for part in saved.get('batches',[]):
                        allowed=set(part.get('candidate_ids',[]))
                        for response,key in ((part.get('proposal',{}),'selected'),(part.get('review',{}),'additional')):
                            if key in response:_entries(response,key,allowed,unresolved)
                unresolved=list({json.dumps(r,sort_keys=True,ensure_ascii=False):r for r in unresolved}.values())
                report['reference_confirmation']=resolve_references(f,args.chapter,unresolved)
                if any(r['chapter']==args.chapter and r.get('status')=='confirmed' for r in f.journal.data.get('confirmed_original_requests',{}).values()):
                    read_confirmed_originals(f,args.chapter)
                report['confirmed_original_requests']=f.journal.data.get('confirmed_original_requests',{})
            elif args.review_pending or args.draft_replay:
                if args.review_pending and not f.journal.data['chapters'].get(str(args.chapter),{}).get('round_closed'):
                    raise ValueError('research_round_not_closed_use_normal_resume')
                from report_agents.company_evidence import source_body
                hashes={str(s.id):hashlib.sha256(source_body(s)[0].encode()).hexdigest() for s in p.sources}
                if any(hashes.get(str(sid))!=state.get('original_sha256') for sid,state in f.reads[args.chapter].get('source_review',{}).items()):
                    raise ValueError('source_changed_use_normal_resume')
                if args.finish_selected_reading:f.read(args.chapter)
                if args.reuse_saved_usage:f.write(args.chapter,reuse_saved_usage=True)
                else:f.write(args.chapter)
            else:f.run_chapter(args.chapter)
            text=f.sections[args.chapter]
            (folder/'chapter.md').write_text(text,encoding='utf-8')
            calls=f.journal.data['metrics']['model_calls']
            if args.confirm_pending_references:
                report['reference_confirmation_extra_model_calls']=calls-replay_calls
            elif args.draft_replay:
                if not f.journal.data['chapters'].get(str(args.chapter),{}).get('draft_complete'):
                    raise ValueError('saved_draft_not_complete')
                report['draft_replay_extra_model_calls']=calls-replay_calls
            else:
                if f.journal.data['chapters'].get(str(args.chapter),{}).get('status') not in {'written','written_with_gaps'}:
                    report['unchanged_replay_skipped']='chapter_not_yet_accepted'
                elif args.review_pending and args.reuse_saved_usage:f.write(args.chapter,reuse_saved_usage=True)
                elif args.review_pending:f.write(args.chapter)
                else:f.run_chapter(args.chapter)
                report['unchanged_second_run_extra_model_calls']=f.journal.data['metrics']['model_calls']-calls
            accepted=f.journal.data['chapters'].get(str(args.chapter),{}).get('status') in {'written','written_with_gaps'}
            report['chapter_accepted']=accepted
            state=f.journal.data['chapters'].get(str(args.chapter),{})
            report['status']=('draft_replay_complete' if args.draft_replay else 'chapter_round_closed' if accepted else
                'chapter_round_closed_pending_writing' if state.get('draft_complete') is False else 'chapter_round_closed_pending_review')
            if args.confirm_pending_references:report['status']='reference_confirmation_complete'
        except Exception as exc:
            db.rollback();report.update(status='incomplete',error=failure_diagnostic(exc,stage='first_chapter'))
            import traceback
            report['error_frames']=[{'file':str(Path(frame.filename).name),'line':frame.lineno,'function':frame.name}
                                    for frame in traceback.extract_tb(exc.__traceback__)]
            if isinstance(exc,KeyError):report['missing_record_field']=str(exc.args[0])
            import re
            if isinstance(exc,ValueError) and re.fullmatch(r'[a-z_]+',str(exc)):report['local_error_code']=str(exc)
        report.update(seconds=round(time.monotonic()-started,3),metrics=f.journal.data['metrics'],
            chapter_state=f.journal.data['chapters'].get(str(args.chapter),{}),
            body_chars=len(f.sections.get(args.chapter,'')),coverage=f.coverage.get(args.chapter,{}),
            native_reading_diagnostic=f.reads.get(args.chapter,{}).get('diagnostic'),
            editorial_diagnostic=f.editorials.get(args.chapter,{}).get('diagnostic'),
            model_events=f.journal.data['events'])
        report['reserved_cost_ceiling_yuan']=f.journal.run_cost_reserved_yuan
        preview=f.journal.data.get('draft_previews',{}).get(str(args.chapter),{})
        if preview:
            (folder/'draft-preview.md').write_text(preview['text'],encoding='utf-8')
            report['draft_preview_chars']=len(preview['text'])
            report['draft_preview_review_status']=preview['review_status']
        stamp=str(time.time_ns())
        (folder/('result-'+stamp+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        (folder/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        print(json.dumps({k:report[k] for k in ('status','seconds','body_chars','metrics','error') if k in report},ensure_ascii=False),flush=True)
        if report['status']=='incomplete':raise SystemExit(1)


if __name__=='__main__':main()
