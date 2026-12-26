# Project Eden · P3.4A-3 邀请后的动作说明

**2026-12-26 两项真实实验均已完成，授权均已消费。** [真实实验复核](docs/P3_4A3_REAL_ANALYSIS.md) · [授权前审查报告](docs/P3_4A3_VALIDATION_REPORT.md) · [合成样例](reports/p34a3/sample.json)

A 共 8 次快照抽样，有无说明均为 3/4 撤回。B 完成一天，12 次决策中有 9 次当面机会，0 次主动发起，说明未获得暴露机会。两组回放一致，费用合计估算 0.016273 元，供应商尚未确认。保留私有目录与消费标记，不重启、不补发。

在仓库根目录离线核查。报告命令在各自私有目录生成分析。

```zsh
./scripts/run_p34a3_local.zsh --status
./scripts/run_p34a3_local.zsh --replay
./scripts/run_p34a3_local.zsh --report
```

离线验收使用 `./scripts/p34a3_acceptance.sh`。以下为旧阶段记录。

---

# Project Eden · P3.4A 三人自主社交

**2026-12-26 真实实验已结束，授权已消费。** 07:00 至次日 07:00，7 次真实请求全部有效、采纳且回放一致。林远、陈浩、周言分别有 2、2、3 次选择，6 次继续、1 次替换，无主动接触。按回执估算 0.016142 元，尚未经供应商账单确认。见[真实结果与验收报告](docs/P3_4A_VALIDATION_REPORT.md)。仓库内的[观察报告](reports/p34a/report.md)及[有向统计](reports/p34a/edges.csv)仅为离线模拟。

在 Mac 项目根目录只读复核，不再派发或补发。

```bash
./scripts/run_p34a_local.zsh --status
./scripts/run_p34a_local.zsh --report
./scripts/run_p34a_local.zsh --replay
```

真实账本及报告仅在账户主目录 `~/.eden-p34a-v1/`，消费标记为同级 `.eden-p34a-v1.consumed`。中断后只核查，不重启或补发。未启动真实运行时，报告及回放入口读取仓库离线证据。以下为历史说明，原有付费授权均已消费。

# Project Eden · P3.3B-R 受控恢复

**2026-12-26 真实实验已结束。** A、B 两批共 100 次尝试，99 笔有效采纳并回放，32/33 个完整块。第 48 笔永久缺失，费用按 454 微元估算，未重试。授权已消费，无下一笔。见[最终中文分析与审查报告](docs/P3_3BR_REAL_ANALYSIS.md)。

只读查看使用 `./scripts/run_p33br_local.zsh --status` 和 `./scripts/run_p33br_local.zsh --report`。本机合并明细位于 `~/.eden-p33br-v1/merged/`。请保留全部账本和标记。离线验收使用 `bash scripts/p33br_acceptance.sh`。[恢复模拟报告](reports/p33br/report.md)和[模拟合并数据](reports/p33br/merged_decisions.jsonl)仅供验证。真实报告由本机账本只读重算。

## P3.3B 居民决策波动与记忆效应

[真实实验分析](docs/P3_3B_REAL_ANALYSIS.md) · [离线验收报告](docs/P3_3B_VALIDATION_REPORT.md) · [模拟分析](reports/p33b/report.md) · [冻结清单](reports/p33b/manifest.json) · [逐块检查](reports/p33b/pair_checks.json)

**2026-12-25 原 A 批已停止。** 第 48 笔超时，费用未知，账本保持冻结。前 47 笔均采纳并通过回放，后 52 笔未发送，E6 与 E8 未执行。请保留全部账本和标记，禁止从原入口补发或续跑。

本机只读查询使用 `./scripts/run_p33b_local.zsh --status` 和 `./scripts/run_p33b_local.zsh --report`。仓库 reports/p33b 仅包含离线证据。全套离线验收用 `bash scripts/p33b_acceptance.sh`，单独预演用 `./scripts/run_p33b_local.zsh --dry-run`。

---

# Project Eden · P3.3 AI 居民社会行为实验

[验收与观察说明](docs/P3_3_VALIDATION_REPORT.md) · [离线报告](reports/p33/report.md) · [清单](reports/p33/manifest.json) · [逐块校验](reports/p33/pair_checks.json)

**2026-12-25 真实实验已结束，24 次授权已用完。** 24 项全部采纳并通过回放，10/10 块完整。按回执估算 0.044592 元，尚未核对供应商账单。真实观察摘要见验收报告。仓库 reports/p33 仅保存离线证据，历史 T1、T2 不计入本轮样本。

本机只使用以下只读命令。真实报告在 `~/.eden-p33-v1/report.md`。请保留新旧账本和同级初始化标记，禁止重建或补发。

```zsh
./scripts/run_p33_local.zsh --status
./scripts/run_p33_local.zsh --report
```

---

# Project Eden · P3.2D-1B 受控双请求验证

[详细验收报告](docs/P3_2D_1B_VALIDATION_REPORT.md) · [脱敏离线证据](reports/p32d1b/) · [模拟观察](reports/p32d1b/dry-run/report.md)

