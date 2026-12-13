"""R6 UI probe (read-only): inspect real learning-loop payloads against the isolated copy."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.database import Database  # noqa: E402
from backend.xueya.learning_loop import LearningLoopService  # noqa: E402

DB = ROOT / '.tmp' / 'r6-ui' / 'db' / 'workspace.sqlite'
OWNER = 'account-351e514f47f53adfe65deea7bcd8c19189209802'


def main():
    svc = LearningLoopService(Database(DB))
    review = svc.review(OWNER, scene='all', limit=100)
    print('counts', json.dumps(review['counts'], ensure_ascii=False))
    print('sceneCounts', json.dumps(review['sceneCounts'], ensure_ascii=False))
    retry_rows = [i for i in review['questions'] if i.get('retryable')]
    print('retryable', [i['questionId'] for i in retry_rows])
    for item in retry_rows:
        print('retry item:', json.dumps(item, ensure_ascii=False, indent=1)[:4000])
    print('items:')
    for item in review['questions'][:25]:
        print(item['questionId'], item['type'], item['scenes'], 'quar=', item['quarantined'],
              'hidden=', item['answerHidden'], 'retry=', item['retryable'], 'avail=', item['questionAvailable'],
              'hasAnswer=', 'answer' in item, 'wrongCount=', item['wrongCount'], 'lastWrongAt=', item.get('lastWrongAt'))
    summary = svc.summary(OWNER)
    print('summary', json.dumps(summary['summary'], ensure_ascii=False, indent=1)[:3000])
    weak = svc.weak_points(OWNER)
    print('weak totals', json.dumps(weak['totals'], ensure_ascii=False))
    for course in weak['courses']:
        print('course', course['courseId'], course['name'], 'weak', course['weakNodes'],
              'unlearned', course['unlearnedNodes'], 'nodes', len(course['nodes']))
        for node in course['nodes']:
            if node['status'] != 'unlearned':
                print('  node', node['nodeId'], node['title'][:26], node['status'], 'wrong=', node['wrongCount'],
                      'attempted=', node['attempted'], 'accuracy=', node['accuracy'])
    retry = svc.retry(OWNER, {'questionIds': [i['questionId'] for i in retry_rows[:1]],
                              'operationId': 'probe-' + json.dumps([i['questionId'] for i in retry_rows[:1]])})
    print('retry payload:', json.dumps(retry, ensure_ascii=False, indent=1)[:3000])


if __name__ == '__main__':
    main()
