# P3.4B-2C-4D 单场多轮会话与个人记忆验证｜开发验收与审查报告

**等待总设计师独立审查；当前存在未解决的引擎隐私阻断项，禁止启用实付。** 本轮已完成预注册、隔离多轮运行器、动态 V1 菜单与 `relay` 适配层、跨轮个人记忆分层审计、动态逐批预算预留、受控发送门禁、离线合成预演与故障演练。全程禁网：真实出站 `0`、读取真实密钥 `0`、实付 `0` 元、实际新增预留 `0`，默认入口关闭，正式世界与旧实验资产零修改。真实结果模板见 [not_run.json](../reports/p34b2c4d/not_run.json)，真实指标、用量与扣费均为 `null`。

[预注册](P3_4B2C4D_PROTOCOL.md) · [设计绑定](../reports/p34b2c4d/design.json) · [离线轨迹](../reports/p34b2c4d/rehearsal.json) · [故障汇总](../reports/p34b2c4d/faults.json) · [未运行模板](../reports/p34b2c4d/not_run.json)

## 1. 未解决阻断项（明确不可实付）

> **阻断项 `private_relay_to_public = true`**：原引擎 `eden-server/src/eden/social.py` 的 `Batch.chat_options` 在生成 `relay` 菜单项时，仅遍历 `self.d.memory.recent(a, self.t)` 并检查 `view["kind"] == "heard"`，**未校验 `view["channel"] == "public"` 或会话私密属性 `h.private`**。当本人近期记忆中含有私聊听闻（`channel == "whisper"`）且当前处于公开会话（`private == False`）时，原引擎会将私聊听闻作为 `relay` 选项放入公开菜单。

- **最小脱敏复现**：`tools/eden_dialogue_trial/privacy.py`（入口 `--privacy`）仅使用合成模板（`owner="A02"`、`channel="whisper"`、`role="listener"`、`content="greeting"`、`chat.private=False`），在原 `Batch.chat_options` 边界即复现 `(A02, "relay", "A03", 1)` 进入公开菜单，不含任何私人正文或真实经历。
- **处理原则**：按任务书第 3.2 与第 6 节要求，**不擅自修改已验收引擎规则，也禁止绕过检查**。4D 已在 `privacy.clear()`、`control.manifest()`、`control.launch()`、`control.active()` 四道门禁及运行时 `menu.relay_sources()`（强制 `channel == "public"`）中硬性阻断实付。当前交付版本仅用于禁网验收与总设计师审查，**明确不可进入实付**，待总设计师决定是否先在独立阶段修复引擎隐私过滤规则后再评估实付资格。

## 2. 基线、隔离与历史复验

- **基线与祖先链**：`HEAD` 与 `origin/main` 均为 `86118aa1dfe6a6b2fa56cf46f1cca9beb6e554a5`（4C 真实报告）。验证祖先链 `5c5a7fc444ffb212dbd70f85b1c507c1ba522138`（4A）→ `dd6991e4828b180079afcad076542b4cea5d7767`（4B）→ `ae206b79fd13971f1584068c00c46c21766a7ff9`（4C 启用版）→ `86118aa1dfe6a6b2fa56cf46f1cca9beb6e554a5`（4C 真实报告）成立。无 `AGENTS.md`，保留工作区既有未跟踪文件。
- **变更范围隔离**：仅新增 `tools/eden_dialogue_trial/`（含 `tests/`）、`docs/P3_4B2C4D_*.md`、`reports/p34b2c4d/`。未修改已验收引擎、旧试验工具、原始日志、凭证、生成器、报告与旧测试。4D 独立私有目录避开历史清单扫描范围与 4C/3B-B 目录；不公开任何本机私人目录路径。
- **顺序禁网历史复验**（避免嵌套互斥锁，全程不放宽旧启用门）：
  - **3B-R 与 4B 历史**：完整通过，`recovery_status=recovered_unsealed`、`original_seal_status=missing`、`original_seal_verified=false`、`official_replay_passed=false` 保持不变；4C 封存不补证旧 B。
  - **4C `--verify`**：状态 `complete`、有效 `12/12`、完整对 `6`、`sealed=true`、`risk=0`、峰价估算 `5,560` 微元。`pairs` 与 `records` 按批、版本、轮次和两人展示号独立交叉核验，与 `reports/p34b2c4c/live_summary.json` 逐字段一致。
  - **分叉与防泄漏**：`branch.prefix_only` 仅读取至第 1299 分钟最后提交点，不读取 1300 及之后的旧回答，不复用 4C 任一答案或历史 `(11,5)`。两次干净快照推进至 1300 冻结入口，签名与成员状态（A03 先发言、A02 听者、已发言 0）完全一致。缺少本机历史或独立凭证时返回 `incomplete`（退出码 2），数据不一致返回 `failed`（退出码 1），阻止真实资格。

