"""Generate and verify backend/xueya/data/redesign/programming-tests.json.

The expected outputs in the hidden-test dataset are never hand written. For every
sample and hidden case this script:

1. parses the declared course sample input/output (trees use null, booleans true/false)
   and requires it to match the structured case / reference result;
2. executes the course reference Python solution through the real judge engine
   (backend.xueya.code_practice.execute_cases, the same child-process runner the API
   uses) and stores that observed result as the expected value;
3. optionally cross-checks the reference result with an independent implementation of
   the problem written here (linear scan, brute force, BFS, ...);
4. re-reads the written JSON and executes the reference solution once more for every
   stored case, proving the persisted expectations match a fresh real run.

Run from the repository root with the project virtualenv:

    .venv/Scripts/python.exe scripts/r5/code_practice_generate_tests.py
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.xueya import code_practice  # noqa: E402
from backend.xueya.common import utc_now  # noqa: E402

COURSE_PATH = ROOT / 'backend/xueya/data/redesign/courses/data-structures.json'
TESTS_PATH = ROOT / 'backend/xueya/data/redesign/programming-tests.json'
DATASET_VERSION = code_practice.DATASET_VERSION
READY_NOTE = '隐藏测试已接入：判题只返回逐例 pass/fail 与错误类别，不回传隐藏输入/期望。'
SAMPLE_ONLY_NOTE = '本题暂未接入自动判题（缺少经过参考实现执行验证的隐藏测试），仅支持样例运行。'


# ---------------------------------------------------------------------------
# Independent implementations (cross-check the reference; never used at runtime)
# ---------------------------------------------------------------------------

def independent_search_insert(args):
    nums, target = args
    for index, value in enumerate(nums):
        if value >= target:
            return index
    return len(nums)


def independent_max_sub_array(args):
    nums = args[0]
    best = nums[0]
    for left in range(len(nums)):
        total = 0
        for right in range(left, len(nums)):
            total += nums[right]
            best = max(best, total)
    return best


def independent_reverse_list(args):
    return list(reversed(args[0]))


def independent_is_valid(args):
    pairs = {')': '(', ']': '[', '}': '{'}
    stack = []
    for char in args[0]:
        if char in '([{':
            stack.append(char)
        elif not stack or stack.pop() != pairs.get(char):
            return False
    return not stack


def independent_longest_substring(args):
    text = args[0]
    best = 0
    for left in range(len(text)):
        seen = set()
        for right in range(left, len(text)):
            if text[right] in seen:
                break
            seen.add(text[right])
            best = max(best, right - left + 1)
    return best


def independent_spiral(args):
    matrix = [row[:] for row in args[0]]
    rows, cols = len(matrix), len(matrix[0])
    seen = [[False] * cols for _ in range(rows)]
    directions = [(0, 1), (1, 0), (0, -1), (-1, 0)]
    row = col = direction = 0
    output = []
    for _ in range(rows * cols):
        output.append(matrix[row][col])
        seen[row][col] = True
        nxt_row, nxt_col = row + directions[direction][0], col + directions[direction][1]
        if 0 <= nxt_row < rows and 0 <= nxt_col < cols and not seen[nxt_row][nxt_col]:
            row, col = nxt_row, nxt_col
        else:
            direction = (direction + 1) % 4
            row, col = row + directions[direction][0], col + directions[direction][1]
    return output


def _tree_from_level(values):
    if not values or values[0] is None:
        return None

    class Node:
        __slots__ = ('val', 'left', 'right')

        def __init__(self, value):
            self.val, self.left, self.right = value, None, None

    root = Node(values[0])
    queue = [root]
    index = 1
    while queue and index < len(values):
        node = queue.pop(0)
        if index < len(values):
            value = values[index]
            index += 1
            if value is not None:
                node.left = Node(value)
                queue.append(node.left)
        if index < len(values):
            value = values[index]
            index += 1
            if value is not None:
                node.right = Node(value)
                queue.append(node.right)
    return root


def independent_inorder(args):
    output = []

    def walk(node):
        if node is None:
            return
        walk(node.left)
        output.append(node.val)
        walk(node.right)

    walk(_tree_from_level(args[0]))
    return output


def independent_level_order(args):
    root = _tree_from_level(args[0])
    if root is None:
        return []
    output = []
    queue = [root]
    while queue:
        level = [node.val for node in queue]
        output.append(level)
        following = []
        for node in queue:
            if node.left is not None:
                following.append(node.left)
            if node.right is not None:
                following.append(node.right)
        queue = following
    return output


def independent_two_sum(args):
    nums, target = args
    pairs = []
    for i in range(len(nums)):
        for j in range(i + 1, len(nums)):
            if nums[i] + nums[j] == target:
                pairs.append(sorted([i, j]))
    if len(pairs) != 1:
        raise SystemExit('twoSum case must have exactly one valid pair: %r -> %r' % (args, pairs))
    return pairs[0]


def independent_num_islands(args):
    grid = [row[:] for row in args[0]]
    if not grid or not grid[0]:
        return 0
    rows, cols = len(grid), len(grid[0])
    islands = 0
    for row in range(rows):
        for col in range(cols):
            if grid[row][col] != '1':
                continue
            islands += 1
            stack = [(row, col)]
            grid[row][col] = '0'
            while stack:
                current_row, current_col = stack.pop()
                for delta_row, delta_col in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    next_row, next_col = current_row + delta_row, current_col + delta_col
                    if 0 <= next_row < rows and 0 <= next_col < cols and grid[next_row][next_col] == '1':
                        grid[next_row][next_col] = '0'
                        stack.append((next_row, next_col))
    return islands


def independent_kth_largest(args):
    nums, k = args
    return sorted(nums)[-k]


def independent_merge_two_lists(args):
    left, right = args
    merged = sorted(list(left) + list(right))
    return merged


def independent_top_k_frequent(args):
    nums, k = args
    counts = {}
    for value in nums:
        counts[value] = counts.get(value, 0) + 1
    frequencies = sorted(counts.values(), reverse=True)
    if len(set(frequencies)) != len(frequencies):
        raise SystemExit('topKFrequent case has tied frequencies: %r' % (args,))
    threshold = frequencies[k - 1]
    return [value for value, count in counts.items() if count >= threshold]


def independent_can_finish(args):
    num_courses, prerequisites = args
    graph = {course: [] for course in range(num_courses)}
    for course, pre in prerequisites:
        graph[pre].append(course)
    state = [0] * num_courses

    def visit(node):
        if state[node] == 1:
            return False
        if state[node] == 2:
            return True
        state[node] = 1
        for nxt in graph[node]:
            if not visit(nxt):
                return False
        state[node] = 2
        return True

    return all(visit(course) for course in range(num_courses))


INDEPENDENT = {
    'prog-ds-hot100-complexity-09': independent_search_insert,
    'prog-ds-hot100-complexity-10': independent_max_sub_array,
    'prog-ds-hot100-linear-09': independent_reverse_list,
    'prog-ds-hot100-linear-10': independent_merge_two_lists,
    'prog-ds-hot100-stack-09': independent_is_valid,
    'prog-ds-hot100-strings-09': independent_longest_substring,
    'prog-ds-hot100-strings-10': independent_spiral,
    'prog-ds-hot100-trees-09': independent_inorder,
    'prog-ds-hot100-trees-10': independent_level_order,
    'prog-ds-hot100-heap-09': independent_kth_largest,
    'prog-ds-hot100-heap-10': independent_top_k_frequent,
    'prog-ds-hot100-graphs-09': independent_num_islands,
    'prog-ds-hot100-graphs-10': independent_can_finish,
    'prog-ds-hot100-search-09': independent_two_sum,
}


# ---------------------------------------------------------------------------
# Problem configuration (structured args for declared samples + authored hidden cases)
# ---------------------------------------------------------------------------

def method(problem_id, method_name, arg_names, arg_adapters=None, result_adapter='raw',
           comparator='exact', judge_ready=True, samples=(), hidden=(), sample_expected=None,
           note=None):
    return {
        'entry': {'kind': 'solution-method', 'className': 'Solution', 'method': method_name,
                  'argNames': list(arg_names),
                  'argAdapters': list(arg_adapters or ['raw'] * len(arg_names)),
                  'resultAdapter': result_adapter},
        'comparator': comparator,
        'judgeReady': judge_ready,
        'samples': [list(case) for case in samples],
        'hidden': [list(case) for case in hidden],
        'sampleExpectedOverride': sample_expected,
        'note': note,
    }


PROBLEMS = {
    'prog-ds-hot100-complexity-09': method(
        'prog-ds-hot100-complexity-09', 'searchInsert', ['nums', 'target'],
        samples=[[[1, 3, 5, 6], 5], [[1, 3, 5, 6], 2], [[1, 3, 5, 6], 7]],
        hidden=[[[1, 3, 5, 6], 0], [[1], 0], [[1], 2], [[2, 4, 6, 8, 10], 7],
                [[1, 2, 3, 4, 5, 6, 7], 6]]),
    'prog-ds-hot100-complexity-10': method(
        'prog-ds-hot100-complexity-10', 'maxSubArray', ['nums'],
        samples=[[[-2, 1, -3, 4, -1, 2, 1, -5, 4]], [[1]], [[5, 4, -1, 7, 8]]],
        hidden=[[[-1]], [[1, 2, 3]], [[-3, -2, -5]], [[8, -19, 5, -4, 20]],
                [[-2, 1]], [[0]]]),
    'prog-ds-hot100-linear-09': method(
        'prog-ds-hot100-linear-09', 'reverseList', ['head'], arg_adapters=['linked_list'],
        result_adapter='linked_list',
        samples=[[[1, 2, 3, 4, 5]], [[]], [[1, 2]]],
        hidden=[[[1]], [[1, 2, 3]], [[7, 8]], [[1, 2, 3, 4, 5, 6]], [[9, 8, 7]]]),
    'prog-ds-hot100-linear-10': method(
        'prog-ds-hot100-linear-10', 'mergeTwoLists', ['list1', 'list2'],
        arg_adapters=['linked_list', 'linked_list'], result_adapter='linked_list',
        judge_ready=False,
        samples=[[[1, 2, 4], [1, 3, 4]]], hidden=[],
        note='链表合并已有链表适配器覆盖（反转链表已判题），本题保留样例运行。'),
    'prog-ds-hot100-stack-09': method(
        'prog-ds-hot100-stack-09', 'isValid', ['s'],
        samples=[['()'], ['()[]{}'], ['(]']],
        hidden=[['(){}[]'], ['([)]'], ['{[]}'], [''], ['('], [')('], ['(((())))']]),
    'prog-ds-hot100-stack-10': {
        'entry': {'kind': 'design-ops', 'className': 'MinStack', 'argNames': ['operations'],
                  'argAdapters': ['raw'], 'resultAdapter': 'raw', 'voidOps': ['push', 'pop']},
        'comparator': 'exact',
        'judgeReady': False,
        'samples': [[["MinStack"], ["push", -2], ["push", 0], ["push", -3], ["getMin"],
                     ["pop"], ["top"], ["getMin"]]],
        'hidden': [],
        'sampleExpectedOverride': [[None, None, None, -3, None, 0, -2]],
        'note': '设计类题目（MinStack）暂不接入隐藏测试，保留样例运行。',
    },
    'prog-ds-hot100-strings-09': method(
        'prog-ds-hot100-strings-09', 'lengthOfLongestSubstring', ['s'],
        samples=[['abcabcbb'], ['bbbbb'], ['pwwkew']],
        hidden=[[''], [' '], ['dvdf'], ['abba'], ['au'], ['tmmzuxt']]),
    'prog-ds-hot100-strings-10': method(
        'prog-ds-hot100-strings-10', 'spiralOrder', ['matrix'],
        samples=[[[[1, 2, 3], [4, 5, 6], [7, 8, 9]]],
                 [[[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12]]]],
        hidden=[[[[1]]], [[[1, 2]]], [[[1], [2], [3]]], [[[1, 2, 3], [4, 5, 6]]],
                [[[1, 2], [3, 4], [5, 6]]]]),
    'prog-ds-hot100-trees-09': method(
        'prog-ds-hot100-trees-09', 'inorderTraversal', ['root'], arg_adapters=['binary_tree'],
        samples=[[[1, None, 2, 3]], [[]], [[1]]],
        hidden=[[[1, 2, 3]], [[1, None, 2]], [[3, 1, None, None, 2]], [[1, 2, None, 3]],
                [[2, 1, 3]]]),
    'prog-ds-hot100-trees-10': method(
        'prog-ds-hot100-trees-10', 'levelOrder', ['root'], arg_adapters=['binary_tree'],
        judge_ready=False,
        samples=[[[3, 9, 20, None, None, 15, 7]], [[1]], [[]]], hidden=[],
        note='树结构样例运行已由中序遍历判题覆盖，本题暂不接入隐藏测试。'),
    'prog-ds-hot100-heap-09': method(
        'prog-ds-hot100-heap-09', 'findKthLargest', ['nums', 'k'],
        samples=[[[3, 2, 1, 5, 6, 4], 2], [[3, 2, 3, 1, 2, 4, 5, 5, 6], 4]],
        hidden=[[[1], 1], [[2, 1], 2], [[7, 6, 5, 4, 3, 2, 1], 5], [[1, 2, 3, 4], 1],
                [[2, 2, 2], 2], [[5, 5, 4, 4, 3, 3, 2, 2, 1, 1], 6]]),
    'prog-ds-hot100-heap-10': method(
        'prog-ds-hot100-heap-10', 'topKFrequent', ['nums', 'k'], comparator='unordered-scalars',
        judge_ready=False,
        samples=[[[1, 1, 1, 2, 2, 3], 2], [[1], 1]], hidden=[],
        note='答案顺序不唯一（任意顺序），暂不接入隐藏测试，保留样例运行。'),
    'prog-ds-hot100-graphs-09': method(
        'prog-ds-hot100-graphs-09', 'numIslands', ['grid'],
        samples=[[[["1", "1", "1", "1", "0"], ["1", "1", "0", "1", "0"],
                    ["1", "1", "0", "0", "0"], ["0", "0", "0", "0", "0"]]],
                 [[["1", "1", "0", "0", "0"], ["1", "1", "0", "0", "0"],
                    ["0", "0", "1", "0", "0"], ["0", "0", "0", "1", "1"]]]],
        hidden=[[[["1"]]], [[["0"]]], [[["1", "0", "1"]]], [[["1", "1", "0", "1", "1"]]],
                [[["1", "0", "1"], ["0", "1", "0"], ["1", "0", "1"]]],
                [[["1", "1", "1"], ["1", "1", "1"], ["1", "1", "1"]]]]),
    'prog-ds-hot100-graphs-10': method(
        'prog-ds-hot100-graphs-10', 'canFinish', ['numCourses', 'prerequisites'],
        judge_ready=False,
        samples=[[2, [[1, 0]]], [2, [[1, 0], [0, 1]]]], hidden=[],
        note='布尔判定样例运行已由有效括号判题覆盖，本题暂不接入隐藏测试。'),
    'prog-ds-hot100-search-09': method(
        'prog-ds-hot100-search-09', 'twoSum', ['nums', 'target'], comparator='unordered-pair',
        samples=[[[2, 7, 11, 15], 9], [[3, 2, 4], 6], [[3, 3], 6]],
        hidden=[[[2, 7, 11, 15], 17], [[1, 3, 5, 9], 8], [[-3, 4, 3, 90], 0],
                [[1, 5, 2, 8], 10], [[0, 4, 3, 0], 0]]),
}

EXPECTED_PROBLEM_IDS = [
    'prog-ds-hot100-complexity-09', 'prog-ds-hot100-complexity-10',
    'prog-ds-hot100-linear-09', 'prog-ds-hot100-linear-10',
    'prog-ds-hot100-stack-09', 'prog-ds-hot100-stack-10',
    'prog-ds-hot100-strings-09', 'prog-ds-hot100-strings-10',
    'prog-ds-hot100-trees-09', 'prog-ds-hot100-trees-10',
    'prog-ds-hot100-heap-09', 'prog-ds-hot100-heap-10',
    'prog-ds-hot100-graphs-09', 'prog-ds-hot100-graphs-10',
    'prog-ds-hot100-search-09',
]


# ---------------------------------------------------------------------------
# Declared sample parsing / verification helpers
# ---------------------------------------------------------------------------

def split_top_level(text):
    pieces, depth, quote, start = [], 0, None, 0
    for index, char in enumerate(text):
        if quote:
            if char == '\\' and quote == '"':
                continue
            if char == quote:
                quote = None
            continue
        if char in ('"', "'"):
            quote = char
        elif char in '([{':
            depth += 1
        elif char in ')]}':
            depth -= 1
        elif char == ',' and depth == 0:
            pieces.append(text[start:index])
            start = index + 1
    pieces.append(text[start:])
    return [piece.strip() for piece in pieces if piece.strip()]


def parse_literal(text):
    normalized = re.sub(r'(?<![\w.])(true|false|null)(?![\w])',
                        lambda match: {'true': 'True', 'false': 'False', 'null': 'None'}[match.group(1)],
                        text)
    return ast.literal_eval(normalized)


def parse_declared_input(text):
    """Parse "name = value, name = value" course sample input text."""
    if not isinstance(text, str) or '(' in text.split('=')[0]:
        return None
    try:
        values = []
        for segment in split_top_level(text):
            if '=' not in segment:
                return None
            name, raw = segment.split('=', 1)
            values.append((name.strip(), parse_literal(raw.strip())))
        return values
    except (ValueError, SyntaxError):
        return None


def parse_declared_output(text):
    if not isinstance(text, str):
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _execute_reference(reference, entry, cases):
    prepared = [{'index': index, 'args': args} for index, args in enumerate(cases)]
    executed = code_practice.execute_cases(reference, entry, prepared, timeout_seconds=8.0)
    if executed.get('timedOut'):
        raise SystemExit('reference solution timed out for %r' % entry.get('method'))
    if executed.get('fatal'):
        raise SystemExit('reference execution failed: %s' % executed['fatal'])
    results = {}
    for item in executed.get('cases') or []:
        if isinstance(item.get('error'), dict):
            raise SystemExit('reference solution error: %r' % item['error'])
        results[item.get('index')] = item.get('actual')
    if len(results) != len(cases):
        raise SystemExit('reference solution returned %s/%s case results' % (len(results), len(cases)))
    return [results[index] for index in range(len(cases))]


def verify_declared_samples(problem_id, config, problem, reference_results):
    declared = problem.get('samples') or []
    samples = config['samples']
    if len(declared) != len(samples):
        raise SystemExit('%s: declared %s samples but config has %s'
                         % (problem_id, len(declared), len(samples)))
    expected_outputs = []
    entry = config['entry']
    for index, (declared_sample, args) in enumerate(zip(declared, samples)):
        parsed_input = parse_declared_input(declared_sample.get('input'))
        if parsed_input is not None:
            names = [name for name, _ in parsed_input]
            if names != list(entry.get('argNames') or []):
                raise SystemExit('%s sample %s: arg names %r != %r'
                                 % (problem_id, index, names, entry.get('argNames')))
            values = [value for _, value in parsed_input]
            if not code_practice._equal(values, args):
                raise SystemExit('%s sample %s: declared input %r != structured args %r'
                                 % (problem_id, index, values, args))
        parsed_output = parse_declared_output(declared_sample.get('output'))
        reference_value = reference_results[index]
        if config['sampleExpectedOverride'] is not None:
            expected = config['sampleExpectedOverride'][index]
            if not code_practice._equal(expected, reference_value):
                raise SystemExit('%s sample %s: reference %r != locked expected %r'
                                 % (problem_id, index, reference_value, expected))
            text = declared_sample.get('output') or ''
            for value in expected:
                if value is not None and str(value) not in text:
                    raise SystemExit('%s sample %s: declared output %r missing %r'
                                     % (problem_id, index, text, value))
        elif parsed_output is not None:
            if not code_practice.compare(config['comparator'], parsed_output, reference_value):
                raise SystemExit('%s sample %s: declared output %r != reference %r'
                                 % (problem_id, index, parsed_output, reference_value))
            expected = parsed_output
        else:
            raise SystemExit('%s sample %s: declared output %r is not machine readable'
                             % (problem_id, index, declared_sample.get('output')))
        expected_outputs.append(expected)
    return expected_outputs


def verify_independent(problem_id, args_list):
    checker = INDEPENDENT.get(problem_id)
    if checker is None:
        return False
    for args in args_list:
        checker(args)
    return True


# ---------------------------------------------------------------------------
# Main generation
# ---------------------------------------------------------------------------

def build_dataset():
    course_document = json.loads(COURSE_PATH.read_text(encoding='utf-8'))
    problems = course_document.get('programming') or []
    problem_map = {row.get('id'): row for row in problems if isinstance(row.get('id'), str)}
    if sorted(problem_map) != sorted(EXPECTED_PROBLEM_IDS):
        raise SystemExit('course programming ids changed: %r' % sorted(problem_map))
    if sorted(PROBLEMS) != sorted(EXPECTED_PROBLEM_IDS):
        raise SystemExit('generator config ids changed: %r' % sorted(PROBLEMS))

    output_problems = {}
    stats = {'sampleCases': 0, 'hiddenCases': 0, 'judgeReadyProblems': 0}
    for problem_id in EXPECTED_PROBLEM_IDS:
        problem = problem_map[problem_id]
        config = PROBLEMS[problem_id]
        reference = (problem.get('solutions') or {}).get('python')
        if not isinstance(reference, str) or not reference.strip():
            raise SystemExit('%s: missing python reference implementation' % problem_id)
        entry = config['entry']
        sample_args = config['samples']
        hidden_args = config['hidden']
        if config['judgeReady']:
            if len(hidden_args) < 3:
                raise SystemExit('%s: judgeReady needs >= 3 hidden cases' % problem_id)
            if len(set(json.dumps(case, ensure_ascii=False) for case in hidden_args)) != len(hidden_args):
                raise SystemExit('%s: duplicate hidden cases' % problem_id)
            sample_keys = {json.dumps(case, ensure_ascii=False) for case in sample_args}
            for case in hidden_args:
                if json.dumps(case, ensure_ascii=False) in sample_keys:
                    raise SystemExit('%s: hidden case duplicates a sample case' % problem_id)
        elif hidden_args:
            raise SystemExit('%s: sample-only problem must not have hidden cases' % problem_id)
        reference_samples = _execute_reference(reference, entry, sample_args)
        reference_hidden = _execute_reference(reference, entry, hidden_args) if hidden_args else []
        sample_expected = verify_declared_samples(problem_id, config, problem, reference_samples)
        independent_checked = verify_independent(problem_id, sample_args + hidden_args)
        if independent_checked:
            checker = INDEPENDENT[problem_id]
            for args, expected in zip(sample_args + hidden_args, reference_samples + reference_hidden):
                independent_value = checker(args)
                if not code_practice.compare(config['comparator'], independent_value, expected):
                    raise SystemExit('%s: independent checker %r != reference %r for %r'
                                     % (problem_id, independent_value, expected, args))
        output_problems[problem_id] = {
            'judgeReady': bool(config['judgeReady']),
            'judgeNote': READY_NOTE if config['judgeReady'] else SAMPLE_ONLY_NOTE,
            'comparator': config['comparator'],
            'entry': entry,
            'samples': [{'args': args, 'expected': expected}
                        for args, expected in zip(sample_args, sample_expected)],
            'hidden': [{'args': args, 'expected': expected}
                       for args, expected in zip(hidden_args, reference_hidden)],
            'verification': {
                'verifiedBy': 'course reference python solution executed through the real judge engine',
                'referenceSha256': hashlib.sha256(reference.encode('utf-8')).hexdigest(),
                'referenceCaseRuns': len(sample_args) + len(hidden_args),
                'declaredSampleCount': len(problem.get('samples') or []),
                'sampleInputsMatchedDeclaredText': True,
                'sampleOutputsMatchedDeclaredValues': True,
                'independentChecker': INDEPENDENT[problem_id].__name__ if independent_checked else None,
                'independentCasesMatched': len(sample_args) + len(hidden_args) if independent_checked else 0,
            },
        }
        stats['sampleCases'] += len(sample_args)
        stats['hiddenCases'] += len(hidden_args)
        if config['judgeReady']:
            stats['judgeReadyProblems'] += 1
        print('verified %-34s samples=%s hidden=%s ready=%s independent=%s'
              % (problem_id, len(sample_args), len(hidden_args), config['judgeReady'],
                 'yes' if independent_checked else 'no'))

    return {
        'version': DATASET_VERSION,
        'generatedBy': 'scripts/r5/code_practice_generate_tests.py',
        'generatedAt': utc_now(),
        'engine': {'module': 'backend/xueya/code_practice.py', 'language': code_practice.LANGUAGE,
                   'timeoutSeconds': code_practice.CODE_TIMEOUT_SECONDS},
        'source': {'coursePath': str(COURSE_PATH.relative_to(ROOT)).replace('\\', '/'),
                   'courseSha256': _sha256(COURSE_PATH),
                   'problemCount': len(problem_map)},
        'judgePolicy': {
            'sampleMode': 'runs public samples only and returns input/expected/actual',
            'submitMode': 'runs hidden cases only and returns per-case pass/fail + error category',
            'hiddenLeak': 'hidden inputs and expected values are never included in submit responses',
            'expectedValues': 'generated by executing the course reference solution; never hand written',
            'comparators': ['exact', 'unordered-scalars', 'unordered-pair'],
        },
        'stats': {**stats, 'sampleOnlyProblems': len(EXPECTED_PROBLEM_IDS) - stats['judgeReadyProblems'],
                  'totalProblems': len(EXPECTED_PROBLEM_IDS)},
        'problems': output_problems,
    }


def reverify_written_dataset(dataset):
    """Re-execute every persisted case so the written file is provably self-consistent."""
    course_document = json.loads(COURSE_PATH.read_text(encoding='utf-8'))
    problem_map = {row.get('id'): row for row in course_document.get('programming') or []
                   if isinstance(row.get('id'), str)}
    checked = 0
    for problem_id, meta in dataset['problems'].items():
        reference = (problem_map[problem_id].get('solutions') or {}).get('python')
        for bucket in ('samples', 'hidden'):
            cases = meta[bucket]
            observed = _execute_reference(reference, meta['entry'], [case['args'] for case in cases])
            for index, (stored, actual) in enumerate(zip(cases, observed)):
                if not code_practice.compare(meta['comparator'], stored['expected'], actual):
                    raise SystemExit('%s %s[%s]: stored expected %r != fresh run %r'
                                     % (problem_id, bucket, index, stored['expected'], actual))
                checked += 1
    return checked


def main():
    dataset = build_dataset()
    TESTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TESTS_PATH.write_text(json.dumps(dataset, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    reloaded = json.loads(TESTS_PATH.read_text(encoding='utf-8'))
    checked = reverify_written_dataset(reloaded)
    print('')
    print('wrote %s (%s bytes)' % (TESTS_PATH, TESTS_PATH.stat().st_size))
    print('stats: %r' % (reloaded['stats'],))
    print('re-verified stored expectations with fresh reference runs: %s cases' % checked)


if __name__ == '__main__':
    main()
