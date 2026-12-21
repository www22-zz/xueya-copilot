const test = require('node:test');
const assert = require('node:assert/strict');
const { createChatService, mapCompanionReply } = require('../../frontend/js/services/chat-service.js');

const event = value => 'data: ' + JSON.stringify(value) + '\n\n';
const streamOf = stream => createChatService({
  fetchImpl: async () => new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } })
});

test('auto mixed content + workflow resetAnswer clears first draft and streams final answer without duplication', async () => {
  const updates = [];
  const stream = [
    { type: 'workflow', stage: 'generate', status: 'running', label: '正在理解问题并生成回答' },
    { type: 'content', text: '{"answer":"草稿答案', format: 'markdown' },
    { type: 'workflow', stage: 'route', status: 'running', label: '正在查找课程资料', resetAnswer: true },
    { type: 'content', text: '{"answer":"最终答案[1]。', format: 'markdown' },
    { type: 'content', text: '"}', format: 'markdown' },
    {
      type: 'done', ok: true, engine: 'augmented-rag', answerStatus: 'answered',
      answer: '最终答案[1]。', sources: ['queue-1'], model: 'offline-model',
      sourceObjects: [{ id: 'queue-1', title: '队列', location: '第 1 页', quote: '队列遵循先进先出。' }]
    }
  ].map(event).join('');
  const result = await streamOf(stream).stream(
    { question: '按课程资料说明队列', sources: [] },
    { workflow: true, onUpdate: update => updates.push(update) }
  );
  assert.equal(result.answer, '最终答案[1]。');
  assert.equal(result.answer.includes('草稿'), false);
  assert.equal(result.sources.length, 1);
  assert.equal(result.sources[0].id, 'queue-1');
  assert.ok(updates.some(update => update.answer === ''), 'resetAnswer must clear the visible draft');
  assert.ok(updates.some(update => update.progress === '正在查找课程资料'));
});

test('auto direct markdown stream maps to general-chat with no sources', async () => {
  const updates = [];
  const stream = [
    { type: 'workflow', stage: 'generate', status: 'running', label: '正在理解问题并生成回答' },
    { type: 'content', text: '{"answer":"直接回答', format: 'markdown' },
    { type: 'content', text: '。"}', format: 'markdown' },
    {
      type: 'done', ok: true, engine: 'general-chat', answerStatus: 'answered',
      verification: 'general-knowledge', answer: '直接回答。', sources: [], model: 'offline-model',
      autoRag: { enabled: true, route: 'direct', toolCalls: 0, ragCalls: 0 }
    }
  ].map(event).join('');
  const result = await streamOf(stream).stream(
    { question: '什么是快速排序？', sources: [] },
    { workflow: true, onUpdate: update => updates.push(update) }
  );
  assert.equal(result.answer, '直接回答。');
  assert.equal(result.engine, '通用回答');
  assert.equal(result.sources.length, 0);
  assert.equal(result.online, true);
});

test('companion auto-RAG reply maps to the existing UI contract and source chips', () => {
  const reply = mapCompanionReply({
    status: 'ok', route: 'general', engine: 'augmented-rag', answer: '队列遵循先进先出[1]。',
    answerStatus: 'answered', sources: [{ id: 'queue-1', title: '队列', location: '第 1 页', quote: '队列遵循先进先出。' }],
    links: [], notices: [], autoRag: { enabled: true, route: 'tool', toolCalls: 1 }
  });
  assert.equal(reply.status, 'ok');
  assert.equal(reply.route, 'general');
  assert.equal(reply.engine, '资料问答');
  assert.equal(reply.online, true);
  assert.equal(reply.sources.length, 1);
  assert.equal(reply.sources[0].id, 'queue-1');
  assert.equal(reply.sources[0].quote, '队列遵循先进先出。');
});

test('companion mapping preserves incomplete statuses, notices and metadata', () => {
  for (const status of ['partial','stale','cancelled']) {
    const reply = mapCompanionReply({
      status: 'ok', route: 'general', engine: 'augmented-rag', answer: '半段回答',
      answerStatus: status, reason: 'STREAM_INTERRUPTED', sourcePolicy: 'augmented',
      autoRag: { enabled: true, route: 'tool' }, notices: [{ code: 'ANSWER_PARTIAL', message: '回答未完成' }],
      sources: []
    });
    assert.equal(reply.answerStatus, status);
    assert.equal(reply.online, false);
    assert.equal(reply.reason, 'STREAM_INTERRUPTED');
    assert.equal(reply.sourcePolicy, 'augmented');
    assert.equal(reply.autoRag.route, 'tool');
    assert.equal(reply.notices[0].code, 'ANSWER_PARTIAL');
    if (status !== 'partial') assert.equal(reply.failed, true);
  }
});
