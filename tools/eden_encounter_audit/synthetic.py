"""Public, deterministic fixtures. No private history is needed."""

from pathlib import Path
from tempfile import TemporaryDirectory

from eden.p34b1.run import runtime
from eden.p34b2a.report import metrics
from eden.p34b2a.validation import synthetic
from eden.p34b2b.people import Observed
from eden.pilot import require
from eden.projection import digest

from .probe import Probe
from .summary import timeline


def run():
    with TemporaryDirectory() as tmp, runtime():
        path = Path(tmp)
        d = synthetic(path / "base", "seek", 2)
        cp = d.checkpoint()
        day = Observed(path / "instrumented", cp, cp["scope"], level=2)
        probe = Probe(day)
        probe.run(cp)
        require(d.signature() == day.signature() and metrics(d) == metrics(day))
        parts = Observed(path / "parts", cp, cp["scope"], level=2)
        for target in (1155, 1219, 1269, 1351, 1860):
            parts.execute("advance", target=target)
        require(parts.finish() == d.signature())
        m = metrics(day)
        require(m["补充"] and m["目标命中"] == [1, 5])
        segments, people, _ = timeline(parts.minutes, {}, 1155, 1860)
        require(people == m["居留合计"])
        return {
            "synthetic": True,
            "segments": len(segments),
            "signature": digest([day.signature(), probe.events]),
            "arrival": m["补充"],
            "outbound": 0,
        }
