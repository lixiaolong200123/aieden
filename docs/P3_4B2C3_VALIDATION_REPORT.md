# P3.4B-2C-3 · 请求计数与验收

**漏洞已复现并修复。离线验收出站 0，后续经本地授权的 A 已完成 6 次，B 仅预注册。** [预注册及实测结果](P3_4B2C3_EXPERIMENT_A.md) · [脱敏汇总](../reports/p34b2c3/summary.json)

基线 main 为 `a1335516531c5974edf6b0dc4d49fc33196e6522`。未发现适用 AGENTS.md。未跟踪任务书全部保留。未改服务端、历史白名单、封存、已消费标记和旧报告。

## 复现与修复

基线先跑原 --all 并与 C-2 发布文件逐字节核对。沿用 test_three 的 1220 三人同室同名副本，A02 由 review.context 保留合法 continue，经 enrich 及 Gateway.prepare 验证 rule 无模型正文。个人额度可用，设当日已新增 6。先写测试，旧版 test_admission[6-False-rule] 实际保留 1，期望 0。两个目标合并为 social 一份，报价 14872 微元。修复后满额保持原规则决定。

|原路径|增补成功时新增 / 个人展示|6/6|回复归属|
|---|---|---|---|
|无决定|1 / 1|拦截|独立决定，继续保留原活动，talk 交原仲裁|
|rule 或 local 无正文|1 / 1|拦截|已有决定，保留原回复处理|
|已有模型正文|0 / 1|可复用|原路径，统计字节和报价差额|
|未构造成功或不补充|0 / 0|原样|原路径|

- 新增按最终模型正文从无到有判断。原投影失败放弃补充。独立决定仅用于回复、继续与计划恢复。每个边界先按居民合并，再统一验额。5/6 可放一项转换，转换和独立新建同时需要两笔则均放弃，4/6 可同时通过。保留可复用项。派发前核对同刻集合、报价含正文摘要、展示逆映射及目标绑定。真实付款要求整份请求预留。
- 新增 = 独立 + 转换。个人每窗 2 次，重复事件不重记。业务账本仅成功提交后替换，快照含新版计数和摘要，resume 重放核对。C-2 汇总仅按旧字段计算比较指纹，独立快照使用新版本。shadow 只记假设机会，原决定仍按历史采用。真实出站和结算另存 SQLite，业务回滚不撤销出站。
- 真实调度的合成保持夹具只在 1219 为 A03 独立增补，原有 A02 决定。单晚 1155 起只剩 1080 窗，三人各最多两次，满六时不可能还剩个人展示额度。1220 满额及 local 菜单属边界构造。另在实际 schedule 注入 1219 A03 单项规则决定，验证继续、提交 talk、满额、shadow、序列化恢复和推进到 1220。没有证据表明历史曾超支。
- BASE 默认关闭。仅恢复 spent_face 过滤且目标新出现、合法互见的精准 talk。未恢复 invite、whisper、join、seek、knock。拒绝、撤回、冷却、忙碌、必须离开、隐私、原决定优先、五项 DYN、个人记忆、窗口、生活、排序、回复期限和四轮规则不变。REUNION 仅旧离线对照。

## 回归与历史

两次 pytest 按 JUnit 类路径与含参数节点名去重。原服务端 695、C-1 40、C-2 58、新增 52，合计 **845 通过，0 失败，0 跳过**。原 Starlette TestClient 弃用警告一条。专项包括反序、多目标、投影失败、最终请求缺失回滚、账本去重、原上下文、实际采用与恢复。旧套件覆盖双向、跨窗、响应及会话。

旧 A 回放完整配对 18 笔 8738 微元，B 完整晚间 7 笔 6007 微元。前账 246532 已含历史第 48 笔，项目峰价估算 261277，未知和占用为零，剩余估算 738723 微元。供应商实扣未核实。C-1 --history、修复前后 C-2 --all 分别与旧发布 JSON 字节一致。逐条比对 fixed 10、branches 24、synthetic 3，全部 local_conversions 实测为 0。B 方向覆盖 BASE 1/4、TARGET 2/4、REUNION 30 为 4/4。G1 1219 仍是瞬时相遇。旧 B 和 G1 都没有投递周言本次补充请求。

## 隔离和费用验证

原 Experiment 保持无适配器。guarded 内重放并截取 Gateway 最终请求，不读取凭据。退出后独立入口仅允许白名单 A。内存假传输和实付共用报价、串行预留、传输协议、采用与回放检查。六次预演峰价 12240 微元，合并三次夹具 6120 微元，均无未决，两次只读回放一致。模拟金额不进实付账。

故障注入覆盖并发锁、重复消费、篡改、缺证据、非终端、派发后回执中断、超时、连接失败、响应异常、模型不符、非法编号、缺 usage、缺拆分、超额和部分结算。故障后冻结，未知保留全额。高用量夹具四笔后余额不足停止。独立消费标记先于出站，重复预演不会清除。中断若只留下消费标记而没有完整库，须人工审计，不能续跑。离线阶段未验证线上回答或供应商扣款。操作时请保持本地私有文件权限，不提交数据库、正文、原始响应或执行键。

## 复验

在仓库根目录运行。原件缺失或摘要不符时禁止实付。完整旧验证依赖本机封存。

```zsh
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE
export PYTHONPATH=eden-server/src
./scripts/run_eden_people_local.zsh --replay A
./scripts/run_eden_people_local.zsh --replay B
.venv/bin/python -m tools.eden_encounter_audit --history
.venv/bin/python -m tools.eden_talk_opportunity --all
.venv/bin/python -m pytest -q eden-server/tests tools/eden_encounter_audit/tests tools/eden_talk_opportunity/tests
.venv/bin/python -m pytest -q tools/eden_target_probe/tests
.venv/bin/python -m tools.eden_target_probe --dry-run
.venv/bin/python -m tools.eden_target_probe --replay A
```

## 实付后复验

2026-12-28 在验收提交 `4d87ff4` 重跑 dry-run，六次与三次内存模拟均通过，设计、源码、当日清单摘要与预注册一致。确认本次未消费后，用户在本机独立授权 A。已完成并核验六次有效回答，未发起陈浩请求，未执行居民动作，未启动实验 B。

实付后单独执行 `--replay A`，只读核对封存、消费标记、六笔 HTTP 200、用量、展示编号及样本顺序。六笔合计 4389 Token，新增峰价核算 4696 微元，未决 0，项目估算余额 734027 微元。历史封存摘要保持一致。完整选择、用量和费用见[实验报告](P3_4B2C3_EXPERIMENT_A.md)。

**本组授权已消费，只允许回放。** 不得重发、补样或转入实验 B。停在 P3.4B-2C-3 等待总设计师审查。
