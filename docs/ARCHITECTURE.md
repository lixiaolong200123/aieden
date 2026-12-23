# P1 架构

```mermaid
flowchart TD
  YAML[三份 YAML] --> C[Config 校验与摘要]
  C --> E[Engine 单写入者]
  CLI[CLI / 离线场景] --> E
  REST[HTTP 控制命令] --> A[Controller]
  T[asyncio 单一计时任务] --> A
  A --> E
  E --> D[Draft 工作副本]
  D --> K[SimulationClock / Scheduler / RandomManager]
  D --> W[WorldState 不变量检查]
  W --> S[Store SQLite 事务]
  S -->|提交成功| P[替换内存状态]
  P --> V[展示投影与已提交事件]
  V --> H[HTTP 响应]
  V --> Q[各连接独立有界队列]
  Q --> WS[WebSocket 观察者]
```

核心仅依赖数据模型与本地存储，FastAPI 只在 serve 时导入。Engine.execute 持有进程内锁，创建副本并校验命令，在副本上执行动作和收集事件。世界检查或数据库事务失败时丢弃副本。读取 engine.state 得到深拷贝。API 的同步命令段没有 await，通知入队后每个连接自行发送。SQLite 版本检查拒绝陈旧写入。

## 时间与调度

Day 1 零点为 0，默认从 420 累计 43200 分钟到 Day 31 07:00。REALTIME 由 Controller.run 使用单调现实时间累计分钟，1 倍每秒推进 1 分钟，暂停无自动推进。手动 step 使用 tick_minutes。HEADLESS 直接执行显式命令，跳到目标、到期事件、午夜、自动存档四者中最近的时间。客户端只在相邻状态之间插值，服务不等待动画。结束后保留终点状态，仍可存档。

任务堆按分钟、优先级、入队序号升序。同分钟先到期释放，再完成移动，然后换日、结束判定、存档。任务 q 序号与已提交记录 e 序号分开。每分钟处理上限来自配置，超过即回滚。init、schedule、space、resource、test 五条流用 seed 和流名分别初始化，当前只有空间与资源裁决消耗随机数。UUID 只作运行标识。

## 空间与公平

一次 move 走一条边。卧室只接客厅，公共区全互连。出发即离开原房间、释放资源、预占目的地，下一分钟到达。remaining 扣除在途预占。访客需房主在场并 grant，访客在途或仍在房内时房主暂不能离开。房主离开清除授权。visible_room 只允许读取本人所在房间。观察者可查看全局位置，不能将观察端数据用作居民输入。

同一 actors 列表构成同步批次。先验证整批，再按稳定 ID 排列后用独立随机流洗牌。资源按首次失败时间稳定排序，较早者优先，同等待时间保留抽签顺序。重试须重新申请，成功或离开清除等待时间。空间直接抽签。失败者保留位置，记录 ROOM_FULL 或 RESOURCE_CONFLICT。不同命令按提交顺序串行处理。
