const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const kb = fs.readFileSync('frontend/js/knowledge-base.js', 'utf8');
const app = fs.readFileSync('frontend/js/app.js', 'utf8');

test('askInline accepts explicit documentIds and scopeKind without breaking default scope', () => {
  const start = app.indexOf('async function askInline');
  const end = app.indexOf('window.XueyaAskInline');
  assert.ok(start > 0 && end > start);
  const body = app.slice(start, end);
  assert.match(body, /documentIds\s*=\s*null/);
  assert.match(body, /scopeKind\s*=\s*null/);
  assert.match(body, /scopeKind\s*:\s*effectiveScope/);
  assert.match(body, /allSources\(\)\.filter\(s=>explicitDocs\.includes\(s\.documentId\)\)/);
  assert.match(body, /request\.documentIds=\[\.\.\.explicitDocs\]/);
  assert.match(body, /page:location\.hash/);
  assert.match(body, /sourcePolicy:state\.strictSources\?'strict':'augmented'/);
});

test('reading workspace limits Q&A to the selected file and only renders verified previews', () => {
  assert.doesNotMatch(kb, /course-graph|learning-loop\/review\?overview|\/space\/materials\?/);
  // Explicit single-document scope passed to inline streaming Q&A
  assert.match(kb, /mode:'files',files:\[\{libraryId,documentId:docId\}\]/);
  assert.match(kb, /scopeKind:'explicit'/);
  // Unverified draft previews never paint into answer body
  assert.match(kb, /if\(update\.draft!==true&&typeof update\.answer==='string'\)aiMsg\.text=update\.answer/);
  // Preserves overlay/modal accessibility toggling
  assert.match(kb, /document\.createElement\('dialog'\)/);
  assert.match(kb, /reader\.showModal\(\)/);
  // Preserves existing actions and Escape handling
  assert.match(kb, /data-kb="drawer"/);
  assert.match(kb, /data-kb="drawer-close"/);
  assert.match(kb, /data-kb="drawer-stop"/);
  // Display name strips browser duplicate suffix (1) and keeps real dates in table
  assert.match(kb, /function displayName\(name\)/);
  assert.match(kb, /function fmtDate\(value\)/);
  assert.match(kb, /<span role="columnheader">日期<\/span>/);
  assert.doesNotMatch(kb, />召回测试<\/button>/);
  // Drag-and-drop upload + auto-ready for clean uploads without triggering paid practice generation
  assert.match(kb, /addEventListener\('drop'/);
  assert.match(kb, /id="lwDropOverlay"/);
  assert.match(kb, /personal:'1'/);
  assert.doesNotMatch(kb, /function isCleanForAutoReady/);
  // Inline body search, organize (chapter/archive/restore), resume reading, kb-meta hidden
  assert.match(kb, /runInlineBodySearch/);
  assert.match(kb, /library\/organize/);
  assert.match(kb, /action==='archive'\|\|action==='restore'/);
  assert.match(kb, /kb-reader-pos:/);
  assert.match(kb, /data-kb="reader-ask"/);
  assert.match(kb, /<!--\[\\s\\S\]\*\?-->/);
});
