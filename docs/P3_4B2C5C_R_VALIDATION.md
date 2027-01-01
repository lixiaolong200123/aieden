# P3.4B-2C-5C-R · 离线复验记录

[协议与校验映射](P3_4B2C5C_R_PROTOCOL.md) · [总摘要](../reports/p34b2c5c-r/summary.json) · [旧版阻断记录](../reports/p34b2c5c/summary.json)

源码绑定为 `edf393979c5a4463e05bb353ebba5a405675c580`。发布提交仅增加本次文档和脱敏报告，最终 SHA 由 Git 记录，在交付消息列出，避免报告自引用。

## 迁移与保全

[锚点](../reports/p34b2c5c-r/anchor.json) · [两套绑定与前后库存](../reports/p34b2c5c-r/migration.json) · [专项反例](../reports/p34b2c5c-r/counterexamples.json)

| 项目 | SHA-256 |
|---|---|
| 历史 4D-R 与单字段重建 | `1e56c7b30e06e081e4ab976090d4711ed40394f2525390716d246e63349db20c` |
| 当前实测 4D-R | `0eb67a3828f2560a230d860374eee09fd13495b2d5ea2e65ab2d9e5c1f9e0ea4` |
| 历史 evidence_binding | `7b80f98a4273be2aaaf9911d711ea17f6aa31f687082809575a64fa5394e6cd8` |
| 当前 evidence_binding | `1e48ebfcf2e35536e2c5e6e5585c41561648d914ed2ce334b2ba54dacc9f0526` |
| 5C-R/001 政策 | `734c648a880b99c87ffb24cd9c1b1d43be1eaaf189bcee51ae27a310fe487a97` |

原版在第 598 行独立复现 Conflict。只有指定 ctime 差异进入内存历史视图。历史 B 原封存仍缺失，未通过官方回放。没有新增封存或更新消费标记。

## 分阶段回归

[逐节点双列对照](../reports/p34b2c5c-r/regression.json) · [受影响回归](../reports/p34b2c5c-r/related.json) · [隐私与合成用例](../reports/p34b2c5c-r/fixtures_and_privacy.json)

| 固定版本 | 原版通过 / 库存阻断 | 迁移路径通过 |
|---|---|---|
| 5A · b88c81d | 6 / 3 | 9/9 |
| 5B · c36a9c2 | 5 / 3 | 8/8 |
| 5C · 802ccb5 | 6 / 2 | 8/8 |

5A 原测试使用 HTTPX 默认代理配置，本轮在进程级白名单环境内运行。5B、5C 另有虚拟 SOCKS 代理隔离测试。原版失败节点含各自双进程回放，均在同一个历史检查阻断。固定检出仅补充只读原件路径和禁网环境，迁移列另接入独立校验器。原版 5C 保持 BLOCKED。

## 业务复核与解释

[边界与门禁](../reports/p34b2c5c-r/gate_comparison.json) · [请求与选项绑定](../reports/p34b2c5c-r/menu_binding_proof.json) · [380 格及两条交叉表](../reports/p34b2c5c-r/matrix_380.json) · [差异](../reports/p34b2c5c-r/comparison.json) · [两进程、故障与费用](../reports/p34b2c5c-r/rollback_and_cost.json)

- 4E-R 最后真实封存于 1860，历史 1 次请求、18 次提交、1304 的 A02 选择 3。延长时域在 1860 业务等价，至 1980 两段共处 51 分钟，零模型决策，双方告别记忆留存。
- 2100 无原生调度，2104 首次评估。2105 原生双人批的 5B 门禁以 whisper_option_out_of_scope 整批拒发，回滚至 `22479019e4845e7174f6f14e6474189a4bd7252d265afb3d43299f3e708cee0f`。5C 仅允许非会话菜单中的私聊意向。
- 批次 `4fd77da283e1b585a74f462d25ad57addfecf0f1c7e4ae6ee8e2d30b2875242d`。A01 19 项 4718 字节，A02 20 项 5500 字节，新旧正文逐字节相同。陈浩可对林远 talk、invite、whisper，可对周言 seek、knock。1300 告别进入陈浩最终离线请求，不能推断模型使用过记忆。周言未入模。
- 仅 A01、仅 A02、双方私聊分别 19、18、1 格，全部先于 resolve 和 propose 停止并整批回滚。其余 342 格由原生引擎结算至 2105，零异常、零原生冲突。seek、knock 各 19 格无差异，均有 1 格随对方私聊停止，18 格分别启动寻找或敲门入队。寻找不代表找到，入队不代表会话成立。
- 380 格逐项差异为 0。归一化摘要 `a8c1a7721473c1234e6cc8fc8e48a410983258b9989834bc84f5031b83b79ca9`。两进程业务摘要 `b2ed3e27e9c8eda741ea378328c8ca86f3e6dac1809bd9d5ba8390e9ffb68c62`。逆序、重复、故障、半批错误、去钩子和跨格复位均按 5C 原断言复验。新增包装仅包含迁移证明和验证信息。
- 科学状态 **not_run**。组合数不可解释为偏好或概率。真实请求、真实密钥读取、新费用、新预留均为 0，authorized=false、dispatch=false。累计峰价估算 289567 微元，剩余估算 710433 微元。49064 微元仅作未来两人首批离线参考，供应商未实扣本轮费用，该值无可信上界保证。未运行 2106、5D、模型或余额接口。

## 独立复验

在仓库根目录逐条、串行使用下列入口。默认只读状态每次重新核实原件，完整核验需等待多轮原生重放。report 首次发布时使用独立临时目录，recheck 重新运行全部门禁并逐文件核对已发布报告。

```sh
.venv/bin/python -B tools/eden_whisper_recovery/review.py
.venv/bin/python -B tools/eden_whisper_recovery/review.py verify
.venv/bin/python -B tools/eden_whisper_recovery/review.py fixtures
.venv/bin/python -B tools/eden_whisper_recovery/review.py history
.venv/bin/python -B tools/eden_whisper_recovery/review.py matrix
.venv/bin/python -B tools/eden_whisper_recovery/review.py related
.venv/bin/python -B tools/eden_whisper_recovery/review.py report
.venv/bin/python -B tools/eden_whisper_recovery/review.py recheck
```

## 工程结论与已知失败

**5C-R 工程 PASS**。5C-R 专项 39/39，原 5C 合成与隐私 32/32（其中包含一组 4D-R 七项探针，7/7），13 个引擎文件与三组相关工具 382/382。无关键节点跳过。原件、目录与标记前后清单摘要均为 `9ab2f5628f24c4271528fb7354876fa6cf0678235a7f466aff68cf737055d0c0`。Ruff、格式、差异空白、历史文件保护和公开报告敏感模式扫描通过。

单列 test_people.py 在 802ccb5 固定检出实际收集 50 项，48 通过、2 失败。旧报告的 59 项分母未复现。本轮不改上述测试或旧版本限制，两项均未计入 382 项通过数。

| 失败节点 | 本轮观察 |
|---|---|
| test_mock_and_seal[B] | 临时模拟 B 在 advance 内进入文件保护检查，p33br_audit.py 第 28 行拒绝，未走到测试后续封存篡改断言。 |
| test_wrong_source_or_missing_evidence | 第二段期望 FileNotFoundError，实际先由 p34b2b/history.py 第 73 行的旧版源文件哈希校验抛出 Conflict，未到达缺失文件断言。 |
