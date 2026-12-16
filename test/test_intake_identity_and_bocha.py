import sys
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace

import requests
import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from research_api import _identity_skeleton
from research_workflow import ResearchWorkflow
from report_agents.person_report_agent import PersonReportAgent
from web_search import WebSearchProvider


def test_company_identity_skeleton_from_lightweight_text():
    result = _identity_skeleton(
        "公司名称：北京示例科技有限公司\n统一社会信用代码：91110108MA01234567\n所属行业：人工智能软件",
        "company",
    )
    assert result["company_name"] == "北京示例科技有限公司"
    assert result["official_identifier"] == "91110108MA01234567"
    assert result["industry"] == "人工智能软件"


def test_person_identity_skeleton_includes_affiliation():
    result = _identity_skeleton(
        "姓名：梁浩辉\n公司名称：示例资本有限公司\n职位：董事总经理",
        "person",
    )
    assert result["target_name"] == "梁浩辉"
    assert "示例资本有限公司" in result["affiliation"]
    assert "董事总经理" in result["affiliation"]


def test_bocha_result_is_normalized(monkeypatch):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    monkeypatch.setenv("BOCHA_FETCH_ENABLED", "true")
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"code": 200, "data": {"webPages": {"value": [{"name": "示例结果", "url": "https://example.com/a", "snippet": "摘要", "siteName": "示例站"}]}}}
    provider = WebSearchProvider()
    with patch("web_search.requests.post", return_value=response), patch.object(
        provider, "fetch_url", return_value={"status": "done", "content": "抓取后的网页正文", "error": ""}
    ):
        rows = provider._search_bocha("示例查询", 3)
    assert rows[0]["metadata"]["provider"] == "bocha"
    assert rows[0]["url"] == "https://example.com/a"
    assert rows[0]["content"] == "抓取后的网页正文"
    assert rows[0]["metadata"]["fetch_status"] == "done"


@pytest.mark.parametrize("mode", ["bocha", "multi"])
def test_bocha_domain_filters_reach_native_api_in_both_search_modes(monkeypatch, mode):
    monkeypatch.setenv("BOCHA_API_KEY", "test-key")
    monkeypatch.setenv("BOCHA_FETCH_ENABLED", "false")
    monkeypatch.setenv("WEB_SEARCH_PROVIDER", mode)
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"code": 200, "data": {"webPages": {"value": [
        {"name": "Official result", "url": "https://example.com/a", "snippet": "Source text"}
    ]}}}
    provider = WebSearchProvider()
    with patch("web_search.requests.post", return_value=response) as post:
        rows = provider.search("target role", 3,
            include_domains=["example.com", "official.example", "example.com"],
            exclude_domains=["blocked.example"], preferred_providers=["bocha"])
    assert len(rows) == 1
    post.assert_called_once()
    body = post.call_args.kwargs["json"]
    assert body["query"] == "target role"
    assert body["include"] == "example.com,official.example"
    assert body["exclude"] == "blocked.example"


def test_pdf_url_returning_html_is_not_sent_to_pdf_parser(monkeypatch):
    response = Mock()
    response.raise_for_status.return_value = None
    response.headers = {"Content-Type": "application/pdf"}
    response.url = "https://example.com/report.pdf"
    response.content = b"<script>location.href='/challenge'</script>"
    provider = WebSearchProvider()
    parser = Mock(side_effect=AssertionError("PDF parser must not be called"))
    monkeypatch.setattr(provider, "_extract_pdf_text", parser)

    with patch("web_search.requests.get", return_value=response):
        result = provider._fetch_url_once(response.url, 3, 1000, "test-agent", "desktop")

    assert result["status"] == "invalid_pdf_response"
    assert result["error"] == "pdf_url_returned_html"
    parser.assert_not_called()


@pytest.mark.parametrize("content_type,meta,encoding", [
    ("text/html", "", "utf-8"),
    ("text/html", '<meta charset="gb18030">', "gb18030"),
    ("text/html; charset=gb18030", "", "gb18030"),
])
def test_original_html_decode_preserves_person_names(content_type, meta, encoding):
    response = requests.Response()
    response.status_code = 200
    response.url = "https://example.com/bio"
    response.headers["Content-Type"] = content_type
    response.encoding = "ISO-8859-1"
    response._content = f"<html><head>{meta}</head><body><article>林知远参与团队研发工作。</article></body></html>".encode(encoding)
    with patch("web_search.requests.get", return_value=response):
        result = WebSearchProvider()._fetch_url_once(response.url, 3, 1000, "test-agent", "desktop")
    assert result["status"] == "done"
    assert "林知远参与团队研发工作" in result["content"]


