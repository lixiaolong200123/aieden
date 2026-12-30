# P3.4B-2C-4E 跨会话记忆与自然再相遇｜脱敏开发验收与送审报告

**等待总设计师审查；离线开发与禁网验收已全部通过，实付入口默认关闭。** 本轮在基线提交 `60829370c55a7d08afad38f1fe84e733cfc7f8b4` 上完成了独立只读历史核验与 4D-R 封存账本 1301 状态就地交接、三位居民自然推进与动态 V1/非会话菜单投影、跨会话记忆检索与隐私范围截断审计、第 1304 分钟七个合法展示号的离线分支验证、10 条真实前缀完整离线轨迹与 5 组独立合成夹具、25 项预算与故障演练，以及受控实付门禁与脱敏送审材料。全程禁网：**真实出站 `0`、真实费用 `0`、真实预留 `0`、密钥读取 `0`、正式世界与历史资产零修改**。真实未运行模板见 [not_run.json](../reports/p34b2c4e/not_run.json)。

[预注册协议](P3_4B2C4E_PROTOCOL.md) · [设计绑定](../reports/p34b2c4e/design.json) · [交接与首批核验](../reports/p34b2c4e/handoff.json) · [1304 七格结果](../reports/p34b2c4e/branches.json) · [离线轨迹与合成探针](../reports/p34b2c4e/rehearsal.json) · [25 项故障演练](../reports/p34b2c4e/faults.json) · [未运行模板](../reports/p34b2c4e/not_run.json)

---

## 一、独立历史核验、版本锁边界与 1301 世界交接

### 1.1 原 CLI 状态 vs 独立只读历史核验器

|检查项|状态|说明与证据边界|
|---|---|---|
|原 4D-R CLI（当前报告 HEAD `6082937`）|`blocked_by_head_version_lock`|4D-R `control.release()` 严格锁定 `HEAD^ == 77079c5` 且 4D-R 一次性消费标记已占用；报告提交后自然拒绝重新启用|
|原 4D-R `release()`（隔离旧检出 `83d9d9b`）|`passed`|在只读隔离检出 `83d9d9b` 中核验旧 `sources()`、`design.json`、`REVIEW_4DR`、`protocol`、`dependencies` 与生产文件摘要全部匹配|
|原 4D-R `--verify`（复制凭证至临时检出 `83d9d9b`）|`failed`（预期边界）|复制本机 `observation.json` 改变设备/inode/时间戳，证实不能靠复制文件伪造本机库存身份|
|4E 独立只读历史核验器（`--history`）|`passed`|在原主机原文件身份上核验 3B-R / 4C / 4D-R 库存与账本，并在隔离检出 `83d9d9b` 核验原代码，两份证据通过 `evidence_binding` 绑定|
|4D-R 报告差分（`83d9d9b..6082937`）|`passed`|仅含 `docs/P3_4B2C4D_R_LIVE_REPORT.md` 与 `reports/p34b2c4d-r/live_summary.json` 两份报告文件，零代码漂移|
|受保护源路径检查|零漂移|仅新增 `tools/eden_encounter_followup/`、`docs/P3_4B2C4E_*.md`、`reports/p34b2c4e/`，正式引擎与旧工具/旧报告/历史凭证零修改|

- **4D-R 封存账本独立重算核验**：
  - 审查摘要：`33f00d9291ca12a6351a2d1a4886263a9bfacf60b6fb810a0f0f1245025f299e`；
  - 执行清单摘要：`bc46da4ff3f3a55b1c816d2709e1e3c9a826103bdad4702fa9533b32d564eb96`（与 `.consumed` 标记绑定相等）；
  - 9 条事件链精确匹配 `batch → dispatch → receipt → dispatch → receipt → adopt → commit → commit → stop`，重算链尾等于独立 `proof.head` = `642844b8c57536ffb1c43f0463d0901ea7f9e230eddb52ad0bd70f437db79fbf`；
  - 槽位与计费：槽 1（`A02` 选 `6 stay`，峰价 `545` 微元）+ 槽 2（`A03` 选 `5 bye`，峰价 `397` 微元）= **`942` 微元**，2 份互异回执身份与摘要，`fallback = 0`，`unknown_risk = 0`，终止结果摘要 `66a4e75a38e7379fe65ca337f664b9261cac993caaa1b89fe1c67ef549dc6784`，业务态 `complete`、`strict = false`、`ordinary = false`。
