# P3.4B-2C-5A 跨日记忆保持与自然社交机会验证｜工程与科学验收报告

- **工程验收状态**：**`PASS`**（所有封存核验、跨日等价证明、逐分钟/跳步对照、只读钩子不变性、双进程复现、14 项合成夹具、7 项隐私探针及历史回归全部通过；`real_outbound = 0`、`key_reads = 0`、`new_real_cost = 0`、`new_real_reserve = 0`、`authorized = false`、`dispatch = false`）。
- **科学观察结论**：从已核验的 `4E-R` 第 1860 分钟终态无损推进至次日早晨冻结窗口 `(1860, 1980]`（Day 2 `07:00–09:00`）后，**陈浩（`A02`）与周言（`A03`）在空间上自然发生 2 段持续重遇（共 51 分钟：`1885–1886` 厨餐厅 1 分钟、`1930–1980` 书房 50 分钟），且两人第 1300 分钟告别记忆在 1860 与 1980 均完好保存在 `recent(limit=8)` 首位**；但**全窗触发 `0` 个模型决策批次、`0` 个本地决策，双向主终点均为 `false`（完整观测未出现主动接触机会），非截断所致**。限制精确位于**社交开放时段门禁**（`configs/simulation.yaml:6` `social.windows = [660, 840, 1080]`，在 `eden-server/src/eden/social.py:725-732` 于每日 `11:00` 前直接返回空 `slots`）。

[机器可读总摘要](../reports/p34b2c5a/summary.json) · [跨日边界证明](../reports/p34b2c5a/boundary_proof.json) · [轨迹与敏感性表](../reports/p34b2c5a/branches.json) · [14 项合成夹具](../reports/p34b2c5a/fixtures.json) · [5A 离线协议](P3_4B2C5A_PROTOCOL.md) · [4E-R 真实报告](P3_4B2C4E_R_LIVE_REPORT.md)

---

## 一、可信起点与 4E-R 封存复核

| 核验项 | 实际结果 |
|---|---|
| Git 祖先链 | `630a1bc`（4E）→ `e6f46f65`（4E-R 启用）→ `4bc3c078`（4E-R 报告）→ 当前 5A 提交，零修改旧实验/引擎/配置 |
| 4E-R 封存原件核验 | `manifest_digest = 531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01`、`event_count = 23`、`proof.head = 77ebbc4cc2e8fc961baaf5ad9d7c7cb182f415ab00618809c599418b339e34cc`、`stop.result = c234e02f264ff49e1ddcadca77841b6c07b82546003d5c759c4582e163351e6e` |
| 4E-R 关键锚点复核 | `status = complete`、`sealed = true`、`no_resume = true`、`commits = 18`、`valid = 1`、`1304 A02 pick=3 (continue)`、`last_committed_minute = 1860`、`peak_estimate = 1944` 微元；与 `reports/p34b2c4e-r/live_summary.json` 交叉核对一致 |
| 隔离只读检出核验 | 在临时只读检出 `4bc3c078` 上执行未修改的 4E-R `control.verify()`，通过且与内存重放结果逐字段一致；不放宽旧版本检查 |
| 前后不可变性 | `inventory_4er_unchanged = true`、`host_inventory_unchanged = true`；历史 B 仍保留 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false` |
| 第 1860 分钟终态交叉检查 | `A01` 在 `BEDROOM_A01`（`alone`，`plan_version=2`，至 `1902`）、`A02` 在 `BEDROOM_A02`（`alone`，`plan_version=2`，至 `1883`）、`A03` 在 `KITCHEN_DINING`（`eat`，`plan_version=2`，至 `1886`） |

---

## 二、首要验收项：跨日边界与无损等价证明

### 1. 引擎源码机制追踪
- **起点与终点**：`configs/simulation.yaml:24-27` 设定 `start_day=1, start_hour=7, start_minute=0`（`start = 420`），`eden-server/src/eden/p34a_route.py:42-55` 将 4E-R 配置覆写为 `duration_days = 1`，故 `end = 420 + 1440 = 1860`（`eden-server/src/eden/config.py:86-93`）。
- **1860 终止行为**：`eden-server/src/eden/world.py:678-686` 在 `s.current_time == self.cfg.end` 时跳过 `life.boundary()`，仅运行 `social.Batch(self)` 清理，随后置 `s.simulation_status = "finished"` 并发出控制事件 `WORLD_FINISHED`；此后 `eden-server/src/eden/engine.py:242` 拒绝继续执行（实测对 1860 终态调用 `advance(1861)` 与 `start` 均报错且 `status` 维持 `finished`）。
- **唤醒与次日日程**：三位居民早在 1860 之前就已完成睡眠结束并由 `eden-server/src/eden/life.py:121-145`（`morning()`）生成次日 `version = 2` 日程（`A03` 于 `1829`、`A02` 于 `1846`、`A01` 于 `1858`）。
- **1860 待处理事件队列**：`pending_events` 仅含 3 条未来活动结束事件——`1883`（`A02 ACTIVITY_ENDED`）、`1886`（`A03 ACTIVITY_ENDED`）、`1902`（`A01 ACTIVITY_ENDED`）；**1860 当刻无到期事件（`due_events_at_1860 = []`）**，因此原 `end = 1860` **未跳过任何 `life.boundary()`，亦未裁剪任何活动、事件或记忆**。
- **世界日与配额日分界**：引擎内部 `(c.minute - start) // 1440` 于 `1860` 进入世界第 1 日索引（Day 2 `07:00`），而真实预算配额日绑定北京时间挂钟 `today()`；模拟跨日绝不重置现实预算。

