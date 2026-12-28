# P3.4B-2C-2 离线验证

[机会与成本对照](P3_4B2C2_OPPORTUNITY_REPORT.md) · [汇总](../reports/p34b2c2/summary.json) · [代码](../tools/eden_talk_opportunity/)

基线 main 和 origin/main 均为 `334982247d36683dcf4df4e39524f0981fcbc9e5`。未发现适用 AGENTS.md。保留工作区所有未跟踪任务书。原引擎、旧工具、测试、脚本、配置、历史报告及封存均未修改。未改人格、动机、记忆、住宅、窗口、并行、回复期限、四轮或生活规则，未新增奖励、人物提示或 UI。停留在 P3.4B-2C-2。

## 接入和回滚

1. 从 420 重放。Observed 在每一原子边界记录本人经历，DYN 原有五项的时间结算和当刻感知先运行。并行 schedule 让普通活动进入 social.Batch.prepare，eat/rest 进入 parallel.Batch.prepare 特殊分支。新感知取该人的 prepare 前 seen 与目标在场集合之差。原 contacts 或保护分支先生成直接 talk。原 Windows.filter 先执行，只有 fixed 的 spent_face 且该条消失才保留候选证据。没有修改 seen、used 或 window_state。
2. 原生活菜单完成 extend 和记忆构造。review.installed 先判定 schedule_review，再按原旅行标记跑 arrivals，最后传入合并菜单。无原生活边界的单独日程复核没有过滤证据，不触发补充。新增检查按原房间、方向、时窗、双方互见和 talkable 逐一验证。busy、待办、冷却、会面、权限、必须离开和当前回应优先。仅人对明确拒绝或撤回触发额外双向抑制。普通未选与沉默不写拒绝。
3. 既有上下文按原次序追加，不改变原编号与动作的内部对应。展示编号可随合法排列改变。独立菜单从 review.context 获取原 continue，保留受保护活动剩余时间或合法等待。无保持项不发。以个人投影、DYN、原 M 可见范围和长度上限预构造，复用时核对 options 外数据，拒绝额外截断。只装入精确 talk。原 Gateway 最终请求再逐项逆排、校验 pick-v1 和本人局部别名。选择按展示编号逆解，经原 validate 和 bind，收齐同刻回答再应用。
4. 新决定选继续时移出生活执行集合，原活动或既定安排自然推进。选 talk 时交由原 Batch.resolve 与 resumed，走原提议、回应、仲裁、会话、生活恢复。Windows.resolve 仅对原 offer 路径 commit。每个 Day.commit 复制附加状态，成功才替换。失败注入检查世界、命令、附加账本和补丁恢复。独立 snapshot / resume 按版本、摘要及原命令重建，不向模型发送判定状态。单进程有作用域补丁，同一解释器内不要并发运行多个 Day。
5. 方向按绝对窗口起点（含世界日）、本人、目标记账。物理段按无序对，从当前边界前已结算的半开区间累计。移动实际清空 location_id 才离开，目的地标签不决定分离。持续同室、同室睡眠、房间一起变更都不增加分离。重返同室中断间隔，零分钟展示可记方向，不能提供已结算前段。每窗每对一个重逢段，双向先统一判断再提交。每人每窗 2 个含补充的决定，每晚全世界 6 个新建主动决定。超额整批丢弃新建部分，保留原决定。两数均为离线参数。

## 复现

从项目根目录执行。各命令默认只向标准输出报告结果。最后一条汇总命令需要完整本地证据。缺原件时保留既有报告，缺文件返回 verified=false 和状态 3，摘要或映射不一致拒绝通过。合成入口独立可用。

