# Project Eden · P1 离线仿真

12 名陌生居民，17 个空间，5 类共享资源。P1 提供可恢复的单机世界、观察 API 与 Cocos 通信契约。离线场景仅验证工程行为，不能作为关系研究数据。没有模型客户端、付费入口或图形场景。

## 快速启动

在仓库根目录执行。当前工作区已建好 Python 3.11 环境，macOS 可直接执行以下命令。

```bash
source .venv/bin/activate
python -m eden validate
python -m eden init
python -m eden serve
```

新机器请先安装 Python 3.11。macOS / Linux 可执行

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -e "./eden-server[test]"
```

Windows PowerShell 可执行

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e "./eden-server[test]"
python -m eden init
python -m eden serve
```

打开 [交互文档](http://127.0.0.1:8000/docs)，用 Try it out → Execute 调用 `GET /api/v1/world/state`，然后调用 `POST /api/v1/simulation/start`，查看 `GET /api/v1/world/time`。另开已激活环境的终端运行 `python scripts/ws_client.py --count 5`。Ctrl+C 停服。服务启动会读取最近创建的运行，`init` 每次新建独立运行。空库也可以先启动服务再调用 `POST /api/v1/world/create`。

## 离线实验与复验

```bash
python -m eden --config configs validate
python -m eden simulate --days 7 --seed 1
python -m eden simulate --days 30 --seed 1
python -m eden simulate --days 100 --seed 1
python -m eden snapshot list
python -m eden restore --snapshot-id latest
python -m pytest -q
python scripts/contracts.py
python scripts/acceptance.py
```

将 `latest` 换成列表中的 snapshot_id 可指定历史快照。默认配置目录可用环境变量 EDEN_CONFIG 设置，命令行优先。数据库路径相对启动目录。simulate 会覆盖本次运行的天数和种子，保存实际配置。完整验收会在 data/p1-* 下新建约 160 MiB 的独立数据并临时绑定本机随机端口。测试无需密钥。

## 常见问题

- 时间不动时查 status。ready 用 start，paused 用 resume，finished 需要新建世界或恢复较早存档。手动 step 和 advance 可以在暂停时使用。
- 只有时钟事件时，检查是否在使用 serve。服务不会自动执行离线测试动作。可通过 [API 调试说明](docs/API.md) 手动发起移动。
- 端口冲突时修改 configs/simulation.yaml 的 server.port，同步修改客户端 URL。仅支持单进程服务，不要让多个服务共同推进同一运行。
- 配置报错时检查三份 YAML、ID 与人口数量。历史运行沿用旧配置，新配置需新建世界。不要把 data 目录公开给普通客户端。

## 工程目录

```text
Project-Eden/
├── Eden_V1_Design.md
├── README.md  .gitignore  .env.example  pytest.ini
├── configs/  simulation.yaml  world.yaml  residents.yaml
├── eden-server/
│   ├── pyproject.toml
│   ├── src/eden/
│   │   ├── __init__.py  __main__.py  config.py  models.py
│   │   ├── core.py  world.py  engine.py  persistence.py
│   │   └── api.py  protocol.py  scenario.py
│   └── tests/  conftest.py  test_world.py  test_api.py
├── eden-client/README.md
├── shared/
│   ├── world.ts  schemas/world.json
│   └── examples/  WORLD_SNAPSHOT.json  WORLD_EVENT.json  TIME_SYNC.json
│                  SIMULATION_STATUS.json  ERROR.json  HEARTBEAT.json
├── scripts/  contracts.py  ws_client.py  acceptance.py
├── docs/  ARCHITECTURE.md  API.md  PROTOCOL.md  DATABASE.md
│          DEVELOPMENT.md  PROJECT_STATUS.md  P1_ACCEPTANCE_REPORT.md
│          p1-results.json
└── data/  本机运行数据，忽略提交
```

参阅 [验收报告](docs/P1_ACCEPTANCE_REPORT.md)、[架构](docs/ARCHITECTURE.md)、[数据库](docs/DATABASE.md)、[客户端](eden-client/README.md)、[开发指南](docs/DEVELOPMENT.md) 和 [项目状态](docs/PROJECT_STATUS.md)。