- **历史证据边界**：旧 B 保持 `recovered_unsealed`、`original_seal_status = "missing"`、`original_seal_verified = false`、`official_replay_passed = false`；4C 保持 `complete`、`12/12` 有效、`6` 完整对、封存有效、`risk = 0`、`settled = 5,560` 微元。4D-R 封存仅证明其自身单分支记录，依赖本机存储可信、无第三方签名。复核前后本机全部私有文件清单零变化。

### 1.2 第 1301 分钟就地交接与双进程一致性

从 3B-R 截止第 1299 分钟前缀（`point_1299 = 37126e0471cc263df4231aae6d11cfced0ca93a2546665d437bad5535f644bf2`，绝不读取旧 B 1299 后轨迹）在临时目录中只读重放 4D-R 第 1300、1301 分钟，于回调内就地捕获完整世界点：

- **1301 规范世界点（`point_1301`）**：`766f6891f1065412abf82094d7b00d58bfdbc4d9a7a569566f45df5ceefe6a4e`（两次独立进程重建完全一致）。
- **1301 终态核实**：P2 公开会话已按 `natural` 正常关闭且未重开；`A01` 在 `BEDROOM_A01` `rest`、`A02` 在 `GARDEN` `read`、`A03` 移动中前往 `LIVING_ROOM`；`mutual(A02, A03) = false`；两条 1300 告别记忆均经 `private_log` 序号（`A02` `562`、`A03` `560`）同源指向 P2 `A03` 发言序号 `559` 且可检索；双方 `bilateral_chats = 0`，`last_interaction` 方向相反（`A02` `received`、`A03` `sent`）；已消费回答容器清空验证为空（`answers_cleared = true`）；完整继承随机流、三人生理与日程冷却、记忆分支 `cutoff = 574`、`book`、机会账本 `ledger` 与窗口状态（`A01`/`A02`/`A03` 在 `660/840/1080` 均为 `face`）。

### 1.3 第 1304 分钟首个待答边界锚点复核

- **1302–1303**：无模型批次；第 1302 分钟 `A03` 抵达 `LIVING_ROOM` 独处（`alone`），`A02` 仍在 `GARDEN` 阅读（`read`），`A01` 仍在 `BEDROOM_A01` 休息（`rest`），`mutual(A02, A03) = false`。
- **1304 首个模型批次**：仅 `A02`，原因 `["schedule_review"]`，模式 `non_chat_original`（未添加 `effects`，不向模型暗示 `A03` 位置）。
- **逐分钟 vs 原生推进一致**：两者在 1304 产生的请求正文、SHA-256、报价、解码菜单、上下文摘要完全逐字节一致（`native_matches_minute_by_minute = true`；仅因逐分钟强制多执行一次 1303 空提交使 `world_version` 440 vs 439，正式运行采用原生事件驱动调度）。
- **报价与指纹**：线字节 **`3,796`**、输入估计 **`8,616`**、峰价预留 **`19,280` 微元**、请求正文 SHA-256 `a88beff557a7914359480f4b4f7e5b88f5625ce711045216d7259871731ab993`、原生冻结签名 `199430858a50cd8b1072ad6a8719a0fc48f5c5447d851618511d91af49487e4b`（与总设计师本机锚点零差异）。
- **记忆与 `M` 人物字段**：`episodes` 含 `1234 deadline(expired)`、`1300 heard(direct, goodbye)`（已由序号与局部引用证明确属 P2 `A03` 发言）及 `1299 response(accepted)`；`people` 仅含 `A01`（对应第 4 项 `seek A01`），无 `seek A03` 且未人工补入 `A03`。

