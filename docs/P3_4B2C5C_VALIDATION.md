# P3.4B-2C-5C 私聊选项分级开放与首次自主社交决策预演｜工程与科学验收报告

- **当前工程验收状态**：**`BLOCKED`**（动态门禁汇总，禁止写死 `PASS`；阻断原因：`host_evidence_inventory_mismatch:Conflict`，详见第四节宿主机 `observation.json` `st_ctime_ns` 变动事故说明）。
- **科学状态（单列）**：本阶段真实居民选择一律 **`not_run`**（`a01_real_choice = "not_run"`、`a02_real_choice = "not_run"`、`a03_model_request_at_2105 = "N/A"`）。
- **零实付计数**：`authorized = false`、`dispatch = false`、`real_outbound = 0`、`real_key_reads = 0`、`new_real_cost_microyuan = 0`、`new_real_reserve_microyuan = 0`。

[总摘要（当前 BLOCKED）](../reports/p34b2c5c/summary.json) · [独立合成反例与隐私探针（32/32 PASSED）](../reports/p34b2c5c/fixtures_and_privacy.json) · [5C 冻结协议](P3_4B2C5C_PROTOCOL.md) · 事故前完整实测产物（供总设计师审查，待宿主机元数据裁定后重验）：[旧新门禁对照](../reports/p34b2c5c/gate_comparison.json) · [菜单绑定证明](../reports/p34b2c5c/menu_binding_proof.json) · [380 组合矩阵](../reports/p34b2c5c/matrix_380.json) · [回滚与成本证据](../reports/p34b2c5c/rollback_and_cost.json)

---

## 一、旧版拒绝复现与 5C 零改动审查（事故前完整历史起跑证据）

以下历史首批数据采自 `os.link` 副作用发生前、在完整通过 `verify_host_evidence_under_lock` 与 `4bc3c078` 隔离检出核验下运行的 5C 实测记录（见 [gate_comparison.json](../reports/p34b2c5c/gate_comparison.json) 与 [menu_binding_proof.json](../reports/p34b2c5c/menu_binding_proof.json)）：

| 核验维度 | 实测结果 | 独立参考对照 |
|---|---|---|
| 旧版 5B 拒绝复现 | `2100` 无原生调度；`2104` 首次评估（三人均 `no_trigger_condition`）；`2105` `A01`/`A02` 客厅互见 `new_peer`，旧门禁在任何模型答案产生前以 `whisper_option_out_of_scope` 整批拒发并回滚至 `2104`（`point_2104 = 22479019...`） | 严格复现 `c36a9c29` 行为；全局 `PRIVATE_BLOCKED_CHOICES` 与 `SUPPORTED_NON_CHAT` 零修改 |
| 5C 专用范围验证器与零改动证明 | 在 `2105`、`["A01", "A02"]`、`LIVING_ROOM`、无进行中会话下通过审查；两份模型请求体与旧版拒绝前原包**逐字节零差异**（`A01` `sha256 = c374a396...`，`A02` `sha256 = 377b561f...`） | `zero_byte_diff = {A01: true, A02: true}`；逐分钟、事件跳步与双进程请求摘要完全一致 |
| `A01` 林远首批菜单 | `19` 项 / `4,718B` / `22,968` 微元；对 `A02`：`talk`×1(`pick=5`)、`invite`×3(`pick=11/13/16`)、`whisper`×1(`pick=12`)；对 `A03`：`knock`×1(`pick=15`, `BEDROOM_A03`) | 完全匹配独立参考表（`19 / 4718 / 22968`） |
| `A02` 陈浩首批菜单 | `20` 项 / `5,500B` / `26,096` 微元；对 `A01`：`talk`×1(`pick=10`)、`invite`×3(`pick=5/6/15`)、`whisper`×1(`pick=19`)；对 `A03`：`seek`×1(`pick=3`, `STUDY`)、`knock`×1(`pick=8`, `BEDROOM_A03`) | 完全匹配独立参考表（`20 / 5500 / 26096`）；`seek` 仅指向已知 `STUDY`，`knock` 指向静态房门，均不代表知晓 `A03` 当前位置 |
| `whisper` 意向最小线结构 | 两人各 `1` 项，目标仅限当前可见另一人，字段键集合严格为 `{"activity", "peer", "room", "window"}`（`window = [2106, 2120]`），无正文、无私聊历史、无会话标识 | `talk` 与 `whisper` 独立检查冷却（`social.py:1216–1217`），不推广为所有面对面相遇必出私聊 |
| 昨晚 `1300` 告别记忆审计 | `A02`（`heard/direct/listener`，序号 `562`，源发话 `559`）确已进入最终 `episodes`（`in_final_episodes = true`、`truncated = false`、`trimmed_out = false`、年龄 `805` 分钟、`people_field_present = false`）；`A03` 在 `BEDROOM_A03` 未入模（模型请求标 `N/A`，仅存存储证据） | 严格区分存储态与请求态；公开来源链经 `verify_relay_source` 全量校验 |

