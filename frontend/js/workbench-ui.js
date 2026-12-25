/* G1: one primary learning surface; durable work stays in the existing host. */
(() => {
  'use strict';
  window.XueyaWorkbench = {
    create({ state, store, toast }) {
      const e = window.XueyaRich.escape;
      let panel = 'capabilities',
        generation = 0,
        dialog = null,
        busy = false;
      const labels = {
        queued: '等待处理',
        running: '处理中',
        cancelling: '正在取消',
        cancelled: '已取消',
        succeeded: '已完成',
        failed: '失败',
        unknown: '结果不明',
        awaiting_confirmation: '待确认保存',
        awaiting_user: '待补充信息'
      };
      async function request(path, body) {
        const b = await fetch('/api/platform/bootstrap');
        if (!b.ok) throw new Error('请启动本地服务后重试');
        const bootstrap = await b.json();
        const response = await fetch('/api/platform/workbench/' + path +(path.includes('?') ? '&' : '?') + 'courseId=' + encodeURIComponent(state.courseId), {
          method: body ? 'POST' : 'GET',
          headers: {
            'X-Xueya-Token': bootstrap.token,
            ...(body ? {
              'Content-Type': 'application/json'
            } : {})
          },
          body: body ? JSON.stringify({
            ...body,
            courseId: state.courseId
          }) : undefined
        });
        const data = await response.json();
        if (!response.ok || !data.ok) throw new Error(data.error || '请求未完成');
        return data;
      }
      const button = (label, action, extra = '') => `<button type="button" class="button button-outline button-small" data-wb="${action}" ${extra}>${e(label)}</button>`;
      function ensure() {
        if (dialog) return;
        dialog = document.createElement('dialog');
        dialog.id = 'workbenchDialog';
        dialog.className = 'source-dialog c-dialog';
        dialog.setAttribute('aria-label', '服务设置与任务中心');
        document.body.append(dialog);
        dialog.addEventListener('close',() => {
          generation ++;
        });
        dialog.addEventListener('click', async event => {
          const b = event.target.closest('[data-wb]');
          if (!b || busy) return;
          const action = b.dataset.wb;
          if (action === 'close') {
            dialog.close();
            return;
          }
          if (['capabilities', 'tasks'].includes(action)) {
            panel = action;
            await draw();
            return;
          }
          if (action === 'jump') {
            dialog.close();
            location.hash = 'space/' + b.dataset.destination;
            return;
          }
          if (action === 'check') {
            busy = true;
            b.disabled = true;
            try {
              const data = await request('check', {
                mode: 'local'
              });
              toast(data.configurationValid ? '本地配置检查通过；没有发送网络请求或验证模型连接。' : '服务地址配置有误，请修改 .env。');
            } catch (error) {
              toast(error.message);
            } finally {
              busy = false;
              b.disabled = false;
            }
            return;
          }
          if (action === 'cancel' || action === 'retry') {
            busy = true;
            b.disabled = true;
            try {
              await request('task-action', {
                id: b.dataset.id,
                action
              });
            } catch (error) {
              toast(error.message);
            } finally {
              busy = false;
              await draw();
            }
            return;
          }
          if (action === 'refresh') await draw();
        });
      }
      async function draw() {
        const current = ++generation,
          course = state.courseId;
        dialog.innerHTML = `<div class="dialog-head"><strong>学习工作台</strong>${button('关闭','close')}</div><nav class="c-actions">${button('服务与能力','capabilities')}${button('任务与用量','tasks')}${button('刷新','refresh')}</nav><div id="workbenchBody" class="c-dialog-body" role="status">正在读取本地服务…</div>`;
        try {
          const data = await request(panel === 'tasks' ? 'tasks?scope=' +(globalScope ? 'all' : 'course') : 'capabilities');
          if (current !== generation || course !== state.courseId) return;
          const root = dialog.querySelector('#workbenchBody');
          if (panel === 'capabilities') {
            root.innerHTML = `<h2>服务与能力</h2><p>配置与连接验证分别记录。免费检查不会调用模型；真实测试需要另外明确预算。</p><div class="wb-capabilities">${data.capabilities.map(c=>`<article class="c-item"><strong>${e(c.label)}</strong><span class="c-tag">${c.connectionVerified?'当前配置已有成功调用':c.status==='last_outcome_unknown'?'最近结果不明':c.configured?'已有配置 · 连接未验证':'未配置'}</span><p>默认用途模型：${e(c.model||'未指定')}</p><p>${e(c.note)}</p><code>${e(c.configurationPrefix)}_API_KEY</code></article>`).join('')}</div>${button('免费检查本地配置','check')}<details><summary>更换、移除服务与恢复配置</summary><p>在本机项目的 .env 中更换或删除对应 API_KEY；默认模型使用 DEEPSEEK_MODEL，检索服务分别使用 RAG_EMBEDDING_MODEL、RAG_RERANK_MODEL、RAG_OCR_MODEL。保存后停止并重新启动服务。系统环境变量优先于 .env。</p><p>本页不读取或保存密钥。恢复时使用你自己安全保管的 .env 副本；课程导出不包含凭据，不把 .env 放入 Git 或课程共享包。</p><p>向量服务未配置时保留词法检索，语音识别和合成分别使用 ASR/TTS 模型，不因文字模型可用就标成已验证。</p></details>`;
          } else {
            root.innerHTML = `<h2>任务与用量</h2><label><input id="wbAll" type="checkbox">显示全部课程</label><p>停止等待仅关闭当前请求；取消后台执行请使用任务的“取消”。结果不明时先核对，不自动重放收费请求。</p>${data.tasks.map(t=>`<article class="c-item"><strong>${e(t.type)}</strong><span class="c-tag">${e(labels[t.status]||t.status)}</span><p>${e(t.courseId)} · ${e(t.updatedAt)}${Number.isFinite(t.progress)?' · '+t.progress+'%':''}</p><p>${e(t.message)}${t.hasCheckpoint?' 已有检查点。':''}${t.hasResult?' 已保存处理结果。':''}${t.invocationIds?.length?' 本次任务关联 '+t.invocationIds.length+' 条服务调用。':''}</p><div class="c-actions">${t.canCancel?button('取消后台执行','cancel',`data-id="${e(t.id)}"`):''}${t.canRetry?button('重试普通处理','retry',`data-id="${e(t.id)}"`):''}${button('打开资料或成果','jump',`data-destination="${e(t.destination)}"`)}</div></article>`).join('')||'<p>当前范围没有后台任务。</p>'}<h3>待确认与待处理</h3>${data.pending.map(r=>`<p>${e(labels[r.status]||r.status)} · ${e(r.courseId)} ${button('进入学习成果','jump','data-destination="overview"')}</p>`).join('')||'<p>没有待确认的学习任务。</p>'}<h3>实际 API 用量</h3><p>${e(data.usageScope)}；没有可靠价目与计费单位时不估算金额。</p>${data.invocations.map(i=>`<details class="c-item"><summary>${e(labels[i.status]||i.status)} · ${e(i.at)}</summary><p>${e(i.courseId)} · ${e(i.capability||'历史用途未记录')}${i.jobId?' · 任务 '+e(i.jobId):' · 无后台任务关联'}</p><pre>${e(i.usage?JSON.stringify(i.usage,null,2):'供应商未提供 usage；费用未知')}</pre></details>`).join('')||'<p>没有 API 调用记录。</p>'}`;
            const all = root.querySelector('#wbAll');
            all.checked = globalScope;
            all.onchange = () => loadAll(all.checked);
          }
        } catch (error) {
          if (current === generation) dialog.querySelector('#workbenchBody').textContent = '无法读取服务：' + error.message;
        }
      }
      let globalScope = false;
      async function loadAll(checked) {
        globalScope = checked;
        await draw();
        const all = dialog.querySelector('#wbAll');
        if (all) all.checked = checked;
      }
      async function open(kind) {
        ensure();
        panel = kind;
        globalScope = false;
        if (!dialog.open) dialog.showModal();
        await draw();
      }
      return {
        mount() {
          if (!document.querySelector('#workbenchSettings')) {
            for (const[id, label, kind] of[['workbenchSettings', '服务设置', 'capabilities'], ['workbenchTasks', '任务与用量', 'tasks']]) {
              const b = document.createElement('button');
              b.id = id;
              b.type = 'button';
              b.className = 'subtle-button';
              b.textContent = label;
              b.onclick = () => open(kind);
              document.querySelector('.space-top-right')?.append(b);
            }
          }
          if (dialog?.open) void draw();
        },
        prepare() {
          const content = document.querySelector('#spaceContent');
          if (location.protocol === 'file:' || !['media'].includes(state.view)) return;
          const legacy = document.createElement('details');
          legacy.className = 'wb-legacy mw-legacy';
          legacy.innerHTML = '<summary><span class="material-symbols-outlined" aria-hidden="true">tune</span><span>快速工具箱：单段转写、语音直出与历史记录</span></summary><p class="mw-legacy-note">上方工坊支持长录音分段、双人复习播客与视频研读；此处保留轻量单段直出与旧版浏览器兼容入口。</p>';
          content.querySelector('[data-media-file="video"]')?.closest('.media-panel')?.remove();
          while (content.firstChild) legacy.append(content.firstChild);
          content.append(legacy);
        },
        open
      };
    }
  };
})();
