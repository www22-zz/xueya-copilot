"""Trace real read-only tool attempts without leaking evidence or faking success.

The default augmented answer path no longer opens an MCP session.  Fixed
learning-data queries, explicit web search and the explicitly requested Planner
are the remaining consumers of the trace contract.
"""
import json
from contextlib import asynccontextmanager

from test_agent_p1 import host, ask, plan, call, finish, SOURCE
from backend.xueya.common import AppError


def test_dynamic_stream_exposes_arguments_before_observation_and_correlates_round(host):
    with host() as (client, requests, _):
        result, events = ask(client, stream=True)
        assert result['agent']['status'] == 'completed'
        pending = next(e['agent'] for e in events if e.get('stage') == 'tool')
        action = pending['decisions'][-1]
        assert action['tool'] == 'search_materials' and action['arguments']['query']
        assert not pending['observations']
        for observation in result['agent']['observations']:
            decision = next(d for d in result['agent']['decisions'] if d['round'] == observation['round'])
            assert decision['tool'] == observation['tool']
            assert decision['arguments'] == observation['arguments']


def test_fixed_data_tool_trace_reports_running_and_completed_actual_calls_without_dynamic_agent(host):
    with host() as (client, requests, _):
        result, events = ask(client, '查看我的错题', stream=True)
        pending = next(e['toolCalls'] for e in events if e.get('stage') == 'tool' and e.get('toolCalls'))
        assert pending[0]['status'] == 'running'
        assert pending[0]['tool'] == 'list_wrong_questions'
        assert pending[0]['arguments'] == {'limit': 20}
        done = events[-1]
        assert done['type'] == 'done'
        assert 'agent' not in done and requests == []
        assert done['sourcePolicy'] == 'augmented' and done['semanticReview'] == 'not_run'
        assert done['model'] == 'server-tools' and done['engine'] == 'learning-data'
        calls = done['toolCalls']
        assert calls[0]['tool'] == 'list_wrong_questions'
        assert calls[0]['arguments'] == {'limit': 20}
        assert calls[0]['status'] == 'completed' and 'data' in calls[0]
        assert pending[0]['status'] == 'running'  # Earlier SSE snapshots are immutable.
        assert set(calls[0]['data']) <= {'count', 'topics'}
        assert SOURCE['quote'] not in json.dumps(result, ensure_ascii=False)
        assert SOURCE['quote'] not in json.dumps(events, ensure_ascii=False)


def test_fixed_data_tool_keeps_failed_tool_record_when_answer_is_unavailable(host, monkeypatch):
    class Broken:
        definitions = {'list_wrong_questions': {}}

        async def call(self, *args, **kwargs):
            raise AppError('MCP_BUSY')

    @asynccontextmanager
    async def unavailable(*args, **kwargs):
        yield Broken()

    monkeypatch.setattr('backend.xueya.agent.open_session', unavailable)
    with host() as (client, requests, _):
        result, events = ask(client, '查看我的错题', stream=True)
        assert result['answerStatus'] == 'unavailable' and result['reason'] == 'MCP_BUSY'
        assert result['sources'] == []
        assert result['engine'] == 'learning-data'
        assert any(e.get('status') == 'degraded' for e in events)
        call = result['toolCalls'][0]
        assert call['tool'] == 'list_wrong_questions'
        assert call['arguments'] == {'limit': 20}
        assert call['status'] == 'failed' and call['data']['error'] == 'MCP_BUSY'
        assert requests == []


def test_ten_tool_results_survive_final_trace_while_model_observations_stay_bounded(host):
    def script(value, platform):
        n = value['state']['decisionCount']
        if n <= 10:
            decision = {'action': call('read', 'read_source', sourceId='trace-'+str(n))}
            if n == 1:
                decision['plan'] = plan(['read', 'answer'])
            return decision
        return {'action': finish(answer={'answer': '队列原文片段 1', 'sources': ['trace-1']})}

    with host(script, agent_max_rounds=12, run_model_calls=12) as (client, requests, p):
        for n in range(1, 11):
            p.repo.put(p.scope(), 'source', 'trace-'+str(n), {
                'id': 'trace-'+str(n), 'title': '队列原文 '+str(n),
                'quote': '队列原文片段 '+str(n), 'location': '第一章'}, 0)
        result, _ = ask(client)
        assert result['agent']['status'] == 'completed'
        observations = result['agent']['observations']
        assert len(observations) == 10
        assert [o['round'] for o in observations] == list(range(1, 11))
        sent = json.loads(requests[-1]['messages'][-1]['content'])
        assert len(sent['state']['observations']) == 8
