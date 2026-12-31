"""Private single-use 4E ledger, dynamic budget guard, and fail-closed stopping rules."""

import asyncio
from datetime import datetime
from pathlib import Path
from tempfile import gettempdir
from types import SimpleNamespace

import httpx
from eden import deepseek
from eden.flash_budget import BJ
from eden.p34a_route import ACTORS
from eden.p34b2b.budget import estimate
from eden.pilot import Pilot, require
from eden.projection import digest

from tools.eden_effects_trial import ledger as disk
from tools.eden_effects_trial import runner

from .branch import WINDOW_END, WINDOW_START, signature
from .history import PAST_4E, PAST_BEFORE_4DR, SETTLED_4DR

PAST = PAST_4E  # 287623
LIMIT = 240000
MAX_DISPATCHES = 12
PROJECT_LIMIT = 1000000
DAILY_LIMIT = 1000000
START_BALANCE = PROJECT_LIMIT - PAST  # 712377
FULL_LIMIT_BALANCE = PROJECT_LIMIT - PAST - LIMIT  # 472377

BUDGET_STOPS = {"complete", "dispatch_cap", "budget", "minute_cap", "scope_truncated"}
FAULT_STOPS = {
    "timeout",
    "transport",
    "http",
    "malformed",
    "invalid_receipt",
    "duplicate",
    "overrun",
    "model",
    "unknown_usage",
    "guard",
    "menu_rejected",
    "prefix",
    "seal_failed",
}


class Halt(Exception):
    pass


def fits(
    spent,
    risk,
    hold,
    *,
    limit=LIMIT,
    project=PAST,
    daily=PAST,
):
    require(
        all(
            type(x) is int and x >= 0
            for x in (spent, risk, hold, limit, project, daily)
        )
    )
    total = spent + risk + hold
    return (
        not risk
        and total <= limit
        and max(project, daily) + total <= min(PROJECT_LIMIT, DAILY_LIMIT)
    )


def read(folder, sealed=False):
    disk.checked(folder, True)
    m = disk.read(folder / "hold")
    require(disk.read(disk.marker(folder)) == {"binding": digest(m)})
    files = {f.name for f in folder.iterdir()}
    files.remove("hold")
    if "proof" in files:
        files.remove("proof")
    elif sealed:
        raise FileNotFoundError("unsealed 4E ledger")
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
            events
            and events[-1]["kind"] == "stop"
            and disk.read(folder / "proof") == {"count": len(events), "head": head}
        )
    return m, events


def reserve(packet):
    require(packet and list(packet) == sorted(packet) and set(packet) <= set(ACTORS))
    return [estimate(r.body) for r, _, _, _ in packet.values()]


