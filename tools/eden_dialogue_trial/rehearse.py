from pathlib import Path
from tempfile import TemporaryDirectory

from eden.deepseek import strict
from eden.memory import compact
from eden.pilot import require

from .branch import h
from .journal import Trial, execute, read, runner

CASES = {
    "schedule": ["bye"],
    "farewell": ["bye"],
    "pass": ["pass", "greeting", "reply", "pass"],
    "relay": ["greeting", "relay", "relay", "relay"],
    "reply": ["greeting", "reply", "question", "reply"],
    "ordinary": ["question", "reply", "bye"],
    "farewell_reverse": ["greeting", "bye"],
    "silent": ["pass"] * 4,
    "late_farewell": ["greeting", "reply", "question", "bye"],
    "exit": ["greeting", "pass"],
    "share": ["share", "reply", "bye"],
    "early_exit": ["exit"],
    "one": ["greeting", "pass", "pass", "pass"],
}
FAULTS = [
    "timeout1",
    "timeout2",
    "timeout4",
    "duplicate",
    "invalid",
    "cache",
    "overrun",
    "fallback",
    "keys",
    "bool",
    "model",
    "broken",
    "cut",
    "http",
    "bool_usage",
    "split",
]


def fixture(case):
    script = CASES.get(case, CASES["reply"])

    def respond(t, a, menu, i):
        if case == "timeout4" and i < 4:
            return fixture("reply")(t, a, menu, i)
        status, raw = runner.fixture({"slot": i}, case)
        if case in FAULTS and case != "fallback":
            return status, raw
        intent = script[t - 1300]
        if case == "early_exit":
            intent = "exit"
        speaker = any(v[0] == "say" for v in menu.values())
        if not speaker:
            intent = (
                "wait"
                if case == "schedule"
                else "exit"
                if case == "exit" and t == 1301
                else "stay"
            )
        n = next(
            n for n, v in menu.items() if (v[1] if v[0] == "say" else v[0]) == intent
        )
        packet = strict(raw.decode())
        packet["choices"][0]["message"]["content"] = compact({"pick": n})
        return status, compact(packet).encode()

    return respond


def practice(day, reset, answers, names=None):
    results = {}
    for case in names or [*CASES, *FAULTS]:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "synthetic"
            m = {"mode": "synthetic", "case": case}

            def guard():
                require(not day.e.lock._is_owned())

            trial = Trial(folder, m, guard, simulate=fixture(case))
            output = execute(trial, day, reset, answers)
            replay = Trial(folder, m, guard, replay=True)
            require(output == execute(replay, day, reset, answers))
            if case in CASES:
                first = output["timeline"][0]
                if case in {"schedule", "farewell", "pass", "reply"}:
                    (cell,) = [
                        x
                        for x in h.public()["cells"]
                        if x["picks"] == list(first["choices"].values())
                    ]
                    require(
                        cell["effective"] == int(bool(first.get("sent")))
                        and cell["actions"] == list(first["selected"].values())
                    )
            else:
                output.pop("timeline")

            _, entries = read(folder, True)
            output["replay"] = {
                "checked": True,
                "events": len(entries),
                "matched_commits": sum(ev["kind"] == "commit" for ev in entries),
            }
            output["test_only"] = True
            results[case] = output
    return results
