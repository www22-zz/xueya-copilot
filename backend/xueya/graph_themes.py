"""Display-level theme layers between a material and its section points.

Grouping follows the chapters, headings and content of the local source text:
ordered keyword rules map each original section title to 0-2 navigation theme
labels. Theme nodes are navigation only -- knowledge point ids, question
attribution and source references stay exactly as the material defines them.
No model calls: the rules are deterministic and run on read.
"""
from .common import digest

# Each entry: (document title keywords, ordered section rules).
# Section rules: (title keywords, theme path). First match wins, so specific
# rules must precede generic ones inside one document family.
RULES = [
    (('栈',), [
        (('阅读路线', '通用约定'), ['导读与约定']),
        (('线性表', '抽象数据类型', '存储结构和复杂度对比'), ['基础概念']),
        (('括号匹配', '后缀表达式', '递归与深度优先', 'BFS'), ['典型应用']),
        (('循环队列',), ['队列', '循环队列']),
        (('进阶',), ['进阶专题']),
        (('队列',), ['队列']),
        (('栈',), ['栈']),
        (('常见错误', '自测', '参考资料', '选择结构'), ['自测与参考']),
    ]),
    (('图',), [
        (('有向图', '无向图', '度与路径'), ['基本概念']),
        (('邻接矩阵', '邻接表', '存储'), ['存储结构']),
        (('拓扑', 'AOE', '关键路径'), ['拓扑与关键路径']),
        (('最短路', 'Dijkstra', 'Bellman', 'Floyd', '松弛'), ['最短路径']),
        (('最小生成树', 'Prim', 'Kruskal', '并查集'), ['最小生成树']),
        (('二分图', '最大匹配', '欧拉路', '网络流', '强连通', '桥与割点', '染色'), ['进阶专题']),
        (('BFS', 'DFS', '连通分量', '遍历'), ['遍历与连通性']),
        (('建模', '自测', '反例'), ['建模与自测']),
    ]),
    (('线性表',), [
        (('ADT', '逻辑次序', '线性表'), ['基本概念']),
        (('顺序表', '扩容', '迭代器'), ['顺序表']),
        (('链表', '哨兵', '快慢指针', '环入口'), ['链表']),
        (('应用', '自测'), ['应用与自测']),
    ]),
    (('算法',), [
        (('输入契约', '正确性证明', 'Ω', '递推式', '主定理'), ['算法基础']),
        (('递归', '分治', '快速幂'), ['递归与分治']),
        (('贪心',), ['贪心策略']),
        (('动态规划', '背包', 'LCS', '编辑距离', '最长递增'), ['动态规划']),
        (('回溯', '剪枝', '分支限界', 'N皇后', '状态压缩'), ['回溯与分支限界']),
        (('双指针', '滑动窗口', '前缀和'), ['双指针与前缀和']),
        (('欧几里得', '筛法', '数值边界'), ['数学工具']),
        (('自测', '求解路线'), ['自测与路线']),
    ]),
    (('排序',), [
        (('比较下界', '原地排序'), ['基础概念']),
        (('插入', '希尔'), ['插入排序']),
        (('冒泡', '选择排序', '快速排序', '三路'), ['交换与选择排序']),
        (('堆排序', '优先队列'), ['堆与优先队列']),
        (('归并',), ['归并排序']),
        (('计数', '桶', '基数'), ['线性时间排序']),
        (('外部排序', '多路归并'), ['外部排序']),
        (('自测', '比较器', '选型', '稳定性对照'), ['自测与选型']),
    ]),
    (('字符串',), [
        (('子串', 'std::string', 'C++17字符串', '字符、'), ['字符串基础']),
        (('Trie', 'AC自动机', '后缀结构', '字符串索引'), ['进阶索引结构']),
        (('模式匹配', 'KMP'), ['字符串匹配']),
        (('多维数组', '行优先', '地址公式'), ['多维数组']),
        (('对称矩阵', '三角矩阵', '带状'), ['特殊矩阵压缩']),
        (('稀疏矩阵', 'COO', 'CSR', '转置'), ['稀疏矩阵']),
        (('前缀和', '差分', '矩阵乘法', '缓存局部性'), ['矩阵运算']),
        (('自测', '反例'), ['自测与反例']),
    ]),
    (('树',), [
        (('孩子兄弟', '深度与高度'), ['基本概念']),
        (('二叉树性质', '满二叉树', '完全二叉树', '二叉链表'), ['二叉树']),
        (('遍历', '先序', '中序', '后序', '层序', '序列化', '线索'), ['遍历与重建']),
        (('BST', '二叉搜索树', 'AVL', '红黑树'), ['二叉搜索树与平衡']),
        (('堆', '上浮', '下沉', '建堆'), ['堆与优先队列']),
        (('哈夫曼',), ['哈夫曼树']),
        (('LCA', '树形动态规划', '线段树', '树状数组', 'B树'), ['进阶树结构']),
        (('自测', '易错'), ['自测与纠错']),
    ]),
    (('查找', '哈希'), [
        (('静态查找', '动态查找', '顺序查找'), ['查找基础']),
        (('折半', 'lower_bound', 'upper_bound', '二分'), ['二分查找']),
        (('哈希', '开放定址', '墓碑'), ['哈希表']),
        (('有序树', 'Trie', '布隆'), ['进阶查找结构']),
        (('自测', '反例'), ['自测与反例']),
    ]),
]