def test_utf8_security_check_is_not_accepted_as_article_content():
    response = requests.Response()
    response.status_code = 200
    response.url = "https://example.com/article"
    response.headers["Content-Type"] = "text/html"
    response.encoding = "ISO-8859-1"
    response._content = "<html><body>正在进行安全检测，为保障访问安全，正在检测当前网络环境。</body></html>".encode("utf-8")
    with patch("web_search.requests.get", return_value=response):
        result = WebSearchProvider()._fetch_url_once(response.url, 3, 1000, "test-agent", "desktop")
    assert result["status"] == "blocked_or_challenge"
    assert result["content"] == ""


def test_multi_search_quarantines_provider_after_403(monkeypatch):
    provider = WebSearchProvider()
    forbidden = requests.HTTPError("forbidden")
    forbidden.response = Mock(status_code=403)
    failing_engine = Mock(side_effect=forbidden)
    healthy_engine = Mock(return_value=[{"url": "https://example.com/ok", "credibility_score": 80}])
    provider.engines = [("tavily", failing_engine), ("serper", healthy_engine)]
    monkeypatch.setenv("TAVILY_API_KEY", "bad-key")
    monkeypatch.setenv("SERPER_API_KEY", "good-key")

    assert provider.multi_engine_search("first", 5)[0]["url"] == "https://example.com/ok"
    assert provider.multi_engine_search("second", 5)[0]["url"] == "https://example.com/ok"
    assert failing_engine.call_count == 1
    assert healthy_engine.call_count == 2


def test_company_credit_code_drives_lookup_without_replacing_the_name():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    project = SimpleNamespace(title='用友网络尽调报告', target_name='用友网络', target_type='company')
    prepared = workflow._prepare_structured_entity_intake(project, {
        'target_type': 'company', 'target_name': '用友网络', 'official_identifier': '91110000600001760P',
    })
    assert prepared['structured_target_candidates'] == ['91110000600001760P', '用友网络']
    assert prepared['structured_target'] == prepared['company_name'] == project.target_name == '用友网络'
    assert workflow._requested_company_credit_code(prepared) == '91110000600001760P'
    assert workflow._structured_entity_matches_request(
        '企业名称：用友网络科技股份有限公司\n统一社会信用代码：91110000600001760P',
        {'query': '用友网络'}, prepared,
    ) == (True, 'credit_code_match')
    assert workflow._structured_entity_matches_request(
        '企业名称：其他科技股份有限公司\n统一社会信用代码：91110000600001760P',
        {'query': '91110000600001760P'}, prepared,
    ) == (False, 'enterprise_name_field_mismatch')


def test_person_target_is_not_replaced_by_same_name_company():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    project = SimpleNamespace(
        title="阿里巴巴人物背调", target_name="马云", target_type="person", industry="互联网", description="", sources=[]
    )
    intake = {"target_name": "马云", "target_type": "person", "company_name": "马云", "affiliation": ""}
    prepared = workflow._prepare_structured_entity_intake(project, intake)
    assert prepared.get("structured_target") is None
    assert project.target_name == "马云"


def test_person_affiliated_brand_drives_structured_lookup_without_overwriting_person():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    project = SimpleNamespace(
        title="马云人物背调", target_name="马云", target_type="person", industry="互联网", description="", sources=[]
    )
    intake = {
        "target_name": "马云",
        "target_type": "person",
        "company_name": "马云",
        "affiliation": "阿里巴巴 / 创始人",
    }
    prepared = workflow._prepare_structured_entity_intake(project, intake)
    assert prepared["structured_target"] == "阿里巴巴"
    assert prepared["associated_company"] == "阿里巴巴"
    assert project.target_name == "马云"


def test_person_role_without_company_does_not_drive_structured_lookup():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    project = SimpleNamespace(
        title="马云人物背调", target_name="马云", target_type="person", industry="互联网", description="", sources=[]
    )
    prepared = workflow._prepare_structured_entity_intake(
        project,
        {"target_name": "马云", "target_type": "person", "company_name": "马云", "affiliation": "创始人"},
    )
    assert prepared.get("structured_target") is None


