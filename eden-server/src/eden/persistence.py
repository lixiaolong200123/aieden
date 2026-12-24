import sqlite3
from contextlib import closing
from pathlib import Path

from .config import Config
from .core import Conflict, RandomManager
from .models import Record, WorldState

DDL = """
CREATE TABLE IF NOT EXISTS runs(
 run_id TEXT PRIMARY KEY,branch_id TEXT,world_id TEXT,parent_snapshot TEXT,
 config_digest TEXT,config_json TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS adoptions(
 run_id TEXT REFERENCES runs, branch_id TEXT, batch_id TEXT, logical TEXT,
 context TEXT, adopted_attempt_id TEXT UNIQUE NOT NULL, commit_sequence INTEGER,
 PRIMARY KEY(run_id,batch_id,logical));
CREATE INDEX IF NOT EXISTS adopted ON adoptions(run_id,logical,context);
CREATE TABLE IF NOT EXISTS simulation_metadata(
 run_id TEXT PRIMARY KEY REFERENCES runs,version INTEGER,state TEXT);
CREATE TABLE IF NOT EXISTS world_snapshots(
 snapshot_id TEXT PRIMARY KEY,run_id TEXT REFERENCES runs,minute INTEGER,sequence INTEGER,state TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS saves ON world_snapshots(run_id,minute);
CREATE TABLE IF NOT EXISTS events(
 run_id TEXT REFERENCES runs,sequence INTEGER,minute INTEGER,kind TEXT,category TEXT,body TEXT,
 PRIMARY KEY(run_id,sequence));
CREATE TABLE IF NOT EXISTS private_log(
 run_id TEXT REFERENCES runs,ordinal INTEGER,owner_id TEXT,minute INTEGER,kind TEXT,
 source_sequence INTEGER,body TEXT,PRIMARY KEY(run_id,ordinal));
CREATE INDEX IF NOT EXISTS personal ON private_log(run_id,owner_id,kind,ordinal);
CREATE INDEX IF NOT EXISTS timeline ON events(run_id,minute);
"""
TABLES = ("residents", "rooms", "resources")


class Store:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.executescript(DDL)
            for table in TABLES:
                db.execute(
                    f"CREATE TABLE IF NOT EXISTS {table}(run_id TEXT REFERENCES runs,id TEXT,body TEXT,PRIMARY KEY(run_id,id))"
                )

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def commit(
        self,
        s: WorldState,
        c: Config,
        events: list[Record],
        saves: list[tuple],
        previous: tuple | None,
        parent: str | None,
        audit=(),
        adoptions=(),
    ) -> None:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if previous is None:
                db.execute(
                    "INSERT INTO runs(run_id,branch_id,world_id,parent_snapshot,config_digest,config_json) VALUES(?,?,?,?,?,?)",
                    (
                        s.run_id,
                        s.branch_id,
                        s.world_id,
                        parent,
                        c.digest(),
                        c.model_dump_json(),
                    ),
                )
            elif not db.execute(
                "SELECT 1 FROM simulation_metadata WHERE run_id=? AND version=?",
                previous,
            ).fetchone():
                raise Conflict("运行版本冲突，请重新载入")
            db.execute(
                "INSERT OR REPLACE INTO simulation_metadata VALUES(?,?,?)",
                (s.run_id, s.world_version, s.model_dump_json()),
            )
            db.executemany(
                "INSERT INTO adoptions VALUES(?,?,?,?,?,?,?)",
                [
                    (s.run_id, s.branch_id, *item, s.event_sequence)
                    for item in adoptions
                ],
            )
            for table in TABLES:
                db.executemany(
                    f"INSERT OR REPLACE INTO {table} VALUES(?,?,?)",
                    [
                        (s.run_id, k, v.model_dump_json())
                        for k, v in getattr(s, table).items()
                    ],
                )
            db.executemany("INSERT INTO private_log VALUES(?,?,?,?,?,?,?)", audit)
            db.executemany(
                "INSERT INTO events VALUES(?,?,?,?,?,?)",
                [
                    (
                        s.run_id,
                        e.sequence_number,
                        e.scheduled_minute,
                        e.event_type,
                        e.category,
                        e.model_dump_json(),
                    )
                    for e in events
                ],
            )
            db.executemany(
                "INSERT INTO world_snapshots(snapshot_id,run_id,minute,sequence,state) VALUES(?,?,?,?,?)",
                saves,
            )

    def query(self, sql: str, args: tuple = ()) -> list[dict]:
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(sql, args)]

    def snapshots(self, run_id: str | None = None) -> list[dict]:
        sql = (
            "SELECT snapshot_id,run_id,minute,sequence,created_at FROM world_snapshots"
        )
        return self.query(
            sql + (" WHERE run_id=?" if run_id else "") + " ORDER BY rowid DESC",
            (run_id,) if run_id else (),
        )

    def load(self, snapshot_id: str | None = None) -> tuple[WorldState, Config]:
        table = "world_snapshots" if snapshot_id else "simulation_metadata"
        where = "WHERE snapshot_id=?" if snapshot_id else ""
        rows = self.query(
            f"SELECT state,config_json FROM {table} t JOIN runs USING(run_id) {where} ORDER BY runs.rowid DESC LIMIT 1",
            (snapshot_id,) if snapshot_id else (),
        )
        if not rows:
            raise KeyError(snapshot_id or "世界")
        try:
            s = WorldState.model_validate_json(rows[0]["state"])
            c = Config.model_validate_json(rows[0]["config_json"])
            for key in RandomManager.streams:
                RandomManager.draw(s.random_states, key, [])
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise Conflict(
                "需要 v4 存档，不支持 v1/v2/v3，格式、版本或随机流无效"
            ) from exc
        cfg = c.simulation
        if (
            not cfg.start <= s.current_time <= cfg.end
            or (s.current_time == cfg.end) != (s.simulation_status == "finished")
            or s.seed != cfg.seed
            or set(s.residents) != {p.identity.resident_id for p in c.residents}
            or set(s.rooms) != {r.room_id for r in c.rooms}
            or set(s.resources) != {r.resource_id for r in c.resources}
        ):
            raise Conflict("存档与实验配置不一致")
        if s.config_digest != c.digest() or s.config_version != c.config_version:
            raise Conflict("配置版本或摘要不匹配")
        return s, c

    def history(
        self,
        run_id: str,
        start: int = 0,
        end: int = 2**63 - 1,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Record]:
        rows = self.query(
            "SELECT body FROM events WHERE run_id=? AND minute BETWEEN ? AND ? ORDER BY sequence LIMIT ? OFFSET ?",
            (run_id, start, end, limit, offset),
        )
        return [Record.model_validate_json(r["body"]) for r in rows]

    def private_history(self, run_id):
        """Read through the snapshot ancestry, never through a parent's future."""
        chunks = []
        limit = 2**63 - 1
        while run_id:
            chunks.append(
                self.query(
                    "SELECT * FROM private_log WHERE run_id=? AND ordinal<=? ORDER BY ordinal",
                    (run_id, limit),
                )
            )
            parents = self.query(
                """SELECT w.run_id,json_extract(w.state,'$.audit_sequence') AS cutoff
                FROM runs r JOIN world_snapshots w ON r.parent_snapshot=w.snapshot_id WHERE r.run_id=?""",
                (run_id,),
            )
            if not parents:
                break
            run_id, limit = parents[0]["run_id"], parents[0]["cutoff"]
        return [row for chunk in reversed(chunks) for row in chunk]
