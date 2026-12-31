# P3.4B-2C-4E-R 实付启动锁修复与十二次请求上限｜开发验收与重新送审报告

**等待总设计师重新审查；三处嵌套排他锁缺陷已彻底修复并经完整启动链禁网验收，最大出站上限已调整为 `12` 次（阶段估算额度维持 `240,000` 微元不变），实付入口仍保持关闭。** 全程禁网：**真实请求 `0`、真实密钥读取 `0`、真实费用 `0`、新增真实预留 `0`、正式世界与历史证据（含旧 4E 文档与报告）零修改**。真实未运行模板见 [not_run.json](../reports/p34b2c4e-r/not_run.json)。

[修复预注册协议](P3_4B2C4E_R_PROTOCOL.md) · [新设计绑定](../reports/p34b2c4e-r/design.json) · [交接核验](../reports/p34b2c4e-r/handoff.json) · [1304 七格复核](../reports/p34b2c4e-r/branches.json) · [10/12 次与离线轨迹](../reports/p34b2c4e-r/rehearsal.json) · [启动链模拟结果](../reports/p34b2c4e-r/launch_simulation.json) · [27 项故障汇总](../reports/p34b2c4e-r/faults.json) · [未运行模板](../reports/p34b2c4e-r/not_run.json)

---

## 一、最小失败复现证据（基线提交 `630a1bc`）

1. **独立临时锁文件复现**：使用真实 `eden.p33br_budget.exclusive`（`fcntl.flock(..., LOCK_EX | LOCK_NB)`）对临时 `.initialized` 文件加锁后，持锁状态下同进程第二次打开同一锁文件立即抛出 **`BlockingIOError`**（`nested_acquired = false`）；退出 `with` 作用域释放锁后可正常重新获取（`reacquired_after_release = true`）。
2. **基线 `630a1bc` 三处嵌套加锁复现**（在本机只读环境 `offline()` 下持 `exclusive(prefix)` 后调用旧函数）：
   - **位置 1（首次清单）**：`control.launch() → control.manifest() → control.build_design() → history.verify_history() → history.host_evidence_lock() → p33br_budget.exclusive()` → **`BlockingIOError`**（在控制台审批前即崩溃）；
   - **位置 2（逐笔 `guard`）**：`guard() → control.manifest() → control.build_design() → history.verify_history() / history.handoff() → history.host_evidence_lock() → p33br_budget.exclusive()` → **`BlockingIOError`**（且旧实现还在 `guard()` 中重复克隆 Git 与重建整晚世界）；
   - **位置 3（历史交接）**：`control.launch() → history.handoff(..., verify=False) → history.host_evidence_lock() → p33br_budget.exclusive()` → **`BlockingIOError`**（`verify=False` 未省去锁申请）。

---

## 二、正式锁生命周期修复与附加缺陷说明

### 2.1 单持有者 `ProjectLockLease` 架构（`single_owner_project_lock_lease_v1`）

- **Phase 1 — 锁外离线准备（`control.prepare_snapshot()`）**：在 `offline()` 下顺序完成隔离检出 `83d9d9b` 代码核验、历史证据核验、1299→1301 重建、1304 首批冻结、7 项隐私探针与设计对象构造，每步只读操作独立取锁并立即释放，产出不可变规范快照（耗时约 `4.06 s`）。
- **Phase 2 — 单一持锁执行区间（`with history.project_lock() as lease:`）**：
  - `project_lock()` 仅在外层调用一次真实 OS `exclusive(prefix)`，创建私有令牌 `_LEASE_TOKEN` 绑定的 `ProjectLockLease`；
  - `lease.verify()` 强制核验：私有令牌、作用域存活态（退出 `with` 即失效）、当前 PID、文件句柄未关闭、锁路径匹配 `pilot_local.directory().with_suffix(".initialized")`、非符号链接、`fstat` 与 `lstat` 的 `(st_dev, st_ino)` 相等（防替换锁文件）及 `prefix.unchanged()`；未持锁、伪造令牌、全局布尔或退出作用域后使用一律失败；
  - `manifest_under_lock(lease, snapshot)` 与 `guard()` 复用已持 `lease`（**0 次嵌套加锁**），在短暂局部 `offline()` 块内实时重检：`today()`、`release()`、`sources()`、`package_digest()`、`PROTOCOL`、4D-R 生产文件哈希、`PIN`、非旧摘要、`whisper_in_public()` 及 `verify_host_evidence_under_lock(lease)`（单次平均约 **`80–94 ms`**，不克隆仓库、不重建整晚世界、绝非自身比较）；
  - `history.handoff(..., verify=False, lease=lease)` 仅在读取 1299 前缀与回放 1300/1301 期间包裹 `offline()` 与 `read_host_evidence(lease)`，进入受控传输回调前 cleanly 退出 `offline()`/`guarded()`，项目锁与引擎世界写锁职责完全独立。