class Trial:
    def __init__(
        self,
        folder,
        m,
        guard,
        *,
        simulate=None,
        secret=None,
        replay=False,
        limit=None,
        max_dispatches=None,
        prior_project=None,
        prior_daily=None,
    ):
        self.folder = Path(folder)
        self.m = m
        self.guard = guard
        self.replay = replay
        self.simulate = simulate
        require(m["mode"] in {"live", "synthetic"})
        self.secret = secret
        self.limit = m.get("limit", LIMIT) if limit is None else limit
        self.max_dispatches = (
            m.get("max_dispatches", MAX_DISPATCHES)
            if max_dispatches is None
            else max_dispatches
        )
        self.prior_project = (
            m.get("prior", PAST) if prior_project is None else prior_project
        )
        self.prior_daily = (
            m.get("day_prior", PAST) if prior_daily is None else prior_daily
        )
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
        self.trigger = None
        self.binding = digest(m)
        if replay:
            original, self.saved = read(self.folder, True)
            require(original == m and not simulate and secret is None)
        else:
            require(
                (simulate is not None) == (m["mode"] == "synthetic") == (secret is None)
            )
            if simulate is not None:
                from .control import directory

                require(
                    self.folder.resolve().is_relative_to(Path(gettempdir()).resolve())
                    and self.folder != directory()
                )
            if secret is not None:
                self.authority()
                require(
                    self.limit == LIMIT
                    and self.max_dispatches == MAX_DISPATCHES
                    and self.prior_project == PAST
                    and self.prior_daily == PAST
                )
            guard()
            disk.hold(self.folder, m)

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

    def commit(self, row, day, packet, obs):
        from tools.eden_dialogue_trial.branch import world

        self.record(
            "commit",
            point=world.point(day),
            evidence=self.audit.commit(row, day, packet, obs),
            minute=row["minute"],
        )
        self.lines.append(row)
        self.commits += 1

    def exchange(self, t, packet):
        quotes = reserve(packet)
        cost = sum(q["estimated_cost"] for q in quotes)
        require(
            WINDOW_START <= t < WINDOW_END
            and (not self.minutes or self.minutes[-1] < t)
        )
        if self.sent + len(packet) > self.max_dispatches:
            self.trigger = {
                "minute": t,
                "reason": "dispatch_cap",
                "sent": self.sent,
                "batch_size": len(packet),
                "max_dispatches": self.max_dispatches,
            }
            raise Halt("dispatch_cap")
        if not fits(
            self.known,
            self.risk,
            cost,
            limit=self.limit,
            project=self.prior_project,
            daily=self.prior_daily,
        ):
            self.trigger = {
                "minute": t,
                "reason": "budget",
                "spent": self.known,
                "risk": self.risk,
                "batch_hold": cost,
                "limit": self.limit,
            }
            raise Halt("budget")
        if self.replay and self.saved[len(self.events)]["kind"] == "stop":
            self.trigger = {"minute": t, "reason": "guard"}
            raise Halt("guard")
        try:
            self.guard()
        except Exception as exc:
            self.trigger = {"minute": t, "reason": "guard"}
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
        self.holds.append([t, list(packet), [q["wire_bytes"] for q in quotes], cost])
        self.peak = max(self.peak, cost)
        self.high = max(self.high, self.known + cost)
        remaining = cost
        result = {}
        try:
            for a, q in zip(packet, quotes, strict=True):
                r, decoded, _, _ = packet[a]
                slot = self.sent + 1
                n = len(decoded)
                key = digest([self.binding, binding, a, slot])

                def guard(r=r, q=q, remaining=remaining, slot=slot):
                    try:
                        self.guard()
                    except Exception as exc:
                        self.trigger = {"minute": t, "slot": slot, "reason": "guard"}
                        raise Halt("guard") from exc
                    self.check()
                    require(
                        binding == signature(packet)
                        and estimate(r.body) == q
                        and fits(
                            self.known,
                            0,
                            remaining,
                            limit=self.limit,
                            project=self.prior_project,
                            daily=self.prior_daily,
                        )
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
                        self.trigger = {"minute": t, "slot": slot, "reason": "guard"}
                        raise

                if self.replay:
                    if (
                        len(self.saved) <= len(self.events)
                        or self.saved[len(self.events)]["kind"] != "dispatch"
                    ):
                        self.trigger = {"minute": t, "slot": slot, "reason": "guard"}
                        raise Halt("guard")
                    sent(key)
                    if self.saved[len(self.events)]["kind"] == "cancel":
                        self.record("cancel", slot=slot)
                        self.trigger = {"minute": t, "slot": slot, "reason": "guard"}
                        raise Halt("guard")
                elif self.simulate:
                    sent(key)
                else:
                    adapter = self.adapter(key, q, sent)

                if not self.replay and not self.simulate:
                    try:
                        status, raw = asyncio.run(Pilot.exchange(adapter, key, r.body))
                        facts = runner.validate(status, raw, self.secret, n)
                    except Exception as exc:
                        if key not in adapter.transports:
                            if isinstance(exc, Halt):
                                raise
                            if self.events[-1]["kind"] == "dispatch":
                                self.record("cancel", slot=slot)
                            self.trigger = {
                                "minute": t,
                                "slot": slot,
                                "reason": "guard",
                            }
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
                        status, raw = self.simulate(t, a, decoded, slot)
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
                if (
                    "date" in self.m
                    and str(start_dt.astimezone(BJ).date()) != self.m["date"]
                ):
                    self.trigger = {"minute": t, "slot": slot, "reason": "date_drift"}
                    raise Halt("guard")
                self.last_time = end_dt

                bill = disk.receipt(facts, q, self.seen, start_dt, end_dt, n)
                if "peak" in bill:
                    self.risk -= q["estimated_cost"]
                    self.known += bill["peak"]
                    self.timed += bill["time_estimate"]
                    self.high = max(self.high, self.known + remaining)
                    self.fallback += int(bill["fallback"])
                    for j_idx, k_name in enumerate(
                        (
                            "prompt_tokens",
                            "prompt_cache_hit_tokens",
                            "completion_tokens",
                        )
                    ):
                        self.usage[j_idx] += bill["usage"][k_name]
                if "error" in bill:
                    self.trigger = {"minute": t, "slot": slot, "reason": bill["error"]}
                    raise Halt(bill["error"])
                self.valid += 1
                if self.replay and self.saved[len(self.events)]["kind"] == "stop":
                    self.trigger = {"minute": t, "slot": slot, "reason": "guard"}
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

    def finish(self, day, reason, trigger=None):
        trig = trigger or self.trigger
        report = self.audit.summarize(day, reason, trigger=trig)
        has_usage = any(
            x["kind"] == "receipt" and "usage" in x.get("facts", {})
            for x in self.events
        )
        stop_class = (
            "complete"
            if reason == "complete"
            else "limit_or_scope"
            if reason in BUDGET_STOPS
            else "technical_fault"
        )
        report.update(
            stop_reason=reason,
            stop_class=stop_class,
            batches=len(self.minutes),
            attempts=self.sent,
            valid=self.valid,
            commits=self.commits,
            world_adoptions=sum(len(row["choices"]) for row in self.lines),
            abandoned_valid=self.valid - sum(len(x["choices"]) for x in self.lines),
            unknown_calls=self.sent
            - sum(
                x["kind"] == "receipt" and "usage" in x["facts"] for x in self.events
            ),
            holds=self.holds,
            held_total=sum(x[3] for x in self.holds),
            largest_batch=self.peak,
            max_occupied=self.high,
            peak_estimate=self.known,
            time_estimate=self.timed if has_usage else None,
            usage=self.usage if has_usage else None,
            fallback=self.fallback,
            unknown=self.risk,
            unsent_released=self.released,
            stage_limit=self.limit,
            max_dispatches=self.max_dispatches,
            residual=self.limit - self.known - self.risk,
            prior_before_4dr=PAST_BEFORE_4DR,
            settled_4dr=SETTLED_4DR,
            prior_project=self.prior_project,
            prior_daily=self.prior_daily,
            project_after=self.prior_project + self.known + self.risk,
            project_remaining=PROJECT_LIMIT
            - self.prior_project
            - self.known
            - self.risk,
            daily_remaining=DAILY_LIMIT - self.prior_daily - self.known - self.risk,
            supplier_debit=None,
            verified_upper_bound=None,
            hard_bound_verified=False,
            fee_overrun=self.known > self.limit,
            stage_frozen=(
                self.known + self.risk > self.limit
                or self.risk > 0
                or reason not in BUDGET_STOPS
            ),
            confirmed_end=reason == "complete",
            valid_stop=reason in BUDGET_STOPS,
            sealed=True,
            no_resume=True,
            real=self.m["mode"] == "live",
            wire_calls=self.sent if self.m["mode"] == "live" else 0,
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


def execute(trial, day, reset_1301, answers, handoff_meta, *, target_end=WINDOW_END):
    from . import branch
    from .audit import Audit

    trial.audit = Audit(handoff_meta, real=(trial.m["mode"] == "live"))
    trigger = None
    try:
        _, status, trigger = branch.run(
            day,
            reset_1301,
            answers,
            trial.exchange,
            trial.commit,
            handoff_meta=handoff_meta,
            target_end=target_end,
        )
    except Halt as exc:
        status = str(exc)
    return trial.finish(day, status, trigger=trigger)


def prefix_report(folder):
    """Read-only recovery from an unsealed prefix. Never reseals or infers success."""
    folder = Path(folder)
    if not (folder / "hold").exists():
        return {
            "status": "marker_only",
            "re_encounter": None,
            "unknown": None,
            "sealed": False,
            "resume": False,
        }
    m, events = read(folder, sealed=False)
    limit = m.get("limit", LIMIT)
    prior_p = m.get("prior", PAST)
    prior_d = m.get("day_prior", PAST)
    peak = risk = commits = sent = valid = adopted = 0
    last_committed = 1301
    seen = set()
    pending = None
    batch = None
    index = 0
    for row in events:
        kind = row["kind"]
        if kind == "batch":
            batch = row
            index = 0
            require(
                fits(
                    peak,
                    risk,
                    sum(q["estimated_cost"] for q in batch["quotes"]),
                    limit=limit,
                    project=prior_p,
                    daily=prior_d,
                )
            )
        elif kind == "dispatch":
            require(pending is None and row["slot"] == sent + 1)
            q = batch["quotes"][index]
            risk += q["estimated_cost"]
            pending = row
            sent += 1
        elif kind == "cancel":
            require(pending is not None and row["slot"] == pending["slot"])
            sent -= 1
            risk -= q["estimated_cost"]
            pending = None
        elif kind == "receipt":
            require(pending is not None and row["slot"] == pending["slot"])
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
            if "pick" in bill:
                valid += 1
            index += 1
            pending = None
        elif kind == "adopt":
            adopted += len(row["picks"])
        elif kind == "commit":
            commits += 1
            last_committed = row["minute"]
        else:
            require(kind == "stop")
    return {
        "status": "unsealed",
        "re_encounter": None,
        "last_committed_minute": last_committed,
        "attempts": sent,
        "valid": valid,
        "adopted": adopted,
        "commits": commits,
        "peak_estimate": peak,
        "unknown": risk,
        "sealed": False,
        "resume": False,
    }