def test_person_full_legal_affiliated_company_can_drive_structured_lookup():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    project = SimpleNamespace(
        title="人物背调", target_name="示例人物", target_type="person", industry="", description="", sources=[]
    )
    prepared = workflow._prepare_structured_entity_intake(
        project,
        {"target_name": "示例人物", "target_type": "person", "affiliation": "北京示例科技有限公司 / CEO"},
    )
    assert prepared["structured_target"] == "北京示例科技有限公司"
    assert project.target_name == "示例人物"


def test_person_search_expands_core_due_diligence_dimensions():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    queries = workflow._expand_search_queries(
        {"modules": []},
        {"target_name": "马云", "target_type": "person", "affiliation": "阿里巴巴 / 创始人", "industry": "互联网"},
    )
    text = "\n".join(item["query"] for item in queries)
    modules = {item["module"] for item in queries}
    assert "教育背景" in text
    assert "工作经历" in text
    assert "裁判文书" in text
    assert "关联交易" in text
    assert "经营业绩" in text
    assert {"身份核验", "教育与履历", "经营业绩", "关联利益", "司法信用"}.issubset(modules)


def test_person_source_filter_rejects_generic_and_same_name_noise():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    intake = {"target_type": "person", "target_name": "马云", "affiliation": "阿里巴巴 / 创始人"}
    assert workflow._person_source_is_relevant("马云人物简介", "阿里巴巴创始人及其教育经历", intake)
    assert not workflow._person_source_is_relevant("个人贷款风险分析", "银行个人信用风险通用知识", intake)
    assert not workflow._person_source_is_relevant("上海马云标识有限公司", "法定代表人马云，经营标识服务", intake)


def test_gap_queries_route_online_sources_and_skip_offline_only_items():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    rows = workflow._gap_queries({}, {"target_name": "示例科技"}, [
        "融资方与工商变更待核验",
        "专利及软件著作权缺少证据",
        "客户合同和银行流水待核验",
    ])
    text = "\n".join(row["query"] for row in rows)
    assert "融资公告" in text
    assert "cnipa.gov.cn" in text
    assert "银行流水" not in text


def test_relationship_graph_replaces_mermaid_inside_existing_section():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    report = """## 2. 工商与治理\n\n### 股东/实控人/关联方关系网图\n\n```mermaid\ngraph LR\nC-->S\n```\n\n节点表。\n\n## 3. 历史沿革\n"""
    result = workflow._insert_relationship_graph(report, "projects/1/relationship.svg", "company")
    assert "graph LR" not in result
    assert result.count("![核心关系网络图]") == 1
    assert result.index("![核心关系网络图]") < result.index("## 3. 历史沿革")


def test_resume_screenshot_builds_person_search_anchors():
    text = """Kevin Leung 梁浩辉
University of Oxford
CFA Charter Holder
BMW ArcherMind (50-50 JV between BMW and ArcherMind) (Nanjing)
The largest digital car software R&D center of BMW in China
Founding CEO"""
    result = _identity_skeleton(text, "person")
    assert result["target_name"] == "Kevin Leung 梁浩辉"
    assert "BMW ArcherMind" in result["affiliation"]
    assert "Founding CEO" in result["affiliation"]
    assert result["industry"] == "汽车软件与数字化研发"
    assert "University of Oxford" in result["identity_anchors"]
    assert "BMW ArcherMind" in result["identity_anchors"]


def test_failed_image_extraction_is_not_used_as_fact():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    source = SimpleNamespace(
        content="[解析失败，原始文件已保留] resume.png RuntimeError: quota exceeded",
        summary="",
        source_metadata={"extraction_status": "failed"},
    )
    assert workflow._is_failed_extraction_source(source)


def test_missing_evidence_is_normalized_to_unknown_not_low_risk():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    result = workflow._normalize_risk_unknowns({
        "overall_score": 10,
        "risk_level": "low",
        "dimensions": [{"name": "法律合规风险", "score": 10, "level": "low", "reason": "未检索到负面记录", "evidence_sources": []}],
    })
    assert result["risk_level"] == "unknown"
    assert result["overall_score"] is None
    assert result["dimensions"][0]["level"] == "unknown"


def test_structured_brand_result_rejects_unverified_vertical_subsidiary():
    workflow = ResearchWorkflow.__new__(ResearchWorkflow)
    ok, reason = workflow._structured_entity_matches_request(
        "企业名称：杭州阿里巴巴广告有限公司",
        {"query": "阿里巴巴"},
        None,
    )
    assert not ok
    assert reason == "brand_query_resolved_to_subsidiary"
    assert not workflow._is_usable_company_anchor("管理有限公司")
    assert workflow._is_usable_company_anchor("阿里巴巴")


