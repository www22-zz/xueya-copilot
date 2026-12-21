const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');

const script = fs.readFileSync('frontend/js/services/platform-client.js', 'utf8');
const prefix = '/api/learning/space/catalog/';

function storage() {
  const items = new Map();
  return { getItem: key => items.get(key) ?? null, setItem: (key, value) => items.set(key, String(value)), removeItem: key => items.delete(key) };
}

async function openPage({ localStorage, sessionStorage, owner = 'alice', navigation = 'navigate', fetch, workspaceStorage = null, pathname = '/' }) {
  const events = new Map();
  const window = { XueyaDataOwner: owner, addEventListener: (event, callback) => {
    if (!events.has(event)) events.set(event, []);
    events.get(event).push(callback);
  } };
  if (workspaceStorage) window.XueyaWorkspaceStorage = workspaceStorage;
  const context = { window, location: { protocol: 'http:', pathname }, localStorage, sessionStorage,
    fetch, Response, Blob, AbortSignal, TextEncoder, URLSearchParams, crypto: webcrypto, setTimeout, clearTimeout,
    performance: { getEntriesByType: () => [{ type: navigation }] } };
  vm.runInNewContext(script, context);
  await window.XueyaPlatform.initialize();
  assert.equal(window.XueyaPlatform.available, true);
  return { platform: window.XueyaPlatform, left: () => (events.get('pagehide') || []).forEach(fn => fn()),
    leave: () => (events.get('pagehide') || []).forEach(fn => fn()),
    emit: name => (events.get(name) || []).forEach(fn => fn()) };
}

function backend() {
  const calls = new Map();
  const fails = new Set();
  return { calls, fails, fetch: async (path, options) => {
    if (path === '/api/platform/bootstrap') return Response.json({ ok: true, token: 'test-server-token' });
    const key = (options.method || 'GET') + ' ' + path;
    const count = (calls.get(key) || 0) + 1;
    calls.set(key, count);
    return fails.has(path) ? Response.json({ ok: false, error: 'TEMPORARY' }, { status: 503 }) : Response.json({ ok: true, count });
  } };
}

test('catalog pages share in-flight and completed reads, invalidate progress on writes, and keep exams live', async () => {
  const server = backend();
  const { platform } = await openPage({ localStorage: storage(), sessionStorage: storage(), fetch: server.fetch });
  const courses = prefix + 'courses';
  const progress = prefix + 'mastery';
  const exam = prefix + 'exams/paper-id';
  const read = async path => (await platform.spaceFetch(path)).json();
  assert.deepEqual(await Promise.all([read(courses), read(courses)]), [{ ok: true, count: 1 }, { ok: true, count: 1 }]);
  assert.equal((await read(courses)).count, 1);
  assert.equal((await read(progress)).count, 1);
  assert.equal((await read(progress)).count, 1);
  await platform.spaceFetch(prefix + 'attempts', { method: 'POST', body: '{}' });
  assert.equal((await read(progress)).count, 2);
  assert.equal((await read(courses)).count, 1);
  assert.equal((await read(exam)).count, 1);
  assert.equal((await read(exam)).count, 2);
  const left=prefix+'nodes/left',right=prefix+'nodes/right';
  assert.equal((await read(left)).count,1);
  assert.equal((await read(right)).count,1);
  await platform.spaceFetch(prefix+'favorites',{method:'POST',body:JSON.stringify({nodeId:'left',favorite:true})});
  assert.equal((await read(left)).count,2);
  assert.equal((await read(right)).count,1);
  const failed = prefix + 'courses/course-id/questions';
  server.fails.add(failed);
  await assert.rejects(read(failed), /TEMPORARY/);
  server.fails.delete(failed);
  assert.equal((await read(failed)).count, 2);
});

test('same-account book navigation reuses data, other accounts and explicit reloads fetch fresh data', async () => {
  const server = backend();
  const options = { localStorage: storage(), sessionStorage: storage(), fetch: server.fetch };
  const path = prefix + 'courses/course-id/graph';
  const read = async page => (await page.platform.spaceFetch(path)).json();
  const shelf = await openPage(options);
  assert.equal((await read(shelf)).count, 1);
  shelf.leave();
  const book = await openPage(options);
  assert.equal((await read(book)).count, 1);
  await book.platform.spaceFetch(prefix + 'favorites', { method: 'POST', body: '{}' });
  assert.equal((await read(shelf)).count, 2);
  assert.equal((await read(book)).count, 3);
  book.leave();
  const other = await openPage({ ...options, owner: 'bob' });
  assert.equal((await read(other)).count, 4);
  other.leave();
  const reloaded = await openPage({ ...options, owner: 'bob', navigation: 'reload' });
  assert.equal((await read(reloaded)).count, 5);
  reloaded.platform.clearLearningCache();
  reloaded.leave();
  assert.equal(options.sessionStorage.getItem('xueya-learning-session-cache-v2'), null);
});