def _section_rules(title):
    for keys, rules in RULES:
        if any(key in title for key in keys):
            return rules
    return []


def theme_path(title, section_label):
    """Theme navigation labels for one section title; [] keeps it direct."""
    for keys, path in _section_rules(title):
        if any(key in section_label for key in keys):
            return list(path)
    return []


def theme_id(document_id, label):
    return 'theme-' + digest([document_id, label])[:40]


def hierarchy(document, sections):
    """Build theme nodes and edges for one document's section points.

    Returns (theme_nodes, edges, section_themes). theme_nodes carry kind
    'theme' with documentId/level/parentThemeId; edges use relation
    'contains'; section_themes maps section node id -> ordered theme ids
    from the document side inward. Sections keep their own ids untouched.
    """
    title = document.get('title') or document.get('name') or ''
    paths = {}
    for section in sections:
        path = theme_path(title, section.get('label', ''))
        if not path:
            continue
        paths[section['id']] = path
    # A one-section theme repeating the section's own name adds no navigation.
    for section_id, path in list(paths.items()):
        if len(path) == 1 and sum(1 for other in paths.values() if other == path) == 1:
            section = next(s for s in sections if s['id'] == section_id)
            if path[0] == section.get('label'):
                del paths[section_id]
    nodes, edges, section_themes = [], [], {}
    by_label = {}
    for section in sections:
        path = paths.get(section['id'])
        if not path:
            continue
        parent = document['id']
        for depth, label in enumerate(path[:2], start=1):
            if label not in by_label:
                node = {'id': theme_id(document['id'], label), 'label': label, 'kind': 'theme',
                        'documentId': document['id'], 'level': depth,
                        'parentThemeId': None if depth == 1 else by_label[path[depth - 2]]['id']}
                by_label[label] = node
                nodes.append(node)
                edges.append({'source': parent, 'target': node['id'], 'relation': 'contains'})
            parent = by_label[label]['id']
        section_themes[section['id']] = [by_label[label]['id'] for label in path[:2]]
    for section in sections:
        path = paths.get(section['id'])
        if not path:
            continue
        section['themeIds'] = list(section_themes[section['id']])
        section['themePath'] = list(path[:2])
        edges.append({'source': section['themeIds'][-1], 'target': section['id'], 'relation': 'contains'})
    return nodes, edges, section_themes