## 3. 动态 V1 菜单与 `relay` 证据

### 3.1 首批逐字节一致性（第 1300 分钟）

|居民|角色|选项数|V1 UTF-8 字节|输入估算|单次峰价预留（微元）|与 4B/4C V1 逐字节核对|
|---|---|---:|---:|---:|---:|---|
|A02|听者（阅读并行）|11|4495|10014|22076|一致（`2234c3a9...`）|
|A03|发言者（空闲）|8|4581|10186|22420|一致（`c3912268...`）|
|合计|—|19|—|—|44496|与 4C 独立摘要匹配|

首批及后续批次均不新增系统提示、实验标签、轮次编号、社交鼓励或结果暗示；移除 `effects` 字段并按原 compact 序列化后逐字节复原同刻 V0。

### 3.2 多轮动态菜单变化与 `relay` 适配

|分钟|当前发言者|A02 选项数 / 字节|A03 选项数 / 字节|实际出现的 `relay` 来源（可达离线轨迹）|
|---:|---|---:|---:|---|
|1300|A03|11 / 4495|8 / 4581|无（零发言起点）|
|1301|A02|17–18 / 5944–6514|2 / 3118–3374|1300 有发言时 A02 为 18 项，含 1 条 `relay`（`[1300, direct]`）；1300 跳过时 A02 为 17 项无 `relay`；A03 转为听者仅剩 `stay`/`exit` 2 项|
|1302|A03|11 / 4751–4821|9–10 / 4955–5329|1301 有发言时 A03 为 10 项，含 1 条 `relay`（在 `relay` 路径中为 `[1301, reported]`，在 `ordinary`/`reply` 路径中为 `[1301, direct]`）|
|1303|A02|18–19 / 6497–6564|2 / 3208–3435|在 `relay` 路径中 A02 扩展至 19 项，同时绑定 2 条 `relay`（`[1300, direct]` 与 `[1302, reported]`）|

- **适配规则**：独立 4D 适配层 `tools/eden_dialogue_trial/menu.py` 扩展 4B 投影器；无 `relay` 时与 4B 输出逐字节一致。出现 `relay` 时保留原行、内容、目标、局部引用与展示号，仅补充中立说明「轮到且会话和目标仍有效才尝试转述本人听过的内容，可能未发出或未被听见。」。
- **来源逐级校验**：`relay_sources` 与 `freeze` 逐条校验 `kind == "heard"`、`minute < t`（回查提交库 `c.minute - 1`）、`channel == "public"`、`role in ("listener", "bystander")`、`knowledge in ("direct", "reported")`、局部 `origin == reference(actor, (episode, minute, peer))` 以及 `batch.sources[option_id] == ordinal`。未验证动作、错绑、重复展示号、缺失说明或投影超限整批停在取答前（`menu_rejected`）。

## 4. 完整多轮脱敏时间线与个人记忆分层审计

### 4.1 完整闭合双向示例：`ordinary`（真实前缀 + 离线合成选择）

该轨迹从 1299 真实前缀分叉，第 1300–1302 分钟依次由当前发言者执行 `question`、`reply`、`bye`，听者执行 `stay`，第 1303 分钟经原引擎 `chat_boundary` 确定性 `natural` 关会（无新模型请求），共 3 批 6 次合成出站、4 次世界提交；严格双向 `true`、仅 `say/share` 辅助口径 `true`、`confirmed_end = true`。

