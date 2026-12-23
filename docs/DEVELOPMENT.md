# 开发指南

从仓库根按 [README](../README.md) 安装测试依赖。项目使用 src 布局。按职责修改以下模块。

|位置|职责|
|---|---|
|configs、config.py、models.py|实验输入、交叉校验、共享实体|
|core.py|时钟、优先队列、随机流，不访问网络|
|world.py、engine.py|初始状态、命令执行副本、领域规则、提交和锁|
|persistence.py|SQL、版本校验、历史查询|
|api.py、protocol.py|实时任务、HTTP、WS、只读展示投影|
|__main__.py、scenario.py|命令行和独立测试行为|
|scripts、shared、eden-client|契约生成、验收、独立客户端与 Cocos 指引|

## 增加动作或事件

1. 先规定输入类型、授权范围和失败语义。新增可调参数放 YAML 与 Config，变更存档格式同步版本和兼容测试。
2. 在 Engine.execute 分派命令，用 Draft 操作副本。未来事件通过 tasks.add 分配唯一序号，更新 task_sequence，在 finish 分派，补充 check 的一一对应关系。禁止把外部请求直接赋给 WorldState。
3. 成功与实际冲突通过 emit 记录。控制事件设 control=True。私有字段禁止进入公开 Record，新增私有数据先设计独立存储及投影。业务排序不得依赖请求完成时间、UUID 或系统时间。
4. 用 pytest 补充失败原子性、并发、存档中断、同种子和可见性用例。运行 `python scripts/contracts.py` 更新共享文件，审阅变更，执行 `python -m pytest -q`，最后执行 `python scripts/acceptance.py`。验收脚本使用 assert，请勿加 -O。

## 离线调用示例

```python
from eden.config import load
from eden.engine import Engine
from eden.world import check

e = Engine(load())
e.execute("create")
e.execute("move", actors=["A01", "A02"], room="LIVING_ROOM")
e.execute("advance", target=421)
events = e.execute("acquire", actors=["A02", "A01"], resource="TV", duration=5)
e.execute("snapshot")
check(e.state)
print([r.event_type for r in events])
```

离线可用 `exercise(engine, days)` 从每日场景边界继续，配置总时长需包含恢复后的天数。任意分钟存档的已有任务由 advance 继续处理。外部场景指令不存入未来队列。
