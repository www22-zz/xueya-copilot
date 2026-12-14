"""Generate replacement comprehensive candidates for R4 blueprint slots."""
from __future__ import annotations
import json, time
from pathlib import Path
from scripts.ai_content_client import STRONG_MODEL, call, parse_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'backend' / 'xueya' / 'data' / 'redesign' / 'r4-comprehensive-extra-candidates.json'
SLOTS = [
    (43, '计算机组成原理', 10, [4,3,3], 'Cache 直接映射：给定主存地址、块大小、Cache 容量，计算标记/行号/块内地址位段，并计算平均访存时间'),
    (44, '计算机组成原理', 13, [5,4,4], '定长指令编码：给定操作码/寄存器/立即数字段，写出三条指令机器码；再给定 5 级流水线、明确 forwarding 假设，计算执行周期'),
    (46, '操作系统', 7, [3,2,2], '进程调度：给定进程到达时间与服务时间，按 SJF 非抢占计算完成时间、周转时间、平均周转时间'),
    (47, '计算机网络', 9, [3,3,3], '子网划分与 TCP 往返时间：给定 IP/掩码与链路参数，计算子网地址/广播地址/可用主机数；给定报文长度与链路参数计算 RTT'),
]

def main():
    questions=[]
    for position,subject,total,points,topic in SLOTS:
        for variant in (1,2):
            system=('你是严谨的408命题专家。题目必须原创、条件完整、唯一解；题干中明确所有计算约定；'                    '不得使用“若/可能/不同理解”作为答案依据；不得在题干泄漏答案。只输出 JSON。')
            user=(f'科目：{subject}。为408综合题第{position}题生成第{variant}个变体，总分{total}分，小问分值{points}。'                  f'主题：{topic}。要求：题干给出一组具体、足够计算的数据；每个小问独立可评分；reference 给出完整可复核步骤和唯一数值/结论；'                  '不要出现“若……则……”的分支；所有假设在题干中明确。输出 JSON：{"questions":[{"prompt":"...",'                  f'"parts":[{{"id":"p1","label":"...","points":{points[0]},"reference":"..."}},{{"id":"p2","label":"...","points":{points[1]},"reference":"..."}},{{"id":"p3","label":"...","points":{points[2]},"reference":"..."}}],"explanation":"..."}}]}}。')
            record=call('r4:extra:'+str(position)+':'+str(variant),[
                {'role':'system','content':system},{'role':'user','content':user}],
                model=STRONG_MODEL,max_tokens=4096,temperature=0.1,thinking={'type':'disabled'},timeout=180)
            try:
                value=parse_json(record['content']); question=(value.get('questions') or [None])[0]
            except Exception:
                print(json.dumps({'position':position,'variant':variant,'error':'parse'},ensure_ascii=False)); continue
            if not isinstance(question,dict):
                print(json.dumps({'position':position,'variant':variant,'error':'shape'},ensure_ascii=False)); continue
            question['id']='r4-408-c'+str(position)+'-v'+str(variant)
            question['questionVersion']=1; question['subject']=subject; question['type']='short'
            question['scene']='exam408'; question['points']=total
            question['sourceType']='ai_original'; question['licenseStatus']='original'; question['visibility']='public_fixed'
            question['review']={'status':'candidate_v2','method':'r4-extra-awaiting-audit'}
            questions.append(question)
            print(json.dumps({'id':question['id'],'points':[p.get('points') for p in question.get('parts') or []]},ensure_ascii=False),flush=True)
    OUT.write_text(json.dumps({'generatedAt':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'model':STRONG_MODEL,'questions':questions},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'file':str(OUT),'questions':len(questions)},ensure_ascii=False))

if __name__=='__main__':
    main()
