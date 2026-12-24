# Project Eden P2.3 社会交互系统验收报告

**121 项测试通过，0 失败，0 跳过。六次 12 人 social 验收全部完成。外连尝试、真实模型调用和模型费用均为 0。** 停在 P2.3，等待总设计师审查。

[机器可读统计](p2-3-results.json) · [三个受控案例](p2-3-cases.json) · [协议样例](../shared/examples/activity/social.json) · [运行说明](../README.md)

## 基线与复验环境

实际 HEAD 和审查基线同为 `7de53a57471d74016baa67e6cab1c51e801dd985`。初始工作树只有未跟踪的 Eden_P2_1_P2_2_Codex.md 和 Eden_P2_3_Codex.md。Darwin arm64，Python 3.11.18，仓库 .venv。已核对任务书、README、项目状态、上一阶段报告、架构、协议、存储和原有测试。未修改两份任务书、旧实验库和旧实验产物，未提交或推送。

开发前 76 项测试通过，用时 8.22 秒。前后均在临时副本运行原 life 验收脚本，各六次。原 seed=1 的 7 日和 30 日摘要前缀分别为 92c5b1cfee68 和 b3a20fcd89ab，与上次一致。原 30 日有 364 份计划、738 次改选，均为 unavailable，中断 0 次。习惯改为显式配置或独立抽样后，life 的 7 日和 30 日摘要为 707381db0a56、cdcd683c741e。30 日仍为 364 份计划，674 次改选均为 unavailable，本地动作 16198 次。日程和资源竞争随习惯分布变化。最终测试用时 14.10 秒，仅有原 Starlette TestClient 对 httpx 的弃用警告。

### 实际命令

在根目录运行。下列临时副本步骤在开发前后各执行一次。TypeScript 使用本机已有缓存，没有下载依赖。

```bash
source .venv/bin/activate
export PYTHONPATH=$PWD/eden-server/src
git rev-parse HEAD
git status --short
python -V
uname -sm
pytest -q
d=$(mktemp -d)
mkdir "$d/docs" "$d/scripts"
cp scripts/life_acceptance.py "$d/scripts"
cp -R configs "$d"
python "$d/scripts/life_acceptance.py"

python -m eden validate
python scripts/contracts.py
python scripts/social_cases.py
node /Users/mac/.npm/_npx/2db181330ea4b15b/node_modules/typescript/bin/tsc --noEmit --strict shared/world.ts
python -m pytest -q --tb=short
ruff check eden-server scripts
python scripts/social_acceptance.py --output-dir docs
python -m eden social --days 7 --seed 1
python -m eden social --days 30 --seed 1
git diff --check
```

测试、案例和实验使用独立临时 SQLite。pytest 与验收脚本拦截 socket.connect 和 connect_ex。六次 social 的 network_attempts 为 0。两个 CLI 的摘要已分别与验收结果核对。未读取真实密钥，未接入模型端点。HTTP 和 WebSocket 采用进程内 TestClient，本轮未启动真实网络端口或 Cocos。

## 验收对照

