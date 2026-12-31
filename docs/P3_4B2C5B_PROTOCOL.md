# P3.4B-2C-5B 次日首个社交开放窗口与自主接触机会验证｜冻结离线预注册协议

本文件在**执行任何 1980 之后推进观察之前**预先冻结 `P3.4B-2C-5B` 的研究问题、配置、动作分类、离线策略、上限、停机条件与证据标准。本轮**止于离线可行性审查**，不新增实付入口、不读取真实密钥、不加载含凭证环境文件、不连接任何模型或余额接口、不生成可执行实付命令、不新增真实预留/授权/消费标记（`authorized = false`、`dispatch = false`、`real_outbound = 0`、`real_key_reads = 0`、`new_real_cost = 0`、`new_real_reserve = 0`）。所有离线选择必须标注策略来源，绝不得表述为居民的真实选择。

---

## 一、基线绑定与证据层级

| 标识项 | 固定值 | 证据层级说明 |
|---|---|---|
| 5A 基线提交 | `b88c81d18a95ec9b185aedcb20a52a72b5a71440` | 5A 离线验证交付点（`1860→1980` 确定性终态） |
| 4E-R 报告提交 | `4bc3c0789ffa277f5b4e485881cfdaa2228d7a2d` | 4E-R 真实实验脱敏报告点 |
| 4E-R 真实运行启用提交 | `e6f46f65dba0f952c45b3ef3fe7f845d9dc70d1b` | 4E-R 真实运行版 |
| 4E-R 封存执行清单摘要 | `531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01` | 最后真实历史点为 **第 1860 分钟**（封存 23 事件，`proof.head = 77ebbc4c...`） |
| 5A 第 1860 分钟延长时域点 | `8f38a2b576e293876e196fffdaa5817d1eea4db965f983c256cb382ace99e374` | `duration_days = 2`（`end = 3300`）与 4E-R 1860 业务等价 |
| 5A 第 1980 分钟离线终态点 | `d1a507e44d934c9aca7578b8355533b52c89bdd6ba325ee0c91d7513f3b6d0ab` | **确定性离线终态**（绝非新的实付封存；5A 公开 JSON 仅作交叉核对，不用于拼装居民） |

