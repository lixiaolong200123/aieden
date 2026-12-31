# P3.4B-2C-5C 私聊选项分级开放与首次自主社交决策预演｜冻结离线协议

本文件在**执行任何 5C 离线观察、范围放行或 380 组合预演之前**预先冻结 `P3.4B-2C-5C` 的范围裁定、验证规则、拦截顺序、穷举验证矩阵、成本口径与验收门禁。本阶段**严格止于隔离离线验证**，不实现任何实付发送入口、不读取真实密钥、不加载含凭证环境文件、不连接供应商或余额接口、不输出可执行实付命令或确认串、不新增任何真实费用/预留/消费标记（`authorized = false`、`dispatch = false`、`real_outbound = 0`、`real_key_reads = 0`、`new_real_cost = 0`、`new_real_reserve = 0`）。所有离线模拟选择均严格标注来源，绝不表述为居民的真实意愿、模型偏好、关系变化或概率。

---

## 一、基线绑定、保护范围与冻结不变条件

| 标识项 | 固定值 | 证据层级说明 |
|---|---|---|
| 5B 基线提交 | `c36a9c29eaf5c72856f0cb1300555a436fefb0dd` | 5B 离线验收交付点（在 `2105` 以 `whisper_option_out_of_scope` 拒发回滚至 `2104`） |
| 5A 父提交 | `b88c81d18a95ec9b185aedcb20a52a72b5a71440` | 5A 离线验证交付点（`1860→1980` 确定性终态） |
| 4E-R 报告提交 | `4bc3c0789ffa277f5b4e485881cfdaa2228d7a2d` | 4E-R 真实实验脱敏报告点 |
| 4E-R 真实运行启用提交 | `e6f46f65dba0f952c45b3ef3fe7f845d9dc70d1b` | 4E-R 真实运行版 |
| 4E-R 封存执行清单摘要 | `531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01` | **最后真实封存历史点为第 `1860` 分钟**（`23` 事件，`proof.head = 77ebbc4c...`） |
| 5A 第 1860 分钟延长时域点 | `8f38a2b576e293876e196fffdaa5817d1eea4db965f983c256cb382ace99e374` | `duration_days = 2`（`end = 3300`）与 4E-R 1860 业务等价 |
| 5A 第 1980 分钟离线终态点 | `d1a507e44d934c9aca7578b8355533b52c89bdd6ba325ee0c91d7513f3b6d0ab` | **确定性离线推演点**（绝非新的实付封存） |
| 5B 第 2104 分钟回滚点 | `22479019e4845e7174f6f14e6474189a4bd7252d265afb3d43299f3e708cee0f` | **确定性离线推演点**（`2105` 批前最后已提交世界状态） |

- **历史证据约束**：保留历史 B `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false`。不得从公开 JSON 拼装居民；原件缺失、版本不符或摘要失配时，阻断历史结论（`engineering_status = BLOCKED`）并继续执行独立合成测试。
- **变更边界**：仅新增独立 5C 包（`tools/eden_whisper_scope/`）、5C 文档（`docs/P3_4B2C5C_*.md`）与 5C 脱敏报告（`reports/p34b2c5c/`）。严禁修改全局 `PRIVATE_BLOCKED_CHOICES`、旧版 `SUPPORTED_NON_CHAT`、原始决策引擎、既有 4D-R/4E-R/5A/5B 代码、旧版路径白名单、封存账本或历史脱敏报告。
- **规则不变条件**：保持三人住宅、`seed = 1`、`TARGET`、`fixed`、`M`、`REUNION` 关闭及全部既有生活、认知、日程、冷却、预算、提示语、洗牌和解析规则不变。严禁删除 `whisper`、重排选项、补 `people` 字段、提示周言位置、改变人物性格/目标权重/行为效果或将周言 `A03` 人为入模。
- **终点约束**：仅研究第 `2105` 分钟首批两人决策（`A01`、`A02`）的校验、拦截或隔离提交。**绝不进入第 `2106` 分钟**，不扩至午后，不启动第二批模型选择；若第 `2105` 分钟内出现额外模型批次且无法证明首批原子性，则停在额外批前并返回 `BLOCKED`。

---

## 二、5C 专用分级范围规则（默认拒绝）

仅当全部前置条件成立时，5C 独立范围验证器才允许把原生 `whisper` 作为“发起私聊的意向”保留在非会话决策菜单中进入**离线模拟选择**：

1. **严格历史范围限定**：
   - 经只读核验的 `4E-R (1860) → 5A (1980) → 5B (2104)` 唯一可信起点；
   - 分钟严格等于 `2105`；
   - 完整同批角色严格为 `["A01", "A02"]`（按排序顺序，`A03` 不入模且不可见）；
   - 双方均不在任何会话中（`s.social.chats` 为空）；
   - 双方在公共房间 `LIVING_ROOM` 面对面互见（`mutual(s, "A01", "A02") == True`）；
   - 原生非会话 `pick-v1` 选择菜单（无 `effects`、无 `earlier`、无会话内选项）。
   - 任何未知状态、越域角色、其他分钟、缺人、会话中状态默认拒绝。
