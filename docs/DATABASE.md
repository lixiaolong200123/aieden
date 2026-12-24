# SQLite 存储

默认 data/eden.sqlite3。Store 每次连接启用外键，命令以 BEGIN IMMEDIATE 开始，核对 (run_id, version)，一次写入元数据、实体、事件和本命令经过的所有存档。事务提交前不发布状态。数据库中的状态含私有人格，不应作为客户端数据源。

|表|主键|其他字段与用途|
|---|---|---|
|runs|run_id|branch_id 固定 main，world_id、parent_snapshot、config_digest、config_json、created_at|
|simulation_metadata|run_id|version、state，最近已提交的完整 JSON|
|residents|run_id, id|body，身份、物理、人格、依恋、运行状态|
|rooms|run_id, id|body，占用者、房主、资源与连接|
|resources|run_id, id|body，持有者与每人占用起止分钟|
|events|run_id, sequence|minute、kind、category、body，顺序追加|
|world_snapshots|snapshot_id|run_id、minute、sequence、state、created_at|

各子表的 run_id 引用 runs。parent_snapshot 是指向旧快照的逻辑关联。timeline 索引覆盖 events(run_id, minute)，saves 覆盖 world_snapshots(run_id, minute)。created_at 为 SQLite UTC 时间，仅作审计。配置副本为合并并经 CLI 覆盖后的 JSON，摘要为键排序 JSON 的 SHA-256。

当前快照格式版本 3，配置版本 1.0。完整状态记录绝对分钟、速度、状态、下次自动保存点、所有实体、授权、在途目的地、等待起点、堆任务、两套序号和五条随机流。随机流由版本、整数数组、高斯缓存构成。通过 JSON 和 Pydantic 载入，检查摘要、时间、实体编号、随机流与队列。使用同一 Python 小版本复验。自动保存从起点每隔 60 虚拟分钟触发，也可在任意已提交状态手动保存。

服务重启读取最新创建运行的 metadata。restore 则新建 run，沿用原 world_id 和序号，首条记录为 WORLD_RESTORED。旧事件仍归父运行。拼接历史时沿 parent_snapshot 追溯父 run 至快照的 sequence（含），再追加子运行，重复此过程可处理多次恢复。latest 只在活动 run 或显式 source_run 内取最后插入的存档。无存档直接报错。CLI 需给 --source-run 或具体快照 ID。

```sql
SELECT run_id, category, kind, count(*) FROM events GROUP BY run_id, category, kind;
SELECT snapshot_id, run_id, minute, sequence FROM world_snapshots ORDER BY rowid DESC LIMIT 5;
SELECT run_id, id, json_extract(body, '$.physical.location_id') FROM residents;
PRAGMA integrity_check;
PRAGMA foreign_key_check;
```

## 自 v2 引入的生活状态

新增 private_log，主键 (run_id, ordinal)，另存 owner_id、minute、kind、source_sequence、body。experience 的来源是同运行公开事件序号，其他审计项的序号为当时公开游标。索引 personal 按运行、主人、种类和序号组织。计划、阈值、选择、执行、失败和经历与实体、队列和公开 events 在同一事务提交。个人经历在写入时按主人分桶，快照只带每人最近五条可见事实。新分支继承当时的窗口，不查询父运行后续记录。全量私有历史沿 parent_snapshot 追溯，以对应 state.audit_sequence 为包含上界。

快照含 routines、活动及剩余量、计划版本、需求值与布防、冷却、连续超限计数、最近经历、待用 permissions、独立 admissions 和任务堆。只保存已结算的批次边界。提供者等待或重试期间拒绝额外存档并写警告，未提交响应缓存仅驻内存。进程重启从最后成功事务继续。读取时校验任务与活动、阈值和随机流。旧 v1 或无来源授权会报错，无自动迁移，不可直接用于 v2 续跑。

## v3 社交与恢复

旧 v2 没有持久化习惯，无法可靠还原未显式指定的习惯抽样及后续日程。读取器明确拒绝 v1、v2，不在原库做数据转换。新实验请使用独立空库。配置摘要包含居民习惯与社交参数，随机流快照保留原有五条流，按键派生的选择使用存档中的种子、分钟、版本和个人状态。

social 为空代表关闭。开启时保存待答提议与通知记录、约定及到场、发言顺序和轮次、每日时段使用位置、最近所见、搜索目标、私人事实窗口、提议编号和冷却。共享位置、资源、在途权限和活动任务仍只有 WorldState 一份。敲门许可包含 source=knock 和 request。活动完成后释放对象，完整过程按 ordinal 留在 private_log。

