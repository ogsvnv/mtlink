"""Tests for the executable reference SMA strategy."""
import importlib.machinery
import importlib.util
from decimal import Decimal
from pathlib import Path
import unittest
from types import SimpleNamespace


loader = importlib.machinery.SourceFileLoader(
    "sma_cross_trader",
    str(Path(__file__).with_name("sma_cross_trader.adv")),
)
spec = importlib.util.spec_from_loader(loader.name, loader)
module = importlib.util.module_from_spec(spec)
loader.exec_module(module)


class RecordingOrders:
    def __init__(self):
        self.intents = []
        self.positions = []

    def market_buy(self, volume, **kwargs):
        position_id = f"position-{len(self.positions) + 1}"
        self.intents.append(("market_buy", volume, kwargs))
        self.positions.append(
            SimpleNamespace(id=position_id, side="buy")
        )

    def market_sell(self, volume, **kwargs):
        position_id = f"position-{len(self.positions) + 1}"
        self.intents.append(("market_sell", volume, kwargs))
        self.positions.append(
            SimpleNamespace(id=position_id, side="sell")
        )

    def close_position(self, position_id, volume=None):
        self.intents.append(("close_position", position_id, volume))
        self.positions[:] = [
            position for position in self.positions
            if position.id != position_id
        ]


class SmaCrossTraderTests(unittest.TestCase):
    def setUp(self):
        self.orders = RecordingOrders()
        self.context = SimpleNamespace(
            orders=self.orders,
            log=lambda message: None,
            symbol="EURUSD",
            positions=self.orders.positions,
        )
        self.advisor = module.Advisor(
            fast_period=1,
            slow_period=2,
            volume=0.01,
        )

    def test_generates_buy_and_sell_intents_on_crosses(self):
        for close in ("3", "1", "3", "1"):
            self.advisor.on_bar(Decimal(close), self.context)

        self.assertEqual(
            [intent[0] for intent in self.orders.intents],
            ["market_buy", "close_position", "market_sell"],
        )
        self.assertEqual(self.orders.intents[0][1], 0.01)
        self.assertEqual(
            self.orders.intents[0][2]["comment"],
            "SMA crossover",
        )

    def test_opposite_position_is_closed_before_reversal(self):
        self.orders.positions.append(
            SimpleNamespace(id="short-position", side="sell")
        )
        for close in ("3", "1", "3"):
            self.advisor.on_bar(Decimal(close), self.context)

        self.assertEqual(
            [intent[0] for intent in self.orders.intents],
            ["close_position", "market_buy"],
        )
        self.assertEqual(self.orders.intents[0][1], "short-position")

    def test_large_reversal_closes_only_five_positions_per_bar(self):
        for index in range(6):
            self.orders.positions.append(
                SimpleNamespace(id=f"short-{index}", side="sell")
            )
        for close in ("3", "1", "3"):
            self.advisor.on_bar(Decimal(close), self.context)

        self.assertEqual(
            [intent[0] for intent in self.orders.intents],
            ["close_position"] * 5,
        )

    def test_does_not_trade_during_warmup(self):
        for close in ("3", "1"):
            self.advisor.on_bar(Decimal(close), self.context)

        self.assertEqual(self.orders.intents, [])

    def test_constructor_rejects_invalid_periods(self):
        with self.assertRaises(ValueError):
            module.Advisor(fast_period=10, slow_period=10)


if __name__ == "__main__":
    unittest.main()
