# P3.4B-2C-5A 跨日记忆保持与自然社交机会验证｜离线预注册协议

本文件为 `P3.4B-2C-5A` 独立离线可行性验证协议。本轮**止于离线可行性审查**，**不新增任何实付入口、不读取真实密钥、不连接任何模型服务、不新增预留或消费标记**（`authorized = false`、`dispatch = false`、`real_outbound = 0`、`key_reads = 0`）。所有离线选择必须明确标注策略来源，绝不得表述为居民的真实选择。

---

## 一、研究问题与冻结条件

在 `4E-R` 真实单分支实验中，陈浩（`A02`）于第 1304 分钟真实请求中看到了周言（`A03`）第 1300 分钟的告别记忆，并自主选择继续在花园阅读（`pick=3 continue`）；截至第 1860 分钟结算，两人未发生重遇，亦未观察到面向对方的主动接触选择。

本轮预先冻结以下三个核心问题：
1. 能否从已核验的 `4E-R` 第 1860 分钟封存终态无损推进至次日早晨？
2. `A02`（`heard/listener/direct`，序号 562）与 `A03`（`speech/speaker/experience`，序号 560）各自保存的第 1300 分钟告别事件，能否在次日早晨自然产生的决策中进入最终请求？
3. 现有生活规则能否在冻结窗口内给至少一方提供一个真正可选择主动接触对方的合法模型菜单机会？若无，限制精确发生在哪一层（日程、空间、候选生成、路由还是请求构造）？

**冻结不变条件**：
- 居民与住宅：`A01` 林远、`A02` 陈浩、`A03` 周言及原住宅配置（`configs/world.yaml`、`configs/simulation.yaml`）完全不变；`A01` 正常参与，主观察人对固定为 `A02` 与 `A03`，按 `A02->A03` 与 `A03->A02` 双向独立统计。
- 引擎与实验规则：`seed = 1`、`TARGET`、`fixed` 窗口模式、`M` 人物信息模式、`REUNION` 关闭，及既有决策、记忆、隐私、菜单、会话与预算规则全部原样保持。
- 严禁：新增角色/地点/关系分、提示暗示、隐藏位置泄露、强制相遇、额外唤醒、定向推荐、修改检索权重/菜单顺序/日程/随机种子，或因阴性观测扩大窗口、改写旧实验或启动下一阶段。

---

## 二、可信起点与跨日边界规范

| 基线 / 绑定项 | 固定值 |
|---|---|
| 4E-R 真实报告基线提交 | `4bc3c0789ffa277f5b4e485881cfdaa2228d7a2d` |
| 4E-R 真实运行启用提交 | `e6f46f65dba0f952c45b3ef3fe7f845d9dc70d1b` |
| 4E-R 批准设计摘要 | `c4dbb939f3373adf8bea102d77a04014043faeacc2d1984021aaac64e6f218bd` |
| 4E-R 封存执行清单摘要 | `531474defcf5b79bdce070f59c486f66f1a9ac17dedb584b32d78b7582b59e01` |
| 4E-R 封存链尾（23 事件） | `proof.head = 77ebbc4cc2e8fc961baaf5ad9d7c7cb182f415ab00618809c599418b339e34cc` |
| 4E-R 终态结果摘要 | `stop.result = c234e02f264ff49e1ddcadca77841b6c07b82546003d5c759c4582e163351e6e` |
| 1301 规范交接世界点 | `766f6891f1065412abf82094d7b00d58bfdbc4d9a7a569566f45df5ceefe6a4e` |

