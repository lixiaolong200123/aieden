"""Reproduce six offline trials and four de-identified controlled traces."""

import argparse
import json
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.config import load
from social_acceptance import root, trial


def traces():
    sys.path.insert(0, str(root / "eden-server/tests"))
    from eden.decisions import reference
    from test_p31 import dual, early, last_partner, protected
    from test_social import A, B, C, rows, setup, walk
    from test_social_privacy import marked

    output = {}
    aliases = {A: "甲", B: "乙", C: "丙"}
    for case in ("dual", "relay", "rest", "exit", "control"):
        with TemporaryDirectory() as tmp:
            cfg = load(root / "configs")
            cfg.database.path = str(Path(tmp) / "trial.sqlite")
            if case == "dual":
                capture = []
                e = dual(cfg, C, capture)
                assert last_partner(capture[-1]) == reference(B, C)
            elif case == "relay":
                e = marked(cfg, "[样本内容]", [])
                e.execute("advance", target=429)
            elif case == "rest":
                e = protected(cfg)
                assert e.state.position(A).current_activity == "rest"
            elif case == "exit":
                e = early(cfg)
            else:
                e = setup(cfg, walk)
                e.execute("advance", target=440)
                calls = [t for t, _, _ in rows(e, "decide") if 424 <= t < 439]
                assert not calls
            trace = []
            for row in e.store.private_history(e.state.run_id):
                owner = row["owner_id"]
                if row["kind"] == "episode":
                    v = json.loads(row["body"])["view"]
                    trace.append(dict(owner=aliases[owner], **v))
            output[case] = {
                "episodes": trace,
                "activities": [
                    dict(
                        actor=aliases[x.actor_id],
                        minute=x.scheduled_minute,
                        event=x.event_type,
                        **x.payload,
                    )
                    for x in e.store.history(e.state.run_id, limit=-1)
                    if x.event_type.startswith("ACTIVITY_")
                ],
                "decisions": [
                    {
                        "minute": t,
                        "actor": aliases[a],
                        "choice": x["choice"],
                        "reasons": x["reasons"],
                    }
                    for t, a, x in rows(e, "decide")
                ],
            }
    return output


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output-dir", type=Path, required=True)
    out = p.parse_args().output_dir
    out.mkdir(parents=True, exist_ok=True)
    attempts = []

    def deny(*args, **kwargs):
        attempts.append(1)
        raise AssertionError("offline only")

    socket.socket.connect = socket.socket.connect_ex = deny
    cases = traces()
    runs = []
    for days in (7, 30):
        a, b, c = [trial(days, seed) for seed in (1, 1, 2)]
        assert all(a[k] == b[k] for k in a if k not in ("seconds", "run_id"))
        assert a["digest"] != c["digest"]
        for r in (a, b, c):
            assert (
                r["calls"]["maintenance"]["total"]
                == r["calls"]["passive"]["total"]
                == 0
            )
            assert r["layers"]["inputs"]["memory_chars"]["max"] <= 1200
        runs.extend((a, b, c))
    assert not attempts
    for name, data in [
        ("cases", cases),
        (
            "results",
            {"python": sys.version, "network_attempts": len(attempts), "runs": runs},
        ),
    ]:
        (out / f"p31-{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2 if name == "cases" else None)
            + "\n",
            encoding="utf8",
        )


if __name__ == "__main__":
    main()
