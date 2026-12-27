"""Read-only B-1 prefix. Stop before the first social dispatch."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import p34a2_route, p34a_run
from ..p34a2_budget import read
from ..p34b1 import run
from ..p34b2.engine import Trial, attach, payload
from ..pilot import require


class Captured(Exception):
    pass


def reproduce():
    record = read(run.root() / "bundle.json")["record"]
    out = {}
    for segmented in (False, True):
        for end in (500, 725):
            with (
                TemporaryDirectory() as tmp,
                run.runtime(),
                patch.object(p34a2_route, "Trial", Trial),
            ):
                e = attach(p34a_run.start(Path(tmp), record=record), "DYN", None)
                g = e.gateway
                invoke = g.invoke_batch

                def intercept(
                    s,
                    contexts,
                    kind,
                    requests,
                    *args,
                    g=g,
                    invoke=invoke,
                    segmented=segmented,
                ):
                    if s.current_time == 725:
                        out[str(segmented), 725] = {
                            a: payload(r)["inner_state"]
                            for a, r in requests.items()
                            if r.body
                        }
                        raise Captured
                    for a, r in requests.items():
                        row = g.describe(a, contexts[a], kind, r)
                        (saved,) = [
                            x
                            for x in record["decisions"]
                            if all(
                                x[k] == v for k, v in row.items() if k != "execution"
                            )
                        ]
                        require(not r.body)
                        g.tape[r.execution] = saved | {"execution": r.execution}
                    return invoke(s, contexts, kind, requests, *args)

                g.invoke_batch = intercept
                e.execute("start")
                e.execute("social")
                try:
                    while e._state.current_time < end:
                        t = (
                            min(
                                [end]
                                + [q.scheduled_minute for q in e._state.pending_events]
                            )
                            if segmented
                            else end
                        )
                        e.execute("advance", target=t)
                    require(end == 500)
                    out[str(segmented), 500] = g.people["A01"].snapshot()["values"]
                except Captured:
                    require(end == 725)
    return out


if __name__ == "__main__":
    print(reproduce())