- **只读验真链**：在 `offline()` + `guarded()` + `readonly()` + `project_lock()` + `key_sentinel()` 下核验本地封存原件与只读重放，并在隔离只读检出（`4bc3c078...`）运行未修改的 4E-R `control.verify()` 交叉验证；公开 `live_summary.json` 仅作交叉核对，绝不据此拼装世界；历史 B 保持 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false`。
- **禁止直接翻转 `finished`**：原 4E-R 配置 `duration_days = 1`（`start = 420`、`end = 1860`，`eden-server/src/eden/p34a_route.py:42-55`），在 `t == 1860` 时 `eden-server/src/eden/world.py:678-686` 跳过 `life.boundary()` 并设置 `simulation_status = "finished"`，之后 `eden-server/src/eden/engine.py:242` 拒绝继续推进。
- **独立 5A 延长时域对照重放**：5A 离线适配器仅在隔离配置中将 `simulation.duration_days` 由 `1` 延长为 `2`（`end`: `1860 -> 3300`），用完全相同的历史输入（420→1218 前缀、1218→1299 封存 3B-R、1299→1301 封存 4D-R V1、1301→1860 封存 4E-R `1304 A02 pick=3`）重放至 1860，逐字段证明除 `config_digest`、`simulation_status`（`finished -> running`）、`world_version`（`-1`）、`event_sequence`（`-1`）及衍生 `execution` 哈希外零业务差异，且 1860 无到期事件，方允许向 `(1860, 1980]` 推进。

---

## 三、冻结观测窗口与离线策略

- **预冻结窗口**：起点为已结算的 `1860`（次日 `07:00`），观测终点为 `1980`（次日 `09:00`）；新增模型决策严格满足 `1860 < t < 1980`，`1980` 仅结算。
- **三层隔离报告**：
  1. 确定性前缀（1860 至首个待答模型批次或 1980 结算）；
  2. 条件离线轨迹：采用冻结的、与人物身份无关的策略 `first_legal_display_pick`（按原菜单顺序选展示号 `1`，显式注明位置偏差），每条轨迹上限 `12` 个模型请求槽位（整批超限则批前停止），保留真实本地路由且不计为模型调用；首批敏感性分析按稳定角色与菜单顺序每次仅变 1 人 1 项，含基准最多 `12` 条去重轨迹（若首批无模型批次或无替代项，则仅运行基准）；
  3. 独立合成夹具（14 项，与真实历史完全隔离存放与报告）。

---

## 四、基于引擎源码的动作分类与终点定义

所有分类直接对齐并校验引擎符号（`eden-server/src/eden/social.py:390-397`、`p34a_route.py:16-39`、`p34a2_route.py:19-20`）：

| 类别 | 真实引擎动作名 | 是否计入 5A 主终点主动接触机会 |
|---|---|---|
| 主动直接邀请（面谈/共同活动） | `talk`、`invite`（须在最终可审计模型菜单中合法绑定目标 `peer`） | **是**（分列统计） |
| 主动远程寻找 / 敲门 | `seek`、`knock`（须在最终可审计模型菜单中合法绑定目标 `peer`） | **是**（分列统计） |
| 加入既有公开会话 | `join` | 否（单独列示，不计为新发起主动接触） |
| 私人越界渠道 | `whisper` | 否（发前 `scope_truncated` 阻断） |
| 普通移动/独处/计划动作 | `continue`、`postpone`、`replace`、`abandon`、`wait`、`quiet`、`solitude` | 否 |
| 被动应答与拜访控制 | `accept`、`decline`、`silent`、`counter`、`allow`、`enter`、`revoke`、`leave`、`visit_stay`、`withdraw` | 否 |
| 已在会话中的发言/轮次 | `say`、`bye`、`pass`、`share`、`relay`、`stay`、`exit` | 否 |
| 赴约执行动作 | `go`、`cancel`、`skip`、`defer` | 否 |
| 非菜单事实 | 普通移动、同室共处、人物被提及、本地/规则路由决策 | 否 |

- **主终点三值判定**：按 `A02->A03`、`A03->A02` 及 `any_direction` 分别判定——已出现为 `true`；完整观测未出现为 `false`；未出现且提前截断为 `null`（后续截断不得抹去已确认 `true`）。无适用决策或会话的从属指标记为 `N/A` 并注明原因。
- **1300 告别记忆核查**：分别绑定 `A02`（`heard/listener/direct`，序号 562）与 `A03`（`speech/speaker/experience`，序号 560）至同一发话序号 559，记录 1860 存储态、窗口内首个自然模型决策、首个主动接触机会及终态存储态；无自然请求时仅判定存储态，严禁伪造检索。

---

## 五、预算边界声明

- 上一阶段（4E-R 后）项目累计峰价估算 `289,567` 微元，项目估算剩余 `710,433` 微元；`supplier_debit = null`、`verified_upper_bound = null`、`hard_bound_verified = false`。
- 项目余额与北京当日余额独立核算，**模拟跨日绝不重置现实预算**。本轮 5A 无任何真实请求、真实密钥读取、新增实付费用或新增真实预留，不生成可执行实付命令。
