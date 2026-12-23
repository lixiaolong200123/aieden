# WebSocket 1.0

`ws://127.0.0.1:8000/ws/v1/world` 只读 JSON 文本。先创建世界，否则以 1013 关闭。结构见 [Schema](../shared/schemas/world.json)、[TypeScript](../shared/world.ts) 与 [六个完整例子](../shared/examples/)。

所有消息包含 protocol_version、message_type、sequence、world_version、run_id、branch_id、simulation_minute、payload。sequence 是本运行最后提交的事件序号，world_version 为对应版本，simulation_minute 以 Day 1 零点为原点。

|消息|处理|
|---|---|
|WORLD_SNAPSHOT|覆盖展示状态和游标，payload 有 world_id、time 和按 ID 索引的居民、房间、资源|
|WORLD_EVENT|每个提交记录一条，外层 event_type，payload 为完整 Record。actor_id、target_id、location_id 位于 Record，事件专属字段在 Record.payload|
|SIMULATION_STATUS|非时间推进命令后的 Time，反映暂停、速度等|
|TIME_SYNC|step 或 advance 后的 Time，校正播放进度|
|HEARTBEAT|空闲默认 10 秒，携带 Time|
|ERROR|发送写入消息时返回 READ_ONLY 和 detail|

移动开始从原房间移除 actor，读取 from_room、to_room 和 duration_minutes。完成事件按 target_id 加入目标房间。RESOURCE_ACQUIRED 将 actor 加入 target_id 资源的 holders，起点为事件分钟，截止为内层 release_at。RESOURCE_RELEASED 同时移除持有者和起止记录。失败事件不更新占位。人格、依恋、随机流、运行队列和授权表不进入展示快照。观察者能看到全屋物理状态。

在同一 run 内只对 WORLD_EVENT 要求序号加一。其他非快照消息复用最新序号。首连、切换运行、恢复、发送队列超限时用快照重置。单连接待发送上限默认为 128 条。出现缺口、运行变化且没有快照或连接断开时关闭旧连接，退避重连并从首次快照继续。也可调用 GET /api/v1/world/state。历史分析用 HTTP events 补读。收到未知协议版本应停止消费并提示升级。

Cocos Creator 3.8 Web Desktop 接入见 [客户端说明](../eden-client/README.md)。动画完成不回写世界。
