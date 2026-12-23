# HTTP v1

前缀 `http://127.0.0.1:8000/api/v1`。服务根路径下的 `/docs` 和 `/openapi.json` 提供交互文档与机器契约。JSON 请求体使用严格类型。默认 200，创建世界和存档返回 201。Snapshot 与 [WebSocket 全量消息](../shared/examples/WORLD_SNAPSHOT.json) 相同。

|方法|相对路径|参数与响应|
|---|---|---|
|GET|/health|返回 `{"status":"ok"}`|
|POST|/world/create|无参，新 run，返回 Snapshot|
|GET|/world/state|Snapshot|
|GET|/world/time|absolute_minute、day、hour、minute、speed、status|
|POST|/simulation/start|ready → running，Snapshot|
|POST|/simulation/pause|running → paused，Snapshot|
|POST|/simulation/resume|paused → running，Snapshot|
|POST|/simulation/step|推进配置步长，到终点截断，Snapshot|
|POST|/simulation/advance|`{"minutes":30}` 正整数，不可越过终点，Snapshot|
|POST|/simulation/speed|`{"speed":4}` 大于 0 且不超过 1440，Snapshot|
|GET|/residents|Person 数组，含 resident_id、name、physical|
|GET|/residents/{resident_id}|一个 Person|
|GET|/rooms|Room 数组，含邻接、房主、占用和资源编号|
|GET|/rooms/{room_id}|一个 Room|
|GET|/resources|Resource 数组，含 holders 和每人起止分钟|
|GET|/events|Record 数组，按序号升序。可选 run_id 默认当前，start/end 为绝对分钟闭区间，offset 默认 0，limit 默认 100 范围 1–1000|
|POST|/snapshots|无参，返回 snapshot_id、run_id、minute、sequence、created_at|
|GET|/snapshots|可选 run_id，默认全部，按插入倒序返回存档元数据数组|
|POST|/snapshots/{snapshot_id}/restore|编号或 latest，新运行 Snapshot，继承原状态|

```bash
base=http://127.0.0.1:8000/api/v1
curl -X POST "$base/world/create"
curl -X POST "$base/simulation/advance" -H 'Content-Type: application/json' -d '{"minutes":60}'
curl "$base/events?start=420&end=480&offset=0&limit=20"
curl -X POST "$base/snapshots"
curl -X POST "$base/snapshots/latest/restore"
```

错误示例 `{"code":"EDEN_409","detail":"当前状态不允许该操作"}`。404 表示对象或路由不存在，409 表示状态、权限或版本冲突，422 表示请求参数错误，503 表示存储不可用。无世界时先 create。每个运行只有一个实时任务，重复 start 返回 409。

## 仅开发模式

复制 configs 并将副本 simulation.yaml 的 server.debug 改为 true，执行 `python -m eden --config 副本目录 serve`。进入新世界后依次调用下列 POST，均返回 Snapshot。使用同一 actors 数组提交同时竞争者，容量不足的结果查 events。

|路径|请求体|
|---|---|
|/debug/move|`{"actors":["A01","A02"],"room":"LIVING_ROOM"}`|
|/simulation/step|无|
|/debug/resource/acquire|`{"actors":["A01","A02"],"resource":"TV","duration":5}`|
|/debug/resource/release|`{"actor":"A01","resource":"TV"}`，actor 须换成实际持有者|

调试路由共用同一引擎，无越权入口。观察和控制服务未实现身份认证，仅用于可信本机环境。

## P2 运行与隐私

执行 `python -m eden init --life` 后启动 serve 可载入自主生活世界。普通 create 创建 P1 世界。调试路由每次请求即时生效，多个 HTTP 请求不合批。生活模式拒绝这些命令，使用内部批次入口。latest 仅查当前运行，跨实验请给出快照 ID。提供者待定期间仍可暂停，存档返回 409。居民详情的 energy 和 hunger 为固定兼容值。events 只读公开序列，snapshots 只列元数据。
