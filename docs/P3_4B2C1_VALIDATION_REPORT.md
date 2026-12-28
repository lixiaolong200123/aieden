# P3.4B-2C-1 · 离线审计验收

[交谈机会审计](P3_4B2C1_ENCOUNTER_AUDIT.md) · [结构化结果](../reports/p34b2c1/summary.json) · [工具与测试](../tools/eden_encounter_audit/)

本次验证的对象是两条封存轨迹上实际分配的选择机会。真实模型出站 0 次，新增模型费用 0 微元。未读取凭据、生成付费清单或消费授权。未改正式行为、人物动机、菜单、记忆、提示词、四轮规则、日程、Cocos、历史证据或原测试。停留在 P3.4B-2C-1。

## 环境与入口

开发前 main 和远端基线均为 `9ff37ead285f418662ac457e5a20d0a4827460ba`。未发现适用的 AGENTS.md。原工作区只有用户未跟踪任务书，未纳入交付。旧版 history.sources 校验旧树文件内容、可执行位和受保护目录的额外文件，experiment.terms 还绑定包文件。新增实现全部位于根目录 tools 下。没有修改旧白名单、版本或摘要算法。

从仓库根目录使用项目虚拟环境。以下命令分别用于核验旧封存、运行合成和历史审计、重建公开报告、执行新旧测试。

```zsh
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE
export PYTHONPATH=eden-server/src
./scripts/run_eden_people_local.zsh --replay A
./scripts/run_eden_people_local.zsh --replay B
.venv/bin/python -m tools.eden_encounter_audit --synthetic
.venv/bin/python -m tools.eden_encounter_audit --history
.venv/bin/python -m tools.eden_encounter_audit --history --write
.venv/bin/python -m pytest -q tools/eden_encounter_audit/tests
.venv/bin/python -m pytest -q eden-server/tests/test_people.py
.venv/bin/python -m pytest -q eden-server/tests
.venv/bin/python -m eden.p34b2b.history
.venv/bin/ruff check tools
.venv/bin/ruff format --check tools
git diff --check
```

`--synthetic` 只使用合成世界和公开数据。`--history` 需要原所有者的完整本地证据，默认仅输出脱敏 JSON。加 `--write` 会重建 summary.json 和交谈机会审计。工具先核对旧公开 B 请求数及区间分钟。缺少私有原件时返回状态 3 和 verified=false，保留已有报告。摘要、映射、账本或回放错配均拒绝通过。不要并行调用同一解释器内的探针，原引擎使用进程内临时替换。

## 验证记录

|项目|通过|失败|跳过|口径|
|---|---:|---:|---:|---|
|原有测试|695|0|0|整个 eden-server/tests，含下行|
|其中 test_people.py|50|0|0|工具加入后单独复跑，未重复计数|
|新增专项|40|0|0|独立测试目录|
|唯一测试合计|735|0|0|实际 pytest 收集结果，按 JUnit 的测试类路径及含参数的测试名复核去重|

原套件有一条 Starlette TestClient 弃用警告。开发中合成 mutual 用例曾错误预期六次检查都会获得菜单。核查后按原引擎的六次检查、四次生成、四次展示、四次提交验证，并检查每项资格。真实两轨迹分别是六次检查全部提交。合成抵达菜单的目标在选择后才写入 Batch.bindings，构造时按 review.targets 的本人映射验证。普通菜单始终要求已存在的动作绑定一致。

