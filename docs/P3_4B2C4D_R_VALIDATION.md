# P3.4B-2C-4D-R 私聊转述隔离修复｜开发验收与重新送审报告

**等待总设计师重新审查；技术检查已全部通过，实付仍保持关闭。** 本轮在基线提交 `77079c548b3968f5efbc652e7a6b4a37a88b6d9f` 上完成了正式引擎的私聊转述来源链过滤修复、4D-R 混合记忆冻结与执行防御校验、双路径只读历史复验与 1299 交接、全套正反验收矩阵与故障演练，以及独立版本门禁与送审材料更新。全程禁网：真实出站 `0`、读取真实密钥 `0`、真实新增预留 `0`、实付 `0` 元；正式世界、旧 `docs/P3_4B2C4D_*`、`reports/p34b2c4d/`、4C 及更早工具/封存/凭证均零修改。真实未运行模板见 [not_run.json](../reports/p34b2c4d-r/not_run.json)。

[预注册与修复边界](P3_4B2C4D_R_PROTOCOL.md) · [新设计绑定](../reports/p34b2c4d-r/design.json) · [13 条路径差分](../reports/p34b2c4d-r/trajectory_diff.json) · [离线轨迹](../reports/p34b2c4d-r/rehearsal.json) · [故障汇总](../reports/p34b2c4d-r/faults.json) · [未运行模板](../reports/p34b2c4d-r/not_run.json)

## 1. 生产改动与来源链策略

本轮仅修改正式引擎中两个生产文件（其余引擎文件 `world.py`、`life.py`、`p34b1/parallel.py` 等零修改）：

|生产文件|SHA-256|改动内容与影响|
|---|---|---|
|`eden-server/src/eden/memory.py`|`c3a718e5c5d3377ffc8e91602d3e80af498737c959f67caae05a89b4baec0b40`|在 `MemoryStore` 新增内部只读方法 `entry(ordinal, audit=())`，严格按当前 `Draft` 未提交审计队列与当前分支 `ancestors()` 祖先快照 `cutoff` 读取单条 `private_log` 记录；禁止跨世界、跨分支、越过 `cutoff` 或重复序号读取。未改变 `recent`、`MemoryRetriever.retrieve`、`Engine.recall`、记忆排名、存储模式或旧库。|
|`eden-server/src/eden/social.py`|`45ba39e3ac2efc6ae05388bc7068b90ce8aeff64160a2ef21787447fdb797aa8`|新增只读来源校验器 `verify_relay_source`（返回脱敏 `RelayCheck`，沿 `episode -> utterance -> source episode` 逐跳验证 `owner`、`key`、`minute`、`peer`、`receivers`、`role`、`channel`/`private`、`knowledge`/`form`、`share` 事实结构、严格递减序号防循环与确定性终止）；在 `Batch.chat_options`（由 `p34b1.parallel.Batch` 继承并经 `installed()` 覆盖正常与实验引擎）中于 `offer`/`extend`/编号/洗牌/绑定前过滤禁止项，不回填更早记录；在 `Batch.speak` 发射 `utterance` 前增加防御性绑定与来源复核，异常即抛出 `Conflict` 原子回滚。|

**适用范围与非目标**：

- 限制仅作用于 `relay`：直接或间接源自 `whisper` 的听闻一律禁止转述（含转入另一场私聊、同一对象、同一房间或同一会话，无例外）。
- 本人私聊记忆与私有上下文完整保留；完全公开的直接听闻（含合法公开旁听 `bystander`）与合法公开多跳转述链仍可用；`share`、`say`、`bye`、`pass`、`stay`、`exit` 与生活动作语义不变。
- 不新增信任、保密承诺、关系惩罚、秘密标签、自由文本、二次分类器、模型调用，也不依赖关键字、姓名、相似度或文本哈希判断来源。报告**不宣称**阻断了大模型在自由自然语言层面可能发生的全部间接泄密（4D-R 仍仅使用封闭 `pick-v1` 选项契约）。

## 2. 红绿对照：旧基线缺陷复现 vs 修复版独立实测

