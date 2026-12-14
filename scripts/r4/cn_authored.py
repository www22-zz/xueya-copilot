"""Author the deterministic-calculation questions for R4 computer-network content.

These four questions are written by hand (not model-generated) so that the numeric
answers are exact and can be verified by the trusted parameterised solvers in
backend/xueya/exam_verifiers.py (subnet / rtt_ms). The v2 audit treats a passing
verification block as program-verified independent evidence.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.r4.cn_common import WORK, write_json

QUESTIONS = [
    {
        'id': 'cn-c01-n03-q1',
        'type': 'fill',
        'nodeIds': ['cn-c01-n03'],
        'prompt': ('某主机通过一条带宽为 1 Mbps 的链路向服务器发送一个 1000 字节的数据帧，采用停止-等待协议：'
                   '发送方发出数据帧后等待接收方返回 40 字节的确认帧。单程传播时延为 10 ms，忽略处理时延与排队时延，'
                   '确认帧的发送时延也计入。则从发送方开始发送数据帧到收到确认帧的往返时间 RTT 为 ____ ms（保留两位小数）。'),
        'options': None,
        'answer': ['28.32', '28.32ms', '28.32 ms'],
        'parts': None,
        'explanation': ('发送时延 = 数据帧长度 / 带宽 = 1000×8 bit / 1 Mbps = 8 ms；确认帧发送时延 = 40×8 bit / 1 Mbps = 0.32 ms；'
                        '往返传播时延 = 2×10 ms = 20 ms。RTT = 数据发送时延 + 单程传播时延 + 确认发送时延 + 单程传播时延 '
                        '= 8 + 10 + 0.32 + 10 = 28.32 ms。'),
        'difficulty': '中等',
        'verification': {'version': 1, 'checks': [{
            'part': '', 'solver': 'rtt_ms',
            'params': {'data_bytes': 1000, 'ack_bytes': 40, 'bandwidth_bps': 1000000,
                       'propagation_ms': 10, 'links': 1, 'routers': 0, 'router_ms': 0},
            'expect': {'rttMs': 28.32}}]},
    },
    {
        'id': 'cn-c06-n03-q1',
        'type': 'fill',
        'nodeIds': ['cn-c06-n03'],
        'prompt': '某主机的 IP 地址为 192.168.10.130，子网掩码为 255.255.255.192。该主机所在子网的网络地址是 ____。',
        'options': None,
        'answer': ['192.168.10.128'],
        'parts': None,
        'explanation': ('子网掩码 255.255.255.192 的二进制末字节为 11000000，对应前缀长度 /26。'
                        '把 IP 地址 192.168.10.130 的末字节 130（10000010）与掩码末字节 192（11000000）按位与，'
                        '得到 10000000 = 128，因此网络地址为 192.168.10.128，广播地址为 192.168.10.191。'),
        'difficulty': '基础',
        'verification': {'version': 1, 'checks': [{
            'part': '', 'solver': 'subnet', 'params': {'ip': '192.168.10.130', 'prefix': 26},
            'expect': {'network': '192.168.10.128', 'mask': '255.255.255.192', 'prefix': 26}}]},
    },
    {
        'id': 'cn-c06-n04-q2',
        'type': 'short',
        'nodeIds': ['cn-c06-n04'],
        'prompt': ('某公司分配到地址块 192.168.4.0/22，现将其等分为 4 个子网，每个子网供一个部门使用。请回答：\n'
                   '（1）每个子网的子网掩码（点分十进制）；\n'
                   '（2）按网络地址升序排列，第 2 个子网的网络地址与广播地址；\n'
                   '（3）每个子网可分配给主机使用的地址数量。'),
        'options': None,
        'answer': None,
        'parts': [
            {'id': 'p1', 'label': '写出每个子网的子网掩码（点分十进制）', 'points': 2,
             'reference': '192.168.4.0/22 有 22 位网络前缀，等分为 4 个子网需再借 2 位，子网前缀为 /24，掩码为 255.255.255.0。'},
            {'id': 'p2', 'label': '写出第 2 个子网的网络地址与广播地址', 'points': 4,
             'reference': '4 个子网依次为 192.168.4.0/24、192.168.5.0/24、192.168.6.0/24、192.168.7.0/24；'
                          '第 2 个子网网络地址为 192.168.5.0，广播地址为 192.168.5.255。'},
            {'id': 'p3', 'label': '写出每个子网可分配的主机地址数量', 'points': 4,
             'reference': '每个子网主机位为 8 位，地址总数 2^8 = 256，扣除网络地址与广播地址，可用主机地址数为 256 - 2 = 254。'},
        ],
        'explanation': ('/22 用掉 22 位网络位，划分为 4 个等长子网需 2 位子网号，新前缀 22+2 = 24，掩码 255.255.255.0。'
                        '子网网络地址以 256 的倍数递增：192.168.4.0、192.168.5.0、192.168.6.0、192.168.7.0，'
                        '每个子网广播地址为下一个网络地址减 1，故第 2 个子网广播地址是 192.168.5.255。'
                        '每个子网主机位 8 位，可用地址 254 个。'),
        'difficulty': '中等',
        'verification': {'version': 1, 'checks': [
            {'part': 'p1', 'solver': 'subnet', 'params': {'ip': '192.168.5.1', 'prefix': 24},
             'expect': {'mask': '255.255.255.0', 'prefix': 24}},
            {'part': 'p2', 'solver': 'subnet', 'params': {'ip': '192.168.5.1', 'prefix': 24},
             'expect': {'network': '192.168.5.0', 'broadcast': '192.168.5.255'}},
            {'part': 'p3', 'solver': 'subnet', 'params': {'ip': '192.168.5.1', 'prefix': 24},
             'expect': {'hosts': 254}},
        ]},
    },
    {
        'id': 'cn-c08-n05-q2',
        'type': 'short',
        'nodeIds': ['cn-c08-n05'],
        'prompt': ('某 TCP 连接初始拥塞窗口 cwnd = 1 MSS，初始慢启动门限 ssthresh = 16 MSS，接收方窗口足够大，'
                   '发送方始终有数据可发；慢启动阶段 cwnd 每收到一个新确认加 1 MSS。请回答：\n'
                   '（1）第 1、2、3、4 个 RTT 结束时 cwnd 各为多少 MSS？\n'
                   '（2）慢启动阶段在第几个 RTT 结束时结束？转入拥塞避免时 cwnd 为多少 MSS？\n'
                   '（3）若第 6 个 RTT 结束时 cwnd = 18 MSS，随后发送方连续收到 3 个重复 ACK 触发快重传/快恢复，'
                   '则新的 ssthresh 与刚进入快恢复时（收到新确认之前）的 cwnd 各为多少 MSS？'),
        'options': None,
        'answer': None,
        'parts': [
            {'id': 'p1', 'label': '写出第 1~4 个 RTT 结束时的 cwnd（单位 MSS）', 'points': 3,
             'reference': '慢启动阶段 cwnd 每 RTT 翻倍：第 1、2、3、4 个 RTT 结束时 cwnd 依次为 2、4、8、16 MSS。'},
            {'id': 'p2', 'label': '说明慢启动何时结束及转入拥塞避免时的 cwnd', 'points': 3,
             'reference': '当 cwnd 增长到慢启动门限 ssthresh = 16 MSS 时退出慢启动；即第 4 个 RTT 结束时 cwnd 达到 16 MSS，'
                          '从下一个 RTT 起进入拥塞避免，此时 cwnd = 16 MSS。'},
            {'id': 'p3', 'label': '计算新的 ssthresh 与刚进入快恢复时的 cwnd', 'points': 4,
             'reference': '收到 3 个重复 ACK 触发快重传时，ssthresh = cwnd/2 = 18/2 = 9 MSS；'
                          '按快恢复算法，刚进入快恢复时把 cwnd 置为 ssthresh+3 = 9+3 = 12 MSS，'
                          '此后每收到一个重复 ACK cwnd 再加 1。'},
        ],
        'explanation': ('慢启动阶段 cwnd 按 RTT 指数增长：1→2→4→8→16 MSS；到达 ssthresh=16 MSS 后不再翻倍，'
                        '转入拥塞避免并线性增长。第 6 个 RTT 结束时 cwnd=18 MSS，此时收到 3 个重复 ACK 说明有报文段丢失但后续报文仍能到达，'
                        '执行快重传：ssthresh 减半为 9 MSS，刚进入快恢复时 cwnd = ssthresh+3 = 12 MSS，'
                        '再按重复 ACK 数量逐步增长，收到新确认后回到 ssthresh=9 MSS 并进入拥塞避免。'),
        'difficulty': '较难',
    },
]


def main():
    questions = []
    for index, item in enumerate(QUESTIONS, start=1):
        question = dict(item)
        question.setdefault('review', {'status': 'candidate_v2', 'method': 'r4-authored-awaiting-audit'})
        question.setdefault('sourceType', 'ai_original')
        question.setdefault('licenseStatus', 'original')
        questions.append(question)
    write_json(WORK / 'authored-questions.json', {'questions': questions})
    print('authored questions:', len(questions))
    for question in questions:
        print(question['type'], question['nodeIds'], question['prompt'][:40])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
