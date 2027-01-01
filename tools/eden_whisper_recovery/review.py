"""Independent offline 5C-R entry. Re-exec with an allowlist before importing Eden."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from scope import PINS, ROOT, check, env, git, isolated

if __name__ == "__main__" and os.environ.get("EDEN_5CR_CLEAN") != "1":
    os.chdir(ROOT)
    os.execve(
        sys.executable,
        [sys.executable, "-B", str(Path(__file__).resolve()), *sys.argv[1:]],
        env(ROOT) | {"EDEN_5CR_CLEAN": "1"},
    )

import evidence as e
from compare import collect
from eden.core import Conflict
from eden.pilot import offline
from eden.projection import digest

from tools.eden_crossday_verify.report import assert_sanitized

OUT = ROOT / "reports/p34b2c5c-r"
PKG = "tools/eden_whisper_recovery"
ZERO = {
    "authorized": False,
    "dispatch": False,
    "real_outbound": 0,
    "real_key_reads": 0,
    "new_real_cost_microyuan": 0,
    "new_real_reserve_microyuan": 0,
}


def lineage():
    check(
        git("rev-list", "--first-parent", "-4", PINS["C"]).splitlines()
        == list(reversed(PINS.values())),
        "parents",
    )
    paths = git("diff", "--name-only", PINS["C"], "--", ".").splitlines()
    for p in paths:
        check(
            p.startswith((PKG + "/", "reports/p34b2c5c-r/"))
            or p in {"docs/P3_4B2C5C_R_PROTOCOL.md", "docs/P3_4B2C5C_R_VALIDATION.md"},
            "scope",
        )
    check(not git("diff", "HEAD", "--", PKG), "dirty_code")
    source = git("log", "-1", "--format=%H", "--", PKG)
    check(source and git("merge-base", PINS["C"], source) == PINS["C"], "source")
    return source


def proof():
    with offline(), e.h.project_lock() as lease:
        return e.verify(lease)["proof"]


def negative():
    import traceback

    with offline(), e.h.project_lock() as lease:
        try:
            e.h.verify_host_evidence_under_lock(lease)
        except Conflict as error:
            frame = traceback.extract_tb(error.__traceback__)[-2]
            check(
                frame.name == "verify_host_evidence_under_lock"
                and frame.lineno == 598
                and frame.line == 'require(inv_before_4dr == pin_4dr["evidence"])',
                "wrong_negative",
            )
            return {
                "status": "BLOCKED",
                "location": "tools/eden_encounter_followup/history.py:598",
                "exception": "Conflict",
            }
    raise ValueError("negative_control")


def suite(stage, mode):
    print(stage, mode, file=sys.stderr, flush=True)
    rows = json.loads(isolated(stage, mode).splitlines()[-1])
    check(bool(rows), "empty")
    return rows


def fixtures():
    import subprocess

    cmd = "import sys,scope;sys.addaudithook(scope.barrier);from worker import tests;tests(['tools/eden_whisper_recovery/test_recovery.py'])"
    out = subprocess.check_output(
        [sys.executable, "-B", "-c", cmd],
        cwd=ROOT,
        env=env(ROOT) | {"PYTHONPATH": env(ROOT)["PYTHONPATH"] + ":" + str(ROOT / PKG)},
        text=True,
    )
    rows = json.loads(out.splitlines()[-1])
    check(len(rows) == 39 and set(rows.values()) == {"passed"}, "negatives")
    return rows


def regression():
    results = {}
    for stage, total, n in [("A", 9, 3), ("B", 8, 3), ("C", 8, 2)]:
        old = suite(stage, "old")
        new = suite(stage, "new")
        check(
            len(old) == total
            and old.keys() == new.keys()
            and list(old.values()).count("blocked_pin") == n
            and set(old.values()) == {"passed", "blocked_pin"}
            and set(new.values()) == {"passed"},
            "5" + stage,
        )
        results["5" + stage] = {
            k: {"legacy": v, "migrated": new[k]} for k, v in old.items()
        }
    return results


def related():
    core = suite("C", "core")
    people = suite("C", "people")
    failed = {k.split("::")[-1] for k, v in people.items() if v.startswith("failed:")}
    check(len(core) == 382 and set(core.values()) == {"passed"}, "core")
    check(
        len(people) == 50
        and list(people.values()).count("passed") == 48
        and failed
        == {"test_mock_and_seal[B]", "test_wrong_source_or_missing_evidence"},
        "people",
    )
    return {"core": core, "people": people}


def matrix():
    print("C matrix + replay", file=sys.stderr, flush=True)
    with TemporaryDirectory() as tmp:
        isolated("C", "matrix", tmp)
        return collect(Path(tmp))


def serialize(data):
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    assert_sanitized(text, "5C-R")
    check(
        all(
            t not in text
            for t in [
                '"messages":',
                '"content":',
                '"facts":',
                '"authorization":',
                '"prompt":',
            ]
        ),
        "redaction",
    )
    return text


def publish(bundle, write):
    with TemporaryDirectory(dir=ROOT / "reports") as tmp:
        stage = Path(tmp)
        for name, data in bundle.items():
            p = stage / (name + ".json")
            p.write_text(serialize(data))
            check(digest(json.loads(p.read_bytes())) == digest(data), "roundtrip")
        if os.path.lexists(OUT):
            check(
                not OUT.is_symlink()
                and sorted(p.name for p in OUT.iterdir())
                == sorted(p.name for p in stage.iterdir()),
                "report_set",
            )
            for p in stage.iterdir():
                q = OUT / p.name
                check(
                    not q.is_symlink() and q.read_bytes() == p.read_bytes(),
                    "published_" + p.stem,
                )
        elif write:
            stage.rename(OUT)
        else:
            raise ValueError("missing_reports")


def main(mode):
    if mode == "fixtures":
        return {"passed": len(fixtures())}
    source = lineage()
    if os.path.lexists(OUT):
        check(
            OUT.resolve() == OUT and not (OUT / "anchor.json").is_symlink(),
            "report_path",
        )
        e.validate_anchor(json.loads((OUT / "anchor.json").read_bytes()))
    before = proof()
    if mode == "status":
        return dict(
            mode="offline",
            source=source,
            proof=before,
            engineering_status="not_run",
            **ZERO,
        )
    check(before["migration_digest"] == e.PIN, "no_migration")
    legacy = negative()
    if mode == "verify":
        return {"legacy": legacy, "proof": before}
    if mode == "history":
        return regression()
    if mode == "related":
        return {k: len(v) for k, v in related().items()}
    if mode == "matrix":
        return matrix()["comparison"]
    check(mode in {"report", "recheck"}, "mode")
    cases = fixtures()
    bundle = matrix()
    bundle["regression"] = regression()
    bundle["related"] = related()
    after = proof()
    check(before == after and source == lineage(), "drift")
    bundle.update(
        anchor=e.anchor(),
        migration={"before": before, "after": after, "legacy": legacy},
        counterexamples=cases,
    )
    gates = {
        "migration": before["migration_digest"] == e.PIN
        and before["observed_evidence"] == e.OBS
        and before["reconstructed_historical_evidence"] == e.HIST,
        "old_rejection": legacy["status"] == "BLOCKED",
        "originals_unchanged": before == after,
        "all_nodes": sum(len(v) for v in bundle["regression"].values()) == 25,
        "matrix": bundle["comparison"]["cells"]["compared"] == 380
        and not bundle["comparison"]["cells"]["differences"],
        "two_process": bundle["rollback_and_cost"]["two_process_replay"]["exact_match"],
        "privacy": bundle["fixtures_and_privacy"]["all_passed"],
        "offline": not bundle["fixtures_and_privacy"]["key_reads"]
        and not bundle["rollback_and_cost"]["cost_and_next_stage"][
            "offline_menu_inspection_real_requests"
        ],
        "counterexamples": all(v == "passed" for v in cases.values()),
    }
    check(all(v is True for v in gates.values()), "gates")
    summary = dict(
        stage="5C-R",
        source=source,
        engineering_status="PASS" if all(gates.values()) else "BLOCKED",
        scientific_status="not_run",
        migration_digest=e.PIN,
        legacy=legacy,
        gates=gates,
        artifacts={k: digest(v) for k, v in bundle.items()},
        matrix=bundle["comparison"],
        counts=bundle["matrix_380"]["counts"],
        **ZERO,
    )
    bundle["summary"] = summary
    publish(bundle, mode == "report")
    return summary


if __name__ == "__main__":
    try:
        mode = (
            sys.argv[1]
            if len(sys.argv) == 2
            else "status"
            if len(sys.argv) == 1
            else "invalid"
        )
        print(serialize(main(mode)))
    except Exception as exc:  # noqa: BLE001 - one sanitized fail-closed CLI boundary
        import traceback

        print(
            json.dumps(
                dict(
                    engineering_status="BLOCKED",
                    scientific_status="not_run",
                    error=type(exc).__name__,
                    layer=str(exc)
                    if type(exc) is ValueError and len(str(exc)) < 90
                    else "verification",
                    frames=[
                        Path(f.filename).name + ":" + str(f.lineno)
                        for f in traceback.extract_tb(exc.__traceback__)
                    ],
                    **ZERO,
                )
            )
        )
        sys.exit(1)
