# -*- coding: utf-8 -*-
"""R4 数据库课程离线原创候选题（第 C 部分：ch10 数据库工程实践 12 题）。

工具实现节点只依据 SQLite/PostgreSQL 公开官方文档的机制描述，本机可复现；不依赖付费云实例。
API 余额阻断期间由本 Agent 离线原创撰写，仍须走 scripts.audit_questions_v2 审核；
未审核前一律 candidate_v2，不得发布。
"""

AUTHORS = 'r4-db-content-agent (offline authored)'

QUESTIONS = []


def add(**kwargs):
    kwargs.setdefault('courseId', 'course-database')
    kwargs.setdefault('sourceType', 'ai_original')
    kwargs.setdefault('licenseStatus', 'original')
    kwargs.setdefault('review', {'status': 'candidate_v2', 'method': 'r4-offline-authored-awaiting-audit'})
    QUESTIONS.append(kwargs)


# ---------------------------------------------------------------- ch10-n01 SQLite 机制
add(
    id='db-c10-n01-q1', type='single', nodeIds=['db-c10-n01'], difficulty='中等',
    prompt='关于 SQLite 的机制与适用场景，下列说法正确的是：',
    options=[
        'SQLite 是无服务端的嵌入式数据库，整个数据库通常存放在单个文件中；写事务串行执行，同一时刻通常只有一个写者，适合嵌入式与本地应用',
        'SQLite 是客户端/服务器数据库，必须独立启动服务进程，因此适合高并发写入的互联网后端',
        'SQLite 的 WAL 模式允许任意多个写事务同时提交，因此适合写密集的在线交易系统',
        'SQLite 不支持事务与回滚，只适合存储只读的配置数据',
    ],
    answer=0,
    explanation='SQLite 是进程内嵌入式数据库，不需要独立服务进程，数据库通常就是单个文件；它支持事务（含回滚），但同一时刻通常只允许一个写事务，写并发受限，因此适合嵌入式、桌面/移动应用与读多写少的本地场景。WAL 模式只改善读写并发（读不被写阻塞），并不允许多个写事务同时提交，写仍然串行。选项 B、C、D 分别错误描述其架构、WAL 写并发与事务能力。',
)

add(
    id='db-c10-n01-q2', type='fill', nodeIds=['db-c10-n01'], difficulty='基础',
    prompt='SQLite 默认使用回滚日志（rollback journal）保证原子性；开启____模式后，读操作不会被写操作阻塞，写操作追加到独立的日志文件，读者继续读取旧快照。',
    answer=['WAL', 'WAL模式', '预写日志', 'write-ahead log'],
    explanation='SQLite 的 WAL（Write-Ahead Logging，预写日志）模式把修改先追加写入独立的 WAL 文件，读操作读取数据库快照，因此读写可以并发、读不会被写阻塞；写操作仍然串行，由 WAL 文件顺序追加。WAL 文件通过 checkpoint 把修改合并回主数据库文件。相比默认回滚日志模式（写事务期间阻塞读者），WAL 模式显著改善读并发，但不改变“单写者”的限制。',
)

add(
    id='db-c10-n01-q3', type='multiple', nodeIds=['db-c10-n01'], difficulty='中等',
    prompt='关于 SQLite 的 WAL 模式与并发限制，下列说法正确的有：',
    options=[
        'WAL 模式下读与写可以并发进行，读者读取数据库快照，不会因写者持锁而阻塞',
        'WAL 模式下仍然只有一个写者，多个写事务需要串行化，通常应以短事务快速提交',
        'WAL 文件需要通过 checkpoint 把修改合并回主数据库文件；checkpoint 过少会使 WAL 文件持续增大',
        'WAL 模式可以安全地放在网络文件系统（NFS）上供多台主机同时访问，因为 WAL 机制会自动处理跨主机锁',
    ],
    answer=[0, 1, 2],
    explanation='选项 A 正确：WAL 模式下读者读取快照，读写并发，读者不被写者阻塞。选项 B 正确：SQLite 始终是单写者，WAL 只改善读写并发，不改变写串行。选项 C 正确：修改先追加到 WAL，需 checkpoint 合并回主库，WAL 过大时需要触发 checkpoint。选项 D 错误：SQLite 官方文档明确警告 WAL 模式依赖共享内存协调，不适用于多主机共享的网络文件系统，跨主机并发访问可能损坏数据库，应使用客户端/服务器数据库替代。',
)