- **Phase 3 — 释放锁后独立复验**：`launch()` 先退出 `project_lock()` 释放排他锁，再在 `offline()` 下调用 `verify()` 顺序重新取锁执行只读重放核验。

### 2.2 端到端测试顺带发现并最小修复的直接缺陷

在运行完整的 `launch()` 中途漂移与发前/落盘后取消测试时发现：原 `tools/eden_encounter_followup/journal.py` 在 `replay=True` 遇到因 `guard` 提前停机（`stop` 或 `cancel`）时未同步写入 `self.trigger`，会导致真实运行因守卫中止后立即执行 `require(verify() == report)` 失败。已在 `journal.py` 中对 `replay=True` 与 live 路径的 `guard`/`cancel` 触发信息对齐，确保异常受控中止后只读复验 `verify() == report` 逐字段一致。

---

## 三、完整真实启动控制流程禁网端到端验收结果

以下全部场景均通过**真实 `control.launch()` 控制路径**在隔离临时账本目录与真实 OS 文件锁上执行（底层仅替换 TTY/模拟输入/虚构凭证与 `httpx.AsyncHTTPTransport.handle_async_request`，保留真实 `Pilot.exchange` 序列化、`sent()` 回调、`runner.validate`、`disk.receipt`、世界提交、封存与锁后 `control.verify()`，同时独立阻断真实 `socket` 连接并核对本机真实目录与历史库存前后零变化）：

|端到端启动场景|外层取锁 / 释放|持锁期内嵌套取锁|`manifest_under_lock` 次数（均值 ms）|审批提示 / 虚构密钥调用|模拟派发|状态与末提交分钟|峰价结算 / 未知风险（微元）|封存 & 独立复验|
|---|---:|---:|---:|---:|---:|---|---:|---|
|`full_12_request_path`（7 批 12 次完整 4 轮）|5 / 5|**0**|46（`83.7 ms`）|4 / 1|12|`complete` / `1860`（`strict=true, ordinary=true`）|17,244 / 0|已封存 & 复验一致|
|`single_request_natural_end`（Pick 3，1 次自然结束）|5 / 5|**0**|7（`94.0 ms`）|4 / 1|1|`complete` / `1860`（`re_encounter=false`）|1,437 / 0|已封存 & 复验一致|
|`owner_rejects_approval`（拒绝人工授权）|3 / 3|**0**|1（`114.5 ms`）|1 / 0|0|`rejected`（`Conflict`），零消费标记|0 / 0|未建账本，锁已释放|
|`second_request_timeout_no_half_commit`（1306 第 2 槽超时）|5 / 5|**0**|17（`79.5 ms`）|4 / 1|4（有效 3，采纳 2，弃用 1）|`timeout` / `1305`（零半提交）|4,311 / 23,592|已封存 & 复验一致|
|`cross_process_os_lock_contention`（独立 OS 子进程持锁争抢）|外部子进程持锁|—|—|0 / 0|0|立即抛 `BlockingIOError`，零消费；子进程退出后可重获|0 / 0|零写入，锁已释放|
|`midflight_drift`（5 处漂移：锁前源码、审中日期、发前历史、落盘后发前日期取消、正文篡改）|全部配对释放|**0**|逐点命中|按阶段阻断|0（真实派发 0）|发前阻断零消费 / 落盘后记录 `cancel` 零未知风险|0 / 0|全部一致，锁已释放|
|`post_verify_failure` & `storage_write_failure`（篡改 `proof` / 落盘 `OSError`）|全部配对释放|**0**|—|4 / 1|1 / 0|异常中止不重试，消费标记禁止重启|—|锁已释放，不可续发|
|`--preflight` 持锁自检（真实 `project_lock` 1 次）|1 / 1|**0**|`locked_manifest_ms ≈ 35 ms`，`locked_handoff_ms ≈ 1637 ms`|0 / 0|0|`locked_host_ok=true`, `locked_handoff_ok=true`, `released_cleanly=true`|0 / 0|零密钥、零消费标记|

