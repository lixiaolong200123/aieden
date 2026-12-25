"""Force a late invoice-backed fault between reserve and sent."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from eden.core import Conflict
from eden.deepseek import MODEL, Adapter
from eden.flash_budget import Policy, Stage
from eden.smoke import prepare


def reproduce(root, after_sent=False):
    path = root / "stage"
    first, second = [Stage(path, Policy(x, 1000000, 6)) for x in ("one", "two")]
    calls = []

    def timeout(req):
        calls.append("one")
        raise httpx.ReadTimeout("synthetic")

    _, e = prepare(root / "first", "dual", 1)
    e.gateway.adapter = Adapter(
        first, httpx.MockTransport(timeout), lambda: "synthetic-only-value"
    )
    try:
        e.execute("step")
    except Conflict:
        pass
    row = first.db.execute("select * from charges").fetchone()
    assert (row["input_bound"], row["output_bound"], row["status"]) == (
        32768,
        256,
        "unknown",
    )
    key = row["attempt"]
    assert first.confirm(key, 66040)

    def late():
        first.receipt(
            key,
            {"prompt_tokens": 33000, "completion_tokens": 5, "total_tokens": 33005},
            MODEL,
            late=True,
        )

    def source():
        assert first.report()["reserved_count"] == 1
        if not after_sent:
            late()
        return "synthetic-only-value"

    def reply(req):
        calls.append("two")
        if after_sent:
            late()
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 5,
                    "total_tokens": 105,
                },
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": '{"pick":18}'},
                    }
                ],
            },
        )

    _, e = prepare(root / "second", "dual", 1)
    e.gateway.adapter = Adapter(second, httpx.MockTransport(reply), source)
    try:
        e.execute("step")
    except Conflict:
        pass
    row = second.db.execute("select * from charges where experiment='two'").fetchone()
    adopted = e.store.query(
        "select count(*) n from adoptions where adopted_attempt_id=?", (row["attempt"],)
    )[0]["n"]
    first.db.close()
    second.db.close()
    s = Stage(path, Policy("restart", 1000000, 6))
    r = s.report()
    assert r["block_reasons"] == ["input_bound"] and r["confirmed"] == 66040
    return {
        "synthetic": True,
        "transports": calls,
        "second_valid": row["valid"],
        "second_adopted": adopted,
        "second_cost": row["cost"],
        "second_status": row["status"],
        "reason": row["reason"],
        "restart": r,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(reproduce(Path(tmp)), indent=2))
