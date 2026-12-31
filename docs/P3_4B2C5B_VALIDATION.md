# P3.4B-2C-5B 次日首个社交开放窗口与自主接触机会验证｜工程与科学验收报告

- **工程验收状态**：**`PASS`**（所有 13 项证据驱动工程门禁全部通过，无硬编码 `PASS`；`authorized = false`、`dispatch = false`、`real_outbound = 0`、`real_key_reads = 0`、`new_real_cost = 0`、`new_real_reserve = 0`）。
- **科学观察完整性（单列）**：
  - `1981–2099`（开窗前对照）：**完整观察**，双向及三人主终点均为 **`false`**；
  - `2100`（`11:00` 开窗当刻）：**完整观察**，无原生调度事件，双向及三人主终点均为 **`false`**；
  - `2101–2219` 及 `2100–2219`（开窗后主观察区间）：**于第 `2105` 分钟提前截断（`status = "scope_truncated"`，`last_committed_minute = 2104`，`observation_incomplete = true`）**，双向与三人主终点均为 **`null`**。
- **核心发现**：第 `2100` 分钟无原生调度事件；开窗后首次真实引擎评估发生在第 **`2104` 分钟**（延迟 `4` 分钟，三人均 `no_trigger_condition`）；第 **`2105` 分钟**陈浩（`A02`）抵达 `LIVING_ROOM` 与林远（`A01`）互见并进入首个开窗后社交模型批次，原生 `eden.social.Batch.contacts`（`eden-server/src/eden/social.py:1214–1226`）在开窗面对面接触时必然同时生成 `whisper` 选项，触发既有隐私范围门禁 **`request_rejected`（`scope_truncated: whisper_option_out_of_scope`）**，整批在发前被拒并回滚至 `2104`。在未删除 `whisper` 的冻结规则下，**无法形成任何合法可发送的最终模型菜单**；当前**不建议**直接提交下一轮实付方案，需先由总设计师裁定开窗面对面接触中 `whisper` 选项的范围边界。

[总摘要](../reports/p34b2c5b/summary.json) · [1980 续接证明](../reports/p34b2c5b/handoff_1980_proof.json) · [开窗事件表](../reports/p34b2c5b/window_open_events.json) · [双向机会与记忆表](../reports/p34b2c5b/opportunities_and_memory.json) · [轨迹与成本表](../reports/p34b2c5b/trajectories_and_cost.json) · [16 项合成夹具与 4 类反例](../reports/p34b2c5b/fixtures.json) · [5B 冻结协议](P3_4B2C5B_PROTOCOL.md)

---

## 一、1980 起点可信度与历史连续证明