opportunity 记录触发、可见人、候选顺序、备选和裁决。proposal 按 key 关联状态，previous 指向前序提议。meeting 每位参加者单独记录区间。conversation、utterance、personal_fact 保存会话、投递名单和有限事实。行的 run_id 绑定分支，跨分支追溯使用 Store.private_history，包含祖先截至快照的私有记录。转述的来源指向说话人已有的个人事实 ordinal，听者事实指向本次发言 ordinal。控制命令与业务事件使用公开 sequence，私有内容均不经展示接口输出。provider_failure 在原命令成功重试时一并入账，未提交的响应与失败计数仅保留于当前进程。

## v4 个人经历与分支

v3 的匿名事实无法可靠还原人物，加载器拒绝 v1 至 v3，不改写历史库。新实验请使用新路径。v4 保留现有表和 personal 索引。runs.run_id 唯一确定一次分支运行，恢复后获得新 run_id，parent_snapshot 指向父存档。展示 branch_id 沿用原协议，检索不单靠它区分分支。

private_log 中 kind=episode 的行以 run_id、ordinal 唯一定位，owner_id、minute 约束可读范围。body.key 是内部关联键，source 是可沿当前祖先链追溯的私有序号，view 是居民可读投影。view.episode 按主人派生，可与本人的选项 request 对接。反提议有新的键并携带 previous，后续答复和履约追加行。input_size 仅存长度和截断标记，execution 记录执行受阻，opportunity.channels 记录实际提供的分渠道候选。

MemoryStore 查询按 owner、kind 和私有上界使用现有索引，人物和约定引用在 SQLite 内筛选。先读本次草稿中已产生的个人行，再读本分支截至命令开始的行，父层上界逐级取快照 audit_sequence 的较小值。每组查询有 LIMIT，旧的八条窗口不承担历史检索。沿用 Store.commit 单事务写入状态、快照、公开事件及私有记录。agenda、recall、leave_after、review、alerts 与活动任务一同进快照。切勿向展示端分发存档或 private_log。

## P3.2 独立账本 v1

存档仍为 v4，旧配置缺省项按旧摘要口径校验。历史 private_log 不迁移，新增 episode.channel 与 input_size 配对字段只写新日志。没有添加世界库索引。每个实验路径独立创建同目录后缀为 .gateway.sqlite3 的本机私有库，PRAGMA user_version 为 1。拒绝未知版本。不得将库、WAL 或 SHM 文件发到客户端或纳入 Git。使用新路径复验，停机后一起备份世界和账本。

attempts 以 attempt 为主键。logical、context、execution、run、mode 定位请求，day 为从实验起点算起的零基日。request 为紧凑请求，response 为经验证的标准化 JSON 回执，binding 校验来源与返回内容的一致性。唯一部分索引禁止同一执行两次完成。recovery 和 replay 索引只用于新账本。记录 rate、reserved、cost、input_units、output_units、status、reason、pid。金额为整数微元。

预留用 BEGIN IMMEDIATE 在同一事务核算累计已结和未决费用、日额、次数和并发数。当前仅一个正式实验阶段，阶段额和总额都以整个实验库为范围。任何分支恢复都不会重置。held 表示在途，unknown 表示需核对，unsent 可释放，已知用量即使超额也照实入账。单进程重启发现其他 PID 的未闭合 fixture 记录，转入 unknown。仅可信本机可用 ledger.reconcile(attempt, (输入字节, 输出字节)) 补结算，不能补执行动作。不得并行启动多个世界写进程。摘要仅用于检测错配，不能防止具有本地数据库写权限的人伪造记录。

## P3.2C 采用凭证与阶段账

世界库增加 adoptions，主键为 (run_id,batch_id,logical)，adopted_attempt_id 唯一。branch_id、context 和 commit_sequence 记录分支、输入摘要及命令提交时的公开事件游标。该表与世界、存档、事件和私有日志同一事务写入。旧数据不补造采用行。回放只查显式来源 run 的采用行，再验证侧库尝试、请求正文、响应绑定和当前投影。缺项或多解报错。侧库新增 replay_sources，从回放尝试指向来源尝试。flash 表示合成传输，live_flash 表示实付路径，实付金额只查阶段库。请将世界库、侧库、阶段库及相关 WAL 一起保管。

独立阶段库 flash.sqlite3 中 experiments 限制新标识与账本类型，charges 按 attempt 存授权实验、北京时间预算日、预留、估算、确认金额、费率、用量、模型标识与消息摘要。transitions 记录预留、派发、回执与核账状态。BEGIN IMMEDIATE 保护并发额度检查。跨运行累计采用确认金额优先、否则估算、再否则预留的口径。预留和未知项阻止继续派发。世界回滚、恢复与换实验标识均不清账。保留文件和备份是本机审计前提，本地管理员删除、替换数据库不在故障恢复保证之内。