|分钟|说/听角色|菜单项数（A02/A03）|选择（A02/A03）|实际执行与方向|轮次 / 结束标志|本刻写入记忆|下一次决策记忆审计（写入→检索→episodes→relay→M 字段→后续选择）|账本 `bilateral_chats`|
|---:|---|---|---|---|---|---|---|---:|
|1300|A03 说 / A02 听|11 / 8|6 `stay` / 4 `say(question)`|A03→A02 `say(question)` 发出且同源听见|turns=1 / —|A03 `speech(experience)`、A02 `heard(direct)`|1301：A03 检索=是、episodes=是、relay=否、M `people_field`=否、选 `stay`；A02 检索=是、episodes=是、relay=是、M `people_field`=否、选 `say`|0 → 0|
|1301|A02 说 / A03 听|18 / 2|15 `say(reply)` / 2 `stay`|A02→A03 `say(reply)` 发出且同源听见|turns=2 / —|A02 `speech(experience)`、A03 `heard(direct)`|1302：A02 检索=是、episodes=是、relay=否、M `people_field`=否、选 `stay`；A03 检索=是、episodes=是、relay=是、M `people_field`=否、选 `bye`|0 → 1|
|1302|A03 说 / A02 听|11 / 10|1 `stay` / 4 `bye`|A03→A02 `bye` 发出且同源听见|turns=3 / `finish=natural`|A03 `speech(experience)`、A02 `heard(direct)`|无后续合法模型决策（N/A；离线只读库可检索）|1 → 1|
|1303|确定性边界（无请求）|—|—|无发言；`chat_boundary` 关闭|已关会 / `end=[natural]`|无|—|1|

### 4.2 四轮转述与 1304 共享事务边界示例：`relay`（真实前缀 + 离线合成选择）

|分钟|说/听角色|菜单项数（A02/A03）|选择（A02/A03）|实际执行与方向|轮次 / 结束标志|本批 `relay` 绑定|预留微元（A02+A03）|
|---:|---|---|---|---|---|---|---:|
|1300|A03 说 / A02 听|11 / 8|6 `stay` / 2 `say(greeting)`|A03→A02 `say(greeting)`|turns=1 / —|无|44,496|
|1301|A02 说 / A03 听|18 / 2|6 `relay` / 2 `stay`|A02→A03 `relay`（A03 写入 `reported`）|turns=2 / —|A02: `[1300, direct]`|47,744|
|1302|A03 说 / A02 听|11 / 10|1 `stay` / 6 `relay`|A03→A02 `relay`（A02 写入 `reported`）|turns=3 / —|A03: `[1301, reported]`|48,792|
|1303|A02 说 / A03 听|19 / 2|11 `relay` / 1 `stay`|A02→A03 `relay`（到达 4 轮上限）|turns=4 / `finish=limit`|A02: `[1300, direct]`, `[1302, reported]`|47,052|
|1304（未提交）|—|—|—|边界见 `limit` 闭会，但同刻触发新模型请求；触发 `minute_cap` 回滚，不伪造提交|保留 `next_boundary=[1304, minute_cap, [limit, limit, boundary]]`|—|0|

该路径因第 1304 分钟关会与新模型请求共享同一事务，按规则回滚未提交事务并标记 `status=observation_incomplete`、`confirmed_end=false`、`strict=null`、`ordinary=null`，同时保留已提交的四轮方向与记忆证据。

### 4.3 个人记忆分层汇总（全部 13 条可达路径）

- **汇总计数**：`written=50`、`retrievable=50`、具备下一次合法决策的记录 `next=36`、全部 `36/36` 被下次检索（`retrieved=36`）并进入最终请求 `episodes`（`episode=36`）；对应 18 条 `heard` 全部在下一轮发言菜单出现合法 `relay` 选项（`relay=18`）。
- **M 人物互动字段**：活跃会话内的模型请求均未包含 `people` 汇总字段（`people_field=0`、`interaction=0`），与原引擎投影一致，未强行投递；`day.book` 的 `last_interaction` 与 `bilateral_chats` 自然更新并单独审计（双向有效发言后 `bilateral_chats` 由 0 增至 1）。
- **可达与人工夹具区分**：真实前缀可达的 13 条离线路径中未发生 `episodes` 字符预算截断；针对“本人记忆已检索但未进入最终请求”的情形，已在 `test_aggregate_visibility` 中用 `eden.memory.fit(views, 1) == ([], True)` 作独立人工夹具验证，明确未展示不代表遗忘。