- 原 A、B 回放在开发前启动，加入工具后重新执行。A 完整配对，B 完整晚间。原 verified 通过历史只读副本重算诊断与 G0/G1 pair，对照封存 comparison。原 prepare 同时复核旧有隔离寻找诊断，该部分不进入自然样本。A 用于校验 18 笔及同输入随机性，B 和 G1 分别按其自身命令、采用记录及检查点重开。
- 分别执行旧版验收入口中的离线检查，避开会生成授权清单的预演入口。旧版回归在原 history.versioned 创建的临时版本树内运行，使用原有 OLD 和 BASE。重复执行的旧测试不额外累计。六轮共 10085 条采用记录、旧四组双策略新进程回放、36 组合、B-2 双实验和 B-2A 双世界封存复验通过。B-2A 的 18 个合成世界分别完成生成和新进程验证。两次独立的旧版历史验收进程均正常退出。另在 guarded 内执行原 p34b2a.regression.regression，事件、两种整段终点、冷重开、60 分钟、5 分钟、随机、逐分钟和 step 共九种切分均为 139 个边界，业务签名前缀均为 `c242668d0963`。
- 两个新进程独立执行本工具历史审计，标准输出与写入的 summary.json 经 cmp 字节一致。专项测试还从该 JSON 重建 Markdown 并逐字比较。合成测试比较无探针、插桩与分块三种轨迹签名，同一进程两次与另一进程一次的结果一致。检查点全量相等，包含命令、世界、事件、采用、请求映射与摘要、窗口、私有日志、轨迹和 B 的个人记忆。分块比较沿用原 Day.signature，排除命令切分相关的版本、事件编号、运行标识和执行键等字段。临时路径、耗时不进入公开结果。
- 负例覆盖原件缺失、摘要篡改、重新计算摘要后仍与原采用不符、展示编号重复、局部代号与绑定错配、原件写入、网络与秘密读取。负例均使用测试替身或临时文件。合成还验证空房、旁人、重逢、同时抵达、三人同室、换房、睡眠、离场、角色覆盖、单决定多目标、窗口差异、受保护活动、复核优先级、实际抵达补充、未送达及双方发言等。

## 证据与输出字段

- **已结算状态**由 Day.sample 在相邻边界之间展开，每人每日 1440 行。timeline 按分钟索引三人活动、位置和本人可见集合，前一分钟用于左边界判定。移动完成时另记录当刻可见者。已结算物理段按人对与房间分组，visibility 用半开区间和按 pair 顺序的两个布尔值压缩感知。no_new_event 表示无新决策边界的持续时间。分段统计不使用决策数乘时长。
- **直接观测**在 parallel.schedule、prepare、Windows.filter、resolve/commit、review.arrivals 和 Gateway.invoke_batch 捕获。每个 events 元素按轨迹、sequence、边界号和方向定位。phases 中 1 表示移动完成后，2 表示 prepare 完成，3 表示产生请求，4 表示批次动作应用后。moves_before 记录批次内的移动完成序号和进入者。离场须有当刻同室、相同房间、无重新进入及提交后移动证据。segment 为零基索引，null 单列瞬时或未归段事件。缺少 filter 或 route 表示该路径未运行。self 和 other 中的可用性为同一阶段的只读状态复核。
- **投递**只计通过原账本、正文摘要、展示编号逆映射、局部人物及选项绑定核验的真实模型决定。确定性动作、仅构造和回放不新增投递。sources 仅保留相关窗口的脱敏菜单，数组依次为展示编号、动作、目标、活动和房间。commit 关联实际 resolve、所选动作及更新后的状态。options 依次计候选和选择。提议按 pending 发起关联，实际送达沿用原接收人直接知情证据，双向要求同一提议下双方均有发言。回应率按接受或拒绝除以送达计，沉默另列。
- **隔离假设**从原决定前的 Draft 深拷贝独立重建，复用临时回放库中的只读记忆查询。仅在副本改变一项检查，使用原菜单构造、排序、个人投影和 DYN 参数，拦截于模型决定之前。trial.picks 是未投递的假设编号。trials 按时刻和本人合并。每次前后核对世界、个人记录、五项状态、随机流、窗口、菜单和采用记录。与日程复核或受跟踪移动重叠时不强行试算，标记无法隔离。两次自然相遇无这类重叠。
- **隐私与限制**使用 offline、拒绝传输替身、原数据库只读模式、私有临时目录和封存前后摘要复核。逐分钟状态只在本地内存，临时回放库随上下文清理。未提交真实正文、回答原文、密钥、私有执行键或逐笔账本。未复验线上服务、供应商扣款和未发生的居民回答。真实资料完整，没有用合成结果填补历史空白。