---

## 二、第 1304 分钟七个合法选项离线分支验证

以下 7 个分支均从完全相同的冻结 1304 起点重新初始化、经原网关解码绑定与引擎提交推进至下一待答边界或第 1860 分钟自然结算。**七格仅为确定性机制验证，不是概率样本，绝不用于预选真实开局。**

|展示号|原动作（解码后）|真实目标|是否移动与目的地|是否重遇（A02/A03）|是否产生直接 `talk A03`|来源 / 无选项原因|下次待答边界与参与人|下次报价（字节 / 输入估 / 预留微元）|
|---:|---|---|---|---|---|---|---|---|
|1|`postpone(alone)`|无|是 → `KITCHEN_DINING`|否|否|至 1860 全程未再共处|自然结算至 1860（无）|—|
|2|`postpone(alone)`|无|是 → `LIVING_ROOM`|是（1305，`LIVING_ROOM`）|**是**|原生 `arrival_review` 增补|`1305` / `["A02"]`|`3,353 B` / `7,730` / `17,508`|
|3|`continue(read)`|无|否（留 `GARDEN`）|否|否|至 1860 全程未再共处|自然结算至 1860（无）|—|
|4|`seek`|`A01`（解码验证）|是 → `LIVING_ROOM`|是（1305，`LIVING_ROOM`）|**是**|原生 `arrival_review` 增补|`1305` / `["A02"]`|`3,265 B` / `7,554` / `17,156`|
|5|`postpone(alone)`|无|是 → `BALCONY`|否|否|至 1860 全程未再共处|自然结算至 1860（无）|—|
|6|`postpone(alone)`|无|否（留 `GARDEN`）|否|否|至 1860 全程未再共处|自然结算至 1860（无）|—|
|7|`postpone(alone)`|无|是 → `STUDY`|否|否|至 1860 全程未再共处|自然结算至 1860（无）|—|

---

## 三、原路由与 TARGET 是否限制社交机会（分路径取证）

实测清晰揭示了**三条独立路径的真实边界**（`REUNION` 全程保持关闭）：

1. **原生社交窗口路径（`social.Batch.prepare` + `Windows.filter`）**：三位居民在当晚最后一个社交窗口 `1080` 的 `window_state` 均已为 `face`，因此第 1301 分钟后所有原生 `new_peer` / `free_start` 均被 `Windows.filter` 以 `spent_face` 过滤，不产生原生 `talk`。
2. **`TARGET` 机会账本增补路径（`tools/eden_talk_opportunity/state.py`）**：因 `ledger.shown` 已记录 `1080/A02/A03 = 1219` 与 `1080/A03/A02 = 1298` 且 `mode = "TARGET"`（`REUNION` 关闭），`TARGET` 对 `A03→A02` 实际返回 **`shown`**（不增补）；对 `A02→A03` 在第 1305 分钟返回 **`original`**（因为 `arrival_review` 已在上下文中放入 `talk A03`）。独立合成夹具另核验了 `continuous` 与 `personal_cap` 阻断分支。**因此，本阶段 `TARGET` 本身确实不再为已展示过的 1080 窗口增补二次 `talk`，但不能将 `shown` 误解为所有 `talk` 途径均被屏蔽。**
3. **原生 `arrival_review` 增补路径（`eden/p34b2a/review.py::arrivals`，`level = 2`）**：当 `A02` 在第 1304 分钟通过 `schedule_review` 主动移动（选 2 去客厅或选 4 寻找 `A01`）并于第 1305 分钟抵达 `LIVING_ROOM` 遇见 `A03` 时，原引擎 `arrivals()` 检测到 `spent_face` + `new_peer` 后合法生成 `arrival_review` 模型决策，向 `A02` 提供 `continue` 与 `talk A03` 两项合法选择。