| 核验维度 | 实际结果 | 证据来源说明 |
|---|---|---|
| 最后真实封存历史点（`1860`） | 4E-R 封存 `manifest_digest = 531474de...`、`23` 事件、`proof.head = 77ebbc4c...`、`stop.result = c234e02f...`、`1304 A02 pick=3`；隔离只读检出 `4bc3c078` 运行未修改 4E-R `control.verify()` 通过且逐字段一致 | 本地封存原件（核验前后私有账本与宿主机库存零变化）；历史 B 保持 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false` |
| `1860` 延长时域等价 | `duration_days = 2`（`end = 3300`）对照重放 `equivalent_through_1860 = true`、`unexpected_diff_keys = []`、`point_1860_extended = 8f38a2b5...` | 严格业务等价，无翻转 `finished` |
| `1980` 确定性离线终态交叉核对 | 内存重放至 `1980` 得到 `point_1980 = d1a507e44d934c9aca7578b8355533b52c89bdd6ba325ee0c91d7513f3b6d0ab`，与提交 `b88c81d1` 的 5A 证据（2 段同室共 `51` 分钟、`0` 模型批、`0` 本地决策、双向无主动机会、双方告别事件在库）完全一致 | **确定性离线终态**（绝非新的实付封存；未从公开 JSON 重建居民） |
| 连续推进 vs `1980` 分段推进 | 探针推进至 `2010`（`1980` 后首个待处理事件），业务状态、业务事件、决策、`Book`、`Ledger` 及 `private_history` 全部业务字段 100% 相等；`private_history.source_sequence` 精确相差 `+1`（严格来自 `1980` 停步时单条 `TIME_ADVANCED` 控制事件）；`due_events_at_1980 = []` | [handoff_1980_proof.json](../reports/p34b2c5b/handoff_1980_proof.json) |
| 逐分钟 vs 跳步 & 去钩子等价 | 逐分钟推进（含 `2099`/`2100`/`2101` 读检查点）与原生事件跳步在状态、截断时刻 `2105`、原因 `whisper_option_out_of_scope` 与世界点上 100% 一致；关闭全部观测钩子后于 `2104` 世界点一致（`22479019...`）且推进至 `2105` 命中完全相同的 `ScopeTruncated`；双进程独立复现完全一致 | `minute_by_minute_equals_event_jump = true`、`hook_off_point_match = true`、`hook_off_same_stop = true`、`two_process_replay_match = true` |

---

## 二、11:00（第 2100 分钟）到底发生了什么

| 分钟 | 阶段 | 原生调度事件 | 居民位置与状态 | 社交窗与阻断层实测结果 |
|---:|---|---|---|---|
| `1981–2099` | 开窗前对照 | 正常推进至 `2087` | `A02/A03` 延续 5A `STUDY` 同室至 `2010`（`carry_in=true`，新增 `30` 分钟）；`A01/A03` 在 `STUDY` 延续至 `2018`（`38` 分钟）并在 `BALCONY` 新遇 `2032–2071`（`39` 分钟） | 所有评估 `open_social_slots = []`，`observed_layer = no_trigger_condition`；双向与三人主终点均为 **`false`** |
| `2099` | 开窗前 1 分钟 | 无 | `A01` `LIVING_ROOM`(`alone`→`2106`)、`A02` `BEDROOM_A02`(`alone`→`2104`)、`A03` `BEDROOM_A03`(`alone`→`2137`) | `open_social_slots_if_evaluated = []`；无互见 |
| **`2100`** | **11:00 开窗当刻** | **无**（`next_pending_event_minute = 2104`） | 同 `2099`（三人分处三室） | 仅时间条件变真（`open_social_slots_if_evaluated = [2100]`）**不会**唤醒引擎调度；主终点 **`false`** |
| **`2104`** | **开窗后首次真实引擎评估（`+4 min`）** | `A02 ACTIVITY_ENDED`（`BEDROOM_A02` → `move LIVING_ROOM`） | `A01` `LIVING_ROOM`、`A02` 移动向 `LIVING_ROOM`、`A03` `BEDROOM_A03` | 三人均进入 `Batch.prepare`，`open_social_slots = [2100]`、`window_before = open`，但均无 `free_start`/`new_peers`/`joinable`，三人均录得 **`no_trigger_condition`**，`window_after = open` |
| **`2105`** | **开窗后第二次评估 / 首个拟入模批（`+5 min`）** | `A02 RESIDENT_MOVE_COMPLETED`（抵达 `LIVING_ROOM`） | `A01` 与 `A02` 在 `LIVING_ROOM` 互见（`new_peers` 非空）；`A03` 在 `BEDROOM_A03`(`alone`，`no_trigger_condition`) | `A01` 与 `A02` 均通过 `slots=[2100]` 与 `Windows.filter(reason="offer")`，路由至 `social`；但 `contacts()` 为两人均生成了 **`whisper`** 选项，发前被隐私范围门禁 **`request_rejected`（`scope_truncated: whisper_option_out_of_scope`）** 整批拒发并回滚至 `2104` |

### 第 2105 分钟被拒发前的原始候选证据（严格未执行、非合法最终菜单）

以下仅作阻断层取证，**`executed = false`、`legal_final_menu = false`**，绝不冒充已完成决策或合法最终机会（见 [window_open_events.json](../reports/p34b2c5b/window_open_events.json)）：

| 角色 | 所在房间 | 触发原因 | 原始菜单项数 / 线字节 / 保守预留 | 被拒前原始主动选项（未获发送资格） | 拒发原因 |
|---|---|---|---:|---|---|
| `A01` 林远 | `LIVING_ROOM` | `new_peer`（见 `A02`） | `19` 项 / `4,718B` / `22,968` 微元 | 对 `A02`：`talk`×1、`invite`×3（walk/eat/read）、**`whisper`×1**；对 `A03`：`knock`×1（`BEDROOM_A03`） | `whisper_option_out_of_scope` |
| `A02` 陈浩 | `LIVING_ROOM` | `new_peer`（见 `A01`） | `20` 项 / `5,500B` / `26,096` 微元 | 对 `A01`：`talk`×1、`invite`×3（walk/eat/read）、**`whisper`×1**；对 `A03`：**`seek`×1（`STUDY`）**、**`knock`×1（`BEDROOM_A03`）** | `whisper_option_out_of_scope` |

---

## 三、机会、记忆、轨迹与成本结论

1. **谁最先获得合法主动机会？双向分别如何？**
   - 在冻结规则（严禁删除 `whisper`）下，开窗后**无任何合法可发送的最终模型菜单被构造**，因此 `post_window_2100_2219` 与 `post_window_2101_2219` 的 `A02->A03`、`A03->A02`、`any_pair` 与 `any_three` 主终点均为 **`null`**（于 `2105` 截断）；`pre_window_1981_2099` 与 `window_open_2100` 均为 **`false`**。
   - 确定性结论：`1981–2104` 全部确定，且 `2105` 在未作任何离线选择前即确定性触发 `scope_truncated`（首批理论轨迹 `1`、已覆盖 `1`、遗漏 `0`，不依赖任何离线选择）。
2. **双方 1300 告别记忆审计（[opportunities_and_memory.json](../reports/p34b2c5b/opportunities_and_memory.json)）**：
   - **存储态**：`A02`（序号 `562`，`heard/listener/direct`）与 `A03`（序号 `560`，`speech/speaker/experience`，同源发话 `559`）在 `1980`、`2100` 与 `2104` 终态均完好在库，均位列 `recent(limit=8)` 第 `1` 位。
   - **合法最终请求**：因 `2105` 整批被拒发，已执行的自然模型批次为 `0`，双方 `first_model_batch` / `first_post_1100_model_batch` / `first_target_opportunity` 均记为 `N/A`。
   - **被拒前原包检索观测（仅作未执行诊断）**：在 `2105` 被拒发前的 `A02` 原始请求构造中，`A02` 的 1300 告别记忆确已自然检索并进入 `episodes`（`raw_episode_present = true`、`in_recent = true`、`retrieved = true`、`truncated = false`、`trimmed_out = false`、`in_final_episodes = true`、`people_field_present = false`、`request_age_min_at_t = 805`）；`A03` 当刻在 `BEDROOM_A03` 未入模，仅存存储证据。
3. **未来实付两口径成本与是否提交实付方案**：
   - 历史对账（不新增消耗）：4E-R 后累计峰价估算 `289,567` 微元，项目估算剩余 `710,433` 微元（与北京当日分开，模拟跨日不重置现实预算；`supplier_debit = null`、`verified_upper_bound = null`、`hard_bound_verified = false`）。
   - 5B 未来成本两口径（仅看菜单 / 取得模型选择并提交）：因现行范围规则在 `2105` 阻断发送，两口径均为 **`undetermined`**（被拒的 `2105` 两角色原包参考预留为 `22,968 + 26,096 = 49,064` 微元，非可执行合法成本）。
   - **是否值得提交下一轮实付方案**：**否（当前受阻）**。最早有证据的阻断层是 **`request_rejected`（`scope_truncated: whisper_option_out_of_scope`）**——只要任意两居民在开窗后面对面接触，原生 `contacts()` 必生成 `whisper`。需总设计师先裁定该隐私范围边界，再评估后续实付可行性。

---

## 四、修复 5A 暴露的三类问题（勘误与最小差异记录）

### 1. 5A 历史报告源码行号勘误对照表（保留 5A 原件不改，以基线 `b88c81d1` 为准）

| 文件与符号 | 5A 文档原引用 | 基线 `b88c81d1` 准确位置 |
|---|---|---|
| `eden-server/src/eden/social.py` (`Batch.prepare` `slots` 判定) | `725-732` | **`771`, `778-779`**（`def prepare` 位于 `658`，`def contacts` 位于 `1214`） |
| `eden-server/src/eden/life.py` (`start` `interruptible` / `morning` / `boundary`) | `109`, `121-145`, `216` | **`129`**, **`142-167`**, **`208`/`218`** |
| `eden-server/src/eden/engine.py` (`Engine.execute` `status == "finished"`) | `242` | **`236`** |
| `eden-server/src/eden/p34a_route.py` (`config` `duration_days = 1`) | `42-55` | **`46-59`**（`duration_days = 1` 位于 `52`） |
| `eden-server/src/eden/p34b2a/review.py` (`schedule` / `SLOTS` / `fits` / `latest`) | `23-32`, `163`, `172` | **`24-34`**, **`168`**, **`174`** |
| `configs/simulation.yaml` (`start_day`..`duration_days`) | `24-27` | **`30-33`**（`windows` 位于 `6` 正确） |

### 2. 消除固定诊断与无条件 `PASS`
- 5B 全部关键结论均由实际运行证据动态派生：`audit.derive_post_1100_bottleneck`、`audit.derive_engineering_status`、`audit.compute_future_cost_quantities`，并经 [fixtures.json](../reports/p34b2c5b/fixtures.json) 中 **4 类反例**（开窗后仍无机会、已有机会、提前截断、证据失配）全部实测通过，绝不自动带上「11 点前窗口关闭」或无条件 `PASS`。

### 3. HTTPX 代理环境隔离与 5A 最小测试修复差异
- 仅在 `tools/eden_crossday_verify/tests/test_crossday_5a.py` 的 `test_network_and_key_sentinels_fail_closed` 中作最小测试修复：通过 `monkeypatch` 注入虚拟 `ALL_PROXY`/`HTTPS_PROXY=socks5://127.0.0.1:1080`，并将 `httpx.Client()` 改为 `httpx.Client(trust_env=False)` 且保留 `pytest.raises(RuntimeError, match="offline")` 网络拦截断言（未改 5A 任何生产代码或封存报告，未新增 `socksio` 依赖）。5B 同步纳入相同隔离测试并全部通过。

