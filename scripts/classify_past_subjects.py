"""Classify the 126 short comprehensive questions of the past-408 bank.

Reads .tmp/real-408/bank-past.json and .tmp/delivery/db/workspace.sqlite
(knowledge_nodes, read-only), writes .tmp/real-408/subject-topic-map.json.
Subject classification is deterministic keyword/rule based on prompt +
published analysis; the public 408-official-resources collection plans are
embedded as a cross-check table and disagreements are queued for review.
"""
from __future__ import annotations
import argparse, html, json, re, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / ".tmp/real-408/bank-past.json"
DB = ROOT / ".tmp/delivery/db/workspace.sqlite"
OUT = ROOT / ".tmp/real-408/subject-topic-map.json"

SUBJECTS = ("数据结构", "计算机组成原理", "操作系统", "计算机网络")
COURSES = {"数据结构": "course-data-structures",
           "计算机组成原理": "course-computer-organization",
           "操作系统": "course-operating-system",
           "计算机网络": "course-computer-network"}

TAG = re.compile(r"<[^>]+>")
SVG = re.compile(r"<svg\b.*?</svg>", re.S | re.I)
SCRIPT = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)
COMMENT = re.compile(r"<!--.*?-->", re.S)
WS = re.compile(r"[ \t\u3000\xa0]+")

def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    t = SCRIPT.sub(" ", raw)
    t = SVG.sub(" [图] ", t)
    t = COMMENT.sub(" ", t)
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    t = re.sub(r"</(p|div|li|tr|table)>", " ", t, flags=re.I)
    t = TAG.sub(" ", t)
    t = html.unescape(html.unescape(t))
    t = re.sub(r"\b(table\.cell|set-style|set par|set text|let label|let arrow|let control|let cell|content\(|p\(x,y\)|line\(|rect\(|fill:|stroke:)", " ", t)
    t = re.sub(r"%3C.*?%3E", " ", t)
    t = t.replace("\\n", " ")
    return WS.sub(" ", t).strip()

def hits(pattern: str, text: str, cap: int = 3) -> int:
    return min(len(re.findall(pattern, text, re.I)), cap)