|组|结果和证据|
|---|---|
|T01 基线|原测试文件全部保留，新增 45 项。test_pressure 覆盖 07:20、07:59、08:00 提醒，双中断、短睡、长工作、延迟进餐、单工作位和同分钟提醒。test_knock 覆盖阅读中来访与生理积分。test_habits 核对显式习惯、姓名与编号交换、种子分流。test_no_social 验证 life 关闭社交。|
|T02 自主性|test_solitary 全员连续三日无提议、无发言，仍跨日规划。test_no_target 不空调决策器。test_walk_exit 和 test_joint_meal 使用正式引擎独立决策。默认 Mock 在合法目标中抽样，允许不行动，没有固定配对或关系分。|
|T03 邀请|test_decline_exact、test_silence、test_counter、test_withdraw、test_simultaneous、test_cancel、test_remote_no_reply、test_cooldown_options 覆盖左闭右开期限、两次反提议、合并选择、爽约、取消、离开与单向冷却。test_resources 验证只剩一个工作位时双方都拿不到座位。|
|T04 中断|先写 test_tight_continue，在旧代码观察到 440 分钟错误中断，仅执行 20 分钟。修复后在 480 分钟连续完成 60 分钟。test_twice 得到 20、10、30 分钟三段。旧 test_read 保留。test_resource_continuation 验证共读 7 分钟退出，两席同刻释放，原结束任务失效。|
|T05 隔离|test_differential 在重名世界中只换随机标记，比较第三人实际请求含选项、快照与逐条公开消息，去除运行和世界标识后相等。转述仅保留直接陈述者。公开加入、迟到旁听、退出优先、撤销、许可消耗、房满、房主离场、无应答与重连均有测试。|
|T06 一致性|test_delay、test_steps 比较响应先后、逐分钟与长推进。test_repeated、test_technical、test_cancel_provider、test_retry_social 覆盖重复、失效、取消、提供者异常和私有表事务失败。成功响应复用，技术异常不记拒绝。原 test_late 覆盖暂停和切换分支。|
|T07 持久化|test_restore_walk 分别在 421 待答和 423 在途存取。test_restore_chat 在 423 发言后存取。test_seven_day_fork 先存第 3 日，再让父运行多走 800 分钟，恢复后续跑 4 日。业务事件、私有日志及归一化最终状态逐条一致。test_reject_v2 验证旧版拒绝且原运行未变。|
|T08 分析|test_manual 在手算样例上加入重复目标、单目标和未选记录，甲仍为 A=2、E=5/6、差值 7/6。test_reconnect 按公开游标连续重建，核对 HTTP、重连快照和隐私。test_social_sample 验证 Schema 和 Python 契约。|
|T09 长期运行|下表六次全部完成，完整性检查均 ok，外键检查为空，最终状态重新读取相等。同 seed 各项统计除运行编号和实耗外一致，两种时长换 seed 后摘要均不同。|

调试中，散步用例最初漏算了等待段的实际积分，按 3 分钟移动、6 分钟步行和 71 分钟阅读或等待复算，饥饿为 0.0658。转述夹具最初在主动机会之外请求新会话，仅发生一条私语。改为自然告别，在恢复自由活动时发起下一段对话。两项均重新执行。压力事件和指定发言只在受控夹具中出现。

## 12 人离线实验

实耗为创建、启动、开启 social 与推进提交的 perf_counter 秒数，不含事后分析。摘要按序覆盖公开业务载荷及私人日志正文，不含运行 UUID、控制事件和实耗。终点分别为绝对分钟 10500、43620。

|天数|seed|秒|公开事件|私有记录|快照|摘要前缀|
|---:|---:|---:|---:|---:|---:|---|
|7|1|1.5348|9010|17428|168|0d117b6088d3|
|7|1|1.7202|9010|17428|168|0d117b6088d3|
|7|2|1.3809|8945|17176|168|ae8b088e1a93|
|30|1|6.0111|38083|73178|720|efd9e8d93cfe|
|30|1|6.0185|38083|73178|720|efd9e8d93cfe|
|30|2|5.9208|38211|73842|720|bb095adde925|

各居民至少每天平均两餐、360 分钟睡眠、一次移动且自由活动大于零。最长连续等待、最长未移动间隔和最长进餐间隔均计入观察窗边界，六次最大值分别为 218、835、1123 分钟，未发现无限等待。本阶段未用最低交谈次数、冲突次数或中断次数作为通过条件。

|天数 / seed|机会总数|零 / 单 / 多目标|主动选人|未主动|主分析分母|同处人对分钟|会话 / 发言 / 截断|共同开始 / 完成 / 退出|
|---|---:|---|---:|---|---:|---:|---|---|
|7 / 1|252|0 / 6 / 246|153|99 / 252，39.29%|149|86644|3 / 14 / 2|5 / 3 / 2|
|7 / 2|252|1 / 4 / 247|142|110 / 252，43.65%|139|91143|4 / 24 / 4|3 / 1 / 2|
|30 / 1|1080|1 / 17 / 1062|644|436 / 1080，40.37%|634|364139|15 / 73 / 10|15 / 7 / 8|
|30 / 2|1080|1 / 12 / 1067|651|429 / 1080，39.72%|641|371579|14 / 68 / 11|19 / 10 / 9|