---

## 四、离线完整轨迹、记忆展示、合成夹具与各路径成本评估

### 4.1 真实 1301 前缀上的 10 条确定性完整离线轨迹（全部通过只读重放一致性校验）

|离线轨迹（均为替身模拟）|终止态|批 / 次|主终点（相遇与类型）|首场新会话（严格 / 普通双向）|`A02` / `A03` 首次看到告别记忆|最大单批预留|最高同时占用|累计流转预留|合成峰价结算|10 次上限适配|
|---|---|---:|---|---|---|---|---:|---:|---:|---:|---|
|`pick3_continue_reading`|`complete`|1 / 1|`false`（0 分钟）|`N/A` / `N/A`|`1304 True` / `N/A`|19,280|19,280|19,280|1,437|完整覆盖|
|`pick2_living_room_continue`|`complete`|2 / 2|`true`（持续 20 分 `[1305,1325)`）|`N/A` / `N/A`|`1304 True` / `N/A`|19,280|19,280|36,788|2,874|完整覆盖|
|`pick4_seek_a01_transient`|`complete`|2 / 2|`true`（瞬时 1 次，0 结算分）|`N/A` / `N/A`|`1304 True` / `N/A`|19,280|19,280|36,436|2,874|完整覆盖|
|`pick2_talk_decline`|`complete`|3 / 4|`true`（持续 20 分）|`N/A` / `N/A`（拒绝）|`1304 True` / `1306 True`|48,936|51,810|85,724|5,748|完整覆盖|
|`pick2_talk_silent_expire`|`complete`|3 / 4|`true`（持续 20 分）|`N/A` / `N/A`（到期）|`1304 True` / `1306 True`|48,936|51,810|85,724|5,748|完整覆盖|
|`pick2_talk_unilateral_bye`|`complete`|4 / 6|`true`（持续 22 分）|`false` / `false`|`1304 True` / `1306 True`|48,936|51,810|128,596|8,622|完整覆盖|
|`pick2_talk_relay_1300_goodbye`|`complete`|5 / 8|`true`（持续 23 分）|`true` / `false`（跨会话公开转述）|`1304 True` / `1306 True`|48,936|53,598|173,572|11,496|完整覆盖|
|`pick2_talk_bilateral_3turn_bye`|`complete`|6 / 10|`true`（持续 24 分）|`true` / `true`|`1304 True` / `1306 True`|48,936|58,008|220,092|14,370|刚好 10 次闭合|
|`pick2_talk_bilateral_4turn_cap10`|`dispatch_cap`|6 / 10|`true`（截断于 1309，4 分）|`null` / `null`（未闭会）|`1304 True` / `1306 True`|48,936|58,008|220,092|14,370|**第 4 轮前截断**|
|`pick2_talk_bilateral_4turn_sensitivity_cap12`|`complete`|7 / 12|`true`（持续 25 分）|`true` / `true`|`1304 True` / `1306 True`|48,936|61,306|267,028|17,244|灵敏度评估（12 次）|

- **记忆展示与跨会话公开转述发现**：
  - `A02` 在第 1304 分钟（首次合法决策）及第 1305 分钟（首次面向 `A03` 决策）均在最终 `episodes` 中展示 1300 `heard(direct, goodbye)`，且 `M.people` 不含 `A03`（1304 仅含 `A01`，1305 无 `people` 字段），证明不能用 `M.people` 缺失推断没有具体记忆。
  - `A03` 若在第 1306 分钟收到 `A02` 交谈邀请，其首次合法决策的 `episodes` 中同样完整展示 1300 `speech(experience, goodbye)`；若全程无后续决策，则独立报告 `N/A`。
  - 在 `pick2_talk_relay_1300_goodbye` 中，第 1307 分钟新公开会话动态应用 4D-R V1 `effects`（去掉 `effects` 逐字节还原原请求），`A02` 菜单合法出现源自 1300 P2 公开 `goodbye` 的 `relay` 选项并完成同源跨会话转述，全部轨迹中 `A01` 零 P2 私人来源泄露（`a01_p2_private_leak = false`）。
