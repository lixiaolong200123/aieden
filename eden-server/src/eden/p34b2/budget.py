import json
from pathlib import Path

from .. import pilot_local
from ..p33br_budget import today
from ..p34a_budget import Dynamic, Policy
from ..p34a_route import ROOT
from ..p34b1.run import terms as previous
from ..pilot import require
from ..projection import digest
from .state import FILE, VERSION

CAP = {"A": [27, 80000], "B": [32, 100000]}
PUBLIC = ROOT / "reports/p34b2/sample.json"


def terms():
    files = [
        *sorted(Path(__file__).parent.glob("*.py")),
        FILE,
        *sorted((ROOT / "scripts").glob("*p34b2*")),
    ]
    return previous() | {
        "stage": VERSION,
        "baseline": "c3cfdc1c2ef8ce1dacc05bf85cd51359706a0294",
        "extension_b2": digest({p.name: p.read_text() for p in files}),
        "parameters": json.loads(FILE.read_text()),
        "caps": CAP,
        "calls": 59,
        "target": 180000,
        "order": "A sorted, Random(34021) shuffle, H/N/DYN rotate; B DYN",
        "metrics": "complete triples DYN vs N talk; B committed feedback",
        "stop": "A 单份、B 整批不足零发送，首次故障冻结两项，不补样不重试",
    }


def root(part):
    require(part in CAP)
    return pilot_local.directory().with_name(".eden-" + VERSION + "-" + part)


def policy(part, synthetic):
    n, money = CAP[part]
    return Policy(synthetic, VERSION + "/" + part, money, n)


class Stage(Dynamic):
    def __init__(self, path, part, prior=(0, 0), **kwargs):
        self.part = part
        self.prior = prior
        self.gap = None
        self.plan = []
        super().__init__(path, **kwargs)

    def directory(self, approval):
        require(approval["part"] == self.part)
        return root(self.part)

    def policy_for(self, synthetic):
        return policy(self.part, synthetic)

    def verified_terms(self):
        return self.approval["date"] == today() and self.approval["terms"] == terms()

    def report(self, required=1, now=None, *, slots=1, exclude=()):
        out = super().report(required, now, slots=slots, exclude=exclude)
        why = out["block_reasons"]
        limit = (
            min(180000, self.approval["history"]["available"])
            if self.approval
            else 180000
        )
        left = [
            min(self.policy.attempts, 59 - self.prior[0]) - out["attempts"],
            min(self.policy.limit, limit - self.prior[1]) - out["used"],
        ]
        if slots > left[0] or required > left[1]:
            why.append("可用额度不足")
        if slots and why:
            self.gap = {
                "need": [slots, required],
                "left": left,
                "shortage": [max(0, slots - left[0]), max(0, required - left[1])],
                "reasons": why,
            }
        out["blocked"] = bool(why)
        return out

    def reserve_batch(self, rows, current):
        if self.part == "A":
            i = self.db.execute("SELECT count(*) FROM charges").fetchone()[0]
            require(
                i < 27
                and rows == [self.plan[i]]
                and (not self.approval or self.plan == self.approval["plan"])
            )
        super().reserve_batch(rows, current)
