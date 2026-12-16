const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
let app;
const chain={component(){return this;},use(){return this;},mount(){}};
const sandbox={Vue:{createApp(def){app=def;return chain;}},ElementPlus:{},AccountManagement:{},PersonalHome:{},ReportVersions:{},CompanyKnowledge:{},localStorage:{getItem(){return null;}},setTimeout,clearTimeout,AbortController,TextDecoder};
vm.runInNewContext(fs.readFileSync('frontend/script.js','utf8'),sandbox);
const knowledge=vm.runInNewContext(fs.readFileSync('frontend/company-knowledge.js','utf8')+';CompanyKnowledge');

test('knowledge desktop sidebar stays expanded despite a saved collapsed preference',()=>{
 assert.equal(app.computed.navigationCollapsed.call({activeView:'company-knowledge',sidebarCollapsed:true,navigationIsMobile:false}),false);
 let writes=0;
 const state={activeView:'company-knowledge',sidebarCollapsed:true,navigationIsMobile:false};
 app.methods.toggleSidebar.call(state);
 assert.equal(state.sidebarCollapsed,true);
 assert.ok(!knowledge.template.includes('class="ckb-sidebar-toggle"'));
});
test('other desktop workspaces retain their existing collapse preference',()=>{
 assert.equal(app.computed.navigationCollapsed.call({activeView:'home',sidebarCollapsed:true,navigationIsMobile:false}),true);
 assert.equal(app.computed.navigationCollapsed.call({activeView:'home',sidebarCollapsed:false,navigationIsMobile:false}),false);
});
test('knowledge mobile navigation can still open and close',()=>{
 const state={activeView:'company-knowledge',navigationIsMobile:true,mobileNavOpen:false,$nextTick(){}};
 app.methods.toggleSidebar.call(state);assert.equal(state.mobileNavOpen,true);
 app.methods.toggleSidebar.call(state);assert.equal(state.mobileNavOpen,false);
});
test('loading feedback distinguishes the first catalogue read from refreshes with existing data',()=>{
 const initial=knowledge.computed.catalogueInitialLoading;
 assert.equal(initial.call({catalogueLoading:true,documentPage:0}),true);
 assert.equal(initial.call({catalogueLoading:true,documentPage:1}),false);
 assert.equal(initial.call({catalogueLoading:false,documentPage:0}),false);
});
