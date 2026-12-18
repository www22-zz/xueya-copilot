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

async function openPage({ localStorage, sessionStorage, owner = 'alice', navigation = 'navigate', fetch }) {
  const events = new Map();
  const window = { XueyaDataOwner: owner, addEventListener: (event, callback) => events.set(event, callback) };
  const context = { window, location: { protocol: 'http:', pathname: '/' }, localStorage, sessionStorage,
    fetch, Response, Blob, AbortSignal, TextEncoder, URLSearchParams, crypto: webcrypto, setTimeout, clearTimeout,
    performance: { getEntriesByType: () => [{ type: navigation }] } };
  vm.runInNewContext(script, context);
  await window.XueyaPlatform.initialize();
  assert.equal(window.XueyaPlatform.available, true);
  return { platform: window.XueyaPlatform, leave: () => events.get('pagehide')() };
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
  assert.equal(maxActive, 4);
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
