# P3.4B-2C-4E-R 实付启动锁修复与十二次请求上限｜独立预注册与修订协议

本文件为 `P3.4B-2C-4E-R` 独立预注册与修订边界说明，**不修改**原 `docs/P3_4B2C4E_PROTOCOL.md`、`docs/P3_4B2C4E_VALIDATION.md` 及 `reports/p34b2c4e/`（保留作为 10 次上限基线对照）。本轮仅授权代码修改与禁网验收，真实入口默认关闭，未获总设计师对 4E-R 最终提交与新设计摘要明确批准前严禁启动真实实验。

---

## 1. 基线、拒收摘要与变更边界

|标识项|固定值|
|---|---|
|待修复 4E 基线提交|`630a1bc23c90e0a772f4705a1f519646eb6a6643`|
|已永久拒收的旧 4E 审查摘要|`d27e41ea1b8aff69b0f4ddbd9478208179f10ca37d78ac64c2e679ef9a78aa63`|
|4D-R 真实报告提交|`60829370c55a7d08afad38f1fe84e733cfc7f8b4`|
|4D-R 真实运行版提交|`83d9d9b577b079b0a5e6d856786c8915a983d896`|
|4D-R 审查摘要|`33f00d9291ca12a6351a2d1a4886263a9bfacf60b6fb810a0f0f1245025f299e`|
|4D-R 执行清单摘要|`bc46da4ff3f3a55b1c816d2709e1e3c9a826103bdad4702fa9533b32d564eb96`|
|第 1299 分钟分叉点|`37126e0471cc263df4231aae6d11cfced0ca93a2546665d437bad5535f644bf2`|
|第 1301 分钟规范交接世界点|`766f6891f1065412abf82094d7b00d58bfdbc4d9a7a569566f45df5ceefe6a4e`|

- **允许变更范围**：仅修改 `tools/eden_encounter_followup/` 及其测试，新增 `docs/P3_4B2C4E_R_*.md` 与 `reports/p34b2c4e-r/`。正式引擎、`4D-R` 及更早工具、历史凭证、原 `docs/P3_4B2C4E_*.md` 与 `reports/p34b2c4e/` 零修改。
- **共享一次性消费边界**：4E-R 与 4E 严格共用 `.aieden-encounter-followup-4e-v1` 私有目录与 `.consumed` 消费标记，严禁因版本修订获得第二次真实实验资格。旧审查摘要 `d27e41ea...` 在设计生成、发布门禁、清单构造、人工审批、运行时授权与只读复核中均强制拒收。

---

## 2. 锁生命周期与单持有者架构修复

原 `630a1bc` 在 `control.launch()` 进入 `exclusive(prefix)`（`fcntl.flock(..., LOCK_EX | LOCK_NB)`）后，于三处重复申请同一项目排他锁导致本机立即抛出 `BlockingIOError`：
1. 首次清单：`launch → manifest → build_design → verify_history → host_evidence_lock → exclusive`；
2. 逐笔守卫：`guard → manifest → build_design → verify_history / handoff → host_evidence_lock → exclusive`；
3. 历史交接：`launch → history.handoff(..., verify=False) → host_evidence_lock → exclusive`。

**4E-R 正式锁方案（`single_owner_project_lock_lease_v1`）**：

- **两阶段分离与单持有者租约**：
  1. **锁外离线准备阶段（`prepare_snapshot()`）**：在进入启动排他锁前，在 `offline()` 下完成耗时的隔离旧检出 `83d9d9b` 代码核验、历史证据核验、1301 重建、1304 首批冻结、7 项隐私探针与设计对象构造，输出不可变规范快照（准备期间各只读步骤顺序取锁并完整释放）。
  2. **持锁执行阶段（`with history.project_lock() as lease:`）**：整个启动区间（首次正式清单生成 → 交互终端人工审批 → 隐藏密钥输入 → 1301 历史交接 → 每批/每槽发前与收后 `guard()` → 原子世界提交 → 终态封存 `proof`）由**唯一**外层 `project_lock()` 持有操作系统排他锁，并签发私有令牌绑定的 `ProjectLockLease`。
  3. **退出持锁后独立复验**：`launch()` 先退出 `project_lock()` 释放项目排他锁，再于 `offline()` 下调用 `verify()` 顺序重新取锁执行独立只读重放校验。
