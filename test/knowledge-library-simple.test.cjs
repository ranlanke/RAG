const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const component = vm.runInNewContext(fs.readFileSync('frontend/company-knowledge.js', 'utf8') + ';CompanyKnowledge');
const navigation = folders => Array.from(component.computed.projectDirectoryNavigation.call({
  activeProject: {id: 'p'}, activeProjectId: 'p', projectFolders: folders,
}), row => ({id: row.folder.id, depth: row.depth}));

test('directory navigation preserves sibling order and nests children under their actual parent', () => {
  assert.deepEqual(navigation([
    {id: 'a', project_id: 'p', parent_id: ''},
    {id: 'b', project_id: 'p', parent_id: ''},
    {id: 'c', project_id: 'p', parent_id: 'a'},
    {id: 'd', project_id: 'p', parent_id: 'c'},
  ]), [{id:'a',depth:0},{id:'c',depth:1},{id:'d',depth:2},{id:'b',depth:0}]);
});
test('navigation excludes other projects, missing parents and disconnected cycles', () => {
  assert.deepEqual(navigation([
    {id: 'a', project_id: 'p', parent_id: null},
    {id: 'foreign', project_id: 'other', parent_id: ''},
    {id: 'orphan', project_id: 'p', parent_id: 'missing'},
    {id: 'x', project_id: 'p', parent_id: 'y'},
    {id: 'y', project_id: 'p', parent_id: 'x'},
  ]), [{id:'a',depth:0}]);
});
test('duplicate folder IDs cannot cause repeated rendering or infinite traversal', () => {
  assert.deepEqual(navigation([
    {id:'a',project_id:'p',parent_id:''},
    {id:'b',project_id:'p',parent_id:'a'},
    {id:'a',project_id:'p',parent_id:'b'},
  ]), [{id:'a',depth:0},{id:'b',depth:1}]);
});
test('global library has no project directory navigation', () => {
  assert.equal(component.computed.projectDirectoryNavigation.call({activeProject:null}).length,0);
});
test('independent file pagination is unaffected by the project page', () => {
  const state={showingProjects:true,currentCollection:'library',currentLibraryPage:4,libraryPageSize:20,currentRootFilePage:1,sortedDocuments:Array.from({length:25},(_,i)=>({id:'f'+i}))};
  assert.equal(component.computed.pagedDocuments.call(state).length,20);
  assert.equal(component.computed.pagedDocuments.call(state)[0].id,'f0');
  state.currentRootFilePage=2;
  assert.equal(component.computed.pagedDocuments.call(state).length,5);
  assert.equal(component.computed.pagedDocuments.call(state)[0].id,'f20');
});
test('library project rows do not consume the independent files page', () => {
  const state={sortDir:'asc',showingProjects:true,currentCollection:'library',effectivePersonFilter:'',visibleNoteDrafts:[],filteredDocuments:[{id:'f',title:'root',modified_at:'2026-12-01'}],publishedNoteDocuments:{},projectDirectories:[],sortedVisibleProjects:[{id:'p'}]};
  assert.deepEqual(Array.from(component.computed.libraryRows.call(state),row=>row.kind),['project']);
  state.currentCollection='experience';
  assert.deepEqual(Array.from(component.computed.libraryRows.call(state),row=>row.kind),['project','file']);
});