2. **旧门禁不变对照**：
   - 对同一份未改动的 `2105` 原生请求，旧版 `tools/eden_encounter_followup/menu.py` 的 `freeze_request` 必须继续以 `ScopeTruncated("whisper_option_out_of_scope")` 拒绝，并将世界保持在 `2104`。
3. **请求体零改动证明**：
   - 旧版拒绝前原包与 5C 合法候选的模型请求体（`compact(r.body).encode()`）必须**逐字节完全一致**（零字节差异）。5C 协议版本与审计摘要仅在独立元数据/绑定中记录，不改变模型可见的任何字符。
4. **原生 `whisper` 意向项最小白名单结构**：
   - 依据 `eden.social.Batch.contacts`（`eden-server/src/eden/social.py:1214–1226`）与 `eden.projection.project`（`eden-server/src/eden/projection.py:157–168`），`options["whisper"]` 每项 `[pick, fields]` 仅允许：
     - `pick`：`type(pick) is int` 且在 `1..N` 唯一双射范围内（展示号非引擎下标）；
     - `fields` 键集合严格等于 `{"peer", "activity", "room", "window"}`：
       - `peer`：`str`，经 `targets(c)` 绑定至当前面对面互见的唯一另一人（`A01 -> A02`、`A02 -> A01`），且与 `batch.bindings[option_id]` 一致；
       - `activity`：严格等于 `"whisper"`；
       - `room`：严格等于当前公共房间（`c.observation.room == "LIVING_ROOM"` 且非私人卧室）；
       - `window`：长度为 `2` 的纯整数列表 `[t + 1, t + reply_minutes]`（禁止 `bool` 冒充整数）；
     - 对应 `ActionOption` 不得携带 `content`、`request`、`origin`、`proposal_version`、`deadline`、`item`、`recall`、`recall_query`、`leave_after`，且 `attempt is False`、`listen is False`、`valid_at == c.minute`；
     - 冷却校验：`Batch.cool(a, other, "whisper") not in s.social.cooldown`（注：`talk` 与 `whisper` 独立检查冷却，本批事实不可推广为所有面对面相遇均生成 `whisper`）；
     - 数量校验：每人对每个当前可见对象至多 `1` 项 `whisper`，禁止重复私聊项。
5. **全载荷与来源链审计（不只搜索 `whisper` 字符串）**：
   - 系统消息与 `SYSTEM` 常量一致，用户消息经 `eden.deepseek.strict` 解析（拒绝重复键与非法常量）；
   - `episodes`：禁止 `channel == "whisper"`；全部事件严格过去时（`ep["minute"] < c.minute`）；所有 `"heard"` 事件须经 `verify_relay_source` 与已提交 `MemoryStore` 验证为公开来源且无私聊祖先；所有 `"speech"` 事件源发话须 `private is False`；所有其他事件均须核验归属与已提交记录；
   - `earlier`：非会话菜单禁止携带；`effects`：禁止携带；`commitments`/`recent`：禁止私聊记录或未授权载荷；
   - `people`：仅允许在 `reasons == ["schedule_review"]` 时出现且仅包含 `seek`/`knock` 目标（本批 `reasons == ["new_peer"]`，应缺省）；
   - 其他选项：`seek` 房间必须严格等于居民 `s.social.known[a][target]` 且为公共房间（核验 `A02` 的 `seek A03` 指向已知 `STUDY`、`knock A03` 指向静态 `BEDROOM_A03`，二者均不代表知晓 `A03` 当前隐匿位置）；不可见人物不得出现在 `peers` 中。

---

## 三、选择、拦截与执行的严格顺序

仅使用本地隔离的模拟答案适配器，严格按以下 5 步执行：

1. **批前冻结与整批审查**：从唯一 `2104` 快照重建 `2105` 批前状态，冻结双方菜单、绑定、世界点与请求摘要；整批通过 5C 验证器后才进入选择阶段。
2. **整批响应校验**：两份模拟答案来自同一批前状态、互不可见；经原生 `parse`/`original`/`decode`/`bind` 逐一核验。任一出现缺人、重复、跨人、签名不符、过期状态、`bool` 冒充整数、越界、超时或非法响应，整批拒绝，绝不采纳半批结果。
3. **执行前私聊意向拦截（`private_intent_stop`）**：在任何原生动作执行、`propose`、邀请入队、窗口扣除、世界提交或记忆写入**之前**，检查两份已绑定选项。任一选 `whisper` 时：
   - 标记 `disposition = "private_intent_stop"`、`valid_choices = true`、`world_adopted = false`、`propose_calls = 0`、`resolve_calls = 0`；
   - 仅在脱敏报告中记录双方模拟选择类别、目标、谁选了私聊、谁的非私聊选择随批未执行及停止原因；
   - 原子回滚至 `2104`，清空待答状态，校验世界摘要、事件序列、队列、窗口、冷却与记忆均与 `2104` 完全一致。
