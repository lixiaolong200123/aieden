"""Synthetic timeout in an isolated world and stage."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from eden.core import Conflict
from eden.deepseek import Adapter
from eden.flash_budget import MODEL, Policy, Stage
from eden.smoke import prepare


def reproduce(first):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "stage"
        meta = {"model": MODEL, "body": "a" * 64}
        s = Stage(path, Policy("one", 1000000, 6))
        _, engine = prepare(Path(tmp), "dual", 1)

        def fail(request):
            raise httpx.ReadTimeout("synthetic")

        engine.gateway.adapter = Adapter(
            s, httpx.MockTransport(fail), lambda: "synthetic-only-value"
        )
        before = engine.state
        try:
            engine.execute("step")
        except Conflict:
            pass
        else:
            raise AssertionError("expected timeout")
        key, reserved, input_limit, output_limit = s.db.execute(
            "select attempt,reserved,input_bound,output_bound from charges"
        ).fetchone()
        assert (reserved, input_limit, output_limit) == (67584, 32768, 256)
        assert s.report()["unknown"] == 1
        usage = {"prompt_tokens": 33000, "completion_tokens": 5, "total_tokens": 33005}
        if first:
            assert s.confirm(key, 66040)
        s.receipt(key, usage, MODEL, late=True)
        if not first:
            assert s.confirm(key, 66040)
        r = s.report()
        row = dict(
            s.db.execute(
                "select status,usage,cost,missing_split,faults,valid from charges"
            ).fetchone()
        )
        events = [
            e[0] for e in s.db.execute("select state from transitions order by rowid")
        ]
        adopted = engine.store.query(
            "select count(*) n from adoptions where adopted_attempt_id=?", (key,)
        )[0]["n"]
        assert engine.state == before and adopted == 0
        s.db.close()
        t = Stage(path, Policy("two", 1000000, 6))
        assert t.report()["block_reasons"] == r["block_reasons"]
        try:
            t.reserve("b", 32768, meta)
        except Conflict:
            reserved = False
        else:
            reserved = True
        t.db.close()
        return {
            "synthetic": True,
            "invoice_first": first,
            "transitions": events,
            "row": row,
            "used": r["used"],
            "confirmed": r["confirmed"],
            "blocks": r["block_reasons"],
            "restarted_reserve": reserved,
            "adopted": adopted,
            "world_attached": True,
        }


if __name__ == "__main__":
    print(json.dumps([reproduce(x) for x in (True, False)], indent=2))
