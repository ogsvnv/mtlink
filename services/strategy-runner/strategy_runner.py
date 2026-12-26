import json
import logging
import os
import queue
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


LOGGER = logging.getLogger("mtlink.strategy_runner")


class RunnerAPIError(RuntimeError):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code


class RunnerAPI:
    def __init__(self, base_url, token):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(self, method, path, *, params=None, payload=None, timeout=10):
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(
            url,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                **({"Content-Type": "application/json"} if body is not None else {}),
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                if response.status == 204:
                    return None
                raw = response.read()
                return json.loads(raw) if raw else None
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            try:
                message = json.loads(detail).get("detail", detail)
            except (ValueError, AttributeError):
                message = detail
            raise RunnerAPIError(error.code, str(message)) from None
        except (URLError, TimeoutError, OSError) as error:
            raise RunnerAPIError(503, str(error)) from None

    def claim(self, worker_id):
        return self.request(
            "POST",
            "/api/v1/internal/strategy-runner/runs/claim/",
            payload={"worker_id": worker_id},
        )

    def heartbeat(self, run_id, worker_id, generation, state, error=None):
        payload = {
            "worker_id": worker_id,
            "generation": generation,
            "status": state,
        }
        if error:
            payload["error_code"] = error[0]
            payload["error_message"] = error[1][:255]
        return self.request(
            "POST",
            f"/api/v1/internal/strategy-runner/runs/{run_id}/heartbeat/",
            payload=payload,
        )

    def source(self, run_id, worker_id, generation):
        return self.request(
            "GET",
            f"/api/v1/internal/strategy-runner/runs/{run_id}/source/",
            params={"worker_id": worker_id, "generation": generation},
        )

    def market(
        self,
        run_id,
        worker_id,
        generation,
        *,
        refresh_positions=False,
    ):
        return self.request(
            "GET",
            f"/api/v1/internal/strategy-runner/runs/{run_id}/market/",
            params={
                "worker_id": worker_id,
                "generation": generation,
                "limit": 200,
                "refresh_positions": refresh_positions,
            },
        )

    def logs(self, run_id, worker_id, generation, events):
        return self.request(
            "POST",
            f"/api/v1/internal/strategy-runner/runs/{run_id}/logs/",
            params={"worker_id": worker_id, "generation": generation},
            payload={"events": events},
        )

    def order(self, run_id, worker_id, generation, intent):
        return self.request(
            "POST",
            f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/",
            params={"worker_id": worker_id, "generation": generation},
            payload=intent,
            timeout=55,
        )


@dataclass
class ActiveRun:
    claim: dict
    worker_id: str
    container_name: str
    process: subprocess.Popen
    messages: queue.Queue = field(
        default_factory=lambda: queue.Queue(maxsize=100)
    )
    status: str = "starting"
    started_at: float = field(default_factory=time.monotonic)
    last_heartbeat: float = field(default_factory=time.monotonic)
    last_market_poll: float = 0.0
    last_positions_sync: float = field(default_factory=time.monotonic)
    last_bar_time: str = ""
    pending_bar_time: str | None = None
    pending_bar_since: float | None = None
    ready: bool = False
    pending_orders: int = 0
    order_queue: queue.Queue = field(
        default_factory=lambda: queue.Queue(maxsize=5)
    )
    pending_logs: list = field(default_factory=list)
    order_worker_stop: threading.Event = field(
        default_factory=threading.Event
    )
    container_stopped: bool = False
    terminal_state: str | None = None
    terminal_error: tuple[str, str] | None = None


class StrategyRunner:
    def __init__(self):
        self.api_url = os.getenv("MTLINK_API_URL", "http://backend:8000")
        self.token = os.getenv("STRATEGY_RUNNER_TOKEN", "")
        self.instance_id = os.getenv(
            "STRATEGY_RUNNER_INSTANCE_ID",
            f"runner-{uuid.uuid4().hex[:10]}",
        )
        self.owner_identity = self._get_owner_identity()
        self.sandbox_image = os.getenv(
            "STRATEGY_RUNNER_SANDBOX_IMAGE",
            "ghcr.io/ogsvnv/mtlink-advisor-sandbox:latest",
        )
        self.max_concurrent = max(
            1,
            min(8, int(os.getenv("STRATEGY_RUNNER_MAX_CONCURRENT", "2"))),
        )
        self.poll_seconds = max(
            1.0,
            min(10.0, float(os.getenv("STRATEGY_RUNNER_POLL_SECONDS", "2"))),
        )
        self.lease_seconds = max(
            10,
            min(300, int(os.getenv("STRATEGY_RUNNER_LEASE_SECONDS", "30"))),
        )
        self.heartbeat_seconds = max(3.0, self.lease_seconds / 3)
        self.callback_timeout = max(
            3.0,
            float(os.getenv("STRATEGY_RUNNER_CALLBACK_TIMEOUT", "15")),
        )
        self.startup_timeout = max(
            10.0,
            float(os.getenv("STRATEGY_RUNNER_STARTUP_TIMEOUT", "45")),
        )
        self.api = RunnerAPI(self.api_url, self.token)
        self.active = {}

    @staticmethod
    def _get_owner_identity():
        if not os.path.exists("/.dockerenv"):
            return ""

        container_id = os.getenv("HOSTNAME", "").strip().lower()
        if (
            len(container_id) < 12
            or any(character not in "0123456789abcdef" for character in container_id)
        ):
            return ""

        try:
            with open("/proc/self/stat", encoding="ascii") as process_stat:
                start_time = process_stat.read().rsplit(")", 1)[1].split()[19]
        except (OSError, IndexError):
            return ""

        return f"{container_id}:{os.getpid()}:{start_time}"

    def run_forever(self):
        if not self.token:
            LOGGER.error(
                "STRATEGY_RUNNER_TOKEN is empty; Runner is idle. "
                "Set the same strong token for backend and strategy-runner."
            )
            while True:
                time.sleep(60)

        while not self._remove_orphaned_containers():
            LOGGER.error(
                "Cannot verify that previous sandbox containers are stopped; "
                "the Runner will not claim new runs."
            )
            time.sleep(5)
        LOGGER.info(
            "Strategy Runner started: instance=%s max_concurrent=%s image=%s",
            self.instance_id,
            self.max_concurrent,
            self.sandbox_image,
        )
        while True:
            self._maintain_runs()
            self._claim_available_runs()
            time.sleep(self.poll_seconds)

    def _worker_id(self):
        return f"{self.instance_id}:{uuid.uuid4().hex}"

    def _claim_available_runs(self):
        while len(self.active) < self.max_concurrent:
            worker_id = self._worker_id()
            try:
                claim = self.api.claim(worker_id)
            except RunnerAPIError as error:
                LOGGER.warning("Run claim failed: %s", error)
                return
            if claim is None:
                return
            self._start_claim(claim, worker_id)

    def _start_claim(self, claim, worker_id):
        run_id = claim["id"]
        generation = claim["generation"]
        try:
            source = self.api.source(run_id, worker_id, generation)
            market = self.api.market(
                run_id,
                worker_id,
                generation,
                refresh_positions=True,
            )
        except RunnerAPIError as error:
            if error.status_code == 409:
                self._acknowledge_unstarted_claim(run_id, worker_id, generation)
            else:
                self._report_unstarted_failure(
                    run_id,
                    worker_id,
                    generation,
                    "runner_initialization_failed",
                    str(error),
                )
            return

        container_name = f"mtlink-advisor-{uuid.uuid4().hex[:20]}"
        command = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--name",
            container_name,
            "--label",
            f"mtlink.strategy-runner.instance={self.instance_id}",
            "--label",
            f"mtlink.advisor.run={run_id}",
            "--label",
            f"mtlink.advisor.generation={generation}",
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=16m",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "64",
            "--memory",
            "128m",
            "--memory-swap",
            "128m",
            "--cpus",
            "0.5",
            "--user",
            "10001:10001",
            "--init",
            "--ulimit",
            "nofile=64:64",
            "--log-driver",
            "none",
            self.sandbox_image,
        ]
        if self.owner_identity:
            command[-1:-1] = [
                "--label",
                f"mtlink.strategy-runner.owner={self.owner_identity}",
            ]

        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except (OSError, subprocess.SubprocessError) as error:
            self._report_unstarted_failure(
                run_id,
                worker_id,
                generation,
                "sandbox_start_failed",
                str(error),
            )
            return

        active = ActiveRun(
            claim=claim,
            worker_id=worker_id,
            container_name=container_name,
            process=process,
            last_bar_time=max(
                (item["time"] for item in market.get("bars", [])),
                default="",
            ),
        )
        self.active[run_id] = active
        self._start_order_worker(run_id, active)
        self._start_reader(process.stdout, active.messages)
        self._start_stderr_reader(process.stderr, run_id)
        try:
            self._send(
                active,
                {
                    "type": "initialize",
                    "source": source["source"],
                    "sha256": source["sha256"],
                    "parameters": claim.get("parameters", {}),
                    "symbol": claim["symbol"],
                    "timeframe": claim["timeframe"],
                    "generation": generation,
                    "bars": market.get("bars", []),
                    "quote": market.get("quote"),
                    "positions": market.get("positions", []),
                },
            )
        except (OSError, BrokenPipeError, ValueError) as error:
            self._fail_active(
                run_id,
                active,
                "sandbox_initialization_failed",
                str(error),
            )
            return
        LOGGER.info(
            "Sandbox started: run=%s generation=%s symbol=%s timeframe=%s",
            run_id,
            generation,
            claim["symbol"],
            claim["timeframe"],
        )

    @staticmethod
    def _start_reader(stream, output_queue):
        max_line_bytes = 16 * 1024

        def read_lines():
            buffer = bytearray()
            try:
                while chunk := stream.read1(4096):
                    buffer.extend(chunk)
                    if len(buffer) > max_line_bytes and b"\n" not in buffer:
                        output_queue.put(
                            json.dumps(
                                {
                                    "type": "error",
                                    "code": "sandbox_output_limit",
                                    "message": "Sandbox protocol output exceeded the line limit.",
                                }
                            )
                        )
                        return
                    while b"\n" in buffer:
                        raw_line, _, remainder = buffer.partition(b"\n")
                        buffer = bytearray(remainder)
                        if len(raw_line) > max_line_bytes:
                            output_queue.put(
                                json.dumps(
                                    {
                                        "type": "error",
                                        "code": "sandbox_output_limit",
                                        "message": "Sandbox protocol output exceeded the line limit.",
                                    }
                                )
                            )
                            return
                        output_queue.put(raw_line.decode("utf-8", errors="replace"))
                if buffer:
                    output_queue.put(buffer.decode("utf-8", errors="replace"))
            finally:
                output_queue.put(None)

        threading.Thread(target=read_lines, daemon=True).start()

    @staticmethod
    def _start_stderr_reader(stream, run_id):
        def read_lines():
            buffer = bytearray()
            while chunk := stream.read1(4096):
                buffer.extend(chunk)
                while b"\n" in buffer:
                    raw_line, _, remainder = buffer.partition(b"\n")
                    buffer = bytearray(remainder)
                    message = raw_line[:500].decode("utf-8", errors="replace").strip()
                    if message:
                        LOGGER.warning("Sandbox %s: %s", run_id, message)
                if len(buffer) > 4096:
                    message = buffer[:500].decode("utf-8", errors="replace").strip()
                    buffer.clear()
                    if message:
                        LOGGER.warning("Sandbox %s: %s [truncated]", run_id, message)

        threading.Thread(target=read_lines, daemon=True).start()

    @staticmethod
    def _send(active, message):
        if active.process.stdin is None:
            raise BrokenPipeError("Sandbox input stream is unavailable.")
        encoded = (
            json.dumps(message, separators=(",", ":"), ensure_ascii=False) + "\n"
        ).encode("utf-8")
        active.process.stdin.write(encoded)
        active.process.stdin.flush()

    def _maintain_runs(self):
        for run_id, active in list(self.active.items()):
            now = time.monotonic()
            if active.terminal_state:
                self._finalize_active(run_id, active)
                continue

            if not self._read_messages(run_id, active):
                continue

            exit_code = active.process.poll()
            if exit_code is not None:
                self._fail_active(
                    run_id,
                    active,
                    "sandbox_exited",
                    f"Sandbox exited with code {exit_code}.",
                )
                continue

            if not active.ready and now - active.started_at > self.startup_timeout:
                self._fail_active(
                    run_id,
                    active,
                    "sandbox_start_timeout",
                    "Sandbox did not complete initialization in time.",
                )
                continue

            if (
                active.pending_bar_since is not None
                and now - active.pending_bar_since > self.callback_timeout
            ):
                self._fail_active(
                    run_id,
                    active,
                    "advisor_callback_timeout",
                    "Advisor callback exceeded its execution time limit.",
                )
                continue

            if now - active.last_heartbeat >= self.heartbeat_seconds:
                state = "running" if active.ready else "starting"
                try:
                    heartbeat = self.api.heartbeat(
                        run_id,
                        active.worker_id,
                        active.claim["generation"],
                        state,
                    )
                except RunnerAPIError as error:
                    LOGGER.warning("Heartbeat failed for %s: %s", run_id, error)
                    if error.status_code == 409:
                        self._stop_active(run_id, active, acknowledge=False)
                    continue
                active.last_heartbeat = now
                if self._stop_requested(heartbeat):
                    self._stop_active(run_id, active, acknowledge=True)
                    continue

            if (
                active.ready
                and active.pending_bar_since is None
                and active.pending_orders == 0
            ):
                if now - active.last_market_poll >= self.poll_seconds:
                    active.last_market_poll = now
                    self._deliver_next_bar(run_id, active)

    def _read_messages(self, run_id, active):
        while True:
            try:
                line = active.messages.get_nowait()
            except queue.Empty:
                self._flush_logs(run_id, active)
                return True
            if line is None:
                self._flush_logs(run_id, active)
                return True
            try:
                message = json.loads(line)
            except (ValueError, TypeError):
                LOGGER.warning("Ignoring non-protocol sandbox output for %s.", run_id)
                continue

            message_type = message.get("type")
            if message_type == "ready":
                active.ready = True
                active.status = "running"
                try:
                    heartbeat = self.api.heartbeat(
                        run_id,
                        active.worker_id,
                        active.claim["generation"],
                        "running",
                    )
                    active.last_heartbeat = time.monotonic()
                    if self._stop_requested(heartbeat):
                        self._stop_active(run_id, active, acknowledge=True)
                        return False
                except RunnerAPIError as error:
                    LOGGER.warning("Could not mark run ready: %s", error)
                    self._stop_active(
                        run_id,
                        active,
                        acknowledge=False,
                    )
                    return False
                LOGGER.info("Advisor is running: run=%s", run_id)
            elif message_type == "intent":
                intent = message.get("intent")
                if isinstance(intent, dict):
                    if active.pending_orders >= 5:
                        LOGGER.warning(
                            "Advisor order limit reached for bar: run=%s",
                            run_id,
                        )
                        continue
                    active.pending_orders += 1
                    try:
                        active.order_queue.put_nowait(intent)
                    except queue.Full:
                        active.pending_orders = max(0, active.pending_orders - 1)
                        LOGGER.warning(
                            "Advisor order queue is full: run=%s",
                            run_id,
                        )
            elif message_type == "order_completed":
                active.pending_orders = max(0, active.pending_orders - 1)
            elif message_type == "log":
                level = message.get("level", "info")
                if level not in ("debug", "info", "warning", "error"):
                    level = "info"
                if len(active.pending_logs) < 500:
                    active.pending_logs.append(
                        {
                            "event_id": str(uuid.uuid4()),
                            "level": level,
                            "message": str(message.get("message", ""))[:1000],
                        }
                    )
                LOGGER.info(
                    "Advisor %s [%s]: %s",
                    run_id,
                    level,
                    str(message.get("message", ""))[:1000],
                )
            elif message_type == "bar_processed":
                active.last_bar_time = message.get(
                    "time",
                    active.pending_bar_time or active.last_bar_time,
                )
                active.pending_bar_time = None
                active.pending_bar_since = None
            elif message_type == "error":
                self._flush_logs(run_id, active)
                self._fail_active(
                    run_id,
                    active,
                    str(message.get("code", "advisor_callback_failed")),
                    str(message.get("message", "Advisor callback failed.")),
                )
                return False
        return True

    def _flush_logs(self, run_id, active):
        while active.pending_logs:
            batch = active.pending_logs[:100]
            try:
                self.api.logs(
                    run_id,
                    active.worker_id,
                    active.claim["generation"],
                    batch,
                )
            except RunnerAPIError as error:
                if error.status_code == 409:
                    LOGGER.warning(
                        "Log batch rejected for stale run %s; stopping worker.",
                        run_id,
                    )
                    active.pending_logs.clear()
                    self._stop_active(run_id, active, acknowledge=False)
                    return False
                LOGGER.warning("Could not persist advisor logs for %s: %s", run_id, error)
                return False
            del active.pending_logs[:len(batch)]
        return True

    def _deliver_next_bar(self, run_id, active):
        now = time.monotonic()
        refresh_positions = now - active.last_positions_sync >= 15
        try:
            market = self.api.market(
                run_id,
                active.worker_id,
                active.claim["generation"],
                refresh_positions=refresh_positions,
            )
        except RunnerAPIError as error:
            if error.status_code == 409:
                self._stop_active(run_id, active, acknowledge=True)
            else:
                LOGGER.warning("Market data fetch failed for %s: %s", run_id, error)
            return

        if refresh_positions:
            active.last_positions_sync = now

        for bar in market.get("bars", []):
            bar_time = bar.get("time", "")
            if bar_time <= active.last_bar_time:
                continue
            try:
                self._send(
                    active,
                    {
                        "type": "bar",
                        "bar": bar,
                        "quote": market.get("quote"),
                        "positions": market.get("positions", []),
                    },
                )
            except (OSError, BrokenPipeError, ValueError) as error:
                self._fail_active(
                    run_id,
                    active,
                    "sandbox_input_failed",
                    str(error),
                )
                return
            active.pending_bar_time = bar_time
            active.pending_bar_since = time.monotonic()
            return

    def _start_order_worker(self, run_id, active):
        def process_orders():
            while not active.order_worker_stop.is_set():
                try:
                    intent = active.order_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                try:
                    if intent is None or active.order_worker_stop.is_set():
                        return
                    self._submit_intent(run_id, active, intent)
                finally:
                    active.order_queue.task_done()

        threading.Thread(target=process_orders, daemon=True).start()

    def _submit_intent(self, run_id, active, intent):
        try:
            result = self.api.order(
                run_id,
                active.worker_id,
                active.claim["generation"],
                intent,
            )
            LOGGER.info(
                "Advisor order handled: run=%s operation=%s status=%s risk=%s",
                run_id,
                intent.get("operation"),
                result.get("status") if result else "unknown",
                result.get("risk_code") if result else "",
            )
        except RunnerAPIError as error:
            LOGGER.warning(
                "Advisor order rejected: run=%s operation=%s status=%s detail=%s",
                run_id,
                intent.get("operation"),
                error.status_code,
                error,
            )
        finally:
            active.messages.put('{"type":"order_completed"}')

    @staticmethod
    def _stop_requested(heartbeat):
        return bool(
            heartbeat
            and (
                heartbeat.get("desired_state") == "stopped"
                or heartbeat.get("restart_requested")
                or heartbeat.get("status") == "stopping"
            )
        )

    def _acknowledge_unstarted_claim(self, run_id, worker_id, generation):
        try:
            self.api.heartbeat(
                run_id,
                worker_id,
                generation,
                "stopped",
            )
        except RunnerAPIError:
            pass

    def _report_unstarted_failure(
        self,
        run_id,
        worker_id,
        generation,
        code,
        message,
    ):
        LOGGER.error("Could not start advisor %s: %s", run_id, message)
        try:
            self.api.heartbeat(
                run_id,
                worker_id,
                generation,
                "failed",
                error=(code, message),
            )
        except RunnerAPIError as error:
            LOGGER.warning("Could not report failed run %s: %s", run_id, error)

    def _fail_active(self, run_id, active, code, message):
        LOGGER.error("Advisor failed: run=%s code=%s message=%s", run_id, code, message)
        active.terminal_state = "failed"
        active.terminal_error = (code, message)
        active.order_worker_stop.set()
        self._finalize_active(run_id, active)

    def _stop_active(self, run_id, active, *, acknowledge):
        active.terminal_state = "stopped" if acknowledge else None
        active.order_worker_stop.set()
        if not self._stop_container(active):
            LOGGER.error(
                "Sandbox stop is unconfirmed; run=%s remains leased until cleanup succeeds.",
                run_id,
            )
            return False
        if acknowledge:
            try:
                self.api.heartbeat(
                    run_id,
                    active.worker_id,
                    active.claim["generation"],
                    "stopped",
                )
            except RunnerAPIError as error:
                if error.status_code != 409:
                    LOGGER.warning(
                        "Stop acknowledgement failed for %s: %s",
                        run_id,
                        error,
                    )
                    active.terminal_state = "stopped"
                    return False
        self.active.pop(run_id, None)
        return True

    def _finalize_active(self, run_id, active):
        if not active.container_stopped and not self._stop_container(active):
            LOGGER.error(
                "Sandbox termination is unconfirmed; refusing terminal state: run=%s",
                run_id,
            )
            return False

        state = active.terminal_state
        if not state:
            return False
        try:
            self.api.heartbeat(
                run_id,
                active.worker_id,
                active.claim["generation"],
                state,
                error=active.terminal_error,
            )
        except RunnerAPIError as error:
            if error.status_code != 409:
                LOGGER.warning(
                    "Could not report terminal state for %s: %s",
                    run_id,
                    error,
                )
                return False
        self.active.pop(run_id, None)
        return True

    @staticmethod
    def _stop_container(active):
        if not active.container_stopped:
            try:
                removed = subprocess.run(
                    ["docker", "rm", "-f", active.container_name],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as error:
                LOGGER.warning(
                    "Could not remove sandbox container %s: %s",
                    active.container_name,
                    error,
                )
                return False

            if removed.returncode != 0:
                try:
                    inspected = subprocess.run(
                        ["docker", "inspect", active.container_name],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                except (OSError, subprocess.SubprocessError):
                    return False
                missing = (
                    "no such object" in inspected.stderr.lower()
                    or "no such container" in inspected.stderr.lower()
                )
                if inspected.returncode == 0 or not missing:
                    return False
            active.container_stopped = True

        if active.process.stdin is not None:
            try:
                active.process.stdin.close()
            except OSError:
                pass
        try:
            active.process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            active.process.kill()
            try:
                active.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                return False
        return active.process.poll() is not None

    def _remove_orphaned_containers(self):
        try:
            listing = subprocess.run(
                [
                    "docker",
                    "ps",
                    "-aq",
                    "--filter",
                    f"label=mtlink.strategy-runner.instance={self.instance_id}",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as error:
            LOGGER.warning("Could not inspect sandbox containers: %s", error)
            return False

        removed = 0
        active = 0
        unowned = 0
        for container_id in (
            item for item in listing.stdout.splitlines() if item
        ):
            try:
                owner_result = subprocess.run(
                    [
                        "docker",
                        "inspect",
                        "--format",
                        '{{ index .Config.Labels "mtlink.strategy-runner.owner" }}',
                        container_id,
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as error:
                LOGGER.warning(
                    "Could not inspect sandbox owner for %s: %s",
                    container_id,
                    error,
                )
                return False

            owner_parts = owner_result.stdout.strip().split(":", 2)
            if (
                len(owner_parts) != 3
                or not owner_parts[0]
                or not owner_parts[1].isdigit()
                or not owner_parts[2].isdigit()
            ):
                unowned += 1
                LOGGER.warning(
                    "Preserving sandbox %s without a verifiable Runner owner label.",
                    container_id,
                )
                continue

            owner_container, owner_pid, owner_start_time = owner_parts
            try:
                owner_container_result = subprocess.run(
                    [
                        "docker",
                        "ps",
                        "-q",
                        "--no-trunc",
                        "--filter",
                        f"id={owner_container}",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as error:
                LOGGER.warning(
                    "Could not verify Runner owner %s: %s",
                    owner_container,
                    error,
                )
                return False

            owner_is_running = bool(owner_container_result.stdout.strip())
            if owner_is_running:
                process_check = (
                    "import pathlib, sys; "
                    "path = pathlib.Path('/proc') / sys.argv[1] / 'stat'; "
                    "data = path.read_text().rsplit(')', 1)[1].split(); "
                    "print(data[19])"
                )
                try:
                    owner_process = subprocess.run(
                        [
                            "docker",
                            "exec",
                            owner_container,
                            "python",
                            "-c",
                            process_check,
                            owner_pid,
                        ],
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                except (OSError, subprocess.SubprocessError) as error:
                    LOGGER.warning(
                        "Could not verify Runner process %s in %s: %s",
                        owner_pid,
                        owner_container,
                        error,
                    )
                    return False

                if owner_process.stdout.strip() == owner_start_time:
                    active += 1
                    continue

            try:
                subprocess.run(
                    ["docker", "rm", "-f", container_id],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as error:
                LOGGER.warning(
                    "Could not remove orphaned sandbox %s: %s",
                    container_id,
                    error,
                )
                return False
            removed += 1

        if removed or active or unowned:
            LOGGER.info(
                "Runner sandbox cleanup: removed=%s active_peers=%s "
                "unverifiable_owners=%s.",
                removed,
                active,
                unowned,
            )
        return True

def main():
    logging.basicConfig(
        level=os.getenv("STRATEGY_RUNNER_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    runner = StrategyRunner()
    try:
        runner.run_forever()
    except KeyboardInterrupt:
        LOGGER.info("Strategy Runner is shutting down.")
        for run_id, active in list(runner.active.items()):
            runner._fail_active(
                run_id,
                active,
                "runner_shutdown",
                "Strategy Runner process is shutting down.",
            )


if __name__ == "__main__":
    main()