# ---------------------------------------------------------------- ch10-n02 PostgreSQL 事务与并发
add(
    id='db-c10-n02-q1', type='single', nodeIds=['db-c10-n02'], difficulty='中等',
    prompt='在 PostgreSQL 中用两个会话验证行锁等待：会话 A 执行 BEGIN; UPDATE accounts SET balance = balance - 100 WHERE id = 1; 但未提交；随后会话 B 执行 UPDATE accounts SET balance = balance + 100 WHERE id = 1;。下列判断正确的是：',
    options=[
        '会话 B 被阻塞，等待会话 A 提交或回滚；A 提交后 B 才能继续，这体现行级排他锁的互斥',
        '会话 B 立即成功，因为 PostgreSQL 默认不对行加任何锁，只做 MVCC 快照读',
        '会话 B 立即报唯一约束错误，因为同一行不能被两个会话更新',
        '会话 A 的未提交修改对会话 B 立即可见，因此 B 会读到扣款后的新余额',
    ],
    answer=0,
    explanation='PostgreSQL 的 UPDATE 会对被更新的行加行级排他锁，并在事务结束（COMMIT/ROLLBACK）时释放。会话 A 更新 id=1 后未提交，持有该行的排他锁；会话 B 更新同一行时必须等待锁释放，因此被阻塞，直到 A 提交或回滚后才能继续。选项 B 忽略了写锁（MVCC 只让读不阻塞，不消除写写互斥）；选项 C 混淆唯一约束与行锁；选项 D 错误，未提交修改对其他事务不可见（读已提交隔离级别下）。',
)

add(
    id='db-c10-n02-q2', type='fill', nodeIds=['db-c10-n02'], difficulty='基础',
    prompt='PostgreSQL 的默认隔离级别是读已提交（Read Committed）；若要让同一事务内的多次查询看到同一份数据快照，应向数据库请求把隔离级别设置为____（填写 SQL 标准中的隔离级别名称）。',
    answer=['REPEATABLE READ', '可重复读', 'repeatable read'],
    explanation='SQL 标准定义了四个隔离级别：READ UNCOMMITTED、READ COMMITTED、REPEATABLE READ、SERIALIZABLE。PostgreSQL 默认 READ COMMITTED，每条语句看到语句开始时的快照；设置 REPEATABLE READ 后，同一事务内所有查询看到事务开始时的同一快照，避免不可重复读。PostgreSQL 的 REPEATABLE READ 实际基于快照隔离，还能避免幻读，比 SQL 标准的最低要求更强。',
)

