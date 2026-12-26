import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path


WORKER = Path(__file__).resolve().parents[1] / "worker.py"


SOURCE = """SDK_VERSION = "0.1"
NAME = "Test strategy"
VERSION = "1.0.0"
PARAMETER_SCHEMA = {}

from decimal import Decimal

class Advisor:
    def __init__(self):
        self.calls = 0

    def on_bar(self, close, context):
        self.calls += 1
        if self.calls > 0 and close > Decimal("1.1"):
            context.orders.market_buy("0.01")
"""


class SandboxWorkerTests(unittest.TestCase):
    def run_worker(self, messages):
        process = subprocess.run(
            [sys.executable, str(WORKER)],
            input="".join(json.dumps(item) + "\n" for item in messages),
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        return [
            json.loads(line)
            for line in process.stdout.splitlines()
            if line.strip()
        ]

    def initialization(self, source=SOURCE):
        return {
            "type": "initialize",
            "source": source,
            "sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "parameters": {},
            "symbol": "EURUSD",
            "timeframe": "M5",
            "generation": 1,
            "bars": [],
            "quote": None,
            "positions": [],
        }

    def test_initialization_and_new_bar_emit_trade_intent(self):
        events = self.run_worker(
            [
                self.initialization(),
                {
                    "type": "bar",
                    "bar": {
                        "time": "2026-12-26T10:00:00Z",
                        "open": "1.1",
                        "high": "1.2",
                        "low": "1.0",
                        "close": "1.15",
                        "volume": "5",
                    },
                },
            ]
        )
        types = [item["type"] for item in events]
        self.assertIn("ready", types)
        self.assertIn("intent", types)
        self.assertIn("bar_processed", types)
        intent = next(item["intent"] for item in events if item["type"] == "intent")
        self.assertEqual(intent["operation"], "market_buy")
        self.assertEqual(intent["volume"], "0.01")
        self.assertEqual(
            intent["bar_time"],
            "2026-12-26T10:00:00+00:00",
        )

    def test_historical_warmup_does_not_emit_orders(self):
        message = self.initialization()
        message["bars"] = [
            {
                "time": "2026-12-26T09:55:00Z",
                "open": "1.1",
                "high": "1.2",
                "low": "1.0",
                "close": "1.15",
                "volume": "5",
            }
        ]
        events = self.run_worker([message])
        self.assertEqual([item["type"] for item in events], ["ready"])

    def test_hash_mismatch_fails_closed(self):
        message = self.initialization()
        message["sha256"] = "0" * 64
        events = self.run_worker([message])
        self.assertEqual(events[0]["type"], "error")
        self.assertEqual(events[0]["code"], "advisor_callback_failed")


if __name__ == "__main__":
    unittest.main()