|检查项|基线提交 `77079c5`（独立只读检出）|修复版当前引擎|结论|
|---|---|---|---|
|`--privacy` 最小合成探针 (`whisper_in_public`)|`private_relay_to_public = true`、`dispatch = false`（仅证明私聊听闻可进入候选菜单，未发生实际外泄）|`private_relay_to_public = false`、`dispatch = false`、`outbound = 0`|红 → 绿|
|端到端私聊 A→B 后 B→C 公开（含 `parallel.installed()`）|原引擎生成 `(B, "relay", C, seq)`|`direct_whisper_to_public_rejected = true`，无 `relay` 候选，B 记忆保留|已阻断|
|端到端私聊 A→B 后 B→A / B→C 私聊|原引擎允许将私聊作为 `relay`|`direct_whisper_to_private_rejected = true`，私聊正常发言不受影响|已阻断|
|端到端公开直接听闻 & 公开多跳转述|允许|`public_direct_relay_allowed = true`、`public_multihop_relay_allowed = true`|兼容保留|
|人工注入间接私源（早期 `whisper` 后人工构造公开 `reported`，2–3 跳）|仅看末跳 `public` 会放行|`indirect_whisper_multihop_rejected = true`（`private_ancestor`）|已阻断|
|混合记忆（同人同时持有相同文本的公开源与私聊源）|旧 `menu.relay_sources` 整批失败|`mixed_memory_public_retained_private_excluded = true`，仅绑定公开源且整批可冻结|已修复|
|本人私聊记忆保存与检索（`recent`/`retrieve`/`recall`）|保留|`private_memory_retained = true`（三路径均完整保留）|未退化|

## 3. 最低验收矩阵与阻断阶段

所有测试均使用纯合成标记，无真实私聊正文；人工构造损坏记录或非法链均标注 `[ARTIFICIAL_INJECTION]`。

|场景|验证用例|人工注入|阻断/通过阶段与验证结果|
|---|---|---|---|
|私聊 A→B，随后 B 与 C 公开交谈|`test_relay_provenance.py::test_whisper_to_public_excluded_but_memory_retained[False/True]`、`test_social_privacy.py::test_differential`|否|**候选阶段排除**：B 无 `relay` 选项且选项连续编号；B 经 `recent`/`retrieve`/`recall` 仍可检索；C 与公开视图零记录，未产生外发动作|
|私聊后再私聊（含同一对象与第三人）|`test_relay_provenance.py::test_whisper_to_whisper_also_forbidden[A01/A03]`|否|**候选阶段排除**：私源不可转述；两场私聊正常 `say`/`bye` 收发不受影响|
|公开 A→B，再由 B 转述给 C|`test_social_privacy.py::test_differential`、`test_p31.py::test_reworded_relay`、`test_p32_gateway.py::test_fixture_privacy`|否|**全路径通过**：合法 `relay` 执行成功，C 写入 `reported` 且可追溯原始公开 `utterance`|
|公开同室旁听、合法多跳公开链（2–3 跳）|`test_relay_provenance.py::test_public_bystander_and_multihop_public_chain`、`test_dialogue.py::test_relay`|否|**全路径通过**：旁听 `bystander` 及 2–3 跳公开 `reported` 链每跳正确绑定并可追溯至根公开 `utterance`|
|早期 `whisper` 后人工构造公开 `reported`（2 跳与 3 跳）|`test_relay_provenance.py::test_indirect_whisper_multihop_and_corrupt_injections`、`test_privacy_fix.py::test_independent_expected_relay_set_from_synthetic_events`|是|**候选/来源解析阶段拒绝**（`reason="private_ancestor"`）：末跳 `public` 无法洗白早期私源|
|同人同时持有相同文本的公开与私聊 `heard`|`test_relay_provenance.py::test_mixed_memory_identical_text_keeps_only_public_source`、`test_privacy_fix.py::test_4d_mixed_memory_freezes_and_relays_public_only`|4D 夹具为是，引擎端到端为否|**候选排除私源 + 冻结/执行保留公开源**：仅 1 条合法 `relay` 且 `source`/`origin` 严格指向公开源，4D 整批成功冻结并执行|
|只有私聊、无听闻、近期窗口刚好满 8 条|`test_relay_provenance.py::test_full_recent_window_does_not_backfill_older_public_heard`|是|**候选阶段排除**：不回填第 9 条更早公开记录；无空 `relay` 分组；`exit`/`pass`/`say`/`bye`/`share` 均合法|
|祖先 `cutoff`、他人同序号、未来来源、悬空/循环、伪造直接/公开标记、pending 不全、`share` 伪造源|`test_relay_provenance.py::test_indirect_whisper_multihop_and_corrupt_injections`、`test_ancestor_cutoff_and_rollback_isolation`、`test_pending_uncommitted_records_handled_correctly`、`test_privacy_fix.py::test_menu_relay_sources_rejects_corrupt_ledger_entry`|是|**解析阶段标记 `corrupt=True` + 4D 冻结阶段 `Conflict`/`menu_rejected`**：不越权读取或转述，脱敏原因可定位|
|冻结后换来源、旧编号、错目标、伪造选项、强行放回私源|`test_relay_provenance.py::test_speak_defensive_check_blocks_tampered_relay_before_commit[4例]`、`test_privacy_fix.py::test_4d_fault_injection_blocks_at_freeze_or_bind[3例]`|是|**分别阻断于冻结(`inject_private_menu`→`menu_rejected`)、绑定(`stale_pick`→`Conflict`)、执行前(`swap_source_post_freeze`/`wrong_target`/`wrong_origin`/`unbound`→`Batch.speak` 抛 `Conflict`)**：零越权 `utterance`/`heard`/提交/后续调用|
|重放、回滚、隔离副本、双进程重放|`test_relay_provenance.py::test_ancestor_cutoff_and_rollback_isolation`、`test_dialogue.py::test_snapshot_stable`、`--replay` × 2|否|**确定一致**：回滚后未来证据不可达，缓存不串分支，两次独立进程 `--replay` 摘要均为 `067fc646305ccc19404cd8a4fe2a32e2fd1f46a16e24d08cecc79ad50dc0ae95`|