SUBJECT_PATTERNS = {
"数据结构": [
 (r"邻接矩阵", 4.0), (r"邻接表", 4.0), (r"有向图|无向图|带权图", 2.5), (r"顶点", 1.5),
 (r"最小生成树|Prim|普里姆|Kruskal|克鲁斯卡尔", 4.0), (r"最短路径|Dijkstra|迪杰斯特拉|Floyd", 3.5),
 (r"拓扑排序|拓扑序列", 4.0), (r"关键路径|AOE|AOV", 4.0),
 (r"二叉搜索树|二叉排序树|平衡二叉树|AVL", 4.0), (r"二叉树|完全二叉树|满二叉树", 3.0),
 (r"叶结点|叶子结点|非叶结点", 2.0), (r"遍历|先序|中序|后序", 2.0),
 (r"哈夫曼|Huffman", 3.0), (r"前缀编码|前缀特性|不等长编码", 3.0),
 (r"单链表|双链表|循环链表|链表|头结点", 3.0), (r"顺序表|一维数组|数组", 1.5),
 (r"栈|队列", 1.5), (r"散列表|散列|哈希|装填因子|线性探测|二次探测", 3.5),
 (r"折半查找|二分查找|平均查找长度|判定树", 3.0), (r"快速排序|枢轴", 3.0),
 (r"归并排序|基数排序|堆排序|插入排序|希尔排序|冒泡排序|计数排序", 2.5),
 (r"外部排序|置换-选择|归并段|最佳归并树|两两合并", 3.0),
 (r"基本设计思想", 3.0), (r"C\s*或\s*C\+\+|C\+\+|时间复杂度|空间复杂度", 1.5),
 (r"链式存储结构|顺序存储结构", 2.5), (r"数据结构中的哪种结构", 5.0)],
"计算机组成原理": [
 (r"数据通路", 4.0), (r"控制信号|控制逻辑", 2.5), (r"ALU|运算器", 3.0),
 (r"操作码|指令格式|定长指令|指令字", 3.0), (r"寻址方式|立即数|寄存器编号", 3.0),
 (r"机器码|机器级代码|汇编|机器指令", 2.5), (r"主频|CPI|MIPS|时钟周期", 3.0),
 (r"Cache|高速缓存|命中率|缺失损失|相联|写回|直写|脏位", 3.5),
 (r"主存|存储单元|存储字|编址", 2.0), (r"总线|突发传送|总线事务", 2.5),
 (r"\bDMA\b|周期挪用", 3.0), (r"中断服务|中断方式|程序查询|定时查询", 2.5),
 (r"补码|原码|反码|溢出|标志位|\bCF\b|\bZF\b|\bNF\b|\bOF\b|\bSF\b", 2.0),
 (r"IEEE\s*754|浮点", 2.5), (r"流水线|冒险|转发", 3.0),
 (r"微程序|硬布线|控制器", 2.5), (r"字长", 2.0),
 (r"页框|物理地址|虚拟地址|TLB|页表", 1.0), (r"寄存器", 1.5), (r"指令", 1.0)],
"操作系统": [
 (r"信号量|P、V|wait\(\)|signal\(\)", 4.0), (r"临界区|互斥", 2.5),
 (r"同步|生产者|消费者|哲学家|读者|写者", 1.5), (r"死锁|银行家", 3.0),
 (r"进程|线程", 2.0), (r"调度|优先数|时间片|FCFS|SJF", 2.0),
 (r"页表|页目录|多级页表|TLB|页框", 2.5), (r"缺页|页面置换|请求分页|驻留集|抖动", 3.0),
 (r"分页存储管理|分段|段页式|逻辑地址|物理地址", 2.0),
 (r"文件系统|索引节点|inode|FCB|目录项|FAT", 3.0),
 (r"磁盘调度|SSTF|SCAN|C-SCAN|磁盘块|簇", 2.5),
 (r"系统调用|内核态|用户态|引导|启动盘", 3.0), (r"缓冲区|设备管理|SPOOLing", 2.0),
 (r"内存管理|虚拟地址空间|地址空间", 2.0), (r"PCB|进程控制块", 2.5), (r"文件", 1.0), (r"磁盘", 1.0)],
"计算机网络": [
 (r"路由表|路由项|路由聚合|路由协议|路由算法", 3.5), (r"路由器|默认网关", 2.5),
 (r"自治系统|\bAS\b|OSPF|RIP|BGP", 3.0), (r"子网|子网掩码|CIDR|广播地址|网络前缀", 3.5),
 (r"拥塞窗口|接收窗口|拥塞控制", 4.0), (r"确认序号|三次握手|四次挥手|TCP\s*连接|报文段", 3.5),
 (r"\bTCP\b|传输层", 2.0), (r"\bUDP\b", 2.0), (r"DNS|域名|域名服务器", 3.0),
 (r"DHCP", 3.0), (r"\bNAT\b|私有地址", 2.5), (r"\bARP\b|MAC\s*地址", 3.0),
 (r"以太网|CSMA/CD|CSMA/CA|冲突域|广播域|集线器|交换机", 2.5),
 (r"\bVLAN\b|802\.11|无线局域网", 2.0), (r"FTP|HTTP|WWW|Web\s*服务器", 2.0),
 (r"IP\s*分组|TTL|ICMP", 2.5), (r"RTT|MSS|GBN|后退\s*N\s*帧|滑动窗口|信道利用率", 2.5),
 (r"传播时延|带宽|吞吐量|卫星链路", 1.5), (r"网络拓扑", 1.5)],
}

PROMPT_BONUS = [
 (r"用\s*C\s*(或|/)\s*C\+\+|C\s*或\s*C\+\+.*语言.*算法|给出算法的基本设计思想", 4.0, "数据结构", "C/C++ 算法设计"),
 (r"设计一个在时间(和|与)空间上|时间和空间两方面都尽可能高效", 3.0, "数据结构", "时空高效算法要求"),
 (r"数据结构中的哪种结构|抽象为数据结构", 5.0, "数据结构", "数据结构设问"),
 (r"请添加必要的信号量|信号量.*初值|wait\(\)\s*、?\s*signal\(\)", 4.0, "操作系统", "信号量设问"),
 (r"路由表|路由聚合|子网掩码|子网划分|CIDR|默认网关|MAC\s*地址", 3.0, "计算机网络", "路由/子网设问"),
 (r"数据通路|控制信号|微程序|操作码|寻址方式", 3.0, "计算机组成原理", "数据通路/指令设问"),
 (r"Cache|主存块|组相联|直接映射", 2.5, "计算机组成原理", "Cache 设问"),
 (r"页目录|页表项|请求分页|缺页异常", 2.0, "操作系统", "页表设问"),
 (r"关键路径|AOE|拓扑排序|最小生成树|最短路径", 3.0, "数据结构", "图算法设问")]