- **预算与 10 次出站候选上限覆盖评估（不擅自提额）**：
  - **240,000 微元阶段额度充足**：全部路径最大单批预留 `48,936` 微元、最高同时占用 `61,306` 微元（即使按 12 次满 4 轮估算峰价结算也仅 ~`17,244` 微元；预留流转额 `held_total` 不计作实际消耗）。
  - **10 次出站候选上限的真实边界**：完整覆盖无相遇（1 次）、相遇未交谈（2 次）、提议被拒/到期（4 次）、1 轮单向告别（6 次）、2 轮双向告别（8 次）及 3 轮双向告别（10 次）；但若第 1306 分钟新建会话自然走满原引擎 4 轮发言上限（`1304[1] + 1305[1] + 1306[2] + 1307[2] + 1308[2] + 1309[2] + 1310[2] = 12` 次），第 10 次后将在第 1310 分钟（第 4 轮）前按 `dispatch_cap` 停止并留下未闭会状态（`strict = null`）。
  - **单一有证据调整建议**：本轮代码与送审设计严格维持候选上限 **10 次 / 240,000 微元**，未擅自提额；若总设计师希望单条轨迹能完整观察新建公开会话的全部 4 轮发言而不因第 4 轮截断，建议审批时仅将最大出站次数调整为 **`12` 次**，阶段峰价估算额度仍保持 **`240,000` 微元**不变。

### 4.2 独立合成夹具（明确标注 `synthetic_fixture = true`）

|独立合成夹具|验证目标|结果|
|---|---|---|
|`co_present_no_talk`|验证 `REUNION = false` 下 `TARGET` 账本返回 `shown`、`continuous`、`personal_cap`|通过|
|`invitation_unreceived_or_expired`|验证提议发出后接收者离开/未获回应而自然到期（`expired`）|通过|
|`a01_intervention_and_three_way_batch`|验证 `A01` 自主发起交谈及三人同时决策批次（`['A01','A02','A03']`）按 3 次出站计次与整批预算检查|通过|
|`private_scope_truncation`|验证 `channel = "whisper"` 记忆正文或 `whisper` 选项进入请求时整批在派发前以 `ScopeTruncated` 阻断，不删字段|通过|
|`memory_visibility_probes`|覆盖检索后被长度裁剪（`retrieved=true, trimmed_out=true`）、仅有 `episodes`、仅有 `M.people`、对方不在 `seek`、无后续决策、同内容异源（4D-R 全部 7 项隐私探针）|通过|

---

## 五、预算边界与 25 项故障演练汇总

全部 25 项演练均使用本地替身，零真实模型调用，详细逐例见 [faults.json](../reports/p34b2c4e/faults.json)：

