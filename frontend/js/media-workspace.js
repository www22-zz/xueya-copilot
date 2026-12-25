/* G5 media learning: existing platform, explicit paid work and real recall only. */
(() => {
  'use strict';
  window.XueyaMediaWorkspace = {create({state, toast}) {
    const e = window.XueyaRich.escape, uid = () => crypto.randomUUID();
    let course = '', data, dialog, referenceDialog, busy = false, epoch = 0, activeRun, player, timer, recordingTimer, recorder, recordingStream, discard = false;
    let studioTab = 'audio';
    const openRunGroups = new Set();
    const closedRunGroups = new Set();
    const openMediaGroups = new Set();
    const urls = new Set();
    const labels = {prepare:'录音分段',transcribe:'片段转写',video:'采样画面分析','video-summary':'视频研读',queued:'等待处理',running:'处理中',completed:'已完成',unknown:'结果不明，需核对',cancelled:'已取消',failed:'未发送或处理失败'};
    const statusTone = {queued:'is-active',running:'is-active',completed:'is-ok',unknown:'is-warn',cancelled:'is-muted',failed:'is-err'};
    const errors = {PCM_WAV_REQUIRED:'请使用可解码的音频，系统会自动转换为 16kHz PCM WAV。',INVALID_PCM_WAV:'无法读取完整 PCM WAV；请检查文件或重新导出。',UNSUPPORTED_AUDIO_CONTAINER:'暂不支持该音频格式，请上传 WAV / MP3 / M4A / WebM / AAC / FLAC / OGG。',AUDIO_TRANSCODER_NOT_CONFIGURED:'服务端未安装 ffmpeg，无法在服务端转码该音频。',AUDIO_TRANSCODE_TIMEOUT:'音频转码超时，请尝试分段或压缩后重试。',AUDIO_TRANSCODE_FAILED:'音频解码失败，请确认文件未损坏且包含有效音轨。',AUDIO_TOO_LONG:'当前每个录音最长支持 1 小时，请分成课次上传。',INVALID_MEDIA:'没有可处理的有效媒体文件。',MEDIA_ITEM_NOT_FOUND:'未找到该媒体或任务记录，可能已被删除。',AI_UNAVAILABLE:'上游 AI 服务暂不可用，请检查配置或稍后重试。',API_CONFIRMATION_REQUIRED:'请先确认外部 API 调用。',MEDIA_PROVIDER_NOT_CONFIGURED:'尚未配置对应语音/视频服务；原件仍可保存。',ARTIFACT_CONFLICT:'记录已更新，请刷新后重新核对。',API_CALL_BUDGET_REQUIRED:'调用次数上限不足或无效。',UNKNOWN_OUTCOME_REQUIRES_REVIEW:'请先核对服务商记录，再明确恢复未完成片段。',CONFIGURATION_CHANGED_START_NEW:'服务配置已变化，请新建任务并核对。'};
    const api = (path, body) => window.XueyaPlatform.learningRequest('media-workspace/'+path, {courseId:course, method:body===undefined?'GET':'POST', body});
    const videoTasks = {summary:'AI 总结视频','key-points':'提取核心知识点',outline:'生成分时段大纲',
      visuals:'提取公式、代码与图表',qa:'围绕视频问答'};
    Object.assign(errors, {
      VIDEO_TOO_LARGE_FOR_NATIVE:'视频超出大小上限，请压缩后重新上传。',
      INVALID_VIDEO_FILE:'文件内容无法识别为有效视频，请重新导出 MP4 或 WebM。',
      UNSUPPORTED_VIDEO_CONTAINER:'请上传 MP4 或 WebM 视频。',
      INVALID_VIDEO_DURATION:'视频时长须大于 0 且不超过 8 分 20 秒。',
      VIDEO_PROVIDER_NOT_CONFIGURED:'请配置 OpenCode 与有权调用 Kimi K3.1 Pro 的凭据。',
      VIDEO_MODEL_NOT_SUPPORTED:'视频研读当前使用 Kimi K3.1 Pro，请更新模型配置。',
      VIDEO_DECODER_NOT_CONFIGURED:'请在服务端安装 ffmpeg 和 ffprobe，以便校验视频和提取音轨。',
      VIDEO_DECODER_TIMEOUT:'读取媒体超时，请重新导出视频。',
      VIDEO_AUDIO_TRACK_REQUIRED:'这段视频没有音轨。可以选择提取画面信息。',
      VIDEO_AUDIO_PIPELINE_NOT_CONFIGURED:'语音研读需要配置 MiMo ASR 和文本整理服务。画面提取仍可使用。',
      VIDEO_NO_SPEECH_RECOGNIZED:'音轨中未识别到可用口述。可以改用画面提取。',

      VIDEO_MODEL_ACCESS_DENIED:'OpenCode 未授权当前凭据调用 Kimi K3.1 Pro。',
      VIDEO_PROVIDER_PAYMENT_REQUIRED:'OpenCode 要求开通计费或补充余额，请联系管理员。',
      VIDEO_PROVIDER_PAYLOAD_TOO_LARGE:'视频超出 OpenCode 请求上限，请压缩后重试。',
      VIDEO_INPUT_REJECTED:'OpenCode 拒绝视频输入，请核对网关能力或重新导出视频。',
      VIDEO_PROVIDER_RATE_LIMITED:'OpenCode 当前限流，请稍后重新提交。',
      VIDEO_PROVIDER_TIMEOUT:'OpenCode 响应超时。请核对服务商记录后再决定是否重试。',
      VIDEO_PROVIDER_NETWORK_ERROR:'与 OpenCode 的连接中断。请核对服务商记录后再决定是否重试。',
      MEDIA_PROVIDER_OUTCOME_UNKNOWN:'后台调用中断，未收到服务商的最终结果。已完成的阶段仍可用于恢复。',
      VIDEO_PROVIDER_FAILED:'OpenCode 服务未返回结果，请核对服务商记录。',
      VIDEO_RESPONSE_BLOCKED:'OpenCode 拦截了本次模型输出。',
      VIDEO_RESPONSE_TRUNCATED:'模型回复达到长度上限，可缩小研读范围后重新提交。',
      AI_TRUNCATED:'模型输出达到长度上限，未返回完整结果。',
      VIDEO_INVALID_RESPONSE:'OpenCode 未返回可用的研读正文。',
      VIDEO_QUESTION_REQUIRED:'请输入要向视频提问的内容。',
      INVALID_VIDEO_STUDY_TASK:'请检查研读方式，问题或关注点最多 600 字。',
      AI_PRICING_REQUIRED:'主平台已开启费用限制，当前视频模型没有费用配置。',
    });
    errors.TRANSCRIPT_REVIEW_REQUIRED='请检查片段内容和核对状态。';
    const videoLimit = () => data?.maxVideoBytes || 14 * 1024 * 1024;
    const icon = (name) => `<span class="material-symbols-outlined" aria-hidden="true">${name}</span>`;
    const button = (label, action, id='', extra='', cls='button button-outline button-small') => `<button type="button" class="${cls}" data-g5="${action}" data-id="${e(id)}" ${extra}>${e(label)}</button>`;
    const field = (label, name, value='', type='text', placeholder='') => `<label class="form-field mw-field"><span>${e(label)}</span><input name="${name}" type="${type}" value="${e(value)}" ${placeholder?`placeholder="${e(placeholder)}"`:''} ${type==='number'?'step="any"':''}></label>`;
    const area = (label, name, value='') => `<label class="form-field mw-field"><span>${e(label)}</span><textarea name="${name}" rows="4" maxlength="20000">${e(value)}</textarea></label>`;
    const check = (name, label) => `<label class="c-choice mw-choice"><input type="checkbox" name="${name}" required><span>${e(label)}</span></label>`;
    const form = (name, text, label, cls='mw-form') => `<form class="c-form ${cls}" data-g5-form="${name}">${text}<div class="mw-form-foot"><button class="button button-primary mw-primary-btn">${e(label)}</button></div></form>`;
    function url(blob) {const value=URL.createObjectURL(blob);urls.add(value);return value;}
    function stop() {clearTimeout(timer);timer=null;player?.pause();if(player)player.onended=null;}
    function cleanup() {stop();for(const value of urls)URL.revokeObjectURL(value);urls.clear();}
    function availability() {
      for(const b of document.querySelectorAll('#g5Workspace button,#g5Dialog button')){
        const action=b.dataset.g5;
        if(action==='close'||action==='stop'||action==='tab'||action==='refresh')b.disabled=false;
        else if(action==='record-stop')b.disabled=recorder?.state!=='recording';
        else b.disabled=busy || b.hasAttribute('data-g5-disabled');
      }
      dialog?.setAttribute('aria-busy',String(busy));
    }
    function modal(title, content) {
      if(!dialog){dialog=document.createElement('dialog');dialog.id='g5Dialog';dialog.className='source-dialog c-dialog mw-dialog';dialog.setAttribute('aria-label','音视频工坊');document.body.append(dialog);dialog.addEventListener('close',cleanup);}
      stop();dialog.oncancel=null;delete dialog.dataset.videoRun;dialog.innerHTML=`<div class="dialog-head mw-dialog-head"><strong>${e(title)}</strong>${button('关闭','close')}</div><div class="c-dialog-body mw-dialog-body">${content}</div>`;
      availability();if(!dialog.open)dialog.showModal();
    }
    async function blob(path, {platform=false}={}) {
      const bootstrap=await fetch('/api/platform/bootstrap').then(r=>r.json());
      const route=platform?'/api/platform/':'/api/learning/media-workspace/';
      const response=await fetch(route+path+(path.includes('?')?'&':'?')+'courseId='+encodeURIComponent(course),{headers:{'X-Xueya-Token':bootstrap.token}});
      if(!response.ok){const error=await response.json().catch(()=>({}));throw Error(error.error||'无法读取媒体，请刷新核对版本。');}
      return response.blob();
    }
    async function load({poll=false}={}) {
      const version=epoch,current=course;
      const value=await api('workspace');
      if(version!==epoch||current!==course)return;
      data=value;
      if(!poll||!document.querySelector('#g5Workspace input[type=file]')?.files?.length)draw();
      if(dialog?.open&&dialog.dataset.videoRun&&activeRun&&['queued','running'].includes(activeRun.content.status)){
        const latest=value.runs.find(r=>r.id===activeRun.id);
        if(latest&&(latest.content.status!==activeRun.content.status||latest.content.videoProgress!==activeRun.content.videoProgress))await showRun(latest);
      }
    }
    function capPill(name, ready, readyLabel='已就绪', unavailable='未配置') {
      return `<span class="mw-cap-pill ${ready?'is-ready':'is-off'}"><i aria-hidden="true"></i><span>${e(name)}</span><b>${ready?readyLabel:unavailable}</b></span>`;
    }
    function studioStageHtml() {
      if (studioTab === 'video') {
        const maxMiB = Math.floor(videoLimit() / 1024 / 1024);
        return `<div class="mw-stage-head">
            <div class="mw-stage-icon is-sky">${icon('smart_display')}</div>
            <div><h3>视频研读</h3><p>上传课程视频，选择总结、知识点、大纲、画面信息或视频问答。研读结果可存入个人资料库。</p></div>
          </div>
          ${data.videoUnavailableReason && data.videoUnavailableReason !== 'VIDEO_DECODER_NOT_CONFIGURED' ? `<p class="mw-inline-tip" role="status">${e(errors[data.videoUnavailableReason])} 仍可保存视频原件。</p>` : ''}
          ${form('video-summary', `
            <label class="mw-dropzone">
              ${icon('upload_file')}
              <div><strong>选择或拖拽视频文件</strong><span>MP4 / WebM，最大 ${maxMiB} MiB，最长 8 分 20 秒</span></div>
              <input name="file" type="file" accept="video/mp4,video/webm,.mp4,.webm" required>
            </label>
          `, '上传课程视频')}`;
      }
      const isRec = recorder?.state === 'recording';
      return `<div class="mw-stage-head">
          <div class="mw-stage-icon is-indigo">${icon('mic')}</div>
          <div><h3>课堂录音上传或现场录制</h3><p>支持最长 1 小时 / 120MB 音频（WAV / MP3 / M4A / WebM / AAC / FLAC / OGG）。</p></div>
        </div>
        <div class="mw-audio-split">
          <div class="mw-audio-pane">
            <div class="mw-pane-label">${icon('upload_file')}<span>导入已有录音文件</span></div>
            ${form('upload', `
              <label class="mw-dropzone">
                ${icon('upload_file')}
                <div><strong>选择或拖拽音频文件</strong><span>WAV / MP3 / M4A / WebM / AAC / FLAC，最大 120MB</span></div>
                <input name="file" type="file" accept="audio/*,.m4a,.mp3,.wav,.webm,.aac,.ogg,.flac" required>
              </label>
              ${field('自动切段时长（30～180 秒/段，推荐 60 秒更稳）', 'seconds', '60', 'number')}
            `, '保存原件并免费分段')}
          </div>
          <div class="mw-audio-pane mw-rec-pane ${isRec?'is-recording':''}">
            <div class="mw-pane-label">${icon('mic')}<span>浏览器实时录音</span></div>
            <p class="mw-rec-desc">听课或口述复盘时直接录制；停止后仅保存原件并免费分段，点击「分段转写」后将调用外部语音识别服务，按实际用量计费。</p>
            <div class="mw-rec-actions">
              <button type="button" class="button button-primary mw-rec-btn" data-g5="record">${icon('mic')}<span>开始录音</span></button>
              <button type="button" class="button button-outline mw-stop-btn" data-g5="record-stop" ${isRec?'':'disabled'}>${icon('stop')}<span>停止并保存分段</span></button>
            </div>
            <p id="g5Recording" class="mw-rec-status" role="status">${isRec?'正在录音；停止后仅保存和分段，不进行付费识别。':'待命中 · 需要浏览器麦克风权限'}</p>
          </div>
        </div>`;
    }
    function mediaNameForRun(run) {
      const mid = run?.content?.mediaId;
      if (!mid || !data?.media) return '';
      const entry = data.media.find(m => m.content.id === mid);
      if (!entry) return '';
      if (entry.content.originalMediaId) {
        const orig = data.media.find(m => m.content.id === entry.content.originalMediaId);
        if (orig?.content?.name) return orig.content.name;
      }
      return entry.content.name || '';
    }
    function videoSynthesisTruncated(c) {
      return c.mode==='video-summary'&&c.status==='failed'&&c.error==='AI_TRUNCATED'
        &&c.videoStages?.find(part=>!part.done)?.kind==='synthesis';
    }
    function runError(c) {
      if (videoSynthesisTruncated(c)) {
        return 'DeepSeek 的总结输出达到上限。画面笔记和音轨转写已保存，可以只重试整理。';
      }
      const status = c?.errorStatus;
      if (c?.error === 'AI_UNAVAILABLE' && status) {
        if ([502, 503, 504].includes(status)) {
          return `语音网关临时返回 HTTP ${status}（多为代理波动或单段过大，本地配置正常）；建议将 api.xiaomimimo.com 设为直连，或缩短切段至 45～60 秒后重试。`;
        }
        if ([401, 403].includes(status)) {
          return `语音服务鉴权失败（HTTP ${status}），请检查 .env 中的 AUDIO_API_KEY。`;
        }
        if ([400, 413].includes(status)) {
          return `单段音频超出接口限制（HTTP ${status}），建议将切段时长调小至 45～60 秒后重新分段。`;
        }
        return `上游语音服务返回 HTTP ${status}，请稍后点「核对后恢复」重试。`;
      }
      return errors[c.error] || c.error;
    }
    function mediaGroupsHtml(originals, linkedByMedia) {
      if (!originals.length) {
        return `<div class="mw-empty">${icon('mic')}<p>还没有历史录音或视频原件</p><span>在上方录制一段课堂声音或导入音频/视频即可开始</span></div>`;
      }
      const defs = [
        {key: 'audio', label: '历史录音原件', tone: 'is-active', items: originals.filter(m => m.content.kind !== 'video')},
        {key: 'video', label: '历史视频原件', tone: 'is-sky', items: originals.filter(m => m.content.kind === 'video')},
      ];
      return defs.map(g => {
        if (!g.items.length) return '';
        const importedCount = g.items.reduce((sum, m) => sum + ((linkedByMedia[m.content.id] || []).length > 0 ? 1 : 0), 0);
        const meta = `${g.items.length} 个文件${importedCount ? ` · 已入库 ${importedCount}` : ''} · 点击展开查看`;
        const isOpen = openMediaGroups.has(g.key);
        return `<details class="mw-run-group ${g.tone}" data-g5-media-group="${g.key}" ${isOpen ? 'open' : ''}>
          <summary class="mw-run-group-summary">
            <span class="mw-group-left">
              <span class="mw-group-chevron" aria-hidden="true">${icon('chevron_right')}</span>
              <span class="mw-group-dot" aria-hidden="true"></span>
              <span class="mw-group-title">${e(g.label)}</span>
              <span class="mw-group-meta">${e(meta)}</span>
            </span>
            <span class="mw-count mw-group-count">${g.items.length}</span>
          </summary>
          <div class="mw-run-group-body">
            <div class="mw-group-items mw-media-group-items">
              ${g.items.map(m => {
                const linkedDocs = linkedByMedia[m.content.id] || [];
                return `<article class="c-item mw-card">
                  <div class="mw-card-top">
                    <div class="mw-card-title-wrap">
                      <strong>${e(m.content.name)}</strong>
                    </div>
                    <div class="mw-card-badges">
                      ${linkedDocs.length ? `<span class="mw-linked-pill" title="已导入个人资料库">已入库 ${linkedDocs.length}</span>` : ''}
                      <span class="mw-tag">${m.content.kind === 'video' ? '视频' : '音频'} · ${m.content.durationMs ? (m.content.durationMs / 1000).toFixed(1) + 's' : '待解码'} · v${m.revision}</span>
                    </div>
                  </div>
                  <div class="mw-card-actions">
                    ${button('播放原件', 'original', m.content.id)}
                    ${m.content.kind === 'audio' ? button('重新免费分段', 'prepare', m.content.processingMediaId ? 'media:' + m.content.processingMediaId : m.id, m.content.pendingConversion ? 'disabled' : '') : ''}
                    ${m.content.kind === 'video' ? button('开始视频研读', 'summarize-video', m.id, data.capabilities?.video ? '' : 'data-g5-disabled', 'button button-primary button-small') : ''}
                    ${button('删除', 'delete-media', m.id, '', 'button button-outline button-small mw-danger-btn')}
                  </div>
                </article>`;
              }).join('')}
            </div>
          </div>
        </details>`;
      }).join('');
    }
    function renderRunCard(r, linkedByRun) {
      const parts = r.content.videoStages || r.content.items || [];
      const total = Math.max(1, parts.length);
      const done = r.content.mode === 'prepare' && r.content.status === 'completed' ? parts.length : parts.filter(p => p.done).length;
      const pct = Math.min(100, Math.round(done / total * 100));
      const tone = statusTone[r.content.status] || 'is-muted';
      const active = ['queued','running'].includes(r.content.status);
      const sourceName = mediaNameForRun(r);
      const linkedDocs = linkedByRun[r.id] || [];
      return `<article class="c-item mw-card">
        <div class="mw-card-top">
          <div class="mw-card-title-wrap">
            <strong>${e(labels[r.content.mode] || r.content.mode)}</strong>
            ${sourceName ? `<span class="mw-card-sub" title="${e(sourceName)}">${e(sourceName)}</span>` : ''}
          </div>
          <div class="mw-card-badges">
            ${linkedDocs.length ? `<span class="mw-linked-pill" title="已导入个人资料库">已入库</span>` : ''}
            <span class="mw-status-pill ${tone}">${e(labels[r.content.status] || r.content.status)}</span>
          </div>
        </div>
        <div class="mw-progress-meta"><span>${active&&r.content.videoProgress ? e(r.content.videoProgress) : '处理进度'} · ${done} / ${total}</span><span>${pct}%</span></div>
        <div class="mw-progress-bar"><i style="width:${pct}%"></i></div>
        ${r.content.error ? `<p class="mw-card-err">${e(runError(r.content))}</p>` : ''}
        <div class="mw-card-actions">
          ${button('查看 / 核对 / 播放', 'run', r.id, '', 'button button-primary button-small')}
          ${['queued', 'running'].includes(r.content.status) ? button('取消执行', 'cancel', r.id) : ''}
          ${videoSynthesisTruncated(r.content)&&data.capabilities?.videoAudio
            ? button('只重试整理','resume',r.id)
            : ['unknown','cancelled','failed'].includes(r.content.status)&&r.content.mode!=='prepare'
              &&(r.content.mode!=='video-summary'||(data.capabilities?.video&&r.content.status==='unknown'))
              ? button('核对后恢复','resume',r.id) : ''}
          ${r.content.mode === 'prepare' && r.content.status === 'completed' ? button('分段转写', 'transcribe', r.id) + '<small class="mw-call-note">发送至外部语音服务，最多 ' + total + ' 次调用，可能产生费用</small>' : ''}
          ${button('删除', 'delete-run', r.id, '', 'button button-outline button-small mw-danger-btn')}
        </div>
      </article>`;
    }
    function runGroupsHtml(runs, linkedByRun) {
      if (!runs.length) {
        return `<div class="mw-empty">${icon('check_circle')}<p>暂无后台任务</p><span>分段、转写与视频研读任务会按状态归类显示在这里</span></div>`;
      }
      const defs = [
        {key: 'active', label: '进行中 / 等待中', tone: 'is-active', statuses: ['running', 'queued'], defaultOpen: true},
        {key: 'completed', label: '已完成', tone: 'is-ok', statuses: ['completed'], defaultOpen: false},
        {key: 'attention', label: '需核对 / 失败', tone: 'is-warn', statuses: ['unknown', 'failed'], defaultOpen: false},
        {key: 'cancelled', label: '已取消', tone: 'is-muted', statuses: ['cancelled'], defaultOpen: false},
      ];
      return defs.map(g => {
        const items = runs.filter(r => g.statuses.includes(r.content.status));
        if (!items.length) return '';
        const breakdown = Object.entries(items.reduce((acc, r) => {
          const name = labels[r.content.mode] || r.content.mode;
          acc[name] = (acc[name] || 0) + 1;
          return acc;
        }, {})).map(([k, v]) => `${k} ${v}`).join(' · ');
        const isOpen = openRunGroups.has(g.key) || (g.defaultOpen && !closedRunGroups.has(g.key));
        return `<details class="mw-run-group ${g.tone}" data-g5-group="${g.key}" ${isOpen ? 'open' : ''}>
          <summary class="mw-run-group-summary">
            <span class="mw-group-left">
              <span class="mw-group-chevron" aria-hidden="true">${icon('chevron_right')}</span>
              <span class="mw-group-dot" aria-hidden="true"></span>
              <span class="mw-group-title">${e(g.label)}</span>
              <span class="mw-group-meta">${e(breakdown)}</span>
            </span>
            <span class="mw-count mw-group-count">${items.length}</span>
          </summary>
          <div class="mw-run-group-body">
            <div class="mw-group-bar">
              <span>展开共 ${items.length} 条记录</span>
              ${button('清空本组', 'delete-group', g.key, '', 'button button-outline button-small mw-danger-btn')}
            </div>
            <div class="mw-group-items">
              ${items.map(r => renderRunCard(r, linkedByRun)).join('')}
            </div>
          </div>
        </details>`;
      }).join('');
    }
    function bindDropzones(root) {
      for (const zone of root.querySelectorAll('.mw-dropzone')) {
        const input=zone.querySelector('input');
        zone.ondragover=event=>{event.preventDefault();zone.classList.add('is-over');};
        zone.ondragleave=()=>zone.classList.remove('is-over');
        zone.ondrop=event=>{
          event.preventDefault();
          event.stopPropagation();
          zone.classList.remove('is-over');
          if(event.dataTransfer.files.length!==1) return toast('请每次选择一个文件。');
          input.files=event.dataTransfer.files;
          input.dispatchEvent(new Event('change',{bubbles:true}));
        };
      }
    }
    function draw() {
      const root=document.querySelector('#g5Workspace');if(!root)return;
      if(!data){
        root.innerHTML=`<div class="mw-shell"><div class="mw-loading" role="status">${icon('sync')}<span>正在加载音视频工坊与多模态服务状态…</span></div></div>`;
        return;
      }
      if (!['audio', 'video'].includes(studioTab)) studioTab = 'audio';
      const originals=(data.media||[]).filter(m=>m.content.kind!=='image'&&!m.content.originalMediaId);
      const runs=(data.runs||[]).filter(r=>r.content.mode!=='synthesize').slice().reverse();
      const linkedByMedia = data.linkedDocuments?.byMediaId || {};
      const linkedByRun = data.linkedDocuments?.byRunId || {};
      const vModel = data.videoModel || 'kimi-k3.1-pro';
      const cards=[
        {id:'audio',icon:'mic',tone:'is-indigo',title:'课堂录音转写',badge:'ASR 语音入库'},
        {id:'video',icon:'smart_display',tone:'is-sky',title:'视频研读',badge:vModel}
      ];
      root.innerHTML=`<div class="mw-shell">
        <header class="mw-hero">
          <div class="mw-hero-main">
            <div class="mw-hero-crumbs">
              <a class="mw-back-link" href="#space/knowledge">${icon('arrow_back')}<span>返回个人资料库</span></a>
              <span class="mw-eyebrow">${icon('graphic_eq')}<span>个人资料库 · 多模态学习闭环</span></span>
            </div>
            <h2>课堂录音与视频研读</h2>
            <p class="mw-hero-desc">上传课堂录音或课程视频，自动整理并存入个人资料库，随时让 AI 伴学助手按课堂原文溯源答疑。</p>
          </div>
          <div class="mw-hero-side">
            <div class="mw-cap-list">
              ${capPill('语音转写 ASR', Boolean(data.capabilities?.asr))}
              ${capPill('视频研读 ' + vModel, Boolean(data.capabilities?.video), '已就绪', data.videoUnavailableReason==='VIDEO_DECODER_NOT_CONFIGURED'?'缺少解码工具':'未配置')}
            </div>
            <div class="mw-hero-actions">
              <button type="button" class="mw-icon-btn" data-g5="refresh" title="刷新状态与列表">${icon('refresh')}<span>刷新</span></button>
            </div>
          </div>
        </header>

        <section class="mw-modes" role="tablist" aria-label="选择多模态工作流">
          ${cards.map(c=>`<button type="button" role="tab" aria-selected="${studioTab===c.id?'true':'false'}" class="mw-mode-card ${c.tone} ${studioTab===c.id?'is-active':''}" data-g5="tab" data-id="${c.id}">
            <span class="mw-mode-lead">
              <span class="mw-mode-ico">${icon(c.icon)}</span>
              <strong>${e(c.title)}</strong>
            </span>
            <span class="mw-mode-badge">${e(c.badge)}</span>
          </button>`).join('')}
        </section>

        <section class="mw-stage" aria-live="polite">
          ${studioStageHtml()}
        </section>

        <section class="mw-shelf">
          <div class="mw-panel">
            <div class="mw-panel-head">
              <div>${icon('folder_open')}<h3>历史音视频原件库</h3></div>
              <span class="mw-count">${originals.length}</span>
            </div>
            <div class="mw-list mw-run-groups" aria-label="按类型分组的历史音视频原件">
              ${mediaGroupsHtml(originals, linkedByMedia)}
            </div>
          </div>

          <div class="mw-panel">
            <div class="mw-panel-head">
              <div>${icon('schedule')}<h3>处理进度与结果</h3></div>
              <span class="mw-count">${runs.length}</span>
            </div>
            <div class="mw-list mw-run-groups" aria-label="按状态分组的任务记录">
              ${runGroupsHtml(runs, linkedByRun)}
            </div>
          </div>
        </section>
      </div>`;
      bindDropzones(root);
      availability();
    }
    async function work(fn) {if(busy)return;busy=true;availability();const version=epoch;try{await fn();if(version===epoch)await load();}catch(error){if(version===epoch)toast(error.name==='NotAllowedError'?'浏览器限制了自动播放，请点击音频控件播放。':errors[error.code||error.message]||error.message||'操作未完成');}finally{busy=false;availability();if(recorder?.state==='recording'){const stop=document.querySelector('[data-g5=record-stop]');if(stop)stop.disabled=false;const status=document.querySelector('#g5Recording');if(status)status.textContent='正在录音，停止后保存分段。';}}}
    async function decodeInBrowserToWav(file) {
      const Audio=window.AudioContext||window.webkitAudioContext,context=new Audio();
      let decoded;try{decoded=await context.decodeAudioData(await file.arrayBuffer());}finally{await context.close();}
      if(decoded.duration>3600)throw Error('当前每个录音最多一小时，请分成课次。');
      const output=new OfflineAudioContext(1,Math.ceil(decoded.duration*16000),16000),source=output.createBufferSource();source.buffer=decoded;source.connect(output.destination);source.start();
      const samples=(await output.startRendering()).getChannelData(0),buffer=new ArrayBuffer(44+samples.length*2),view=new DataView(buffer);
      function word(at,text){for(let i=0;i<text.length;i++)view.setUint8(at+i,text.charCodeAt(i));}
      word(0,'RIFF');view.setUint32(4,buffer.byteLength-8,true);word(8,'WAVEfmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,16000,true);view.setUint32(28,32000,true);view.setUint16(32,2,true);view.setUint16(34,16,true);word(36,'data');view.setUint32(40,samples.length*2,true);
      for(let i=0;i<samples.length;i++){const n=Math.max(-1,Math.min(1,samples[i]));view.setInt16(44+i*2,n<0?n*32768:n*32767,true);}
      return new Blob([buffer],{type:'audio/wav'});
    }
    async function upload(file, seconds=60) {
      if(!file?.size)throw Error('没有可处理的音频数据，请重新录制或选择有效音频文件。');
      if(file.size>120*1024*1024)throw Error('音频文件须在120MB内。');
      const version=epoch;
      const rawName=file.name||'课堂录音.wav';
      const isWav=file.type==='audio/wav'||/\.wav$/i.test(rawName);
      const ext=(rawName.split('.').pop()||'').toLowerCase();
      const extMime={m4a:'audio/mp4',mp4:'audio/mp4',mp3:'audio/mpeg',aac:'audio/aac',flac:'audio/flac',ogg:'audio/ogg',webm:'audio/webm',wav:'audio/wav'}[ext]||'application/octet-stream';
      const uploadMime=extMime!=='application/octet-stream'?extMime:((file.type&&file.type.includes('/'))?file.type.split(';')[0].trim().toLowerCase():'application/octet-stream');
      let media;
      if (isWav) {
        try {
          media = await api('upload?name='+encodeURIComponent(rawName), new Blob([file], {type:'audio/wav'}));
        } catch (err) {
          if (!data?.capabilities?.audioTranscode || !['INVALID_PCM_WAV', 'PCM_WAV_REQUIRED'].includes(err.code || err.message)) throw err;
        }
      }
      if (!media) {
        const original = await api('upload-original?name='+encodeURIComponent(rawName), new Blob([file], {type: uploadMime}));
        if (version !== epoch) throw Error('课程已切换，原件保留在原课程，未继续转换。');
        if (data?.capabilities?.audioTranscode) {
          media = await api('audio/convert', {mediaId: original.content.id, mediaVersion: original.revision});
        } else {
          const wav = await decodeInBrowserToWav(file);
          if (version !== epoch) throw Error('课程已切换，本次没有上传到其他课程。');
          const originalQuery = '&originalId='+encodeURIComponent(original.content.id)+'&originalVersion='+original.revision;
          const wavName = rawName.replace(/\.[^/.]+$/, '') + '.wav';
          media = await api('upload?name='+encodeURIComponent(wavName)+originalQuery, wav);
        }
      }
      if (version !== epoch) throw Error('课程已切换，本次没有上传到其他课程。');
      return api('prepare',{mediaId:media.content.id,mediaVersion:media.revision,seconds,confirmed:true,operationId:uid()});
    }
    async function waitJob(job) {for(let i=0;i<600;i++){const value=await fetchJob(job.id);if(['failed','cancelled','unknown'].includes(value.status))throw Error('资料处理未完成：'+value.status);if(value.status==='succeeded')return value;await new Promise(r=>setTimeout(r,150));}throw Error('已停止等待，后台结果请到任务中心核对。');}
    async function fetchJob(id) {const bootstrap=await fetch('/api/platform/bootstrap').then(r=>r.json());return fetch('/api/platform/jobs/status?id='+encodeURIComponent(id),{headers:{'X-Xueya-Token':bootstrap.token}}).then(r=>r.json()).then(v=>v.job);}
    async function videoNativeUpload(file) {
      if(!file?.size)throw Error('INVALID_VIDEO_FILE');
      if(file.size>videoLimit())throw Error('VIDEO_TOO_LARGE_FOR_NATIVE');
      const extension=file.name.split('.').pop().toLowerCase();
      const mime={mp4:'video/mp4',webm:'video/webm'}[extension];
      if(!mime)throw Error('UNSUPPORTED_VIDEO_CONTAINER');
      const version=epoch,video=document.createElement('video'),source=url(file);
      video.preload='metadata';
      try {
        const durationMs=await new Promise((resolve,reject)=>{
          let timeout;
          const cleanup=()=>{clearTimeout(timeout);video.removeEventListener('loadedmetadata',ready);video.removeEventListener('error',failed);};
          const failed=()=>{cleanup();reject(Error('INVALID_VIDEO_FILE'));};
          const ready=()=>{
            cleanup();
            if(!video.videoWidth){reject(Error('INVALID_VIDEO_FILE'));return;}
            if(Number.isFinite(video.duration)&&video.duration>0){resolve(Math.ceil(video.duration*1000));return;}
            // Some WebM recordings omit duration until the file is scanned.
            const scanTimeout=setTimeout(()=>reject(Error('INVALID_VIDEO_DURATION')),10000);
            video.addEventListener('seeked',()=>{
              clearTimeout(scanTimeout);
              const end=Number.isFinite(video.duration)?video.duration:video.currentTime;
              if(end>0&&end<=(data?.maxVideoDurationMs||500000)/1000)resolve(Math.ceil(end*1000));
              else reject(Error('INVALID_VIDEO_DURATION'));
            },{once:true});
            video.currentTime=1e8;
          };
          video.addEventListener('loadedmetadata',ready,{once:true});
          video.addEventListener('error',failed,{once:true});
          timeout=setTimeout(failed,15000);
          video.src=source;
        });
        if(durationMs>(data?.maxVideoDurationMs||500000))throw Error('INVALID_VIDEO_DURATION');
        if(version!==epoch)return;
        const query=new URLSearchParams({name:file.name,durationMs:String(durationMs)});
        const uploaded=await api('video/upload?'+query,new File([file],file.name,{type:mime}));
        if(version!==epoch)return;
        await load();
        if(version!==epoch)return;
        if(data?.capabilities?.video)confirmation('video-summary',uploaded);
        else toast('视频原件已保存。 '+(errors[data?.videoUnavailableReason]||''));
      } finally {video.removeAttribute('src');video.load();URL.revokeObjectURL(source);urls.delete(source);}
    }
    function confirmDeleteMedia(media) {
      const linkedDocs = data?.linkedDocuments?.byMediaId?.[media.content.id] || [];
      const relatedIds = new Set([media.content.id, media.content.processingMediaId].filter(Boolean));
      const relatedRuns = (data?.runs || []).filter(r => relatedIds.has(r.content.mediaId));
      const docListHtml = linkedDocs.length
        ? `<div class="mw-delete-box"><strong>同步从个人资料库删除以下 ${linkedDocs.length} 份资料：</strong><ul>${linkedDocs.map(d => `<li>${e(d.name)}</li>`).join('')}</ul></div>`
        : '<p class="mw-dialog-lead">该原件当前没有已导入到个人资料库的文档。</p>';
      modal('确认删除音视频原件', `
        <p class="mw-dialog-lead">确定删除原件 <strong>${e(media.content.name)}</strong> 吗？</p>
        <p class="mw-dialog-lead">此操作将同时清理 <strong>${relatedRuns.length}</strong> 条关联的处理记录，并同步删除个人资料库中由该原件导入的对应资料（AI 伴学助手也将不再检索这些内容）。</p>
        ${docListHtml}
        <div class="mw-card-actions">
          ${button('取消', 'close')}
          ${button('确认删除并同步清理', 'confirm-delete-media', media.id, '', 'button button-primary button-small mw-danger-solid-btn')}
        </div>
      `);
    }
    function confirmDeleteRuns(runIds, title) {
      const byRun = data?.linkedDocuments?.byRunId || {};
      const linkedDocs = [];
      const seen = new Set();
      for (const rid of runIds) {
        for (const doc of (byRun[rid] || [])) {
          if (!seen.has(doc.id)) { seen.add(doc.id); linkedDocs.push(doc); }
        }
      }
      const docListHtml = linkedDocs.length
        ? `<div class="mw-delete-box"><strong>同时从个人资料库移除以下 ${linkedDocs.length} 份关联资料：</strong><ul>${linkedDocs.map(d => `<li>${e(d.name)}</li>`).join('')}</ul></div>`
        : '';
      modal(title, `
        <p class="mw-dialog-lead">确定删除选中的 <strong>${runIds.length}</strong> 条任务记录吗？音视频原件本身会保留。</p>
        ${docListHtml}
        <div class="mw-card-actions">
          ${button('取消', 'close')}
          ${button('确认删除', 'confirm-delete-runs', JSON.stringify(runIds), '', 'button button-primary button-small mw-danger-solid-btn')}
        </div>
      `);
    }
    function confirmation(mode, target, resume=false, defaultTask='summary') {
      const c=target.content;
      const items=resume?c.items:mode==='transcribe'?c.items:mode==='video'?c.frames:mode==='video-summary'?[{done:false}]:c.segments;
      const count=Math.max(1, items.filter(p=>!p.done&&p.kind!=='pause').length);
      activeRun=resume?target:null;
      const isNativeVideo=mode==='video-summary';
      if(isNativeVideo&&!data.capabilities?.videoAudio&&!resume)defaultTask='visuals';
      const taskOptions=Object.entries(videoTasks).map(([key,label])=>
        `<option value="${key}" ${key===defaultTask?'selected':''} ${key!=='visuals'&&!data.capabilities?.videoAudio?'disabled':''}>${e(label)}</option>`).join('');
      const taskControls=resume ? '' : `
        <label class="form-field mw-field"><span>研读方式</span><select name="task">${taskOptions}</select></label>
        <label class="form-field mw-field"><span>问题或关注点</span><textarea name="focus" rows="3" maxlength="600"
          placeholder="例如：老师如何解释板书上的递推公式？" ${defaultTask==='qa'?'required':''}></textarea></label>`;
      const resumeSynthesis=isNativeVideo&&resume&&videoSynthesisTruncated(c);
      const lead=resumeSynthesis
        ? '将使用已保存的画面笔记和音轨转写，只发起 1 次文本整理调用。请先核对上次调用的账单。'
        : isNativeVideo
        ? `原视频发送给 Kimi 研读画面。总结、知识点、大纲和问答会额外发送音轨给 MiMo ASR，并由 DeepSeek 整理画面笔记与转写。${data.capabilities?.videoAudio?'':'当前仅画面提取可用。'}${resume?'请先核对上一请求的账单。':''}`
        : `最多处理 ${count} 段/画面，每段一次请求。金额由供应商实际计费；没有可靠账单时不估价。${resume?'已有成功段会保留；未知段可能已收费，请先核对。':''}`;
      modal(isNativeVideo?'确认开始视频研读':'核对外部服务调用',`<p class="mw-dialog-lead">${lead}</p>${form('start',`<input type="hidden" name="mode" value="${mode}"><input type="hidden" name="id" value="${e(target.id)}"><input type="hidden" name="resume" value="${resume?'1':''}">${isNativeVideo?taskControls+`<p data-video-calls role="status"></p><input type="hidden" name="maxCalls" value="${data.videoMaxCalls||7}">`:field('本次调用次数上限','maxCalls',count,'number')}${mode==='synthesize'?['A','B'].map(s=>`<label class="form-field mw-field"><span>角色 ${s} 音色</span><select name="voice${s}">${data.voices.map(v=>`<option ${v===(s==='A'?'冰糖':'苏打')?'selected':''}>${e(v)}</option>`).join('')}</select></label>`).join(''):''}${resume?check('reviewedUnknown','我已核对服务商和已完成片段，明确恢复未完成部分'):''}${check('allowApi',isNativeVideo?'同意按所选方式使用外部服务，并接受本次调用费用':'同意将对应资料发送至已配置的外部 API，并接受本次费用')}`,isNativeVideo?'提交视频研读':'明确提交本次任务')}`);
      if(isNativeVideo){
        const form=dialog.querySelector('form');
        form.dataset.videoDuration=String(c.durationMs||c.items?.[0]?.endMs||0);
        if(resume&&c.videoStages?.length){
          const pending=c.videoStages.filter(part=>!part.done).length;
          form.elements.maxCalls.value=String(pending);
          form.querySelector('[data-video-calls]').textContent='本次最多调用 '+pending+' 次。';
        }else{
          videoCallBudget(form,Number(form.dataset.videoDuration),resume?c.videoTask:'');
        }
      }
    }
    function videoCallBudget(form, duration, override) {
      const task=override||form.elements.task?.value;
      const combined=Math.min(data.videoMaxCalls||7,2+Math.ceil((duration||500000)/120000));
      const count=task==='visuals'?1:combined;
      form.elements.maxCalls.value=String(task==='visuals'?1:(data.videoMaxCalls||7));
      form.querySelector('[data-video-calls]').textContent=
        task==='visuals'?'最多调用 Kimi 1 次。':'预计 '+count+' 次调用，最多 '+(data.videoMaxCalls||7)+' 次。服务会在调用前检查实际音轨时长。';
    }
    function audioReviewHtml(partial, row) {
      return `<div class="mw-review">${partial}
        <div class="mw-review-foot">
          <label class="c-choice mw-choice"><input type="checkbox" data-review-all> 勾选全部片段</label>
          <span role="status" data-review-status></span>
          ${button('导入个人资料库','import',row.id,'','button button-primary mw-primary-btn')}
        </div></div>`;
    }

    function bindAudioReview(row) {
      const reviewCourse=course;
      const box=dialog.querySelector('.mw-review');
      const all=box.querySelector('[data-review-all]');
      const status=box.querySelector('[data-review-status]');
      const parts=[...box.querySelectorAll('[data-g5-transcript]')].map((el,i)=>{
        const check=el.querySelector('[name=reviewed]');
        const text=el.querySelector('textarea');
        check.checked=!!row.content.items[i].reviewed;
        text.placeholder='此段无转写文字，可补充内容或核对后留空';
        return {id:el.dataset.g5Transcript,check,text};
      });
      let dirty=false, pending, delay;
      function update(message) {
        const count=parts.filter(p=>p.check.checked).length;
        all.checked=count===parts.length;
        all.indeterminate=count>0&&!all.checked;
        status.textContent='已核对 '+count+' / '+parts.length+' 段'+(message?' · '+message:'');
      }
      async function save() {
        while (dirty) {
          dirty=false;
          const items=parts.map(p=>({id:p.id,text:p.text.value,reviewed:p.check.checked}));
          try {
            const result=await window.XueyaPlatform.learningRequest('media-workspace/transcript/save',{
              courseId:reviewCourse,method:'POST',body:{id:row.id,revision:row.revision,items,
                confirmed:true,autosave:true,operationId:uid()}
            });
            row.revision=result.revision;
            row.content=result.content;
          } catch(error) {
            dirty=true;
            update('保存失败，请重试');
            throw error;
          }
        }
        update('已自动保存');
      }
      function flush() {
        clearTimeout(delay);
        if (!pending && dirty) pending=save().finally(()=>{pending=null;});
        return pending;
      }
      function changed(event) {
        if (event.target===all) parts.forEach(p=>{p.check.checked=all.checked;});
        dirty=true;
        update('保存中…');
        clearTimeout(delay);
        delay=setTimeout(()=>flush()?.catch(err=>toast(errors[err.code]||'自动保存失败，请重试')),event.target===all||event.target.type==='checkbox'?0:350);
      }
      box.addEventListener('input',changed);
      box.flushReview=flush;
      dialog.oncancel=event=>{
        if(!dialog.contains(box)) return;
        const saving=flush();
        if(saving){
          event.preventDefault();
          saving.then(()=>dialog.close()).catch(()=>toast('保存失败，请重试。'));
        }
      };
      update('');
    }

    async function showRun(row) {
      activeRun=row;const c=row.content,completed=c.status==='completed';
      if(c.mode==='video-summary'){
        const taskLabel=videoTasks[c.videoTask]||videoTasks.summary;
        const item=(c.items||[])[0]||{};
        const transcript=(c.videoStages||[]).filter(part=>part.kind==='asr'&&part.done);
        const resumeSynthesis=videoSynthesisTruncated(c);
        const model=resumeSynthesis?data?.videoTextModel:item.model||c.videoModel||data?.videoModel;
        const message=c.error?runError(c):c.videoProgress||(c.status==='running'?'正在处理视频。':'任务等待处理。');
        const richHtml=item.text?window.XueyaRich.render(item.text,{allowedUrls:[]}):`<p class="mw-dialog-lead" role="status">${e(message)}</p>`;
        modal(taskLabel+' · '+(labels[c.status]||c.status),`
          <div class="mw-card-actions">
            ${button('刷新进度','run',row.id)}
            ${resumeSynthesis&&data?.capabilities?.videoAudio?button('只重试整理','resume',row.id):''}
            ${completed&&item.text?button('存入个人资料库','import',row.id,'','button button-primary button-small'):''}
            ${c.mediaId?button('回看原视频','seek','0'):''}
            ${completed&&data?.capabilities?.videoAudio?button('向视频追问','question-video',c.mediaId):''}
          </div>
          <p class="mw-dialog-lead">${e(model||'')}${c.question?' · '+e(c.question):''}</p>
          <audio id="g5Player" controls preload="none" hidden></audio>
          <video id="g5VideoPlayer" controls preload="none" hidden style="max-width:100%;border-radius:12px;margin-bottom:10px"></video>
          <p id="g5PlayStatus" role="status"></p>
          <article class="c-item mw-card mw-summary-preview"><div class="rich-content">${richHtml}</div></article>
          ${(completed||resumeSynthesis)&&transcript.length?`<details class="mw-summary-edit"><summary>查看 MiMo 课堂转写</summary>
            ${transcript.map(p=>`<p><strong>${e((p.startMs/1000).toFixed(1)+'–'+(p.endMs/1000).toFixed(1)+' 秒')}</strong> ${e(p.text||'本段未识别到语音')}</p>`).join('')}
          </details>`:''}
          ${completed&&item.text?`<details class="mw-summary-edit"><summary>微调总结正文后再入库（可选）</summary>${form('transcript-save',`<fieldset data-g5-transcript="${e(item.id||'summary-0')}" data-time="">${area('编辑视频学习总结（Markdown）','text',item.text)}${check('reviewed','我已核对这份视频总结')}</fieldset>${check('confirmed','保存修改后的总结')}`,'保存修订')}</details>`:''}
        `);
        dialog.dataset.videoRun=row.id;
        player=document.querySelector('#g5Player');
        return;
      }
      const partial=c.items.map((p,i)=>`<article class="c-item mw-card"><strong>${i+1}. ${e(p.kind||('timeMs'in p?'采样画面':'录音片段'))}</strong><p class="mw-seg-meta">${p.startMs!==undefined?(p.startMs/1000).toFixed(3)+'–'+(p.endMs/1000).toFixed(3)+'秒（片段精度）':p.timeMs!==undefined?(p.timeMs/1000).toFixed(3)+'秒的采样画面':'角色 '+e(p.speaker||'')}</p><div class="mw-card-actions">${p.audioHash?button(c.mode==='synthesize'?'播放本段':'回放本段','play',String(i)):''}${c.mediaId?button('回到原件位置','seek',String(i)):''}</div>${p.analysis?`<h4>画面观察（待核对）</h4><ul>${p.analysis.observations.map(t=>'<li>'+e(t)+'</li>').join('')}</ul><h4>不确定内容</h4><p>${e(p.analysis.uncertainties.join('；')||'服务未标出不确定项，仍需人工核对。')}</p><h4>推断（不能当作画面事实）</h4><p>${e(p.analysis.inferences.join('；')||'没有额外推断。')}</p>`:''}${['transcribe','video'].includes(c.mode)&&completed?`<fieldset data-g5-transcript="${e(p.id)}" data-time="${p.timeMs??''}">${area('核对并修正转写或画面说明','text',p.text)}${check('reviewed',c.mode==='video'?'我已查看原画面并核对说明':'我已听原片段并核对这段文字')}</fieldset>`:`<p>${e(p.kind==='pause'?'回忆留白 '+p.pauseSeconds+' 秒':p.text||'等待处理')}</p>`}</article>`).join('');
      const recalls=c.mode==='synthesize'?(data.cards||[]).filter(card=>data.scripts.find(s=>s.id===c.scriptId)?.content.cardIds?.includes(card.id)):[];
      modal(labels[c.mode]+' · '+(labels[c.status]||c.status),`<div class="mw-card-actions">${button('刷新进度与结果','run',row.id)}${c.mode==='synthesize'&&completed?button('按顺序播放（含回忆留白）','play-all','','','button button-primary button-small')+button('停止播放 / 留白','stop')+button('下载音频、脚本与字幕','export',row.id):''}</div><p class="mw-dialog-lead">仅片段对齐，不提供逐字时间。${c.coverage?'只覆盖 '+c.items.length+' 个采样画面，不代表整段视频。':''}</p><audio id="g5Player" controls preload="none"></audio><video id="g5VideoPlayer" controls preload="none" hidden style="max-width:100%"></video><p id="g5PlayStatus" role="status"></p>${c.mode==='transcribe'&&completed?audioReviewHtml(partial,row):c.mode==='video'&&completed?form('transcript-save',partial+check('confirmed','确认保存逐段修订，原识别结果仍保留'),'保存已核对转写')+button('确认导入资料并关联原件片段','import',row.id,'','button button-primary button-small'):partial}${recalls.map(card=>`<article class="c-item mw-card"><h3>实际回忆：${e(card.content.prompt)}</h3><details><summary>回忆后核对答案</summary><p>${e(card.content.answer)}</p></details><p>以下是你明确提交的自评，会写入原 FSRS 复习记录：</p><div class="mw-card-actions">${[1,2,3,4].map((rating,i)=>button(['没想起来','困难','想起来了','很轻松'][i],'rate',card.id,`data-rating="${rating}"`)).join('')}</div></article>`).join('')}<p class="mw-dialog-foot">播放、结束或下载不会更新掌握度。<a href="#space/practice" data-g5="practice">进入题库实际作答 →</a></p>`);
      if (c.mode==='transcribe') {
        if(completed) bindAudioReview(row);
        else dialog.dataset.videoRun=row.id;
      }
      player=document.querySelector('#g5Player');
    }
    async function play(index, sequence=false) {
      stop();const row=activeRun,part=row?.content.items[index];if(!part)return;
      const marker=()=>{try{localStorage.setItem((window.XueyaDataKey||((key)=>key))('xueya-g5-position:'+course+':'+row.id),JSON.stringify({index,at:Date.now(),masteryUpdated:false}));}catch{}};marker();
      const status=document.querySelector('#g5PlayStatus');
      if(part.kind==='pause'){status.textContent='请闭卷回忆，留白 '+part.pauseSeconds+' 秒。';timer=setTimeout(()=>{if(sequence)void play(index+1,true).catch(err=>toast(err.message));},part.pauseSeconds*1000);return;}
      player.hidden=false;document.querySelector('#g5VideoPlayer').hidden=true;player.src=url(await blob('audio?'+new URLSearchParams({id:row.id,part:part.id})));status.textContent='第 '+(index+1)+' 段：'+(part.text||'原始录音片段');
      player.onended=()=>{if(sequence)void play(index+1,true).catch(err=>toast(err.message));else status.textContent='播放结束；尚未提交学习评分。';};await player.play();
    }
    async function seek(index) {
      stop();const c=activeRun.content,part=c.items[index];const processed=data.media.find(m=>m.content.id===c.mediaId),original=processed?.content.originalMediaId?data.media.find(m=>m.content.id===processed.content.originalMediaId):processed;const expected=processed?.content.originalMediaVersion??c.mediaVersion;if(!original||original.revision!==expected)throw Error('原件已变化，请刷新核对。');
      const audio=original.content.kind==='video'?document.querySelector('#g5VideoPlayer'):player;
      audio.hidden=false;audio.src=url(await blob('library/media-original?'+new URLSearchParams({id:original.content.id,version:expected}),{platform:true}));
      audio.onloadedmetadata=()=>{audio.currentTime=(part.startMs??part.timeMs??0)/1000;};audio.preload='metadata';audio.load();
      if(audio!==player)player.hidden=true;
    }
    document.addEventListener('toggle', event => {
      const details = event.target;
      if (!(details instanceof HTMLDetailsElement)) return;
      if (details.matches('#g5Workspace details[data-g5-group]')) {
        const key = details.dataset.g5Group;
        if (details.open) { openRunGroups.add(key); closedRunGroups.delete(key); }
        else { openRunGroups.delete(key); closedRunGroups.add(key); }
      } else if (details.matches('#g5Workspace details[data-g5-media-group]')) {
        const key = details.dataset.g5MediaGroup;
        if (details.open) openMediaGroups.add(key);
        else openMediaGroups.delete(key);
      }
    }, {capture: true});
    document.addEventListener('click', event=>{
      const el=event.target.closest('[data-g5]');if(!el)return;event.preventDefault();const action=el.dataset.g5,id=el.dataset.id;
      if(action==='tab'){if(['audio','video'].includes(id)){studioTab=id;draw();}return;}
      if(action==='refresh'){void load().then(()=>toast('已刷新工坊状态')).catch(err=>toast(err.message));return;}
      if(action==='source-close'){referenceDialog.close();return;}if(action==='close'){
        const saving=dialog.querySelector('.mw-review')?.flushReview();
        if(saving) saving.then(()=>dialog.close()).catch(()=>toast('保存失败，请检查网络后重试。'));
        else dialog.close();
        return;
      }if(action==='record-stop'){if(recorder?.state==='recording')recorder.stop();return;}if(action==='stop'){stop();return;}if(action==='practice'){dialog.close();location.hash='space/practice';return;}
      if(action==='delete-media'){const media=data?.media?.find(m=>m.id===id);if(media)confirmDeleteMedia(media);return;}
      if(action==='delete-run'){confirmDeleteRuns([id],'确认删除任务记录');return;}
      if(action==='delete-group'){
        const groupMap={active:['running','queued'],completed:['completed'],attention:['unknown','failed'],cancelled:['cancelled']};
        const statuses=groupMap[id]||[];
        const runIds=(data?.runs||[]).filter(r=>r.content.mode!=='synthesize'&&statuses.includes(r.content.status)).map(r=>r.id);
        if(runIds.length)confirmDeleteRuns(runIds,'确认清空本组记录');
        return;
      }
      void work(async()=>{
        const editor=dialog?.open && dialog.querySelector('.mw-review');
        if(editor && action==='run') await editor.flushReview();
        if(action==='source'){const value=await window.XueyaPlatform.learningRequest('search/read?'+new URLSearchParams({kind:'source',id}),{courseId:course});const source=value.source;if(!referenceDialog){referenceDialog=document.createElement('dialog');referenceDialog.id='g5SourceDialog';referenceDialog.className='source-dialog c-dialog mw-dialog';document.body.append(referenceDialog);}referenceDialog.innerHTML=`<div class="dialog-head mw-dialog-head"><strong>${e(source.title||'课程原文')}</strong>${button('关闭原文','source-close')}</div><div class="c-dialog-body mw-dialog-body"><p>${e(source.location||'原文片段')}</p><blockquote>${e(source.quote)}</blockquote><p>这是当前课程服务端重新读取的原文。</p></div>`;referenceDialog.showModal();}if(action==='run')await showRun(await api('result?id='+encodeURIComponent(id)));
        if(action==='confirm-delete-media'){
          const res=await api('media/delete',{id});
          dialog?.close();
          window.dispatchEvent(new CustomEvent('xueya:knowledge-changed',{detail:{deletedDocumentIds:res.deletedDocumentIds||[]}}));
          const docCount=(res.deletedDocumentIds||[]).length,runCount=(res.deletedRunIds||[]).length;
          toast(`已删除原件${runCount?`，清理 ${runCount} 条任务记录`:''}${docCount?`，并同步从个人资料库移除 ${docCount} 份关联资料`:''}。`);
        }
        if(action==='confirm-delete-runs'){
          const ids=JSON.parse(id||'[]');
          const res=await api('run/delete',{ids,deleteDocuments:true});
          dialog?.close();
          window.dispatchEvent(new CustomEvent('xueya:knowledge-changed',{detail:{deletedDocumentIds:res.deletedDocumentIds||[]}}));
          const docCount=(res.deletedDocumentIds||[]).length;
          toast(`已删除 ${(res.deletedRunIds||[]).length} 条任务记录${docCount?`，并同步从个人资料库移除 ${docCount} 份关联资料`:''}。`);
        }
        if(action==='prepare'){const media=data.media.find(m=>m.id===id);await api('prepare',{mediaId:media.content.id,mediaVersion:media.revision,seconds:60,confirmed:true,operationId:uid()});}
        if(action==='transcribe'){
          const prepared=data.runs.find(r=>r.id===id).content;
          const maxCalls=prepared.items.length;
          if (!maxCalls || maxCalls>120) throw Error('片段数应为 1～120，请调整切段时长后重新分段。');
          const result=await api('transcribe',{preparedId:id,mediaId:prepared.mediaId,
            mediaVersion:prepared.mediaVersion,confirmed:true,allowApi:true,maxCalls,operationId:uid()});
          await showRun(result);
        }
        if(action==='summarize-video')confirmation('video-summary',data.media.find(m=>m.id===id));
        if(action==='question-video')confirmation('video-summary',data.media.find(m=>m.content.id===id),false,'qa');
        if(action==='resume'){const row=data.runs.find(s=>s.id===id);confirmation(row.content.mode,row,true);}
        if(action==='cancel')await api('cancel',{id});
        if(action==='play')await play(Number(id));
        if(action==='play-all'){const previous=JSON.parse(localStorage.getItem((window.XueyaDataKey||((key)=>key))('xueya-g5-position:'+course+':'+activeRun.id))||'{}');await play(Number.isInteger(previous.index)?previous.index:0,true);}
        if(action==='seek')await seek(Number(id));
        if(action==='export'){const file=await blob('export?id='+encodeURIComponent(id)),a=document.createElement('a');a.href=url(file);a.download='星途复习音频.zip';a.click();}
        if(action==='import'){
          const box=dialog.querySelector('.mw-review');
          if (box) {
            await box.flushReview();
            const missing=box.querySelector('[name=reviewed]:not(:checked)');
            if(missing){missing.focus();throw Error('请核对剩余片段，或勾选全部片段。');}
          }
          const row=box?activeRun:await api('result?id='+encodeURIComponent(id));
          if(!row.content.items.every(p=>p.reviewed))throw Error('请先完成核对。');
          const inputs=box?.querySelectorAll('input,textarea')||[];
          inputs.forEach(input=>input.disabled=true);
          try {
            const result=await api('transcript/import',{id,revision:row.revision,confirmed:true,operationId:row.content.mode==='video-summary'?'video-import-'+row.id+'-'+row.revision:uid()});await waitJob(result.job);await api('transcript/link',{id,revision:row.revision,documentId:result.documentId,confirmed:true});window.dispatchEvent(new CustomEvent('xueya:knowledge-changed',{detail:{importedDocumentId:result.documentId}}));toast(row.content.mode==='video-summary'?'研读结果已存入个人资料库，可用于资料检索和问答。':'转写已导入个人资料库，并关联到原件片段。');
          } finally {
            inputs.forEach(input=>input.disabled=false);
          }
        }
        if(action==='original'){const m=data.media.find(m=>m.content.id===id);modal(m.content.name,`<${m.content.kind==='video'?'video':'audio'} id="g5Original" controls style="max-width:100%"></${m.content.kind==='video'?'video':'audio'}>`);document.querySelector('#g5Original').src=url(await blob('library/media-original?'+new URLSearchParams({id,version:m.revision}),{platform:true}));}
        if(action==='rate'){const card=data.cards.find(c=>c.id===id);await window.XueyaPlatform.learningRequest('reviews/rate',{courseId:course,method:'POST',body:{id,expectedRevision:card.revision,operationId:uid(),rating:Number(el.dataset.rating)}});toast('已记录你明确提交的自评与复习调度。');}
        if(action==='record'){if(recorder?.state==='recording')throw Error('正在录音，请先停止。');if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error('此浏览器无法录音，请上传音频文件。');const requestedEpoch=epoch;recordingStream=await navigator.mediaDevices.getUserMedia({audio:true});if(requestedEpoch!==epoch){recordingStream.getTracks().forEach(t=>t.stop());throw Error('课程已切换，本次没有开始录音。');}const parts=[],recordingEpoch=epoch,ownStream=recordingStream;let size=0;discard=false;recorder=new MediaRecorder(recordingStream);recorder.ondataavailable=event=>{parts.push(event.data);size+=event.data.size;if(size>80*1024*1024)recorder.stop();};recorder.onstop=async event=>{clearTimeout(recordingTimer);ownStream.getTracks().forEach(t=>t.stop());document.querySelector('[data-g5=record-stop]')?.setAttribute('disabled','');document.querySelector('.mw-rec-pane')?.classList.remove('is-recording');while(busy)await new Promise(r=>setTimeout(r,30));if(!discard&&recordingEpoch===epoch)void work(async()=>{const file=new File(parts,'课堂录音.webm',{type:event.target.mimeType});await upload(file);toast('录音已保存，正在免费分段。');});};recorder.start(1000);recordingTimer=setTimeout(()=>recorder.state==='recording'&&recorder.stop(),3600000);document.querySelector('[data-g5=record-stop]').disabled=false;document.querySelector('.mw-rec-pane')?.classList.add('is-recording');document.querySelector('#g5Recording').textContent='正在录音；停止后仅保存和分段，不进行付费识别。';}
        if(action==='record-stop'&&recorder?.state==='recording')recorder.stop();
      });
    });
    document.addEventListener('change',event=>{
      const zone=event.target.closest('#g5Workspace .mw-dropzone');
      if(zone && event.target.type==='file'){
        const title=zone.querySelector('strong');
        title.dataset.original ||= title.textContent;
        title.textContent=event.target.files[0]?.name || title.dataset.original;
      }
      if(event.target.matches('#g5Dialog [name=task]')){
        const form=event.target.form;
        form.elements.focus.required=event.target.value==='qa';
        videoCallBudget(form,Number(form.dataset.videoDuration));
      }
    });
    document.addEventListener('submit',event=>{
      const f=event.target;if(!f.matches('[data-g5-form]'))return;event.preventDefault();const values=new FormData(f);
      void work(async()=>{
        if(f.dataset.g5Form==='upload'){await upload(values.get('file'),Number(values.get('seconds')));toast('原件已保存，分段进度见下方。');}
        if(f.dataset.g5Form==='video-summary')await videoNativeUpload(values.get('file'));
        if(f.dataset.g5Form==='transcript-save'){const row=activeRun;const items=[...f.querySelectorAll('[data-g5-transcript]')].map(el=>({id:el.dataset.g5Transcript,...(el.dataset.time!==''?{timeMs:Number(el.dataset.time)}:{}),text:el.querySelector('[name=text]').value,reviewed:el.querySelector('[name=reviewed]').checked}));await api(['video','video-summary'].includes(row.content.mode)?'video/save':'transcript/save',{id:row.id,revision:row.revision,items,confirmed:values.has('confirmed'),operationId:uid()});await showRun(await api('result?id='+encodeURIComponent(row.id)));toast('修订已保存。');}
        if(f.dataset.g5Form==='start'){const mode=values.get('mode'),id=values.get('id'),resume=values.get('resume');let request={confirmed:true,allowApi:values.has('allowApi'),maxCalls:Number(values.get('maxCalls')),operationId:uid()};if(resume)request={...request,resumeId:id,reviewedUnknown:values.has('reviewedUnknown')};else if(mode==='transcribe'){const run=data.runs.find(r=>r.id===id);request={...request,preparedId:id,mediaId:run.content.mediaId,mediaVersion:run.content.mediaVersion};}else if(mode==='video-summary'){const media=data.media.find(m=>m.id===id);request={...request,mediaId:media.content.id,mediaVersion:media.revision,task:values.get('task'),focus:String(values.get('focus')||'')};}else{const media=data.media.find(m=>m.id===id);request={...request,mediaId:media.content.id,mediaVersion:media.revision};}const result=await api(mode,request);dialog.close();await showRun(result);}
      });
    });
    let pollTimer=0;
    const stopPoll=()=>{if(pollTimer){clearInterval(pollTimer);pollTimer=0;}};
    const startPoll=()=>{if(pollTimer)return;pollTimer=setInterval(()=>{if(state.view!=='media'){stopPoll();return;}if(!busy&&data?.runs.some(r=>['queued','running'].includes(r.content.status)))void load({poll:true}).catch(()=>{});},1200);};
    return {mount(){if(course!==state.courseId){epoch++;discard=true;if(recorder?.state==='recording')recorder.stop();recordingStream?.getTracks().forEach(t=>t.stop());cleanup();dialog?.close();referenceDialog?.close();data=null;course=state.courseId;}
      const advanced=document.querySelector('#g3Workspace')?.closest('.notes-advanced');
      if(state.view==='chapters'&&advanced&&!advanced.querySelector('#g5Open')){const link=document.createElement('a');link.id='g5Open';link.className='button button-outline button-small';link.textContent='音视频工坊';link.href='#space/media';advanced.append(link);}
      if(state.view!=='media'){stopPoll();stop();if(recorder?.state==='recording')recorder.stop();return;}const root=document.createElement('section');root.id='g5Workspace';root.className='mw-root';document.querySelector('#spaceContent').prepend(root);draw();startPoll();void load().catch(err=>toast(err.message));}};
  }};
})();
