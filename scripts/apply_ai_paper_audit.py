"""Attach v2 audit outcomes to an AI paper template and quarantine if incomplete."""
from __future__ import annotations
import argparse, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'backend' / 'xueya' / 'data' / 'redesign'


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--paper', default='')
    parser.add_argument('--report', default=str(DATA / 'audit' / 'audit-v2-ai-exam.json'))
    parser.add_argument('--apply', action='store_true')
    options = parser.parse_args(argv)
    files = sorted((DATA / 'ai-exams').glob('*.json'))
    path = Path(options.paper) if options.paper else files[-1]
    payload = json.loads(path.read_text(encoding='utf-8'))
    report = json.loads(Path(options.report).read_text(encoding='utf-8'))
    records = {row['id']: row for row in report.get('questions') or []}
    failed = []
    for index, question in enumerate(payload.get('questions') or [], start=1):
        qid = payload.get('id', 'ai-exam') + ':' + str(index)
        question['id'] = qid
        question['version'] = 1
        record = records.get(qid)
        if record:
            question['audit'] = {'auditVersion': record.get('auditVersion'), 'verdict': record.get('verdict'),
                                 'failureReasons': record.get('failureReasons') or [],
                                 'contentHash': record.get('contentHash')}
            if record.get('verdict') != 'approved':
                failed.append(qid)
        else:
            failed.append(qid)
    payload['review'] = {'status': 'rejected_v2' if failed else 'approved_v2',
                         'method': 'qa-v2-independent+semantic',
                         'auditReport': str(Path(options.report)),
                         'questionCount': len(payload.get('questions') or []),
                         'failedQuestionIds': failed,
                         'failedCount': len(failed)}
    if options.apply:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'paper': payload.get('id'), 'questions': len(payload.get('questions') or []),
                      'failed': len(failed), 'review': payload['review']['status']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
