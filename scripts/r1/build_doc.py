
"""Render docs/redesign/第二轮整改/R1_隔离题修复记录.md from evidence data."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVID = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R4_证据' / 'r1-repair'
DOC = ROOT / 'docs' / 'redesign' / '第二轮整改' / 'R1_隔离题修复记录.md'
REPAIRS = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r1-repairs-408.json'
MERGED = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'audit-v2-repairs408-merged.json'
ORIGINAL = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'audit' / 'audit-v2-exam408.json'
TICK = '`'


def main():
    repairs = json.loads(REPAIRS.read_text(encoding='utf-8'))['questions']
    merged = json.loads(MERGED.read_text(encoding='utf-8'))
    records = {row['id']: row for row in merged['questions']}
    original = {row['id']: row for row in json.loads(ORIGINAL.read_text(encoding='utf-8'))['questions']}
    manifest = json.loads((EVID / 'repair_manifest.json').read_text(encoding='utf-8'))
    manifest_by_id = {item['id']: item for item in manifest['items']}
    unfixed = json.loads((EVID / 'unfixed_list.json').read_text(encoding='utf-8'))
    tokens = json.loads((EVID / 'token_usage.json').read_text(encoding='utf-8'))
    dbv = json.loads((EVID / 'db_verification.json').read_text(encoding='utf-8'))['summary']
    lines = []
    add = lines.append

    add('# R1 隔离题修复记录（408 专用拒题 · 第一批）')
    add('')
    add('日期：2026-12-13（Asia/Shanghai）　分支：remediation/r1-r6-20261213　未提交（不 commit / 不切分支 / 不 push）')
    add('')
    add('## 0. 结论摘要')
    add('')
    add('| 指标 | 数值 |')
    add('|---|---:|')
    add('| 入选修复候选 | %d 道 |' % merged['total'])
    add('| 真实 API v2 重审通过（approved） | **%d 道** |' % merged['approved'])
    add('| 重审仍拒绝（保持隔离） | %d 道 |' % merged['rejected'])
    add('| 自建隔离 DB 副本验证通过（版本/发布/gate/hash） | %d/%d |' % (dbv['verified'], dbv['approved'] + dbv['rejected']))
    add('| 真实 API 调用 / prompt / completion tokens | %d / %s / %s（金额供应商未返回：unknown） |'
        % (tokens['realCalls'], format(tokens['promptTokens'], ','), format(tokens['completionTokens'], ',')))
    add('')
    add('按科目（approved / 候选）：操作系统 11/11、计算机网络 11/11、计算机组成原理 11/11、数据结构 10/12。'
        'OS/CN 是现有已发布单选题较少的科目缺口，本批优先覆盖；数据结构已发布题相对充足，只补了 10 道代表性题。')
    add('')
    add('**声明**：本批审核全部为 AI 独立求解 + AI 语义/教学复核 + 可计算题参数化程序验证，**不声称任何人工审核**；'
        '未删除任何历史版本或隔离记录；未改 backend/**、frontend/**、tests/**、课程 JSON、exam408-generated.json、.env、.tmp/delivery。')
    add('')
    add('## 1. 数据来源与筛选原则')
    add('')
    add('- 拒题池：`backend/xueya/data/redesign/audit/audit-v2-exam408.json` 中 verdict=rejected 且 DB publication=quarantined 的 408 专用题（共 108 道；交付库副本快照核对仍为 quarantined）。')
    add('- 优先级：①操作系统、计算机网络（现有已发布单选题少）；②计组、数据结构；③可修复原因（答案错误/解析错误/结构缺项/可明确化歧义）优先；题意本身错误、一题多解无法收敛、与其他题近重复的不硬修。')
    add('- 修复原则：保留原题意与考点；同一 id；questionVersion + 1；答案、解析、选项、题干约定必须实质一致；'
        '不采用“只改一个字段打补丁”，解析按新答案完整重写；可计算题在 exam_verifiers 支持的题模上追加 verification 参数化校验（银行家、子网、页地址拆分、直接映像 Cache 字段、二维数组地址）。')
    add('- 重审：真实 DeepSeek API（mimo-v2.6-pro）v2 审核链，候选文件 r1-repairs-408.json，小批 2 题/次、2 并发、按内容哈希缓存；'
        'rejected 题按 failureReasons 二次修改后只重审对应 id。')
    add('')
    add('## 2. 修复清单（45 道候选，43 道 approved）')
    add('')
    add('| # | id | 科目 | 考点 | 原拒绝主因 | 修订要点 | verdict |')
    add('|---:|---|---|---|---|---|---|')
    for index, repair in enumerate(repairs, start=1):
        meta = manifest_by_id.get(repair['id'], {})
        record = records.get(repair['id'], {})
        reasons = (original.get(repair['id'], {}).get('failureReasons') or [])
        reason_short = (reasons[0][:60] + '…') if reasons else ''
        summary_text = (meta.get('summary') or '').replace('|', '/')
        verdict = record.get('verdict', 'missing')
        verdict_text = 'approved' if verdict == 'approved' else '**rejected**'
        add('| %d | %s | %s | %s | %s | %s | %s |'
            % (index, repair['id'], repair.get('subject'), repair.get('topic'),
               reason_short, summary_text, verdict_text))
    add('')
    add('完整逐题修订原因见 R4_证据/r1-repair/repair_manifest.json；逐题审核证据（结构/独立求解/语义复核/failureReasons）见 '
        'backend/xueya/data/redesign/audit/audit-v2-repairs408-merged.json。')
    add('')
    add('## 3. 仍拒绝与未修复清单')
    add('')
    add('### 3.1 已修复但重审仍未通过（2 道，保持隔离）')
    add('')
    add('| id | 科目 | 重审失败原因 | 处理 |')
    add('|---|---|---|---|')
    for question_id in unfixed['repairedRetriedStillRejected']:
        record = records.get(question_id, {})
        reason = '；'.join(record.get('failureReasons') or [])[:200].replace('|', '/')
        add('| %s | 数据结构 | %s | 两次改写/重审均被审核链模型误执行（栈模拟、快速排序划分模拟）卡住；内容已按教材核对，但**不标记 approved**，保持 quarantined 留待人工或换模型复核 |'
            % (question_id, reason))
    add('')
    add('### 3.2 本批未选入的拒题（63 道，保持隔离）')
    add('')
    add('未选原因分组（明细见 R4_证据/r1-repair/unfixed_list.json）：')
    add('')
    grouped = {}
    for item in unfixed['items']:
        if item['status'] != 'not-selected':
            continue
        grouped.setdefault(item['reason'], []).append(item['id'])
    for reason, ids in grouped.items():
        add('- **%s**（%d 道）：%s' % (reason, len(ids), '、'.join('`' + qid + '`' for qid in ids)))
    add('')
    add('说明：4 道 408 综合题（ai408-os-c01、ai408-os-c02、ai408-cn-c01、ai408-co-c01）属旧 10 分制综合题，'
        '需按 v2 蓝图槽位（13/10/10/13/8/7/9 分）重构后再审，不在本批单选修复范围。')
    add('')
    add('## 4. 真实 API 用量')
    add('')
    add('| 指标 | 数值 |')
    add('|---|---:|')
    add('| 模型 | %s |' % tokens['model'])
    add('| 真实调用数（solve + review） | %d |' % tokens['realCalls'])
    add('| prompt tokens | %s |' % format(tokens['promptTokens'], ','))
    add('| completion tokens | %s |' % format(tokens['completionTokens'], ','))
    add('| total tokens | %s |' % format(tokens['totalTokens'], ','))
    add('| 金额 | unknown（供应商响应未返回费用） |')
    add('')
    add('分阶段：' + '；'.join('%s %d 次 / prompt %s / completion %s'
                              % (stage, data['calls'], format(data['promptTokens'], ','),
                                 format(data['completionTokens'], ','))
                              for stage, data in tokens['perStage'].items()) + '。')
    add('统计方法：读 .tmp/ai-content/calls.jsonl，按 purpose 中题目 id 精确过滤 qa2:solve:<id>、qa2:review:<id>；'
        '同批未命中缓存的调用才计入 token。明细：R4_证据/r1-repair/token_usage.json。')
    add('')
    add('## 5. 验证命令与结果')
    add('')
    add('### 5.1 真实 API 重审')
    add('')
    add('```powershell')
    add('.venv\\Scripts\\python.exe -m scripts.audit_questions_v2 --source custom ^')
    add('  --file backend/xueya/data/redesign/r1-repairs-408.json --batch-size 2 --workers 2 ^')
    add('  --out backend/xueya/data/redesign/audit/audit-v2-repairs408-<batch>.json')
    add('# rejected 只重审对应 id：--ids "ai408-os-s004" 等')
    add('# 合并：python scripts/r1/merge_audit_reports.py -> audit-v2-repairs408-merged.json')
    add('```')
    for source in merged['sources']:
        add('- %s：total %d / approved %d / rejected %d'
            % (source['report'], source['total'], source['approved'], source['rejected']))
    add('')
    add('### 5.2 自建隔离 DB 副本（未触碰交付库）')
    add('')
    add('```powershell')
    add('Copy-Item .tmp\\delivery\\db\\workspace.sqlite .tmp\\r1-repair\\db\\workspace.sqlite   # 副本')
    add('.venv\\Scripts\\python.exe scripts\\r1\\prepare_db_apply.py                                # 生成 .tmp/r1-repair/merged-bank.json')
    add('.venv\\Scripts\\python.exe scripts\\apply_question_audit.py ^')
    add('  --report backend/xueya/data/redesign/audit/audit-v2-repairs408-merged.json ^')
    add('  --source .tmp\\r1-repair\\merged-bank.json --data-dir .tmp\\r1-repair\\db --apply')
    add('.venv\\Scripts\\python.exe scripts\\r1\\verify_db_apply.py                                # 逐题校验')
    add('```')
    add('')
    add('结果（明细 R4_证据/r1-repair/db_verification.json）：')
    add('')
    add('- gate：%s；发布前 active/quarantined = 634/224、versions = 1898；发布后 = %d/%d、versions = %d。'
        % (dbv['gateVersion'], dbv['countsAfter'].get('active'), dbv['countsAfter'].get('quarantined'), dbv['versionsAfter']))
    add('- 43 道 approved：旧版本保留 + 新版本写入并 published，question_versions.content_hash == question_publications.content_hash，'
        'question_audits.verdict=approved，gate 可见（publication_ok 为真）。')
    add('- 2 道 rejected：questions.status=quarantined、当前版本未变、question_publications.status=quarantined、gate 不可见。')
    add('- 增量核对：active/published +%d、quarantined %d、versions +%d，与 approved 数一致，无删除。'
        % (dbv['delta']['active'], dbv['delta']['quarantined'], dbv['delta']['versions']))
    add('- 交付库 .tmp/delivery/db 全程只读：R4_证据/r1-repair/delivery_db_old_state.json 证明 45 道题在交付库中仍是 quarantined/旧版本，等待 lead 统一集成。')
    add('')
    add('## 6. Lead 集成步骤（把本批合入题库并应用到交付库）')
    add('')
    add('前置：确认交付库 current_version 与构建时一致（本批 questionVersion = 构建时交付库副本 current_version + 1；'
        '若交付库期间被其它批次改动同一 id，需重新 python scripts/r1/build_repairs.py 生成版本号并重审）。')
    add('')
    add('1. **只合入 approved 的 43 道**：以 audit-v2-repairs408-merged.json 的 verdict 为准，'
        '把 backend/xueya/data/redesign/r1-repairs-408.json 中对应题按同一 id 替换进 '
        'backend/xueya/data/redesign/exam408-generated.json（保留原题其余字段；version/questionVersion 已是新版本号）。'
        '2 道 rejected（ai408b-ds-s0131、ai408b-ds-s0228）**不得合入**，继续留隔离。')
    add('2. **应用发布**（先备份交付库）：')
    add('```powershell')
    add('Copy-Item .tmp\\delivery\\db\\workspace.sqlite .tmp\\delivery\\backup-r1-repairs\\workspace.sqlite')
    add('.venv\\Scripts\\python.exe scripts\\apply_question_audit.py ^')
    add('  --report backend/xueya/data/redesign/audit/audit-v2-repairs408-merged.json ^')
    add('  --source backend/xueya/data/redesign/exam408-generated.json ^')
    add('  --data-dir .tmp\\delivery\\db --apply --update-source')
    add('```')
    add('   --update-source 会把 audit/review 证据写回题库源文件；--apply 追加不可变版本、更新 publication 与 gate'
        '（gate 已是 qa-v2.0，无需 --activate-gate）。')
    add('3. **核对**：把 scripts/r1/verify_db_apply.py 的 DB 指到 .tmp\\delivery\\db（或直接查 SQL）确认：'
        '43 道 active/published、旧版本仍在、hash 一致；2 道仍 quarantined；active +43、quarantined −43、versions +43。')
    add('4. **回归**：R1 聚焦测试 python -m pytest tests/python/test_question_audit_v2.py -q；'
        '再确认新发布题在试题目录/组卷池可见（R2 标准卷仍需 R4 补综合题）。')
    add('5. 课程题（非 408）与其他科目隔离题不在本批，勿混入。')
    add('')
    add('## 7. 证据文件')
    add('')
    add('| 路径 | 内容 |')
    add('|---|---|')
    add('| backend/xueya/data/redesign/r1-repairs-408.json | 45 道修复候选（bank 同构字段 + 新 questionVersion；含 verification 块） |')
    add('| backend/xueya/data/redesign/audit/audit-v2-repairs408-merged.json | 43 approved / 2 rejected 合并审核报告 |')
    add('| backend/xueya/data/redesign/audit/audit-v2-repairs408-001/001b/002/002b/002c/002d.json | 分批与重审原始报告 |')
    add('| docs/redesign/第二轮整改/R4_证据/r1-repair/repair_manifest.json | 逐题旧版本、修订原因、结构/确定性检查 |')
    add('| docs/redesign/第二轮整改/R4_证据/r1-repair/db_verification.json | DB 副本逐题版本/发布/gate/hash 校验 |')
    add('| docs/redesign/第二轮整改/R4_证据/r1-repair/delivery_db_old_state.json | 交付库旧题仍 quarantined 的快照 |')
    add('| docs/redesign/第二轮整改/R4_证据/r1-repair/token_usage.json | 真实 token 统计 |')
    add('| docs/redesign/第二轮整改/R4_证据/r1-repair/unfixed_list.json | 108 道拒题处置分类（已修复/重审仍拒/未选原因） |')
    add('| docs/redesign/第二轮整改/R4_证据/r1-repair/summary.json | 汇总 |')
    add('| scripts/r1/build_repairs.py 等 | 构建/合并/DB 应用准备/校验脚本（仅本任务新增，未改共享脚本） |')
    add('')
    add('## 8. 未完成与风险')
    add('')
    add('- 本批只覆盖 45/108 道 408 拒题；其余 63 道保持隔离（近重复题组建议整组去重后重出，题意矛盾题建议重命题，4 道综合题需按 v2 槽位重构）。')
    add('- 2 道已修复但重审未过：审核链模型在“栈模拟”“快速排序挖坑法模拟”上反复给出错误推导/错误选项判断，'
        '按门禁不得标记 approved；建议换更强模型或人工复核后再审，勿直接合入。')
    add('- 数据结构拒题池中大量“折半查找 9 元素表”“快速排序一趟划分”“递推式”题互为近重复，本批只保留代表题，建议后续去重而非逐题重发。')
    add('- 金额供应商未返回，记为 unknown；未做“付费重试以外”的额外调用。')
    add('- 旧 10 分综合题与 v2 蓝图槽位不兼容问题未在本批解决（属 R4 补题/重构范围）。')
    add('')
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'doc': str(DOC), 'lines': len(lines)}, ensure_ascii=False))


if __name__ == '__main__':
    main()