## 5. 可达离线路径与人工夹具清单

### 5.1 真实 1299→1300 前缀可达的 13 条离线路径（均与 4A 首格及双次重放一致）

|路径名|4A 首格对照|批数 / 次 / 提交|状态|`confirmed_end`|严格双向|仅 `say/share`|问候后反向|提问 / 机会|让过后发言|最大单批预留|最大同时占用|累计流转预留|
|---|---|---|---|:---:|:---:|:---:|---|---|---|---:|---:|---:|
|`schedule`|`(11,5)` 调|1 / 2 / 1|`complete`|`true`|`false`|`false`|0/0|0/1|0/0|44,496|44,496|44,496|
|`farewell`|`(6,5)` 告|1 / 2 / 2|`complete`|`true`|`false`|`false`|0/0|0/1|0/0|44,496|44,496|44,496|
|`early_exit`|`(6,7)` 退|1 / 2 / 1|`complete`|`true`|`false`|`false`|0/0|0/1|0/0|44,496|44,496|44,496|
|`silent`|`(6,8)` 过|2 / 4 / 2|`complete`|`true`|`false`|`false`|0/0|0/2|0/1|44,496|44,968|88,936|
|`exit`|`(6,2)` 闻|2 / 4 / 2|`complete`|`true`|`false`|`false`|0/1|0/2|0/0|47,744|48,272|92,240|
|`farewell_reverse`|`(6,2)` 闻|2 / 4 / 3|`complete`|`true`|`true`|`false`|1/1|0/2|0/0|47,744|48,272|92,240|
|`one`|`(6,2)` 闻|3 / 6 / 3|`complete`|`true`|`false`|`false`|0/1|0/3|0/1|47,744|48,272|139,440|
|`ordinary`|`(6,4)` 闻|3 / 6 / 4|`complete`|`true`|`true`|`true`|0/0|1/3|0/0|48,736|49,792|140,976|
|`share`|`(6,1)` 闻|3 / 6 / 4|`complete`|`true`|`true`|`true`|0/0|0/3|0/0|48,704|49,760|140,880|
|`pass`|`(6,8)` 过|4 / 8 / 4|`observation_incomplete`|`false`|`null`|`null`|1/1|0/4|1/1|48,272|49,772|185,396|
|`reply`|`(6,2)` 闻|4 / 8 / 4|`observation_incomplete`|`false`|`null`|`null`|1/1|1/4|0/0|48,736|49,792|187,988|
|`late_farewell`|`(6,2)` 闻|4 / 8 / 4|`observation_incomplete`|`false`|`null`|`null`|1/1|1/4|0/0|48,736|49,792|187,988|
|`relay`|`(6,2)` 闻|4 / 8 / 4|`observation_incomplete`|`false`|`null`|`null`|1/1|0/4|0/0|48,792|49,848|188,084|

### 5.2 真实起点不可达的人工夹具场景（不伪造可达性）

|场景|验证方式与结论|
|---|---|
|私聊听闻进入公开菜单|`privacy.py`（`--privacy`、`test_private_to_public_blocked_before_owner_console`）：确认原引擎缺陷，实付硬阻断|
|第三人 A01 公开旁听与中途加入|`test_third_person_join_stops_with_scope_changed`、`test_bystander`、`test_forbidden_scope`：A01 旁听单列 `bystanders=["A01"]` 不算成员；中途加入保存已提交事件后即停 `scope_changed`，`strict=null`|
|`Batch.after` 覆盖 `natural`/`limit`|`test_synthetic_after_override`：验证后检查可将挂起的 `natural`/`limit` 覆盖为 `schedule`|
|本人记忆可检索但投影截断|`test_aggregate_visibility`：验证 `fit(views, 1) == ([], True)`|
|同文异源 / 跨人 / 未来 / 过期 / 非法角色|`test_distinct`、`test_visibility`、`test_cross_channel`、`test_wrong_links_fail_closed`：全部准确区分或 fail-closed 拒收|
|动态菜单错绑 / 缺 V1 说明 / 冷却变化 / 号置换|`test_invalid_label`、`test_missing_v1_effect_label_rejected`、`test_old_renderer_cooldown`、`test_whole_label_projection`、`test_menus`|

## 6. 预算试算与安全边界

