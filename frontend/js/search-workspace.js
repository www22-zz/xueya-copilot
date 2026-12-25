/* G4 attaches to the existing course/session; searches never imply model generation. */
(() => {
  'use strict';
  window.XueyaSearchWorkspace = {
    create({ state, toast }) {
      const e = window.XueyaRich.escape,
        rich = window.XueyaRich.render,
        uid = () => crypto.randomUUID();
      let data = null,
        course = null,
        session = null,
        controller = null,
        busy = false,
        dirty = false,
        epoch = 0,
        error = '',
        query = '',
        found = null,
        context = null,
        timer = null,
        detail = '';
      const api = (path, body) => window.XueyaPlatform.learningRequest('search/' + path, {
        courseId: course,
        method: body ? 'POST' : 'GET',
        body,
        signal: controller?.signal
      });
      function dialog() {
        let d = document.getElementById('g4Dialog');
        if (!d) {
          d = document.createElement('dialog');
          d.id = 'g4Dialog';
          d.className = 'source-dialog';
          d.style.width = 'min(1080px,96vw)';
          d.style.maxWidth = '96vw';
          d.setAttribute('aria-label', '内容搜索与综合问答');
          document.body.append(d);
        }
        return d;
      }
      const b = (label, action, id = '') => `<button type="button" class="button button-outline button-small" data-g4="${action}" data-id="${e(id)}" ${busy?'disabled':''}>${e(label)}</button>`;
      function policy() {
        const f = dialog().querySelector('[data-g4-form=policy]');
        if (!f) return data.session.content.policy;
        const v = new FormData(f);
        return {
          mode: v.get('mode'),
          retrieval: v.get('retrieval'),
          budget: Number(v.get('budget')),
          maxQueries: Number(v.get('maxQueries')),
          maxApiCalls: Number(v.get('maxApiCalls')),
          section: v.get('section') || null,
          noteIds: v.getAll('notes'),
          documentModes: Object.fromEntries(data.documents.map(d => [d.id, v.get('doc:' + d.id) || 'original']))
        };
      }
      async function reload() {
        const generation = epoch;
        const value = await api('workspace?sessionId=' + encodeURIComponent(session));
        if (generation !== epoch) return;
        data = value;
        dirty = false;
        draw();
      }
      function draw() {
        const d = dialog();
        if (!data) {
          d.innerHTML = `<div class="dialog-head"><h2>内容搜索与综合问答</h2><button data-g4="close">关闭</button></div><p role="status">${e(error||'正在读取当前课程与会话…')}</p>`;
          return;
        }
        const p = dirty ? policy() : data.session.content.policy;
        d.innerHTML = `<div class="dialog-head"><h2>内容搜索与综合问答</h2><button type="button" class="subtle-button" data-g4="close">关闭</button></div><div class="bank-dialog-body"><p>仅当前课程与当前会话。搜索免费使用词法；点击回答才可能调用已配置 API。</p><p class="c-error" role="alert">${e(error)}</p>${busy?'<p role="status">正在处理… <button type="button" data-g4="stop">停止等待</button></p>':''}<details><summary>会话上下文选择（刷新后保留）</summary><form data-g4-form="policy"><label class="form-field">回答范围<select name="mode"><option value="relevant" ${p.mode==='relevant'?'selected':''}>相关片段回答</option><option value="chapter" ${p.mode==='chapter'?'selected':''}>选定原文完整精读（超预算明确拒绝）</option><option value="general" ${p.mode==='general'?'selected':''}>一般知识交流（不读课程原文）</option></select></label><label class="form-field">检索路线<select name="retrieval">${['lexical','vector','hybrid','rerank'].map(m=>`<option value="${m}" ${m===p.retrieval?'selected':''}>${e(({lexical:'全文词法（免费）',vector:'向量',hybrid:'混合',rerank:'混合与重排'})[m])}${m!=='lexical'&&!data.capabilities.embedding?' · 向量未配置，明确回退':''}</option>`).join('')}</select></label><fieldset><legend>逐份资料</legend>${data.documents.map(doc=>`<label class="form-field">${e(doc.name)}<select name="doc:${e(doc.id)}">${[['original','使用原文'],['background','仅已保存摘要作背景'],['excluded','不使用']].map(([key,label])=>`<option value="${key}" ${(p.documentModes[doc.id]||'original')===key?'selected':''}>${label}</option>`).join('')}</select></label>`).join('')||'<p>暂无上传资料；课程示例来源仍按当前服务端课程范围读取。</p>'}</fieldset><label class="form-field">章节精确名称（可留空）<input name="section" value="${e(p.section||'')}"></label><fieldset><legend>个人/派生成果，仅为背景，不当教材</legend>${data.notes.map(n=>`<label class="c-choice"><input type="checkbox" name="notes" value="${e(n.id)}" ${p.noteIds.includes(n.id)?'checked':''}>${e(n.title)} · v${n.revision}</label>`).join('')||'<p>还没有已保存的笔记或摘要。</p>'}</fieldset>${[['budget','上下文字节上限（粗略预算，不是账单）',1024,32000],['maxQueries','查询数上限',1,4],['maxApiCalls','API 请求数上限（不是费用估价）',1,8]].map(([name,label,min,max])=>`<label class="form-field">${label}<input name="${name}" type="number" min="${min}" max="${max}" value="${p[name]}" required></label>`).join('')}<button class="button button-blue button-small" ${busy?'disabled':''}>保存本会话上下文选择</button></form></details><form data-g4-form="search"><label class="form-field">查找正文、笔记、题目、错题或概念<input name="query" value="${e(query)}" required maxlength="4000"></label><fieldset><legend>内容类型</legend>${[['source','资料原文'],['note','笔记'],['template-result','模板成果'],['question-draft','候选/已审核题'],['attempt','作答与错题'],['concept-graph','概念图'],['memory-card','复习卡']].map(([type,label])=>`<label class="c-choice"><input type="checkbox" name="types" value="${type}" checked>${label}</label>`).join('')}</fieldset><label class="form-field">搜索路线<select name="searchMode"><option value="lexical">全文词法（免费）</option><option value="vector">语义（仅原文）</option><option value="hybrid">混合（仅原文）</option><option value="rerank">混合与重排（仅原文）</option></select></label><label class="c-choice"><input type="checkbox" name="allowApi">选择语义/重排时，我确认调用已配置 API 并接受相应费用</label><label class="form-field">学习内容更新时间起<input name="afterTime" type="date"></label><label class="form-field">学习内容更新时间止<input name="beforeTime" type="date"></label><label class="c-choice"><input type="checkbox" name="effectiveOnly" checked>只搜索出处仍有效的派生成果（个人未关联笔记仍标为非教材）</label><div class="c-actions"><button class="button button-blue button-small" ${busy?'disabled':''}>搜索内容（不生成回答）</button>${b('预览本轮原文与预算','preview')}</div></form><form data-g4-form="ask"><label class="form-field">要解释或综合比较的问题<textarea name="query" rows="3" required maxlength="4000">${e(query)}</textarea></label><label class="c-choice"><input name="complex" type="checkbox">分步综合：用“以及”或分号分隔子问题，最多4项</label>${data.capabilities.model||p.retrieval!=='lexical'?'<label class="c-choice"><input name="allowApi" type="checkbox" required>我确认发送所选范围至已配置 API，并接受相应请求费用</label>':'<p>模型未配置：仅返回核对后的原文摘录。</p>'}<button class="button button-blue button-small" ${busy?'disabled':''}>提交有界回答任务</button></form>${context?`<details open><summary>本轮上下文预览</summary><p>${context.estimate.used}/${context.estimate.limit} UTF-8字节；约 ${context.estimate.approximateTokens} token（粗估，非精确计费）。</p><p>${e(context.warnings.join('，'))}</p>${context.sources.map(s=>`<p>${e(s.title)} · 原文版本 ${e(s.version)} · ${e(s.location||'')}<br>${e(s.quote)}</p>`).join('')}<p>个人/派生背景 ${context.background.length} 项，不作教材引用。${context.omittedSourceIds?.length||0} 个候选因预算省略。</p></details>`:''}${found?`<section aria-label="搜索结果"><h3>搜索结果</h3><p>${e(found.route)} · ${e(found.warnings.join('，'))}</p>${found.items.map((r,i)=>`<article class="c-item"><strong>${e(r.title)}</strong><p>${e(r.kind)} · ${r.needsReview?'原文已变化，需复核 · ':''}${e(r.authority)} · ${e(r.location||'')}</p><p>${e(r.quote)}</p>${b('打开原文/学习内容','read',String(i))}</article>`).join('')||'<p>当前限定范围没有命中。可以调整词语或类型；不表示向量服务已配置。</p>'}</section>`:''}<details open><summary>回答任务与可核对过程</summary>${data.runs.map(r=>`<article class="c-item"><strong>${e(r.content.query)}</strong><p>${e(r.content.status)} · ${e(r.content.error||'')}</p>${r.content.status==='completed'?b('查看回答与依据','result',r.id):''}${['queued','running'].includes(r.content.status)?b('取消执行','cancel',r.id):''}${['failed','unknown','cancelled'].includes(r.content.status)?b('核对后重新提交','resume',r.id):''}</article>`).join('')||'<p>还没有综合任务。</p>'}</details><details><summary>原会话记录与导航摘要（原对话保留）</summary>${data.session.content.historySummary?`<p>${e(data.session.content.historySummary.text)}</p><p>仅为导航，不能作为教材证据。</p>`:''}${data.session.content.turns.map(t=>`<p><strong>${e(t.role)}</strong> ${e(t.content)}</p>`).join('')}</details><div id="g4Detail">${detail}</div></div>`;
      }
      async function work(fn) {
        if (busy) return;
        busy = true;
        error = '';
        controller = new AbortController();
        const status = document.createElement('p');
        status.setAttribute('role', 'status');
        status.innerHTML = '正在处理… <button type="button" data-g4="stop">停止等待</button>';
        dialog().append(status);
        dialog().querySelectorAll('button:not([data-g4=stop]):not([data-g4=close])').forEach(b => b.disabled = true);
        try {
          await fn();
        } catch (err) {
          if (err.name !== 'AbortError') {
            error = ({
              CONTEXT_BUDGET_EXCEEDED: '所选原文/笔记/历史超出预算。请缩小资料范围或提高上限；没有静默丢掉后半章。',
              QUERY_BUDGET_EXCEEDED: '子问题数量超过已保存上限，请减少子问题。',
              API_CALL_BUDGET_EXCEEDED: '预计 API 请求数超过本会话上限，请调整路线或查询数。',
              CONTEXT_POLICY_CONFLICT: '上下文或会话已更新，请刷新后重新核对。',
              STALE_EVIDENCE: '原文已更新，旧回答只能作为历史，不能继续当有效依据。'
            }
            [err.code] || err.message);
            toast?.(error);
          }
        } finally {
          busy = false;
          controller = null;
          draw();
          dialog().querySelectorAll("button").forEach(b => b.disabled = false);
        }
      }
      async function open() {
        const nextCourse = state.courseId,
          nextSession = state.sessionId || 'default';
        if (course !== nextCourse || session !== nextSession) {
          epoch ++;
          controller?.abort();
          data = null;
          found = null;
          context = null;
          detail = '';
          course = nextCourse;
          session = nextSession;
          dirty = false;
        }
        dialog().showModal();
        await work(reload);
      }
      document.addEventListener('click', event => {
        const trigger = event.target.closest('#searchTrigger,[data-g4-open]');
        if (trigger) {
          event.preventDefault();
          event.stopImmediatePropagation();
          void open();
          return;
        }
        const el = event.target.closest('[data-g4]');
        if (!el) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        const a = el.dataset.g4,
          id = el.dataset.id;
        if (a === 'close') {
          controller?.abort();
          dialog().close();
          return;
        }
        if (a === 'stop') {
          controller?.abort();
          return;
        }
        void work(async() => {
          if (a === 'preview') {
            if (dirty) throw Error('请先保存上下文选择，再预览本轮范围。');
            query = dialog().querySelector('[data-g4-form=search] [name=query]').value;
            context = await api('context', {
              sessionId: session,
              query: query || '范围预览'
            });
          }
          if (a === 'read') {
            const item = found.items[Number(id)],
              value = await api('read?' + new URLSearchParams({
              id: item.id,
              kind: item.kind
            }));
            const c = value.source || value.artifact.content;
            detail = `<h3>${e(item.title)}</h3><p>${e(value.authority||'教材原文')}</p>${rich(c.quote||c.text||c.answer||c.prompt||JSON.stringify(c))}`;
          }
          if (a === 'result') {
            const value = await api('result?id=' + encodeURIComponent(id));
            const r = value.content.result;
            detail = `<h3>回答与过程</h3>${value.content.stale?'<p role="alert">原文已变化，此回答仅保留历史；请重新检索。</p>':''}${rich(r.answer)}<p>路线：${e(r.engine)}；缺少依据的查询：${e((r.missingQueries||[]).join('；'))}</p>${r.process.map(p=>`<p>查询：${e(p.query)} · ${e(p.status)}</p>`).join('')}${r.context.sources.map(s=>`<details><summary>${e(s.title)} · v${e(s.version)}</summary><p>${e(s.quote)}</p></details>`).join('')}`;
          }
          if (a === 'convert-result') {
            const parent = await api('result?id=' + encodeURIComponent(id));
            if (parent.content.stale) throw Error('原文已变化，请重新核对后转换。');
            dialog().close();
            document.dispatchEvent(new CustomEvent('xueya:content-convert', {
              detail: {
                courseId: course,
                parent
              }
            }));
          }
          if (a === 'cancel') {
            await api('cancel', {
              id
            });
            await reload();
          }
          if (a === 'resume') {
            if (!confirm('请先核对任务与实际用量。远端结果未知时，重新提交可能重复收费。确认显式重新提交？')) return;
            await api('resume', {
              id,
              operationId: uid(),
              confirmed: true,
              allowApi: true
            });
            await reload();
          }
        });
      }, true);
      document.addEventListener('change', event => {
        if (event.target.closest('[data-g4-form=policy]')) dirty = true;
      }, true);
      document.addEventListener('submit', event => {
        const f = event.target;
        if (!f.matches('[data-g4-form]')) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        const v = new FormData(f);
        void work(async() => {
          if (f.dataset.g4Form === 'policy') {
            await api('policy', {
              sessionId: session,
              expectedRevision: data.session.revision,
              policy: policy()
            });
            await reload();
            return;
          }
          if (dirty) throw Error('上下文选择尚未保存，请先保存。');
          query = v.get('query');
          if (f.dataset.g4Form === 'search') {
            found = await api('find', {
              query,
              types: v.getAll('types'),
              policy: data.session.content.policy,
              effectiveOnly: v.has('effectiveOnly'),
              mode: v.get('searchMode'),
              allowApi: v.has('allowApi'),
              ...(v.get('afterTime') ? {
                afterTime: v.get('afterTime')
              } : {}),
              ...(v.get('beforeTime') ? {
                beforeTime: v.get('beforeTime')
              } : {})
            });
          }
          if (f.dataset.g4Form === 'ask') {
            await api('ask', {
              sessionId: session,
              policyRevision: data.session.revision,
              query,
              complex: v.has('complex'),
              allowApi: v.has('allowApi'),
              operationId: uid()
            });
            await reload();
          }
        });
      }, true);
      document.addEventListener('keydown', event => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
          event.preventDefault();
          event.stopImmediatePropagation();
          void open();
        }
      }, true);
      const ensureTimer = () => {
        if (timer) return;
        timer = setInterval(() => {
          if (!dialog().open) { clearInterval(timer); timer = null; return; }
          if (!busy && !dirty && data?.runs.some(r => ['queued', 'running'].includes(r.content.status))) void reload().catch(() => {});
        }, 1200);
      };
      const origOpen = open;
      return {
        async open(...args) { ensureTimer(); return origOpen(...args); }
      };
    }
  };
})();
