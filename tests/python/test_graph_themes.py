import asyncio
from fastapi.testclient import TestClient
from backend.xueya.app import create_app
from backend.xueya.config import Config
from backend.xueya.graph_themes import hierarchy, theme_path


def _doc(doc_id='doc-1', title='栈与队列'):
    return {'id': doc_id, 'name': title + '.md', 'title': title}


def _sections(pairs):
    return [{'id': sid, 'label': label, 'kind': 'concept', 'questionIds': [],
             'descriptions': [], 'references': []} for sid, label in pairs]


def test_theme_rules_match_the_documented_example_paths():
    assert theme_path('栈与队列', '循环队列的统一约定与公式') == ['队列', '循环队列']
    assert theme_path('栈与队列', '栈应用：括号匹配') == ['典型应用']
    assert theme_path('栈与队列', '队列：队头、队尾与先进先出') == ['队列']
    assert theme_path('栈与队列', '栈：栈顶、栈底与后进先出') == ['栈']
    assert theme_path('栈与队列', '进阶：单调栈与下一个更大元素') == ['进阶专题']
    assert theme_path('栈与队列', '进阶：其他循环队列约定与满容量方案') == ['队列', '循环队列']
    assert theme_path('算法设计与复杂度知识库：从基础到进阶', '动态规划：状态、转移、边界与恢复') == ['动态规划']
    assert theme_path('树和二叉树知识库：从基础到进阶', '先序、中序、后序与层序遍历') == ['遍历与重建']
    assert theme_path('查找与哈希知识库：从基础到进阶', '哈希函数、装载因子与冲突处理') == ['哈希表']
    assert theme_path('排序知识库：从基础到进阶', '三路快速排序完整程序') == ['交换与选择排序']
    assert theme_path('图知识库：从基础到进阶', 'Floyd全源最短路与负环影响完整程序') == ['最短路径']
    assert theme_path('图知识库：从基础到进阶', 'DFS二分图染色完整程序') == ['进阶专题']
    # Unknown documents keep their sections directly under the material.
    assert theme_path('无规则资料', '任意章节') == []


def test_hierarchy_builds_two_display_layers_and_keeps_section_ids():
    doc = _doc()
    sections = _sections([
        ('sq-07', '队列：队头、队尾与先进先出'),
        ('sq-09', '循环队列的统一约定与公式'),
        ('sq-15', '栈应用：括号匹配'),
    ])
    nodes, edges, section_themes = hierarchy(doc, sections)
    labels = {(n['level'], n['label']) for n in nodes}
    assert labels == {(1, '队列'), (2, '循环队列'), (1, '典型应用')}
    queue = next(n for n in nodes if n['label'] == '队列')
    ring = next(n for n in nodes if n['label'] == '循环队列')
    assert ring['parentThemeId'] == queue['id'] and ring['documentId'] == doc['id']
    edge_pairs = {(e['source'], e['target']) for e in edges}
    assert (doc['id'], queue['id']) in edge_pairs
    assert (queue['id'], ring['id']) in edge_pairs
    assert (ring['id'], 'sq-09') in edge_pairs
    assert (queue['id'], 'sq-07') in edge_pairs
    application = next(n for n in nodes if n['label'] == '典型应用')
    assert (application['id'], 'sq-15') in edge_pairs
    assert section_themes['sq-09'] == [queue['id'], ring['id']]
    by_id = {s['id']: s for s in sections}
    assert by_id['sq-09']['themePath'] == ['队列', '循环队列']
    assert by_id['sq-07']['themePath'] == ['队列']
    assert by_id['sq-15']['themePath'] == ['典型应用']


def test_single_section_repeating_the_theme_name_stays_direct():
    doc = _doc(doc_id='doc-ll', title='线性表与链表知识库：从基础到进阶')
    sections = _sections([('ll-01', '顺序表')])
    nodes, edges, section_themes = hierarchy(doc, sections)
    # The caller attaches pruned sections straight to the material.
    assert nodes == [] and section_themes == {} and edges == []


def test_course_graph_endpoint_serves_theme_layers(tmp_path, http_root):
    text = ('# 栈与队列\n\n'
            '## SQ02 栈：栈顶、栈底与后进先出\n\n栈是后进先出的线性结构。\n\n'
            '## SQ09 循环队列的统一约定与公式\n\n循环队列用取模统一队头队尾。\n\n'
            '## SQ15 栈应用：括号匹配\n\n三种括号匹配使用栈完成。\n\n'
            '## SQ26 自测题与解析\n\n自测巩固概念。')
    app = create_app(Config(root=http_root, data_dir=tmp_path/'data', api_key='',
                            preserve_legacy_data=True, auto_import_demo=False), start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        client.post('/api/account/register', json={'username': 'alice', 'password': 'Fixture123', 'confirmPassword': 'Fixture123'})
        client.headers['X-Xueya-Token'] = client.get('/api/platform/bootstrap').json()['token']
        response = client.post('/api/platform/library/text', json={'courseId': 'course-default',
            'title': 'stack-queue', 'chapter': '栈与队列', 'text': text, 'idempotencyKey': 'theme-graph'})
        assert response.status_code == 200, response.text

        async def drain():
            p = app.state.platform
            p.jobs.stopped = False
            for _ in range(500):
                await p.jobs.tick()
                if not p.db.one("SELECT id FROM jobs WHERE status IN ('queued','running')"):
                    return
                await asyncio.sleep(.01)
            raise AssertionError('Parsing did not finish')
        asyncio.run(drain())
        graph = client.get('/api/learning/space/course-graph').json()
        themes = {n['label']: n for n in graph['nodes'] if n['kind'] == 'theme'}
        assert {'栈', '队列', '循环队列', '典型应用', '自测与参考'} <= set(themes)
        concepts = {n['id']: n for n in graph['nodes'] if n['kind'] == 'concept'}
        assert len(concepts) == 4 == graph['coverage']['outlineNodes']
        document = graph['documents'][0]
        reachable = {document['id']}
        changed = True
        while changed:
            changed = False
            for edge in graph['edges']:
                if edge['source'] in reachable and edge['target'] not in reachable:
                    reachable.add(edge['target'])
                    changed = True
        assert set(concepts) <= reachable
        ring = themes['循环队列']
        assert ring['level'] == 2 and ring['parentThemeId'] == themes['队列']['id']
        edge_pairs = {(e['source'], e['target']) for e in graph['edges']}
        assert (ring['id'], next(n['id'] for n in concepts.values() if '循环队列' in n['label'])) in edge_pairs
        for node in concepts.values():
            if '循环队列' in node['label']:
                assert node['themePath'] == ['队列', '循环队列']
            elif '自测' in node['label']:
                assert node['themePath'] == ['自测与参考']
            elif '括号匹配' in node['label']:
                assert node['themePath'] == ['典型应用']
            else:
                assert node['themePath'] == ['栈']
