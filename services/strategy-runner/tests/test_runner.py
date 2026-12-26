import io
import json
import subprocess
import unittest
from unittest.mock import Mock, patch

from strategy_runner import ActiveRun, RunnerAPIError, StrategyRunner


class DummyProcess:
    def __init__(self, exit_code=0):
        self.stdin = io.BytesIO()
        self.exit_code = exit_code
        self.waited = False
        self.killed = False

    def wait(self, timeout=None):
        self.waited = True
        return self.exit_code

    def poll(self):
        return self.exit_code

    def kill(self):
        self.killed = True
        self.exit_code = -9


def completed(args, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        args,
        returncode,
        stdout=stdout,
        stderr=stderr,
    )


class StrategyRunnerLifecycleTests(unittest.TestCase):
    def make_active(self, exit_code=0):
        return ActiveRun(
            claim={"generation": 1},
            worker_id="runner:worker",
            container_name="mtlink-advisor-test",
            process=DummyProcess(exit_code),
        )

    def test_eof_does_not_skip_process_exit_reconciliation(self):
        active = self.make_active(exit_code=1)
        active.messages.put(None)

        self.assertTrue(
            StrategyRunner._read_messages(
                StrategyRunner.__new__(StrategyRunner),
                "run-id",
                active,
            )
        )

    def test_sdk_logs_are_persisted_through_runner_api(self):
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.api = Mock()
        active = self.make_active()
        active.messages.put(
            json.dumps(
                {
                    "type": "log",
                    "level": "warning",
                    "message": "spread is high",
                }
            )
        )
        active.messages.put(None)

        self.assertTrue(StrategyRunner._read_messages(runner, "run-id", active))

        runner.api.logs.assert_called_once()
        args = runner.api.logs.call_args.args
        self.assertEqual(args[:3], ("run-id", "runner:worker", 1))
        self.assertEqual(args[3][0]["level"], "warning")
        self.assertEqual(args[3][0]["message"], "spread is high")
        self.assertEqual(len(args[3][0]["event_id"]), 36)
        self.assertEqual(active.pending_logs, [])

    def test_failed_log_batch_is_retained_for_retry(self):
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.api = Mock()
        runner.api.logs.side_effect = RunnerAPIError(503, "unavailable")
        active = self.make_active()
        active.pending_logs.append(
            {"event_id": "event-id", "level": "info", "message": "ready"}
        )

        self.assertFalse(StrategyRunner._flush_logs(runner, "run-id", active))
        self.assertEqual(len(active.pending_logs), 1)

    def test_order_worker_emits_one_completion_event_per_intent(self):
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.api = Mock()
        runner.api.order.return_value = {"status": "filled"}
        active = self.make_active()
        active.order_queue.put(
            {"command_id": "cmd-1", "operation": "market_buy"}
        )
        active.order_queue.put(None)

        with patch("strategy_runner.threading.Thread") as thread:
            runner._start_order_worker("run-id", active)
            thread.call_args.kwargs["target"]()

        self.assertEqual(active.messages.qsize(), 1)
        self.assertEqual(
            json.loads(active.messages.get_nowait())["type"],
            "order_completed",
        )

    def test_initialization_pipe_failure_is_reported_and_cleaned_up(self):
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.instance_id = "runner-test"
        runner.owner_identity = "runner-container:1:100"
        runner.sandbox_image = "sandbox:test"
        runner.active = {}
        runner.api = unittest.mock.Mock()
        runner.api.source.return_value = {
            "source": "class Advisor: pass",
            "sha256": "a" * 64,
        }
        runner.api.market.return_value = {
            "bars": [],
            "quote": None,
            "positions": [],
        }
        process = Mock()
        process.stdout = io.BytesIO()
        process.stderr = io.BytesIO()
        claim = {
            "id": "run-id",
            "generation": 1,
            "symbol": "EURUSD",
            "timeframe": "M5",
            "parameters": {},
        }

        with (
            patch("strategy_runner.subprocess.Popen", return_value=process) as popen,
            patch.object(runner, "_start_order_worker"),
            patch.object(runner, "_start_reader"),
            patch.object(runner, "_start_stderr_reader"),
            patch.object(
                runner,
                "_send",
                side_effect=BrokenPipeError("sandbox closed stdin"),
            ),
            patch.object(runner, "_fail_active") as fail_active,
        ):
            runner._start_claim(claim, "worker-1")

        command = popen.call_args.args[0]
        owner_label_index = command.index(
            "mtlink.strategy-runner.owner=runner-container:1:100"
        )
        image_index = command.index("sandbox:test")
        self.assertLess(owner_label_index, image_index)
        self.assertEqual(len(runner.active), 1)
        active = runner.active["run-id"]
        self.assertEqual(
            fail_active.call_args.args[2],
            "sandbox_initialization_failed",
        )
        self.assertIs(fail_active.call_args.args[1], active)

    @patch("strategy_runner.subprocess.run")
    def test_stop_confirms_container_removal_before_acknowledgement(self, run):
        run.return_value = completed(["docker", "rm", "-f"])
        active = self.make_active()

        self.assertTrue(StrategyRunner._stop_container(active))
        self.assertTrue(active.container_stopped)
        self.assertTrue(active.process.waited)

    @patch("strategy_runner.subprocess.run")
    def test_stop_fails_closed_when_docker_daemon_is_unavailable(self, run):
        run.side_effect = [
            completed(
                ["docker", "rm", "-f"],
                returncode=1,
                stderr="Cannot connect to the Docker daemon",
            ),
            completed(
                ["docker", "inspect"],
                returncode=1,
                stderr="Cannot connect to the Docker daemon",
            ),
        ]
        active = self.make_active()

        self.assertFalse(StrategyRunner._stop_container(active))
        self.assertFalse(active.container_stopped)
        self.assertFalse(active.process.waited)

    @patch("strategy_runner.subprocess.run")
    def test_startup_cleanup_preserves_live_peer_and_unowned_sandboxes(self, run):
        run.side_effect = [
            completed(
                ["docker", "ps", "-aq"],
                stdout="peer-sandbox\nold-sandbox\nlegacy-sandbox\n",
            ),
            completed(["docker", "inspect"], stdout="peer-container:1:100\n"),
            completed(["docker", "ps"], stdout="peer-container\n"),
            completed(["docker", "exec"], stdout="100\n"),
            completed(["docker", "inspect"], stdout="old-container:1:80\n"),
            completed(["docker", "ps"], stdout=""),
            completed(["docker", "rm", "-f", "old-sandbox"]),
            completed(["docker", "inspect"], stdout="\n"),
        ]
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.instance_id = "compose"

        self.assertTrue(runner._remove_orphaned_containers())

        removed = [
            call.args[0][-1]
            for call in run.call_args_list
            if call.args[0][:3] == ["docker", "rm", "-f"]
        ]
        self.assertEqual(removed, ["old-sandbox"])

    @patch("strategy_runner.subprocess.run")
    def test_startup_cleanup_removes_sandbox_from_restarted_runner_process(
        self,
        run,
    ):
        run.side_effect = [
            completed(["docker", "ps", "-aq"], stdout="old-sandbox\n"),
            completed(["docker", "inspect"], stdout="runner-container:1:99\n"),
            completed(["docker", "ps"], stdout="runner-container\n"),
            completed(["docker", "exec"], stdout="100\n"),
            completed(["docker", "rm", "-f", "old-sandbox"]),
        ]
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.instance_id = "compose"

        self.assertTrue(runner._remove_orphaned_containers())
        self.assertEqual(
            run.call_args_list[-1].args[0],
            ["docker", "rm", "-f", "old-sandbox"],
        )

    @patch("strategy_runner.subprocess.run")
    def test_startup_cleanup_fails_closed_when_peer_owner_cannot_be_verified(
        self,
        run,
    ):
        run.side_effect = [
            completed(["docker", "ps", "-aq"], stdout="peer-sandbox\n"),
            completed(["docker", "inspect"], stdout="peer-container:1:100\n"),
            completed(["docker", "ps"], stdout="peer-container\n"),
            subprocess.CalledProcessError(
                1,
                ["docker", "exec"],
                stderr="Docker daemon unavailable",
            ),
        ]
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.instance_id = "compose"

        self.assertFalse(runner._remove_orphaned_containers())
        self.assertFalse(
            any(
                call.args[0][:3] == ["docker", "rm", "-f"]
                for call in run.call_args_list
            )
        )

    @patch("strategy_runner.subprocess.run")
    def test_startup_cleanup_failure_prevents_runner_from_claiming(self, run):
        run.side_effect = subprocess.CalledProcessError(
            1,
            ["docker", "ps"],
            stderr="Cannot connect to the Docker daemon",
        )
        runner = StrategyRunner.__new__(StrategyRunner)
        runner.instance_id = "runner-test"

        self.assertFalse(runner._remove_orphaned_containers())


if __name__ == "__main__":
    unittest.main()