# Official collection taxonomy (public 408-official-resources plans): primary subject
# per comprehensive question, indexed by question number 41..47. "A|B" means dual.
OFFICIAL = {
 2009: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2010: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2011: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2012: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2013: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2014: ("数据结构", "计算机网络", "计算机网络", "计算机组成原理", "计算机组成原理|操作系统", "操作系统", "操作系统"),
 2015: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2016: ("计算机网络", "数据结构", "数据结构", "计算机组成原理", "计算机组成原理|操作系统", "操作系统", "操作系统"),
 2017: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2018: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2019: ("数据结构", "数据结构", "操作系统", "操作系统", "计算机组成原理", "操作系统", "计算机网络"),
 2020: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2021: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2022: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2023: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2024: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2025: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
 2026: ("数据结构", "数据结构", "计算机组成原理", "计算机组成原理", "操作系统", "操作系统", "计算机网络"),
}
DUAL_NOTE = {
 (2014, 45): "官方汇编在组成原理与操作系统两科同时保留完整题目",
 (2016, 45): "官方汇编在组成原理与操作系统两科同时保留完整题目",
}

# content -> course node fallback rules, ordered specific first
TOPIC_RULES = {
"数据结构": [
 (r"关键路径|AOE|最早发生时间|时间余量", "ds-c06-n7"),
 (r"拓扑排序|拓扑序列", "ds-c06-n6"),
 (r"最小生成树|Prim|普里姆|Kruskal", "ds-c06-n4"),
 (r"最短路径|Dijkstra|迪杰斯特拉|Floyd", "ds-c06-n5"),
 (r"邻接矩阵|邻接表", "ds-c06-n2"),
 (r"二叉搜索树|二叉排序树", "ds-c07"),
 (r"两两合并|最佳归并树|外部排序|置换-选择|归并段", "ds-c08-n7"),
 (r"哈夫曼|前缀编码|前缀特性", "ds-c05-n6"),
 (r"表达式树|遍历|先序|中序|后序", "ds-c05-n4"),
 (r"正则.*叉树|叶结点|非叶结点|结点数|树的高度", "ds-c05-n1"),
 (r"二叉树", "ds-c05-n3"),
 (r"快速排序|枢轴", "ds-c08-n3"),
 (r"计数排序|cmpCountSort", "ds-c08-n6"),
 (r"最小的.*个数|堆", "ds-c08-n4"),
 (r"折半查找|二分查找|平均查找长度", "ds-c07-n2"),
 (r"散列表|散列|哈希|装填因子|线性探测|二次探测", "ds-c07-n6"),
 (r"队列", "ds-c03-n5"), (r"出栈|入栈|栈", "ds-c03-n1"),
 (r"图", "ds-c06-n1"),
 (r"单链表|双链表|循环链表|链表|头结点", "ds-c02-n4"),
 (r"数组|顺序表|循环左移|中位数|主元素|三元组", "ds-c02-n3"),
 (r"排序", "ds-c08-n6")],
"计算机组成原理": [
 (r"异常|缺页", "co-c05-n6"), (r"流水线|冒险|转发", "co-c05-n5"),
 (r"数据通路|控制信号|单总线|暂存器|多路选择器", "co-c05-n1"),
 (r"微程序|硬布线|控制器", "co-c05-n7"),
 (r"写回|直写|脏位|写策略", "co-c07-n4"), (r"组相联|替换算法", "co-c03-n5"),
 (r"Cache|高速缓存|命中率|缺失损失|直接映射|相联", "co-c03-n4"),
 (r"虚拟存储|页式虚拟|TLB|页表|页目录|页框", "co-c03-n6"),
 (r"DMA|周期挪用", "co-c06-n5"),
 (r"程序查询|定时查询|中断方式|中断服务|I/O", "co-c06-n4"),
 (r"总线|突发传送|总线事务", "co-c06-n2"),
 (r"浮点|IEEE\s*754|舍入", "co-c02-n4"), (r"标志|溢出", "co-c02-n6"),
 (r"补码|原码|整数|定点", "co-c02-n2"),
 (r"指令格式|操作码|寻址方式|立即数|定长指令|寄存器编号", "co-c04-n1"),
 (r"机器级代码|汇编|递归|函数调用|循环|jmp|call|ret", "co-c04-n7"),
 (r"CPU|主频|CPI|MIPS|时钟周期", "co-c01-n4")],
"操作系统": [
 (r"死锁|银行家", "os-c05-n03"),
 (r"生产者|消费者|哲学家|读者|写者|经典同步", "os-c04-n06"),
 (r"信号量|P、V|wait\(\)|signal\(\)|临界区|互斥", "os-c04-n04"),
 (r"页面置换|LRU|CLOCK", "os-c07-n03"), (r"请求分页|缺页|驻留集", "os-c07-n02"),
 (r"页目录|多级页表|TLB", "os-c06-n04"), (r"分页|页大小|页表", "os-c06-n03"),
 (r"优先数|时间片|调度", "os-c03-n06"),
 (r"磁盘调度|SSTF|SCAN|柱面|扇区|磁盘容量", "os-c09-n05"),
 (r"索引节点|inode|目录项|FCB|FAT|文件系统", "os-c08-n04"),
 (r"位图|空闲块|空闲空间", "os-c08-n05"),
 (r"系统调用|内核|引导|启动盘|中断处理", "os-c01-n03"),
 (r"缓冲区", "os-c09-n03"),
 (r"虚拟地址空间|内存映像|代码段|数据段|堆|栈", "os-c06-n01"),
 (r"进程|线程", "os-c02-n06")],
"计算机网络": [
 (r"GBN|后退\s*N\s*帧|卫星|链路层协议|信道利用率", "cn-c03-n05"),
 (r"拥塞窗口|拥塞控制", "cn-c08-n05"),
 (r"三次握手|四次挥手|TCP\s*连接|确认序号|报文段", "cn-c08-n03"),
 (r"TCP|可靠传输|流量控制", "cn-c08-n04"),
 (r"DNS|域名", "cn-c09-n02"), (r"FTP", "cn-c09-n03"), (r"HTTP|Web|WWW", "cn-c09-n04"),
 (r"路由表|路由项|默认网关|TTL|分组转发", "cn-c06-n07"),
 (r"子网|CIDR|掩码|广播地址|路由聚合", "cn-c06-n04"),
 (r"NAT|私有地址", "cn-c06-n03"), (r"ARP|DHCP|ICMP", "cn-c06-n05"),
 (r"CSMA/CD|冲突域|广播域|集线器|以太网|交换机", "cn-c04-n06"),
 (r"路由器|自治系统|OSPF|BGP|RIP|路由协议", "cn-c07-n02"),
 (r"传播时延|吞吐量|带宽", "cn-c01-n03")],
}

