# P3.4B-2C-4D-R 真实多轮会话实验｜脱敏实测与只读复核报告

**单分支真实实验正常结束并完成终态封存；严格双向主终点与普通交流辅助终点均为 `false`。** 第 1300 分钟花园公开 P2 会话中，A02 陈浩（听者）选择 `6 stay`（留会），A03 周言（发言者）选择 `5 bye`（尝试告别），产生 1 次实际公开发言与同源听闻；第 1301 分钟原引擎确定性边界按 `natural` 正常关闭会话，未触发后续模型请求。全程 1 批 2 次真实 DeepSeek 请求、2 份有效回执、2 次世界提交，峰价与时段估算均为 `942` 微元（`0.000942` 元），无重试、无补样、无续发，正式世界与历史资产零修改。等待总设计师审查，未启动 4E。

[脱敏实测数据](../reports/p34b2c4d-r/live_summary.json) · [预注册与修复边界](P3_4B2C4D_R_PROTOCOL.md) · [开发验收报告](P3_4B2C4D_R_VALIDATION.md) · [设计绑定](../reports/p34b2c4d-r/design.json) · [4C 真实报告](P3_4B2C4C_LIVE_REPORT.md)

## 授权绑定与范围确认

- **北京日期**：`2026-12-30`（由项目所有者在本机交互终端完成独立人工确认及已轮换新密钥无回显输入）
- **批准启用提交**：`83d9d9b577b079b0a5e6d856786c8915a983d896`（基线 `77079c548b3968f5efbc652e7a6b4a37a88b6d9f`）
- **批准设计摘要**：`33f00d9291ca12a6351a2d1a4886263a9bfacf60b6fb810a0f0f1245025f299e`
- **当日执行清单摘要**：`bc46da4ff3f3a55b1c816d2709e1e3c9a826103bdad4702fa9533b32d564eb96`
- **批准阶段额度**：`200,000` 微元（单条隔离分支、1300–1303 最多 4 批 8 次请求、仅公开 P2）
- **交接与历史边界**：第 1299 分钟分叉点 `37126e0471cc263df4231aae6d11cfced0ca93a2546665d437bad5535f644bf2`，历史库存摘要 `1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c` 复核前后一致；历史 B 仍为 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false`，本轮封存仅覆盖本次 4D-R 单分支实验。

---

## 一、全部真实请求及回执核对

全程仅产生 1 个决策批次（第 1300 分钟）、2 次真实 DeepSeek `pick-v1` 请求（均使用 V1 冻结菜单，与 4B/4C V1 逐字节一致），均在 `2026-12-30` 北京日期内完成有效回执，无超时、无重试、无弃用有效答复、无缓存拆分回退。

|槽|分钟|居民|角色|菜单项数|V1 线字节|输入估算|预留（微元）|选中展示号与解码动作|回执状态|耗时（ms）|输入 Token（命中 / 未命中）|输出 Token|合计 Token|峰价（微元）|时段估（微元）|
|---:|---:|---|---|---:|---:|---:|---:|---|---|---:|---|---:|---:|---:|---:|
|01|1300|A02 陈浩|听者|11|4,495|10,014|22,076|`6 stay`（留会）|有效|1,426.6|1,256（1,024 / 232）|5|1,261|545|545|
|02|1300|A03 周言|发言者|8|4,581|10,186|22,420|`5 bye`（尝试告别）|有效|1,449.4|1,307（1,152 / 155）|5|1,312|397|397|
|合计|—|—|—|19|—|—|44,496|2 项采纳|2 / 2 有效|—|2,563（2,176 / 387）|10|2,573|942|942|

- 2 笔回执各自具备互异的回执身份摘要（`distinct_receipt_ids = 2`）与回执内容摘要（`distinct_receipt_digests = 2`）。
- 均满足 `prompt_cache_hit_tokens + prompt_cache_miss_tokens == prompt_tokens`、`prompt_tokens + completion_tokens == total_tokens`，`fallback = 0`。

---

## 二、逐分钟居民行为时间线

以下仅基于隔离数据库已提交事件与只读重放记录陈述，不将模板动作扩写为自然语言对话，也不推断居民心理动机。

|分钟|类型|决策前轮到|菜单项数（A02/A03）|模型选择（A02/A03）|实际执行（A02/A03）|会话状态与轮次|同刻写入记忆|账本 `last_interaction` / `bilateral_chats`|
|---:|---|---|---|---|---|---|---|---|
|1300|模型决策批次（第 1 批，2 次请求）|A03|11 / 8|`6 stay` / `5 bye`|`stay` / `speech(bye)`|A03→A02 `bye` 发出且同源听见；`turns = 1`，`speaker` 轮转至 `A02`，`finish = "natural"`，`end = []`|A03：`speech`（`speaker`、`experience`）；A02：`heard`（`listener`、`direct`）|A02：`speech/received/age_min=1`，`bilateral_chats=0`；A03：`speech/sent/age_min=1`，`bilateral_chats=0`|
|1301|确定性边界（0 次请求）|A02|—|无|无（`chat_boundary` 检测到 `finish="natural"` 并关会）|会话关闭：`closing = ["natural","natural","boundary"]`，`end = ["natural"]`，`speaker = null`，`turns = null`|无|A02：`speech/received/age_min=2`，`bilateral_chats=0`；A03：`speech/sent/age_min=2`，`bilateral_chats=0`|

- 该真实轨迹与离线预演 [rehearsal.json](../reports/p34b2c4d-r/rehearsal.json) 中的 `farewell` 路径（对应 4A 原规则矩阵 `(6, 5)` 格）在逐分钟时间线上**逐字段一致**（`timeline_matches_offline_farewell = true`）。
- 未进入 1302、1303 及 1304 分钟，无额外模型请求。

---

## 三、双方实际发言、听闻与轮次交接分析

- **实际发言**：共 `1` 次（`engine_speech = 1`），由 A03 在第 1300 分钟以模板动作 `bye` 向目标 A02 发出（`form = "bye"`，`template = null`）。
- **实际听闻与同源接收**：A02 同刻选择 `stay` 保留听者资格，因此该次 `bye` 被 A02 实际听见（`audible = true`），同源写入 A03 `speech` 与 A02 `heard(direct)`；房间内无第三方旁听（`bystanders = []`）。
- **轮次交接与会话终止**：第 1300 分钟发言结算后，原引擎将 `speaker` 轮转至 `A02`（`rotation = true`），但同时因动作类型为 `bye` 写入 `finish = "natural"`（`pre_after = ["natural"]`）；第 1301 分钟边界阶段 `chat_boundary` 依 `finish = "natural"` 确定性关闭会话，因此 A02 未获得下一轮发言决策。
- **机会分母统计**：
  - `greeting_followup`：`0 / 0`（无问候发言，N/A）；
  - `questions`：`0 / 1`（第 1300 分钟 A03 菜单中存在 1 个 `say(question)` 合法选项，实际未选择）；
  - `after_pass`：`0 / 0`（无 `pass` 让过，N/A）。

---

## 四、严格双向交流终点及普通交流辅助终点判定

- **终态确认**：`status = "complete"`、`confirmed_end = true`、`valid_stop = true`、`observation_incomplete = false`（会话已通过第 1301 分钟已提交边界正常闭合，非观察截断）。
- **主终点（`strict`，同一会话内双向已提交有效发言与同源接收）**：**`false`**。仅存在单方向 `directions = ["A03"]`，未出现 A02→A03 方向发言。
- **辅助终点（`ordinary`，同一会话内双向仅 `say`/`share`）**：**`false`**。一方面仅单方向发言，另一方面唯一发言形式为 `bye`，不属于 `say`/`share`。
- **解释边界**：单条轨迹不能推断稳定偏好、沟通意愿、心理动机、关系变化或模板理解程度。

---

## 五、个人记忆写入、检索、展示和后续选择分析

- **第 1300 分钟请求前既有上下文投影**：A02 与 A03 各自的 `projection` 均为 `[retrieved=2, episodes=2, truncated=false, people_bilateral=[]]`（即第 1300 分钟决策前既有 2 条可检索记忆全部进入 `episodes` 且未截断，活跃会话请求内不含 `people` 汇总字段）。
- **第 1300 分钟新写入个人记忆（2 条）**：
  - A03：`kind = "speech"`、`role = "speaker"`、`knowledge = "experience"`、`written = true`、`retrievable = true`；
  - A02：`kind = "heard"`、`role = "listener"`、`knowledge = "direct"`、`written = true`、`retrievable = true`。
- **下一次决策检索、展示与后续选择**：因第 1301 分钟会话已由 `natural` 确定性关闭，本分支不存在第 1300 分钟之后的合法会话模型决策（无后续请求，对应 `next` 为 N/A；两条记忆在隔离库提交点均已证实可检索）。
- **互动账本字段**：`interaction` 计数由 `[0, 0, 0]` 变为 A02 `[spoke=0, heard=1, done=0]`、A03 `[spoke=1, heard=0, done=0]`；`last_interaction` 更新为 `speech`（A02 `received` / A03 `sent`），单向会话故 `bilateral_chats` 保持 `0`。

---

## 六、转述来源及隐私边界核验

- **转述选项与实际转述**：第 1300 分钟起点为零发言状态，双方菜单中均无 `relay` 选项（`links = {"A02": [], "A03": []}`），全程 `relay` 发言次数为 `0`，未触发任何私聊或公开转述。
- **隐私门禁状态**：运行前、发前与只读复核中 `privacy.clear()` 持续有效（`private_relay_to_public = false`），全部 7 项端到端合成隐私探针均通过；全程无第三方旁听（`bystanders = []`），公开报告与 `live_summary.json` 不含密钥、私有路径、回执身份、原始请求正文或完整 HTTP 回包。

---

## 七、实际 Token 用量、费用估算及剩余预算核算

按冻结费率 `flash-2026-12-24/V4.1-Flash-1214/exact-v1` 逐笔向上取整核算（峰价 `ceil((4×命中 + 200×未命中 + 800×输出)/100)`，本次两笔请求均位于北京时间工作日 14:00–18:00 峰价时段，故峰价估算与时段估算一致，**两口径覆盖同一批调用、不相加**）：

|项目|金额 / 数值|说明|
|---|---:|---|
|实际出站 / 有效回执 / 未知调用 / 回退|2 / 2 / 0 / 0|1 批次 2 次真实请求，无重试与弃用|
|实际 Token 用量|输入 2,563（命中 2,176 / 未命中 387）+ 输出 10 = **2,573**|两笔分别 1,261 与 1,312 Token|
|本批预留占用（`held_total` / `largest_batch` / `max_occupied`）|44,496 微元|A02 22,076 + A03 22,420|
|本轮实际峰价估算（`peak_estimate`）|**942 微元**（`0.000942` 元）|A02 545 + A03 397|
|本轮时段费率估算（`time_estimate`）|**942 微元**（`0.000942` 元）|与峰价同属同一批调用，不累加|
|预留与实际峰价差额 / 未发释放 / 未知风险|43,554 / 0 / 0 微元|两槽均已发送并结清|
|4D-R 阶段批准额度 / 阶段剩余|200,000 / **199,058 微元**|`fee_overrun = false`、`stage_frozen = false`|
|4D-R 前历史累计峰价（含 4C 5,560）|286,681 微元|4C 预留未重复扣费|
|4D-R 后项目与北京当日保守累计峰价|**287,623 微元**（`0.287623` 元）|历史未知日分摊保守全计当日|
|项目与北京当日剩余可用估算余额|**712,377 微元**（`0.712377` 元）|距各自 1,000,000 微元上限；剩余额度不可用于补样或续发|
|供应商实扣账单（`supplier_debit`）|`null`|尚未与供应商官方账单独立对账|

---

## 八、独立终态封存与只读重放验证

- **账本链与封存凭证**：私有单次账本包含连续 `001`–`009` 共 9 条事件（`batch → dispatch → receipt → dispatch → receipt → adopt → commit → commit → stop`），`marker` 绑定等于 `digest(hold)`（`bc46da4ff3f3a55b1c816d2709e1e3c9a826103bdad4702fa9533b32d564eb96`），`proof` 记录 `count = 9` 且 `head = 642844b8c57536ffb1c43f0463d0901ea7f9e230eddb52ad0bd70f437db79fbf` 与链尾摘要精确一致，`stop.result` 摘要为 `66a4e75a38e7379fe65ca337f664b9261cac993caaa1b89fe1c67ef549dc6784`。
- **离线只读重放一致**：在启用提交 `83d9d9b577b079b0a5e6d856786c8915a983d896` 上独立执行禁网只读命令 `PYTHONPATH=eden-server/src .venv/bin/python -m tools.eden_dialogue_trial --verify`，从第 1299 分钟前缀重建并完整重放 2 次世界提交与封存校验，输出与项目所有者本机终端结果**逐字段完全一致**。
- **不可变性与一次性消费**：只读复核前后，4D-R 私有目录文件清单及内容哈希、`4C` 与 `3B-R` 历史库存摘要（`1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c`）均零变化；再次执行 `--preflight` 返回退出码 `1`，证实一次性消费门禁已生效，禁止续发或重跑。
- **复核边界与停机状态**：本地封存依赖本机存储可信，无第三方签名认证；提交本实测报告后 `HEAD` 将前移，启用门自然拒绝在报告提交上重新启用（复核时可在启用提交 `83d9d9b577b079b0a5e6d856786c8915a983d896` 运行只读 `--verify`，或直接基于 [live_summary.json](../reports/p34b2c4d-r/live_summary.json) 逐项核算）。本阶段已结束，**未启动 4E**，等待总设计师审查。
