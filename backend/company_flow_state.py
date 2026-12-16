"""Task-local, resumable company research state; no vector database required."""
from collections import Counter, defaultdict, deque
from copy import deepcopy
import hashlib
import json
import math
import os
import re
import threading
import time
import uuid

VERSION = 'company-chapter-flow-v1'


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),default=str).encode()).hexdigest()


def latest_collection_receipt(chapter_state, phase):
    return next((row for row in reversed(chapter_state.get('search_receipts',[]))
                 if row.get('phase')==phase),{})


def collection_phase_finished(chapter_state, phase):
    flag=f'{phase}_search_done'
    status=chapter_state.get(flag+'_status')
    if chapter_state.get(flag) is not True or status not in {'finished','finished_with_gaps'}:
        return False
    receipt=latest_collection_receipt(chapter_state,phase)
    receipt_status=receipt.get('status')
    queries=receipt.get('queries')
    if not isinstance(queries,list):
        return False
    if receipt_status=='no_query':
        return status=='finished' and not queries
    return receipt_status==status and (status=='finished_with_gaps' or bool(queries))


class CompanyFlowLimit(RuntimeError):
    @property
    def pause_message(self):
        chapter=getattr(self,'chapter',None)
        scope=f'第 {chapter} 章' if chapter else '当前章节'
        if str(self)=='company_flow_chapter_calls_limit':
            return f'{scope}已达到模型调用次数上限，断点已保存。继续或增加本轮预算都无法提高单章上限。'
        if str(self)=='company_flow_chapter_tokens_limit':
            return f'{scope}剩余的模型用量不足以安全执行下一步，断点已保存。需缩小复核范围。'
        if str(self)=='company_flow_prompt_chars_limit':
            return '这一步需要发送的内容超过单次长度上限，断点已保存。需缩小本次处理的内容范围。'
        if str(self)=='company_flow_duplicate_model_request':
            return '检测到同一请求内容重复，研究已暂停并保存断点。请核对请求计划和历史回执。'
        if str(self)=='company_flow_model_receipt_storage':
            return '模型回复已返回，但最新断点写入失败。研究已暂停，请检查存储并核对该请求的回执。'
        if str(self)=='company_flow_token_reservation_exceeded':
            return '模型实际用量超过请求预留，研究已暂停。请核对本次用量回执和模型配置。'
        if str(self)=='company_flow_provider_balance':
            return '模型服务账户余额不足，研究已暂停，断点已保存。请充值后再继续。'
        if str(self)=='company_flow_platform_balance':
            return '专业平台账户余额或额度不足，研究已暂停，断点已保存。请充值或恢复平台额度后再继续。'
        if str(self)=='company_flow_uncertain_platform_request':
            return '专业平台未确认是否已收到上一条请求，研究已暂停，未重复发送。'
        if str(self)=='company_flow_web_balance':
            return '网页检索账户余额或额度不足，研究已暂停并保存断点。请恢复检索账户额度后再继续。'
        if str(self)=='company_flow_uncertain_web_request':
            return '网页检索请求未收到明确回执，研究已暂停，未重复发送。'
        if str(self)=='company_flow_checkpoint_scope_changed':
            return '本次研究范围或版本与已保存断点不一致。原断点已保留，请核对后按原范围继续。'
        if str(self)==REPEATED_MODEL_STOP:
            return '模型服务连续两次出现同类错误，研究已暂停并保存断点。请先排查模型服务。'
        if str(self)==REPEATED_COLLECTION_STOP:
            return '同一检索服务连续两次返回相同错误，研究已暂停并保存断点。'
        return '研究触发额度或请求保护，已暂停并保存断点。'


CHAPTER_CALL_LIMIT = 35
CHAPTER_TOKEN_LIMIT = 350_000
PROMPT_CHAR_LIMIT = 40_000
PROVIDER_BALANCE_STOP = 'company_flow_provider_balance'
PLATFORM_BALANCE_STOP = 'company_flow_platform_balance'
WEB_BALANCE_STOP = 'company_flow_web_balance'
CHECKPOINT_SCOPE_STOP = 'company_flow_checkpoint_scope_changed'
REPEATED_MODEL_STOP = 'company_flow_repeated_model_error'
REPEATED_COLLECTION_STOP = 'company_flow_repeated_collection_error'
BALANCE_STOPS = {PROVIDER_BALANCE_STOP, PLATFORM_BALANCE_STOP, WEB_BALANCE_STOP}
MODEL_STOPS_REQUIRING_REVIEW = BALANCE_STOPS | {
    REPEATED_MODEL_STOP,
    REPEATED_COLLECTION_STOP,
    'company_flow_duplicate_model_request',
    'company_flow_token_reservation_exceeded',
    'company_flow_model_receipt_storage',
}


def _read_flow_checkpoint(store, prefix):
    try:
        pointer=json.loads(store.get_text(prefix+'/current.json'))
    except Exception as exc:
        if isinstance(exc,FileNotFoundError) or getattr(exc,'code',None) in {'NoSuchKey','NotFound'}:
            return None, None
        raise
    digest=pointer.get('sha256','')
    key=prefix+'/'+str(digest)+'.json'
    if pointer.get('key')!=key or not re.fullmatch(r'[0-9a-f]{64}',str(digest)):
        raise ValueError('invalid_company_flow_pointer')
    raw=store.get_text(key)
    if hashlib.sha256(raw.encode()).hexdigest()!=digest:
        raise ValueError('company_flow_state_hash_mismatch')
    return key,json.loads(raw)


