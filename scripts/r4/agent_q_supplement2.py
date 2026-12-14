"""Second-round supplements: four multiple-choice replacements for nodes whose open-ended short
questions were rejected by the v2 audit as ambiguous (independent solve flagged freedom of
formulation). Multiple choice with exactly grounded options passed reliably in this run.
"""
from __future__ import annotations

QUESTIONS = [
    {'slot': 'ag-c01-n03#5', 'type': 'multiple',
     'prompt': '某客服 Agent 的候选流程是“检索文档 → 生成建议回复 → 发送邮件”。从动作风险与落地顺序看，'
               '下列说法正确的有：',
     'options': [
         '检索文档属于只读动作，失败代价低，适合最先开放',
         '生成建议回复不改变外部状态，可在只读能力验证后开放',
         '发送邮件属于对外发送、不易撤回，应在人工确认后执行',
         '该流程无需任何风险分级，三个步骤可以直接同时上线',
     ],
     'answer': [0, 1, 2],
     'explanation': '正确选项为 A、B、C：只读先行的原因是失败可回滚；内部生成不改变外部状态；'
                    '外发邮件不可逆，需要人工确认与幂等控制。D 错误，忽略风险分级会让最危险的一步'
                    '缺乏保护，出错后难以补救。',
     'difficulty': '中等'},
    {'slot': 'ag-c03-n03#5', 'type': 'multiple',
     'prompt': '关于 Agent 的工具选择与参数校验，下列说法正确的有：',
     'options': [
         '多个工具功能重叠时，应合并或写明各自的使用条件以减少误选',
         '参数校验应包含结构校验（必填、类型、枚举）',
         '参数校验还应包含权限校验，确认当前用户可操作该资源',
         '只要模型自信地给出了参数，宿主就不再需要校验',
     ],
     'answer': [0, 1, 2],
     'explanation': '正确选项为 A、B、C：减少候选歧义、结构校验、权限校验是三层基本做法。'
                    'D 错误：模型自信不等于参数合法，宿主校验是执行前的硬约束；'
                    '缺少校验会让越权或非法参数直接生效。',
     'difficulty': '中等'},
    {'slot': 'ag-c08-n02#5', 'type': 'multiple',
     'prompt': '关于 Agent 的轨迹（trace）评估，下列说法正确的有：',
     'options': [
         '轨迹应记录每步的动作、参数摘要与工具返回状态',
         '轨迹应记录终止原因，以区分正常完成与预算耗尽',
         '无进展轮次占比可用于定位重复动作与循环设计问题',
         '轨迹只记录最终输出即可，中间步骤无关紧要',
     ],
     'answer': [0, 1, 2],
     'explanation': '正确选项为 A、B、C：动作与观察、终止原因、无进展轮次占比都是轨迹评估的核心信息。'
                    'D 错误：没有中间步骤就无法归因与复现，只剩最终输出时只能猜测失败原因。',
     'difficulty': '中等'},
    {'slot': 'ag-c09-n06#6', 'type': 'multiple',
     'prompt': '关于“用本地 mock 工具搭建最小 Agent 循环”的综合实践，下列说法正确的有：',
     'options': [
         '工具应使用本地 mock 实现，数据由自己构造且可复核',
         '评测任务应有固定输入与可判定的验收标准',
         '两版实现应在同一评测集上各运行多次，再比较成功率、步数与成本',
         '为了显示效果，可以编造线上部署与压测结果',
     ],
     'answer': [0, 1, 2],
     'explanation': '正确选项为 A、B、C：mock 工具保证安全与可复核，固定任务与判定标准保证可比，'
                    '多次运行取分布才能区分真实改进与随机波动。D 属于明确禁止的虚构内容。',
     'difficulty': '中等'},
]
