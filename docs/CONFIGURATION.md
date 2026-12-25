# P3.2 离线配置

在 configs/simulation.yaml 的 simulation.social 中设置 memory_chars（默认 1200 个 Unicode 字符）和 quotas（默认 [1,1,1,2,1]，对应明确查询、共同活动、重要变化、会话、其他近期经历）。可信本机可用 engine.recall(owner, peer, query="latest_shared_activity")。peer 为该主人名下的引用。另支持 recent_dialogue、commitments 和 recent，recent 可带 kind 和 outcome。commitments 只查询当前有效事项。无权限或无匹配返回空列表。提交 recall 和 recall_query 后，在下一次个人输入优先查询。

llm.enabled 必须为 false。provider 默认 mock。fixture 需要在 Engine 实例的 gateway.fixture 上绑定只接受紧凑 JSON 的本地函数，返回本次派发内构造的 Fixture(data, usage, delay, status)。usage 为合成输入、输出字节数，delay 以毫秒模拟延迟。status 支持 ok、timeout、unsent。replay 必须配置 source 为同一实验账本中指定的本地来源 run。来源不匹配直接停止。启动时的配置决定网关模式，恢复时请沿用原实验路径和预期模式。参考 [三路径完整样例](../eden-server/tests/test_p32_gateway.py)。

|llm 字段|默认值|含义|
|---|---|---|
|model / prompt / temperature|offline-1 / eden-32 / 0.0|纳入上下文摘要|
|request_chars / max_output|32000 / 4096|完整请求字符上限和模拟输出字节上界，缺上界禁用模拟计价发送|
|total / phase / daily|30000000 / 15000000 / 1000000|总额、正式阶段、虚拟日模拟微元|
|attempts / warning|300 / 0.8|每天尝试上限和预警比例，未发送的尝试也保留计数|
|concurrency / retries / timeout_ms|4 / 1 / 1000|并发、明确可恢复故障的额外重试次数和合成超时阈值|

fixture-v1 每千输入字节 250 微元、每千输出字节 750 微元。先合计再向上取整。输入上界为实际序列化 UTF-8 长度。预算日按实验起点每 1440 分钟划分。仅为测试数据，没有实际报价或付费授权。ledger.report() 可查累计预留、当前占用、未知笔数、结算和预警。余额不足时可在本机调整模拟上限、用相同库重新打开并重试同一命令。未知用量先核对，见[存储说明](DATABASE.md)。

## P3.2C 独立验证入口

普通 YAML 不新增实付字段。根目录激活虚拟环境，运行 `python -m eden deepseek-smoke --dry-run`。默认同为预演，使用全新临时库、随机合成凭据与内存传输。日志和报告均不包含请求头。不要开启 HTTP 调试或将凭据放入项目。合成输入上界 32768 仅用于故障演练。真实上界为空，当前显示“不可发送”。

P3.2D-0 在 CLI、预演、适配器和阶段预留处拒绝真实派发。即使补齐上界也不能开启。普通服务与预演不读取凭据。仅所有者主动使用 README 中的本地检查入口可验证格式。D-1 须单独审查和授权。故障即停，自动重试为零。

费率版本 flash-2026-12-24/V4.1-Flash-1214/exact-v1 固定请求和响应均为 deepseek-flash，空闲命中、未命中、输出为每百万 tokens 0.02、1、4 元，高峰为 0.04、2、8 元。北京非节假日工作日 09–12、14–18 点为高峰。未接入可信节假日表，默认按高价估算和预留。预留全未命中及 256 输出，按百分之一微元计价后逐笔向上取整。缺少两项缓存细分按全未命中单列，部分缺失或关系不一致冻结。总额 30 元，阶段及每日各 1 元，阶段最多 6 次，并发 1，80% 预警。实付阶段库固定为 `~/.eden/p32c/flash.sqlite3`，本轮不创建。

核账时停止发送，备份后按 attempt 联查 charges、transitions、侧库 attempts 和世界 adoptions。查看 status、reserved、cost、confirmed、reason。中止遗留 reserved 或 sent，或 unknown 时保留占用，向供应商另行核实。可信本机维护代码可用同一阶段库的 Stage.receipt(attempt, usage, model, late=True) 补录可验证用量，Stage.confirm(attempt, microyuan) 登记已核实的供应商扣款。重复回执无效，不能恢复执行动作。超预留保留告警并停止后续派发，交负责人审核。不得清账或以估算代替确认。模型不匹配须明确核账，旧记录缺少绑定时不自动结算。输入或输出越界、估算超额的冻结不会因确认费用而解除。详见[计数口径与恢复条件](P3_2D_0_OFFLINE_ACCEPTANCE_REPORT.md)。
