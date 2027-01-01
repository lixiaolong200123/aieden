import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
PROOF = "data/p34b2c3b-r-private/observation.json"
PINS = {
    "E": "4bc3c0789ffa277f5b4e485881cfdaa2228d7a2d",
    "A": "b88c81d18a95ec9b185aedcb20a52a72b5a71440",
    "B": "c36a9c29eaf5c72856f0cb1300555a436fefb0dd",
    "C": "802ccb5c81d9b973d0c07b476a3ed1f2cf8f88e7",
}
PACKAGES = {
    "A": "eden_crossday_verify",
    "B": "eden_crossday_window",
    "C": "eden_whisper_scope",
}


def check(ok, layer):
    if not ok:
        raise ValueError(layer)


def env(root):
    return {
        "PATH": os.defpath,
        "HOME": os.environ["HOME"],
        "USER": os.environ["USER"],
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "PYTHONPATH": f"{root}/eden-server/src:{root}",
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }


def git(*args, root=ROOT):
    return (
        subprocess.check_output(
            ["git", *args], env=env(root), cwd=root, stderr=subprocess.PIPE
        )
        .decode()
        .strip()
    )


def version(stage):
    check(
        Path.cwd() != ROOT
        and git("rev-parse", "HEAD", root=Path.cwd()) == PINS[stage]
        and not git("status", "--porcelain", "-uno", root=Path.cwd()),
        "checkout",
    )


@contextmanager
def checkout(stage):
    with TemporaryDirectory() as tmp:
        target = Path(tmp).resolve() / "code"
        git("clone", "--no-local", "--no-checkout", str(ROOT), str(target))
        git("checkout", "--detach", PINS[stage], root=target)
        yield target


def isolated(stage, action, *extra):
    with checkout(stage) as target:
        return subprocess.check_output(
            [
                sys.executable,
                "-B",
                str(Path(__file__).with_name("worker.py")),
                stage,
                action,
                *extra,
            ],
            cwd=target,
            env=env(target),
            text=True,
        ).strip()


def barrier(event, args):
    if (
        event == "os.link"
        or event.startswith("socket.")
        and event.split(".")[1]
        in {"connect", "sendto", "getaddrinfo", "gethostbyname", "sendmsg"}
    ):
        raise PermissionError("offline / no hardlinks")
    if event == "open" and isinstance(args[0], (str, bytes)):
        p = Path(os.fsdecode(args[0]))
        if p.name == ".env" or p.name.startswith(".env."):
            raise PermissionError("credentials")
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            protect(p)
    if event in {
        "os.remove",
        "os.rmdir",
        "os.chmod",
        "os.chown",
        "os.utime",
        "os.rename",
        "os.symlink",
        "os.mkdir",
    }:
        for p in args[:2] if event in {"os.rename", "os.symlink"} else args[:1]:
            if isinstance(p, (str, bytes)):
                protect(Path(os.fsdecode(p)))


def protect(p):
    if p.resolve().is_relative_to(Path.home()) or p.resolve().is_relative_to(ROOT):
        raise PermissionError("read only")
