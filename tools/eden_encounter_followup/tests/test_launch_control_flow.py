"""Isolated offline end-to-end tests of the real control.launch() path and OS lock contention.

Zero external network access, zero real API keys, zero writes to the real 4E directory.
Only external boundaries (TTY, simulated owner input, fake rotated key, temp ledger dir,
and lowest-level httpx.AsyncHTTPTransport.handle_async_request) are substituted.
"""

import builtins
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from unittest.mock import patch

import httpx
import pytest
from eden.deepseek import strict
from eden.memory import compact
from eden.pilot import offline, require
from eden.projection import digest

from tools.eden_effects_trial import ledger as disk
from tools.eden_encounter_followup import control, history, journal


def _host_available():
    try:
        with history.host_evidence_lock():
            return True
    except (history.Incomplete, PermissionError, OSError):
        return False


HOST_AVAILABLE = _host_available()
FAKE_SECRET = "test-fake-rotated-key-0123456789abcdef"


def _is_committed_4er_release():
    try:
        control.release()
        return (
            control.PIN.is_file()
            and digest(json.loads(control.PIN.read_bytes())) != control.OLD_4E_REVIEW
        )
    except Exception:  # noqa: BLE001
        return False


@contextmanager
def _block_real_sockets():
    """Independent network guard ensuring zero real sockets can ever connect."""

    def _forbid(*args, **kwargs):
        raise RuntimeError("real network socket forbidden in isolated launch test")

    with (
        patch.object(socket.socket, "connect", side_effect=_forbid),
        patch.object(socket.socket, "connect_ex", side_effect=_forbid),
        patch.object(socket, "create_connection", side_effect=_forbid),
    ):
        yield


def _pick_from_request(req_body, mode_script, slot):
    """Choose a legal display pick from the exact serialized wire request body."""
    user_data = strict(req_body["messages"][1]["content"])
    minute = user_data["minute"]
    options = user_data["options"]
    flat = {}
    for kind, rows in options.items():
        for pick, fields in rows:
            flat[pick] = (kind, fields)

    if mode_script == "single_pick3":
        require(minute == 1304)
        return 3

    if mode_script in ("full_12_bilateral", "second_timeout_in_batch"):
        if minute == 1304:
            return 2
        if minute == 1305:
            return next(n for n, (k, _) in sorted(flat.items()) if k == "talk")
        if minute == 1306:
            if any(k == "accept" for k, _ in flat.values()):
                return next(n for n, (k, _) in sorted(flat.items()) if k == "accept")
            return next(n for n, (k, _) in sorted(flat.items()) if k == "continue")
        if any(k == "say" for k, _ in flat.values()):
            return next(n for n, (k, _) in sorted(flat.items()) if k == "say")
        if any(k == "stay" for k, _ in flat.values()):
            return next(n for n, (k, _) in sorted(flat.items()) if k == "stay")
        return next(n for n, (k, _) in sorted(flat.items()) if k == "continue")

    raise ValueError(f"unknown script: {mode_script}")


def _make_http_response(req, pick, slot):
    u = {
        "prompt_tokens": 1200,
        "completion_tokens": 5,
        "total_tokens": 1205,
        "prompt_cache_hit_tokens": 512,
        "prompt_cache_miss_tokens": 688,
    }
    packet = {
        "id": f"sim-launch-4er-{slot}",
        "model": "deepseek-flash",
        "object": "chat.completion",
        "system_fingerprint": "sim-launch-fp",
        "created": 1700001000 + slot,
        "usage": u,
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": compact({"pick": pick})},
            }
        ],
    }
    return httpx.Response(200, content=compact(packet).encode(), request=req)


