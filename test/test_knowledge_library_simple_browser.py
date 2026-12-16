"""Actual Vue/Element Plus UI with synthetic API fixtures; no model or production writes.

Run with KNOWLEDGE_TEST_FRONTEND pointing to a captured release plus candidate assets.
"""
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse
import functools, json, os, re, threading
from playwright.sync_api import sync_playwright, expect


def run():
    root=Path(__file__).resolve().parents[1]
    frontend=Path(os.environ.get('KNOWLEDGE_TEST_FRONTEND',root/'frontend'))
    output=Path(os.environ.get('KNOWLEDGE_TEST_OUTPUT',root/'work/knowledge-library-validation'));output.mkdir(parents=True,exist_ok=True)
    index=(frontend/'index.html').read_text(encoding='utf-8')
    styles='\n'.join(re.findall(r'<link[^>]+rel="stylesheet"[^>]*>',index))
    scripts='\n'.join(tag.replace(' defer','') for tag in re.findall(r'<script defer src="[^"]+"></script>',index) if any(n in tag for n in ('vendor/','safe-markdown','knowledge-','company-knowledge.')))
    html='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">STYLES
<style>body{margin:0}#app{max-width:100%;padding:16px;box-sizing:border-box}.test-nav{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px}.test-nav button{padding:8px}</style></head><body><div id="app"><nav class="test-nav" aria-label="测试侧栏"><button @click="$refs.kb.browseLibrary()">全部资料库入口</button><button v-for="d in departments" @click="$refs.kb.openDepartment(d.id)">{{d.label}}入口</button></nav><company-knowledge ref="kb"/></div>SCRIPTS<script>localStorage.setItem('accessToken','synthetic-ui-test');window.testApp=Vue.createApp({components:{CompanyKnowledge},data(){return {departments:[{id:'market',label:'市场部'},{id:'project',label:'项目部'},{id:'policy',label:'制度文件'},{id:'expert',label:'专家资料'}]}}}).use(ElementPlus).mount('#app');window.kb=testApp.$refs.kb;</script></body></html>'''.replace('STYLES',styles).replace('SCRIPTS',scripts)
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            if self.path=='/test-ui':
                data=html.encode();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            else:super().do_GET()
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(frontend)))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    projects=[dict(id=d,name=n,department=dep,category='项目原件',can_manage=d!='pol',owner='alice',document_count=3,confidentiality='internal',visibility='members',readers=[],tags=[],industry='',description='合成项目资料',created_at='2026-12-01T00:00:00Z',updated_at='2026-12-10T00:00:00Z') for d,n,dep in [('mar','市场研究','market'),('pro','测试尽调项目','project'),('pol','内部制度','policy'),('exp','专家研究资料','expert')]]
    folders=[dict(id='f1',project_id='pro',parent_id='',name='原始资料'),dict(id='f2',project_id='pro',parent_id='f1',name='财务材料'),dict(id='f3',project_id='pro',parent_id='',name='访谈记录'),dict(id='foreign',project_id='mar',parent_id='',name='其他部门私有目录')]
    docs=[]
    for id,title,project,folder,dep,readable,state in [('d1','项目说明.txt','pro','','project',True,'ready'),('d2','经营数据.txt','pro','f1','project',True,'ready'),('d3','财务摘要.txt','pro','f2','project',True,'ready'),('d4','市场洞察.txt','mar','','market',True,'ready'),('d5','员工手册.txt','pol','','policy',True,'ready'),('d6','专家纪要.txt','exp','','expert',True,'ready'),('root','共享阅读指引.txt','','','market',True,'ready'),('locked','受限资料.txt','pro','','project',False,'ready'),('failed','失败文件.txt','pro','','project',True,'failed')]:
        docs.append(dict(id=id,title=title,knowledge_project_id=project,folder_id=folder,department=dep,is_root=not project,project=next((p['name'] for p in projects if p['id']==project),''),category='项目原件',can_read=readable,can_manage=readable and project!='pol',is_owner=True,has_original=True,state=state,format='TXT',size=1024,version=1,is_current=1,owner='alice',uploaded_by='alice',confidentiality='internal' if readable else 'secret',visibility='members',readers=[],tags=[],industry='',review='待复核',modified_at='2026-12-10T00:00:00Z',created_at='2026-12-01T00:00:00Z'))
    checks=[];errors=[];unknown=[];writes=[];request_failures=[];catalogue_reads=[];delay=[False];failure=[False]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge',headless=True,args=['--disable-gpu','--disable-background-timer-throttling','--disable-renderer-backgrounding','--disable-features=CalculateNativeWinOcclusion']);page=browser.new_page(viewport={'width':1440,'height':1000},reduced_motion='no-preference')
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('requestfailed',lambda r:request_failures.append(r.url))
        def api(route):
            req=route.request;path=urlparse(req.url).path
            if req.method not in ('GET','HEAD'):writes.append((req.method,path))
            if path.endswith('/status'):data=dict(configured=True,access_allowed=True,is_admin=False,username='alice')
            elif path=='/company-knowledge/documents':
                catalogue_reads.append(req.url)
                if failure[0]:route.fulfill(status=503,json={'detail':'测试网络暂时不可用'});return
                if delay[0]:page.wait_for_timeout(1000)
                data={'documents':docs,'total_count':len(docs)}
            elif path=='/company-knowledge/projects':data={'projects':projects,'folders':folders}
            elif path.endswith('/notes'):data={'notes':[]}
            elif path.endswith('/my-projects'):data={'projects':projects,'project_count':len(projects),'document_count':len(docs)}
            elif 'access-requests' in path:data={'requests':[]}
            elif 'conversations' in path:data={'sessions':[],'messages':[],'document_ids':[],'scope':'accessible'}
            elif 'audit-events' in path:data={'events':[],'total':0}
            elif 'members' in path or 'users' in path:data={'members':[],'users':[]}
            elif path.endswith('/selection'):
                body=req.post_data_json;ids=body.get('document_ids',[])
                if not ids:ids=[d['id'] for d in docs if d['can_read'] and d['state']=='ready' and (not body.get('project_ids') or d['knowledge_project_id'] in body['project_ids']) and (not body.get('folder_ids') or d['folder_id'] in ('f1','f2'))]
                data={'document_ids':ids,'document_count':len(ids),'skipped_count':0}
            else:unknown.append(path);route.fulfill(status=404,json={'detail':'Unknown test endpoint'});return
            route.fulfill(json=data)
        page.route('**/company-knowledge/**',api)
        try:
            page.goto('http://127.0.0.1:'+str(server.server_port)+'/test-ui')
            expect(page.get_by_role('heading',name='公司知识库',exact=True)).to_be_visible()
            page.wait_for_function('kb.canAsk && !kb.loading && !kb.projectLoading && !kb.chatHistoryBusy')
            page.evaluate('clearInterval(kb.pollClock)')
            page.bring_to_front()
            page.screenshot(path=str(output/'home.png'),full_page=True)
            print('Browser ready with normal motion preference',flush=True)
            assert page.locator('.ckb-home-kpi-strip').count()==0
            checks.append('首页不重复展示部门卡片')
            assert page.locator('.ckb-sidebar-toggle').count()==0
            checks.append('知识库不再显示侧栏收起按钮')
            page.get_by_role('button',name='全部资料库入口',exact=True).click()
            expect(page.get_by_role('heading',name='全部资料库',exact=True)).to_be_visible()
            expect(page.get_by_role('heading',name='独立资料',exact=True)).to_be_visible()
            assert page.locator('.ckb-project-directory').count()==4
            header=page.locator('.ckb-project-list-head').bounding_box()
            first_row=page.locator('.ckb-project-directory').first.bounding_box()
            assert header['height'] >= 52
            assert first_row['y'] >= header['y'] + header['height'] - 1
            page.evaluate('kb.libraryPageSize=2;kb.changeLibraryPage(2)')
            expect(page.get_by_text('共享阅读指引.txt',exact=True)).to_be_visible()
            checks.append('项目翻页不会隐藏独立资料')
            page.evaluate('kb.libraryPageSize=20')
            checks.append('总库区分项目与独立资料')
            page.screenshot(path=str(output/'all-library.png'),full_page=True)
            for dep,label in [('market','市场部'),('project','项目部'),('policy','制度文件'),('expert','专家资料')]:
                page.get_by_role('button',name=label+'入口',exact=True).click()
                expect(page.get_by_role('heading',name=label,exact=True)).to_be_visible()
                assert page.locator('.ckb-project-directory').count()==1
                page.get_by_role('button',name='筛选',exact=True).click()
                assert page.get_by_role('combobox',name='所属部门',exact=True).count()==0
                page.get_by_role('button',name='筛选',exact=True).click()
                checks.append(label+'范围与固定部门一致')
                page.screenshot(path=str(output/(dep+'.png')),full_page=True)
            page.get_by_role('button',name='项目部入口',exact=True).click()
            page.get_by_role('button',name='进入项目：测试尽调项目',exact=True).click()
            nav=page.get_by_role('navigation',name='项目目录导航',exact=True)
            expect(nav).to_be_visible();assert nav.get_by_role('button').count()==4
            page.evaluate("window.navFlash=[];window.navObserver=new MutationObserver(()=>{if(document.querySelector('.ckb-directory-loading'))navFlash.push('loading')});navObserver.observe(document.querySelector('.ckb-workspace'),{subtree:true,childList:true})")
            before_reads=len(catalogue_reads)
            for _ in range(4):
                nav.get_by_role('button',name='原始资料',exact=True).click()
                expect(page.get_by_text('经营数据.txt',exact=True)).to_be_visible()
                nav.get_by_role('button',name='财务材料',exact=True).click()
                expect(page.get_by_text('财务摘要.txt',exact=True)).to_be_visible()
                nav.get_by_role('button',name='测试尽调项目',exact=True).click()
            assert len(catalogue_reads)==before_reads
            assert page.evaluate('navFlash.length')==0
            assert page.evaluate("Array.from(document.querySelectorAll('.ckb-library-layout,.ckb-library-content,.ckb-table-scroll,.ckb-project-navigation')).every(e=>getComputedStyle(e).animationName==='none' && getComputedStyle(e).transitionDuration.split(',').every(t=>parseFloat(t)===0))")
            page.evaluate('navObserver.disconnect()')
            checks.append('普通动效设置下连续切换目录无过渡及整条加载提示')
            assert nav.get_by_text('其他部门私有目录').count()==0
            nav.get_by_role('button',name='原始资料',exact=True).click()
            expect(page.get_by_text('经营数据.txt',exact=True)).to_be_visible()
            nav.get_by_role('button',name='财务材料',exact=True).click()
            expect(page.get_by_text('财务摘要.txt',exact=True)).to_be_visible()
            assert page.evaluate('kb.activeFolderId')=='f2'
            checks.append('目录导航支持多层切换且排除其他项目目录')
            page.get_by_role('button',name='上传资料',exact=True).click()
            assert page.evaluate('kb.uploadTargetProjectId')=='pro' and page.evaluate('kb.uploadTargetFolderId')=='f2'
            page.evaluate('kb.uploadOpen=false')
            checks.append('上传入口继承当前项目和子目录')
            page.get_by_role('checkbox',name='选择资料：财务摘要.txt',exact=True).check()
            expect(page.get_by_role('button',name='基于所选资料提问',exact=True)).to_be_visible()
            assert page.locator('.ckb-selection-bar').bounding_box()['y']>page.locator('.ckb-command-bar').bounding_box()['y']
            page.screenshot(path=str(output/'project-subdirectory.png'),full_page=True)
            page.get_by_role('button',name='基于所选资料提问',exact=True).click()
            expect(page.locator('.ckb-chat-header')).to_contain_text('知识工作台')
            assert page.evaluate('JSON.stringify(kb.selectedIds)')=='["d3"]'
            checks.append('勾选提问保留准确文件范围')
            page.get_by_role('button',name=re.compile('返回资料位置')).click()
            expect(nav).to_be_visible();assert page.evaluate('kb.activeFolderId')=='f2'
            checks.append('问答返回原项目子目录')
            page.evaluate("kb.clearSelection();kb.setTheme('dark')")
            page.screenshot(path=str(output/'dark.png'),full_page=True)
            checks.append('深色主题可见')
            page.evaluate("kb.setTheme('light')")
            for width in (390,768,1024):
                page.set_viewport_size({'width':width,'height':900})
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),width
                expect(page.get_by_text('财务摘要.txt',exact=True)).to_be_visible()
                page.screenshot(path=str(output/('responsive-'+str(width)+'.png')),full_page=True)
                (output/'layout-debug.json').write_text(json.dumps(page.evaluate("Array.from(document.querySelectorAll('.ckb-library-body,.ckb-library-main,.ckb-table-scroll,.ckb-document-table,.ckb-document-table thead,.ckb-document-table tbody,.ckb-compact-row,.ckb-compact-row td')).map(e=>({tag:e.tagName,cl:e.className,rect:e.getBoundingClientRect().toJSON(),css:Object.fromEntries(['display','position','height','maxHeight','overflow','flex','alignItems'].map(k=>[k,getComputedStyle(e)[k]]))}))"),indent=2))
                assert page.locator('.ckb-document-table').bounding_box()['height'] > 50
                assert page.locator('.ckb-library-main').bounding_box()['height'] >= page.locator('.ckb-document-table').bounding_box()['height']
                checks.append(str(width)+'宽度页面无横向溢出')
            page.set_viewport_size({'width':1440,'height':1000})
            page.get_by_role('button',name='制度文件入口',exact=True).click()
            page.get_by_role('button',name='进入项目：内部制度',exact=True).click()
            expect(page.get_by_role('button',name='上传资料',exact=True)).to_be_disabled()
            expect(page.get_by_role('button',name='新建目录',exact=True)).to_be_disabled()
            checks.append('只读项目保留上传与目录权限限制')
            page.get_by_role('button',name='全部资料库入口',exact=True).click()
            page.get_by_role('textbox',name='搜索知识库资料',exact=True).fill('不存在的测试词')
            expect(page.get_by_role('heading',name='没有匹配的项目或文件')).to_be_visible()
            page.get_by_role('button',name='清空搜索',exact=True).click()
            checks.append('空搜索结果可恢复')
            failure[0]=True
            page.get_by_role('button',name='刷新资料',exact=True).click()
            expect(page.get_by_role('alert').filter(has_text='测试网络暂时不可用')).to_be_visible()
            failure[0]=False
            page.get_by_role('button',name='刷新资料',exact=True).click()
            expect(page.get_by_role('alert').filter(has_text='测试网络暂时不可用')).to_have_count(0)
            checks.append('加载失败有反馈且刷新可恢复')
            assert not errors,errors
            assert not unknown,unknown
            assert not request_failures,request_failures
            assert not [w for w in writes if w[1]!='/company-knowledge/selection'],writes
        finally:
            result={'checks':checks,'passed':len(checks),'page_errors':errors,'unknown_api_calls':unknown,'request_failures':request_failures,'writes':writes,'real_model_calls':0,'production_writes':0}
            (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(result,ensure_ascii=False),flush=True)
            browser.close();server.shutdown();server.server_close();thread.join(timeout=5)


if __name__=='__main__':run()
