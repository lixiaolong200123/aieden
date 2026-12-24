# WebSocket 1.0

`ws://127.0.0.1:8000/ws/v1/world` 只读 JSON 文本。先创建世界，否则以 1013 关闭。结构见 [Schema](../shared/schemas/world.json)、[TypeScript](../shared/world.ts) 与 [六个完整例子](../shared/examples/)。

所有消息包含 protocol_version、message_type、sequence、world_version、run_id、branch_id、simulation_minute、payload。sequence 是本运行最后提交的事件序号，world_version 为对应版本，simulation_minute 以 Day 1 零点为原点。

|消息|处理|
|---|---|
|WORLD_SNAPSHOT|覆盖展示状态和游标，payload 有 world_id、time 和按 ID 索引的居民、房间、资源|
|WORLD_EVENT|每条公开记录一条，外层 event_type，payload 为公开投影 Record。actor_id、target_id、location_id 位于 Record，事件专属字段在 Record.payload|
|SIMULATION_STATUS|非时间推进命令后的 Time，反映暂停、速度等|
|TIME_SYNC|step 或 advance 后的 Time，校正播放进度|
|HEARTBEAT|空闲默认 10 秒，携带 Time|
|ERROR|发送写入消息时返回 READ_ONLY 和 detail|

移动开始从原房间移除 actor，读取 from_room、to_room 和 duration_minutes。完成事件按 target_id 加入目标房间。RESOURCE_ACQUIRED 将 actor 加入 target_id 资源的 holders，起点为事件分钟，截止为内层 release_at。RESOURCE_RELEASED 同时移除持有者和起止记录。失败事件不更新占位。人格、依恋、随机流、运行队列和授权表不进入展示快照。观察者可见全屋位置和外显动作。为兼容 v1，公开 physical.energy 固定为 1.0，hunger 固定为 0.0，二者不可用于分析真实需求。

在同一 run 内只对 WORLD_EVENT 要求序号加一。其他非快照消息复用最新序号。首连、切换运行、恢复、发送队列超限时用快照重置。单连接待发送上限默认为 128 条。出现缺口、运行变化且没有快照或连接断开时关闭旧连接，退避重连并从首次快照继续。也可调用 GET /api/v1/world/state。历史分析用 HTTP events 补读。收到未知协议版本应停止消费并提示升级。

Cocos Creator 3.8 Web Desktop 接入见 [客户端说明](../eden-client/README.md)。动画完成不回写世界。

## P2 活动增量

见 [完整阅读中断样例](../shared/examples/activity/reading.json)。按 WORLD_EVENT.payload.actor_id 定位居民，内层 payload.activity 是外显动作。ACTIVITY_STARTED 将 current_activity 设为对应值，ACTIVITY_INTERRUPTED 和 ACTIVITY_ENDED 置回 idle，elapsed 是本段已执行分钟。移动开始置 move，完成置 idle。按序执行同一分钟多条消息，最后用 TIME_SYNC 或 SIMULATION_STATUS 替换 time。

私有日志拥有独立 ordinal，不消耗公开 sequence。HTTP events 与 WS 使用同一字段白名单，许可控制记录隐藏双方及地点。计划、选择原因、经历来源均不公开。观察端不向居民提供数据。

## P2.3 外显活动

协议仍为 1.0。[两条实际事件流](../shared/examples/activity/social.json) 分别来自共同散步和交谈夹具。活动枚举新增 walk 和 talk，复用 ACTIVITY_STARTED、ACTIVITY_INTERRUPTED 与 ACTIVITY_ENDED。共同用餐和共读仍用 eat、read。每个居民独立收发外显状态。公开交谈与私语的外观相同，不能从消息中获取会话 ID、名单、内容、来源或主题。无新增私有消息类型，普通客户端无权读取本地案例文件、存档或 private_log。

按已有增量规则依次处理同分钟的多条事件。重连、恢复、慢连接丢帧后使用完整 WORLD_SNAPSHOT 重置游标。HTTP events 和 WS 共用 public_record 投影，未执行选项、邀请、答复、私人事实和分析指标不占公开序号。

## P3.2 内部边界

HTTP 和 WebSocket v1 的字段、白名单和序号语义不变。紧凑请求、短编号映射、私人经历、回放源与微元账本只留在本机，均无公开读取接口。提供者错误返回受控原因，原异常文本不进入观察消息。预算中止时没有部分批次可供广播。

本机 fixture 接收 system、contract、item_fields、data 四个字段。data.options 按动作分组，行首整数仅在当前派发内有效，第二项为条件。计划与选项中的 item 数组按 item_fields 排列。卧室用 home 或主人视角的局部引用表示。决策返回 pick，可选 text、recall、recall_query、listen、leave_after。计划返回 version 和 items 对象列表。身份、请求、执行和结算编号均由服务器管理。