---

## 二、380 组合全量离线预演与交叉结果（软件穷举验证，非真实居民样本）

在唯一 `2104` 内存快照上穷举 `19 × 20 = 380` 组展示号笛卡尔积（见 [matrix_380.json](../reports/p34b2c5c/matrix_380.json)；严禁将 `38/380` 解释为私聊概率）：

| 组合类别 | 独立预期 | 实测覆盖 | 实际处理与核验 |
|---|---:|---:|---|
| 仅 `A01` 选 `whisper` | `19` | `19` | 全部 `private_intent_stop`，`propose_calls = 0`、`resolve_calls = 0`、原子回滚至 `2104` |
| 仅 `A02` 选 `whisper` | `18` | `18` | 全部 `private_intent_stop`，`propose_calls = 0`、`resolve_calls = 0`、原子回滚至 `2104` |
| 双方均选 `whisper` | `1` | `1` | `private_intent_stop`，`propose_calls = 0`、`resolve_calls = 0`、原子回滚至 `2104` |
| 双方均未选 `whisper` | `342` | `342` | 全部合法隔离执行至 `2105`（`legal_executed = 342`、`legal_native_conflict = 0`、`anomaly = 0`、`extra_batch_at_2105 = 0`，未进 `2106`） |
| **合计** | **`380`** | **`380`** | 归一化矩阵摘要 `a8c1a7721473c1234e6cc8fc8e48a410983258b9989834bc84f5031b83b79ca9` |

- **`A02 = seek A03`（`pick=3`）× `A01` 全部 `19` 项**：`A01 = whisper A02`（`pick=12`）时整批拦截回滚，`A02` 的 `seek` 随批未执行；其余 `18` 组均合法执行为 `seek_initiated_moving`（`s.social.seeking["A02"] = "A03"`，启程移向 `STUDY`，严格区分“发起寻找”而非“找到”），其中 `A01 = knock A03` + `A02 = seek A03` 各自独立合法执行。
- **`A02 = knock A03`（`pick=8`）× `A01` 全部 `19` 项**：`A01 = whisper A02`（`pick=12`）时整批拦截回滚；其余 `18` 组均合法入队 `knock` 提案（`chats_opened = 0`），其中**双方同时 `knock A03`**（`p1=15, p2=8`）由引擎合法并存两条独立待答敲门提案（`pending_proposals_count = 2`、`chats_opened = 0`）。
- **面对面 `talk`/`invite` 与个人活动代表用例**：相互 `talk`（`p1=5, p2=10`）、相互 `invite walk`（`p1=16, p2=15`）、单方 `talk`/`invite`、以及双方 `continue`/`solitude`/`quiet`/`wait` 均严格合法提交至 `2105`，所有社交提案均处于待答态（`chats_opened = 0`、`meetings_opened = 0`），无目标错绑、无隐私泄露、无半批执行。
- **对称性、去钩子与故障演练（事故前完整通过）**：反向到达顺序与重复提交 5/5 结论完全一致；去钩子纯引擎对照 4/4 `point_2105` 逐字节一致；选中私聊前后注入故障均归类为 `anomaly` 并原子回滚至 `2104`；半批布尔冒充整数被整批拒发回滚；重复提交令牌被拦截；双进程独立复现完全一致（`two_process_full_digest = b2ed3e27e9c8eda741ea378328c8ca86f3e6dac1809bd9d5ba8390e9ffb68c62`）。

---

## 三、成本核算与下一阶段建议

- 离线查看首批菜单需 `0` 次真实请求（`0` 微元）；未来若需取得 `2105` 首批完整模型选择，需在同一原子批次派发 **`2` 次真实请求**（`A01` + `A02`，不可只派发 `A02`），独立估算整批保守预留 **`49,064` 微元**（`0.049064` 元 = `A01 22,968 + A02 26,096`）。
- 该值为保守预留估算，**不是供应商实际扣费，也不是可信硬上界**（`supplier_debit = null`、`verified_upper_bound = null`、`hard_bound_verified = false`）。历史累计峰价估算仍为 `289,567` 微元，项目估算剩余 `710,433` 微元；项目余额与北京自然日分别核对，模拟跨日不重置账本。
- 若未来获批实测取得两份响应而任一选 `whisper`，供应商仍可能对 `2` 次请求计费，世界不采纳且已消费额度不可退回（须分列请求次数、有效答案、意向停止与世界提交）。
- **建议**：须先由总设计师裁定第四节宿主机 `st_ctime_ns` 阻断项并完成 5C 最终 HEAD `PASS` 复验，之后再另行审查单批（`2105`、2 请求）真实启用方案。本轮不实现真实派发、不输出实付命令或确认串。

