# 项目状态 · P1 已验收

以本轮 P1 任务书为准。保留原始设计。单机 Python 3.11、Pydantic v2、SQLite JSON 快照、FastAPI、asyncio 与 WebSocket 已落地。已验证 12 人、17 空间、5 类资源、实时控制和 100 日离线运行。详见 [报告](P1_ACCEPTANCE_REPORT.md)。

## P2 可继承的接口

- `load(path)` 和 `Config.digest()` 提供配置校验、版本与摘要。居民数值仅供测试，未做行为校准。
- `Engine.state` 返回独立副本。`WorldState.position(actor)`、`visible_room(actor,room)`、`remaining(room)`、`can_enter(actor,room)` 供可信规则层使用。居民只接收过滤后的同室信息。
- `Engine.execute("grant", owner="A02", guest="A01")` 要求房主在自己的卧室，后续由真实授权结果触发。move、acquire、release 走相同入口。同时申请应先合并为一个 actors 批次。
- `Scheduler.add/cancel/pending/next/run`、`RandomManager.draw`、`world.check` 提供调度、裁决和校验。新逻辑应复用 Draft 与 Store.commit 事务边界。
- `execute("snapshot")`、`execute("restore", snapshot_id=...)`、`Store.history` 和 `Store.snapshots` 支持追踪与分支复验。HTTP v1 和 WS 1.0 仅供控制与观察。

下一阶段应先定义个人可见观察与授权来源，避免全局日志流入居民上下文。当前不含邀请流程、社会行为公式、关系初始化、记忆、自然语言对话、模型适配器、计费、真实 Cocos 场景或研究分析平台。未进入 P2。