add(
    id='db-c10-n02-q3', type='short', nodeIds=['db-c10-n02'], difficulty='较难',
    prompt='在 PostgreSQL 中做并发控制实验：会话 A 与会话 B 同时操作同一账户行。请回答：\n（1）写出验证“行级排他锁导致写等待”的两会话操作步骤（使用 BEGIN/UPDATE），并说明如何判断 B 是否在等待；\n（2）若 A 最终执行 ROLLBACK，B 的 UPDATE 会怎样？若 A 执行 COMMIT，B 又会怎样？\n（3）说明为什么这类实验只应在本地可复现的实例上做，而不应依赖付费云实例或编造测试数据。',
    parts=[
        {'id': 'p1', 'label': '（1）两会话步骤与等待观察方法', 'points': 4,
         'reference': '步骤：会话 A 执行 BEGIN; 再执行 UPDATE accounts SET balance = balance - 100 WHERE id = 1;（不提交）；随后会话 B 执行 UPDATE accounts SET balance = balance + 100 WHERE id = 1;，此时 B 的语句会阻塞。观察方式：① 在 B 的终端观察语句不返回（等待）；② 在第三个会话查询 pg_locks 与 pg_stat_activity，可看到 B 的进程处于等待锁状态、其 wait_event_type 为 Lock，并可看到 A 持有该行的锁；③ A 执行 COMMIT 或 ROLLBACK 后，B 的语句立即返回。'},
        {'id': 'p2', 'label': '（2）A 回滚或提交时 B 的行为', 'points': 3,
         'reference': '若 A 执行 ROLLBACK：A 的修改被撤销、行锁释放，B 的 UPDATE 继续执行，此时 B 读到的余额是 A 回滚后的原始值（100 元扣款未生效），B 在原始值基础上加 100；B 自身仍可正常提交或回滚。若 A 执行 COMMIT：A 的修改生效、行锁释放，B 的 UPDATE 继续执行；在 PostgreSQL 默认 READ COMMITTED 下，B 重新读取最新已提交的行版本，在 A 扣款后的余额上再加 100，最终结果为原始余额（即 100 - 100 + 100）。两种情况下 B 都不会读到 A 的未提交中间状态。'},
        {'id': 'p3', 'label': '（3）为何只在本地可复现实例上做实验', 'points': 3,
         'reference': '这类实验需要精确控制两个会话的执行顺序与提交/回滚时机，并查询锁视图观察等待；在付费云实例上做会消耗费用、受网络与运维策略影响，且无法保证可重复，失败时还可能留下未释放的锁或脏数据影响共享环境。在本地可复现实例（如本机安装的 PostgreSQL 或隔离测试库）上做，可以随时重置数据、反复验证、保存真实输出作为证据，同时避免费用与对共享环境的影响。编造测试数据则使结论不可复核，违反工程记录的真实性要求。'},
    ],
    explanation='本题把“隔离级别/锁”从概念落到本机可复现实验：A 更新不提交会持行锁，B 更新同一行被阻塞；A 回滚或提交后 B 继续，且读已提交下 B 只能看到已提交版本。实验应在本地隔离实例进行并保留真实输出，不能用付费云实例或伪造数据代替证据。',
)

# ---------------------------------------------------------------- ch10-n03 备份恢复与迁移
add(
    id='db-c10-n03-q1', type='single', nodeIds=['db-c10-n03'], difficulty='中等',
    prompt='关于数据库备份与恢复，下列说法正确的是：',
    options=[
        '逻辑备份导出 SQL 语句或数据文件，便于跨版本迁移与选择性恢复；物理备份复制数据文件，恢复速度快，配合归档日志可做时间点恢复',
        '逻辑备份只能恢复整个数据库，无法选择只恢复某张表或某些数据',
        '物理备份不需要连续归档日志也能恢复到任意时间点，因此无需配置 WAL 归档',
        '备份完成后无需验证，只要备份文件存在就一定可以恢复成功',
    ],
    answer=0,
    explanation='逻辑备份（如 pg_dump 导出 SQL 文本/自定义格式、SQLite 导出 SQL）以逻辑对象为单位，便于跨版本迁移、单表/单对象恢复与人工检查；物理备份（如 pg_basebackup、复制数据目录）直接复制数据文件，恢复速度快，配合持续归档的 WAL 日志可做时间点恢复（PITR）。选项 B 错误，逻辑备份可选择性恢复；选项 C 错误，物理备份恢复到“任意时间点”必须依赖归档日志；选项 D 错误，备份必须做恢复演练验证，存在文件不代表可恢复。',
)