def _balance_token(prefix, state):
    stop=state.get('model_cost_stop') or {}
    if stop.get('reason') not in BALANCE_STOPS:
        return ''
    return fingerprint([prefix,state['run_id'],stop])


def paused_company_balance_token(store, project_id):
    """Read the saved stop without loading chapter state or starting the task."""
    prefix=f'projects/{int(project_id)}/company_chapter_flow'
    _,state=_read_flow_checkpoint(store,prefix)
    if not state or state.get('version')!=VERSION or state.get('status')!='budget_exhausted':
        return ''
    return _balance_token(prefix,state)


def company_checkpoint_as_of_date(store, project_id, target_name, official_identifier):
    """Recover the cutoff of a matching company task saved before intake pinned it."""
    _,state=_read_flow_checkpoint(store,f'projects/{int(project_id)}/company_chapter_flow')
    if not state or state.get('version')!=VERSION:
        return ''
    scope=state.get('scope') or {}
    if (scope.get('target_name')!=target_name
            or (scope.get('official_identifier') or '')!=official_identifier):
        return ''
    return scope.get('as_of_date') or ''


def _reported_token_counts(receipt):
    response_input=receipt.get('input_tokens',receipt.get('prompt_tokens'))
    response_output=receipt.get('output_tokens',receipt.get('completion_tokens'))
    return (response_input if type(response_input) is int and response_input>0 else None,
            response_output if type(response_output) is int and response_output>=0 else None)


class RecordedWebRejection(RuntimeError):
    def __init__(self, reason, status):
        super().__init__(reason)
        self.reason, self.status = reason, status


def compact_editorial_progress(receipts):
    """Keep the latest complete recovery state for an unchanged pending body."""
    result=[];latest={}
    for receipt in receipts:
        synthesis=receipt.get('synthesis',{})
        eligible=(receipt.get('review_mode')=='company-core-semantic-v1' and
            not receipt.get('accepted') and synthesis.get('input_sha256') and receipt.get('records_sha256'))
        key=tuple(receipt.get(k) for k in ('chapter','draft_generation','policy_sha256','records_sha256','input_sha256'))+(synthesis.get('input_sha256'),)
        old=latest.get(key) if eligible else None
        if old is not None:
            prior=result[old]
            # Never compact a state that contains tasks absent from its successor.
            if (set(prior.get('synthesis',{}).get('bounded_tasks',{}))<=set(synthesis.get('bounded_tasks',{})) and
                    all(synthesis.get('bounded_sections',{}).get(name)==section
                        for name,section in prior.get('synthesis',{}).get('bounded_sections',{}).items()) and
                    set(prior.get('bounded_review_tasks',{}))<=set(receipt.get('bounded_review_tasks',{})) and
                    len(prior.get('semantic_history',[]))<=len(receipt.get('semantic_history',[]))):
                result[old]=None
        if eligible:latest[key]=len(result)
        result.append(receipt)
    return [r for r in result if r is not None]


