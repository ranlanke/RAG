"""Fourteen isolated chapter writers; deterministic tables remain evidence-bound."""
import hashlib
import json
import re
import threading
from company_chapters import chapter, prompt_contract, VERSION


class CompanyChapterAgent:
    def __init__(self, number, project, emit, trace_emit=None):
        self.spec = chapter(number)
        self.project = project
        self.emit = emit
        self.trace_emit = trace_emit
        self._lock = threading.Lock()
        self.model_calls = 0

    @property
    def number(self):
        return self.spec['chapter']

    def _event(self, label, status, **extra):
        self.emit(self.trace_emit, 'report', self.spec['agent_id'], label,
            self.spec['title'], status=status, chapter=self.number,
            chapter_id=self.spec['id'], template_version=VERSION, **extra)

    def execute(self, operation, *, phase='evidence_render'):
        self._event('章节Agent开始', 'running', phase=phase)
        try:
            text = operation()
            headings = [int(n) for n in re.findall(r'(?m)^##\s+(\d+)[.、．]', text or '')]
            if any(n != self.number for n in headings):
                raise ValueError('Chapter agent attempted to write another chapter.')
            if not headings:
                text = f"## {self.number}. {self.spec['title']}\n\n" + str(text or '')
            self._event('章节Agent完成', 'done', phase=phase)
            return text
        except Exception:
            self._event('章节Agent未完成', 'error', phase=phase)
            raise

    def model_request(self, role, prompt):
        if any(token in role for token in ('审稿','复审','局部修改','正文聚焦','小结补写','核对','格式','定位','重核','用途','归属修复','主张核验','主张复核','整章实用验收')):
            context={'chapter':self.number,'chapter_id':self.spec['id'],'title':self.spec['title'],
                'target':str(self.project.target_name),'scope_description':self.spec['description']}
            bound=('当前是独立核对或局部编辑任务。章节描述仅用于确定范围，不要求补齐模板、模仿表达示例或新增分析。'
                '以本次具体核对标准和原文为准；未取得的资料不能补写为事实。\n'
                +json.dumps(context,ensure_ascii=False)+'\n'+prompt)
        else:bound = prompt_contract(self.number, str(self.project.target_name)) + prompt
        return role+'｜'+self.spec['agent_id'],bound

    def invoke(self, invoke, role, prompt, trace_emit=None):
        stage,bound=self.model_request(role,prompt)
        if any(name in role for name in ('章节证据整合','章节整合写作','章节分批','章节原文保留审稿','核心事实逐段审稿','章节一致性审稿','主张核验','主张复核','审稿问题交叉核验','整章实用验收')):
            from .company_task_batches import size,DISPATCH_BYTES
            if size(bound)>DISPATCH_BYTES:
                from .company_transport import CompanyModelUnavailable
                raise CompanyModelUnavailable(attempted=False,diagnostic={'category':'input_budget',
                    'blocked_by':'bounded_chapter_task','attempts':0,'request_invoked':False,
                    'request_sent':False,'retryable':False})
        with self._lock:
            self.model_calls += 1
        self._event('章节Agent模型调用', 'running',
                    prompt_sha256=hashlib.sha256(bound.encode()).hexdigest())
        return invoke(stage, bound,
                      self.trace_emit if trace_emit is None else trace_emit)

    def metadata(self):
        journal=getattr(self.project,'_company_flow_journal',None)
        actual=sum(e.get('kind')=='model' and e.get('request_invoked') is True and
            str(e.get('role','')).endswith('｜'+self.spec['agent_id']) for e in journal.data.get('events',[])) if journal else self.model_calls
        return {'chapter': self.number, 'chapter_id': self.spec['id'],
            'agent_id': self.spec['agent_id'], 'title': self.spec['title'],
            'template_version': VERSION, 'template_cells': self.spec['source_cells'],
            'few_shot_status': self.spec['few_shot']['status'], 'model_calls':actual,
            'model_step_calls':self.model_calls,'count_basis':'actual_sdk_invocations' if journal else 'step_invocations_without_journal'}


def create_chapter_agents(project, emit, trace_emit=None):
    return {n: CompanyChapterAgent(n, project, emit, trace_emit) for n in range(1, 15)}