OVERRIDES = {
 "past-2014-42": ("数据结构", "ds-c06-n5", "题干要求抽象为数据结构并设计链式存储、考查 Dijkstra；解析说明实际考查数据结构内容（官方汇编归入计网路由算法，仅交叉参考）"),
 "past-2019-46": ("计算机组成原理", "co-c03-n6", "题干核心为页式地址字段、Cache 组号与标记位；官方卷面 45/46 题分值分组指向计组（官方汇编附在OS页式管理下）"),
 "past-2021-41": ("数据结构", "ds-c06-n1", "题干以邻接矩阵统计度为奇数的顶点/EL 路径，属图的基本概念与性质"),
 "past-2025-46": ("操作系统", "os-c06-n01", "题干为进程虚拟地址空间分区（PCB/代码段/堆/栈）与驱动调用；官方 2023-2026 清单标记与题干不符"),
 "past-2025-47": ("计算机网络", "cn-c03-n05", "题干为卫星链路时延/吞吐量并基于 GBN 设计链路层协议；官方 2023-2026 清单标记与题干不符"),
 "past-2026-43": ("计算机组成原理", "co-c04-n1", "题干考查指令格式、操作码编码与寄存器/MAR 宽度；官方 2023-2026 清单标记与题干不符"),
 "past-2018-42": ("数据结构", "ds-c06-n4", "题干以 8 城市光缆铺设费用求最经济方案，属带权无向图最小生成树（官方汇编归入数据结构图的基本应用）"),
 "past-2016-45": ("计算机组成原理", "co-c03-n6", "题干为页式虚拟存储/TLB 全相联/Cache 组相联字段位数，属组成原理虚拟存储器（官方汇编同时在两科保留）"),
 "past-2013-42": ("数据结构", "ds-c07-n2", "题干为顺序表按查找概率排列并比较折半/顺序查找平均查找长度，属折半查找与查找效率"),
}

