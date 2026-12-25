/* Session-local selector for the personal-library RAG scope. */
(function(root){
'use strict';

async function read(path,query,signal){
  const response=await fetch('/api/platform/knowledge/'+path+'?'+query,{
    signal,headers:{'X-Xueya-Token':root.XueyaPlatform.token}
  });
  const result=await response.json();
  if(!response.ok||!result.ok)throw new Error('无法读取资料，请刷新后重试。');
  return result;
}

async function open({scope,onApply,startsNewChat=false,escape:e}){
  if(document.querySelector('#libraryChatScope'))return;
  const opener=document.activeElement;
  const controller=new AbortController();
  const dialog=document.createElement('dialog');
  dialog.id='libraryChatScope';
  dialog.className='editor-dialog library-chat-scope';
  dialog.setAttribute('aria-labelledby','libraryChatScopeTitle');
  dialog.innerHTML=`<form class="library-chat-scope-form">
    <header><h2 id="libraryChatScopeTitle">选择资料范围</h2><button type="button" class="subtle-button" data-close-scope aria-label="关闭">×</button></header>
    <label class="form-field">检索方式<select name="mode"><option value="auto">自动</option><option value="libraries">指定资料库</option><option value="files">指定文件</option></select></label>
    <div class="library-chat-scope-choices" aria-label="可选资料"></div>
    <p class="library-chat-scope-status" role="status"></p>
    <footer>${startsNewChat?'<small>变更范围会开启新对话。</small>':''}<button type="submit" class="button button-blue">应用范围</button></footer>
  </form>`;
  document.body.append(dialog);
  const form=dialog.querySelector('form'),mode=form.elements.mode;
  const choices=dialog.querySelector('.library-chat-scope-choices');
  const status=dialog.querySelector('.library-chat-scope-status');
  const selectedLibraries=new Set(scope?.libraryIds||[]);
  const selectedFiles=new Map((scope?.files||[]).map(file=>[JSON.stringify([file.libraryId,file.documentId]),file]));
  let bases=[];
  let loadFailed=false;
  let renderId=0;
  const fileCache=new Map();
  mode.value=scope?.mode||'auto';

  async function filesInto(detail,base,revision){
    const list=detail.querySelector('.library-chat-scope-files');
    list.textContent='正在读取文件…';
    try{
      if(!fileCache.has(base.id))fileCache.set(base.id,read('catalog',new URLSearchParams({courseId:base.courseId||base.id}),controller.signal));
      const result=await fileCache.get(base.id);
      if(revision!==renderId||!list.isConnected)return;
      const documents=(result.documents||[]).filter(doc=>!doc.archived&&doc.sourceCount>0&&doc.reviewReady!==false&&!doc.review?.pendingPages?.length&&doc.originalAvailable!==false);
      list.innerHTML=documents.length?documents.map(doc=>{
        const key=JSON.stringify([base.id,doc.id]);
        return `<label><input type="checkbox" data-file="${e(key)}" ${selectedFiles.has(key)?'checked':''}> ${e(doc.name)}</label>`;
      }).join(''):'<p>暂无可问答文件。</p>';
    }catch{
      fileCache.delete(base.id);
      if(list.isConnected)list.textContent='无法读取文件，收起后可重试。';
      delete detail.dataset.loaded;
    }
  }

  function draw(){
    const revision=++renderId;
    status.textContent='';
    if(mode.value==='auto'){
      choices.textContent='由 AI 按问题决定是否查找资料。';
      return;
    }
    if(!bases.length){
      choices.textContent=loadFailed?'无法加载资料库。':'还没有可选资料库。';
      return;
    }
    if(mode.value==='libraries'){
      choices.innerHTML=bases.map(base=>`<label><input type="checkbox" data-library="${e(base.id)}" ${selectedLibraries.has(base.id)?'checked':''}> ${e(base.name)} <small>${Number(base.documentCount)||0} 份</small></label>`).join('');
      return;
    }
    choices.innerHTML=bases.map(base=>`<details data-base="${e(base.id)}"><summary>${e(base.name)} <small>${Number(base.documentCount)||0} 份</small></summary><div class="library-chat-scope-files"></div></details>`).join('');
    for(const detail of choices.querySelectorAll('details')){
      const base=bases.find(item=>item.id===detail.dataset.base);
      detail.addEventListener('toggle',()=>{
        if(!detail.open||detail.dataset.loaded)return;
        detail.dataset.loaded='true';
        void filesInto(detail,base,revision);
      });
      if([...selectedFiles.values()].some(file=>file.libraryId===base.id))detail.open=true;
    }
  }

  form.addEventListener('change',event=>{
    const input=event.target;
    if(input===mode){draw();return;}
    if(input.dataset.library){
      if(input.checked)selectedLibraries.add(input.dataset.library);
      else selectedLibraries.delete(input.dataset.library);
    }
    if(input.dataset.file){
      if(input.checked){
        const [libraryId,documentId]=JSON.parse(input.dataset.file);
        selectedFiles.set(input.dataset.file,{libraryId,documentId});
      }else selectedFiles.delete(input.dataset.file);
    }
  });
  form.addEventListener('submit',event=>{
    event.preventDefault();
    const allowed=new Set(bases.map(base=>base.id));
    const libraryIds=[...selectedLibraries].filter(id=>allowed.has(id));
    const files=[...selectedFiles.values()].filter(file=>allowed.has(file.libraryId));
    if(mode.value==='libraries'&&(!libraryIds.length||libraryIds.length>12)){
      status.textContent='请选择 1–12 个资料库。';return;
    }
    if(mode.value==='files'&&(!files.length||files.length>100||new Set(files.map(file=>file.libraryId)).size>12)){
      status.textContent='请选择 1–100 份文件，最多来自 12 个资料库。';return;
    }
    const next=mode.value==='libraries'?{mode:'libraries',libraryIds}:mode.value==='files'?{mode:'files',files}:{mode:'auto'};
    dialog.close();
    onApply(next);
  });
  dialog.querySelector('[data-close-scope]').onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>{controller.abort();dialog.remove();opener?.focus({preventScroll:true});},{once:true});
  dialog.showModal();
  status.textContent='正在读取资料库…';
  try{
    const result=await read('bases','independent=1',controller.signal);
    bases=result.bases||[];
  }catch{loadFailed=true;}
  if(!controller.signal.aborted)draw();
}

root.XueyaLibraryChatScope={open};
})(window);
