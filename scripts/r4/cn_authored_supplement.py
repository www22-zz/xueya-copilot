"""Hand-authored supplemental questions for the last few coverage gaps.

The DeepSeek generation endpoint intermittently truncated batches, leaving a handful of
nodes below 3 approved questions. These 17 questions are written directly by the R4
content agent (original, unambiguous, no calculation that depends on hidden rounding)
and still go through the same qa-v2 audit gate before they can be published.
"""
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.xueya.question_audit import structural_check
from scripts.r4.cn_common import AUDIT_DIR, ROOT, WORK, load_json, write_json

PY = str(ROOT / '.venv' / 'Scripts' / 'python.exe')
OUT = WORK / 'authored-supplement.json'

QUESTIONS = [
    {'nodeId': 'cn-c02-n04', 'type': 'multiple',
     'prompt': '关于电路交换、报文交换与分组交换的比较，下列说法正确的有（　）。',
     'options': ['电路交换建立连接后独占一条通路，传输时延较小但线路利用率低',
                 '报文交换以完整报文为单位存储转发，需要较大的节点缓存，时延随报文长度增加',
                 '分组交换把报文拆成较短分组，可采用流水线方式转发，适合突发性数据',
                 '三种交换方式都必须先建立端到端的连接才能开始传输数据'],
     'answer': [0, 1, 2],
     'explanation': ('电路交换在通信前建立专用物理通路，通信期间独占资源，传输时延小但空闲时浪费带宽，A 正确；'
                     '报文交换把整个报文交给中间节点存储后转发，报文越大所需缓存和转发时间越大，B 正确；'
                     '分组交换把报文分成较短分组独立转发，多个分组可在链路上流水线传输，适合突发数据，C 正确；'
                     '只有电路交换需要先建立连接，报文交换和分组交换都是存储转发、无需建立连接，D 错误。'
                     '正确选项为 A、B、C。'),
     'difficulty': '中等'},
    {'nodeId': 'cn-c03-n03', 'type': 'fill',
     'prompt': '在 CRC 校验中，若生成多项式 G(x)=x^4+x+1（对应比特串 10011），则发送方附加的校验码（FCS）位数是 ____ 位。',
     'answer': ['4', '4位', '四位'],
     'explanation': ('CRC 的校验码位数等于生成多项式的最高次数 r。G(x)=x^4+x+1 的最高次为 4，因此 FCS 为 4 位；'
                     '发送方把数据左移 4 位后除以 G(x)，所得 4 位余数就是 FCS。故填 4。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c03-n03', 'type': 'single',
     'prompt': '关于 CRC（循环冗余校验）的工作过程，下列说法正确的是（　）。',
     'options': ['发送方把数据左移 r 位后除以生成多项式，所得余数作为 FCS 附加在数据后面',
                 '发送方把数据右移 r 位后除以生成多项式，所得余数作为 FCS',
                 '发送方对数据做算术除法，所得商作为 FCS',
                 'CRC 可以纠正任意多位错误，因此无需重传'],
     'answer': 0,
     'explanation': ('CRC 属于检错编码：设生成多项式为 r 阶，发送方先把数据多项式乘以 x^r（即左移 r 位），'
                     '再用模 2 除法除以生成多项式，得到的 r 位余数就是 FCS，附在数据之后发送；'
                     '接收方用同一多项式除接收到的码字，余数为 0 则认为无错。故 A 正确。'
                     '右移、取商、能纠正任意多位错的说法都错误，CRC 只能检错（检错能力强但不纠错）。'),
     'difficulty': '中等'},
    {'nodeId': 'cn-c03-n03', 'type': 'fill',
     'prompt': '在 CRC 校验中，若生成多项式 G(x)=x^3+x+1，则该校验码的生成多项式阶数 r 为 ____（填数字）。',
     'answer': ['3', '3阶', '三'],
     'explanation': ('生成多项式的阶数等于其最高次项的次数。G(x)=x^3+x+1 的最高次项为 x^3，故 r=3，'
                     '校验码为 3 位，发送方需把数据左移 3 位后再做模 2 除法。故填 3。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c05-n02', 'type': 'single',
     'prompt': '交换机执行自学习算法，收到一个目的 MAC 地址不在 MAC 地址表中的帧时，正确的处理方式是（　）。',
     'options': ['向除入端口以外的所有端口泛洪该帧',
                 '直接丢弃该帧并等待目的主机主动上报',
                 '只向入端口回送该帧',
                 '把目的 MAC 改为广播地址后再转发'],
     'answer': 0,
     'explanation': ('交换机的自学习流程是：记录源 MAC—入端口映射，再查目的 MAC。若目的 MAC 不在地址表中，'
                     '交换机不知道目的主机在哪个端口，只能向除入端口外的所有端口泛洪；'
                     '目的主机回复后交换机即可学习到其端口。丢弃、只回送入端口、改写目的 MAC 都不是正确做法。'
                     '故 A 正确。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c05-n03', 'type': 'single',
     'prompt': '一台未划分 VLAN 的 24 口交换机连接多台主机，若所有端口都处于同一广播域，则关于冲突域与广播域的叙述正确的是（　）。',
     'options': ['每个端口是一个独立的冲突域，整个交换机是一个广播域',
                 '整个交换机是一个冲突域，每个端口是一个广播域',
                 '交换机的 24 个端口同属一个冲突域和一个广播域',
                 '每个端口是一个冲突域，每个端口也是一个广播域'],
     'answer': 0,
     'explanation': ('交换机是数据链路层设备，每个端口把所连网段与其它端口隔开，因此每个端口构成一个独立的冲突域；'
                     '但交换机默认不隔离广播帧，广播帧会在同一 VLAN 的所有端口泛洪，所以整个交换机是一个广播域。'
                     '未划分 VLAN 时不会出现每端口一个广播域的情况。故 A 正确。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c06-n03', 'type': 'fill',
     'prompt': '在 NAPT（网络地址端口转换）中，路由器借助转换表把内网多个连接映射到同一个公网 IP 地址上，区分同一内网主机不同并发连接所用的关键字段是源 IP 地址和源 ____。',
     'answer': ['端口号', '端口', 'port', '端口号port'],
     'explanation': ('NAPT 在转换时不仅改写源 IP 地址，还改写源端口号：转换表用「内网源 IP + 源端口」'
                     '区分不同内网主机的连接，用「公网 IP + 转换后的端口」区分同一主机发起的多个并发连接。'
                     '因此关键字段是源 IP 地址和源端口号。'),
     'difficulty': '中等'},
    {'nodeId': 'cn-c06-n03', 'type': 'single',
     'prompt': '某内网主机 192.168.1.10 通过 NAPT 访问公网服务器，下列关于 NAPT 转换过程的叙述正确的是（　）。',
     'options': ['转换表项记录内网源 IP、源端口与转换后的公网 IP、端口的对应关系',
                 '转换表项只需记录内网源 IP 与公网 IP 的对应关系，端口保持不变',
                 'NAPT 只改写目的 IP 地址，不改写源 IP 地址',
                 'NAPT 要求内网每台主机都拥有独立的公网 IP 地址'],
     'answer': 0,
     'explanation': ('NAPT 在 NAT 基础上加入端口转换：出方向把「内网源 IP:源端口」改写为「公网 IP:新端口」并记录映射，'
                     '回方向依据映射把目的地址还原为内网主机。因此表项必须同时记录 IP 与端口，A 正确。'
                     '只记录 IP 会无法区分同一主机的多个连接；NAPT 需要改写源地址；内网主机共享公网 IP 正是 NAT 的目的。'),
     'difficulty': '中等'},
    {'nodeId': 'cn-c06-n04', 'type': 'single',
     'prompt': '把网络 192.168.1.0/24 等分为 4 个子网，则每个子网可分配给主机使用的地址数为（　）。',
     'options': ['62', '30', '64', '126'],
     'answer': 0,
     'explanation': ('192.168.1.0/24 等分为 4 个子网，需要再借 2 位作为子网号，新前缀为 /26，'
                     '每个子网主机位为 32−26=6 位，地址总数 2^6=64，扣除网络地址与广播地址后可用主机地址为 64−2=62。'
                     '故 A 正确。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c07-n03', 'type': 'single',
     'prompt': 'IPv4 组播（多播）地址所在的地址范围是（　）。',
     'options': ['224.0.0.0 ~ 239.255.255.255', '192.0.0.0 ~ 192.255.255.255',
                 '240.0.0.0 ~ 255.255.255.255', '10.0.0.0 ~ 10.255.255.255'],
     'answer': 0,
     'explanation': ('IPv4 把 224.0.0.0/4（即 224.0.0.0~239.255.255.255）划为组播地址（D 类地址），'
                     '一个组播地址标识一个组播组；192.0.0.0/24 等属于特殊用途地址，240.0.0.0/4 为保留实验地址（E 类），'
                     '10.0.0.0/8 是私有单播地址。故 A 正确。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c08-n01', 'type': 'single',
     'prompt': '传输层通过端口号实现多路复用与分用，下列关于端口号的叙述正确的是（　）。',
     'options': ['端口号长度为 16 位，范围是 0~65535',
                 '端口号长度为 8 位，范围是 0~255',
                 '端口号长度为 32 位，与 IP 地址等长',
                 '端口号只在传输层内部使用，不与 IP 地址一起标识连接'],
     'answer': 0,
     'explanation': ('TCP 与 UDP 首部中源端口和目的端口字段各为 16 位，因此端口号范围是 0~65535。'
                     '传输层用「IP 地址 + 端口号」标识一个端点（套接字），实现多路复用（多个应用共用网络层）与分用。'
                     '故 A 正确，其余选项的位宽和用途描述均错误。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c09-n01', 'type': 'single',
     'prompt': '在客户-服务器（C/S）模型中，服务器进程的典型工作方式是（　）。',
     'options': ['先启动并被动等待客户进程发起连接请求',
                 '主动向网络中所有主机周期性地发起连接',
                 '只在客户请求时才临时获得 IP 地址和端口',
                 '与客户进程完全对等，双方都可主动发起连接'],
     'answer': 0,
     'explanation': ('C/S 模型中服务器需要在客户请求到达之前处于运行状态，监听固定端口并被动等待连接；'
                     '客户进程主动发起请求。服务器通常拥有固定 IP 与端口，而不是临时获得；'
                     '双方对等、均可主动发起连接是 P2P 模型的特征。故 A 正确。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c09-n01', 'type': 'multiple',
     'prompt': '关于对等（P2P）网络模型的说法，正确的有（　）。',
     'options': ['每个节点既可以作为客户请求资源，也可以作为服务器提供资源',
                 'P2P 的可扩展性通常优于纯 C/S 模型，节点越多资源越丰富',
                 'P2P 网络完全不需要任何中心索引、Tracker 或引导节点',
                 'BitTorrent 中用 Tracker 帮助节点发现其他拥有同一文件的节点'],
     'answer': [0, 1, 3],
     'explanation': ('P2P 中节点对等，既请求也提供资源，A 正确；节点增多时总服务能力增加，可扩展性通常优于单点服务器，B 正确；'
                     '实际 P2P 系统往往需要 Tracker、DHT 或引导节点帮助初次发现资源，C 错误；'
                     'BitTorrent 的 Tracker 返回 peer 列表，属于混合模型的一部分，D 正确。正确选项为 A、B、D。'),
     'difficulty': '中等'},
    {'nodeId': 'cn-c09-n01', 'type': 'single',
     'prompt': '用户通过浏览器访问网站时，浏览器先向本地域名服务器查询域名对应的 IP 地址。该 DNS 查询过程所体现的网络应用模型是（　）。',
     'options': ['客户-服务器（C/S）模型', '纯 P2P 模型', '广播模型', '电路交换模型'],
     'answer': 0,
     'explanation': ('DNS 查询中浏览器作为客户向本地域名服务器（服务器）发起请求，本地域名服务器再按需要向根/顶级/权威服务器逐级查询，'
                     '整个过程是客户-服务器模型；P2P、广播、电路交换都不是 DNS 解析采用的模型。故 A 正确。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c10-n03', 'type': 'single',
     'prompt': '关于数字签名的实现方式，下列说法正确的是（　）。',
     'options': ['发送方用私钥对消息摘要进行签名，接收方用发送方公钥验证签名',
                 '发送方用公钥对消息摘要签名，接收方用私钥验证签名',
                 '发送方用对称密钥对消息加密，接收方用同一密钥解密即完成签名',
                 '数字签名只能保证消息的机密性，不能验证消息是否被篡改'],
     'answer': 0,
     'explanation': ('数字签名利用公钥密码体系：发送方先计算消息摘要，再用自己的私钥对摘要做签名运算；'
                     '接收方用发送方公钥解出摘要，并对收到的消息重新计算摘要进行比对。'
                     '私钥只有发送方持有，因此签名可验证来源且不可否认；对称密钥双方共享，无法提供不可否认性。'
                     '数字签名保证完整性与身份认证，机密性需额外加密。故 A 正确。'),
     'difficulty': '中等'},
    {'nodeId': 'cn-c10-n03', 'type': 'single',
     'prompt': '安全哈希函数 SHA-256 的输出摘要长度是（　）。',
     'options': ['256 位', '128 位', '160 位', '512 位'],
     'answer': 0,
     'explanation': ('SHA-256 属于 SHA-2 家族，输出固定为 256 位（32 字节）摘要；128 位是 MD5 的输出长度，'
                     '160 位是 SHA-1 的输出长度，512 位是 SHA-512 的输出长度。故 A 正确。'),
     'difficulty': '基础'},
    {'nodeId': 'cn-c01-n05', 'type': 'multiple',
     'prompt': '关于封装、解封装与协议数据单元（PDU），下列说法正确的有（　）。',
     'options': ['数据链路层的 PDU 称为帧，网络层的 PDU 称为分组（数据报），传输层中 TCP 的 PDU 称为报文段',
                 '封装在发送端自上而下进行，每层添加本层首部，数据链路层还要添加帧尾部（FCS）',
                 '解封装在接收端自下而上进行，逐层剥离首部并把剩余数据交给上层',
                 '路由器转发分组时会修改 TCP 端口号后重新封装'],
     'answer': [0, 1, 2],
     'explanation': ('各层 PDU 名称：物理层为比特、数据链路层为帧、网络层为分组（数据报）、传输层 TCP 为报文段、'
                     'UDP 为用户数据报，A 正确；封装自上而下逐层加首部（帧还有尾部 FCS），B 正确；'
                     '解封装自下而上逐层剥离首部，C 正确；路由器工作在网络层，只处理 IP 首部（如 TTL、校验和），'
                     '不解析也不修改 TCP 端口号，D 错误。正确选项为 A、B、C。'),
     'difficulty': '中等'},
    {'nodeId': 'cn-c08-n06', 'type': 'multiple',
     'prompt': '关于 TCP 滑动窗口与信道利用率的关系，下列说法正确的有（　）。',
     'options': ['发送窗口大小取拥塞窗口与接收窗口的较小值',
                 '当发送窗口足以覆盖时延带宽积时，链路利用率可接近 100%',
                 '时延带宽积等于链路带宽与往返时延 RTT 的乘积',
                 '接收窗口 rwnd 的大小由网络拥塞程度决定'],
     'answer': [0, 1, 2],
     'explanation': ('TCP 发送窗口 = min(cwnd, rwnd)，即受拥塞控制和接收方缓存共同限制，A 正确；'
                     '当窗口能覆盖 BDP=带宽×RTT 时，发送方可在等待确认期间持续发送，链路利用率接近 100%，B、C 正确；'
                     'rwnd 由接收方剩余缓存决定，与网络拥塞无关（拥塞由 cwnd 调节），D 错误。正确选项为 A、B、C。'),
     'difficulty': '中等'},
]


def next_index(node_id):
    used = []
    for path in (WORK / 'course-candidate.json', WORK / 'new-questions.json',
                 WORK / 'supplement-questions.json', OUT):
        if not path.exists():
            continue
        for question in load_json(path).get('questions') or []:
            if (question.get('nodeIds') or [None])[0] != node_id:
                continue
            tail = question['id'].rsplit('-q', 1)[-1]
            if tail.isdigit():
                used.append(int(tail))
    return (max(used) if used else 0) + 1


def main(argv=None):
    questions = []
    counters = {}
    for item in QUESTIONS:
        node_id = item['nodeId']
        counters.setdefault(node_id, next_index(node_id))
        question = {'id': node_id + '-q' + str(counters[node_id]),
                    'type': item['type'], 'prompt': item['prompt'], 'options': item.get('options'),
                    'answer': item.get('answer'), 'parts': item.get('parts'),
                    'explanation': item['explanation'], 'difficulty': item.get('difficulty', '中等'),
                    'nodeIds': [node_id], 'courseId': 'course-computer-network',
                    'sourceType': 'ai_original', 'licenseStatus': 'original',
                    'review': {'status': 'candidate_v2', 'method': 'r4-authored-supplement-awaiting-audit'}}
        counters[node_id] += 1
        check = structural_check(question)
        if not check.ok:
            raise SystemExit('authored supplement structural failure ' + question['id'] + ' ' + str(check.errors))
        questions.append(question)
    write_json(OUT, {'questions': questions})
    print('authored supplement:', len(questions), flush=True)
    chunk_files = []
    for index in range(0, len(questions), 6):
        path = WORK / 'batches' / ('authored-supplement-%02d.json' % (index // 6 + 1))
        write_json(path, {'questions': questions[index:index + 6]})
        chunk_files.append(path)
    def audit_chunk(pair):
        number, path = pair
        out = AUDIT_DIR / ('audit-v2-cn-r4-authsupp-%02d.json' % number)
        result = subprocess.run([PY, '-m', 'scripts.audit_questions_v2', '--source', 'custom', '--file', str(path),
                                 '--batch-size', '2', '--workers', '2', '--out', str(out)],
                                cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=5400)
        return path.name, result.returncode, result.stdout[-500:], result.stderr[-500:]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for name, code, stdout, stderr in pool.map(audit_chunk, list(enumerate(chunk_files, start=1))):
            print(name, 'exit', code, stdout.strip().splitlines()[-1] if stdout.strip() else '', flush=True)
            if code != 0:
                print(stderr, flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
