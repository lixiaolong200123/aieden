"""One approval, one serial dispatcher, atomic holds at each social boundary."""

import json
import os
from dataclasses import dataclass
from datetime import datetime

import httpx

from . import deepseek, pilot, pilot_local
from .core import Conflict
from .flash_budget import BJ, RATES, Stage, estimate
from .memory import compact
from .p33br_budget import SERVICE, code, today
from .p33br_report import merge
from .p34a_route import ACTORS, VERSION, config
from .pilot import require
from .projection import digest

CHECKED = "2026-12-26"


def history(a):
    rows, s = merge(a)
    require(
        s["attempts"] == 100
        and s["replayed"] == 99
        and s["pairs"] == [12, 11, 11]
        and s["stop"] == "清单结束"
        and s["block_reasons"] == ["一次授权已消费"]
        and not s["bill"]["faults"]
        and not s["B_held"]
        and s["approval"]
    )
    used = a.history["used"] + sum(r["effective_amount"] for r in rows)
    require(
        used == s["budget"]["project"]
        and (
            a.synthetic
            or (
                s["bill"]["amount"] == 454
                and s["bill"]["effective"] == "estimated"
                and s["bill"]["records"][0]["data"]["source"] == "供应商汇总差额核算"
            )
        )
    )
    return {
        "project": used,
        "available": min(1000000 - used, s["budget"]["remaining_daily"]),
        "digest": digest([a.seal, rows, s["approval"], s["bill"]]),
    }


def manifest():
    return {
        "stage": "p34a-v1",
        "code": code(),
        "scenario": config().model_dump(mode="json"),
        "actors": list(ACTORS),
        "mapping": VERSION,
        "route": "social-options-v1",
        "model": "deepseek-flash",
        "service": SERVICE,
        "checked": CHECKED,
        "evidence": [
            "https://api-docs.deepseek.com/zh-cn/" + x
            for x in (
                "quick_start/pricing/",
                "api/create-chat-completion/",
                "guides/json_mode/",
            )
        ],
        "rate": list(RATES["peak"]),
        "prompt": deepseek.PROMPT,
        "contract": deepseek.CONTRACT,
        "thinking": "disabled",
        "stream": False,
        "max_tokens": 256,
        "sampling": "provider defaults",
        "connect": 4,
        "total": 60,
        "calls": 60,
        "target": 300000,
        "project": 1000000,
        "stop": "whole batch / first fault / no retry",
    }


@dataclass(frozen=True)
class Policy:
    synthetic: bool
    experiment: str = "p34a-v1"
    limit: int = 300000
    attempts: int = 60
    daily: int = 1000000


