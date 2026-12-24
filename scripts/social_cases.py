"""Export three controlled acceptance fixtures and a v1 sample from committed data."""

import argparse
import json
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from eden.config import load
from eden.protocol import update, wire

root = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=root / "docs")
    parser.add_argument(
        "--example-dir", type=Path, default=root / "shared/examples/activity"
    )
    args = parser.parse_args()

    def deny(*args, **kwargs):
        raise AssertionError("offline only")

    socket.socket.connect = socket.socket.connect_ex = deny
    sys.path.insert(0, str(root / "eden-server/tests"))
    from test_social import decline_world, setup, walk
    from test_social_privacy import marked

    cases = {}
    public = []
    marker = uuid4().hex
    for key in ("walk", "decline", "relay"):
        with TemporaryDirectory() as tmp:
            c = load(root / "configs")
            c.database.path = str(Path(tmp) / "fixture.db")
            if key == "walk":
                e = setup(c, walk)
                e.execute("advance", target=500)
            elif key == "decline":
                e = decline_world(c)
            else:
                e = marked(c, marker, [])
                e.execute("advance", target=429)
            s = e.state
            history = e.store.history(s.run_id, limit=-1)
            logs = e.store.private_history(s.run_id)
            cases[key] = {
                "fixture": True,
                "run_id": s.run_id,
                "business": [
                    r.model_dump() for r in history if r.category == "business"
                ],
                "private": [
                    {**x, "body": json.loads(x["body"])}
                    for x in logs
                    if x["kind"]
                    in {
                        "proposal",
                        "meeting",
                        "conversation",
                        "utterance",
                        "personal_fact",
                        "progress",
                        "decide",
                    }
                ],
            }
            if key != "decline":
                messages = []
                for event in history:
                    m = update(s, event)
                    m.run_id = key
                    wire.validate_json(m.model_dump_json())
                    messages.append(m.model_dump())
                public.append(messages)
    assert marker not in str(public) and marker in str(cases["relay"])
    for directory, name, value in [
        (args.output_dir, "p2-3-cases.json", cases),
        (args.example_dir, "social.json", public),
    ]:
        directory.mkdir(exist_ok=True, parents=True)
        (directory / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )


if __name__ == "__main__":
    main()