---

## 四、10 次反事实 vs 12 次新默认上限对照与实验设计零漂移核查

- **1301 与 1304 锚点及七格零漂移**：
  - `point_1301` = `766f6891f1065412abf82094d7b00d58bfdbc4d9a7a569566f45df5ceefe6a4e`（与旧 4E 逐字一致）；
  - `1304` 首个待答签名 = `199430858a50cd8b1072ad6a8719a0fc48f5c5447d851618511d91af49487e4b`（仅 `A02`、7 项、`3,796 B`、`8,616` 输入估、`19,280` 微元、第 4 项 `seek A01`、`episodes` 展示 1300 告别记忆、无 `effects`、不暗示 `A03` 位置）；
  - 全部 7 个 1304 离线分支与原 `reports/p34b2c4e/branches.json` **逐字段完全一致**（仅 Pick 2 与 Pick 4 在 1305 抵达客厅触发 `arrival_review` 产生 `talk A03`，其余 5 格自然结算至 1860 无相遇；仅作机制验证，绝不预选真实开局）。
- **10 次（离线反事实）vs 12 次（4E-R 新默认）四轮新会话逐批对照**：

|批次|分钟|参与人|请求数|批预留（微元）|10 次反事实（`max_dispatches=10`）|12 次新默认（`MAX_DISPATCHES=12`）|
|---:|---:|---|---:|---:|---|---|
|1|1304|`["A02"]`|1|19,280|采纳提交（累计 1）|采纳提交（累计 1）|
|2|1305|`["A02"]`|1|17,508|采纳提交（累计 2）|采纳提交（累计 2）|
|3|1306|`["A02","A03"]`|2|48,936|采纳提交（累计 4）|采纳提交（累计 4）|
|4|1307|`["A02","A03"]`|2|42,872|采纳提交（累计 6）|采纳提交（累计 6）|
|5|1308|`["A02","A03"]`|2|44,984|采纳提交（累计 8）|采纳提交（累计 8）|
|6|1309|`["A02","A03"]`|2|46,512|采纳提交（累计 10）|采纳提交（累计 10）|
|7|1310|`["A02","A03"]`|2|46,936|**整批拒发（`dispatch_cap`），止于 1309，`strict=null, ordinary=null`**|**自然采纳提交（累计 12），结算至 1860，`strict=true, ordinary=true`**|

- **预算核算（保持 `240,000` 微元不变）**：历史累计 `287,623`（4D-R 前 `286,681` + 4D-R 结算 `942`），开始余额 `712,377`，阶段额度 `240,000`，满额余额 `472,377`，项目与北京当日上限各 `1,000,000`；12 次全 4 轮路径最大单批预留 `48,936`、最高同时占用 `61,306`、累计流转预留 `267,028`（非实际消耗）、合成峰价结算 `17,244` 微元；`verified_upper_bound = null`、`hard_bound_verified = false`。
- **27 项故障与限额演练全通过**（详见 [faults.json](../reports/p34b2c4e-r/faults.json)）：完整保留原 4E 全部 25 项，并新增 `dispatch_13th_rejected_after_12_used`（用完 12 次后第 13 次被拒）与 `dispatch_2_left_for_3_actor_batch`（剩 2 次遇三人批整批被拒）。

---

## 五、测试与历史回归统计（按实际唯一节点分列）

