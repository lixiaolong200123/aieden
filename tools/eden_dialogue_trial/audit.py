"""Compute outcomes exclusively from committed private records in the disposable store."""

from types import SimpleNamespace

from eden.decisions import reference
from eden.deepseek import strict
from eden.memory import MemoryStore, local
from eden.pilot import require
from eden.projection import digest
from eden.social import verify_relay_source

from .branch import actors


def direction(event, actor, u, entries, key, t, turn):
    other = next(a for a in actors if a != actor)
    require(
        event["key"] == key == u["key"]
        and set(event["members"]) == set(actors)
        and len(event["members"]) == 2
        and event["speaker"] == actor
        and not u["private"]
        and u["target"] == other
        and u["turn"] == turn
    )
    require(
        event["receivers"] == u["receivers"]
        and event["listeners"] == [other]
        and event["form"] == u["form"] in ("bye", "say", "relay", "share")
    )
    require(
        sorted(entries) == sorted([actor, *u["receivers"]])
        and other in entries
        and len(set(u["receivers"])) == len(u["receivers"])
    )
    for a, d in entries.items():
        v = d["view"]
        role = "speaker" if a == actor else "listener" if a == other else "bystander"
        require(
            d["source"] == event["id"]
            and d["key"] == key
            and v["minute"] == t
            and v["episode"] == local(a, key)
            and v["role"] == role
            and v["channel"] == "public"
            and v["content"] == u["content"]
            and v["peer"] == reference(a, other if a == actor else actor)
        )
        require(v["kind"] == ("speech" if a == actor else "heard"))
        if a != actor:
            require(
                v["knowledge"] == ("reported" if u["form"] == "relay" else "direct")
            )
    return actor


def endpoint(lines, status, forms):
    if status != "complete":
        return None
    return {x["sent"] for x in lines if x.get("form") in forms} == set(actors)


def summarize(lines, status):
    speech = [x for x in lines if x.get("sent")]
    greetings = [x for x in speech if x.get("template") == "greeting"]

    def following(row):
        return next(
            (y for y in lines if y["minute"] > row["minute"] and y["choices"]), None
        )

    opportunities = [
        following(x)
        for x in greetings
        if following(x) and x["sent"] != following(x)["before"]
    ]
    passes = [following(x) for x in lines if x.get("passed")]
    return {
        "status": status,
        "strict": endpoint(lines, status, {"say", "share", "relay", "bye"}),
        "ordinary": endpoint(lines, status, {"say", "share"}),
        "directions": [x["sent"] for x in speech],
        "greeting_followup": [
            sum(bool(x.get("sent")) for x in opportunities),
            len(opportunities),
        ],
        "questions": [
            sum(x.get("template") == "question" for x in speech),
            sum(
                any(v[1] == "question" for v in m.values())
                for x in lines
                for m in x["menus"].values()
            ),
        ],
        "after_pass": [
            sum(bool(x and x.get("sent")) for x in passes),
            sum(bool(x) for x in passes),
        ],
        "timeline": lines,
    }