|项目|金额（微元）|说明|
|---|---:|---|
|4C 之前累计峰价估算|281,121|沿用已核对历史账|
|4C 已知用量峰价估算|5,560|经 `--verify` 与 `live_summary.json` 交叉核清|
|4D 前账合计|286,681|日分摊未知，保守全计北京当日|
|开始前估算余额|713,319|距项目与日上限 1,000,000 微元|
|4D 建议阶段估算额度|200,000|动态逐批限制值（不复用 4C 244,044 计划额度）|
|若占满阶段额度后项目余额|513,319|—|

- **算法口径**：保留 `conservative_estimate_v1`、`verified_upper_bound=null`、`hard_bound_verified=false`，输入估算 `2W+1024`，峰价预留 `2×输入估算+256×8`；不使用 4C 平均实耗替代预留，不预设缓存命中。
- **预演峰值**：13 条可达路径中，首批预留 `44,496` 微元；最大单批预留 `48,792` 微元（`relay` 1302 批）；合成 264 微元/次计费下的最大同时占用 `49,848` 微元（`relay` 1302 批）；4 批累计流转预留最高 `188,084` 微元（`relay`）。
- **未覆盖路径说明**：以上试算仅覆盖本轮 13 条合成可达轨迹与合成回执计费。若未来真实运行出现更长近期事实、多条 `share`/`relay` 组合，或前几批真实输入/输出 Token 接近估算上限，单批预留或累计占用可能高于预演值；动态逐批门槛（`fits(spent, risk, hold)`）会在阶段、项目或当日余额任一不足时整批拒发，不删记忆、不缩说明、不自动提额。

## 7. 故障注入表

### 7.1 16 项离线传输与回执故障（[faults.json](../reports/p34b2c4d/faults.json)，均为合成费率）

|故障场景|终止状态|尝试|提交|已结峰价|未知风险|未发释放|弃用有效答复|缓存回退|最大占用|
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
|`timeout1`|`timeout`|1|0|0|22,076|22,420|0|0|44,496|
|`timeout2`|`timeout`|2|0|264|22,420|0|1|0|44,496|
|`timeout4`|`timeout`|4|1|792|17,592|0|1|0|48,272|
|`duplicate`|`duplicate`|2|0|264|22,420|0|1|0|44,496|
|`invalid`|`invalid_receipt`|1|0|264|0|22,420|0|0|44,496|
|`bool`|`invalid_receipt`|1|0|264|0|22,420|0|0|44,496|
|`keys`|`invalid_receipt`|1|0|264|0|22,420|0|0|44,496|
|`cut`|`invalid_receipt`|1|0|264|0|22,420|0|0|44,496|
|`cache`|`unknown_usage`|1|0|0|22,076|22,420|0|0|44,496|
|`split`|`unknown_usage`|1|0|0|22,076|22,420|0|0|44,496|
|`bool_usage`|`unknown_usage`|1|0|0|22,076|22,420|0|0|44,496|
|`broken`|`unknown_usage`|1|0|0|22,076|22,420|0|0|44,496|
|`http`|`http`|1|0|0|22,076|22,420|0|0|44,496|
|`model`|`model`|1|0|0|22,076|22,420|0|0|44,496|
|`overrun`|`overrun`|1|0|180,064|0|22,420|0|0|202,484|
|`fallback`|`observation_incomplete`|8|4|2,112|0|0|0|8|49,792|

全部 16 例均返回 `strict=null`、`no_resume=true`，并完成独立验封与只读重放一致性核验。

### 7.2 门禁、并发、崩溃与边界单元测试

- **预算边界**：`test_budget_one_short`（44,495 微元整批拒发、0 次尝试 0 提交）、`test_budget_exact`（44,496 微元仅完成首批 2 次 1 提交，次批因预算不足停在 `budget`）、`test_dynamic_cap`、`test_project`、`test_integer`。
- **锁与一次性消费**：`test_duplicate_consumer_race`（双线程并发抢占仅 1 胜出）、`test_duplicate`、`test_one_claim_never_uses_predecessor`、`test_permission`、`test_directory_avoids_eden_prefix`。
- **漂移与跨日**：`test_drift`（4 个派发前/中守卫点触发 `guard` 并可只读重放）、`test_wire_change`（发前正文篡改阻断、0 出站 0 提交）、`test_changed_sources`、`test_beijing_day_change`、`test_no_other_entry`。
- **崩溃与防补签**：`test_durable_prefix`（写 `receipt`/`adopt`/`proof` 失败分别保留 `unknown=22076`、`peak=528/commits=0`、`commits=4`；`prefix_report` 返回 `strict=null`、`resume=false`，且拒绝作为封存重放）、`test_crash_before_world`、`test_deletion`、`test_tamper_replay`、`test_httpx_timeout_is_classified`。