---

## 五、测试、回归与质量检查汇总

| 检查项 | 实际结果 |
|---|---|
| 5B 专项测试（`tools/eden_crossday_window/tests`，含 16 项合成夹具、4 类反例、SOCKS 代理、1980 续接、去钩子与逐分钟一致、双进程复现） | **8/8 PASSED**（0 失败、0 跳过） |
| 5A 九项测试（`tools/eden_crossday_verify/tests`，于提交 5B 前在 `b88c81d1` 上连同最小 HTTPX 修复运行） | **9/9 PASSED**（0 失败、0 跳过；提交 5B 后 5A 既有 `allowed_5a_path` 门禁未放宽） |
| 受影响引擎与历史工具回归（9 个 `eden-server/tests` 文件 + `tools/eden_talk_opportunity/tests` + `tools/eden_effects_trial/tests` + `tools/eden_encounter_followup/tests/test_menu_and_privacy.py`） | **353/353 PASSED**（0 失败、0 跳过） |
| 4D-R 7 项隐私探针 + 5B 轨迹隐私审计 | **全通过**（`private_relay_to_public = false`、`a01_p2_private_leak = false`、`invisible_location_leaked = false`、`unauthorized_relay = false`） |
| 未运行范围说明 | 未运行依赖旧 `HEAD` 发版门禁的 4D-R / 4E-R 旧发版测试（保留旧门禁不放宽）；最终 `HEAD` 已独立执行隔离检出 4E-R 只读核验（`--verify-start`）与 5B 双进程复现（`--replay`） |
| Ruff lint / format / `git diff --check` / 全报告脱敏扫描 | **0 问题、0 敏感命中** |
