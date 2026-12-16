/* Company knowledge uses the authenticated backend; cloud credentials stay on the server. */
const KnowledgeFileArtwork = {
  props: { format: String, kind: String, mediaKind: String },
  template: `<div class="ckb-file-object" aria-hidden="true"><span class="ckb-file-fold"></span><b>{{ format }}</b><div class="ckb-file-lines"><i></i><i></i><i></i></div><div v-if="kind === 'sheet'" class="ckb-file-cells"></div><div v-if="mediaKind" class="ckb-file-media"><i :class="mediaKind === 'audio' ? 'fa-solid fa-wave-square' : 'fa-solid fa-play'"></i></div></div>`,
};
const KnowledgeFolderArtwork = { template: `<div class="ckb-folder-object" aria-hidden="true"><span class="ckb-folder-back"></span><span class="ckb-folder-sheet one"></span><span class="ckb-folder-sheet two"></span><span class="ckb-folder-lid"><i class="fa-solid fa-layer-group"></i></span><span class="ckb-folder-tab"></span></div>` };
const KnowledgeUploadProgressRow = {
  props: { item: Object }, emits: ['open'],
  template: `<button type="button" class="ckb-upload-pending-row" :data-upload-id="item.client_id" :data-state="item.phase" :aria-label="'查看上传任务：'+item.name" @click="$emit('open')"><span v-if="['waiting','transferring','saving'].includes(item.phase)" class="ckb-loading-spinner" aria-hidden="true"></span><i v-else class="fa-solid fa-circle-exclamation" aria-hidden="true"></i><span class="ckb-upload-pending-name"><strong>{{item.name}}</strong><small>{{item.phase==='saving'?'传输完成，正在保存':item.phase==='transferring'?'正在上传':item.state}}<template v-if="item.phase==='transferring' && item.percent!==null"> · {{item.percent}}%</template></small></span><progress v-if="item.phase==='transferring' || item.phase==='saving'" :value="item.saving || item.percent===null?undefined:item.percent" max="100" aria-label="上传进度"></progress><span class="ckb-upload-pending-action">{{item.phase==='upload_failed' || item.phase==='stopped'?'查看详情':'查看进度'}}<i class="fa-solid fa-chevron-right" aria-hidden="true"></i></span></button>`,
};
const KnowledgePasteProgress = {
  props:{item:Object,busy:Boolean},emits:['retry','dismiss'],
  template:`<div class="ckb-paste-progress" :data-paste-task="item.id" :aria-busy="item.phase!=='failed'" role="status"><i :class="item.phase==='failed'?'fa-solid fa-circle-exclamation':'fa-solid fa-circle-notch fa-spin'" aria-hidden="true"></i><div><strong>{{item.title}}</strong><span>{{item.message}}</span></div><template v-if="item.phase==='failed'"><button :disabled="busy" @click="$emit('retry',item)">重试粘贴</button><button :disabled="busy" @click="$emit('dismiss',item.id)">关闭提示</button></template></div>`
};
const knowledgePreviewLanes = [Promise.resolve(), Promise.resolve()]; let knowledgePreviewLane = 0;
const knowledgeAnswerMarkup = new WeakMap();
const KnowledgeThumbnail = {
  props: { doc: Object, fetchImage: Function },
  data() { return { url: '', failed: false }; },
  mounted() { if (!this.doc.can_read || !this.doc.has_original || !['PDF','PNG','JPG','JPEG','MP4','WEBM'].includes(this.doc.format)) return; const start = () => { this.observer?.disconnect(); this.load(); }; if (typeof IntersectionObserver === 'undefined') start(); else { this.observer = new IntersectionObserver(entries => { if (entries.some(e => e.isIntersecting)) start(); }); this.observer.observe(this.$el); } },
  beforeUnmount() { this.disposed = true; this.observer?.disconnect(); this.controller?.abort(); if (this.url) URL.revokeObjectURL(this.url); },
  methods: { async load() { const lane=knowledgePreviewLane++ % knowledgePreviewLanes.length; const task=knowledgePreviewLanes[lane].then(()=>this.loadImage());knowledgePreviewLanes[lane]=task.catch(()=>{});await task; }, async loadImage() { if(this.disposed)return; this.controller = new AbortController(); try { const response = await this.fetchImage('/company-knowledge/documents/' + encodeURIComponent(this.doc.id) + '/thumbnail', {signal:this.controller.signal}); if (!response.ok) throw Error(); const blob = await response.blob(); if (!this.disposed) this.url = URL.createObjectURL(blob); } catch { this.failed = true; } } },
  template: `<span class="ckb-content-thumbnail" :class="{'has-image':!!url}" aria-hidden="true"><img v-if="url" :src="url" alt=""></span>`,
};
const KnowledgeFailureActions = {
  props: {doc:Object,retryBusy:Boolean,deleteBusy:Boolean}, emits:['retry','reupload','remove','edit-note','details'],
  template:`<div v-if="doc?.state === 'failed'" class="ckb-failed-actions" :data-failure-id="doc.id"><button v-if="doc.can_read" class="ckb-failure-details" @click.stop="$emit('details',doc)">失败详情</button><template v-if="doc.can_manage && doc.can_read"><button v-if="doc.has_original" :disabled="retryBusy" @click.stop="$emit('retry',doc)">{{retryBusy?'提交中…':'重试处理'}}</button><button v-if="!doc.note_id" @click.stop="$emit('reupload',doc)">{{doc.has_original?'重新上传':'补传原件'}}</button><button v-else @click.stop="$emit('edit-note',doc.note_id)">编辑并重试发布</button><button class="ckb-delete-button" :disabled="deleteBusy" :aria-label="'删除失败资料：'+doc.title" @click.stop="$emit('remove',doc)">删除</button></template><small v-else>需{{doc.owner ? '归属人 '+doc.owner+' 或' : ''}}管理员处理</small></div>`,
};
// Element Plus owns menu focus, arrow-key navigation and click-outside.
// Also close on Escape while focus remains on the native trigger button.
// Keep document permissions and mutations in the existing parent methods.
const KnowledgeFileMenu = {
  props: { doc: Object, canMove: Boolean, canCopy: Boolean, deleteBusy: Boolean, h5Enabled: Boolean },
  emits: ['move', 'manage', 'remove', 'copy', 'cut', 'history', 'h5', 'copy-link'],
  template: `<el-dropdown ref="actions" v-if="doc && doc.state !== 'failed'" trigger="click" placement="bottom-end" popper-class="ckb-file-action-menu">
    <button type="button" class="ckb-file-more" :disabled="deleteBusy" :aria-label="'更多操作：' + doc.title" @keydown.esc.stop.prevent="$refs.actions.handleClose()" @click.stop @dblclick.stop>更多<i class="fa-solid fa-chevron-down" aria-hidden="true"></i></button>
    <template #dropdown><el-dropdown-menu>
      <el-dropdown-item :aria-label="'复制链接：' + doc.title" @click="$emit('copy-link', doc)"><i class="fa-solid fa-link" aria-hidden="true"></i>复制链接</el-dropdown-item>
      <el-dropdown-item v-if="h5Enabled && doc.can_read && /^(PDF|DOCX|TXT|MD|PNG|JPG|JPEG|WEBP)$/.test(doc.format)" :disabled="!doc.has_original" :aria-label="(doc.has_original ? '生成 H5：' : '生成 H5，需补传原件：') + doc.title" @click="doc.has_original && $emit('h5', doc)"><i class="fa-solid fa-file-code" aria-hidden="true"></i>{{ doc.has_original ? '生成 H5' : '生成 H5（需补传原件）' }}</el-dropdown-item>
      <el-dropdown-item v-if="doc.can_manage" :disabled="!canCopy" @click="$emit('copy', doc)">复制</el-dropdown-item>
      <el-dropdown-item v-if="doc.can_manage" :disabled="!canCopy" @click="$emit('cut', doc)">剪切</el-dropdown-item>
      <el-dropdown-item v-if="doc.can_history" @click="$emit('history', doc)">历史版本</el-dropdown-item>
      <el-dropdown-item v-if="canMove" :aria-label="'移动资料：' + doc.title" @click="$emit('move', doc)"><i class="fa-solid fa-folder-open" aria-hidden="true"></i>移动到…</el-dropdown-item>
      <el-dropdown-item v-if="doc.can_manage" :aria-label="'管理资料：' + doc.title" @click="$emit('manage', doc)"><i class="fa-solid fa-sliders" aria-hidden="true"></i>文件设置</el-dropdown-item>
      <el-dropdown-item v-if="doc.can_manage" divided class="ckb-file-menu-danger" :aria-label="'删除资料：' + doc.title" @click="$emit('remove', doc)"><i class="fa-regular fa-trash-can" aria-hidden="true"></i>删除文件</el-dropdown-item>
    </el-dropdown-menu></template>
  </el-dropdown>`,
};
const CompanyKnowledge = {
  mixins: typeof KnowledgePointsReader !== 'undefined' ? [KnowledgePointsReader] : [],
  components: { KnowledgeNoteInteractions: typeof window !== 'undefined' ? window.KnowledgeNoteInteractions : {}, KnowledgePasteProgress, KnowledgeUploadProgressRow, KnowledgeFileMenu, KnowledgeFailureActions, KnowledgeSheetViewer: typeof window !== 'undefined' ? window.KnowledgeSheetViewer : {}, KnowledgeNoteEditor: typeof window !== 'undefined' ? window.KnowledgeNoteEditor : {}, KnowledgeThumbnail, KnowledgeFileArtwork, KnowledgeFolderArtwork, KnowledgeGlassSurface: typeof window !== 'undefined' ? window.KnowledgeGlassSurface : {}, KnowledgeDocumentViewer: typeof window !== 'undefined' ? window.KnowledgeDocumentViewer : {}, KnowledgePdfViewer: typeof window !== 'undefined' ? window.KnowledgePdfViewer : {} },
  emits: ['department-change','work-change','stats-change','open-points','toggle-sidebar','generate-h5','open-h5'],
  props: { departmentEntry: {type:Object, default:null}, workEntry: {type:Object, default:null}, sidebarCollapsed: {type:Boolean, default:false}, projects: { type: Array, default: () => [] },
    feedback: {type:Function, default:null}, operationState:{type:Object, default:() => ({})} },
  data() {
    return {
      fileClipboard:null,pasteRequest:null,clipboardBusy:false,pasteTasks:[],pasteResults:{},documentDeleteIds:[],fileContext:null,fileContextAnchor:null,fileContextCloser:null,
      versionOpen:false,versionLoading:false,versionTitle:'',versionRows:[],versionError:'',versionSequence:0,uploadRequestIds:new Map(),
      uploadBatchDestination:null,uploadXHR:null,uploadCurrent:null,uploadStopped:false,uploadLeaveGuard:null,readerMediaTimer:null,readerMediaWake:null,readerMediaMessage:'',readerImageZoom:100,
      departmentEntryApplied:false, workEntryApplied:false, fixedDepartmentContext:false, departmentFilter: '', departmentOptions: [{id:'market',label:'市场部'},{id:'project',label:'项目部'},{id:'policy',label:'制度文件'},{id:'expert',label:'专家资料'}],
      retryTrackingIds: [], retryReceiptsExpanded: false, projectCreationDepartment: '',
      fileTypeFilter: '', permissionFilter: '', personFilter: '', batchDepartmentTarget: '', batchDepartmentBusy: false, filterDrawerOpen: false, detailDrawerDoc: null, detailDrawerReviewBusy: false,
      memberDirectory: [], sortDir: 'desc', workspaceDragDepth: 0, pendingDeepLinkDocId: '',
      pinnedProjectIds: [], visitedProjectIds: [], silentRefreshing: false, kbShortcutListener: null,
      uploadTargetProjectId: '', uploadTargetFolderId: '', reuploadContext:null, moveOpen: false, moveDoc: null, moveProjectId: '', moveFolderId: '', moveBusy: false, moveError: '',
      catalogueMutation:0,catalogueRefreshQueued:false,noteDeleting:false,noteEditorId: '', noteDrafts: [], notesLoading: false, notesSequence: 0, noteError: '', noteCreating: false,
      searchMode: 'metadata', contentMatches: [], contentTotal: 0, contentPage: 1, contentBusy: false, contentError: '', contentSearched: false, searchSequence: 0, readerLocation: null, readerFind: '', readerFocus: false, locating: false, quickCapture: false, captureTitle: '', captureScene: '', captureMethod: '',
      projectDirectories: [], projectFolders: [], projectLoading: false, projectError: '', projectDisplay: 'projects', activeProjectId: '', activeFolderId: '', openingDirectoryId: '', directoryTimer: null, projectEditorOpen: false, editingProject: null, projectSaving: false, projectDeleting: false, projectForm: {}, folderEditorOpen: false, editingFolder: null, folderName: '', folderSaving: false, folderError: '',
      theme: 'light', motionPaused: true, libraryLayout: 'list', tabIndicatorStyle: { opacity: 0 },
      selectedProjectIds: [], selectedFolderIds: [], selectionBusy: false, selectionSequence: 0, returnLocation: null, scopeFilesExpanded:false,
      downloadProgress: {}, readerSheet:null,readerOriginalCode:'',restoringOriginal:false, readerBlob: null, readerSearchQuery:'',readerSearchStatus:'',readerSearchIndex:0,readerHasMore:false,readerOriginalFind:'',readerExcerptError:'',readerOriginalError:'', readerMode: 'original', readerTrace: '', readerOriginalLoading: false, chatAtBottom: true,
      auditOpen: false, auditLoading: false, auditDeleting: '', auditCanDelete: false, auditRetentionDays: 10, auditEvents: [], auditTotal: 0, auditPage: 1, auditScope: {}, auditQuery: '', auditError: '', auditSequence: 0,
      tagFilter: '', dateFrom: '', dateTo: '', dateField: 'created_at', libraryIntent: '',
      caseCategories: ['项目经验', '案例复盘', '方法与模板', '培训分享', '现场照片', '手稿笔记', '影音随记'],
      allCategories: ['项目原件', '研究成果', '访谈纪要', '行业资料', '项目经验', '案例复盘', '方法与模板', '培训分享', '现场照片', '手稿笔记', '影音随记'],
      viewRestored: false, restoringView: false, libraryPage: 1, libraryPageSize: 20, rootFilePage: 1, pageJumpInput: '', projectPreview: {id:'', pendingId:'', pinned:false, blockedUntil:0, rearmOnMove:false, x:null, y:null, cursorX:null, cursorY:null, reference:null, openTimer:null, closeTimer:null}, advancedFiltersOpen: false, homeActivityTab: 'updated', homeSearch: '', recycleOpen: false, recycleLoading: false, recycleError: '', recycleItems: [], recyclePage: 1, recycleTotal: 0, recycleBusy: '', recycleQuery: '', recycleCanPurge: false, homeQuestion: '', sortOrder: 'updated', readingHistory: [], recentUploadIds: [], mode: 'home', projectFilter: '', industryFilter: '', statusFilter: '', reviewFilter: '', selectedIds: [], pollClock: null, readerUrl: '', readerLoading: false, readerError: '', readerTotal: 0, previewPage: 1, readerPDFPages: 0, uploadBusy: false, uploadError: '', uploadResults: [], editingDoc: null, metadataOpen: false, uploadForm: { project: '', industry: '', category: '项目原件', review: '待复核', confidentiality: 'internal', visibility: 'members', readersText: '', tagsText: '', description: '' }, query: '', category: '全部资料', space: 'all', favoritesOnly: false, mineOnly: false,
      favorites: [], readerOpen: false, selectedDoc: null, readerPage: 0,
      uploadOpen: false, stagedFiles: [], draft: '', scope: 'all', chatScope: 'accessible', messages: [],
      chatSessionId: '', chatSessions: [], chatSessionsLoading: false, chatSessionsLoaded: false, chatSessionsError: '', chatSessionsSequence: 0, chatHasMore: false, chatHistoryBusy: false, chatGeneration: 0,
      chatScopeUnavailable: false, memoryStatus: '', chatError: '', chatDisposed: false,
      cloudDocuments: [], totalDocuments: 0, documentPage: 0, loading: false,
      service: { configured: false, access_allowed: false, is_admin: false }, serviceError: '',
      myProjects: { project_count: 0, document_count: 0, projects: [] }, accessRequests: [], requestCenterOpen: false, accessLoading: false, accessError: '',
      busy: false, answerStatus: '', controller: null, activityClock: null,
      requestsActive: true, pendingReads: new Set(), readerSequence: 0,
      categories: ['全部资料', '项目原件', '研究成果', '方法与模板'],
      suggestions: ['查找与新能源汽车竞争格局有关的历史研究，并标注来源', '根据资料梳理访谈提纲，区分已有依据和待确认问题', '比较资料中的主要结论，指出差异与待复核事项'],
    };
  },
  computed: {
    canPasteFiles() { return !!this.fileClipboard && this.fileClipboard.collection===this.currentCollection && !this.clipboardBusy && this.canAsk &&
      (!this.activeProjectId || !!this.activeProject?.can_manage) && !this.directorySearchActive; },
    visiblePasteTasks() {
      return this.pasteTasks.filter(task=>task.collection===this.currentCollection &&
        (this.activeProjectId ? task.target.project_id===this.activeProjectId && task.target.folder_id===this.activeFolderId : !task.target.project_id) &&
        (!this.departmentActive || task.department===(this.departmentFilter==='unassigned'?'':this.departmentFilter)));
    },
    visibleUploadTasks() {
      return this.uploadResults.filter(item => {
        if(item.id || !item.destination)return false;
        const dest=item.destination;
        return this.caseCategories.includes(dest.category)===(this.currentCollection==='experience') &&
          (!this.departmentActive || dest.department===this.departmentFilter || this.departmentFilter==='unassigned'&&!dest.department) &&
          (this.activeProjectId ? dest.project_id===this.activeProjectId && dest.folder_id===this.activeFolderId : !this.showingProjects || !dest.project_id);
      });
    },
    uploadDescriptionRequired() {
      const projectId=this.reuploadContext?.project_id??this.uploadTargetProjectId;
      return !this.quickCapture&&!projectId&&this.stagedFiles.some(file=>/\.(mp3|wav|m4a|ogg|flac|mp4|webm)$/i.test(file.name));
    },
    readerExcerptCountLabel() {
      const loaded=this.selectedDoc?.references?.length||0;
      return this.readerTotal>0&&this.readerTotal>=loaded
        ? `已加载 ${loaded} / ${this.readerTotal} 个解析片段`
        : `当前显示 ${loaded} 个检索依据片段`;
    },
    catalogueLoading() { return this.loading || (this.mode === 'cases' && this.notesLoading); },
    catalogueInitialLoading() { return this.catalogueLoading && !this.documentPage; },
    libraryEmptyMessage() {
      if (this.catalogueLoading) return '正在加载资料…';
      if (this.query.trim()) return '未找到匹配的资料，请更换关键词或清空搜索。';
      return this.activeProject ? '当前目录暂无资料。' : '暂无符合条件的资料，可以尝试清空筛选。';
    },
    readerContextHint() {
      if (this.readerMode === 'excerpts') return this.selectedDoc?.has_original
        ? '当前是检索依据片段，可切回完整原件阅读上下文。'
        : '当前仅有解析文字，尚未归档完整原件。片段不能代替原件全文。';
      if (this.readerOriginalLoading) return '正在准备原件预览，请稍候。';
      if (this.readerOriginalError) return '原件预览未打开，请根据提示处理；已有解析片段仍可单独核对。';
      return '正在查看归档原件。在线版式供阅读，正式引用请核对下载文件。';
    },
    retryTrackedDocuments() { const docs=new Map(this.collectionDocuments.filter(doc=>doc.can_read).map(doc=>[doc.id,doc]));return this.retryTrackingIds.map(id=>docs.get(id)).filter(Boolean); },
    retryReceiptSummary() {
      const counts={processing:0,ready:0,failed:0};
      for(const doc of this.retryTrackedDocuments){if(doc.state==='ready')counts.ready++;else if(doc.state==='failed')counts.failed++;else counts.processing++;}
      return [[counts.processing,'处理中'],[counts.ready,'成功'],[counts.failed,'失败']].filter(([count])=>count).map(([count,label])=>count+' '+label).join(' · ');
    },
    uploadDestinationLabel() {
      if(this.quickCapture)return '经验沉淀 / 随手记录 · 待整理 / 项目根目录';
      const saved=this.uploadDisplayResults.find(item=>item.document)?.document;
      if(saved)return this.documentLocationLabel(saved);
      return this.documentLocationLabel({category:this.uploadForm.category,knowledge_project_id:this.reuploadContext?.project_id??this.uploadTargetProjectId,folder_id:this.reuploadContext?.folder_id??this.uploadTargetFolderId,project:this.uploadForm.project});
    },
    departmentActive() { return this.currentCollection==='library' && !!this.departmentFilter; },
    departmentPage() { return this.departmentActive && this.departmentFilter!=='unassigned'; },
    departmentName() { return this.departmentFilter==='unassigned'?'待归类':this.departmentOptions.find(item=>item.id===this.departmentFilter)?.label || ''; },
    chatDepartmentName() { const departments=[...new Set(this.selectedDocuments.map(doc=>this.itemDepartment(doc)))];return this.chatCollection==='library'&&departments.length===1&&departments[0]?this.departmentLabel(departments[0]):''; },

    selectionCount() { return this.selectedIds.length + this.selectedProjectIds.length + this.selectedFolderIds.length; },
    selectionSummary() { return [this.selectedProjectIds.length && this.selectedProjectIds.length + ' 个项目', this.selectedFolderIds.length && this.selectedFolderIds.length + ' 个目录', this.selectedIds.length && this.selectedIds.length + ' 份文件'].filter(Boolean).join('、'); },
    returnLocationLabel() { return this.returnLocation?.label || '资料位置'; },
    uploadTargetProject() { return this.projectDirectories.find(p => p.id === this.uploadTargetProjectId) || null; },
    uploadTargetProjects() { return this.collectionProjects.filter(p => p.can_manage); },
    moveTargetProjects() { return this.projectDirectories.filter(p => p.can_manage && this.caseCategories.includes(p.category) === this.caseCategories.includes(this.moveDoc?.category)); },
    chatSuggestions() { return this.chatCollection === 'experience' ? ['查找类似场景的实践经验，说明适用条件和注意事项', '把这些复盘整理成可以复用的步骤，并标明依据', '根据照片、手稿的识别文字和音视频说明，总结已记录的经验与待确认事项'] : this.suggestions; },
    readerMatches() { const q=this.normalizeReaderText(this.readerSearchQuery);return q?(this.selectedDoc?.references||[]).filter(ref=>this.normalizeReaderText(ref.text).includes(q)):[]; },
    searchDocumentIds() { return this.filteredDocuments.filter(doc => doc.can_read && doc.state === 'ready' && doc.is_current !== 0).map(doc => doc.id); },
    chatCollection() { return ['experience','my-experience'].includes(this.chatScope) ? 'experience' : 'library'; },
    currentCollection() { return this.mode === 'cases' ? 'experience' : this.mode === 'chat' ? this.chatCollection : 'library'; },
    collectionDocuments() { return this.documents.filter(doc => this.caseCategories.includes(doc.category) === (this.currentCollection === 'experience') && (!this.departmentActive || this.inDepartment(doc))); },
    collectionProjects() { return this.projectDirectories.filter(project => this.caseCategories.includes(project.category) === (this.currentCollection === 'experience') && (!this.departmentActive || this.inDepartment(project))); },
    libraryCount() { return this.documents.filter(doc => !this.caseCategories.includes(doc.category)).length; },
    collectionMineCount() { return this.collectionProjects.filter(project => project.owner === this.service.username).length; },
    collectionMineDocumentCount() { return this.collectionDocuments.filter(doc => doc.is_owner).length; },
    collectionFavoritesCount() { return this.collectionDocuments.filter(doc => this.favorites.includes(doc.id)).length; },
    myExperienceNotes() { return this.noteDrafts.filter(note=>this.projectDirectories.some(p=>p.id===note.project_id&&p.owner===this.service.username&&this.caseCategories.includes(p.category))); },
    myExperienceCount() { const ids=new Set(this.myExperienceNotes.map(note=>note.id));return this.myExperienceNotes.length+this.collectionDocuments.filter(doc=>doc.is_owner&&(!doc.note_id||!ids.has(doc.note_id))).length; },
    publishedNoteDocuments() { return Object.fromEntries(this.collectionDocuments.filter(doc=>doc.note_id&&doc.can_read&&doc.is_current!==0).map(doc=>[doc.note_id,doc])); },
    effectivePersonFilter() {
      if (this.personFilter === '__mine__') return this.service?.username || '';
      if (this.personFilter) return this.personFilter;
      if (this.mineOnly) return this.service?.username || '';
      return '';
    },
    personFilterOptions() {
      const me = this.service?.username || '';
      const names = new Set();
      for (const p of this.collectionProjects) {
        if (p.owner && p.owner !== me && p.owner !== '系统归档') names.add(p.owner);
      }
      for (const d of this.collectionDocuments) {
        for (const n of [d.uploaded_by, d.owner, d.created_by]) {
          if (n && n !== me && n !== '系统归档') names.add(n);
        }
      }
      if (this.currentCollection === 'experience') {
        for (const n of this.noteDrafts) {
          if (n.created_by && n.created_by !== me && n.created_by !== '系统归档') names.add(n.created_by);
        }
      }
      return [...names].sort((a, b) => a.localeCompare(b, 'zh-CN'));
    },
    visibleNoteDrafts() {
      if(this.currentCollection!=='experience'||this.favoritesOnly)return [];
      const keyword=this.query.trim().toLowerCase();
      const target=this.effectivePersonFilter;
      return this.noteDrafts.filter(note=>
        (!target || note.created_by===target || (target===this.service.username && this.projectDirectories.some(p=>p.id===note.project_id&&p.owner===target))) &&
        (this.category==='全部资料'||this.projectDirectories.some(p=>p.id===note.project_id&&p.category===this.category)) &&
        (!this.activeProjectId||note.project_id===this.activeProjectId&&(this.directorySearchActive?this.directoryFolderScope.has(note.folder_id||''):(note.folder_id||'')===this.activeFolderId)) &&
        (!this.statusFilter||this.statusFilter==='failed'&&note.index_state==='failed') &&
        (!keyword||note.title.toLowerCase().includes(keyword)));
    },
    metadataCategoryOptions() { const experience = this.editingDoc ? this.caseCategories.includes(this.editingDoc.category) : this.currentCollection === 'experience'; return this.allCategories.filter(category => this.caseCategories.includes(category) === experience); },
    projectEditorIsCase() { return this.editingProject ? this.caseCategories.includes(this.editingProject.category) : this.mode === 'cases'; },
    projectCategoryOptions() { return this.projectEditorIsCase ? this.caseCategories : this.allCategories.filter(category => !this.caseCategories.includes(category)); },
    homeKnowledgeNodes() { return [
      { key: 'projects', label: '项目档案', caption: '背景 · 原件 · 访谈', count: this.collectionProjects.length, unit: '个项目', icon: 'fa-folder-open' },
      { key: 'results', label: '研究成果', caption: '让结论回到依据', count: this.readableDocuments.filter(doc => doc.category === '研究成果').length, unit: '份成果', icon: 'fa-file-lines' },
      { key: 'cases', label: '经验沉淀', caption: '复盘 · 经验 · 分享', count: this.documents.filter(doc => doc.can_read && this.caseCategories.includes(doc.category)).length, unit: '份资料', icon: 'fa-cubes' },
      { key: 'templates', label: '方法模板', caption: '从已有方法出发', count: this.readableDocuments.filter(doc => doc.category === '方法与模板').length, unit: '份模板', icon: 'fa-copy' },
    ]; },
    activeProject() { return this.projectDirectories.find(project => project.id === this.activeProjectId) || null; },
    detailDrawerLiveDoc() { if (!this.detailDrawerDoc?.id) return null; return this.documents.find(doc => doc.id === this.detailDrawerDoc.id) || this.detailDrawerDoc; },
    workFilterValue() {
      if (this.favoritesOnly) return 'favorites';
      if (this.statusFilter === 'failed') return 'failed';
      return '';
    },
    activeFilterCount() {
      return [
        !this.fixedDepartmentContext && this.mode !== 'cases' && this.departmentFilter,
        this.personFilter || (this.mineOnly ? '__mine__' : ''),
        this.favoritesOnly || this.statusFilter === 'failed',
        this.industryFilter, this.reviewFilter, this.fileTypeFilter, this.permissionFilter, this.tagFilter,
        this.dateFrom || this.dateTo,
      ].filter(Boolean).length;
    },
    homeShortcutProjects() {
      const list = [...this.collectionProjects];
      const pinOrder = new Map(this.pinnedProjectIds.map((id, idx) => [id, idx]));
      const visitOrder = new Map(this.visitedProjectIds.map((id, idx) => [id, idx]));
      const isTestProject = p => /测试|\btest\d*\b|qa测试|demo/i.test(String(p?.name || ''));
      const ts = p => Date.parse(p.updated_at || p.modified_at || p.created_at || '') || 0;
      list.sort((a, b) => {
        const aPin = pinOrder.has(a.id) ? 0 : 1;
        const bPin = pinOrder.has(b.id) ? 0 : 1;
        if (aPin !== bPin) return aPin - bPin;
        if (aPin === 0) return pinOrder.get(a.id) - pinOrder.get(b.id);
        const aVis = visitOrder.has(a.id) ? 0 : 1;
        const bVis = visitOrder.has(b.id) ? 0 : 1;
        if (aVis !== bVis) return aVis - bVis;
        if (aVis === 0) return visitOrder.get(a.id) - visitOrder.get(b.id);
        const aScore = ((a.document_count || 0) > 0 ? 0 : 2) + (isTestProject(a) ? 1 : 0);
        const bScore = ((b.document_count || 0) > 0 ? 0 : 2) + (isTestProject(b) ? 1 : 0);
        if (aScore !== bScore) return aScore - bScore;
        return ts(b) - ts(a);
      });
      return list.slice(0, 20).map(p => ({ ...p, _pinned: pinOrder.has(p.id), _recent: !pinOrder.has(p.id) && visitOrder.has(p.id) }));
    },
    departmentAssetStats() {
      const libDocs = this.documents.filter(doc => !this.caseCategories.includes(doc.category));
      const libProjects = this.projectDirectories.filter(p => !this.caseCategories.includes(p.category));
      const total = libDocs.length;
      const palette = { market: '#2563eb', project: '#f59e0b', policy: '#10b981', expert: '#8b5cf6', unassigned: '#94a3b8' };
      const counts = { market: 0, project: 0, policy: 0, expert: 0, unassigned: 0 };
      const projCounts = { market: 0, project: 0, policy: 0, expert: 0, unassigned: 0 };
      for (const doc of libDocs) {
        const dep = this.itemDepartment(doc);
        if (dep && Object.prototype.hasOwnProperty.call(counts, dep)) counts[dep]++;
        else counts.unassigned++;
      }
      for (const proj of libProjects) {
        const dep = proj.department || '';
        if (dep && Object.prototype.hasOwnProperty.call(projCounts, dep)) projCounts[dep]++;
        else projCounts.unassigned++;
      }
      const departments = this.departmentOptions.map(opt => ({
        id: opt.id,
        label: opt.label,
        count: counts[opt.id],
        projects: projCounts[opt.id],
        color: palette[opt.id],
        percent: total ? Math.round((counts[opt.id] / total) * 100) : 0,
      }));
      const rows = [
        ...departments,
        ...(counts.unassigned > 0 ? [{ id: 'unassigned', label: '待归类', count: counts.unassigned, projects: projCounts.unassigned, color: palette.unassigned, percent: total ? Math.round((counts.unassigned / total) * 100) : 0 }] : []),
      ];
      return { total, projectTotal: libProjects.length, unassigned: counts.unassigned, departments, rows };
    },
    directorySearchActive() { return !!(this.query || this.tagFilter || this.dateFrom || this.dateTo || this.statusFilter || this.reviewFilter || this.fileTypeFilter || this.permissionFilter || this.effectivePersonFilter || this.favoritesOnly); },
    showingProjects() { return this.searchMode !== 'content' && this.projectDisplay === 'projects' && !this.activeProjectId && !this.libraryIntent; },
    projectDirectoryNavigation() {
      if (!this.activeProject) return [];
      const children = new Map();
      for (const folder of this.projectFolders) {
        if (folder.project_id !== this.activeProjectId) continue;
        const parent = folder.parent_id || '';
        if (!children.has(parent)) children.set(parent, []);
        children.get(parent).push(folder);
      }
      const rows = [], seen = new Set(), pending = (children.get('') || []).slice().reverse().map(folder => ({folder, depth: 0}));
      while (pending.length) {
        const row = pending.pop();
        if (seen.has(row.folder.id)) continue;
        seen.add(row.folder.id); rows.push(row);
        for (const folder of (children.get(row.folder.id) || []).slice().reverse()) pending.push({folder, depth: row.depth + 1});
      }
      return rows;
    },
    directoryBreadcrumbs() { const result = []; let id = this.activeFolderId; const seen = new Set(); while (id && !seen.has(id)) { seen.add(id); const folder = this.projectFolders.find(item => item.id === id && item.project_id === this.activeProjectId); if (!folder) break; result.unshift(folder); id = folder.parent_id; } return result; },
    directoryFolderScope() {
      const children=new Map();for(const folder of this.projectFolders)if(folder.project_id===this.activeProjectId){if(!children.has(folder.parent_id))children.set(folder.parent_id,[]);children.get(folder.parent_id).push(folder.id);}
      const ids=new Set(),pending=[this.activeFolderId||''];while(pending.length){const id=pending.pop();if(ids.has(id))continue;ids.add(id);pending.push(...(children.get(id)||[]));}return ids;
    },
    visibleFolders() {
      if(!this.activeProjectId||this.tagFilter||this.dateFrom||this.dateTo||this.statusFilter||this.reviewFilter||this.fileTypeFilter||this.permissionFilter||this.favoritesOnly)return [];
      const keyword=this.query.trim().toLowerCase();
      const target=this.effectivePersonFilter;
      return this.projectFolders.filter(folder=>
        folder.project_id===this.activeProjectId &&
        (keyword?folder.id!==this.activeFolderId&&this.directoryFolderScope.has(folder.id)&&folder.name.toLowerCase().includes(keyword):folder.parent_id===this.activeFolderId) &&
        (!target || this.folderHasPersonDoc(folder, target)));
    },
    currentDirectoryMetaLabel() {
      if (!this.activeProjectId) return this.libraryRows.length + ' 份文件';
      const folderCount = this.visibleFolders.length;
      if (!folderCount) return this.libraryRows.length + ' 份文件';
      const totalDocs = this.documents.filter(doc =>
        doc.knowledge_project_id === this.activeProjectId &&
        this.directoryFolderScope.has(doc.folder_id || '') &&
        (!this.effectivePersonFilter || this.matchesPersonDoc(doc, this.effectivePersonFilter))
      ).length;
      return folderCount + ' 个目录 · 共 ' + totalDocs + ' 份资料';
    },
    visibleProjectDirectories() {
      const query = this.query.trim().toLowerCase();
      const target = this.effectivePersonFilter;
      return this.projectDirectories.filter(project =>
        (!this.departmentActive || this.inDepartment(project)) &&
        (this.caseCategories.includes(project.category) === (this.currentCollection === 'experience')) &&
        (this.category === '全部资料' || project.category === this.category) &&
        (!target || this.matchesPersonProject(project, target)) &&
        (!this.projectFilter || project.name === this.projectFilter) &&
        (!this.industryFilter || project.industry === this.industryFilter) &&
        (!this.permissionFilter || this.matchesPermissionFilter(project)) &&
        (!this.tagFilter || (project.tags || []).includes(this.tagFilter) || this.collectionDocuments.some(doc => doc.can_read && doc.knowledge_project_id === project.id && (doc.tags || []).includes(this.tagFilter))) &&
        (!this.reviewFilter || project.review === this.reviewFilter) &&
        (!this.statusFilter || this.collectionDocuments.some(doc => doc.knowledge_project_id === project.id && doc.state === this.statusFilter)) &&
        (!this.dateFrom && !this.dateTo || this.documentInDateRange(project)) &&
        (!query || [project.name, project.industry, project.description, project.owner, ...(project.tags || [])].join(' ').toLowerCase().includes(query) || this.collectionDocuments.some(doc => doc.can_read && doc.knowledge_project_id === project.id && [doc.title, doc.description].join(' ').toLowerCase().includes(query))));
    },
    libraryView() { return { fixedDepartmentContext: this.fixedDepartmentContext, departmentFilter: this.departmentFilter, chatCollection: this.chatCollection, projectDisplay: this.projectDisplay, activeProjectId: this.activeProjectId, activeFolderId: this.activeFolderId, libraryLayout: this.libraryLayout, tagFilter: this.tagFilter, dateFrom: this.dateFrom, dateTo: this.dateTo, dateField: this.dateField, libraryPage: this.libraryPage, libraryPageSize: this.libraryPageSize, sortOrder: this.sortOrder, mode: this.mode, category: this.category, query: this.query, projectFilter: this.projectFilter, industryFilter: this.industryFilter, statusFilter: this.statusFilter, reviewFilter: this.reviewFilter, fileTypeFilter: this.fileTypeFilter, permissionFilter: this.permissionFilter, personFilter: this.personFilter, favoritesOnly: this.favoritesOnly, mineOnly: this.mineOnly }; },
    activeFilterLabel() { return [this.tagFilter && '标签：' + this.tagFilter, (this.dateFrom || this.dateTo) && (this.dateField === 'created_at' ? '上传' : '更新') + '：' + (this.dateFrom || '不限') + ' 至 ' + (this.dateTo || '不限'), (this.personFilter === '__mine__' || this.mineOnly) ? '与我相关' : (this.personFilter && '人员：' + this.personFilter), this.query && '搜索：' + this.query, this.projectFilter, this.industryFilter, this.fileTypeFilter && '类型：' + this.fileTypeFilter, this.permissionFilter && '权限：' + ({internal:'内部公开',restricted:'指定成员',secret:'机密'}[this.permissionFilter] || this.permissionFilter), this.statusFilter && '状态：' + ({ready:'可检索',queued:'等待处理',uploading:'上传中',parsing:'解析中',indexing:'索引中',failed:'处理失败'}[this.statusFilter] || this.statusFilter), this.reviewFilter, this.favoritesOnly && '仅收藏'].filter(Boolean).join(' · '); },
    uploadSummary() { const rows = this.uploadDisplayResults; const ready = rows.filter(row => row.phase === 'ready').length; const archived = rows.filter(row => row.phase === 'archived').length; const failed = rows.filter(row => !row.id || row.phase === 'failed').length; const pending = rows.length - ready - archived - failed; return [ready && ready + ' 份资料已可检索', archived && archived + ' 份音视频已归档，可播放与下载', pending && pending + ' 份后台处理中', failed && failed + ' 份失败，请查看下方详情'].filter(Boolean).join('；'); },
    visibleCategories() { return this.mode === 'cases' ? ['全部资料', ...this.caseCategories] : this.categories.filter(item => !this.caseCategories.includes(item)); },
    caseCount() { return this.documents.filter(doc => this.caseCategories.includes(doc.category)).length; },
    tagOptions() { return [...new Set([...this.collectionDocuments.filter(doc => doc.can_read).flatMap(doc => doc.tags || []), ...this.collectionProjects.flatMap(project => project.tags || [])])].sort((a,b) => a.localeCompare(b, 'zh-CN')); },
    formTags() { return this.parseTags(this.uploadForm.tagsText); },
    documents() { return this.cloudDocuments.map(doc => ({ ...doc, summary: [doc.industry, doc.review, doc.status_message].filter(Boolean).join(' · '), date: this.formatIsoDate(doc.modified_at) })); },
    filteredDocuments() {
      const keyword = this.query.trim().toLowerCase();
      const target = this.effectivePersonFilter;
      return this.documents.filter(doc =>
        (!this.departmentActive || this.inDepartment(doc)) &&
        (!this.showingProjects || (doc.is_root && !doc.knowledge_project_id)) &&
        (!this.activeProjectId || doc.knowledge_project_id === this.activeProjectId) &&
        (!this.activeProjectId || (this.directorySearchActive ? this.directoryFolderScope.has(doc.folder_id || '') : (doc.folder_id || '') === this.activeFolderId)) &&
        (this.caseCategories.includes(doc.category) === (this.currentCollection === 'experience')) &&
        (!this.tagFilter || (doc.tags || []).includes(this.tagFilter)) &&
        (!this.dateFrom && !this.dateTo || this.documentInDateRange(doc)) &&
        (this.category === '全部资料' || doc.category === this.category) &&
        (!this.projectFilter || (doc.project || '未归类项目') === this.projectFilter) &&
        (!this.industryFilter || doc.industry === this.industryFilter) &&
        (!this.fileTypeFilter || this.matchesFileTypeFilter(doc)) &&
        (!this.permissionFilter || this.matchesPermissionFilter(doc)) &&
        (!this.statusFilter || doc.state === this.statusFilter) &&
        (!this.reviewFilter || doc.review === this.reviewFilter) &&
        (!target || this.matchesPersonDoc(doc, target)) &&
        (!(target && this.currentCollection==='experience' && doc.note_id && this.visibleNoteDrafts.some(note=>note.id===doc.note_id))) &&
        (!this.favoritesOnly || this.favorites.includes(doc.id)) &&
        (!keyword || this.searchMode === 'content' || [doc.title, doc.summary, doc.project, doc.format, doc.description, ...(doc.tags || [])].join(' ').toLowerCase().includes(keyword)));
    },
    projectReadersArray: {
      get() { return [...new Set(String(this.projectForm?.readersText || '').split(/[,，\n]/).map(s => s.trim()).filter(Boolean))]; },
      set(val) { if (this.projectForm) this.projectForm.readersText = Array.isArray(val) ? val.join(', ') : ''; },
    },
    uploadReadersArray: {
      get() { return [...new Set(String(this.uploadForm?.readersText || '').split(/[,，\n]/).map(s => s.trim()).filter(Boolean))]; },
      set(val) { if (this.uploadForm) this.uploadForm.readersText = Array.isArray(val) ? val.join(', ') : ''; },
    },
    sortedVisibleProjects() {
      const dir = this.sortDir === 'asc' ? 1 : -1;
      const list = [...this.visibleProjectDirectories];
      const ts = p => Date.parse(p.updated_at || p.modified_at || p.created_at || '') || 0;
      list.sort((a, b) => {
        if (this.sortOrder === 'title') return dir * String(a.name || '').localeCompare(String(b.name || ''), 'zh-CN');
        if (this.sortOrder === 'docs') return dir * ((a.document_count || 0) - (b.document_count || 0));
        return dir * (ts(a) - ts(b));
      });
      return list;
    },
    sortedDocuments() {
      const dir = this.sortDir === 'asc' ? 1 : -1;
      return [...this.filteredDocuments].sort((a, b) =>
        this.sortOrder === 'title'
          ? dir * a.title.localeCompare(b.title, 'zh-CN')
          : dir * ((Date.parse(a.modified_at) || 0) - (Date.parse(b.modified_at) || 0))
      );
    },
    libraryRows() {
      const dir = this.sortDir === 'asc' ? 1 : -1;
      const includeNotesInProjects = this.showingProjects && this.currentCollection === 'experience' && !!this.effectivePersonFilter;
      const notes = (!this.showingProjects || includeNotesInProjects) ? this.visibleNoteDrafts : [];
      const ids=new Set(notes.map(note=>note.id));
      const rows=notes.map(note=>({kind:'note',id:note.id,title:note.title,modified_at:note.updated_at,note,document:this.publishedNoteDocuments[note.id],project:this.projectDirectories.find(project=>project.id===note.project_id)}));
      rows.push(...this.filteredDocuments.filter(doc=>!doc.note_id||!ids.has(doc.note_id)).map(doc=>({kind:'file',id:doc.id,title:doc.title,modified_at:doc.modified_at,document:doc})));
      rows.sort((a,b)=>this.sortOrder==='title'?dir*a.title.localeCompare(b.title,'zh-CN'):dir*((Date.parse(a.modified_at)||0)-(Date.parse(b.modified_at)||0)));
      return this.showingProjects ? [...this.sortedVisibleProjects.map(project=>({kind:'project',id:project.id,project})),...(this.currentCollection === 'library' ? [] : rows)] : rows;
    },
    libraryFilterKey() { return JSON.stringify([this.departmentFilter, this.activeProjectId, this.activeFolderId, this.mode === 'cases', this.searchMode, this.tagFilter, this.dateFrom, this.dateTo, this.dateField, this.category, this.query, this.projectFilter, this.industryFilter, this.fileTypeFilter, this.permissionFilter, this.personFilter, this.statusFilter, this.reviewFilter, this.favoritesOnly, this.mineOnly, this.recentUploadIds, this.sortOrder, this.sortDir, this.libraryPageSize]); },
    libraryPageCount() { return Math.max(1, Math.ceil(this.libraryRows.length / this.libraryPageSize)); },
    currentLibraryPage() { return Math.min(Math.max(1, this.libraryPage), this.libraryPageCount); },
    pagedProjectDirectories() { return this.pagedLibraryRows.filter(row=>row.kind==='project').map(row=>row.project); },
    pagedProjectNotes() { return this.pagedLibraryRows.filter(row=>row.kind==='note'); },
    rootFilePageCount() { return Math.max(1, Math.ceil(this.sortedDocuments.length / this.libraryPageSize)); },
    currentRootFilePage() { return Math.min(Math.max(1, this.rootFilePage), this.rootFilePageCount); },
    pagedDocuments() { if(this.showingProjects && this.currentCollection === 'library') { const start=(this.currentRootFilePage-1)*this.libraryPageSize;return this.sortedDocuments.slice(start,start+this.libraryPageSize); } if(this.showingProjects)return this.pagedLibraryRows.filter(row=>row.kind==='file').map(row=>row.document);const start = (this.currentLibraryPage - 1) * this.libraryPageSize; return this.sortedDocuments.slice(start, start + this.libraryPageSize); },
    pagedLibraryRows() { const start=(this.currentLibraryPage-1)*this.libraryPageSize;return this.libraryRows.slice(start,start+this.libraryPageSize); },
    libraryPageRange() { const total = this.libraryRows.length; const start = total ? (this.currentLibraryPage - 1) * this.libraryPageSize + 1 : 0; return { start, end: Math.min(this.currentLibraryPage * this.libraryPageSize, total), total }; },
    libraryPageNumbers() { const start = Math.max(1, Math.min(this.currentLibraryPage - 2, this.libraryPageCount - 4)); return Array.from({ length: Math.min(5, this.libraryPageCount) }, (_, index) => start + index); },
    readableDocuments() { return this.collectionDocuments.filter(doc => doc.can_read); },
    advancedFilterCount() { return [this.dateFrom || this.dateTo].filter(Boolean).length; },
    homeActivityDocuments() { return this.homeActivityTab === 'viewed' ? this.recentlyRead : this.recentDocuments; },
    selectedManageableProjects() {
      return this.selectedProjectIds
        .map(id => this.projectDirectories.find(p => p.id === id))
        .filter(p => p && p.can_manage && !this.caseCategories.includes(p.category));
    },
    recentDocuments() {
      const sorted = [...this.readableDocuments].sort((a, b) => (Date.parse(b.modified_at) || 0) - (Date.parse(a.modified_at) || 0));
      const seen = new Set();
      const deduped = [];
      for (const doc of sorted) {
        const key = (doc.knowledge_project_id || doc.project || '') + '::' + this.displayDocumentTitle(doc).trim().toLowerCase();
        if (seen.has(key)) continue;
        seen.add(key);
        deduped.push(doc);
        if (deduped.length >= 20) break;
      }
      return deduped;
    },
    recentlyRead() { return this.readingHistory.map(id => this.documents.find(doc => doc.id === id && doc.can_read)).filter(Boolean).slice(0, 20); },
    readerRelatedAnswers() {
      const doc = this.selectedDoc;
      if (!doc?.id || !this.messages?.length) return [];
      const docMatch = msg => {
        if (msg.role !== 'assistant') return false;
        const refs = msg.references || [];
        if (refs.some(r => (doc.cloud_id && r.document_id === doc.cloud_id) || r.doc_id === doc.id || r.document_id === doc.id)) return true;
        return this.selectedIds.length === 1 && this.selectedIds[0] === doc.id;
      };
      const out = [];
      for (let i = 0; i < this.messages.length; i++) {
        if (docMatch(this.messages[i])) {
          if (i > 0 && this.messages[i - 1].role === 'user') out.push(this.messages[i - 1]);
          out.push(this.messages[i]);
        }
      }
      return out.slice(-2);
    },
    projectCollections() { if (this.projectDirectories?.length) return this.collectionProjects.slice(0,4).map(project => ({...project, count:project.document_count})); return this.projectOptions.map(name => ({ name, count: this.readableDocuments.filter(doc => doc.project === name).length, industry: [...new Set(this.readableDocuments.filter(doc => doc.project === name).map(doc => doc.industry).filter(Boolean))].join(' / ') })).sort((a, b) => b.count - a.count).slice(0, 4); },
    libraryScopeFiltered() { return !!this.activeProjectId || this.category !== '全部资料' || Boolean(this.activeFilterLabel); },
    readyCount() { return this.readableDocuments.filter(doc => doc.state === 'ready').length; },
    reviewedCount() { return this.readableDocuments.filter(doc => doc.review === '已复核').length; },
    projectOptions() { return [...new Set([...this.readableDocuments.map(doc => doc.project).filter(Boolean), ...this.collectionProjects.map(project => project.name)])]; },
    industryOptions() { return [...new Set(this.collectionDocuments.map(doc => doc.industry).filter(Boolean))]; },
    pendingCount() { return this.collectionDocuments.filter(doc => ['queued', 'uploading', 'parsing', 'indexing'].includes(doc.state)).length; },
    failedCount() { const docs=this.collectionDocuments.filter(doc=>doc.state==='failed');const ids=new Set(docs.map(doc=>doc.note_id).filter(Boolean));return docs.length+(this.currentCollection==='experience'?this.noteDrafts.filter(note=>note.index_state==='failed'&&!ids.has(note.id)).length:0); },
    scopeLabel() { const label = this.chatCollection === 'experience' ? '经验沉淀' : '总资料库' + (this.chatDepartmentName ? ' · '+this.chatDepartmentName : ''); return this.selectedIds.length ? label + ' · 选中 ' + this.selectedIds.length + ' 份资料' : ['my-projects','my-experience'].includes(this.chatScope) ? label + (this.chatScope==='my-experience'?' · 我的笔记':' · 我的项目') : label + ' · 全部可访问资料'; },
    selectedDocuments() { return this.documents.filter(doc => doc.can_read && this.selectedIds.includes(doc.id)); },
    myProjectMaxCount() { return Math.max(1, ...this.myProjects.projects.map(project => project.document_count || 0)); },
    pendingAccessCount() { return this.accessRequests.filter(request => request.status === 'pending').length; },
    uploadDisplayResults() {
      const documents = new Map(this.cloudDocuments.map(doc => [doc.id, doc]));
      return this.uploadResults.map(item => {
        const doc = documents.get(item.id);
        return doc ? { ...item, document:doc, state: doc.label, phase: doc.state, detail: doc.status_message,
          can_retry: doc.can_manage && doc.state === 'failed' && doc.has_original } : item;
      });
    },
    allPagedProjectsSelected() { return this.pagedProjectDirectories.length > 0 && this.pagedProjectDirectories.every(p => this.selectedProjectIds.includes(p.id)); },
    selectablePagedFileIds() { return this.pagedLibraryRows.filter(r => r.kind === 'file' && r.document?.can_read && r.document?.state === 'ready').map(r => r.document.id); },
    allPagedFilesSelected() { return this.selectablePagedFileIds.length > 0 && this.selectablePagedFileIds.every(id => this.selectedIds.includes(id)); },
    sidebarStats() {
      const libProjects = this.projectDirectories.filter(p => !this.caseCategories.includes(p.category));
      const libDocs = this.documents.filter(d => !this.caseCategories.includes(d.category));
      return {
        total: libDocs.length,
        mine: libProjects.filter(p => p.owner === this.service.username).length,
        favorites: libDocs.filter(d => this.favorites.includes(d.id)).length,
        failed: libDocs.filter(d => d.state === 'failed').length,
      };
    },
    canAsk() { return this.service.configured && this.service.access_allowed; },
    allReferences() { const references = new Map(); for (const message of this.messages) for (const reference of message.references || []) references.set((reference.document_id || reference.url) + ':' + reference.id, reference); return [...references.values()]; },
  },
  watch: {
    'service.username'() { this.clearFileClipboard(); this.uploadRequestIds.clear(); this.pasteTasks=[];this.pasteResults={}; this.detailDrawerDoc = null; this.restoreUserPreferences(); },
    sidebarStats: { deep: true, immediate: true, handler(val) { this.$emit?.('stats-change', val); } },
    departmentEntry(value) { if(value)this.openDepartment(value.department); },
    workEntry(value) { if(value)this.applyWorkEntry(value); },
    departmentFilter() { this.emitDepartment(); this.emitWorkView(); },
    mineOnly() { this.emitWorkView(); },
    favoritesOnly() { this.emitWorkView(); },
    statusFilter() { this.emitWorkView(); },
    departmentPage() { this.$nextTick(() => this.syncTabIndicator()); },

    activeProjectId(value) { if (value) { for (const key of ['projectFilter','industryFilter','statusFilter','reviewFilter','fileTypeFilter','permissionFilter','tagFilter','dateFrom','dateTo']) this[key] = ''; this.advancedFiltersOpen = false; this.filterDrawerOpen = false; } this.detailDrawerDoc = null; },
    visibleProjectDirectories(rows) { if ((this.projectPreview.id && !rows.some(row => row.id === this.projectPreview.id)) || (this.projectPreview.pendingId && !rows.some(row => row.id === this.projectPreview.pendingId))) this.dismissProjectPreview(); },
    mode(value) { this.emitDepartment(); this.emitWorkView(); this.dismissProjectPreview?.(); this.detailDrawerDoc = null; this.filterDrawerOpen = false; this.$nextTick(() => this.syncTabIndicator()); if (value === 'chat') this.scrollChat(); },
    libraryView: { deep: true, handler() { this.saveLibraryView(); } },
    libraryFilterKey() { this.closeFileContext(); this.dismissProjectPreview?.(); this.invalidateContentSearch(); if (!this.restoringView) { this.libraryPage = 1; this.rootFilePage = 1; this.scrollLibraryTop(); } },
    libraryPageCount(count) { if (!this.loading && !this.restoringView && this.libraryPage > count) this.libraryPage = count; },
    readerOpen(open) { if (open) this.dismissProjectPreview?.(); if (!open) { this.readerSequence++; this.readerLoading = false; this.readerOriginalLoading = false; this.releaseReader(); } },
  },
  mounted() {
    if (typeof location !== 'undefined') {
      const m = /[?&]doc=([^&]+)/.exec(location.hash || '');
      if (m) this.pendingDeepLinkDocId = decodeURIComponent(m[1]);
    }
    this.installClipboardListeners();
    this.installProjectPreviewListeners();
    this.restoreTheme();
    this.initialWorkspaceLoad = this.loadService();
    this.$nextTick(() => {
      this.syncTabIndicator();
      if (typeof ResizeObserver !== 'undefined') {
        const tabsEl = this.$el.querySelector('.ckb-tabs');
        if (tabsEl) {
          this.tabObserver = new ResizeObserver(() => this.syncTabIndicator());
          this.tabObserver.observe(tabsEl);
        }
      }
    });
    this.kbShortcutListener = event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        if (this.readerOpen || this.uploadOpen || this.projectEditorOpen || this.metadataOpen) return;
        event.preventDefault();
        if (this.mode === 'home') {
          this.$el?.querySelector('#ckb-home-search')?.focus();
        } else if (this.mode === 'library' || this.mode === 'cases') {
          this.$refs.kbSearchInput?.focus();
          this.$refs.kbSearchInput?.select?.();
        } else {
          this.browseLibrary();
          this.$nextTick(() => this.$refs.kbSearchInput?.focus());
        }
      } else if (event.key === 'Escape' && this.detailDrawerDoc && !this.readerOpen && !this.metadataOpen && !this.moveOpen && !this.versionOpen) {
        this.detailDrawerDoc = null;
      }
    };
    if (typeof window !== 'undefined') {
      window.addEventListener('keydown', this.kbShortcutListener);
      this.kbHashListener = () => {
        const m = /[?&]doc=([^&]+)/.exec(location.hash || '');
        if (!m) return;
        this.pendingDeepLinkDocId = decodeURIComponent(m[1]);
        if (this.documents.length) this.openPendingDeepLink();
      };
      window.addEventListener('hashchange', this.kbHashListener);
    }
    // Silent background polling: ONLY runs silently without setting this.loading=true or flashing banners.
    // Polls every 12s when items are actively processing, or every 5 minutes silently when idle.
    this.pollClock = setInterval(() => {
      if (!this.canAsk || this.loading || this.silentRefreshing || document.hidden) return;
      const now = Date.now();
      const hasPending = this.pendingCount > 0;
      const idleDue = this.lastCataloguePoll && (now - this.lastCataloguePoll > 300000);
      if (hasPending || idleDue) {
        this.lastCataloguePoll = now;
        this.loadDocuments(false, false, true);
        this.loadAccessRequests();
        this.loadMyProjects();
      }
    }, 12000);
  },
  beforeUnmount() { this.uploadStopped=true;if(this.uploadCurrent&&!this.uploadCurrent.saving)this.uploadXHR?.abort();if(typeof window!=='undefined'){window.removeEventListener('beforeunload',this.uploadLeaveGuard);if(this.kbShortcutListener)window.removeEventListener('keydown',this.kbShortcutListener);if(this.kbHashListener)window.removeEventListener('hashchange',this.kbHashListener);}this.uninstallProjectPreviewListeners(); document.removeEventListener?.('pointerdown',this.fileContextCloser); if(typeof window!=='undefined')window.removeEventListener?.('resize',this.fileContextCloser); this.clearFileClipboard?.(); this.contentController?.abort(); this.searchSequence++; this.tabObserver?.disconnect(); clearTimeout(this.directoryTimer); if (typeof document !== 'undefined' && document.documentElement) delete document.documentElement.dataset.knowledgeTheme; this.chatDisposed = true; this.chatGeneration++; this.requestsActive = false; this.cancelPendingReads(); this.controller?.abort(); clearInterval(this.activityClock); clearInterval(this.pollClock); this.releaseReader(); },
  methods: {
    async loadMemberDirectory() {
      try {
        const response = await this.apiFetch('/company-knowledge/members');
        if (!response.ok) return;
        const data = await response.json();
        this.memberDirectory = Array.isArray(data?.members) ? data.members : [];
      } catch {}
    },
    openPendingDeepLink() {
      if (!this.pendingDeepLinkDocId) return;
      const targetId = this.pendingDeepLinkDocId;
      this.pendingDeepLinkDocId = '';
      if (typeof history !== 'undefined' && history.replaceState && typeof location !== 'undefined' && location.hash.includes('doc=')) {
        try { history.replaceState(null, '', '#view=company-knowledge'); } catch {}
      }
      const doc = this.documents.find(d => d.id === targetId);
      if (!doc) {
        ElementPlus.ElMessage.warning('未找到该文件，可能已被删除或你暂无访问权限。');
        return;
      }
      const proj = doc.knowledge_project_id && this.projectDirectories.find(p => p.id === doc.knowledge_project_id);
      if (proj) this.openDirectory(proj, doc.folder_id || '');
      else { this.browseLibrary(); this.showAllFiles(); }
      this.$nextTick(() => { this.detailDrawerDoc = doc; });
      if (doc.can_read) this.openDocument(doc);
      else ElementPlus.ElMessage.info('该文件受限，可点击「申请」向管理员申请阅读权限。');
    },
    async copyDocumentLink(doc) {
      if (!doc?.id) return;
      const url = (typeof window !== 'undefined' ? (window.location.origin + window.location.pathname) : '') + '#view=company-knowledge&doc=' + encodeURIComponent(doc.id);
      try {
        await navigator.clipboard.writeText(url);
        ElementPlus.ElMessage.success('已复制文件直链，发给同事即可一键打开');
      } catch {
        const input = document.createElement('input');
        input.value = url;
        document.body.appendChild(input);
        input.select();
        document.execCommand('copy');
        document.body.removeChild(input);
        ElementPlus.ElMessage.success('已复制文件直链，发给同事即可一键打开');
      }
    },
    toggleColumnSort(column) {
      if (this.sortOrder === column) {
        this.sortDir = this.sortDir === 'desc' ? 'asc' : 'desc';
      } else {
        this.sortOrder = column;
        this.sortDir = column === 'title' ? 'asc' : 'desc';
      }
      this.libraryPage = 1;
    },
    sortIconClass(column) {
      if (this.sortOrder !== column) return 'fa-solid fa-sort';
      return this.sortDir === 'asc' ? 'fa-solid fa-sort-up' : 'fa-solid fa-sort-down';
    },
    canDropUploadHere() {
      return this.canAsk && !this.uploadBusy && ['library', 'cases'].includes(this.mode) && (!this.activeProject || !!this.activeProject.can_manage);
    },
    onWorkspaceDragEnter(event) {
      if (!this.canDropUploadHere()) return;
      if (!event.dataTransfer?.types?.includes('Files')) return;
      this.workspaceDragDepth++;
    },
    onWorkspaceDragOver(event) {
      if (!this.canDropUploadHere()) return;
      if (event.dataTransfer?.types?.includes('Files')) event.dataTransfer.dropEffect = 'copy';
    },
    onWorkspaceDragLeave() {
      if (this.workspaceDragDepth > 0) this.workspaceDragDepth--;
    },
    onWorkspaceDrop(event) {
      this.workspaceDragDepth = 0;
      if (!this.canDropUploadHere()) return;
      const files = Array.from(event.dataTransfer?.files || []);
      if (!files.length) return;
      this.startUpload();
      this.stagedFiles = files;
      this.uploadResults = [];
      this.uploadError = '';
      if (this.activeProject && !this.uploadDescriptionRequired) {
        this.$nextTick(() => this.uploadFiles());
      }
    },
    applyWorkEntry(entry) {
      if (!entry?.scope) return;
      if (this.busy) { ElementPlus.ElMessage.info('请先停止当前回答，再切换知识库视图。'); return; }
      this.workEntryApplied = true;
      this.departmentEntryApplied = true;
      const scope = entry.scope;
      this.browseLibrary();
      if (scope === 'mine') {
        this.mineOnly = true;
      } else if (scope === 'favorites') {
        this.showAllFiles();
        this.favoritesOnly = true;
      } else if (scope === 'failed') {
        this.showAllFiles();
        this.statusFilter = 'failed';
      }
      this.emitWorkView();
    },
    emitWorkView() {
      if (this.mode !== 'library' && this.mode !== 'cases') { this.$emit?.('work-change', ''); return; }
      if (this.mineOnly) { this.$emit?.('work-change', 'mine'); return; }
      if (this.favoritesOnly) { this.$emit?.('work-change', 'favorites'); return; }
      if (this.statusFilter === 'failed') { this.$emit?.('work-change', 'failed'); return; }
      if (!this.departmentFilter && this.mode === 'library') { this.$emit?.('work-change', 'all'); return; }
      this.$emit?.('work-change', '');
    },
    restoreUserPreferences() {
      if (!this.service?.username) return;
      try {
        const pinned = JSON.parse(localStorage.getItem('companyKnowledgePinned:' + this.service.username) || '[]');
        this.pinnedProjectIds = Array.isArray(pinned) ? pinned.filter(id => typeof id === 'string') : [];
      } catch { this.pinnedProjectIds = []; }
      try {
        const visited = JSON.parse(localStorage.getItem('companyKnowledgeVisited:' + this.service.username) || '[]');
        this.visitedProjectIds = Array.isArray(visited) ? visited.filter(id => typeof id === 'string').slice(0, 12) : [];
      } catch { this.visitedProjectIds = []; }
    },
    togglePinProject(project) {
      if (!project?.id) return;
      const exists = this.pinnedProjectIds.includes(project.id);
      this.pinnedProjectIds = exists ? this.pinnedProjectIds.filter(id => id !== project.id) : [project.id, ...this.pinnedProjectIds];
      try { localStorage.setItem('companyKnowledgePinned:' + this.service.username, JSON.stringify(this.pinnedProjectIds)); } catch {}
      ElementPlus.ElMessage.success(exists ? '已取消首页快捷置顶' : '已置顶到首页「项目快捷入口」');
    },
    recordProjectVisit(project) {
      if (!project?.id || !this.service?.username) return;
      this.visitedProjectIds = [project.id, ...this.visitedProjectIds.filter(id => id !== project.id)].slice(0, 12);
      try { localStorage.setItem('companyKnowledgeVisited:' + this.service.username, JSON.stringify(this.visitedProjectIds)); } catch {}
    },
    matchesFileTypeFilter(doc) {
      if (!this.fileTypeFilter) return true;
      const kind = this.fileTypeKind(doc);
      if (this.fileTypeFilter === 'media') return kind === 'audio' || kind === 'video';
      if (this.fileTypeFilter === 'text') return ['text', 'code', 'file', 'archive'].includes(kind);
      return kind === this.fileTypeFilter;
    },
    matchesPermissionFilter(item) {
      if (!this.permissionFilter) return true;
      const isSecret = item?.confidentiality && item.confidentiality !== 'internal';
      if (this.permissionFilter === 'secret') return !!isSecret;
      if (this.permissionFilter === 'restricted') return !isSecret && item?.visibility === 'restricted';
      if (this.permissionFilter === 'internal') return !isSecret && item?.visibility !== 'restricted';
      return true;
    },
    matchesPersonDoc(doc, target) {
      if (!target || !doc) return true;
      if (target === this.service?.username && doc.is_owner) return true;
      return doc.uploaded_by === target || doc.owner === target || doc.created_by === target;
    },
    matchesPersonProject(project, target) {
      if (!target || !project) return true;
      if (project.owner === target) return true;
      if (this.collectionDocuments.some(doc => doc.knowledge_project_id === project.id && this.matchesPersonDoc(doc, target))) return true;
      if (this.currentCollection === 'experience' && this.noteDrafts.some(note => note.project_id === project.id && note.created_by === target)) return true;
      return false;
    },
    folderDescendantIds(folder) {
      const children = new Map();
      for (const f of this.projectFolders) {
        if (f.project_id === folder.project_id) {
          if (!children.has(f.parent_id)) children.set(f.parent_id, []);
          children.get(f.parent_id).push(f.id);
        }
      }
      const ids = new Set(), pending = [folder.id];
      while (pending.length) {
        const cur = pending.pop();
        if (ids.has(cur)) continue;
        ids.add(cur);
        pending.push(...(children.get(cur) || []));
      }
      return ids;
    },
    folderHasPersonDoc(folder, target) {
      if (!target) return true;
      const ids = this.folderDescendantIds(folder);
      return this.documents.some(doc => doc.knowledge_project_id === folder.project_id && ids.has(doc.folder_id || '') && this.matchesPersonDoc(doc, target));
    },
    folderSummary(folder) {
      const ids = this.folderDescendantIds(folder);
      const docs = this.documents
        .filter(doc => doc.knowledge_project_id === folder.project_id && ids.has(doc.folder_id || ''))
        .sort((a, b) => (Date.parse(b.modified_at) || 0) - (Date.parse(a.modified_at) || 0));
      const counts = new Map();
      for (const d of docs) {
        const u = this.uploaderName(d);
        if (u && u !== '系统归档') counts.set(u, (counts.get(u) || 0) + 1);
      }
      const list = [...counts.entries()];
      const fallback = this.activeProject?.owner || '系统归档';
      const primaryUploader = list.length ? list[0][0] : fallback;
      const extraCount = list.length > 1 ? list.length - 1 : 0;
      const tooltip = list.length ? '上传人：' + list.map(([n, c]) => `${n} (${c}份)`).join('、') : `创建人：${fallback}`;
      const latestDate = docs.length ? docs[0].date : this.formatIsoDate(folder.updated_at || folder.created_at || this.activeProject?.updated_at);
      return { count: docs.length, primaryUploader, extraCount, tooltip, latestDate };
    },
    projectContributors(project) {
      const creator = project?.owner || '系统归档';
      const docs = this.documents
        .filter(doc => doc.knowledge_project_id === project.id)
        .sort((a, b) => (Date.parse(b.modified_at) || 0) - (Date.parse(a.modified_at) || 0));
      const counts = new Map();
      for (const d of docs) {
        const u = this.uploaderName(d);
        if (u && u !== '系统归档') counts.set(u, (counts.get(u) || 0) + 1);
      }
      if (this.caseCategories.includes(project?.category)) {
        for (const n of this.noteDrafts) {
          if (n.project_id === project.id && n.created_by && n.created_by !== '系统归档') {
            counts.set(n.created_by, (counts.get(n.created_by) || 0) + 1);
          }
        }
      }
      const all = [...counts.entries()].map(([name, count]) => ({ name, count }));
      const others = all.filter(item => item.name !== creator);
      const hasCreatorUpload = all.some(item => item.name === creator);
      const tooltip = all.length
        ? `创建人：${creator}；参与上传：` + all.map(i => `${i.name} (${i.count}份)`).join('、')
        : `创建人：${creator}`;
      return { creator, others, hasCreatorUpload, tooltip };
    },
    projectSummaryText(project) {
      if (project?.description && project.description.trim()) return project.description.trim();
      if (project?.industry && project.industry.trim()) return project.industry.trim();
      return '—';
    },
    formatIsoDate(value) {
      if (!value) return '—';
      const date = new Date(value);
      if (!Number.isFinite(date.getTime())) return '—';
      const parts = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(date);
      const y = parts.find(p => p.type === 'year')?.value;
      const m = parts.find(p => p.type === 'month')?.value;
      const d = parts.find(p => p.type === 'day')?.value;
      return y && m && d ? `${y}-${m}-${d}` : '—';
    },
    fileBadgeInfo(doc) {
      const kind = this.fileTypeKind(doc);
      const map = {
        word: { bg: '#2563eb', label: 'W' },
        sheet: { bg: '#16a34a', label: 'X' },
        pdf: { bg: '#dc2626', label: 'P' },
        slides: { bg: '#ea580c', label: 'S' },
        image: { bg: '#0891b2', label: '图' },
        video: { bg: '#7c3aed', label: '影' },
        audio: { bg: '#9333ea', label: '音' },
        text: { bg: '#475569', label: 'M' },
        code: { bg: '#0f766e', label: 'C' },
        archive: { bg: '#b45309', label: 'Z' },
      };
      return map[kind] || { bg: '#64748b', label: 'F' };
    },
    toggleSelectAllProjects() {
      if (this.busy || this.selectionBusy) return;
      const ids = this.pagedProjectDirectories.map(p => p.id);
      if (this.allPagedProjectsSelected) {
        this.selectedProjectIds = this.selectedProjectIds.filter(id => !ids.includes(id));
      } else {
        this.selectedProjectIds = [...new Set([...this.selectedProjectIds, ...ids])];
      }
      this.newConversation();
    },
    toggleSelectAllFiles() {
      if (this.busy || this.selectionBusy) return;
      const ids = this.selectablePagedFileIds;
      if (!ids.length) return;
      if (this.allPagedFilesSelected) {
        this.changeScope(this.selectedIds.filter(id => !ids.includes(id)));
      } else {
        this.changeScope([...new Set([...this.selectedIds, ...ids])]);
      }
    },
    permissionBadge(item) {
      if (!item) return { label: '内部公开', tone: 'internal' };
      if (item.confidentiality && item.confidentiality !== 'internal') return { label: '机密', tone: 'secret' };
      if (item.visibility === 'restricted') return { label: '仅指定人', tone: 'restricted' };
      return { label: '内部公开', tone: 'internal' };
    },
    uploaderName(item) {
      return item?.uploaded_by || item?.owner || item?.created_by || '系统归档';
    },
    uploaderInitial(name) {
      const s = String(name || '系').trim();
      return (s[0] || '系').toUpperCase();
    },
    uploaderColorIndex(name) {
      let sum = 0;
      for (const ch of String(name || '')) sum += ch.charCodeAt(0);
      return sum % 6;
    },
    openDetailDrawer(doc) {
      if (!doc?.id) return;
      this.detailDrawerDoc = this.detailDrawerDoc?.id === doc.id ? null : doc;
    },
    closeDetailDrawer() { this.detailDrawerDoc = null; },
    async quickUpdateReview(doc, nextReview) {
      if (!doc?.id || !doc.can_manage || this.detailDrawerReviewBusy || doc.review === nextReview) return;
      this.detailDrawerReviewBusy = true;
      try {
        const response = await this.apiFetch('/company-knowledge/documents/' + encodeURIComponent(doc.id), {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ review: nextReview }),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || '复核状态更新失败');
        this.cloudDocuments = this.cloudDocuments.map(row => row.id === doc.id ? { ...row, review: nextReview } : row);
        ElementPlus.ElMessage.success('复核状态已更新为「' + nextReview + '」');
        this.loadDocuments(false, false, true);
      } catch (error) {
        ElementPlus.ElMessage.error(error.message || '复核状态更新失败');
      } finally {
        this.detailDrawerReviewBusy = false;
      }
    },
    displayDocumentTitle(doc) {
      const raw = doc?.display_title || doc?.title || '';
      return doc?.note_id ? raw.replace(/\s*·\s*[0-9a-f]{8}\.docx$/i, '') : raw;
    },
    handleReaderBeforeClose(done) {
      if (this.readerFocus) { this.readerFocus = false; return; }
      done();
    },
    cleanSnippetAnswer(text) {
      return String(text || '').replace(/\[id_(\d+)\]/g, '[$1]').replace(/^\s*[-*]\s+/gm, '• ');
    },
    formatExcerptText(text) {
      return String(text || '').replace(/<br\s*\/?>/gi, '\n').replace(/^\s*\[empty\]\s*$/gm, '').replace(/\n{3,}/g, '\n\n').trim();
    },
    renderExcerptHtml(text) {
      const cleaned = this.formatExcerptText(text);
      if (!cleaned || this.readerSearchQuery?.trim()) return '';
      if (!/(?:^\|.+\|\s*$|^#{1,6}\s)/m.test(cleaned)) return '';
      if (typeof window.renderSafeMarkdown === 'function') return window.renderSafeMarkdown(cleaned);
      if (typeof marked !== 'undefined' && typeof DOMPurify !== 'undefined') return DOMPurify.sanitize(marked.parse(cleaned, { gfm: true, breaks: true }));
      return '';
    },
    canClipboardDocument(doc) { return !!doc?.can_manage && !!doc.can_read && !!doc.has_original && !doc.note_id && !doc.research_project_id && !['queued','uploading','parsing','indexing','deleting','deleted'].includes(doc.state); },
    fileRequestId() { return typeof crypto!=='undefined' && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36)+'-'+Math.random().toString(36).slice(2); },
    putFileClipboard(doc, action) {
      if(this.clipboardBusy || !this.canClipboardDocument(doc))return;
      this.fileClipboard={id:doc.id,title:this.displayDocumentTitle(doc),action,modified_at:doc.modified_at,username:this.service.username,collection:this.caseCategories.includes(doc.category)?'experience':'library'};this.pasteRequest=null;
      this.closeFileContext();ElementPlus.ElMessage.info((action==='cut'?'已剪切标记':'已复制')+'，请进入目标目录后粘贴。');
    },
    clearFileClipboard() { this.fileClipboard=null;this.pasteRequest=null;this.closeFileContext(); },
    openFileContext(doc,event) {
      if(event.target?.closest?.('input,textarea,select,[contenteditable="true"]'))return;
      event.preventDefault();event.stopPropagation();this.fileContextAnchor=event.currentTarget;
      const box=event.currentTarget?.getBoundingClientRect?.();
      const x=event.clientX || box?.left || 12,y=event.clientY || box?.bottom || 12;
      this.fileContext={doc:doc||null,x:Math.max(8,Math.min(x,window.innerWidth-204)),y:Math.max(8,Math.min(y,window.innerHeight-244))};
      this.$nextTick(()=>this.$refs.fileContextMenu?.querySelector('button:not([disabled])')?.focus());
    },
    closeFileContext(restore=false) { this.fileContext=null;if(restore)this.fileContextAnchor?.focus?.({preventScroll:true}); },
    fileContextKey(event) {
      if(event.key==='Escape'){event.preventDefault();this.closeFileContext(true);return;}
      if(event.key==='Tab'){this.closeFileContext();return;}
      if(!['ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
      event.preventDefault();const buttons=[...this.$refs.fileContextMenu.querySelectorAll('button:not([disabled])')];if(!buttons.length)return;
      const index=buttons.indexOf(document.activeElement);buttons[event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length].focus();
    },
    fileRowKey(doc,event) {
      if(event.key==='ContextMenu'||event.shiftKey&&event.key==='F10'){this.openFileContext(doc,event);return;}
      if(event.target?.closest?.('input,textarea,select,[contenteditable="true"]')||window.getSelection()?.toString())return;
      if((event.ctrlKey||event.metaKey)&&['c','x'].includes(event.key.toLowerCase())&&this.canClipboardDocument(doc)){
        event.preventDefault();event.stopPropagation();this.putFileClipboard(doc,event.key.toLowerCase()==='x'?'cut':'copy');
      }
    },
    directoryFileKey(event) {
      if(event.target?.closest?.('input,textarea,select,[contenteditable="true"]'))return;
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='v'&&this.canPasteFiles){event.preventDefault();this.pasteFile();}
    },
    directoryFileContext(event) { if(!event.defaultPrevented && !event.target?.closest?.('button,a,input,textarea,select,[data-project-id],[data-folder-id],.ckb-directory-card'))this.openFileContext(null,event); },
    installClipboardListeners() {
      this.fileContextCloser=event=>{if(!event.target?.closest?.('.ckb-file-context-menu'))this.closeFileContext();};
      document.addEventListener('pointerdown',this.fileContextCloser);window.addEventListener('resize',this.fileContextCloser);
    },
    dismissPasteTask(id) { this.pasteTasks=this.pasteTasks.filter(task=>task.id!==id); },
    retryPasteTask(task) {
      if(this.clipboardBusy || task.clipboard.username!==this.service.username)return;
      this.fileClipboard={...task.clipboard};this.pasteRequest={...task.request};return this.pasteFile();
    },
    pasteDocumentStatus(doc) {
      if(!doc.can_read || (!this.pasteResults[doc.id] && !doc.copy_origin?.source_id))return '';
      if(['queued','uploading','parsing','indexing'].includes(doc.state))return '文件已保存，正在建立检索索引…';
      if(doc.state==='failed')return '文件已保存，索引失败，可重试处理。';
      return '';
    },
    async pasteFile() {
      if(!this.canPasteFiles)return;
      const clipboard={...this.fileClipboard};
      if(clipboard.username!==this.service.username){this.clearFileClipboard();return;}
      const target={project_id:this.activeProjectId||'',folder_id:this.activeProjectId?(this.activeFolderId||''):''};
      if(!this.activeProjectId && this.currentCollection==='library' && this.departmentFilter)target.department=this.departmentFilter==='unassigned'?'':this.departmentFilter;
      const destination=JSON.stringify([clipboard.id,clipboard.action,target]);
      if(this.pasteRequest?.destination!==destination)this.pasteRequest={destination,id:this.fileRequestId()};
      const action=clipboard.action==='cut'?'move':'copy',path='/company-knowledge/documents/'+encodeURIComponent(clipboard.id);
      const payload={...target,request_id:this.pasteRequest.id,expected_modified_at:clipboard.modified_at};
      const task={id:this.pasteRequest.id,title:clipboard.title,clipboard,request:{...this.pasteRequest},target,collection:clipboard.collection,
        department:target.department??this.activeProject?.department??this.departmentFilter,phase:'checking',message:'正在检查目标位置与权限…'};
      this.pasteTasks=[task,...this.pasteTasks.filter(row=>row.id!==task.id)];
      const update=value=>{this.pasteTasks=this.pasteTasks.map(row=>row.id===task.id?{...row,...value}:row);};
      this.clipboardBusy=true;this.closeFileContext();let submitted=false;
      try {
        const previewResponse=await this.apiFetch(path+'/'+action+'-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        const preview=await previewResponse.json();if(!previewResponse.ok)throw Error(preview.detail||'无法检查目标目录');
        if(!preview.completed && preview.no_change){this.dismissPasteTask(task.id);ElementPlus.ElMessage.info('文件已在当前目录。');return;}
        if(!preview.completed && preview.access_changes){
          update({message:'等待确认目标权限…'});
          try{await ElementPlus.ElMessageBox.confirm('当前权限：'+preview.before_access+'\n目标权限：'+preview.after_access+'\n'+preview.permission_note,'确认文件权限变化',{confirmButtonText:'确认粘贴',cancelButtonText:'取消',type:'warning',closeOnClickModal:false});}catch{this.dismissPasteTask(task.id);return;}
        }
        let result=preview.result;
        if(!preview.completed){
          update({phase:'saving',message:clipboard.action==='cut'?'正在保存新位置…':'正在创建副本…'});submitted=true;
          const response=await this.apiFetch(path+'/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,confirmation:preview.confirmation})});
          result=await response.json();if(!response.ok){submitted=false;throw Error(result.detail||'粘贴失败');}
        }
        if(this.requestsActive===false || this.chatDisposed || clipboard.username!==this.service.username)return;
        this.catalogueMutation++;this.pasteRequest=null;
        this.cloudDocuments=[result.document,...this.cloudDocuments.filter(doc=>doc.id!==result.document.id)];
        this.pasteResults={...this.pasteResults,[result.document.id]:clipboard.action};this.libraryPage=1;
        this.dismissPasteTask(task.id);
        if(clipboard.action==='cut'){this.fileClipboard=null;this.selectedIds=[];}else{this.fileClipboard={...clipboard,completed:true};}
        ElementPlus.ElMessage.success(clipboard.action==='cut'?'文件及历史版本已移动。':'已复制为“'+this.displayDocumentTitle(result.document)+'”。'+(['queued','uploading','parsing','indexing'].includes(result.document.state)?'文件已保存，正在建立索引。':''));
        void Promise.allSettled([this.loadDocuments(),this.loadMyProjects()]);
      }catch(error){
        if(this.requestsActive!==false && !this.chatDisposed && clipboard.username===this.service.username){const message=submitted?'保存结果尚未确认，请重试核对原请求，不会重复复制。':'粘贴失败：'+error.message;update({phase:'failed',message});ElementPlus.ElMessage.error(message);}
      }finally{this.clipboardBusy=false;}
    },
    async showFileVersions(doc) {
      this.closeFileContext();this.versionOpen=true;this.versionLoading=true;this.versionRows=[];this.versionError='';this.versionTitle=doc.title;
      const sequence=++this.versionSequence;
      try{
        const response=await this.apiFetch('/company-knowledge/documents/'+encodeURIComponent(doc.id)+'/versions');const result=await response.json();if(!response.ok)throw Error(result.detail||'版本加载失败');
        if(sequence===this.versionSequence)this.versionRows=result.versions;
      }catch(error){if(sequence===this.versionSequence)this.versionError=error.message;}finally{if(sequence===this.versionSequence)this.versionLoading=false;}
    },
    departmentLabel(value) { return this.departmentOptions.find(item=>item.id===value)?.label || '待归类'; },
    itemDepartment(item) { return item.department || this.projectDirectories.find(project=>project.id===item.knowledge_project_id)?.department || ''; },
    inDepartment(item) { return this.itemDepartment(item)===(this.departmentFilter==='unassigned'?'':this.departmentFilter); },
    emitDepartment() { this.$emit?.('department-change', ['library','chat'].includes(this.mode)&&this.currentCollection==='library'?this.departmentFilter:''); },
    setDepartmentFilter(value) {
      if(this.busy){ElementPlus.ElMessage.info('请先停止当前回答，再切换部门资料。');return;}
      if(value && value!=='unassigned'&&!this.departmentOptions.some(item=>item.id===value))return;
      this.selectionSequence++;this.selectionBusy=false;this.showProjectRoot();this.departmentFilter=value;this.clearSelection();this.newConversation();this.emitDepartment();
    },
    openDepartment(value) {
      if(this.busy){ElementPlus.ElMessage.info('请先停止当前回答，再切换部门资料。');return;}
      this.departmentEntryApplied=true;this.browseLibrary();this.fixedDepartmentContext=true;this.setDepartmentFilter(value);
    },
    openChat() { if(this.mode==='chat')return;if(this.currentCollection==='library'&&this.departmentFilter){this.askLibrary();return;}this.mode='chat'; },
    async openRecycle(page=1) {
      this.recycleOpen=true; this.recycleLoading=true; this.recycleError=''; this.recyclePage=page;
      try { const q = this.recycleQuery.trim() ? '&q=' + encodeURIComponent(this.recycleQuery.trim()) : ''; const response=await this.apiFetch('/company-knowledge/recycle-bin?page='+page+q); const data=await response.json(); if(!response.ok)throw Error(data.detail||'回收站加载失败'); this.recycleItems=data.items; this.recycleTotal=data.total; this.recycleCanPurge=!!data.can_purge; }
      catch(error){this.recycleError=error.message;} finally {this.recycleLoading=false;}
    },
    async purgeRecycle(item) {
      if (this.recycleBusy || !this.recycleCanPurge) return;
      try { await ElementPlus.ElMessageBox.confirm('彻底删除《' + item.title + '》？删除后无法恢复，关联本地原件将立即清理。', '彻底删除', { confirmButtonText: '彻底删除', cancelButtonText: '取消', type: 'warning', closeOnClickModal: false }); } catch { return; }
      this.recycleBusy = item.id; this.recycleError = '';
      try {
        const response = await this.apiFetch('/company-knowledge/recycle-bin/' + encodeURIComponent(item.id), { method: 'DELETE' });
        const data = await response.json();
        if (!response.ok) throw Error(data.detail || '彻底删除失败');
        this.recycleItems = this.recycleItems.filter(row => row.id !== item.id);
        this.recycleTotal = Math.max(0, this.recycleTotal - 1);
        ElementPlus.ElMessage.success('已从回收站彻底删除。');
      } catch (error) { this.recycleError = error.message; }
      finally { this.recycleBusy = ''; }
    },
    async restoreRecycle(item) {
      if(this.recycleBusy)return;
      try {await ElementPlus.ElMessageBox.confirm('恢复《'+item.title+'》及本次一同删除的资料？文件恢复后会重新建立检索索引。','恢复资料',{confirmButtonText:'恢复',cancelButtonText:'取消',type:'info'});}catch{return;}
      this.recycleBusy=item.id; this.recycleError='';
      try {const response=await this.apiFetch('/company-knowledge/recycle-bin/'+encodeURIComponent(item.id)+'/restore',{method:'POST'});const data=await response.json();if(!response.ok)throw Error(data.detail||'恢复失败');this.catalogueMutation++;await Promise.all([this.openRecycle(this.recyclePage),this.loadProjectDirectories(),this.loadDocuments(),this.loadMyProjects(),this.loadNotes()]);ElementPlus.ElMessage.success('已恢复，检索索引将在后台更新。');for(const notice of data.notices||[])ElementPlus.ElMessage.warning(notice);}
      catch(error){this.recycleError=error.message;}finally{this.recycleBusy='';}
    },

    clearProjectPreview() {
      const state = this.projectPreview;
      clearTimeout(state.openTimer); clearTimeout(state.closeTimer);
      state.openTimer = null; state.closeTimer = null; state.pendingId = ''; state.id = ''; state.pinned = false;
    },
    dismissProjectPreview(restoreFocus = false) {
      const id = this.projectPreview.id;
      const focusInPreview = typeof document !== 'undefined' && document.activeElement?.closest?.('.ckb-project-detail-popover');
      this.clearProjectPreview(); this.projectPreview.blockedUntil = Date.now() + 500; this.projectPreview.rearmOnMove = true;
      if (restoreFocus && focusInPreview && id) {
        [...this.$el.querySelectorAll('[data-project-preview-trigger]')].find(el => el.dataset.projectPreviewTrigger === String(id))?.focus();
      }
    },
    installProjectPreviewListeners() {
      this.projectPreviewScrollListener = event => {
        if (event.target?.closest?.('.ckb-project-detail-popover')) return;
        if (typeof event.clientX === 'number') { this.projectPreview.x = event.clientX; this.projectPreview.y = event.clientY; }
        this.dismissProjectPreview();
      };
      this.projectPreviewOutsideListener = event => {
        if (event.target?.closest?.('.ckb-project-detail-popover') || this.$el.contains(event.target?.closest?.('[data-project-preview-trigger]'))) return;
        this.clearProjectPreview();
      };
      this.projectPreviewKeyListener = event => { if (event.key === 'Escape' && (this.projectPreview.id || this.projectPreview.pendingId)) this.dismissProjectPreview(true); };
      document.addEventListener('wheel', this.projectPreviewScrollListener, { capture: true, passive: true });
      document.addEventListener('scroll', this.projectPreviewScrollListener, { capture: true, passive: true });
      document.addEventListener('touchmove', this.projectPreviewScrollListener, { capture: true, passive: true });
      document.addEventListener('pointerdown', this.projectPreviewOutsideListener, true);
      document.addEventListener('keydown', this.projectPreviewKeyListener, true);
    },
    uninstallProjectPreviewListeners() {
      if (typeof document !== 'undefined') {
        if (this.projectPreviewScrollListener) {
          document.removeEventListener('wheel', this.projectPreviewScrollListener, true);
          document.removeEventListener('scroll', this.projectPreviewScrollListener, true);
          document.removeEventListener('touchmove', this.projectPreviewScrollListener, true);
        }
        if (this.projectPreviewOutsideListener) document.removeEventListener('pointerdown', this.projectPreviewOutsideListener, true);
        if (this.projectPreviewKeyListener) document.removeEventListener('keydown', this.projectPreviewKeyListener, true);
      }
      this.clearProjectPreview();
    },
    projectPreviewPoint(x, y) { return { getBoundingClientRect: () => ({x, y, left:x, right:x, top:y, bottom:y, width:0, height:0}) }; },
    queueProjectPreview(project, event) {
      if (event.pointerType && event.pointerType !== 'mouse') return;
      const state = this.projectPreview;
      state.cursorX = event.clientX; state.cursorY = event.clientY;
      if (state.pinned) return;
      const moved = state.x === null || Math.hypot(event.clientX - state.x, event.clientY - state.y) > 4;
      if (state.rearmOnMove && (event.type !== 'pointermove' || !moved)) return;
      if (state.rearmOnMove) state.rearmOnMove = false;
      clearTimeout(state.closeTimer);
      if (state.id === project.id || (state.pendingId === project.id && !moved)) return;
      clearTimeout(state.openTimer); state.id = ''; state.pendingId = project.id; state.x = event.clientX; state.y = event.clientY;
      state.openTimer = setTimeout(() => {
        if (state.pendingId !== project.id || Date.now() < state.blockedUntil || !this.$el?.isConnected || !['library', 'cases'].includes(this.mode)) return;
        state.reference = this.projectPreviewPoint(state.cursorX, state.cursorY);
        state.id = project.id; state.pendingId = ''; state.pinned = false;
      }, 400 + Math.max(0, state.blockedUntil - Date.now()));
    },
    focusProjectPreview(project, event) {
      if (!event.target?.matches?.(':focus-visible') || Date.now() < this.projectPreview.blockedUntil || this.projectPreview.pinned) return;
      const state = this.projectPreview;
      clearTimeout(state.openTimer); clearTimeout(state.closeTimer);
      state.id = ''; state.pendingId = project.id; state.reference = event.target;
      state.openTimer = setTimeout(() => {
        if (state.pendingId === project.id && this.$el?.isConnected && Date.now() >= state.blockedUntil) { state.id = project.id; state.pendingId = ''; state.pinned = false; }
      }, 200);
    },
    leaveProjectPreview(project, event) {
      const related = event?.relatedTarget;
      if (related && (event.currentTarget?.contains(related) || related.closest?.('.ckb-project-detail-popover') || related.closest?.('[data-project-preview-row]')?.dataset.projectPreviewRow === String(project.id))) return;
      const state = this.projectPreview;
      if (state.pendingId === project.id) { clearTimeout(state.openTimer); state.pendingId = ''; }
      if (state.pinned) return;
      clearTimeout(state.closeTimer);
      state.closeTimer = setTimeout(() => { if (state.id === project.id && !state.pinned) this.clearProjectPreview(); }, 180);
    },
    holdProjectPreview() { clearTimeout(this.projectPreview.closeTimer); },
    toggleProjectPreview(project, event) {
      if (this.projectPreview.id === project.id && this.projectPreview.pinned) { this.dismissProjectPreview(); return; }
      this.clearProjectPreview();
      this.projectPreview.reference = event?.detail > 0 ? this.projectPreviewPoint(event.clientX, event.clientY) : event?.currentTarget;
      this.projectPreview.id = project.id; this.projectPreview.pinned = true;
    },
    openFromDoubleClick(project,event,folderId='') { if(!event.target.closest('button,input,a,textarea,select')){this.dismissProjectPreview();this.openDirectory(project,folderId);} },
    openFileFromDoubleClick(doc,event) { if(!event.target.closest('button,input,a,textarea,select,.el-dropdown'))this.openDocument(doc); },
    fileTypeKind(doc = {}) {
      const format = String(doc.format || '').toLowerCase().replace(/^\./, '');
      const extension = format && !format.includes('/') ? format : String(doc.title || '').split('.').pop().toLowerCase();
      if (doc.media_kind === 'audio' || ['mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'wma'].includes(extension)) return 'audio';
      if (doc.media_kind === 'video' || ['mp4', 'webm', 'mov', 'avi', 'mkv', 'wmv', 'm4v'].includes(extension)) return 'video';
      if (extension === 'pdf') return 'pdf';
      if (['doc', 'docx', 'rtf', 'odt'].includes(extension)) return 'word';
      if (['xls', 'xlsx', 'csv', 'ods'].includes(extension)) return 'sheet';
      if (['ppt', 'pptx', 'odp'].includes(extension)) return 'slides';
      if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'tif', 'tiff', 'heic'].includes(extension)) return 'image';
      if (['zip', 'rar', '7z', 'tar', 'gz', 'bz2'].includes(extension)) return 'archive';
      if (['json', 'xml', 'html', 'css', 'js', 'ts', 'py', 'sql', 'yaml', 'yml'].includes(extension)) return 'code';
      if (['txt', 'md', 'markdown', 'text'].includes(extension)) return 'text';
      return 'file';
    },
    fileTypeIcon(doc) { return 'fa-solid ' + ({pdf:'fa-file-pdf',word:'fa-file-word',sheet:'fa-file-excel',slides:'fa-file-powerpoint',image:'fa-file-image',audio:'fa-file-audio',video:'fa-file-video',archive:'fa-file-zipper',code:'fa-file-code',text:'fa-file-lines',file:'fa-file'}[this.fileTypeKind(doc)]); },
    assistantHelpContext() {
      const choosingUpload = this.uploadOpen && !this.quickCapture;
      return {mode:this.mode, project_id:(choosingUpload ? this.uploadTargetProjectId : this.activeProjectId) || '', folder_id:(choosingUpload ? this.uploadTargetFolderId : this.activeFolderId) || '',
        note_id:this.noteEditorId || '', collection:this.currentCollection,
        dialog:this.noteEditorId ? 'note' : this.uploadOpen ? (this.quickCapture ? 'capture' : 'upload') : this.projectEditorOpen ? 'project' : this.folderEditorOpen ? 'folder' : this.readerOpen ? 'reader' : ''};
    },
    invalidateContentSearch() { this.searchSequence++; this.contentController?.abort(); this.contentBusy = false; this.contentMatches = []; this.contentTotal = 0; this.contentSearched = false; this.contentError = ''; },
    setSearchMode(mode) { this.searchMode = mode; this.invalidateContentSearch(); },
    async searchContent(page = 1) {
      if (this.query.trim().length < 2) { this.contentError = '正文搜索至少输入两个字符。'; return; }
      const sequence = ++this.searchSequence; this.contentController?.abort(); this.contentController = new AbortController();
      this.contentBusy = true; this.contentError = ''; this.contentSearched = true; this.contentMatches = []; this.contentPage = page;
      try {
        const response = await this.apiFetch('/company-knowledge/search', {method:'POST', signal:this.contentController.signal, headers:{'Content-Type':'application/json'}, body:JSON.stringify({query:this.query.trim(), scope:this.currentCollection === 'experience' ? 'experience' : 'accessible', document_ids:this.searchDocumentIds, page, page_size:10})});
        const result = await response.json(); if (!response.ok) throw Error(result.detail || '正文搜索失败，请重试。');
        if (sequence !== this.searchSequence) return; this.contentMatches = result.matches || []; this.contentTotal = result.total || 0;
      } catch (error) { if (sequence === this.searchSequence && error.name !== 'AbortError') this.contentError = error.message; }
      finally { if (sequence === this.searchSequence) this.contentBusy = false; }
    },
    highlightedParts(text) { const value = String(text || '').slice(0,1200), query = this.query.trim(); if (!query) return [{text:value,match:false}]; const lower=value.toLocaleLowerCase(), needle=query.toLocaleLowerCase(), parts=[]; let start=0, index; while ((index=lower.indexOf(needle,start))>=0) { parts.push({text:value.slice(start,index),match:false},{text:value.slice(index,index+query.length),match:true}); start=index+query.length; } parts.push({text:value.slice(start),match:false}); return parts; },
    knowledgeState(doc) { if(this.operationPending('delete:'+doc.id))return '删除中…';return !doc.can_read ? '需要授权' : doc.state === 'ready' ? (doc.media_kind ? '说明可检索' : ['PNG','JPG','JPEG'].includes(doc.format) ? '识别文字可检索' : '正文可检索') : doc.label; },
    async locateReference(reference) {
      if (!this.selectedDoc?.id) return;
      const id = this.selectedDoc.id, sequence = this.readerSequence; this.locating = true; this.readerMode = 'original'; this.readerOriginalFind = reference.text || '';
      if(reference.text && !(this.selectedDoc.references || []).some(ref=>ref.text===reference.text))this.selectedDoc.references=[reference,...(this.selectedDoc.references || [])];
      if(!this.selectedDoc.has_original){this.locating=false;this.readerMode='excerpts';this.readerLocation={message:'历史资料未归档原件，请核对引用片段。'};return;}
      if(this.selectedDoc.media_kind){this.locating=false;this.readerLocation={message:'这条引用来自人工文字说明，音视频未自动转写。'};return;}
      if(this.readerSheet){this.locating=false;this.readerMode='excerpts';this.readerLocation={message:'表格按工作表和行号阅读，来源页码不能直接换算成行号，请核对解析片段。'};return;}
      if(['TXT','MD','CSV'].includes(this.selectedDoc.format)){this.locating=false;this.readerLocation={message:'正在原文中匹配引用文字…'};this.$nextTick(()=>this.$refs.nativeReader?.findSource());return;}
      try { const response=await this.apiFetch('/company-knowledge/documents/'+encodeURIComponent(id)+'/locate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:(reference.text || '').slice(0,10000),pages:(reference.pages || []).map(Number).filter(n=>Number.isInteger(n)&&n>0)})}); const result=await response.json(); if(!response.ok)throw Error(result.detail || '来源定位失败'); if(this.readerOpen&&this.selectedDoc?.id===id&&this.readerSequence===sequence) this.readerLocation=result; }
      catch(error) { if(this.readerOpen&&this.selectedDoc?.id===id&&this.readerSequence===sequence)this.readerLocation={message:error.message}; }
      finally { if(this.readerSequence===sequence)this.locating=false; }
    },
    normalizeReaderText(text) { return String(text||'').normalize('NFKC').replace(/\s/g,'').toLocaleLowerCase(); },
    readerParts(text) {
      const value=String(text||''),needle=this.normalizeReaderText(this.readerSearchQuery);if(!needle)return [{text:value,match:false}];
      let compact='',offset=0;const positions=[];
      for(const char of value){const normalized=this.normalizeReaderText(char);for(const c of normalized){compact+=c;positions.push([offset,offset+char.length]);}offset+=char.length;}
      const parts=[];let cursor=0,index=0,count=0;
      while(count++<200&&(index=compact.indexOf(needle,index))>=0){const start=positions[index]?.[0],end=positions[index+needle.length-1]?.[1];if(start===undefined||end===undefined)break;parts.push({text:value.slice(cursor,start),match:false},{text:value.slice(start,end),match:true});cursor=end;index+=needle.length;}
      parts.push({text:value.slice(cursor),match:false});return parts;
    },
    referenceMatches(reference) { return !!this.readerSearchQuery&&this.normalizeReaderText(reference.text).includes(this.normalizeReaderText(this.readerSearchQuery)); },
    moveReaderMatch(delta=0) { const count=this.readerMatches.length;if(!count)return;this.readerSearchIndex=(this.readerSearchIndex+delta+count)%count;this.$nextTick?.(()=>(this.$refs.excerptReader?.querySelectorAll('.ckb-reader-hit')[this.readerSearchIndex]||this.$refs.mediaDescription?.querySelector('mark'))?.scrollIntoView({block:'center'})); },
    showReference(reference,query='') {
      if(reference.text&&!(this.selectedDoc.references||[]).some(ref=>ref.text===reference.text))this.selectedDoc.references=[{...reference,id:'引用 '+reference.id},...(this.selectedDoc.references||[])];
      this.readerLocation=null;this.readerMode='excerpts';this.readerSearchQuery=query||reference.text||'';this.readerSearchIndex=0;this.moveReaderMatch();
    },
    async findInReader() {
      const query=this.readerFind.trim();if(!query||!this.selectedDoc||this.locating||this.readerLoading)return;
      const id=this.selectedDoc.id,sequence=this.readerSequence;const current=()=>this.readerOpen&&this.selectedDoc?.id===id&&this.readerSequence===sequence&&this.readerFind.trim()===query;
      this.locating=true;this.readerLocation=null;this.readerMode='excerpts';this.readerSearchQuery=query;this.readerSearchIndex=0;this.readerExcerptError='';this.readerSearchStatus='正在搜索解析文字…';
      try {
        let pages=0;
        while(current()&&(this.readerHasMore||this.readerTotal>(this.selectedDoc.references||[]).length)&&pages++<100){const before=this.previewPage;await this.morePreview();if(before===this.previewPage)break;}
        if(!current())return;
        const incomplete=this.readerHasMore||this.readerTotal>(this.selectedDoc.references||[]).length;
        this.readerSearchStatus=(this.readerMatches.length?'命中 '+this.readerMatches.length+' 个片段':'当前解析文字未找到匹配')+(incomplete?'；尚未加载全部，可继续查找。':'；已检查全部可用解析片段。');this.moveReaderMatch();
      }finally{if(this.readerSequence===sequence)this.locating=false;}
    },
    openQuickCapture() { if(this.uploadBusy){this.uploadOpen=true;return;} this.reuploadContext=null;this.quickCapture=true; this.captureTitle=''; this.captureScene=''; this.captureMethod=''; this.uploadForm={project:'',industry:'',category:'项目经验',review:'待复核',confidentiality:'internal',visibility:'members',readersText:'',tagsText:'',description:''}; this.stagedFiles=[];this.uploadResults=[];this.uploadError='';this.uploadOpen=true; },
    droppedFiles(event) { if(this.uploadBusy)return; this.stagedFiles=Array.from(event.dataTransfer?.files || []);this.uploadResults=[];this.uploadError=''; },
    prepareCaptureNote() {
      if(!this.quickCapture || !this.captureTitle.trim())return;
      const name=this.captureTitle.trim().replace(/[\\/:*?"<>|\x00-\x1f]/g,'_').slice(0,150)+' · 经验笔记.md';
      if(this.stagedFiles.some(file=>file.name===name) || this.uploadResults.some(row=>row.id && row.name===name))return;
      const files=this.stagedFiles.map(file=>'- '+file.name).join('\n');
      const text=['# '+this.captureTitle.trim(),this.captureScene.trim()&&'## 适用场景\n'+this.captureScene.trim(),this.captureMethod.trim()&&'## 可复用做法\n'+this.captureMethod.trim(),this.uploadForm.description.trim()&&'## 补充说明\n'+this.uploadForm.description.trim(),files&&'## 同次归档附件\n'+files].filter(Boolean).join('\n\n');
      this.stagedFiles=[new File([text],name,{type:'text/markdown'}),...this.stagedFiles];
    },
    updateNoteCounts(noteId, counts) {
      for (const doc of this.documents) if (doc.note_id === noteId && doc.can_read) Object.assign(doc, counts);
      if (this.selectedDoc?.note_id === noteId) Object.assign(this.selectedDoc, counts);
    },
    async loadNotes(silent = false) {
      const sequence=++this.notesSequence;if (!silent) this.notesLoading=true;this.noteError='';
      try { const response=await this.apiFetch('/company-knowledge/notes');const data=await response.json();if(!response.ok)throw Error(data.detail || '笔记列表加载失败');if(sequence===this.notesSequence&&this.requestsActive!==false)this.noteDrafts=data.notes || []; }
      catch(error) { if(sequence===this.notesSequence&&this.requestsActive!==false&&!silent)this.noteError=error.message; }
      finally { if(sequence===this.notesSequence&&!silent)this.notesLoading=false; }
    },
    async createRichNote() {
      if(this.noteCreating)return;this.noteCreating=true;this.noteError='';
      try {const projectId=this.activeProject?.can_manage&&this.caseCategories.includes(this.activeProject.category)?this.activeProject.id:await this.captureProject();
        const response=await this.apiFetch('/company-knowledge/notes',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project_id:projectId,folder_id:projectId===this.activeProjectId?this.activeFolderId:''})});const note=await response.json();if(!response.ok)throw Error(note.detail || '笔记创建失败');this.noteEditorId=note.id;await this.loadNotes();await this.loadProjectDirectories();
      }catch(error){this.noteError=error.message;}finally{this.noteCreating=false;}
    },
    async deleteRichNote(id) {
      if(this.noteDeleting)return;this.noteDeleting=true;
      try {
        const response=await this.apiFetch('/company-knowledge/notes/'+encodeURIComponent(id)+'/deletion-preview');const preview=await response.json();if(!response.ok)throw Error(preview.detail||'笔记删除范围加载失败');
        try{await ElementPlus.ElMessageBox.confirm('确定删除图文笔记“'+preview.title+'”？将同时移除草稿、'+preview.publication_count+' 个发布版本及 '+preview.image_count+' 张配图。删除后可在回收站恢复，10 天后自动清理本地原件。','删除图文笔记',{type:'warning',confirmButtonText:'确认删除笔记',cancelButtonText:'取消',closeOnClickModal:false});}catch{return;}
        const deleted=await this.apiFetch('/company-knowledge/notes/'+encodeURIComponent(id),{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmation:preview.confirmation})});const result=await deleted.json();if(!deleted.ok)throw Error(result.detail||'笔记删除失败');
        if(this.noteEditorId===id)this.noteEditorId='';if(this.selectedDoc?.note_id===id)this.readerOpen=false;
        this.noteDrafts=this.noteDrafts.filter(n=>n.id!==id);
        this.cloudDocuments=this.cloudDocuments.filter(d=>d.note_id!==id);
        try{localStorage.removeItem('knowledgeNoteRecovery:'+this.service.username+':'+id);}catch{}
        this.catalogueMutation++;await Promise.all([this.loadDocuments(),this.loadNotes(),this.loadMyProjects()]);ElementPlus.ElMessage.success('图文笔记及其发布版本已删除。');
      }catch(error){ElementPlus.ElMessage.error(error.message);}finally{this.noteDeleting=false;}
    },
    editRichNote(id) { this.readerOpen=false;this.noteEditorId=id; },
    noteChanged() {this.loadNotes();this.loadDocuments();},
    async captureProject() {
      const name='随手记录 · 待整理'; let project=this.projectDirectories.find(p=>p.name===name&&p.owner===this.service.username&&this.caseCategories.includes(p.category));
      if(project)return project.id;
      const response=await this.apiFetch('/company-knowledge/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,category:'项目经验',industry:'',tags:['待整理'],description:'照片、手稿、录音与实践记录的临时归档空间。',review:'待复核',confidentiality:'internal',visibility:'members',readers:[]})});
      const result=await response.json(); if(!response.ok) { if(response.status===409){await this.loadProjectDirectories();project=this.projectDirectories.find(p=>p.name===name&&p.owner===this.service.username&&this.caseCategories.includes(p.category));if(project)return project.id;} throw Error(result.detail || '待整理空间创建失败'); } return result.id;
    },
    activateChatCollection(collection) { if (this.busy || this.chatCollection === collection) return; this.newConversation(); this.selectedIds = []; this.selectedProjectIds=[];this.selectedFolderIds=[]; this.chatSessions = []; this.chatScope = collection === 'experience' ? 'experience' : 'accessible'; this.loadChatHistory(); },
    openHome() {
      if(this.busy){ElementPlus.ElMessage.info('请先停止当前回答，再切换知识库页面。');return;}
      this.departmentEntryApplied=true;this.fixedDepartmentContext=false;this.newConversation();this.showProjectRoot();this.departmentFilter='';
      this.selectedIds=[];this.selectedProjectIds=[];this.selectedFolderIds=[];this.chatScope='accessible';this.mode='home';this.emitDepartment();this.refreshChatSessions();
    },
    syncTabIndicator() { const tabs = this.$el?.querySelector('.ckb-tabs'), active = tabs?.querySelector('[aria-selected="true"]'); if (!active) return; const parent = tabs.getBoundingClientRect(), rect = active.getBoundingClientRect(); this.tabIndicatorStyle = { width: rect.width + 'px', transform: 'translateX(' + (rect.left - parent.left + tabs.scrollLeft) + 'px)', opacity: 1 }; },
    navigateTabs(event) { if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return; const tabs = [...event.currentTarget.querySelectorAll('[role="tab"]')], index = tabs.indexOf(document.activeElement); if (index < 0) return; event.preventDefault(); const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length; tabs[next].focus(); tabs[next].click(); },
    async openAudit(scope = {}) { this.auditScope = scope; this.auditPage = 1; this.auditQuery = ''; this.auditEvents = []; this.auditOpen = true; await this.loadAudit(); },
    async loadAudit() {
      const sequence = ++this.auditSequence; this.auditLoading = true; this.auditError = '';
      try { const params = { ...this.auditScope, page: String(this.auditPage) }; if (this.auditQuery.trim()) params.q = this.auditQuery.trim(); const query = new URLSearchParams(params); const response = await this.apiFetch('/company-knowledge/audit-events?' + query); const data = await response.json(); if (!response.ok) throw new Error(data.detail || '操作记录加载失败'); if (sequence !== this.auditSequence) return; this.auditEvents = data.events || []; this.auditTotal = data.total || 0; this.auditCanDelete=!!data.can_delete;this.auditRetentionDays=data.retention_days||10; }
      catch (error) { if (sequence === this.auditSequence) this.auditError = error.message; }
      finally { if (sequence === this.auditSequence) this.auditLoading = false; }
    },
    async deleteAuditEvent(event) {
      if(!this.auditCanDelete || this.auditDeleting)return;
      try{await ElementPlus.ElMessageBox.confirm('删除这条“'+this.auditAction(event.action)+'”操作记录？仅删除记录，不会删除资料。','删除操作记录',{confirmButtonText:'删除记录',cancelButtonText:'取消',type:'warning',closeOnClickModal:false});}catch{return;}
      this.auditDeleting=event.id;this.auditError='';
      try{const response=await this.apiFetch('/company-knowledge/audit-events/'+encodeURIComponent(event.id),{method:'DELETE'});const result=await response.json();if(!response.ok)throw Error(result.detail||'记录删除失败');this.auditEvents=this.auditEvents.filter(row=>row.id!==event.id);this.auditTotal=Math.max(0,this.auditTotal-1);if(!this.auditEvents.length && this.auditPage>1)this.auditPage--;await this.loadAudit();ElementPlus.ElMessage.success('操作记录已删除，资料不受影响。');}catch(error){this.auditError=error.message;}finally{this.auditDeleting='';}
    },
    auditAction(action) { return ({'project.create':'创建项目','project.update':'修改项目','project.delete':'删除项目','folder.create':'创建目录','folder.update':'修改目录','folder.delete':'删除目录','document.copy':'复制文件','document.move':'移动文件','document.upload':'上传文件','document.update':'修改文件信息','document.inherit':'同步项目属性','document.retry':'重试处理','document.access_decision':'权限审批','document.delete':'删除文件','document.download':'下载文件','document.preview':'预览文件','document.export_failed':'水印导出失败'})[action] || action; },
    auditField(field) { return ({name:'项目/目录名称',title:'文件名称',industry:'行业',category:'分类',review:'复核状态',confidentiality:'保密等级',visibility:'授权范围',readers:'指定成员',tags:'标签',description:'说明',knowledge_project_id:'所属项目 ID',is_root:'根目录文件',inherits_project:'继承项目属性',owner:'归属账号',folder_id:'归档目录 ID',parent_id:'上级目录 ID',state:'处理状态',version:'版本'})[field] || field; },
    auditValue(value) { if (value === null || value === undefined || value === '') return '未设置'; return Array.isArray(value) ? value.join('，') || '无' : String(value); },
    async loadProjectDirectories() {
      if (this.projectLoading) return;
      this.projectLoading = true;
      try { const response = await this.apiFetch('/company-knowledge/projects'); const data = await response.json(); if (!response.ok) throw new Error(data.detail || '项目目录加载失败'); this.projectDirectories = data.projects || []; this.projectFolders = data.folders || []; const active = this.projectDirectories.find(project => project.id === this.activeProjectId); if (active && ['library','cases'].includes(this.mode)) this.mode = this.caseCategories.includes(active.category) ? 'cases' : 'library'; if (this.activeFolderId && !this.projectFolders.some(folder => folder.id === this.activeFolderId && folder.project_id === this.activeProjectId)) this.activeFolderId = ''; this.projectError = ''; if (this.activeProjectId && !this.projectDirectories.some(p => p.id === this.activeProjectId)) { this.activeProjectId = ''; this.activeFolderId = ''; this.projectDisplay = 'projects'; } }
      catch (error) { this.projectError = error.message; }
      finally { this.projectLoading = false; }
    },
    async deleteProjectDirectory() {
      const project=this.editingProject;if(!project?.can_manage||this.projectSaving||this.projectDeleting)return;
      this.projectDeleting=true;this.projectError='';
      try {
        const previewResponse=await this.apiFetch('/company-knowledge/projects/'+encodeURIComponent(project.id)+'/deletion-preview');
        const preview=await previewResponse.json();if(!previewResponse.ok)throw Error(preview.detail||'删除范围加载失败');
        try {await ElementPlus.ElMessageBox.confirm('确定删除项目“'+preview.name+'”？将同时移除 '+preview.document_count+' 份资料（含历史版本）、'+preview.note_count+' 篇图文笔记和 '+preview.folder_count+' 个子目录。删除后可在回收站中恢复，10 天后自动清理本地原件。','删除整个项目',{type:'warning',confirmButtonText:'确认删除整个项目',cancelButtonText:'取消',closeOnClickModal:false});}
        catch {return;}
        const response=await this.apiFetch('/company-knowledge/projects/'+encodeURIComponent(project.id),{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmation:preview.confirmation})});
        const result=await response.json();if(!response.ok)throw Error(result.detail||'项目删除失败');
        if(this.noteDrafts.some(note=>note.id===this.noteEditorId&&note.project_id===project.id))this.noteEditorId='';
        this.projectEditorOpen=false;this.editingProject=null;this.selectedIds=[];this.dismissProjectPreview();this.showProjectRoot();
        await Promise.all([this.loadDocuments(),this.loadNotes(),this.loadMyProjects()]);
        ElementPlus.ElMessage.success('项目及其中的资料、笔记和子目录已移除。');
      }catch(error){this.projectError=error.message;}
      finally{this.projectDeleting=false;}
    },
    folderLabel(folder) { const names = [folder.name]; const seen = new Set([folder.id]); let parent = folder.parent_id; while (parent && !seen.has(parent)) { seen.add(parent); const found = this.projectFolders.find(item => item.id === parent && item.project_id === folder.project_id); if (!found) break; names.unshift(found.name); parent = found.parent_id; } return names.join(' / '); },
    documentLocationLabel(doc) { const collection=this.caseCategories.includes(doc.category)?'经验沉淀':'资料库';if(!doc.knowledge_project_id)return collection+' / 根目录（独立文件）';const project=this.projectDirectories.find(p=>p.id===doc.knowledge_project_id);const folder=doc.folder_id&&this.projectFolders.find(f=>f.id===doc.folder_id&&f.project_id===doc.knowledge_project_id);return collection+' / '+(project?.name||doc.project||'项目信息暂未加载')+' / '+(doc.folder_id?(folder?this.folderLabel(folder):'目录信息暂未加载'):'项目根目录'); },
    async openUploadedDocument(item) { const doc=this.cloudDocuments.find(row=>row.id===item.id);if(!doc){ElementPlus.ElMessage.warning('资料状态尚未同步，请刷新后再查看。');return;}this.uploadOpen=false;await this.openDocument(doc); },
    canOpenDocumentDirectory(doc) { return !doc.knowledge_project_id||this.projectDirectories.some(project=>project.id===doc.knowledge_project_id); },
    documentDirectoryReason(doc) { return this.canOpenDocumentDirectory(doc)?'':doc.can_read===false?'你尚无此文件和所在项目的访问权限。':'你拥有此文件阅读权，但没有所在项目的目录权限。'; },
    openDocumentDirectory(doc) { const project=doc.knowledge_project_id&&this.projectDirectories.find(p=>p.id===doc.knowledge_project_id);if(doc.knowledge_project_id&&!project){ElementPlus.ElMessage.warning(this.documentDirectoryReason(doc));return;}this.mode=this.caseCategories.includes(doc.category)?'cases':'library';this.uploadOpen=false;if(project)this.openDirectory(project,doc.folder_id||'');else this.showProjectRoot(); },
    showProjectRoot() { clearTimeout(this.directoryTimer); this.searchMode='metadata'; this.activeProjectId = ''; this.activeFolderId = ''; this.projectDisplay = 'projects'; this.resetFilters(); this.libraryIntent = ''; this.scrollLibraryTop(); },
    showAllFiles() { clearTimeout(this.directoryTimer); this.searchMode='metadata'; this.activeProjectId = ''; this.activeFolderId = ''; this.projectDisplay = 'files'; this.scrollLibraryTop(); },
    openDirectory(project, folderId = '') {
      if (!project || (folderId && !this.projectFolders.some(folder => folder.id === folderId && folder.project_id === project.id))) return;
      clearTimeout(this.directoryTimer); this.dismissProjectPreview?.(); this.searchMode='metadata';
      this.recordProjectVisit(project);
      this.mode=this.caseCategories.includes(project.category)?'cases':'library';if(this.departmentActive && !this.inDepartment(project))this.departmentFilter=project.department||'unassigned'; this.activeProjectId = project.id; this.activeFolderId = folderId;
      this.projectDisplay = 'contents'; this.openingDirectoryId = ''; this.resetFilters(); this.advancedFiltersOpen=false; this.filterDrawerOpen=false; this.category='全部资料'; this.libraryIntent=''; this.scrollLibraryTop();
    },
    goUpDirectory() { if (!this.activeProject) return this.showProjectRoot(); const folder=this.projectFolders.find(f=>f.id===this.activeFolderId&&f.project_id===this.activeProjectId); if(folder)this.openDirectory(this.activeProject,folder.parent_id||'');else this.showProjectRoot(); },
    async batchAssignDepartment() {
      if (this.batchDepartmentBusy || !this.batchDepartmentTarget) return;
      const targets = this.selectedManageableProjects;
      if (!targets.length) { ElementPlus.ElMessage.info('请先勾选你有管理权限的项目。'); return; }
      const deptLabel = this.departmentLabel(this.batchDepartmentTarget);
      try {
        await ElementPlus.ElMessageBox.confirm(
          `将已选的 ${targets.length} 个项目（及其下属全部资料）批量归类到「${deptLabel}」？`,
          '批量归类到部门',
          { confirmButtonText: '确认归类', cancelButtonText: '取消', type: 'info', closeOnClickModal: false }
        );
      } catch { return; }
      this.batchDepartmentBusy = true;
      let ok = 0;
      const failed = [];
      try {
        for (const project of targets) {
          const payload = {
            department: this.batchDepartmentTarget,
            name: project.name,
            industry: project.industry || '',
            category: project.category || '项目原件',
            review: project.review || '待复核',
            confidentiality: project.confidentiality === 'confidential' ? 'secret' : (project.confidentiality || 'internal'),
            visibility: (project.confidentiality && project.confidentiality !== 'internal') ? 'restricted' : (project.visibility || 'members'),
            readers: Array.isArray(project.readers) ? project.readers : [],
            tags: Array.isArray(project.tags) ? project.tags : [],
            description: project.description || '',
          };
          const response = await this.apiFetch('/company-knowledge/projects/' + encodeURIComponent(project.id), {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          if (response.ok) ok++;
          else {
            const err = await response.json().catch(() => ({}));
            failed.push(`${project.name}（${err.detail || '失败'}）`);
          }
        }
        await Promise.all([this.loadProjectDirectories(), this.loadDocuments()]);
        this.clearSelection();
        this.batchDepartmentTarget = '';
        if (failed.length) {
          ElementPlus.ElMessage.warning(`已归类 ${ok} 个项目到「${deptLabel}」，另有 ${failed.length} 个失败：${failed.slice(0, 3).join('、')}`);
        } else {
          ElementPlus.ElMessage.success(`已将 ${ok} 个项目批量归类到「${deptLabel}」。`);
        }
      } catch (error) {
        ElementPlus.ElMessage.error(error.message || '批量归类失败，请重试。');
      } finally {
        this.batchDepartmentBusy = false;
      }
    },
    startProjectEditor(project = null) {
      this.editingProject = project; this.projectError = '';
      this.projectCreationDepartment=!project&&this.mode!=='cases'&&this.departmentPage?this.departmentFilter:'';
      this.projectForm = { department: project ? project.department || '' : this.departmentFilter==='unassigned'?'':this.departmentFilter, name: project?.name || '', industry: project?.industry || '', category: project?.category || (this.visibleCategories.includes(this.category) && this.category !== '全部资料' ? this.category : this.mode === 'cases' ? '项目经验' : '项目原件'), review: project?.review || '待复核', confidentiality: project?.confidentiality === 'confidential' ? 'secret' : project?.confidentiality || 'internal', visibility: project?.visibility || 'members', readersText: (project?.readers || []).join(', '), tagsText: (project?.tags || []).join('，'), description: project?.description || '' };
      this.projectEditorOpen = true;
    },
    async saveProjectDirectory() {
      if (this.projectSaving || this.projectDeleting) return;
      if(!this.editingProject&&this.projectCreationDepartment)this.projectForm.department=this.projectCreationDepartment;
      if(!this.editingProject&&!this.projectEditorIsCase&&!this.projectForm.department){this.projectError='请选择所属部门／栏目。';return;}
      const wasEditing = !!this.editingProject;
      this.projectSaving = true; this.projectError = '';
      try { const values = { ...this.projectForm, name: this.projectForm.name.trim(), tags: this.parseTags(this.projectForm.tagsText), readers: this.projectForm.readersText.split(/[,，\n]/).map(x => x.trim()).filter(Boolean) }; if (values.confidentiality !== 'internal') values.visibility = 'restricted'; const response = await this.apiFetch('/company-knowledge/projects' + (this.editingProject ? '/' + this.editingProject.id : ''), { method: this.editingProject ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(values) }); const result = await response.json(); if (!response.ok) throw new Error(result.detail || '项目保存失败'); this.projectEditorOpen = false; await this.loadDocuments(); if (this.fixedDepartmentContext && this.mode !== 'cases') this.departmentFilter = result.department || ''; if (!wasEditing) { this.activeProjectId = result.id; this.activeFolderId = ''; this.projectDisplay = 'contents'; } this.resetFilters(); }
      catch (error) { this.projectError = error.message; }
      finally { this.projectSaving = false; }
    },
    startFolderEditor(folder = null) { if (!this.activeProject?.can_manage) { ElementPlus.ElMessage.info('此项目为只读，仅创建者或管理员可新建目录。'); return; } this.editingFolder = folder; this.folderName = folder?.name || ''; this.folderError = ''; this.folderEditorOpen = true; },
    async saveFolder() {
      if (!this.activeProject?.can_manage || this.folderSaving) return;
      this.folderSaving = true; this.folderError = '';
      try { const response = await this.apiFetch('/company-knowledge/projects/' + this.activeProject.id + '/folders' + (this.editingFolder ? '/' + this.editingFolder.id : ''), { method: this.editingFolder ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: this.folderName, parent_id: this.activeFolderId }) }); const result = await response.json(); if (!response.ok) throw new Error(result.detail || '目录保存失败'); this.folderEditorOpen = false; await this.loadProjectDirectories(); }
      catch (error) { this.folderError = error.message; }
      finally { this.folderSaving = false; }
    },
    async deleteEmptyFolder() {
      if(!this.editingFolder||this.folderSaving)return;
      this.folderSaving=true;this.folderError='';
      const url='/company-knowledge/projects/'+encodeURIComponent(this.activeProject.id)+'/folders/'+encodeURIComponent(this.editingFolder.id);
      try {
        const previewResponse=await this.apiFetch(url+'/deletion-preview');
        const preview=await previewResponse.json();if(!previewResponse.ok)throw Error(preview.detail||'无法核对删除范围');
        const message=preview.recyclable
          ? '确认删除目录《'+preview.name+'》及其中的 '+preview.folder_count+' 个子目录、'+preview.document_count+' 份文件（含历史版本）、'+preview.note_count+' 篇笔记或草稿？本次删除的整个目录将进入回收站，保留 10 天，可整体恢复目录结构。'
          : '确认删除空目录《'+preview.name+'》？删除后无法恢复，不会进入回收站。';
        await ElementPlus.ElMessageBox.confirm(message,preview.recyclable?'删除目录及内容':'删除空目录',{confirmButtonText:preview.recyclable?'移入回收站':'删除目录',cancelButtonText:'取消',type:'warning'});
        const response=await this.apiFetch(url,{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmation:preview.confirmation})});
        const result=await response.json();if(!response.ok)throw Error(result.detail||'删除目录失败');
        this.folderEditorOpen=false;this.catalogueMutation++;
        await Promise.all([this.loadProjectDirectories(),this.loadDocuments(),this.loadNotes(),this.loadMyProjects()]);
        this.selectedFolderIds=this.selectedFolderIds.filter(id=>this.projectFolders.some(folder=>folder.id===id));
        this.selectedIds=this.selectedIds.filter(id=>this.documents.some(doc=>doc.id===id&&doc.state!=='deleted'));
      } catch(error) {if(error!=='cancel'&&error!=='close')this.folderError=error.message;} finally {this.folderSaving=false;}
    },
    setTheme(value, persist = true) {
      if (!['light', 'dark'].includes(value)) return;
      this.theme = value;
      if (typeof document !== 'undefined' && document.documentElement) document.documentElement.dataset.knowledgeTheme = value;
      if (persist) { try { localStorage.setItem('companyKnowledgeTheme', value); } catch {} }
    },
    restoreTheme() {
      let saved; try { saved = localStorage.getItem('companyKnowledgeTheme'); } catch {}
      this.setTheme(saved === 'dark' ? 'dark' : 'light', false);
    },
    citationDocument(group) { const found = this.documents.find(doc => doc.cloud_id === group.document_id); if (found) return found; const extension = (group.title || '').match(/\.([a-z0-9]{1,5})$/i)?.[1]; return { title: group.title, format: extension?.toUpperCase() || 'DOC' }; },
    fileAppearance(doc) {
      const format = (doc.format || '').toUpperCase();
      if (doc.media_kind === 'audio') return 'audio';
      if (doc.media_kind === 'video') return 'video';
      if (format === 'PDF') return 'pdf';
      if (['DOC', 'DOCX'].includes(format)) return 'word';
      if (['XLS', 'XLSX', 'CSV'].includes(format)) return 'sheet';
      if (['PPT', 'PPTX'].includes(format)) return 'slides';
      if (['PNG', 'JPG', 'JPEG'].includes(format)) return 'image';
      return 'text';
    },
    parseTags(text) { return [...new Set((text || '').split(/[,，、;；\n]/).map(tag => tag.trim()).filter(Boolean))]; },
    documentInDateRange(doc) {
      if (!this.dateFrom && !this.dateTo) return true;
      const value = new Date(doc[this.dateField || 'created_at']);
      if (!Number.isFinite(value.getTime())) return false;
      const from = this.dateFrom ? new Date(this.dateFrom + 'T00:00:00').getTime() : -Infinity;
      const until = this.dateTo ? new Date(this.dateTo + 'T00:00:00').getTime() + 86400000 : Infinity;
      return value.getTime() >= from && value.getTime() < until;
    },
    browseCases(category = '全部资料') { this.fixedDepartmentContext=false;this.departmentFilter='';this.showProjectRoot(); this.resetFilters(); this.category = category; this.mode = 'cases'; this.libraryIntent = ''; this.activateChatCollection('experience'); },
    withFeedback(key, label, work, options = {}) { return this.feedback ? this.feedback('knowledge:' + key, label, work, options) : work(() => {}); },
    operationPending(key) { return !!this.operationState?.['knowledge:' + key] || key.startsWith('delete:') && !!this.documentDeleteIds?.includes(key.slice(7)); },
    cancelPendingReads() { for (const cancel of this.pendingReads || []) cancel(); },
    async apiFetch(url, options = {}) {
      const token = localStorage.getItem('accessToken');
      const readOnly = ['GET', 'HEAD'].includes((options.method || 'GET').toUpperCase());
      const backgroundDownload = readOnly && (/\/original\?download=true(?:&|$)/.test(url) || /\/download(?:\?|$)/.test(url));
      const convertedPreview = readOnly && /\/documents\/[^/]+\/(?:page|thumbnail)(?:\?|$)/.test(url);
      if (this.requestsActive === false) throw new Error('已离开知识库页面，请重新打开后再试。');
      const assertCurrent = () => {
        if (readOnly && !backgroundDownload && this.requestsActive === false) throw new Error('已离开知识库页面，请重新打开后再试。');
        if (token !== localStorage.getItem('accessToken')) throw new Error('登录账号已变更，请重新打开资料。');
      };
      assertCurrent();
      // Only reads have a deadline. A timed-out mutation may already be saved;
      // never abort/retry an upload, approval or chat as if it had not happened.
      const controller = readOnly ? new AbortController() : null;
      let timer, cancel;
      const cleanup = () => { clearTimeout(timer); this.pendingReads?.delete(cancel); if (cancel) options.signal?.removeEventListener('abort', cancel); };
      const deadline = readOnly ? new Promise((_, reject) => {
        const stop = message => { const error = new Error(message); cleanup(); reject(error); controller.abort(error); };
        cancel = () => stop('读取已停止，请重新打开资料。');
        if (!backgroundDownload) this.pendingReads?.add(cancel);
        // Office previews may need the server's 180-second conversion window.
        timer = setTimeout(() => stop(convertedPreview ? '原件转换等待超时，请重试预览或下载水印副本。' : '读取超时，请重试；未重复提交任何操作。'), backgroundDownload || url.includes('/original') || /\/notes\/[^/]+\/export/.test(url) ? 600000 : convertedPreview ? 210000 : 30000);
        if (options.signal?.aborted) cancel(); else options.signal?.addEventListener('abort', cancel, {once:true});
      }) : null;
      const wait = promise => deadline ? Promise.race([promise, deadline]) : promise;
      try {
        const response = await wait(fetch(url, { ...options, ...(controller ? {signal:controller.signal} : {}), headers: { ...options.headers, Authorization: 'Bearer ' + (token || '') } }));
        assertCurrent();
        if (response.status === 401) throw new Error('登录已过期，请重新登录。');
        // Check again after body parsing, not just when the headers arrive.
        // Slow JSON/blob responses must never restore data or download a file
        // after the user signs into another account or leaves this component.
        for (const method of ['json', 'blob', 'text', 'arrayBuffer']) {
          if (typeof response[method] !== 'function') continue;
          const parse = response[method].bind(response);
          response[method] = async (...args) => {
            try { assertCurrent(); const value = await wait(parse(...args)); assertCurrent(); return value; }
            finally { cleanup(); }
          };
        }
        return response;
      } catch (error) { cleanup(); throw error; }
    },
    async loadService() {
      try {
        const response = await this.apiFetch('/company-knowledge/status');
        if (!response.ok) throw new Error('无法读取知识库状态。');
        this.service = await response.json();
        if (!this.service.access_allowed) throw new Error('当前账号不可使用公司知识库，请联系管理员检查账号状态。');
        if (!this.service.configured) throw new Error('公司知识库尚未配置，请联系管理员。');
        this.restoreRetryTracking();
        this.restoreUserPreferences();
        try { this.favorites = JSON.parse(localStorage.getItem('companyKnowledgeFavorites:' + this.service.username) || '[]'); } catch { this.favorites = []; }
        if (!this.viewRestored) {
          if(this.departmentEntryApplied || this.workEntryApplied)this.viewRestored=true;
          else { this.restoreLibraryView();if(this.workEntry)this.applyWorkEntry(this.workEntry);else if(this.departmentEntry)this.openDepartment(this.departmentEntry.department); }
        }
        try { const saved=JSON.parse(sessionStorage.getItem('companyKnowledgeReturn:'+this.service.username)||'null');if(saved?.view&&['library','cases'].includes(saved.view.mode))this.returnLocation=saved; }catch{}
        if (sessionStorage.getItem('companyKnowledgeOpenMyProjects') === '1') {
          sessionStorage.removeItem('companyKnowledgeOpenMyProjects');
          this.browseLibrary(); this.mineOnly = true;
        }
        this.initialCatalogueLoad = this.loadDocuments();
        await Promise.all([this.initialCatalogueLoad, this.loadMyProjects(), this.loadAccessRequests()]);
        await this.loadRecentRetryTracking();
        this.openPendingDeepLink();
        if (this.mode === 'cases') this.chatScope = 'experience';
        if(this.departmentEntryApplied)await this.refreshChatSessions();else await this.loadChatHistory();
      } catch (error) { this.serviceError = error.message; }
    },
    async loadDocuments(more = false, refresh = false, silent = false) {
      if (this.loading || (silent && this.silentRefreshing)) { if (refresh) this.catalogueRefreshQueued = true; return; }
      const mutation=this.catalogueMutation||0;
      const previousAccess = JSON.stringify(this.cloudDocuments.map(doc => [doc.id, doc.can_read, doc.version, doc.modified_at, doc.state]));
      if (silent) this.silentRefreshing = true;
      else { this.loading = true; this.serviceError = ''; }
      const directories = this.loadProjectDirectories?.();
      try {
        let lastPage = more ? this.documentPage + 1 : Math.max(1, this.documentPage);
        const incoming = []; let result;
        const readPage = async (page, attempt = 0) => {
          try {
            const response = await this.apiFetch('/company-knowledge/documents?page_number=' + page + '&page_size=100&local_only=true&refresh=' + (refresh && page === 1));
            const value = await response.json();
            if (response.status === 403) { this.newConversation(); this.chatSessions = []; this.service.access_allowed = false; }
            if (!response.ok) throw new Error(value.detail || '资料加载失败。');
            return value;
          } catch (err) {
            if (attempt < 1 && /failed to fetch|network|load failed/i.test(String(err?.message || ''))) {
              await new Promise(r => setTimeout(r, 350));
              return readPage(page, attempt + 1);
            }
            if (/failed to fetch|networkerror/i.test(String(err?.message || ''))) throw new Error('网络连接暂时中断，请点击重试。');
            throw err;
          }
        };
        const firstPage = more ? lastPage : 1;
        result = await readPage(firstPage); incoming.push(...result.documents);
        lastPage = Math.max(lastPage, Math.ceil(result.total_count / 100));
        for (let page = firstPage + 1; result.documents.length && page <= lastPage; page += 2) {
          const pages = Array.from({length:Math.min(2,lastPage-page+1)},(_,i)=>page+i);
          const batch = await Promise.all(pages.map(p => readPage(p)));
          for (const value of batch) incoming.push(...value.documents);
        }
        if(mutation!==(this.catalogueMutation||0)){this.catalogueRefreshQueued=true;return;}
        this.cloudDocuments = [...new Map((more ? [...this.cloudDocuments, ...incoming] : incoming).map(doc => [doc.id, doc])).values()];
        this.loadNotes?.(silent); this.totalDocuments = result.total_count; this.documentPage = lastPage;
        this.categories = ['全部资料', ...new Set([...['项目原件', '研究成果', '方法与模板', '访谈纪要', '行业资料'], ...this.cloudDocuments.map(doc => doc.category)])]; if (!silent) this.serviceError = result.warning || '';
        if (this.selectedIds.some(id => !this.cloudDocuments.some(doc => doc.id === id && doc.can_read !== false))) {
          this.chatScopeUnavailable = true; this.chatError = '所选资料已删除或权限已变化，请重新选择资料。';
        }
        const currentAccess = JSON.stringify(this.cloudDocuments.map(doc => [doc.id, doc.can_read, doc.version, doc.modified_at, doc.state]));
        if (previousAccess !== currentAccess) this.invalidateContentSearch?.();
        if (previousAccess !== currentAccess && this.chatSessionId && !this.busy && !this.chatHistoryBusy) await this.loadChatHistory(this.chatSessionId);
      } catch (error) { if (!silent) this.serviceError = error.message; }
      finally { await directories; this.lastCataloguePoll = Date.now(); if (silent) this.silentRefreshing = false; else this.loading = false; if (!this.restoringView && this.libraryPageCount) this.libraryPage = Math.min(this.libraryPage, this.libraryPageCount);if(this.catalogueRefreshQueued&&this.requestsActive!==false){this.catalogueRefreshQueued=false;await this.loadDocuments();} }
    },
    async loadMyProjects() {
      try {
        const response = await this.apiFetch('/company-knowledge/my-projects');
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || '我的项目加载失败。');
        this.myProjects = result;
      } catch (error) { this.serviceError = this.serviceError || error.message; }
    },
    async loadAccessRequests() {
      if (!this.service.access_allowed || this.accessLoading) return;
      this.accessLoading = true; this.accessError = '';
      try {
        const endpoint = this.service.is_admin ? '/company-knowledge/access-requests' : '/company-knowledge/access-requests/mine';
        const response = await this.apiFetch(endpoint);
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || '权限申请加载失败。');
        this.accessRequests = result.requests || result;
      } catch (error) { this.accessError = error.message; }
      finally { this.accessLoading = false; }
    },
    saveLibraryView() { if (!this.viewRestored || !this.service.username) return; try { localStorage.setItem('companyKnowledgeView:' + this.service.username, JSON.stringify(this.libraryView)); } catch {} },
    restoreLibraryView() { this.restoringView = true; try { const saved = JSON.parse(localStorage.getItem('companyKnowledgeView:' + this.service.username) || '{}'); for (const key of ['departmentFilter','category','query','projectFilter','industryFilter','fileTypeFilter','permissionFilter','personFilter','statusFilter','reviewFilter','tagFilter','dateFrom','dateTo']) if (typeof saved[key] === 'string') this[key] = saved[key]; if (['projects','files','contents'].includes(saved.projectDisplay)) this.projectDisplay = saved.projectDisplay; if (typeof saved.activeProjectId === 'string') this.activeProjectId = saved.activeProjectId; if (typeof saved.activeFolderId === 'string') this.activeFolderId = saved.activeFolderId; this.libraryLayout = 'list'; if (['home','library','chat','cases'].includes(saved.mode)) this.mode = saved.mode; if (saved.mode === 'chat' && saved.chatCollection === 'experience') this.chatScope = 'experience'; if ([20,50,100].includes(saved.libraryPageSize)) this.libraryPageSize = saved.libraryPageSize; if (Number.isInteger(saved.libraryPage) && saved.libraryPage > 0) this.libraryPage = saved.libraryPage; if (['created_at','modified_at'].includes(saved.dateField)) this.dateField = saved.dateField; if (['updated','title'].includes(saved.sortOrder)) this.sortOrder = saved.sortOrder; if (typeof saved.fixedDepartmentContext === 'boolean') this.fixedDepartmentContext = saved.fixedDepartmentContext; if (typeof saved.favoritesOnly === 'boolean') this.favoritesOnly = saved.favoritesOnly; if (typeof saved.mineOnly === 'boolean') this.mineOnly = saved.mineOnly; } catch {} try { const history = JSON.parse(localStorage.getItem('companyKnowledgeReading:' + this.service.username) || '[]'); this.readingHistory = Array.isArray(history) ? history.filter(id => typeof id === 'string').slice(0, 20) : []; } catch {} if(this.departmentFilter!=='unassigned'&&!this.departmentOptions.some(item=>item.id===this.departmentFilter))this.departmentFilter='';this.viewRestored = true; this.emitWorkView(); if (this.$nextTick) this.$nextTick(() => { this.restoringView = false; }); else this.restoringView = false; },
    scrollLibraryTop() { this.$nextTick?.(() => { if (this.$refs?.documentTable) this.$refs.documentTable.scrollTop = 0; }); },
    changeLibraryPage(page) { this.libraryPage = Math.max(1, Math.min(page, this.libraryPageCount)); this.scrollLibraryTop(); },
    async askLibrary() {
      if (this.busy) return;
      if (this.selectionBusy) return;
      if(this.mode==='cases'&&this.mineOnly&&!this.selectionCount){if(!this.collectionDocuments.some(doc=>doc.is_owner&&doc.can_read&&doc.state==='ready'&&doc.is_current!==0)){ElementPlus.ElMessage.info('我的笔记中暂无可检索资料，请先发布笔记或等待文件处理完成。');return;}const origin=this.captureBrowseLocation();this.newConversation();this.selectedIds=[];this.chatScope='my-experience';this.askSelection(origin);return;}
      const origin = this.captureBrowseLocation();
      if (this.selectedProjectIds.length || this.selectedFolderIds.length || (!this.selectedIds.length && (this.activeProjectId || this.departmentActive))) {
        const sequence = ++this.selectionSequence, locationKey = this.libraryFilterKey;
        this.selectionBusy = true;
        try {
          const response = await this.apiFetch('/company-knowledge/selection', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
            scope:this.currentCollection==='experience'?'experience':'accessible',
            ...(this.departmentActive?{department:this.departmentFilter==='unassigned'?'':this.departmentFilter}:{}),
            project_ids:this.selectedProjectIds.length||this.selectedFolderIds.length||this.selectedIds.length?this.selectedProjectIds:[...(this.activeFolderId||!this.activeProjectId?[]:[this.activeProjectId])],
            folder_ids:this.selectedProjectIds.length||this.selectedFolderIds.length||this.selectedIds.length?this.selectedFolderIds:[...(this.activeFolderId?[this.activeFolderId]:[])],document_ids:this.selectedIds})});
          const result = await response.json(); if(!response.ok)throw Error(result.detail||'提问范围加载失败。');
          if(sequence!==this.selectionSequence||locationKey!==this.libraryFilterKey)return;
          this.changeScope(result.document_ids); this.selectedProjectIds=[]; this.selectedFolderIds=[];
          if(result.skipped_count)ElementPlus.ElMessage.info('已选择 '+result.document_count+' 份可检索资料，另有 '+result.skipped_count+' 份尚未完成索引或仅归档。');
          this.askSelection(origin); return;
        } catch(error) { if(sequence===this.selectionSequence)ElementPlus.ElMessage.error(error.message); }
        finally { if(sequence===this.selectionSequence)this.selectionBusy=false; }
        return;
      }
      if (this.selectedDocuments.some(doc => this.caseCategories.includes(doc.category) !== (this.currentCollection === 'experience'))) this.changeScope([]);
      if (this.libraryIntent === 'compare') {
        if (this.selectedIds.length < 2) { ElementPlus.ElMessage.info('请先勾选至少两份可检索资料。'); return; }
        this.draft = '比较所选资料的结论差异，逐项列出依据与待复核事项。';
        this.libraryIntent = ''; this.askSelection(); return;
      }
      if (!this.selectedIds.length && this.libraryScopeFiltered) {
        const ids = this.filteredDocuments.filter(doc => doc.can_read && doc.state === 'ready' && doc.is_current !== 0).map(doc => doc.id);
        if (!ids.length) { ElementPlus.ElMessage.info('当前范围没有可检索资料。'); return; }
        if (ids.length > 1000) { ElementPlus.ElMessage.info('当前范围超过 1000 份资料，请缩小范围。'); return; }
        this.changeScope(ids);
      }
      if (!this.selectedIds.length) this.changeScope([]);
      this.askSelection(origin);
    },
    browseProject(name) { const directory = this.projectDirectories.find(p => p.name === name); if (directory) { this.mode = 'library'; this.openDirectory(directory); return; } this.showAllFiles(); this.selectCategory('全部资料'); this.projectFilter = name; this.mode = 'library'; },
    browseMyProject(name = '') { const mode = this.currentCollection === 'experience' ? 'cases' : 'library'; this.showProjectRoot(); const directory = this.collectionProjects.find(p => p.name === name && p.owner === this.service.username); if (directory) { this.mode = mode; this.openDirectory(directory); return; } this.selectCategory('全部资料'); this.mineOnly = true; this.projectFilter = name; this.mode = mode; },
    browseMyNotes() { this.showProjectRoot();this.selectCategory('全部资料');this.mode='cases';this.activateChatCollection('experience');this.projectDisplay='files';this.mineOnly=true; },
    summarizeMyProjects() { if (this.busy) return; const experience = this.currentCollection === 'experience'; this.newConversation(); this.selectedIds = []; this.chatScope = experience ? 'my-experience' : 'my-projects'; this.mode = 'chat'; this.sendQuestion(experience ? '请仅根据我在经验沉淀中的项目资料，总结我沉淀的实践经验，用 Markdown 表格列出主题、可复用方法和引用依据。' : '请根据我上传的项目资料，总结我参与过的项目、主要研究内容和可复用经验；先给出简短总结，再用 Markdown 表格列出项目、行业、资料数量和主要成果，并标注引用依据。'); },
    browseLibrary() { this.fixedDepartmentContext=false;this.departmentFilter='';this.showProjectRoot(); this.selectCategory('全部资料'); this.mode = 'library'; this.libraryIntent = ''; this.activateChatCollection('library'); },
    browseHomeNode(key) {
      if (key === 'cases' || key === 'templates') { this.browseCases(key === 'templates' ? '方法与模板' : '全部资料'); return; }
      this.browseLibrary();
      if (key === 'results') { this.showAllFiles(); this.selectCategory('研究成果'); }
    },
    browseHomeStatus(kind) { this.browseLibrary(); this.showAllFiles(); if (kind === 'review') this.reviewFilter = '待复核'; else if (kind === 'attention') this.statusFilter = this.failedCount ? 'failed' : this.documents.find(doc => ['queued', 'uploading', 'parsing', 'indexing'].includes(doc.state))?.state || ''; else if (kind === 'ready') this.statusFilter = 'ready'; },
    openHomeLibrary() { this.browseLibrary(); this.showAllFiles?.(); },
    searchHomeDocuments() { this.openHomeLibrary(); this.query = this.homeSearch.trim(); this.libraryPage = 1; },
    projectCardDate(value, full = false) { if (!value) return '—'; const date = new Date(value); if (!Number.isFinite(date.getTime())) return '—'; return full ? date.toLocaleString('zh-CN', {timeZone:'Asia/Shanghai', hour12:false}) : this.formatIsoDate(value); },
    beginResearch(question) { if (this.busy) return; const text = typeof question === 'string' ? question.trim() : this.homeQuestion.trim(); if (!text) return; this.changeScope([]); this.mode = 'chat'; this.homeQuestion = ''; this.sendQuestion(text); },
    prepareResearch(kind) {
      if (this.busy) return;
      if (kind === 'cases' || kind === 'templates') { this.browseCases(kind === 'templates' ? '方法与模板' : '全部资料'); return; }
      this.browseLibrary(); this.showAllFiles(); this.changeScope([]); this.libraryIntent = 'compare';
    },
    selectCategory(category, keepDirectory=false) { clearTimeout(this.directoryTimer); this.searchMode='metadata'; this.invalidateContentSearch?.(); if(!keepDirectory){this.activeProjectId='';this.activeFolderId='';this.projectDisplay='projects';this.libraryIntent='';} this.resetFilters(); this.category = category; },
    selectFavorites() { const active = this.favoritesOnly; this.selectCategory('全部资料'); this.showAllFiles(); this.favoritesOnly = !active; },
    selectFailed() { const active = this.statusFilter === 'failed'; this.selectCategory('全部资料'); this.showAllFiles(); this.statusFilter = active ? '' : 'failed'; },
    viewUploaded() { this.searchMode='metadata'; const experience = this.quickCapture || (this.uploadTargetProject ? this.caseCategories.includes(this.uploadTargetProject.category) : this.caseCategories.includes(this.uploadForm.category)); this.activeProjectId=this.quickCapture ? this.projectDirectories.find(p=>p.name==='随手记录 · 待整理'&&p.owner===this.service.username&&this.caseCategories.includes(p.category))?.id || '' : this.uploadTargetProjectId;this.activeFolderId=this.quickCapture?'':this.uploadTargetFolderId;this.projectDisplay=this.activeProjectId?'contents':'projects';this.libraryIntent=''; this.resetFilters(); this.selectCategory('全部资料',true); this.mode = experience ? 'cases' : 'library';this.departmentFilter=experience?'':this.uploadForm.department||''; this.uploadOpen = false; },
    showMode(mode) { this.mode = mode; },
    selectSpace(id) { this.space = this.space === id ? 'all' : id; },
    setWorkFilter(value) {
      if (value === 'favorites') {
        this.statusFilter = '';
        this.favoritesOnly = true;
        if (this.showingProjects) this.projectDisplay = 'files';
      } else if (value === 'failed') {
        this.favoritesOnly = false;
        this.statusFilter = 'failed';
        if (this.showingProjects) this.projectDisplay = 'files';
      } else {
        this.favoritesOnly = false;
        this.statusFilter = '';
        if (!this.activeProjectId && this.projectDisplay === 'files') this.projectDisplay = 'projects';
      }
      this.libraryPage = 1;
      this.emitWorkView();
    },
    clearAllFilters() {
      const wasWorkFileView = !this.activeProjectId && (this.favoritesOnly || this.statusFilter === 'failed');
      this.resetFilters();
      if (wasWorkFileView) this.projectDisplay = 'projects';
      this.emitWorkView();
    },
    resetFilters() { this.searchMode='metadata'; if (!this.fixedDepartmentContext) this.departmentFilter = ''; this.advancedFiltersOpen = false; this.filterDrawerOpen = false; this.tagFilter = ''; this.dateFrom = ''; this.dateTo = ''; this.recentUploadIds = []; this.query = ''; this.space = 'all'; this.favoritesOnly = false; this.mineOnly = false; this.personFilter = ''; this.projectFilter = ''; this.industryFilter = ''; this.fileTypeFilter = ''; this.permissionFilter = ''; this.statusFilter = ''; this.reviewFilter = ''; },
    toggleFavorite(id) { this.favorites = this.favorites.includes(id) ? this.favorites.filter(x => x !== id) : [...this.favorites, id]; try { localStorage.setItem('companyKnowledgeFavorites:' + this.service.username, JSON.stringify(this.favorites)); } catch {} },
    async openDocument(doc) {
      if (!doc.can_read) { await this.requestAccess(doc); return; }
      if (doc.format === 'H5') { this.$emit('open-h5', doc); return; }
      this.readingHistory = [doc.id, ...this.readingHistory.filter(id => id !== doc.id)].slice(0, 20);
      try { localStorage.setItem('companyKnowledgeReading:' + this.service.username, JSON.stringify(this.readingHistory)); } catch {}
      this.readerImageZoom=100;this.readerSheet=null;this.readerOriginalCode='';this.readerLocation = null; this.readerFind = '';this.readerOriginalFind='';this.readerSearchQuery='';this.readerSearchStatus='';this.readerSearchIndex=0;this.readerHasMore=false;this.readerExcerptError='';this.readerOriginalError=''; this.readerFocus = false; this.locating = false; this.releaseReader(); this.selectedDoc = { ...doc, references: this.allReferences.filter(ref => ref.document_id === doc.cloud_id) };
      this.readerMode = doc.has_original ? 'original' : 'excerpts'; this.readerTrace = ''; this.readerOriginalLoading = false;
      this.readerOpen = true; this.readerPDFPages = 0; this.previewPage = 1; this.readerTotal = 0; this.readerError = '';
      const id = doc.id, sequence = ++this.readerSequence;
      const current = () => this.selectedDoc?.id === id && this.readerOpen && this.readerSequence === sequence;
      this.readerLoading = true;
      const original = async () => {
        if (!doc.has_original && !doc.media_kind) return;
        if (!doc.media_kind && !['DOCX','DOC','XLS','XLSX','PPT','PPTX','TXT','MD','CSV','PDF','PNG','JPG','JPEG','WEBP','GIF','BMP'].includes(doc.format)) return;
        this.readerOriginalLoading = true;
        try {
          if(doc.media_kind){await this.loadMediaPlayback(doc,current);return;}
          if(doc.format==='XLSX') { const probe=await this.apiFetch('/company-knowledge/documents/'+encodeURIComponent(id)+'/sheet');const table=await probe.json();if(!probe.ok){if(current())this.readerOriginalCode=probe.headers?.get('X-Preview-Error')||'';throw Error(table.detail||'表格无法读取');}if(['table','workbook'].includes(table.mode)){if(current()){this.readerSheet=table;this.readerTrace=probe.headers?.get('X-Watermark-Trace')||'';}return;} }
          const paged=['PDF','DOC','DOCX','XLS','XLSX','PPT','PPTX'].includes(doc.format);
          const response = await this.apiFetch('/company-knowledge/documents/' + encodeURIComponent(id) + (paged ? '/page?page=1' : '/original'), paged ? {headers:{Accept:'image/webp'}} : {});
          if (!response.ok) { const data = await response.json().catch(() => ({})); if(current())this.readerOriginalCode=response.headers?.get('X-Preview-Error')||'';throw new Error(data.detail || '原件预览暂不可用，请重试或下载文件。'); }
          const blob = await response.blob();
          if (!current()) return;
          this.readerTrace = response.headers?.get('X-Watermark-Trace') || '';
          if (['TXT','MD','CSV'].includes(doc.format)) this.readerBlob = typeof Vue !== 'undefined' ? Vue.markRaw(blob) : blob;
          else { this.readerUrl = URL.createObjectURL(blob); if (['PDF','DOC','DOCX','XLS','XLSX','PPT','PPTX'].includes(doc.format)) this.readerPDFPages = Number(response.headers.get('X-Document-Pages') || 1); }
        } catch (error) { if (current()) { this.readerOriginalError = error.message;if(this.readerOriginalCode==='original_missing')this.selectedDoc.has_original=false; } }
        finally { if (current()) this.readerOriginalLoading = false; }
      };
      const excerpts = async () => {
        if (doc.media_kind) { this.selectedDoc.references = doc.description?[{id:'说明',text:doc.description,pages:[]}]:[];this.readerTotal=this.selectedDoc.references.length;return; }
        try {
          const response = await this.apiFetch('/company-knowledge/documents/' + encodeURIComponent(id) + '/preview');
          const result = await response.json();
          if (!response.ok) throw new Error(result.detail || '检索片段加载失败。');
          if (current()) { this.selectedDoc.references = result.references; this.readerTotal = Number(result.total)||result.references?.length||0;this.readerHasMore=Boolean(result.has_more)||this.readerTotal>(result.references?.length||0); if (result.message && !doc.has_original) this.readerError = result.message; }
        } catch (error) { if (current()) this.readerExcerptError = error.message; }
      };
      try { await Promise.all([original(), excerpts()]); }
      finally { if (current()) this.readerLoading = false; }
    },
    async loadMediaPlayback(doc,current,retry=false) {
      this.readerMediaMessage='正在准备播放…';
      for(let attempt=0;attempt<180&&current();attempt++){
        const response=await this.apiFetch('/company-knowledge/documents/'+encodeURIComponent(doc.id)+'/playback'+(retry&&attempt===0?'?retry=true':''));
        const result=await response.json();if(!current())return;
        if(response.status===202||response.status===429){
          this.readerMediaMessage=result.message||result.detail||'正在排队准备播放…';
          await new Promise(resolve=>{this.readerMediaWake=resolve;this.readerMediaTimer=setTimeout(resolve,2000);});
          this.readerMediaWake=null;continue;
        }
        if(!response.ok)throw Error(result.detail||'播放准备失败，请重试或下载原文件。');
        this.readerUrl=result.url;this.readerMediaMessage='正在加载播放信息…';return;
      }
      if(current())throw Error('播放准备耗时较长，可稍后重试或先下载原文件。');
    },
    async retryMediaPlayback() {
      const doc=this.selectedDoc;if(!doc||this.readerOriginalLoading)return;
      this.releaseReader();this.readerError='';this.readerOriginalError='';this.readerOriginalLoading=true;
      const sequence=++this.readerSequence,current=()=>this.readerOpen&&this.selectedDoc?.id===doc.id&&this.readerSequence===sequence;
      try{await this.loadMediaPlayback(doc,current,true);}catch(error){if(current())this.readerOriginalError=error.message;}
      finally{if(current())this.readerOriginalLoading=false;}
    },
    mediaPlaybackError(event) {
      if(event.target?.getAttribute && event.target.getAttribute('src')!==this.readerUrl)return;
      const code=event.target?.error?.code;
      this.readerMediaMessage='';this.readerOriginalError=code===3||code===4?'浏览器无法解码播放版本，请重试或下载原文件。':'播放加载失败，可能是网络中断或播放授权过期，请重试。';
    },
    imagePreviewError(event) {
      if(this.selectedDoc?.media_kind||event.target?.src!==this.readerUrl)return;
      this.releaseReader();this.readerOriginalError='图片解码失败，请重试预览或下载原图。';
    },
    releaseReader() { clearTimeout(this.readerMediaTimer);this.readerMediaWake?.();this.readerMediaWake=null;this.readerMediaMessage='';this.readerSheet=null;if (this.readerUrl?.startsWith('blob:')) URL.revokeObjectURL(this.readerUrl); this.readerUrl = ''; this.readerBlob = null; },
    async restoreOriginal(event) {
      const file=event.target.files?.[0],doc=this.selectedDoc;if(!file||!doc||this.restoringOriginal)return;
      event.target.value='';this.restoringOriginal=true;const sequence=this.readerSequence;
      try {
        try{await ElementPlus.ElMessageBox.confirm('为“'+doc.title+'”补传原件？请核对文件对应关系。系统将保留当前归档位置和权限，并按补传内容重新建立索引。','补传缺失原件',{confirmButtonText:'确认补传并重新索引',cancelButtonText:'取消'});}catch{return;}
        const form=new FormData();form.append('file',file);form.append('confirmation',doc.id);
        const response=await this.apiFetch('/company-knowledge/documents/'+encodeURIComponent(doc.id)+'/original',{method:'POST',body:form});const result=await response.json();if(!response.ok)throw Error(result.detail||'补传失败');
        this.catalogueMutation++;this.cloudDocuments=[result,...this.cloudDocuments.filter(d=>d.id!==result.id)];this.newConversation();
        if(this.readerOpen&&this.selectedDoc?.id===doc.id&&this.readerSequence===sequence)await this.openDocument(result);
        await this.loadDocuments();ElementPlus.ElMessage.success('原件已补齐，正在重新建立索引。');
      }catch(error){ElementPlus.ElMessage.error(error.message);}finally{this.restoringOriginal=false;}
    },
    async morePreview() {
      if (this.readerLoading || !this.selectedDoc?.id) return;
      this.readerLoading = true; const id = this.selectedDoc.id, sequence = this.readerSequence;
      const current = () => this.selectedDoc?.id === id && this.readerOpen && this.readerSequence === sequence;
      try {
        const response = await this.apiFetch('/company-knowledge/documents/' + encodeURIComponent(id) + '/preview?page=' + (this.previewPage + 1));
        const result = await response.json(); if (!response.ok) throw new Error(result.detail || '片段加载失败。');
        if (current()) { this.selectedDoc.references.push(...(result.references||[]));this.readerTotal=Math.max(Number(result.total)||0,this.selectedDoc.references.length);this.readerHasMore=Boolean(result.has_more)||this.readerTotal>this.selectedDoc.references.length;this.previewPage++;if(!result.references?.length)this.readerHasMore=false; }
      } catch (error) { if (current()) this.readerExcerptError = error.message; } finally { if (current()) this.readerLoading = false; }
    },
    downloadPhase(doc) {
      if(this.plainOriginal(doc))return ({preparing:'准备下载…',ready:'接收文件中…',receiving:'接收文件中…',handoff:'交给浏览器下载…'})[this.downloadProgress[doc.id]?.stage]||'正在下载…';
      const state = this.downloadProgress[doc.id];
      if (!state) return '转换并加水印中…';
      return ({preparing:'准备安全副本…',converting:'处理兼容格式中…',media:'处理音视频标记中…',
        stamping:state.total_pages ? '水印 ' + state.page + '/' + state.total_pages + (['PDF','PPT','PPTX'].includes(doc.format) ? ' 页' : ' 项') : '添加水印中…',
        packaging:'整理下载文件…',ready:'接收文件中…',receiving:'接收文件中…',handoff:'交给浏览器下载…',failed:'处理失败'})[state.stage] || '生成水印副本中…';
    },
    async downloadOriginal(doc) {
      try { await this.withFeedback('download:' + doc.id, this.plainOriginal(doc)?'正在下载原文件':'正在生成带水印下载副本', async phase => {
        const requestId = typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(16) + Math.random().toString(16).slice(2);
        const path = '/company-knowledge/documents/' + encodeURIComponent(doc.id);
        const state = {stage:'preparing',page:0,total_pages:0,elapsed:0}; this.downloadProgress[doc.id] = state;
        const started = Date.now(); let polling = false, finished = false;
        const report = () => { if (!finished) phase(this.downloadPhase(doc)); };
        const clock = setInterval(async () => {
          if (this.requestsActive === false || finished) { clearInterval(clock); return; }
          this.downloadProgress[doc.id].elapsed = Math.floor((Date.now() - started) / 1000);
          if (polling) return;
          polling = true;
          try { const response = await this.apiFetch(path + '/export-status?request_id=' + requestId); const progress = await response.json(); if (!finished && response.ok && !['receiving','handoff'].includes(this.downloadProgress[doc.id]?.stage)) { Object.assign(this.downloadProgress[doc.id], progress); report(); } }
          catch {} finally { polling = false; }
        }, 1000);
        try {
          report();
          const response = await this.apiFetch(path + '/download?request_id=' + requestId);
          if (!response.ok) { const result = await response.json();if(response.headers?.get('X-Preview-Error')==='original_missing'&&this.selectedDoc?.id===doc.id){this.readerOriginalCode='original_missing';this.selectedDoc.has_original=false;}throw new Error(result.detail || '下载失败。'); }
          this.downloadProgress[doc.id].stage = 'receiving'; report();
          const blob = await response.blob();
          this.downloadProgress[doc.id].stage = 'handoff'; report();
          const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = decodeURIComponent(response.headers?.get('X-Download-Filename') || encodeURIComponent(this.displayDocumentTitle(doc))); a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
          ElementPlus.ElMessage.success(this.plainOriginal(doc)?'原文件已交给浏览器下载，请查看下载列表':'带水印副本已交给浏览器下载，请查看下载列表');
        } finally { finished = true; clearInterval(clock); delete this.downloadProgress[doc.id]; }
      }, {readOnly:true}); } catch (error) { ElementPlus.ElMessage.error(error.message); }
    },
    changeScope(ids) { if (this.busy) return; if (ids.length > 1000) { ElementPlus.ElMessage.warning('一次最多选择 1000 份资料。'); return; } const rows = ids.map(id => this.documents.find(doc => doc.id === id)).filter(Boolean); const experience = rows.length ? this.caseCategories.includes(rows[0].category) : this.currentCollection === 'experience'; if (rows.some(doc => this.caseCategories.includes(doc.category) !== experience)) { ElementPlus.ElMessage.warning('资料库与经验沉淀请分别提问，不能跨库选择资料。'); return; } this.selectedIds = [...new Set(ids)]; this.chatScope = experience ? 'experience' : 'accessible'; this.scopeFilesExpanded=false; this.newConversation(); },
    useAllChatSources() { if(this.busy)return;this.departmentFilter='';this.changeScope([]); },
    clearSelection() { if(this.busy||this.selectionBusy)return;this.selectedProjectIds=[];this.selectedFolderIds=[];this.changeScope([]); },
    toggleDirectorySelection(kind, id) { if(this.busy||this.selectionBusy)return; const key=kind==='project'?'selectedProjectIds':'selectedFolderIds';this[key]=this[key].includes(id)?this[key].filter(value=>value!==id):[...this[key],id];this.newConversation(); },
    captureBrowseLocation() {
      if(!['library','cases'].includes(this.mode))return null;
      return {view:{...this.libraryView},selectedIds:[...this.selectedIds],projectIds:[...this.selectedProjectIds],folderIds:[...this.selectedFolderIds],
        label:[this.mode==='cases'?'经验沉淀':'总资料库',this.mode==='cases'?'':this.departmentName,this.activeProject?.name,...this.directoryBreadcrumbs.map(f=>f.name)].filter(Boolean).join(' / '),
        scrollTop:this.$refs?.documentTable?.scrollTop||0,readerId:this.readerOpen?this.selectedDoc?.id||'':''};
    },
    saveReturnLocation() { try { if(this.service.username)sessionStorage.setItem('companyKnowledgeReturn:'+this.service.username,JSON.stringify(this.returnLocation)); } catch {} },
    async returnToBrowse() {
      const origin=this.returnLocation;if(!origin||this.restoringView)return;
      this.restoringView=true;this.readerOpen=false;this.dismissProjectPreview?.();
      try {
      // Initial lists may still be empty after a refresh; they do not prove deletion.
      await (this.initialWorkspaceLoad || this.initialCatalogueLoad);
      if(this.requestsActive===false||this.returnLocation!==origin)return;
      if(this.projectError || this.serviceError && !this.cloudDocuments.length){ElementPlus.ElMessage.warning('资料位置尚未加载完成，请刷新资料后重试。');return;}
      const keys=['fixedDepartmentContext','departmentFilter','mode','projectDisplay','activeProjectId','activeFolderId','libraryLayout','tagFilter','dateFrom','dateTo','dateField','libraryPage','libraryPageSize','sortOrder','category','query','projectFilter','industryFilter','statusFilter','reviewFilter','favoritesOnly','mineOnly'];
      for(const key of keys)if(Object.prototype.hasOwnProperty.call(origin.view,key))this[key]=origin.view[key];
      this.searchMode='metadata';this.libraryIntent='';this.libraryLayout='list';
      const project=this.projectDirectories.find(p=>p.id===this.activeProjectId);
      if(this.activeProjectId&&!project){this.activeProjectId='';this.activeFolderId='';this.projectDisplay='projects';}
      if(this.activeFolderId&&!this.projectFolders.some(f=>f.id===this.activeFolderId&&f.project_id===this.activeProjectId))this.activeFolderId='';
      this.selectedProjectIds=origin.projectIds.filter(id=>this.projectDirectories.some(p=>p.id===id));
      this.selectedFolderIds=origin.folderIds.filter(id=>this.projectFolders.some(f=>f.id===id));
      if(!this.busy)this.selectedIds=origin.selectedIds.filter(id=>this.documents.some(d=>d.id===id&&d.can_read));
      await this.$nextTick();this.libraryPage=Math.min(this.libraryPage,this.libraryPageCount);await this.$nextTick();
      if(this.$refs?.documentTable)this.$refs.documentTable.scrollTop=origin.scrollTop;
      const doc=origin.readerId&&this.documents.find(d=>d.id===origin.readerId&&d.can_read);if(doc)await this.openDocument(doc);
      } finally { this.restoringView=false; }
    },
    toggleSelection(doc) { if (this.selectionBusy || !doc.can_read || doc.state !== 'ready') return; const ids = this.selectedDocuments.filter(row => this.caseCategories.includes(row.category) === this.caseCategories.includes(doc.category)).map(row => row.id); this.changeScope(ids.includes(doc.id) ? ids.filter(id => id !== doc.id) : [...ids, doc.id]); },
    askWhileReading() { if (!this.selectedDoc?.id || this.busy) return; const question = this.draft; if (this.selectedIds.length !== 1 || this.selectedIds[0] !== this.selectedDoc.id) this.changeScope([this.selectedDoc.id]); this.sendQuestion(question); },
    askSelection(origin=null) { if(this.mode!=='chat'){this.returnLocation=origin?.view?origin:this.captureBrowseLocation();this.saveReturnLocation();} this.mode = 'chat'; this.readerOpen = false; this.$nextTick(() => this.$refs.composer?.focus()); },
    chooseFiles(event) { if(this.uploadBusy)return; this.stagedFiles = Array.from(event.target.files || []); this.uploadResults = []; this.uploadError = ''; },
    plainOriginal(doc) { return !!doc?.media_kind || ['PNG','JPG','JPEG','WEBP','GIF','BMP'].includes(doc?.format); },
    uploadSize(bytes) { return ((Number(bytes)||0)/1024/1024).toFixed(1)+' MB'; },
    uploadProgressText(row) {
      if(row.saving)return '文件已传输，服务器正在保存，请勿重复上传。本次已用时 '+row.elapsed+' 秒。';
      const speed=row.speed>=1024*1024?this.uploadSize(row.speed)+'/s':Math.max(1,Math.round(row.speed/1024))+' KB/s';
      if(row.phase==='transferring')return this.uploadSize(row.sent)+' / '+this.uploadSize(row.total)+(row.speed>0?' · '+speed:' · 等待网络传输')+' · '+row.elapsed+' 秒';
      return row.detail||'';
    },
    cancelUpload() {
      this.uploadStopped=true;
      if(this.uploadCurrent&&!this.uploadCurrent.saving)this.uploadXHR?.abort();
    },
    minimizeUpload() {
      this.uploadOpen=false;
      const dest=this.uploadBatchDestination;if(!dest)return;
      this.showProjectRoot();this.category='全部资料';this.mode=this.caseCategories.includes(dest.category)?'cases':'library';
      this.departmentFilter=this.mode==='cases'?'':dest.department||'';
      const project=this.projectDirectories.find(item=>item.id===dest.project_id);
      if(project)this.openDirectory(project,dest.folder_id);
      else if(dest.project_id)this.showAllFiles();
    },
    mediaPlaybackStatus(event) {
      if(!this.selectedDoc?.media_kind || event.target?.getAttribute('src')!==this.readerUrl)return;
      if(['canplay','playing','ended'].includes(event.type) || ['loadeddata','seeked'].includes(event.type)&&event.target.readyState>=3)this.readerMediaMessage='';
      else if(['loadstart','waiting','seeking'].includes(event.type) || event.type==='stalled'&&event.target.readyState<3)this.readerMediaMessage=event.type==='loadstart'?'正在加载音视频…':'正在缓冲…';
    },
    transferUpload(url, form, row) {
      const token=localStorage.getItem('accessToken'),started=Date.now();
      return new Promise((resolve,reject)=>{
        const xhr=new XMLHttpRequest();this.uploadXHR=xhr;this.uploadCurrent=row;
        Object.assign(row,{phase:'transferring',sent:0,total:row.file.size,percent:0,speed:0,elapsed:0,saving:false});
        let lastTime=started,lastBytes=0;
        const clock=setInterval(()=>{row.elapsed=Math.floor((Date.now()-started)/1000);if(Date.now()-lastTime>10000)row.speed=0;},1000);
        const finish=()=>{clearInterval(clock);if(this.uploadXHR===xhr){this.uploadXHR=null;this.uploadCurrent=null;}};
        xhr.open('POST',url);xhr.setRequestHeader('Authorization','Bearer '+(token||''));
        xhr.upload.onprogress=event=>{
          const now=Date.now();row.sent=event.loaded;row.total=event.lengthComputable?event.total:row.file.size;
          row.percent=event.lengthComputable?Math.min(100,Math.floor(event.loaded/event.total*100)):null;
          row.speed=(event.loaded-lastBytes)/Math.max(.001,(now-lastTime)/1000);lastTime=now;lastBytes=event.loaded;
        };
        xhr.upload.onload=()=>{row.saving=true;row.phase='saving';row.state='服务器保存中';row.percent=100;};
        xhr.onload=()=>{
          finish();
          if(token!==localStorage.getItem('accessToken')||this.requestsActive===false){this.uploadStopped=true;reject(Error('登录或页面已变化，请在资料列表核对上传结果。'));return;}
          let result;try{result=JSON.parse(xhr.responseText);}catch{reject(Error('服务器返回异常，保存结果待核对，请先刷新资料列表。'));return;}
          resolve({ok:xhr.status>=200&&xhr.status<300,status:xhr.status,json:async()=>result});
        };
        xhr.onerror=()=>{finish();reject(Error('网络连接中断，保存结果待核对，请先刷新资料列表再重试。'));};
        xhr.onabort=()=>{finish();reject(Error('已停止传输；如文件已到达服务器，请在资料列表核对是否已保存。'));};
        try{xhr.send(form);}catch(error){finish();reject(error);}
      });
    },
    async uploadFiles() {
      if(this.uploadDescriptionRequired&&!this.uploadForm.description.trim()){this.uploadError='根目录音视频需要填写文字说明，问答仅检索此说明，不自动转写。';return;}
      if(!this.uploadBusy)this.prepareCaptureNote?.();
      if (this.uploadBusy || !this.stagedFiles.length) return;
      const formSnapshot={...this.uploadForm},contextSnapshot=this.reuploadContext?{...this.reuploadContext}:null,targetProjectSnapshot=this.uploadTargetProjectId,targetFolderSnapshot=this.uploadTargetFolderId;
      if(contextSnapshot && this.stagedFiles.length!==1){this.uploadError='重新上传一次只选择一份文件。';return;}
      if(!this.quickCapture&&!contextSnapshot&&!targetProjectSnapshot&&this.currentCollection!=='experience'&&Object.prototype.hasOwnProperty.call(formSnapshot,'department')&&!formSnapshot.department){this.uploadError='请选择所属部门／栏目。';return;}
      const tags = this.parseTags(formSnapshot.tagsText);
      if (tags.length > 20 || tags.some(tag => tag.length > 40)) { this.uploadError = '最多添加 20 个标签，每个不超过 40 字，请修改后重试。'; return; }
      if (!this.quickCapture && !targetProjectSnapshot && this.stagedFiles.some(file => /\.(mp3|wav|m4a|ogg|flac|mp4|webm)$/i.test(file.name)) && !formSnapshot.description.trim()) {
        this.uploadError = '请先填写音视频的文字说明，原件无需转写即可归档。'; return;
      }
      if (this.quickCapture && !this.captureTitle.trim()) { this.uploadError='请为这次经验起一个名字。'; return; }
      let captureProjectId='',captureDescription='';
      this.uploadBusy = true; this.uploadStopped=false; this.uploadError = ''; this.uploadResults = this.uploadResults.filter(row => row.id);
      this.uploadLeaveGuard=event=>{if(this.uploadBusy){event.preventDefault();event.returnValue='';}};
      if(typeof window!=='undefined')window.addEventListener('beforeunload',this.uploadLeaveGuard);
      const failed = [];
      this.uploadBatchDestination={project_id:contextSnapshot?.project_id??targetProjectSnapshot,folder_id:contextSnapshot?.folder_id??targetFolderSnapshot,category:formSnapshot.category,department:formSnapshot.department||''};
      if(this.quickCapture) { try { captureProjectId=await this.captureProject(); captureDescription=[this.captureTitle.trim(),this.captureScene.trim()&&'适用场景：'+this.captureScene.trim(),this.captureMethod.trim()&&'可复用做法：'+this.captureMethod.trim(),formSnapshot.description.trim()].filter(Boolean).join('\n\n'); } catch(error){this.uploadError=error.message;this.uploadBusy=false;if(typeof window!=='undefined')window.removeEventListener('beforeunload',this.uploadLeaveGuard);return;} }
      if(captureProjectId)this.uploadBatchDestination={...this.uploadBatchDestination,project_id:captureProjectId,folder_id:''};
      const queued=this.stagedFiles.map(file=>({file,name:contextSnapshot?.title||file.name,state:'等待上传',phase:'waiting',destination:{...this.uploadBatchDestination},client_id:Date.now().toString(36)+Math.random().toString(36).slice(2)}));
      this.uploadResults.push(...queued);
      for (const row of queued) {
        const file=row.file,shown=this.uploadResults.find(item=>item.client_id===row.client_id);
        if(this.uploadStopped){shown.phase='stopped';shown.state='已停止，尚未上传';failed.push(file);continue;}
        shown.state='上传中';
        try {
          const media = /\.(mp3|wav|m4a|ogg|flac|mp4|webm)$/i.test(file.name);
          if (file.size > (media ? 128 : 32) * 1024 * 1024) throw new Error(media ? '音视频超过 128 MB 限制' : '超过 32 MB 限制');
          if (media && !captureProjectId && !targetProjectSnapshot && !formSnapshot.description.trim()) throw new Error('请填写音视频的文字说明');
          if(contextSnapshot&&file.name.split('.').pop().toLowerCase()!==contextSnapshot.title.split('.').pop().toLowerCase())throw new Error('请选择与原资料相同格式的文件；其他格式请另行上传。');
          const form = new FormData(); if(contextSnapshot)form.append('file',file,contextSnapshot.title);else form.append('file', file);
          for (const key of ['project', 'industry', 'category', 'review', 'confidentiality', 'visibility']) form.append(key, formSnapshot[key]);
          form.append('department',formSnapshot.department||'');
          form.append('tags', JSON.stringify(this.parseTags(formSnapshot.tagsText)));
          form.append('description', this.quickCapture ? captureDescription : formSnapshot.description);
          const targetProject=contextSnapshot?.project_id??targetProjectSnapshot,targetFolder=contextSnapshot?.folder_id??targetFolderSnapshot;
          if (captureProjectId || targetProject) { form.append('project_id', captureProjectId || targetProject); form.append('folder_id', captureProjectId ? '' : targetFolder); } else form.append('root', 'true');
          form.append('readers', JSON.stringify(formSnapshot.readersText.split(/[,，\n]/).map(name => name.trim()).filter(Boolean)));
          if(contextSnapshot?.restore_original)form.append('confirmation',contextSnapshot.id);
          else {const fingerprint=JSON.stringify([...form.entries()].filter(([key])=>key!=='file'));let requests=this.uploadRequestIds.get(file);if(!requests){requests=new Map();this.uploadRequestIds.set(file,requests);}if(!requests.has(fingerprint))requests.set(fingerprint,this.fileRequestId());form.append('request_id',requests.get(fingerprint));}
          const response = await this.transferUpload(contextSnapshot?.restore_original?'/company-knowledge/documents/'+encodeURIComponent(contextSnapshot.id)+'/original':'/company-knowledge/uploads', form, shown);
          const result = await response.json(); if (!response.ok) throw new Error(contextSnapshot&&response.status===409&&String(result.detail).includes('相同内容')?'文件内容未变化，请关闭此窗口并对原记录点击“重试处理”。':result.detail || '上传失败');
          this.cloudDocuments=[result,...this.cloudDocuments.filter(doc=>doc.id!==result.id)];this.catalogueMutation=(this.catalogueMutation||0)+1;
          shown.id = result.id; shown.name=this.displayDocumentTitle(result); shown.notice=result.upload_notice||''; shown.phase = result.state; shown.state = result.label || '等待处理'; shown.detail = '原件已保存，处理状态会自动更新。'; this.uploadRequestIds.delete(file);
        } catch (error) { shown.state = error.message;shown.phase='upload_failed'; failed.push(file); }
      }
      this.stagedFiles = failed; this.uploadBusy = false; this.uploadCurrent=null;
      if(typeof window!=='undefined')window.removeEventListener('beforeunload',this.uploadLeaveGuard);
      if(this.requestsActive!==false)await Promise.all([this.loadDocuments(), this.loadMyProjects()]);
    },
    retryTrackingKey() { return 'companyKnowledgeRetryIds:'+(this.service.account_id??this.service.username); },
    restoreRetryTracking() { this.retryTrackingIds=[];this.retryReceiptsExpanded=false;try{const ids=JSON.parse(localStorage.getItem(this.retryTrackingKey())||'[]');if(Array.isArray(ids))this.retryTrackingIds=[...new Set(ids.filter(id=>typeof id==='string'&&id.length>0&&id.length<=64))].slice(0,3);this.retryReceiptsExpanded=localStorage.getItem(this.retryTrackingKey()+':expanded')==='true';}catch{} },
    setRetryReceiptsExpanded(expanded) { this.retryReceiptsExpanded=!!expanded;try{localStorage.setItem(this.retryTrackingKey()+':expanded',String(this.retryReceiptsExpanded));}catch{} },
    rememberRetry(id) { this.retryTrackingIds=[id,...this.retryTrackingIds.filter(value=>value!==id)].slice(0,3);try{localStorage.setItem(this.retryTrackingKey(),JSON.stringify(this.retryTrackingIds));}catch{} },
    async loadRecentRetryTracking() { if(!this.service.is_admin)return;try{const response=await this.apiFetch('/company-knowledge/audit-events?page=1&page_size=100');if(!response.ok)return;const result=await response.json();const visible=new Set(this.cloudDocuments.filter(doc=>doc.can_read).map(doc=>doc.id));const ids=(result.events||[]).filter(event=>event.action==='document.retry'&&event.actor_username===this.service.username&&visible.has(event.target_id)).map(event=>event.target_id);for(const id of [...new Set(ids)].slice(0,3).reverse())this.rememberRetry(id);}catch{} },
    retryResultLabel(doc) { return doc.state==='ready'?'重试成功，已可检索':doc.state==='failed'?'重试未成功，请查看失败详情':['queued','uploading','parsing','indexing'].includes(doc.state)?'已提交重试，正在处理':doc.label||'请查看资料状态'; },
    async retryDocument(doc) { try { await this.withFeedback('retry:' + doc.id, '正在重试知识库资料处理', async () => { const response = await this.apiFetch('/company-knowledge/documents/' + doc.id + '/retry', { method: 'POST' }); const result = await response.json(); if (!response.ok) throw new Error(result.detail || '重试失败');this.rememberRetry(doc.id);this.setRetryReceiptsExpanded(true);this.catalogueMutation++;this.cloudDocuments=this.cloudDocuments.map(row=>row.id===doc.id?{...row,state:'queued',label:'等待处理',status_message:'已提交重试，原归档位置不变'}:row);ElementPlus.ElMessage.success('重试已提交，完整路径和后续结果会保留在“最近重试的资料”。'); await this.loadDocuments(); }); } catch (error) { ElementPlus.ElMessage.error(error.message); } },
    editDocument(doc) { if(doc.note_id){this.editRichNote(doc.note_id);return;} this.editingDoc = doc; this.uploadForm = { department:this.itemDepartment(doc), title: doc.title, folder_id: doc.folder_id || '', project: doc.project || '', industry: doc.industry || '', category: doc.category, review: doc.review, confidentiality: doc.confidentiality === 'confidential' ? 'secret' : doc.confidentiality || 'internal', tagsText: (doc.tags || []).join('，'), description: doc.description || '', visibility: doc.visibility, readersText: (doc.readers || []).join(', ') }; this.metadataOpen = true; },
    async saveMetadata() {
      try { await this.withFeedback('save:' + this.editingDoc.id, '正在保存资料信息', async () => {
        const response = await this.apiFetch('/company-knowledge/documents/' + this.editingDoc.id, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...this.uploadForm, tags: this.parseTags(this.uploadForm.tagsText), readers: this.uploadForm.readersText.split(/[,，\n]/).map(name => name.trim()).filter(Boolean) }) });
        const result = await response.json(); if (!response.ok) throw new Error(result.detail || '保存失败');
        this.metadataOpen = false;this.catalogueMutation++; this.newConversation(); await Promise.all([this.loadDocuments(), this.loadMyProjects()]);
      }); } catch (error) { ElementPlus.ElMessage.error(error.message); }
    },
    startUpload() { if(this.uploadBusy){this.uploadOpen=true;return;} if (this.activeProject && !this.activeProject.can_manage) { ElementPlus.ElMessage.info('此项目为只读，仅创建者或管理员可上传文件。'); return; } this.reuploadContext=null;this.quickCapture=false; this.uploadTargetProjectId=this.activeProject?.can_manage?this.activeProjectId:'';this.uploadTargetFolderId=this.uploadTargetProjectId?this.activeFolderId:'';this.uploadForm={description:'',department:this.departmentFilter==='unassigned'?'':this.departmentFilter};this.setUploadTarget(false);this.stagedFiles = []; this.uploadResults = []; this.uploadError = ''; this.uploadOpen = true; },
    startReupload(doc) { if(this.uploadBusy){this.uploadOpen=true;return;}
      if(!doc.can_manage||doc.note_id||doc.state!=='failed')return;
      const project=doc.knowledge_project_id&&this.projectDirectories.find(p=>p.id===doc.knowledge_project_id&&p.can_manage);
      if(doc.knowledge_project_id&&!project||doc.folder_id&&!this.projectFolders.some(f=>f.id===doc.folder_id&&f.project_id===doc.knowledge_project_id)){ElementPlus.ElMessage.warning('原归档位置已失效或没有管理权限，请刷新后联系项目管理员。');return;}
      this.quickCapture=false;this.reuploadContext={id:doc.id,title:doc.title,restore_original:!doc.has_original,project_id:doc.knowledge_project_id||'',folder_id:doc.folder_id||''};this.uploadTargetProjectId=doc.knowledge_project_id||'';this.uploadTargetFolderId=doc.folder_id||'';
      this.uploadForm={department:this.itemDepartment(doc),description:doc.description||''};this.setUploadTarget(false);if(!project)Object.assign(this.uploadForm,{project:doc.project||'',industry:doc.industry||'',category:doc.category,review:doc.review||'待复核',confidentiality:doc.confidentiality||'internal',visibility:doc.visibility||'members',readersText:(doc.readers||[]).join(', '),tagsText:(doc.tags||[]).join('，')});
      this.stagedFiles=[];this.uploadResults=[];this.uploadError='';this.uploadOpen=true;
    },
    showFailureDetails(doc) { const reason=doc.status_message||'服务未返回具体原因，请由管理者检查原件或重试处理。';const instructions=doc.can_manage?(doc.note_id?'可以重试处理、编辑并重试发布，或删除笔记。':doc.has_original?'原件仍已保存。可以先重试处理；原件有误时重新上传修正文件；不再需要时删除。':'原件缺失，请补传原件后重新建立索引，或删除记录。'):'当前账号只有阅读权限，请联系归属人 '+(doc.owner||'或管理员')+' 处理；申请阅读权限不会获得删除或重新上传权限。';return ElementPlus.ElMessageBox.alert('《'+doc.title+'》\n失败原因：'+reason+'\n\n'+instructions+(doc.format==='PDF'?'\n如果原件需要打开密码，请重新上传已解密的 PDF，重复原件不能解决加密问题。':''),'文件处理失败',{confirmButtonText:'知道了',customClass:'ckb-failure-dialog'}).catch(()=>{}); },
    discardUploadResult(item) { if(this.uploadBusy||item.id)return;this.uploadResults=this.uploadResults.filter(row=>row.client_id!==item.client_id);this.stagedFiles=this.stagedFiles.filter(file=>file!==item.file);if(!this.stagedFiles.length)this.uploadError=''; },
    setUploadTarget(resetFolder = true) { if(resetFolder)this.uploadTargetFolderId='';const p=this.uploadTargetProject;Object.assign(this.uploadForm,{department:p?p.department||'':this.uploadForm.department||'',project:p?.name||'',industry:p?.industry||'',category:p?.category||(this.currentCollection==='experience'?'项目经验':'项目原件'),review:p?.review||'待复核',confidentiality:p?.confidentiality||'internal',visibility:p?.visibility||'members',readersText:(p?.readers||[]).join(', '),tagsText:(p?.tags||[]).join('，')}); },
    canMoveDocument(doc) { return doc.can_manage && !doc.note_id && !doc.research_project_id; },
    async startMove(doc) { this.moveDoc=doc;this.moveProjectId=doc.knowledge_project_id||'';this.moveFolderId=doc.folder_id||'';this.moveError='';this.moveOpen=true;await this.loadProjectDirectories(); },
    async moveDocument() {
      if(this.moveBusy||!this.moveDoc)return;this.moveBusy=true;this.moveError='';
      const path='/company-knowledge/documents/'+encodeURIComponent(this.moveDoc.id),target={project_id:this.moveProjectId,folder_id:this.moveFolderId};
      try {
        const response=await this.apiFetch(path+'/move-preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(target)});const preview=await response.json();if(!response.ok)throw Error(preview.detail||'无法读取移动范围');
        if(!preview.completed && preview.no_change){this.moveError='请选择不同的归档位置。';return;}
        const message='将《'+preview.title+'》的 '+preview.version_count+' 个版本从“'+preview.source+'”移到“'+preview.destination+'”。\n所属部门：'+preview.before_department+' → '+preview.after_department+'\n当前权限：'+preview.before_access+'\n移动后权限：'+preview.after_access+'\n'+preview.permission_note+(preview.reindex_required?'\n音视频说明会重新建立索引。':'');
        try { await ElementPlus.ElMessageBox.confirm(message,'确认移动与权限变化',{confirmButtonText:'确认移动',cancelButtonText:'取消',type:preview.access_changes?'warning':'info',closeOnClickModal:false,customClass:'ckb-move-confirm'}); } catch { return; }
        const moved=await this.apiFetch(path+'/move',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...target,confirmation:preview.confirmation})});const result=await moved.json();if(!moved.ok)throw Error(result.detail||'移动失败');
        this.catalogueMutation++;this.selectedIds=[];this.newConversation();this.metadataOpen=false;this.readerOpen=false;this.moveOpen=false;
        await Promise.all([this.loadDocuments(),this.loadMyProjects()]);ElementPlus.ElMessage.success('文件及 '+result.moved_version_count+' 个版本已移动。');
      } catch(error) { this.moveError=error.message; } finally { this.moveBusy=false; }
    },
    syncConfidentiality() { if (this.uploadForm.confidentiality !== 'internal') this.uploadForm.visibility = 'restricted'; },
    requestStatusLabel(status) { return ({ pending: '审批中', approved: '已批准', rejected: '已拒绝' })[status] || '未申请'; },
    async requestAccess(doc) {
      if (!doc.can_request && doc.request_status === 'pending') { ElementPlus.ElMessage.info('该资料的权限申请正在审批中。'); return; }
      try {
        const prompt = await ElementPlus.ElMessageBox.prompt('请说明需要阅读《' + doc.title + '》的原因，管理员将根据项目和保密等级审批。', '申请访问权限', { customClass:'ckb-input-prompt', confirmButtonText: '提交申请', cancelButtonText: '取消', inputPlaceholder: '例如：新员工培训，需要学习项目方法', inputValidator: value => Boolean(value && value.trim()) || '请填写申请原因' });
        await this.withFeedback('access:' + doc.id, '正在提交访问权限申请', async () => {
        const response = await this.apiFetch('/company-knowledge/documents/' + encodeURIComponent(doc.id) + '/access-requests', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason: prompt.value.trim() }) });
        const result = await response.json(); if (!response.ok) throw new Error(result.detail || '申请提交失败。');
        ElementPlus.ElMessage.success('申请已提交，所有管理员可在权限审批中查看。'); await Promise.all([this.loadDocuments(), this.loadAccessRequests()]);
        });
      } catch (error) { if (error !== 'cancel' && error !== 'close') ElementPlus.ElMessage.error(error.message || '申请提交失败。'); }
    },
    async decideAccess(request, decision) {
      try {
        let note = '';
        if (decision === 'rejected') { const prompt = await ElementPlus.ElMessageBox.prompt('请填写拒绝原因。', '拒绝访问申请', { customClass:'ckb-input-prompt', confirmButtonText: '确认拒绝', cancelButtonText: '取消', inputValidator: value => Boolean(value && value.trim()) || '请填写拒绝原因' }); note = prompt.value.trim(); }
        await this.withFeedback('decision:' + request.id, '正在保存权限审批结果', async () => {
        const response = await this.apiFetch('/company-knowledge/access-requests/' + request.id + '/decision', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ decision, note }) });
        const result = await response.json(); if (!response.ok) throw new Error(result.detail || '审批失败。');
        ElementPlus.ElMessage.success(decision === 'approved' ? '已批准访问。' : '已拒绝申请。'); await Promise.all([this.loadAccessRequests(), this.loadDocuments()]);
        });
      } catch (error) { if (error !== 'cancel' && error !== 'close') ElementPlus.ElMessage.error(error.message || '审批失败。'); }
    },
    async deleteDocument(doc) {
      if(!doc || this.operationPending('delete:'+doc.id))return;
      if(doc.note_id){await this.deleteRichNote(doc.note_id);return;}
      this.documentDeleteIds.push(doc.id);
      const username=this.service.username;
      try {
        try { await ElementPlus.ElMessageBox.confirm('将《' + doc.title + '》移入回收站？10 天内可恢复；到期后仅清理不再被其他文件引用的原件。', '删除资料', { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }); } catch { return; }
        await this.withFeedback('delete:' + doc.id, '正在删除知识库资料', async () => {
          let response;
          try { response=await this.apiFetch('/company-knowledge/documents/' + doc.id, { method: 'DELETE' }); }
          catch { throw Error('删除结果尚未确认，请重试核对；重复删除不会重复生成回收站记录。'); }
          let result;
          try { result=await response.json(); }
          catch { throw Error('删除结果尚未确认，请刷新资料后重试。'); }
          if(!response.ok)throw Error(result.detail || '删除失败，文件已保留。');
          if(result.deleted!==true)throw Error('删除结果尚未确认，请刷新资料后重试。');
          if(username!==this.service.username || this.requestsActive===false)return;
          this.catalogueMutation++;
          this.cloudDocuments=this.cloudDocuments.filter(row=>row.id!==doc.id);
          this.uploadResults=this.uploadResults.filter(item=>item.id!==doc.id);
          this.selectedIds=this.selectedIds.filter(id=>id!==doc.id);
          this.versionSequence++;this.versionRows=this.versionRows.filter(row=>row.id!==doc.id);
          if(this.selectedDoc?.id===doc.id)this.readerOpen=false;
          if(this.detailDrawerDoc?.id===doc.id)this.detailDrawerDoc=null;
          if(this.editingDoc?.id===doc.id)this.metadataOpen=false;
          if(this.fileClipboard?.id===doc.id)this.clearFileClipboard();
          this.invalidateContentSearch?.();this.newConversation();
          ElementPlus.ElMessage.success('已移入回收站，10 天内可恢复。');
          void Promise.allSettled([this.loadDocuments(),this.loadMyProjects()]);
        });
      } catch (error) { ElementPlus.ElMessage.error(error.message || '删除失败，请重试。'); }
      finally { this.documentDeleteIds=this.documentDeleteIds.filter(id=>id!==doc.id); }
    },
    referenceGroups(references) {
      const groups = new Map();
      for (const reference of references || []) {
        // Same names may belong to different files; only a stable file ID can merge them.
        const key = reference.document_id || reference.url || 'fragment:' + reference.id;
        if (!groups.has(key)) groups.set(key, { key, document_id: reference.document_id, title: reference.title, references: [] });
        groups.get(key).references.push(reference);
      }
      return [...groups.values()];
    },
    async openCitation(group) { const doc = this.documents.find(doc => doc.cloud_id === group.document_id); if (doc) { await this.openDocument(doc); if(this.readerOpen&&this.selectedDoc?.id===doc.id)this.showReference(group.references[0]||{},this.searchMode==='content'?this.query.trim():''); } else { this.releaseReader(); this.selectedDoc = { title: group.title, references: group.references }; this.readerOpen = true; } },
    referenceIds(group) { return group.references.map(reference => reference.id).join('、'); },
    renderAnswer(message) {
      const text = message.text || '', references = message.references || [];
      const signature = JSON.stringify(references.map(ref => [ref.id, ref.document_id, ref.title]));
      const cached = knowledgeAnswerMarkup.get(message);
      if (cached?.text === text && cached.signature === signature) return cached.html;
      let html = typeof window !== 'undefined' && window.SafeMarkdown
        ? window.SafeMarkdown.render(text)
        : text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\n/g, '<br>');
      if (typeof document !== 'undefined') {
        const template = document.createElement('template'); template.innerHTML = html;
        // The answer is text and citations; document-supplied images must not make network requests.
        template.content.querySelectorAll('img').forEach(img => img.replaceWith(document.createTextNode(img.alt || '')));
        const known = new Map(references.map(ref => [String(ref.id), ref]));
        const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT), nodes = [];
        while (walker.nextNode()) nodes.push(walker.currentNode);
        for (const node of nodes) {
          if (node.parentElement?.closest('a, pre, code')) continue;
          const matches = [...node.textContent.matchAll(/\[id_([^\]\s]+)\]/g)];
          if (!matches.length) continue;
          const fragment = document.createDocumentFragment(); let offset = 0;
          for (const match of matches) {
            fragment.append(document.createTextNode(node.textContent.slice(offset, match.index)));
            const ref = known.get(match[1]);
            if (ref) {
              const button = document.createElement('button'); button.type = 'button';
              button.className = 'ckb-inline-citation'; button.dataset.citationId = match[1];
              button.textContent = match[1]; button.title = '查看来源 ' + match[1] + '：' + (ref.title || '资料片段');
              button.setAttribute('aria-label', button.title); fragment.append(button);
            } else fragment.append(document.createTextNode('[未核验引用 ' + match[1] + ']'));
            offset = match.index + match[0].length;
          }
          fragment.append(document.createTextNode(node.textContent.slice(offset))); node.replaceWith(fragment);
        }
        html = template.innerHTML;
      }
      knowledgeAnswerMarkup.set(message, { text, signature, html }); return html;
    },
    openAnswerCitation(event, message) {
      const button = event.target.closest('button[data-citation-id]');
      if (!button || !event.currentTarget.contains(button)) return;
      const reference = message.references.find(ref => String(ref.id) === button.dataset.citationId);
      if (reference) this.openCitation({ document_id: reference.document_id, title: reference.title, references: [reference] });
    },
    answerBlocks(text) {
      const lines = (text || '').split('\n'); const blocks = []; let prose = [];
      const clean = value => value.replace(/<br\s*\/?\s*>/gi, '\n').replace(/\*\*(.+?)\*\*/g, '$1');
      const cells = line => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(cell => clean(cell.trim()));
      const flush = () => { if (prose.length) { blocks.push({ type: 'text', text: clean(prose.join('\n')) }); prose = []; } };
      for (let index = 0; index < lines.length; index++) {
        if (lines[index].includes('|') && index + 1 < lines.length && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[index + 1])) {
          flush(); const headers = cells(lines[index]); const rows = []; index += 2;
          while (index < lines.length && lines[index].includes('|')) { rows.push(cells(lines[index])); index++; }
          index--; blocks.push({ type: 'table', headers, rows });
        } else prose.push(lines[index]);
      }
      flush(); return blocks;
    },
    updateProgress(answer, event) {
      const last = answer.progress[answer.progress.length - 1];
      if (last && last.stage === event.stage && (last.state === 'active' || event.finished)) {
        Object.assign(last, { label: event.label, detail: event.detail || '', state: event.finished ? 'done' : 'active' });
      } else {
        for (const step of answer.progress) if (step.state === 'active') step.state = 'done';
        answer.progress.push({ stage: event.stage, label: event.label, detail: event.detail || '', state: event.finished ? 'done' : 'active' });
      }
      this.answerStatus = event.label;
    },
    finishProgress(answer, failed = false) { for (const step of answer.progress) if (step.state === 'active') step.state = failed ? 'error' : 'done'; },
    askDocument() { if (!this.selectedDoc?.id || this.busy) return; this.changeScope([this.selectedDoc.id]); this.draft = '请根据《' + this.selectedDoc.title + '》回答：'; this.askSelection(); },
    originalUrl(value) { try { const url = new URL(value); return url.protocol === 'https:' && !url.username && !url.password ? url.href : ''; } catch { return ''; } },
    sizeLabel(bytes) { return bytes < 1048576 ? Math.max(1, Math.round(bytes / 1024)) + ' KB' : (bytes / 1048576).toFixed(1) + ' MB'; },
    newConversation() { this.chatGeneration++; this.controller?.abort(); this.messages = []; this.draft = ''; this.chatAtBottom = true; this.chatSessionId = ''; this.chatHasMore = false; this.chatHistoryBusy = false; this.chatScopeUnavailable = false; this.memoryStatus = ''; this.chatError = ''; },
    applyChatSnapshot(data, prepend = false) {
      if(data.session_id && Array.isArray(data.document_ids)){const departments=[...new Set(data.document_ids.map(id=>this.documents.find(doc=>doc.id===id)).filter(Boolean).map(doc=>this.itemDepartment(doc)))];this.departmentFilter=departments.length===1?departments[0]||'unassigned':'';}else if(data.session_id)this.departmentFilter='';
      this.chatSessionId = data.session_id || ''; this.chatSessions = data.sessions || []; this.chatSessionsLoaded = true; this.chatSessionsError = '';
      this.chatHasMore = !!data.has_more; this.chatScopeUnavailable = !!data.scope_unavailable;
      this.memoryStatus = data.memory_status || ''; this.chatScope = data.scope || 'accessible';
      this.selectedIds = data.document_ids || [];
      const rows = (data.messages || []).map(row => ({ ...row, scope: this.scopeLabel, progress: row.progress || [], references: row.references || [] }));
      this.messages = prepend ? [...rows, ...this.messages.filter(row => !rows.some(previous => previous.id === row.id))] : rows;
      if (data.busy) this.memoryStatus = '该会话仍在生成回答，请稍后点击刷新对话。';
    },
    async loadChatHistory(sessionId = '', more = false) {
      if (this.busy || this.chatHistoryBusy) return;
      this.chatHistoryBusy = true; this.chatError = '';
      const generation = ++this.chatGeneration;
      try {
        let url = '/company-knowledge/conversations' + (sessionId ? '/' + encodeURIComponent(sessionId) : '?collection=' + this.chatCollection);
        if (more && this.messages[0]?.id) url += '?before_id=' + this.messages[0].id;
        const response = await this.apiFetch(url); const data = await response.json();
        if (!response.ok) throw new Error(data.detail || '研究历史加载失败。');
        if (this.chatDisposed || generation !== this.chatGeneration) return;
        this.applyChatSnapshot(data, more); if (!more) this.scrollChat();
      } catch (error) { if (generation === this.chatGeneration && !this.chatDisposed) this.chatError = error.message; }
      finally { if (generation === this.chatGeneration) { this.chatHistoryBusy = false; this.chatSessionsLoaded = true; } }
    },
    async createChatSession() {
      const response = await this.apiFetch('/company-knowledge/conversations', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({scope:this.chatScope, document_ids:this.selectedIds})});
      const data = await response.json(); if (!response.ok) throw new Error(data.detail || '无法创建研究对话。');
      return data;
    },
    async startConversation() {
      if (this.busy || this.chatHistoryBusy) return;
      this.newConversation(); const generation = this.chatGeneration; this.chatHistoryBusy = true;
      try { const data = await this.createChatSession(); if (!this.chatDisposed && generation === this.chatGeneration) this.applyChatSnapshot(data); }
      catch (error) { if (generation === this.chatGeneration) this.chatError = error.message; }
      finally { if (generation === this.chatGeneration) this.chatHistoryBusy = false; }
    },
    async renameConversation(session) {
      const sessionId = session?.id || this.chatSessionId;
      if (!sessionId || this.busy || this.chatHistoryBusy) return;
      const currentTitle = session?.title || this.chatSessions.find(item => item.id === sessionId)?.title || '';
      let nextTitle = '';
      try {
        const res = await ElementPlus.ElMessageBox.prompt('请输入新的对话标题（最多 120 字）', '重命名对话', {
          inputValue: currentTitle, confirmButtonText: '保存', cancelButtonText: '取消',
          inputValidator: val => (val && val.trim().length > 0 && val.trim().length <= 120) || '标题不能为空且不超过 120 字',
        });
        nextTitle = res.value.trim();
      } catch { return; }
      if (!nextTitle || nextTitle === currentTitle) return;
      this.chatHistoryBusy = true;
      try {
        const response = await this.apiFetch('/company-knowledge/conversations/' + encodeURIComponent(sessionId), {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: nextTitle }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || '重命名失败。');
        this.chatSessions = data.sessions || this.chatSessions.map(item => item.id === sessionId ? { ...item, title: nextTitle } : item);
        ElementPlus.ElMessage.success('对话标题已更新。');
      } catch (error) { ElementPlus.ElMessage.error(error.message); }
      finally { this.chatHistoryBusy = false; }
    },
    handleSessionCommand(cmd, session) {
      if (cmd === 'rename') this.renameConversation(session);
      else if (cmd === 'delete') this.deleteConversation(session);
    },
    formatAnswerAsTable(message) {
      const idx = this.messages.indexOf(message);
      let prevUser = '';
      for (let i = idx - 1; i >= 0; i--) {
        if (this.messages[i].role === 'user' && this.messages[i].text?.trim()) { prevUser = this.messages[i].text.trim(); break; }
      }
      const prompt = prevUser
        ? `请根据当前资料，将上一问「${prevUser.slice(0, 300)}」的答案整理为表格，每行注明来源引用，缺失项明确标注，保留单位和期间。`
        : '请根据当前资料把刚才问题的答案整理为表格，每行注明来源引用，缺失项明确标注，保留单位和期间。';
      this.sendQuestion(prompt);
    },
    autoGrowComposer() {
      const el = this.$refs.composer;
      if (!el) return;
      el.style.height = 'auto';
      el.style.height = Math.min(180, Math.max(48, el.scrollHeight)) + 'px';
    },
    jumpLibraryPage() {
      const n = Number(this.pageJumpInput);
      if (Number.isInteger(n) && n >= 1 && n <= this.libraryPageCount) this.changeLibraryPage(n);
      this.pageJumpInput = '';
    },
    citedReferenceGroups(message) {
      const groups = this.referenceGroups(message.references || []);
      const cited = new Set();
      for (const m of String(message.text || '').matchAll(/\[(?:id_)?(\d+)\]/g)) cited.add(Number(m[1]));
      if (!cited.size) return groups;
      const used = groups.filter(g => g.references.some(r => cited.has(Number(r.id))));
      return used.length ? used : groups;
    },
    async deleteConversation(session) {
      const sessionId = session?.id || this.chatSessionId;
      if (!sessionId || this.busy || this.chatHistoryBusy) return;
      const title = session?.title || this.chatSessions.find(item => item.id === sessionId)?.title || '当前研究对话';
      const generation = ++this.chatGeneration;
      this.chatHistoryBusy = true;
      try {
        try {
          await ElementPlus.ElMessageBox.confirm('要删除「' + title + '」及其任务摘要吗？', '删除研究对话',
            { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' });
        } catch { return; }
        if (this.chatDisposed || generation !== this.chatGeneration) return;
        const response = await this.apiFetch('/company-knowledge/conversations/' + encodeURIComponent(sessionId), { method: 'DELETE' });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || '删除失败。');
        if (this.chatDisposed || generation !== this.chatGeneration) return;
        this.chatSessionsSequence++;
        this.chatSessionsLoading = false;
        if (this.chatSessionId === sessionId) {
          this.draft = '';
          this.applyChatSnapshot(data);
        } else {
          this.chatSessions = data.sessions || [];
        }
      } catch (error) {
        if (!this.chatDisposed && generation === this.chatGeneration) ElementPlus.ElMessage.error(error.message);
      } finally {
        if (generation === this.chatGeneration) this.chatHistoryBusy = false;
      }
    },
    scrollChat(force = false) { this.$nextTick(() => { const feed = this.$refs.chatFeed; if (feed && (force || this.chatAtBottom)) { feed.scrollTop = feed.scrollHeight; this.chatAtBottom = true; } }); },
    onChatScroll() { const feed = this.$refs.chatFeed; if (feed) this.chatAtBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 90; },
    async copyAnswer(message) { try { await navigator.clipboard.writeText(message.text); ElementPlus.ElMessage.success('回答已复制'); } catch (_) { ElementPlus.ElMessage.warning('浏览器未允许复制，请选中文字复制。'); } },
    async exportAnswer(message, format, tableIndex = 0, valueColumn = null) {
      if (!message.id || message.exportBusy || message.redacted || !message.complete || this.busy) return;
      const sessionId = this.chatSessionId, generation = this.chatGeneration;
      const sentToken = localStorage.getItem('accessToken'); message.exportBusy = true;
      try {
        const response = await this.apiFetch('/company-knowledge/conversations/' + encodeURIComponent(sessionId) + '/messages/' + message.id + '/export', {
          method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({format,table_index:tableIndex,value_column:valueColumn})
        });
        if (!response.ok) { const data = await response.json(); throw new Error(data.detail || '文件生成失败，请重试。'); }
        const blob = await response.blob();
        if (this.chatDisposed || generation !== this.chatGeneration || sessionId !== this.chatSessionId || sentToken !== localStorage.getItem('accessToken')) return;
        const url = URL.createObjectURL(blob), link = document.createElement('a');
        const headerName = response.headers?.get('X-Download-Filename');
        let downloadName = '知识库回答-' + message.id + (format === 'xlsx' ? '-表格' + (tableIndex+1) : '') + '.' + format;
        if (headerName) { try { downloadName = decodeURIComponent(headerName); } catch {} }
        link.href = url; link.download = downloadName;
        document.body.appendChild(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (error) { if (!this.chatDisposed && generation === this.chatGeneration) ElementPlus.ElMessage.error(error.message); }
      finally { message.exportBusy = false; }
    },
    answerTables(message) { return this.answerBlocks(message.text).filter(block => block.type === 'table'); },
    chartColumns(table) {
      return table.headers.map((name,index) => ({name,index})).filter(({name,index}) => index > 0 && !/年份|年度|日期|编号|序号|代码|引用|来源/.test(name) && table.rows.some(row => /^[+-]?[\d,]+(?:\.\d+)?\s*[^\d\s]{0,8}$/.test((row[index] || '').replace(/\[id_[^\]]+\]/g,'').replace(/\*\*/g,'').trim())));
    },
    async sendQuestion(question) {
      const content = (typeof question === 'string' ? question : this.draft).trim();
      if (!content || this.busy || this.chatHistoryBusy || !this.canAsk) return;
      if(this.chatCollection==='library'&&this.departmentFilter&&!this.selectedIds.length){this.chatError='部门资料范围尚未确认，请返回资料位置重新选择后提问。';return;}
      if (content.length > 1500) { ElementPlus.ElMessage.warning('问题请控制在 1500 字以内。'); return; }
      if (this.chatScopeUnavailable) { this.chatError = '原资料范围已失效，请重新选择资料并开始新的研究对话。'; return; }
      if (!this.selectedIds.length && !['my-projects','my-experience'].includes(this.chatScope) && /(我的项目|我(?:曾经)?(?:做过|参与过|负责过|上传过|上传的).{0,12}(?:项目|资料|文件)|我.{0,6}(?:做了|做过|参与|负责|上传).{0,10}(?:哪些|什么).{0,6}(?:项目|资料|文件))/.test(content)) { const experience = this.chatCollection === 'experience'; this.newConversation(); this.chatScope = experience ? 'my-experience' : 'my-projects'; }
      const generation = this.chatGeneration;
      this.busy = true; this.chatError = ''; this.memoryStatus = '正在保存到账号…';
      try { if (!this.chatSessionId) { const data = await this.createChatSession(); if (this.chatDisposed || generation !== this.chatGeneration) return; this.chatSessionId = data.session_id; this.chatSessions = data.sessions; } }
      catch (error) { this.chatError = error.message; this.busy = false; return; }
      if (this.chatDisposed || generation !== this.chatGeneration) return;
      this.messages.push({ role: 'user', text: content, scope: this.scopeLabel });
      this.messages.push({ role: 'assistant', text: '', references: [], progress: [], elapsedSeconds: 0, scope: this.scopeLabel, complete: false });
      const answer = this.messages[this.messages.length - 1];
      this.busy = true; this.answerStatus = '正在连接云端知识库…'; this.draft = '';
      this.controller = new AbortController(); this.scrollChat(true);
      const sentToken = localStorage.getItem('accessToken');
      const started = Date.now();
      this.updateProgress(answer, { stage: 'connecting', label: '正在连接知识库', detail: '问题已提交，正在等待云端响应。' });
      this.activityClock = setInterval(() => { answer.elapsedSeconds = Math.max(answer.elapsedSeconds, Math.floor((Date.now() - started) / 1000)); }, 1000);
      let reader;
      try {
        const requestId = globalThis.crypto?.randomUUID?.() || Date.now().toString(36) + '-' + Math.random().toString(36).slice(2);
        const response = await this.apiFetch('/company-knowledge/chat/stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: this.controller.signal, body: JSON.stringify({ message: content, session_id:this.chatSessionId, request_id:requestId, document_ids: this.selectedIds, scope: this.chatScope }) });
        if (!response.ok) { const data = await response.json().catch(() => ({})); throw new Error(data.detail || '知识库请求失败。'); }
        if (!response.body) throw new Error('浏览器未收到流式回答。');
        reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = '';
        const consume = block => {
          if (this.requestsActive === false || sentToken !== localStorage.getItem('accessToken')) throw new Error('登录或页面已变更，请重新打开知识库。');
          const data = block.split('\n').filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n');
          if (!data) return;
          const event = JSON.parse(data);
          if (this.chatDisposed || generation !== this.chatGeneration) return;
          if (event.type === 'memory') { this.memoryStatus = event.message; answer.memoryMessage = event.message; }
          if (event.type === 'saved') { answer.saved = true; this.memoryStatus = '已保存到当前账号 · ' + (answer.memoryMessage || '每轮回答重新检索资料'); }
          if (event.type === 'redacted') { this.messages.forEach(message => { message.text = event.message; message.references = []; message.redacted = true; }); this.chatScopeUnavailable = true; }
          if (Number.isFinite(event.elapsed_seconds)) answer.elapsedSeconds = Math.max(answer.elapsedSeconds, event.elapsed_seconds);
          if (event.type === 'heartbeat') return;
          if (event.type === 'progress') this.updateProgress(answer, event);
          if (event.type === 'answer_delta') answer.text += event.text;
          if (event.type === 'saved') answer.id = event.message_id;
          if (event.type === 'evidence_scope') answer.evidenceScope = event.message;
          if (event.type === 'status') this.answerStatus = event.message;
          if (event.type === 'citations') { for (const reference of event.citations) { const existing = answer.references.findIndex(ref => ref.id === reference.id && ref.document_id === reference.document_id); if (existing >= 0) answer.references[existing] = reference; else answer.references.push(reference); } }
          if (event.type === 'done') { answer.complete = true; answer.usage = event.usage; this.finishProgress(answer); }
          if (event.type === 'error') throw new Error(event.message);
          this.scrollChat();
        };
        while (true) { const { value, done } = await reader.read(); buffer += decoder.decode(value || new Uint8Array(), { stream: !done }).replace(/\r\n/g, '\n'); let boundary; while ((boundary = buffer.indexOf('\n\n')) >= 0) { consume(buffer.slice(0, boundary)); buffer = buffer.slice(boundary + 2); } if (done) break; }
        if (buffer.trim()) consume(buffer);
        if (!answer.complete) throw new Error('回答中断，请重新提问。');
      } catch (error) { if (!this.chatDisposed && generation === this.chatGeneration) { answer.error = error.name === 'AbortError' ? '已停止生成。' : error.message; this.memoryStatus = '本次回答未完成，请刷新对话查看已保存记录。'; this.finishProgress(answer, true); } }
      finally { clearInterval(this.activityClock); this.activityClock = null; if (reader) { await reader.cancel().catch(() => {}); reader.releaseLock(); } if (generation === this.chatGeneration) { this.busy = false; this.controller = null; this.answerStatus = ''; if (!this.chatDisposed) { this.scrollChat(); this.refreshChatSessions(); } } }
      return;
    },
    async refreshChatSessions() {
      const sequence=++this.chatSessionsSequence;this.chatSessionsLoading=true;this.chatSessionsError='';
      try { const response=await this.apiFetch('/company-knowledge/conversations');const data=await response.json();if(!response.ok)throw Error(data.detail||'研究历史列表读取失败，请重试。');if(sequence===this.chatSessionsSequence&&!this.chatDisposed)this.chatSessions=data.sessions||[]; }
      catch(error) { if(sequence===this.chatSessionsSequence&&!this.chatDisposed)this.chatSessionsError=error.message; }
      finally { if(sequence===this.chatSessionsSequence){this.chatSessionsLoading=false;this.chatSessionsLoaded=true;} }
    },
    onComposerKey(event) { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); this.sendQuestion(); } }
  },
  template: `
    <div class="ckb-workspace ckb-workbench ckb-simple-library" :data-simple-home="mode === 'home'" :class="['ckb-view-' + mode, { 'ckb-chat-workspace': mode === 'chat', 'ckb-motion-paused': motionPaused }]" :data-view="mode" :data-theme="theme">
      <nav class="ckb-navigation" aria-label="知识库导航"><div class="ckb-nav-left"><div v-if="departmentPage" class="ckb-directory-path" role="navigation" aria-label="当前部门位置"><button type="button" aria-label="返回公司知识库" :disabled="busy" @click="openHome">公司知识库</button><i class="fa-solid fa-angle-right" aria-hidden="true"></i><span aria-current="page">{{ departmentName }}</span></div><div v-if="!departmentPage" class="ckb-tabs" role="tablist" aria-label="知识库视图" @keydown="navigateTabs"><span class="ckb-tab-indicator" aria-hidden="true" :style="tabIndicatorStyle"></span>
        <button id="ckb-home-tab" role="tab" aria-label="知识库首页" :aria-selected="mode === 'home'" :tabindex="mode === 'home' ? 0 : -1" :class="{ active: mode === 'home' }" @click="openHome"><i class="fa-solid fa-compass" aria-hidden="true"></i><span class="ckb-tab-copy"><strong>知识库首页</strong></span></button>
        <button id="ckb-library-tab" role="tab" aria-label="总资料库" :aria-selected="mode === 'library'" :tabindex="mode === 'library' ? 0 : -1" :class="{ active: mode === 'library' }" @click="browseLibrary"><i class="fa-solid fa-layer-group" aria-hidden="true"></i><span class="ckb-tab-copy"><strong>总资料库</strong></span><em>{{ libraryCount }}</em></button>
        <button id="ckb-chat-tab" role="tab" aria-label="智能问答" :aria-selected="mode === 'chat'" :tabindex="mode === 'chat' ? 0 : -1" :class="{ active: mode === 'chat' }" @click="openChat"><i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i><span class="ckb-tab-copy"><strong>智能问答</strong></span></button>
        <button id="ckb-cases-tab" role="tab" aria-label="经验沉淀" :aria-selected="mode === 'cases'" :tabindex="mode === 'cases' ? 0 : -1" :class="{ active: mode === 'cases' }" @click="browseCases()"><i class="fa-solid fa-cubes" aria-hidden="true"></i><span class="ckb-tab-copy"><strong><span class="ckb-experience-dot" aria-hidden="true"></span>经验沉淀</strong></span><em>{{ caseCount }}</em></button>
      </div></div><div class="ckb-nav-actions"><button class="ckb-request-center-button" @click="openRecycle()" aria-label="回收站"><i class="fa-solid fa-trash-can" aria-hidden="true"></i>回收站</button><button class="ckb-theme-toggle" aria-label="切换知识库主题" :aria-pressed="theme === 'dark'" :title="theme === 'light' ? '切换为深色主题' : '切换为浅色主题'" @click="setTheme(theme === 'light' ? 'dark' : 'light')"><i :class="theme === 'light' ? 'fa-regular fa-moon' : 'fa-regular fa-sun'" aria-hidden="true"></i></button><button v-if="service.is_admin" class="ckb-request-center-button" aria-label="操作记录" @click="openAudit()"><i aria-hidden="true" class="fa-solid fa-clock-rotate-left"></i>操作记录</button><button class="ckb-request-center-button" @click="requestCenterOpen = true; loadAccessRequests()"><i aria-hidden="true" class="fa-regular fa-bell"></i>{{ service.is_admin ? '权限审批' : '我的申请' }}<span v-if="pendingAccessCount" class="ckb-badge-count">{{ pendingAccessCount }}</span></button><span class="ckb-connection" role="status" :title="canAsk ? '知识库已连接' : serviceError ? '连接未就绪' : '正在连接知识库'" :aria-label="canAsk ? '知识库已连接' : serviceError ? '连接未就绪' : '正在连接知识库'"><span :class="{ online: canAsk }"></span><span v-if="!canAsk">{{ serviceError ? '连接未就绪' : '正在连接知识库' }}</span></span></div></nav>
      <div v-if="serviceError" class="ckb-service-error" role="alert">{{ serviceError }} <button @click="loadService">重试</button></div>
      <section v-if="mode === 'home'" class="ckb-simple-home" role="tabpanel" aria-labelledby="ckb-home-tab">
        <header class="ckb-page-intro"><h2>公司知识库</h2><p>查找已有资料，整理项目文件，基于来源开展研究。</p></header>
        <section class="ckb-home-hero" aria-label="快捷搜索与操作">
          <form class="ckb-home-search-form" @submit.prevent="searchHomeDocuments">
            <label class="ckb-simple-search-label" for="ckb-home-search">搜索资料</label>
            <div class="ckb-home-search-box">
              <i class="fa-solid fa-magnifying-glass ckb-home-search-ico" aria-hidden="true"></i>
              <input id="ckb-home-search" v-model="homeSearch" type="search" maxlength="200" placeholder="搜索文件名、项目、行业或关键词…" :disabled="!canAsk">
              <kbd class="ckb-home-kbd" aria-hidden="true">Ctrl+K</kbd>
              <button type="submit" class="ckb-home-search-submit" aria-label="搜索资料" :disabled="!canAsk">搜索</button>
            </div>
          </form>
          <div class="ckb-home-hero-actions">
            <button type="button" class="ckb-home-act" :disabled="!canAsk" @click="startUpload"><i class="fa-solid fa-arrow-up" aria-hidden="true"></i><span>上传文件</span></button>
            <button type="button" class="ckb-home-act" :disabled="!canAsk" @click="startProjectEditor()"><i class="fa-solid fa-plus" aria-hidden="true"></i><span>新建项目</span></button>
            <button type="button" class="ckb-home-act is-ai" :disabled="!canAsk" @click="openChat"><i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i><span>智能问答</span></button>
            <button type="button" class="ckb-home-act is-primary" :disabled="!canAsk" @click="browseLibrary"><i class="fa-solid fa-layer-group" aria-hidden="true"></i><span>进入总资料库</span></button>
          </div>
        </section>

        <div class="ckb-simple-overview">
          <section class="ckb-simple-recent ckb-home-card" aria-label="最近资料" :aria-busy="loading">
            <header class="ckb-home-card-head">
              <div class="ckb-home-activity-tabs" role="group" aria-label="最近资料切换">
                <button type="button" :aria-pressed="homeActivityTab === 'updated'" @click="homeActivityTab = 'updated'">最近更新</button>
                <button type="button" :aria-pressed="homeActivityTab === 'viewed'" @click="homeActivityTab = 'viewed'">最近浏览</button>
              </div>
              <button type="button" class="ckb-simple-link" @click="openHomeLibrary">查看全部 <i class="fa-solid fa-arrow-right" aria-hidden="true"></i></button>
            </header>
            <ul v-if="homeActivityDocuments.length" class="ckb-home-file-list">
              <li v-for="doc in homeActivityDocuments" :key="doc.id" class="ckb-home-file-row">
                <button type="button" class="ckb-home-file-btn" :title="displayDocumentTitle(doc)" @click="openDocument(doc)">
                  <span class="ckb-file-badge" :style="{ backgroundColor: fileBadgeInfo(doc).bg }" aria-hidden="true">{{ fileBadgeInfo(doc).label }}</span>
                  <div class="ckb-home-file-main">
                    <strong class="ckb-home-file-title">{{ displayDocumentTitle(doc) }}</strong>
                    <span class="ckb-home-file-proj">{{ doc.project || '独立文件' }}</span>
                  </div>
                  <div class="ckb-home-file-meta">
                    <span class="ckb-simple-uploader">{{ uploaderName(doc) }}</span>
                    <time class="ckb-tabular">{{ doc.date }}</time>
                  </div>
                </button>
              </li>
            </ul>
            <div v-else class="ckb-simple-empty">
              <strong>{{ loading ? '正在加载资料…' : homeActivityTab === 'viewed' ? '暂无最近浏览记录' : '暂无可访问资料' }}</strong>
              <button type="button" class="ckb-home-act" @click="openHomeLibrary">打开资料库</button>
            </div>
          </section>

          <section class="ckb-home-projects ckb-home-card" aria-label="项目快捷入口">
            <header class="ckb-home-card-head">
              <div class="ckb-home-card-title-wrap">
                <h3>项目快捷入口</h3>
                <small class="ckb-home-shortcut-hint">星标置顶 › 最近打开 › 活跃项目</small>
              </div>
              <button type="button" class="ckb-simple-link" @click="browseLibrary">全部项目 <i class="fa-solid fa-arrow-right" aria-hidden="true"></i></button>
            </header>
            <div v-if="projectLoading && !homeShortcutProjects.length" class="ckb-simple-empty" role="status"><strong>正在加载项目…</strong></div>
            <div v-else-if="!homeShortcutProjects.length" class="ckb-simple-empty"><strong>暂无可访问项目</strong></div>
            <div v-else class="ckb-home-project-list">
              <div v-for="project in homeShortcutProjects" :key="project.id" class="ckb-home-project-row">
                <button type="button" class="ckb-home-project-link" @click="openDirectory(project)">
                  <svg class="ckb-folder-yellow-svg" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="#F5B82E" d="M2.5 6.5A2.5 2.5 0 0 1 5 4h4.3c.7 0 1.35.34 1.75.9L12.2 6.5H19A2.5 2.5 0 0 1 21.5 9v9.5A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V6.5Z"/><path fill="#FBC94A" d="M2.5 9.2h19v9.3A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V9.2Z"/></svg>
                  <span class="ckb-home-project-name" :title="project.name">{{ project.name }}</span>
                  <em v-if="project._pinned" class="ckb-shortcut-tag is-pinned">置顶</em>
                  <em v-else-if="project._recent" class="ckb-shortcut-tag is-recent">最近</em>
                  <small class="ckb-home-project-count ckb-tabular">{{ project.document_count }} 份</small>
                </button>
                <button type="button" class="ckb-pin-btn" :class="{'is-pinned': project._pinned}" :aria-label="(project._pinned ? '取消置顶：' : '置顶项目：') + project.name" :title="project._pinned ? '取消置顶' : '置顶到快捷入口'" @click.stop="togglePinProject(project)"><i :class="project._pinned ? 'fa-solid fa-star' : 'fa-regular fa-star'" aria-hidden="true"></i></button>
              </div>
            </div>
          </section>
        </div>
      </section>
      <section v-if="mode === 'library' || mode === 'cases'" :key="mode" class="ckb-library-layout ckb-library-compact ckb-view-panel" :class="{ 'ckb-cases-layout': mode === 'cases', 'has-detail-drawer': !!detailDrawerLiveDoc }" :role="departmentPage ? 'region' : 'tabpanel'" :aria-label="departmentPage ? departmentName + '资料' : undefined" :aria-labelledby="departmentPage ? undefined : mode === 'cases' ? 'ckb-cases-tab' : 'ckb-library-tab'">
        <div class="ckb-library-content" tabindex="0" @contextmenu="directoryFileContext($event)" @keydown="directoryFileKey" @dragenter.prevent="onWorkspaceDragEnter($event)" @dragover.prevent="onWorkspaceDragOver($event)" @dragleave.prevent="onWorkspaceDragLeave" @drop.prevent="onWorkspaceDrop($event)">
          <div v-if="workspaceDragDepth > 0" class="ckb-drop-overlay" aria-live="polite">
            <i class="fa-solid fa-cloud-arrow-up" aria-hidden="true"></i>
            <strong>松开鼠标，直接上传到「{{ activeProject ? activeProject.name : (departmentName || '根目录') }}」</strong>
            <span>{{ activeProject ? '自动继承当前项目的所属部门、目录位置与访问权限' : '松手后将打开上传确认窗口' }}</span>
          </div>
          <header class="ckb-command-bar" aria-label="资料库操作栏">
            <div class="ckb-command-left">
              <button v-if="!showingProjects" type="button" class="ckb-cmd-ghost-icon" aria-label="返回上一级" title="返回上一级" @click="goUpDirectory"><i class="fa-solid fa-arrow-left" aria-hidden="true"></i></button>
              <nav class="ckb-cmd-breadcrumb" aria-label="当前位置">
                <template v-if="showingProjects">
                  <h2 class="ckb-cmd-title">{{ (personFilter === '__mine__' || mineOnly) ? (mode === 'cases' ? '与我相关的经验与笔记' : '与我相关') : mode === 'cases' ? '经验沉淀' : departmentName || '全部资料库' }}</h2>
                  <span class="ckb-cmd-meta">{{ catalogueInitialLoading ? '正在加载…' : visibleProjectDirectories.length + ' 个项目 · ' + filteredDocuments.length + ' 份独立文件' }}</span>
                </template>
                <template v-else>
                  <button type="button" class="ckb-crumb-btn" @click="showProjectRoot">{{ mode === 'cases' ? '经验沉淀' : departmentPage ? departmentName : '全部项目' }}</button>
                  <template v-if="activeProject">
                    <span class="ckb-crumb-sep" aria-hidden="true">/</span>
                    <button v-if="activeFolderId" type="button" class="ckb-crumb-btn" @click="openDirectory(activeProject)">{{ activeProject.name }}</button>
                    <strong v-else class="ckb-crumb-current" :title="activeProject.name">{{ activeProject.name }}</strong>
                    <template v-for="(folder, index) in directoryBreadcrumbs" :key="folder.id">
                      <span class="ckb-crumb-sep" aria-hidden="true">/</span>
                      <button v-if="index < directoryBreadcrumbs.length - 1" type="button" class="ckb-crumb-btn" @click="openDirectory(activeProject, folder.id)">{{ folder.name }}</button>
                      <strong v-else class="ckb-crumb-current" :title="folder.name">{{ folder.name }}</strong>
                    </template>
                  </template>
                  <template v-else>
                    <span class="ckb-crumb-sep" aria-hidden="true">/</span>
                    <strong class="ckb-crumb-current">{{ mode === 'cases' && (mineOnly || personFilter === '__mine__') ? '我的笔记' : favoritesOnly ? '我的收藏' : statusFilter === 'failed' ? '处理失败' : mode === 'cases' ? '经验资料' : departmentPage ? '本部门全部文件' : '全部文件' }}</strong>
                  </template>
                  <span class="ckb-cmd-meta">{{ currentDirectoryMetaLabel }}</span>
                </template>
              </nav>
            </div>
            <div class="ckb-command-right">
              <button v-if="fileClipboard" type="button" class="ckb-cmd-btn" :disabled="!canPasteFiles" @click="pasteFile"><i class="fa-regular fa-paste" aria-hidden="true"></i>{{ clipboardBusy ? '粘贴中…' : '粘贴' }}</button>
              <label class="ckb-cmd-search"><i aria-hidden="true" class="fa-solid fa-magnifying-glass"></i><input ref="kbSearchInput" v-model="query" aria-label="搜索知识库资料" :placeholder="activeProject ? '搜索当前目录及下级文件…' : departmentPage ? '搜索本部门的项目或文件…' : '搜索项目、文件或关键词…'" @keydown.enter="searchMode === 'content' &amp;&amp; searchContent()"><button v-if="query" type="button" class="ckb-cmd-clear-q" aria-label="清空搜索" @click="query = ''">×</button></label>
              <button type="button" class="ckb-cmd-btn" :class="{ 'is-active': filterDrawerOpen || activeFilterCount > 0 }" :aria-expanded="filterDrawerOpen" @click="filterDrawerOpen = !filterDrawerOpen"><span>筛选</span><em v-if="activeFilterCount" class="ckb-filter-pill">{{ activeFilterCount }}</em><i class="fa-solid fa-caret-down" aria-hidden="true"></i></button>
              <button type="button" class="ckb-cmd-btn" :disabled="!canAsk || (activeProject && !activeProject.can_manage)" @click="startUpload"><i class="fa-solid fa-arrow-up-from-bracket" aria-hidden="true"></i><span>上传资料</span></button>
              <button v-if="activeProject" type="button" class="ckb-cmd-btn is-primary" :disabled="!activeProject.can_manage || !canAsk" :title="activeProject.can_manage ? '在当前目录下新建目录' : '仅项目创建者或管理员可新建目录'" @click="startFolderEditor()"><i class="fa-solid fa-plus" aria-hidden="true"></i><span>新建目录</span></button>
              <button v-else type="button" class="ckb-cmd-btn is-primary" :disabled="!canAsk" @click="startProjectEditor()"><i class="fa-solid fa-plus" aria-hidden="true"></i><span>新建项目</span></button>
              <span class="ckb-cmd-divider" aria-hidden="true"></span>
              <button type="button" class="ckb-cmd-ghost-icon" aria-label="刷新资料" :title="loading ? '正在刷新…' : '刷新资料'" :disabled="loading || !canAsk" @click="loadDocuments(false, true)"><i class="fa-solid fa-rotate-right" :class="{ 'fa-spin': loading }" aria-hidden="true"></i></button>
              <button v-if="showingProjects" type="button" class="ckb-cmd-ghost-icon" aria-label="切换到全部文件" title="查看全部文件列表" @click="showAllFiles"><i class="fa-regular fa-file-lines" aria-hidden="true"></i></button>
              <button v-else-if="!activeProjectId" type="button" class="ckb-cmd-ghost-icon" aria-label="返回项目视图" title="返回项目目录视图" @click="showProjectRoot"><i class="fa-regular fa-folder" aria-hidden="true"></i></button>
              <button v-if="!selectionCount" type="button" class="ckb-cmd-ghost-icon is-ai" aria-label="向 AI 智能问答" :disabled="!canAsk || busy || selectionBusy" :title="activeProject ? '基于当前目录向 AI 提问' : '向 AI 智能问答'" @click="askLibrary"><i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i></button>
              <button v-if="activeProject && activeProject.can_manage" type="button" class="ckb-cmd-ghost-icon" aria-label="项目设置" title="项目设置" @click="startProjectEditor(activeProject)"><i class="fa-solid fa-sliders" aria-hidden="true"></i></button>
            </div>
          </header>

          <p v-if="!activeProject && mode === 'library'" class="ckb-library-description">{{ departmentPage ? '查看本部门项目与独立资料，点击项目进入下级目录。' : '按部门、项目或文件查找资料。部门可在左侧栏切换。' }}</p>
          <p v-if="catalogueInitialLoading" class="ckb-directory-loading" role="status"><span class="ckb-loading-spinner" aria-hidden="true"></span>正在加载资料，请稍候…</p>
          <section v-show="filterDrawerOpen" class="ckb-filter-popover" aria-label="筛选条件">
            <select v-model="personFilter" aria-label="人员筛选" @change="mineOnly = false"><option value="">全部人员</option><option value="__mine__">与我相关（创建/上传）</option><option v-for="u in personFilterOptions" :key="u" :value="u">{{ u }}</option></select>
            <select :value="workFilterValue" aria-label="快捷范围" @change="setWorkFilter($event.target.value)"><option value="">全部范围</option><option value="favorites">我的收藏{{ collectionFavoritesCount ? '（' + collectionFavoritesCount + '）' : '' }}</option><option value="failed">处理失败{{ failedCount ? '（' + failedCount + '）' : '' }}</option></select>
            <select v-if="mode !== 'cases' && !(departmentPage && fixedDepartmentContext)" :value="departmentFilter" :disabled="busy" @change="setDepartmentFilter($event.target.value)" aria-label="所属部门"><option value="">全部部门</option><option v-for="item in departmentOptions" :key="item.id" :value="item.id">{{ item.label }}</option><option value="unassigned">待归类</option></select>
            <select v-if="!showingProjects" v-model="fileTypeFilter" aria-label="文件类型"><option value="">全部类型</option><option value="pdf">PDF</option><option value="word">Word 文档</option><option value="sheet">Excel 表格</option><option value="slides">PPT 演示</option><option value="image">图片</option><option value="media">音视频</option><option value="text">文本/其他</option></select>
            <select v-model="permissionFilter" aria-label="权限范围"><option value="">全部权限</option><option value="internal">内部公开</option><option value="restricted">仅指定人</option><option value="secret">机密</option></select>
            <select v-if="industryOptions.length" v-model="industryFilter" aria-label="筛选行业"><option value="">全部行业</option><option v-for="item in industryOptions" :key="item">{{ item }}</option></select>
            <select v-model="reviewFilter" aria-label="复核状态"><option value="">全部复核状态</option><option>待复核</option><option>已复核</option><option>参考资料</option></select>
            <select v-model="sortOrder" aria-label="排序方式"><option value="updated">按更新时间</option><option value="title">按名称排序</option><option v-if="showingProjects" value="docs">按资料数排序</option></select>
            <div class="ckb-filter-dates"><select v-model="dateField" aria-label="时间类型"><option value="modified_at">更新时间</option><option value="created_at">上传时间</option></select><input type="date" v-model="dateFrom" aria-label="开始日期" :max="dateTo || undefined"><span>–</span><input type="date" v-model="dateTo" aria-label="结束日期" :min="dateFrom || undefined"></div>
            <button type="button" class="ckb-text-link" @click="clearAllFilters">清空筛选</button>
          </section>

          <p v-if="activeProject &amp;&amp; !activeProject.can_manage" id="ckb-directory-write-policy" class="ckb-directory-write-policy" role="status"><i class="fa-solid fa-lock" aria-hidden="true"></i>只读项目：仅项目创建者或管理员可新建目录、上传文件。</p>
          <p v-if="projectError && !projectEditorOpen" class="ckb-service-error" role="alert">{{ projectError }} <button @click="loadProjectDirectories">重试加载项目</button></p>
          <div v-if="fileClipboard" class="ckb-file-clipboard" role="status"><span>{{ fileClipboard.action === 'cut' ? '待移动' : fileClipboard.completed ? '已复制，可继续粘贴' : '待复制' }}：<strong>{{ fileClipboard.title }}</strong></span><small>进入目标目录后粘贴 · {{ fileClipboard.action === 'cut' ? 'Ctrl+X' : 'Ctrl+C' }} / Ctrl+V</small><button :disabled="clipboardBusy" aria-label="取消待粘贴文件" @click="clearFileClipboard">取消</button></div>
          <div v-if="mode === 'cases'" class="ckb-case-intro"><div class="ckb-note-tools"><button class="ckb-cmd-btn" :disabled="noteCreating || !!openingDirectoryId || !canAsk || (activeProject && !activeProject.can_manage)" @click="createRichNote"><i class="fa-solid fa-pen-to-square" aria-hidden="true"></i>{{ noteCreating ? '正在创建…' : '新建图文笔记' }}</button><button class="ckb-cmd-btn" :disabled="!canAsk" title="记录到自己的经验空间" @click="openQuickCapture"><i class="fa-solid fa-pen-nib" aria-hidden="true"></i>随手记录</button></div></div><p v-if="mode==='cases' && noteError" class="ckb-service-error" role="alert">{{ noteError }}<button @click="loadNotes">重试</button></p>
          <div v-if="libraryIntent === 'compare'" class="ckb-compare-intent" role="status"><div><strong>先选择资料，再比较结论</strong><span>勾选至少 2 份可检索资料，下一步进入问答确认比较问题。</span></div><button @click="libraryIntent = ''">退出比较</button></div>

          <section v-if="statusFilter === 'failed' &amp;&amp; !activeProjectId &amp;&amp; retryTrackedDocuments.length" class="ckb-retry-receipts" aria-label="最近重试的资料"><header><button type="button" class="ckb-retry-toggle" :aria-expanded="retryReceiptsExpanded" aria-controls="ckb-retry-receipt-details" @click="setRetryReceiptsExpanded(!retryReceiptsExpanded)"><strong>最近重试</strong><span class="ckb-retry-summary">{{ retryReceiptSummary }}</span><small class="ckb-retry-latest" :title="retryTrackedDocuments[0].title">最新：{{ retryTrackedDocuments[0].title }}</small><span class="ckb-retry-toggle-label">{{ retryReceiptsExpanded ? '收起' : '展开' }}<i class="fa-solid" :class="retryReceiptsExpanded ? 'fa-chevron-up' : 'fa-chevron-down'" aria-hidden="true"></i></span></button></header><div v-show="retryReceiptsExpanded" id="ckb-retry-receipt-details"><p class="ckb-retry-explanation">重试沿用原位置。处理完成后会退出失败列表，结果仍可在这里查看。</p><article v-for="doc in retryTrackedDocuments" :key="doc.id" :data-retry-document-id="doc.id"><div><strong>{{ doc.title }}</strong><small>{{ documentLocationLabel(doc) }}</small><span :class="'ckb-retry-result-' + doc.state">{{ retryResultLabel(doc) }}</span></div><nav :aria-label="'重试结果操作：' + doc.title"><button v-if="canOpenDocumentDirectory(doc)" @click="openDocumentDirectory(doc)">打开所在目录</button><span v-else :title="documentDirectoryReason(doc)">仅文件阅读权，未开放项目目录</span><button @click="openDocument(doc)">查看文件</button><button v-if="doc.state === 'failed'" @click="showFailureDetails(doc)">失败详情</button></nav></article></div></section>

          <div v-if="selectionCount > 0" class="ckb-selection-bar has-selection" role="region" aria-label="批量选择操作">
            <span class="ckb-scope-counter"><i aria-hidden="true" class="fa-solid fa-crosshairs"></i>已选 {{ selectionSummary }}<small class="ckb-selection-explanation">仅基于所选范围回答</small><template v-if="selectedProjectIds.length || selectedFolderIds.length">（含下级目录）</template></span>
            <div class="ckb-selection-actions">
              <div v-if="showingProjects && mode === 'library' && selectedManageableProjects.length > 0" class="ckb-batch-dept-group">
                <select v-model="batchDepartmentTarget" class="ckb-batch-dept-select" aria-label="选择目标部门" :disabled="batchDepartmentBusy">
                  <option value="">归类到部门…</option>
                  <option v-for="item in departmentOptions" :key="item.id" :value="item.id">{{ item.label }}</option>
                </select>
                <button type="button" class="ckb-cmd-btn" :disabled="!batchDepartmentTarget || batchDepartmentBusy" @click="batchAssignDepartment">{{ batchDepartmentBusy ? '归类中…' : '应用归类' }}</button>
              </div>
              <button type="button" :disabled="busy || selectionBusy || batchDepartmentBusy" @click="clearSelection">清空选择</button>
              <button type="button" class="ckb-cmd-btn is-primary" :disabled="!canAsk || busy || selectionBusy || batchDepartmentBusy || (libraryIntent === 'compare' && selectedIds.length < 2)" @click="askLibrary">{{ selectionBusy ? '正在准备资料…' : '基于所选资料提问' }} <i aria-hidden="true" class="fa-solid fa-arrow-right"></i></button>
            </div>
          </div>

          <div class="ckb-library-body">
            <details v-if="activeProject && mode === 'library'" open class="ckb-project-navigation">
              <summary>项目目录</summary>
              <nav aria-label="项目目录导航">
                <button type="button" class="ckb-project-root-link" :title="activeProject.name" :aria-current="!activeFolderId ? 'location' : undefined" @click="openDirectory(activeProject)"><i class="fa-regular fa-folder-open" aria-hidden="true"></i><span>{{ activeProject.name }}</span></button>
                <ul><li v-for="row in projectDirectoryNavigation" :key="row.folder.id"><button type="button" :style="{paddingInlineStart: (14 + Math.min(row.depth, 8) * 14) + 'px'}" :title="folderLabel(row.folder)" :aria-current="activeFolderId === row.folder.id ? 'location' : undefined" @click="openDirectory(activeProject, row.folder.id)"><i class="fa-regular fa-folder" aria-hidden="true"></i><span>{{ row.folder.name }}</span></button></li></ul>
                <p v-if="!projectDirectoryNavigation.length">暂无子目录</p>
              </nav>
            </details>
            <div class="ckb-library-main">
              <div v-if="showingProjects" ref="documentTable" class="ckb-directory-grid ckb-table-scroll ckb-directory-stage" aria-label="项目目录" role="list">
                <div v-if="pagedProjectDirectories.length || pagedProjectNotes.length" class="ckb-project-list-head">
                  <input class="ckb-directory-check" type="checkbox" aria-label="全选本页项目" :checked="allPagedProjectsSelected" :disabled="busy || selectionBusy" @change="toggleSelectAllProjects">
                  <button type="button" class="ckb-sort-th" :class="{ 'is-sorted': sortOrder === 'title' }" @click="toggleColumnSort('title')">项目名称<i :class="sortIconClass('title')" aria-hidden="true"></i></button><span class="ckb-col-proj-summary">简介 / 行业</span><span class="ckb-head-department">{{ mode === 'cases' ? '分类' : '所属部门' }}</span><span class="ckb-head-creator">创建人</span><span class="ckb-head-uploaders">参与上传</span><span class="ckb-head-permission">权限</span><button type="button" class="ckb-sort-th" :class="{ 'is-sorted': sortOrder === 'docs' }" @click="toggleColumnSort('docs')">资料数<i :class="sortIconClass('docs')" aria-hidden="true"></i></button><button type="button" class="ckb-sort-th" :class="{ 'is-sorted': sortOrder === 'updated' }" @click="toggleColumnSort('updated')">更新时间<i :class="sortIconClass('updated')" aria-hidden="true"></i></button><span class="ckb-head-actions">操作</span>
                </div>
                <el-popover v-for="project in pagedProjectDirectories" :key="project.id" placement="right-start" strategy="fixed" transition="none" :reference-el="projectPreview.reference || undefined" :fallback-placements="['left-start','right-end','left-end','bottom-start','top-start']" :width="380" :visible="projectPreview.id === project.id" :trigger="[]" :show-after="0" :hide-after="0" :persistent="false" :show-arrow="false" :offset="14" :enterable="true" popper-class="ckb-project-detail-popover">
                  <template #reference><article class="ckb-project-directory ckb-project-row" @dblclick="openFromDoubleClick(project,$event)" role="listitem" :class="{ opening: openingDirectoryId === project.id, selected: selectedProjectIds.includes(project.id) }" :data-project-preview-row="project.id" tabindex="0" :aria-label="'项目：' + project.name">
                    <input class="ckb-directory-check" type="checkbox" :aria-label="'选择项目：'+project.name" title="包含全部下级目录中可访问且已完成索引的资料" :checked="selectedProjectIds.includes(project.id)" :disabled="busy||selectionBusy" @click.stop @dblclick.stop @change="toggleDirectorySelection('project',project.id)">
                    <div class="ckb-project-name-cell">
                      <button type="button" class="ckb-project-door" :aria-label="'进入项目：' + project.name" @click.stop="dismissProjectPreview(); openDirectory(project)" @keydown.enter.stop @keydown.space.stop>
                        <svg class="ckb-folder-yellow-svg" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="#F5B82E" d="M2.5 6.5A2.5 2.5 0 0 1 5 4h4.3c.7 0 1.35.34 1.75.9L12.2 6.5H19A2.5 2.5 0 0 1 21.5 9v9.5A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V6.5Z"/><path fill="#FBC94A" d="M2.5 9.2h19v9.3A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V9.2Z"/></svg>
                        <span class="ckb-project-name-text" :title="project.name">{{ project.name }}</span><em class="ckb-simple-permission" :class="'is-' + permissionBadge(project).tone">{{ permissionBadge(project).label }}</em>
                      </button>
                      <button type="button" class="ckb-pin-btn" :class="{ 'is-pinned': pinnedProjectIds.includes(project.id) }" :aria-label="(pinnedProjectIds.includes(project.id) ? '取消置顶：' : '置顶项目：') + project.name" :title="pinnedProjectIds.includes(project.id) ? '取消置顶' : '置顶到首页快捷入口'" @click.stop="togglePinProject(project)"><i :class="pinnedProjectIds.includes(project.id) ? 'fa-solid fa-star' : 'fa-regular fa-star'" aria-hidden="true"></i></button>
                    </div>
                    <span class="ckb-project-summary" :class="{ 'is-muted': projectSummaryText(project) === '—' }" :title="projectSummaryText(project) === '—' ? '' : projectSummaryText(project)">{{ projectSummaryText(project) }}</span>
                    <span class="ckb-project-dept">{{ project.department ? departmentLabel(project.department) : (caseCategories.includes(project.category) ? project.category : '待归类') }}</span>
                    <span class="ckb-project-creator"><span class="ckb-uploader-cell" :title="'创建人：' + projectContributors(project).creator"><i :class="['ckb-uploader-avatar', 'tone-' + uploaderColorIndex(projectContributors(project).creator)]" aria-hidden="true">{{ uploaderInitial(projectContributors(project).creator) }}</i><span>{{ projectContributors(project).creator }}</span></span></span>
                    <span class="ckb-project-uploaders" :title="projectContributors(project).tooltip"><template v-if="projectContributors(project).others.length"><span class="ckb-uploader-cell"><i :class="['ckb-uploader-avatar', 'tone-' + uploaderColorIndex(projectContributors(project).others[0].name)]" aria-hidden="true">{{ uploaderInitial(projectContributors(project).others[0].name) }}</i><span>{{ projectContributors(project).others[0].name }}</span><em v-if="projectContributors(project).others.length > 1" class="ckb-extra-count">+{{ projectContributors(project).others.length - 1 }}</em></span></template><span v-else class="ckb-muted-cell">{{ projectContributors(project).hasCreatorUpload ? '同创建人' : '—' }}</span></span>
                    <span class="ckb-project-perm"><em :class="['ckb-perm-chip', 'is-' + permissionBadge(project).tone]"><i v-if="permissionBadge(project).tone === 'secret'" class="fa-solid fa-lock" aria-hidden="true"></i><i v-else-if="permissionBadge(project).tone === 'restricted'" class="fa-solid fa-user" aria-hidden="true"></i>{{ permissionBadge(project).label }}</em></span>
                    <span class="ckb-project-doc-count">{{ project.document_count ?? 0 }} 份</span>
                    <time class="ckb-project-date" :datetime="project.updated_at || project.modified_at || project.created_at">{{ projectCardDate(project.updated_at || project.modified_at || project.created_at) }}</time>
                    <div class="ckb-project-card-actions"><button type="button" class="ckb-row-action-link is-primary-link" :aria-label="'打开项目：' + project.name" @click.stop="dismissProjectPreview(); openDirectory(project)">打开</button><button type="button" class="ckb-row-action-link" :data-project-preview-trigger="project.id" :aria-label="'查看详情：' + project.name" :title="'项目简介'" :aria-expanded="projectPreview.id === project.id" :aria-controls="'ckb-project-preview-' + project.id" @click.stop="toggleProjectPreview(project, $event)">简介</button><button v-if="project.can_manage" type="button" class="ckb-row-action-link" :aria-label="'编辑项目：' + project.name" @click.stop="dismissProjectPreview(); startProjectEditor(project)">设置</button><span v-else class="ckb-read-only" title="仅创建者或管理员可修改和删除">只读</span></div>
                  </article></template>
                  <section :id="'ckb-project-preview-' + project.id" class="ckb-project-preview" :aria-label="'项目详情：' + project.name" @pointerenter="holdProjectPreview" @pointerleave="leaveProjectPreview(project, $event)" @focusin="holdProjectPreview" @focusout="leaveProjectPreview(project, $event)">
                    <header class="ckb-project-preview-header"><span class="ckb-preview-folder" aria-hidden="true"><svg class="ckb-folder-yellow-svg" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="#F5B82E" d="M2.5 6.5A2.5 2.5 0 0 1 5 4h4.3c.7 0 1.35.34 1.75.9L12.2 6.5H19A2.5 2.5 0 0 1 21.5 9v9.5A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V6.5Z"/><path fill="#FBC94A" d="M2.5 9.2h19v9.3A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V9.2Z"/></svg></span><div><strong>{{ project.name }}</strong><div class="ckb-project-preview-labels"><span>{{ project.department ? departmentLabel(project.department) : '待归类' }}</span><span>{{ permissionBadge(project).label }}</span></div></div><button type="button" class="ckb-project-preview-close" aria-label="关闭项目简介" @click="dismissProjectPreview(true)"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button></header>
                    <div class="ckb-project-preview-content"><p class="ckb-project-preview-description" :class="{'is-empty':!project.description}">{{ project.description || '暂无项目简介' }}</p><div class="ckb-project-preview-stats"><div><strong>{{ project.folder_count ?? '—' }}</strong><span>目录</span></div><div><strong>{{ project.document_count ?? '—' }}</strong><span>资料</span></div></div><dl><div v-if="project.industry"><dt>行业</dt><dd>{{ project.industry }}</dd></div><div v-if="project.owner"><dt>创建人</dt><dd>{{ project.owner }}</dd></div><div><dt>{{ project.updated_at || project.modified_at ? '更新于' : '创建于' }}</dt><dd>{{ projectCardDate(project.updated_at || project.modified_at || project.created_at, true) }}</dd></div></dl><div v-if="project.tags?.length" class="ckb-project-preview-tags"><span v-for="tag in project.tags" :key="tag">{{ tag }}</span></div></div>
                    <p v-if="!project.can_manage" class="ckb-project-preview-access">你拥有阅读权限；仅项目创建者或管理员可修改和删除。</p>
                    <footer class="ckb-project-preview-footer"><button type="button" @click="dismissProjectPreview(); openDirectory(project)">打开项目<i class="fa-solid fa-arrow-right" aria-hidden="true"></i></button></footer>
                  </section>
                </el-popover>
                <knowledge-paste-progress v-for="item in visiblePasteTasks" :key="item.id" :item="item" :busy="clipboardBusy" @retry="retryPasteTask" @dismiss="dismissPasteTask"/><knowledge-upload-progress-row v-for="item in visibleUploadTasks" :key="item.client_id" :item="item" @open="uploadOpen=true"/>
                <article v-for="row in pagedProjectNotes" :key="'note:'+row.id" class="ckb-root-file-row ckb-project-row" role="listitem">
                  <input class="ckb-directory-check" type="checkbox" :aria-label="'选择笔记：'+row.title" :checked="!!row.document && selectedIds.includes(row.document.id)" :disabled="busy || selectionBusy || !row.document || row.document.state!=='ready'" @click.stop @change="toggleSelection(row.document)">
                  <div class="ckb-project-name-cell"><button type="button" class="ckb-project-door" @click.stop="editRichNote(row.id)"><span class="ckb-file-badge" style="background-color:#2563eb" aria-hidden="true">笔</span><span class="ckb-project-name-text" :title="row.title">{{ row.title }}</span></button><em v-if="row.note.index_state==='failed'" class="ckb-row-alert is-failed">失败</em><em v-else-if="!row.note.published_revision" class="ckb-row-alert is-processing">草稿</em></div>
                  <span class="ckb-project-summary" :title="row.project?.name || ''">{{ row.project?.name || '图文笔记' }}</span>
                  <span class="ckb-project-dept">图文笔记</span>
                  <span class="ckb-project-creator"><span class="ckb-uploader-cell"><i :class="['ckb-uploader-avatar', 'tone-' + uploaderColorIndex(row.note.created_by)]" aria-hidden="true">{{ uploaderInitial(row.note.created_by) }}</i><span>{{ row.note.created_by || '成员' }}</span></span></span>
                  <span class="ckb-project-uploaders"><span class="ckb-muted-cell">同创建人</span></span>
                  <span class="ckb-project-perm"><em class="ckb-perm-chip is-internal">内部公开</em></span>
                  <span class="ckb-project-doc-count">笔记</span>
                  <time class="ckb-project-date">{{ formatIsoDate(row.modified_at) }}</time>
                  <div class="ckb-project-card-actions" @click.stop><button type="button" class="ckb-row-action-link is-primary-link" @click.stop="editRichNote(row.id)">编辑</button><button v-if="row.document" type="button" class="ckb-row-action-link" @click.stop="openDocument(row.document)">阅读</button><button type="button" class="ckb-row-action-link is-danger-link" :disabled="noteDeleting" @click.stop="deleteRichNote(row.id)">删除</button></div>
                </article>
                <header v-if="pagedDocuments.length" class="ckb-independent-heading"><h3>{{ mode === 'cases' ? '独立经验文件' : departmentPage ? '本部门独立资料' : '独立资料' }}</h3><span>未归入项目的文件</span></header>
                <div v-if="pagedDocuments.length" class="ckb-independent-head" aria-hidden="true"><span></span><span>资料名称</span><span>所属部门</span><span>类型</span><span>最近更新</span><span>操作</span></div>
                <article v-for="doc in pagedDocuments" :key="doc.id" :data-document-id="doc.id" :aria-busy="operationPending('delete:'+doc.id)" tabindex="0" @click="openDetailDrawer(doc)" @contextmenu="openFileContext(doc,$event)" @keydown="fileRowKey(doc,$event)" :class="{'ckb-file-cut':fileClipboard?.action==='cut' &amp;&amp; fileClipboard.id===doc.id, 'is-drawer-active': detailDrawerLiveDoc?.id === doc.id}" class="ckb-root-file-row ckb-project-row" role="listitem" @dblclick="openFileFromDoubleClick(doc,$event)">
                  <input class="ckb-directory-check" type="checkbox" :aria-label="'选择资料：'+doc.title" :checked="selectedIds.includes(doc.id)" :disabled="busy||selectionBusy||!doc.can_read||doc.state!=='ready'" @click.stop @dblclick.stop @change="toggleSelection(doc)">
                  <div class="ckb-project-name-cell"><button type="button" class="ckb-project-door" @click.stop="openDocument(doc)"><span class="ckb-file-badge" :style="{ backgroundColor: fileBadgeInfo(doc).bg }" aria-hidden="true">{{ fileBadgeInfo(doc).label }}</span><span class="ckb-project-name-text" :title="displayDocumentTitle(doc)">{{ displayDocumentTitle(doc) }}</span></button><em v-if="!doc.can_read" class="ckb-row-alert is-locked">需授权</em><em v-else-if="doc.state === 'failed'" class="ckb-row-alert is-failed">失败</em></div>
                  <span class="ckb-project-summary" :class="{ 'is-muted': !doc.description && !doc.industry }" :title="doc.description || doc.industry || ''">{{ doc.description || doc.industry || '独立文件' }}</span>
                  <span class="ckb-project-dept">{{ itemDepartment(doc) ? departmentLabel(itemDepartment(doc)) : '独立文件' }}</span>
                  <span class="ckb-project-creator"><span class="ckb-uploader-cell"><i :class="['ckb-uploader-avatar', 'tone-' + uploaderColorIndex(uploaderName(doc))]" aria-hidden="true">{{ uploaderInitial(uploaderName(doc)) }}</i><span>{{ uploaderName(doc) }}</span></span></span>
                  <span class="ckb-project-uploaders"><span class="ckb-muted-cell">独立文件</span></span>
                  <span class="ckb-project-perm"><em :class="['ckb-perm-chip', 'is-' + permissionBadge(doc).tone]"><i v-if="permissionBadge(doc).tone === 'secret'" class="fa-solid fa-lock" aria-hidden="true"></i><i v-else-if="permissionBadge(doc).tone === 'restricted'" class="fa-solid fa-user" aria-hidden="true"></i>{{ permissionBadge(doc).label }}</em></span>
                  <span class="ckb-project-doc-count">{{ doc.format || '文件' }}</span>
                  <time class="ckb-project-date">{{ doc.date }}</time>
                  <div class="ckb-project-card-actions" @click.stop><button v-if="doc.can_read" type="button" class="ckb-row-action-link is-primary-link" @click.stop="openDocument(doc)">{{ doc.media_kind ? '播放' : '阅读' }}</button><button type="button" class="ckb-row-action-link" :class="{ 'is-active': detailDrawerLiveDoc?.id === doc.id }" :aria-label="'查看详情：' + doc.title" @click.stop="openDetailDrawer(doc)">详情</button><knowledge-file-menu :delete-busy="operationPending('delete:'+doc.id)" :can-copy="canClipboardDocument(doc)" @copy="putFileClipboard($event,'copy')" @cut="putFileClipboard($event,'cut')" @history="showFileVersions" @copy-link="copyDocumentLink" :doc="doc" :can-move="canMoveDocument(doc)" @move="startMove" @manage="editDocument" @remove="deleteDocument" :h5-enabled="service.h5_enabled" @h5="$emit('generate-h5',$event)"/><button v-if="!doc.can_read" type="button" class="ckb-row-action-link" @click.stop="requestAccess(doc)">{{ doc.request_status === 'pending' ? '审批中' : '申请' }}</button></div>
                </article>
                <nav v-if="currentCollection === 'library' && rootFilePageCount > 1" class="ckb-independent-pagination" aria-label="独立资料分页"><span>共 {{ sortedDocuments.length }} 份独立资料 · {{ currentRootFilePage }} / {{ rootFilePageCount }} 页</span><button type="button" :disabled="currentRootFilePage <= 1" @click="rootFilePage = currentRootFilePage - 1">上一页独立资料</button><button type="button" :disabled="currentRootFilePage >= rootFilePageCount" @click="rootFilePage = currentRootFilePage + 1">下一页独立资料</button></nav>
                <div v-if="!visibleProjectDirectories.length && !filteredDocuments.length && !pagedProjectNotes.length && !visibleUploadTasks.length" class="ckb-space-empty ckb-project-empty-small"><h3>{{ loading ? '正在加载项目…' : directorySearchActive ? '没有匹配的项目或文件' : '暂无项目' }}</h3><div class="ckb-space-empty-actions"><button v-if="directorySearchActive" class="ckb-button ckb-button-outline" @click="resetFilters">清除筛选</button><button class="ckb-button ckb-button-primary" :disabled="!canAsk || loading" @click="startProjectEditor()"><i class="fa-solid fa-plus" aria-hidden="true"></i>新建项目</button></div></div><p v-if="projectError" class="ckb-service-error" role="alert">{{ projectError }}<button @click="loadProjectDirectories">重新加载</button></p>
              </div>
              <div v-else ref="documentTable" class="ckb-table-scroll" tabindex="0" aria-label="资料列表，可滚动">
                <table v-if="catalogueLoading || visibleFolders.length || visiblePasteTasks.length || visibleUploadTasks.length || libraryRows.length || !visibleFolders.length" class="ckb-document-table ckb-compact-table" :aria-busy="catalogueLoading">
                  <thead><tr><th class="ckb-check-column"><input class="ckb-directory-check" type="checkbox" aria-label="全选本页文件" :checked="allPagedFilesSelected" :disabled="busy || selectionBusy || !selectablePagedFileIds.length" @change="toggleSelectAllFiles"></th><th class="ckb-col-name"><button type="button" class="ckb-sort-th" :class="{ 'is-sorted': sortOrder === 'title' }" @click="toggleColumnSort('title')">{{ visibleFolders.length ? '名称' : '文件名称' }}<i :class="sortIconClass('title')" aria-hidden="true"></i></button></th><th class="ckb-col-perm">权限</th><th class="ckb-col-uploader">{{ visibleFolders.length ? '创建 / 上传人' : '上传人' }}</th><th class="ckb-col-date"><button type="button" class="ckb-sort-th" :class="{ 'is-sorted': sortOrder === 'updated' }" @click="toggleColumnSort('updated')">更新日期<i :class="sortIconClass('updated')" aria-hidden="true"></i></button></th><th class="ckb-col-actions">操作</th></tr></thead>
                  <tbody>
                    <tr v-if="catalogueLoading && !visibleFolders.length && !libraryRows.length && !visibleUploadTasks.length && !visiblePasteTasks.length" class="ckb-catalogue-loading-row"><td colspan="6"><div class="ckb-catalogue-skeleton" aria-hidden="true"><span></span><span></span><span></span></div></td></tr>
                    <tr v-for="folder in visibleFolders" :key="'folder:'+folder.id" class="ckb-compact-row ckb-folder-table-row" :class="{ opening: openingDirectoryId === folder.id, selected: selectedFolderIds.includes(folder.id) }" tabindex="0" @click="openDirectory(activeProject, folder.id)" @dblclick="openFromDoubleClick(activeProject, $event, folder.id)">
                      <td @click.stop><input class="ckb-directory-check" type="checkbox" :aria-label="'选择目录：'+folder.name" title="包含下级目录中可访问且已完成索引的资料" :checked="selectedFolderIds.includes(folder.id)" :disabled="busy||selectionBusy" @change="toggleDirectorySelection('folder',folder.id)"></td>
                      <td class="ckb-name-cell"><div class="ckb-name-inline"><button type="button" class="ckb-name-btn" @click.stop="openDirectory(activeProject, folder.id)"><svg class="ckb-folder-yellow-svg" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="#F5B82E" d="M2.5 6.5A2.5 2.5 0 0 1 5 4h4.3c.7 0 1.35.34 1.75.9L12.2 6.5H19A2.5 2.5 0 0 1 21.5 9v9.5A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V6.5Z"/><path fill="#FBC94A" d="M2.5 9.2h19v9.3A2.5 2.5 0 0 1 19 21H5a2.5 2.5 0 0 1-2.5-2.5V9.2Z"/></svg><span class="ckb-name-text" :title="folder.name">{{ folder.name }}</span></button><em class="ckb-folder-count-pill">{{ folderSummary(folder).count }} 份</em></div></td>
                      <td><em :class="['ckb-perm-chip', 'is-' + permissionBadge(activeProject).tone]"><i v-if="permissionBadge(activeProject).tone === 'secret'" class="fa-solid fa-lock" aria-hidden="true"></i><i v-else-if="permissionBadge(activeProject).tone === 'restricted'" class="fa-solid fa-user" aria-hidden="true"></i>{{ permissionBadge(activeProject).label }}</em></td>
                      <td><span class="ckb-uploader-cell" :title="folderSummary(folder).tooltip"><i :class="['ckb-uploader-avatar', 'tone-' + uploaderColorIndex(folderSummary(folder).primaryUploader)]" aria-hidden="true">{{ uploaderInitial(folderSummary(folder).primaryUploader) }}</i><span>{{ folderSummary(folder).primaryUploader }}</span><em v-if="folderSummary(folder).extraCount > 0" class="ckb-extra-count">+{{ folderSummary(folder).extraCount }}</em></span></td>
                      <td class="ckb-date-cell">{{ folderSummary(folder).latestDate }}</td>
                      <td class="ckb-table-actions" @click.stop><button type="button" class="ckb-row-action-link is-primary-link" @click.stop="openDirectory(activeProject, folder.id)">打开</button><button v-if="activeProject && activeProject.can_manage" type="button" class="ckb-row-action-link" :aria-label="'编辑目录：' + folder.name" @click.stop="startFolderEditor(folder)">编辑</button></td>
                    </tr>
                    <tr v-for="item in visiblePasteTasks" :key="item.id"><td colspan="6"><knowledge-paste-progress :item="item" :busy="clipboardBusy" @retry="retryPasteTask" @dismiss="dismissPasteTask"/></td></tr>
                    <tr v-for="item in visibleUploadTasks" :key="item.client_id" class="ckb-upload-pending-table-row"><td colspan="6"><knowledge-upload-progress-row :item="item" @open="uploadOpen=true"/></td></tr>
                    <template v-for="row in pagedLibraryRows" :key="row.kind+':'+row.id">
                    <tr v-if="row.kind==='note'" class="ckb-compact-row" :class="{ selected: row.document && selectedIds.includes(row.document.id) }">
                      <td><input type="checkbox" :aria-label="'选择笔记：'+row.title" :checked="!!row.document && selectedIds.includes(row.document.id)" :disabled="busy || selectionBusy || !row.document || row.document.state!=='ready'" @change="toggleSelection(row.document)"></td>
                      <td class="ckb-name-cell"><div class="ckb-name-inline"><button type="button" class="ckb-name-btn" @click="editRichNote(row.id)"><span class="ckb-file-badge" style="background-color:#2563eb" aria-hidden="true">笔</span><span class="ckb-name-text" :title="row.title">{{ row.title }}</span></button><em v-if="row.note.index_state==='failed'" class="ckb-row-alert is-failed">处理失败</em><em v-else-if="!row.note.published_revision" class="ckb-row-alert is-processing">草稿</em></div></td>
                      <td><em class="ckb-perm-chip is-internal">内部公开</em></td>
                      <td><span class="ckb-uploader-cell"><i :class="['ckb-uploader-avatar', 'tone-' + uploaderColorIndex(row.note.created_by)]" aria-hidden="true">{{ uploaderInitial(row.note.created_by) }}</i><span>{{ row.note.created_by || '成员' }}</span></span></td>
                      <td class="ckb-date-cell">{{ formatIsoDate(row.modified_at) }}</td>
                      <td class="ckb-table-actions"><button type="button" class="ckb-row-action-link is-primary-link" @click="editRichNote(row.id)">编辑</button><button v-if="row.document" type="button" class="ckb-row-action-link" @click="openDocument(row.document)">阅读</button><button type="button" class="ckb-row-action-link is-danger-link" :disabled="noteDeleting" @click="deleteRichNote(row.id)">删除</button></td>
                    </tr>
                    <template v-else>
                    <tr v-for="doc in [row.document]" :key="doc.id" class="ckb-compact-row" :data-document-id="doc.id" :aria-busy="operationPending('delete:'+doc.id)" tabindex="0" @click="openDetailDrawer(doc)" @contextmenu="openFileContext(doc,$event)" @keydown="fileRowKey(doc,$event)" @dblclick="openFileFromDoubleClick(doc,$event)" :class="{ selected: selectedIds.includes(doc.id), locked: !doc.can_read, 'ckb-file-cut': fileClipboard?.action==='cut' &amp;&amp; fileClipboard.id===doc.id, 'is-drawer-active': detailDrawerLiveDoc?.id === doc.id }">
                      <td @click.stop><input type="checkbox" :checked="selectedIds.includes(doc.id)" :disabled="busy || !doc.can_read || doc.state !== 'ready'" :aria-label="'选择资料：' + doc.title" @change="toggleSelection(doc)"></td>
                      <td class="ckb-name-cell">
                        <div class="ckb-name-inline">
                          <button type="button" class="ckb-name-btn" :class="{ 'is-failed-name': doc.state === 'failed' }" @click.stop="openDocument(doc)"><span class="ckb-file-badge" :style="{ backgroundColor: fileBadgeInfo(doc).bg }" aria-hidden="true">{{ fileBadgeInfo(doc).label }}</span><i v-if="!doc.can_read" class="fa-solid fa-lock ckb-file-lock" aria-label="无访问权限"></i><span class="ckb-name-text" :title="displayDocumentTitle(doc)">{{ displayDocumentTitle(doc) }}</span></button>
                          <em v-if="!doc.can_read" class="ckb-row-alert is-locked">需授权</em>
                          <em v-else-if="doc.state === 'failed'" class="ckb-row-alert is-failed" :title="doc.status_message || '处理失败'">处理失败</em>
                          <em v-else-if="['queued','uploading','parsing','indexing'].includes(doc.state)" class="ckb-row-alert is-processing">处理中</em>
                          <em v-if="pasteDocumentStatus(doc)" class="ckb-row-alert is-processing">{{ pasteDocumentStatus(doc) }}</em>
                        </div>
                      </td>
                      <td><em :class="['ckb-perm-chip', 'is-' + permissionBadge(doc).tone]"><i v-if="permissionBadge(doc).tone === 'secret'" class="fa-solid fa-lock" aria-hidden="true"></i><i v-else-if="permissionBadge(doc).tone === 'restricted'" class="fa-solid fa-user" aria-hidden="true"></i>{{ permissionBadge(doc).label }}</em></td>
                      <td><span class="ckb-uploader-cell"><i :class="['ckb-uploader-avatar', 'tone-' + uploaderColorIndex(uploaderName(doc))]" aria-hidden="true">{{ uploaderInitial(uploaderName(doc)) }}</i><span :title="uploaderName(doc)">{{ uploaderName(doc) }}</span></span></td>
                      <td class="ckb-date-cell">{{ doc.date }}</td>
                      <td class="ckb-table-actions" @click.stop>
                        <template v-if="doc.state === 'failed'">
                          <button v-if="doc.can_manage && doc.can_read && doc.has_original" type="button" class="ckb-row-action-link is-primary-link" :disabled="operationPending('retry:'+doc.id)" @click.stop="retryDocument(doc)">重试</button>
                          <button type="button" class="ckb-row-action-link" :class="{ 'is-active': detailDrawerLiveDoc?.id === doc.id }" :aria-label="'查看详情：' + doc.title" @click.stop="openDetailDrawer(doc)">详情</button>
                          <button v-if="doc.can_manage && doc.can_read" type="button" class="ckb-row-action-link is-danger-link" :disabled="operationPending('delete:'+doc.id)" :aria-label="'删除失败资料：' + doc.title" @click.stop="deleteDocument(doc)">删除</button>
                        </template>
                        <template v-else-if="doc.can_read">
                          <button type="button" class="ckb-row-action-link is-primary-link" @click.stop="openDocument(doc)">{{ doc.media_kind ? '播放' : '阅读' }}</button>
                          <button type="button" class="ckb-row-action-link" :class="{ 'is-active': detailDrawerLiveDoc?.id === doc.id }" :aria-label="'查看详情：' + doc.title" @click.stop="openDetailDrawer(doc)">详情</button>
                          <knowledge-file-menu :delete-busy="operationPending('delete:'+doc.id)" :can-copy="canClipboardDocument(doc)" @copy="putFileClipboard($event,'copy')" @cut="putFileClipboard($event,'cut')" @history="showFileVersions" @copy-link="copyDocumentLink" :doc="doc" :can-move="canMoveDocument(doc)" @move="startMove" @manage="editDocument" @remove="deleteDocument" :h5-enabled="service.h5_enabled" @h5="$emit('generate-h5',$event)"/>
                        </template>
                        <button v-else-if="doc.request_status === 'pending'" type="button" class="ckb-row-action-link" disabled>审批中</button>
                        <button v-else type="button" class="ckb-row-action-link is-primary-link" :disabled="operationPending('access:' + doc.id)" @click.stop="requestAccess(doc)">{{ doc.request_status === 'rejected' ? '重申' : '申请' }}</button>
                      </td>
                    </tr>
                    </template></template>
                    <tr v-if="!catalogueLoading && !(mode==='cases' && noteError) && !serviceError && !visibleFolders.length && !libraryRows.length && !visibleUploadTasks.length && !visiblePasteTasks.length"><td colspan="6" class="ckb-table-empty">{{ libraryEmptyMessage }}</td></tr>
                  </tbody>
                </table>
              </div>
              <nav v-if="libraryRows.length &amp;&amp; searchMode !== 'content'" class="ckb-pagination" aria-label="资料分页"><span class="ckb-page-range">共 {{ libraryPageRange.total }} 条 · 第 {{ libraryPageRange.start }}–{{ libraryPageRange.end }} 条</span><div><select v-model.number="libraryPageSize" aria-label="每页资料数量"><option :value="20">20 条 / 页</option><option :value="50">50 条 / 页</option><option :value="100">100 条 / 页</option></select><button aria-label="首页资料" title="首页" :disabled="currentLibraryPage <= 1" @click="changeLibraryPage(1)"><i aria-hidden="true" class="fa-solid fa-angles-left"></i></button><button aria-label="上一页资料" :disabled="currentLibraryPage <= 1" @click="changeLibraryPage(currentLibraryPage - 1)"><i aria-hidden="true" class="fa-solid fa-angle-left"></i></button><button v-for="page in libraryPageNumbers" :key="page" :aria-label="'第 ' + page + ' 页资料'" :aria-current="page === currentLibraryPage ? 'page' : undefined" :class="{ active: page === currentLibraryPage }" @click="changeLibraryPage(page)">{{ page }}</button><button aria-label="下一页资料" :disabled="currentLibraryPage >= libraryPageCount" @click="changeLibraryPage(currentLibraryPage + 1)"><i aria-hidden="true" class="fa-solid fa-angle-right"></i></button><button aria-label="末页资料" title="末页" :disabled="currentLibraryPage >= libraryPageCount" @click="changeLibraryPage(libraryPageCount)"><i aria-hidden="true" class="fa-solid fa-angles-right"></i></button><label v-if="libraryPageCount > 5" class="ckb-page-jump">跳至<input v-model="pageJumpInput" type="number" min="1" :max="libraryPageCount" aria-label="跳转到指定页码" @keydown.enter="jumpLibraryPage">页</label><span class="ckb-page-total">{{ currentLibraryPage }} / {{ libraryPageCount }} 页</span></div></nav>
            </div>
            <aside v-if="detailDrawerLiveDoc" class="ckb-detail-drawer" aria-label="文件详情与权限面板">
              <header class="ckb-drawer-bar">
                <span>文件详情与权限</span>
                <button type="button" class="ckb-drawer-close" aria-label="关闭详情面板" @click="closeDetailDrawer"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
              </header>
              <div class="ckb-drawer-body">
                <div class="ckb-drawer-file-head">
                  <span class="ckb-file-badge" :style="{ backgroundColor: fileBadgeInfo(detailDrawerLiveDoc).bg }" aria-hidden="true">{{ fileBadgeInfo(detailDrawerLiveDoc).label }}</span>
                  <div>
                    <h3 :title="displayDocumentTitle(detailDrawerLiveDoc)">{{ displayDocumentTitle(detailDrawerLiveDoc) }}</h3>
                    <span>{{ detailDrawerLiveDoc.format || '文件' }} · {{ sizeLabel(detailDrawerLiveDoc.size || 0) }} · V{{ detailDrawerLiveDoc.version || 1 }}</span>
                  </div>
                </div>
                <div class="ckb-drawer-primary-row">
                  <button v-if="detailDrawerLiveDoc.can_read" type="button" class="ckb-cmd-btn is-primary ckb-drawer-open-btn" @click="openDocument(detailDrawerLiveDoc)">{{ detailDrawerLiveDoc.media_kind ? '播放' : '打开阅读' }}</button>
                  <button v-if="detailDrawerLiveDoc.can_read && detailDrawerLiveDoc.has_original" type="button" class="ckb-cmd-btn" :disabled="operationPending('download:' + detailDrawerLiveDoc.id)" @click="downloadOriginal(detailDrawerLiveDoc)">下载</button>
                  <button type="button" class="ckb-cmd-btn ckb-drawer-icon-btn" aria-label="复制文件链接" title="复制文件链接" @click="copyDocumentLink(detailDrawerLiveDoc)"><i class="fa-solid fa-link" aria-hidden="true"></i></button>
                  <button v-if="detailDrawerLiveDoc.can_read" type="button" class="ckb-cmd-btn ckb-drawer-star-btn" :class="{ 'is-starred': favorites.includes(detailDrawerLiveDoc.id) }" :aria-label="favorites.includes(detailDrawerLiveDoc.id) ? '取消收藏' : '收藏'" :title="favorites.includes(detailDrawerLiveDoc.id) ? '已收藏' : '收藏'" @click="toggleFavorite(detailDrawerLiveDoc.id)"><i :class="favorites.includes(detailDrawerLiveDoc.id) ? 'fa-solid fa-star' : 'fa-regular fa-star'" aria-hidden="true"></i></button>
                </div>
                <div v-if="detailDrawerLiveDoc.state === 'failed'" class="ckb-drawer-fail-box" role="alert">
                  <strong><i class="fa-solid fa-circle-exclamation" aria-hidden="true"></i> 文件处理失败</strong>
                  <p>{{ detailDrawerLiveDoc.status_message || '处理未成功，可重试处理或重新上传原件。' }}</p>
                  <div class="ckb-drawer-fail-btns">
                    <button v-if="detailDrawerLiveDoc.can_manage && detailDrawerLiveDoc.has_original" type="button" class="ckb-cmd-btn is-primary" :disabled="operationPending('retry:'+detailDrawerLiveDoc.id)" @click="retryDocument(detailDrawerLiveDoc)">重试处理</button>
                    <button v-if="detailDrawerLiveDoc.can_manage && !detailDrawerLiveDoc.note_id" type="button" class="ckb-cmd-btn" @click="startReupload(detailDrawerLiveDoc)">重新上传</button>
                    <button type="button" class="ckb-cmd-btn" @click="showFailureDetails(detailDrawerLiveDoc)">失败详情</button>
                  </div>
                </div>
                <div class="ckb-drawer-block">
                  <div class="ckb-drawer-block-title">基本信息</div>
                  <div class="ckb-drawer-kv"><span>上传人</span><strong>{{ uploaderName(detailDrawerLiveDoc) }}</strong></div>
                  <div class="ckb-drawer-kv"><span>更新时间</span><span class="ckb-tabular">{{ detailDrawerLiveDoc.date || '—' }}</span></div>
                  <div class="ckb-drawer-kv"><span>所在位置</span><button v-if="canOpenDocumentDirectory(detailDrawerLiveDoc)" type="button" class="ckb-drawer-link" :title="documentLocationLabel(detailDrawerLiveDoc)" @click="openDocumentDirectory(detailDrawerLiveDoc)">{{ documentLocationLabel(detailDrawerLiveDoc) }}</button><span v-else class="ckb-drawer-trunc" :title="documentLocationLabel(detailDrawerLiveDoc)">{{ documentLocationLabel(detailDrawerLiveDoc) }}</span></div>
                  <div v-if="itemDepartment(detailDrawerLiveDoc)" class="ckb-drawer-kv"><span>所属部门</span><span>{{ departmentLabel(itemDepartment(detailDrawerLiveDoc)) }}</span></div>
                  <div class="ckb-drawer-kv"><span>访问权限</span><em :class="['ckb-perm-chip', 'is-' + permissionBadge(detailDrawerLiveDoc).tone]"><i v-if="permissionBadge(detailDrawerLiveDoc).tone === 'secret'" class="fa-solid fa-lock" aria-hidden="true"></i><i v-else-if="permissionBadge(detailDrawerLiveDoc).tone === 'restricted'" class="fa-solid fa-user" aria-hidden="true"></i>{{ permissionBadge(detailDrawerLiveDoc).label }}</em></div>
                  <div class="ckb-drawer-kv">
                    <label for="ckb-drawer-review-select">复核状态</label>
                    <select v-if="detailDrawerLiveDoc.can_manage && !detailDrawerLiveDoc.note_id" id="ckb-drawer-review-select" class="ckb-drawer-select" :disabled="detailDrawerReviewBusy" :value="detailDrawerLiveDoc.review || '待复核'" @change="quickUpdateReview(detailDrawerLiveDoc, $event.target.value)"><option>待复核</option><option>已复核</option><option>参考资料</option></select>
                    <span v-else>{{ detailDrawerLiveDoc.review || '待复核' }}</span>
                  </div>
                  <div class="ckb-drawer-kv"><span>检索状态</span><span :class="['ckb-drawer-index', 'is-' + (detailDrawerLiveDoc.can_read ? detailDrawerLiveDoc.state : 'locked')]">{{ knowledgeState(detailDrawerLiveDoc) }}</span></div>
                </div>
                <div class="ckb-drawer-block">
                  <div class="ckb-drawer-block-head">
                    <span class="ckb-drawer-block-title">权限成员</span>
                    <button v-if="detailDrawerLiveDoc.can_manage" type="button" class="ckb-drawer-link" @click="editDocument(detailDrawerLiveDoc)">调整权限</button>
                  </div>
                  <div class="ckb-drawer-perm-list">
                    <div v-if="permissionBadge(detailDrawerLiveDoc).tone === 'internal'" class="ckb-drawer-perm-row"><span>全体内部成员</span><small>可阅读 / 水印下载</small></div>
                    <div v-else-if="permissionBadge(detailDrawerLiveDoc).tone === 'restricted'" class="ckb-drawer-perm-row"><span>{{ detailDrawerLiveDoc.readers?.length ? detailDrawerLiveDoc.readers.join('、') : '仅创建人与管理员' }}</span><small>指定授权</small></div>
                    <div v-else class="ckb-drawer-perm-row"><span>仅管理员</span><small>机密级保护</small></div>
                  </div>
                </div>
                <div v-if="detailDrawerLiveDoc.tags?.length" class="ckb-drawer-block">
                  <div class="ckb-drawer-block-title">标签</div>
                  <div class="ckb-drawer-tags"><span v-for="tag in detailDrawerLiveDoc.tags" :key="tag"># {{ tag }}</span></div>
                </div>
                <div v-if="detailDrawerLiveDoc.description" class="ckb-drawer-block">
                  <div class="ckb-drawer-block-title">文件说明</div>
                  <p class="ckb-drawer-desc">{{ detailDrawerLiveDoc.description }}</p>
                </div>
              </div>
              <footer v-if="detailDrawerLiveDoc.can_manage || detailDrawerLiveDoc.can_history" class="ckb-drawer-foot">
                <button v-if="detailDrawerLiveDoc.can_manage" type="button" class="ckb-drawer-foot-link" @click="editDocument(detailDrawerLiveDoc)">设置</button>
                <button v-if="detailDrawerLiveDoc.can_history" type="button" class="ckb-drawer-foot-link" @click="showFileVersions(detailDrawerLiveDoc)">历史版本</button>
                <button v-if="canMoveDocument(detailDrawerLiveDoc)" type="button" class="ckb-drawer-foot-link" @click="startMove(detailDrawerLiveDoc)">移动</button>
                <button v-if="detailDrawerLiveDoc.can_manage" type="button" class="ckb-drawer-foot-link is-danger" :disabled="operationPending('delete:' + detailDrawerLiveDoc.id)" @click="deleteDocument(detailDrawerLiveDoc)">删除</button>
              </footer>
            </aside>
          </div>
        </div>
      </section>
      <section v-if="mode === 'chat'" id="ckb-chat-panel" class="ckb-chat-layout ckb-view-panel" :class="{'is-generating': busy}" :role="departmentPage ? 'region' : 'tabpanel'" :aria-label="departmentPage ? departmentName + '智能问答' : undefined" :aria-labelledby="departmentPage ? undefined : 'ckb-chat-tab'">
        <aside class="ckb-chat-aside"><button v-if="returnLocation" class="ckb-return-location" :title="returnLocationLabel" :disabled="restoringView" :aria-busy="restoringView" @click="returnToBrowse"><i class="fa-solid" :class="restoringView?'fa-circle-notch fa-spin':'fa-arrow-left'" aria-hidden="true"></i><span>{{restoringView?'正在返回资料位置…':'返回资料位置'}}<small>{{ returnLocationLabel }}</small></span></button><div class="ckb-chat-space"><span><i class="fa-solid fa-fingerprint" aria-hidden="true"></i></span><div>你的研究空间<small>PRIVATE RESEARCH SPACE</small></div></div>
          <button class="ckb-button ckb-button-outline ckb-new-conversation" :disabled="busy || chatHistoryBusy" @click="startConversation"><i class="fa-solid fa-plus" aria-hidden="true"></i><span>开始新对话</span><i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i></button>
          <section class="ckb-session-panel" aria-label="研究历史面板"><label class="ckb-aside-label" for="ckb-chat-history">研究历史</label>
          <p v-if="chatSessionsLoading || chatHistoryBusy || (!chatSessionsLoaded && !serviceError)" class="ckb-history-loading" role="status"><span class="ckb-loading-spinner" aria-hidden="true"></span>正在读取研究历史…</p><p v-if="chatSessionsError" class="ckb-service-error" role="alert">{{chatSessionsError}} <button @click="refreshChatSessions">重试读取历史</button></p><select id="ckb-chat-history" aria-label="研究历史" v-model="chatSessionId" :disabled="busy || chatHistoryBusy" @change="loadChatHistory(chatSessionId)"><option value="">新研究对话</option><option v-for="session in chatSessions" :key="session.id" :value="session.id">{{ session.title }}</option></select>
          <div v-if="chatSessions.length" class="ckb-session-list"><button v-for="session in chatSessions.slice(0,6)" :key="session.id" :class="{active: chatSessionId === session.id}" :disabled="busy || chatHistoryBusy" :title="session.title" @click="loadChatHistory(session.id)"><i class="fa-regular fa-message" aria-hidden="true"></i><span>{{ session.title }}</span><i class="fa-solid fa-angle-right" aria-hidden="true"></i></button></div><div v-else-if="chatSessionsLoaded && !chatSessionsLoading && !chatHistoryBusy && !chatSessionsError && !chatError" class="ckb-session-empty"><i class="fa-regular fa-message" aria-hidden="true"></i><span>从一个问题开始，<br>研究历史会保存在这里。</span></div><div class="ckb-history-actions"><button :disabled="busy || chatHistoryBusy" @click="loadChatHistory(chatSessionId)">刷新对话</button><button :disabled="busy || chatHistoryBusy || !chatSessionId" @click="deleteConversation">删除当前对话</button></div>
          </section><section class="ckb-evidence-panel" aria-label="检索资料面板"><div class="ckb-aside-label"><i class="fa-solid fa-layer-group" aria-hidden="true"></i>检索范围</div><strong>{{ scopeLabel }}</strong>
          <p class="ckb-scope-note">{{ selectedIds.length ? '回答仅依据选中文件的检索片段。' : chatScope === 'my-projects' ? '按当前账号 ID 统计上传项目，只检索本人上传且已完成索引的资料。' : (chatCollection === 'experience' ? '仅检索经验沉淀，不调用资料库内容。' : '仅检索资料库，不调用经验沉淀内容。') }}</p>
          <button class="ckb-button ckb-button-outline" :disabled="busy" @click="chatCollection === 'experience' ? browseCases() : browseLibrary(); showAllFiles()">选择资料</button>
          <button v-if="selectedIds.length || ['my-projects','my-experience'].includes(chatScope)" class="ckb-button ckb-button-outline" :disabled="busy" @click="useAllChatSources">{{ chatCollection === 'experience' ? '改为全部经验' : '改为全部资料' }}</button>
          <button v-for="doc in selectedDocuments.slice(0,scopeFilesExpanded?1000:5)" :key="doc.id" :class="['ckb-reading-link', 'kind-' + fileAppearance(doc)]" @click="openDocument(doc)"><span class="ckb-scope-file-art" aria-hidden="true"><knowledge-file-artwork :format="doc.format" :kind="fileAppearance(doc)" :media-kind="doc.media_kind"/></span><span>{{ displayDocumentTitle(doc) }}</span></button><button v-if="selectedDocuments.length>5" class="ckb-simple-link" @click="scopeFilesExpanded=!scopeFilesExpanded">{{ scopeFilesExpanded?'收起资料列表':'查看全部 '+selectedDocuments.length+' 份资料' }}</button>
          </section><div class="ckb-chat-aside-foot">关键结论请核对引用；待复核稿需保留复核说明。</div>
        </aside>
        <div class="ckb-chat-main"><div class="ckb-chat-ambience" aria-hidden="true"><span></span><span></span><span></span></div>
          <header class="ckb-chat-header"><span><i aria-hidden="true" class="fa-solid fa-wand-magic-sparkles"></i><span>{{ chatCollection === 'experience' ? '经验助手' : '知识工作台' }}<small>{{ chatCollection === 'experience' ? 'EXPERIENCE COPILOT' : '' }}</small></span></span><div class="ckb-chat-trust"><span class="ckb-live-presence"><b></b>{{ busy ? '正在研究' : '就绪' }}</span><span><i aria-hidden="true" class="fa-solid fa-shield-halved"></i>权限内检索</span><span><i aria-hidden="true" class="fa-solid fa-link"></i>引用可核查</span></div></header>
          <div v-if="memoryStatus || chatError" class="ckb-memory-status" :class="{'ckb-memory-error': chatError}" role="status">{{ chatError || memoryStatus }}</div>
          <p v-if="chatHistoryBusy" class="ckb-memory-status" role="status">正在读取对话内容，请稍候…</p><div ref="chatFeed" :aria-busy="chatHistoryBusy" class="ckb-chat-feed" @scroll.passive="onChatScroll" aria-live="polite" aria-relevant="additions">
            <button v-if="chatHasMore" class="ckb-button ckb-button-outline" :disabled="busy || chatHistoryBusy" @click="loadChatHistory(chatSessionId, true)">加载更早消息</button>
            <div v-if="!messages.length && !chatHistoryBusy && !chatSessionsLoading && chatSessionsLoaded && !chatError && !chatSessionsError" class="ckb-chat-welcome">
              <div class="ckb-intelligence-visual" aria-hidden="true"><div class="ckb-neural-ring"></div><div class="ckb-neural-ring second"></div><div class="ckb-neural-card back"></div><div class="ckb-neural-card front"><i class="fa-solid fa-wand-magic-sparkles"></i><span></span><span></span></div><b class="ckb-neural-dot one"></b><b class="ckb-neural-dot two"></b></div><span class="ckb-welcome-eyebrow"></span>
              <h3>{{selectedIds.length?'向所选资料提问':chatScope==='my-projects'?'向我的项目提问':chatScope==='my-experience'?'向我的笔记提问':chatCollection==='experience'?'向经验沉淀提问':'向资料库提问'}}</h3><p>输入问题，回答将附上引用来源。</p><div class="ckb-welcome-scope"><i class="fa-solid fa-layer-group" aria-hidden="true"></i>{{ scopeLabel }}</div>
              <div class="ckb-suggestions"><button v-for="(question, index) in chatSuggestions" :key="question" @click="sendQuestion(question)"><span>0{{ index + 1 }}</span>{{ question }}<i aria-hidden="true" class="fa-solid fa-arrow-right"></i></button></div>
            </div>
            <div v-for="(message, index) in messages" :key="index" :class="['ckb-message', 'ckb-message-' + message.role, { 'is-streaming': message.role === 'assistant' &amp;&amp; !message.complete &amp;&amp; !message.error &amp;&amp; busy }]">
              <template v-if="message.role === 'user'"><span class="ckb-user-question">{{ message.text }}</span><small>范围：{{ message.scope }}</small></template>
              <template v-else>
                <div class="ckb-answer-heading"><span><i aria-hidden="true" class="fa-solid fa-wand-magic-sparkles"></i> 知识助手</span><small>{{ message.complete ? '回答完成' : message.error ? '生成未完成' : answerStatus }}</small></div>
                <details v-if="message.progress.length" class="ckb-progress" :open="!message.complete">
                  <summary><span :class="['ckb-progress-indicator', { active: !message.complete && !message.error }]"></span><strong>{{ message.complete ? '处理完成' : message.error ? '处理已停止' : '正在处理' }}</strong><span class="ckb-progress-current">{{ !message.complete && !message.error ? message.progress[message.progress.length - 1].label : '查看处理过程' }}</span><small>{{ message.elapsedSeconds }} 秒</small></summary>
                  <ol class="ckb-progress-steps"><li v-for="(step, n) in message.progress" :key="n" :class="step.state"><span class="ckb-step-mark"><i aria-hidden="true" :class="step.state === 'done' ? 'fa-solid fa-check' : step.state === 'error' ? 'fa-solid fa-exclamation' : 'fa-solid fa-circle'"></i></span><div><strong>{{ step.label }}</strong><p>{{ step.detail }}</p></div></li></ol>
                  <p v-if="!message.complete && !message.error" class="ckb-wait-note">{{ message.text ? '回答正在实时更新。' : '等待云端下一步进度，回答生成后会逐步显示。' }}</p>
                </details>
                <div v-if="!message.text &amp;&amp; !message.complete &amp;&amp; !message.error &amp;&amp; busy" class="ckb-thinking-ribbon" role="status"><span aria-hidden="true"><b></b><b></b><b></b><b></b><b></b></span>正在连接资料与问题…</div><div class="ckb-live-answer ckb-answer-markdown" v-html="renderAnswer(message)" @click="openAnswerCitation($event,message)"></div><p v-if="message.error" class="ckb-service-error" role="alert">{{ message.error }}</p>
                <div v-if="message.references.length" class="ckb-citation-heading">参考文件 <span>{{ referenceGroups(message.references).length }} 份文件 · {{ message.references.length }} 个片段</span></div>
                <button v-for="(group, n) in referenceGroups(message.references)" :key="group.key" :class="['ckb-citation', 'kind-' + fileAppearance(citationDocument(group))]" @click="openCitation(group)"><span>{{ n + 1 }}</span><span class="ckb-citation-file" aria-hidden="true"><knowledge-file-artwork :format="citationDocument(group).format" :kind="fileAppearance(citationDocument(group))" :media-kind="citationDocument(group).media_kind"/></span><div><strong>{{ group.title }}</strong><small>{{ group.references.length }} 个片段 · 引用 {{ referenceIds(group) }} · 点击展开</small></div><i aria-hidden="true" class="fa-solid fa-angle-right"></i></button>
                <p v-if="message.complete &amp;&amp; message.references.length" class="ckb-evidence-scope">{{ message.evidenceScope || '回答依据本轮检索片段，未逐份通读全部资料。' }}</p>
                <div v-if="message.complete &amp;&amp; message.text &amp;&amp; !message.redacted" class="ckb-answer-actions"><button @click="copyAnswer(message)" aria-label="复制回答"><i class="fa-regular fa-copy" aria-hidden="true"></i>复制回答</button><button v-if="message.id &amp;&amp; message.references.length" :disabled="message.exportBusy || busy" @click="exportAnswer(message,'docx')">{{message.exportBusy?'正在生成文件…':'下载 Word'}}</button><button v-if="message.id &amp;&amp; message.references.length &amp;&amp; !answerTables(message).length" :disabled="busy" @click="sendQuestion('请根据当前资料把刚才问题的答案整理为表格，每行注明来源引用，缺失项明确标注，保留单位和期间。')">整理成表格</button><span><i class="fa-solid fa-check" aria-hidden="true"></i>回答完成<span v-if="message.references.length"> · {{ referenceGroups(message.references).length }} 份参考文件</span></span></div>
                <div v-if="message.complete &amp;&amp; message.id &amp;&amp; !message.redacted &amp;&amp; message.references.length" class="ckb-answer-exports"><div v-for="(table,tableIndex) in answerTables(message)" :key="tableIndex" class="ckb-answer-export-row"><span>表格 {{tableIndex+1}}</span><button :disabled="message.exportBusy || busy" @click="exportAnswer(message,'xlsx',tableIndex)">下载 Excel</button><template v-if="chartColumns(table).length"><label>图表指标 <select :value="message.chartColumn?.[tableIndex] ?? chartColumns(table)[0].index" @change="message.chartColumn = {...(message.chartColumn || {}),[tableIndex]:Number($event.target.value)}" :aria-label="'表格'+(tableIndex+1)+'图表指标'"><option v-for="column in chartColumns(table)" :key="column.index" :value="column.index">{{column.name}}</option></select></label><button :disabled="message.exportBusy || busy" @click="exportAnswer(message,'png',tableIndex,message.chartColumn?.[tableIndex] ?? chartColumns(table)[0].index)">下载图表 PNG</button></template></div><small v-if="answerTables(message).length">Excel 附原文依据。图表要求同单位数值和有效行引用，不能直接核对的计算值会提示补充依据。</small></div>
              </template>
            </div>
          </div>
          <button v-if="messages.length &amp;&amp; !chatAtBottom" class="ckb-jump-latest" @click="scrollChat(true)"><i class="fa-solid fa-arrow-down" aria-hidden="true"></i>回到最新回答</button>
          <div class="ckb-composer-area"><div class="ckb-composer" :class="{'has-draft': draft.trim()}"><textarea ref="composer" v-model="draft" maxlength="1500" :disabled="!canAsk" aria-label="知识问答问题" placeholder="提问、梳理研究思路，或从一份资料开始…" rows="2" @keydown="onComposerKey"></textarea><div><span class="ckb-composer-scope"><i aria-hidden="true" class="fa-regular fa-folder-open"></i> {{ scopeLabel }}</span><span class="ckb-composer-signal" aria-hidden="true"><b><i></i><i></i><i></i><i></i></b><small>{{ busy ? '正在研究' : !canAsk ? '等待连接' : draft.trim() ? '可以发送' : '随时提问' }}</small></span><button v-if="busy" aria-label="停止生成" @click="controller?.abort()"><i aria-hidden="true" class="fa-solid fa-stop"></i></button><button v-else :disabled="!draft.trim() || !canAsk" aria-label="发送问题" @click="sendQuestion"><i aria-hidden="true" class="fa-solid fa-arrow-up"></i></button></div></div><p>Enter 发送 · Shift + Enter 换行 <span>{{ busy ? answerStatus : "请核对引用依据" }}</span></p></div>
        </div>
      </section>


      <knowledge-note-editor v-if="noteEditorId" :key="noteEditorId" :note-id="noteEditorId" :fetch-api="apiFetch" :username="service.username" :projects="projectDirectories.filter(p => caseCategories.includes(p.category) && p.can_manage)" @close="noteEditorId=''; loadNotes()" @changed="noteChanged" @delete="deleteRichNote($event)"/>
      <el-dialog v-model="recycleOpen" title="回收站 · 保留 10 天" width="min(760px, 94vw)" class="ckb-dialog ckb-recycle-dialog" append-to-body>
        <p>删除的文件、笔记、非空目录和项目保留 10 天。恢复目录或项目会一同恢复该次删除的内容与目录结构；到期后自动清理本地原件。OSS 历史备份按恢复点策略另行到期。</p>
        <form class="ckb-modal-search" @submit.prevent="openRecycle(1)"><input v-model="recycleQuery" maxlength="100" aria-label="搜索回收站记录" placeholder="按名称搜索回收站…"><button type="submit" class="ckb-button ckb-button-outline" :disabled="recycleLoading">搜索</button><button v-if="recycleQuery" type="button" class="ckb-button" @click="recycleQuery=''; openRecycle(1)">清空</button></form>
        <p v-if="recycleError" role="alert" class="ckb-service-error">{{recycleError}} <button @click="openRecycle(recyclePage)">重试</button></p>
        <p v-if="recycleLoading" role="status">正在加载回收站…</p>
        <div v-else><p v-if="!recycleError && !recycleItems.length">{{ recycleQuery ? '没有匹配的回收站记录。' : '回收站为空。' }}</p><div v-for="item in recycleItems" :key="item.id" class="ckb-recycle-row"><div><strong>{{item.title}}</strong><small>{{({document:'文件',project:'项目',note:'笔记',folder:'目录'})[item.kind]}} · 删除于 {{new Date(item.deleted_at).toLocaleString('zh-CN')}} · {{new Date(item.purge_after).toLocaleString('zh-CN')}} 到期</small></div><div class="ckb-recycle-actions"><button class="ckb-button ckb-button-outline" :disabled="!!recycleBusy || !item.can_restore" @click="restoreRecycle(item)">{{recycleBusy===item.id?'处理中…':item.can_restore?'恢复':'已到期'}}</button><button v-if="recycleCanPurge" class="ckb-button ckb-button-outline ckb-delete-button" :disabled="!!recycleBusy" @click="purgeRecycle(item)">彻底删除</button></div></div></div>
        <template #footer><button class="ckb-button" :disabled="recycleLoading || recyclePage<=1" @click="openRecycle(recyclePage-1)">上一页</button><span>{{recyclePage}} / {{Math.max(1,Math.ceil(recycleTotal/50))}}</span><button class="ckb-button" :disabled="recycleLoading || recyclePage*50>=recycleTotal" @click="openRecycle(recyclePage+1)">下一页</button><button class="ckb-button ckb-button-primary" @click="recycleOpen=false">关闭</button></template>
      </el-dialog>
      <el-dialog modal-class="ckb-glass-overlay" v-model="projectEditorOpen" :title="editingProject ? '项目设置' : '创建项目'" width="880px" class="ckb-dialog ckb-project-dialog ckb-reveal-dialog" append-to-body :close-on-click-modal="!projectSaving"><knowledge-glass-surface/><div class="ckb-project-editor"><aside><knowledge-folder-artwork/><span>{{ projectEditorIsCase ? 'EXPERIENCE ARCHIVE' : 'PROJECT ARCHIVE' }}</span><h3>{{ projectForm.name || '每个项目，都有自己的空间。' }}</h3><p>{{ projectEditorIsCase ? '留存项目经验、案例复盘与方法，让下一次研究少走弯路。' : '先记录背景，再让文件、录音与视频各得其所。' }}</p><div><span>01 / 创建空目录</span><span>02 / 组织子目录</span><span>03 / 归档与研究</span></div></aside><form class="ckb-form-grid" @submit.prevent="saveProjectDirectory"><div class="ckb-attribution ckb-form-wide"><span><i aria-hidden="true" class="fa-solid fa-user-shield"></i>{{ editingProject ? '创建人：' + (editingProject.created_by || '历史未采集') : '创建人将自动记录为当前登录账号' }}</span><small>{{ editingProject ? '最后修改：' + (editingProject.modified_by || '历史未采集') : '项目修改会保存操作人和前后内容' }}</small><button v-if="editingProject" type="button" @click="openAudit({project_id: editingProject.id})">项目操作记录 <i class="fa-solid fa-arrow-right" aria-hidden="true"></i></button></div><p v-if="projectError" class="ckb-service-error ckb-form-wide" role="alert">{{ projectError }}</p><label class="ckb-form-wide">项目名称<input v-model="projectForm.name" aria-label="项目名称" maxlength="200" placeholder="例如：AI Agent 行业研究" autofocus></label><label v-if="!projectEditorIsCase" class="ckb-form-wide">所属部门／栏目<output v-if="projectCreationDepartment" aria-label="项目所属部门／栏目">{{departmentLabel(projectCreationDepartment)}}</output><select v-else v-model="projectForm.department" aria-label="项目所属部门／栏目"><option value="">{{editingProject?'待归类':'请选择所属部门／栏目'}}</option><option v-for="item in departmentOptions" :key="item.id" :value="item.id">{{item.label}}</option></select><small>{{projectCreationDepartment ? '从'+departmentLabel(projectCreationDepartment)+'创建，所属部门固定。' : '目录和文件自动继承，阅读权限保持原设置。'}}</small></label><label>行业<input v-model="projectForm.industry" aria-label="项目行业" maxlength="100" placeholder="例如：人工智能"></label><label>项目分类<select v-model="projectForm.category" aria-label="项目分类"><option v-for="category in projectCategoryOptions" :key="category">{{ category }}</option></select><small>{{ projectEditorIsCase ? '案例库分类 · 沉淀可复用经验' : '资料库分类 · 归集研究原始资料与成果' }}</small></label><label>复核状态<select v-model="projectForm.review" aria-label="项目复核状态"><option>待复核</option><option>已复核</option><option>参考资料</option></select></label><label v-if="!projectEditorIsCase">保密等级<select v-model="projectForm.confidentiality" aria-label="项目保密等级" @change="projectForm.confidentiality !== 'internal' && (projectForm.visibility = 'restricted')"><option value="internal">内部</option><option v-if="service.is_admin" value="secret">机密</option></select></label><label v-if="!projectEditorIsCase && projectForm.confidentiality === 'internal'" class="ckb-project-restrict ckb-form-wide"><input type="checkbox" :checked="projectForm.visibility === 'restricted'" @change="projectForm.visibility = $event.target.checked ? 'restricted' : 'members'">项目单独授权</label><label v-if="!projectEditorIsCase && projectForm.visibility === 'restricted' && projectForm.confidentiality === 'internal'" class="ckb-form-wide">指定成员<input v-model="projectForm.readersText" aria-label="项目指定成员" placeholder="多个登录账号用逗号分隔"></label><label class="ckb-form-wide">项目标签<input v-model="projectForm.tagsText" aria-label="项目标签" maxlength="1000" placeholder="行业背景，市场进入，访谈方法"><small>文件自动继承，上传时无需重复填写。</small></label><label class="ckb-form-wide">项目说明<textarea v-model="projectForm.description" aria-label="项目说明" maxlength="10000" rows="3" placeholder="记录项目目标、背景与适用范围。"></textarea></label><button type="submit" hidden></button></form></div><template #footer><button v-if="editingProject?.can_manage" class="ckb-button ckb-project-delete" :disabled="projectSaving" @click="deleteProjectDirectory"><i class="fa-solid fa-trash-can" aria-hidden="true"></i>删除项目</button><button class="ckb-button ckb-button-outline" :disabled="projectSaving" @click="projectEditorOpen = false">取消</button><button class="ckb-button ckb-button-primary" :disabled="projectSaving || !projectForm.name?.trim()" @click="saveProjectDirectory">{{ projectSaving ? '保存中…' : editingProject ? '保存项目设置' : '创建空项目' }}</button></template></el-dialog>
      <el-dialog modal-class="ckb-glass-overlay" v-model="folderEditorOpen" :close-on-click-modal="!folderSaving" :close-on-press-escape="!folderSaving" :show-close="!folderSaving" :title="editingFolder ? '编辑目录' : '新建目录'" width="480px" class="ckb-dialog ckb-folder-dialog ckb-reveal-dialog" append-to-body><knowledge-glass-surface/><div class="ckb-folder-editor-art"><knowledge-folder-artwork/></div><p class="ckb-dialog-intro">{{ activeProject?.name }} / {{ directoryBreadcrumbs.map(folder => folder.name).join(' / ') || '根目录' }}</p><p v-if="folderError" class="ckb-service-error" role="alert">{{ folderError }}</p><form class="ckb-form-grid" @submit.prevent="saveFolder"><label class="ckb-form-wide">目录名称<input v-model="folderName" aria-label="目录名称" maxlength="200" placeholder="例如：录音、笔录、报告" autofocus></label></form><template #footer><button v-if="editingFolder" class="ckb-button ckb-button-outline ckb-delete-button" :disabled="folderSaving" @click="deleteEmptyFolder">删除目录</button><button class="ckb-button ckb-button-outline" :disabled="folderSaving" @click="folderEditorOpen = false">取消</button><button class="ckb-button ckb-button-primary" :disabled="folderSaving || !folderName.trim()" @click="saveFolder">{{ folderSaving ? '保存中…' : editingFolder ? '保存目录' : '创建目录' }}</button></template></el-dialog>
      <el-dialog modal-class="ckb-glass-overlay" v-model="readerOpen" width="94vw" class="ckb-dialog ckb-reader-dialog ckb-workbench-reader" :class="{'ckb-reader-focused':readerFocus,'ckb-reader-media':!!selectedDoc?.media_kind,'ckb-reader-compact':!selectedDoc?.references?.length}" append-to-body :title="displayDocumentTitle(selectedDoc) || '资料阅读'" @closed="!readerOpen && releaseReader()"><knowledge-glass-surface/>
        <template v-if="selectedDoc"><div class="ckb-reader-toolbar"><span>{{ selectedDoc.format || '引用资料' }} · {{ selectedDoc.review || '请核对来源' }} · V{{ selectedDoc.version || 1 }}</span><div><button v-if="selectedDoc.can_history" class="ckb-button ckb-button-outline" @click="showFileVersions(selectedDoc)">历史版本</button><button v-if="selectedDoc.note_id && selectedDoc.can_manage" class="ckb-button ckb-button-outline" @click="editRichNote(selectedDoc.note_id)">编辑笔记</button><button v-if="selectedDoc.has_original" class="ckb-button ckb-button-outline" :disabled="operationPending('download:' + selectedDoc.id) || readerOriginalCode==='pdf_encrypted'" @click="downloadOriginal(selectedDoc)">{{operationPending('download:' + selectedDoc.id) ? downloadPhase(selectedDoc) : (plainOriginal(selectedDoc)?'下载':'下载水印副本')}}</button><button v-if="!selectedDoc.media_kind || selectedDoc.description" class="ckb-button ckb-button-primary" :disabled="busy || !canAsk || selectedDoc.state !== 'ready'" @click="askDocument">{{selectedDoc.media_kind?'根据说明提问':'单独向这份资料提问'}}</button></div></div>
        <div v-if="downloadProgress[selectedDoc.id]" class="ckb-download-progress"><span role="status"><i class="fa-solid fa-circle-notch fa-spin" aria-hidden="true"></i>{{ downloadPhase(selectedDoc) }}</span><time>已等待 {{ downloadProgress[selectedDoc.id].elapsed }} 秒</time><progress v-if="downloadProgress[selectedDoc.id].total_pages" :max="downloadProgress[selectedDoc.id].total_pages" :value="downloadProgress[selectedDoc.id].page" aria-label="水印处理进度"></progress><small>{{plainOriginal(selectedDoc)?'正在接收原文件，完成后会交给浏览器下载。':'正在生成保留原格式的带水印副本，完成后会自动交给浏览器下载。'}}</small></div><div class="ckb-reader-view-tabs" role="group" aria-label="阅读方式"><div class="ckb-reader-locate-tools"><label v-if="!selectedDoc.media_kind || selectedDoc.description?.length > 300"><i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i><input v-model="readerFind" maxlength="500" :aria-label="selectedDoc.media_kind?'查找说明':'搜索解析文字'" :placeholder="selectedDoc.media_kind?'查找文字说明…':'搜索解析文字（含扫描件识别文字）…'" @keydown.enter="findInReader"><button :disabled="locating || readerLoading || !readerFind.trim()" @click="findInReader">{{ locating ? '定位中…' : '查找' }}</button></label><span v-if="readerLocation" role="status">{{ readerLocation.matched ? '已匹配原文' + (readerLocation.page ? ' · 第 ' + readerLocation.page + ' 页' : '') : readerLocation.message }}</span><button :aria-pressed="readerFocus" @click="readerFocus = !readerFocus"><i class="fa-solid fa-expand" aria-hidden="true"></i>{{ readerFocus ? '退出专注' : '专注阅读' }}</button></div><button v-if="!selectedDoc.media_kind" :aria-pressed="readerMode === 'original'" :disabled="!selectedDoc.has_original" @click="readerMode = 'original'"><i class="fa-regular fa-file" aria-hidden="true"></i>完整原件</button><button v-if="!selectedDoc.media_kind" :aria-pressed="readerMode === 'excerpts'" @click="readerMode = 'excerpts'">解析片段<span>{{ readerTotal || selectedDoc.references?.length || 0 }}</span></button><details v-if="selectedDoc.has_original && !plainOriginal(selectedDoc)" class="ckb-reader-policy"><summary><i class="fa-solid fa-shield-halved" aria-hidden="true"></i>下载与预览带账号、时间和追踪标记<span>格式说明</span></summary><p class="ckb-export-note"><i class="fa-solid fa-shield-halved" aria-hidden="true"></i> 下载与预览带账号、时间和追踪标记。Office 与文字保留原格式；Excel 添加背景及打印页脚标记。图片、音视频直接预览与下载原文件，不添加水印。</p></details><small v-if="!selectedDoc.has_original">原件缺失：这份历史资料只有解析片段，尚不能查看完整原件。{{selectedDoc.can_manage?'可补传原件恢复预览。':'请联系资料管理者补传原件。'}}</small><label v-if="!selectedDoc.has_original && selectedDoc.can_manage" class="ckb-restore-original"><span>{{restoringOriginal?'正在补传原件…':'补传原件'}}</span><input type="file" aria-label="补传缺失原件" :disabled="restoringOriginal" :accept="'.'+selectedDoc.format.toLowerCase()" @change="restoreOriginal($event)"></label></div><p v-if="pointsReaderMessage" class="points-reader-status" role="status">{{pointsReaderMessage}}</p><div class="ckb-reader-columns"><div class="ckb-original-pane">
          <div v-if="selectedDoc.media_kind" class="ckb-media-reader"><span class="ckb-media-eyebrow">{{ selectedDoc.media_kind === 'audio' ? 'AUDIO / 录音资料' : 'VIDEO / 视频资料' }}</span><video v-if="readerUrl && selectedDoc.media_kind === 'video'" :key="readerUrl" :src="readerUrl" controls preload="metadata" @error="mediaPlaybackError" @loadstart="mediaPlaybackStatus" @loadeddata="mediaPlaybackStatus" @canplay="mediaPlaybackStatus" @waiting="mediaPlaybackStatus" @stalled="mediaPlaybackStatus" @seeking="mediaPlaybackStatus" @seeked="mediaPlaybackStatus" @playing="mediaPlaybackStatus" @ended="mediaPlaybackStatus"></video><div v-if="selectedDoc.media_kind === 'audio'" class="ckb-audio-art" aria-hidden="true"><i aria-hidden="true" class="fa-solid fa-wave-square"></i></div><audio v-if="readerUrl && selectedDoc.media_kind === 'audio'" :key="readerUrl" :src="readerUrl" controls preload="metadata" @error="mediaPlaybackError" @loadstart="mediaPlaybackStatus" @loadeddata="mediaPlaybackStatus" @canplay="mediaPlaybackStatus" @waiting="mediaPlaybackStatus" @stalled="mediaPlaybackStatus" @seeking="mediaPlaybackStatus" @seeked="mediaPlaybackStatus" @playing="mediaPlaybackStatus" @ended="mediaPlaybackStatus"></audio><p v-if="readerMediaMessage && !readerOriginalError && !readerError" class="ckb-media-loading" role="status" aria-live="polite" aria-atomic="true"><span class="ckb-loading-spinner" aria-hidden="true"></span>{{readerMediaMessage}}</p><p v-if="readerError || readerOriginalError" role="alert">{{ readerError || readerOriginalError }}</p><div v-if="readerOriginalError" class="ckb-media-recovery"><button class="ckb-button ckb-button-primary" :disabled="readerOriginalLoading" @click="retryMediaPlayback">重试播放</button><button class="ckb-button ckb-button-outline" :disabled="operationPending('download:'+selectedDoc.id)" @click="downloadOriginal(selectedDoc)">下载原文件</button></div><h3 v-if="selectedDoc.description">文字说明</h3><pre v-if="selectedDoc.description" ref="mediaDescription"><template v-for="(part,n) in readerParts(selectedDoc.description)" :key="n"><mark v-if="part.match">{{part.text}}</mark><span v-else>{{part.text}}</span></template></pre><p v-if="readerSearchStatus" role="status">{{readerSearchStatus}}</p><p v-if="selectedDoc.description">问答仅依据这段说明，未自动转写音视频内容。</p></div>
          <knowledge-sheet-viewer v-else-if="readerMode==='original' && readerSheet" :key="selectedDoc.id" :document-id="selectedDoc.id" :initial="readerSheet" :fetch-page="apiFetch"/><knowledge-document-viewer ref="nativeReader" @located="readerLocation = $event" :find-text="readerOriginalFind" v-else-if="readerMode === 'original' &amp;&amp; readerBlob" :key="selectedDoc.id + readerTrace" :blob="readerBlob" :format="selectedDoc.format" :identity="service.username + ' · ' + new Date().toLocaleString('zh-CN')" :trace="readerTrace"/><knowledge-pdf-viewer :format="selectedDoc.format" :location="readerLocation" v-else-if="readerMode === 'original' &amp;&amp; readerUrl &amp;&amp; ['PDF','DOC','DOCX','XLS','XLSX','PPT','PPTX'].includes(selectedDoc.format)" :key="selectedDoc.id + readerTrace" :document-id="selectedDoc.id" :first-page="readerUrl" :pages="readerPDFPages" :fetch-page="apiFetch"/>
          <div v-else-if="readerMode === 'original' &amp;&amp; readerUrl" class="ckb-image-reader"><div class="ckb-image-controls"><button @click="readerImageZoom=Math.max(25,readerImageZoom-25)" :disabled="readerImageZoom<=25" aria-label="缩小图片">−</button><span>{{readerImageZoom}}%</span><button @click="readerImageZoom=Math.min(300,readerImageZoom+25)" :disabled="readerImageZoom>=300" aria-label="放大图片">＋</button><button @click="readerImageZoom=100">适应宽度</button></div><div class="ckb-image-canvas"><img :src="readerUrl" :style="{width:readerImageZoom+'%'}" alt="图片原件" @error="imagePreviewError"></div></div>
          <div v-else-if="readerMode === 'original'" class="ckb-original-unavailable"><i :class="readerOriginalLoading ? 'fa-solid fa-circle-notch fa-spin' : 'fa-regular fa-file-lines'" aria-hidden="true"></i><h3>{{ readerOriginalLoading ? '正在展开原件…' : readerOriginalCode==='pdf_encrypted' ? 'PDF 已加密，暂不能预览' : '原件暂时无法预览' }}</h3><p v-if="readerOriginalError" role="alert">{{ readerOriginalError }}</p><p v-else-if="!readerOriginalLoading">{{ ['DOCX','DOC','XLS','XLSX','PPT','PPTX','TXT','MD','CSV','PDF','PNG','JPG','JPEG','WEBP','GIF','BMP'].includes(selectedDoc.format) ? '暂时未能打开原件，请重试。' : selectedDoc.format + ' 暂不支持在线预览，可下载文件查看。' }}</p><button v-if="!readerOriginalLoading &amp;&amp; selectedDoc.has_original &amp;&amp; readerOriginalCode!=='pdf_encrypted'" class="ckb-button ckb-button-primary" :disabled="operationPending('download:' + selectedDoc.id)" @click="downloadOriginal(selectedDoc)">{{plainOriginal(selectedDoc)?'下载原文件':'下载水印副本'}}</button><button v-if="readerOriginalError &amp;&amp; !readerOriginalLoading &amp;&amp; readerOriginalCode!=='pdf_encrypted'" class="ckb-button ckb-button-outline" @click="openDocument(selectedDoc)">重试预览</button></div><div v-else ref="excerptReader" class="ckb-source-reader"><p class="ckb-excerpt-notice">解析片段是可检索文字，可能合并多页、存在重叠，或缺少图片和识别失败的内容，不能替代完整原件。</p><p v-if="readerLoading">正在加载解析文字…</p><p v-if="readerExcerptError" role="alert">{{ readerExcerptError }}</p><p v-if="readerSearchStatus" role="status">{{ readerSearchStatus }}</p><div v-if="readerMatches.length" class="ckb-excerpt-navigation"><button @click="moveReaderMatch(-1)">上一处</button><span>{{readerSearchIndex+1}} / {{readerMatches.length}} 个命中片段</span><button @click="moveReaderMatch(1)">下一处</button></div><p v-if="!readerLoading &amp;&amp; !selectedDoc.references?.length">暂无可展示的解析文字。{{ !selectedDoc.has_original ? '请联系资料管理者补传原件并重新索引。' : readerOriginalCode==='pdf_encrypted' ? '请提供已解除打开密码的 PDF 后重新索引。' : '可先查看完整原件，处理失败时请重试索引。' }}</p><section v-for="(reference,index) in selectedDoc.references" :key="index" :class="{'ckb-reader-hit':referenceMatches(reference)}"><div class="ckb-citation-heading">片段 {{ reference.id }}<span v-if="reference.pages?.length"> · 来源第 {{reference.pages.join('、')}} 页</span><button v-if="selectedDoc.has_original &amp;&amp; reference.pages?.length" @click="locateReference(reference)">查看对应原文页</button></div><pre><template v-for="(part,n) in readerParts(reference.text)" :key="n"><mark v-if="part.match">{{part.text}}</mark><span v-else>{{part.text}}</span></template></pre></section><p>{{readerExcerptCountLabel}}</p><button v-if="readerHasMore || readerTotal > (selectedDoc.references?.length || 0)" class="ckb-button ckb-button-outline" :disabled="readerLoading || locating" @click="morePreview">加载后续解析片段</button></div>
        </div><aside class="ckb-reader-question"><h3><i class="fa-solid fa-list-check" aria-hidden="true"></i>{{selectedDoc.media_kind?'资料信息':'阅读与核对'}}</h3><p v-if="selectedDoc.media_kind" class="ckb-media-info">{{sizeLabel(selectedDoc.size||0)}} · {{selectedDoc.uploaded_by||selectedDoc.owner}}<br>{{selectedDoc.created_at?new Date(selectedDoc.created_at).toLocaleString('zh-CN'):''}}</p><p class="ckb-reader-source-status">{{ selectedDoc.status_message || '点击引用可核对依据。' }}</p><div v-if="selectedDoc.tags?.length || (itemDepartment(selectedDoc) &amp;&amp; !caseCategories.includes(selectedDoc.category))" class="ckb-doc-tags"><span v-if="itemDepartment(selectedDoc) &amp;&amp; !caseCategories.includes(selectedDoc.category)">{{departmentLabel(itemDepartment(selectedDoc))}}</span><span v-for="tag in selectedDoc.tags" :key="tag"># {{ tag }}</span></div><p v-if="!selectedDoc.media_kind">{{readerContextHint}}</p>
          <div v-if="!selectedDoc.media_kind && selectedDoc.references?.length && readerUrl" class="ckb-reader-evidence"><strong>解析片段</strong><p class="ckb-excerpt-notice">片段数不等于原文页数；图片和版式请查看完整原件。</p><details v-for="reference in selectedDoc.references" :key="reference.id"><summary>片段 {{ reference.id }}<span v-if="reference.pages?.length"> · 第 {{ reference.pages.join('、') }} 页</span></summary><button @click="showReference(reference)">查看解析片段</button><button v-if="reference.pages?.length" @click="locateReference(reference)">查看对应原文页</button><pre>{{ reference.text }}</pre></details><button v-if="readerTotal > selectedDoc.references.length" :disabled="readerLoading" @click="morePreview">加载更多片段</button></div>
          <div v-if="!selectedDoc.media_kind && messages.length" class="ckb-reader-last-answer"><strong>最近的回答</strong><template v-for="(message, index) in messages.slice(-2)" :key="index"><p v-if="message.role === 'user'">{{ message.text }}</p><pre v-else>{{ message.text || answerStatus }}<span v-if="message.error">{{ message.error }}</span></pre></template></div>
          <div v-if="!selectedDoc.media_kind || selectedDoc.description" class="ckb-reader-ask"><label for="ckb-reader-question-input">{{selectedDoc.media_kind?'根据文字说明提问':'基于这份资料提问'}}</label><textarea id="ckb-reader-question-input" v-model="draft" maxlength="1500" :disabled="busy || selectedDoc.state !== 'ready'" :placeholder="selectedDoc.media_kind?'仅根据人工填写的说明回答，未自动转写音视频。':'就这份原件提问，例如：哪些结论仍需复核？'"></textarea><button class="ckb-button ckb-button-primary" :disabled="busy || !draft.trim() || selectedDoc.state !== 'ready'" @click="askWhileReading">{{ busy ? answerStatus || '正在回答…' : (selectedDoc.media_kind?'依据文字说明回答':'依据这份资料回答') }}</button></div>
          <div v-if="selectedDoc.media_kind && !selectedDoc.description" class="ckb-media-empty"><p>暂未填写文字说明。当前支持播放与下载，补充说明后可根据说明提问。</p><button v-if="selectedDoc.can_manage" class="ckb-button ckb-button-outline" :disabled="uploadBusy" @click="editDocument(selectedDoc)">补充说明</button></div>
        </aside></div></template>
      </el-dialog>
      <el-dialog modal-class="ckb-glass-overlay" v-model="auditOpen" title="操作记录" width="850px" class="ckb-dialog ckb-audit-dialog" append-to-body><knowledge-glass-surface/><p class="ckb-export-note">仅显示最近 {{auditRetentionDays}} 天的操作记录，到期自动清理。项目/文件管理者可查看对应记录，管理员可查看全部并删除记录；删除记录不会删除资料。</p><p v-if="auditError" class="ckb-service-error" role="alert">{{ auditError }}</p><div class="ckb-audit-list" :aria-busy="auditLoading"><article v-for="event in auditEvents" :key="event.id"><header><span><i class="fa-solid fa-fingerprint" aria-hidden="true"></i><strong>{{ auditAction(event.action) }}</strong></span><time>{{ new Date(event.created_at).toLocaleString('zh-CN') }}</time><button v-if="auditCanDelete" class="ckb-audit-delete" :disabled="!!auditDeleting" :aria-label="'删除操作记录：'+auditAction(event.action)" @click="deleteAuditEvent(event)">{{auditDeleting===event.id?'删除中…':'删除记录'}}</button></header><p>{{ event.target_name }}<b>{{ event.actor_username }}</b></p><details v-if="Object.keys(event.changes || {}).length"><summary>查看前后内容 · {{ Object.keys(event.changes).length }} 项</summary><dl v-for="(change, field) in event.changes" :key="field"><dt>{{ auditField(field) }}</dt><dd><small>修改前</small><pre>{{ auditValue(change.before) }}</pre></dd><dd><small>修改后</small><pre>{{ auditValue(change.after) }}</pre></dd></dl></details><p v-if="event.details?.trace_id" class="ckb-audit-trace">追踪编号 {{ event.details.trace_id }}</p><p v-if="event.details?.reason">{{ event.details.reason }}</p></article><p v-if="!auditError && !auditEvents.length">{{ auditLoading ? '正在加载记录…' : '暂无记录，历史操作不会补造。' }}</p></div><template #footer><span class="ckb-audit-count">共 {{ auditTotal }} 条 · 第 {{ auditPage }} 页</span><button class="ckb-button ckb-button-outline" :disabled="auditLoading || auditPage <= 1" @click="auditPage--; loadAudit()">上一页</button><button class="ckb-button ckb-button-outline" :disabled="auditLoading || auditPage * 30 >= auditTotal" @click="auditPage++; loadAudit()">下一页</button><button class="ckb-button ckb-button-primary" @click="auditOpen = false">关闭</button></template></el-dialog>
      <button v-if="(uploadBusy || uploadResults.length) && !uploadOpen" class="ckb-upload-tray" @click="uploadOpen=true" :aria-label="uploadBusy?'查看正在上传的文件':'查看上传结果'"><i class="fa-solid fa-cloud-arrow-up" aria-hidden="true"></i>{{uploadBusy?(uploadCurrent?.state||'正在上传'):'上传已结束'}} · {{uploadBusy?'查看进度':'查看结果'}}</button>
      <el-dialog modal-class="ckb-glass-overlay" v-model="uploadOpen" :title="reuploadContext ? (reuploadContext.restore_original?'补传原件':'重新上传到原位置') : quickCapture ? '随手记录一份经验' : '上传文件'" width="680px" class="ckb-dialog" append-to-body :close-on-click-modal="!uploadBusy" :show-close="true" :close-on-press-escape="true"><knowledge-glass-surface/>
        <section class="ckb-upload-destination" aria-label="文件保存位置"><span>{{ uploadResults.some(item=>item.id) ? '已保存到' : '将保存到' }}</span><strong>{{ uploadDestinationLabel }}</strong><small v-if="reuploadContext">文件名：{{reuploadContext.title}} · 按原位置归档</small></section><p v-if="uploadError" class="ckb-service-error" role="alert">{{ uploadError }}</p>
        <p v-if="!uploadResults.length" class="ckb-dialog-intro">文档与图片自动解析并建立检索索引。根目录音视频需填写文字说明；项目内可先归档、播放和下载，填写说明后仅检索说明，不自动转写。</p><p v-if="uploadResults.length && !uploadBusy" class="ckb-upload-summary" role="status">上传结果：{{ uploadSummary }}</p>
        <p v-if="reuploadContext && reuploadContext.title.toLowerCase().endsWith('.pdf')" class="ckb-export-note">如果原文件加密，请选择已解密的 PDF；重新上传同一加密文件仍可能失败。</p><p v-if="reuploadContext" class="ckb-upload-inheritance">{{reuploadContext.restore_original?'补传后保留原记录与目录，并重新建立索引。':'新文件按原名称保存到原项目与目录，作为新版本；旧失败记录保留，可移入回收站。内容未改变时请直接重试处理。'}}</p><fieldset v-if="!uploadResults.length || uploadBusy" :disabled="uploadBusy" class="ckb-upload-fields"><div v-if="!quickCapture" class="ckb-form-grid ckb-upload-target"><label v-if="!reuploadContext">上传位置<select v-model="uploadTargetProjectId" @change="setUploadTarget()" aria-label="上传位置"><option value="">根目录（独立文件）</option><option v-for="project in uploadTargetProjects" :key="project.id" :value="project.id">{{ project.name }}</option></select></label><label v-if="currentCollection!=='experience'" :class="{'ckb-form-wide':!uploadTargetProjectId}">所属部门／栏目<output v-if="uploadTargetProjectId || reuploadContext" aria-label="上传所属部门／栏目">{{departmentLabel(uploadForm.department)}}</output><select v-else v-model="uploadForm.department" aria-label="上传所属部门／栏目"><option value="">{{uploadTargetProjectId||reuploadContext?'待归类':'请选择所属部门／栏目'}}</option><option v-for="item in departmentOptions" :key="item.id" :value="item.id">{{item.label}}</option></select><small v-if="uploadTargetProjectId">跟随所选项目，阅读权限保持原设置。</small></label><label v-if="uploadTargetProjectId && !reuploadContext">子目录<select v-model="uploadTargetFolderId" aria-label="上传子目录"><option value="">项目根目录</option><option v-for="folder in projectFolders.filter(f => f.project_id === uploadTargetProjectId)" :key="folder.id" :value="folder.id">{{ folderLabel(folder) }}</option></select></label><div class="ckb-upload-inheritance ckb-form-wide"><i class="fa-solid fa-shield-halved" aria-hidden="true"></i><span>{{ uploadTargetProject ? '继承项目的行业、标签、分类与权限：' + (uploadTargetProject.confidentiality !== 'internal' ? '机密，仅管理员可读' : uploadTargetProject.visibility === 'members' ? '内部，所有正常账号可读' : '内部，仅归属人、管理员与指定成员可读') : (currentCollection==='experience'?'经验沉淀对所有正常成员可读。':'根目录独立文件默认内部，所有正常账号可读；上传后可在文件设置中调整。') }}</span></div></div><div v-if="quickCapture" class="ckb-capture-context"><p>先留下现场，稍后整理。保存到你自己的「随手记录 · 待整理」，仅参与经验沉淀检索。文字会生成可检索笔记，附件保留原件，也可以只写文字。</p><label>经验名称<input v-model="captureTitle" maxlength="160" placeholder="例如：客户访谈中的三个追问方法"></label><label>适用场景<input v-model="captureScene" maxlength="300" placeholder="这份记录适用于什么情况？"></label><label>可复用做法<textarea v-model="captureMethod" maxlength="3000" rows="3" placeholder="记录做法、收获或需要留意的地方。"></textarea></label></div><label class="ckb-file-drop ckb-file-drop-large" @dragover.prevent @drop.prevent="droppedFiles"><i class="fa-solid fa-cloud-arrow-up" aria-hidden="true"></i><strong>选择或拖入文档、照片、手稿、录音与视频</strong><input type="file" :multiple="!reuploadContext" accept=".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.md,.jpg,.jpeg,.png,.mp3,.wav,.m4a,.ogg,.flac,.mp4,.webm" aria-label="选择上传资料" @change="chooseFiles"><small>文档与图片 ≤ 32 MB · 音视频 ≤ 128 MB<br>同名同内容自动另存副本；同名不同内容保留 V1、V2 等历史版本</small></label><div class="ckb-form-grid"><label class="ckb-form-wide">{{uploadDescriptionRequired?'文件说明（必填）':'文件说明（可选）'}}<small v-if="uploadDescriptionRequired">根目录音视频需说明内容；问答只检索说明，不自动转写。</small><textarea :required="uploadDescriptionRequired" :aria-required="uploadDescriptionRequired" aria-label="文字说明" v-model="uploadForm.description" maxlength="10000" rows="3" placeholder="补充这批文件的背景或内容。音视频填写后可检索此说明，不自动转写。"></textarea></label></div></fieldset>
        <div v-if="uploadResults.some(item=>item.id)" class="ckb-upload-points" role="status"><p>文件保存后，仍需完成入库并按积分规则判断；上传成功不等于积分已到账。是否获得奖励及具体原因可在积分中心查看。</p><button type="button" :disabled="uploadBusy" @click="$emit('open-points')">查看积分处理结果</button><small v-if="uploadBusy">传输期间请留在本页，完成后可查看积分。</small></div><ul class="ckb-upload-list"><li v-for="(file, index) in stagedFiles" :key="index">{{ file.name }} <small>{{ sizeLabel(file.size) }}</small></li></ul><p v-if="uploadBusy" class="ckb-upload-hint">可收起窗口继续在本页操作；刷新或关闭网页会中断上传。传输完成后，仍需等待服务器确认保存。</p><ul class="ckb-upload-results" aria-live="polite"><li v-for="(item, index) in uploadDisplayResults" :key="index"><strong>{{ item.name }}</strong><p v-if="item.notice" class="ckb-upload-rename-notice" role="status">{{item.notice}}</p><small v-if="item.document" class="ckb-upload-result-path">{{documentLocationLabel(item.document)}} · V{{item.document.version}}</small><button v-if="item.document?.can_read" class="ckb-upload-result-open" :disabled="uploadBusy" @click="openUploadedDocument(item)">查看本次上传文件</button><span :data-state="item.phase">{{ item.state }}</span><div v-if="item.phase==='transferring' || item.phase==='saving'" class="ckb-upload-progress"><progress :value="item.percent===null?undefined:item.percent" max="100" :aria-label="item.saving?'文件传输已完成，等待服务器保存':'文件传输进度'"></progress><span>{{item.saving?'传输完成，保存中':item.percent===null?'传输中':item.percent+'%'}} · {{uploadProgressText(item)}}</span></div><small v-else-if="item.detail">{{item.detail}}</small><knowledge-failure-actions :delete-busy="operationPending('delete:'+item.id)" v-if="item.document" :doc="item.document" :retry-busy="operationPending('retry:'+item.id)" @retry="retryDocument" @reupload="startReupload" @remove="deleteDocument" @edit-note="editRichNote" @details="showFailureDetails"/><button v-if="!item.id && item.phase==='upload_failed'" class="ckb-delete-button" :disabled="uploadBusy" @click="discardUploadResult(item)">放弃上传</button></li></ul>
        <input ref="replacementUploadInput" type="file" hidden :multiple="!reuploadContext" aria-label="重新选择上传文件" @change="chooseFiles"><template #footer><template v-if="uploadResults.length && !uploadBusy"><button v-if="stagedFiles.length" class="ckb-button ckb-button-outline" @click="$refs.replacementUploadInput.click()">重新选择文件</button><button v-if="stagedFiles.length" class="ckb-button ckb-button-outline" @click="uploadFiles">重试上传失败文件</button> <button v-if="!reuploadContext" class="ckb-button ckb-button-outline" @click="startUpload">继续上传</button> <button class="ckb-button ckb-button-primary" @click="viewUploaded">{{ uploadResults.some(item => item.id) ? (reuploadContext ? '打开所在目录' : '完成，查看资料') : '返回资料库' }}</button></template><template v-else><template v-if="uploadBusy"><button class="ckb-button ckb-button-outline" @click="minimizeUpload">收起，继续操作</button><button class="ckb-button ckb-button-outline" :disabled="uploadStopped || (uploadCurrent?.saving && stagedFiles.length===1)" @click="cancelUpload">{{uploadStopped?'正在停止后续上传':uploadCurrent?.saving?'停止后续文件':'停止上传'}}</button></template><button v-else class="ckb-button ckb-button-outline" @click="uploadOpen = false">取消</button> <button class="ckb-button ckb-button-primary" :disabled="uploadBusy || (quickCapture ? !captureTitle.trim() : !stagedFiles.length) || (uploadDescriptionRequired && !uploadForm.description.trim())" @click="uploadFiles">{{ uploadBusy ? '正在上传，请稍候…' : '上传并归档' }}</button></template></template>
      </el-dialog>
      <teleport to="body"><div v-if="fileContext" ref="fileContextMenu" class="ckb-file-context-menu" role="menu" aria-label="文件操作" :style="{left:fileContext.x+'px',top:fileContext.y+'px'}" @keydown="fileContextKey" @contextmenu.prevent><template v-if="fileContext.doc"><button role="menuitem" :disabled="!canClipboardDocument(fileContext.doc)" @click="putFileClipboard(fileContext.doc,'copy')">复制<kbd>Ctrl+C</kbd></button><button role="menuitem" :disabled="!canClipboardDocument(fileContext.doc)" @click="putFileClipboard(fileContext.doc,'cut')">剪切<kbd>Ctrl+X</kbd></button><button v-if="fileContext.doc.can_history" role="menuitem" @click="showFileVersions(fileContext.doc)">历史版本</button></template><button role="menuitem" :disabled="!canPasteFiles" @click="pasteFile">{{clipboardBusy?'粘贴中…':'粘贴到当前目录'}}<kbd>Ctrl+V</kbd></button></div></teleport>
      <el-dialog modal-class="ckb-glass-overlay" v-model="versionOpen" title="历史版本" width="640px" class="ckb-dialog" append-to-body><knowledge-glass-surface/><p>{{versionTitle}} · 主列表显示最新版本，旧原件仍保留。</p><p v-if="versionLoading" role="status">正在加载版本…</p><p v-if="versionError" role="alert" class="ckb-service-error">{{versionError}}</p><div class="ckb-file-versions"><article v-for="doc in versionRows" :key="doc.id"><div><strong>{{displayDocumentTitle(doc)}}</strong><small>{{doc.is_latest?'最新版本 · ':''}}{{new Date(doc.created_at).toLocaleString('zh-CN')}} · {{doc.uploaded_by || doc.owner}}</small></div><button class="ckb-button ckb-button-outline" @click="versionOpen=false;openDocument(doc)">查看</button><button v-if="doc.has_original" class="ckb-button ckb-button-outline" :disabled="operationPending('download:'+doc.id)" @click="downloadOriginal(doc)">下载</button></article></div><template #footer><button class="ckb-button ckb-button-primary" @click="versionOpen=false">关闭</button></template></el-dialog>
      <el-dialog modal-class="ckb-glass-overlay" v-model="moveOpen" title="移动文件" width="600px" class="ckb-dialog" append-to-body :close-on-click-modal="!moveBusy" :show-close="!moveBusy" :close-on-press-escape="!moveBusy"><knowledge-glass-surface/><p>《{{ moveDoc?.title }}》及同名历史版本将一起移动，原件和版本记录保留。</p><fieldset :disabled="moveBusy" class="ckb-upload-fields"><div class="ckb-form-grid"><label class="ckb-form-wide">目标位置<select v-model="moveProjectId" @change="moveFolderId = ''; moveError = ''" aria-label="移动目标位置"><option value="">根目录（独立文件）</option><option v-for="project in moveTargetProjects" :key="project.id" :value="project.id">{{ project.name }}</option></select></label><label v-if="moveProjectId" class="ckb-form-wide">子目录<select v-model="moveFolderId" aria-label="移动目标子目录"><option value="">项目根目录</option><option v-for="folder in projectFolders.filter(f => f.project_id === moveProjectId)" :key="folder.id" :value="folder.id">{{ folderLabel(folder) }}</option></select></label></div></fieldset><p class="ckb-export-note">{{ moveProjectId ? '下一步会显示目标项目权限；确认后继承项目属性和访问权限。' : '移回根目录保留现有保密等级和访问权限，不自动改成共享。' }}</p><p v-if="moveError" role="alert" class="ckb-service-error">{{ moveError }}</p><template #footer><button class="ckb-button ckb-button-outline" :disabled="moveBusy" @click="moveOpen = false">取消</button><button class="ckb-button ckb-button-primary" :disabled="moveBusy" @click="moveDocument">{{ moveBusy ? '正在处理…' : '查看移动与权限变化' }}</button></template></el-dialog>
      <el-dialog modal-class="ckb-glass-overlay" v-model="metadataOpen" title="文件设置" width="680px" class="ckb-dialog ckb-reveal-dialog" append-to-body><knowledge-glass-surface/><div class="ckb-file-editor-hero" :class="'kind-' + fileAppearance(editingDoc || {})"><knowledge-file-artwork :format="editingDoc?.format" :kind="fileAppearance(editingDoc || {})" :media-kind="editingDoc?.media_kind"/><div><strong>{{ editingDoc?.title }}</strong><small>{{ editingDoc?.project }} · {{ editingDoc?.format }} · {{ sizeLabel(editingDoc?.size || 0) }}</small></div></div><div class="ckb-attribution"><span>实际上传人：{{ editingDoc?.uploaded_by || '历史未采集' }}</span><small>最后修改：{{ editingDoc?.modified_by || '历史未采集' }}</small><button v-if="editingDoc?.id" @click="openAudit({document_id: editingDoc.id})">文件操作记录 <i class="fa-solid fa-arrow-right" aria-hidden="true"></i></button></div><div class="ckb-form-grid"><label class="ckb-form-wide">文件名称<input v-model="uploadForm.title" aria-label="文件名称" maxlength="255"></label><label v-if="editingDoc?.knowledge_project_id" class="ckb-form-wide">归档目录<select v-model="uploadForm.folder_id" aria-label="归档目录"><option value="">项目根目录</option><option v-for="folder in projectFolders.filter(item => item.project_id === editingDoc.knowledge_project_id)" :key="folder.id" :value="folder.id">{{ folderLabel(folder) }}</option></select></label><template v-if="!editingDoc?.inherits_project">
<label v-if="!caseCategories.includes(editingDoc?.category)">所属部门／栏目<output v-if="editingDoc?.knowledge_project_id" aria-label="文件所属部门／栏目">{{departmentLabel(uploadForm.department)}}</output><select v-else v-model="uploadForm.department" aria-label="文件所属部门／栏目"><option value="">待归类</option><option v-for="item in departmentOptions" :key="item.id" :value="item.id">{{item.label}}</option></select></label><label>归档位置<input aria-label="所属项目" :value="editingDoc?.is_root ? '根目录 · 独立文件' : uploadForm.project" disabled maxlength="200" placeholder="例如：新能源汽车尽调"></label>
<label>行业<input aria-label="行业" v-model="uploadForm.industry" maxlength="100" placeholder="例如：汽车与出行"></label>
<label>资料分类<select aria-label="资料分类" v-model="uploadForm.category"><option v-for="item in metadataCategoryOptions" :key="item">{{ item }}</option></select></label>
<label>复核状态<select aria-label="复核状态" v-model="uploadForm.review"><option>待复核</option><option>已复核</option><option>参考资料</option></select></label>
<template v-if="!caseCategories.includes(editingDoc?.category)"><label>保密等级<select aria-label="保密等级" v-model="uploadForm.confidentiality" @change="syncConfidentiality"><option value="internal">内部</option><option v-if="service.is_admin" value="secret">机密</option></select><small>普通账号默认可用，仅可读取内部资料；机密仅管理员可用。</small></label>
<div class="ckb-acl-summary"><i aria-hidden="true" class="fa-solid fa-shield-halved"></i><span>{{ uploadForm.confidentiality === 'internal' && uploadForm.visibility === 'members' ? '正常账号默认可读' : uploadForm.confidentiality !== 'internal' ? '仅管理员可读，普通账号不能申请访问' : '仅创建人、管理员及指定成员可读；其他成员可申请授权' }}</span><label v-if="uploadForm.confidentiality === 'internal'" class="ckb-restrict-toggle"><input type="checkbox" :checked="uploadForm.visibility === 'restricted'" @change="uploadForm.visibility = $event.target.checked ? 'restricted' : 'members'">内部资料也单独授权</label></div>
<label v-if="uploadForm.visibility === 'restricted' && uploadForm.confidentiality === 'internal'" class="ckb-form-wide">指定成员账号<input aria-label="指定成员账号" v-model="uploadForm.readersText" maxlength="10000" placeholder="系统登录账号，多个账号用逗号分隔；留空则仅自己和管理员可见"><small>指定成员须为正常账号；此授权仅适用于内部资料。</small></label>
</template><p v-else class="ckb-form-wide">经验沉淀对所有正常企业成员可读，修改和删除仍由创建者或管理员操作。</p><label class="ckb-form-wide">自定义标签<input aria-label="自定义标签" v-model="uploadForm.tagsText" maxlength="1000" placeholder="逗号分隔，最多 20 个标签"><span class="ckb-doc-tags"><span v-for="tag in formTags" :key="tag"># {{ tag }}</span></span></label></template><div v-else class="ckb-upload-inheritance ckb-form-wide"><i class="fa-solid fa-link" aria-hidden="true"></i><span>部门／栏目、行业、标签、分类与权限跟随项目设置。</span></div><label class="ckb-form-wide">文字说明<textarea aria-label="文字说明" v-model="uploadForm.description" maxlength="10000" rows="3"></textarea><small v-if="editingDoc?.media_kind">更新说明、项目、行业或标签后，会重新索引说明；原件保持不变。</small></label>
</div><p>文件名、归档目录和说明可随时调整。项目属性请在项目设置中修改。旧版本保留，可分别管理。</p>
        <template #footer><button v-if="editingDoc && canMoveDocument(editingDoc)" class="ckb-button ckb-button-outline" @click="startMove(editingDoc)">移动文件</button><button class="ckb-button ckb-button-outline ckb-delete-button" :disabled="operationPending('delete:' + editingDoc?.id)" @click="deleteDocument(editingDoc)">{{operationPending('delete:' + editingDoc?.id) ? '删除中…' : '删除资料'}}</button><button class="ckb-button ckb-button-primary" :disabled="operationPending('save:' + editingDoc?.id)" @click="saveMetadata">{{operationPending('save:' + editingDoc?.id) ? '保存中…' : '保存修改'}}</button></template>
      </el-dialog>
      <el-dialog modal-class="ckb-glass-overlay" v-model="requestCenterOpen" :title="service.is_admin ? '权限审批' : '我的权限申请'" width="760px" class="ckb-dialog ckb-request-dialog" append-to-body><knowledge-glass-surface/>
        <p class="ckb-dialog-intro">{{ service.is_admin ? '所有管理员共享审批列表；任一管理员处理后，结果会同步。批准后阅读、下载和 AI 问答权限同时生效。' : '可在这里查看受限资料的申请进度。' }}</p>
        <p v-if="accessError" class="ckb-service-error" role="alert">{{accessError}} <button @click="loadAccessRequests">重试读取申请</button></p><div class="ckb-request-list" :aria-busy="accessLoading"><article v-for="request in accessRequests" :key="request.id"><div><strong>{{ request.document_title }}</strong><span>{{ request.confidentiality_label || '内部' }} · {{ request.requester_username }}</span><p>{{ request.reason }}</p><small>{{ request.created_at ? new Date(request.created_at).toLocaleString('zh-CN') : '' }}<template v-if="request.decision_note"> · 处理说明：{{ request.decision_note }}</template></small></div><aside><b :data-status="request.status">{{ requestStatusLabel(request.status) }}</b><template v-if="service.is_admin && request.status === 'pending'"><button class="ckb-button ckb-button-primary" :disabled="operationPending('decision:' + request.id)" @click="decideAccess(request, 'approved')">批准</button><button class="ckb-button ckb-button-outline" :disabled="operationPending('decision:' + request.id)" @click="decideAccess(request, 'rejected')">拒绝</button></template></aside></article><p v-if="!accessError && !accessRequests.length" class="ckb-home-empty">{{ accessLoading ? '正在加载…' : '暂无权限申请。' }}</p></div>
        <template #footer><button class="ckb-button ckb-button-primary" @click="requestCenterOpen = false">关闭</button></template>
      </el-dialog>
    </div>`
};