def run_isolated_launch_scenario(
    tmp_path,
    scenario,
    *,
    reject_approval=False,
    timeout_on_slot=None,
    drift_hook=None,
    tamper_verify=False,
    fail_disk_write=False,
):
    """Execute REAL control.launch() in strict isolation and return telemetry dict."""
    real_dir = control.directory()
    real_marker = disk.marker(real_dir)
    require(not os.path.lexists(real_dir) and not os.path.lexists(real_marker))

    # Capture real host historical inventory before test
    with offline():
        before_hist = history.verify_history()["host_inventory_digest"]

    tmp_path.mkdir(parents=True, exist_ok=True)
    temp_dir = (tmp_path / f"led_{scenario}").resolve()
    require(temp_dir != real_dir and temp_dir.is_relative_to(tmp_path.resolve()))

    # Use REAL control.release() & control.PIN whenever HEAD is already a committed 4E-R release!
    committed_release = _is_committed_4er_release()
    temp_pin_path = None
    stub_head = None
    if not committed_release:
        with offline():
            snap_tmp = control.prepare_snapshot()
        temp_pin_path = tmp_path / "candidate_design.json"
        temp_pin_path.write_text(
            json.dumps(snap_tmp["design"], ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        stub_head = history.git("rev-parse", "HEAD")

    telemetry = {
        "scenario": scenario,
        "used_real_release_gate": committed_release,
        "outer_lock_acquisitions": 0,
        "nested_lock_acquisitions": 0,
        "lock_releases": 0,
        "manifest_under_lock_calls": 0,
        "manifest_ms": [],
        "approval_prompts": 0,
        "key_double_calls": 0,
        "simulated_wire_dispatches": 0,
        "real_network_sockets": 0,
        "real_key_reads": 0,
    }

    lock_depth = 0
    orig_exclusive = history.exclusive

    @contextmanager
    def tracked_exclusive(pfx):
        nonlocal lock_depth
        if lock_depth > 0:
            telemetry["nested_lock_acquisitions"] += 1
        else:
            telemetry["outer_lock_acquisitions"] += 1
        lock_depth += 1
        try:
            with orig_exclusive(pfx) as handle:
                yield handle
        finally:
            lock_depth -= 1
            telemetry["lock_releases"] += 1

    orig_manifest_under_lock = control.manifest_under_lock

    def tracked_manifest(lease, snapshot):
        t0 = time.perf_counter()
        if drift_hook is not None:
            drift_hook("manifest_under_lock", telemetry)
        res = orig_manifest_under_lock(lease, snapshot)
        telemetry["manifest_under_lock_calls"] += 1
        telemetry["manifest_ms"].append(round((time.perf_counter() - t0) * 1000.0, 2))
        return res

    # Capture manifest values during approve() so simulated owner enters exact live strings
    live_m_ref = {}
    orig_approve = control.approve

    def wrapped_approve(m):
        live_m_ref["m"] = m
        return orig_approve(m)

    def sim_input(prompt):
        telemetry["approval_prompts"] += 1
        idx = telemetry["approval_prompts"]
        m = live_m_ref["m"]
        if drift_hook is not None:
            drift_hook(f"approve_prompt_{idx}", telemetry)
        if reject_approval and idx == 1:
            return "WRONG_COMMIT WRONG_REVIEW 240000 12"
        if idx == 1:
            return (
                f"{m['release']} {m['review']} {journal.LIMIT} {journal.MAX_DISPATCHES}"
            )
        if idx == 2:
            terms = control.plan4c.SERVICE
            return f"{terms['model']} {terms['service']} 0.04 2 8 0.02 1 4"
        if idx == 3:
            return f"{journal.PAST} {journal.PAST} 0 0"
        if idx == 4:
            return f"4E-R 三人A01A02A03 1 {journal.MAX_DISPATCHES} {journal.LIMIT} 已轮换 承担 {digest(m)}"
        raise AssertionError(f"unexpected prompt {idx}: {prompt}")

    def sim_key():
        telemetry["key_double_calls"] += 1
        return FAKE_SECRET

    async def fake_handle_async_request(self, req):
        telemetry["simulated_wire_dispatches"] += 1
        slot = telemetry["simulated_wire_dispatches"]
        # Confirm exact auth header and URL from real Pilot.exchange
        require(str(req.url) == control.plan4c.SERVICE["endpoint"])
        require(req.headers.get("authorization") == f"Bearer {FAKE_SECRET}")
        if timeout_on_slot is not None and slot == timeout_on_slot:
            raise httpx.ReadTimeout("simulated read timeout", request=req)
        body = strict(req.content.decode("utf-8"))
        pick = _pick_from_request(body, scenario, slot)
        return _make_http_response(req, pick, slot)

    orig_git = history.git

    def patched_git(*args, **kwargs):
        if (
            not committed_release
            and len(args) == 2
            and args[0] == "show"
            and args[1].endswith(":reports/p34b2c4e-r/design.json")
        ):
            return temp_pin_path.read_text().strip()
        return orig_git(*args, **kwargs)

    orig_disk_write = disk.write
    write_counter = {"n": 0}

    def maybe_fail_write(path, value):
        write_counter["n"] += 1
        if fail_disk_write and write_counter["n"] >= 4:
            raise OSError("simulated disk write failure")
        return orig_disk_write(path, value)

    orig_verify = control.verify

    def maybe_tamper_verify():
        if tamper_verify and (temp_dir / "proof").is_file():
            # Corrupt proof after launch completes to verify post-run verification catches it
            proof_path = temp_dir / "proof"
            os.chmod(proof_path, 0o600)
            proof_path.write_text('{"count":1,"head":"' + "0" * 64 + '"}\n')
        return orig_verify()

    patches = [
        _block_real_sockets(),
        patch.object(control, "directory", return_value=temp_dir),
        patch.object(history, "exclusive", tracked_exclusive),
        patch.object(control, "manifest_under_lock", tracked_manifest),
        patch.object(control, "approve", wrapped_approve),
        patch.object(builtins, "input", side_effect=sim_input),
        patch.object(sys.stdin, "isatty", return_value=True),
        patch.object(sys.stdout, "isatty", return_value=True),
        patch.object(control.c4c.old, "environment", return_value=True),
        patch.object(control.c4c, "key", side_effect=sim_key),
        patch.object(
            httpx.AsyncHTTPTransport, "handle_async_request", fake_handle_async_request
        ),
        patch.object(disk, "write", side_effect=maybe_fail_write),
        patch.object(control, "verify", side_effect=maybe_tamper_verify),
    ]
    if not committed_release:
        patches.extend(
            [
                patch.object(control, "PIN", temp_pin_path),
                patch.object(control, "release", return_value=stub_head),
                patch.object(history, "git", side_effect=patched_git),
            ]
        )

    from contextlib import ExitStack

    exc_caught = None
    report = None
    with ExitStack() as stack:
        for ctx in patches:
            stack.enter_context(ctx)
        try:
            report = control.launch()
        except Exception as exc:  # noqa: BLE001
            exc_caught = exc

    # Verify zero real directory writes & unchanged host evidence inventories
    require(not os.path.lexists(real_dir) and not os.path.lexists(real_marker))
    with offline():
        after_hist = history.verify_history()["host_inventory_digest"]
    require(before_hist == after_hist)

    telemetry["exception"] = type(exc_caught).__name__ if exc_caught else None
    telemetry["exception_detail"] = str(exc_caught) if exc_caught else None
    telemetry["temp_ledger_exists"] = temp_dir.exists()
    telemetry["temp_marker_exists"] = disk.marker(temp_dir).exists()
    telemetry["temp_proof_exists"] = (temp_dir / "proof").is_file()
    telemetry["host_inventory_unchanged"] = True
    telemetry["real_dir_untouched"] = True
    return report, telemetry, temp_dir


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_launch_full_12_request_path(tmp_path):
    """End-to-end launch(): 12 dispatches (7 batches 1+1+2+2+2+2+2), sealed, 0 nested locks."""
    report, tel, temp_dir = run_isolated_launch_scenario(tmp_path, "full_12_bilateral")
    assert tel["exception"] is None, tel
    assert tel["nested_lock_acquisitions"] == 0
    assert tel["outer_lock_acquisitions"] >= 3  # prep + launch + post-verify sequential
    assert tel["outer_lock_acquisitions"] == tel["lock_releases"]
    assert tel["approval_prompts"] == 4
    assert tel["key_double_calls"] == 1
    assert tel["simulated_wire_dispatches"] == 12
    assert tel["temp_proof_exists"] is True

    assert report["status"] == "complete"
    assert report["batches"] == 7
    assert report["attempts"] == 12
    assert report["valid"] == 12
    assert report["world_adoptions"] == 12
    assert report["last_committed_minute"] == 1860
    assert report["re_encounter"]["achieved"] is True
    assert report["first_new_conversation"]["strict_bilateral"] is True
    assert report["first_new_conversation"]["ordinary_bilateral"] is True
    assert report["unknown"] == 0
    assert report["sealed"] is True

    # Attempting a second launch on the already-consumed directory MUST fail immediately!
    with (
        patch.object(control, "directory", return_value=temp_dir),
        patch.object(control.c4c.old, "environment", return_value=True),
        pytest.raises(Exception),  # noqa: B017
    ):
        control.launch()


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_launch_single_request_natural_end(tmp_path):
    """End-to-end launch(): Pick 3 -> 1 dispatch -> natural 1860, no re-encounter."""
    report, tel, _ = run_isolated_launch_scenario(tmp_path, "single_pick3")
    assert tel["exception"] is None, tel
    assert tel["nested_lock_acquisitions"] == 0
    assert tel["outer_lock_acquisitions"] == tel["lock_releases"]
    assert tel["simulated_wire_dispatches"] == 1
    assert report["status"] == "complete"
    assert report["attempts"] == 1
    assert report["re_encounter"]["achieved"] is False
    assert report["sealed"] is True


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_launch_owner_rejects_approval(tmp_path):
    """Owner rejects approval -> 0 key reads, 0 consumption markers, 0 dispatches, lock released."""
    report, tel, _ = run_isolated_launch_scenario(
        tmp_path, "single_pick3", reject_approval=True
    )
    assert report is None
    assert tel["exception"] is not None
    assert tel["nested_lock_acquisitions"] == 0
    assert tel["outer_lock_acquisitions"] == tel["lock_releases"]
    assert tel["key_double_calls"] == 0
    assert tel["simulated_wire_dispatches"] == 0
    assert tel["temp_marker_exists"] is False
    assert tel["temp_ledger_exists"] is False


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_launch_second_request_timeout_no_half_commit(tmp_path):
    """Slot 4 (2nd in 1306 batch) times out -> 1st fee kept, 2nd unknown risk, 0 half-commit."""
    report, tel, _ = run_isolated_launch_scenario(
        tmp_path, "second_timeout_in_batch", timeout_on_slot=4
    )
    assert tel["exception"] is None, tel
    assert tel["nested_lock_acquisitions"] == 0
    assert tel["outer_lock_acquisitions"] == tel["lock_releases"]
    assert tel["simulated_wire_dispatches"] == 4
    assert report["status"] == "timeout"
    assert report["attempts"] == 4
    assert report["valid"] == 3
    assert report["world_adoptions"] == 2
    assert report["abandoned_valid"] == 1
    assert report["last_committed_minute"] == 1305
    assert report["peak_estimate"] > 0
    assert report["unknown"] > 0
    assert report["sealed"] is True


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_launch_cross_process_real_os_lock_contention(tmp_path):
    """Real independent OS subprocess holds project lock -> launch() fails with BlockingIOError."""
    ready_file = tmp_path / "lock_held"
    release_file = tmp_path / "release_now"
    holder_script = f"""
import time
from pathlib import Path
from eden import pilot_local
from eden.p33br_audit import Prefix
from eden.p33br_budget import exclusive

prefix = Prefix(pilot_local.directory())
with exclusive(prefix):
    Path({str(ready_file)!r}).write_text("held")
    while not Path({str(release_file)!r}).exists():
        time.sleep(0.05)
"""
    env = {
        "PATH": os.defpath,
        "PYTHONPATH": f"{history.ROOT / 'eden-server/src'}:{history.ROOT}",
        "HOME": os.environ.get("HOME", ""),
        "USER": os.environ.get("USER", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, "-B", "-c", holder_script],
        cwd=history.ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        for _ in range(100):
            if ready_file.exists():
                break
            time.sleep(0.05)
        assert ready_file.exists(), f"holder failed: {proc.stderr.read()}"

        # While external OS process holds lock, project_lock() fails immediately with BlockingIOError!
        with pytest.raises(BlockingIOError), history.project_lock():
            pass

        # And real launch() cannot proceed or consume anything
        temp_dir = (tmp_path / "contended_launch").resolve()
        with (
            patch.object(control, "directory", return_value=temp_dir),
            patch.object(control.c4c.old, "environment", return_value=True),
            pytest.raises(BlockingIOError),
        ):
            control.launch()
        assert not disk.marker(temp_dir).exists()
        assert not temp_dir.exists()
    finally:
        release_file.write_text("go")
        proc.wait(timeout=10)

    # Once child process exits, lock is released cleanly and acquirable again
    with history.project_lock() as lease:
        assert lease.verify() is True
    assert lease.active is False


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_launch_midflight_drift_and_post_dispatch_cancel(tmp_path):
    """Test drift at: (1) prep->lock source drift, (2) during approval date drift, (3) pre-dispatch host evidence drift, (4) post-dispatch pre-wire cancel."""
    # 1. Source drift between offline prep and entering launch lock -> rejected at first manifest_under_lock before approval!
    orig_sources = control.sources
    src_drift = {"active": False}

    def drifting_sources():
        return "f" * 64 if src_drift["active"] else orig_sources()

    def flip_source(stage, tel):
        if stage == "manifest_under_lock" and tel["manifest_under_lock_calls"] == 0:
            src_drift["active"] = True

    with patch.object(control, "sources", side_effect=drifting_sources):
        rep1, tel1, _ = run_isolated_launch_scenario(
            tmp_path / "drift_source", "single_pick3", drift_hook=flip_source
        )
    assert rep1 is None
    assert tel1["exception"] is not None
    assert tel1["approval_prompts"] == 0
    assert tel1["key_double_calls"] == 0
    assert tel1["simulated_wire_dispatches"] == 0
    assert tel1["temp_marker_exists"] is False
    assert tel1["outer_lock_acquisitions"] == tel1["lock_releases"]

    # 2. Date drift during approval -> caught by post-approval guard() BEFORE key/consumption!
    date_state = {"val": "2026-12-31"}

    def drift_during_approval(stage, tel):
        if stage == "approve_prompt_4":
            date_state["val"] = "2027-01-01"

    with patch.object(control, "today", side_effect=lambda: date_state["val"]):
        rep2, tel2, _ = run_isolated_launch_scenario(
            tmp_path / "drift_approve", "single_pick3", drift_hook=drift_during_approval
        )
    assert rep2 is None
    assert tel2["exception"] is not None
    assert tel2["key_double_calls"] == 0
    assert tel2["simulated_wire_dispatches"] == 0
    assert tel2["temp_marker_exists"] is False
    assert tel2["outer_lock_acquisitions"] == tel2["lock_releases"]

    # 3. Historical evidence inventory drift right before slot 1 dispatch -> caught before dispatch (0 dispatches, 0 wire calls, sealed)!
    orig_host_verify = history.verify_host_evidence_under_lock
    host_drift = {"active": False}

    def drifting_host(lease, root=history.ROOT):
        res = orig_host_verify(lease, root)
        if host_drift["active"]:
            host_drift["active"] = False
            return res | {"host_inventory_digest": "e" * 64}
        return res

    def flip_host(stage, tel):
        # Calls inside launch: 0(initial), 1(post-approve), 2(Trial init), 3(pre-batch -> flip!)
        if stage == "manifest_under_lock" and tel["manifest_under_lock_calls"] == 3:
            host_drift["active"] = True

    with patch.object(
        history, "verify_host_evidence_under_lock", side_effect=drifting_host
    ):
        rep_h, tel_h, _ = run_isolated_launch_scenario(
            tmp_path / "drift_host", "single_pick3", drift_hook=flip_host
        )
    assert tel_h["exception"] is None, tel_h
    assert tel_h["simulated_wire_dispatches"] == 0
    assert rep_h["status"] == "guard"
    assert rep_h["attempts"] == 0
    assert rep_h["unknown"] == 0
    assert rep_h["sealed"] is True
    assert tel_h["outer_lock_acquisitions"] == tel_h["lock_releases"]

    # 4. Date drift AFTER dispatch record written to ledger, BEFORE wire transport (triggers cancel, 0 wire calls!)
    # Calls inside launch: 0(initial), 1(post-approve), 2(Trial init), 3(batch), 4(pre-dispatch), 5(post-dispatch -> flip!)
    date_state2 = {"val": "2026-12-31"}

    def drift_after_dispatch_before_wire(stage, tel):
        if stage == "manifest_under_lock" and tel["manifest_under_lock_calls"] == 5:
            date_state2["val"] = "2027-01-01"

    with patch.object(control, "today", side_effect=lambda: date_state2["val"]):
        rep3, tel3, temp_dir3 = run_isolated_launch_scenario(
            tmp_path / "drift_cancel",
            "single_pick3",
            drift_hook=drift_after_dispatch_before_wire,
        )
    assert tel3["exception"] is None, tel3
    assert tel3["simulated_wire_dispatches"] == 0
    assert rep3["status"] == "guard"
    assert rep3["attempts"] == 0
    assert rep3["unknown"] == 0
    assert rep3["sealed"] is True
    _, evs3 = journal.read(temp_dir3, sealed=True)
    assert any(e["kind"] == "cancel" for e in evs3)
    assert tel3["outer_lock_acquisitions"] == tel3["lock_releases"]

    # 5. Wire body mutation before dispatch -> caught by Pilot.exchange / guard quote check, 0 wire calls!
    orig_quote = journal.estimate

    def tamper_quote_once(body):
        q = orig_quote(body)
        if tel_ref["n"] >= 1:
            tel_ref["n"] = 0
            return q | {"sha256": "0" * 64}
        return q

    tel_ref = {"n": 0}

    def flip_body(stage, tel):
        if stage == "manifest_under_lock" and tel["manifest_under_lock_calls"] == 4:
            tel_ref["n"] += 1

    with patch.object(journal, "estimate", side_effect=tamper_quote_once):
        rep_b, tel_b, _ = run_isolated_launch_scenario(
            tmp_path / "drift_body", "single_pick3", drift_hook=flip_body
        )
    assert tel_b["exception"] is None, tel_b
    assert tel_b["simulated_wire_dispatches"] == 0
    assert rep_b["status"] == "guard"
    assert rep_b["attempts"] == 0
    assert rep_b["unknown"] == 0
    assert rep_b["sealed"] is True
    assert tel_b["outer_lock_acquisitions"] == tel_b["lock_releases"]


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_launch_post_verify_failure_and_storage_failure(tmp_path):
    """Post-run verify failure & ledger write failure abort cleanly, release lock, never retry."""
    # Post-run verify failure (tampered proof)
    rep_v, tel_v, temp_v = run_isolated_launch_scenario(
        tmp_path / "post_verify_fail", "single_pick3", tamper_verify=True
    )
    assert rep_v is None
    assert tel_v["exception"] is not None
    assert tel_v["outer_lock_acquisitions"] == tel_v["lock_releases"]
    assert disk.marker(temp_v).exists()

    # Storage write failure during execution
    rep_d, tel_d, temp_d = run_isolated_launch_scenario(
        tmp_path / "disk_write_fail", "single_pick3", fail_disk_write=True
    )
    assert rep_d is None
    assert tel_d["exception"] == "OSError"
    assert tel_d["outer_lock_acquisitions"] == tel_d["lock_releases"]
    assert tel_d["simulated_wire_dispatches"] == 0
    assert disk.marker(temp_d).exists()


@pytest.mark.skipif(
    not HOST_AVAILABLE, reason="Host historical ledgers not readable in sandbox"
)
def test_preflight_locked_self_check():
    """Preflight exercises real single-lock manifest/handoff self-check with 0 nested locks."""
    with offline():
        pf = control.preflight()
    assert pf["stage"] == "P3.4B-2C-4E-R"
    assert pf["max_dispatches"] == 12
    assert pf["stage_limit"] == 240000
    assert pf["rejected_old_4e_review"] == history.OLD_4E_REVIEW
    assert pf["authorized"] is False
    assert pf["eligible"] is False
    assert pf["dispatch"] is False
    assert pf["outbound"] == 0
    assert pf["key_reads"] == 0
    lsc = pf["lock_self_check"]
    assert lsc["outer_acquisitions"] == 1
    assert lsc["nested_acquisitions"] == 0
    assert lsc["locked_host_ok"] is True
    assert lsc["locked_handoff_ok"] is True
    assert lsc["released_cleanly"] is True
