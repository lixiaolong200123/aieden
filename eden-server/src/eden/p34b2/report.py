from ..p34a_route import ACTORS
from ..p34b1.report import analysis as earlier


def overlaps(events, trace):
    pending = {
        e["key"]: e
        for e in events
        if e["kind"] == "proposal"
        and e["activity"] == "talk"
        and e["status"] == "pending"
    }
    accepted = {
        (e["key"], e["minute"])
        for e in events
        if e["kind"] == "proposal" and e["status"] == "accepted"
    }
    opened = {
        (e["key"], e["minute"])
        for e in events
        if e["kind"] == "conversation" and e["reason"] == "opened"
    }
    out = []
    for row in trace:
        t = row["minute"]
        for b in row["blocks"]:
            k = b["key"]
            if k not in pending:
                continue
            p = pending[k]
            j = b["busy"][0]
            q = pending.get(j)
            ok = bool(
                q
                and b["busy"] == [j, j]
                and b["actions"] == ["accept", "accept"]
                and (p["sender"], p["receiver"], p["minute"])
                == (q["receiver"], q["sender"], q["minute"])
                and {(k, t), (j, t)} <= accepted
                and (j, t) in opened
                and (k, t) not in opened
                and any(
                    e["kind"] == "execution"
                    and e["minute"] == t
                    and e.get("key") == k
                    and e["status"] == "blocked"
                    for e in events
                )
            )
            out.append(
                {
                    "minute": t,
                    "blocked": k,
                    "opened": j if ok else None,
                    "reason": "双向重叠" if ok else "原因未知",
                }
            )
    return out


def analysis(b):
    result = earlier(b)
    for group in result["分组"].values():
        group["face_nodes"] = group.pop("F")
    trace = b["record"]["inner"]
    choices = [
        {k: r[k] for k in ("minute", "actor", "choice", "peer", "life", "options")}
        for r in b["record"]["decisions"]
        if r["adopted"] and r["route"] == "social"
    ]
    result["选择轨迹"] = choices
    result["阻断证据"] = overlaps(b["events"], trace)
    result["状态范围_饱和分钟_取整掩盖分钟"] = {
        a: p["stats"] for a, p in trace[-1]["people"].items()
    }
    result["经历"] = [
        {
            "minute": x["minute"],
            "speech": x["speech"],
            "people": {
                a: {
                    "pre": p["pre"]["values"],
                    "post": p["post"]["values"],
                    "display": p["pre"]["display"],
                    "exchange": p["exchange"],
                }
                for a, p in x["people"].items()
            },
        }
        for x in trace
        if x["speech"] or any(y["minute"] == x["minute"] for y in choices)
    ]
    result["执行"] = [
        e
        for e in b["events"]
        if e["kind"] in ("proposal", "execution", "conversation", "joined", "left")
    ]
    result["感知"] = {
        a: [x["minute"] for x in trace if x["people"][a]["fresh"]] for a in ACTORS
    }
    result["本人社交决策所见范围"] = {}
    for a in ACTORS:
        shown = [
            row["fields"]
            for x in trace
            for row in x["outbound"]
            if row["actor"] == a and row["fields"]
        ]
        result["本人社交决策所见范围"][a] = (
            {
                k: [min(v[k] for v in shown), max(v[k] for v in shown)]
                for k in shown[0]
                if k != "量表"
            }
            if shown
            else "NA"
        )
    result["反馈"] = (
        "已发生双向交流满足，按时序查看后续选择"
        if any(p["post"]["done"] for p in trace[-1]["people"].values())
        else "未触发双向交流满足"
    )
    return result
