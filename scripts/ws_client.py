import argparse

from eden.protocol import Snapshot, Update, wire
from websockets.sync.client import connect


def observe(url: str, count: int) -> None:
    with connect(url, proxy=None) as socket:
        for i in range(count):
            msg = wire.validate_json(socket.recv(timeout=30))
            if isinstance(msg, Snapshot):
                run, seq = msg.run_id, msg.sequence
            elif (
                not i
                or run != msg.run_id
                or msg.sequence != seq + int(isinstance(msg, Update))
            ):
                raise RuntimeError("序号异常，请重连")
            seq = msg.sequence
            print(
                msg.message_type,
                seq,
                msg.simulation_minute,
                getattr(msg, "event_type", ""),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws/v1/world")
    parser.add_argument("--count", type=int, default=3)
    args = parser.parse_args()
    observe(args.url, args.count)