**2026-12-25 验收通过，已在 T2 停止。** 两次真实 HTTPS 请求均返回 HTTP 200。T1 验证了最小 JSON 协议，T2 中 A01 在第 422 分钟选择接受书房阅读邀请（`pick=14`）。世界采纳一次，9 条本地回放与原轨迹一致。尚未观察到赴约。

两笔共消耗 **1,607 Token**，请求延迟分别为 373.637 ms 和 306.412 ms。按执行时费率与回执用量估算合计 **0.003274 元**，两笔均未核对供应商账单。本轮两次授权已用完，未进入 T3。

### 复核与离线验收

本机查看已有真实结果只用以下只读命令。它不会读取密钥、建库或联网。请保留仓库外的 `~/.eden-flash-stage/` 及其独立初始化标记，不要重新启动付费流程。

```zsh
./scripts/run_p32d1b_local.zsh --status
```

原离线验收共 355 项测试通过，六轮历史回归的 10,085 条回放一致。仓库中的 [预检清单](reports/p32d1b/readiness.json) 记录联网前的状态，[模拟观察](reports/p32d1b/dry-run/report.md) 中的 `pick=18` 来自预设夹具。真实行为见[验收报告第 4 节](docs/P3_2D_1B_VALIDATION_REPORT.md#4-中文居民行为观察报告)。

在项目根使用已有 .venv 和本地基线 d189cd3 复跑全套离线验收，结果写入新的临时目录。

```zsh
bash scripts/p32d1b_acceptance.sh
```

仅需双请求模拟时可用 `./scripts/run_p32d1b_local.zsh --dry-run`。普通服务、批量仿真、历史验收及回放保持离线。以下为历史阶段记录。

## P3.2D-1A 离线验收

12 名陌生居民，17 个空间，5 类共享资源。P2 在 P1 基础上提供自主生活、个人观察、日计划、批量裁决、可恢复的单机世界、观察 API 与 Cocos 通信契约。离线场景仅验证工程行为，不能作为关系研究数据。普通服务、仿真和观察端保持离线。

## P3.2D-1A 核账与首次实验准备

[验收报告](docs/P3_2D_1A_OFFLINE_ACCEPTANCE_REPORT.md) · [五笔准备清单](reports/p32d1a/readiness.json)。根目录运行 `bash scripts/p32d1a_acceptance.sh`，在新临时目录复验。需要本地基线 fba8002 和现有 .venv。账单确认不清除技术异常。完整计费上界和响应名仍待核实，D-0 锁保持，当前授权 0 次。

## P3.2D-0 预演与复验

本阶段只允许离线运行。三人临时世界中，五个指定节点由 A01 使用内存 HTTP，其余决策及所有日计划走本地。环境变量、配置、启动服务和预演都不能授权付费。请在仓库根目录使用现有环境。

```zsh
source .venv/bin/activate
export PYTHONPATH="$PWD/eden-server/src"
env -u DEEPSEEK_API_KEY python -m eden deepseek-smoke --dry-run
env -u DEEPSEEK_API_KEY python -m pytest -q
env -u DEEPSEEK_API_KEY ruff check eden-server scripts
env -u DEEPSEEK_API_KEY python scripts/p32d0_acceptance.py --output-dir "$(mktemp -d)"
```

[D-0 验收报告](docs/P3_2D_0_OFFLINE_ACCEPTANCE_REPORT.md) · [逐轮对比](reports/p32d0/comparison.json) · [核账](docs/CONFIGURATION.md#p32c-独立验证入口) · [P3.2C 历史报告](docs/P3_2C_OFFLINE_ACCEPTANCE_REPORT.md)。请用新目录复验，历史世界缺少采用凭证时回放会停止。

### 仅供所有者主动在个人终端检查格式

在已激活上述环境的 macOS zsh 中运行。输入时不回显，临时变量随子 shell 退出消失。不要把内容粘贴到聊天、脚本或命令行参数中。

```zsh
(
  set +x
  unset DEEPSEEK_API_KEY eden_check_value
  read -rs 'eden_check_value?请隐藏输入本地凭据：' || exit 2
  printf '\n'
  DEEPSEEK_API_KEY="$eden_check_value" python -B -m eden deepseek-key-check
)
```

`python -m eden deepseek-key-check` 只读当前进程环境，未配置返回 2，格式不符合本地要求返回 1，本地格式通过返回 0。检查不联网，不验证余额、可用性或模型权限，也不会给后续 Codex 会话配置密钥。未来单独授权的实验需由所有者在个人终端重新输入。

## P3.2A / P3.2B 离线验收

根目录使用 Python 3.11 和已有依赖。验收脚本会阻断外连，在独立临时库中跑受控案例和六次仿真。不要用 -O 关闭断言。

```bash
source .venv/bin/activate
export PYTHONPATH="$PWD/eden-server/src"
python -m pytest -q
ruff check eden-server scripts
python scripts/contracts.py
git diff --exit-code -- shared
python scripts/p32ab_acceptance.py --output-dir reports/p32ab
```

[验收报告](docs/P3_2AB_ACCEPTANCE_REPORT.md) · [统计](docs/p32ab-results.json) · [脱敏案例](docs/p32ab-cases.json) · [配置与离线适配](docs/CONFIGURATION.md)。本轮只支持 mock、fixture 和显式本地 replay。世界库旁的 `*.gateway.sqlite3` 保存私有请求、响应和模拟账本，须与世界库配套保管。请使用新实验路径，勿提交本地库。

## P3.1 社会记忆与认知

使用 Python 3.11 和本地 Mock。以下命令在仓库根目录运行，验收使用临时 SQLite 并拦截网络连接。

```bash
source .venv/bin/activate
export PYTHONPATH="$PWD/eden-server/src"
python -m pytest -q
python scripts/p31_acceptance.py --output-dir reports/p31
```

[验收报告](docs/P3_1_ACCEPTANCE_REPORT.md) · [六次实验](docs/p31-results.json) · [脱敏轨迹](docs/p31-cases.json)。social.memory_chars 默认限制个人经历摘要为 1,200 个 Unicode 字符。个人经历和审计均留在服务端，观察协议仍是 v1。旧存档请保留，v4 应在独立实验库运行。历史验收脚本请始终指定新的输出目录，复现 P2.3 数值需使用对应提交。

## 社交实验与 P2.3 历史材料

在根目录激活 Python 3.11 环境后运行。默认使用独立临时 SQLite，退出后清理。social 仅显式启用。simulate、life、普通 init 和 HTTP create 均不会开启社交。无需模型密钥。

```bash
source .venv/bin/activate
python -m eden social --days 7 --seed 1
python -m eden social --days 30 --seed 1
python scripts/social_acceptance.py --output-dir /tmp/eden-review
python scripts/social_cases.py --output-dir /tmp/eden-review --example-dir /tmp/eden-review/examples
python -m pytest -q
```

前两条仿真打印 JSON，可加 --trace 指定 A01 公开业务轨迹路径。--db 仅用于指定新的实验文件，避免复用旧库。两个脚本在指定目录写同名结果文件，默认写 docs 和 shared/examples/activity。案例导出需要测试依赖。参见 [验收报告](docs/P2_3_ACCEPTANCE_REPORT.md)、[机器统计](docs/p2-3-results.json)、[受控案例](docs/p2-3-cases.json)。

configs/simulation.yaml 中的 social.windows 用零点后的分钟数指定每日评估时段起点，每段最多一次，空列表关闭主动机会。reply_minutes、counter_limit、cooldown、turns 控制答复期限、反提议上限、重复邀请冷却和发言上限。habit_seed 和 schedule_seed 为空时各自使用实验 seed 派生。可在 configs/residents.yaml 单个居民条目中与 identity 同级设置 habit 为 work 或 chore。固定习惯抽样种子时保持配置条目顺序不变。

## 居民自主生活

在仓库根目录激活 Python 3.11 环境后执行以下命令。life 默认使用独立临时数据库，结束后输出 JSON 统计并清理临时库。显式传入 --db 会在指定库追加新运行。

```bash
source .venv/bin/activate
python -m eden life --days 7 --seed 1
python -m eden life --days 30 --seed 1 --db data/life.db --trace data/A01.jsonl
python scripts/life_acceptance.py
```

验收脚本在临时目录执行六次仿真，禁止 socket 外连，重建 [原始统计](docs/p2-results.json) 和 [A01 七日记录](docs/p2-A01.jsonl)。查看 [P2 验收报告](docs/P2_1_P2_2_ACCEPTANCE_REPORT.md)。要在观察端看生活模式，用 `python -m eden init --life` 新建运行，再运行 serve 并调用 start。普通 init、HTTP create 和 simulate 继续使用 P1 模式。v4 读取器会拒绝旧 v1、v2、v3 存档，旧数据保持原样。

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
python -m eden restore --source-run RUN_ID --snapshot-id latest
python -m pytest -q
python scripts/contracts.py
python scripts/acceptance.py
```

将 RUN_ID 换成列表中的运行编号。也可直接用 `python -m eden restore --snapshot-id SNAPSHOT_ID`。CLI 无活动世界，单独指定 latest 会报错。默认配置目录可用环境变量 EDEN_CONFIG 设置，命令行优先。数据库路径相对启动目录。simulate 会覆盖本次运行的天数和种子，保存实际配置。完整验收会在 data/p1-* 下新建约 160 MiB 的独立数据并临时绑定本机随机端口。测试无需密钥。

## 常见问题

- 时间不动时查 status。ready 用 start，paused 用 resume，finished 需要新建世界或恢复较早存档。手动 step 和 advance 可以在暂停时使用。
- 只有时钟事件时，检查是否在使用 serve。普通 init 模式不会自动执行生活计划。可通过 [API 调试说明](docs/API.md) 手动发起移动。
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
│   │   ├── life.py  decisions.py  metrics.py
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