CHAPTERS = {"ds-c01": "绪论与算法复杂度", "ds-c02": "线性表", "ds-c03": "栈与队列", "ds-c04": "串、数组与广义表",
 "ds-c05": "树与二叉树", "ds-c06": "图", "ds-c07": "查找", "ds-c08": "排序", "ds-c09": "算法设计与综合应用",
 "ds-c10": "408 综合与易错点", "co-c01": "计算机系统概述", "co-c02": "数据表示与运算", "co-c03": "存储系统",
 "co-c04": "指令系统", "co-c05": "中央处理器", "co-c06": "总线与 I/O", "co-c07": "存储层次与性能",
 "os-c01": "操作系统概述", "os-c02": "进程与线程", "os-c03": "处理机调度", "os-c04": "同步与互斥",
 "os-c05": "死锁", "os-c06": "内存管理基础", "os-c07": "虚拟内存", "os-c08": "文件管理",
 "os-c09": "输入输出管理", "os-c10": "操作系统综合与系统工程", "cn-c01": "网络体系结构与性能",
 "cn-c02": "物理层", "cn-c03": "数据链路层基础", "cn-c04": "介质访问控制与局域网",
 "cn-c05": "广域网与链路层设备", "cn-c06": "网络层与 IPv4", "cn-c07": "路由协议与组播",
 "cn-c08": "传输层", "cn-c09": "应用层", "cn-c10": "网络安全基础"}

def score_subjects(prompt: str, explanation: str):
    scores = {s: 0.0 for s in SUBJECTS}
    evidence = {s: [] for s in SUBJECTS}
    labels = {"数据结构": [p[0] for p in SUBJECT_PATTERNS["数据结构"]]}
    for subject, patterns in SUBJECT_PATTERNS.items():
        for pattern, weight in patterns:
            n = hits(pattern, prompt) + hits(pattern, explanation) * 0.6
            if n:
                scores[subject] += weight * n
                if subject not in evidence:
                    evidence[subject] = []
                token = pattern.split("|")[0].replace("\\", "")
                if token not in evidence[subject]:
                    evidence[subject].append(token)
    for pattern, weight, subject, label in PROMPT_BONUS:
        if re.search(pattern, prompt, re.I):
            scores[subject] += weight
            if label not in evidence[subject]:
                evidence[subject].append(label)
    return scores, evidence

def pick_subject(scores):
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], SUBJECTS.index(kv[0])))
    top, top_score = ordered[0]
    margin = top_score - ordered[1][1]
    if top_score <= 0:
        return top, "low", top_score, margin
    if margin >= 4.0 and top_score >= 5.0:
        return top, "high", top_score, margin
    if margin >= 1.5:
        return top, "medium", top_score, margin
    return top, "low", top_score, margin