### 2. 延长时域（`duration_days = 2`，`end = 3300`）对照重放等价证明
独立 5A 适配器（[boundary.py](../tools/eden_crossday_verify/boundary.py)）**不翻转 `finished`、不手填日程、不重播种子**，仅将 `duration_days` 由 `1` 延至 `2` 并用完全相同的历史输入（420→1218 前缀、3B-R 封存、4D-R V1 封存、4E-R `1304 A02 pick=3` 封存）重放至 `1860`：

| 对照维度（至 1860） | 原 4E-R（`duration_days=1`） | 5A 对照（`duration_days=2`） | 结论 |
|---|---|---|---|
| `WorldState` 差异字段 | 仅 4 项允许字段：`config_digest`、`simulation_status`（`finished` vs `running`）、`world_version`（`498` vs `497`）、`event_sequence`（`498` vs `497`） | 意外差异字段 `unexpected_diff_keys = []` | **精确相差 1 条 `WORLD_FINISHED` 控制事件** |
| 业务事件（420→1860） | `320` 条 | `320` 条（`events_equal_to_1860 = true`） | **逐条一致** |
| 私有审计/记忆库（`private_history`） | `638` 条 | `638` 条（`private_history_equal_to_1860 = true`） | **逐条一致** |
| 决策语义（含 1300 V1 与 1304 `quote`/`context`） | 全部语义一致 | `decisions_semantic_equal_to_1860 = true` | **仅 `execution` 含 `config_digest` 变化** |
| 社交窗口 / `Book` / `TARGET Ledger` / `pending_events` | 完全一致 | 4 项均为 `true` | **100% 无损等价** |

### 3. 跨界一致性与复现性核验（[boundary_proof.json](../reports/p34b2c5a/boundary_proof.json)）
- **逐分钟推进 vs 事件跳步**：`1861..1980` 逐分钟推进与事件跳步在业务状态摘要（`minute_by_minute_business_equal = true`）、全部 34 条窗口业务事件（`minute_by_minute_events_equal = true`）、相遇、机会及记忆审计上完全一致。
- **只读钩子不变性**：钩子开启与关闭的 1980 终态世界点完全一致（`d1a507e44d934c9aca7578b8355533b52c89bdd6ba325ee0c91d7513f3b6d0ab`）。
- **双进程独立复现**：两个独立离线 Python 进程从相同封存证据重放，产出完全一致摘要 `5ec2a0a7d03e18b19ea070fec7489bf59907ccc7d48efc168d5ce64c9ab23fcf`（`exact_match = true`）。

---

## 三、冻结早晨窗口 `(1860, 1980]` 观测结果与五层限制定位

### 1. 轨迹与敏感性（[branches.json](../reports/p34b2c5a/branches.json)）
- **确定性前缀**：从 1860 推进至 1980 全程产生 **`0` 个待答模型批次**（`first_model_batch = null`）、**`0` 个本地决策**，全部 34 条业务事件均为已核验 1860 终态的确定性自然演化，无需任何离线选择介入。
- **基准与首批敏感性**：冻结策略 `first_legal_display_pick`（注明原菜单首项位置偏差）未触发任何模型槽位（`0 / 12`）；首批理论轨迹数 `1`、已覆盖 `1`、遗漏 `0`（`no_model_batch_in_frozen_window_baseline_only`）。

