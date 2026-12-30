# P3.4B-2C-4D-R 私聊转述隔离修复与单场预注册

本文件为 `P3.4B-2C-4D-R` 独立预注册与修复边界说明，不修改原 `docs/P3_4B2C4D_PROTOCOL.md`、`docs/P3_4B2C4D_VALIDATION.md` 及 `reports/p34b2c4d/`。基线提交 `77079c548b3968f5efbc652e7a6b4a37a88b6d9f`（父提交 `86118aa1dfe6a6b2fa56cf46f1cca9beb6e554a5`）；旧 4D 审查摘要 `69e6f114e0588c2c77865eabbfeadb3801ae338b839eea8d10e1a83573917935` 已永久拒收，不可沿用。

## 1. 生产引擎修复与来源策略

本阶段仅最小修改正式引擎中与转述来源资格判断直接相关的两个文件：

- `eden-server/src/eden/memory.py`：在 `MemoryStore` 上新增内部只读接口 `entry(ordinal, audit=())`，仅按当前 `Draft` 未提交审计队列与当前分支的 `ancestors()` 祖先快照 `cutoff` 解析单条 `private_log` 记录；禁止跨世界、跨分支或越过 `cutoff` 读取未来记录。不修改 `MemoryStore.recent`、`MemoryRetriever.retrieve`、`Engine.recall`、记忆排名、存储模式或旧数据库。
- `eden-server/src/eden/social.py`：新增只读来源链校验器 `verify_relay_source`（含确定性去重、严格递减序号防循环、同分钟事件先后及 `strict_past` 兼容、owner/episode/peer/receivers/channel/private/knowledge/form/share-fact 交叉核验）；在 `Batch.chat_options`（由 `p34b1.parallel.Batch` 继承并经 `installed()` 覆盖正常与实验引擎）中于 `offer`/`extend`/编号/洗牌/绑定前排除无再传播资格的 `heard` 记录，不为填满空位回填更早记录；在 `Batch.speak` 发射 `utterance` 前增加防御性绑定与来源复核，异常即阻断并保持事务原子回滚。

**转述资格裁定（仅适用于 `relay`）**：

- 公开发言直接听闻（含合法公开旁听 `bystander`）：本人记忆按原规则保留；本人确实接收且来源证据完整时允许 `relay`。
- 公开听闻转述（`knowledge="reported"`）：沿 `episode -> utterance -> source episode` 逐跳追溯至合法公开非转述原始发言（`say`/`bye`/`share`），每一跳均通过才允许 `relay`。
- 任何直接或间接源自 `whisper` 的听闻：本人记忆与检索按原规则完整保留；**全部禁止进入 `relay`（含转入另一场私聊、同一对象、同一房间或同一会话，无例外）**。
- 缺失、未知、冲突、循环、越界、伪造标记或无法核实：不删除、不伪造原记忆；拒绝转述，在 4D 冻结及执行路径按异常阻断出站。
- 混合记忆（含文本相同的独立公开源与私聊源）：按独立来源链逐条裁定，仅保留拥有完整公开来源链的那一条，不依赖关键字、姓名、相似度或文本哈希。
- 本人经历 `share`、普通 `say`、`bye`、`pass`、`stay`、`exit` 及生活动作保持原语义不变。本修复不新增信任、保密承诺、关系惩罚、秘密标签、自由文本、二次分类器或模型调用，也不宣称阻断所有可能的自然语言泄密。

## 2. 科学设计、边界与预算（保持 4D 不变）

- 场景与起点：原三人住宅、固定花园 P2、A02 陈浩与 A03 周言、`TARGET`、`fixed`、`M`、世界 `seed=1`、REUNION 关闭，仅研究公开 P2，不推进正式世界，不复用历史或 4C 答案作为开局。
- 轮次与窗口：第 1300 分钟全新选择，仅 1300–1303 允许取答，最多 4 批、8 次请求、原 4 次发言上限；1304 仅允许原规则下无新请求的确定性处理。主终点仍为同一会话内双向已提交有效发言与同源接收，辅终点仅 `say`/`share`；未确认结束保持 `observation_incomplete` 且 `strict`/`ordinary` 均为 `null`。
- 动态菜单与绑定：4D-R 适配层 `menu.py` 允许混合记忆中的合法私聊记录被正常排除，不再因 `recent` 含 `whisper` 整批失败；但若最终菜单出现非法/私聊 `relay`、漏项、错绑、跨人引用或账本损坏诊断，整批在出站前以 `menu_rejected` 停机；冻结后至 `speak` 前的调包、旧号、错目标或伪造来源在发送/执行前拒绝，产生零越权事件与零提交。
- 首批与预算：首批 A02/A03 仍为 11/8 项、4495/4581 字节、22076/22420 微元，合计 44496 微元，须与 4B/4C 冻结 V1 逐字节一致。历史峰价累计估算 286681 微元（不重复扣 4C 预留），开始余额 713319 微元，阶段估算额度 200000 微元，满额后余额 513319 微元，北京日限额与项目上限各 1000000 微元；维持 `conservative_estimate_v1`、`verified_upper_bound=null`、`hard_bound_verified=false`，动态全批预留、风险未清即停、超时停机、无重试、无补样、零续发、封存与只读复核规则原样保留。

## 3. 历史可复现性、版本门禁与停机状态

- 历史证据：4C 及更早工具、原始日志、封存凭证与旧 `docs/P3_4B2C4D_*`、`reports/p34b2c4d/` 零修改。旧 B 恢复状态保持 `recovered_unsealed`、`original_seal_status=missing`、`original_seal_verified=false`、`official_replay_passed=false`。
- 双路径交接：通过独立只读临时检出与独立解释器在基线提交 `77079c5` 上复验原缺陷（`baseline_private_relay_to_public=true`）及 3B-R/4A/4B/4C 不可变历史，输出纯 JSON 交接指纹（含第 1299 分钟世界点与 1300 首批摘要），再由修复后的当前引擎重建 1299 并逐点核对一致后执行 1300–1304。旧引擎仅用于禁网历史核验，永不作为实付运行时。
- 门禁与消费约束：新 `release()` 校验 `HEAD^ == 77079c5`、父链至 `86118aa` 与 4B 基线、改动路径白名单、受控工作树洁净、`reports/p34b2c4d-r/design.json` 提交一致及拒收旧审查摘要。继续复用原 `.aieden-dialogue-4d-v1` 独占目录与全局互斥锁，同一 4D 实验仍严格一次性消费。
- 审批分离：区分设计摘要（不含 `HEAD`）、启用提交与北京当日清单。本轮仅授权开发与禁网验收；修复通过后 `--preflight` 报告 `private_relay_to_public=false`、`technical_checks_passed=true`，但 `authorized=false`、`eligible=false`、`dispatch=false`、`outbound=0`，等待总设计师审查后再决定现场审批。