def test_person_report_parser_does_not_treat_subheadings_as_chapters():
    report = "## 1. First\n### 1.1 Detail\nbody\n## 2. Second\n### 2.1 Detail\nbody"
    assert set(PersonReportAgent()._split_numbered_sections_strict(report)) == {1, 2}
def test_quick_company_entry_recovers_lost_create_and_attaches_to_existing_worker(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime
    from threading import Event
    from uuid import uuid4

    from fastapi import FastAPI, Header
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import research_api
    from company_chapters import normalize_selection
    from company_requirements import selected_platform_tools
    from models import ResearchArtifact, ResearchProject, User

    engine=create_engine('sqlite:///'+(tmp_path/'quick-company.sqlite').as_posix())
    for table in (User.__table__,ResearchProject.__table__,ResearchArtifact.__table__):
        table.create(engine)
    sessions=sessionmaker(bind=engine)
    with sessions() as session:
        session.add_all(User(id=n,username=f'test-{n}',password_hash='fixture') for n in (1,2))
        session.commit()

    def database():
        with sessions() as session:
            yield session

    def account(x_test_user: int = Header(default=1)):
        with sessions() as session:
            return session.get(User,x_test_user)

    running,attached,released=Event(),Event(),Event()
    dispatched=[]
    plans=[]
    original_subscribe=research_api._subscribe_running_project
    clock={'now':datetime(2026,12,8,23,50)}
    class TestClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock['now']

    def subscribe(*args):
        original_subscribe(*args)
        attached.set()

    def fake_workflow(db, project, *args, intake, **kwargs):
        dispatched.append((project.id,intake))
        if len(dispatched)==1:
            assert args[:2]==([],[])
        workflow=research_api.research_workflow
        normalized=workflow._normalize_intake(project,intake,[],[])
        entity=workflow.resolve_business_entity(project,normalized)
        plans.append(workflow.plan_research(project,entity))
        emit=kwargs.get('emit')
        if emit:
            emit({'type':'trace_step','stage':'report','run_started':True,'status':'running'})
        running.set()
        assert released.wait(8)
        project.status='completed'
        db.commit()
        return [],0

    monkeypatch.setattr(research_api,'SessionLocal',sessions)
    monkeypatch.setattr(research_api,'datetime',TestClock)
    monkeypatch.setattr(research_api.research_store,'put_text',lambda key,*args:key)
    monkeypatch.setattr(research_api,'_refresh_failed_upload_ocr',lambda *args:{})
    monkeypatch.setattr(research_api,'_save_workflow_trace',lambda *args:None)
    monkeypatch.setattr(research_api,'_subscribe_running_project',subscribe)
    monkeypatch.setattr(research_api.research_workflow,'run_project',fake_workflow)
    app=FastAPI()
    app.include_router(research_api.router)
    app.dependency_overrides[research_api.get_db]=database
    app.dependency_overrides[research_api.get_current_user]=account

    name,credit='用友网络科技股份有限公司','91110000600001760P'
    create={'title':name+'尽调报告','target_name':name,'target_type':'company',
            'unified_social_credit_code':credit,'creation_request_id':str(uuid4())}
    with TestClient(app) as client:
        first=client.post('/research/projects',json=create)
        retry=client.post('/research/projects',json=create)
        assert first.status_code==retry.status_code==200
        pid=first.json()['id']
        assert retry.json()['id']==pid
        assert client.post('/research/projects',json={**create,'target_name':'其他公司'}).status_code==409
        another=client.post('/research/projects',json=create,headers={'X-Test-User':'2'})
        assert another.status_code==200 and another.json()['id']!=pid
        url=f'/research/projects/{pid}/run/stream'
        stale={'target_type':'industry','company_name':'其他公司','official_identifier':'其他主体代码'}
        initial={**stale,'company_creation_request_id':create['creation_request_id'],
                 'focus_modules':['company.ch05'],'ai_search_enabled':False,
                 'search_queries':['其他主体查询'],'focus_questions':['其他主体问题']}
        assert client.post(url,json={**initial,'company_creation_request_id':str(uuid4())}).status_code==409
        with ThreadPoolExecutor(max_workers=2) as pool:
            start=pool.submit(client.post,url,json=initial)
            try:
                assert running.wait(8)
                blocked=client.post(f"/research/projects/{another.json()['id']}/run/stream",
                                    json={'target_type':'company'},headers={'X-Test-User':'2'})
                assert '研究任务名额已占用' in blocked.text and 'run_started' not in blocked.text
                def remote_lease(*args):
                    raise research_api.ProjectRunningElsewhere(409,'后台工作器已持有任务锁')
                with monkeypatch.context() as remote:
                    remote.setattr(research_api,'_mark_project_running',remote_lease)
                    acknowledged=client.post(url,json=initial)
                assert '"type": "workflow_running_elsewhere"' in acknowledged.text
                assert '"is_running": true' in acknowledged.text and '"run_started"' not in acknowledged.text
                assert len(dispatched)==1
                reconnect=pool.submit(client.post,url,json=initial)
                assert attached.wait(8)
            finally:
                released.set()
            started=start.result(timeout=10).text
            assert '"type": "result"' in started and '"run_started": true' in started
            reconnected=reconnect.result(timeout=10).text
            assert '已接入后台运行中的工作流' in reconnected and '"run_started": true' in reconnected
        completed=client.post('/research/projects',json=create).json()
        assert completed['id']==pid and completed['status']=='completed'
        late=client.post(url,json=initial)
        assert 'initial_start_already_handled' in late.text and '"status": "completed"' in late.text
        assert '"run_started": true' not in late.text
        assert len(dispatched)==1
        clock['now']=datetime(2026,12,9,0,15)
        resumed=client.post(f'/research/projects/{pid}/run',json={**stale,'as_of_date':'2026-12-09'})
        assert resumed.status_code==200
        stored=client.get(f'/research/projects/{pid}/run-intake').json()['intake']
        assert stored['company_name']==name and stored['official_identifier']==credit
        assert stored['as_of_date']=='2026-12-08'
    assert [project_id for project_id,_ in dispatched]==[pid,pid]
    for _,intake in dispatched:
        assert intake['target_type']=='company'
        assert intake['company_name']==name and intake['official_identifier']==credit
        assert intake['as_of_date']=='2026-12-08'
        assert intake['ai_search_enabled'] and intake['focus_modules']==normalize_selection(None)
        assert selected_platform_tools(intake,'qcc') and selected_platform_tools(intake,'xiniu')
    for plan in plans:
        assert plan['target_name']==name and plan['official_identifier']==credit
        assert plan['research_type']=='商业尽调'
        assert [item['name'] for item in plan['modules']]==normalize_selection(None)
        assert plan['chapter_research_tasks'] and plan['company_requirements']


def test_existing_company_recovers_cutoff_from_matching_checkpoint(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    import research_api
    from company_flow_state import FlowJournal, company_checkpoint_as_of_date
    from models import ResearchArtifact, ResearchProject, User
    from research_store import ResearchObjectStore

    store=ResearchObjectStore()
    store.mode='local'
    store.local_root=tmp_path/'objects'
    monkeypatch.setattr(research_api,'research_store',store)
    engine=create_engine('sqlite://')
    for table in (User.__table__, ResearchProject.__table__, ResearchArtifact.__table__):
        table.create(engine)
    name,code='用友网络科技股份有限公司','91110000600001760P'
    scope={'target_name':name,'official_identifier':code,'as_of_date':'2026-12-04'}
    with Session(engine) as db:
        user=User(username='cutoff-test',password_hash='fixture')
        db.add(user)
        db.flush()
        project=ResearchProject(title='历史任务',target_name=name,target_type='company',status='paused',created_by_id=user.id)
        db.add(project)
        db.flush()
        saved={'company_name':name,'official_identifier':code}
        db.add(ResearchArtifact(project_id=project.id,artifact_type='project_intake',title='项目参数',
                                content='{}',artifact_metadata=saved))
        db.commit()
        journal=FlowJournal(store,project.id,scope)
        journal.data['metrics']['model_calls']=2
        journal.save()
        assert not company_checkpoint_as_of_date(store,project.id,'另一公司',code)
        assert not company_checkpoint_as_of_date(store,project.id,name,'different')
        intake={}
        research_api._save_project_intake(db,project,intake)
        assert intake['as_of_date']==scope['as_of_date']
        resumed=FlowJournal(store,project.id,{**scope,'as_of_date':intake['as_of_date']})
        assert resumed.restore() and resumed.data['metrics']['model_calls']==2
