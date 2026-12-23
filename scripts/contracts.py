"""从实际输出模型生成 P1 契约。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from eden.config import load
from eden.engine import Engine
from eden.protocol import Error, Failure, header, snapshot, sync, update, wire

root = Path(__file__).resolve().parents[1]
shared = root / "shared"


def ts(d: dict) -> str:
    if "$ref" in d:
        return d["$ref"].split("/")[-1]
    if "const" in d:
        return json.dumps(d["const"])
    if "enum" in d:
        return " | ".join(map(json.dumps, d["enum"]))
    for key in ("oneOf", "anyOf"):
        if key in d:
            return " | ".join(ts(item) for item in d[key])
    match d.get("type"):
        case "array":
            return "Array<" + ts(d["items"]) + ">"
        case "object":
            if "properties" in d:
                return (
                    "{\n"
                    + "".join(f"  {k}: {ts(v)};\n" for k, v in d["properties"].items())
                    + "}"
                )
            return "{ [key: string]: " + ts(d["additionalProperties"]) + " }"
        case "integer":
            return "number"
        case "number" | "string" | "null" | "boolean":
            return d["type"]
        case _:
            raise ValueError(d)


def generate() -> tuple[dict, str]:
    schema = wire.json_schema(mode="serialization")
    schema["$defs"]["JsonValue"] = {
        "anyOf": [{"type": k} for k in ("null", "string", "number", "boolean")]
        + [
            {"type": "array", "items": {"$ref": "#/$defs/JsonValue"}},
            {"type": "object", "additionalProperties": {"$ref": "#/$defs/JsonValue"}},
        ]
    }
    for d in schema["$defs"].values():
        if "properties" in d:
            d["required"] = list(d["properties"])
    types = "// 由 scripts/contracts.py 生成\n" + "".join(
        f"export type {k} = {ts(d)};\n\n" for k, d in schema["$defs"].items()
    )
    return schema, types + "export type Message = " + ts(schema) + ";\n"


def write(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    schema, types = generate()
    write(shared / "schemas/world.json", schema)
    (shared / "world.ts").write_text(types, encoding="utf8")
    with TemporaryDirectory() as tmp:
        cfg = load(root / "configs")
        cfg.database.path = str(Path(tmp) / "demo.db")
        engine = Engine(cfg)
        engine.execute("create")
        first = snapshot(engine.state)
        event = engine.execute("move", actors=["A01"], room="LIVING_ROOM")[0]
        s = engine.state
        messages = [
            first,
            update(s, event),
            *[sync(s, k) for k in ("TIME_SYNC", "SIMULATION_STATUS", "HEARTBEAT")],
            Failure(
                **header(s), payload=Error(code="READ_ONLY", detail="请重连获取快照")
            ),
        ]
        for msg in messages:
            data = msg.model_dump()
            data["run_id"] = "demo"
            if msg is first:
                data["payload"]["world_id"] = "eden"
            write(shared / "examples" / (msg.message_type + ".json"), data)
        from eden.scenario import ReadingPlanner

        cfg.simulation.physiology.initial_hunger = 0.684
        reader = Engine(cfg)
        reader.planner = ReadingPlanner()
        reader.execute("create")
        rows = reader.execute("life", actors=["A01"])
        rows.extend(reader.execute("advance", target=514))
        messages = []
        for row in rows:
            data = update(reader.state, row).model_dump()
            data["run_id"] = "reading"
            messages.append(data)
        (shared / "examples" / "activity").mkdir(exist_ok=True)
        write(shared / "examples" / "activity" / "reading.json", messages)
