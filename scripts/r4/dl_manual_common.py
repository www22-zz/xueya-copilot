# -*- coding: utf-8 -*-
"""深度学习课程离线原创题目（真实 API 不可用时的替代路径）的紧凑编写助手。

用法：在 scripts/r4/dl_questions_manual_*.py 中
  from scripts.r4.dl_manual_common import S, F, M, H, P
  QUESTIONS = {'dl-c01-n01-q1': S(prompt, options, answer, explanation, difficulty='基础'), ...}
由 scripts/r4.dl_gen_questions --merge-manual 做结构检查、id/节点归属规范化并写入
.tmp/r4-dl/generated-questions.json 与按章候选文件。审核仍必须走真实 API 的 qa-v2.0。
约束：不使用 code 题型；short 必须 >=2 小问且每问有 reference；实践题 CPU/小数据/分钟级，
不出现 GPU 训练、SOTA、伪造准确率/时长表述。
"""
from __future__ import annotations


def S(prompt, options, answer, explanation, difficulty='中等'):
    """单选题：options 恰好 4 项，answer 为 0~3 下标。"""
    return {'type': 'single', 'prompt': prompt, 'options': list(options), 'answer': int(answer),
            'explanation': explanation, 'difficulty': difficulty}


def M(prompt, options, answer, explanation, difficulty='中等'):
    """多选题：options 4 项，answer 为升序下标数组（2~3 项正确）。"""
    return {'type': 'multiple', 'prompt': prompt, 'options': list(options),
            'answer': sorted(int(x) for x in answer), 'explanation': explanation, 'difficulty': difficulty}


def F(prompt, answer, explanation, difficulty='中等'):
    """填空题：题干恰好一处 ____，answer 为 1~3 个等价简短写法（含中英文/缩写/数值+单位）。"""
    values = answer if isinstance(answer, list) else [answer]
    return {'type': 'fill', 'prompt': prompt, 'answer': [str(x) for x in values],
            'explanation': explanation, 'difficulty': difficulty}


def P(label, reference, points=5, pid=None):
    """简答题小问：label 小问题目，reference 可复核参考答案（>=60 字），points 正整数。"""
    return {'id': pid or 'pending', 'label': label, 'points': int(points), 'reference': reference}


def H(prompt, parts, explanation, difficulty='中等'):
    """简答/计算综合题：parts 为 2~3 个小问（P(...)），分值之和 10。"""
    cleaned = []
    for index, part in enumerate(parts, start=1):
        value = dict(part)
        value['id'] = 'p' + str(index)
        cleaned.append(value)
    return {'type': 'short', 'prompt': prompt, 'parts': cleaned,
            'answer': '见各小问参考答案与评分点。', 'explanation': explanation, 'difficulty': difficulty}
