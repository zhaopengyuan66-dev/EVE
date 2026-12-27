"""Private temporary roots, synthetic telemetry, simulated clocks and process handles."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from life_engine import control

INFO = {
    "ticks": 72,
    "connected": True,
    "port": "COM6",
    "scene": "听你说话",
    "reason": "刚才有轻摸",
    "adviser": "idle",
    "gesture": "短摸",
    "goal": "一起玩",
    "expression": "happy",
    "imu": True,
    "contacts": 3,
}


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / ".eve-run"
        self.enterContext(patch.object(control, "_ROOT", self.root))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.now = 1000.0
        self.clock = SimpleNamespace(
            time=lambda: self.now + 10000, monotonic=lambda: self.now, sleep=self.advance
        )
        self.enterContext(patch.object(control, "time", self.clock))
        self.child = Mock()
        self.child.poll.return_value = None
        self.popen = self.enterContext(
            patch.object(control.subprocess, "Popen", return_value=self.child)
        )

    def tearDown(self):
        self.child.terminate.assert_not_called()
        self.child.kill.assert_not_called()
        self.child.send_signal.assert_not_called()
        self.assertFalse((self.root / "data").exists())
        self.assertFalse((self.root / ".eve-engine.lock").exists())

    def advance(self, seconds):
        self.now += seconds

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as stdout:
            code = control.main(args)
        return code, stdout.getvalue()

    def live(self):
        owner = control.Control(self.root)
        owner.publish(INFO)
        return owner

    def launch(self, command, **options):
        # Simulate the child inheriting just the launch nonce, without starting one.
        os.environ[control._SESSION] = options["env"][control._SESSION]
        self.owner = self.live()
        return self.child

    def test_status_without_records_is_read_only_and_stop_never_targets_gui(self):
        self.assertEqual(self.cli("status")[0], 0)
        self.assertFalse(self.folder.exists())
        self.assertIn("未发送", self.cli("stop")[1])
        self.assertFalse(list(self.folder.glob("stop-*")))
        self.popen.assert_not_called()

    def test_start_checks_receipt_and_deduplicates(self):
        self.popen.side_effect = self.launch
        code, text = self.cli("start", "--offline", "--no-board", "--port", "COM6")
        self.assertEqual(code, 0)
        self.assertIn("后台已启动", text)
        self.assertNotIn(self.owner.session, text)
        args, options = self.popen.call_args
        self.assertEqual(
            args[0][1:],
            [
                "-B",
                "-E",
                "-s",
                "-X",
                "utf8",
                "-m",
                "life_engine.background",
                "--live",
                "--offline",
                "--no-board",
                "--port",
                "COM6",
            ],
        )
        self.assertEqual(options["cwd"], self.root)
        self.assertFalse(options["shell"])
        self.assertTrue(options["close_fds"])
        for channel in ("stdin", "stdout", "stderr"):
            self.assertEqual(options[channel], control.subprocess.DEVNULL)
        if os.name == "nt":
            self.assertEqual(options["creationflags"], control.subprocess.CREATE_NO_WINDOW)
        else:
            self.assertTrue(options["start_new_session"])
        self.assertIn("已在运行", self.cli("start")[1])
        self.popen.assert_called_once()
        self.child.poll.assert_called()

    def test_exit_code_wins_even_if_a_heartbeat_was_written(self):
        self.popen.side_effect = self.launch
        self.child.poll.return_value = 7
        code, text = self.cli("start")
        self.assertEqual(code, 1)
        self.assertIn("退出码 7", text)
        self.assertNotIn("后台已启动", text)

    def test_unmatched_live_nonce_does_not_confirm_start(self):
        def other_owner(*args, **kwargs):
            self.live()
            return self.child

        self.popen.side_effect = other_owner
        code, text = self.cli("start")
        self.assertEqual(code, 1)
        self.assertIn("尚未收到", text)
        self.popen.assert_called_once()

    def test_launch_error_hides_paths_and_never_retries(self):
        self.popen.side_effect = OSError("PRIVATE_PATH")
        code, text = self.cli("start")
        self.assertEqual(code, 1)
        self.assertNotIn("PRIVATE_PATH", text)
        self.popen.assert_called_once()

    def test_heartbeat_is_refreshed_and_stale_or_future_receipts_never_get_stop(self):
        owner = self.live()
        self.advance(7)
        owner.publish(dict(INFO, ticks=73))
        self.advance(7)
        self.assertIn("第 73 周期", self.cli("status")[1])
        self.advance(2)
        self.assertEqual(self.cli("status")[0], 1)
        self.assertIn("未发送", self.cli("stop")[1])
        self.assertFalse(owner.stopping())
        self.now = 900
        self.assertEqual(self.cli("stop")[0], 1)
        self.assertFalse(owner.stopping())

    def test_information_whitelist_filters_unknown_sources_and_control_text(self):
        owner = control.Control(self.root)
        owner.publish(
            dict(
                INFO,
                id="PRIVATE",
                quote="PRIVATE",
                key="PRIVATE",
                port="COM6\nPRIVATE",
                reason="PRIVATE",
                expression="PRIVATE",
            )
        )
        code, text = self.cli("status")
        self.assertEqual(code, 0)
        self.assertIn("短摸", text)
        self.assertIn("一起玩", text)
        self.assertNotIn(owner.session, text)
        self.assertNotIn("PRIVATE", text)
        for path in self.folder.iterdir():
            self.assertNotIn(b"PRIVATE", path.read_bytes())

    def test_normal_stop_targets_this_session_and_requires_receipt(self):
        owner = self.live()
        (self.root / "other").mkdir()
        other = control.Control(self.root / "other")
        other.publish(INFO)
        self.assertFalse(owner.stopping())
        self.assertFalse(other.stopping())

        def acknowledge(seconds):
            self.assertTrue(owner.stopping())
            self.assertFalse(other.stopping())
            owner.finish(dict(INFO, ticks=74))
            self.advance(seconds)

        self.clock.sleep = acknowledge
        code, text = self.cli("stop")
        self.assertEqual(code, 0)
        self.assertIn("正常停止回执", text)
        owner.publish(INFO)
        self.assertIn("已正常停止", self.cli("status")[1])
        self.assertIn("未发送", self.cli("stop")[1])
        self.assertFalse(list(self.folder.glob("stop-*")))

    def test_old_request_and_late_finish_never_stop_or_overwrite_successor(self):
        old = self.live()
        code, text = self.cli("stop")
        self.assertEqual(code, 1)
        self.assertIn("未强制", text)
        self.assertTrue(old.stopping())
        new = self.live()
        self.assertFalse(new.stopping())
        old.finish(INFO)
        self.assertEqual(control._current(self.folder)["session"], new.session)
        self.assertIn("运行中", self.cli("status")[1])

    def test_failure_ack_and_stale_request_body(self):
        owner = self.live()
        request = self.folder / f"stop-{owner.session}.json"
        request.write_text('{"stop":"other"}', encoding="utf-8")
        self.assertFalse(owner.stopping())
        self.clock.sleep = lambda _: owner.finish(INFO, failed=True)
        self.assertEqual(self.cli("stop")[0], 1)
        self.assertIn("异常退出", self.cli("status")[1])

    def test_malformed_or_oversized_records_cannot_redirect_commands(self):
        self.live()
        pointer = self.folder / "current.json"
        for raw in ("{", "[]", json.dumps({"session": "../outside"}), "x" * 9000):
            pointer.write_text(raw, encoding="utf-8")
            self.assertEqual(self.cli("status")[0], 1)
            self.assertEqual(self.cli("stop")[0], 1)
        self.assertFalse(list(self.folder.glob("stop-*")))

    def test_second_start_during_launch_does_not_spawn(self):
        with control._command_lock(self.folder):
            self.assertEqual(self.cli("start")[0], 1)
        self.popen.assert_not_called()
