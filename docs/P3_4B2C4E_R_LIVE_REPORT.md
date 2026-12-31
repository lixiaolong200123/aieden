# P3.4B-2C-4E-R 跨会话重逢与社交机会真实实验｜脱敏实测与只读复核报告

**单分支真实实验正常结束并完成终态封存；在 `[1302, 1860]` 完整观测窗口内，陈浩（`A02`）与周言（`A03`）未发生再次相遇（`re_encounter.achieved = false`），未形成新的交谈邀请或实际会话，严格双向交流与普通双向交流终点均为 `N/A`。** 第 1304 分钟在花园（`GARDEN`）的 `schedule_review` 合法边界中，DeepSeek 为陈浩从 7 个合法选项中自主选择了第 3 项 **`continue`（继续在 `GARDEN` 执行 `read`）**；该选择与离线预演 [rehearsal.json](../reports/p34b2c4e-r/rehearsal.json) 中的 `pick3_continue_reading` 轨迹及 [branches.json](../reports/p34b2c4e-r/branches.json) 第 3 分支逐字段一致。全程仅产生 1 批 1 次真实 DeepSeek 请求、1 份有效回执、18 次世界提交，峰价估算与时段估算均为 **`1,944` 微元**（`0.001944` 元），无重试、无补样、无续发，正式世界与历史资产零修改。本阶段已结束，**未启动下一阶段**，等待总设计师审查。

[脱敏实测数据](../reports/p34b2c4e-r/live_summary.json) · [4E-R 预注册与修复边界](P3_4B2C4E_R_PROTOCOL.md) · [4E-R 开发验收报告](P3_4B2C4E_R_VALIDATION.md) · [设计绑定](../reports/p34b2c4e-r/design.json) · [七条离线分支对照](../reports/p34b2c4e-r/branches.json) · [4D-R 真实报告](P3_4B2C4D_R_LIVE_REPORT.md)

---

## 授权绑定与实验边界