## 4. 历史双路径复验、1299 交接与 13 条路径差分

### 4.1 历史复验与 1299→1300 合法交接

- **基线只读复验**：`tools/eden_dialogue_trial/baseline.py` 通过 `git clone --shared` 在临时目录独立检出 `77079c548b3968f5efbc652e7a6b4a37a88b6d9f`（并只读镜像本地 `data/p34b2c3b-r-private/observation.json` 与既有 `.ruff_cache`），在独立 Python 解释器中执行旧 `control.preflight()`、`prior.verify()` 与 `privacy.whisper_in_public()`，完整复验 3B-R / 4A / 4B / 4C 不可变历史与旧缺陷，且旧引擎永不进入实付运行时。
- **1299 逐点交接**：当前修复引擎从 `prefix_only(folder)` 重建第 1299 分钟，得到世界点摘要 `37126e0471cc263df4231aae6d11cfced0ca93a2546665d437bad5535f644bf2`，与基线 `77079c5` 重建的 `point_1299` **逐点一致**（`new_engine_matches_1299 = true`）。
- **首批 1300 逐字节核对**：当前修复引擎冻结的第 1300 分钟 V1 请求与 4B/4C 冻结实物逐字节一致（`new_engine_matches_opening = true`）：
  - A02：11 项、4,495 字节、输入估 10,014、峰价预留 22,076 微元、SHA-256 `2234c3a99cd2f677686798ca8c42decd45766581f282625cc4bdbba280110503`
  - A03：8 项、4,581 字节、输入估 10,186、峰价预留 22,420 微元、SHA-256 `c391226826ccead9b5a082af4dfcc5ff38d7bb70ab40f3ba842330c1fe7b128c`
  - 首批合计预留：44,496 微元。
