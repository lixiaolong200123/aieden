"""Artificial inputs only, including menus that cannot be offered in private chat."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.memory import compact
from eden.models import Item

from tools.eden_chat_boundary_audit.synthetic import guarded, scenario

from .projection import Own, check, explain, project, schedule


def example():
    return {
        "messages": [
            {"role": "system", "content": '仅返回 {"pick":编号}'},
            {
                "role": "user",
                "content": compact(
                    {
                        "minute": 90,
                        "room": "GARDEN",
                        "options": {
                            "exit": [[2, {"peer": "邻", "request": "甲"}]],
                            "wait": [[3, {}]],
                            "stay": [[1, {"peer": "邻", "request": "甲"}]],
                        },
                    }
                ),
            },
        ],
        "max_tokens": 256,
    }


def person():
    item = Item(goal="read", room="GARDEN", earliest=80, latest=120, duration=50)
    main = Item(
        goal="sleep", room="home", earliest=170, latest=600, duration=100, main=True
    )
    return Own(90, "GARDEN", "read", 12, (item, main), {}, 7)


def run():
    me = person()
    body = example()
    check(schedule(me, "wait", None)[1] == 7)
    check(schedule(replace(me, remaining=31), "wait", None)[1] == 60)
    check("暂停家务" in explain(replace(me, activity="chore"), "wait"))
    check("旁听" not in explain(replace(me, public=False), "exit"))
    check("阅读" not in explain(replace(me, activity="idle", remaining=0), "stay"))
    with guarded(), TemporaryDirectory() as tmp:
        cases = {}
        for name in (
            "reverse",
            "three",
            "third_exit",
            "private",
            "public",
            "due",
            "invalid",
            "conflict",
            "last",
            "last_bye",
            "active",
            "system",
            "both",
            "day_end",
        ):
            row = scenario(Path(tmp) / name, name, False)
            cases[name] = {
                "end": row["end"],
                "heard": len(row["heard"]),
                "flag": row["finish"],
            }
        check(cases["third_exit"]["heard"] == 2 and cases["private"]["heard"] == 1)
        check(cases["active"]["heard"] == 0 and cases["last_bye"]["flag"] == "natural")
        check(cases["last"]["flag"] == "limit" and cases["invalid"]["heard"] == 0)
    return {
        "status": "synthetic",
        "engine": cases,
        "before": body,
        "after": project(body, me),
    }
