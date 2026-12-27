"""One pair of isolated evening worlds. No live resume path."""

import json
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from .. import pilot_local
from ..core import Conflict
from ..p33_budget import readonly
from ..p33br_audit import DB, protect
from ..p33br_budget import append, today
from ..p34a2_budget import read
from ..p34a2_run import ledger
from ..p34a3.history import archive, verify_db
from ..p34a_budget import Adapter, Dynamic, Policy
from ..p34a_route import ROOT
from ..p34a_run import save
from ..p34b1.run import runtime
from ..p34b2.run import money
from ..p34b2.validation import cached
from ..pilot import offline, require
from ..projection import digest
from .engine import VERSION, Day
from .history import SCRIPTS
from .report import compare, metrics
from .review import SLOTS

HERE = Path(__file__).parent
PARAM = read(HERE / "parameters.json")
CAP = PARAM["caps"]
ORDER = sorted(CAP)
Random(PARAM["order_seed"]).shuffle(ORDER)
PUBLIC = ROOT / "reports/p34b2a/sample.json"


def root():
    return pilot_local.directory().with_name(".eden-" + VERSION)


def terms():
    from ..p34b1.run import terms as prior
    from ..p34b2.state import FILE

    files = [
        *HERE.glob("*.py"),
        *HERE.parent.joinpath("p34b2").glob("*.py"),
        FILE,
        HERE / "parameters.json",
        *(ROOT / "scripts" / k for k in SCRIPTS),
    ]
    require(
        PARAM == read(HERE / "parameters.json")
        and PARAM["stage"] == VERSION
        and PARAM["slot_seed"] == 34022
        and PARAM["order_seed"] == 34023
        and PARAM["times"] == [1155, 1290]
        and PARAM["spacing"] == 7
        and PARAM["arrival_expiry"] == 10
        and PARAM["calls"] == 40
        and PARAM["target"] == 150000
        and PARAM["project"] == 1000000
        and CAP == {"G0": [16, 60000], "G1": [24, 90000]}
    )
    return (
        prior()
        | PARAM
        | {
            "order": ORDER,
            "slots": list(map(list, SLOTS.items())),
            "inner": read(FILE),
            "source_digest": digest(
                {p.parent.name + "/" + p.name: p.read_text() for p in files}
            ),
            "metrics": "awake co-presence transitions, shared committed interval",
        }
    )


def policy(group, synthetic):
    calls, limit = CAP[group]
    return Policy(synthetic, VERSION + "/" + group, limit, calls)


class Stage(Dynamic):
    def __init__(self, path, group, prior=(0, 0), **kw):
        self.group = group
        self.prior = prior
        self.gap = None
        super().__init__(path, **kw)

    def directory(self, approval):
        require(approval["group"] == self.group)
        return root() / self.group

    def policy_for(self, synthetic):
        return policy(self.group, synthetic)

    def verified_terms(self):
        return self.approval["date"] == today() and self.approval["terms"] == terms()

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        r = super().report(required, now, slots=slots)
        shared = min(
            150000, self.approval["history"]["available"] if self.approval else 150000
        )
        if (
            self.prior[0] + r["attempts"] + slots > 40
            or self.prior[1] + r["used"] + required > shared
        ):
            r["block_reasons"].append("共享余额不足")
        r["blocked"] = bool(r["block_reasons"])
        if slots and r["blocked"]:
            self.gap = {
                "reasons": r["block_reasons"],
                "need": [slots, required],
                "left": [
                    self.policy.attempts - r["attempts"],
                    self.policy.limit - r["used"],
                ],
            }
        return r


def fork(path, record, m, group):
    scope = digest([m["run"], group])
    ids = [digest([scope, k])[:32] for k in ("world-run", "world")]
    d = Day(
        path,
        record | {"ids": ids, "branch": scope[:16]},
        scope,
        1155,
        level=2 if group == "G1" else 0,
    )
    d.execute("advance", target=m["history"]["cut"])
    require(
        d.finish() == m["history"]["prefix"]
        and d.points[-1][1] == m["history"]["world"]
    )
    return d


def next_time(d):
    s = d.e._state
    return min(
        [1860]
        + [x.scheduled_minute for x in s.pending_events]
        + [t for t in SLOTS if d.level and t > s.current_time]
    )