- **继承历史限制**：历史 B 维持 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false`。
- **连续与分段等价证明**：须先验证从 `1860` 连续推进与在 `1980` 分段推进的完全等价性，核查 `1980` 无未处理到期事件，并从同一份经核验的 `1980` 内存快照启动所有 5B 轨迹；若续接证据失配，必须返回 `BLOCKED` 并继续完成独立合成测试与诊断。

---

## 二、冻结研究问题与不变规则

### 1. 主次研究问题
- **主问题**：次日 `11:00`（第 `2100` 分钟）社交开放窗开启后，陈浩（`A02`）与周言（`A03`）之间，谁最先在最终可发送、范围合法、可绑定执行的模型菜单中获得主动接触对方的合法选项？若同一批次双方均可主动接触对方，结论为**同时（`simultaneous`）**。另单独报告三人（`A01`、`A02`、`A03`）中最先获得任意主动社交机会的人、目标及分钟；`A01` 林远全程正常参与。
- **次问题**：
  1. `A02`（`heard/listener/direct`，序号 `562`）与 `A03`（`speech/speaker/experience`，序号 `560`，共同源发话序号 `559`）昨晚第 `1300` 分钟告别记忆是否仍在库，并是否进入各自自然构造的最终决策请求？
  2. 未来若要取得首次目标机会上的模型选择，最少需覆盖哪些完整批次、多少模型请求与保守估算预留？

### 2. 冻结不变条件
- 保持 `A01`、`A02`、`A03`、原住宅（`configs/world.yaml`）、`configs/simulation.yaml`、`seed = 1`、`TARGET`、`fixed`、`M`、`REUNION` 关闭及全部既有生活、认知、记忆、菜单、路由、会话与隐私规则不变。
- 严禁：调整时间窗/日程/冷却/位置/候选顺序/检索权重/随机状态、增加好感度或提示相遇、安排提前移动或强制聊天、把第 1 日固定 `eden.p34b2a.review.SLOTS` 平移到第 2 日、插入额外唤醒或主动调用 `prepare`、因结果循环改策略或扩大窗口。

---

## 三、冻结观测窗口、分段与共处核算

| 参数 | 固定值 | 规则说明 |
|---|---|---|
| 起点（已结算） | `1980`（次日 `09:00`） | 经核验的 5A 确定性离线终态快照 |
| 终点（仅结算） | `2220`（次日 `13:00`） | 新增模型决策严格满足 `1980 < t < 2220`；若 `2220` 必须先答边界请求则批前停机并标记截断（`minute_cap`） |
| 子区间 1（开窗前对照） | `1981–2099`（`09:01–10:59`） | 出现任何机会均单独报告，**不得**计入开窗后主指标 |
| 子区间 2（开窗当刻） | `2100`（`11:00`） | 单独核验是否有原生调度事件与真实评估 |
| 子区间 3（开窗后观察） | `2101–2219`（`11:01–12:59`） | 与 `2100` 合并为开窗后主观察区间 `2100–2219` |

- **跨界共处核算**：`1980` 时已在持续的 5A 书房同室区间标为 `carry_in = true`，**不得**把 `09:00` 记作一次新相遇，且只累计 `1980` 之后的新增共处分钟；统一按半开区间 `[start, end)` 核算，区分持续（`sustained`）与瞬时（`instant`）重遇；到 `2220` 仍未结束的区间标为 `right_censored = true`。

---

## 四、基于基线 `b88c81d1` 源码的动作分类、证据标准与阻断层定义

所有符号与行号以基线 `b88c81d18a95ec9b185aedcb20a52a72b5a71440` 为准：
- 社交窗与候选门禁：`configs/simulation.yaml:6`（`windows: [660, 840, 1080]`）、`eden.social.Batch.prepare`（`eden-server/src/eden/social.py:658`，`slots` 判定位于 **第 `771`、`778–779` 行**）、`eden.social.Batch.contacts`（`social.py:1214`）；
- 窗口过滤与提交：`eden.p34a2_route.Windows.filter`（`p34a2_route.py:43`）、`Windows.commit`（`p34a2_route.py:89`）、`Windows.resolve`（`p34a2_route.py:102`）；
- `TARGET` 补全与路由：`tools/eden_talk_opportunity/engine.py`（`removed`、`check`、`candidates`、`construct`、`Experiment.commit`）；
- 活动可中断与日程边界：`eden.life.start`（`life.py:129`）、`eden.life.morning`（`life.py:142`）、`eden.life.boundary`（`life.py:208, 218`）；
- 第 1 日固定复核槽位：`eden.p34b2a.review.schedule` / `SLOTS`（`review.py:24–34`，不平移至第 2 日）；
- 引擎推进与终止：`eden.world.Draft.advance`（`world.py:647, 678, 684`）、`eden.engine.Engine.execute`（`engine.py:236`）。

**动作分类**（校验对齐 `eden.social.CONTACT`、`RESPONSES`、`eden.p34a_route.LOCAL/SOCIAL`、`eden.p34a2_route.FACE/REMOTE`）：
- **计入主终点主动接触机会**（须在最终构造、脱敏可审计模型菜单中存在且经 `r.original()` + `targets(c)` 合法绑定目标 `peer`）：
  - 直接发起（`direct_invitation`）：`talk`、`invite`；
  - 主动寻找（`remote_seek`）：`seek`、`knock`。
- **不计入新发起主动接触**：`join`（单列）、`whisper`（触发 `scope_truncated` 发前阻断，禁止删选项继续）、普通局部/计划动作（`continue`/`postpone`/`replace`/`abandon`/`wait`/`quiet`/`solitude`）、被动应答与拜访控制（`accept`/`decline`/`silent`/`counter`/`allow`/`enter`/`revoke`/`leave`/`visit_stay`/`withdraw`）、会话内动作（`say`/`bye`/`pass`/`share`/`relay`/`stay`/`exit`）、赴约执行（`go`/`cancel`/`skip`/`defer`），以及普通移动、同室共处、人物提及与本地/规则路由决策。
- **八类实证阻断层**（严禁预设默认原因，缺证据填 `unknown`，未执行下游层不得写成通过）：
  1. `no_scheduled_event`（无原生调度事件）
  2. `no_trigger_condition`（有评估但无 `free`/`new`/`joinable` 等触发条件，或活动不可中断/移动/忙碌）
  3. `empty_candidates`（触发后无合法候选，如冷却/无公共目标/位置条件不满足）
  4. `window_spent`（`fixed` 窗口已消耗）
  5. `candidate_filtered`（候选被过滤或 `TARGET` 条件不符）
  6. `local_decision_only`（仅本地或规则路由，未进入模型请求）
  7. `request_rejected`（`scope_truncated` / `menu_rejected` / `dispatch_cap` 批前拒发）
  8. `complete_legal_model_menu`（已构造完整合法模型菜单）

**三值判定与记忆审计**：
- 每条轨迹、每个方向（`A02->A03`、`A03->A02`、`any_pair`、`any_three`）与每个子区间独立三值判定：已确认机会为 `true`；完整覆盖未观察到为 `false`；未完整覆盖且未观察到为 `null`（未进入子区间亦为 `null`，不得填 `false`；后续截断不得抹去已确认 `true`）；缺失从属指标填 `N/A` 并给原因。
- 1300 告别记忆严格区分具体告别事件与一般 `people`/`M` 汇总，不把可见性等同于模型使用了记忆，不把无机会解释为拒绝、遗忘或关系恶化。

---

## 五、离线策略、上限、等价重放与成本核算口径

- **确定性前缀**：推进至首个待答模型批并批前冻结；该批之前及待答菜单属确定性前缀。若全窗无模型批，则仅有 1 条确定性轨迹。
- **冻结基准策略**：继承 5A `first_legal_display_pick`（按原菜单展示顺序选第 1 合法项，显式注明位置偏差），每条轨迹自 `1980` 起最多 `12` 个模拟模型请求槽位（按实际模型角色数计，本地路由不计，整批超限则批前停止并将已构造未执行菜单单列为候选证据）。
- **首批有限敏感性**：按稳定角色顺序与原菜单顺序，每次仅改变 1 人的 1 项合法选择，其余按基准；含基准至多 `12` 条去重轨迹；公布理论数、已覆盖数与遗漏范围；禁止按社交结果筛选，禁止将分支比例解释为概率。
- **有模型批的去钩子等价重放**：使用相同离线答案、关闭全部观测钩子、保留禁网与答复适配器，逐批比对世界点、菜单、目标、事件与提交结果。
- **未来实付成本两口径**（设第 $i$ 批有 $n_i$ 个模型角色，首个目标机会在第 $k$ 批）：
  1. 仅本地看到目标菜单（此前选择由真实模型作出）：需覆盖前 $k-1$ 批，共 $\sum_{i<k} n_i$ 次请求（首批则 `0` 批 `0` 次）；
  2. 取得目标机会上的模型选择并原子提交：需覆盖前 $k$ 批，共 $\sum_{i \le k} n_i$ 次请求（含第 $k$ 批全部模型角色），另报各批预留、最大单批预留与累计保守估算。
  - 仅在已覆盖轨迹下给出条件范围与路径编号；依赖前序选择时不得称为保证到达的最低成本；未出现或截断时标明 `undetermined`。
- **历史预算对账（不新增消耗）**：4E-R 后项目累计峰价估算 `289,567` 微元，估算剩余 `710,433` 微元；项目余额与北京当日余额独立，模拟跨日绝不重置现实预算；`supplier_debit = null`、`verified_upper_bound = null`、`hard_bound_verified = false`。
