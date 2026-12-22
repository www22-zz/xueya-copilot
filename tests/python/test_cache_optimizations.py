"""Regression coverage for site-wide read cache/query optimizations."""
from backend.xueya.common import Scope
from backend.xueya.jobs import JobQueue
from backend.xueya.platform import Platform
from backend.xueya.practice_state import PracticeState
from backend.xueya.resources import Resources


def test_repository_batch_course_names_preserve_source_bound_overrides(tmp_path):
    platform = Platform(tmp_path / 'data', recover=False)
    owner = 'account-cache'
    platform.repo.ensure_course(owner, {'id': 'course-a', 'name': '缓存课程A'})
    platform.repo.ensure_course(owner, {'id': 'course-b', 'name': '缓存课程B'})
    scope = Scope(user_id=owner, course_id='course-a')
    platform.repo.put(scope, 'artifact', 'source-bound-knowledge-base',
                      {'kind': 'source-bound-knowledge-base', 'name': '资料库绑定名称'}, 0)
    courses = {row['id']: row for row in platform.repo.courses(owner)}
    assert courses['course-a']['name'] == '资料库绑定名称'
    assert courses['course-b']['name'] == '缓存课程B'
    workspace = platform.repo.save_workspace(owner, {
        'version': 3, 'activeId': 'course-a',
        'courses': [
            {'id': 'course-a', 'name': '旧名称A', 'archived': False, 'data': {}},
            {'id': 'course-b', 'name': '旧名称B', 'archived': False, 'data': {}},
        ],
    }, 0)
    loaded = platform.repo.get_workspace(owner)
    names = {course['id']: course['name'] for course in loaded['data']['courses']}
    assert names == {'course-a': '资料库绑定名称', 'course-b': '旧名称B'}
    assert workspace['version'] == 1
    platform.db.close()


def test_job_list_returns_the_same_projection_as_get_in_descending_order(tmp_path, monkeypatch):
    monkeypatch.setattr('backend.xueya.jobs.utc_now', lambda: '2026-01-01T00:00:00.000Z')
    platform = Platform(tmp_path / 'data', recover=False)
    platform.jobs.handlers['dummy'] = lambda *args, **kwargs: None
    ids = []
    for index in range(3):
        job = platform.jobs.submit(platform.user_id, {
            'type': 'dummy', 'courseId': 'course-default', 'resource': 'cpu',
            'idempotencyKey': f'cache-job-{index}', 'input': {'index': index},
        })
        ids.append(job['id'])
    listed = platform.jobs.list(platform.user_id)
    assert [row['id'] for row in listed] == list(reversed(ids))
    for row in listed:
        single = platform.jobs.get(row['id'], platform.user_id)
        assert row == single
        assert set(row) == {'id', 'courseId', 'type', 'status', 'progress', 'checkpoint', 'result',
                            'error', 'attempts', 'resource', 'leaseUntil', 'createdAt', 'updatedAt'}
    platform.db.close()


def test_practice_state_cache_reuses_derived_state_and_sees_external_event_changes(tmp_path):
    platform = Platform(tmp_path / 'data', recover=False)
    state = PracticeState(platform)
    calls = []
    original_events = state.events
    state.events = lambda scope: (calls.append(scope), original_events(scope))[1]
    first = state.state('cache-user')
    assert first['serverSeq'] == 0
    assert len(calls) == 1
    cached = state.state('cache-user')
    assert cached == first
    assert len(calls) == 1, 'unchanged account state is served from the derived-state cache'
    state.accept('cache-user', [{'opId': 'op-cache-1', 'kind': 'answer', 'questionId': 'h100-01',
                                'questionType': 'single', 'payload': {'result': 'wrong', 'questionType': 'single'}}])
    after_accept = state.state('cache-user')
    assert after_accept['statuses']['h100-01']['wrongCount'] == 1
    before_external = len(calls)
    assert state.state('cache-user') == after_accept
    assert len(calls) == before_external, 'mutations refresh the cache without another replay'
    # A direct write (for example another process or SQL path) changes the cheap
    # count/version/rowid fingerprint and forces a rebuild.
    scope = state.scope('cache-user')
    platform.repo.put(scope, 'event', 'direct-event', {
        'id': 'direct-event', 'action': 'answer', 'questionId': 'h100-02', 'questionType': 'single',
        'payload': {'result': 'wrong', 'questionType': 'single'}, 'serverSeq': 99, 'at': '2026-01-01T00:00:00.000Z',
    }, 0)
    rebuilt = state.state('cache-user')
    assert rebuilt['statuses']['h100-02']['wrongCount'] == 1
    assert len(calls) > before_external
    platform.db.close()
