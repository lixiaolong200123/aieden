"""Serial dispatch through the existing Flash transport and adoption guard."""

import json
from itertools import groupby

from . import deepseek as ds
from .memory import compact
from .p33_scene import REF, A, B, C, data, inspect, prepare, preview, replay, show
from .pilot import Pilot, quote, require
from .projection import project


class Decision(Pilot):
    def __init__(self, stage, case, r, transport):
        self.stage = stage
        self.case = case
        self.request = r
        self.transport = transport
        self.decision_key = k = case["case_id"]
        self.details = {k: {}}
        self.quotes = {k: quote(r.body)}
        self.transports = []
        self.outbound = []
        self.stop = "派发前检查"

    def dispatch(self, key, request, world, context, kind, limits):
        c = self.case
        require(
            kind == "decide"
            and context.actor_id == A
            and set(world.residents) == {A, B, C}
            and world.current_time == context.minute == c["minute"]
            and world.seed == c["seed"]
            and world.run_id == request.run == self.request.run
            and key == self.decision_key
            and request.logical == self.request.logical
            and request.context == self.request.context
        )
        view = project(world, A, context, *limits, personal=True)
        body = show(ds.build(view, context), c["first"])
        require(
            view == request.view == self.request.view
            and compact(body) == compact(request.body) == compact(self.request.body)
        )
        self.stage.hold(c, quote(body), request.context)
        try:
            result = self.send(key, body)
            view.decode(context, result)
            self.pick = result["pick"]
            self.stop = "采纳待核对"
            return result
        finally:
            self.stage.unsent(key)


def snapshot(s):
    return {
        "minute": s.current_time,
        "activity": s.position(A).current_activity,
        "resources": sorted(k for k, v in s.resources.items() if A in v.holders),
    }


def sample(case, source):
    return dict(
        **case,
        source=source,
        refs=REF,
        attempted=False,
        valid=False,
        adopted=False,
        replay=None,
        action=None,
        target=None,
        activity=None,
        accepted=None,
        position=None,
        pick=None,
        fulfillment=None,
        visible=None,
        usage=None,
        usage_cost=None,
        latency_ms=None,
        missing="未运行",
    )


def account(db, rows):
    for r in db.execute("SELECT * FROM charges"):
        row = rows[r["attempt"]]
        row.update(
            attempted=r["status"] not in ("unsent", "reserved"),
            valid=bool(r["valid"]),
            state=r["status"],
            usage=json.loads(r["usage"] or "null"),
            usage_cost=r["cost"],
            confirmed=r["confirmed"],
            faults=r["faults"],
            reason=r["reason"],
            reserved=r["reserved"],
        )


def run(stage, folder, secret, transport):
    source = "模拟" if stage.policy.synthetic else "真实"
    rows = {c["case_id"]: sample(c, source) for c in stage.manifest["cases"]}
    stop = "清单结束"
    try:
        for _, group in groupby(stage.manifest["cases"], key=lambda x: x["block"]):
            block = list(group)
            previous = None
            if stage.report(sum(c["cost"] for c in block), slots=len(block))["blocked"]:
                stop = block[0]["block"] + " 块前余额不足或冻结"
                break
            for c in block:
                key = c["case_id"]
                row = rows[key]
                adapter = None
                try:
                    if c["round"] != 2:
                        cfg, e = prepare(folder / key, c)
                        minutes = []
                    elif len(e.state.social.pending) != 2:
                        row["missing"] = "未在重聚窗口形成双邀"
                        continue
                    r = preview(e)
                    d = data(r)
                    q = quote(r.body)
                    if c["round"] == 2:
                        require(
                            q["estimated_cost"] == c["branch_costs"][str(previous)]
                            and r.context == c["branch_contexts"][str(previous)]
                        )
                    row.update(
                        visible=inspect(c, r),
                        actual_quote=q,
                        context=r.context,
                        order=[REF[x["peer"]] for _, x in d["options"]["accept"]],
                        before=snapshot(e.state),
                    )
                    adapter = Decision(stage, c, r, transport)
                    e.gateway.adapter = adapter
                    adapter.secret = secret
                    try:
                        e.execute("step")
                    finally:
                        adapter.secret = None
                        e.gateway.adapter = None
                    require(
                        e.state.current_time == c["minute"]
                        and e.store.query(
                            "SELECT count(*) n FROM adoptions WHERE adopted_attempt_id=?",
                            (key,),
                        )[0]["n"]
                        == 1
                    )
                    previous = adapter.pick
                    ((action, o),) = [
                        (k, x)
                        for k, opts in d["options"].items()
                        for i, x in opts
                        if i == previous
                    ]
                    peer = REF.get(o.get("peer"))
                    item = o.get("item") or [None, None]
                    row.update(
                        adopted=True,
                        pick=previous,
                        action=action,
                        target=peer,
                        activity=o.get("activity", item[0]),
                        place=o.get("room", item[1]),
                        accepted=action == "accept",
                        after=snapshot(e.state),
                        position=row["order"].index(peer) + 1
                        if action == "accept"
                        else None,
                    )
                    adapter.stop = "履约或回放待核对"
                    minutes.append(c["minute"])
                    end = 550 if c["round"] == 1 else c["minute"] + 75
                    e.execute("advance", target=end)
                    events = [
                        json.loads(x["body"])["view"]
                        for x in e.store.query(
                            "SELECT body FROM private_log WHERE owner_id=? AND run_id=? AND minute>=? AND kind='episode' ORDER BY ordinal",
                            (A, e.state.run_id, c["minute"]),
                        )
                    ]
                    row.update(
                        end=snapshot(e.state),
                        events=events,
                        fulfillment=next(
                            (
                                x["outcome"]
                                for x in reversed(events)
                                if x.get("outcome")
                                and x.get("episode") == o.get("request")
                            ),
                            "无共同约定",
                        ),
                    )
                    require(e.state.current_time == end and not e.state.social.meetings)
                    row.update(replay=replay(cfg, e, c, minutes), missing=None)
                except (Exception, KeyboardInterrupt):  # noqa: BLE001 - suppress provider data
                    stop = key + " " + (adapter.stop if adapter else "场景校验失败")
                    row["missing"] = stop
                finally:
                    if adapter:
                        row.update(adapter.details[key])
                    account(stage.db, rows)
                    with stage.write() as db:
                        db.execute(
                            "INSERT OR REPLACE INTO results VALUES(?,?)",
                            (key, compact(row)),
                        )
                if row["missing"]:
                    break
            else:
                continue
            break
    finally:
        secret = None
    for row in rows.values():
        if row["missing"] == "未运行":
            row["missing"] = stop
    return list(rows.values()), stop