- **旧证不变**：历史 B 维持 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false`；4C 仍为 `complete`、`12/12`、6 完整对、`sealed = true`、`risk = 0`、`settled = 5,560` 微元；复验前后本地私有库存摘要 `1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c` 与旧 4D 文件完全不变。

### 4.2 原 13 条离线路径与 16 项故障逐项差分（[trajectory_diff.json](../reports/p34b2c4d-r/trajectory_diff.json)）

在当前修复引擎上从原始前缀完整重跑全部 13 条可达路径（`schedule`、`farewell`、`early_exit`、`silent`、`exit`、`farewell_reverse`、`one`、`ordinary`、`share`、`pass`、`reply`、`late_farewell`、`relay`）及 16 项传输/回执故障，并与 `reports/p34b2c4d/{rehearsal,faults}.json` 逐路径、逐字段比对：

- **业务与费用锚点全部精确匹配**：
  - 完整闭合 `9` 条、观察不完整 `4` 条；
  - 个人记忆写入 `50`、可检索 `50`、具备下一次合法决策 `36`、下次检索 `36`、进入 `episodes` `36`、后续 `heard` 可转述 `18`；
  - 最大单批预留 `48,792` 微元、合成最大同时占用 `49,848` 微元、4 批累计流转预留最高 `188,084` 微元；
  - 全部 13 条路径与 16 项故障在动态菜单、编号、映射、正文摘要、动作、同源听闻、轮次、方向、记忆写入/检索/展示、停止点、主辅终点、线字节、输入估、`peak_estimate`、`holds`、`largest_batch`、`max_occupied`、`held_total` 与重放校验上**零差异**（`rehearsal_exact_match_excluding_wallclock_time_estimate = true`、`fault_exact_match_excluding_wallclock_time_estimate = true`）。
- **唯一明示差异字段说明**：
  - 业务数据中仅 `time_estimate`（时段费率估算）存在系统时钟差异：旧 4D 预演运行于北京时间 `12:56`（工作日 `12:00–14:00` 闲时半价窗口，如 `schedule` 264、`ordinary` 792、`relay` 1056 微元），本轮 4D-R 预演运行于北京时间 `16:22`（工作日 `14:00–18:00` 峰时窗口，与 `peak_estimate` 相等：528、1584、2112 微元）。该差异完全由真实挂钟时段决定，业务轨迹、菜单、决策与预算峰价口径零变化。
  - 元数据非业务差异项：`stage`、`base`、`source`、`rules`、`privacy`、`handoff`、`production_files`、`production_digests`、`rejected_prior_review`。

## 5. 预算与门禁（保持 4D 不变）

|项目|金额（微元）|说明|
|---|---:|---|
|历史累计峰价估算（含 4C 5,560，不重复扣 4C 预留）|286,681|保守全计北京当日|
|开始前估算余额|713,319|距日限额与项目上限各 1,000,000 微元|
|4D-R 阶段估算额度|200,000|动态逐批检查，无已验证硬上界|
|占满阶段额度后余量|513,319|`conservative_estimate_v1`、`verified_upper_bound = null`、`hard_bound_verified = false`|

- 复用原 `.aieden-dialogue-4d-v1` 独占目录与 `prior.exclusive(prefix)` 互斥锁，不可通过换版本或换目录获得第二次派发机会。
- 新 `release()` 门禁核验 `HEAD^ == 77079c5`、`77079c5^ == 86118aa`、`86118aa^^ == dd6991e`、改动路径白名单（禁止修改旧 `docs/P3_4B2C4D_*`、`reports/p34b2c4d/`、4C 及更早工具、`world.py`/`life.py`/`parallel.py`）、受控树洁净、`reports/p34b2c4d-r/design.json` 提交一致，并硬性拒绝旧审查摘要 `69e6f114e0588c2c77865eabbfeadb3801ae338b839eea8d10e1a83573917935`。

## 6. 回归测试统计（按原版、适配后、新增、版本锁分列）

|套件|类别|通过|失败（版本锁）|跳过|说明|
|---|---|---:|---:|---:|---|
|`tools/eden_dialogue_trial/tests`|原 4D 参照 134（其中 7 项适配为 4D-R 正反/门禁断言）+ 新增 9 项（`test_privacy_fix.py` 8 + `test_dialogue.py` 1）|**143**|0|0|全部通过，含本地 1299 前缀与混合记忆/故障注入测试|
|`tools/eden_effects_trial/tests`|4C 既有回归（原 48）|**48**|0|0|零修改，全通过|
|`tools/eden_action_effects/tests`|4B 既有回归（原 55）|**54**|1|0|`test_boundary.py::test_history_when_available` 受 `p34b2b.history.sources()` 版本锁限制，已在 `77079c5` 独立检出复验通过|
|`tools/eden_chat_boundary_audit/tests`|4A 既有回归（原 23）|**22**|1|0|`test_cases.py::test_history` 受 `p34b2b.history.sources()` 版本锁限制，已在 `77079c5` 独立检出复验通过|
|`tools/eden_target_recovery/tests`|3B-R 既有回归（原 48）|**46**|2|0|`test_original.py::test_original_failure` 与 `test_independent_processes_and_public_output` 受版本锁限制，已在 `77079c5` 独立检出复验通过|
|`tools/eden_target_branch/tests`|原分支既有回归（原 41）|**41**|0|0|零修改，全通过|
|`tools/eden_target_live/tests`|旧启用版既有回归（原 24）|**24**|0|0|零修改，全通过|
|**旧 6 组工具回归合计（原参照 239）**|当前 HEAD / 基线 `77079c5` 补验|**235** (+4 基线通过)|4 (版本锁)|0|全部 4 项版本锁用例均已在 `77079c5` 只读检出实测通过|
|`eden-server/tests`（含新增 `test_relay_provenance.py` 14 项及 3 项适配用例）|引擎全量回归（709 唯一节点）|**708**|1|0|`test_people.py::test_wrong_source_or_missing_evidence` 受 `p34b2b.history.sources()` 版本锁限制，已在 `77079c5` 独立检出复验通过|
|**基线 `77079c5` 独立检出复验（5 项版本锁用例）**|隔离只读检出实测|**5**|0|0|证实旧代码与历史源哈希在 `77079c5` 仍完整可复验|

**被同目的测试取代/适配的旧用例清单**：

1. `eden-server/tests/test_social_privacy.py::test_differential`：原断言 B 可将 A 的私聊内容转述给 C；现拆分为 `run_whisper`（验证私聊不出现 `relay`、C 与公开视图零泄露、B 私聊记忆保留）与 `run_public`（验证合法公开转述仍有效且不泄露 `reference(B, A)`/`ordinal`）。
2. `eden-server/tests/test_p31.py::test_reworded_relay`：原借用 `whisper` 夹具测试改写转述；现改用 `public_relay` 公开听闻测试合法改写转述。
3. `eden-server/tests/test_p32_gateway.py::test_fixture_privacy`：原借用 `whisper` 夹具断言 C 收到 `reported`；现分别验证 `run_whisper`（私聊不泄露）与 `run_public`（合法公开转述 `reported`）。
4. `tools/eden_dialogue_trial/tests/test_dialogue.py` 中 `test_visibility`（`channel="whisper"` 改为 `channel="unknown"` 并新增 `test_relay_sources_excludes_whisper_in_mixed_memory`）、`test_integrity`（适配 `base = 77079c5` 父链）、`test_private_to_public_blocked_before_owner_console`、`test_witness_does_not_bypass_privacy`、`test_private_gate_holds` 及 `test_evidence.py` 中 `test_private_view_is_never_accepted_as_public`、`test_cross_channel`：均由“断言旧引擎存在泄漏”适配为“基线负对照 + 修复版正对照 + 故障注入仍阻断”。

## 7. 禁网复现命令、送审标识与停机边界

在仓库根目录单进程顺序执行（不含任何自动授权串；提交最终 HEAD 后执行 `--preflight`）：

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
.venv/bin/python -m pytest -q eden-server/tests/test_relay_provenance.py eden-server/tests/test_social_privacy.py eden-server/tests/test_p31.py::test_reworded_relay eden-server/tests/test_p32_gateway.py::test_fixture_privacy eden-server/tests/test_p34b1.py::test_compatibility
.venv/bin/python -m pytest -q tools/eden_dialogue_trial/tests
.venv/bin/ruff check eden-server/src/eden/memory.py eden-server/src/eden/social.py eden-server/tests/test_social_privacy.py eden-server/tests/test_p31.py eden-server/tests/test_p32_gateway.py eden-server/tests/test_relay_provenance.py tools/eden_dialogue_trial
.venv/bin/ruff format --check eden-server/src/eden/memory.py eden-server/src/eden/social.py eden-server/tests/test_social_privacy.py eden-server/tests/test_p31.py eden-server/tests/test_p32_gateway.py eden-server/tests/test_relay_provenance.py tools/eden_dialogue_trial
git diff --check 77079c548b3968f5efbc652e7a6b4a37a88b6d9f HEAD
```

