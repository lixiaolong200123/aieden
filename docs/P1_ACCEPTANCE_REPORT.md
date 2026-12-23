# P1 验收报告

2026-12-23，macOS arm64，CPython 3.11.18。最终 45 项 pytest 通过，0 失败，0 跳过，用时 4.19 秒。一个 Starlette TestClient 对 httpx 的弃用警告。Ruff 检查通过，TypeScript 严格模式通过。测试与验收均无真实模型调用，DeepSeek 0 次，模型费用 0 元。配置拒绝启用 LLM，pytest 另拦截 socket.connect 和 connect_ex。网络验收仅使用本机回环。

## 复验命令

```bash
source .venv/bin/activate
python -m eden --config configs validate
python -m eden init
python -m eden snapshot list
python -m eden restore --snapshot-id latest
python scripts/contracts.py
python -m pytest -q
ruff check eden-server scripts
tsc --noEmit --strict shared/world.ts
python scripts/acceptance.py
```

本机 TypeScript 通过 node 调用缓存中的 tsc。验收脚本为每次执行新建独立配置目录，并以 `python -m eden --config <目录>` 分别执行 init、simulate --days 7 --seed 1、simulate --days 30 --seed 1、simulate --days 100 --seed 1 和 restore --snapshot-id 指定编号。最终记录见 [原始统计](p1-results.json)，本机数据库位于 `data/p1-ajxv7jn7/experiment.db` 和 `network.db`。

## 实验一至三及扩展运行

每组均为 12 名居民、17 个房间、5 类资源。创建时各自在自己的卧室。测试场景每日从卧室到客厅，同批申请电视，持有 5 分钟后自动释放，全员返回卧室。该负载只验证规则执行与稳定性。

|运行|累计虚拟分钟|终点绝对分钟|实耗秒|总事件|业务事件|完成移动|资源申请|冲突|到期释放|快照|一致性错误|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|初始化|0|420|0.1037|2|0|0|0|0|0|1|0|
|7 日|10080|10500|0.3784|710|518|168|84|77|7|168|0|
|30 日|43200|43620|1.3983|3033|2220|720|360|330|30|720|0|
|100 日|144000|144420|4.5407|10103|7400|2400|1200|1100|100|2400|0|

实耗为 perf_counter 单次计时，包含子进程启动、场景和 SQLite 写入。总事件取 events 行数，含控制记录。移动只计完成。默认每 60 分钟保存。30 天到 Day 31 07:00。检查失败会终止脚本，最终没有异常。

## 实验四 · 确定性与恢复

seed=1、相同 7 天配置和输入。连续运行与 3 日手动保存、独立 CLI 恢复、新引擎继续 4 日对比通过。分段耗时 0.4724 秒。父运行 222 条业务记录与子运行 296 条拼接，518 条逐项相等。按顺序比较 business，剔除 event_id、sequence_number、world_version 这些受管理命令影响的字段。最终状态只剔除 world_id、run_id、world_version、event_sequence，保留全部随机流、任务队列、时间、房间、占用和等待记录。单测还覆盖反转提交列表、不同种子的胜者差异、移动中恢复、资源到期、坏存档拒绝和事务失败回滚。

## 实验五 · HTTP 和 WebSocket

真实 Uvicorn 临时端口，14/14 HTTP 请求符合预期，包括无效推进返回 422，重复启动返回 409。两个并发连接依次收到相同的全量状态、移动开始、状态同步、移动完成、时间推进、时间同步。断开后实际运行时间继续前进。独立客户端重新连接收到 WORLD_SNAPSHOT 与 HEARTBEAT。慢连接队列替换、只读错误、默认关闭调试路由另由自动化测试覆盖。验收服务已停止。

## 实验六 · SQLite

实验主库共 6 个运行、14560 条事件、72 条居民记录、102 条房间记录、30 条资源记录、3458 份快照、6 条最新状态。integrity_check 返回 ok，foreign_key_check 无记录。父运行历史未覆盖。网络测试使用独立数据库，不计入上述汇总。

## 交付范围与限制

- 已完成离线内核、实时控制、存档、协议与 P1 测试。首轮生成契约时修复了递归 JSON 缺失定义。新增回归测试后修复了重复任务、存档缺少版本或必要字段的处理。
- 同时裁决以单条命令为界，分开的 HTTP 请求按到达顺序执行。房主须等待访客离开。等待者需主动重试。
- 单机同步 SQLite 写入，大批量 advance 会占用服务事件循环。未做公网鉴权或高负载吞吐测试。仅实测 macOS，Windows 和 Linux 未实机验证。
- 没有执行 Cocos 场景测试、真实模型调用或社会研究。P2 及后续能力见 [阶段状态](PROJECT_STATUS.md)。