class FlowJournal:
    def __init__(self, store, project_id, scope):
        self.store=store
        self.prefix=f'projects/{int(project_id)}/company_chapter_flow'
        self.scope=deepcopy(scope)
        self.lock=threading.RLock()
        self.query_locks={}
        self.last_state_key=None
        self._written_state_texts=set()
        self._restored_state_refs={}
        self.run_cost_reserved_yuan=0.0
        self.protect_model_calls=False
        self.model_chapter=None
        self.model_stop=None
        self.started=time.monotonic()
        self.data={'version':VERSION,'scope':deepcopy(scope),'run_id':uuid.uuid4().hex,
            'status':'running','chapters':{},'query_cache':{},'platform_cache':{},
            'source_ids':[],'events':[],'metrics':{'model_calls':0,'input_chars':0,
            'output_chars':0,'input_tokens':0,'output_tokens':0,'reported_usage_calls':0,
            'search_queries':0,'query_cache_hits':0,'platform_requests':0,'platform_cache_hits':0,'elapsed_seconds':0}}
        self.limits={key:int(os.getenv(env,str(default))) for key,env,default in (
            ('model_calls','COMPANY_FLOW_MAX_MODEL_CALLS',500),
            ('input_chars','COMPANY_FLOW_MAX_INPUT_CHARS',24000000),
            ('search_queries','COMPANY_FLOW_MAX_SEARCH_QUERIES',600),
            ('platform_requests','COMPANY_FLOW_MAX_PLATFORM_REQUESTS',500),
            ('elapsed_seconds','COMPANY_FLOW_MAX_SECONDS',14400))}
        if any(n<=0 for n in self.limits.values()):raise ValueError('invalid_company_flow_limits')

    def restore(self):
        key,value=_read_flow_checkpoint(self.store,self.prefix)
        if value is None:return False
        if value.get('status')=='completed':return False
        if value.get('version')!=VERSION or value.get('scope')!=self.scope:
            if self.protect_model_calls:
                raise CompanyFlowLimit(CHECKPOINT_SCOPE_STOP)
            return False
        text_cache={}
        self._restored_state_refs={}
        for name in ('reads','packages','usages','editorials'):
            item=value.get(name)
            if isinstance(item,dict) and item.get('_state_object_v1'):
                expected=self.prefix+'/state/'+name+'/'+str(item.get('sha256',''))+'.json'
                if item.get('key')!=expected or len(str(item.get('sha256','')))!=64:
                    raise ValueError('company_state_object_scope_mismatch')
                payload=self.store.get_text(expected)
                if hashlib.sha256(payload.encode()).hexdigest()!=item['sha256']:
                    raise ValueError('company_state_object_hash_mismatch')
                self._restored_state_refs[name]=item
                value[name]=self._unpack_state_text(json.loads(payload),text_cache)
        self.data=value
        checkpoint_stop=value.get('model_cost_stop') or {}
        stop=checkpoint_stop.get('reason')
        self.model_stop=(stop if stop in MODEL_STOPS_REQUIRING_REVIEW
                         and checkpoint_stop.get('requires_review',True) else None)
        self.last_state_key=key
        self.started=time.monotonic()-float(value['metrics'].get('elapsed_seconds',0))
        # At a quota ceiling cached work is still legal. New reservations keep
        # checking amount + usage, so clearing this old marker adds no calls.
        if value.get('budget_stop_reason') in self.limits and all(value['metrics'].get(k,0)<=limit for k,limit in self.limits.items()):
            self.data.pop('budget_stop_reason',None)
        return True

    def compact_restored_packages(self):
        """Call after the resume consumer has taken ownership of the unpacked packages."""
        for name in ('reads','packages','usages','editorials'):
            value=self.data.get(name)
            if isinstance(value,dict) and value and not value.get('_state_object_v1'):
                self.data[name]=self._restored_state_refs.get(name) or self.pack_state(name,value)
        self._restored_state_refs.clear()

    def save(self):
        with self.lock:
            self.data['metrics']['elapsed_seconds']=round(time.monotonic()-self.started,3)
            self.data['limits']=dict(self.limits)
            raw=json.dumps(self.data,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)
            digest=hashlib.sha256(raw.encode()).hexdigest()
            key=self.prefix+'/'+digest+'.json'
            self.store.put_text(key,raw,'application/json; charset=utf-8')
            pointer=json.dumps({'key':key,'sha256':digest})
            if self.store.mode=='local':
                path=self.store._local_path(self.prefix+'/current.json')
                path.parent.mkdir(parents=True,exist_ok=True)
                temporary=path.with_name('current.'+uuid.uuid4().hex+'.tmp')
                try:
                    temporary.write_text(pointer,encoding='utf-8')
                    # Antivirus/indexer readers can briefly lock the pointer on Windows.
                    for attempt in range(5):
                        try:
                            os.replace(temporary,path)
                            break
                        except PermissionError:
                            if attempt==4:raise
                            time.sleep(.05*(attempt+1))
                finally:temporary.unlink(missing_ok=True)
            else:self.store.put_text(self.prefix+'/current.json',pointer,'application/json; charset=utf-8')
            previous=self.last_state_key;self.last_state_key=key
            if previous and previous!=key:
                try:self.store.delete_object(previous)
                except Exception:pass  # Final scoped cleanup also removes old snapshots.

    def cached(self,kind,key):
        value=self.data[kind].get(key)
        if value is None:return None
        if not value.get('_cache_object_v1'):return deepcopy(value)
        expected=self.prefix+'/cache/'+kind+'/'+str(value.get('sha256',''))+'.json'
        if value.get('key')!=expected:raise ValueError('company_cache_object_scope_mismatch')
        raw=self.store.get_text(expected)
        if hashlib.sha256(raw.encode()).hexdigest()!=value['sha256']:
            raise ValueError('company_cache_object_hash_mismatch')
        return json.loads(raw)

    def pack_state(self,name,value):
        """Freeze completed packages once per checkpoint, retaining every byte."""
        if name not in {'reads','packages','usages','editorials'}:raise ValueError('invalid_company_state_field')
        if not value:return deepcopy(value)
        raw=json.dumps(self._pack_state_text(value),ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)
        digest=hashlib.sha256(raw.encode()).hexdigest()
        key=self.prefix+'/state/'+name+'/'+digest+'.json'
        self.store.put_text(key,raw,'application/json; charset=utf-8')
        return {'_state_object_v1':True,'key':key,'sha256':digest}

    def _pack_state_text(self,value):
        if isinstance(value,str) and len(value)>=1000:
            digest=hashlib.sha256(value.encode()).hexdigest()
            key=self.prefix+'/state/text/'+digest+'.txt'
            if digest not in self._written_state_texts:
                self.store.put_text(key,value,'text/plain; charset=utf-8');self._written_state_texts.add(digest)
            return {'_state_text_v1':True,'key':key,'sha256':digest}
        if isinstance(value,list):return [self._pack_state_text(v) for v in value]
        if isinstance(value,dict):
            result={k:self._pack_state_text(v) for k,v in value.items()}
            # Preserve even literal data whose field names resemble our markers.
            return {'_state_literal_dict_v1':result} if any(k in value for k in ('_state_text_v1','_state_literal_dict_v1')) else result
        return value

    def _unpack_state_text(self,value,cache):
        if isinstance(value,list):return [self._unpack_state_text(v,cache) for v in value]
        if not isinstance(value,dict):return value
        if set(value)=={'_state_literal_dict_v1'}:
            return {k:self._unpack_state_text(v,cache) for k,v in value['_state_literal_dict_v1'].items()}
        if value.get('_state_text_v1'):
            digest=str(value.get('sha256',''));key=self.prefix+'/state/text/'+digest+'.txt'
            if value.get('key')!=key or len(digest)!=64:raise ValueError('company_state_text_scope_mismatch')
            if key not in cache:
                raw=self.store.get_text(key)
                if hashlib.sha256(raw.encode()).hexdigest()!=digest:raise ValueError('company_state_text_hash_mismatch')
                cache[key]=raw
                self._written_state_texts.add(digest)
            return cache[key]
        return {k:self._unpack_state_text(v,cache) for k,v in value.items()}

    def remember(self,kind,key,value,*,persist=True):
        # Native provider responses live once, outside the small checkpoint.
        # Re-saving a chapter must not duplicate every earlier search body.
        raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)
        digest=hashlib.sha256(raw.encode()).hexdigest()
        object_key=self.prefix+'/cache/'+kind+'/'+digest+'.json'
        self.store.put_text(object_key,raw,'application/json; charset=utf-8')
        self.data[kind][key]={'_cache_object_v1':True,'key':object_key,'sha256':digest}
        if persist:self.save()

    def check_elapsed(self):
        if time.monotonic()-self.started>self.limits['elapsed_seconds']:
            self.data['budget_stop_reason']='elapsed_seconds'
            raise CompanyFlowLimit('company_flow_time_budget_exhausted')

    def reserve(self, key, amount=1):
        with self.lock:
            m=self.data['metrics']
            self.check_elapsed()
            if m.get(key,0)+amount>self.limits[key]:
                self.data['budget_stop_reason']=key
                raise CompanyFlowLimit('company_flow_'+key+'_budget_exhausted')
            m[key]=m.get(key,0)+amount

    def model_response_key(self,role,prompt):
        from report_agents.company_task_batches import model_scope
        policy=self.model_policy(role) if callable(getattr(self,'model_policy',None)) else None
        return fingerprint(['model-response-v1',self.scope,model_scope(),policy,role,prompt])

    def model_response(self,role,prompt,*,count_hit=True):
        with self.lock:
            self.data.setdefault('model_response_cache',{})
            cached=self.cached('model_response_cache',self.model_response_key(role,prompt))
            if cached is None and self.protect_model_calls:
                record=self.data.get('protected_model_requests',{}).get(hashlib.sha256(prompt.encode()).hexdigest(),{})
                if record.get('status')=='complete' and record.get('response_scope')==self.response_scope(role):
                    cached=self.cached('model_response_cache',record['response_key'])
            if cached is not None and count_hit:
                self.data['metrics']['model_response_cache_hits']=self.data['metrics'].get('model_response_cache_hits',0)+1
            return cached

    def chapter_model_usage(self, chapter):
        chapter = str(chapter)
        active = [r for r in self.data.get('protected_model_requests', {}).values()
                  if r['chapter'] == chapter and r['status'] != 'not_sent']
        protected = Counter((r.get('role'), r.get('input_sha256')) for r in active if r['status'] != 'reserved')
        remaining = protected.copy()
        legacy = []
        for event in self.data.get('events', []):
            if (event.get('kind') != 'model' or event.get('request_sent') is False
                    or event.get('request_invoked') is False):
                continue
            role = str(event.get('role') or '')
            owner = re.search(r'company_chapter_(\d+)_agent$', role)
            if (str(int(owner[1])) if owner else str(event.get('chapter'))) != chapter:
                continue
            key = (role, event.get('input_sha256'))
            if remaining[key]:
                remaining[key] -= 1
            else:
                legacy.append((key,event.get('input_chars')))
        tokens = sum(r['tokens'] for r in active)
        # Only complete receipts can settle a legacy request. A receipt that
        # could also belong to a protected request is ambiguous and stays reserved.
        receipts = defaultdict(deque)
        legacy_keys = {key for key,_ in legacy if key[1] and key not in protected}
        for item in self.data.get('model_response_usage', []):
            key = (item.get('stage'), item.get('input_sha256'))
            if key not in legacy_keys:
                continue
            inputs,outputs=_reported_token_counts(item)
            if inputs is not None and outputs is not None:
                receipts[key].append(inputs+outputs)
        for key,characters in legacy:
            if receipts[key]:
                tokens+=receipts[key].popleft()
            else:
                # Older checkpoints did not store their output ceiling. In
                # doubt reserve the supported maximum rather than charge zero.
                chars=characters if type(characters) is int and characters>0 else PROMPT_CHAR_LIMIT
                tokens+=4*chars+1024+32768
        return len(active) + len(legacy), tokens

    def preflight_model_calls(self,chapter,requests,*,settle_between_requests=False):
        """Preflight all inputs and use per-request token headroom for a serial audit."""
        if not self.protect_model_calls:return
        chapter=str(chapter)
        with self.lock:
            used,tokens=self.chapter_model_usage(chapter)
            token_headroom=CHAPTER_TOKEN_LIMIT-tokens
            remaining_calls=self.limits['model_calls']-self.data['metrics']['model_calls']
            remaining_chars=self.limits['input_chars']-self.data['metrics']['input_chars']
            cost_cap,input_price,output_price=self.model_cost_settings()
            batch_tokens=0
            batch_cost=0.0
            pending={}
            for role,prompt in requests:
                input_hash=fingerprint([role,prompt])
                prompt_digest=hashlib.sha256(prompt.encode('utf-8')).hexdigest()
                previous_role=pending.get(prompt_digest)
                if previous_role==role or self.model_response(role,prompt,count_hit=False) is not None:
                    continue
                if self.model_stop:
                    raise CompanyFlowLimit(self.model_stop)
                pending[prompt_digest]=role
                input_bound,output_bound=self.model_reservation_bounds(prompt)
                request_tokens=input_bound+output_bound
                batch_tokens+=request_tokens
                batch_cost+=(input_bound*input_price+output_bound*output_price)/1_000_000
                if len(prompt)+256>PROMPT_CHAR_LIMIT:
                    reason='company_flow_prompt_chars_limit'
                elif previous_role is not None or self.already_sent_model_prompt(prompt,prompt_digest):
                    reason='company_flow_duplicate_model_request'
                elif used+len(pending)>CHAPTER_CALL_LIMIT:
                    reason='company_flow_chapter_calls_limit'
                elif (request_tokens if settle_between_requests else batch_tokens)>token_headroom:
                    reason='company_flow_chapter_tokens_limit'
                else:
                    remaining_chars-=len(prompt)
                    exceeded=('model_calls' if len(pending)>remaining_calls
                              else 'input_chars' if remaining_chars<0 else None)
                    if exceeded:
                        self.data['budget_stop_reason']=exceeded
                        self.save()
                        raise CompanyFlowLimit('company_flow_'+exceeded+'_budget_exhausted')
                    if cost_cap>0 and self.run_cost_reserved_yuan+batch_cost>cost_cap:
                        raise CompanyFlowLimit('company_flow_estimated_cost_budget_exhausted')
                    continue
                self.stop_model(reason,chapter,role,input_hash)
                self.data['model_cost_stop'].update(preflight=True,chapter_calls_used=used,
                    additional_calls_required_at_least=len(pending),chapter_token_headroom=token_headroom,
                    batch_tokens_reserved_at_least=batch_tokens,
                    next_request_reserved_tokens=request_tokens,settle_between_requests=settle_between_requests)
                if reason=='company_flow_duplicate_model_request' and previous_role is not None:
                    # A duplicate confined to the unsent plan can be corrected and replanned after restart.
                    self.data['model_cost_stop']['requires_review']=self.already_sent_model_prompt(prompt,prompt_digest)
                self.save()
                raise CompanyFlowLimit(reason)

    @staticmethod
    def model_cost_settings():
        cost_cap=float(os.getenv('COMPANY_FLOW_RUN_ESTIMATED_YUAN','0'))
        input_price=float(os.getenv('COMPANY_FLOW_INPUT_YUAN_PER_MILLION','0.8'))
        output_price=float(os.getenv('COMPANY_FLOW_OUTPUT_YUAN_PER_MILLION','2.8'))
        if not math.isfinite(cost_cap) or cost_cap<0:
            raise ValueError('invalid_company_model_cost_cap')
        if any(not math.isfinite(v) or v<0 for v in (input_price,output_price)):
            raise ValueError('invalid_company_model_cost_rates')
        return cost_cap,input_price,output_price

    def model_reservation_bounds(self,prompt):
        output_bound=int(os.getenv('COMPANY_RELAY_MAX_OUTPUT_TOKENS','12288'))
        input_bound=len(prompt.encode('utf-8'))
        if self.protect_model_calls:
            output_bound=max(1024,min(32768,output_bound))
            input_bound+=1024
        return input_bound,output_bound

    def fits_chapter_model_tokens(self,chapter,prompt):
        """Measure headroom without recording a stop or reserving a request."""
        with self.lock:
            _,spent=self.chapter_model_usage(chapter)
            return spent+sum(self.model_reservation_bounds(prompt))<=CHAPTER_TOKEN_LIMIT

    def invoke(self, invoke, role, prompt, trace=None):
        # Exact transport receipts are not acceptance: callers always revalidate
        # them under current rules. Persist before a later stage can be paused.
        key=self.model_response_key(role,prompt)
        with self.lock:guard=self.query_locks.setdefault('model:'+key,threading.Lock())
        with guard:
            cached=self.model_response(role,prompt)
            if cached is not None:return cached['answer']
            return self._invoke_uncached(invoke,role,prompt,trace,key)

    def _invoke_uncached(self, invoke, role, prompt, trace, response_key):
        # Reserve before the request; failures still consume an actual attempt.
        reservation=None
        input_hash=fingerprint([role,prompt])
        with self.lock:
            if self.model_stop:
                raise CompanyFlowLimit(self.model_stop)
            if self.data.get('provider_retry_not_before',0)>time.time():
                from report_agents.company_transport import CompanyModelUnavailable
                raise CompanyModelUnavailable(diagnostic={'category':'protection_not_sent','blocked_by':'provider_retry_after',
                    'attempts':0,'request_invoked':False,'request_sent':False,'retryable':False,
                    'deferred_until':self.data['provider_retry_not_before'],'stage':role,'input_sha256':input_hash})
            self.check_elapsed()
            for key,amount in (('model_calls',1),('input_chars',len(prompt))):
                if self.data['metrics'].get(key,0)+amount>self.limits[key]:
                    self.data['budget_stop_reason']=key
                    raise CompanyFlowLimit('company_flow_'+key+'_budget_exhausted')
            cost_cap,input_price,output_price=self.model_cost_settings()
            # Provider-specific uncached rates; reserve UTF-8 input bytes and
            # the full output allowance even for requests that later fail.
            input_bound,output_bound=self.model_reservation_bounds(prompt)
            cost=(input_bound*input_price+output_bound*output_price)/1000000
            if cost_cap>0 and self.run_cost_reserved_yuan+cost>cost_cap:
                raise CompanyFlowLimit('company_flow_estimated_cost_budget_exhausted')
            if self.protect_model_calls:
                owner=re.search(r'company_chapter_(\d+)_agent$',role)
                chapter=owner.group(1).lstrip('0') if owner else str(self.model_chapter or 'report')
                reservation=self.reserve_model(chapter,role,prompt,input_hash,input_bound+output_bound)
            self.run_cost_reserved_yuan+=cost
            usage_start=len(self.data.get('model_response_usage', []))
            self.data['metrics']['model_calls']+=1
            self.data['metrics']['input_chars']+=len(prompt)
        started=time.monotonic()
        error=None
        inline_receipt=False
        try:
            answer=invoke(role,prompt,trace)
            with self.lock:
                self.data['metrics']['output_chars']+=len(str(answer or ''))
                self.data.setdefault('model_response_cache',{})
                # Publish the answer, usage and model event in the same final
                # checkpoint; recovery must not see a charged call with no event.
                try:
                    self.remember('model_response_cache',response_key,{'answer':answer},persist=False)
                except OSError:
                    # The provider already answered. Preserve the receipt in the checkpoint if its cache file cannot be written.
                    self.data['model_response_cache'][response_key]={'answer':answer}
                    inline_receipt=True
                if reservation is not None:
                    reservation.update(response_key=response_key,response_scope=self.response_scope(role))
            return answer
        except Exception as exc:
            from report_agents.company_transport import failure_diagnostic
            error=failure_diagnostic(exc,stage=role,input_hash=fingerprint([role,prompt]),elapsed=time.monotonic()-started)
            if error.get('category') in {'rate_limit','concurrency_limit','timeout'} and error.get('retry_after_seconds'):
                self.data['provider_retry_not_before']=time.time()+error['retry_after_seconds']
            if error.get('request_invoked') is False:
                with self.lock:
                    self.data['metrics']['model_calls']-=1
                    self.data['metrics']['input_chars']-=len(prompt)
            raise
        finally:
            with self.lock:
                stop=None
                if reservation is not None or os.getenv('COMPANY_FLOW_SETTLE_REPORTED_USAGE')=='true':
                    usage=[item for item in self.data.get('model_response_usage', [])[usage_start:]
                        if item.get('stage')==role and item.get('input_sha256')==input_hash]
                    counts=[_reported_token_counts(item) for item in usage]
                    totals=tuple(map(sum,zip(*counts))) if counts and all(None not in pair for pair in counts) else None
                    if reservation is not None:
                        stop=self.settle_model(reservation,totals,error)
                    if error is None and totals is not None:
                        actual=(totals[0]*input_price+totals[1]*output_price)/1_000_000
                        self.run_cost_reserved_yuan+=actual-cost
                    elif error and (error.get('request_invoked') is False or error.get('request_sent') is False):
                        self.run_cost_reserved_yuan-=cost
                self.data['events'].append({'kind':'model','role':role,
                'input_chars':len(prompt),'input_sha256':input_hash,
                **({'chapter':reservation['chapter']} if reservation is not None else {}),
                **({'response_storage':'checkpoint'} if inline_receipt else {}),
                'seconds':round(time.monotonic()-started,3),'error':error,
                'request_invoked':error.get('request_invoked') if error else True,
                'request_sent':error.get('request_sent') if error else True})
                try:
                    self.save()
                except OSError as exc:
                    if error is None and reservation is not None:
                        reason='company_flow_model_receipt_storage'
                        self.stop_model(reason,reservation['chapter'],role,input_hash)
                        raise CompanyFlowLimit(reason) from exc
                    raise
                if stop:
                    raise CompanyFlowLimit(stop)

    def already_sent_model_prompt(self,prompt,prompt_digest):
        previous=self.data.get('protected_model_requests',{}).get(prompt_digest)
        if previous and previous['status'] not in {'not_sent','balance'}:
            return True
        history=[e for e in self.data['events'] if e.get('kind')=='model' and e.get('input_chars')==len(prompt)
                 and e.get('request_sent') is not False and e.get('request_invoked') is not False
                 and (e.get('error') or {}).get('category')!='balance']
        hashes={fingerprint([old_role,prompt]) for old_role in {e['role'] for e in history}}
        return any(e.get('input_sha256') in hashes for e in history)

    def has_model_request(self, role, prompt):
        """Preserve the existing wire form when a task may already have been charged."""
        with self.lock:
            digest=hashlib.sha256(prompt.encode('utf-8')).hexdigest()
            return (self.already_sent_model_prompt(prompt,digest)
                    or self.model_response(role,prompt,count_hit=False) is not None)

    def reserve_model(self,chapter,role,prompt,input_hash,tokens):
        records=self.data.setdefault('protected_model_requests',{})
        digest=hashlib.sha256(prompt.encode('utf-8')).hexdigest()
        used,spent_tokens=self.chapter_model_usage(chapter)
        reason=None
        if len(prompt)+256>PROMPT_CHAR_LIMIT:reason='company_flow_prompt_chars_limit'
        elif self.already_sent_model_prompt(prompt,digest):
            reason='company_flow_duplicate_model_request'
        elif used>=CHAPTER_CALL_LIMIT:reason='company_flow_chapter_calls_limit'
        elif spent_tokens+tokens>CHAPTER_TOKEN_LIMIT:reason='company_flow_chapter_tokens_limit'
        if reason:
            self.stop_model(reason,chapter,role,input_hash)
            self.save()
            raise CompanyFlowLimit(reason)
        # Record before the SDK call so a killed worker cannot replay a request.
        row={'chapter':chapter,'role':role,'input_sha256':input_hash,'tokens':tokens,'status':'reserved'}
        records[digest]=row
        self.save()
        return row

    def response_scope(self,role):
        from report_agents.company_task_batches import model_scope
        transport={k:os.getenv(k,'') for k in ('COMPANY_REPORT_EDITOR_MAX_COMPLETION_TOKENS',
            'COMPANY_REPORT_EDITOR_REASONING_EFFORT','COMPANY_REPORT_EDITOR_THINKING_BUDGET',
            'COMPANY_RELAY_JSON_MODE_ENABLED','COMPANY_RELAY_COMPACT_JSON_ENABLED',
            'COMPANY_RELAY_ISOLATED_TRANSPORT_ENABLED')}
        return fingerprint([role,model_scope(),transport])

    def stop_model(self,reason,chapter,role,input_hash):
        self.model_stop=reason
        self.data['model_cost_stop']={'reason':reason,'chapter':chapter,'role':role,'input_sha256':input_hash}
        if reason in BALANCE_STOPS:
            self.data['model_cost_stop']['stop_id']=uuid.uuid4().hex

    def provider_balance_resume_token(self):
        return _balance_token(self.prefix,self.data)

    def confirm_provider_balance(self,token):
        with self.lock:
            if not token or token!=self.provider_balance_resume_token():return False
            self.data.pop('model_cost_stop',None)
            self.data.pop('last_protected_model_error',None)
            self.model_stop=None
            self.save()
            return True

    def settle_model(self,reservation,totals,error):
        reason=None
        if error:
            category=error['category']
            reservation['status']='error'
            if category=='balance':
                reservation['status']='balance'
                reason='company_flow_provider_balance'
            elif error.get('request_sent') is False:
                reservation.update(status='not_sent',tokens=0)
            if error.get('request_invoked') is not False:
                # A failed connection can be free while still counting toward the repeated-error stop.
                signature=[category,error.get('exception_type'),error.get('provider_error_code')]
                if self.data.get('last_protected_model_error')==signature and not reason:
                    reason=REPEATED_MODEL_STOP
                self.data['last_protected_model_error']=signature
        else:
            self.data.pop('last_protected_model_error',None)
            reservation['status']='complete'
            if totals is not None:
                actual=sum(totals)
                if actual>reservation['tokens']:reason='company_flow_token_reservation_exceeded'
                reservation['tokens']=actual
        if reason:
            self.stop_model(reason,reservation['chapter'],reservation['role'],reservation['input_sha256'])
        return reason

    def usage(self, value):
        if not isinstance(value,dict) or not value:return
        with self.lock:
            self.data.setdefault('model_response_usage',[]).append(deepcopy(value))
            m=self.data['metrics'];m['reported_usage_calls']+=1
            inputs,outputs=_reported_token_counts(value)
            m['input_tokens']+=inputs or 0
            m['output_tokens']+=outputs or 0

    def query(self, request, execute):
        # Module labels do not change the provider request; target/scope and
        # all actual search parameters do. Only successful requests are cached.
        key=fingerprint({'scope':self.scope,'request':request})
        with self.lock:guard=self.query_locks.setdefault(key,threading.Lock())
        with guard:return self._query_locked(key,execute)

    def _query_locked(self,key,execute):
        with self.lock:
            cached=self.cached('query_cache',key)
            if cached is not None:
                self.data['metrics']['query_cache_hits']+=1
                return deepcopy(cached),True
        self.reserve('search_queries')
        try:result=execute()
        except Exception:
            with self.lock:
                metrics=self.data['metrics'];metrics['search_failures']=metrics.get('search_failures',0)+1
            raise
        # Provider failures must remain retryable, never become empty success.
        rows=list(result);audit=deepcopy(getattr(result,'audit',{}))
        failed=any(r.get('status') in {'error','failed','unavailable','not_configured'}
            for r in audit.get('provider_outcomes',[]) if isinstance(r,dict))
        states=list((audit.get('engine_states') or {}).values())
        if states:
            active=[s for s in states if s.get('status') not in {'not_selected','not_configured'}]
            failed=failed or any(s.get('status')!='returned' for s in active) or not active
        success=not failed and (bool(rows) or audit.get('status') in {'success','completed','empty'}
            or bool(states))
        if success:
            with self.lock:
                self.remember('query_cache',key,{'rows':deepcopy(rows),'audit':audit})
        else:
            with self.lock:
                metrics=self.data['metrics'];metrics['search_failures']=metrics.get('search_failures',0)+1
        return {'rows':rows,'audit':audit},False

    def platform(self,provider,tool,arguments,execute):
        from company_platform import failure_kind
        from requests.exceptions import ConnectTimeout

        key=fingerprint([self.scope,provider,tool,arguments])
        with self.lock:
            guard=self.query_locks.setdefault('platform:'+key,threading.Lock())
        with guard:
            with self.lock:
                cached=self.cached('platform_cache',key)
                if cached is not None:
                    self.data['metrics']['platform_cache_hits']+=1
                    return deepcopy(cached),True
                if self.model_stop:
                    raise CompanyFlowLimit(self.model_stop)
                dispatched=self.data.setdefault('platform_requests_pending',{})
                if key in dispatched:
                    raise CompanyFlowLimit('company_flow_uncertain_platform_request')
                self.reserve('platform_requests')
                dispatched[key]={'provider':provider,'tool':tool}
                self.save()
            try:
                payload,session=execute()
            except ConnectTimeout:
                # A connection timeout occurs before sending the tool request.
                with self.lock:
                    dispatched.pop(key,None)
                    repeated=self.record_collection_outcome('platform:'+provider,'connection_timeout',tool,key)
                    self.save()
                if repeated:
                    raise CompanyFlowLimit(REPEATED_COLLECTION_STOP) from None
                raise
            except Exception as exc:
                raise CompanyFlowLimit('company_flow_uncertain_platform_request') from exc
            reason=failure_kind(payload)
            if re.fullmatch(r'HTTP 5\d{2}',str(payload.get('error') or ''),re.I):
                raise CompanyFlowLimit('company_flow_uncertain_platform_request')
            with self.lock:
                if not reason:
                    self.remember('platform_cache',key,deepcopy(payload),persist=False)
                dispatched.pop(key,None)
                repeated=False
                if reason=='quota_exceeded':
                    self.stop_model(PLATFORM_BALANCE_STOP,str(self.model_chapter or 'collection'),tool,key)
                else:
                    repeated=self.record_collection_outcome('platform:'+provider,reason,tool,key)
                self.save()
            if reason=='quota_exceeded':
                raise CompanyFlowLimit(PLATFORM_BALANCE_STOP)
            if repeated:
                raise CompanyFlowLimit(REPEATED_COLLECTION_STOP)
            return (payload,session),False

    def record_collection_outcome(self,service,reason,role,key):
        previous=self.data.setdefault('collection_error_by_service',{})
        if not reason:
            previous.pop(service,None)
            return False
        repeated=previous.get(service)==reason
        previous[service]=reason
        if repeated:
            self.stop_model(REPEATED_COLLECTION_STOP,str(self.model_chapter or 'collection'),role,key)
        return repeated

    def platform_initialization(self,provider,error):
        from company_platform import failure_kind

        service='platform-initialize:'+provider
        reason=failure_kind({'error':error})
        with self.lock:
            if reason=='quota_exceeded':
                stop=PLATFORM_BALANCE_STOP
                self.stop_model(stop,str(self.model_chapter or 'collection'),service,fingerprint(service))
            elif self.record_collection_outcome(service,reason,service,fingerprint(service)):
                stop=REPEATED_COLLECTION_STOP
            else:
                stop=None
            if reason:
                self.save()
            if stop:
                raise CompanyFlowLimit(stop)

    def web_engine(self, request, provider, execute):
        """Persist provider receipts independently so a mixed query can resume."""
        from requests.exceptions import ConnectTimeout
        from search_results import SearchResults
        from web_search import WebSearchProvider

        key=fingerprint([self.scope,request,provider])
        with self.lock:
            guard=self.query_locks.setdefault('web-engine:'+key,threading.Lock())
        with guard:
            with self.lock:
                self.data.setdefault('web_engine_cache',{})
                cached=self.cached('web_engine_cache',key)
                if cached is not None:
                    if error:=cached.get('rejection'):
                        raise RecordedWebRejection(error['reason'],error['http_status'])
                    self.data['metrics']['web_engine_cache_hits']=self.data['metrics'].get('web_engine_cache_hits',0)+1
                    return SearchResults(deepcopy(cached['rows']),audit={**cached['audit'],'company_engine_reused':True})
                if self.model_stop:
                    raise CompanyFlowLimit(self.model_stop)
                pending=self.data.setdefault('web_engine_requests_pending',{})
                if pending:
                    raise CompanyFlowLimit('company_flow_uncertain_web_request')
                self.check_elapsed()
                pending[key]={'provider':provider}
                self.data['metrics']['web_engine_requests']=self.data['metrics'].get('web_engine_requests',0)+1
                self.save()
            try:
                result=execute()
            except ConnectTimeout:
                with self.lock:
                    pending.pop(key,None)
                    if self.data.pop('last_web_engine_connection_failure',None)==provider:
                        self.data.setdefault('collection_error_by_service',{}).setdefault('web:'+provider,'connection_timeout')
                    repeated=self.record_collection_outcome('web:'+provider,'connection_timeout',provider,key)
                    self.save()
                if repeated:
                    raise CompanyFlowLimit(REPEATED_COLLECTION_STOP) from None
                raise
            except Exception as exc:
                reason=WebSearchProvider._search_failure_reason(exc)
                code=getattr(getattr(exc,'response',None),'status_code',None)
                if reason!='quota_exceeded' and code not in {400,401,403,404,429}:
                    raise CompanyFlowLimit('company_flow_uncertain_web_request') from exc
                with self.lock:
                    repeated=False
                    if reason=='quota_exceeded':
                        self.stop_model(WEB_BALANCE_STOP,'collection',provider,key)
                    else:
                        self.remember('web_engine_cache',key,{'rejection':{'reason':reason,'http_status':code}},persist=False)
                        repeated=self.record_collection_outcome('web:'+provider,f'{reason}:{code}',provider,key)
                    pending.pop(key,None)
                    self.save()
                if reason=='quota_exceeded':
                    raise CompanyFlowLimit(WEB_BALANCE_STOP) from exc
                if repeated:
                    raise CompanyFlowLimit(REPEATED_COLLECTION_STOP) from exc
                raise
            with self.lock:
                self.remember('web_engine_cache',key,{'rows':list(result),'audit':getattr(result,'audit',{})},persist=False)
                pending.pop(key,None)
                self.record_collection_outcome('web:'+provider,'',provider,key)
                self.save()
            return result