add(
    id='db-c10-n03-q2', type='fill', nodeIds=['db-c10-n03'], difficulty='基础',
    prompt='利用基础备份（base backup）与持续归档的 WAL 日志，把数据库恢复到过去某一指定时刻状态的技术称为时间点恢复，其英文缩写是____。',
    answer=['PITR'],
    explanation='PITR（Point-In-Time Recovery，时间点恢复）分两步：先还原基础备份得到某一时刻的数据库文件，再重放归档 WAL 日志，把数据库前滚到指定的目标时间点或 LSN。PostgreSQL 通过配置 recovery_target_time/recovery_target_lsn 等参数完成；这让误删数据、错误批处理等逻辑损坏也能恢复到故障前的状态，但前提是基础备份与连续归档日志都完整可用。',
)

add(
    id='db-c10-n03-q3', type='multiple', nodeIds=['db-c10-n03'], difficulty='中等',
    prompt='关于 SQLite/PostgreSQL 的备份恢复与迁移，下列说法正确的有：',
    options=[
        'SQLite 可用 .backup 命令或 VACUUM INTO 生成一致的数据库副本；直接复制数据库文件时需确保复制期间没有写事务进行',
        'PostgreSQL 的 pg_dump 属于逻辑备份，可导出为 SQL 文本或自定义格式；pg_restore 可把自定义格式恢复到目标库',
        '迁移前应比对源库与目标库的 schema（表、列类型、约束、索引），避免因默认值、字符集或时区差异导致数据错误',
        '只要把正在写入的 SQLite 主数据库文件直接复制到另一台机器，就能得到一致性备份，无需任何额外措施',
    ],
    answer=[0, 1, 2],
    explanation='选项 A 正确：SQLite 提供 .backup 与 VACUUM INTO 生成一致性副本；直接复制文件需要保证无写入（或同时复制 WAL/journal 等），否则可能得到损坏或不一致的副本。选项 B 正确：pg_dump 是逻辑备份，自定义格式需用 pg_restore 恢复，并支持选择性恢复。选项 C 正确：迁移前比对 schema 可提前发现类型、默认值、字符集、时区等问题。选项 D 错误：直接复制正在写入的 SQLite 文件（尤其 WAL 模式下）可能丢失 WAL 中的修改或得到不一致状态，不属于可靠备份。',
)

# ---------------------------------------------------------------- ch10-n04 性能诊断
add(
    id='db-c10-n04-q1', type='single', nodeIds=['db-c10-n04'], difficulty='较难',
    prompt='在 PostgreSQL 中定位慢查询并优化，下列做法正确的是：',
    options=[
        '先开启慢查询日志（如设置 log_min_duration_statement）定位耗时 SQL，再用 EXPLAIN (ANALYZE, BUFFERS) 查看估算/实际行数与缓冲命中，最后针对性加索引或改写查询并对比优化前后耗时',
        '直接给表中所有列都建立索引，索引越多查询一定越快',
        '只看 EXPLAIN 的估算行数即可判断性能问题，无需实际执行语句',
        '只要查询的 WHERE 条件中有列，就一定会走索引，因此无需检查执行计划',
    ],
    answer=0,
    explanation='性能诊断的合理顺序是：用慢查询日志或 pg_stat_statements 定位问题 SQL → 用 EXPLAIN (ANALYZE, BUFFERS) 查看计划与实际执行情况（估算行数与实际行数偏差、Seq Scan/Index Scan、缓冲命中）→ 根据原因（缺索引、统计信息过期、SQL 写法导致索引失效等）优化 → 在同一数据与负载下对比优化前后耗时。选项 B 错误，索引过多增加写放大与优化器负担；选项 C 错误，EXPLAIN 不加 ANALYZE 只有估算，可能严重偏差；选项 D 错误，函数包裹索引列、类型不匹配、选择率过低等都会导致不走索引。',
)

