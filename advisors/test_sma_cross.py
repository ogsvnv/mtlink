"""Tests for the reference .adv source, without a trading connection."""
import importlib.machinery
import importlib.util
from decimal import Decimal, localcontext
from pathlib import Path
import unittest

loader = importlib.machinery.SourceFileLoader(
    "sma_cross", str(Path(__file__).with_name("sma_cross.adv"))
)
spec = importlib.util.spec_from_loader(loader.name, loader)
module = importlib.util.module_from_spec(spec)
loader.exec_module(module)


class SmaCrossTests(unittest.TestCase):
    def test_crossings_and_warmup(self):
        advisor = module.Advisor(fast_period=1, slow_period=2)
        prices = ["3", "2", "1", "2", "3", "3", "2"]
        signals = [advisor.on_bar(Decimal(price)) for price in prices]
        self.assertEqual(signals, [None, None, None, "buy", None, None, "sell"])

    def test_equal_averages_do_not_reset_direction(self):
        advisor = module.Advisor(1, 2)
        signals = [advisor.on_bar(Decimal(p)) for p in ("3", "2", "2", "3")]
        self.assertEqual(signals, [None, None, None, "buy"])

    def test_crossing_beyond_decimal_context_precision(self):
        with localcontext() as context:
            context.prec = 3
            advisor = module.Advisor(1, 2)
            prices = ("1.00001", "1.00000", "1.00002", "1.00000")
            signals = [advisor.on_bar(Decimal(price)) for price in prices]
        self.assertEqual(signals, [None, None, "buy", "sell"])

    def test_invalid_periods(self):
        for fast, slow in ((0, 2), (2, 2), (3, 2), (True, 2), (1, 2.5)):
            with self.subTest(fast=fast, slow=slow):
                with self.assertRaises(ValueError):
                    module.Advisor(fast, slow)

    def test_invalid_close_does_not_change_state(self):
        advisor = module.Advisor(1, 2)
        advisor.on_bar(Decimal("3"))
        for close in (Decimal("NaN"), Decimal("Infinity"), Decimal(0), 1.0):
            with self.subTest(close=close):
                with self.assertRaises(ValueError):
                    advisor.on_bar(close)
        self.assertEqual(list(advisor.closes), [Decimal("3")])

    def test_instances_are_independent(self):
        first, second = module.Advisor(1, 2), module.Advisor(1, 2)
        first.on_bar(Decimal("3"))
        first.on_bar(Decimal("2"))
        self.assertEqual(first.on_bar(Decimal("3")), "buy")
        self.assertIsNone(second.on_bar(Decimal("3")))


if __name__ == "__main__":
    unittest.main()