```zsh
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE
export PYTHONPATH=eden-server/src
.venv/bin/python -m tools.eden_talk_opportunity --synthetic
.venv/bin/python -m tools.eden_talk_opportunity --history
.venv/bin/python -m tools.eden_talk_opportunity --offline-branches
.venv/bin/python -m tools.eden_talk_opportunity --all
.venv/bin/python -m pytest -q eden-server/tests tools/eden_encounter_audit/tests
.venv/bin/python -m pytest -q tools/eden_talk_opportunity/tests
.venv/bin/python -m tools.eden_encounter_audit --history
./scripts/run_eden_people_local.zsh --replay A
./scripts/run_eden_people_local.zsh --replay B
.venv/bin/ruff check tools/eden_talk_opportunity
.venv/bin/ruff format --check tools/eden_talk_opportunity
git diff --check
```

配置入口为 Experiment 的 policy 参数，默认 BASE。TARGET 和 REUNION 仅由离线驱动显式启用。threshold 默认 30，可取 15、30、45。shadow 只构造假设，原回放始终采用封存菜单和选择。实际分支从 1155 起只使用离线选择，未调用授权或付费清单入口。每个夹具先按语义选合法动作，再经展示排列和逆映射。保持时优先继续，再依次考虑安静、独处、等待等合法项。缺失指定行为时按固定顺序回退。单方夹具的 BASE 因指定发起者没有 talk 而保持。互选的 BASE 仅有一方可提出。

## 验收记录

|唯一 pytest 节点|通过|失败|跳过|
|---|---:|---:|---:|
|eden-server/tests|695|0|0|
|C-1|40|0|0|
|本轮|58|0|0|
|合计|793|0|0|

按 JUnit 类路径及含参数节点名去重。原套件一条 Starlette TestClient 弃用警告。开发中合成再次选择先误判为达到 30 分钟，实际 [1246,1269) 仅 23 分钟。保留 30 阻断、15 放行两个断言。三人同名测试采用独立合成副本和从当刻开始的同名观察簿，旧个人记录不能直接套用变更后的合成身份。

- BASE 与无适配层的合成全量检查点相等。无候选、构造失败及额度不足时同样逐项相等，含原请求摘要、映射、选择、事件、窗口、DYN 轨迹和个人记录。核对随机状态。直达、分段、逐分钟、序列化检查点重建、独立分叉及新进程复验通过。跨命令切分使用原 Day.signature，内部状态另算摘要。
- 专项覆盖 1、29、30、31 分钟，短离开重返、零分钟相见、跨日跨窗、仅第三人新到、其他 FACE、反向冷却、受保护活动、同名错绑、重复提交、遍历顺序、三次重逢、本人和整体上限、构造及提交失败。三人副本从原 filter 到构造和 resolve，验证已有复核加两目标、剩余一笔时拒绝两笔新建、剩余两笔时一起保留、两方向同刻向一人提议。该夹具没有作为历史样本。两人夹具完整推进至终点。
- A、B 原只读回放分别确认完整配对与完整晚间。C-1 --history 标准输出和旧汇总 cmp 一致。G1 与 B 在五个只读条件下分别核对全量原检查点，假设记录独立。前后核对旧封存清单、原件摘要和已消费标记。未重签、重置或写入历史。
- 实验和回放复用 guarded、offline、只读原库、临时副本及拒绝传输替身。离线实验凭据读取、模型出站及新增费用均为 0。拒绝路径测试只触发替身。GitHub 同步独立于离线实验。未验证线上生成、供应商扣款、真实意愿或多晚统计效果。未制作实付入口。

JSON 的 fixed 存历史菜单及假设增量，requests 和 outcomes 始终是原值。branches 为模拟采用。segments 依次是起止、房间、人对和获展示方向的发起者。instant 单列未归段展示。first 和 versus_B 分别比较同夹具 BASE 与原 B，依次为决定上下文、所选动作、业务世界、分钟活动或位置的首次差异，null 表示未发生。费用栏 reserve、extra_reserve 为工程预留微元。无分母时为 N/A。未入库正文、私有数据库、执行键、授权或逐笔费用。

分别在独立进程运行 --history 和 --offline-branches，与 --all 的相应字段逐项相等。测试节点不因独立复跑而重复累计。
