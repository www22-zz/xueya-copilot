/* Agent boundary for the UI: resolve passages and show explicit generation failures. */
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory(require('../../../shared/learning.js'),require('../../../shared/contracts/index.js'),require('../../../shared/agent/sse.js'),require('../../../shared/agent/context.js'),require('../../../shared/agent/tasks.js'));else root.XueyaChat=factory(root.XueyaLearning,root.XueyaContracts,root.XueyaSSE,root.XueyaContext,root.XueyaTasks);})(typeof globalThis!=='undefined'?globalThis:this,function(L,C,SSE,Context,Tasks){
  'use strict';

  /* Stage 01: optional local app token for billable AI endpoints. Module scoped so
     both createChatService and requestSuggestions use the same headers. */
  function localToken(){try{return(globalThis.XueyaPlatform?.token||globalThis.__XUEYA_LOCAL_TOKEN__||'')}catch{return ''}}
  function authHeaders(){const token=localToken();return token?{'X-Xueya-Token':token}:{}}

  const ANSWER_STATUSES=['answered','partial','unavailable','stale','cancelled'];
  const INCOMPLETE_STATUSES=['partial','unavailable','stale','cancelled'];
  const ENGINE_LABELS={
    'augmented-rag':'资料增强回答',
    'augmented-web':'联网增强回答',
    'general-chat':'通用回答',
    'system-guide':'系统指南',
    'guide-not-found':'系统指南未收录',
    'learning-data':'学习数据',
    'deepseek':'资料问答',
    'local-workflow':'本地学习流程',
    'assistant-info':'应用信息',
    'general-chat-unavailable':'通用问答暂不可用',
    'web-search-synthesized':'联网回答'
  };
  const GUIDE_OR_DATA=['system-guide','guide-not-found','learning-data'];

  function safeHash(hash){return typeof hash==='string'&&/^#(?:space\/[A-Za-z0-9_\/-]+|home)$/.test(hash)&&!hash.includes('..');}
  function companionHash(hash){return typeof hash==='string'&&/^#space\/[A-Za-z0-9_\/-]+$/.test(hash)&&!hash.includes('..');}
  function normalizeLinks(value,limit=8){
    if(!Array.isArray(value))return [];
    const out=[],seen=new Set();
    for(const item of value){
      if(!item||typeof item!=='object'||typeof item.title!=='string'||typeof item.hash!=='string')continue;
      const title=item.title.trim(),hash=item.hash.trim();
      if(!title||!safeHash(hash)||seen.has(hash))continue;
      seen.add(hash);out.push({title:title.slice(0,120),hash});
      if(out.length>=limit)break;
    }
    return out;
  }
  function normalizeCompanionLinks(value){
    if(!Array.isArray(value))return [];
    const out=[],seen=new Set();
    for(const item of value){
      if(!item||typeof item!=='object'||typeof item.title!=='string'||typeof item.hash!=='string')continue;
      const title=item.title.trim(),hash=item.hash.trim();
      if(!title||!companionHash(hash)||seen.has(hash))continue;
      seen.add(hash);out.push({title:title.slice(0,120),hash});
      if(out.length>=6)break;
    }
    return out;
  }
  function normalizeNotices(value){
    if(!Array.isArray(value))return [];
    const out=[];
    for(const item of value){
      if(typeof item==='string'&&item.trim()){out.push({code:'',message:item.trim().slice(0,500)});continue;}
      if(!item||typeof item!=='object'||typeof item.message!=='string'||!item.message.trim())continue;
      out.push({code:typeof item.code==='string'?item.code.slice(0,80):'',message:item.message.trim().slice(0,500)});
    }
    return out;
  }
  function normalizeWebStatus(value){
    if(!value||typeof value!=='object'||!['disabled','ok','no_results','failed','skipped'].includes(value.status))return null;
    return {status:value.status,...(typeof value.reason==='string'&&value.reason?{reason:value.reason.slice(0,200)}:{})};
  }
  function normalizeRetrieval(value){
    if(!value||typeof value!=='object')return null;
    const out={};
    if(typeof value.status==='string')out.status=value.status.slice(0,40);
    if(Array.isArray(value.warnings))out.warnings=value.warnings.filter(item=>typeof item==='string').map(item=>item.slice(0,200)).slice(0,20);
    if(Array.isArray(value.conflicts))out.conflicts=value.conflicts.slice(0,20);
    return Object.keys(out).length?out:null;
  }
  function normalizeSource(raw){
    if(!raw||typeof raw!=='object'||typeof raw.id!=='string')return null;
    const guide=raw.isGuide===true||raw.kind==='guide'||raw.type==='guide'||raw.route==='system';
    const title=typeof raw.title==='string'?raw.title:(guide?'系统指南':'');
    if(!title)return null;
    const path=typeof raw.path==='string'?raw.path:'';
    const location=typeof raw.location==='string'?raw.location:(path||'资料依据');
    const quote=typeof raw.quote==='string'&&raw.quote?raw.quote:(typeof raw.excerpt==='string'?raw.excerpt:'');
    return {...raw,id:raw.id,title,location,quote,...(guide?{isGuide:true}:{})};
  }
  function companionSource(raw,index,guide){
    if(!raw||typeof raw!=='object')return null;
    const title=typeof raw.title==='string'&&raw.title.trim()?raw.title.trim():'系统指南依据';
    const path=typeof raw.path==='string'?raw.path:'';
    const location=typeof raw.location==='string'&&raw.location?raw.location:(path||(guide?'系统指南':'资料依据'));
    const quote=typeof raw.quote==='string'&&raw.quote?raw.quote:(typeof raw.excerpt==='string'?raw.excerpt:'');
    const id=typeof raw.id==='string'&&raw.id?raw.id:'guide-source-'+(index+1);
    return {...raw,id,title,location,quote,...(guide?{isGuide:true}:{})};
  }
  function companionEngineLabel(engine,status,route){
    if(status==='not_found'||engine==='guide-not-found')return '系统指南未收录';
    if(engine==='system-guide'||engine==='guide-rag'||engine==='local-guide')return '系统指南';
    if(engine==='learning-data')return '学习数据';
    if(engine==='augmented-rag')return '资料问答';
    if(engine==='general-chat')return '通用回答';
    if(engine==='general-unavailable'||engine==='general-chat-unavailable')return '通用问答暂不可用';
    if(typeof engine==='string'&&engine.trim())return engine.trim();
    return route==='system'?'系统指南':route==='general'?'通用问答':'系统指南';
  }
  /* Map one companion reply to the UI contract. Kept pure so it is also testable
     without a browser; answerStatus/status/links/sources are all preserved. */
  function mapCompanionReply(reply){
    const value=reply&&typeof reply==='object'?reply:{};
    const answerStatuses=['answered','partial','stale','cancelled','unavailable','not_found'];
    const status=['ok','partial','stale','cancelled','not_found','unavailable'].includes(value.status)?value.status:(value.status==='unavailable'?'unavailable':'ok');
    let answerStatus=answerStatuses.includes(value.answerStatus)?value.answerStatus:(status==='unavailable'?'unavailable':status==='not_found'?'not_found':status==='partial'?'partial':status==='stale'?'stale':status==='cancelled'?'cancelled':'answered');
    if((status==='not_found'||value.engine==='guide-not-found')&&answerStatus==='answered')answerStatus='not_found';
    const route=value.route==='system'?'system':value.route==='general'?'general':(status==='not_found'||answerStatus==='not_found'?'system':'general');
    const engine=answerStatus==='not_found'?'系统指南未收录':companionEngineLabel(value.engine,status,route);
    let answer=typeof value.answer==='string'?value.answer:'';
    if(!answer.trim()){
      if(answerStatus==='unavailable')answer='通用问答服务暂时不可用，请稍后重试。';
      else if(answerStatus==='not_found')answer='系统使用指南暂未收录这个问题。';
      else if(answerStatus==='stale')answer='资料已更新或失效，本次回答未能完成，请重新提问。';
      else if(answerStatus==='cancelled')answer='回答已取消，不会自动重试。';
    }
    const guideSource=route==='system'||status==='not_found';
    const sources=(Array.isArray(value.sources)?value.sources:[]).map((source,index)=>companionSource(source,index,guideSource)).filter(Boolean).slice(0,12);
    const notices=normalizeNotices(value.notices);
    const warnings=Array.isArray(value.warnings)?value.warnings.filter(item=>typeof item==='string').slice(0,20):[];
    const incomplete=['partial','stale','cancelled','unavailable','not_found'].includes(answerStatus);
    return {
      answer,status,route,engine,answerStatus,
      online:route!=='system'&&answerStatus==='answered',
      sources,links:normalizeCompanionLinks(value.links),
      ...(incomplete?{failed:answerStatus!=='partial'}:{}),
      ...(notices.length?{notices}:{}),
      ...(warnings.length?{warnings}:{}),
      ...(typeof value.modelUsed==='string'&&value.modelUsed?{modelUsed:value.modelUsed}:{}),
      ...(typeof value.reason==='string'&&value.reason?{reason:value.reason}:{}),
      ...(typeof value.verification==='string'&&value.verification?{verification:value.verification}:{}),
      ...(value.sourcePolicy==='strict'||value.sourcePolicy==='augmented'?{sourcePolicy:value.sourcePolicy}:{}),
      ...(value.autoRag&&typeof value.autoRag==='object'?{autoRag:value.autoRag}:{}),
      ...(typeof value.deepThinkApplied==='string'&&value.deepThinkApplied?{deepThinkApplied:value.deepThinkApplied}:{})
    };
  }
  function engineLabel(payload,status){
    if(INCOMPLETE_STATUSES.includes(status))return '回答未完成';
    if(payload.engine==='assistant-info')return '应用信息';
    if(GUIDE_OR_DATA.includes(payload.engine))return ENGINE_LABELS[payload.engine];
    if(payload.agent?.planRevision>0)return 'AI 学习规划';
    if(payload.engine==='general-chat-unavailable')return '通用问答暂不可用';
    if(payload.engine==='local-workflow')return '本地学习流程';
    if(['资料问答','通用回答','自主回答'].includes(payload.engine))return payload.engine;
    return ENGINE_LABELS[payload.engine]||'资料问答';
  }
  function decodeFragment(raw){
    let fragment=raw.replace(/\\u[0-9a-fA-F]{0,3}$/,'');
    let slashes=0;for(let i=fragment.length-1;i>=0&&fragment[i]==='\\';i--)slashes+=1;
    if(slashes%2===1)fragment=fragment.slice(0,-1);
    try{return JSON.parse('"'+fragment+'"');}catch{return null;}
  }
  function parseStreamingAnswer(raw){
    const match=raw.match(/"answer"\s*:\s*"((?:[^"\\]|\\.)*)/s);
    return match?decodeFragment(match[1]):null;
  }

  function createChatService({fetchImpl=globalThis.fetch,protocol=globalThis.location?.protocol||'http:',timeoutMs=30000,streamTimeoutMs=240000}={}){
    function prepare(input,{currentSourcesOnly=false}={}){
      const request=C.normalizeChatRequest(input);
      if(typeof input.courseId==='string')request.courseId=input.courseId.slice(0,150);
      if(['auto','libraries','files'].includes(input.libraryScope?.mode))request.libraryScope=input.libraryScope;
      if(request.libraryScope&&request.libraryScope.mode!=='auto'){
        request.sources=[];
        request.scopeKind='explicit';
        delete request.documentIds;
        delete request.webSearch;
        return {request,hits:[]};
      }
      if(Array.isArray(input.documentIds))request.documentIds=input.documentIds.filter(id=>typeof id==='string').slice(0,100);
      if(input.webSearch)request.webSearch=true;
      if(input.webSearch!==true)delete request.webSearch;
      if(request.deepThink!==true)delete request.deepThink;
      request.sources=request.sources.map(source=>typeof source==='string'?L.sources.find(item=>item.id===source):source).filter(source=>source&&typeof source.id==='string'&&typeof source.quote==='string');
      let hits=L.retrieve(Tasks.retrievalQuery(request,request.sources),request.sources);
      if(!hits.length&&Tasks.refersToPrevious(request.question)&&input.previousSources?.length){
        hits=currentSourcesOnly?input.previousSources.map(prior=>request.sources.find(source=>source.id===prior.id)).filter(Boolean):input.previousSources;
      }
      return{request,hits};
    }
    function success(payload,hits){
      if(payload?.ok!==true||typeof payload.answer!=='string'||!Array.isArray(payload.sources))throw new Error('AI_UNAVAILABLE');
      const status=ANSWER_STATUSES.includes(payload.answerStatus)?payload.answerStatus:'';
      const incomplete=INCOMPLETE_STATUSES.includes(status);
      let answer=payload.answer;
      if(!answer.trim()&&incomplete){
        answer=status==='stale'?'资料已更新或失效，本次回答未能完成，请重新提问。':status==='cancelled'?'回答已取消。':status==='partial'?'回答未完成，未能收到完整正文。':'这次 AI 回答未能完成。';
      }
      if(!answer.trim())throw new Error('AI_UNAVAILABLE');
      const local=payload.engine==='local-workflow',unavailable=payload.engine==='general-chat-unavailable';
      const info=payload.engine==='assistant-info';
      const guideOrData=GUIDE_OR_DATA.includes(payload.engine);
      const dynamic=payload.agent?.planRevision>0;
      const autonomous=payload.engine==='general-chat'&&Boolean(payload.fallback);
      const engine=engineLabel(payload,status);
      const resolved=[...(Array.isArray(payload.sourceDetails)?payload.sourceDetails:[]),...(Array.isArray(payload.sourceObjects)?payload.sourceObjects:[])].map(normalizeSource).filter(Boolean);
      const sources=[];
      for(const entry of payload.sources){
        let source=null;
        if(typeof entry==='string'){
          source=resolved.find(item=>item.id===entry)||normalizeSource(hits.find(item=>item.id===entry));
        }else if(entry&&typeof entry==='object'){
          source=resolved.find(item=>item.id===entry.id)||normalizeSource(entry);
        }
        if(source&&!sources.some(item=>item.id===source.id))sources.push(source);
      }
      const suggested=Array.isArray(payload.suggestedQuestions)?payload.suggestedQuestions.filter(item=>typeof item==='string'&&item.trim()).map(item=>item.trim()).slice(0,3):[];
      const notices=normalizeNotices(payload.notices);
      const webStatus=normalizeWebStatus(payload.webStatus);
      const retrieval=normalizeRetrieval(payload.retrieval);
      const skipSuggestions=payload.skipSuggestions===true||incomplete||guideOrData||info||local||unavailable;
      return{
        answer,sources:autonomous?[]:sources,engine,
        online:!incomplete&&!info&&(dynamic||(!local&&!unavailable)),
        knowledgePoints:payload.knowledgePoints||[],model:payload.model,
        ...(suggested.length?{suggestedQuestions:suggested}:{}),
        ...(status?{answerStatus:status}:{}),
        ...(incomplete?{failed:status!=='partial'}:{}),
        ...(payload.reason?{reason:payload.reason}:{}),
        ...(payload.verification?{verification:payload.verification}:{}),
        ...(payload.fallback?{fallback:payload.fallback}:{}),
        ...(payload.timings?{timings:payload.timings}:{}),
        ...(payload.agent?{agent:payload.agent}:{}),
        ...(payload.workflow?{workflow:payload.workflow}:{}),
        ...(payload.artifacts?{artifacts:payload.artifacts}:{}),
        notices,
        ...(webStatus?{webStatus}:{}),
        ...(retrieval?{retrieval}:{}),
        ...(Array.isArray(payload.links)?{links:normalizeLinks(payload.links)}:{}),
        ...(payload.sourcePolicy==='strict'||payload.sourcePolicy==='augmented'?{sourcePolicy:payload.sourcePolicy}:{}),
        ...(['default','explicit','none'].includes(payload.scopeKind)?{scopeKind:payload.scopeKind}:{}),
        ...(typeof payload.deepThinkApplied==='boolean'?{deepThinkApplied:payload.deepThinkApplied}:{}),
        ...(skipSuggestions?{skipSuggestions:true}:{}),
        ...(payload.semanticReview&&(typeof payload.semanticReview==='string'||typeof payload.semanticReview==='object')?{semanticReview:payload.semanticReview}:{}),
        ...(payload.runId?{runId:payload.runId}:{}),
        ...(Array.isArray(payload.toolCalls)?{toolCalls:payload.toolCalls}:{})
      };
    }
    function fallback(request,hits,context){
      const greeting=Tasks.conversationReply(request.question,request.mode);
      if(greeting)return{answer:greeting,sources:[],reasoning:'',engine:'本地学习流程',online:false,knowledgePoints:[]};
      const intent=context?Tasks.routeTask(request.question,request.mode):request.mode;
      if(context&&(intent==='plan'||intent==='review')){
        const {progress,plan}=Tasks.localStudy(context,intent);
        return{answer:Tasks.studyText(intent,progress,plan,context.baseDate),sources:[],reasoning:'',engine:'本地学习流程',online:false,knowledgePoints:[],workflow:{intent,steps:[{stage:'tools',label:'连接暂不可用，已使用本地学习记录',status:'degraded'},{stage:'validate',label:'已核对作答统计和计划设置',status:'completed'}]},artifacts:{progress,...(plan?{plan}:{})}};
      }
      if(context&&intent==='ask'&&!hits.length&&!Tasks.requiresCourseEvidence(request.question,request.mode)&&!context.previousSourceIds.length){
        return{answer:'通用问答服务暂时不可用，请检查项目是否已启动或稍后重试。',sources:[],reasoning:'',engine:'通用问答暂不可用',answerStatus:'unavailable',online:false,knowledgePoints:[]};
      }
      if(protocol==='file:')return{answer:L.localAnswer(request.question,intent,hits),sources:hits,reasoning:'',engine:'离线检索预览',online:false,knowledgePoints:[]};
      return{answer:'这次 AI 回答未能完成。相关资料保留在下方供你核对。',sources:hits,reasoning:'',engine:'回答未完成',answerStatus:'unavailable',online:false,knowledgePoints:[]};
    }
    const STREAM_ERROR_TEXT={API_BUSY:'当前模型服务繁忙，本次回答未开始生成；没有自动重试，请稍后再试。',AI_TIMEOUT:'模型响应超时，本次回答未完成；没有自动重试。',AI_INCOMPLETE_STREAM:'回答连接中断，本次回答未完成；没有自动重试，请稍后再试。',AI_INCOMPLETE:'回答返回不完整，本次回答未完成；没有自动重试。',AI_INVALID_RESPONSE:'模型返回格式异常，本次回答未完成；没有自动重试。',AI_UNAVAILABLE:'问答服务暂不可用，本次回答未完成；没有自动重试。',AI_CONNECTION_FAILED:'与模型服务的连接中断，本次回答未完成；没有自动重试。',AI_GENERATION_FAILED:'模型生成失败，本次回答未完成；没有自动重试。',STALE_EVIDENCE:'资料已更新，本次回答未完成，请重新提问。'};
    function streamFailure(request,hits,context,code){
      const greeting=Tasks.conversationReply(request.question,request.mode);
      if(greeting)return{answer:greeting,sources:[],reasoning:'',engine:'本地学习流程',online:false,knowledgePoints:[]};
      if(protocol==='file:')return fallback(request,hits,context);
      const intent=context?Tasks.routeTask(request.question,request.mode):request.mode;
      if(context&&(intent==='plan'||intent==='review'))return fallback(request,hits,context);
      const reason=String(code||'STREAM_INTERRUPTED').slice(0,80);
      return{answer:STREAM_ERROR_TEXT[reason]||'服务连接中断，本次回答未完成；没有自动重试，请稍后再试。',sources:[],reasoning:'',engine:'回答未完成',answerStatus:'unavailable',failed:true,reason,online:false,knowledgePoints:[],notices:[{code:reason,message:'本次未生成可用回答；未自动重试，也未展示未核实的检索片段。'}]};
    }
    return{
      async ask(input){
        const {request,hits}=prepare(input);
        try{
          if(protocol==='file:')throw new Error('LOCAL_PREVIEW');
          const response=await fetchImpl('/api/ai',{
            method:'POST',headers:{'Content-Type':'application/json',...authHeaders()},
            body:JSON.stringify({...request,sources:hits}),signal:AbortSignal.timeout(timeoutMs)
          });
          const payload=await response.json();
          if(!response.ok)throw new Error('AI_UNAVAILABLE');
          return success(payload,hits);
        }catch{return fallback(request,hits);}
      },
      async stream(input,{onUpdate=()=>{},workflow=false,signal}={}){
        signal?.throwIfAborted();
        const {request,hits}=prepare(input,{currentSourcesOnly:workflow});
        const context=workflow?Context.normalizeContext({...input.learning,library:[...hits,...request.sources],previousSourceIds:(input.previousSources||[]).map(source=>source.id)}):undefined;
        const catalog=workflow?[...hits,...context.library]:hits;
        const timeoutSignal=AbortSignal.timeout(streamTimeoutMs);
        const requestSignal=signal?AbortSignal.any([signal,timeoutSignal]):timeoutSignal;
        let agent,runId,toolCalls,draft='',drafting=false,progress='',contentUpdates=0;
        const notify=update=>{try{onUpdate(update);}catch(error){try{console.error('stream_update_handler_failed',error);}catch{}}};
        let content='',plainContent='',parsedAnswer='',lastAnswer='',reasoning='',streamMode='',streamMarkdown=false,completed;
        try{
          if(protocol==='file:')throw new Error('LOCAL_PREVIEW');
          const response=await fetchImpl(workflow?'/api/agent/stream':'/api/ai/stream',{
            method:'POST',headers:{'Content-Type':'application/json',...authHeaders()},body:JSON.stringify({...request,sources:hits,...(context?{context}:{})}),signal:requestSignal
          });
          if(!response.ok||!response.headers.get('content-type')?.includes('text/event-stream'))throw new Error('AI_UNAVAILABLE');
          for await(const data of SSE.readSSE(response.body,{signal:requestSignal})){
            requestSignal.throwIfAborted();
            let event;
            try{event=JSON.parse(data);}catch{throw new Error('AI_INVALID_RESPONSE');}
            if(event.type==='error')throw new Error(event.error||'AI_UNAVAILABLE');
            if(event.type==='draft'){/* unverified preview: never parsed as an answer and never saved to history */
              if(event.reset===true){
                draft='';drafting=true;
                notify({answer:'',draft:true,progress});
                continue;
              }
              if(event.draft!==false&&typeof event.text==='string'&&event.text){
                draft+=event.text;
                if(draft.length>200000)throw new Error('AI_INVALID_RESPONSE');
                drafting=true;
                notify({answer:draft,draft:true,progress});
              }
              continue;
            }
            if(event.type==='workflow'){
              progress=typeof event.label==='string'?event.label:'';
              if(event.resetAnswer===true){
                content='';plainContent='';parsedAnswer='';lastAnswer='';reasoning='';draft='';streamMode='';streamMarkdown=false;contentUpdates=0;
                const hadDraft=drafting;drafting=false;
                notify({answer:'',reasoning:'',...(hadDraft?{draft:false}:{})});
              }
              if(event.agent)agent=event.agent;
              if(event.toolCalls)toolCalls=event.toolCalls;
              if(event.runId)runId=event.runId;
              notify({progress,...(event.agent?{agent:event.agent}:{}),...(event.toolCalls?{toolCalls:event.toolCalls}:{}),...(runId?{runId}:{})});
              continue;
            }
            if(event.type==='done'){
              const base=success(event,catalog);
              completed={...base,streamed:contentUpdates>0,contentUpdates,progressive:streamMarkdown||contentUpdates>1,reasoning:event.engine==='local-workflow'?'':reasoning,...(event.toolCalls?{toolCalls:event.toolCalls}:{}),...(event.runId?{runId:event.runId}:{})};
              if(drafting){
                drafting=false;draft='';
                notify({answer:completed.answer,draft:false,final:true,reasoning:completed.reasoning||''});
              }else if(completed.streamed&&completed.answer!==lastAnswer){
                notify({answer:completed.answer,streamed:true,final:true,reasoning:completed.reasoning||''});
              }
              break;
            }
            if(event.type==='content'&&typeof event.text==='string'){
              const markdown=event.format==='markdown';
              if(markdown)streamMarkdown=true;
              if(!streamMode){
                if(markdown)streamMode=/^\s*\{\s*"answer"\s*:/.test(event.text)?'json':'markdown';
                else streamMode='json';
              }
              let value=null;
              if(streamMode==='markdown'){
                plainContent+=event.text;
                value=plainContent;
              }else{
                content+=event.text;
                const parsed=parseStreamingAnswer(content);
                if(parsed!==null){parsedAnswer=parsed;value=parsedAnswer;}
              }
              if(content.length+plainContent.length+reasoning.length>200000)throw new Error('AI_INVALID_RESPONSE');
              if(value!==null&&value!==lastAnswer){
                lastAnswer=value;
                contentUpdates+=1;
                if(value!==''||plainContent!=='')notify(drafting?{answer:value||draft,reasoning,draft:true,progress}:{answer:value,reasoning});
              }
              continue;
            }
            if(event.type==='reasoning'&&typeof event.text==='string'){
              reasoning+=event.text;
              if(content.length+plainContent.length+reasoning.length>200000)throw new Error('AI_INVALID_RESPONSE');
              const value=streamMode==='markdown'?plainContent:parsedAnswer;
              notify(drafting?{answer:value||draft,reasoning,draft:true,progress}:{answer:value,reasoning});
            }
          }
          if(!completed)throw new Error('AI_INCOMPLETE_STREAM');
          requestSignal.throwIfAborted();
          return completed;
        }catch(error){
          if(signal?.aborted)throw signal.reason;
          const partialAnswer=(streamMode==='markdown'?plainContent:parsedAnswer)||parseStreamingAnswer(content)||'';
          const hasContent=Boolean(partialAnswer&&partialAnswer.trim());
          const hasReasoning=Boolean(reasoning.trim());
          const code=String(error?.code||error?.message||'AI_INCOMPLETE_STREAM').slice(0,120);
          if(hasContent||hasReasoning){
            if(drafting){drafting=false;draft='';notify({answer:'',reasoning,draft:false});}
            return{answer:hasContent?partialAnswer:'回答未完成：已收到部分思考，但正文尚未生成完整。',sources:[],reasoning,engine:'回答未完成',answerStatus:'partial',reason:code,online:false,knowledgePoints:[],notices:[{code:'STREAM_INTERRUPTED',message:'连接中断，回答未完成；已保留已收到的内容，请核对后再使用。'}],skipSuggestions:true,streamed:contentUpdates>0,contentUpdates,progressive:true,...(agent?{agent:{...agent,status:'partial',stopReason:code}}:{}),...(toolCalls?{toolCalls:toolCalls.map(c=>c.status==='running'?{...c,status:'interrupted',data:{error:code}}:c)}:{}),...(runId?{runId}:{})};
          }
          if(drafting){drafting=false;draft='';notify({answer:'',reasoning:'',draft:false});}
          return{...streamFailure(request,hits,context,code),...(agent?{agent:{...agent,status:'partial',stopReason:String(error.message||'AI_INCOMPLETE_STREAM')}}:{}),...(toolCalls?{toolCalls:toolCalls.map(c=>c.status==='running'?{...c,status:'interrupted',data:{error:error.message||'AI_INCOMPLETE_STREAM'}}:c)}:{}),...(runId?{runId}:{})};
        }
      }
    };
  }

  function prefersReducedMotion(win=globalThis){
    try{return Boolean(win?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);}catch{return false;}
  }
  /* Character-by-character reveal for the verified final answer. Pure timers, no DOM. */
  function createTypewriter({intervalMs=40,totalMs=1500,reducedMotion=false,setTimeoutImpl=globalThis.setTimeout,clearTimeoutImpl=globalThis.clearTimeout}={}){
    function start(text,onFrame,{from=0,signal}={}){
      const value=typeof text==='string'?text:'';
      const chars=Array.from(value);
      const emit=partial=>{try{onFrame(partial);}catch{}};
      if(!chars.length||reducedMotion){emit(value);return Promise.resolve(value);}
      const startIndex=Math.max(0,Math.min(chars.length,Number.isFinite(from)?Math.trunc(from):0));
      const remaining=chars.length-startIndex;
      if(remaining<=0){emit(value);return Promise.resolve(value);}
      const frames=Math.max(1,Math.min(remaining,Math.ceil(totalMs/Math.max(1,intervalMs))));
      const step=Math.max(1,Math.ceil(remaining/frames));
      const delay=Math.max(16,Math.min(intervalMs,Math.floor(totalMs/frames)));
      return new Promise(resolve=>{
        let shown=startIndex,timer=null,settled=false;
        function settle(){if(settled)return;settled=true;if(timer!==null){clearTimeoutImpl(timer);timer=null;}if(shown<chars.length)emit(value);resolve(value);}
        function tick(){
          if(settled)return;
          if(signal?.aborted){settle();return;}
          shown=Math.min(chars.length,shown+step);
          emit(chars.slice(0,shown).join(''));
          if(shown>=chars.length){settle();return;}
          timer=setTimeoutImpl(tick,delay);
        }
        tick();
      });
    }
    return{start};
  }
  /* Applies one stream onUpdate to an in-flight assistant message. Draft previews only
     set the "organizing" indicator and never become the answer text; streamed updates and
     authoritative final updates replace message.text directly so completion never waits
     for a separate playback. */
  function applyStreamUpdate(message,update){
    if(!message||!update||typeof update!=='object')return message;
    if(typeof update.draft==='boolean')message.draft=update.draft;
    if(typeof update.reasoning==='string')message.reasoning=update.reasoning;
    if(update.progress){
      const previous=typeof message.progress==='string'?message.progress:'';
      const parts=previous?previous.split('\n'):[];
      if(parts[parts.length-1]!==update.progress)parts.push(update.progress);
      message.progress=parts.join('\n');
    }
    if(update.final===true){
      if(update.draft!==true&&typeof update.answer==='string'){message.text=update.answer;message.draft=false;}
      message.organizing=false;
      return message;
    }
    if(update.draft===true){message.organizing=true;return message;}
    if(typeof update.answer==='string'){message.text=update.answer;message.organizing=false;}
    return message;
  }
  /* Best-effort LLM follow-up questions; never throws and never blocks the answer. */
  async function requestSuggestions(input,{fetchImpl=globalThis.fetch,timeoutMs=8000}={}){
    const {courseId,question,answer,history}=input||{};
    if(typeof fetchImpl!=='function'||typeof question!=='string'||!question.trim()||typeof answer!=='string'||!answer.trim())return null;
    const body={question,answer,history:Array.isArray(history)?history:[]};
    if(typeof courseId==='string'&&courseId)body.courseId=courseId;
    let timer=null,controller=null;
    try{
      const options={method:'POST',headers:{'Content-Type':'application/json',...authHeaders()},body:JSON.stringify(body)};
      if(Number.isFinite(timeoutMs)&&timeoutMs>0&&typeof AbortController==='function'){
        controller=new AbortController();options.signal=controller.signal;
        timer=setTimeout(()=>{try{controller.abort();}catch{}},timeoutMs);
      }
      const response=await fetchImpl('/api/agent/suggestions',options);
      if(!response||response.ok===false)return null;
      const payload=await response.json();
      if(payload?.ok!==true||!Array.isArray(payload.questions))return null;
      const questions=payload.questions.filter(item=>typeof item==='string'&&item.trim()).map(item=>item.trim()).slice(0,3);
      return questions.length?questions:null;
    }catch{return null;}
    finally{if(timer!==null){try{clearTimeout(timer);}catch{}}}
  }

  /* Smooth, bounded-rate stream reveal. Network chunks only update the target;
     visible text advances on a 20 fps cadence and catches up faster for bursts,
     so a fast/bursty upstream cannot dump a whole answer in one paint. */
  function createStreamReveal({onFrame=()=>{},baseCps=64,maxCps=190,freeBacklog=80,intervalMs=50,reducedMotion=false,setTimeoutImpl=globalThis.setTimeout,clearTimeoutImpl=globalThis.clearTimeout,now=()=>globalThis.performance?.now?.()||Date.now()}={}){
    let target='',shown=0,timer=null,carry=0,lastAt=0,cancelled=false,waiters=[];
    function visible(){return target.slice(0,shown);}
    function emit(){try{onFrame(visible(),{complete:shown>=target.length});}catch{}}
    function release(){const pending=waiters;waiters=[];for(const fn of pending)try{fn(visible());}catch{}}
    function stopTimer(){if(timer!==null){clearTimeoutImpl(timer);timer=null;}}
    function schedule(){if(timer!==null||cancelled)return;timer=setTimeoutImpl(tick,intervalMs);}
    function tick(){
      timer=null;
      if(cancelled)return;
      if(shown>=target.length){release();return;}
      const time=now();
      const dt=lastAt?Math.max(0.001,Math.min(1,(time-lastAt)/1000)):intervalMs/1000;
      lastAt=time;
      const backlog=target.length-shown;
      const cps=Math.min(maxCps,baseCps+Math.max(0,backlog-freeBacklog)*0.6);
      carry+=cps*dt;
      const step=Math.floor(carry);
      if(step>0){carry-=step;shown=Math.min(target.length,shown+step);emit();}
      if(shown<target.length)schedule();else release();
    }
    return{
      setTarget(value){
        if(typeof value!=='string')return;
        if(!value.startsWith(visible())){shown=0;carry=0;lastAt=0;}
        target=value;
        if(reducedMotion||!target.length){shown=target.length;emit();release();return;}
        schedule();
      },
      async drain(signal){
        if(signal?.aborted)throw signal.reason||new Error('ABORTED');
        if(shown>=target.length)return visible();
        return new Promise((resolve,reject)=>{
          let done=false;
          const finish=value=>{if(done)return;done=true;signal?.removeEventListener?.('abort',abort);resolve(value);};
          const abort=()=>{if(done)return;done=true;signal?.removeEventListener?.('abort',abort);reject(signal?.reason||new Error('ABORTED'));};
          signal?.addEventListener?.('abort',abort,{once:true});
          waiters.push(finish);
          schedule();
        });
      },
      snap(){shown=target.length;carry=0;stopTimer();emit();release();},
      cancel(){cancelled=true;stopTimer();target='';shown=0;carry=0;release();},
      get text(){return visible();},
      get targetText(){return target;}
    };
  }
  return{createChatService,createTypewriter,createStreamReveal,prefersReducedMotion,applyStreamUpdate,requestSuggestions,mapCompanionReply};
});
