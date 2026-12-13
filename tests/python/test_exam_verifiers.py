"""Deterministic parameterised solvers used by the v2 comprehensive audit gate."""
import pytest

from backend.xueya import exam_verifiers
from backend.xueya.question_audit import deterministic_check


def test_linear_probe_hash_matches_hand_computation():
    result = exam_verifiers.linear_probe_hash([25, 14, 36, 8, 17, 29, 42, 53], 11)
    assert result['table'] == [None, None, None, 25, 14, 36, 17, 29, 8, 42, 53]
    assert result['successComparisons'] == {25: 1, 14: 2, 36: 3, 8: 1, 17: 1, 29: 1, 42: 1, 53: 2}
    assert result['aslSuccess'] == 1.5
    assert result['aslFailure'] == pytest.approx(47 / 11)
    assert result['alpha'] == pytest.approx(8 / 11)


def test_fifo_page_replacements():
    sequence = [1, 2, 1, 3, 2, 4, 1, 3, 5, 2]
    three = exam_verifiers.fifo_page(sequence, 3)
    four = exam_verifiers.fifo_page(sequence, 4)
    assert three['misses'] == 7
    assert three['finalState'] == [2, 1, 5]
    assert four['misses'] == 5
    assert four['finalState'] == [5, 2, 3, 4]


def test_address_split():
    result = exam_verifiers.address_split([0x1A3C, 0x2B40, 0x5E70], 4096)
    assert result['pages'] == [1, 2, 5]
    assert result['offsets'] == [0xA3C, 0xB40, 0xE70]


def test_tree_from_level_order_and_completeness():
    level = [12, 7, 25, 3, 9, None, 31, 1, None, 8, 15, None, 40]
    result = exam_verifiers.tree_from_level(level)
    assert result['preorder'] == [12, 7, 3, 1, 9, 8, 15, 25, 31, 40]
    assert result['sum'] == 151
    assert result['complete'] is False
    complete = exam_verifiers.tree_from_level([1, 2, 3, 4, 5, 6])
    assert complete['complete'] is True


def test_banker_safety_and_requests():
    available = [2, 1, 2, 0]
    maximum = [[4, 2, 1, 2], [3, 3, 2, 2], [2, 4, 1, 3], [5, 2, 2, 1], [1, 1, 3, 2]]
    allocation = [[1, 1, 0, 1], [2, 1, 1, 1], [1, 2, 1, 0], [2, 1, 1, 0], [1, 0, 2, 1]]
    safety = exam_verifiers.banker_safety(available, maximum, allocation)
    assert safety['need'][4] == [0, 1, 1, 1]
    assert safety['safe'] is False
    assert safety['sequence'] == []
    p2 = exam_verifiers.banker_request(available, maximum, allocation, 2, [1, 1, 0, 1])
    assert p2 == {'granted': False, 'reason': 'exceeds-available'}
    p4 = exam_verifiers.banker_request(available, maximum, allocation, 4, [0, 1, 1, 0])
    assert p4['granted'] is False and p4['reason'] == 'unsafe'


def test_direct_cache_and_bus_timing():
    cache = exam_verifiers.direct_cache(32, 32 * 1024, 64)
    assert cache == {'lines': 512, 'blockOffsetBits': 6, 'lineBits': 9, 'tagBits': 17,
                     'tagArrayBits': 9728, 'tagArrayBytes': 1216}
    bus = exam_verifiers.bus_block_time(misses=2000, dirty_misses=500)
    assert bus['cycles'] == 42500
    assert bus['ns'] == 425000
    assert bus['ms'] == pytest.approx(0.425)
    amat = exam_verifiers.amat_ns(hit_ns=10, miss_rate=0.02, memory_ns=80)
    assert amat['fillNs'] == 170
    assert amat['averageMissPenaltyNs'] == pytest.approx(292.5)
    assert amat['amatNs'] == pytest.approx(15.85)


def test_instruction_encoding_pipeline_and_performance():
    assert exam_verifiers.encode_instruction(0, 6, 7, 5)['hex'] == '0x00C72800'
    assert exam_verifiers.encode_instruction(0b100011, 5, 8, 0, 100)['hex'] == '0x8CA80064'
    assert exam_verifiers.encode_instruction(0b000100, 1, 2, 0, 4)['hex'] == '0x10220004'
    assert exam_verifiers.pipeline_cycles(6, stalls=1)['cycles'] == 11
    perf = exam_verifiers.performance(10 ** 9, 2 * 10 ** 9, 1.6, 1.5)
    assert perf['beforeSeconds'] == pytest.approx(0.8)
    assert perf['afterSeconds'] == pytest.approx(0.75)
    assert perf['speedup'] == pytest.approx(0.8 / 0.75)


def test_subnet_rtt_and_tcp_slow_start():
    net = exam_verifiers.subnet('192.168.10.13', 26)
    assert net['network'] == '192.168.10.0'
    assert net['broadcast'] == '192.168.10.63'
    assert net['first'] == '192.168.10.1'
    assert net['last'] == '192.168.10.62'
    assert net['hosts'] == 62
    other = exam_verifiers.subnet('192.168.10.75', 26)
    assert other['network'] == '192.168.10.64' and other['mask'] == '255.255.255.192'
    rtt = exam_verifiers.rtt_ms(1500, 40, 100 * 10 ** 6)
    assert rtt['dataSendMs'] == pytest.approx(0.12)
    assert rtt['rttMs'] == pytest.approx(10.1232)
    tcp = exam_verifiers.tcp_slow_start(max_segment=5)
    assert tcp['cwndAtFinalSegment'] == 3
    assert tcp['inflightAfterFinalSegment'] == 3


def test_verify_question_pass_fail_and_missing_check():
    question = {
        'verification': {'version': 1, 'checks': [
            {'part': 'p2', 'solver': 'fifo_page',
             'params': {'sequence': [1, 2, 1, 3], 'frames': 3},
             'expect': {'misses': 3}}]}}
    assert exam_verifiers.verify_question(question)['status'] == 'pass'
    wrong = {
        'verification': {'version': 1, 'checks': [
            {'part': 'p2', 'solver': 'fifo_page',
             'params': {'sequence': [1, 2, 1, 3], 'frames': 3},
             'expect': {'misses': 4}}]}}
    result = exam_verifiers.verify_question(wrong)
    assert result['status'] == 'fail' and 'p2' in result['reason']
    broken = {'verification': {'checks': [{'part': 'p1', 'solver': 'no_such_solver'}]}}
    assert exam_verifiers.verify_question(broken)['status'] == 'fail'
    assert exam_verifiers.verify_question({})['status'] == 'not_applicable'


def test_deterministic_check_uses_verification_block():
    question = {
        'type': 'short', 'id': 'verify-1', 'subject': '操作系统',
        'verification': {'version': 1, 'checks': [
            {'part': 'p1', 'solver': 'fifo_page',
             'params': {'sequence': [1, 2, 1, 3, 2, 4], 'frames': 3},
             'expect': {'misses': 4}}]}}
    result = deterministic_check(question)
    assert result['checker'] == 'deterministic_verification'
    assert result['status'] == 'pass'
    result['status'] = 'fail'  # sanity only