class Audit:
    def __init__(self):
        self.memory = []
        self.turn = 0
        self.previous = actors[1]

    def commit(self, row, day, packet, key):
        s = day.e._state
        t = row["minute"]
        log = [
            (x["ordinal"], x["owner_id"], x["kind"], strict(x["body"]))
            for x in day.e.store.private_history(s.run_id)
            if x["minute"] == t
        ]
        row["before"] = self.previous
        self.previous = row["speaker"]
        row["selected"] = {a: row["menus"][a][n][0] for a, n in row["choices"].items()}
        row["passed"] = row["selected"].get(row["before"]) == "pass" and bool(
            row["speaker"]
        )
        row["end"] = [
            v["reason"] for _, _, k, v in log if k == "conversation" and v["key"] == key
        ]
        row["memory"] = []
        row["links"] = {
            a: [v[:2] for v in b.values()] for a, (_, _, b) in packet.items()
        }
        row["interaction"] = {
            a: [
                len(day.g.people[a].spoke),
                len(day.g.people[a].heard),
                len(day.g.people[a].done),
            ]
            for a in actors
        }
        retrieved = row.pop("_retrieved")
        row["blocked"] = row["closing"][0] if row["closing"] else None
        row["projection"] = {}
        row["last"] = {}
        for a in actors:
            other = next(x for x in actors if x != a)
            peer = reference(a, other)
            relation = day.book.lookup(a, peer, t + 1, "M")
            row["last"][a] = [
                relation.get("last_interaction"),
                relation.get("bilateral_chats"),
            ]
        store = MemoryStore(day.e.store, s)
        for a, (r, _, links) in packet.items():
            payload = strict(r.body["messages"][1]["content"])
            require(a in retrieved)
            row["projection"][a] = [
                len(retrieved[a]),
                len(payload["episodes"]),
                payload.get("truncated"),
                [p.get("bilateral_chats") for p in payload.get("people", [])],
            ]
            for old in self.memory:
                seq, owner, v, report = old
                if owner != a or "next" in report:
                    continue
                require(v["minute"] < t)
                shown = [
                    w for w in payload["episodes"] if w.get("episode") == v["episode"]
                ]
                report["next"] = {
                    "minute": t,
                    "retrieved": any(
                        x.get("episode") == v["episode"]
                        and (
                            (x["minute"] == v["minute"] and x["kind"] == v["kind"])
                            or any(
                                line[0] == v["minute"]
                                and len(line) == 4
                                and line[3] == v.get("content")
                                and line[1]
                                == ("self" if v["kind"] == "speech" else v["peer"])
                                for line in x.get("earlier", [])
                            )
                        )
                        for x in retrieved[a]
                    ),
                    "episode": any(
                        w["minute"] == v["minute"]
                        and w["kind"] == v["kind"]
                        and w.get("content") == v.get("content")
                        for w in shown
                    ),
                    "earlier": any(
                        any(
                            line[0] == v["minute"]
                            and len(line) == 4
                            and line[3] == v.get("content")
                            and line[1]
                            == ("self" if v["kind"] == "speech" else v["peer"])
                            for line in w.get("earlier", [])
                        )
                        for w in shown
                    ),
                    "relay": any(z[2] == seq for z in links.values()),
                    "selected": row["selected"][a],
                    "interaction": any(
                        (x.get("last_interaction") or {}).get("age_min")
                        == t - v["minute"]
                        and x.get("peer") == v["peer"]
                        for x in payload.get("people", [])
                    ),
                    "people_field": "people" in payload,
                }
        episodes = {}
        for i, a, k, d in log:
            if k != "episode":
                continue
            v = d["view"]
            require(
                v["minute"] == t
                and v["episode"] == local(a, d["key"])
                and (i, v) in store.recent(a, t, limit=100)
            )
            report = {
                "owner": a,
                "kind": v["kind"],
                "role": v["role"],
                "knowledge": v["knowledge"],
                "written": True,
                "retrievable": True,
            }
            row["memory"].append(report)
            self.memory.append((i, a, v, report))
            if v["kind"] in {"speech", "heard"}:
                require(a not in episodes)
                episodes[a] = d
        actual = [(i, a, v) for i, a, k, v in log if k == "utterance"]
        if actual:
            ((i, a, u),) = actual
            (event,) = day.g.trace[-1]["speech"]
            self.turn += 1
            require(
                len(log) > 0
                and i == event["id"]
                and row["selected"][a] == u["form"]
                and row["before"] == a
            )
            row["sent"] = direction(event, a, u, episodes, key, t, self.turn)
            row["form"] = u["form"]
            row["template"] = u["content"] if u["form"] == "say" else None
            if u["form"] == "relay":
                require(packet[a][2][row["choices"][a]][2] == u["source"])
                (prior,) = [
                    v
                    for seq, owner, v, _ in self.memory
                    if seq == u["source"] and owner == a
                ]
                check = verify_relay_source(
                    SimpleNamespace(s=s, audit=(), memory=store),
                    a,
                    u["source"],
                    prior,
                    max_minute=t,
                    strict_past=True,
                )
                require(
                    check.allowed
                    and not check.corrupt
                    and prior["kind"] == "heard"
                    and prior["minute"] < t
                    and prior["content"] == u["content"]
                    and prior["channel"] == "public"
                )
        else:
            require(not episodes)
        row["engine_speech"] = len(day.g.trace[-1]["speech"])
        require(row["engine_speech"] == len(actual))
        row["adopted"] = list(packet)
        row["attempt"] = row["selected"].get(row["before"]) in {
            "say",
            "share",
            "relay",
            "bye",
        }
        row["rotation"] = bool(row["speaker"] and row["speaker"] != row["before"])
        row["batch_applied"] = bool(packet)
        row["bystanders"] = [a for a in episodes if a not in actors]
        if row.get("sent"):
            row["blocked"] = None
        if row["attempt"] and "sent" not in row:
            require(row["blocked"])
        if row.get("sent"):
            require(row["interaction"][row["sent"]][0] >= 1)
            for owner in actors:
                require(row["last"][owner][0]["age_min"] == 1)
        row["audible"] = row.get("sent") is not None
        row["executed"] = {
            a: (
                "speech"
                if a == row.get("sent")
                else "blocked"
                if a == row["before"] and row["attempt"]
                else kind
            )
            for a, kind in row["selected"].items()
        }
        return digest([row, log])
