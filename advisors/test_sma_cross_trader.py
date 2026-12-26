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

    def market_buy(self, volume, **kwargs):
        self.intents.append(("market_buy", volume, kwargs))

    def market_sell(self, volume, **kwargs):
        self.intents.append(("market_sell", volume, kwargs))


class SmaCrossTraderTests(unittest.TestCase):
    def setUp(self):
        self.orders = RecordingOrders()
        self.context = SimpleNamespace(
            orders=self.orders,
            log=lambda message: None,
            symbol="EURUSD",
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
            ["market_buy", "market_sell"],
        )
        self.assertEqual(self.orders.intents[0][1], 0.01)
        self.assertEqual(
            self.orders.intents[0][2]["comment"],
            "SMA crossover",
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