test('background warmup runs once, shares reads with pages, and progresses from modules to chapters and sources', async () => {
  const requests = [];
  let active = 0, maxActive = 0;
  const endpoint = path => prefix + path;
  const courses = [{ id: 'course-a' }, { id: 'course-b' }];
  const graph = id => ({ nodes: [{ id: id + '-chapter', level: 0 }, { id: id + '-leaf', level: 1 }] });
  const payload = {
    [endpoint('courses')]: { courses },
    [endpoint('past-papers')]: { papers: [{ year: 2025 }, { year: 2026 }] },
    [endpoint('courses/course-a/graph')]: graph('a'),
    [endpoint('courses/course-b/graph')]: graph('b'),
    [endpoint('nodes/a-leaf')]: { resources: [{ source_id: 'source-a' }] },
    [endpoint('nodes/b-leaf')]: { resources: [{ source_id: 'source-b' }] }
  };
  const fetch = async (path, options) => {
    if (path === '/api/platform/bootstrap') return Response.json({ ok: true, token: 'warmup-token' });
    assert.equal(options.method || 'GET', 'GET');
    requests.push(path);
    active++; maxActive = Math.max(maxActive, active);
    await new Promise(resolve => setTimeout(resolve, 2));
    active--;
    if(path.startsWith(endpoint('nodes?'))){
      const ids=new URLSearchParams(path.split('?')[1]).getAll('id');
      return Response.json({ok:true,results:Object.fromEntries(ids.map(id=>[id,{ok:true,...payload[endpoint('nodes/'+id)]}]))});
    }
    return Response.json({ ok: true, ...payload[path] });
  };
  const { platform } = await openPage({ localStorage: storage(), sessionStorage: storage(), fetch });
  const warmup = platform.preloadLearningPages();
  assert.equal(platform.preloadLearningPages(), warmup);
  await warmup;
  assert.ok(maxActive > 1 && maxActive <= 3, `expected a small concurrent pool, got ${maxActive}`);
  assert.equal(requests.length, new Set(requests).size);
  const at = path => requests.indexOf(endpoint(path));
  const nodeAt = id => requests.findIndex(path=>path.startsWith(endpoint('nodes?'))&&new URLSearchParams(path.split('?')[1]).getAll('id').includes(id));
  assert.ok(at('courses') < at('courses/course-a/graph'));
  assert.ok(at('courses/course-b/graph') < at('courses/course-a/questions'));
  assert.ok(at('past-papers') < at('past-papers/2026'));
  assert.ok(at('courses/course-b/questions') < nodeAt('a-chapter'));
  assert.ok(nodeAt('b-chapter') < nodeAt('a-leaf'));
  assert.ok(nodeAt('b-leaf') < at('sources/source-a'));
  assert.equal(requests.filter(path=>path.startsWith(endpoint('nodes?'))).length,2);
  assert.ok(requests.includes(endpoint('sources/source-b')));
  const before = requests.length;
  await Promise.all([endpoint('nodes/a-leaf'), endpoint('courses/course-b/questions'), endpoint('past-papers/2026'), endpoint('sources/source-a')].map(path=>platform.spaceFetch(path)));
  assert.equal(requests.length, before);
});

test('interactive chat pauses pending warmup reads and resumes after all requests settle', async () => {
  const requests = [];
  let started;
  const firstRead = new Promise(resolve => { started = resolve; });
  const fetch = async path => {
    if (path === '/api/platform/bootstrap') return Response.json({ ok: true, token: 'warmup-chat-token' });
    requests.push(path);
    started();
    return Response.json({ ok: true });
  };
  const { platform } = await openPage({ localStorage: storage(), sessionStorage: storage(), fetch });
  const warmup = platform.preloadLearningPages();
  await firstRead;
  const finishMain = platform.deferLearningPreload();
  const finishCompanion = platform.deferLearningPreload();
  await new Promise(resolve => setTimeout(resolve, 100));
  const count = requests.length;
  assert.ok(count > 0 && count <= 3);
  finishMain();
  await new Promise(resolve => setTimeout(resolve, 100));
  assert.equal(requests.length, count);
  const foreground = prefix + 'nodes/foreground';
  await platform.spaceFetch(foreground);
  assert.equal(requests.at(-1), foreground);
  finishCompanion();
  await warmup;
  assert.ok(requests.length > count + 1);
});

