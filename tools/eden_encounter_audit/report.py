"""Render only the verified public projection. Fail closed for a different case."""

from eden.p34a_route import ROOT
from eden.pilot import require

NAME = {"A01": "林远", "A02": "陈浩", "A03": "周言"}
ROOM = {"LIVING_ROOM": "客厅", "GARDEN": "花园"}
ROLE = {"entrant": "进入", "present": "在场", "both": "同达", "unknown": "未知"}


def choice(r):
    n, k, p, g, _room = r["chosen"]
    return f"{n} {k}" + (" " + NAME[p] if p else "") + (" " + g if g else "")


def render(result):
    tracks = result["tracks"]
    b, g = tracks["B"], tracks["G1"]

    def decision(x, t):
        (r,) = [r for r in x["decisions"] if r["t"] == t]
        return r

    comp = {r["t"]: r for r in result["comparison"]}
    garden = [e for e in b["events"] if e["t"] == 1269]
    chen, zhou = garden
    living = [e for e in b["events"] if e["t"] == 1219]
    old = decision(g, 1219)
    now = decision(b, 1219)
    sources = {s["request"]["id"]: s["request"] for s in b["sources"]}
    earlier = sources[zhou["prior"]]
    remote = sources[living[0]["prior"]]
    (only,) = [v for v in earlier["menu"] if v[1] == "talk"]
    require(result["verified"] and comp[1219]["G1_equal_B"] and comp[1290]["M_equal_B"])
    require(
        all(
            e["block"] == "spent_face"
            and e["perceived"]
            and e["new_peer"]
            and e["trial"]["stop"] == "menu"
            and ["talk", e["target"]] in e["raw"]
            and not e["kept"]
            for e in garden
        )
    )
    require(
        chen["prior"] == now["id"]
        and living[1]["prior"] == earlier["id"]
        and now["chosen"][1] == "solitude"
        and old["chosen"][3] == "eat"
    )
    for track in tracks.values():
        require(
            all(
                s["source"] == ["ordinary"]
                and not s["left"]
                and not s["right"]
                and s["visibility"] == [[s["start"], s["end"], [True, True]]]
                for s in track["segments"]
            )
        )
        require(
            all(
                e["travel"] is None
                and not e["slot"]
                and e["perceived"]
                and e["self"]["talkable"]
                and not any(
                    e["self"][v]
                    for v in (
                        "cool",
                        "busy",
                        "must_leave",
                        "protected",
                        "pending",
                        "chat",
                    )
                )
                for e in track["events"]
            )
        )
        require(track["checks"] == [6] * 4 and not track["supplement"])
    require(
        only[2] == "A01"
        and earlier["chosen"][3] == "alone"
        and remote["chosen"][3] == "read"
    )
    require(not b["journeys"][0]["peers"] and all(b["arrivals"][0]["tests"].values()))
    extra = len([r for r in b["trials"] if r["t"] == chen["t"]])
    lines = [
        f"""# P3.4B-2C-1 · 自然相遇与主动交谈审计

**花园重逢时，两个人都看见了对方，都没有合法的主动交谈菜单。** 第 {chen["t"]} 分钟，陈浩抵达，周言正在独处。双方均出现 new_peer，陈浩还有 free_start。两人各自生成了一个面向对方的 talk。固定窗口 {chen["filter"]["window"]} 已被各自先前的面对面菜单占用，Windows.filter 分别返回 spent_face。两次过滤都发生在请求生成之前。

- **陈浩**在客厅 {now["t"]} 的 {now["id"]} 收到 {living[0]["picks"][0]} 号交谈，目标是周言。他选择 {choice(now)}，实际开始独处。该次展示后窗口转为 face。
- **周言**在 {earlier["t"]} 的 {earlier["id"]} 已得到面向{NAME[only[2]]}的 {only[0]} 号交谈。她选择 {choice(earlier)}，改为花园独处。窗口按本人和时段记账，换成交谈对象陈浩也受限。她在客厅和花园都没得到此次选择。
- 陈浩在 {remote["t"]} 的 {remote["id"]} 只消耗了远程机会，选择 {choice(remote)}。fixed 允许 remote 后再展示面对面菜单。这解释了两人在客厅的差别。

**首要限制是窗口。** 在 B 的四个已结算方向中，只有陈浩在客厅有真实选择。没有发现绑定、编号或投递错误。该次个人选择只解释该次未发起。其余方向不能推断社交意愿，没有收到提议也不能算拒绝。

**局部试算。** 花园分别放开本人本次面对面检查，陈浩和周言各增加一个目标候选，各需一笔新决定，均无原请求可复用。若在这一边界同时允许两个方向，按同刻同人去重上限为 {extra} 笔。候选可达，选择、送达及交谈结果未知。

**唯一建议，供总设计师审查。** 仅评估在同一窗口内按无序人对识别分离后的独立重逢段。只在双方清醒且合法互见、此前确有结算分离、原决定优先且其余限制全部满足时，允许每方向最多一次。保留冷却、拒绝、忙碌和必须离开等限制，同段不轮询，同窗每对至多补一次重逢，瞬时路过不单独重开。段标识只在引擎内部短期保存，避免向模型泄露行踪或他人选择。按 B 的两段计算仅涉及花园，最多增加 {extra} 笔。保留不交谈的自由，尚缺多个独立晚间的合法展示及后续响应样本。本次未实现该机制。

## 相遇与瞬时边界

三人、seed 1、420 至 1860，终点只结算。两轨迹共享 1135 前缀，按原检查点从 420 恢复，统计 [1155,1860)。A 只作封存和同输入核对。A01 林远，A02 陈浩，A03 周言。E 为轨迹内决策边界和方向序号，D 为从日初起的决定序号。表内时间均为世界分钟。

|轨迹、房间、区间|方向及角色|感知 / 触发|首次结果|真实 talk 编号 / 本人所选|前因|证据|首次延迟|
|---|---|---|---|---|---|---|---|"""
    ]
    for label in ("B", "G1"):
        x = tracks[label]
        src = {s["request"]["id"]: s["request"] for s in x["sources"]}
        for e in x["events"]:
            i = e["segment"]
            if i is None:
                interval = f"{e['t']} 瞬时"
                role = "未归段"
                delay = "不计"
            else:
                s = x["segments"][i]
                if e["t"] != s["start"]:
                    continue
                interval = f"[{s['start']},{s['end']}) · {s['end'] - s['start']} 分钟"
                (dr,) = [v for v in s["directions"] if v["actor"] == e["actor"]]
                role = ROLE[dr["role"]]
                delay = dr["delay"] if dr["delay"] is not None else "未投递"
            prior = src[e["prior"]]
            action = (
                f"{e['picks'][0]} / {choice(src[e['request']])}"
                if e["picks"]
                else "无 / 无决定"
            )
            lines.append(
                f"|{label} {ROOM[e['room']]} {interval}|{NAME[e['actor']]}→{NAME[e['target']]} · {role}|{'是' if e['perceived'] else '否'} / {'+'.join(e['filter']['triggers'])}|{e['block']}|{action}|{prior['t']} {prior['id']}|{e['id']}|{delay}|"
            )
    lines.append(f"""
各段来自普通移动完成。已结算分钟按清醒、静止、同房合并，逐方向用 visible 和本人局部代号复核。所有段内全程互见，无左右截断。林远与另两人各为 0 段、0 分钟。三人同室按唯一居民累计人分钟。

G1 与 B 在 {old["t"]} 的最终请求正文摘要相等，菜单同序。G1 陈浩选 {choice(old)}，当刻离开客厅去厨房餐厅，下一分钟进食。周言的方向独立过滤。两人这次仅在决定前相见，G1 的一次真实展示计入选择率，不能归给后来周言进入的客厅段。两轨迹有共同前缀且同输入出现不同回答，不能据此归因记忆效果。

### 事件顺序与窗口证据

1. 移动完成后记录同室和感知，再进入生活边界。下表的 seen 是社交层 prepare 前后值，区别于个人亲见记忆。普通活动由 social.Batch.prepare 运行，eat/rest 走并行保护分支。此处无人受保护。双方可交谈，无忙碌、冷却、必须离开、待处理提议或会话。可用性由状态复核，不表示每条路径都执行了这些检查。
2. 按动作和目标核对 extra，随后才检查窗口。fixed 下 open 可用，remote 只保留面对面，face 阻止再次接触。Windows.resolve 在有上下文和有效选择时按合法菜单调用 commit。选择非交谈也会占用。陈浩在客厅通过过滤后，prepare 额外提供 quiet、solitude，extend 将它们并入生活选项，故独处也是合法选择。
3. 只有调度出的上下文才进入路由。按最终正文的展示编号、逆排列、局部 peer、动作绑定和已采用选择逐项检查。历史真实请求由原账本与检查点验证，回放只采用封存结果。
4. 同刻全部回答收齐后才执行动作。两段内部无新决策事件。离场前仍互见，seen 未新增，不生成新菜单，离场不多计一分钟。

|轨迹、时点、证据|本人→目标|活动→提交后|seen 前→后|原始→保留 talk 数|窗口前→后|首因或投递|副本结果|
|---|---|---|---|---|---|---|---|""")
    for label, x in sorted(tracks.items()):
        for e in x["events"]:
            w = e.get("filter")
            trial = e["trial"]
            stop = trial["stop"]
            if stop == "menu":
                note = f"仅构造 #{trial['picks'][0]}，新增 {trial['additional']}"
            elif isinstance(stop, list):
                note = "仅补触发仍 " + ",".join(stop)
            else:
                note = "原菜单一致"
            peers = "→".join(",".join(v) or "∅" for v in e["seen"])
            raw = (
                "→".join(
                    str(e[k].count(["talk", e["target"]])) for k in ("raw", "kept")
                )
                if w
                else "未运行"
            )
            state = w["before"] + "→" + w["after"] if w else "未过滤"
            lines.append(
                f"|{label} {e['t']} {e['id']}|{e['actor']}→{e['target']}|{e['self']['activity']}→{e['post'][0]}|{peers}|{raw}|{state}|{e['block']}|{note}|"
            )
    (j,) = b["journeys"]
    m = comp[1290]["M"]
    lines.append(f"""
每次试算从相同边界前副本开始，先原样重建菜单及摘要或验证无决定。仅在本人副本将 face 检查替换为 fixed 的 remote 状态，保留远程封锁和所有非社交选项。离场的副本仅模拟一次新相见触发，未放开窗口。未发出、未选取、未推进分叉。跨边界的互斥副本不能相加。尤其客厅若有不同选择，花园是否再遇就未知。

### 行踪与到达复核

B 周言 {j["minute"]} 选择寻找陈浩，线索年龄 {comp[j["minute"]]["M"]["age"]} 分钟。{j["arrival"]} 到达空的厨房餐厅，陈浩在阳台阅读。周言随即出发，{j["arrival"] + 1} 回花园阅读。到达时无同室目标，不能生成面向陈浩的 talk。该次移动有效，未满 10 分钟，目的地、静止、版本和计划首项均通过。无原决定，也无 spent_face 与 new_peer 的组合证据。未补充决定。过时行踪是独立问题，后来的普通偶遇不计寻找命中。

只有日程复核选中 seek 或带 attempt 的移动，并实际出发时，track 才登记 day.travel。两轨迹的普通相遇均无登记，时效、计划版本、首项与房间检查对这些移动均未执行。1219 陈浩已有普通决定，周言和花园双方虽有 spent_face 与 new_peer，也不能仅凭过滤结果进入 arrivals。各六次日程复核均已展示并提交，均未与相遇重合。

1290 林远在 A-M 与 B 的最终正文摘要相等。A-M 选 {m["pick"]} {m["choice"]} {NAME[m["peer"]]}，B 选 {choice(decision(b, 1290))}。A 的动作未执行。

## 分母、行为与账本

|轨迹|段覆盖|方向覆盖|双向均覆盖|有 talk 的决定 / 全部模型决定|发起选择率|旧口径带交谈决定|对分钟|同室 / 独处 / 移动 / 清醒人分钟|
|---|---|---|---|---|---|---|---|---|""")
    for label, x in sorted(tracks.items()):
        c = x["coverage"]
        p = x["people"]
        lines.append(
            f"|{label}|{c['segment']}|{c['direction']}|{c['both']}|{x['offered']}/{x['requests']}|{x['selection']}|{x['legacy']}|{sum(v[1] for v in x['pairs'].values())}|{p['同室']} / {p['独处']} / {p['移动']} / {x['awake']}|"
        )
    lines.append("""
段覆盖为至少一向收到直接 talk 的段数除以全部已结算段数，双向均覆盖要求同段两向都有。方向按段和方向去重。发起选择率按唯一已采用模型决定去重，多目标仍是一笔。角色按本人所在角色的已覆盖方向数除以该角色方向数。

|轨迹|林远进入 / 在场|陈浩进入 / 在场|周言进入 / 在场|
|---|---|---|---|""")
    for label, x in sorted(tracks.items()):
        lines.append(
            "|"
            + label
            + "|"
            + "|".join(
                v["entrant"] + " / " + v["present"]
                for v in (x["coverage"]["roles"][a] for a in NAME)
            )
            + "|"
        )
    lines.append("""
|动作|G1 候选 / 选择|B 候选 / 选择|
|---|---|---|""")
    for k in sorted(b["options"]):
        lines.append(
            "|"
            + k
            + "|"
            + "|".join(" / ".join(map(str, x["options"][k])) for x in (g, b))
            + "|"
        )
    for label, x in sorted(tracks.items()):
        y = x["outcomes"]
        lines.append(
            f"\n{label} 无效 {x['invalid']}，提交前失败 {y['failed_before_submit']}，提议 {y['submitted']}，送达 {y['delivered']}，接受 / 拒绝 / 沉默 / 撤回 / 超时 {y['accept']} / {y['decline']} / {y['silent']} / {y['withdrawn']} / {y['expired']}，建会 {y['opened']}，发言 {y['speech']}，同一会话双方均发言 {y['both']}。回应率 {y['response_rate']}，拒绝率 {y['refusal_rate']}。"
        )
    costs = result["history_costs"]
    lines.append(f"""
历史峰价账本按微元核算。A {costs["A"][0]} 笔、{costs["A"][1]}，B {costs["B"][0]} 笔、{costs["B"][1]}，项目累计 {result["project_microyuan"]}。供应商实扣未核实。本轮真实模型出站 {result["outbound"]}，新增费用 {result["new_microyuan"]} 微元。

[结构化汇总](../reports/p34b2c1/summary.json) · [复验方式与限制](P3_4B2C1_VALIDATION_REPORT.md)

停留在 P3.4B-2C-1，等待总设计师审查。""")
    return "\n".join(lines) + "\n"


def publish(result, output):
    text = render(result)
    folder = ROOT / "reports/p34b2c1"
    folder.mkdir(exist_ok=True)
    (folder / "summary.json").write_text(output)
    (ROOT / "docs/P3_4B2C1_ENCOUNTER_AUDIT.md").write_text(text)