| 标识项 | 冻结 / 实测值 |
|---|---|
| 北京日期 | `2026-12-31`（由项目所有者在本机前台交互终端完成独立人工确认、A01/A02/A03 三人外发范围确认及已轮换新密钥无回显输入） |
| 批准启用提交 | `e6f46f65dba0f952c45b3ef3fe7f845d9dc70d1b`（基线 `630a1bc23c90e0a772f4705a1f519646eb6a6643`） |
| 批准设计摘要 | `c4dbb939f3373adf8bea102d77a04014043faeacc2d1984021aaac64e6f218bd`（旧 4E 摘要 `d27e41ea...` 硬拒收） |
| 当日执行清单摘要 | `531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01` |
| 批准阶段额度与上限 | `240,000` 微元 ｜ 最大真实请求 `12` 次 ｜ 单分支 `1` 条 ｜ 观测窗 `[1302, 1860)` 及 `1860` 结算 |
| 1301 规范交接世界点 | `766f6891f1065412abf82094d7b00d58bfdbc4d9a7a569566f45df5ceefe6a4e`（继承自 1299 分叉点 `37126e0471cc263df4231aae6d11cfced0ca93a2546665d437bad5535f644bf2`） |
| 历史证据与宿主机库存绑定 | `evidence_binding = 7b80f98a4273be2aaaf9911d711ea17f6aa31f687082809575a64fa5394e6cd8`，`host_inventory_digest` 复核前后一致；历史 B 仍维持 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false` |

---

## 一、真实请求、回执及费用逐笔核对

全程仅触发 1 个模型决策批次（第 1304 分钟）、1 次真实 DeepSeek `pick-v1` 出站请求（`A01` 0 次、`A02` 1 次、`A03` 0 次；无任何本地替代决策 `local_decisions_count = 0`）。请求在 `2026-12-31` 北京日期内完成有效回执并被世界采纳，无超时、无重试、无弃用有效答复、无缓存拆分回退。

| 槽 | 分钟 | 居民 | 模式与原因 | 菜单项数 | 线字节 | 输入估算 | 预留（微元） | 选中展示号与解码动作 | 回执状态 | 耗时（ms） | 输入 Token（命中 / 未命中） | 输出 Token | 合计 Token | 峰价（微元） | 时段估（微元） |
|---:|---:|---|---|---:|---:|---:|---:|---|---|---:|---|---:|---:|---:|---:|
| 01 | 1304 | A02 陈浩 | `non_chat_original` / `schedule_review` | 7 | 3,796 | 8,616 | 19,280 | `3 continue`（`read` @ `GARDEN`） | 有效并采纳 | 884.3 | 1,077（128 / 949） | 5 | 1,082 | 1,944 | 1,944 |
| 合计 | — | — | 1 批 / 1 次 | 7 | 3,796 | 8,616 | 19,280 | 1 项采纳 | 1 / 1 有效 | 884.3 | 1,077（128 / 949） | 5 | 1,082 | 1,944 | 1,944 |

- 回执校验：`distinct_receipt_ids = 1`、`distinct_receipt_digests = 1`、`fallback = 0`、`unknown_calls = 0`、`abandoned_valid = 0`。
- Token 恒等式：`prompt_cache_hit_tokens (128) + prompt_cache_miss_tokens (949) == prompt_tokens (1,077)`，`prompt_tokens (1,077) + completion_tokens (5) == total_tokens (1,082)`。
- 逐笔费率验算（冻结费率 `flash-2026-12-24/V4.1-Flash-1214/exact-v1`；北京时间 10:27 属工作日峰价时段，峰价与时段费率一致，两口径覆盖同一笔调用、不叠加）：
  `ceil((4 × 128 + 200 × 949 + 800 × 5) / 100) = ceil(194,312 / 100) = 1,944` 微元。

---

## 二、陈浩第 1304 分钟的实际选择

第 1304 分钟为 1301 交接后的首个合法模型决策边界（锚点签名 `199430858a50cd8b1072ad6a8719a0fc48f5c5447d851618511d91af49487e4b`，`effects_added = false`，`visible_peers = []`，不暗示 `A03` 所在位置）。陈浩在 `GARDEN` 的 7 个合法选项及实测选择如下：

| 展示号 | 动作（`choice`） | 目标（`target`） | 活动（`goal`） | 房间（`room`） | 实测结果 |
|---:|---|---|---|---|---|
| 1 | `postpone` | `null` | `alone` | `KITCHEN_DINING` | 未选 |
| 2 | `postpone` | `null` | `alone` | `LIVING_ROOM` | 未选 |
| **3** | **`continue`** | **`null`** | **`read`** | **`GARDEN`** | **DeepSeek 自主选中并提交** |
| 4 | `seek` | `A01` | `null` | `LIVING_ROOM` | 未选 |
| 5 | `postpone` | `null` | `alone` | `BALCONY` | 未选 |
| 6 | `postpone` | `null` | `alone` | `GARDEN` | 未选 |
| 7 | `postpone` | `null` | `alone` | `STUDY` | 未选 |

- 选中 `3 continue` 后，陈浩保持在 `GARDEN` 继续 `read`，未移动至 `LIVING_ROOM` 或其他房间；此后至第 1860 分钟结算前未再触发任何居民的模型决策边界。

---

## 三、三位居民的主要生活轨迹

以下仅根据隔离世界已提交的 18 个状态变迁节点（第 1302–1860 分钟）做客观陈述，不推断心理动机或关系含义：

| 分钟 | A01 林远（位置 / 目标 / 活动） | A02 陈浩（位置 / 目标 / 活动） | A03 周言（位置 / 目标 / 活动） | 备注 |
|---:|---|---|---|---|
| 1302 | `BEDROOM_A01` / — / `rest` | `GARDEN` / — / `read` | `LIVING_ROOM` / — / `alone` | 继承 1301 交接状态；1302 记录 `A03->A02` 原生窗口 `spent_face`（未入模） |
| 1304 | `BEDROOM_A01` / — / `rest` | `GARDEN` / — / `read` | `LIVING_ROOM` / — / `alone` | **唯一模型决策**：`A02` 选 `3 continue`（继续在花园阅读） |
| 1318 | `BEDROOM_A01` / — / `rest` | `GARDEN` / — / `read` | `LIVING_ROOM` / — / `wait` | `A03` 在客厅结束 `alone` 进入 `wait` |
| 1320 | `BEDROOM_A01` / — / `rest` | `GARDEN` / — / `wait` | `LIVING_ROOM` / — / `wait` | `A02` 在花园结束 `read` 进入 `wait` |
| 1350 | `BEDROOM_A01` / — / `wait` | `GARDEN` / — / `wait` | `LIVING_ROOM` / — / `wait` | `A01` 在卧室进入 `wait` |
| 1360 | `BEDROOM_A01` / — / `wait` | `GARDEN` / — / `wait` | 移动中 → `BEDROOM_A03` (`move`) | `A03` 离开客厅前往卧室 |
| 1361 | `BEDROOM_A01` / — / `wait` | `GARDEN` / — / `wait` | `BEDROOM_A03` / — / `sleep` | `A03` 抵达卧室入睡 |
| 1365 | `BEDROOM_A01` / — / `wait` | 移动中 → `LIVING_ROOM` (`move`) | `BEDROOM_A03` / — / `sleep` | `A02` 离开花园途经客厅（此时 `A03` 已在卧室入睡，未同室） |
| 1366 | `BEDROOM_A01` / — / `wait` | 移动中 → `BEDROOM_A02` (`move`) | `BEDROOM_A03` / — / `sleep` | `A02` 移动至卧室 |
| 1367 | `BEDROOM_A01` / — / `wait` | `BEDROOM_A02` / — / `sleep` | `BEDROOM_A03` / — / `sleep` | `A02` 抵达卧室入睡 |
| 1382 | `BEDROOM_A01` / — / `sleep` | `BEDROOM_A02` / — / `sleep` | `BEDROOM_A03` / — / `sleep` | 三人全部在各自卧室睡眠 |
| 1829 | `BEDROOM_A01` / — / `sleep` | `BEDROOM_A02` / — / `sleep` | `BEDROOM_A03` / — / `alone` | 次日清晨 `A03` 先醒来 |
| 1846 | `BEDROOM_A01` / — / `sleep` | `BEDROOM_A02` / — / `alone` | `BEDROOM_A03` / — / `alone` | `A02` 在卧室醒来 |
| 1854 | `BEDROOM_A01` / — / `sleep` | `BEDROOM_A02` / — / `alone` | 移动中 → `LIVING_ROOM` (`move`) | `A03` 离开卧室途经客厅 |
| 1855 | `BEDROOM_A01` / — / `sleep` | `BEDROOM_A02` / — / `alone` | 移动中 → `KITCHEN_DINING` (`move`) | `A03` 前往厨餐厅 |
| 1856 | `BEDROOM_A01` / — / `sleep` | `BEDROOM_A02` / — / `alone` | `KITCHEN_DINING` / — / `eat` | `A03` 在厨餐厅进餐 |
| 1858 | `BEDROOM_A01` / — / `alone` | `BEDROOM_A02` / — / `alone` | `KITCHEN_DINING` / — / `eat` | `A01` 在卧室醒来 |
| 1860 | `BEDROOM_A01` / — / `alone` | `BEDROOM_A02` / — / `alone` | `KITCHEN_DINING` / — / `eat` | 抵达观测窗结算边界 `1860`，完整收敛结束 |

---

## 四、陈浩与周言是否再次相遇

- **主终点判定**：**否**（`re_encounter.achieved = false`）。
- **观测完整性**：`status = "complete"`、`last_committed_minute = 1860`、`complete_window = true`、`observation_incomplete = false`、`observation_basis = "full_window_1302_to_1860_settled"`。本次为完整窗口下的确定性无相遇结果，非截断观察。
- 全部 18 个提交节点及全窗任意分钟均有 `mutual_a02_a03_after = false`：第 1365 分钟陈浩由花园向卧室移动途经客厅时，周言已于第 1360–1361 分钟提前回到 `BEDROOM_A03` 入睡，两人全程未同室共处。

---

## 五、相遇地点、时刻及持续时间

因全程未发生任何瞬时或持续相遇，各项相遇度量均为零或空：

- `first_minute = null`、`elapsed_since_1301 = null`、`room = null`、`first_kind = null`、`trigger_minute = null`、`arrival_process = null`；
- `instant_count = 0`（`instant_encounters = []`）；
- `sustained_count = 0`（`sustained_intervals = []`）；
- `settled_minutes = 0`。

---

## 六、双方是否获得主动接触对方的合法机会

双方在 1301 之后均**未获得**任何主动接触对方的 `seek` 或 `talk` 合法选项（`three_questions.who_got_contact_choice = []`）：

| 方向 | `seek` 选项分母 / 选中 | `talk` 选项分母 / 选中 | 仅含其他同伴目标的决策次数 | 缺失分母原因 |
|---|---:|---:|---:|---|
| `A02 -> A03` | `0 / 0` | `0 / 0` | `1`（第 1304 分钟含 `seek A01`） | `no_talk_option_offered` |
| `A03 -> A02` | `0 / 0` | `0 / 0` | `0` | `no_talk_option_offered` |

- 第 1302 分钟存在 1 条非模型机会审计记录：`direction = "A03->A02"`、`mutual_visible = false`、`routed_to_model = false`、`has_seek_option = false`、`has_talk_option = false`、`reasons = ["native_window:spent_face"]`。
- 与其他同伴的接触链 `other_contacts = []`、`pair_chains = []`。

---

## 七、是否形成新的交谈邀请及实际会话

- **新交谈邀请**：`0`（`proposals_sent = 0`、`proposals_delivered = 0`、`receiver_response_option_count = 0`、`receiver_accepted_count = 0`、`receiver_declined_count = 0`、`proposals_expired_count = 0`）。
- **新实际会话**：`0`（`new_conversations_opened = 0`、`first_new_conversation.proposal_key = null`、`opened_minute = null`、`speeches_count = 0`、`closed = null`）。

---

## 八、历史告别记忆的检索、展示及后续选择

4D-R 第 1300 分钟告别会话写入的两条历史记忆（A02 `heard/direct/listener`；A03 `speech/experience/speaker`）在本轮跨会话投影审计结果如下（`three_questions.who_saw_farewell_before_choice = ["A02"]`）：

| 居民 | 1300 历史告别记忆 | 首个合法模型决策 | 首个面向对方决策 | 关键投影与采纳审计字段 |
|---|---|---|---|---|
| **A02 陈浩** | `minute=1300`, `kind="heard"`, `knowledge="direct"`, `role="listener"` | **第 1304 分钟**（真实出站） | `N/A`（`no_peer_facing_model_decision`） | `raw_episode_present=true`、`in_recent=true`、`retrieved=true`、`truncated=false`、`trimmed_out=false`、`in_final_episodes=true`、`in_final_earlier=false`、`people_field_present=true`、`other_in_people=false`、`in_m_people_last_interaction=false`、`request_age_min_at_t=4`、`ledger_age_min_at_t_plus_1=5`、`in_relay_sources=false`、`actually_dispatched=true`、`receipt_valid=true`、`choice_adopted=true`、`world_committed=true`；随后选择 **`continue`（`target=null`）** |
| **A03 周言** | `minute=1300`, `kind="speech"`, `knowledge="experience"`, `role="speaker"` | `N/A`（`no_post_1301_model_decision`） | `N/A`（`no_peer_facing_model_decision`） | 1301 后无合法模型决策边界触发 |

- **解释边界**：`A02` 在第 1304 分钟合法决策前完整检索并展示了第 1300 分钟直接听闻的告别记忆（无截断、无裁剪），随后选择了 `continue`；因单条轨迹且当时菜单中无面向 `A03` 的选项，不能由此推断心理态度、回避意图或关系变化。

---

## 九、严格双向交流及普通双向交流判定

- `first_new_conversation.strict_bilateral = "N/A"`
- `first_new_conversation.ordinary_bilateral = "N/A"`
- **判定依据**：完整 `[1302, 1860]` 窗口内未发生再次相遇、未发出新交谈邀请、未开启任何新会话（`new_conversations_opened = 0`、`speeches_count = 0`），按预注册协议定义无新会话可判定，记为 `N/A`（合法实验结果，非截断遗漏）。

---

## 十、私人信息边界与转述来源检查

- `a01_p2_private_leak = false`（未向公开上下文泄露 `A01` 私人信息）；
- `private_relay_to_public = false`（运行后复检 `--privacy` 通过，4D-R 全部 7 项隐私探针及私聊范围截断探针均为 `true`）；
- 第 1304 分钟 `A02` 请求审计 `in_relay_sources = false`，全程实际转述发言次数 `relay_utterances = 0`；
- 脱敏报告 [live_summary.json](../reports/p34b2c4e-r/live_summary.json) 与本文档不含任何密钥、私有目录绝对路径、原始回执 ID、原始请求正文或完整 HTTP 回包。

---

## 十一、实际 Token 用量、费用估算及剩余预算

按冻结费率 `flash-2026-12-24/V4.1-Flash-1214/exact-v1` 核算（峰价估算与时段估算针对同一笔调用，**不累加**）：

| 项目 | 金额 / 数值 | 说明 |
|---|---:|---|
| 实际出站 / 有效回执 / 未知调用 / 回退 | `1 / 1 / 0 / 0` | 1 批次 1 次真实请求（上限 12 次），无重试与弃用 |
| 实际 Token 用量 | 输入 `1,077`（命中 `128` / 未命中 `949`）+ 输出 `5` = **`1,082`** | `usage = [1077, 128, 5]`（`[prompt, cache_hit, completion]`） |
| 批次预留占用（`held_total` / `largest_batch` / `max_occupied`） | `19,280` 微元 | 第 1304 分钟 `A02` 单槽预留 |
| 本轮实际峰价估算（`peak_estimate`） | **`1,944` 微元**（`0.001944` 元） | 保守记账口径 |
| 本轮时段费率估算（`time_estimate`） | **`1,944` 微元**（`0.001944` 元） | 10:27 属工作日峰价时段，与峰价一致、不叠加 |
| 预留与实际峰价差额 / 未发释放 / 未知风险 | `17,336 / 0 / 0` 微元 | 单槽已结清，无挂起风险 |
| 4E-R 阶段批准额度 / 阶段剩余 | `240,000` / **`238,056` 微元** | `fee_overrun = false`、`stage_frozen = false` |
| 4E-R 前历史累计峰价（4D-R 前 `286,681` + 4D-R `942`） | `287,623` 微元 | 4D-R 预留未重复扣费 |
| 4E-R 后项目与北京当日保守累计峰价 | **`289,567` 微元**（`0.289567` 元） | 历史未知日分摊保守计入当日 |
| 项目与北京当日剩余可用估算余额 | **`710,433` 微元**（`0.710433` 元） | 距各自 `1,000,000` 微元上限；剩余额度不可用于补样或续发 |
| 供应商实扣账单 / 计费硬顶声明 | `supplier_debit = null`、`verified_upper_bound = null`、`hard_bound_verified = false` | 尚未与供应商账单独立对账 |

---

## 十二、独立终态封存与只读重放验证

- **账本链与封存凭证**：私有一次性目录包含连续 `001`–`023` 共 **23 条事件**（`commit → batch → dispatch → receipt → adopt → 17×commit → stop`），`marker` 绑定等于 `digest(hold)`（`531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01`），`proof` 记录 `count = 23` 且 `head = 77ebbc4cc2e8fc961baaf5ad9d7c7cb182f415ab00618809c599418b339e34cc` 与链尾精确一致，`stop.result` 摘要为 `c234e02f264ff49e1ddcadca77841b6c07b82546003d5c759c4582e163351e6e`。
- **离线只读重放一致**：独立执行 `.venv/bin/python -m tools.eden_encounter_followup --verify`，从第 1299 分钟分叉点经 1301 交接完整重放全部 18 次世界提交与封存校验，输出与项目所有者本机终端结果逐字段一致，且与离线预演 `pick3_continue_reading` 在状态、18 次提交、相遇、记忆可见性及次级终点上完全一致（`trajectory_matches_offline_pick3 = true`）。
- **不可变性与一次性消费门禁**：只读复核前后，4E-R 私有目录文件清单及内容哈希、`4D-R`/`4C`/`3B-R` 宿主机历史库存摘要均零变化（`private_inventory_unchanged = true`、`historical_inventory_unchanged = true`）；运行后再次执行 `--preflight` 返回 `status = "blocked"`、`ledger_fresh = false`、`blocker = "ledger_already_consumed"`、`outbound = 0`，证实一次性消费门禁已生效，禁止重跑、续发或补样。
- **复核边界与停机状态**：本地封存依赖本机存储可信，无第三方外部签名；提交本实测报告后 `HEAD` 将前移，`--verify` 仍可在报告提交上通过 `merge-base` 执行只读重放核验，同时实时启动门自然拒绝在报告提交上重新启用。**本轮 4E-R 真实实验已完整封存并停机，未启动下一阶段，等待总设计师审查。**