test('shared cache invalidates content/nodes on materials changes, courses separately, and progress on practice changes', async () => {
  const server = backend();
  const page = await openPage({ localStorage: storage(), sessionStorage: storage(), fetch: server.fetch });
  const read = async path => (await page.platform.spaceFetch(path)).json();
  const content = prefix + 'sources/source-1';
  const courses = '/api/learning/space/courses';
  const plan = '/api/learning/space/plan/active';
  assert.equal((await read(content)).count, 1);
  assert.equal((await read(courses)).count, 1);
  assert.equal((await read(plan)).count, 1);
  await page.platform.spaceFetch(prefix + 'favorites', { method: 'POST', body: JSON.stringify({ nodeId: 'left' }) });
  assert.equal((await read(content)).count, 1, 'favorites must not clear content');
  assert.equal((await read(courses)).count, 1, 'favorites must not clear video courses');
  page.emit('xueya:materials-changed');
  assert.equal((await read(content)).count, 2, 'material mutation invalidates source content');
  assert.equal((await read(courses)).count, 1, 'material mutation leaves video courses cached');
  await page.platform.spaceFetch('/api/learning/space/courses/progress', { method: 'POST', body: '{}' });
  assert.equal((await read(courses)).count, 2, 'course progress invalidates course records');
  assert.equal((await read(plan)).count, 2, 'course progress invalidates today plan context');
  assert.equal((await read(content)).count, 2, 'course progress leaves content cached');
  await page.platform.spaceFetch('/api/learning/space/plan/task/toggle', { method: 'POST', body: '{}' });
  assert.equal((await read(plan)).count, 3, 'plan mutation invalidates plan/active');
  const progress = prefix + 'mastery';
  assert.equal((await read(progress)).count, 1);
  page.emit('xueya:practice-changed');
  assert.equal((await read(progress)).count, 2, 'practice mutation invalidates learning-loop progress reads');
});

test('explicit refresh bypasses the completed read cache and replaces the cached value', async () => {
  const server = backend();
  const page = await openPage({ localStorage: storage(), sessionStorage: storage(), fetch: server.fetch });
  const path = prefix + 'courses';
  const read = async options => (await page.platform.spaceFetch(path, options)).json();
  assert.equal((await read()).count, 1);
  assert.equal((await read()).count, 1);
  assert.equal((await read({ refresh: true })).count, 2);
  assert.equal((await read()).count, 2, 'the refreshed response becomes the new cache entry');
});

test('an empty IDB-backed local workspace hydrates from bootstrap without enabling full-workspace PUTs', async () => {
  const large = storage();
  large.large = true;
  const workspace = { version: 7, data: { version: 3, activeId: 'course-default', courses: [{ id: 'course-default', name: '数据结构', data: { messages: [{ id: 'm1', role: 'user', text: '服务端历史消息' }], sessions: [] } }] } };
  const fetch = async path => {
    if (path === '/api/platform/bootstrap') return Response.json({ ok: true, token: 'server-token', workspace, courses: [{ id: 'course-default', name: '数据结构', archived: false }] });
    throw new Error('unexpected network ' + path);
  };
  const localStorage = storage();
  const page = await openPage({ localStorage, sessionStorage: storage(), fetch, workspaceStorage: large });
  assert.match(large.getItem('xueya-copilot-workspace-v3'), /服务端历史消息/);
  assert.equal(localStorage.getItem('xueya-platform-sync-v1'), null, 'hydration must not enable full workspace sync');
  assert.equal(page.platform.available, true);
});

test('a book tab never writes a conflicting localStorage workspace copy', async () => {
  const localStorage = storage();
  const workspace = { version: 2, data: { version: 3, activeId: 'course-default', courses: [{ id: 'course-default', name: '数据结构', data: { messages: [] } }] } };
  const fetch = async path => {
    if (path === '/api/platform/bootstrap') return Response.json({ ok: true, token: 'server-token', workspace, courses: [] });
    throw new Error('unexpected network ' + path);
  };
  await openPage({ localStorage, sessionStorage: storage(), fetch, pathname: '/book.html' });
  assert.equal(localStorage.getItem('xueya-copilot-workspace-v3'), null);
  assert.equal(localStorage.getItem('xueya-platform-sync-v1'), null);
});
