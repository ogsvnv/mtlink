from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.services import create_demo_account
from apps.gateway.contracts import GatewayCapabilities


User = get_user_model()


class MarketBarsApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="market-user",
            password="test-password",
        )
        self.other_user = User.objects.create_user(
            username="market-other-user",
            password="test-password",
        )
        self.account, _ = create_demo_account(self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.start = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        self.end = self.start + timedelta(minutes=15)

    def get_bars(self, **overrides):
        params = {
            "account_id": str(self.account.pk),
            "symbol": "EURUSD",
            "timeframe": "M5",
            "from": self.start.isoformat(),
            "to": self.end.isoformat(),
            "limit": 10,
        }
        params.update(overrides)
        return self.client.get("/api/v1/market/bars/", params)

    def test_returns_decimal_ohlc_bars_with_source_metadata(self):
        response = self.get_bars()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["source"], "demo-gateway")
        self.assertTrue(response.data["synthetic"])
        self.assertEqual(response.data["symbol"], "EURUSD")
        self.assertEqual(response.data["timeframe"], "M5")
        self.assertEqual(len(response.data["results"]), 3)

        for bar in response.data["results"]:
            open_price = Decimal(bar["open"])
            high = Decimal(bar["high"])
            low = Decimal(bar["low"])
            close = Decimal(bar["close"])
            self.assertLessEqual(low, min(open_price, close))
            self.assertGreaterEqual(high, max(open_price, close))

    def test_demo_bars_are_deterministic_for_same_range(self):
        first = self.get_bars()
        second = self.get_bars()

        self.assertEqual(first.data["results"], second.data["results"])

    def test_user_cannot_read_bars_for_another_users_account(self):
        other_account, _ = create_demo_account(self.other_user)

        response = self.get_bars(account_id=str(other_account.pk))

        self.assertEqual(response.status_code, 404)

    def test_bars_require_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.get_bars()

        self.assertIn(response.status_code, (401, 403))

    def test_unsupported_timeframe_is_rejected(self):
        response = self.get_bars(timeframe="H2")

        self.assertEqual(response.status_code, 400)

    def test_range_larger_than_limit_is_rejected(self):
        response = self.get_bars(
            to=(self.start + timedelta(hours=2)).isoformat(),
            limit=10,
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("limit", response.data)

    def test_reversed_range_is_rejected(self):
        response = self.get_bars(
            **{
                "from": self.end.isoformat(),
                "to": self.start.isoformat(),
            }
        )

        self.assertEqual(response.status_code, 400)

    def test_future_range_is_rejected(self):
        future = datetime.now(timezone.utc) + timedelta(days=1)

        response = self.get_bars(
            **{
                "from": (future - timedelta(minutes=15)).isoformat(),
                "to": future.isoformat(),
            }
        )

        self.assertEqual(response.status_code, 400)

    def test_unknown_gateway_returns_service_unavailable(self):
        self.account.broker.adapter_key = "missing-adapter"
        self.account.broker.save(update_fields=("adapter_key",))

        response = self.get_bars()

        self.assertEqual(response.status_code, 503)

    @patch("apps.market.views.get_gateway")
    def test_gateway_without_historical_data_returns_service_unavailable(
        self,
        get_gateway,
    ):
        get_gateway.return_value = SimpleNamespace(
            source="read-only-adapter",
            capabilities=GatewayCapabilities(historical_data=False),
        )

        response = self.get_bars()

        self.assertEqual(response.status_code, 503)
        get_gateway.assert_called_once()

    def test_unknown_symbol_returns_not_found(self):
        response = self.get_bars(symbol="UNKNOWN")

        self.assertEqual(response.status_code, 404)

    def test_limit_is_bounded(self):
        response = self.get_bars(limit=501)

        self.assertEqual(response.status_code, 400)

    def test_default_range_supports_a_single_bar(self):
        response = self.client.get(
            "/api/v1/market/bars/",
            {
                "account_id": str(self.account.pk),
                "symbol": "EURUSD",
                "limit": 1,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 1)

    def test_default_range_returns_bounded_recent_bars(self):
        response = self.client.get(
            "/api/v1/market/bars/",
            {
                "account_id": str(self.account.pk),
                "symbol": "EURUSD",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(response.data["results"]), 100)
