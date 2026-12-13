
"""Build R1 repaired 408 candidates (batch definitions -> r1-repairs-408.json).

Each entry overrides fields of the original bank question. Untouched fields are
inherited from backend/xueya/data/redesign/exam408-generated.json. questionVersion
is current DB version + 1 so scripts/apply_question_audit.py can append a new
immutable version to the isolated DB copy.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.xueya.question_audit import deterministic_check, structural_check  # noqa: E402

BANK = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'exam408-generated.json'
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r1-repairs-408.json'
EVIDENCE = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r1-repair'
DB = ROOT / '.tmp' / 'r1-repair' / 'db' / 'workspace.sqlite'
FIELDS = ('id', 'type', 'prompt', 'options', 'parts', 'answer', 'explanation', 'difficulty',
          'subject', 'topic', 'scene', 'sourceType', 'licenseStatus', 'visibility',
          'questionVersion', 'version', 'verification')

REPAIRS = {}


def repair(question_id, *, summary, reasons, **changes):
    REPAIRS[question_id] = {'summary': summary, 'reasons': reasons, 'changes': changes}


# --------------------------------------------------------------------------- batch 1: OS/CN pilot
repair(
    'ai408-os-s020',
    summary='保留时间片轮转考点，修正 P3 完成时间答案 16ms，重写时间线解析',
    reasons=['答案错误：正确时间线 P3 于 13–16ms 执行完剩余 3ms，完成时间 16ms', '解析与答案矛盾：原文写 P3 在 18–18ms 完成，与 13–16ms 已运行满 6ms 冲突'],
    prompt='某系统采用时间片轮转调度，就绪队列初始顺序为 P1、P2、P3，三个进程的到达时间均为 0，所需 CPU 时间分别为 8ms、4ms、6ms，时间片为 3ms，进程切换开销忽略不计。时间片用完或进程运行完毕时立即调度，完成的进程不再入队。则进程 P3 的完成时间为（ ）。',
    answer=1,
    explanation='按时间片轮转依次执行：0–3ms 运行 P1（剩 5ms），3–6ms 运行 P2（剩 1ms），6–9ms 运行 P3（剩 3ms）；随后 9–12ms 运行 P1（剩 2ms），12–13ms 运行 P2（剩余 1ms 一次用完，P2 于 13ms 完成），13–16ms 运行 P3（剩余 3ms 一次用完，P3 于 16ms 完成），最后 P1 于 18ms 完成。故 P3 的完成时间为 16ms，选 B。',
)

repair(
    'ai408b-os-s0319',
    summary='保留页表地址转换考点，修正物理地址答案 0x8A3F',
    reasons=['答案错误：0x1A3F 的页号为 1、页内偏移 0xA3F，页号 1→块号 8，物理地址应为 0x8A3F；原 answer 指向 0x5A3F 对应块号 5（页号 0）'],
    prompt='某系统采用请求分页管理，页面大小为 4 KB，某进程页表的部分项为：页号 0→块号 5，页号 1→块号 8，页号 2→缺页（未调入内存）。若进程访问逻辑地址 0x1A3F（十六进制），则该地址对应的物理地址为（ ）。',
    answer=1,
    explanation='页面大小为 4KB=2^12，故页内偏移取逻辑地址的低 12 位。0x1A3F 的页号为 0x1A3F >> 12 = 1，页内偏移为 0x1A3F & 0xFFF = 0xA3F。查页表：页号 1 对应物理块号 8，因此物理地址 = 8 × 0x1000 + 0xA3F = 0x8000 + 0xA3F = 0x8A3F。页号 2 才会缺页，本地址页号为 1，不会缺页，故选 B。',
)

repair(
    'ai408-cn-s015',
    summary='保留 TCP 快重传/快恢复考点，修正快恢复结束后的 cwnd=8、ssthresh=8',
    reasons=['答案错误：RFC 5681 快恢复结束后 cwnd=ssthresh=8 MSS，原 answer 指向 cwnd=9 MSS', '解析自相矛盾：正文推导出 cwnd=8 却仍选 cwnd=9 的选项'],
    prompt='TCP 发送方拥塞窗口 cwnd=16 MSS，慢启动门限 ssthresh=8 MSS，连接处于拥塞避免阶段。若连续收到 3 个重复 ACK 并触发快重传与快恢复（采用 RFC 5681 标准算法），则快恢复结束后（即收到第一个新 ACK 后）cwnd 和 ssthresh 分别为（ ）。',
    answer=0,
    explanation='连续收到 3 个重复 ACK 时：ssthresh = cwnd/2 = 16/2 = 8 MSS，cwnd = ssthresh + 3 = 11 MSS（这是快恢复过程中的值）；快恢复期间每再收到一个重复 ACK，cwnd 加 1。收到第一个新 ACK 后，cwnd 被置为 ssthresh = 8 MSS，并进入拥塞避免阶段。因此快恢复结束后 cwnd = 8 MSS、ssthresh = 8 MSS，选 A。',
)

repair(
    'ai408b-cn-s0324',
    summary='保留 CRC 模 2 除法考点，修正余数为 100 并同步选项',
    reasons=['答案错误：101001000 作模 2 除法除以 1011 的余数为 100，选项中原本没有 100', '解析结论与计算不符：原解析称余数 011 且声称可反向验证，实际不成立'],
    prompt='采用 CRC 校验，生成多项式 G(x)=x^3+x+1（即 1011），待发送数据为 101001。按标准 CRC 计算：在数据后补 3 个 0 得 101001000，再用 1011 作模 2 除法，则发送端应附加的冗余码（余数）为（ ）。',
    options=['100', '011', '110', '101'],
    answer=0,
    explanation='生成多项式为 4 位（最高次为 3），故在数据 101001 后补 3 个 0，得 101001000。用 1011 作模 2 除法（逐位异或）：101001000 除以 1011 的余数为 100。因此冗余码（FCS）为 100，发送帧为 101001100；接收端用 1011 去除 101001100，余数为 0，校验通过。故选 A。',
)


repair(
    'ai408-os-s004',
    summary='保留银行家算法安全序列考点，重构资源数据使安全序列唯一，并接入程序化验证',
    reasons=['多解：原数据 Available=(7,6,5,3) 过大，B、C、D 三个序列都成立，单选不唯一',
             '解析遗留未落实的修题提示（承认 C 也安全却未改数据）',
             '重审后独立求解仍误判多解，改为可程序验证的唯一链式资源数据'],
    prompt='某系统有 4 类资源，数量向量为 (2, 2, 2, 1)。当前 5 个进程的已分配矩阵 A 和最大需求矩阵 M（行对应 P0..P4）如下：\n'
           'A = [[0,0,0,1],[0,1,0,0],[0,1,1,0],[0,0,1,0],[1,0,0,0]]\n'
           'M = [[0,1,1,1],[1,1,0,0],[0,1,2,0],[0,1,1,0],[1,0,0,1]]\n'
           '初始 Work = Available，Need = M − A。采用银行家算法判断，下列选项中属于该时刻安全序列的是（ ）。',
    options=['不安全', 'P1,P3,P0,P2,P4', 'P0,P1,P2,P3,P4', 'P1,P2,P3,P0,P4'],
    answer=1,
    explanation='已分配总和 = (0+0+0+0+1, 0+1+1+0+0, 0+0+1+1+0, 1+0+0+0+0) = (1,2,2,1)，'
                '故 Available = (2,2,2,1) − (1,2,2,1) = (1,0,0,0)。'
                '由 Need = M − A 得 P0=(0,1,1,0)、P1=(1,0,0,0)、P2=(0,0,1,0)、P3=(0,1,0,0)、P4=(0,0,0,1)。'
                '初始 Work=(1,0,0,0)：P0 的 Need(0,1,1,0) 第 2 分量 1 > Work 的 0，不能先完成（选项 C 不成立）；'
                'P1 的 Need(1,0,0,0) 可满足，完成后 Work=(1,1,0,0)；此时 P2 的 Need(0,0,1,0) 第 3 分量 1 > 0，'
                '仍不能完成（选项 D 不成立）；P3 的 Need(0,1,0,0) 可满足，完成后 Work=(1,1,1,0)；'
                '接着 P0 可满足，Work=(1,1,1,1)；P2 可满足，Work=(1,2,2,1)；P4 可满足，Work=(2,2,2,1)，等于资源总量，'
                '全部进程完成。故安全序列为 P1,P3,P0,P2,P4，选 B。',
    verification={'version': 1, 'checks': [
        {'part': 'main', 'solver': 'banker_safety',
         'params': {'available': [1, 0, 0, 0],
                    'maximum': [[0, 1, 1, 1], [1, 1, 0, 0], [0, 1, 2, 0], [0, 1, 1, 0], [1, 0, 0, 1]],
                    'allocation': [[0, 0, 0, 1], [0, 1, 0, 0], [0, 1, 1, 0], [0, 0, 1, 0], [1, 0, 0, 0]]},
         'expect': {'safe': True, 'sequence': [1, 3, 0, 2, 4]}}]},
)
repair(
    'ai408-os-s006',
    summary='保留混合索引文件最大长度考点，修正选项为 64MB+268KB',
    reasons=['选项错误：按 1KB 块、4B 指针计算最大长度为 64MB+268KB，原选项 D 误写为 268MB',
             '解析含未落实的修题提示（承认选项有误但未改选项）'],
    prompt='某 Unix 风格文件系统采用混合索引分配：inode 中有 12 个直接块指针、1 个一级间接块指针、1 个二级间接块指针（不计 inode 本身开销）。'
           '块大小 1KB（1024 字节），每个块指针 4 字节。该文件系统支持的单个文件最大长度约为（ ）。',
    options=['约 4MB+268KB', '约 16MB+268KB', '约 4GB+268KB', '约 64MB+268KB'],
    answer=3,
    explanation='块大小 1KB、指针 4B，故每个索引块可存 1024/4 = 256 个指针。'
                '直接块：12 × 1KB = 12KB；一级间接：256 × 1KB = 256KB；二级间接：256 × 256 × 1KB = 65536KB = 64MB。'
                '最大文件长度 = 12KB + 256KB + 64MB = 64MB + 268KB，选 D。',
)

repair(
    'ai408-os-s009',
    summary='保留段页式存储表项开销考点，修正选项为约 5.27KB',
    reasons=['选项错误：段表 24B + 页表 5376B = 5400B ≈ 5.27KB，原选项 24/28/32/36KB 全不匹配',
             '解析含未落实的修题提示（承认与选项不符但未改选项）'],
    prompt='某系统采用段页式管理，逻辑地址结构为：段号 10 位，段内页号 10 位，页内偏移 12 位，物理地址 36 位。'
           '每个段表项 8 字节，每个页表项 4 字节。若某进程有 3 个段，各段大小分别为 2^22、2^20、2^18 字节，'
           '页表按需分配（只为实际页数建项），只计算段表项与页表项本身占用的空间，不计页对齐等额外开销。'
           '则该进程的段表和所有页表共占用内存约（ ）。',
    options=['约 5.27KB', '约 12KB', '约 16KB', '约 24KB'],
    answer=0,
    explanation='页面大小 = 2^12 = 4KB。段表：3 项 × 8B = 24B。'
                '各段页数：段 1 = 2^22/2^12 = 2^10 = 1024 页，页表 1024×4B = 4096B = 4KB；'
                '段 2 = 2^20/2^12 = 256 页，页表 256×4B = 1024B；段 3 = 2^18/2^12 = 64 页，页表 64×4B = 256B。'
                '页表合计 = 4096+1024+256 = 5376B；再加段表 24B，共 5400B ≈ 5.27KB，选 A。',
)

repair(
    'ai408-os-s018',
    summary='保留时间片轮转切换开销占比考点，明确时间片全部用于执行，答案 10%',
    reasons=['歧义：未说明 20ms 时间片是否包含 2ms 切换开销，独立求解因表述含糊判为 ambiguous',
             '原解析未说明"每个时间片执行 20ms + 切换 2ms"的假设'],
    prompt='在采用时间片轮转调度的系统中，时间片大小为 20 ms，每个进程在自己的时间片内连续执行 20 ms 后发生一次进程切换；'
           '每次进程切换（保存/恢复现场）开销为 2 ms。系统中任何时刻都有 5 个就绪进程等待运行，忽略其他开销。'
           '则 CPU 用于进程切换的时间占总运行时间的比例约为（ ）。',
    options=['5%', '10%', '20%', '25%'],
    answer=1,
    explanation='一轮中 5 个进程各执行一个时间片，执行时间共 5×20ms = 100ms；每个时间片结束时切换一次，共 5 次切换，'
                '开销 5×2ms = 10ms。总时间 = 100+10 = 110ms，切换开销占比 = 10/110 ≈ 9.1% ≈ 10%，选 B。',
)

repair(
    'ai408-os-s022',
    summary='保留银行家算法安全序列判断考点，修正答案为 P0,P1,P2 并重写推导',
    reasons=['答案错误：初始 Work=(2,1,0,3) 只有 P0 的 Need(1,1,0,1) 可满足，正确安全序列为 P0,P1,P2',
             '解析错误计算 Work 更新，误判 P2 可先执行'],
    prompt='某系统有 4 类资源，可用向量 Available=(2,1,0,3)。当前 3 个进程的分配矩阵 Allocation 和需求矩阵 Need 如下：'
           'P0: Alloc(1,0,1,1), Need(1,1,0,1)；P1: Alloc(0,1,1,0), Need(2,1,1,1)；P2: Alloc(1,1,0,2), Need(1,0,1,2)。'
           '采用银行家算法（Work 初值取 Available；若某进程的 Need 各分量均不超过当前 Work，则可假定它完成并释放其 Allocation）。'
           '下列安全序列存在的是（ ）。',
    options=['P1,P0,P2', 'P0,P1,P2', 'P2,P0,P1', '不存在安全序列'],
    answer=1,
    explanation='初始 Work=(2,1,0,3)。P1 的 Need(2,1,1,1) 中第 3 类资源需 1 > Work 的 0，不能执行；'
                'P2 的 Need(1,0,1,2) 中第 3 类资源需 1 > Work 的 0，也不能执行；'
                '只有 P0 的 Need(1,1,0,1) 各分量都 ≤ Work，P0 完成并释放 Allocation(1,0,1,1)，Work 变为 (3,1,1,4)。'
                '接着 P1 的 Need(2,1,1,1) ≤ (3,1,1,4)，完成后 Work=(3,2,2,4)；P2 的 Need(1,0,1,2) ≤ (3,2,2,4)，也完成。'
                '故安全序列为 P0,P1,P2，选 B。',
    verification={'version': 1, 'checks': [
        {'part': 'main', 'solver': 'banker_safety',
         'params': {'available': [2, 1, 0, 3],
                    'maximum': [[2, 1, 1, 2], [2, 2, 2, 1], [2, 1, 1, 4]],
                    'allocation': [[1, 0, 1, 1], [0, 1, 1, 0], [1, 1, 0, 2]]},
         'expect': {'safe': True, 'sequence': [0, 1, 2]}}]},
)

repair(
    'ai408-os-s025',
    summary='保留 SCAN 磁盘调度考点，明确折返约定，修正选项为 170 磁道',
    reasons=['选项错误：标准 SCAN（100→120→150→80→55→30）总移动 170 磁道，原选项 240/260/280/300 全不匹配',
             '解析与答案矛盾：解析算出 170 却标注 260'],
    prompt='某磁盘有 200 个磁道（编号 0~199），磁头当前位于 100 号磁道，正在向磁道号增大方向移动。'
           '请求队列依次为 55、120、80、150、30。采用 SCAN（电梯）算法，约定磁头到达最外侧请求磁道后立即反向，'
           '即不继续移动到磁盘端点 199 号。则磁头移动的总磁道数为（ ）。',
    options=['170', '240', '260', '280'],
    answer=0,
    explanation='磁头从 100 向增大方向移动：先服务 120（移动 20），再服务 150（移动 30）；到达最外侧请求磁道 150 后反向：'
                '服务 80（移动 70）、55（移动 25）、30（移动 25）。总移动 = 20+30+70+25+25 = 170 磁道，选 A。',
)

repair(
    'ai408-os-s028',
    summary='保留时间片轮转完成时间考点，修正 P3 完成时间为 50ms',
    reasons=['答案错误：P3 在 40ms 开始执行 10ms，50ms 完成，原 answer 指向 70ms',
             '解析含草稿式自我否定与未落实的修题提示'],
    prompt='某单 CPU 系统采用时间片轮转调度，时间片为 20ms。现有三个进程 P1、P2、P3，到达时间均为 0，'
           '所需 CPU 时间分别为 50ms、30ms、10ms，初始就绪队列顺序为 P1、P2、P3。所有进程均无 I/O，'
           '时间片用完即排到就绪队列队尾，进程完成后不再入队。则 P3 的完成时间为（ ）。',
    options=['30ms', '50ms', '70ms', '90ms'],
    answer=1,
    explanation='按时间片轮转：0–20ms 运行 P1（剩 30ms）；20–40ms 运行 P2（剩 10ms）；40–50ms 运行 P3，'
                'P3 共需 10ms，在 50ms 时一次执行完毕，故 P3 的完成时间为 50ms，选 B。',
)

repair(
    'ai408b-os-s0320',
    summary='保留银行家算法即时可完成判断考点，修正 Need 矩阵使答案唯一',
    reasons=['多解：原数据 P0 的 Need(1,1,0,1) 与 P3 的 Need(1,1,0,0) 都 ≤ Available，两个选项都正确',
             '解析含未落实的修题提示（提出修改 P0 的 Need 但未落到题干）'],
    prompt='系统有 4 类资源，可用向量 Available=(2,1,0,3)。当前 4 个进程的分配矩阵 Allocation 与需求矩阵 Need 如下（行序 P0-P3）：'
           'Allocation=[[1,0,1,1],[0,1,0,2],[1,1,0,0],[0,0,1,1]]，'
           'Need=[[2,1,1,1],[0,1,1,2],[1,0,1,1],[1,1,0,0]]。'
           '采用银行家算法，下列哪个进程可以立即安全完成并释放其已分配资源（即其 Need 各分量均不超过当前 Available）？',
    options=['P0', 'P1', 'P2', 'P3'],
    answer=3,
    explanation='Available=(2,1,0,3)。P0 的 Need(2,1,1,1) 第 3 类资源需 1 > 0，不能立即完成；'
                'P1 的 Need(0,1,1,2) 第 3 类资源需 1 > 0，不能；P2 的 Need(1,0,1,1) 第 3 类资源需 1 > 0，不能；'
                'P3 的 Need(1,1,0,0) 各分量都 ≤ (2,1,0,3)，可以立即完成并释放 Allocation(0,0,1,1)，完成后 Available 变为 (2,1,1,4)。'
                '故只有 P3 满足条件，选 D。',
    verification={'version': 1, 'checks': [
        {'part': 'main', 'solver': 'banker_safety',
         'params': {'available': [2, 1, 0, 3],
                    'maximum': [[3, 1, 2, 2], [0, 2, 1, 4], [2, 1, 1, 1], [1, 1, 1, 1]],
                    'allocation': [[1, 0, 1, 1], [0, 1, 0, 2], [1, 1, 0, 0], [0, 0, 1, 1]]},
         'expect': {'safe': True, 'sequence': [3, 0, 1, 2]}}]},
)

repair(
    'ai408b-os-s0321',
    summary='保留页表地址转换考点，修正物理地址为 0x8F3A',
    reasons=['答案错误：0x2F3A 页号 2、偏移 0xF3A，页号 2→块号 8，物理地址应为 0x8F3A；原 answer 指向 0x1AF3A',
             '解析已写出修正结论但未落实到 answer 字段'],
    prompt='某系统采用请求分页，页面大小 4KB，某进程页表含 4 个有效项，页号 0-3 对应物理块号 10、25、8、17。'
           '逻辑地址 0x2F3A 对应的物理地址（十六进制）是（ ）。',
    options=['0x8F3A', '0x17F3A', '0x1AF3A', '0x28F3A'],
    answer=0,
    explanation='页面大小 4KB=2^12，页内偏移取低 12 位。0x2F3A 的页号为 0x2F3A>>12 = 2，页内偏移为 0x2F3A & 0xFFF = 0xF3A。'
                '页号 2 对应物理块号 8，故物理地址 = 8×0x1000 + 0xF3A = 0x8000+0xF3A = 0x8F3A，选 A。',
    verification={'version': 1, 'checks': [
        {'part': 'main', 'solver': 'address_split',
         'params': {'sequence': [0x2F3A], 'page_size': 4096},
         'expect': {'pages': [2], 'offsets': [0xF3A], 'offsetHex': ['0xF3A']}}]},
)

repair(
    'ai408-cn-s008',
    summary='保留非持久连接 HTTP 时延考点，修正选项含 9 RTT',
    reasons=['选项错误：DNS 1 RTT + 4 对象 × 2 RTT = 9 RTT，原选项 10/8/7/12 中没有 9',
             '解析强行凑 10 RTT，逻辑不成立'],
    prompt='某 HTTP/1.1 客户端请求一个包含 1 个 HTML 文档和 3 个内嵌图片的网页，采用非持久连接且无并行连接'
           '（即每个对象单独建立一次 TCP 连接）。假设 DNS 解析需 1 次查询（占 1 个 RTT），'
           'TCP 三次握手与 HTTP 请求/响应各需 1 个 RTT，文档和图片的传输时间忽略不计。'
           '从发起 DNS 查询到收到全部内容共需多少个 RTT？',
    options=['10', '9', '8', '7'],
    answer=1,
    explanation='DNS 解析 1 个 RTT；非持久连接下每个对象需 TCP 握手 1 RTT + 请求/响应 1 RTT = 2 RTT。'
                '共 4 个对象（1 个 HTML + 3 个图片），串行传输需 4×2 = 8 RTT。合计 1+8 = 9 RTT，选 B。',
)

repair(
    'ai408-cn-s010',
    summary='保留香农公式考点，明确只按香农公式计算，答案 40kbps',
    reasons=['歧义：题干同时提奈奎斯特与香农，但未给调制电平数，独立求解因之判 ambiguous'],
    prompt='某信道带宽为 4 kHz，信噪比为 30 dB。仅考虑噪声影响、按香农公式计算时，该信道的极限数据率约为（ ）。',
    options=['24 kbps', '40 kbps', '120 kbps', '240 kbps'],
    answer=1,
    explanation='信噪比 30 dB 即 S/N = 10^(30/10) = 1000。按香农公式 C = B·log2(1+S/N) = 4000×log2(1001)'
                ' ≈ 4000×9.97 ≈ 39868 bps ≈ 40 kbps，选 B。',
)

repair(
    'ai408-cn-s011',
    summary='保留 CRC 模 2 除法考点，明确补 0 与除法约定，答案 1110',
    reasons=['独立求解算错余数（把正确结果 1110 误算为 1011），标准答案本身正确',
             '解析过于简略，未给出可复核的除法过程'],
    prompt='采用 CRC 校验，生成多项式 G(x)=x^4+x+1（即 10011），待发送数据为 1101011011。'
           '按标准 CRC 计算：先在数据后补 4 个 0 得 11010110110000，再用 10011 作模 2 除法，'
           '则发送端应附加的冗余码（FCS）为（ ）。',
    options=['1110', '1011', '0110', '1001'],
    answer=0,
    explanation='生成多项式最高次为 4，故在数据 1101011011 后补 4 个 0 得 11010110110000。'
                '用 10011 作模 2 除法（逐位异或）得到的余数为 1110，即冗余码 FCS=1110，'
                '发送帧为 11010110111110；接收端用 10011 除该帧余数为 0，校验通过。选 A。',
)

repair(
    'ai408-cn-s016',
    summary='保留非持久连接对象数时延考点，修正答案为 9 RTT',
    reasons=['答案错误：DNS 1 RTT + 4 对象 × 2 RTT = 9 RTT，原 answer 指向 8',
             '解析被截断且与答案矛盾'],
    prompt='某主机访问网站 www.example.com，本地 DNS 缓存为空。DNS 解析得到 IP 地址 203.0.113.5，'
           'DNS 查询耗时 1 个 RTT。HTTP 使用非持久连接，客户端串行处理：每个对象都需先建立 TCP 连接（1 个 RTT 握手）'
           '再发送请求并接收响应（1 个 RTT）。页面含 1 个 HTML 文件和 3 个内嵌图片（均在同一服务器），忽略传输时延。'
           '则从发起 DNS 查询到全部对象接收完毕至少需（ ）个 RTT。',
    options=['5', '6', '8', '9'],
    answer=3,
    explanation='DNS 查询 1 个 RTT；非持久连接下每个对象需 TCP 三次握手 1 RTT + 请求/响应 1 RTT = 2 RTT。'
                '共 1 个 HTML 文件 + 3 个内嵌图片 = 4 个对象，串行处理需 4×2 = 8 RTT。'
                '合计 1+8 = 9 RTT，选 D。',
)

repair(
    'ai408-cn-s021',
    summary='保留子网划分考点，修正答案为 /26 掩码 255.255.255.192',
    reasons=['答案错误：/24 恰好划 4 个等长子网需借 2 位得 /26，掩码 255.255.255.192；原 answer 指向 /27（会划出 8 个子网）',
             '解析混淆"恰好 4 个子网"与"至少 30 台主机"两个约束'],
    prompt='某单位分配到地址块 202.112.10.0/24，现需恰好划分为 4 个等长子网，且每个子网至少能容纳 30 台主机。'
           '则子网掩码应为（ ）。',
    options=['255.255.255.224', '255.255.255.192', '255.255.255.240', '255.255.255.128'],
    answer=1,
    explanation='/24 地址块需要恰好划分为 4 个等长子网，需借 2 位主机位作子网号，得 /26。'
                '此时每个子网有 2^6−2 = 62 个可用主机地址，满足"至少 30 台"的要求；子网掩码为 255.255.255.192。'
                '若借 3 位得 /27，会划出 8 个子网并只剩 30 个可用地址，不满足"恰好 4 个子网"。故选 B。',
    verification={'version': 1, 'checks': [
        {'part': 'main', 'solver': 'subnet',
         'params': {'ip': '202.112.10.0', 'prefix': 26},
         'expect': {'mask': '255.255.255.192', 'hosts': 62, 'prefix': 26}}]},
)

repair(
    'ai408-cn-s028',
    summary='保留 CSMA/CD 最小帧长考点，修正答案为 250 字节',
    reasons=['答案错误：最小帧长 = 100Mbps × 2τ = 2000 bit = 250 字节，原 answer 指向 500',
             '解析混入以太网争用期 512bit 的无关讨论'],
    prompt='一个采用 CSMA/CD 的以太网，数据率为 100 Mbps，信号传播速率为 2×10^8 m/s，最远两站间距离为 2 km。'
           '按"最小帧长 = 数据率 × 往返传播时延 2τ"计算，为使碰撞能被检测到，帧的最小长度至少应为（ ）字节（取整）。',
    options=['500', '250', '125', '1000'],
    answer=1,
    explanation='单程传播时延 τ = 2000m / (2×10^8 m/s) = 10μs，往返传播时延 2τ = 20μs。'
                '最小帧长 = 数据率 × 2τ = 100×10^6 bps × 20×10^-6 s = 2000 bit = 250 字节，选 B。',
)

repair(
    'ai408-cn-s029',
    summary='保留子网掩码与可用地址范围考点，修正前提为 2 个等长子网',
    reasons=['题面前提矛盾：/26 划 4 个等长子网后每子网仅 14 个可用地址，无法容纳 30 台主机；改为 2 个等长子网后自洽',
             '解析承认矛盾仍强行选 A，属未落实的修题提示'],
    prompt='某单位分配到地址块 202.112.10.64/26，现需恰好划分为 2 个等长子网，每个子网至少容纳 30 台主机。'
           '则每个子网的子网掩码为（ ），且子网 1（地址较小者）的可用主机地址范围是（ ）。',
    options=['255.255.255.224，202.112.10.65–202.112.10.94',
             '255.255.255.240，202.112.10.65–202.112.10.78',
             '255.255.255.192，202.112.10.65–202.112.10.126',
             '255.255.255.224，202.112.10.64–202.112.10.95'],
    answer=0,
    explanation='/26 地址块共含 64 个地址（202.112.10.64~127）。恰好划分为 2 个等长子网需再借 1 位，得 /27：'
                '每个子网 32 个地址、30 个可用主机地址，满足"至少 30 台"；掩码为 255.255.255.224。'
                '子网 1 为 202.112.10.64/27，网络地址 202.112.10.64、广播地址 202.112.10.95，'
                '可用主机地址为 202.112.10.65–202.112.10.94。故选 A。',
    verification={'version': 1, 'checks': [
        {'part': 'main', 'solver': 'subnet',
         'params': {'ip': '202.112.10.64', 'prefix': 27},
         'expect': {'network': '202.112.10.64', 'broadcast': '202.112.10.95',
                    'first': '202.112.10.65', 'last': '202.112.10.94',
                    'mask': '255.255.255.224', 'hosts': 30, 'prefix': 27}}]},
)

repair(
    'ai408b-cn-s0325',
    summary='保留 RIP 距离向量更新考点，修正答案为距离 3、下一跳 R2',
    reasons=['答案错误：R1 经 R2 到 N 的距离 = R2 报告值 2 + 1 = 3，下一跳仍为 R2，原 answer 指向距离 2',
             '解析自相矛盾并遗留修题痕迹'],
    prompt='某自治系统内路由器 R1 的路由表中，目的网络 N 的距离为 3，下一跳为 R2。现收到 R2 发来的 RIP 报文，'
           '其中目的网络 N 的距离为 2（该距离是 R2 到 N 的距离，按 RIP 约定以跳数计）。'
           '采用标准距离向量算法，且目的网络 N 的下一跳仍为 R2，则 R1 更新后关于 N 的路由项应为（ ）。',
    options=['距离 2，下一跳 R2', '距离 3，下一跳 R2', '距离 5，下一跳 R2', '距离 3，下一跳不变但标记为不可达'],
    answer=1,
    explanation='RIP 中邻居报文里的距离是邻居自己到目的网络的距离。R1 经 R2 到 N 的距离 = R2 报告的距离 + 1 = 2+1 = 3，'
                '与原路由距离 3 相同，下一跳仍是 R2，因此路由项保持"距离 3，下一跳 R2"，选 B。',
)

repair(
    'ai408b-cn-s0329',
    summary='保留 DNS 迭代查询时延考点，修正答案为 120ms',
    reasons=['答案错误：4×20 + 20 + 20 = 120ms，原 answer 指向 140ms；解析自身算出 120 却标 140',
             '解析含"多算一次握手"的错误依据'],
    prompt='某主机访问 www.example.com，本地 DNS 缓存为空。采用迭代查询：主机向本地域名服务器查询 1 次，'
           '本地域名服务器再依次向根域名服务器、.com 顶级域名服务器、权威域名服务器各查询 1 次，'
           '共 4 次 DNS 查询，每次查询往返时延为 20 ms，查询串行进行。随后建立 TCP 连接（三次握手 1 个 RTT = 20 ms），'
           '再发送 HTTP 请求并收到响应（1 个 RTT = 20 ms）。从发起 DNS 查询到收到首页内容，总时间至少为（ ）。',
    options=['140 ms', '120 ms', '160 ms', '100 ms'],
    answer=1,
    explanation='DNS 迭代查询共 4 次，每次 20ms，共 80ms；TCP 三次握手 1 个 RTT = 20ms；HTTP 请求/响应 1 个 RTT = 20ms。'
                '总计 80+20+20 = 120ms，选 B。',
)

# --------------------------------------------------------------------------- batch 2: CO/DS
repair(
    'ai408-co-s002',
    summary='保留 IEEE 754 单精度解码考点，改写解析，答案 -120.0',
    reasons=['标准答案本身正确（-120.0），但独立求解与审校均算错阶码，导致误判无正确选项',
             '原解析未逐步给出符号位/阶码/尾数的解码过程'],
    prompt='IEEE 754 单精度浮点数 0xC2F00000（十六进制机器数，阶码偏置 127，尾数隐含最高位 1，求下式 (-1)^S×1.M×2^(E-127)）对应的真值是（ ）。',
    options=['-120.0', '-121.0', '-118.0', '-116.0'],
    answer=0,
    explanation='0xC2F00000 展开为二进制：1 10000101 11100000000000000000000。'
                '符号位 S=1，故为负数；阶码 E=10000101B=133，实际指数 = 133−127 = 6；'
                '尾数部分 110 0000…0，即 1.M = 1.111B = 1.875。'
                '真值 = −1.875 × 2^6 = −120.0，故选 A。',
)

repair(
    'ai408-co-s003',
    summary='保留直接映像 Cache 行号考点，重写解析，答案 0x15B',
    reasons=['标准答案 0x15B 本身正确，但审校未逐步计算行号字段导致误判',
             '原解析缺少块内偏移位/行号位的拆分过程'],
    prompt='某 Cache 采用直接映像，块大小 16B，Cache 数据区共 8KB（共 512 行），主存按字节编址、地址 32 位。'
           '主存地址 0x0003A5B4 所映射的 Cache 行号（行号从 0 开始）为（ ）。'
           '（提示：行号 = 主存块号 mod Cache 行数 = 主存块号 & (行数−1)）',
    options=['0x5B', '0x15B', '0x25B', '0x35B'],
    answer=1,
    explanation='块大小 16B=2^4，故块内偏移占地址低 4 位；Cache 共 8KB/16B = 512 行 = 2^9 行，故行号占接下来的 9 位。'
                '把 0x0003A5B4 右移 4 位（去掉块内偏移）得主存块号 0x3A5B，取低 9 位（与 0x1FF 按位与）：'
                '0x3A5B & 0x1FF = 0x15B。故映射到 Cache 行号 0x15B，选 B。',
    verification={'version': 1, 'checks': [
        {'part': 'main', 'solver': 'direct_cache',
         'params': {'main_bits': 32, 'cache_bytes': 8192, 'block_bytes': 16},
         'expect': {'lines': 512, 'blockOffsetBits': 4, 'lineBits': 9, 'tagBits': 19}}]},
)

repair(
    'ai408-co-s006',
    summary='保留相对寻址考点，明确 PC 已指向下一条指令，答案 0x04F',
    reasons=['歧义：未说明相对寻址以"PC 已指向下一条指令"为基准，独立求解按 PC 本身算出 0x50',
             '原解析未写出 PC+1+D 的约定来源'],
    prompt='某 CPU 采用相对寻址的条件转移指令，指令字长 16 位，按字编址，其中操作码 4 位、条件码 2 位、'
           '形式地址 D（补码，单位为字）10 位。约定相对寻址的基准是"取指后 PC 已指向下一条指令"（即 PC+1）。'
           '若该指令地址为 2000H，执行该转移指令后 PC=2050H，则形式地址字段 D 的十六进制值为（ ）。',
    options=['0x04E', '0x04F', '0x04D', '0x050'],
    answer=1,
    explanation='按字编址、指令字长 16 位（1 个字），取指后 PC 已指向下一条指令，即基准为 2000H+1H = 2001H。'
                '相对寻址的有效转移目标 = PC + D，故 D = 2050H − 2001H = 4FH（十进制 79，为正数，补码表示与原码相同）。'
                '形式地址 10 位可表示 4FH，故选 B。',
)

repair(
    'ai408b-co-s0277',
    summary='保留突发传输带宽考点，修正答案为 320MB/s',
    reasons=['答案错误：1+8+1=10 个周期共 100ns 传输 32B，带宽 320MB/s，原 answer 指向 256',
             '解析含草稿式和未落实的修题痕迹'],
    prompt='某系统总线时钟频率 100MHz，数据线 32 位，采用突发传输方式：一次总线事务中地址阶段 1 个时钟周期，'
           '之后连续传输 8 个数据字、每个数据字 1 个时钟周期，另有 1 个时钟周期的总线空闲。'
           '则该总线的最大数据传输率为（ ）。',
    options=['200MB/s', '256MB/s', '320MB/s', '400MB/s'],
    answer=2,
    explanation='一个时钟周期 = 1/100MHz = 10ns。一次突发事务总周期数 = 1（地址）+ 8×1（数据）+ 1（空闲）= 10 个周期，'
                '耗时 10×10ns = 100ns；传输的数据量 = 8 个字 × 32 位 = 256 位 = 32B。'
                '最大数据传输率 = 32B / 100ns = 320MB/s，选 C。',
)

repair(
    'ai408-co-s030',
    summary='保留页式虚拟存储地址转换考点，修正物理地址为 0000 9345H',
    reasons=['答案错误：虚拟地址 0000 2345H 页号 2、页内偏移 345H，页号 2→页框 9，物理地址应为 0000 9345H',
             '原 answer 指向页框 5（页号 0 的映射）'],
    prompt='某计算机主存按字节编址，采用页式虚拟存储管理，页面大小为 4KB。某进程的页表部分项为：'
           '页号 0→页框号 5，页号 1→页框号 2，页号 2→页框号 9。'
           '若 CPU 访问的虚拟地址为 0000 2345H，则对应的物理地址为（ ）。',
    options=['0000 5345H', '0000 2345H', '0000 9345H', '0000 2345H（缺页）'],
    answer=2,
    explanation='页面大小 4KB=2^12，页内偏移占低 12 位。虚拟地址 0000 2345H 的页号为 2，页内偏移为 345H。'
                '页号 2 在页表中的页框号为 9，故物理地址 = 9 × 1000H + 345H = 9345H，即 0000 9345H，选 C。',
)

repair(
    'ai408b-co-s0262',
    summary='保留补码加法与溢出判断考点，重写解析，答案 +65 无溢出',
    reasons=['标准答案本身正确，但解析含错误中间结论与"两负数相加"等与本题不符的表述',
             '审校因解析混乱判语义不一致'],
    prompt='某计算机字长 8 位，采用补码表示整数。已知 x = -35，y = +100，用 8 位补码计算 x + y 时，'
           '下列说法正确的是（按补码加法规则逐位相加，并判断是否溢出）：',
    options=['结果为 +65，无溢出', '结果为 +65，但发生溢出', '结果为 -191，发生溢出', '结果为 -191，无溢出'],
    answer=0,
    explanation='−35 的 8 位补码为 11011101，+100 的 8 位补码为 01100100。'
                '逐位相加：11011101 + 01100100 = 1 01000001，舍去最高位进位后为 01000001，即 +65。'
                '一正一负相加不会产生溢出（结果的符号与真值一致），故结果为 +65 且无溢出，选 A。',
)

repair(
    'ai408b-co-s0280',
    summary='保留 CPU 性能公式考点，修正选项与答案为 9.375s',
    reasons=['选项错误：按题设算得 9.375s，原四个选项均不包含；标准答案 7.5s 与题设矛盾',
             '解析含"若 CPI_B=2.4"等未落实的修题提示'],
    prompt='某程序在机器 A 上执行需 10s，机器 A 的时钟频率为 500MHz，CPI 为 2.0。若机器 B 的时钟频率为 800MHz，'
           'CPI 为 3.0，且程序在 B 上执行的指令数与 A 相同，则该程序在机器 B 上执行时间为（ ）。',
    options=['6.25s', '9.375s', '12.5s', '7.5s'],
    answer=1,
    explanation='由 执行时间 = 指令数 × CPI / 主频，得指令数 = 10s × 500×10^6 / 2.0 = 2.5×10^9 条。'
                '在机器 B 上执行时间 = 2.5×10^9 × 3.0 / (800×10^6) = 9.375s，选 B。',
)

repair(
    'ai408b-co-s0288',
    summary='保留 LRU 全相联 Cache 命中计数考点，重写模拟过程，答案 4 次',
    reasons=['标准答案 4 次本身正确，但原解析模拟过程自相矛盾（先写 5 次又写选 5）',
             '审校因解析结论错误判语义不一致'],
    prompt='某 Cache 采用全相联映像、LRU 替换策略，块大小为 1 个字，共 4 块。'
           '块地址访问序列为 1、2、3、4、1、2、5、1、2、3、4、5，访问未命中时调入新块并按 LRU 规则替换最久未使用的块。'
           '则 Cache 命中次数为（ ）。',
    options=['4', '3', '5', '2'],
    answer=0,
    explanation='逐次模拟（缓存内容按最近使用顺序）：①1 未命中→[1]；②2 未命中→[1,2]；③3 未命中→[1,2,3]；'
                '④4 未命中→[1,2,3,4]；⑤1 命中→[2,3,4,1]；⑥2 命中→[3,4,1,2]；⑦5 未命中，淘汰最久未用的 3→[4,1,2,5]；'
                '⑧1 命中→[4,2,5,1]；⑨2 命中→[4,5,1,2]；⑩3 未命中，淘汰 4→[5,1,2,3]；⑪4 未命中，淘汰 5→[1,2,3,4]；'
                '⑫5 未命中，淘汰 1→[2,3,4,5]。命中发生在第⑤、⑥、⑧、⑨次访问，共 4 次，选 A。',
)

repair(
    'ai408b-co-s0298',
    summary='保留 IEEE 754 编码考点，重写解析，答案 0xBF400000',
    reasons=['标准答案本身正确，但独立求解把 0.75 写成 1.1×2^-2 导致 0xBFA00000，误判答案错误',
             '原解析缺少数值到阶码/尾数的完整编码步骤'],
    prompt='IEEE 754 单精度浮点数格式下，将十进制数 -0.75 表示为十六进制机器数（阶码偏置 127，尾数隐含最高位 1），结果是（ ）。',
    options=['0xBF400000', '0xBF800000', '0x3F400000', '0xBF000000'],
    answer=0,
    explanation='−0.75 = −1.1B × 2^-1，故符号位 S=1、实际指数 e=−1、尾数 1.M=1.1B。'
                '阶码 E = e + 127 = 126 = 01111110B；尾数去掉隐含的 1 后为 10000000000000000000000。'
                '拼接：1 01111110 1000…0 = 1011 1111 0100 0000 0000 0000 0000 0000B = 0xBF400000，选 A。',
)

repair(
    'ai408b-co-s0299',
    summary='保留变址寻址有效地址考点，明确 12 位取模约定，答案 0x0DC',
    reasons=['标准答案 0x0DC 本身正确，但解析未用补码加法推导，审校判表述不严谨/歧义',
             '独立求解未按 12 位地址空间取模，得出 0x1DC'],
    prompt='某指令系统中，指令字长 16 位，操作码 4 位，单地址指令格式，地址码字段 12 位。采用变址寻址，'
           '变址寄存器 12 位，形式地址为补码表示的 -20，变址寄存器内容为 0x0F0。地址按 12 位取模（模 2^12），'
           '则有效地址 EA 为（ ）。',
    options=['0x0E4', '0x0DC', '0x104', '0x114'],
    answer=1,
    explanation='形式地址 −20 的 12 位补码 = 0x1000 − 20 = 0xFEC。变址寻址 EA = (变址寄存器内容 + 形式地址) mod 2^12'
                ' = (0x0F0 + 0xFEC) mod 0x1000 = 0x10DC mod 0x1000 = 0x0DC，选 B。',
)

repair(
    'ai408b-co-s0313',
    summary='保留多周期 CPU 平均 CPI 考点，修正选项与答案为 8.8μs',
    reasons=['选项错误：平均 CPI = 0.4×5+0.6×4 = 4.4，总时间 1000×4.4×2ns = 8.8μs，原选项无此值',
             '解析含"最接近"式凑答案与未落实的修题提示'],
    prompt='某单周期数据通路中，指令执行分为取指、译码、执行、访存、写回五阶段。若采用多周期实现，'
           '且访存指令需 5 个时钟周期，算术指令需 4 个时钟周期，取指和译码各占 1 个周期（已计入上述周期数）。'
           '现有一段程序含 40% 访存指令、60% 算术指令，时钟周期为 2ns。则执行 1000 条指令的总时间约为（ ）。',
    options=['7.6 μs', '8.0 μs', '8.8 μs', '9.2 μs'],
    answer=2,
    explanation='平均 CPI = 0.4×5 + 0.6×4 = 2.0+2.4 = 4.4 个时钟周期。'
                '执行 1000 条指令所需时间 = 1000 × 4.4 × 2ns = 8800ns = 8.8μs，选 C。',
)

repair(
    'ai408-ds-s003',
    summary='保留完全二叉树顺序编号考点，重排选项并重写解析，答案 2000',
    reasons=['标准答案本身正确（左孩子 2000），但 answer=0 被审校误读为"选项 D（0）"',
             '原解析给出 2000 却又留下索引约定混乱'],
    prompt='一棵完全二叉树有 2024 个结点（按层序从 1 开始编号），则编号为 1000 的结点的左孩子编号是多少？若该结点无左孩子则结果为 0。'
           '（提示：层序编号下结点 i 的左孩子编号为 2i，仅当 2i 不超过结点总数时存在）',
    options=['1999', '2000', '2001', '0'],
    answer=1,
    explanation='完全二叉树按层序从 1 编号时，结点 i 的左孩子编号为 2i（当 2i ≤ n 时存在）。'
                '结点 1000 的左孩子编号为 2×1000 = 2000，而 2000 ≤ 2024，故左孩子存在且编号为 2000，选 B。',
)

repair(
    'ai408-ds-s029',
    summary='保留排序算法最好情况复杂度考点，明确按未优化实现判断，答案直接插入排序',
    reasons=['歧义：未说明冒泡排序是否带提前结束标志，优化冒泡最好情况也是 O(n)，独立求解判 ambiguous',
             '原解析未给出"常规实现"的约定'],
    prompt='在最好情况下（待排序列已经有序），下列排序算法中时间复杂度为 O(n) 的是（教材常规实现：'
           '冒泡排序不设提前结束标志、简单选择排序与快速排序按常规实现）：',
    options=['简单选择排序', '冒泡排序', '直接插入排序', '快速排序'],
    answer=2,
    explanation='直接插入排序在序列已经有序时，每个元素只需与前一个元素比较一次、不发生移动，最好情况为 O(n)。'
                '不设提前结束标志的冒泡排序仍需进行 n(n−1)/2 次比较，最好情况为 O(n²)；'
                '简单选择排序最好情况为 O(n²)；快速排序最好情况为 O(nlogn)。故选 C。',
)

repair(
    'ai408b-ds-s0085',
    summary='保留单链表删除定位考点，明确头结点不计数，答案 k-1',
    reasons=['答案错误：循环体执行次数为 k-1（k=1 时为 0），原 answer 指向 k',
             '原解析混淆循环条件检查与循环体执行次数'],
    prompt='设单链表带头结点，头指针为 L，链表中结点值互不相同。现要删除值为 x 的结点（保证存在且不是头结点），'
           '算法为：p=L; while(p->next!=NULL && p->next->data!=x) p=p->next; 然后删除 p->next 所指结点。'
           '若 x 所在结点为第 k 个数据结点（1≤k≤n，头结点不计入序号），则循环体执行次数为（ ）。',
    options=['k', 'k-1', 'n', 'n-1'],
    answer=1,
    explanation='初始 p 指向头结点，循环条件先检查 p->next 是否为目标结点，成立时才执行循环体移动 p。'
                '当 x 在第 k 个数据结点时，p 需从头结点移动到第 k-1 个数据结点，共执行 k-1 次循环体；'
                'k=1 时循环体执行 0 次。故选 B。',
)

repair(
    'ai408b-ds-s0101',
    summary='保留非等概率顺序查找 ASL 考点，修正答案为 (2n+1)/3',
    reasons=['答案错误：由 p_i=(i+1)/S 推得 ASL=(2n+1)/3，原 answer 指向 (n+1)(2n+1)/(6n)',
             '原解析自身推导出 (2n+1)/3 并写索引 1，与 answer=0 矛盾，且含草稿痕迹'],
    prompt='在长度为 n 的顺序表（数组下标 0..n-1）中，已知每个元素被查找的概率不相等：第 i 个元素'
           '（0≤i≤n-1）被查找的概率为 p_i = (i+1)/S，其中 S = n(n+1)/2。若采用顺序查找（从下标 0 开始依次比较），'
           '则成功查找的平均比较次数（ASL）为：',
    options=['(n+1)(2n+1)/(6n)', '(2n+1)/3', '(n+1)/2', '(2n+1)/6'],
    answer=1,
    explanation='查找下标 i 的元素需比较 i+1 次，故 ASL = Σ_{i=0}^{n-1} (i+1)·p_i = Σ_{i=0}^{n-1} (i+1)² / S。'
                '其中 Σ_{i=0}^{n-1}(i+1)² = n(n+1)(2n+1)/6，S = n(n+1)/2，'
                '所以 ASL = [n(n+1)(2n+1)/6] / [n(n+1)/2] = (2n+1)/3，选 B。',
)

repair(
    'ai408b-ds-s0109',
    summary='保留递推式求解考点，修正答案为 32',
    reasons=['答案错误：逐层展开 T(2)=4、T(4)=12、T(8)=2×12+8=32，原 answer 指向 40'],
    prompt='某递推算法的时间复杂度满足 T(1)=1，T(n)=2T(n/2)+n（n 为 2 的幂）。则 T(8) 的值为（ ）。',
    options=['24', '32', '40', '48'],
    answer=1,
    explanation='逐层展开：T(2) = 2T(1)+2 = 2×1+2 = 4；T(4) = 2T(2)+4 = 2×4+4 = 12；'
                'T(8) = 2T(4)+8 = 2×12+8 = 32。故选 B。',
)

repair(
    'ai408b-ds-s0116',
    summary='保留完全二叉树叶子结点计数考点，重写解析，答案 500',
    reasons=['标准答案 500 本身正确，但原解析含"755？重新计算"等草稿式自我质疑',
             '审校因解析混乱判教学不可发布'],
    prompt='一棵完全二叉树有 1000 个结点，其中叶子结点的个数是多少？',
    options=['500', '499', '501', '488'],
    answer=0,
    explanation='完全二叉树中度为 1 的结点数 n1 只能为 0 或 1。结点总数 1000 为偶数，故 n1=1。'
                '由二叉树性质 n0 = n2+1 及 n = n0+n1+n2 得 1000 = n0+1+(n0−1) = 2n0，解得 n0 = 500。'
                '故叶子结点个数为 500，选 A。',
)

repair(
    'ai408b-ds-s0125',
    summary='保留顺序表元素移动个数考点，消除"后移"方向歧义，答案 n-i-1',
    reasons=['表述歧义：题目问"后移"但把 a[i] 移到表尾时后续元素实际前移，独立求解判方向性错误',
             '原解析将 a[i+1]..a[n-1] 描述为"后移"，方向表述错误'],
    prompt='在长度为 n 的顺序表（下标 0..n-1）中，将元素 a[i]（0≤i≤n-2）移动到表尾：先删除 a[i]，'
           '把 a[i+1]..a[n-1] 依次前移一位，再把 a[i] 写到表尾。该过程中需要移动（前移）的元素个数为（ ）。',
    options=['n-i', 'n-i-1', 'i', 'i+1'],
    answer=1,
    explanation='a[i] 之后的元素为 a[i+1]、a[i+2]、…、a[n-1]，共 (n-1)-(i+1)+1 = n-i-1 个，'
                '它们都要依次前移一位，故需要移动的元素个数为 n-i-1。故选 B。',
)

repair(
    'ai408b-ds-s0131',
    summary='保留出栈序列栈内元素计数考点，重排选项并重写模拟，答案 0 个',
    reasons=['标准答案"0 个"本身正确，但独立求解误模拟为栈内还有 c，审校判答案错误',
             '原解析过程描述与出栈序列矛盾'],
    prompt='元素 a、b、c、d 依次进栈（进栈后可随时出栈），出栈序列为 b、d、c、a。'
           '则在出栈序列中，元素 a 出栈时栈内的状态是（ ）。',
    options=['栈内只有 a 本身', '栈内还有 c', '栈内还有 d', '栈内还有 b 和 c'],
    answer=0,
    explanation='按出栈序列 b、d、c、a 逐步模拟：push a；push b；pop 得 b；push c；push d；pop 得 d；pop 得 c；'
                '最后 pop 得 a。a 出栈时栈内只剩下 a 本身，没有其他元素，故选 A。',
)

repair(
    'ai408b-ds-s0142',
    summary='保留 Kruskal 最小生成树考点，修正选项与答案为 16',
    reasons=['选项错误：Kruskal 选中权值 1、2、3、4、6 共 16，原选项 12/13/14/15 均不正确',
             '解析承认算出 16 却未修正选项与答案'],
    prompt='对无向连通图 G 的边集按权值从小到大用 Kruskal 算法求最小生成树。G 有 6 个顶点，'
           '边按权值排序后依次为 (v1,v2,1)、(v3,v4,2)、(v2,v3,3)、(v4,v5,4)、(v1,v3,5)、(v5,v6,6)、(v4,v6,7)。'
           '则最小生成树的总权值为（ ）。',
    options=['13', '14', '15', '16'],
    answer=3,
    explanation='Kruskal 依次考察：取 (v1,v2,1) 和 (v3,v4,2)，再取 (v2,v3,3) 后 v1~v4 连通；'
                '取 (v4,v5,4) 后 v1~v5 连通；(v1,v3,5) 两端已连通，加入会成环，舍弃；'
                '取 (v5,v6,6) 后 6 个顶点全部连通，最小生成树完成（共 5 条边）。'
                '总权值 = 1+2+3+4+6 = 16，选 D。',
)

repair(
    'ai408b-ds-s0147',
    summary='保留由中序/后序还原二叉树考点，修正先序为 ABECF 型序列，答案 A B D E C F',
    reasons=['答案错误：由中序 DBEAFC、后序 DEBFCA 还原先序为 A B D E C F，原 answer 指向 A B D E F C',
             '原解析已推导出正确结果并写"选 A"，但 answer 索引未更新'],
    prompt='一棵二叉树的中序序列为 D B E A F C，后序序列为 D E B F C A，则该二叉树的先序序列为（ ）。',
    options=['A B D E F C', 'A B D E C F', 'A D B E C F', 'A B E D C F'],
    answer=1,
    explanation='后序序列末位 A 为根；中序序列中 A 左侧 D B E 属于左子树，右侧 F C 属于右子树。'
                '左子树后序 D E B 的末位 B 为左子树根，中序 D B E 中 B 左侧为 D、右侧为 E；'
                '右子树后序 F C 的末位 C 为右子树根，中序 F C 中 C 左侧为 F。'
                '故先序（根-左-右）为 A、B、D、E、C、F，即 A B D E C F，选 B。',
)

repair(
    'ai408b-ds-s0186',
    summary='保留二维数组行优先地址计算考点，修正答案为 1116',
    reasons=['答案错误：地址 = 1000+(3×8+5)×4 = 1116，原 answer 指向 1108',
             '原解析含"1116？重新计算"等草稿痕迹且最终结论与 answer 不一致'],
    prompt='二维数组 A[0..5][0..7] 按行优先存储，每个元素占 4 字节，A[0][0] 的地址为 1000。元素 A[3][5] 的地址是（ ）。',
    options=['1108', '1112', '1116', '1120'],
    answer=2,
    explanation='A 每行有 8 个元素（列下标 0..7）。行优先存储下，A[3][5] 之前共有 3 整行加本行 5 个元素，'
                '即 3×8+5 = 29 个元素；地址 = 1000 + 29×4 = 1000+116 = 1116，选 C。',
)

repair(
    'ai408b-ds-s0228',
    summary='保留快速排序一趟划分考点，明确挖坑法划分约定，答案 48,27,36,15,52,63',
    reasons=['答案错误/歧义：按严蔚敏教材挖坑法划分，结果应为 48,27,36,15,52,63（枢轴 52 归位到下标 4），原 answer 指向其他序列',
             '原题未说明划分实现，独立求解给出不同结果'],
    prompt='对序列 (52, 27, 36, 15, 63, 48)（下标 0..5）进行快速排序，以 A[0]=52 为枢轴做一趟划分，'
           '采用严蔚敏《数据结构》教材的划分算法：令枢轴 p=A[low]；循环执行——'
           '① high 从右向左跳过 A[high]≥p 的元素，停在 A[high]<p 处，令 A[low]=A[high]；'
           '② low 从左向右跳过 A[low]≤p 的元素，停在 A[low]>p 处，令 A[high]=A[low]；'
           '直到 low==high 时令 A[low]=p，枢轴归位。则第一趟划分后序列变为（ ）。',
    options=['15, 27, 36, 52, 63, 48', '15, 27, 36, 48, 63, 52', '48, 27, 36, 15, 52, 63', '27, 15, 36, 48, 52, 63'],
    answer=2,
    explanation='初始 A=(52,27,36,15,63,48)，枢轴 p=52，low=0，high=5。'
                '① high 向左：A[5]=48<52，停；令 A[0]=48，序列为 (48,27,36,15,63,48)。'
                '② low 向右：A[0]=48≤52→low=1；A[1]=27≤52→low=2；A[2]=36≤52→low=3；A[3]=15≤52→low=4；'
                'A[4]=63>52，停；令 A[5]=63，序列为 (48,27,36,15,63,63)。'
                '③ 回到①：high=5 处 A[5]=63≥52，high 减到 4，此时 low=high=4，循环结束；令 A[4]=52。'
                '最终序列为 48, 27, 36, 15, 52, 63：52 归位到下标 4，其左侧 48、27、36、15 均小于 52，右侧 63 大于 52。故选 C。',
)

def current_versions(ids):
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    result = {}
    for question_id in ids:
        row = db.execute('SELECT current_version, status FROM questions WHERE id=?', (question_id,)).fetchone()
        result[question_id] = (int(row['current_version']), row['status']) if row else (None, None)
    db.close()
    return result


def main(argv=None):
    bank = json.loads(BANK.read_text(encoding='utf-8'))
    by_id = {q['id']: q for q in bank['questions']}
    versions = current_versions(REPAIRS)
    questions, evidence = [], []
    problems = []
    for question_id, spec in REPAIRS.items():
        original = by_id.get(question_id)
        if not original:
            problems.append(question_id + ':not-in-bank')
            continue
        version, status = versions.get(question_id, (None, None))
        if version is None:
            problems.append(question_id + ':not-in-db')
            continue
        merged = {key: original.get(key) for key in FIELDS if key not in ('version', 'questionVersion')}
        merged.update(spec['changes'])
        merged['id'] = question_id
        merged['questionVersion'] = version + 1
        merged['version'] = version + 1
        merged['parts'] = merged.get('parts') or None
        merged = {key: value for key, value in merged.items() if value is not None or key in ('parts',)}
        questions.append(merged)
        structural = structural_check(merged)
        deterministic = deterministic_check(merged)
        evidence.append({
            'id': question_id, 'subject': merged.get('subject'), 'topic': merged.get('topic'),
            'oldVersion': version, 'oldDbStatus': status, 'newVersion': version + 1,
            'reasons': spec['reasons'], 'summary': spec['summary'],
            'structural': structural.as_dict(), 'deterministicStatus': deterministic.get('status'),
            'deterministic': deterministic,
        })
        if not structural.ok:
            problems.append(question_id + ':structural:' + ','.join(structural.errors))
    payload = {'questions': questions,
               'meta': {'builtAt': __import__('time').strftime('%Y-%m-%dT%H:%M:%S%z'),
                        'source': 'backend/xueya/data/redesign/exam408-generated.json',
                        'purpose': 'R1 isolated 408 rejected-question repairs (new versions for v2 re-audit)'}}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'repair_manifest.json').write_text(
        json.dumps({'generatedAt': payload['meta']['builtAt'], 'count': len(questions), 'items': evidence},
                   ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'written': str(OUT), 'questions': len(questions), 'problems': problems,
                      'subjects': {subject: sum(1 for item in evidence if item['subject'] == subject)
                                   for subject in sorted({item['subject'] for item in evidence})},
                      'detStatus': {item['id']: item['deterministicStatus'] for item in evidence}},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    raise SystemExit(main())
