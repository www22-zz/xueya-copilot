"""Deterministic solvers for computational 408 comprehensive questions.

A question may carry a "verification" block:

    {"version": 1, "checks": [
        {"part": "p2", "solver": "fifo_page",
         "params": {"sequence": [1, 2, 1, 3], "frames": 3},
         "expect": {"misses": 3, "finalState": [3, 2, 1]}}
    ]}

The v2 audit gate runs these checks before any model review and rejects a
question whose authored expectation disagrees with the computed value. Only
questions whose parameters are stated explicitly in the prompt may use this
check; free-text answers must not pretend to be program-verified.
"""
from __future__ import annotations

import ipaddress
import math

ROUND = 6


def _round(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return round(value, ROUND)
    return value


def _normal(value):
    if isinstance(value, dict):
        return {str(key): _normal(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normal(item) for item in value]
    return _round(value)


# ---------------------------------------------------------------- data structures
def linear_probe_hash(keys, m):
    """Linear probing hash table: final table, success probes and failure ASL."""
    table = [None] * m
    success = {}
    for key in keys:
        index = key % m
        probes = 1
        while table[index] is not None:
            index = (index + 1) % m
            probes += 1
        table[index] = key
        success[key] = probes
    failure = []
    for start in range(m):
        index, probes = start, 1
        while table[index] is not None:
            index = (index + 1) % m
            probes += 1
        failure.append(probes)
    return {'table': table, 'alpha': len(keys) / m,
            'successComparisons': success,
            'aslSuccess': sum(success.values()) / len(keys),
            'failComparisons': failure,
            'aslFailure': sum(failure) / m}


def tree_from_level(level):
    """Rebuild a binary tree from a level-order list with None placeholders.

    A None occupies one level-order slot and its children are not listed.
    Returns the preorder traversal, the value sum and whether it is complete.
    """
    if not level or level[0] is None:
        return {'preorder': [], 'sum': 0, 'complete': True, 'count': 0}
    root = {'value': level[0], 'left': None, 'right': None}
    queue = [root]
    index = 1
    while queue and index < len(level):
        node = queue.pop(0)
        for side in ('left', 'right'):
            if index >= len(level):
                break
            token = level[index]
            index += 1
            if token is None:
                continue
            child = {'value': token, 'left': None, 'right': None}
            node[side] = child
            queue.append(child)
    preorder = []

    def visit(node):
        if node is None:
            return
        preorder.append(node['value'])
        visit(node['left'])
        visit(node['right'])

    visit(root)
    heap = []

    def walk(node, position):
        if node is None:
            return
        heap.append(position)
        walk(node['left'], position * 2 + 1)
        walk(node['right'], position * 2 + 2)

    walk(root, 0)
    count = len(heap)
    complete = count == 0 or max(heap) == count - 1
    return {'preorder': preorder, 'sum': sum(preorder), 'count': count, 'complete': complete}


# ---------------------------------------------------------------- operating system
def fifo_page(sequence, frames):
    memory, order, misses, states = [], [], 0, []
    for page in sequence:
        if page not in memory:
            misses += 1
            if len(memory) < frames:
                memory.append(page)
            else:
                victim = order.pop(0)
                memory[memory.index(victim)] = page
            order.append(page)
        states.append(list(memory))
    return {'misses': misses, 'states': states, 'finalState': list(memory)}


def address_split(sequence, page_size):
    return {'pages': [value // page_size for value in sequence],
            'offsets': [value % page_size for value in sequence],
            'offsetHex': ['0x%X' % (value % page_size) for value in sequence]}


def banker_safety(available, maximum, allocation):
    """Banker's safety check scanning processes in the given order."""
    need = [[maximum[i][j] - allocation[i][j] for j in range(len(available))]
            for i in range(len(maximum))]
    work = list(available)
    finish = [False] * len(maximum)
    sequence = []
    progressed = True
    while progressed:
        progressed = False
        for index in range(len(maximum)):
            if finish[index]:
                continue
            if all(need[index][j] <= work[j] for j in range(len(work))):
                work = [work[j] + allocation[index][j] for j in range(len(work))]
                finish[index] = True
                sequence.append(index)
                progressed = True
    safe = all(finish)
    return {'need': need, 'safe': safe, 'sequence': sequence if safe else [],
            'work': work, 'finish': finish}


def banker_request(available, maximum, allocation, process, request):
    need = [maximum[process][j] - allocation[process][j] for j in range(len(available))]
    if any(request[j] > need[j] for j in range(len(available))):
        return {'granted': False, 'reason': 'exceeds-need'}
    if any(request[j] > available[j] for j in range(len(available))):
        return {'granted': False, 'reason': 'exceeds-available'}
    trial_available = [available[j] - request[j] for j in range(len(available))]
    trial_allocation = [list(row) for row in allocation]
    trial_allocation[process] = [trial_allocation[process][j] + request[j] for j in range(len(available))]
    trial = banker_safety(trial_available, maximum, trial_allocation)
    return {'granted': trial['safe'], 'reason': 'safe' if trial['safe'] else 'unsafe',
            'trialAvailable': trial_available, 'trialSafe': trial['safe'],
            'trialSequence': trial['sequence']}


# ---------------------------------------------------------------- computer organization
def direct_cache(main_bits, cache_bytes, block_bytes):
    if cache_bytes % block_bytes:
        raise ValueError('cache size must be a multiple of block size')
    lines = cache_bytes // block_bytes
    block_bits = int(math.log2(block_bytes))
    line_bits = int(math.log2(lines))
    tag_bits = main_bits - block_bits - line_bits
    tag_array_bits = lines * (tag_bits + 2)
    return {'lines': lines, 'blockOffsetBits': block_bits, 'lineBits': line_bits,
            'tagBits': tag_bits, 'tagArrayBits': tag_array_bits,
            'tagArrayBytes': tag_array_bits // 8}


def bus_block_time(misses, dirty_misses, data_cycles=16, overhead_cycles=1, clock_mhz=100):
    cycles = (misses + dirty_misses) * (data_cycles + overhead_cycles)
    ns = cycles * 1000.0 / clock_mhz
    return {'cycles': cycles, 'ns': ns, 'ms': ns / 1e6,
            'fillCycles': misses * (data_cycles + overhead_cycles)}


def amat_ns(hit_ns, miss_rate, memory_ns, fill_cycles=17, clock_mhz=100, dirty_ratio=0.25):
    fill_ns = fill_cycles * 1000.0 / clock_mhz
    average_miss = memory_ns + fill_ns + dirty_ratio * fill_ns
    return {'fillNs': fill_ns, 'averageMissPenaltyNs': average_miss,
            'amatNs': hit_ns + miss_rate * average_miss}


def encode_instruction(opcode, rs, rt, rd=0, imm=0):
    value = ((opcode & 0x3F) << 26) | ((rs & 0x1F) << 21) | ((rt & 0x1F) << 16) \
        | ((rd & 0x1F) << 11) | (imm & 0x7FF)
    return {'value': value, 'hex': '0x%08X' % value}


def pipeline_cycles(instruction_count, stalls=0, depth=5):
    return {'cycles': depth + (instruction_count - 1) + stalls}


def performance(instruction_count, clock_hz, cpi_before, cpi_after):
    before = instruction_count * cpi_before / clock_hz
    after = instruction_count * cpi_after / clock_hz
    return {'beforeCycles': instruction_count * cpi_before,
            'beforeSeconds': before, 'afterSeconds': after,
            'speedup': before / after}


# ---------------------------------------------------------------- computer network
def subnet(ip, prefix):
    interface = ipaddress.ip_interface(f'{ip}/{prefix}')
    network = interface.network
    return {'network': str(network.network_address),
            'broadcast': str(network.broadcast_address),
            'first': str(network.network_address + 1),
            'last': str(network.broadcast_address - 1),
            'hosts': network.num_addresses - 2 if network.num_addresses > 2 else network.num_addresses,
            'mask': str(network.netmask), 'prefix': network.prefixlen}


def rtt_ms(data_bytes, ack_bytes, bandwidth_bps, propagation_ms=1.0, links=3,
           routers=2, router_ms=1.0):
    data_send = data_bytes * 8 * 1000.0 / bandwidth_bps
    ack_send = ack_bytes * 8 * 1000.0 / bandwidth_bps
    oneway = links * propagation_ms + routers * router_ms
    data_arrival = data_send + oneway
    ack_arrival = ack_send + oneway
    return {'dataSendMs': data_send, 'ackSendMs': ack_send,
            'dataArrivalMs': data_arrival, 'ackArrivalMs': ack_arrival,
            'rttMs': data_arrival + ack_arrival}


def tcp_slow_start(initial_cwnd=1, ssthresh=8, max_segment=5):
    cwnd, next_segment, inflight = initial_cwnd, 1, []
    cwnd_by_segment, inflight_by_segment, after_by_segment = {}, {}, {}
    guard = 0
    while next_segment <= max_segment and guard < 1000:
        guard += 1
        if len(inflight) < cwnd:
            cwnd_by_segment[next_segment] = cwnd
            inflight_by_segment[next_segment] = len(inflight)
            inflight.append(next_segment)
            after_by_segment[next_segment] = len(inflight)
            next_segment += 1
        else:
            inflight.pop(0)
            if cwnd < ssthresh:
                cwnd += 1
    return {'cwndBySegment': cwnd_by_segment,
            'inflightBySegment': inflight_by_segment,
            'inflightAfterSegment': after_by_segment,
            'cwndAtFinalSegment': cwnd_by_segment.get(max_segment),
            'inflightAfterFinalSegment': after_by_segment.get(max_segment)}


SOLVERS = {
    'linear_probe_hash': linear_probe_hash,
    'tree_from_level': tree_from_level,
    'fifo_page': fifo_page,
    'address_split': address_split,
    'banker_safety': banker_safety,
    'banker_request': banker_request,
    'direct_cache': direct_cache,
    'bus_block_time': bus_block_time,
    'amat_ns': amat_ns,
    'encode_instruction': encode_instruction,
    'pipeline_cycles': pipeline_cycles,
    'performance': performance,
    'subnet': subnet,
    'rtt_ms': rtt_ms,
    'tcp_slow_start': tcp_slow_start,
}


def verify_question(question):
    """Run every parameterised check attached to a question."""
    spec = question.get('verification') or {}
    checks = spec.get('checks') or []
    if not checks:
        return {'status': 'not_applicable', 'reason': '没有参数化验证定义', 'checks': []}
    results, passed = [], True
    for check in checks:
        part = check.get('part')
        solver_name = check.get('solver')
        solver = SOLVERS.get(solver_name)
        if solver is None:
            results.append({'part': part, 'solver': solver_name, 'ok': False,
                            'error': 'unknown-solver'})
            passed = False
            continue
        try:
            computed = solver(**(check.get('params') or {}))
        except Exception as error:  # a malformed specification must not approve the question
            results.append({'part': part, 'solver': solver_name, 'ok': False,
                            'error': type(error).__name__ + ':' + str(error)})
            passed = False
            continue
        expected = _normal(check.get('expect') or {})
        actual = _normal(computed)
        mismatches = {key: {'expected': expected[key], 'computed': actual.get(key)}
                      for key in expected if actual.get(key) != expected[key]}
        ok = not mismatches
        results.append({'part': part, 'solver': solver_name, 'ok': ok,
                        'computed': computed, 'mismatches': mismatches})
        passed = passed and ok
    detail = '; '.join(
        '%s/%s:%s' % (item.get('part'), item.get('solver'),
                      ','.join(sorted(item.get('mismatches') or {})) or item.get('error') or 'ok')
        for item in results)
    return {'status': 'pass' if passed else 'fail', 'reason': '' if passed else detail,
            'checks': results}