## 8. 禁网复现命令与实跑测试结果

在仓库根目录按顺序单进程执行（提交后执行 `--preflight`）：

```zsh
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE
export PYTHONPATH=eden-server/src
.venv/bin/python -m tools.eden_dialogue_trial
.venv/bin/python -m tools.eden_dialogue_trial --privacy
.venv/bin/python -m tools.eden_dialogue_trial --verify
.venv/bin/python -m tools.eden_dialogue_trial --history
.venv/bin/python -m tools.eden_dialogue_trial --replay
.venv/bin/python -m tools.eden_dialogue_trial --replay
.venv/bin/python -m tools.eden_dialogue_trial --preflight
.venv/bin/python -m pytest -q tools/eden_dialogue_trial/tests
.venv/bin/python -m pytest -q tools/eden_effects_trial/tests
.venv/bin/python -m pytest -q tools/eden_action_effects/tests
.venv/bin/python -m pytest -q tools/eden_chat_boundary_audit/tests
.venv/bin/python -m pytest -q tools/eden_target_recovery/tests
.venv/bin/python -m pytest -q tools/eden_target_branch/tests
.venv/bin/python -m pytest -q tools/eden_target_live/tests
.venv/bin/ruff check tools/eden_dialogue_trial
.venv/bin/ruff format --check tools/eden_dialogue_trial
git diff --check HEAD^ HEAD
```

|套件|唯一节点通过|失败|跳过|未运行|
|---|---:|---:|---:|---:|
|4D 新增专项（`tools/eden_dialogue_trial/tests`）|134|0|0|0|
|4C（`tools/eden_effects_trial/tests`）|48|0|0|0|
|4B（`tools/eden_action_effects/tests`）|55|0|0|0|
|4A（`tools/eden_chat_boundary_audit/tests`）|23|0|0|0|
|3B-R（`tools/eden_target_recovery/tests`）|48|0|0|0|
|原分支（`tools/eden_target_branch/tests`）|41|0|0|0|
|旧启用版（`tools/eden_target_live/tests`）|24|0|0|0|
|旧组回归合计（预期 239）|239|0|0|0|
|全量合计|373|0|0|0|

- **双次独立进程重放**：两次独立运行 `--replay` 均返回 `status="matched"`、`outbound=0`，规范摘要一致：`067fc646305ccc19404cd8a4fe2a32e2fd1f46a16e24d08cecc79ad50dc0ae95`。
- **代码质量与脱敏扫描**：Ruff 检查与格式 11 个 Python 文件全部通过；公开文档与 `reports/p34b2c4d/*.json` 均不含密钥、私人路径、完整回包、原始请求或居民正文。

## 9. 送审标识与未验证项

- **设计审查摘要（`digest(design.json)`）**：`69e6f114e0588c2c77865eabbfeadb3801ae338b839eea8d10e1a83573917935`
- **源码指纹（`design.json.source`）**：`e22bcc3b5226f062c1e039eca7c776abae74d97318c062c677ee2d54c2b8cb07`
- **历史证据清单摘要（`design.json.evidence`）**：`1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c`
- **首批 V1 正文摘要**：A02 `2234c3a99cd2f677686798ca8c42decd45766581f282625cc4bdbba280110503`，A03 `c391226826ccead9b5a082af4dfcc5ff38d7bb70ab40f3ba842330c1fe7b128c`
- **未验证项与限制**：全程禁网未连接 DeepSeek，未验证线上模型版本、实时条款、实际缓存命中率、线上扣费及真实居民行为分布；单条条件轨迹不可推断概率、动机、关系变化或语义理解；且因阻断项 `private_relay_to_public = true` 尚未在引擎层修复，**本版本禁止启用实付**，等待总设计师审查裁定。