|测试套件|类别|唯一节点|通过|失败（旧门禁）|跳过|说明|
|---|---|---:|---:|---:|---:|---|
|`tools/eden_encounter_followup/tests`|4E-R 全量专项（含 8 项独立启动链）|22|**22**|0|0|含原 13 项 + 临时锁/租约拒绝 + 8 项完整 `launch()` 控制链与 OS 进程锁争抢，全通过|
|`eden-server/tests`（隐私/记忆/预算/历史/路由 9 文件）|受影响引擎回归|278|**278**|0|0|`test_relay_provenance`、`test_social_privacy`、`test_p31`、`test_p32_gateway`、`test_p33br`、`test_p34a`、`test_p34a2`、`test_p34b1`、`test_p34b2a` 全通过|
|`tools/eden_talk_opportunity/tests`|机会账本回归|25|**25**|0|0|零修改，全通过|
|`tools/eden_effects_trial/tests`|4C 既有回归|48|**48**|0|0|零修改，全通过|
|`tools/eden_dialogue_trial/tests`|4D-R 既有回归（串行）|143|**141**|2|0|仅 `test_disabled`、`test_secretless` 因 4D-R 已真实封存且 HEAD 前移触发旧门禁断言，未改旧断言|

- **质量、重放与脱敏**：`ruff check` 与 `ruff format --check` 0 告警；`git diff --check 630a1bc HEAD` 0 问题；全部 7 份 `reports/p34b2c4e-r/*.json` 敏感字段扫描 0 命中；两次独立进程 `--replay` 输出完全一致摘要 `fd183c98503fc7453748c907cc7b66a9291b91107a20641db1266f141aaba109`。

---

## 六、新设计绑定、可复现禁网命令与停机状态

- **4E-R 新设计审查摘要（`digest(reports/p34b2c4e-r/design.json)`，不含 `HEAD`）**：`c4dbb939f3373adf8bea102d77a04014043faeacc2d1984021aaac64e6f218bd`
- **已拒收的旧 4E 审查摘要**：`d27e41ea1b8aff69b0f4ddbd9478208179f10ca37d78ac64c2e679ef9a78aa63`
- **4E-R 源码指纹**：`6610867a9a2ad03f10b5310f9768195ab53975cdee6f25dd72fe289110a5ddf9`
- **历史证据绑定**：`7b80f98a4273be2aaaf9911d711ea17f6aa31f687082809575a64fa5394e6cd8`

**可直接运行的离线验收命令（含独立启动控制链验证命令，不含自动确认串）**：

```zsh
umask 077
unset DEEPSEEK_API_KEY SSLKEYLOGFILE PYTHONOPTIMIZE
export PYTHONPATH=eden-server/src:.
# 独立运行完整真实启动控制链禁网端到端验收（在最终提交 HEAD 上自动启用真实 release() 门禁）
.venv/bin/python -m pytest -v tools/eden_encounter_followup/tests/test_launch_control_flow.py
# 常规离线 CLI 验收
.venv/bin/python -m tools.eden_encounter_followup
.venv/bin/python -m tools.eden_encounter_followup --privacy
.venv/bin/python -m tools.eden_encounter_followup --history
.venv/bin/python -m tools.eden_encounter_followup --branches
.venv/bin/python -m tools.eden_encounter_followup --replay
.venv/bin/python -m tools.eden_encounter_followup --replay
.venv/bin/python -m tools.eden_encounter_followup --verify
.venv/bin/python -m tools.eden_encounter_followup --preflight
.venv/bin/ruff check tools/eden_encounter_followup
.venv/bin/ruff format --check tools/eden_encounter_followup
git diff --check 630a1bc23c90e0a772f4705a1f519646eb6a6643 HEAD
```

- **未验证项与剩余阻断项**：全程禁网未连 DeepSeek，未验证当日线上服务版本、条款、真实缓存命中率、供应商实扣账单与真实模型选择分布；预算无已验证硬上界；唯一剩余阻断项为 **`owner_authorization`**（等待总设计师审查并明确批准 4E-R 最终提交、新设计摘要及 12 次 / 240,000 微元额度，再由所有者本机交互终端输入已轮换新密钥启动）。
- **交付状态**：**真实请求 `0`、真实密钥读取 `0`、真实费用 `0`、新增真实预留 `0`、正式世界与历史证据零修改、`authorized = false`、`dispatch = false`**。