|演练类别与用例|终止状态|出站|有效回执|世界采纳|已提交|峰价结算（微元）|未知风险（微元）|未发释放（微元）|封存 / 重放|
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
|`budget_exact_fit`（额度恰好 19,280）|`complete`|1|1|1|18|1,437|0|0|是 / 一致|
|`budget_short_by_1`（少 1 微元 = 19,279）|`budget`|0|0|0|1|0|0|0|是 / 一致|
|`dispatch_1_left_for_2_actor_batch`（剩 1 次遇双人批）|`dispatch_cap`|2|2|2|3|2,874|0|0|是 / 一致|
|`first_ok_second_fails`（首人成功次人超时，零半提交）|`timeout`|4|3|2（弃用 1）|3|4,311|23,592|0|是 / 一致|
|`first_fails_second_unsent_released`（首人失败次人释放）|`timeout`|3|2|2|3|2,874|25,344|23,592|是 / 一致|
|`fault_timeout` / `fault_http` / `fault_model`|`timeout`/`http`/`model`|1|0|0|1|0|19,280|0|是 / 一致|
|`fault_broken` / `fault_cache` / `fault_bool_usage` / `fault_split`|`unknown_usage`|1|0|0|1|0|19,280|0|是 / 一致|
|`fault_invalid` / `fault_keys` / `fault_bool` / `fault_cut`|`invalid_receipt`|1|0|0|1|264|0|0|是 / 一致|
|`fault_overrun`（用量超估）|`overrun`|1|0|0|1|180,064|0|0|是 / 一致|
|`fault_fallback`（缓存拆分缺失按全未命中）|`complete`|1|1|1|18|264|0|0|是 / 一致|
|`fault_duplicate`（重复回执身份）|`duplicate`|2|1|1|2|264|17,508|0|是 / 一致|
|`cross_day_date_drift`（跨北京日漂移）|`guard`|1|0|0|1|0|19,280|0|是 / 一致|
|`consumed_marker_rejected`（重复消费标记拒绝）|`blocked_consumed`|0|0|0|0|0|0|0|否 / 通过|
|`crash_before_commit` / `crash_after_commit`（只读前缀不补签）|`unsealed`|1|1|1|1 / 2|1,437|0|0|否 / 通过|
|`seal_failure_detected`（篡改 `proof` 拒绝）|`seal_failed`|0|0|0|0|0|0|0|否 / 通过|
|`minute_1860_no_new_decision`（1860 禁新增决策）|`minute_cap`|0|0|0|0|0|0|0|否 / 通过|

---

## 六、自动化测试与历史回归统计（按实际唯一节点分列）

|测试套件|类别|唯一节点|通过|失败（版本锁 / 已封存）|跳过|隔离检出补验说明|
|---|---|---:|---:|---:|---:|---|
|`tools/eden_encounter_followup/tests`|4E 新增专项|13|**13**|0|0|全通过（含双进程 1301 交接、1304 七格、10 条完整轨迹、5 组合成探针、25 项故障）|
|`eden-server/tests`（隐私/记忆/社交/路由/B1/B2/B2A/people 13 个文件）|引擎专项与回归|435|**434**|1|0|`test_people.py::test_wrong_source_or_missing_evidence` 受 `p34b2b.history.sources()` 版本锁限制（`test_mock_and_seal` 在 `umask 077` 下 2/2 通过），已在 `77079c5` 隔离检出补验通过|
|`tools/eden_talk_opportunity/tests` + `eden_encounter_audit/tests` + `eden_target_probe/tests`|机会账本与审计回归|112|**112**|0|0|零修改，全通过|
|`tools/eden_target_branch/tests` + `tools/eden_target_live/tests`|原分支与启用回归|65|**65**|0|0|零修改，全通过（41 + 24）|
|`tools/eden_effects_trial/tests`|4C 既有回归|48|**48**|0|0|零修改，全通过|
|`tools/eden_dialogue_trial/tests`|4D-R 143 项回归|143|**141**|2|0|仅 `test_disabled`、`test_secretless` 因 4D-R 已真实完成封存且 HEAD 前移至 `6082937` 触发既有门禁断言（未修改旧断言）；4D-R 代码与账本已由独立核验器验证通过|
|`tools/eden_action_effects/tests`|4B 既有回归|55|**54**|1|0|`test_boundary.py::test_history_when_available` 受 `p34b2b.history.sources()` 版本锁限制，已在 `77079c5` 隔离检出补验通过|
|`tools/eden_chat_boundary_audit/tests`|4A 既有回归|23|**22**|1|0|`test_cases.py::test_history` 受 `p34b2b.history.sources()` 版本锁限制，已在 `77079c5` 隔离检出补验通过|
|`tools/eden_target_recovery/tests`|3B-R 既有回归|48|**46**|2|0|`test_original_failure`、`test_independent_processes_and_public_output` 受版本锁限制，已在 `77079c5` 隔离检出补验通过|
|**基线 `77079c5` 隔离只读检出补验**|7 项版本锁节点|7|**7**|0|0|`test_mock_and_seal[A/B]` + 上述 5 项 `p34b2b.history.sources()` 版本锁用例在 `77079c5` 全部实测通过|

