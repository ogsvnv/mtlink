from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import Mock

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from apps.accounts.credentials import encrypt_password
from apps.accounts.models import AccountCredential, Broker, TradingAccount
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.mt5 import AdapterRequestError, MT5Gateway
from apps.market.models import Quote, TradingInstrument
from apps.trading.models import Position


TEST_ENCRYPTION_KEY = Fernet.generate_key().decode("ascii")
User = get_user_model()


@override_settings(
    MT5_ADAPTER_URL="http://mt5-adapter:8081",
    MT5_ADAPTER_API_TOKEN="test-internal-token",
    MT5_ADAPTER_TIMEOUT=2,
    MT5_CREDENTIAL_ENCRYPTION_KEY=TEST_ENCRYPTION_KEY,
)
class MT5GatewayTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="mt5-user",
            password="test-password",
        )
        self.broker = Broker.objects.get(slug="alfa-forex")
        self.account = TradingAccount.objects.create(
            user=self.user,
            broker=self.broker,
            name="Alfa demo",
            environment=TradingAccount.Environment.DEMO,
            external_id="2000095616",
            server="AlfaForex-Demo",
        )
        AccountCredential.objects.create(
            account=self.account,
            password_encrypted=encrypt_password("broker-secret"),
        )
        self.gateway = MT5Gateway()
        self.gateway.client = Mock()
        self.gateway.client.get.side_effect = self.adapter_response

    def adapter_response(self, path, params=None):
        if path.endswith("/status"):
            return {"state": "connected"}
        if path.endswith("/account"):
            return {
                "login": 2000095616,
                "balance": 1000.25,
                "equity": 1001.50,
                "margin": 10.0,
                "credit": 0,
                "currency": "USD",
                "leverage": 100,
                "free_margin_available": False,
            }
        if path.endswith("/symbols"):
            return {
                "results": [
                    {
                        "name": "EURUSD",
                        "digits": 5,
                        "point": 0,
                        "contract_size": 0,
                        "specification_available": False,
                    }
                ]
            }
        if path.endswith("/quotes"):
            return {
                "results": [
                    {
                        "symbol": "EURUSD",
                        "bid": 1.08,
                        "ask": 1.0802,
                        "time": "2026-12-23T00:00:00Z",
                    }
                ]
            }
        if path.endswith("/positions"):
            return {
                "results": [
                    {
                        "ticket": 1001,
                        "symbol": "EURUSD",
                        "side": "buy",
                        "volume": 0.1,
                        "open_price": 1.07,
                        "stop_loss": 0,
                        "take_profit": 1.09,
                        "profit": 1.0,
                        "swap": 0,
                        "commission": -0.1,
                        "opened_at": "2026-12-22T10:00:00Z",
                    }
                ]
            }
        return {}

    def test_gateway_is_read_only(self):
        self.assertFalse(self.gateway.capabilities.trading)
        with self.assertRaises(GatewayUnavailable):
            self.gateway.execute_market_order()

    def test_connection_check_persists_account_snapshot(self):
        health = self.gateway.test_connection(self.account)

        self.assertTrue(health.available)
        snapshot = self.account.snapshots.latest("observed_at")
        self.assertEqual(snapshot.balance, Decimal("1000.25"))
        self.assertIsNone(snapshot.free_margin)
        self.assertEqual(snapshot.currency, "USD")
        self.account.refresh_from_db()
        self.assertEqual(self.account.leverage, 100)

    def test_missing_credentials_returns_unavailable_health(self):
        self.account.credentials.delete()

        health = self.gateway.test_connection(self.account)

        self.assertFalse(health.available)
        self.assertEqual(health.error_code, "connection_failed")

    def test_unknown_symbol_specification_is_not_stored_as_zero(self):
        instruments = self.gateway.list_instruments(self.account)

        self.assertEqual(len(instruments), 1)
        self.assertIsNone(instruments[0].point)
        self.assertIsNone(instruments[0].contract_size)

    def test_quote_sync_updates_existing_quote(self):
        self.gateway.list_quotes(self.account)
        self.gateway.list_quotes(self.account)

        self.assertEqual(
            Quote.objects.filter(account=self.account).count(),
            1,
        )
        quote = Quote.objects.get(account=self.account)
        self.assertEqual(quote.bid, Decimal("1.08"))
        self.assertEqual(quote.ask, Decimal("1.0802"))

    def test_position_sync_is_idempotent_and_closes_missing_positions(self):
        instrument = TradingInstrument.objects.create(
            broker=self.broker,
            symbol="EURUSD",
            display_name="EURUSD",
            point=Decimal("0.00001"),
            contract_size=Decimal("100000"),
        )
        stale = Position.objects.create(
            account=self.account,
            instrument=instrument,
            external_id="1000",
            side=Position.Side.SELL,
            volume=Decimal("0.10"),
            open_price=Decimal("1.08"),
            opened_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        )

        first = self.gateway.list_positions(self.account)
        second = self.gateway.list_positions(self.account)

        self.assertEqual(len(first), 1)
        self.assertEqual(first[0].pk, second[0].pk)
        self.assertEqual(
            Position.objects.filter(account=self.account, status=Position.Status.OPEN).count(),
            1,
        )
        stale.refresh_from_db()
        self.assertEqual(stale.status, Position.Status.CLOSED)

    def test_invalid_broker_environment_is_rejected(self):
        self.account.environment = TradingAccount.Environment.REAL
        with self.assertRaises(GatewayUnavailable):
            self.gateway.list_quotes(self.account)

    def test_session_connect_conflict_reuses_existing_worker(self):
        self.gateway.client.get.side_effect = [
            AdapterRequestError(404, "session_not_found"),
            {"state": "connected"},
        ]
        self.gateway.client.post.side_effect = AdapterRequestError(
            409,
            "session_exists",
        )

        self.gateway._ensure_session(self.account)

        self.gateway.client.post.assert_called_once()
        self.assertEqual(self.gateway.client.get.call_count, 2)
