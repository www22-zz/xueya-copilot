"""Build a verifiable 2009-2026 408 index skeleton and standard blueprint.

The index records year/question-number/source links. It does NOT copy question text
and never claims that an external rebuild is an official paper. Rows without a
verified subject/topic are marked unverified. The standard blueprint is a project
simulation blueprint (47 questions / 150 points / 180 minutes), not an official
per-year paper structure.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'backend' / 'xueya' / 'data'
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign'
SELECTION = DATA / 'exam408_selection.json'
SOURCES = DATA / 'exam408_sources.json'
YEARS = [str(year) for year in range(2009, 2027)]
SOURCE_2026 = {
    'paper': 'https://github.com/neville-studio/408-exam-paper',
    'answers': 'https://github.com/neville-studio/408-exam-paper',
    'index': 'https://github.com/neville-studio/408-exam-paper',
    'note': '2026 rebuild repository; third-party rebuilt text, not official paper; only index link.',
}
BLUEPRINT = {
    'id': 'blueprint-408-standard-v1',
    'version': 1,
    'name': '408 标准模拟卷（项目模拟蓝图）',
    'mode': 'standard',
    'examCode': '408',
    'totalScore': 150,
    'durationMinutes': 180,
    'questionCount': 47,
    'note': '项目标准模拟蓝图，不是对 2009-2026 任一年官方卷结构的断言；四科分值为参考目标，按 2 分单选/10 分综合的整数约束落到 46/44/38/22，并在报告中披露差异。',
    'subjects': {
        '数据结构': {'single': 13, 'comprehensive': 2, 'singleScore': 2, 'comprehensiveScore': 10},
        '计算机组成原理': {'single': 12, 'comprehensive': 2, 'singleScore': 2, 'comprehensiveScore': 10},
        '操作系统': {'single': 9, 'comprehensive': 2, 'singleScore': 2, 'comprehensiveScore': 10},
        '计算机网络': {'single': 6, 'comprehensive': 1, 'singleScore': 2, 'comprehensiveScore': 10},
    },
    'scores': {'数据结构': 46, '计算机组成原理': 44, '操作系统': 38, '计算机网络': 22},
}


def main():
    sources = json.loads(SOURCES.read_text(encoding='utf-8'))
    sources['2026'] = SOURCE_2026
    selection = json.loads(SELECTION.read_text(encoding='utf-8'))['selected']
    verified = {(str(item['year']), str(item['originalNumber'])): item for item in selection}
    rows = []
    for year in YEARS:
        links = sources.get(year, {})
        for number in range(1, 48):
            kind = 'single' if number <= 40 else 'comprehensive'
            ref = verified.get((year, str(number)))
            rows.append({
                'id': 'idx-' + year + '-' + str(number).zfill(2),
                'year': year,
                'number': number,
                'type': kind,
                'points': 2 if kind == 'single' else None,
                'subject': ref.get('subject') if ref else None,
                'topic': ref.get('topic') if ref else None,
                'sourceUrl': links.get('paper') or links.get('index') or '',
                'answersUrl': links.get('answers') or '',
                'sourceStatus': 'index_only',
                'verification': 'verified_index' if ref else 'unverified_index',
                'note': 'Only an index; no question text copied.' if not ref else 'Historical topic reference from existing selection metadata.',
            })
    OUT.mkdir(parents=True, exist_ok=True)
    index_file = OUT / 'exam408-index.json'
    blueprint_file = OUT / 'exam408-blueprint-standard-v1.json'
    index_file.write_text(json.dumps({'version': 'exam408-index-20261213', 'years': YEARS, 'sourcePolicy': 'index_only_no_question_text',
                                      'entries': rows, 'sources': sources}, ensure_ascii=False, indent=2), encoding='utf-8')
    blueprint_file.write_text(json.dumps(BLUEPRINT, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'entries': len(rows), 'years': len(YEARS),
                      'verifiedRows': sum(1 for row in rows if row['verification'] == 'verified_index'),
                      'blueprint': BLUEPRINT['id'], 'totalScore': BLUEPRINT['totalScore']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
