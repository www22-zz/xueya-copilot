const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');

const script = fs.readFileSync('frontend/js/knowledge-base.js', 'utf8');

function setup() {
  const calls = [];
  const document = { addEventListener() {}, querySelector() { return null; } };
  const window = {
    XueyaRich: { escape: value => String(value ?? '') },
    XueyaPlatform: { token: 'token-a', available: true },
    XueyaDataKey: key => key,
    addEventListener() {},
    dispatchEvent() {}
  };
  const context = {
    window, document,
    location: { protocol: 'http:', hash: '#space/knowledge' },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    fetch: async (url, options) => {
      calls.push({ url: String(url), method: options?.method || 'GET' });
      return Response.json({ ok: true, documents: [], summary: { documents: 0, sources: 0 }, capabilities: {} });
    },
    Response, URLSearchParams, TextEncoder, TextDecoder, Blob, File: class {}, FormData: class {}, Event: class {},
    crypto: { ...webcrypto, randomUUID: () => 'uuid-1' },
    setTimeout, clearTimeout, console
  };
  vm.runInNewContext(script, context);
  const ui = window.XueyaKnowledgeBase.create({
    state: { view: 'knowledge', courseId: 'course-a', sessionId: 's1', selectedDocuments: [], sessions: [], documents: [] },
    store: { courses: [], adoptCourse: () => true, switchCourse: () => true, persist: () => true },
    toast() {}, render() {}
  });
  return { ui, calls };
}

test('knowledge catalog caches each visited course separately and explicit force refreshes one', async () => {
  const { ui, calls } = setup();
  await ui.readCatalog('course-a');
  await ui.readCatalog('course-b');
  await ui.readCatalog('course-a');
  assert.deepEqual(calls.map(call => new URL(call.url, 'http://local').searchParams.get('courseId')), ['course-a', 'course-b']);
  assert.equal(calls.every(call => call.method === 'GET'), true);
  await ui.readCatalog('course-a', true);
  assert.equal(calls.length, 3);
  assert.equal(new URL(calls[2].url, 'http://local').searchParams.get('courseId'), 'course-a');
});
