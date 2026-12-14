"""Build a verifiable 2027 408 syllabus-to-node map from the public official Typst source.

The .org files are the public transcription of the official 2027 syllabus. This
script parses chapter/section headings and name-matches them to existing course
knowledge nodes; unmatched ranges are recorded explicitly, never invented.
"""
from __future__ import annotations
import argparse, json, re, sqlite3, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUBJECTS = [('数据结构', 'course-data-structures', '数据结构.org'),
            ('计算机组成原理', 'course-computer-organization', '计算机组成原理.org'),
            ('操作系统', 'course-operating-system', '操作系统.org'),
            ('计算机网络', 'course-computer-network', '计算机网络.org')]
SYLLABUS_DIR = ROOT / '.tmp/real-408/source/408-official-resources-master/考试大纲'
SECTION_HINTS = {'数组':'串、数组与广义表','矩阵':'串、数组与广义表','串':'串、数组与广义表','广义表':'串、数组与广义表','队列':'栈与队列','栈':'栈与队列'}
CHAPTER_HINTS = {
 '数据结构': [('基本概念','绪论与算法复杂度'),('线性表','线性表'),('栈','栈与队列'),('队列','栈与队列'),('数组','串、数组与广义表'),('树','树与二叉树'),('图','图'),('查找','查找'),('排序','排序')],
 '计算机组成原理': [('系统概述','计算机系统概述'),('表示和运算','数据表示与运算'),('运算方法','数据表示与运算'),('存储器','存储系统'),('存储','存储系统'),('指令系统','指令系统'),('中央处理器','中央处理器'),('总线','总线与 I/O'),('输入输出','总线与 I/O'),('I/O','总线与 I/O')],
 '操作系统': [('概述','操作系统概述'),('基础','操作系统概述'),('进程','进程与线程'),('线程','进程与线程'),('调度','处理机调度'),('同步','同步与互斥'),('互斥','同步与互斥'),('死锁','死锁'),('内存','内存管理基础'),('虚拟','虚拟内存'),('文件','文件管理'),('输入输出','输入输出管理'),('I/O','输入输出管理')],
 '计算机网络': [('概述','网络体系结构与性能'),('体系结构','网络体系结构与性能'),('物理层','物理层'),('数据链路层','数据链路层基础'),('介质访问','介质访问控制与局域网'),('广域','广域网与链路层设备'),('网络层','网络层与 IPv4'),('路由','路由协议与组播'),('传输层','传输层'),('应用层','应用层'),('安全','网络安全基础')],
}



def norm(value):
    text = unicodedata.normalize('NFKC', str(value or ''))
    text = re.sub(r'[（(][^）)]*[）)]', '', text)
    text = re.sub(r'^[一二三四五六七八九十]+[、.．]\s*', '', text)
    text = re.sub(r'[^\u4e00-\u9fffA-Za-z0-9]+', '', text)
    return text.lower()


def parse_org(path):
    chapters=[]; current=None; section=None
    for raw in path.read_text(encoding='utf-8').splitlines():
        line=raw.strip()
        if line.startswith('* ') and not line.startswith('** '):
            title=line[2:].strip()
            if '考查目标' in title:
                current=None; continue
            current={'title':title,'sections':[]}
            chapters.append(current); section=None
        elif line.startswith('** ') and current is not None:
            title=line[3:].strip()
            section={'title':title,'items':[],'nodeIds':[]}
            current['sections'].append(section)
        elif section is not None and line and not line.startswith('#+'):
            section['items'].append(line)
    return chapters


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',default='.tmp/delivery/db')
    parser.add_argument('--out',default='backend/xueya/data/exam408-syllabus.json')
    args=parser.parse_args()
    db=sqlite3.connect(str(Path(args.data_dir)/'workspace.sqlite')); db.row_factory=sqlite3.Row
    nodes_by_course={}
    for subject,course_id,_ in SUBJECTS:
        nodes_by_course[course_id]=db.execute('SELECT id,parent_id,title,level FROM knowledge_nodes WHERE course_id=? ORDER BY level,sort,id',(course_id,)).fetchall()
    subjects=[]
    for subject,course_id,filename in SUBJECTS:
        chapters=parse_org(SYLLABUS_DIR/filename)
        course_nodes=nodes_by_course[course_id]
        norm_nodes=[(n,norm(n['title'])) for n in course_nodes]
        seen=set(); mapped=0; total=0; chapters_out=[]; unmatched=[]
        for chapter in chapters:
            chapter_match=None
            cn=norm(chapter['title'])
            for n,nn in norm_nodes:
                if nn and (nn==cn or nn in cn or cn in nn):
                    chapter_match=n; break
            if chapter_match is None:
                for key,target in CHAPTER_HINTS.get(subject,[]):
                    if key in chapter['title']:
                        for n,nn in norm_nodes:
                            if norm(n['title'])==norm(target) or norm(target) in norm(n['title']):
                                chapter_match=n; break
                    if chapter_match is not None: break
            sections_out=[]
            for section in chapter['sections']:
                total+=1
                sn=norm(section['title'])
                best=None; best_score=0
                for n,nn in norm_nodes:
                    if not nn: continue
                    score=0
                    if nn==sn: score=100
                    elif nn and (nn in sn or sn in nn): score=50+min(len(nn),len(sn))
                    if score>best_score: best_score=score; best=n
                if best is None:
                    for key,target in SECTION_HINTS.items():
                        if key in section['title']:
                            for n,nn in norm_nodes:
                                if norm(n['title'])==norm(target) or norm(target) in norm(n['title']): best=n; break
                        if best is not None: break
                if best is None and chapter_match is not None:
                    best=chapter_match
                ids=[best['id']] if best is not None else []
                if ids:
                    mapped+=1; seen.add(ids[0])
                else:
                    unmatched.append({'chapter':chapter['title'],'section':section['title']})
                sections_out.append({'title':section['title'],'nodeIds':ids,
                                     'nodeTitles':[best['title']] if best is not None else [],
                                     'mappingLevel':('leaf' if best is not None and int(best['level'])>=1 else 'chapter' if best is not None else 'none'),
                                     'items':section['items'][:20]})
            chapters_out.append({'title':chapter['title'],'nodeId':chapter_match['id'] if chapter_match is not None else None,
                                 'nodeTitle':chapter_match['title'] if chapter_match is not None else '',
                                 'sections':sections_out})
        subjects.append({'subject':subject,'courseId':course_id,'chapters':chapters_out,
                         'nodeIds':sorted(seen),'coverage':{'sections':total,'mapped':mapped,
                                                          'leaf':sum(1 for ch in chapters_out for sec in ch['sections'] if sec.get('mappingLevel')=='leaf'),
                                                          'chapter':sum(1 for ch in chapters_out for sec in ch['sections'] if sec.get('mappingLevel')=='chapter'),
                                                          'unmatched':len(unmatched)},
                         'unmatched':unmatched})
        print(subject,'sections',total,'mapped',mapped,'nodes',len(seen),flush=True)
    payload={'version':'2027','title':'2027年全国硕士研究生招生考试计算机学科专业基础考试大纲',
             'source':{'kind':'official_material_transcription','publisher':'教育部教育考试院（公开大纲转录）',
                       'files':[f for _,_,f in SUBJECTS],
                       'note':'公开 .org 转录，与公开 PDF 大纲页对应；本地学习用途。'},
             'generatedAt':__import__('datetime').datetime.now().isoformat(timespec='seconds'),
             'subjects':subjects}
    out=Path(args.out); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'subjects':len(subjects),'out':str(out)},ensure_ascii=False))
    return 0

if __name__=='__main__': raise SystemExit(main())