主动选人含邀请、搭话、私语、加入、找人和敲门。找人只依据旧线索。30 日 seed=1 中 288 次寻找有 83 次找到，205 次未见。157 次敲门有 26 次许可和 21 次实际入内。115 次初始共同活动邀请经 30 次反提议形成 145 份提议，20 份接受、23 份拒绝、62 份到期、10 份撤回，余下 30 份被反提议替代。接受后 4 次取消、1 次爽约。全类答复选择 221 次，其中主动沉默 74 次。公开发言 39 次、私语 34 次。全场房满 672 次、房主需留场 3 次、模型故障 0 次。各类提议和动作详见 social.by_activity、actions 和 meeting_events。

有向主分析只取主动选人且至少两个不同合法目标的时刻。同人多个动作去重，按候选人数倒数累加 E，无机会记 null。每次实验的 social.pairs 含 132 个有向人对及反向结果。30 日 seed=1 的 A01→A02 有 52 次可选，A=8，E≈5.3340，差≈2.6660。反向 51 次可选，A=7，E≈4.9359，差≈2.0641。同处 5394 分钟。数据只验证机制，不能推出偏好或关系。

## 请求与成本

从 07:00 起每 1440 分钟为一天，分母分别为 84 或 360 居民日，包含零值。P95 取向上取整的次序统计量。daily 按类别、居民、日保存完整计数，calls 含汇总，reasons 为合并前各类触发的出现次数，over17 按居民日展开。计划加合并决策为潜在请求。其余分类可交叠，不能相加计费。

|天数 / seed|潜在总数|均值|P95|最大|超过 17 的居民日|
|---|---:|---:|---:|---:|---:|
|7 / 1|841|10.0119|28|35|11|
|7 / 2|784|9.33333|31|37|7|
|30 / 1|3252|9.03333|25|38|26|
|30 / 2|3516|9.76667|29|39|38|

|30 日 seed=1|总数|居民日均值|P95|最大|
|---|---:|---:|---:|---:|
|计划|362|1.00556|2|2|
|合并决策|2890|8.02778|24|37|
|生活改选触发|711|1.975|4|10|
|主动选人|644|1.78889|3|3|
|答复选择|221|0.61389|2|4|
|实际发言|73|0.20278|3|6|
|本地自动动作|17550|48.75|56|70|

30 日 seed=1 的 A11 第 15 日出现 38 次潜在请求，含 20 次共同活动参与确认、3 次发言轮次与 3 次听者选择。全场 participation 为 460 次。保留每分钟退出权和合法回应，未按 17 次截断。所有提供者均为本地 Mock，未做未来报价。

## 三条可追溯案例

均来自 scripts/social_cases.py 的独立受控夹具。下列 ordinal 是案例文件 private 行号字段，sequence_number 是 business 公开事件序号。私有案例仅供可信审查。

1. **walk** 在 421 提议、422 接受，ordinal 9、20。423 双方分别赴约，29、33。424 到齐并开始，45、46、51、52。439 完成，117、119。两人各读 2 分钟后恢复 58 分钟，498 结束，公开序号 26、27。
2. **decline** 在 420 开始限时阅读，439 邀请，440 合并提醒与拒绝，ordinal 21、32。480 双方均读满 60 分钟，公开序号 16、17，无重启。
3. **relay** 在 423 的 ordinal 48 只有 A02 听到 A01 的标记，49 是 A02 的事实。原会话自然结束后，427 的 109 是 A02 依据 49 做的公开转述。A03 仅在 111 收到来源为 109 的直接陈述，无原始私语事件。再生案例会更换随机标记和运行编号。

## 改动与边界

配置、CLI、生活逻辑、引擎、模型、世界校验、存储、API 错误处理、统计和协议生成物均有更新。新增 social.py、social_metrics.py、四个测试文件及两个离线脚本。[架构](ARCHITECTURE.md)、[数据库](DATABASE.md)、[协议](PROTOCOL.md) 和 [项目状态](PROJECT_STATUS.md) 已更新。

存档升级为 v3。旧库未记录独立习惯，拒绝直接续跑，未迁移或覆盖旧库。沿用单写进程，未提交批次的成功响应与故障计数在进程内缓存，重试成功才落账。未验证进程崩溃和跨平台复现。个人可见记忆为有限窗口，原始审计和全屋观察视图都不能作为居民输入。默认门牌映射基于已见过的人，搜索只尝试已知相邻公共地点。模拟参数未做社会学或生理校准。

P3 可复用 observe、build_options、DecisionContext、ActionIntent、bind、Batch.prepare / resolve、Draft.resolve_batch、Store.commit / private_history 及 directed。未启动 P3。