- **代码质量与脱敏检查**：`ruff check` 与 `ruff format --check` 对 `tools/eden_encounter_followup` 全部通过（0 告警）；`git diff --check` 零问题；全部 6 份 `reports/p34b2c4e/*.json` 敏感字段扫描（私人路径、私有目录名、密钥前缀、环境变量名、认证头）命中 `0` 项；两次独立进程 `--replay` 均输出完全一致的规范摘要 `5544ebef59d64e3de847acad13bcc558974c0be2b0d9c37cb26cdbdfb0ad04ca`。

---

## 七、风险、未验证项、送审标识与可复现离线命令

- **关键送审标识**：
  - 4E 设计审查摘要（`digest(reports/p34b2c4e/design.json)`，不含 `HEAD` 防自引用）：`d27e41ea1b8aff69b0f4ddbd9478208179f10ca37d78ac64c2e679ef9a78aa63`
  - 4E 源码指纹（`design.json.source`）：`36af235411ff8c49470bfe329da9b593b17aadbeac88af7d12f20b5ed10cf01a`
  - 历史证据绑定（`design.json.evidence_binding`）：`7b80f98a4273be2aaaf9911d711ea17f6aa31f687082809575a64fa5394e6cd8`
  - 1301 交接世界点（`point_1301`）：`766f6891f1065412abf82094d7b00d58bfdbc4d9a7a569566f45df5ceefe6a4e`
  - 1304 首个原生待答签名：`199430858a50cd8b1072ad6a8719a0fc48f5c5447d851618511d91af49487e4b`
  - 双进程离线重放规范摘要：`5544ebef59d64e3de847acad13bcc558974c0be2b0d9c37cb26cdbdfb0ad04ca`
- **风险与未验证项**：
  1. 全程禁网未连接 DeepSeek，尚未验证真实运行当日线上服务版本、条款、真实缓存命中率、供应商实扣账单与真实模型选择分布；
  2. 预算采用工程估算（`verified_upper_bound = null`、`hard_bound_verified = false`），不保证供应商实扣硬上界；
  3. 候选 10 次出站上限在新会话走满 4 轮时会在第 4 轮（第 1310 分钟）前触发 `dispatch_cap` 截断；
  4. 单条轨迹仅作事实描述，不可外推概率、动机、心理归因或关系变化；本地封存依赖本机存储可信，无第三方签名。
- **可复现禁网验收命令**（不含任何自动确认串，提交最终 HEAD 后执行 `--preflight`）：

```zsh
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE
export PYTHONPATH=eden-server/src:.
.venv/bin/python -m tools.eden_encounter_followup
.venv/bin/python -m tools.eden_encounter_followup --privacy
.venv/bin/python -m tools.eden_encounter_followup --history
.venv/bin/python -m tools.eden_encounter_followup --branches
.venv/bin/python -m tools.eden_encounter_followup --replay
.venv/bin/python -m tools.eden_encounter_followup --replay
.venv/bin/python -m tools.eden_encounter_followup --verify
.venv/bin/python -m tools.eden_encounter_followup --preflight
.venv/bin/python -m pytest -v tools/eden_encounter_followup/tests
.venv/bin/ruff check tools/eden_encounter_followup
.venv/bin/ruff format --check tools/eden_encounter_followup
git diff --check 60829370c55a7d08afad38f1fe84e733cfc7f8b4 HEAD
```

- **当前停机状态**：真实出站 **`0`**、真实费用 **`0`**、真实预留 **`0`**、密钥读取 **`0`**、`authorized = false`、`eligible = false`、`dispatch = false`，停在 4E 开发版等待总设计师审查，未启动真实实验。
