"""Source excerpts and deterministic study difficulty for graph leaf nodes.

Read-only presentation data; ratings describe the topic, not learner mastery.
"""
import re


# More demanding topics precede their prerequisite topics (e.g. tree DP / tree).
DIFFICULTY_RULES = (
    (5, ('网络流', '强连通', '桥与割点', '红黑树', '后缀结构', 'AC自动机', '树形动态规划',
         '状态压缩', '分支限界'), '需要组合多个算法与不变量，并处理较复杂的状态或结构。'),
    (4, ('动态规划', '背包', 'LCS', '编辑距离', '最长递增', 'AVL', '线段树', '树状数组',
         'B树', 'KMP', '递推式', '主定理', '伪多项式', '关键路径', '最大匹配', 'LCA',
         'Bellman', 'Floyd'), '需要推导状态、递推关系或维护结构性质，并分析边界与复杂度。'),
    (3, ('正确性证明', '循环不变量', '贪心', '回溯', '剪枝', '分治', '递归', '快速幂',
         '最短路', 'Dijkstra', '最小生成树', 'Prim', 'Kruskal', '拓扑', '并查集',
         '快速排序', '归并', '堆排序', '哈夫曼', 'Trie', '哈希', '二分', '折半',
         '两栈', '单调', '表达式', '矩阵压缩', '稀疏矩阵'),
     '需要理解算法步骤，跟踪执行过程，并解释关键边界与复杂度。'),
    (2, ('顺序表', '链表', '链队列', '循环队列', '括号匹配', '出栈序列', '双指针',
         '前缀和', '差分', '遍历', '存储', '插入排序', '冒泡', '选择排序', '进制',
         '复杂度', 'O、Ω', '多维数组'), '以基础操作和简单推演为主，重点检查下标、边界和执行顺序。'),
    (1, ('基本概念', '基础概念', '导读', '阅读路线', '通用约定', '抽象数据类型', 'ADT',
         '逻辑次序', '字符、', '深度与高度', '有向图', '无向图'),
     '以术语、定义和基本性质为主，适合作为后续学习的起点。'),
)
LEVEL_NAMES = {1: '入门', 2: '基础', 3: '中等', 4: '较难', 5: '挑战'}

FIXED_INTRODUCTIONS = {
    '出栈序列与合法性': '出栈序列由元素的入栈顺序和后进先出规则共同决定。判断一个序列是否合法，可以按目标序列模拟入栈与出栈：只有目标元素位于栈顶时才能弹出，不能跳过仍在栈中的元素。练习时重点跟踪栈顶变化，并区分“元素都出现过”和“出栈次序合法”。',
    '栈的基本概念与顺序栈': '栈是只允许在一端插入和删除的线性结构，遵循后进先出规则。顺序栈使用连续空间保存元素，通过栈顶位置实现入栈、出栈和读取栈顶。学习时先明确栈顶指针的含义，再推导空栈、满栈以及越界条件，避免混用不同下标约定。',
    '循环队列的判空、判满与长度': '循环队列把数组首尾逻辑相接，使出队后释放的位置可以再次使用。判空、判满和长度公式取决于队头、队尾的定义，以及是否牺牲一个存储单元。练习时先写出约定，再用取模运算推演入队、出队和环绕边界，不能直接混用另一套约定的公式。',
    '队列的基本操作与链队列': '队列遵循先进先出规则，通常从队尾入队、从队头出队。链队列通过结点和指针连接元素，维护队头与队尾可实现常数时间的基本操作。重点检查空队列插入第一个元素、删除最后一个元素时两个指针的变化，以及是否设置头结点。',
    '表达式求值': '表达式求值利用栈保存尚未处理的运算符或操作数，并按优先级、结合性和括号确定计算顺序。中缀表达式可以先转换为后缀形式，再从左到右计算。遇到二元运算时要注意两次出栈对应的左右操作数，减法和除法尤其不能交换顺序。',
    '栈的应用与递归': '栈适合保存需要逆序恢复的状态，例如括号匹配、表达式计算和递归调用。每次递归调用会保留参数、局部状态和返回位置，子调用结束后再恢复上层执行。分析时应同时考虑终止条件、调用深度和栈空间，避免只计算运行时间。',
    '两栈实现队列': '两个栈可以配合实现先进先出的队列：新元素进入输入栈，出队时从输出栈弹出。只有输出栈为空时，才将输入栈的全部元素倒入输出栈，使顺序反转。单次转移可能需要线性时间，但每个元素至多转移一次，因此一串操作的均摊代价为常数。',
    '括号匹配': '括号匹配用栈记录尚未配对的左括号。遇到左括号时入栈，遇到右括号时检查栈顶是否为同类型左括号，若不匹配或栈已空则失败。扫描结束后还要确认栈为空；只比较左右括号数量无法识别嵌套次序错误。',
    '栈的设计与应用': '设计栈时需要先确定支持的操作、存储方式和容量约束，再实现入栈、出栈、读取栈顶与判空。顺序存储和链式存储各有空间管理特点，但都必须保持后进先出规则。应用题可先找出“最后保存的状态最先恢复”的关系，再检查异常与边界情况。',
}


def introduction(node):
    if node.get('sourceType') == 'fixed-practice':
        text = FIXED_INTRODUCTIONS.get(node['label'])
        if text:
            return text, '知识点导读'
    paragraphs = []
    for description in node.get('descriptions', []):
        text = re.sub(r'```.*?(?:```|$)|~~~.*?(?:~~~|$)|<!--.*?-->', '', description, flags=re.S)
        text = re.sub(r'^\s*(?:#{1,6}\s+.*|\|.*)$', '', text, flags=re.M)
        text = re.sub(r'!\[([^\]]*)\]\([^)]*\)', r'\1', text)
        text = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text)
        text = re.sub(r'(\*\*|__)(.+?)\1', r'\2', text).replace('`', '')
        for paragraph in re.split(r'\n\s*\n', text):
            paragraph = re.sub(r'\s+', ' ', paragraph).strip()
            if paragraph and paragraph != '本节点来自资料中的章节标题。':
                paragraphs.append(paragraph)
        if sum(map(len, paragraphs)) >= 140:
            break
    if paragraphs:
        text = ''
        for paragraph in paragraphs:
            text += (' ' if text else '') + paragraph
            if len(text) >= 140:
                break
        if len(text) > 600:
            excerpt = text[:600]
            boundary = max(excerpt.rfind(mark) for mark in '。！？；')
            text = excerpt[:boundary + 1] if boundary >= 100 else excerpt.rstrip() + '…'
        return text, '资料简介'
    return (f'本节围绕“{node["label"]}”展开。学习时先明确相关概念和适用条件，再用一个小规模例子逐步推演，'
            '检查边界情况，并尝试解释每一步为什么成立。当前资料尚未提供可展示的正文简介，可结合原资料补充学习。',
            '学习导读')


def attach_details(concepts):
    for node in concepts.values():
        node['introduction'], node['introductionSource'] = introduction(node)
        label = node.get('label', '').casefold()
        stars, reason = 3, '按一般课程应用主题估计，建议结合定义、实例和边界情况学习。'
        for score, terms, explanation in DIFFICULTY_RULES:
            if any(term.casefold() in label for term in terms):
                stars, reason = score, explanation
                break
        node['difficulty'] = {'stars': stars, 'maxStars': 5, 'label': LEVEL_NAMES[stars],
                              'basis': 'topic-rule', 'reason': reason}
