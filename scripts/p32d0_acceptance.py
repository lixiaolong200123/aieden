"""Reuse the guarded C suite, compare every deterministic field, never write to C."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import p32c_acceptance


def main():
    root = Path(__file__).resolve().parents[1]
    old = root / "reports/p32c"

    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    out = parser.parse_args().output_dir
    if (
        out.resolve() == old.resolve()
        or old.resolve() in out.resolve().parents
        or any(
            (out / name).is_symlink()
            for name in ("results.json", "smoke.json", "cases.json", "comparison.json")
        )
    ):
        parser.error("禁止覆盖历史证据")
    replays = []

    def replay(engine, report):
        from eden.engine import Engine
        from eden.metrics import summarize

        cfg = engine.store.load()[1]
        cfg.llm.provider = "replay"
        cfg.llm.source = engine.state.run_id
        r = Engine(cfg)

        def deny(*args):
            raise AssertionError("回放不允许调用提供者")

        r.planner.plan_day = r.decider.decide = deny
        start = perf_counter()
        for command in ("create", "start", "social"):
            r.execute(command)
        r.execute("advance", target=r.limit)
        elapsed = round(perf_counter() - start, 4)
        result = summarize(r, report["start"], report["days"])
        assert result["digest"] == report["digest"]
        assert (
            result["integrity"] == [{"integrity_check": "ok"}]
            and not result["foreign_keys"]
        )
        ledger = r.gateway.ledger
        assert ledger.rows("pragma integrity_check") == [{"integrity_check": "ok"}]
        assert not ledger.rows("pragma foreign_key_check")
        count = ledger.rows("select count(*) n from replay_sources")[0]["n"]
        assert (
            count
            == report["adoptions"]
            == r.store.query(
                "select count(*) n from adoptions where run_id=?", (r.state.run_id,)
            )[0]["n"]
        )
        replays.append(
            {
                "replay_hits": count,
                "replay_seconds": elapsed,
                "replay_digest": result["digest"],
                "sqlite": "ok",
                "foreign_key_errors": 0,
            }
        )

    p32c_acceptance.main(replay)

    def read(folder, name):
        return json.loads((folder / f"{name}.json").read_text())

    smoke = read(out, "smoke")
    stage = smoke["stage"]
    assert smoke["adopted"] == stage["valid_responses"] == stage["dispatched"] == 5
    assert stage["unknown"] == smoke["real_requests"] == smoke["real_microyuan"] == 0
    assert not stage["blocked"] and smoke["maximum_reservation"] is None
    assert read(old, "smoke")["cases"] == [
        {k: v for k, v in c.items() if k != "adopted"} for c in smoke["cases"]
    ]
    assert read(old, "cases") == read(out, "cases")
    comparison = []
    for a, b in zip(
        read(old, "results")["runs"], read(out, "results")["runs"], strict=True
    ):
        before, after = a.pop("seconds"), b.pop("seconds")
        assert a == b, [k for k in a if a[k] != b.get(k)]
        comparison.append(
            {
                k: a[k]
                for k in (
                    "days",
                    "seed",
                    "events",
                    "episode_count",
                    "adoptions",
                    "digest",
                    "business",
                    "episodes",
                )
            }
            | {"seconds": after, "baseline_seconds": before}
        )
    assert len(comparison) == 6
    for run, check in zip(comparison, replays, strict=True):
        run.update(check)
    result = {
        "baseline": "edc94ac/reports/p32c",
        "runs": comparison,
        "controls_equal": True,
        "replay_hits": sum(c["replay"] for c in smoke["cases"]),
        "synthetic": stage,
        "adopted": smoke["adopted"],
        "real_requests": 0,
        "real_microyuan": 0,
        "paid_authorized": False,
        "upper_bound": smoke["upper_bound"],
        "blocks": smoke["block_reasons"],
    }
    (out / "comparison.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
