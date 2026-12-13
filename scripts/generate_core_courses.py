"""Generate the three remaining 408 core courses with the audited pipeline.

Each course uses the same per-chapter node generation, per-node question generation,
independent solving and approval gate as the data-structures sample. Only approved
questions are published. Content is original; sources are metadata/reference only.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import scripts.generate_course_content as gen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'courses'

COURSES = {
    'co': {
        'name': '计算机组成原理',
        'code': 'co',
        'id': 'course-computer-organization',
        'description': '面向 408 与计算机专业本科的计算机组成原理课程：数据表示、运算器、存储层次、指令系统、CPU、总线与 I/O、性能分析。',
        'outline': ('src-co-public-outline', 'MIT OCW 6.004 Computation Structures（公开课程大纲参考）',
                    'https://ocw.mit.edu/courses/6-004-computation-structures-spring-2017/'),
        'chapters': [
            ('co-c01', '计算机系统概述', ['计算机系统层次结构', '冯·诺依曼结构与存储程序', '计算机性能指标', 'CPI 与 MIPS', 'Amdahl 定律', '计算机发展与应用']),
            ('co-c02', '数据表示与运算', ['进位计数制与转换', '定点数表示与范围', 'IEEE 754 浮点数', '浮点运算与舍入', '算术逻辑单元 ALU', '溢出与标志位']),
            ('co-c03', '存储系统', ['存储器分类与层次', 'SRAM 与 DRAM', '主存容量与地址映射', 'Cache 直接映射', 'Cache 组相联与替换', '虚拟存储器与 TLB']),
            ('co-c04', '指令系统', ['指令格式与寻址', '常见寻址方式', 'CISC 与 RISC', '指令周期', '汇编与机器级程序', '指令系统设计约束']),
            ('co-c05', '中央处理器', ['CPU 组成与数据通路', '单周期 CPU', '多周期 CPU', '流水线基本原理', '流水线冒险', '异常与中断']),
            ('co-c06', '总线与 I/O', ['总线结构与仲裁', '总线定时与带宽', 'I/O 接口', '程序查询与中断', 'DMA 方式', 'I/O 性能分析']),
            ('co-c07', '存储层次与性能', ['局部性原理', 'Cache 命中率与平均访问时间', '多级 Cache', '写策略与一致性', '存储层次综合计算', '性能优化案例']),
            ('co-c08', '指令级并行与优化', ['指令流水线调度', '数据相关与前递', '分支预测', '超标量与多发射', '编译器优化', '并行性能评估']),
            ('co-c09', '综合计算与设计', ['浮点表示综合', 'Cache 综合计算', '流水线综合计算', '总线与 I/O 综合', '指令格式设计', '硬件设计题答题结构']),
            ('co-c10', '408 综合与易错点', ['数据表示易错点', '存储系统易错点', 'CPU 易错点', 'I/O 易错点', '真题考点映射', '高频误区与检查清单']),
        ],
    },
    'os': {
        'name': '操作系统',
        'code': 'os',
        'id': 'course-operating-system',
        'description': '面向 408 与计算机专业本科的操作系统课程：进程线程、调度、同步、死锁、内存管理、虚拟内存、文件系统与 I/O。',
        'outline': ('src-os-public-outline', 'Operating Systems: Three Easy Pieces（公开教材参考）',
                    'https://pages.cs.wisc.edu/~remzi/OSTEP/'),
        'chapters': [
            ('os-c01', '操作系统概述', ['操作系统概念与功能', '内核态与用户态', '系统调用与中断', '操作系统结构', '虚拟机与容器', '操作系统发展']),
            ('os-c02', '进程与线程', ['进程概念与状态', '进程控制块 PCB', '进程创建与终止', '线程与线程模型', '上下文切换', '进程通信']),
            ('os-c03', '处理机调度', ['调度层次与目标', '先来先服务与短作业优先', '优先级与时间片轮转', '多级反馈队列', '实时调度', '调度性能计算']),
            ('os-c04', '同步与互斥', ['临界区与互斥', 'Peterson 算法', '信号量与 PV 操作', '管程与条件变量', '生产者-消费者', '读者-写者与哲学家']),
            ('os-c05', '死锁', ['死锁必要条件', '资源分配图', '死锁预防', '死锁避免与银行家算法', '死锁检测与恢复', '死锁综合判断']),
            ('os-c06', '内存管理', ['地址空间与重定位', '连续分配与分页', '页表与多级页表', '分段与段页式', '内存分配算法', '内存保护与共享']),
            ('os-c07', '虚拟内存', ['虚拟内存概念', '缺页异常与页面置换', 'FIFO/LRU/OPT', '工作集与抖动', '页面分配策略', '虚拟内存综合计算']),
            ('os-c08', '文件系统', ['文件与目录', '文件分配方式', '空闲空间管理', 'inode 与索引结构', '文件系统一致性', '磁盘调度']),
            ('os-c09', 'I/O 与综合', ['I/O 硬件与软件层次', '中断与 DMA', '缓冲与设备管理', '磁盘性能计算', '操作系统综合题', '并发与性能分析']),
            ('os-c10', '408 综合与易错点', ['进程线程易错点', '调度同步易错点', '内存易错点', '文件 I/O 易错点', '真题考点映射', '高频误区与检查清单']),
        ],
    },
    'cn': {
        'name': '计算机网络',
        'code': 'cn',
        'id': 'course-computer-network',
        'description': '面向 408 与计算机专业本科的计算机网络课程：体系结构、物理层、数据链路、网络层、传输层、应用层与网络安全。',
        'outline': ('src-cn-public-outline', 'MIT OCW 6.033 Computer System Engineering（公开课程大纲参考）',
                    'https://ocw.mit.edu/courses/6-033-computer-system-engineering-spring-2018/'),
        'chapters': [
            ('cn-c01', '网络体系结构', ['计算机网络概念与组成', 'OSI 七层模型', 'TCP/IP 体系结构', '封装与解封装', '时延与带宽', '网络性能计算']),
            ('cn-c02', '物理层', ['数据通信基础', '奈奎斯特与香农定理', '编码与调制', '传输介质', '信道复用', '物理层设备']),
            ('cn-c03', '数据链路层', ['差错检测与 CRC', '停止等待协议', '滑动窗口与后退 N 帧', '选择重传', 'MAC 与 CSMA/CD', '以太网与交换机']),
            ('cn-c04', '网络层', ['IPv4 地址与子网划分', 'IP 分组与分片', '路由算法与 RIP', 'OSPF 与 BGP', 'NAT 与 ICMP', 'IPv6']),
            ('cn-c05', '传输层', ['UDP 与 TCP', 'TCP 连接管理', 'TCP 可靠传输', 'TCP 流量控制', 'TCP 拥塞控制', '传输层综合计算']),
            ('cn-c06', '应用层', ['DNS', 'HTTP 与 HTTPS', 'FTP 与电子邮件', 'DHCP', 'CDN 与代理', '应用层协议分析']),
            ('cn-c07', '网络安全', ['对称与非对称加密', '数字签名与证书', 'TLS 握手', '防火墙与 IDS', '常见攻击', '安全综合分析']),
            ('cn-c08', '无线与移动网络', ['无线局域网', 'CSMA/CA', '移动 IP', '蜂窝网络基础', '无线安全', '无线综合题']),
            ('cn-c09', '网络设备与综合', ['集线器/交换机/路由器', 'VLAN 与 STP', '网络故障排查', '抓包分析', '综合组网计算', '网络设计题答题结构']),
            ('cn-c10', '408 综合与易错点', ['体系结构易错点', '链路层易错点', '网络层易错点', '传输层易错点', '真题考点映射', '高频误区与检查清单']),
        ],
    },
}


def configure(code):
    config = COURSES[code]
    gen.DEFAULT_MODEL = 'deepseek-v4.1-flash'
    gen.COURSE_CODE = code
    gen.COURSE_NAME = config['name']
    gen.COURSE_SUBJECT = config['name']
    gen.SOURCE_IDS = ['src-408-syllabus-review', config['outline'][0]]
    gen.COURSE_SOURCES = [
        {'id': 'src-408-syllabus-review', 'title': '2027 计算机学科专业基础考试大纲公开核对索引',
         'url': 'https://eze-root.github.io/408/resources/syllabus-review-2027/',
         'publisher': '第三方核对页（非官方原件）', 'licenseStatus': 'index_only', 'scope': 'metadata'},
        {'id': config['outline'][0], 'title': config['outline'][1], 'url': config['outline'][2],
         'publisher': '公开课程/教材页面', 'licenseStatus': 'reference_only', 'scope': 'metadata'},
    ]
    gen.CHAPTERS = config['chapters']
    gen.WORK = ROOT / '.tmp' / 'ai-content' / 'course' / code
    gen.COURSE = {'id': config['id'], 'name': config['name'], 'category': '计算机核心课程',
                  'description': config['description'], 'kind': 'platform_course',
                  'visibility': 'public', 'status': 'published',
                  'sourceRef': json.dumps({'syllabus': gen.SOURCE_IDS[0], 'outline': gen.SOURCE_IDS[1],
                                           'license': 'original'}, ensure_ascii=False)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course', default='', choices=['', 'co', 'os', 'cn'])
    parser.add_argument('--chapters', type=int, default=0, help='limit chapters for a sample run')
    options = parser.parse_args(argv)
    codes = [options.course] if options.course else ['co', 'os', 'cn']
    for code in codes:
        configure(code)
        chapters = gen.CHAPTERS[:options.chapters] if options.chapters else gen.CHAPTERS
        results = []
        for chapter_id, title, nodes in chapters:
            chapter = gen.build_chapter(chapter_id, title, nodes)
            results.append({'chapter': chapter['id'], 'approved': len(chapter['questions']),
                            'coverage': chapter.get('coverage')})
            print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        output = OUT / (COURSES[code]['id'].replace('course-', '') + '.json')
        payload = gen.merge(output)
        print(json.dumps({'course': payload['course']['id'], 'chapters': len(payload['chapters']),
                          'questions': len(payload['questions']), 'file': str(output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