---

## 四、阻断项根因与待总设计师裁定事项（`engineering_status = BLOCKED`）

1. **事故经过**：在 5C 全部开发、380 组合预演（11/11 门禁通过）及 5C 专项 8/8 测试全部通过后，执行“在 `c36a9c2` 隔离检出运行 5B 八项测试”时，临时脚本对未跟踪本地证据文件 `data/p34b2c3b-r-private/observation.json` 创建并删除了硬链接（`os.link`）。
2. **只读密码学核验结果（证明零内容篡改、零账本变化）**：
   - 全部 4E-R / 4D-R / 4C / 3B-R / A-B 宿主机封存账本均零变化（4E-R 清单摘要维持 `fea391ff26ee70fcfcb186286b9ea5a3deb3609c16304486c18a5dd879289a4c`）；
   - `observation.json` 内容与主元数据零变化（`sha256 = dadf1d175d32d55a1b5b1bec8387b102583d30bdb4c30320f9d32f4777f008c2`、`ino = 116129987`、`size = 921`、`mtime_ns = 1798508729118019204`、`nlink = 1`、`mode = 0o100600`）；
   - 唯一变动是内核自动更新的 `st_ctime_ns`（`1798508729118019204` → `1798701770440697009`）；
   - 因 `tools/eden_target_recovery/journal.py:44` 的 `checked()` 将 `s.st_ctime_ns` 纳入哈希并固化于 `reports/p34b2c4d-r/design.json["evidence"]`（`1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c`），当前宿主机实算 `c4d.inventory()` 为 `0eb67a3828f2560a230d860374eee09fd13495b2d5ea2e65ab2d9e5c1f9e0ea4`；只读公式代回 `ctime = mtime_ns` 可精确还原 `1e56c7b3...`，确证全宿主机无任何其他变动。
3. **严格遵守不绕过原则**：未修改 `journal.py`、`history.py`、`reports/p34b2c4d-r/design.json` 或任何既有代码与封存件；当前在 `HEAD` 上运行 `--verify-start` / `--generate-reports` 均严格 `fail-closed` 返回 **`engineering_status = "BLOCKED"`**（`host_evidence_inventory_mismatch:Conflict`）。
4. **请总设计师裁定**：如何处置本机 `observation.json` 仅 `st_ctime_ns` 变动导致的宿主机元数据钉选失配（例如是否批准按原内容 `sha256`/`mtime`/`ino` 重建新阶段证据锚点，或本机具备可恢复原 `ctime` 的快照），待裁定后再重跑 5C/5B/5A 完整历史复验。

---

## 五、测试、回归与质量检查汇总

| 检查项 | 实际结果 |
|---|---|
| 5C 独立合成反例、4D-R 7 项隐私探针与 HTTPX SOCKS 代理隔离（`--fixtures`） | **32/32 PASSED**（0 失败、0 跳过；当前 `HEAD` 独立可复现） |
| 5C 专项测试（`tools/eden_whisper_scope/tests`） | 事故前 **8/8 PASSED**；当前宿主机独立测试 6/6 可通过，依赖宿主机 `pin_4dr["evidence"]` 的 2 项历史测试因 `st_ctime_ns` 失配阻断 |
| 核心引擎与历史工具回归（9 个核心引擎测试文件 + `eden_talk_opportunity` + `eden_effects_trial` + `eden_encounter_followup/test_menu_and_privacy.py`） | **353/353 PASSED**（另运行 `test_people.py` 得 57/59，2 项旧发版门禁/临时目录权限测试如预期失败） |
| 5B (`c36a9c2`) 隔离回归 | **5/8 PASSED**（3 项历史测试因上述 `observation.json` `st_ctime_ns` 钉选失配阻断） |
| 5A (`b88c81d1`) 隔离回归 | 未运行（因上述同一宿主机 `st_ctime_ns` 阻断提前中止） |
| Ruff lint / format / `git diff --check` / 全报告脱敏扫描 | **0 问题、0 敏感命中** |

### 可复现离线命令

```bash
.venv/bin/python -m tools.eden_whisper_scope --status
.venv/bin/python -m tools.eden_whisper_scope --fixtures
.venv/bin/python -m tools.eden_whisper_scope --privacy
.venv/bin/python -m tools.eden_whisper_scope --verify-start
```
