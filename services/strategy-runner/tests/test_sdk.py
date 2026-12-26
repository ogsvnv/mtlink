import unittest
from decimal import Decimal

from mtlink_sdk import Bar, StrategyContext


class StrategyContextTests(unittest.TestCase):
    def setUp(self):
        self.context = StrategyContext(
            symbol="EURUSD",
            timeframe="M5",
            generation=3,
            bars=[
                {
                    "time": "2026-12-26T10:00:00Z",
                    "open": "1.1",
                    "high": "1.2",
                    "low": "1.0",
                    "close": "1.15",
                    "volume": "12",
                }
            ],
            quote={
                "bid": "1.1499",
                "ask": "1.1501",
                "observed_at": "2026-12-26T10:01:00Z",
            },
        )

    def test_market_context_uses_decimal_and_utc_time(self):
        self.assertEqual(self.context.market.last.close, Decimal("1.15"))
        self.assertEqual(self.context.market.quote.bid, Decimal("1.1499"))
        self.assertEqual(self.context.symbol, "EURUSD")
        self.assertIsNotNone(self.context.market.last.time.tzinfo)

    def test_order_intent_has_id_and_decimal_string(self):
        command_id = self.context.orders.market_buy(
            Decimal("0.01"),
            stop_loss="1.10",
            comment="cross",
        )
        intent = self.context.orders_buffer[0]
        self.assertEqual(command_id, intent["command_id"])
        self.assertEqual(intent["operation"], "market_buy")
        self.assertEqual(intent["volume"], "0.01")
        self.assertEqual(
            intent["bar_time"],
            "2026-12-26T10:00:00+00:00",
        )
        self.assertEqual(intent["stop_loss"], "1.10")
        self.assertNotIn("take_profit", intent)

    def test_close_position_intent_includes_bar_time(self):
        position_id = "06a5e2bf-a7e4-4afc-9627-cb23d404cd70"
        command_id = self.context.orders.close_position(position_id)
        intent = self.context.orders_buffer[0]
        self.assertEqual(command_id, intent["command_id"])
        self.assertEqual(intent["operation"], "close_position")
        self.assertEqual(intent["position_id"], position_id)
        self.assertEqual(
            intent["bar_time"],
            "2026-12-26T10:00:00+00:00",
        )
        self.assertNotIn("volume", intent)

    def test_close_position_validates_identifier_and_partial_volume(self):
        with self.assertRaises(ValueError):
            self.context.orders.close_position("not-a-uuid")
        with self.assertRaises(ValueError):
            self.context.orders.close_position(
                "06a5e2bf-a7e4-4afc-9627-cb23d404cd70",
                volume="0",
            )
        self.context.orders.close_position(
            "06a5e2bf-a7e4-4afc-9627-cb23d404cd70",
            volume="0.01",
        )
        self.assertEqual(
            self.context.orders_buffer[0]["volume"],
            "0.01",
        )

    def test_sell_alias_and_validation(self):
        self.context.orders.sell("0.02")
        self.assertEqual(
            self.context.orders_buffer[0]["operation"],
            "market_sell",
        )
        with self.assertRaises(ValueError):
            self.context.orders.buy("0")
        with self.assertRaises(ValueError):
            self.context.orders.buy("NaN")
        with self.assertRaises(ValueError):
            self.context.orders.buy("0.01", comment="x" * 32)

    def test_at_most_five_order_intents_can_be_created_per_bar(self):
        for _ in range(5):
            self.context.orders.buy("0.01")
        with self.assertRaises(ValueError):
            self.context.orders.sell("0.01")

    def test_bar_is_read_only_data_object(self):
        bar = Bar(
            {
                "time": "2026-12-26T10:00:00Z",
                "open": "1",
                "high": "2",
                "low": "0.5",
                "close": "1.5",
                "volume": "3",
            }
        )
        self.assertEqual(bar.close, Decimal("1.5"))


if __name__ == "__main__":
    unittest.main()