- **严禁降级与伪造**：
  - `ProjectLockLease.verify()` 每次强制核验：私有创建令牌、作用域存活态（退出 `with` 即失效）、当前进程 PID、文件描述符未关闭、锁文件路径匹配 `pilot_local.directory().with_suffix(".initialized")`、非符号链接、`fstat` 与 `lstat` 的 `(st_dev, st_ino)` 完全一致（防替换锁文件）以及 `prefix.unchanged()`。
  - 禁止全局布尔标记、禁止 `locked=True` 参数、禁止捕获 `BlockingIOError` 后继续运行。
- **逐笔守卫真实重检与网络补丁边界**：
  - `manifest_under_lock(lease, snapshot)` 与 `guard()` 不再克隆 Git 仓库或重建整晚世界，但在当前已持有效 `lease` 上实时重检：北京日期 `today()`、`release()`（HEAD/工作树/白名单/已提交 `design.json`）、源码与协议摘要、`4D-R` 生产文件哈希、隐私底线及本机历史证据与 4D-R 9 事件账本库存（`verify_host_evidence_under_lock(lease)`），与 `snapshot` 逐项比对一致且绝非自身比较。
  - `offline()` 与 `guarded()`/`readonly()` 严格仅包裹历史只读核验与 1299→1301 回放窗口，在进入受控传输回调前 cleanly 退出；项目排他锁与引擎世界写锁职责严格独立，绝不在世界写锁内等待模型。

---

## 3. 请求上限修订（12 次）与不变预算参数

|参数|4E 原候选值（已拒收）|4E-R 正式候选值|说明|
|---|---:|---:|---|
|单次实验分支|1|1|不变|
|模型请求总上限（`MAX_DISPATCHES`）|10|**12**|按请求人数计次（三人同批计 3 次），单一常量派生|
|每场实际发言上限|4|4|不变，12 次可覆盖 1304→1305→1306→4 轮公开会话（`1+1+2+2+2+2+2=12`）|
|阶段峰价估算额度（`LIMIT`）|240,000 微元|**240,000 微元**|不变|
|历史累计峰价估算（`PAST`）|287,623 微元|287,623 微元|4D-R 前 `286,681` + 4D-R 结算 `942`|
|开始前估算余额|712,377 微元|712,377 微元|距项目与北京当日各 `1,000,000` 微元上限|
|满额占用后估算余额|472,377 微元|472,377 微元|`conservative_estimate_v1`，`verified_upper_bound = null`，`hard_bound_verified = false`|

- 保留 10 次配置作为仅限离线的反事实回归对照（证明同一 4 轮夹具在 10 次上限下于 1309 已提交后、1310 双人批前按 `dispatch_cap` 截断且新会话双向指标为 `null`）；新默认 12 次上限下自然完整执行 7 批 12 次请求并结算至 1860。12 次仅为上限，无需凑满；用尽 12 次后第 13 次必拒，剩余不足整批人数时整批不发。

---

## 4. 保持不变的科学研究设计、隐私与停机规则

- **完全继承 4E 科学设计**：原三人住宅（`A01`、`A02`、`A03`）、主观察人对 `A02`/`A03`、`seed = 1`、`TARGET`、`fixed`、`M`、`REUNION` 关闭、观察窗 `[1302, 1860)` 与 1860 结算边界、1301 规范世界点与 1304 首个待答边界锚点（仅 `A02`、7 项、`3,796` 字节、`8,616` 输入估计、`19,280` 微元、第 4 项 `seek A01`、无 `effects`、不暗示 `A03` 位置）全部零改动。
- **主次终点、记忆可见性、隐私边界与解释边界**：与 `docs/P3_4B2C4E_PROTOCOL.md` 完全一致（主终点区分瞬时与持续相遇，已确认相遇不因后续截断丢失；独立追踪 `A02`/`A03` 的 1300 告别记忆；三人授权范围；私聊范围发前 `scope_truncated`；4D-R 7 项隐私探针；旧 B 维持 `recovered_unsealed`、`original_seal_status = missing`、`original_seal_verified = false`、`official_replay_passed = false`；零重试、零续跑、零补样；所有异常释放项目锁并保留消费标记）。
