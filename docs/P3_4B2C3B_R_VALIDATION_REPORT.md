# P3.4B-2C-3B-R ｜ 离线恢复验证

[独立复核结果](P3_4B2C3B_R_RECOVERY_REPORT.md) · [机器汇总](../reports/p34b2c3b-r/summary.json) · [工具与测试](../tools/eden_target_recovery/)

旧入口仍会中止。新入口将原日志和费用先行独立验证，随后对同一条新 B 轨迹做两种冷回放。仅在各项一致后签发本机事后观察记录。核验未产生模型出站或费用。

## 版本和保护范围

开始时 main 与 origin/main 同在 `7c804194e0635f6934607c8385b44d1812bb8be2`，无已跟踪差异，未发现适用 AGENTS.md。保留全部未跟踪任务书。沿父提交核实启用版 `746d4b4f3d8fd19de756da8f6a32ae2dae0a833b` 和开发版 `50bf881692470a5f9803a3bffd7866eaa7342816`。基线相对启用版只新增原初审和 real.json。

|重算对象|匹配的 SHA-256|
|---|---|
|开发版源码和依赖|546c8cad9d286db1bb147c20fcca69a517cbba894671787b7e2cc79439129e60|
|设计，含 1218 状态和首批|6140fdadf16eace72bdcfed146cf777fb7d6529fdd0baaeb08dc62c29b3de5b5|
|开发版验收汇总|bf05158e6652404289b1fe37b4f1a1a754cae5cb3192bfc95250c2ad617de625|
|启用版目录|b5adf717b9d95b7cee84d74c885c560bbea770483516f7ba6f3849140d779bfa|
|2026-12-28 已消费清单|0ef13d54c38f778875c37634a8815aed0c43629f5170889a4019ee589cd21cab|
|恢复模块及专项测试|880d3103e623defca27b562be0ae5c5cdff53209682368ee72d0b29a9c82b8e2|
|脱敏 summary.json 文件|8d9f4534375db37129016aea7abfd9e1799e021cf8aa1b72211d8718f5584d9e|

版本检查复用 control.release、code、preflight、originals 和原设计核验。实际已消费清单按原序列化与消费标记比较，核实日期、版本、条款、原件及前账。没有重新生成新 B 授权清单。旧 A 回放完整，6 笔、4,696 微元、无未决，历史 B 回放为完整晚间。前账由原验证路径核实。旧模块、白名单、历史报告和原始数据均未修改。

## 根因和修复边界

