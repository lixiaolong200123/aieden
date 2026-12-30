"""Private single-use transcript. Every durable prefix is readable without dispatch."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import httpx
from eden import deepseek
from eden.flash_budget import BJ
from eden.pilot import Pilot, require
from eden.projection import digest

from tools.eden_effects_trial import ledger as disk
from tools.eden_effects_trial import runner

from .branch import actors, estimate, signature

PAST = 286681
LIMIT = 200000


class Halt(Exception):
    pass


def fits(spent, risk, hold, project=PAST, daily=PAST):
    require(all(type(x) is int and x >= 0 for x in (spent, risk, hold, project, daily)))
    total = spent + risk + hold
    return not risk and total <= LIMIT and max(project, daily) + total <= 1000000


def read(folder, sealed=False):
    disk.checked(folder, True)
    m = disk.read(folder / "hold")
    require(disk.read(disk.marker(folder)) == {"binding": digest(m)})
    files = {f.name for f in folder.iterdir()}
    files.remove("hold")
    if "proof" in files:
        files.remove("proof")
    elif sealed:
        raise FileNotFoundError
    head = digest(m)
    events = []
    for i in range(1, len(files) + 1):
        name = f"{i:03d}"
        require(name in files)
        row = disk.read(folder / name)
        require(row["prev"] == head and row["index"] == i)
        events.append(row)
        head = digest(row)
    if (folder / "proof").exists():
        require(
            events[-1]["kind"] == "stop"
            and disk.read(folder / "proof") == {"count": len(events), "head": head}
        )
    return m, events


def reserve(packet):
    require(packet and list(packet) == sorted(packet) and set(packet) <= set(actors))
    return [estimate(r.body) for r, _, _ in packet.values()]


class Trial:
    def __init__(self, folder, m, guard, *, simulate=None, secret=None, replay=False):
        self.folder = folder
        self.m = m
        self.guard = guard
        self.replay = replay
        self.simulate = simulate
        require(m["mode"] in {"live", "synthetic"})
        self.secret = secret
        self.events = []
        self.known = self.risk = self.sent = self.peak = self.high = self.released = (
            self.commits
        ) = 0
        self.minutes = []
        self.last_time = None
        self.seen = set()
        self.usage = [0, 0, 0]

        self.timed = self.fallback = self.valid = 0
        self.holds = []
        self.lines = []
        self.binding = digest(m)
        if replay:
            original, self.saved = read(folder, True)
            require(original == m and not simulate and secret is None)
        else:
            require(
                (simulate is not None) == (m["mode"] == "synthetic") == (secret is None)
            )
            if simulate is not None:
                from pathlib import Path
                from tempfile import gettempdir

                from .control import directory

                require(
                    folder.resolve().is_relative_to(Path(gettempdir()).resolve())
                    and folder != directory()
                    and folder.name == "synthetic"
                )
            if secret is not None:
                self.authority()
                require(m["limit"] == LIMIT and m["prior"] == m["day_prior"] == PAST)
            guard()
            disk.hold(folder, m)

    def authority(self):
        from .control import active

        require(active(self.folder, self.m, self.secret))

    def check(self):
        require(
            self.binding == digest(self.m)
            and (self.m, self.saved if self.replay else self.events)
            == read(self.folder)
        )

    def record(self, kind, **data):
        row = dict(
            index=len(self.events) + 1,
            prev=digest(self.events[-1]) if self.events else self.binding,
            kind=kind,
            **data,
        )
        if self.replay:
            require(self.saved[len(self.events)] == row)
        else:
            self.check()
            disk.write(self.folder / f"{row['index']:03d}", row)
        self.events.append(row)

    def clock(self):
        return self.saved[len(self.events)]["time"] if self.replay else disk.stamp()

    def commit(self, row, day, packet, key):
        from .branch import world

        self.record(
            "commit",
            point=world.point(day),
            evidence=self.audit.commit(row, day, packet, key),
            minute=row["minute"],
        )
        self.lines.append(row)
        self.commits += 1

    def exchange(self, t, packet):
        quotes = reserve(packet)
        cost = sum(q["estimated_cost"] for q in quotes)
        require(
            1300 <= t <= 1303
            and (not self.minutes or self.minutes[-1] < t)
            and len(self.minutes) < 4
            and self.sent + len(packet) <= 8
        )
        if not fits(self.known, self.risk, cost):
            raise Halt("budget")
        if self.replay and self.saved[len(self.events)]["kind"] == "stop":
            raise Halt("guard")
        try:
            self.guard()
        except Exception as exc:
            raise Halt("guard") from exc
        self.minutes.append(t)
        binding = signature(packet)
        self.record(
            "batch",
            minute=t,
            binding=binding,
            actors=list(packet),
            quotes=quotes,
            counts=[len(v[1]) for v in packet.values()],
        )
        self.holds.append([t, [q["wire_bytes"] for q in quotes], cost])
        self.peak = max(self.peak, cost)
        self.high = max(self.high, self.known + cost)
        remaining = cost
        result = {}
        try:
            for a, q in zip(packet, quotes, strict=True):
                r, menu, _ = packet[a]
                slot = self.sent + 1
                n = len(menu)
                key = digest([self.binding, binding, a, slot])

                def guard(r=r, q=q, remaining=remaining):
                    try:
                        self.guard()
                    except Exception as exc:
                        raise Halt("guard") from exc
                    self.check()
                    require(
                        binding == signature(packet)
                        and estimate(r.body) == q
                        and fits(self.known, 0, remaining)
                    )

                def sent(k, key=key, slot=slot, guard=guard):
                    require(
                        k == key and self.events[-1]["kind"] in {"batch", "receipt"}
                    )
                    guard()
                    self.record("dispatch", slot=slot, key=k, time=self.clock())
                    try:
                        guard()
                    except Halt:
                        self.record("cancel", slot=slot)
                        raise

                if self.replay:
                    if (
                        len(self.saved) <= len(self.events)
                        or self.saved[len(self.events)]["kind"] != "dispatch"
                    ):
                        raise Halt("guard")
                    sent(key)
                    if self.saved[len(self.events)]["kind"] == "cancel":
                        self.record("cancel", slot=slot)
                        raise Halt("guard")
                elif self.simulate:
                    sent(key)
                else:
                    adapter = self.adapter(key, q, sent)
                if not self.replay and not self.simulate:
                    # The pilot calls sent only after verifying the serialized wire.
                    try:
                        status, raw = asyncio.run(Pilot.exchange(adapter, key, r.body))
                        facts = runner.validate(status, raw, self.secret, n)
                    except Exception as exc:
                        if key not in adapter.transports:
                            if isinstance(exc, Halt):
                                raise
                            if self.events[-1]["kind"] == "dispatch":
                                self.record("cancel", slot=slot)
                            raise Halt("guard") from exc
                        facts = {
                            "error": "timeout"
                            if isinstance(exc, (TimeoutError, httpx.TimeoutException))
                            else "transport"
                        }
                    finally:
                        adapter.secret = None
                    require(adapter.transports == [key])
                self.sent = slot
                remaining -= q["estimated_cost"]
                self.risk += q["estimated_cost"]
                if self.replay:
                    if (
                        len(self.saved) <= len(self.events)
                        or self.saved[len(self.events)]["kind"] != "receipt"
                    ):
                        raise Halt("prefix")
                    facts = self.saved[len(self.events)]["facts"]
                elif self.simulate:
                    try:
                        status, raw = self.simulate(t, a, menu, slot)
                        facts = runner.validate(status, raw, "mock-secret-value", n)
                    except TimeoutError:
                        facts = {"error": "timeout"}
                start = self.events[-1]["time"]
                end = self.clock()
                self.record("receipt", slot=slot, time=end, facts=facts)
                start_dt = datetime.fromisoformat(start)
                end_dt = datetime.fromisoformat(end)
                require(end_dt >= start_dt)
                if self.last_time is not None:
                    require(start_dt >= self.last_time)
                if "date" in self.m:
                    require(str(start_dt.astimezone(BJ).date()) == self.m["date"])
                self.last_time = end_dt
                bill = disk.receipt(
                    facts,
                    q,
                    self.seen,
                    start_dt,
                    end_dt,
                    n,
                )
                if "peak" in bill:
                    self.risk -= q["estimated_cost"]
                    self.known += bill["peak"]
                    self.timed += bill["time_estimate"]
                    self.high = max(self.high, self.known + remaining)
                    self.fallback += int(bill["fallback"])
                    for j, k in enumerate(
                        (
                            "prompt_tokens",
                            "prompt_cache_hit_tokens",
                            "completion_tokens",
                        )
                    ):
                        self.usage[j] += bill["usage"][k]
                if "error" in bill:
                    raise Halt(bill["error"])
                self.valid += 1
                if self.replay and self.saved[len(self.events)]["kind"] == "stop":
                    raise Halt("guard")
                result[a] = bill["pick"]
                guard(remaining=remaining)
            self.record("adopt", binding=binding, picks=result)
            return result
        finally:
            self.released += remaining

    def adapter(self, key, q, sent):
        self.authority()
        service = runner.SERVICE
        stage = SimpleNamespace(
            policy=SimpleNamespace(synthetic=False),
            total_timeout=60,
            current_terms=lambda: (
                deepseek.URL == service["endpoint"]
                and deepseek.MODEL == service["model"]
                and deepseek.CONNECT == 4
                and deepseek.OUTPUT == 256
            ),
            sent=sent,
        )
        transport = runner.Adapter(stage, self.secret)
        transport.quotes[key] = q
        transport.details[key] = {}
        return transport

    def finish(self, reason):
        from .audit import summarize

        report = summarize(self.lines, reason)
        report.update(
            unknown_calls=self.sent
            - sum(
                x["kind"] == "receipt" and "usage" in x["facts"] for x in self.events
            ),
            held_total=sum(x[2] for x in self.holds),
            abandoned_valid=self.valid - sum(len(x["choices"]) for x in self.lines),
        )
        report.update(
            valid=self.valid,
            holds=self.holds,
            usage=self.usage,
            time_estimate=self.timed,
            fallback=self.fallback,
            residual=LIMIT - self.known - self.risk,
        )
        report.update(
            batches=len(self.minutes),
            attempts=self.sent,
            commits=self.commits,
            peak_estimate=self.known,
            unknown=self.risk,
            unsent_released=self.released,
            largest_batch=self.peak,
            max_occupied=self.high,
            supplier_debit=None,
        )
        report["confirmed_end"] = reason == "complete"
        report["sealed"] = True
        report["fee_overrun"] = self.known > LIMIT
        report["no_resume"] = True
        report["world_adoptions"] = sum(len(row["choices"]) for row in self.lines)
        report["project_remaining"] = 1000000 - PAST - self.known - self.risk
        report["daily_remaining"] = report["project_remaining"]
        report["valid_stop"] = reason == "complete"
        report["observation_incomplete"] = reason != "complete"
        report["real"] = self.m["mode"] == "live"
        report["wire_calls"] = self.sent if report["real"] else 0
        report["time_estimate"] = (
            self.timed
            if any("usage" in x.get("facts", {}) for x in self.events)
            else None
        )
        if not any(
            x["kind"] == "receipt" and "usage" in x.get("facts", {})
            for x in self.events
        ):
            report["usage"] = None
        report["stage_frozen"] = (
            self.known + self.risk > LIMIT or self.risk > 0 or reason != "complete"
        )
        self.record("stop", reason=reason, result=digest(report))
        if self.replay:
            require(self.saved == self.events)
        else:
            self.check()
            disk.write(
                self.folder / "proof",
                {"count": len(self.events), "head": digest(self.events[-1])},
            )
        require(read(self.folder, True) == (self.m, self.events))
        return report


def execute(trial, day, reset, answers):
    from . import branch
    from .audit import Audit

    trial.audit = Audit()
    try:
        _, status = branch.run(day, reset, answers, trial.exchange, trial.commit)
    except Halt as exc:
        status = str(exc)

    return trial.finish(status)


def prefix_report(folder):
    """Recover accounting from a readable prefix. No success inference or resealing."""
    if not (folder / "hold").exists():
        return {
            "status": "marker_only",
            "strict": None,
            "ordinary": None,
            "unknown": None,
        }
    _, events = read(folder)
    peak = risk = commits = sent = 0
    seen = set()
    pending = None
    for row in events:
        kind = row["kind"]
        if kind == "batch":
            batch = row
            index = 0
            require(fits(peak, risk, sum(q["estimated_cost"] for q in batch["quotes"])))
        elif kind == "dispatch":
            require(pending is None and row["slot"] == sent + 1)
            q = batch["quotes"][index]
            risk += q["estimated_cost"]
            pending = row
            sent += 1
        elif kind == "cancel":
            require(row["slot"] == pending["slot"])
            sent -= 1
            risk -= q["estimated_cost"]
            pending = None
        elif kind == "receipt":
            require(row["slot"] == pending["slot"])
            bill = disk.receipt(
                row["facts"],
                q,
                seen,
                datetime.fromisoformat(pending["time"]),
                datetime.fromisoformat(row["time"]),
                batch["counts"][index],
            )
            if "peak" in bill:
                risk -= q["estimated_cost"]
                peak += bill["peak"]
            index += 1
            pending = None
        elif kind == "commit":
            commits += 1
        else:
            require(kind in {"adopt", "stop"})
    return {
        "status": "unsealed",
        "strict": None,
        "ordinary": None,
        "attempts": sent,
        "commits": commits,
        "peak_estimate": peak,
        "unknown": risk,
        "resume": False,
    }
