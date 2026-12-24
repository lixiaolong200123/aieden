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