1. 原执行中 Chain 冻结并记录批次，drive 在已存回答齐备后重建并统一采用。world.run 的 publish 先提交业务世界，再写 commit。最后 day.finish 之后写入 stop complete，继而调用 observe.analyze。
2. 旧 [observe.py 第 118 行](../tools/eden_target_branch/observe.py#L118) 将所有分叉后展示都限定在更早分钟。真实复现时末点已为 1860，所有展示的本人、episode、分钟、类型均找到来源，唯独 1298 的本人 search 与请求同分钟。社会准备时先产生观察，MemoryStore.append 立即把视图加入本人 pending，recent 可以在本分钟取出。业务提交和信息对本人可见是两个不同时间点。
3. 原 drive 未正常返回，[execute](../tools/eden_target_live/runner.py) 因而没走到最后完整性检查与 sealed 写入。原 audit 也在返回分析结果前抛错，没到封存检查。独立目录检查确认 sealed 实际缺失。没有网络超时或 1298 世界中断的证据。
4. 新分析只在受控进程中使用固定源码摘要的局部副本。parallel.adapt 核对函数摘要和唯一替换位置，将严格早于条件替换为已通过顺序审计的具体展示集合成员检查。保留原来源断言、strict、统计、比较和 P1 终点。原 require、分析函数文件、引擎输入、记忆、仲裁和居民决定均保持原样。无同分钟案例另有新旧输出相等测试。

## 三条核验路径

### A　原件与资金

- 使用原目录解析器、原项目独占锁、guarded、路径只读守卫。核对所有者、真实路径、目录 0700、文件 0600、普通单链接文件。前后比对目录及消费标记、清单、账本的设备、文件身份、长度、修改与状态变更时间、名称和内容摘要。发现旁文件或未知文件即停，本机没有旁文件。SQLite 按 mode=ro、immutable=1、query_only 打开并做完整性检查。无初始化、迁移、清理或原件写入。
- journal.scan 从实际 digest(manifest) 起算，每行核对连续 rowid、原 compact 正文和 digest([前一摘要, 正文])。核验上一状态点、预留键、批次居民唯一性、容量、顺序发送、时间、唯一回执、缓存拆分和合法 pick。commit 必须精确采用整批，stop 后不得有尾行。失败报告首个出错行号，截断指出首个缺行。若有原封存必须严格匹配。分析异常不会抹去已完成的日志检查结果。
- 按 flash-2026-12-24/V4.1-Flash-1214/exact-v1、原发送和回执时间、原非节假日参数，分别调用 price 与 applicable，逐笔上取整。独立汇总再与 Chain.report、实际采用序列交叉验证。初审数值仅用于重算后的验收断言。无法从最小化回执独立还原供应商原响应或银行账单。

### B　世界与信息顺序

从 420 恢复历史 B，只将早于 1219 的前缀命令和决定交给分支。核实 1218 point，以原日志回执作为唯一后续输入。Chain 的数据库句柄为空。每批重建最终正文、语义、编号映射及报价，核对冻结前后状态。每个提交点核对世界、机会账本、个人 Book、私有事件、动作、窗口、决定、复核点、分钟与轨迹，沿用原随机状态断言。连续推进至 1860，另一独立解释器通过匿名管道接收相同已验证输入，按 1219、1290、1860 分段。两次均消耗完整游标，逐行匹配相同状态签名，观测摘要、账本和完整统计相等。仅沿用 point 对调度字段 trace.ordinal 和 trace.binding 的剔除。历史 B 的分叉后轨迹只供 comparison 使用。

Trace 在单次临时世界作用域内记录边界、抵达、实际可见同伴、既有寻找目标、本人审计事件、pending 副本、recent 返回值、最终投影、整批冻结、首个回答、动作绑定、仲裁和提交。原对象可能继续变化，因此保存深拷贝、标量或摘要。退出观测后才运行历史比较。

- 以 B、批次、阶段、分钟、本人、逻辑请求、个人 episode 和类型关联，保留每次观测序号及原审计 ordinal。查找必须唯一，重复命中不覆盖。引擎在回答后再次准备相同请求做一致性检查，只比对正文，不重置第一次形成时刻。
- 比对实际个人 JSON 的 episodes、承诺、近期事实、同伴与 M 字段。按本人局部引用匹配具体写入和实际检索，回查最终私有历史。提议源按原键、双方角色、地点、实际直达或本人经历、状态和到期点核对。deadline 在 close 之前生成，按当时仍待处理的原提议和期限定位，不能将上一条审计记录自动当成提议本身。
- 较早经历须在本次检索前已提交。唯一同分钟经历须是有寻找行程、实际感知和本人事实来源的 observation，写入早于检索、形成、冻结和同批首个回答。引用错配、晚到、未来、同批泄露均阻断，缺失阶段或不支持的同分钟证据不放行。详细序号见结果报告。
- 回应选项逐一对照本人局部 request、真实 pending 键、提议版本、收发双方、有效期及仲裁绑定。原 chains.responses 包括同键机会事件，explicit_responses 单列回应选择。按会话检查 utterance、receivers、listeners 与来源对应的 heard。原 instant 保留边界观测，isolated 和 departures 再按右开区间拆分。

### C　独立事后凭证

仅在原件前后不变、两次重建一致、可见性和账款核对通过后，重新持锁核对原件和源码。显式写入仅可独占新建 Git 忽略的 data 下独立私有目录和 observation.json。内容含 UTC 复核时间、版本、工具摘要、原件目录与清单摘要、日志末摘要、最后状态点、范围、重建摘要、报告摘要及封存状态和限制。校验和用于发现不一致，不提供第三方签名或可信历史时间戳。复验重新只读计算并核对原凭证，拒绝覆盖。缺私有记录返回 incomplete，损坏或差异返回 failed，均无成功凭证。

## 执行与回归

在仓库根使用以下命令。输出重定向到权限受限的临时目录，公开 JSON 仅取成功的 audit 标准输出。write-recovery 本机仅首次签发时执行一次，已有凭证时使用 verify-recovery。

```zsh
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE
export PYTHONPATH=eden-server/src PYTHONDONTWRITEBYTECODE=1
.venv/bin/python -m tools.eden_target_live --replay B   # 旧异常对照，预期退出 1
.venv/bin/python -m tools.eden_target_probe --replay A
./scripts/run_eden_people_local.zsh --replay B
.venv/bin/python -m tools.eden_target_recovery --synthetic
.venv/bin/python -m tools.eden_target_recovery --audit B
.venv/bin/python -m tools.eden_target_recovery --write-recovery B
.venv/bin/python -m tools.eden_target_recovery --verify-recovery B
.venv/bin/python -m pytest -q eden-server/tests tools/eden_encounter_audit/tests tools/eden_talk_opportunity/tests tools/eden_target_probe/tests
.venv/bin/python -m pytest -q tools/eden_target_live/tests tools/eden_target_branch/tests
.venv/bin/python -m pytest -q tools/eden_target_recovery/tests
.venv/bin/ruff check tools/eden_target_recovery
.venv/bin/ruff format --check tools/eden_target_recovery
git diff --check
git diff --cached --check
```

### 实际结果

按上述三组执行，再以 pytest --collect-only 对节点全名去重。共 **958 个唯一节点全部通过**，0 跳过、0 失败。服务端 FastAPI 测试客户端有 1 条 Starlette 对 httpx 的弃用警告。

|范围|通过数|
|---|---:|
|服务端、C-1、C-2、C-3|695 + 40 + 58 + 52 = 845|
|C-3B 开发版、启用版|41 + 24 = 65|
|恢复模块专项|48|

- 先复现真实旧异常，再验证新入口。专项测试在独立进程两次运行只读核验，每次均含连续和分段重建。输出与提交的 JSON 逐字节一致，原件清单一致。合成检查不需要本机私人记录。缺证据时仅两项真实集成测试跳过，真实入口不会读取公开报告代替私有证据。
- 正常与逆序样本只改变观察顺序。另覆盖错误检索、观察者、同名不同对象、目标、地点、结果、正文、阶段、他人的先返回答案、未提交、未来、重复或缺来源。正常较早样本与旧分析输出相同。
- 合成账本覆盖封存匹配、缺失、不匹配、截断、错行、篡改、重排、重复回执、错误用量与编号、已结算未采用、提前结束、额外尾行和消费标记错配。另测错误权限、符号链接、缺少原件、凭据与网络拦截、签发失败和拒绝覆盖。测试中的封存文件只在合成临时目录创建。
- 开发中修改新源码时，一次核验在末尾摘要复查被阻断。另一次隔离测试因移除 HOME 改变了 Git 对历史文件的 hash-object 结果。恢复测试子进程所需的 HOME 和临时目录后，原固定摘要通过。两次均未用失败结果签发凭证。
- 核验前后消费标记、清单、SQLite 文件 SHA-256 一致，原目录无新增或删除，sealed 仍缺失。签发和独立只读复验的脱敏输出与只读核验完全相同。Ruff、Git 差异与提交内容脱敏检查通过。未复验供应商原始扣款、历史首次观察前的真实性或外部服务可用性。

## 后续建议，未在本轮实施

未来版本可在最后业务提交与停止记录持久化后先校验游标和链头，以独立、只能创建一次的收尾步骤持久化原始封存，再让只读报表任务消费该封存。单列业务完成、日志已封存、统计成功三个状态。测试在每个边界注入中断，分析失败仅允许重新分析，禁止触发派发。对 1300 的 wait 优先级留待设计审查。当前停在 P3.4B-2C-3B-R。