4. **非私聊隔离执行（止于 `2105`）**：若双方均未选 `whisper`，在一次性隔离副本中按原引擎执行该整批至 `2105` 结算为止（严禁进入 `2106`，严禁启动第二批模型选择）；记录各自绑定、原生冲突裁决、邀约、移动或其他结果，严格区分“发起寻找”与“找到”、“发出邀请”与“会话成立”。
5. **异常隔离与清理**：任何意外私密路径、绑定不一致或执行异常均整批回滚并单独归类为 `anomaly`（绝不归入 `private_intent_stop` 或正常成功）；每组完成后销毁/复位副本并确认下一组自同一 `2104` 点起步。

---

## 四、380 组合穷举验证与参考基线表

按实际菜单展示号笛卡尔积穷举 `N_A01 × N_A02` 全部联合选择（由代码实算后与独立预期比对，不符即输出最小反例并阻断）：

| 类别 | 独立预期数量 | 预期处理 |
|---|---:|---|
| 仅 `A01` 选 `whisper` | `19` | 执行前拦截并原子回滚至 `2104` |
| 仅 `A02` 选 `whisper` | `18` | 执行前拦截并原子回滚至 `2104` |
| 双方均选 `whisper` | `1` | 执行前拦截并原子回滚至 `2104` |
| 双方均未选 `whisper` | `342` | 隔离执行至 `2105`，分列合法执行 / 合法原生冲突 / 异常 |
| **合计** | **`380`** | `38` 组意向停止 + `342` 组非私聊隔离执行 |

- **独立参考核对表（仅比对，不硬编码进生成逻辑）**：
  - `A01` 林远：`19` 项、`4,718` 字节、`22,968` 微元保守预留；面向 `A02` 含 `talk`、`invite`、`whisper`，面向 `A03` 含 `knock`。
  - `A02` 陈浩：`20` 项、`5,500` 字节、`26,096` 微元保守预留；面向 `A01` 含 `talk`、`invite`、`whisper`，面向 `A03` 含 `seek`（`STUDY`）、`knock`（`BEDROOM_A03`）；`1300` 告别记忆在 `episodes` 中、年龄 `805` 分钟、`people` 缺省。
  - 整批原包保守预留参考：`49,064` 微元（`0.049064` 元；非供应商实扣、非可信硬上界）。
  - 历史项目累计峰价估算 `289,567` 微元，估算剩余 `710,433` 微元；项目与北京自然日分别核对，模拟跨日不重置账本。
- **统计与解释禁区**：380 组合属于软件穷举测试，绝非 380 条真实居民样本；严禁将 `38/380` 解释为私聊概率；本阶段真实选择状态一律为 `not_run`。

---

## 五、动态验收门禁标准（禁止写死 PASS）

工程验收状态由以下全部核验项动态汇总，任一项非 `true` 即返回 `BLOCKED`：

1. `git_lineage_and_protected_files_ok`（基线 `c36a9c29` 祖先链与 5C 路径白名单通过）
2. `verified_4er_seal_and_isolated_checkout`（4E-R 只读封存与隔离检出核验通过，原件零变化）
3. `handoff_1860_1980_2104_continuity_ok`（1860 等价、1980 连续性及 2104 唯一可信起点通过）
4. `old_5b_gate_reproduces_rejection`（旧版 5B 在 2105 以 `whisper_option_out_of_scope` 拒发并回滚至 2104）
5. `request_parity_minute_jump_and_process_ok`（逐分钟、事件跳步与双进程 2105 请求摘要一致）
6. `zero_byte_request_diff_and_anchors_ok`（5C 合法候选与旧版拒绝前原包逐字节零差异，全部选项/字节/预留/记忆锚点匹配）
7. `matrix_380_exhaustive_and_counts_ok`（实算覆盖 380/380，38 组意向停止全部零执行且原子回滚，342 组无异常且无额外同分钟批破坏原子性）
8. `order_repeat_and_hook_off_parity_ok`（答案到达顺序颠倒、重复提交、去钩子对照与双进程归一化矩阵摘要一致）
9. `synthetic_counterexamples_all_passed`（全部合成反例与 4D-R 7 项隐私探针通过）
10. `httpx_socks_proxy_isolation_passed`（代理隔离测试通过）
11. `zero_real_spend_and_zero_key_reads`（`real_outbound == 0`、`real_key_reads == 0`、`authorized is False`、`dispatch is False`）