class Dynamic(Stage):
    _attempt_cap = 60
    total_timeout = 60

    def directory(self, approval):
        return pilot_local.directory().with_name(".eden-p34a-v1")

    def policy_for(self, synthetic):
        return Policy(synthetic)

    def verified_terms(self):
        return today() == CHECKED and self.approval["terms"] == manifest()

    def __init__(self, path, *, approval=None, authority=None):
        if approval is not None:
            root = self.directory(approval)
            require(
                path == root / "stage.sqlite3"
                and pilot_local.terminal()
                and authority
                and authority(preflight=True)
            )
        self.owner = os.getpid()
        self.approval = approval
        self.authority = authority
        self.scope = digest(approval or manifest())
        self.path = path
        self.batch = {}
        self.stopped = False
        self.world_ok = lambda: True
        self.current = lambda: True
        require(not os.path.lexists(path))
        super().__init__(path, self.policy_for(approval is None))
        self.inode = path.stat().st_ino
        self.version = self.db.execute("PRAGMA data_version").fetchone()[0]
        with self.write() as db:
            db.execute("CREATE TABLE authorization(scope TEXT PRIMARY KEY)")
            db.execute("INSERT INTO authorization VALUES(?)", (self.scope,))

    def current_terms(self):
        return (
            self.owner == os.getpid()
            and not self.stopped
            and self.path.stat().st_ino == self.inode
            and self.db.execute("PRAGMA data_version").fetchone()[0] == self.version
            and self.db.execute("SELECT scope FROM authorization").fetchone()[0]
            == self.scope
            and self.world_ok()
            and (
                self.policy.synthetic
                or (
                    self.verified_terms()
                    and pilot_local.terminal()
                    and deepseek.URL == "https://api.deepseek.com/chat/completions"
                    and deepseek.CONNECT == 4
                    and deepseek.OUTPUT == 256
                    and deepseek.MODEL == "deepseek-flash"
                    and digest(self.approval) == self.scope
                    and self.authority()
                )
            )
        )

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        held = tuple(
            r[0]
            for r in self.db.execute(
                "SELECT attempt FROM charges WHERE status='reserved'"
            )
            if r[0] in self.batch
        )
        report = super().report(required, now, slots=slots, exclude=held)
        why = report["block_reasons"]
        if self.db.execute(
            "SELECT 1 FROM transitions WHERE attempt IN ('batch','run')"
        ).fetchone():
            why.append("运行已终止")
        if not self.current_terms() or not self.current():
            why.append("权限或版本变化")
        if (
            self.approval
            and report["used"] + required > self.approval["history"]["available"]
        ):
            why.append("共享余额不足")
        if self.db.execute(
            "SELECT 1 FROM charges WHERE status NOT IN ('reserved','unsent') AND (status!='estimated' OR reason!='http_200' OR missing_split!=0)"
        ).fetchone():
            why.append("回执异常")
        report["blocked"] = bool(why)
        return report

    def reserve_batch(self, rows, current):
        require(
            not self.batch
            and 1 <= len(rows) <= 3
            and len({x["actor"] for x in rows}) == len(rows)
            and len({x["minute"] for x in rows}) == 1
            and all(
                x["actor"] in ACTORS
                and x["quote"]["estimated_cost"]
                == estimate(x["quote"]["input_estimate"], 256)
                for x in rows
            )
        )
        self.current = current
        with self.write():
            check = self.report(
                sum(x["quote"]["estimated_cost"] for x in rows), slots=len(rows)
            )
            if check["blocked"]:
                raise Conflict("整批停止 " + ",".join(check["block_reasons"]))
            batch = digest(rows)
            for x in rows:
                k = x["execution"]
                meta = {
                    f: x[f]
                    for f in (
                        "actor",
                        "minute",
                        "logical",
                        "context",
                        "quote",
                        "execution",
                    )
                }
                meta.update(scope=self.scope, batch=batch)
                self._hold(k, x["quote"]["input_estimate"], 256, meta, datetime.now(BJ))
                self.batch[k] = compact(meta)

    def _dispatch_blocks(self, row):
        reasons = self.report(0, slots=0)["block_reasons"]
        if (
            self.batch.get(row["attempt"]) != row["metadata"]
            or row["day"] != today()
            or row["output_bound"] != 256
        ):
            reasons.append("绑定失效")
        return reasons

    def adoption(self, keys):
        require(set(keys) == set(self.batch))
        self.current = lambda: True
        return super().adoption(keys)

    def abort(self):
        self.stopped = True
        for k in self.batch:
            self.unsent(k)
        with self.write():
            self.event("batch", "stopped")


def neutral(req):
    data = json.loads(req.content)
    options = json.loads(data["messages"][1]["content"])["options"]
    pick = 1 + int(digest(data), 16) % sum(map(len, options.values()))
    packet = pilot.synthetic(req).json()
    packet["choices"][0]["message"]["content"] = compact({"pick": pick})
    return httpx.Response(200, json=packet)


class Adapter(pilot.Pilot):
    def __init__(self, stage, secret=None, handler=neutral):
        self.stage = stage
        self.secret = secret if not stage.policy.synthetic else "offline-fixture"
        self.transport = (
            httpx.MockTransport(handler)
            if stage.policy.synthetic
            else lambda: httpx.AsyncHTTPTransport(
                verify=True, trust_env=False, retries=0
            )
        )
        self.transports = []
        self.outbound = []
        self.quotes = {}
        self.details = {}
        self.stop = ""

    def choose(self, r):
        k = r.execution
        meta = json.loads(self.stage.batch[k])
        require(meta["context"] == r.context and meta["quote"] == pilot.quote(r.body))
        self.request = r
        self.quotes[k] = meta["quote"]
        self.details[k] = {}
        answer = self.send(k, r.body)
        return r.original(k, answer["pick"])
