import socket
from pathlib import Path

import pytest
from eden.config import load
from eden.engine import Engine


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("禁止外部连接")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)


@pytest.fixture
def cfg(tmp_path):
    c = load(Path(__file__).resolve().parents[2] / "configs")
    c.database.path = str(tmp_path / "test.sqlite3")
    return c


@pytest.fixture
def engine(cfg):
    e = Engine(cfg)
    e.execute("create")
    return e
