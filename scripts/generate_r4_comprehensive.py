"""Generate R4 comprehensive questions for the seven v2 blueprint slots.

Each slot is generated separately with explicit part points; generation output is
treated as a candidate and must still pass the v2 independent audit before it is
appended to the public bank or imported.
"""
from __future__ import annotations
import json, time
from pathlib import Path
from scripts.ai_content_client import STRONG_MODEL, call, parse_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r4-comprehensive-candidates.json'
SLOTS = [
    (41, '数据结构', 13, [5, 4, 4], '树/图算法设计：给定具体数据，要求算法思想、伪代码/步骤、复杂度或构造结果'),
    (42, '数据结构', 10, [4, 3, 3], '查找/散列综合：装填因子、平均查找长度或索引结构计算'),
    (43, '计算机组成原理', 10, [4, 3, 3], 'Cache 地址映射与缺失/总线时间计算'),
    (44, '计算机组成原理', 13, [5, 4, 4], '指令系统/CPU/流水线综合：数据通路、冒险或性能'),
    (45, '操作系统', 8, [3, 3, 2], '虚拟内存页面置换与缺页/地址转换'),
    (46, '操作系统', 7, [3, 2, 2], '进程同步/调度/银行家算法综合'),
    (47, '计算机网络', 9, [3, 3, 3], 'TCP/子网/时延综合计算'),
]

def main():
    questions = []
    for position, subject, total, points, topic in SLOTS:
        system = ('你是严谨的 408 命题专家。题目必须原创，不得复制历年真题；条件完整、各小问独立可评分、'                  '计算可复核；不得在题干中泄漏答案。只输出 JSON。')
        user = (f'科目：{subject}。为 408 综合应用题第 {position} 题出一道原创题，总分 {total} 分，'                f'小问分值依次 {points}，主题：{topic}。输出 JSON：{{"questions":[{{"topic":"...",'                f'"prompt":"...","parts":[{{"id":"p1","label":"...","points":{points[0]},"reference":"..."}},'                f'...],"explanation":"..."}}]}}。每个小问 reference 必须给出可核对的步骤与答案；'                '题干给具体数据，不能用“若干/任意”代替；总分必须恰好等于各部分之和。')
        record = call('r4:short:' + str(position), [
            {'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            model=STRONG_MODEL, max_tokens=4096, temperature=0.2, thinking={'type': 'disabled'}, timeout=180)
        value = parse_json(record['content'])
        question = (value.get('questions') or [None])[0]
        if not isinstance(question, dict):
            print(json.dumps({'position': position, 'error': 'invalid-output'}, ensure_ascii=False)); continue
        question['id'] = 'r4-408-c' + str(position)
        question['questionVersion'] = 1
        question['subject'] = subject
        question['type'] = 'short'
        question['scene'] = 'exam408'
        question['points'] = total
        question['sourceType'] = 'ai_original'
        question['licenseStatus'] = 'original'
        question['visibility'] = 'public_fixed'
        question['review'] = {'status': 'candidate_v2', 'method': 'r4-generated-awaiting-audit'}
        questions.append(question)
        print(json.dumps({'position': position, 'id': question['id'], 'parts': question.get('parts')}, ensure_ascii=False), flush=True)
    OUT.write_text(json.dumps({'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'model': STRONG_MODEL, 'questions': questions}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'file': str(OUT), 'questions': len(questions)}, ensure_ascii=False))

if __name__ == '__main__':
    main()
