"""Crash only the isolated replay peers. No keyboard APIs, UI, or services."""
from contextlib import ExitStack
import mmap
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time
import unittest
import uuid

from native.build import _compile, build_ps2_trial


# The first two bytes are independent, shared gate and class settings.
CLEAR = (0, 0)
BLOCKED = (1, 1)


class Ps2Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        cls.exe = _compile(Path(build.name) / "Replay.exe", [
            root / "native/KeyboardPolicy.cs", root / "native/Ps2Kb2Hid.cs",
            root / "native/Ps2Layout.cs", root / "native/Ps2Protocol.cs", root / "tests/Ps2Reports.cs",
            root / "tools/Ps2QueryPlan.cs",
            root / "tests/Ps2Kb2HidSmoke.cs"], [], True)

    def check_model(self, *args):
        with tempfile.TemporaryDirectory() as work:
            subprocess.run([self.exe, *args], cwd=work, check=True, timeout=8,
                           creationflags=subprocess.CREATE_NO_WINDOW)

    def test_binding_timing_and_failed_writes(self):
        self.check_model()

    def test_descriptor_contract(self):
        self.check_model("layout")

    def test_fixed_query_plan_without_live_transport(self):
        self.check_model("query-only")

    def test_interrupted_query_and_delayed_peer_reply(self):
        self.check_model("interrupted-query")

    def test_preview_guard_timeout_manual_crash_and_ui_exit(self):
        with tempfile.TemporaryDirectory() as work:
            exe = build_ps2_trial(work)
            for action in ("manual", "crash", "eof", "timeout"):
                with self.subTest(action=action), subprocess.Popen(
                    [exe, "--simulate"], cwd=work, stdin=subprocess.PIPE,
                    env=dict(os.environ, TEMP=work, TMP=work),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                    start = time.monotonic()
                    self.assertTrue(proc.stdout.readline().startswith(b"active "))
                    if action in ("manual", "crash"):
                        args = ["--restore"] if action == "manual" else ["--simulate-crash", str(proc.pid)]
                        subprocess.run([exe, *args], check=True, timeout=3,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
                    elif action == "eof":
                        proc.stdin.close()
                    self.assertEqual(proc.wait(timeout=8), 0)
                    reason = "manual" if action == "eof" else action
                    self.assertEqual(proc.stdout.read().splitlines()[-1], f"restored {reason}".encode())
                    if action == "timeout":
                        self.assertGreaterEqual(time.monotonic()-start, 3)
                    self.assertFalse(list(Path(work).glob("*.pending")))

    def test_pair_sequence_with_file_handles_only(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as build:
            exe = _compile(Path(build) / "PairFixture.exe", [
                root / "tools/Ps2PairCheck.cs", root / "tests/Ps2PairFixture.cs"], [], True)
            for fault, trace in [("", "BPA"), ("changed", "B"), ("failed", "BP"),
                                 ("different", "BP"), ("late", "BPA")]:
                with self.subTest(fault=fault), tempfile.TemporaryDirectory() as work:
                    if fault:
                        (Path(work) / fault).touch()
                    run = subprocess.run([exe, "--pair"], cwd=work, capture_output=True,
                                         timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(run.returncode, 1 if fault else 0, run.stderr)
                    self.assertEqual((Path(work) / "trace").read_text(), trace)
                    self.assertEqual(b"PASS" in run.stdout, not fault)
            for fault, trace in [("", "B"+"PA"*4+"A"+"PA"*2), ("idle-change", "B"+"PA"*4+"A"),
                                 ("held-failure", "BPAP")]:
                with self.subTest(endurance=fault), tempfile.TemporaryDirectory() as work:
                    if fault:
                        (Path(work) / fault).touch()
                    run = subprocess.run([exe, "--endurance"], cwd=work, capture_output=True,
                                         timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(run.returncode, 1 if fault else 0, run.stderr)
                    self.assertEqual((Path(work) / "trace").read_text(), trace)
                    self.assertEqual(b"PASS" in run.stdout, not fault)
                    self.assertFalse((Path(work) / "peer").exists())
                    if not fault:
                        self.assertEqual(run.stdout.count(b"mode=forced exited=-1"), 3)
                        self.assertEqual(run.stdout.count(b"mode=normal exited=0"), 3)

    def test_protocol_ownership_and_freshness(self):
        self.check_model("reports")

    def test_lost_acknowledgement_and_readback(self):
        self.check_model("replies")

    def test_11_and_12_byte_replies(self):
        self.check_model("widths")

    def test_buffer_capacity_and_completed_byte_count(self):
        self.check_model("transfers")

    def test_recovery_backoff_and_ownership(self):
        self.check_model("outage")

    def test_recovery_reopens_failed_channels_without_adopting_a_new_owner(self):
        self.check_model("channels")

    def test_sleep_notification_and_same_stack_resume(self):
        self.check_model("power")

    def test_stack_rebuild_and_reused_instance_id(self):
        self.check_model("rebuild")

    def test_observation_cannot_authorize_a_transition(self):
        self.check_model("observe")

    def test_retained_connection_identity_and_reopen_failure(self):
        self.check_model("standby")

    def test_invalidate_retained_connection_during_every_recovery_exchange(self):
        self.check_model("interrupted-standby")

    def replay(self, fault):
        with ExitStack() as stack:
            work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            journal = work / "recovery"
            backing = stack.enter_context((work / "board").open("w+b"))
            backing.truncate(32)
            board = stack.enter_context(mmap.mmap(backing.fileno(), 32))

            def state():
                return struct.unpack_from("<BB", board)

            session = uuid.uuid4().hex

            def launch(role):
                proc = stack.enter_context(subprocess.Popen(
                    [self.exe, role, session], cwd=work, creationflags=subprocess.CREATE_NO_WINDOW))
                stack.callback(lambda: proc.kill() if proc.poll() is None else None)
                return proc

            def wait_state(expected):
                until = time.monotonic() + 4
                while time.monotonic() < until:
                    if state() == expected:
                        return
                    time.sleep(.01)
                self.fail(f"{fault}: expected state {expected}, got {state()}")

            def wait_phase(index, expected, timeout=3):
                until = time.monotonic() + timeout
                while time.monotonic() < until:
                    if board[index] == expected:
                        return
                    time.sleep(.01)
                self.fail(f"{fault}: peer {index} did not reach phase {expected}")

            if fault in ("during-arm", "after-select"):
                struct.pack_into("<i", board, 4, 1 if fault == "during-arm" else 5)
            elif fault in ("hung-in-write", "write-timeout", "late-return"):
                struct.pack_into("<i", board, 4, 3)
            elif fault == "no-standby":
                struct.pack_into("<i", board, 4, 13)
            peers = {role: launch(role) for role in ("ui", "rescue", "worker")}
            stopped = set()
            if fault == "no-standby":
                for proc in peers.values():
                    self.assertEqual(proc.wait(timeout=5), 4)
                self.assertEqual(state(), CLEAR)
                self.assertFalse(journal.exists())
                self.assertFalse((work / "ready").exists())
                return
            if fault in ("during-arm", "after-select"):
                self.assertEqual(peers["worker"].wait(timeout=5), 42 if fault == "during-arm" else 43)
                stopped.add("worker")
            else:
                wait_state(BLOCKED)  # typing blocked
                self.assertTrue(journal.exists())
                if fault == "standby-only":
                    wait_phase(2, 1)
                    self.assertEqual((work / "ready").read_bytes(), journal.read_bytes())
                    struct.pack_into("<i", board, 4, 13)
                    stopped.update(("worker", "ui"))
                elif fault == "dead-channel":
                    wait_phase(2, 1)
                    struct.pack_into("<i", board, 4, 12)
                    wait_phase(2, 2)
                    # The original endpoint stays broken even when rescue
                    # succeeds. A blind worker must never claim success.
                    wait_state(CLEAR)
                    self.assertEqual(peers["worker"].wait(timeout=4), 3)
                    stopped.add("worker")
                elif fault in ("lost-link", "bad-reply", "lost-worker"):
                    wait_phase(2, 1)  # worker finished its final confirmation
                    struct.pack_into("<i", board, 4, 10 if fault == "bad-reply" else 9)
                    wait_phase(2, 2)  # polling noticed the outage with healthy peers
                    if fault == "lost-worker":
                        peers["worker"].kill()
                        peers["worker"].wait(timeout=2)
                        stopped.add("worker")
                    wait_phase(3, 2)  # rescue has exhausted immediate retries
                    self.assertEqual(state(), BLOCKED)
                    self.assertTrue(journal.exists())
                    self.assertTrue(all(peers[role].poll() is None for role in peers.keys() - stopped))
                    # Restore communication only, without a restart or unplug.
                    struct.pack_into("<i", board, 4, 11 if fault == "bad-reply" else 0)
                elif fault in ("write-timeout", "late-return"):
                    # Wait until recovery actually timed out on the mutex. It
                    # must stay alive and never write around the stalled owner.
                    wait_phase(3, 2, timeout=7)
                    self.assertTrue(all(p.poll() is None for p in peers.values()))
                    self.assertEqual(state(), BLOCKED)
                    self.assertTrue(journal.exists())
                    if fault == "write-timeout":
                        # Leave only the independent rescue process. No restart.
                        stopped.update(("worker", "ui"))
                    else:
                        struct.pack_into("<i", board, 4, 0)
                elif fault == "hung-in-write":
                    # Peers must not report success or race a blocked writer.
                    time.sleep(2)
                    self.assertEqual(state(), BLOCKED)
                    self.assertTrue(journal.exists())
                    self.assertTrue(all(p.poll() is None for p in peers.values()))
                    stopped.add("worker")
                elif fault in ("both", "all", "restart-offline"):
                    stopped.update(("worker", "rescue") if fault == "both" else peers)
                elif fault in peers:
                    stopped.add(fault)
                else:
                    struct.pack_into("<i", board, 4, {
                        "unplug": 2, "worker-stall": 8, "rescue-stall": 16,
                        "after-disable": 6, "after-clear": 7}[fault])
                for role in stopped:
                    if peers[role].poll() is None:
                        peers[role].kill()
                for role in stopped:
                    peers[role].wait(timeout=2)
                if fault in ("all", "restart-offline"):
                    self.assertEqual(state(), BLOCKED)
                    self.assertTrue(journal.exists())
                    if fault == "restart-offline":
                        struct.pack_into("<i", board, 4, 9)
                    recovery = launch("recover")
                    if fault == "restart-offline":
                        wait_phase(3, 3)
                        self.assertEqual(state(), BLOCKED)
                        self.assertTrue(journal.exists())
                        struct.pack_into("<i", board, 4, 11)
                    self.assertEqual(recovery.wait(timeout=4), 0)
            wait_state(CLEAR)  # clear
            exits = [peers[role].wait(timeout=4) for role in peers.keys() - stopped]
            if fault in ("after-disable", "after-clear"):
                self.assertCountEqual(exits, [0, 0, 44 if fault == "after-disable" else 45])
            else:
                self.assertEqual(exits, [0] * len(exits))
            self.assertFalse(journal.exists())
            self.assertEqual(state(), CLEAR)  # resumed peer cannot re-arm

    def test_interrupted_selection_and_recovery(self):
        for fault in ("after-select", "after-disable", "after-clear"):
            with self.subTest(fault=fault):
                self.replay(fault)

    def test_automatic_recovery_after_prolonged_outage(self):
        for fault in ("lost-link", "bad-reply", "lost-worker"):
            with self.subTest(fault=fault):
                self.replay(fault)

    def test_permanent_loss_of_only_the_worker_connection(self):
        self.replay("dead-channel")

    def test_standby_required_before_arm_and_usable_when_new_opens_fail(self):
        for fault in ("no-standby", "standby-only"):
            with self.subTest(fault=fault):
                self.replay(fault)

    def test_abrupt_exit(self):
        for fault in ("worker", "rescue", "ui", "during-arm"):
            with self.subTest(fault=fault):
                self.replay(fault)

    def test_stalled_peer_and_disconnect(self):
        for fault in ("worker-stall", "rescue-stall", "unplug"):
            with self.subTest(fault=fault):
                self.replay(fault)

    def test_ui_recovers_when_both_peers_die(self):
        self.replay("both")

    def test_restart_after_all_died(self):
        for fault in ("all", "restart-offline"):
            with self.subTest(fault=fault):
                self.replay(fault)

    def test_writer_dies_while_holding_gate(self):
        self.replay("hung-in-write")

    def test_rescue_survives_writer_timeout(self):
        for fault in ("write-timeout", "late-return"):
            with self.subTest(fault=fault):
                self.replay(fault)
