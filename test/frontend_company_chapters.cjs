const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
let definition, available = true;
const registry = JSON.parse(fs.readFileSync(path.join(__dirname, '../backend/company_chapters.json'), 'utf8'));
const config = {version:'test-template-v1', chapters:registry.chapters.filter(c=>c.chapter<=12).map(c=>({
  chapter:c.chapter,value:c.id,label:c.chapter+'. '+c.short_title,title:c.title,selectable:c.selectable,mode:c.mode
})), defaults:registry.chapters.filter(c=>c.selectable).map(c=>c.id)};
const app = {component(){return this;},use(){return this;},mount(){}};
const warnings=[],errors=[];
const session=new Map();
const frontend=path.join(__dirname,'../frontend');
const servedScript=fs.readFileSync(path.join(frontend,'index.html'),'utf8').match(/src="(script\.[0-9a-f]+\.js)"/)[1];
const script=fs.readFileSync(path.join(frontend,servedScript),'utf8');
assert.equal(script,fs.readFileSync(path.join(frontend,'script.js'),'utf8'));
vm.runInNewContext(script, {
  Vue:{createApp(value){definition=value;return app;}},
  ElementPlus:{ElMessage:{warning(v){warnings.push(v);},success(){},error(v){errors.push(v);},info(){}}},
  CompanyKnowledge:{},AccountManagement:{},PersonalHome:{},ReportVersions:{},
  localStorage:{getItem(){return null;},setItem(){},removeItem(){}},
  sessionStorage:{getItem:key=>session.get(key),setItem:(key,value)=>session.set(key,value),removeItem:key=>session.delete(key)},
  Date,JSON,TextDecoder,
  setInterval(){return 1;},clearInterval(){},crypto:{getRandomValues:values=>require('node:crypto').webcrypto.getRandomValues(values)},
  fetch:async url=>{assert.equal(url,'/research/company-chapters');return {ok:available,json:async()=>config};}
});
const state=definition.data();
for(const [key,method] of Object.entries(definition.methods)) state[key]=method.bind(state);
Object.defineProperty(state,'ddTypes',{get(){return definition.computed.ddTypes.call(state);}});
const calls=[];
const project={id:1,title:'公司章节测试',target_name:'示例制造有限公司',target_type:'company',status:'draft',is_running:false};
let loseCreateReply=true;
let loseStartReply=true;
let runEvent=null;
state.authFetch=async(url,options)=>{
  calls.push({url,payload:options?.body?JSON.parse(options.body):null});
  if (url==='/research/projects' && loseCreateReply) {
    loseCreateReply=false;
    throw Error('连接已断开');
  }
  if (url.endsWith('/run/stream') && loseStartReply) {
    loseStartReply=false;
    throw Error('首次启动连接未确认');
  }
  return {ok:true,json:async()=>project,body:{getReader(){let done=false;return {async read(){
    if(done)return {done:true}; done=true;
    return {done:false,value:Buffer.from('data: '+JSON.stringify(runEvent || {type:'result',project,artifacts:[]})+'\n\n')};
  }};}}};
};
state.loadProjects=state.loadProjectDetail=async()=>{};
state.switchView=()=>{};
state.selectedFiles=[];
state.form.projectName=project.title;
state.form.companyName=project.target_name;
state.currentUser={username:'tester'};
(async()=>{
  available=false;
  assert.equal(await state.loadCompanyChapters(),false);
  assert.equal(calls.length,0);assert.equal(state.companyChapterVersion,'');
  available=true;
  assert.equal(await state.loadCompanyChapters(),true);
  assert.equal(state.modulesByTarget.company.length,12);
  assert.equal(state.modulesByTarget.company.filter(c=>c.selectable).length,10);
  assert.equal(JSON.stringify(state.form.modules),JSON.stringify(config.defaults));
  state.form.modules=['company.ch05','company.ch09'];
  state.form.identifier='91110000600001760P';
  await Promise.all([state.submitTask(),state.submitTask()]);
  assert.equal(calls.filter(c=>c.url==='/research/projects').length,1);
  assert.ok(errors.includes('连接已断开'));
  assert.equal(session.size,1);
  // A reload loses Vue state but retains the per-tab request ID.
  state.pendingCompanyCreation=null;
  await state.submitTask();
  await new Promise(resolve=>setImmediate(resolve));
  const creates=calls.filter(c=>c.url==='/research/projects');
  const first=creates[0].payload, retry=creates[1].payload;
  assert.equal(first.creation_request_id,retry.creation_request_id);
  assert.match(retry.creation_request_id,/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  assert.equal(session.size,1);
  assert.ok(errors.includes('首次启动连接未确认'));
  state.pendingCompanyCreation=null;
  state.form.companyName=project.target_name;
  state.form.identifier='91110000600001760P';
  await state.submitTask();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls.filter(c=>c.url==='/research/projects').at(-1).payload.creation_request_id,retry.creation_request_id);
  assert.equal(session.size,0);
  assert.equal(retry.unified_social_credit_code,'91110000600001760P');
  assert.equal(retry.metadata.focus_modules,undefined);
  const starts=calls.filter(c=>c.url.endsWith('/run/stream'));
  assert.equal(starts.length,2);
  assert.ok(starts.every(c=>c.payload.company_creation_request_id===retry.creation_request_id));
  assert.equal(starts[0].payload.official_identifier,retry.unified_social_credit_code);
  assert.equal(starts[0].payload.focus_modules,undefined);
  const saved={company_template_version:config.version,focus_modules:['company.ch05','company.ch09']};
  await state.runExistingWorkflow(project,saved);
  assert.equal(JSON.stringify(calls.at(-1).payload.focus_modules),JSON.stringify(saved.focus_modules));
  assert.equal(calls.at(-1).payload.company_creation_request_id,undefined);
  await state.runExistingWorkflow(project,{...saved,focus_modules:[]});
  assert.equal(calls.at(-1).payload.company_template_version,config.version);
  assert.equal(JSON.stringify(calls.at(-1).payload.focus_modules),'[]');
  state.projects=[project];state.reviewProjectId=project.id;
  state.projectDetails[project.id]={intake:saved};
  await state.runSecondStage();
  assert.equal(calls.find(c=>c.url.includes('/second-stage/')).payload.company_template_version,config.version);
  await state.runExistingWorkflow(project,{focus_modules:['收入情况']});
  assert.equal(calls.at(-1).payload.company_template_version,undefined);
  const priorCalls=calls.length;
  let confirmed=0, attached=0;
  runEvent={type:'workflow_running_elsewhere',project:{...project,status:'report_generating',is_running:true}};
  await state.runExistingWorkflow(project,saved,remote=>{assert.equal(remote,true);attached++;},false,()=>confirmed++);
  assert.equal(calls.length,priorCalls+1);
  assert.equal(state.projects.find(p=>p.id===project.id).is_running,true);
  runEvent={type:'initial_start_already_handled',project:{...project,status:'completed',is_running:false}};
  await state.runExistingWorkflow(project,saved,()=>assert.fail('completed task appeared to restart'),false,()=>confirmed++);
  assert.equal(calls.length,priorCalls+2);
  assert.equal(state.projects.find(p=>p.id===project.id).status,'completed');
  assert.equal(confirmed,2);assert.equal(attached,1);
  runEvent=null;
  state.form.modules=[];
  await state.loadCompanyChapters();
  assert.equal(JSON.stringify(state.form.modules),'[]'); // reload preserves explicit empty focus
  assert.equal(JSON.stringify(state.companyRunFields('person')),'{}');
  definition.watch['form.targetType'].call(state,'person');
  assert.ok(!state.form.modules.includes('company.ch02'));
  definition.watch['form.targetType'].call(state,'company');
  assert.equal(JSON.stringify(state.form.modules),JSON.stringify(config.defaults));
  console.log('Company chapter load, create, run, resume, review and legacy isolation passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
