"""Allowlisted export only. No body, fingerprints, bindings or raw journal entries."""

from eden.p34b2b.budget import STRATEGY

from .history import ACTORS, audit, history, public
from .projection import check
from .review import review, verify

METRICS = ("wire_bytes", "input_estimate", "estimated_cost")


def price(rows):
    base = rows[0]
    result = {}
    for label, values in zip(("V0", "single", "V1"), rows, strict=True):
        result[label] = {
            k: {"value": x, "delta": x - y, "percent": round(100 * (x - y) / y, 4)}
            for k, x, y in zip(METRICS, values[:3], base[:3], strict=True)
        }
        if len(values) > 3:
            result[label]["projection_chars"] = values[3]
            result[label]["limit"] = values[4]
            result[label]["excess_chars"] = max(0, values[3] - values[4])
    return result


def build():
    frozen, cells = history()
    menus = {a: frozen[a][0] for a in ACTORS}
    quotes = {a: frozen[a][2] for a in ACTORS}
    batch = [[sum(quotes[a][i][j] for a in ACTORS) for j in range(3)] for i in range(3)]
    check(batch[2][0] < batch[1][0])
    for a in ACTORS:
        verify(menus[a], frozen[a][1])
    records, counts = review(cells, menus)
    prior = audit.summary(public())
    check(
        all(
            r["source"] == ("observed" if r["picks"] == [11, 5] else "fixed")
            for r in records
        )
    )
    return dict(
        stage="P3.4B-2C-4B",
        candidate="offline-effects-v1",
        status="verified_boundary",
        **audit.status(),
        **{
            k: prior[k]
            for k in (
                "recovery_status",
                "original_seal_status",
                "original_seal_verified",
                "official_replay_passed",
            )
        },
        historical_peak=prior["project_microyuan"],
        historical_balance=prior["remaining_microyuan"],
        actual_reserved=0,
        observed=[11, 5],
        fixed=87,
        counts=counts,
        matched=len(records),
        next_batches=sum(r["next_batch"] for r in records),
        effects={
            a: [
                [n, fields[0], frozen[a][1][n]]
                for n, fields in sorted(menus[a].items())
            ]
            for a in ACTORS
        },
        pricing={
            k: STRATEGY[k]
            for k in ("bound_mode", "verified_upper_bound", "hard_bound_verified")
        },
        quotes={a: price(v) for a, v in quotes.items()} | {"batch": price(batch)},
        fits=all(q[3] <= q[4] for v in quotes.values() for q in v),
        actual_candidate_usage=None,
        behavior="untested",
        cells=records,
    )