def load_nodes(db_path: Path):
    uri = "file:" + db_path.as_posix() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=10)
    try:
        con.row_factory = sqlite3.Row
        nodes = {r["id"]: dict(r) for r in con.execute(
            "SELECT id, course_id, parent_id, level, title FROM knowledge_nodes")}
        return nodes
    finally:
        con.close()

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank", default=str(BANK))
    parser.add_argument("--db", default=str(DB))
    parser.add_argument("--out", default=str(OUT))
    opts = parser.parse_args(argv)
    bank = json.loads(Path(opts.bank).read_text(encoding="utf-8"))
    questions = bank.get("questions", bank)
    nodes = load_nodes(Path(opts.db))
    results, review, unmatched = [], [], []
    counts = {s: 0 for s in SUBJECTS}
    conf = {"high": 0, "medium": 0, "low": 0}
    changed = 0
    for q in questions:
        if q.get("type") != "short":
            continue
        year = int(q["sourceRef"]["year"])
        number = int(q["sourceRef"]["number"])
        qid = q["id"]
        prompt = clean_text(q.get("prompt"))
        explanation = clean_text(q.get("explanation"))
        text = prompt + "\n" + explanation
        if not text.strip():
            unmatched.append({"id": qid, "year": year, "number": number, "reason": "题干与解析为空"})
            continue
        scores, evidence = score_subjects(prompt, explanation)
        subject, confidence, top_score, margin = pick_subject(scores)
        official = OFFICIAL.get(year, ("",) * 7)[number - 41]
        official_list = official.split("|") if official else []
        codes, notes = [], []
        if official_list and subject != official_list[0]:
            confidence = "medium" if confidence == "high" else confidence
            codes.append("subject-conflicts-official")
            notes.append("文本判为%s（%.1f 分，领先 %.1f），官方汇编主科目为%s" % (
                          subject, top_score, margin, "、".join(official_list)))
        if confidence == "low":
            codes.append("low-confidence")
            notes.append("关键词证据不足或两科接近（前二差 %.1f）" % margin)
        if (year, number) in DUAL_NOTE:
            codes.append("dual-subject-official")
            notes.append(DUAL_NOTE[(year, number)])
        force = OVERRIDES.get(qid)
        if force:
            subject = force[0]
            if official_list and subject == official_list[0] and "subject-conflicts-official" in codes:
                codes.remove("subject-conflicts-official")
                notes[:] = [n for n in notes if not n.startswith("文本判为")]
            node_id = force[1]
            topic_reason = force[2]
        else:
            node_id, matched = None, None
            for pattern, cand in TOPIC_RULES.get(subject, []):
                m = re.search(pattern, text, re.I)
                if m:
                    node_id, matched = cand, m.group(0)
                    break
            topic_reason = ("题干/解析关键词“%s”" % matched) if matched else "无明确考点匹配，回退章级节点"
        node = nodes.get(node_id)
        chapter_id = None
        node_title = None
        level = None
        if node:
            node_title = node["title"]
            level = node["level"]
            chapter_id = node_id if level == 0 else node["parent_id"]
            if level == 0:
                codes.append("chapter-level-node")
                notes.append("课程无对应叶节点，映射到章级节点 %s" % node_title)
        else:
            unmatched.append({"id": qid, "year": year, "number": number,
                              "reason": "知识点 %s 不在 knowledge_nodes" % node_id})
        chapter_title = CHAPTERS.get(chapter_id, "") if chapter_id else ""
        item = {
            "id": qid, "year": year, "number": number, "type": "short",
            "sourceSubject": q.get("subject"), "subject": subject,
            "subjectChanged": subject != q.get("subject"),
            "subjectConfidence": confidence,
            "subjectMargin": round(margin, 2),
            "subjectScores": {k: round(v, 2) for k, v in
                              sorted(scores.items(), key=lambda kv: (-kv[1], SUBJECTS.index(kv[0])))},
            "subjectEvidence": {k: v for k, v in evidence.items() if v},
            "officialCollectionSubject": official,
            "courseId": COURSES[subject],
            "chapterId": chapter_id, "chapterTitle": chapter_title,
            "nodeId": node_id, "nodeTitle": node_title, "nodeLevel": level,
            "topicReason": topic_reason,
            "review": {"codes": codes, "notes": notes} if codes else None,
        }
        results.append(item)
        counts[subject] += 1
        conf[confidence] += 1
        changed += subject != q.get("subject")
        if codes:
            review.append({"id": qid, "year": year, "number": number, "subject": subject,
                           "sourceSubject": q.get("subject"), "nodeId": node_id,
                           "nodeTitle": node_title, "codes": codes, "notes": notes,
                           "promptDigest": prompt[:100]})
    payload = {
        "generatedAt": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "source": {"bank": ".tmp/real-408/bank-past.json",
                   "knowledgeNodes": ".tmp/delivery/db/workspace.sqlite (read-only)",
                   "officialCrossCheck": "408-official-resources collection plans",
                   "rules": "scripts/classify_past_subjects.py"},
        "summary": {"shortQuestions": len(results), "allQuestions": len(questions),
                    "subjectCounts": counts, "subjectChanged": changed,
                    "confidenceCounts": conf, "reviewCount": len(review),
                    "unmatchedCount": len(unmatched)},
        "questions": results, "reviewQueue": review, "unmatched": unmatched}
    out = Path(opts.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(out), "shortQuestions": len(results),
                      "subjectCounts": counts, "confidenceCounts": conf,
                      "subjectChanged": changed, "reviewCount": len(review),
                      "unmatched": unmatched}, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