- **新设计审查摘要（`digest(reports/p34b2c4d-r/design.json)`，不含 `HEAD` 防自引用）**：`33f00d9291ca12a6351a2d1a4886263a9bfacf60b6fb810a0f0f1245025f299e`
- **已拒收的旧 4D 审查摘要**：`69e6f114e0588c2c77865eabbfeadb3801ae338b839eea8d10e1a83573917935`
- **新源码指纹（`design.json.source`）**：`9d54852fcc2384812fbf776245558c4a1d43448af65d8e8adc7b695db125f0db`
- **历史证据清单摘要（`design.json.evidence`）**：`1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c`
- **1299 交接世界点（`point_1299`）**：`37126e0471cc263df4231aae6d11cfced0ca93a2546665d437bad5535f644bf2`
- **质量与脱敏检查**：Ruff lint 与 format 全部通过；公开文档与 `reports/p34b2c4d-r/*.json` 均不含密钥、私有目录路径、真实私聊正文、完整原始请求、完整回包或可派发凭证。
- **未验证项与停机状态**：全程禁网未连接 DeepSeek，未验证线上模型版本、实时条款、真实缓存命中率、线上实扣账单与真实模型选择分布；单轨迹不可外推概率、动机或关系变化；预算无已验证硬上界。当前保持**真实请求 `0`、真实预留 `0`、费用 `0`、密钥读取 `0`、`authorized = false`、`eligible = false`、`dispatch = false`**，等待总设计师审查最终提交后再决定是否开启现场审批。