### 2. 空间重遇与背景接触（`A02/A03` 及 `A01`）
| 居民对 | 重遇 / 共处区间 | 房间 | 结算分钟数 | 备注 |
|---|---|---|---:|---|
| **`A02` / `A03`（主观察对）** | `[1885, 1886)` | `KITCHEN_DINING` | `1` | `A02` 抵达进餐时 `A03` 正在进餐（`1856–1886`） |
| **`A02` / `A03`（主观察对）** | `[1930, 1980)` | `STUDY` | `50` | `A02`（`1916–2010`）与 `A03`（`1930–2031`）同时工作；`instant_count = 0`，合计 `51` 分钟 |
| `A01` / `A02`（背景） | `[1904, 1915)`、`[1935, 1980)` | `KITCHEN_DINING`、`STUDY` | `56` | 背景正常参与 |
| `A01` / `A03`（背景） | `[1935, 1980)` | `STUDY` | `45` | 1935 起三人同在书房工作 |

### 3. 主终点、双向机会漏斗与精确瓶颈定位
| 方向 | 主终点（三值） | 总决策批 | 模型批 | 本地批 | 含主动接触批（直接邀请 / 远程寻找） | 首次分钟 | 实证未出现原因 |
|---|---|---:|---:|---:|---:|---|---|
| `A02 -> A03` | **`false`** | `0` | `0` | `0` | `0`（`0` / `0`） | `null` | `social_window_closed_before_1100`、`no_life_boundary_reason`、`peer_uninterruptible:eat`（1885） |
| `A03 -> A02` | **`false`** | `0` | `0` | `0` | `0`（`0` / `0`） | `null` | `social_window_closed_before_1100`、`no_life_boundary_reason`、`activity_uninterruptible:eat`（1885） |
| `any_direction` | **`false`** | `0` | `0` | `0` | `0` | `null` | 完整观测至 1980，无截断；新会话 `strict_bilateral = N/A`、`ordinary_bilateral = N/A` |

**五层限制精确归因（非日程缺失、非空间错开、非路由丢弃、非请求裁剪）**：
1. **核心阻塞层：候选生成前的社交开放时段门禁**——`configs/simulation.yaml:6` 设定 `social.windows = [660, 840, 1080]`（对应每日 `11:00`、`14:00`、`18:00`）。`eden-server/src/eden/social.py:725-732` 计算 `slots = [t // 1440 * 1440 + w for w in self.cfg.windows if w <= t % 1440]`，在次日 `07:00–09:00`（`1860 < t < 1980`）区间内 `t % 1440 ∈ [421, 539] < 660`，故 `slots` 恒为空列表 `[]`，`Batch.prepare()` 在调用 `contacts()`、`invite`、`Windows.filter()` 与 `TARGET` 补全之前即直接返回。
2. **次级机制验证**：
   - `1885`（`KITCHEN_DINING`）：`A03` 处于不可中断活动 `eat`（`eden-server/src/eden/life.py:109, 216`），`A02` 抵达时具备新见同伴 `new = {"A03"}`，但被 `slots == []` 直接拦截。
   - `1930`（`STUDY`）：`A02`（`work` 可中断）与 `A03`（刚抵达准备 `work`）双方均进入 `Batch.prepare()` 且互为 `new` 同伴，但同样被 `slots == []` 直接拦截。
   - `review.SLOTS`（`eden-server/src/eden/p34b2a/review.py:23-32`）仅定义第 1 日 `{1155, 1162, 1169, 1290, 1297, 1304}`；且窗口内 `DESK` 容量为 `4`（无资源冲突）、三人精力/饥饿均未越阈、计划项 `latest` 均在 `2913–2934`（无过期），因此无其他 `life` 边界原因。