add(
    id='db-c10-n04-q2', type='fill', nodeIds=['db-c10-n04'], difficulty='基础',
    prompt='SQLite 没有 EXPLAIN ANALYZE，但可用 EXPLAIN QUERY PLAN 查看查询计划；若输出中某张表对应 SCAN 而不是 SEARCH，通常说明该查询对该表做了全表____，可考虑为该表的过滤列或连接列建立索引。',
    answer=['扫描', '遍历', '全表扫描'],
    explanation='EXPLAIN QUERY PLAN 的输出中，SEARCH 表示 SQLite 使用了索引（或 rowid）定位行，SCAN 表示对该表做了全表扫描。出现 SCAN 时应检查查询的 WHERE/JOIN 条件列是否有可用索引、条件是否对索引列使用了函数或类型转换；建立合适索引后重新查看计划，确认变为 SEARCH 并用实际查询验证性能变化。注意小表全扫可能比走索引更快，应结合数据量与实测判断。',
)

add(
    id='db-c10-n04-q3', type='short', nodeIds=['db-c10-n04'], difficulty='较难',
    prompt='某 PostgreSQL 查询执行计划中出现 Seq Scan on orders (actual time=850.2..850.5 rows=1500 loops=1)，而 orders 表有 500 万行，过滤条件为 customer_id = 42，customer_id 的取值较分散。请回答：\n（1）说明 Seq Scan 与 Index Scan 的差异，以及该查询可能未走索引的原因；\n（2）给出优化步骤（从统计信息、索引、SQL 写法三方面），并说明如何验证优化前后的效果；\n（3）若该查询改在 SQLite 上执行，如何用 EXPLAIN QUERY PLAN 判断是否命中索引？',
    parts=[
        {'id': 'p1', 'label': '（1）Seq Scan 与 Index Scan 差异及未走索引原因', 'points': 3,
         'reference': 'Seq Scan 顺序读取整张表的全部数据页，适合需要读取表中大部分行或小表的查询；Index Scan 先通过索引定位满足条件的行，再按需回表取整行，适合选择率高（返回行占比小）的查询。该查询在 500 万行上只返回 1500 行（选择率约 0.03%），理论上适合索引；未走索引可能因为：customer_id 上没有索引；已有索引但统计信息过期导致优化器估算返回行数远大于实际；或该列上有函数/表达式导致普通索引无法使用。'},
        {'id': 'p2', 'label': '（2）优化步骤与前后效果验证', 'points': 4,
         'reference': '步骤：① 统计信息——执行 ANALYZE orders（或检查 autovacuum 是否及时），让优化器获得准确的列分布与选择率；② 索引——在 customer_id 上建立 B 树索引（若查询还要返回其他列且回表代价大，可评估覆盖索引/包含列索引）；③ SQL 写法——避免在 customer_id 上套函数或隐式类型转换，保持条件可直接使用索引。验证：在同一数据与相近负载下，对优化前后分别执行 EXPLAIN (ANALYZE, BUFFERS)，记录计划类型（Seq Scan→Index Scan）、actual time、actual rows、Buffers shared hit/read，并重复多次取稳定值，形成可复核的对照。'},
        {'id': 'p3', 'label': '（3）SQLite 中判断索引命中的方法', 'points': 3,
         'reference': '在 SQLite 中对同一查询执行 EXPLAIN QUERY PLAN SELECT ...，查看输出：若对应表的访问方式为 SEARCH（如 SEARCH orders USING INDEX idx_customer_id (customer_id=?)）说明使用了索引定位；若为 SCAN orders 说明做了全表扫描。可对比建索引前后的计划变化，并在真实数据上用实际执行验证；同时注意小表全表扫描可能比索引更快，应结合数据量与实测结果判断。'},
    ],
    explanation='本题综合考查执行计划阅读与优化闭环：Seq Scan 与 Index Scan 的适用条件、统计信息/索引/SQL 写法三类原因与优化手段，以及用 EXPLAIN (ANALYZE, BUFFERS) 和 EXPLAIN QUERY PLAN 做可复核的前后对比。答案强调用真实数据验证，不能只看估算行数。',
)