def advance(f, d, shadow, adapter):
    e = d.e
    stage = adapter.stage
    d.g.adapter = adapter
    stop = "完整晚间"
    save(f / "checkpoint.json", d.checkpoint())
    try:
        while e._state.current_time < 1860:
            before = e._state
            stage.world_ok = lambda before=before: (
                e._state is before
                and e.store.query(
                    "SELECT version FROM simulation_metadata WHERE run_id=?",
                    (before.run_id,),
                )
                == [{"version": before.world_version}]
            )
            t = next_time(d)
            try:
                d.execute("advance", target=t)
            except Conflict as exc:
                if not (
                    str(exc).startswith("整批停止 ")
                    and stage.gap
                    and set(stage.gap["reasons"])
                    <= {"experiment", "experiment_attempts"}
                    and not stage.batch
                ):
                    raise
                stop = str(exc)
                break
            stage.world_ok = lambda: True
            shadow.g.cut = 1861
            shadow.g.source.update({x["logical"]: x for x in d.g.pending})
            shadow.execute("advance", target=t)
            require(
                shadow.e._state == e._state
                and shadow.g.pending == d.g.pending
                and shadow.g.trace[-1] == d.g.trace[-1]
                and shadow.windows == d.windows
                and shadow.checks == d.checks
                and shadow.journeys == d.journeys
            )
            if d.g.pending:
                require(shadow.checkpoint() == d.checkpoint())
            save(f / "checkpoint.json", d.checkpoint())
        require(shadow.finish() == d.finish())
        with stage.write():
            stage.event("run", stop)
    except BaseException:
        stage.abort()
        raise
    finally:
        adapter.secret = None
        d.g.adapter = None
    d.g.ledger.db.close()
    return {
        "stop": stop,
        "gap": stage.gap,
        "bills": ledger(stage.db),
        "report": metrics(d),
        "archive": archive(f, None, False),
        "trace": d.g.trace,
        "windows": d.windows,
        "events": d.events,
    }


def replay_group(f, approval, synthetic, tmp):
    group = approval["group"]
    cp = read(f / "checkpoint.json")
    data = read(f / "bundle.json")
    require(
        read(f / "manifest.json") == approval
        and read(f / "sealed.json") == digest([approval, cp, data])
        and archive(f, None, False) == data["archive"]
    )
    d = Day.reopen(tmp, cp)
    require(
        d.g.trace == data["trace"]
        and d.windows == data["windows"]
        and d.events == data["events"]
    )
    require(
        metrics(d) == data["report"]
        and cp["scope"] == digest([approval["run"], group])
        and cp["level"] == (2 if group == "G1" else 0)
    )
    require(
        cp["branch"] == cp["scope"][:16]
        and d.points[[x[0] for x in d.points].index(approval["history"]["cut"])][1]
        == approval["history"]["world"]
    )
    with closing(readonly(f / DB)) as db:
        scope = db.execute("SELECT scope FROM authorization").fetchone()[0]
    require(synthetic or scope == digest(approval))
    verify_db(
        f,
        scope,
        policy(group, synthetic),
        data["bills"],
        data["stop"],
        approval["date"],
    )
    paid = {
        x["execution"]: x
        for x in d.decisions
        if x["minute"] >= 1155 and x["route"] == "social"
    }
    require(set(paid) == set(data["bills"]))
    for k, r in paid.items():
        meta = json.loads(data["bills"][k]["metadata"])
        require(
            all(
                meta[j] == r[j]
                for j in ("actor", "logical", "execution", "minute", "context", "quote")
            )
        )
    return d, money(data["bills"])


def stamp(f):
    names = ["manifest.json", "checkpoint.json", "bundle.json", "sealed.json", DB]
    return digest(
        [
            archive(f, None, False),
            [sha256((f / x).read_bytes()).hexdigest() for x in names],
        ]
    )


def pair(folder, m, record, *, secret=None, stable=None, replay=False):
    synthetic = m["source"] == "合成"
    require(
        m["terms"] == terms()
        and (synthetic or replay or (secret and stable and folder == root()))
    )
    prior = [0, 0]
    days = {}
    costs = {}
    stops = {}
    with TemporaryDirectory() as tmp, runtime():
        path = Path(tmp)
        if not replay:
            # Both prefixes must verify before either is allowed to dispatch.
            for group in ORDER:
                f = folder / group
                f.mkdir(mode=0o700, parents=True)
                days[group] = fork(f / "world", record, m, group)
        frozen = {}
        for group in ORDER:
            f = folder / group
            approval = m | {"group": group, "prior": prior.copy()}
            if not replay:
                append(f / "manifest.json", approval)

                def authority(preflight=False, f=f, approval=approval):
                    for p in [f, f / "manifest.json"] + ([] if preflight else [f / DB]):
                        protect(p, False)
                    return (
                        stable()
                        and read(f / "manifest.json") == approval
                        and all(stamp(folder / k) == v for k, v in frozen.items())
                    )

                stage = Stage(
                    f / DB,
                    group,
                    prior.copy(),
                    approval=None if synthetic else approval,
                    authority=authority,
                )
                with closing(stage.db):
                    adapter = (
                        Adapter(stage, handler=cached)
                        if synthetic
                        else Adapter(stage, secret)
                    )
                    shadow = fork(path / ("shadow" + group), record, m, group)
                    bundle = advance(f, days[group], shadow, adapter)
                    require(not synthetic or not adapter.outbound)
                    append(f / "bundle.json", bundle)
                    append(
                        f / "sealed.json",
                        digest([approval, read(f / "checkpoint.json"), bundle]),
                    )
            if not replay:
                frozen[group] = stamp(f)
            with offline():
                days[group], cost = replay_group(f, approval, synthetic, path / group)
            prior[0] += cost["attempts"]
            prior[1] += cost["estimated"]
            costs[group] = cost
            stops[group] = read(f / "bundle.json")["stop"]
        return {
            "来源": m["source"],
            "顺序": ORDER,
            "费用": costs,
            "停止": stops,
            "对照": compare(days["G0"], days["G1"]),
        }