### 4. 第 1300 分钟告别记忆保持审计
| 居民 | 绑定记录 | 1860 存储状态 | 窗口内首个自然模型决策 | 首个主动机会 | 1980 存储状态 |
|---|---|---|---|---|---|
| **`A02` 陈浩** | 序号 `562`（`heard`/`listener`/`direct`，源发话 `559`） | `raw_episode_present = true`、`provenance_verified = true`、`in_recent_8 = true`（第 `1/5` 位） | `N/A`（`no_natural_model_decision_in_window`） | `N/A`（`no_active_opportunity_in_window`） | `raw_episode_present = true`、`in_recent_8 = true`（第 `1/5` 位）；`Book` 互见升至 `12` 次 / `301` 分钟，`last_interaction.age_min = 681` |
| **`A03` 周言** | 序号 `560`（`speech`/`speaker`/`experience`，源发话 `559`） | `raw_episode_present = true`、`provenance_verified = true`、`in_recent_8 = true`（第 `1/7` 位） | `N/A`（`no_natural_model_decision_in_window`） | `N/A`（`no_active_opportunity_in_window`） | `raw_episode_present = true`、`in_recent_8 = true`（第 `1/7` 位）；`Book` 互见升至 `12` 次 / `301` 分钟，`last_interaction.age_min = 681` |

*说明：窗口内未产生自然模型请求，故仅如实报告存储态与 `Book` 状态，未伪造检索测试。*

---

## 四、合成夹具、隐私与回归测试汇总

| 验证类别 | 命令 / 范围 | 实际结果 |
|---|---|---|
| 5A 完整测试套件 | `.venv/bin/python -m pytest -v tools/eden_crossday_verify/tests` | **9/9 PASSED**（0 失败、0 跳过；含禁网/密钥哨兵、动作分类、14 夹具、脱敏、损坏账本 `BLOCKED`、4E-R 封存与 1860 等价、`(1860, 1980]` 观测与一致性、双进程复现） |
| 14 项合成夹具（[fixtures.json](../reports/p34b2c5a/fixtures.json)） | 覆盖无机会、仅 `seek A01`、同室无菜单、异室可寻找、主动邀请、被动应答排除、仅本地选择、记忆在库未入请求、记忆入请求无目标、截断前后、多人批余量不足、隐私越界、临时副本账本损坏 `BLOCKED`、终态不可续接 | **14/14 PASSED**（`outbound = 0`、`key_reads = 0`） |
| 隐私与转述检查 | 4D-R 7 项隐私探针 + 轨迹隐私审计 | **全通过**（`private_relay_to_public = false`、`a01_p2_private_leak = false`、`invisible_location_leaked = false`、`unauthorized_relay = false`） |
| 受影响引擎与机会回归 | `eden-server/tests`（9 个引擎/社交/隐私/路由/预算测试文件）+ `tools/eden_talk_opportunity/tests` | **303/303 PASSED** |
| 4C 与 4E-R 菜单隐私回归 | `tools/eden_effects_trial/tests` + `tools/eden_encounter_followup/tests/test_menu_and_privacy.py` | **50/50 PASSED**（4C 48 + 4E-R 菜单/隐私 2） |
| 未运行范围说明 | 未运行 `tools/eden_encounter_followup` 及 `tools/eden_dialogue_trial` 依赖旧提交 `HEAD` 门禁的历史发版测试（保留旧版本严格门禁未放宽）；最终 `HEAD` 已通过隔离检出复核未修改的 4E-R `--verify` 与 5A 复现 | 边界明确 |
| 静态检查与脱敏扫描 | `ruff check`、`ruff format --check`、`git diff --check`、全部报告 JSON/MD 敏感模式扫描 | **0 问题、0 敏感命中** |

---

## 五、预算核算与下一步唯一建议检查项

- **历史预算账面（仅核对，未新增消耗）**：4E-R 后项目累计峰价估算 `289,567` 微元，项目估算剩余 `710,433` 微元；项目余额与北京当日余额独立，模拟跨日不重置现实预算；`supplier_debit = null`、`verified_upper_bound = null`、`hard_bound_verified = false`。
- **5A `(1860, 1980]` 估算**：`0` 槽位、`0` 批、峰值预留 `0` 微元、累计保守估算 `0` 微元；未编造 Token、缓存命中或结算费用。
- **覆盖首个自然机会的未来最小请求与估算范围**：**无法确定（`undetermined`）**，因冻结的 `(1860, 1980]` 窗口内未观测到任何自然模型决策或主动接触机会。
- **下一步最值得检查的一个限制（待总设计师审查决定，本轮不执行）**：保持所有居民规则与配置不变的前提下，检查次日 **11:00（第 `2100` 分钟，`social.windows` 首个开放窗 `w = 660`）** 起的时段内，两人是否自然产生首个可审计模型决策与主动接触机会；本轮未擅自扩大窗口、未改居民策略、未启动下一阶段。
