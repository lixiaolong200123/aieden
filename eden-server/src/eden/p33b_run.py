"""Only the displayed integer crosses back from the model."""

import json
from itertools import groupby

import httpx

from . import deepseek as ds
from . import pilot
from .memory import compact
from .p33_run import Decision, account, sample, snapshot
from .p33_scene import REF, A, B, C, data, engine, preview, trace
from .p33b_scene import check, install, prepare, transform
from .pilot import offline, quote, require
from .projection import project


class Choice(Decision):
    def dispatch(self, key, request, world, context, kind, limits):
        c = self.case
        require(
            kind == "decide"
            and context.actor_id == A
            and set(world.residents) == {A, B, C}
            and world.current_time == context.minute == c["minute"]
            and world.seed == 1
            and world.run_id == request.run == self.request.run
            and key == self.decision_key
            and request.logical == self.request.logical
            and request.context == self.request.context == c["context"]
        )
        view = project(world, A, context, *limits, personal=True)
        body, mapping = transform(ds.build(view, context), c)
        require(
            view == request.view == self.request.view
            and view.semantic == c["engine_context"]
            and compact(body) == compact(request.body) == compact(self.request.body)
            and mapping == c["mapping"] == check(c, request)[0]
        )
        self.stage.hold(c, quote(body), request.context)
        try:
            displayed = self.send(key, body)["pick"]
            original = mapping[str(displayed)]
            self.details[key].update(
                display_pick=displayed, pick=original, execution=request.execution
            )
            reply = {"pick": original}
            view.decode(context, reply)
            self.stop = "采纳待核对"
            return reply
        finally:
            self.stage.unsent(key)


def replay(cfg, e, c):
    def deny(*args):
        raise AssertionError

    with offline():
        cfg = cfg.model_copy(deep=True)
        cfg.llm.provider = "replay"
        cfg.llm.source = e.state.run_id
        r = install(cfg, engine(cfg, c), c)
        r.planner.plan_day = r.decider.decide = deny
        r.execute("create")
        r.execute("social")
        r.execute("advance", target=c["minute"] - 1)
        r.gateway.smoke_replay = True
        r.execute("step")
        r.gateway.smoke_replay = False
        r.execute("advance", target=e.state.current_time)
        expected = trace(e)
        require(expected == trace(r))
        return expected


def unit(row, c, folder, stage, secret, transport):
    key = c["case_id"]
    cfg, e = prepare(folder / key, c)
    r = preview(e)
    mapping, detail, _, _ = check(c, r)
    require(
        quote(r.body) == c["quote"]
        and mapping == c["mapping"]
        and r.context == c["context"]
    )
    row.update(visible=detail["history"], before=snapshot(e.state))
    adapter = Choice(stage, c, r, transport)
    e.gateway.adapter = adapter
    adapter.secret = secret
    try:
        try:
            e.execute("step")
        finally:
            adapter.secret = None
            e.gateway.adapter = None
            row.update(adapter.details[key])
        require(
            e.state.current_time == c["minute"]
            and e.store.query(
                "SELECT count(*) n FROM adoptions WHERE adopted_attempt_id=? AND context=?",
                (key, c["context"]),
            )[0]["n"]
            == 1
        )
        ((action, o),) = [
            (k, x)
            for k, opts in data(r)["options"].items()
            for i, x in opts
            if i == row["display_pick"]
        ]
        peer = REF.get(o.get("peer"))
        item = o.get("item") or [None, None]
        accept = action == "accept"
        row.update(
            adopted=True,
            action=action,
            target=peer,
            activity=o.get("activity", item[0]),
            place=o.get("room", item[1]),
            accepted=accept,
            after=snapshot(e.state),
            position=c["order"].index(peer) + 1 if accept else None,
        )
        adapter.stop = "履约或回放待核对"
        end = c["minute"] + 75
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
                    if x.get("outcome") and x.get("episode") == o.get("request")
                ),
                "无共同约定",
            ),
        )
        require(e.state.current_time == end and not e.state.social.meetings)
        row.update(replay=replay(cfg, e, c), missing=None)
    finally:
        if row["missing"]:
            row["missing"] = adapter.stop


def run(stage, folder, secret, transport):
    source = "模拟" if stage.policy.synthetic else "真实"
    rows = {
        c["case_id"]: sample(c, source) | {"display_pick": None}
        for c in stage.manifest["cases"]
    }
    stop = "清单结束"
    for block, items in groupby(stage.manifest["cases"], lambda c: c["block"]):
        cases = list(items)
        cost = getattr(stage, "amount", lambda c: c["cost"])
        budget = stage.report(sum(map(cost, cases)), slots=len(cases))
        if budget["blocked"]:
            stop = block + " 块前停止 " + ",".join(budget["block_reasons"])
            break
        for c in cases:
            key = c["case_id"]
            row = rows[key]
            row["missing"] = "场景校验失败"
            try:
                unit(row, c, folder, stage, secret, transport)
            except (Exception, KeyboardInterrupt):  # noqa: BLE001 - never expose supplier data
                stop = key + " " + row["missing"].removeprefix(key + " ")
            account(stage.db, rows)
            with stage.write() as db:
                db.execute("INSERT INTO results VALUES(?,?)", (key, compact(row)))
            if row["missing"]:
                break
        else:
            continue
        break
    for row in rows.values():
        if row["missing"] == "未运行":
            row["missing"] = stop
    return list(rows.values()), stop


def fixture(strategy):
    def handler(req):
        d = json.loads(json.loads(req.content)["messages"][1]["content"])
        opts = d["options"]
        rows = opts["accept"]
        first = rows[0][0]
        stay = opts["continue"][0][0]
        peer = next(
            (x["peer"] for x in d["episodes"] if x.get("outcome") == "completed"), None
        )
        pick = {
            "A02": next(i for i, o in rows if REF[o["peer"]] == B),
            "首行": first,
            "小号": min(i for i, _ in rows),
            "共读": next((i for i, o in rows if o["activity"] == "read"), stay),
            "继续": stay,
            "经历": next((i for i, o in rows if o["peer"] == peer), stay),
            "人格": first
            if d["self"]["personality"]["extraversion"] in (0.8, "外向性较高")
            else stay,
        }[strategy]
        packet = pilot.synthetic(req).json()
        packet["choices"][0]["message"]["content"] = compact({"pick": pick})
        return httpx.Response(200, json=packet)

    return httpx.MockTransport(handler)
