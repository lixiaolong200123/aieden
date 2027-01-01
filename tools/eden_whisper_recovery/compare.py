"""Compare computed outputs only. The historical matrix is never a replay input."""

import json
from itertools import product

from eden.projection import digest
from scope import PINS, check, git

POINT = "22479019e4845e7174f6f14e6474189a4bd7252d265afb3d43299f3e708cee0f"
BATCH = "4fd77da283e1b585a74f462d25ad57addfecf0f1c7e4ae6ee8e2d30b2875242d"
MATRIX = "a8c1a7721473c1234e6cc8fc8e48a410983258b9989834bc84f5031b83b79ca9"


def baseline(name):
    return json.loads(git("show", PINS["C"] + ":reports/p34b2c5c/" + name + ".json"))


def binding(point, batch):
    check(point == POINT, "point")
    check(batch == BATCH, "batch")


def compare_cells(mat):
    ref = baseline("matrix_380")
    results = {}
    for k in ("cells", "a02_seek_a03_cross_19", "a02_knock_a03_cross_19"):
        a, b = mat[k], ref[k]
        check(len(a) == len(b) == (380 if k == "cells" else 19), k + "_length")
        diff = [
            [y["p1"], y["p2"]]
            for x, y in zip(a, b, strict=True)
            if digest(x) != digest(y)
        ]
        results[k] = {
            "compared": len(b),
            "differences": len(diff),
            "first": diff[0] if diff else None,
            "digest": digest(a),
        }
        if diff:
            raise ValueError(f"{k} differences={len(diff)} first={diff[0]}")
    check(
        [(x["p1"], x["p2"]) for x in mat["cells"]]
        == list(product(range(1, 20), range(1, 21))),
        "coverage",
    )
    check(mat["normalized_matrix_digest"] == MATRIX, "normalized")
    return results


def collect(tmp):
    def load(name):
        return json.loads((tmp / (name + ".json")).read_bytes())

    gate = load("gate_comparison")
    menu = load("menu_binding_proof")
    mat = load("matrix_380")
    rollback = load("rollback_and_cost")
    fixtures = load("fixtures_and_privacy")
    summary = load("summary")
    binding(gate["point_2104"], menu["batch_signature"])
    result = compare_cells(mat)
    for name, value in [
        ("menu_binding_proof", menu),
        ("rollback_and_cost", rollback),
        ("matrix_380", mat),
    ]:
        check(digest(value) == digest(baseline(name)), name)
    old = baseline("gate_comparison")
    for k in old:
        if k != "verified_4er":
            check(digest(old[k]) == digest(gate[k]), "gate_" + k)
    for k in old["verified_4er"]:
        if k != "lineage":
            check(
                digest(old["verified_4er"][k]) == digest(gate["verified_4er"][k]),
                "4er_" + k,
            )
    check(baseline("summary")["engineering_status"] == "BLOCKED", "incident")
    check(
        fixtures["passed"] == fixtures["total"] == 32
        and fixtures["all_passed"]
        and fixtures == baseline("fixtures_and_privacy"),
        "fixtures",
    )
    check(summary["engineering_status"] == "PASS", "legacy_gates")
    gate["verified_4er"] = {
        k: v
        for k, v in gate["verified_4er"].items()
        if k not in ("handoff_1301", "anchors_1860", "lineage")
    }
    gate.pop("state_2104")
    gate.pop("a03_storage_only_audit")
    return {
        "gate_comparison": gate,
        "menu_binding_proof": menu,
        "matrix_380": mat,
        "comparison": result,
        "rollback_and_cost": rollback,
        "fixtures_and_privacy": fixtures,
    }
